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
    features: Dict[str, bool] | None = None,
) -> QMenu:
    """构建 Stone 的右键菜单。

    callbacks 需要包含：jump / happy / sleep / pause / settings / about / quit，
    以及启用功能时的 timer / reminder / memo / todo。
    features 决定显示哪些功能入口——关掉的功能不出现在菜单里。
    """
    features = features or {}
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

    # V1.3 实用功能：每个入口都受设置里的功能开关控制
    tools = (
        ("计时器", "timer", "timer"),
        ("提醒", "reminder", "reminder"),
        ("备忘录", "memo", "memo"),
        ("待办事项", "todo", "todo"),
        ("番茄钟", "pomodoro", "timer"),
    )
    added = False
    for text, feature, callback in tools:
        if features.get(feature, True) and callback in callbacks:
            add(text, callback)
            added = True
    if added:
        menu.addSeparator()

    add("设置", "settings")
    add("关于 Stone", "about")
    menu.addSeparator()
    add("退出程序", "quit")
    return menu
