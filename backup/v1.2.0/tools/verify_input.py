"""用真实的 Windows 输入验证「点击 / 拖动 / 点击穿透」。

自动化测试里用的 QTest 是直接往控件塞事件，绕过了操作系统。
这个脚本走真实路径（SendInput 发送真实的鼠标事件）：
1. 在 Stone 窗口后面放一个「探针」窗口，点击 Stone 窗口的空白角落，
   探针必须收到这次点击 → 说明空白处真的穿透了；
2. 点击 Stone 身体，Stone 必须有反应；
3. 按下-移动-松开，Stone 必须能拖动，松手后能落回地面；
4. 快速双击，Stone 必须跳起来。

注意：脚本会短暂移动系统的鼠标指针。

用法：
    python tools/verify_input.py
"""

from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from core.state_machine import State  # noqa: E402
from ui.pet_window import PetWindow  # noqa: E402
from utils.config_manager import ConfigManager  # noqa: E402

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_ABSOLUTE = 0x8000
INPUT_MOUSE = 0

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("mi", MOUSEINPUT)]


user32 = ctypes.windll.user32


class ProbeWindow(QWidget):
    """放在 Stone 后面的探针窗口：记录自己收到了几次点击。"""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Stone 穿透探针")
        self.resize(420, 320)
        self.presses = 0

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self.presses += 1
        event.accept()


def _send(inputs) -> None:
    array = (INPUT * len(inputs))(*inputs)
    user32.SendInput(len(inputs), array, ctypes.sizeof(INPUT))


def move_cursor(x: int, y: int) -> None:
    """把鼠标移到屏幕物理坐标 (x, y)。"""
    vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    vw = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    vh = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    item = INPUT()
    item.type = INPUT_MOUSE
    item.mi.dx = int((x - vx) * 65535 / max(1, vw - 1))
    item.mi.dy = int((y - vy) * 65535 / max(1, vh - 1))
    item.mi.dwFlags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE
    _send([item])


def mouse_button(down: bool) -> None:
    item = INPUT()
    item.type = INPUT_MOUSE
    item.mi.dwFlags = MOUSEEVENTF_LEFTDOWN if down else MOUSEEVENTF_LEFTUP
    _send([item])


def pump(app: QApplication, seconds: float) -> None:
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        app.processEvents()
        time.sleep(0.01)


def click(app: QApplication, x: int, y: int) -> None:
    move_cursor(x, y)
    pump(app, 0.15)
    mouse_button(True)
    pump(app, 0.05)
    mouse_button(False)
    pump(app, 0.1)


def main() -> int:
    app = QApplication(sys.argv)
    config = ConfigManager()
    config.load()

    window = PetWindow(config)
    window.pet.toggle_pause()   # 排除自主行为干扰
    window.show()
    pump(app, 0.6)

    ratio = window.devicePixelRatioF()
    anchor = window.renderer.anchor
    body_local = QPoint(int(anchor.x()), int(anchor.y() - window.renderer.hh))
    corner_local = QPoint(4, 4)

    # 探针窗口：盖住 Stone 窗口的左上角区域，但层级在 Stone 之下
    probe = ProbeWindow()
    probe.move(window.x() - 60, window.y() - 60)
    probe.show()
    pump(app, 0.3)
    window.raise_()
    pump(app, 0.3)

    def to_physical(local: QPoint) -> tuple:
        g = window.mapToGlobal(local)
        return int(g.x() * ratio), int(g.y() * ratio)

    ok = True

    # ---- 1. 点击穿透 ----
    cx, cy = to_physical(corner_local)
    click(app, cx, cy)
    pump(app, 0.6)
    print(f"点击窗口空白角落 → 探针收到 {probe.presses} 次点击（期望 1）")
    ok &= probe.presses == 1
    print(f"Stone 状态：{window.state_name}（期望 idle，说明没被误点）")
    ok &= window.pet.state is State.IDLE

    # ---- 2. 真实单击 ----
    cx, cy = to_physical(body_local)
    click(app, cx, cy)
    pump(app, 0.6)   # 等待单击判定
    print(f"真实单击身体 → 状态 {window.state_name}（期望 interact）")
    ok &= window.pet.state is State.INTERACT
    pump(app, 1.8)

    # ---- 3. 真实拖动 ----
    x_before = window.pet.x
    move_cursor(cx, cy)
    pump(app, 0.2)
    mouse_button(True)
    pump(app, 0.05)
    for step in range(1, 11):
        move_cursor(cx + step * 12, cy - step * 10)
        pump(app, 0.03)
    print(f"拖动中状态：{window.state_name}（期望 drag）")
    ok &= window.pet.state is State.DRAG
    mouse_button(False)
    pump(app, 0.1)
    print(f"松手后状态：{window.state_name}（期望 fall 或 idle）")
    ok &= window.pet.state in (State.FALL, State.IDLE)
    pump(app, 2.0)
    print(f"落地：on_ground={window.pet.physics.on_ground}，水平移动 {window.pet.x - x_before:+.0f}px")
    ok &= window.pet.physics.on_ground
    ok &= window.pet.x > x_before + 60

    # ---- 4. 真实双击 ----
    cx, cy = to_physical(body_local)
    move_cursor(cx, cy)
    pump(app, 0.2)
    for _ in range(2):
        mouse_button(True)
        pump(app, 0.03)
        mouse_button(False)
        pump(app, 0.06)
    pump(app, 0.3)
    print(f"真实双击 → on_ground={window.pet.physics.on_ground}（期望 False）")
    ok &= window.pet.physics.on_ground is False
    pump(app, 2.0)

    window.cleanup()
    window.hide()
    probe.hide()
    print("\n结论：", "真实输入验证全部通过" if ok else "存在失败项")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
