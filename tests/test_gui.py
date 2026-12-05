"""Windows GUI 集成测试（真实窗口、真实绘制、真实鼠标事件）。

这些测试需要图形界面环境（Windows 桌面会话）。在无界面的环境里会被跳过。
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, QPointF, QTimer, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core.state_machine import State  # noqa: E402
from ui.context_menu import build_context_menu  # noqa: E402
from ui.pet_window import CLICK_INTERVAL_MS, PetWindow  # noqa: E402
from ui.settings_window import SettingsDialog  # noqa: E402
from utils.config_manager import ConfigManager  # noqa: E402

# Windows 扩展窗口样式
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_EX_TRANSPARENT = 0x00000020

# 测试期间创建的窗口全部留在这里，避免被垃圾回收
_KEEP: list = []


@pytest.fixture
def window(qapp, tmp_path: Path):
    """创建一个真实显示的 PetWindow，测试结束后清理。

    窗口对象不销毁（保留在 _KEEP 里），避免反复创建 / 销毁分层窗口时
    Qt 内部的原生资源出问题。
    """
    config = ConfigManager(tmp_path / "settings.json")
    config.load()
    win = PetWindow(config)
    win.show()
    qapp.processEvents()
    # 默认关掉实时定时器，测试里手动驱动，结果才稳定
    win._timer.stop()
    _KEEP.append(win)
    yield win
    win.cleanup()
    win.hide()
    qapp.processEvents()


def body_center(window: PetWindow) -> QPoint:
    """身体中心在窗口内的坐标。"""
    anchor = window.renderer.anchor
    return QPoint(int(anchor.x()), int(anchor.y() - window.renderer.hh))


def pump(window: PetWindow, seconds: float, step: float = 1 / 60) -> None:
    """手动推进若干秒（等价于定时器在跑）。"""
    for _ in range(int(seconds / step)):
        window.advance(step)
    QApplication.processEvents()


# ---------------------------------------------------------------------------
# 窗口属性
# ---------------------------------------------------------------------------
def test_window_flags(window: PetWindow) -> None:
    flags = window.windowFlags()
    assert flags & Qt.FramelessWindowHint, "必须是无边框窗口"
    assert flags & Qt.WindowStaysOnTopHint, "必须始终置顶"
    assert flags & Qt.Tool, "不应显示任务栏图标"
    assert window.testAttribute(Qt.WA_TranslucentBackground), "必须启用透明背景"
    assert window.testAttribute(Qt.WA_ShowWithoutActivating), "不应抢焦点"


def test_win32_styles(window: PetWindow) -> None:
    """用 Win32 API 核对真实的窗口样式位。"""
    hwnd = int(window.winId())
    style = ctypes.windll.user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE)
    assert style & WS_EX_LAYERED, "分层窗口（透明）未生效"
    assert style & WS_EX_TOPMOST, "置顶样式未生效"
    assert style & WS_EX_TOOLWINDOW, "工具窗口样式未生效（会显示任务栏图标）"
    assert not (style & WS_EX_APPWINDOW), "不应强制显示在任务栏"


def test_window_is_on_screen(window: PetWindow) -> None:
    screen = QApplication.primaryScreen()
    geo = screen.availableGeometry()
    assert window.width() > 0 and window.height() > 0
    # Stone 的脚底必须落在屏幕可用区域内
    assert geo.left() <= window.pet.x <= geo.right()
    assert window.pet.y <= geo.bottom() + 1


# ---------------------------------------------------------------------------
# 透明背景与绘制
# ---------------------------------------------------------------------------
def test_background_is_transparent(window: PetWindow) -> None:
    window.repaint()
    QApplication.processEvents()
    image = window.grab().toImage()
    assert image.hasAlphaChannel()

    # 四个角必须是全透明（不能出现黑底）
    for point in (
        QPoint(1, 1),
        QPoint(image.width() - 2, 1),
        QPoint(1, image.height() - 2),
        QPoint(image.width() - 2, image.height() - 2),
    ):
        assert image.pixelColor(point).alpha() == 0, f"角落 {point} 不是透明的"

    # 身体中心必须是不透明的白色
    ratio = window.devicePixelRatioF()
    center = body_center(window)
    pixel = image.pixelColor(int(center.x() * ratio), int(center.y() * ratio))
    assert pixel.alpha() == 255
    assert pixel.red() > 240 and pixel.green() > 240 and pixel.blue() > 240, "身体应是白色"


def test_no_black_background_after_animation(window: PetWindow) -> None:
    """走路、跳跃、落地之后再检查一次，不能有残影或黑底。"""
    window.pet.jump()
    pump(window, 1.2)
    window.pet.physics.vx = 200.0
    pump(window, 0.5)
    image = window.grab().toImage()
    corner = image.pixelColor(1, 1)
    assert corner.alpha() == 0
    # 身体区域仍然有内容
    ratio = window.devicePixelRatioF()
    center = body_center(window)
    assert image.pixelColor(int(center.x() * ratio), int(center.y() * ratio)).alpha() == 255


def test_hit_test_matches_body(window: PetWindow) -> None:
    assert window._hit(QPointF(body_center(window))) is True
    assert window._hit(QPointF(2, 2)) is False
    assert window._hit(QPointF(window.width() - 2, window.height() - 2)) is False


def test_mask_limits_mouse_to_body(window: PetWindow) -> None:
    """窗口遮罩：身体内部接收鼠标，窗口四角与空白处不接收（穿透）。"""
    mask = window.mask()
    assert not mask.isEmpty()
    assert mask.contains(body_center(window)) is True
    assert mask.contains(QPoint(2, 2)) is False
    assert mask.contains(QPoint(window.width() - 2, 2)) is False
    assert mask.contains(QPoint(2, window.height() - 2)) is False


def test_mask_follows_squash_and_effects(window: PetWindow) -> None:
    """遮罩会跟随形变与特效变化（跳跃时变高、睡觉时覆盖 zzz）。"""
    rest = window.mask().boundingRect().height()

    window.pet.jump()
    pump(window, 0.15)
    stretched = window.mask().boundingRect().height()
    assert stretched > rest, "起跳拉伸后遮罩应跟着变高"
    pump(window, 2.0)

    window.pet.sleep()
    pump(window, 1.0)
    sleep_mask = window.mask()
    # zzz 在身体右上角之外，遮罩必须把它包进来，否则会被裁掉
    assert not sleep_mask.isEmpty()
    assert sleep_mask.boundingRect().width() > window.renderer.width
    window.pet.wake()
    pump(window, 1.0)


def test_click_through_can_be_disabled(window: PetWindow) -> None:
    """关闭穿透后取消遮罩，整个窗口都接收鼠标。"""
    window.config.set("display.click_through", False)
    window.advance(1 / 60)
    assert window.mask().isEmpty()
    window.config.set("display.click_through", True)
    window.advance(1 / 60)
    assert not window.mask().isEmpty()


# ---------------------------------------------------------------------------
# 鼠标互动
# ---------------------------------------------------------------------------
def test_single_click_triggers_interact(window: PetWindow) -> None:
    window.pet.toggle_pause()   # 排除自主行为干扰
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, body_center(window))
    # 单击判定有 240ms 延迟（要区分双击），等它触发
    QTest.qWait(CLICK_INTERVAL_MS + 80)
    assert window.pet.state is State.INTERACT


def test_click_outside_body_is_ignored(window: PetWindow) -> None:
    window.pet.toggle_pause()
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, QPoint(2, 2))
    QApplication.processEvents()
    assert window.pet.state is not State.INTERACT


def test_double_click_triggers_jump(window: PetWindow) -> None:
    window.pet.toggle_pause()
    QTest.mouseDClick(window, Qt.LeftButton, Qt.NoModifier, body_center(window))
    QApplication.processEvents()
    assert window.pet.physics.on_ground is False
    assert window.pet.state in (State.JUMP, State.FALL)
    # 双击不应再触发单击的互动表情
    assert window.pet.state is not State.INTERACT


def test_drag_moves_pet(window: PetWindow) -> None:
    window.pet.toggle_pause()
    start = body_center(window)
    x_before = window.pet.x
    y_before = window.pet.y

    QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
    QTest.mouseMove(window, start + QPoint(40, 0))
    QApplication.processEvents()
    assert window.pet.state is State.DRAG, "移动超过阈值后应进入拖动状态"

    QTest.mouseMove(window, start + QPoint(120, -150))
    QApplication.processEvents()
    assert window.pet.x > x_before + 60, "拖动后 Stone 应跟着鼠标移动"
    assert window.pet.y < y_before - 100

    QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, start + QPoint(120, -150))
    QApplication.processEvents()
    assert window.pet.state in (State.FALL, State.IDLE)

    # 松手后必须能落回地面
    pump(window, 2.0)
    assert window.pet.physics.on_ground is True
    assert window.pet.y == pytest.approx(window.pet.physics.ground_y)


def test_pet_is_still_draggable_after_moving(window: PetWindow) -> None:
    """需求：移动后不能出现无法拖动的问题。"""
    window.pet.toggle_pause()
    # 先让 Stone 走一段并跳一次
    window.pet.physics.vx = 300.0
    window.pet.jump()
    pump(window, 2.0)
    window.pet.physics.vx = 0.0
    pump(window, 0.3)

    start = body_center(window)
    x_before = window.pet.x
    QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, start)
    QTest.mouseMove(window, start + QPoint(30, 0))
    QTest.mouseMove(window, start + QPoint(90, 0))
    QApplication.processEvents()
    assert window.pet.state is State.DRAG
    assert window.pet.x > x_before + 30
    QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, start + QPoint(90, 0))


def test_window_follows_pet(window: PetWindow) -> None:
    window.pet.toggle_pause()
    window.pet.physics.vx = 250.0
    pump(window, 0.5)
    expected = window._top_left_for(window.pet.x, window.pet.y)
    assert window.pos() == expected
    assert window.pet.x > 0


# ---------------------------------------------------------------------------
# 右键菜单
# ---------------------------------------------------------------------------
def test_context_menu_contents(window: PetWindow) -> None:
    calls = []
    menu = build_context_menu(
        window,
        paused=False,
        sleeping=False,
        callbacks={key: (lambda _checked=False, k=key: calls.append(k)) for key in
                   ("jump", "happy", "sleep", "pause", "settings", "about", "quit")},
    )
    texts = [action.text() for action in menu.actions() if not action.isSeparator()]
    assert texts == ["跳跃", "开心", "睡觉", "暂停自动移动", "设置", "关于 Stone", "退出程序"]

    for action in menu.actions():
        if not action.isSeparator():
            action.trigger()
    assert calls == ["jump", "happy", "sleep", "pause", "settings", "about", "quit"]


def test_right_click_opens_menu(window: PetWindow) -> None:
    """真实右键：菜单要能弹出来（工具窗口不抢焦点也能弹菜单）。"""
    seen = {}

    def close_menu():
        menu = window._menu
        seen["visible"] = menu is not None and menu.isVisible()
        seen["texts"] = [a.text() for a in menu.actions() if not a.isSeparator()] if menu else []
        if menu is not None:
            menu.close()

    QTimer.singleShot(300, close_menu)
    QTest.mouseClick(window, Qt.RightButton, Qt.NoModifier, body_center(window))
    assert seen.get("visible") is True, "右键菜单没有弹出"
    assert "退出程序" in seen.get("texts", [])
    empty = {key: (lambda: None) for key in
             ("jump", "happy", "sleep", "pause", "settings", "about", "quit")}
    paused_menu = build_context_menu(window, True, False, empty)
    sleeping_menu = build_context_menu(window, False, True, empty)
    assert "恢复自动移动" in [a.text() for a in paused_menu.actions()]
    assert "叫醒" in [a.text() for a in sleeping_menu.actions()]


def test_menu_actions_work(window: PetWindow) -> None:
    window.action_jump()
    assert window.pet.physics.on_ground is False
    pump(window, 2.0)

    window.action_happy()
    assert window.pet.state is State.INTERACT
    pump(window, 2.5)

    window.action_sleep()
    assert window.pet.state is State.SLEEP
    window.action_sleep()   # 再次触发 = 叫醒
    assert window.pet.state is State.IDLE

    window.action_toggle_pause()
    assert window.pet.paused is True
    window.action_toggle_pause()
    assert window.pet.paused is False


def test_pause_and_resume(window: PetWindow) -> None:
    """暂停后不再自主移动，恢复后重新开始。"""
    window.config.set("behavior.idle_min", 0.3)
    window.config.set("behavior.idle_max", 0.3)
    window.config.set("behavior.walk_probability", 1.0)
    window.config.set("behavior.jump_probability", 0.0)
    window.pet.apply_settings()

    pump(window, 1.5)
    assert window.pet.state is State.WALK

    window.action_toggle_pause()
    assert window.pet.state is State.IDLE
    x_paused = window.pet.x
    pump(window, 3.0)
    assert window.pet.x == pytest.approx(x_paused)

    window.action_toggle_pause()
    pump(window, 1.5)
    assert window.pet.state is State.WALK


# ---------------------------------------------------------------------------
# 自主移动 / 跳跃 / 边界
# ---------------------------------------------------------------------------
def test_autonomous_movement(window: PetWindow) -> None:
    window.config.set("behavior.idle_min", 0.3)
    window.config.set("behavior.idle_max", 0.3)
    window.config.set("behavior.walk_probability", 1.0)
    window.config.set("behavior.jump_probability", 0.0)
    window.pet.apply_settings()

    x0 = window.pet.x
    pump(window, 3.0)
    assert abs(window.pet.x - x0) > 20, "应当自主走动起来"


def test_screen_edge_collision(window: PetWindow) -> None:
    """走到屏幕边缘会自动掉头，不会跑出屏幕。"""
    window.pet.toggle_pause()
    window.config.set("pet.walk_speed", 900.0)
    window.pet.apply_settings()
    physics = window.pet.physics

    # 从左边缘附近往左走：必须被挡住并掉头
    physics.x = physics.min_x + 5
    window.pet.fsm.change(State.WALK, direction=-1)
    pump(window, 0.1)
    assert physics.min_x <= window.pet.x <= physics.max_x
    assert window.pet.facing == 1, "撞到左边界应掉头向右"

    # 从右边缘附近往右走：同样掉头
    physics.x = physics.max_x - 5
    window.pet.fsm.change(State.WALK, force=True, direction=1)
    pump(window, 0.1)
    assert physics.min_x <= window.pet.x <= physics.max_x
    assert window.pet.facing == -1, "撞到右边界应掉头向左"

    # 连续快速行走 3 秒，全程都不能出界
    for _ in range(180):
        window.advance(1 / 60)
        assert physics.min_x <= window.pet.x <= physics.max_x


def test_jump_lands_properly(window: PetWindow) -> None:
    window.pet.toggle_pause()
    window.pet.jump()
    states = set()
    for _ in range(180):
        window.advance(1 / 60)
        states.add(window.pet.state)
    assert State.JUMP in states and State.FALL in states and State.LAND in states
    assert window.pet.physics.on_ground is True
    assert window.pet.state is State.IDLE


def test_real_timer_runs(window: PetWindow) -> None:
    """把真实定时器打开跑一会儿，确认循环在真实事件循环里能正常工作。"""
    window._timer.start(33)
    deadline = time.perf_counter() + 1.2
    while time.perf_counter() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    window._timer.stop()
    assert window.pet.state is not None
    assert window.pet.physics.min_x <= window.pet.x <= window.pet.physics.max_x


# ---------------------------------------------------------------------------
# 设置窗口
# ---------------------------------------------------------------------------
def test_settings_dialog_applies_changes(window: PetWindow, qapp) -> None:
    dialog = SettingsDialog(window.config, window)
    dialog.settings_changed.connect(window.apply_settings)   # 与菜单里的做法一致
    width_before = window.width()

    # 找到「身体宽度」输入框并改值
    width_box = dialog._binders["pet.width"]["widget"]
    width_box.setValue(200)
    dialog._on_accept()
    qapp.processEvents()

    assert window.config.get("pet.width") == 200
    assert window.width() > width_before, "窗口应随身体尺寸变化"
    assert window.renderer.width == 200
    # 配置已落盘
    assert ConfigManager(window.config.path).load()["pet"]["width"] == 200


def test_settings_dialog_reset(window: PetWindow) -> None:
    window.config.set("pet.width", 300)
    dialog = SettingsDialog(window.config, window)
    dialog._on_reset()
    assert window.config.get("pet.width") == 140
    assert dialog._binders["pet.width"]["widget"].value() == 140


# ---------------------------------------------------------------------------
# 退出
# ---------------------------------------------------------------------------
def test_shutdown_stops_timers(window: PetWindow) -> None:
    window._timer.start(33)
    window.shutdown()
    assert window._timer.isActive() is False
    assert window._click_timer.isActive() is False
    assert window._shutting_down is True
    # 退出时保存窗口位置
    assert window.config.get("window.x") == window.x()
    assert window.config.get("window.y") == window.y()
    # 再次调用不会重复退出
    window.shutdown()
