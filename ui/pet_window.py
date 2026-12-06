"""Stone 的桌面窗口。

要点：
- 透明背景、无边框、始终置顶、不显示任务栏图标（Qt.Tool）；
- 窗口紧跟 Stone 移动。窗口比身体大一圈（要放星星、zzz、阴影），
  但只有「身体 + 阴影 + 当前可见特效」这一小块区域接收鼠标，其余全部穿透，
  实现方式是给窗口设置动态遮罩（QWidget.setMask）；
- 用一个自适应 QTimer 驱动物理 / 行为 / 动画，画面静止时自动降帧，
  避免在老机器上空转；
- 关闭 / 退出时保存窗口位置并停止定时器，不留残留进程。
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path
from typing import Optional, Tuple

from PySide6.QtCore import QPoint, QPointF, QTimer, Qt
from PySide6.QtGui import (
    QCloseEvent,
    QContextMenuEvent,
    QMouseEvent,
    QPainter,
    QRegion,
    QScreen,
)
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QMessageBox, QWidget

from core.data_store import DataStore
from core.pet import StonePet
from core.productivity import CountdownTimer, due_reminders, presets
from core.state_machine import State
from ui.bubble import BubbleWindow, NameTag
from ui.context_menu import build_context_menu
from ui.sprite_renderer import SpriteLibrary, SpriteRenderer
from ui.settings_window import SettingsDialog
from ui.tool_windows import MemoWindow, ReminderWindow, TimerWindow, TodoWindow
from utils.config_manager import ConfigManager

# 脚底距离屏幕可用区域底边（通常是任务栏上沿）的留白
GROUND_OFFSET = 6
# 单击与双击的判定间隔（毫秒）。太短会误判双击，太长会让人感觉迟钝。
CLICK_INTERVAL_MS = 240
# 抛掷速度上限（像素/秒）
MAX_THROW_SPEED = 1400.0
# 形变量化步长：形变变化超过这个值才更新遮罩，减少系统调用。
# 实测 setMask 是跳跃场景最大的开销（占 52% CPU），所以步长要放得够宽：
# 遮罩只需要「大致盖住身体」，不需要精确跟随每一帧的形变。
MASK_SCALE_STEP = 0.12

VERSION = "1.4.0"


class PetWindow(QWidget):
    """Stone 的主窗口。"""

    def __init__(self, config: ConfigManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.config = config

        # ---- 窗口属性：必须在 show() 之前全部设好，否则透明背景会变黑 ----
        self.setWindowTitle("Stone")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAutoFillBackground(False)
        self.setFocusPolicy(Qt.NoFocus)
        self.setMouseTracking(False)

        # ---- 绘制器与宠物 ----
        # 帧渲染器：PNG 帧资源缺失时自动退回矢量绘制，不会黑屏
        # 512 高清帧默认按原尺寸缓存（最清晰）；
        # 老机器可设 STONE_SPRITE_CACHE_SCALE=0.75 把缓存降到 384px 省内存。
        try:
            cache_scale = float(os.environ.get("STONE_SPRITE_CACHE_SCALE", "1.0"))
        except ValueError:
            cache_scale = 1.0
        library = SpriteLibrary(cache_scale=cache_scale)
        self.renderer = SpriteRenderer(
            float(config.get("pet.width", 140)),
            float(config.get("pet.height", 100)),
            library=library,
        )
        self.resize(self.renderer.window_width, self.renderer.window_height)
        # 提前把所有帧转成 QPixmap，避免第一次播某个动作时才转换造成卡顿。
        # 转完释放 QImage：512 帧两份缓存并存会多吃约 78MB。
        self.renderer.library.warm_up(release_images=True)

        screen = self._pick_screen(None)
        geo = screen.availableGeometry()
        self._bounds_key: Tuple = ()
        self.pet = StonePet(
            config,
            bounds=(geo.left(), geo.right() + 1, geo.bottom() + 1 - GROUND_OFFSET),
        )
        self._refresh_bounds(force=True)
        self._restore_position()

        # ---- V1.3 实用功能 ----
        # 数据目录相对 exe / 项目根目录，整个便携目录拷走后数据跟着走
        self.data = DataStore()
        self.countdown = CountdownTimer(int(self.data.get("timer.last_minutes", 25)))
        self.bubble = BubbleWindow(self)
        self.name_tag = NameTag(self)
        self.name_tag.set_text(str(config.get("pet.name", "Stone")))
        self._timer_window: Optional[TimerWindow] = None
        self._reminder_window: Optional[ReminderWindow] = None
        self._memo_window: Optional[MemoWindow] = None
        self._todo_window: Optional[TodoWindow] = None
        self._tool_check = 0.0          # 到点提醒的检查节流（秒）
        self._fired_reminders: set[str] = set()  # 本次到点已弹过的提醒 id

        # ---- 交互状态 ----
        self._pressing = False
        self._dragging = False
        self._mask_key = None                     # 当前遮罩的签名，None 表示还没设置
        self._last_clip: Tuple = ()               # 上一次的动作+变体，用于检测切换
        self._press_global = QPointF()
        self._grab_offset = QPointF()
        self._moves: list = []                     # 最近几次拖动采样，用于计算抛掷速度
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.setInterval(CLICK_INTERVAL_MS)
        self._click_timer.timeout.connect(self._on_single_click)
        self._menu: Optional[QMenu] = None

        # ---- 主循环 ----
        self._last_tick = time.perf_counter()
        self._bounds_timer = 0.0
        self._shutting_down = False
        self._screen_slots: list = []
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start(33)

        # 显示器插拔 / 分辨率变化时重新计算边界
        app = QApplication.instance()
        if app is not None:
            for signal in (app.screenAdded, app.screenRemoved, app.primaryScreenChanged):
                slot = lambda _screen=None: self._refresh_bounds(force=True)
                signal.connect(slot)
                self._screen_slots.append((signal, slot))

        # ---- 便携模式：程序所在的可移动盘消失时提醒并优雅退出 ----
        self._media_root: str | None = None
        self._media_failures = 0
        self._media_timer = QTimer(self)
        self._media_timer.setInterval(5000)
        self._media_timer.timeout.connect(self._check_media)
        if getattr(sys, "frozen", False):
            try:
                from core.autostart import is_removable

                exe = Path(sys.executable).resolve()
                if is_removable(exe):
                    self._media_root = os.path.splitdrive(str(exe))[0] + "\\"
                    self._media_timer.start()
            except Exception:  # noqa: BLE001 - 保护性功能，失败不影响正常运行
                self._media_root = None

        self._sync_position()
        self._update_mask(force=True)

    # ------------------------------ 便携盘保护 ------------------------------
    def _media_available(self) -> bool:
        """程序所在盘是否仍可访问。U 盘偶发瞬时锁，所以重试两次。"""
        root = self._media_root
        if not root:
            return True
        for _ in range(2):
            try:
                if os.path.isdir(root):
                    return True
            except OSError:
                pass
            time.sleep(0.2)
        return False

    def _check_media(self) -> None:
        """便携模式：可移动盘被强制拔出后，提醒并优雅退出。

        Windows 通常会阻止拔出正在使用的 U 盘（Stone.exe 与 DLL 正被占用）；
        这里是强制拔出后的兜底，避免程序在文件已不可访问的状态下继续运行。
        连续 3 次（约 15 秒）失败才动作，避免瞬时锁导致误判。
        """
        if not self._media_root:
            return
        if self._media_available():
            self._media_failures = 0
            return
        self._media_failures += 1
        if self._media_failures < 3:
            return
        self._media_timer.stop()
        logging.getLogger("stone").warning("程序所在的可移动盘已不可访问，Stone 将退出")
        try:
            self.bubble.show_message("U 盘已被拔出，Stone 即将退出。", self.x(), self.y(), 8000, [])
        except Exception:  # noqa: BLE001 - 提醒失败也要照常退出
            pass
        QTimer.singleShot(2500, self.shutdown)

    # ------------------------------ 屏幕与边界 ------------------------------
    def _pick_screen(self, pos: Optional[QPoint]) -> QScreen:
        """选择 Stone 所在的屏幕：优先按配置，其次按位置，最后主屏。"""
        screens = QApplication.screens()
        index = int(self.config.get("display.screen", -1) or -1)
        if 0 <= index < len(screens):
            return screens[index]
        if pos is not None:
            screen = QApplication.screenAt(pos)
            if screen is not None:
                return screen
        primary = QApplication.primaryScreen()
        return primary if primary is not None else screens[0]

    def _refresh_bounds(self, force: bool = False) -> None:
        """把当前屏幕的可用区域换算成物理边界。拖动过程中不处理。"""
        if self.pet.is_dragging and not force:
            return
        screen = self._pick_screen(QPoint(int(self.pet.x), int(self.pet.y)))
        geo = screen.availableGeometry()
        key = (screen.name(), geo.left(), geo.top(), geo.width(), geo.height())
        if not force and key == self._bounds_key:
            return
        self._bounds_key = key
        self.pet.set_bounds(geo.left(), geo.right() + 1, geo.bottom() + 1 - GROUND_OFFSET)

    def _restore_position(self) -> None:
        """恢复上次退出时的水平位置（始终从地面开始）。"""
        saved_x = self.config.get("window.x")
        saved_y = self.config.get("window.y")
        if saved_x is None or saved_y is None:
            return
        try:
            feet_x = float(saved_x) + self.renderer.anchor.x()
        except (TypeError, ValueError):
            return
        self.pet.physics.x = feet_x
        self.pet.physics.y = self.pet.physics.ground_y
        self.pet.set_bounds(
            self.pet.physics.left, self.pet.physics.right, self.pet.physics.ground_y
        )

    # ------------------------------ 位置同步 ------------------------------
    def _top_left_for(self, feet_x: float, feet_y: float) -> QPoint:
        anchor = self.renderer.anchor
        return QPoint(int(round(feet_x - anchor.x())), int(round(feet_y - anchor.y())))

    def _sync_position(self) -> None:
        """让窗口跟随 Stone 移动。只在位置真的变化时才 move，避免闪烁。"""
        target = self._top_left_for(self.pet.x, self.pet.y)
        if target != self.pos():
            self.move(target)

    # ------------------------------ 主循环 ------------------------------
    def _on_tick(self) -> None:
        """定时器回调：按真实时间间隔推进一帧。"""
        now = time.perf_counter()
        dt = now - self._last_tick
        self._last_tick = now
        if dt > 0.1:
            dt = 0.1  # 系统卡顿后不要一步跳太远
        self.advance(dt)

    def advance(self, dt: float) -> None:
        """推进一帧（定时器与自动化测试共用）。"""
        # 每半秒检查一次屏幕是否变化
        self._bounds_timer += dt
        if self._bounds_timer >= 0.5:
            self._bounds_timer = 0.0
            self._refresh_bounds()

        self.pet.update(dt)
        self._sync_position()
        self._update_mask()
        self._check_tools(dt)
        self._sync_name_tag()

        # 动作或变体切换时，上一帧的特效（星星 / zzz）可能落在裁剪区之外，
        # 必须整窗重绘一次才能清干净，否则会留下残影。
        sprite = self.pet.sprite
        signature = (sprite.clip, sprite.variant)
        if signature != self._last_clip:
            self._last_clip = signature
            self.update()
        elif self.pet.dirty:
            self.update()
        self._adapt_timer()

    # ------------------------------ V1.3 实用功能 ------------------------------
    def _check_tools(self, dt: float) -> None:
        """低频检查倒计时与到点提醒（每 0.5 秒一次，不占用动画主线程）。"""
        self._tool_check += dt
        if self._tool_check < 0.5:
            return
        self._tool_check = 0.0

        if self.countdown.tick():
            name = str(self.config.get("pet.name", "Stone"))
            self._notify(
                f"{name}：计时结束（{CountdownTimer.format(self.countdown.total_seconds)}）"
            )
            self.pet.happy()

        if not self.config.get("features.reminder", True):
            return
        for item in due_reminders(self.data):
            rid = str(item.get("id", ""))
            if rid in self._fired_reminders:
                continue
            self._fired_reminders.add(rid)
            text = str(item.get("text", ""))
            self._notify(
                f"提醒：{text}",
                actions=[
                    ("完成", lambda item_id=rid: self._finish_reminder(item_id)),
                    ("稍后", lambda item_id=rid: self._snooze_reminder(item_id)),
                ],
            )

    def _notify(
        self,
        text: str,
        actions: list[tuple[str, object]] | None = None,
    ) -> None:
        if not self.config.get("display.show_bubble", True):
            return
        callback_actions = [(label, func) for label, func in (actions or []) if callable(func)]
        self.bubble.show_message(text, self.x(), self.y(), 8000, callback_actions)

    def _finish_reminder(self, item_id: str) -> None:
        from core.productivity import complete_reminder
        complete_reminder(self.data, item_id)
        self._fired_reminders.discard(item_id)
        self.pet.happy()
        self.bubble.hide()
        if self._reminder_window is not None:
            self._reminder_window._refresh()

    def _snooze_reminder(self, item_id: str) -> None:
        from core.productivity import snooze
        snooze(self.data, item_id, 5)
        self._fired_reminders.discard(item_id)
        self.bubble.hide()
        if self._reminder_window is not None:
            self._reminder_window._refresh()

    def _sync_name_tag(self) -> None:
        show = bool(self.config.get("display.show_name", False))
        if show:
            self.name_tag.set_text(str(self.config.get("pet.name", "Stone")))
            if not self.name_tag.isVisible():
                self.name_tag.show()
            self.name_tag.follow(self.x(), self.y())
        elif self.name_tag.isVisible():
            self.name_tag.hide()

    # ------------------------------ 工具窗口 ------------------------------
    def _open_tool(self, tool: str) -> None:
        if tool == "timer":
            if self._timer_window is None:
                self._timer_window = TimerWindow(self.data, self.countdown, self)
            self._timer_window.show()
            self._timer_window.raise_()
        elif tool == "reminder":
            if self._reminder_window is None:
                self._reminder_window = ReminderWindow(self.data, self)
            self._reminder_window.show()
            self._reminder_window.raise_()
        elif tool == "memo":
            if self._memo_window is None:
                self._memo_window = MemoWindow(self.data, self)
            self._memo_window.show()
            self._memo_window.raise_()
        elif tool == "todo":
            if self._todo_window is None:
                self._todo_window = TodoWindow(self.data, self)
                self._todo_window.todo_completed.connect(self._on_todo_completed)
            self._todo_window.show()
            self._todo_window.raise_()

    def _on_todo_completed(self, text: str) -> None:
        self.pet.happy()
        if self.config.get("display.show_bubble", True):
            self._notify(f"完成啦：{text}")

    def _adapt_timer(self) -> None:
        """按 Stone 当前的活动量调整定时器间隔（静止时几乎不占 CPU）。"""
        interval = max(16, int(1000.0 / max(1, self.pet.target_fps)))
        if interval != self._timer.interval():
            self._timer.setInterval(interval)

    # ------------------------------ 绘制 ------------------------------
    def paintEvent(self, event) -> None:  # noqa: N802 - Qt 接口
        painter = QPainter(self)
        sprite = self.pet.sprite
        effects = self.renderer.has_effects(sprite.clip, sprite.variant)

        # 只重绘「真正有内容」的区域。窗口比内容大一圈（要给特效留位置），
        # 但每帧把整块透明区也重绘一遍纯属浪费——跳跃时这部分开销很可观。
        content = self.renderer.content_rect(effects).toRect()
        painter.setClipRect(content)

        # 先把重绘区域清成全透明，杜绝残影和黑底
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.fillRect(content, Qt.transparent)
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        painter.setRenderHint(QPainter.Antialiasing, True)

        self.renderer.draw(
            painter,
            self.pet.pose,
            scale_x=self.pet.physics.scale_x,
            scale_y=self.pet.physics.scale_y,
            air_height=self.pet.physics.air_height,
            show_shadow=bool(self.config.get("display.show_shadow", True)),
            clip=sprite.clip,
            frame=sprite.frame,
            variant=sprite.variant,
            variant_frame=0,
            facing=self.pet.facing,
        )

    # ------------------------------ 鼠标交互 ------------------------------
    def _hit(self, local_pos: QPointF) -> bool:
        """判断窗口内坐标是否落在 Stone 身上。"""
        return self.renderer.hit_test(
            local_pos, self.pet.physics.scale_x, self.pet.physics.scale_y
        )

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.RightButton:
            self._show_menu(event.globalPosition().toPoint())
            event.accept()
            return
        if event.button() != Qt.LeftButton:
            event.ignore()
            return
        # 右键菜单永远保留，否则关掉互动后就再也打不开设置了
        if not self.config.get("display.mouse_interaction", True):
            event.ignore()
            return
        if not self._hit(event.position()):
            event.ignore()
            return
        self._pressing = True
        self._dragging = False
        self._press_global = event.globalPosition()
        self._grab_offset = event.globalPosition() - QPointF(self.pos())
        self._moves.clear()
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if not self._pressing:
            return
        if not self._dragging:
            moved = (event.globalPosition() - self._press_global).manhattanLength()
            if moved < QApplication.startDragDistance():
                return
            self._dragging = True
            self._click_timer.stop()
            self.pet.begin_drag()

        top_left = event.globalPosition() - self._grab_offset
        self._record_move(top_left, time.perf_counter())
        self._apply_drag(top_left)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.LeftButton or not self._pressing:
            return
        self._pressing = False
        if self._dragging:
            vx, vy = self._compute_throw()
            self._dragging = False
            self._moves.clear()
            self.pet.end_drag(vx, vy)
            # 可能被拖到了另一块屏幕上，重新计算边界
            self._refresh_bounds(force=True)
        else:
            # 可能是双击的第一下：延迟一点再判定为单击
            self._click_timer.start()
        event.accept()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.LeftButton:
            return
        self._click_timer.stop()
        self._pressing = False
        self._dragging = False
        if self._hit(event.position()):
            self.pet.jump()
            event.accept()
        else:
            event.ignore()

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:  # noqa: N802
        self._show_menu(event.globalPos())
        event.accept()

    # ---- 拖动辅助 ----
    def _apply_drag(self, top_left: QPointF) -> None:
        """把窗口左上角坐标换算成 Stone 脚底坐标并应用。"""
        anchor = self.renderer.anchor
        self.pet.drag_to(top_left.x() + anchor.x(), top_left.y() + anchor.y())
        point = QPoint(int(round(top_left.x())), int(round(top_left.y())))
        if point != self.pos():
            self.move(point)
        self.update()

    def _record_move(self, top_left: QPointF, stamp: float) -> None:
        self._moves.append((stamp, QPointF(top_left)))
        # 只保留最近 0.12 秒的采样
        cutoff = stamp - 0.12
        while len(self._moves) > 2 and self._moves[0][0] < cutoff:
            self._moves.pop(0)

    def _compute_throw(self) -> Tuple[float, float]:
        """根据松手前的移动速度算出抛掷速度。停稳后松手则不抛。"""
        if len(self._moves) < 2:
            return 0.0, 0.0
        t0, p0 = self._moves[0]
        t1, p1 = self._moves[-1]
        if time.perf_counter() - t1 > 0.12 or t1 - t0 < 0.01:
            return 0.0, 0.0
        vx = (p1.x() - p0.x()) / (t1 - t0) * 0.7
        vy = (p1.y() - p0.y()) / (t1 - t0) * 0.7
        vx = max(-MAX_THROW_SPEED, min(MAX_THROW_SPEED, vx))
        vy = max(-MAX_THROW_SPEED, min(MAX_THROW_SPEED, vy))
        return vx, vy

    # ---- 单击 ----
    def _on_single_click(self) -> None:
        self.pet.poke()

    # ------------------------------ 菜单与动作 ------------------------------
    def _show_menu(self, global_pos: QPoint) -> None:
        if self._menu is not None:
            self._menu.close()
        features = {
            name: bool(self.config.get(f"features.{name}", True))
            for name in ("timer", "reminder", "memo", "todo", "pomodoro")
        }
        self._menu = build_context_menu(
            self,
            paused=self.pet.paused,
            sleeping=self.pet.is_sleeping,
            features=features,
            callbacks={
                "jump": self.action_jump,
                "happy": self.action_happy,
                "sleep": self.action_sleep,
                "pause": self.action_toggle_pause,
                "timer": lambda: self._open_tool("timer"),
                "reminder": lambda: self._open_tool("reminder"),
                "memo": lambda: self._open_tool("memo"),
                "todo": lambda: self._open_tool("todo"),
                "settings": self.action_settings,
                "about": self.action_about,
                "quit": self.action_quit,
            },
        )
        self._menu.exec(global_pos)

    def action_jump(self) -> None:
        self.pet.jump()

    def action_happy(self) -> None:
        self.pet.happy()

    def action_sleep(self) -> None:
        if self.pet.is_sleeping:
            self.pet.wake()
        else:
            self.pet.sleep()

    def action_toggle_pause(self) -> None:
        self.pet.toggle_pause()

    def action_settings(self) -> None:
        dialog = SettingsDialog(
            self.config,
            self,
            on_backup=self._backup_data,
            on_restore=self._restore_data,
        )
        dialog.settings_changed.connect(self.apply_settings)
        dialog.open_tool.connect(self._open_tool)
        dialog.exec()

    def _backup_data(self) -> None:
        target = QFileDialog.getExistingDirectory(
            self, "选择备份目录", str(self.data.data_dir)
        )
        if not target:
            return
        path = self.data.backup(Path(target))
        QMessageBox.information(self, "备份完成", f"数据已备份到：\n{path}")

    def _restore_data(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择备份文件", str(self.data.data_dir), "JSON 文件 (*.json)"
        )
        if not path:
            return
        ok = self.data.restore(Path(path))
        QMessageBox.information(
            self, "恢复数据",
            "恢复成功，部分设置需要重启后生效。" if ok
            else f"恢复失败：{self.data.last_error}",
        )

    def action_about(self) -> None:
        name = str(self.config.get("pet.name", "Stone"))
        QMessageBox.information(
            self,
            f"关于 {name}",
            f"{name} 桌面宠物  V{VERSION}\n\n"
            "一只可以陪伴你，也能帮你管理日常时间的小石头。\n"
            "八种逐帧动画与物理系统同步；右键菜单里有计时器、提醒、备忘录和待办。\n"
            "左键拖动，单击互动，双击跳跃，右键打开菜单。\n\n"
            "开源地址：github.com/liukexin2/stone-desktop-pet",
        )

    def action_quit(self) -> None:
        self.shutdown()

    # ------------------------------ 配置热更新 ------------------------------
    def apply_settings(self) -> None:
        """设置窗口保存后调用：重建绘制尺寸并刷新物理 / 行为参数。"""
        self.renderer.set_size(
            float(self.config.get("pet.width", 140)),
            float(self.config.get("pet.height", 100)),
        )
        self.resize(self.renderer.window_width, self.renderer.window_height)
        self.pet.apply_settings()
        self.name_tag.set_text(str(self.config.get("pet.name", "Stone")))
        self._bounds_key = ()
        self._refresh_bounds(force=True)
        self._sync_position()
        self._update_mask(force=True)
        self._ensure_topmost()
        self.update()

    # ------------------------------ 生命周期 ------------------------------
    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._ensure_topmost()

    def _ensure_topmost(self) -> None:
        """用 Win32 再保证一次置顶；设置里关掉「始终置顶」时恢复普通层级。"""
        try:
            hwnd = int(self.winId())
            user32 = ctypes.windll.user32
            HWND_TOPMOST = -1
            HWND_NOTOPMOST = -2
            insert_after = (
                HWND_TOPMOST if self.config.get("display.always_on_top", True)
                else HWND_NOTOPMOST
            )
            SWP_NOMOVE = 0x0002
            SWP_NOSIZE = 0x0001
            SWP_NOACTIVATE = 0x0010
            user32.SetWindowPos(
                wintypes.HWND(hwnd),
                wintypes.HWND(insert_after),
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            )
        except Exception:  # noqa: BLE001 - 置顶失败不影响主流程
            pass

    # ------------------------------ 遮罩（点击穿透）------------------------------
    def _update_mask(self, force: bool = False) -> None:
        """更新窗口遮罩：只有身体、阴影和可见特效区域接收鼠标。

        Qt 会用自己的逻辑覆盖 WM_NCHITTEST 的返回值，所以这里用窗口遮罩
        （SetWindowRgn）来实现「身体以外的区域不拦截鼠标」。
        """
        if not self.config.get("display.click_through", True):
            if not self._mask_key == "off":
                self.setMask(QRegion())
                self._mask_key = "off"
            return

        sx = self.pet.physics.scale_x
        sy = self.pet.physics.scale_y
        pose = self.pet.pose
        sprite = self.pet.sprite
        # 签名里**不能**包含帧索引：实测 setMask 是跳跃场景最大的开销
        # （占 52% CPU），每帧调用一次系统接口代价很高。
        # 遮罩只需要覆盖「身体 + 阴影 + 特效可能出现的大致区域」，
        # 特效本身的位置变化不需要精确跟随——给一块固定的特效区就够了。
        key = (
            round(sx / MASK_SCALE_STEP),
            round(sy / MASK_SCALE_STEP),
            # 只关心「有没有特效」，不关心特效在哪一帧
            sprite.clip in ("Happy", "Sleep"),
            pose.stars > 0.02,
            pose.zzz > 0.02,
            pose.sweat > 0.02,
        )
        if not force and key == self._mask_key:
            return
        self._mask_key = key

        # 身体（比可见轮廓略大一圈）
        body = self.renderer.hit_path(sx, sy).toFillPolygon().toPolygon()
        region = QRegion(body)
        # 脚下阴影
        region = region.united(QRegion(self.renderer.shadow_rect().toRect()))
        # 当前可见的特效
        for rect in self.renderer.effect_rects(pose):
            region = region.united(QRegion(rect.toRect()))
        self.setMask(region)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        # 主窗口是无边框 Qt.Tool 窗口，没有系统关闭按钮，也不允许外部
        # （Alt+F4 / 程序化 close()）结束程序。唯一合法的退出路径是
        # 右键菜单「退出程序」→ action_quit() → shutdown()。
        if self._shutting_down:
            event.accept()
        else:
            event.ignore()

    def shutdown(self) -> None:
        """保存状态、停止定时器并退出应用（只由右键「退出程序」调用）。"""
        if self._shutting_down:
            return
        self._shutting_down = True
        self.cleanup()
        try:
            self.config.set("window.x", self.x())
            self.config.set("window.y", self.y())
            self.config.save()
        except Exception:  # noqa: BLE001 - 保存失败不影响退出
            pass
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def cleanup(self) -> None:
        """停止定时器并断开信号连接（退出或测试清理时调用）。"""
        self._timer.stop()
        self._click_timer.stop()
        self._media_timer.stop()
        # 退出前关掉辅助窗口，避免退出瞬间还留着可见窗口
        for window in (
            self.bubble, self.name_tag,
            self._timer_window, self._reminder_window,
            self._memo_window, self._todo_window,
        ):
            if window is not None:
                try:
                    window.close()
                except Exception:  # noqa: BLE001
                    pass
        for signal, slot in self._screen_slots:
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._screen_slots.clear()

    # ------------------------------ 状态查询（测试 / 调试用）------------------------------
    @property
    def state_name(self) -> str:
        state = self.pet.state
        return state.value if state is not None else "none"

    def debug_info(self) -> dict:
        return {
            "state": self.state_name,
            "x": round(self.pet.x, 2),
            "y": round(self.pet.y, 2),
            "vx": round(self.pet.physics.vx, 2),
            "vy": round(self.pet.physics.vy, 2),
            "on_ground": self.pet.physics.on_ground,
            "paused": self.pet.paused,
            "fps": self.pet.target_fps,
            "window": (self.x(), self.y(), self.width(), self.height()),
            "animation": self.pet.anim.animation,
            "clip": self.pet.sprite.clip,
            "frame": self.pet.sprite.frame,
            "variant": self.pet.sprite.variant,
            "using_sprites": self.renderer.using_sprites,
        }
