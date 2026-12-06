"""Stone V1.3 设置窗口：侧边栏分页，独立可拖动，保存后立即生效。

页面：基本设置 / Stone 外观 / 动作与行为 / 计时器 / 提醒 / 备忘录 / 待办 / 关于。
保留 V1.0 的「绑定器」写法：每个控件对应一个配置键，点确定统一写回。
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.autostart import MODE_PORTABLE, AutostartManager
from utils.config_manager import ConfigManager

VERSION = "1.4.0"
BASE_W, BASE_H = 140, 100
SIZE_PRESETS = (50, 75, 100, 125, 150)


class SettingsDialog(QDialog):
    """设置对话框。settings_changed 发出后主窗口热更新配置。"""

    settings_changed = Signal()
    open_tool = Signal(str)   # timer / reminder / memo / todo

    def __init__(
        self,
        config: ConfigManager,
        parent: QWidget | None = None,
        on_backup: Optional[Callable[[], None]] = None,
        on_restore: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.on_backup = on_backup
        self.on_restore = on_restore
        self._autostart = AutostartManager()
        self.setWindowTitle(f"Stone {VERSION} 设置")
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.resize(620, 480)
        self.setMinimumWidth(560)

        self._binders: Dict[str, Dict[str, Callable[[], Any]]] = {}
        self._pages: list[QWidget] = []

        outer = QVBoxLayout(self)
        top = QHBoxLayout()
        self.nav = QListWidget()
        self.nav.setMaximumWidth(150)
        self.nav.setStyleSheet(
            "QListWidget { background: #f4f6f8; border: none; font-size: 13px; }"
            "QListWidget::item { padding: 8px 10px; color: #2b2f36; }"
            "QListWidget::item:selected { background: #ffffff; color: #111; "
            "border-left: 3px solid #2b2f36; }"
        )
        self.stack = QStackedWidget()
        top.addWidget(self.nav)
        top.addWidget(self.stack, 1)
        outer.addLayout(top, 1)

        self._make_pages()
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)

        footer = QVBoxLayout()
        buttons = QDialogButtonBox()
        reset = buttons.addButton("恢复默认", QDialogButtonBox.ResetRole)
        buttons.addButton(QDialogButtonBox.Ok).setText("保存并关闭")
        buttons.addButton(QDialogButtonBox.Cancel).setText("取消")
        reset.clicked.connect(self._on_reset)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        footer.addWidget(buttons)
        outer.addLayout(footer)

        self._load_values()

    # ------------------------------ 页面 ------------------------------
    def _page(self, title: str) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        label = QLabel(title)
        label.setStyleSheet("font-size: 17px; font-weight: 600; color: #24292f;")
        layout.addWidget(label)
        self.stack.addWidget(page)
        self.nav.addItem(title)
        self._pages.append(page)
        return page

    def _form(self, page: QWidget) -> QFormLayout:
        form = QFormLayout()
        page.layout().addLayout(form)
        return form

    def _make_pages(self) -> None:
        # ---- 基本设置 ----
        page = self._page("基本设置")
        form = self._form(page)
        form.addRow("动画帧率", self._spin("display.fps", 10, 60, 1, " FPS"))
        form.addRow("所在显示器", self._screen_combo())
        form.addRow(self._check("display.show_shadow", "显示脚下阴影"))
        form.addRow(self._check("display.click_through", "身体以外区域鼠标穿透"))
        form.addRow(self._check("display.always_on_top", "始终置顶"))
        form.addRow(self._check("display.mouse_interaction", "响应鼠标互动"))
        form.addRow(self._check("display.show_name", "在桌宠上方显示名字"))
        form.addRow(self._check("display.show_bubble", "显示提醒 / 计时气泡"))

        # 开机自启动：立即生效，状态一律读系统实际值，因此不走配置绑定器
        self.autostart_check = QCheckBox("开机自启动（登录 Windows 后自动运行）")
        self.autostart_check.toggled.connect(self._on_autostart_toggled)
        form.addRow(self.autostart_check)
        self.autostart_note = QLabel()
        self.autostart_note.setWordWrap(True)
        self.autostart_note.setStyleSheet("color: #57606a; font-size: 12px;")
        page.layout().addWidget(self.autostart_note)

        # ---- Stone 外观 ----
        page = self._page("Stone 外观")
        form = self._form(page)
        self.name_edit = QLineEdit()
        self._register(
            "pet.name", self.name_edit,
            self.name_edit.text, self.name_edit.setText,
        )
        form.addRow("名字", self.name_edit)

        self.size_combo = QComboBox()
        for percent in SIZE_PRESETS:
            self.size_combo.addItem(f"{percent}%", percent)
        self.size_combo.addItem("自定义", 0)
        self.size_combo.currentIndexChanged.connect(self._on_size_preset)
        form.addRow("大小预设", self.size_combo)
        form.addRow("身体宽度", self._spin("pet.width", 60, 320, 1, " px"))
        form.addRow("身体高度", self._spin("pet.height", 45, 240, 1, " px"))
        form.addRow("动画速度", self._spin("animation.speed", 25, 300, 5, " %", scale=100.0))
        form.addRow(self._check("animation.effects", "显示特效（星星 / 汗滴 / zzz）"))

        # ---- 动作与行为 ----
        page = self._page("动作与行为")
        form = self._form(page)
        form.addRow(self._check("behavior.auto_move", "自动移动"))
        form.addRow(self._check("behavior.auto_jump", "自动跳跃"))
        form.addRow(self._check("behavior.random_actions", "随机小动作（眨眼 / 换表情）"))
        form.addRow(self._check("behavior.auto_sleep", "自动入睡"))
        form.addRow("行走速度", self._spin("pet.walk_speed", 20, 400, 5, " px/s"))
        form.addRow("跳跃力度", self._spin("pet.jump_speed", 300, 1600, 10, " px/s"))
        form.addRow("行走概率", self._percent("behavior.walk_probability"))
        form.addRow("跳跃概率", self._percent("behavior.jump_probability"))
        form.addRow("待机最短", self._spin("behavior.idle_min", 1, 60, 1, " 秒"))
        form.addRow("待机最长", self._spin("behavior.idle_max", 1, 120, 1, " 秒"))
        form.addRow("多久后入睡", self._spin("behavior.sleep_after", 5, 3600, 5, " 秒"))

        # ---- 计时器 ----
        page = self._page("计时器")
        form = self._form(page)
        form.addRow(self._check("features.timer", "启用计时器"))
        form.addRow(self._check("features.pomodoro", "启用番茄钟"))
        note = QLabel("计时器使用单调时钟，程序卡顿或系统改时间都不会走慢。\n"
                      "到点后 Stone 会弹气泡提醒。")
        note.setWordWrap(True)
        page.layout().addWidget(note)
        self._tool_button(page, "打开计时器窗口", "timer")

        # ---- 提醒 ----
        page = self._page("提醒管理")
        form = self._form(page)
        form.addRow(self._check("features.reminder", "启用提醒"))
        self._tool_button(page, "管理提醒", "reminder")

        # ---- 备忘录 ----
        page = self._page("备忘录")
        form = self._form(page)
        form.addRow(self._check("features.memo", "启用备忘录"))
        self._tool_button(page, "打开备忘录", "memo")

        # ---- 待办事项 ----
        page = self._page("待办事项")
        form = self._form(page)
        form.addRow(self._check("features.todo", "启用待办事项"))
        self._tool_button(page, "打开待办事项", "todo")

        # ---- 关于 ----
        page = self._page("关于软件")
        about = QLabel(
            f"Stone 桌面宠物  V{VERSION}\n\n"
            "一只可以陪伴你，也能帮你管理日常时间的小石头。\n\n"
            "白色身体、黑色手绘轮廓、三条内部纹理线、两颗黑点眼睛、ω 嘴。\n"
            "八种逐帧动画与物理系统同步。\n\n"
            "开源地址：github.com/liukexin2/stone-desktop-pet"
        )
        about.setWordWrap(True)
        page.layout().addWidget(about)
        backup_row = QHBoxLayout()
        backup_button = QPushButton("备份用户数据")
        restore_button = QPushButton("恢复用户数据")
        if self.on_backup:
            backup_button.clicked.connect(self.on_backup)
        if self.on_restore:
            restore_button.clicked.connect(self.on_restore)
        backup_row.addWidget(backup_button)
        backup_row.addWidget(restore_button)
        backup_row.addStretch(1)
        page.layout().addLayout(backup_row)

    def _tool_button(self, page: QWidget, text: str, tool: str) -> None:
        button = QPushButton(text)
        button.clicked.connect(lambda: self.open_tool.emit(tool))
        page.layout().addWidget(button)

    # ------------------------------ 控件工厂 ------------------------------
    def _register(self, key: str, widget: QWidget, getter, setter) -> QWidget:
        self._binders[key] = {"widget": widget, "get": getter, "set": setter}
        return widget

    def _spin(
        self, key: str, low: int, high: int, step: int, suffix: str,
        scale: float = 1.0,
    ) -> QSpinBox:
        box = QSpinBox()
        box.setRange(low, high)
        box.setSingleStep(step)
        box.setSuffix(suffix)
        if scale == 1.0:
            getter, setter = box.value, box.setValue  # type: ignore[assignment]
        else:
            getter = lambda: box.value() / scale  # noqa: E731
            setter = lambda value: box.setValue(int(round(float(value) * scale)))  # noqa: E731
        return self._register(key, box, getter, setter)  # type: ignore[return-value]

    def _percent(self, key: str) -> QSpinBox:
        box = QSpinBox()
        box.setRange(0, 100)
        box.setSingleStep(5)
        box.setSuffix(" %")
        return self._register(  # type: ignore[return-value]
            key, box,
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

    def _on_size_preset(self) -> None:
        percent = self.size_combo.currentData()
        if not percent:
            return  # 自定义：让用户自己填宽高
        self._binders["pet.width"]["set"](int(round(BASE_W * int(percent) / 100)))
        self._binders["pet.height"]["set"](int(round(BASE_H * int(percent) / 100)))

    # ------------------------------ 读写 ------------------------------
    def _load_values(self) -> None:
        for key, binder in self._binders.items():
            value = self.config.get(key)
            if value is None:
                continue
            if key == "display.screen":
                combo: QComboBox = binder["widget"]  # type: ignore[assignment]
                index = combo.findData(int(value))
                combo.setCurrentIndex(index if index >= 0 else 0)
            else:
                binder["set"](value)

        width = int(self.config.get("pet.width", BASE_W))
        height = int(self.config.get("pet.height", BASE_H))
        ratio = width / BASE_W if BASE_W else 1.0
        hratio = height / BASE_H if BASE_H else 1.0
        percent = int(round(ratio * 100))
        index = self.size_combo.findData(percent if abs(ratio - hratio) < 0.02 else 0)
        self.size_combo.setCurrentIndex(max(0, index))

        self._refresh_autostart()

    # ------------------------------ 开机自启动 ------------------------------
    def _refresh_autostart(self) -> None:
        """开关状态一律读系统实际值，保证与系统一致（不缓存到配置）。"""
        if not hasattr(self, "autostart_check"):
            return
        status = self._autostart.status()
        self.autostart_check.blockSignals(True)
        self.autostart_check.setChecked(status.enabled)
        self.autostart_check.setEnabled(status.supported)
        self.autostart_check.blockSignals(False)
        if not status.supported:
            self.autostart_note.setText("当前环境不支持开机自启动。")
        elif status.mode == MODE_PORTABLE:
            self.autostart_note.setText(
                "便携模式：登录时自动识别 U 盘里的 Stone，登录后才插入 U 盘也会自动启动；"
                "不写死盘符，也不需要把程序复制到电脑本地。"
            )
        else:
            self.autostart_note.setText(
                "本地安装模式：登录 Windows 后自动启动；更新程序或移动安装目录后会自动修正路径。"
            )

    def _on_autostart_toggled(self, checked: bool) -> None:
        status = self._autostart.enable() if checked else self._autostart.disable()
        if status.enabled != checked:
            QMessageBox.warning(
                self,
                "开机自启动",
                f"{status.detail}\n\n开关已恢复为系统实际状态。",
            )
        self._refresh_autostart()

    def _on_reset(self) -> None:
        self.config.reset()
        self._load_values()

    def _on_accept(self) -> None:
        for key, binder in self._binders.items():
            self.config.set(key, binder["get"]())
        name = str(self.config.get("pet.name", "")).strip() or "Stone"
        self.config.set("pet.name", name)
        self.config.validate()
        self.config.save()
        self.settings_changed.emit()
        self.accept()
