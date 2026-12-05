"""右键菜单。

每次打开时重新构建，这样「暂停 / 恢复」「睡觉 / 叫醒」的文案能反映当前状态。
"""

from __future__ import annotations

from typing import Callable, Dict

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QWidget


def build_context_menu(
    parent: QWidget,
    paused: bool,
    sleeping: bool,
    callbacks: Dict[str, Callable[[], None]],
) -> QMenu:
    """构建 Stone 的右键菜单。

    callbacks 需要包含以下键：jump / happy / sleep / pause / settings / about / quit
    """
    menu = QMenu(parent)

    def add(text: str, key: str) -> QAction:
        action = QAction(text, menu)
        action.triggered.connect(callbacks[key])
        menu.addAction(action)
        return action

    add("跳跃", "jump")
    add("开心", "happy")
    add("叫醒" if sleeping else "睡觉", "sleep")
    menu.addSeparator()
    add("恢复自动移动" if paused else "暂停自动移动", "pause")
    menu.addSeparator()
    add("设置", "settings")
    add("关于 Stone", "about")
    menu.addSeparator()
    add("退出程序", "quit")
    return menu
