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
import time
from ctypes import wintypes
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
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QWidget

from core.pet import StonePet
from core.state_machine import State
from ui.context_menu import build_context_menu
from ui.sprite_renderer import SpriteRenderer
from ui.settings_window import SettingsDialog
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

VERSION = "1.2.0"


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
        self.renderer = SpriteRenderer(
            float(config.get("pet.width", 140)),
            float(config.get("pet.height", 100)),
        )
        self.resize(self.renderer.window_width, self.renderer.window_height)
        # 提前把所有帧转成 QPixmap，避免第一次播某个动作时才转换造成卡顿
        self.renderer.library.warm_up()

        screen = self._pick_screen(None)
        geo = screen.availableGeometry()
        self._bounds_key: Tuple = ()
        self.pet = StonePet(
            config,
            bounds=(geo.left(), geo.right() + 1, geo.bottom() + 1 - GROUND_OFFSET),
        )
        self._refresh_bounds(force=True)
        self._restore_position()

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

        self._sync_position()
        self._update_mask(force=True)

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
        self._menu = build_context_menu(
            self,
            paused=self.pet.paused,
            sleeping=self.pet.is_sleeping,
            callbacks={
                "jump": self.action_jump,
                "happy": self.action_happy,
                "sleep": self.action_sleep,
                "pause": self.action_toggle_pause,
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
        dialog = SettingsDialog(self.config, self)
        dialog.settings_changed.connect(self.apply_settings)
        dialog.exec()

    def action_about(self) -> None:
        QMessageBox.information(
            self,
            "关于 Stone",
            f"Stone 桌面宠物 v{VERSION}\n\n"
            "一块会走、会跳、会发呆的小石头。\n"
            "左键拖动，单击互动，双击跳跃，右键打开菜单。\n\n"
            "技术栈：Python + PySide6 + QPainter",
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
        self._bounds_key = ()
        self._refresh_bounds(force=True)
        self._sync_position()
        self._update_mask(force=True)
        self.update()

    # ------------------------------ 生命周期 ------------------------------
    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._ensure_topmost()

    def _ensure_topmost(self) -> None:
        """用 Win32 再保证一次置顶，避免个别环境下被其它窗口盖住。"""
        try:
            hwnd = int(self.winId())
            user32 = ctypes.windll.user32
            HWND_TOPMOST = -1
            SWP_NOMOVE = 0x0002
            SWP_NOSIZE = 0x0001
            SWP_NOACTIVATE = 0x0010
            user32.SetWindowPos(
                wintypes.HWND(hwnd),
                wintypes.HWND(HWND_TOPMOST),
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
        self.shutdown()
        event.accept()

    def shutdown(self) -> None:
        """保存状态、停止定时器并退出应用。"""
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
