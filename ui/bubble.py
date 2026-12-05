"""桌宠头顶的提示气泡。

气泡是**独立的小窗口**，不画在 Stone 身上：
- 不会改变桌宠的命中区域 / 点击穿透；
- 到点提醒可以带「完成 / 稍后」按钮；
- 设置里关掉气泡后，主窗口直接不调用 show_message 即可。
"""

from __future__ import annotations

from typing import Callable, List, Tuple

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class BubbleWindow(QWidget):
    """一条短消息 + 可选操作按钮，几秒后自动消失。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.NoFocus)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 14)
        self.frame = QFrame()
        self.frame.setObjectName("bubble")
        self.frame.setStyleSheet(
            "#bubble {"
            "  background: #ffffff;"
            "  border: 2px solid #2b2f36;"
            "  border-radius: 12px;"
            "}"
            "QLabel { color: #2b2f36; font-size: 13px; }"
            "QPushButton {"
            "  background: #f2f4f7; border: 1px solid #cbd1d8;"
            "  border-radius: 6px; padding: 3px 9px; color: #2b2f36;"
            "}"
        )
        inner = QVBoxLayout(self.frame)
        inner.setContentsMargins(14, 10, 14, 10)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setMaximumWidth(300)
        inner.addWidget(self.label)

        self.buttons = QHBoxLayout()
        inner.addLayout(self.buttons)
        outer.addWidget(self.frame)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_message(
        self,
        text: str,
        anchor_x: float,
        anchor_y: float,
        duration_ms: int = 6000,
        actions: List[Tuple[str, Callable[[], None]]] | None = None,
    ) -> None:
        """在 (anchor_x, anchor_y) 上方显示消息。坐标是全局屏幕坐标。"""
        self.label.setText(str(text))
        self.label.adjustSize()

        while self.buttons.count():
            item = self.buttons.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        for label, callback in actions or []:
            button = QPushButton(label)
            button.clicked.connect(callback)
            self.buttons.addWidget(button)

        self.adjustSize()
        screen = QGuiApplication.screenAt(self.mapToGlobal(self.pos())) \
            or QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            x = int(anchor_x - self.width() / 2)
            y = int(anchor_y - self.height() - 6)
            x = max(geo.left(), min(x, geo.right() - self.width()))
            y = max(geo.top(), min(y, geo.bottom() - self.height()))
            self.move(x, y)

        self.show()
        self.raise_()
        self._timer.start(max(1000, duration_ms))

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt 回调
        self._timer.stop()
        super().closeEvent(event)


class NameTag(QWidget):
    """桌宠头顶的名字标签（可选显示）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.NoFocus)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 2, 6, 2)
        self.label = QLabel("Stone")
        self.label.setStyleSheet(
            "color: #2b2f36; background: rgba(255,255,255,210);"
            " border: 1px solid #cbd1d8; border-radius: 8px;"
            " padding: 2px 8px; font-size: 11px;"
        )
        layout.addWidget(self.label)

    def set_text(self, text: str) -> None:
        if self.label.text() != text:
            self.label.setText(text)
            self.adjustSize()

    def follow(self, global_x: float, global_y: float) -> None:
        """放到桌宠窗口顶部上方。"""
        x = int(global_x + self.parentWidget().width() / 2 - self.width() / 2) \
            if self.parentWidget() else int(global_x)
        y = int(global_y - self.height() - 2)
        self.move(x, y)
