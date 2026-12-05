"""设置窗口。

用表单收集常用参数，点「确定」后写回配置文件并通知主窗口热更新。
字段与 config/settings.json 一一对应，改动这里记得同步 DEFAULT_CONFIG。
"""

from __future__ import annotations

from typing import Any, Callable, Dict

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from utils.config_manager import ConfigManager


class SettingsDialog(QDialog):
    """Stone 的设置对话框。"""

    # 配置被修改并保存后发出，主窗口据此热更新
    settings_changed = Signal()

    def __init__(self, config: ConfigManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.config = config
        self.setWindowTitle("Stone 设置")
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.setMinimumWidth(380)

        # 字段名 → (控件, 读取函数, 写入函数)
        self._binders: Dict[str, Dict[str, Callable[[], Any]]] = {}

        layout = QVBoxLayout(self)

        # ---- 外观与动画 ----
        appearance = QGroupBox("外观与动画")
        form = QFormLayout(appearance)
        form.addRow("身体宽度", self._spin("pet.width", 60, 320, 1, " px"))
        form.addRow("身体高度", self._spin("pet.height", 45, 240, 1, " px"))
        form.addRow("动画帧率", self._spin("display.fps", 10, 60, 1, " FPS"))
        form.addRow(self._check("display.show_shadow", "显示脚下阴影"))
        form.addRow(self._check("display.click_through", "身体以外的区域不拦截鼠标（点击穿透）"))
        form.addRow("所在显示器", self._screen_combo())
        layout.addWidget(appearance)

        # ---- 运动 ----
        motion = QGroupBox("运动")
        form = QFormLayout(motion)
        form.addRow("行走速度", self._spin("pet.walk_speed", 20, 400, 5, " px/s"))
        form.addRow("跳跃力度", self._spin("pet.jump_speed", 300, 1600, 10, " px/s"))
        form.addRow("重力", self._spin("pet.gravity", 500, 5000, 50, " px/s²"))
        layout.addWidget(motion)

        # ---- 行为 ----
        behavior = QGroupBox("自主行为")
        form = QFormLayout(behavior)
        form.addRow("行走概率", self._percent("behavior.walk_probability"))
        form.addRow("原地跳跃概率", self._percent("behavior.jump_probability"))
        form.addRow("闲置多久后入睡", self._spin("behavior.sleep_after", 5, 3600, 5, " 秒"))
        form.addRow(self._check("behavior.auto_sleep", "长时间不动时自动入睡"))
        layout.addWidget(behavior)

        note = QLabel("修改后立即生效，并自动保存到 config/settings.json。")
        note.setWordWrap(True)
        layout.addWidget(note)

        buttons = QDialogButtonBox()
        reset_button = buttons.addButton("恢复默认", QDialogButtonBox.ResetRole)
        buttons.addButton(QDialogButtonBox.Ok).setText("确定")
        buttons.addButton(QDialogButtonBox.Cancel).setText("取消")
        reset_button.clicked.connect(self._on_reset)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._load_values()

    # ------------------------------ 控件工厂 ------------------------------
    def _register(self, key: str, widget: QWidget, getter, setter) -> QWidget:
        self._binders[key] = {"widget": widget, "get": getter, "set": setter}
        return widget

    def _spin(self, key: str, low: int, high: int, step: int, suffix: str) -> QSpinBox:
        box = QSpinBox()
        box.setRange(low, high)
        box.setSingleStep(step)
        box.setSuffix(suffix)
        return self._register(key, box, box.value, box.setValue)  # type: ignore[return-value]

    def _percent(self, key: str) -> QSpinBox:
        """0~1 的概率用百分比显示。"""
        box = QSpinBox()
        box.setRange(0, 100)
        box.setSingleStep(5)
        box.setSuffix(" %")
        return self._register(  # type: ignore[return-value]
            key,
            box,
            lambda: box.value() / 100.0,
            lambda value: box.setValue(int(round(float(value) * 100))),
        )

    def _check(self, key: str, text: str) -> QCheckBox:
        box = QCheckBox(text)
        return self._register(key, box, box.isChecked, box.setChecked)  # type: ignore[return-value]

    def _screen_combo(self) -> QComboBox:
        combo = QComboBox()
        combo.addItem("自动（跟随所在屏幕）", -1)
        for index, screen in enumerate(QGuiApplication.screens()):
            geo = screen.geometry()
            combo.addItem(f"屏幕 {index + 1}：{screen.name()} ({geo.width()}×{geo.height()})", index)
        return self._register(  # type: ignore[return-value]
            "display.screen", combo, lambda: combo.currentData(), combo.setCurrentIndex
        )

    # ------------------------------ 读写 ------------------------------
    def _load_values(self) -> None:
        for key, binder in self._binders.items():
            value = self.config.get(key)
            if value is None:
                continue
            if key == "display.screen":
                # 下拉框按 itemData 匹配，匹配不到就退回「自动」
                combo: QComboBox = binder["widget"]  # type: ignore[assignment]
                index = combo.findData(int(value))
                combo.setCurrentIndex(index if index >= 0 else 0)
            else:
                binder["set"](value)

    def _collect(self) -> Dict[str, Any]:
        return {key: binder["get"]() for key, binder in self._binders.items()}

    # ------------------------------ 事件 ------------------------------
    def _on_reset(self) -> None:
        """恢复默认值到界面（点确定后才会保存）。"""
        self.config.reset()
        self._load_values()

    def _on_accept(self) -> None:
        for key, value in self._collect().items():
            self.config.set(key, value)
        self.config.validate()
        self.config.save()
        self.settings_changed.emit()
        self.accept()
