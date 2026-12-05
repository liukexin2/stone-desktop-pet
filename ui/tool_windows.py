"""V1.3 实用功能的独立小窗口：计时器 / 提醒 / 备忘录 / 待办。

这些窗口都是普通 QDialog（有系统标题栏，拖动 / 最小化 / 关闭由系统处理），
不会把功能塞进桌宠本体。到点时由桌宠弹气泡提醒。
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from PySide6.QtCore import QDate, QTime, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from core.data_store import DataStore
from core.productivity import (
    CountdownTimer,
    complete_reminder,
    complete_todo,
    parse_due,
    presets,
    snooze,
)


class _BaseDialog(QDialog):
    """统一的小窗口样式，风格跟 Stone 的简洁白色一致。"""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.setMinimumWidth(380)
        self.setStyleSheet(
            "QDialog { background: #fafbfc; }"
            "QLabel { color: #2b2f36; font-size: 12px; }"
            "QPushButton { padding: 5px 10px; }"
            "QListWidget, QPlainTextEdit, QLineEdit, QComboBox, QDateEdit, QTimeEdit {"
            "  background: white; border: 1px solid #d6dbe2; border-radius: 4px;"
            "  padding: 4px; color: #2b2f36; }"
        )


# ---------------------------------------------------------------- 计时器
class TimerWindow(_BaseDialog):
    """倒计时窗口。时间由单调时钟计算，卡顿不会走慢。"""

    finished = Signal(str)   # 结束时把时长文字发给桌宠显示气泡

    def __init__(
        self,
        store: DataStore,
        timer: CountdownTimer | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("计时器", parent)
        self.store = store
        # 共享主窗口的计时器：关掉这个窗口后倒计时仍在跑，到点由 Stone 弹气泡
        self.timer = timer or CountdownTimer(int(store.get("timer.last_minutes", 25)))

        self.time_label = QLabel(CountdownTimer.format(self.timer.remaining))
        self.time_label.setAlignment(Qt.AlignCenter)
        self.time_label.setStyleSheet(
            "font-size: 40px; font-weight: 600; color: #24292f; padding: 10px;"
        )

        self.preset_combo = QComboBox()
        for minutes in presets(store):
            self.preset_combo.addItem(f"{minutes} 分钟", minutes)
        self.preset_combo.setCurrentIndex(
            max(0, self.preset_combo.findData(int(store.get("timer.last_minutes", 25))))
        )
        self.preset_combo.currentIndexChanged.connect(self._on_preset)

        self.custom_spin = QComboBox()
        for minutes in (1, 2, 3, 15, 20, 30, 35, 50, 90):
            self.custom_spin.addItem(f"{minutes} 分钟", minutes)
        self.custom_spin.setCurrentIndex(-1)
        self.custom_spin.currentIndexChanged.connect(self._on_custom)

        self.start_button = QPushButton("开始")
        self.pause_button = QPushButton("暂停")
        self.pause_button.setEnabled(False)
        self.reset_button = QPushButton("重置")
        self.start_button.clicked.connect(self._on_start)
        self.pause_button.clicked.connect(self._on_pause)
        self.reset_button.clicked.connect(self._on_reset)

        buttons = QHBoxLayout()
        buttons.addWidget(self.start_button)
        buttons.addWidget(self.pause_button)
        buttons.addWidget(self.reset_button)

        layout = QVBoxLayout(self)
        layout.addWidget(self.time_label)
        layout.addWidget(QLabel("常用时长："))
        layout.addWidget(self.preset_combo)
        layout.addWidget(QLabel("其他时长："))
        layout.addWidget(self.custom_spin)
        layout.addLayout(buttons)

        self._tick = QTimer(self)
        self._tick.setInterval(200)
        self._tick.timeout.connect(self._on_tick)

    def _refresh(self) -> None:
        self.time_label.setText(CountdownTimer.format(self.timer.remaining))
        self.start_button.setText("重新开始" if self.timer.finished else "开始")
        self.pause_button.setEnabled(self.timer.running)
        self.pause_button.setText("暂停")

    def _on_preset(self) -> None:
        minutes = self.preset_combo.currentData()
        if minutes is None:
            return
        self.timer.set_duration(int(minutes))
        self.store.set("timer.last_minutes", int(minutes))
        self._refresh()

    def _on_custom(self) -> None:
        minutes = self.custom_spin.currentData()
        if minutes is None:
            return
        self.timer.set_duration(int(minutes))
        self.store.set("timer.last_minutes", int(minutes))
        self.preset_combo.setCurrentIndex(-1)
        self._refresh()

    def _on_start(self) -> None:
        self.timer.start()
        self._tick.start()
        self._refresh()

    def _on_pause(self) -> None:
        self.timer.pause()
        self._tick.stop()
        self.pause_button.setEnabled(False)
        self._refresh()

    def _on_reset(self) -> None:
        self.timer.reset()
        self._tick.stop()
        self._refresh()

    def _on_tick(self) -> None:
        # 到点判定由主窗口统一做（窗口关掉后也要继续提醒），这里只刷新显示
        if not self.timer.running:
            self._tick.stop()
        self._refresh()


# ---------------------------------------------------------------- 提醒
class ReminderWindow(_BaseDialog):
    """提醒的增删改查，数据存进 DataStore，关掉程序也不会丢。"""

    def __init__(self, store: DataStore, parent: QWidget | None = None) -> None:
        super().__init__("提醒", parent)
        self.store = store
        self.selected: Optional[str] = None

        self.list = QListWidget()
        self.list.currentItemChanged.connect(self._on_select)

        self.text = QLineEdit()
        self.text.setPlaceholderText("要提醒自己做什么？")
        self.date = QDateEdit()
        self.date.setCalendarPopup(True)
        self.date.setDate(QDate.currentDate())
        self.time = QTimeEdit()
        self.time.setDisplayFormat("HH:mm")
        self.time.setTime(QTime.currentTime())

        form = QHBoxLayout()
        form.addWidget(self.text)
        form.addWidget(self.date)
        form.addWidget(self.time)

        add_button = QPushButton("添加")
        edit_button = QPushButton("修改")
        done_button = QPushButton("标记完成")
        later_button = QPushButton("稍后 5 分钟")
        delete_button = QPushButton("删除")
        add_button.clicked.connect(self._on_add)
        edit_button.clicked.connect(self._on_edit)
        done_button.clicked.connect(self._on_done)
        later_button.clicked.connect(self._on_later)
        delete_button.clicked.connect(self._on_delete)

        buttons = QHBoxLayout()
        for button in (add_button, edit_button, done_button, later_button, delete_button):
            buttons.addWidget(button)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("提醒内容 / 日期 / 时间："))
        layout.addLayout(form)
        layout.addLayout(buttons)
        layout.addWidget(self.list)
        self._refresh()

    def _due_text(self) -> str:
        return f"{self.date.date().toString('yyyy-MM-dd')} {self.time.time().toString('HH:mm')}"

    def _refresh(self) -> None:
        self.list.clear()
        for item in sorted(
            self.store.items("reminders"),
            key=lambda r: (bool(r.get("done")), str(r.get("due", ""))),
        ):
            due = str(item.get("due", ""))
            mark = "✓ " if item.get("done") else "  "
            label = f"{mark}{item.get('text', '')}  —  {due}"
            row = QListWidgetItem(label)
            row.setData(Qt.UserRole, item.get("id"))
            if item.get("done"):
                row.setForeground(Qt.gray)
            self.list.addItem(row)

    def _on_select(self, current, _previous) -> None:
        if current is None:
            self.selected = None
            return
        self.selected = str(current.data(Qt.UserRole))
        item = next(
            (i for i in self.store.items("reminders") if i.get("id") == self.selected),
            None,
        )
        if not item:
            return
        self.text.setText(str(item.get("text", "")))
        due = parse_due(str(item.get("due", "")))
        if due:
            self.date.setDate(QDate.fromString(due.strftime("%Y-%m-%d"), "yyyy-MM-dd"))
            self.time.setTime(QTime.fromString(due.strftime("%H:%M"), "HH:mm"))

    def _on_add(self) -> None:
        text = self.text.text().strip()
        if not text:
            QMessageBox.warning(self, "提醒", "请先写点内容。")
            return
        self.store.add("reminders", {
            "text": text,
            "due": self._due_text(),
            "done": False,
            "created": datetime.now().isoformat(timespec="seconds"),
        })
        self.text.clear()
        self._refresh()

    def _on_edit(self) -> None:
        if not self.selected:
            return
        self.store.update("reminders", self.selected, {
            "text": self.text.text().strip(),
            "due": self._due_text(),
        })
        self._refresh()

    def _on_done(self) -> None:
        if self.selected:
            complete_reminder(self.store, self.selected)
            self._refresh()

    def _on_later(self) -> None:
        if self.selected:
            snooze(self.store, self.selected, 5)
            self._refresh()

    def _on_delete(self) -> None:
        if self.selected:
            self.store.remove("reminders", self.selected)
            self._refresh()


# ---------------------------------------------------------------- 备忘录
class MemoWindow(_BaseDialog):
    """多条备忘录，输入后 0.8 秒自动保存。"""

    def __init__(self, store: DataStore, parent: QWidget | None = None) -> None:
        super().__init__("备忘录", parent)
        self.store = store
        self.selected: Optional[str] = None
        self._loading = False

        self.list = QListWidget()
        self.list.currentItemChanged.connect(self._on_select)
        self.title = QLineEdit()
        self.title.setPlaceholderText("标题")
        self.body = QPlainTextEdit()
        self.body.setPlaceholderText("写点什么吧，会自动保存。")

        new_button = QPushButton("新建")
        delete_button = QPushButton("删除")
        new_button.clicked.connect(self._on_new)
        delete_button.clicked.connect(self._on_delete)
        buttons = QHBoxLayout()
        buttons.addWidget(new_button)
        buttons.addStretch(1)
        buttons.addWidget(delete_button)

        layout = QVBoxLayout(self)
        layout.addLayout(buttons)
        layout.addWidget(self.list)
        layout.addWidget(self.title)
        layout.addWidget(self.body)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(800)
        self._save_timer.timeout.connect(self._save_current)
        self.title.textChanged.connect(self._on_changed)
        self.body.textChanged.connect(self._on_changed)
        self._refresh()

    def _refresh(self, keep: Optional[str] = None) -> None:
        self._loading = True
        self.list.clear()
        for item in self.store.items("memos"):
            row = QListWidgetItem(str(item.get("title")) or "（无标题）")
            row.setData(Qt.UserRole, item.get("id"))
            self.list.addItem(row)
        self._loading = False
        if keep:
            for i in range(self.list.count()):
                if self.list.item(i).data(Qt.UserRole) == keep:
                    self.list.setCurrentRow(i)
                    return
        if self.list.count():
            self.list.setCurrentRow(0)
        else:
            self.selected = None
            self.title.clear()
            self.body.clear()

    def _on_select(self, current, _previous) -> None:
        if self._loading or current is None:
            return
        self._save_current()
        self.selected = str(current.data(Qt.UserRole))
        item = next((i for i in self.store.items("memos") if i.get("id") == self.selected), None)
        if not item:
            return
        self._loading = True
        self.title.setText(str(item.get("title", "")))
        self.body.setPlainText(str(item.get("body", "")))
        self._loading = False

    def _on_changed(self) -> None:
        if not self._loading:
            self._save_timer.start()

    def _save_current(self) -> None:
        if not self.selected or self._loading:
            return
        self.store.update("memos", self.selected, {
            "title": self.title.text().strip(),
            "body": self.body.toPlainText(),
            "updated": datetime.now().isoformat(timespec="seconds"),
        })
        self._refresh(keep=self.selected)

    def _on_new(self) -> None:
        self._save_current()
        item = self.store.add("memos", {
            "title": "新备忘录",
            "body": "",
            "updated": datetime.now().isoformat(timespec="seconds"),
        })
        self._refresh(keep=item["id"])
        self.title.setFocus()
        self.title.selectAll()

    def _on_delete(self) -> None:
        if not self.selected:
            return
        self.store.remove("memos", self.selected)
        self._refresh()


# ---------------------------------------------------------------- 待办
class TodoWindow(_BaseDialog):
    """轻量待办：勾选完成，完成时通知桌宠显示开心表情。"""

    todo_completed = Signal(str)

    def __init__(self, store: DataStore, parent: QWidget | None = None) -> None:
        super().__init__("待办事项", parent)
        self.store = store

        self.list = QListWidget()
        self.list.itemChanged.connect(self._on_item_changed)

        self.input = QLineEdit()
        self.input.setPlaceholderText("输入一个新任务，回车添加")
        self.input.returnPressed.connect(self._on_add)
        add_button = QPushButton("添加")
        add_button.clicked.connect(self._on_add)
        edit_button = QPushButton("修改")
        edit_button.clicked.connect(self._on_edit)
        delete_button = QPushButton("删除")
        delete_button.clicked.connect(self._on_delete)

        row = QHBoxLayout()
        row.addWidget(self.input)
        row.addWidget(add_button)
        buttons = QHBoxLayout()
        buttons.addWidget(edit_button)
        buttons.addStretch(1)
        buttons.addWidget(delete_button)

        layout = QVBoxLayout(self)
        layout.addLayout(row)
        layout.addWidget(self.list)
        layout.addLayout(buttons)
        self._refresh()

    def _refresh(self) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for item in sorted(
            self.store.items("todos"), key=lambda t: (bool(t.get("done")), str(t.get("created", "")))
        ):
            row = QListWidgetItem(str(item.get("text", "")))
            row.setFlags(row.flags() | Qt.ItemIsUserCheckable)
            row.setCheckState(Qt.Checked if item.get("done") else Qt.Unchecked)
            row.setData(Qt.UserRole, item.get("id"))
            self.list.addItem(row)
        self.list.blockSignals(False)

    def _on_add(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        self.store.add("todos", {
            "text": text,
            "done": False,
            "created": datetime.now().isoformat(timespec="seconds"),
        })
        self.input.clear()
        self._refresh()

    def _on_item_changed(self, item: QListWidgetItem) -> None:
        item_id = str(item.data(Qt.UserRole))
        done = item.checkState() == Qt.Checked
        todo = next((t for t in self.store.items("todos") if t.get("id") == item_id), None)
        if not todo or bool(todo.get("done")) == done:
            return
        if done:
            complete_todo(self.store, item_id)
            self.todo_completed.emit(str(todo.get("text", "")))
        else:
            self.store.update("todos", item_id, {"done": False})
        self._refresh()

    def _on_edit(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        item_id = str(item.data(Qt.UserRole))
        text, ok = QInputDialog.getText(self, "修改任务", "任务内容：", text=item.text())
        if ok and text.strip():
            self.store.update("todos", item_id, {"text": text.strip()})
            self._refresh()

    def _on_delete(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        self.store.remove("todos", str(item.data(Qt.UserRole)))
        self._refresh()
