"""桌面宠物的实用功能核心逻辑（不依赖 Qt）。

包含：
- CountdownTimer：基于单调时钟的倒计时，不怕程序卡顿或系统改时间；
- 提醒 / 备忘录 / 待办的小工具函数，数据都走 DataStore 持久化。
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import Any, Dict, List

from .data_store import DataStore

_PRESETS = (5, 10, 25, 45, 60)


class CountdownTimer:
    """倒计时器。

    不用「定时器每 tick 减 1」，那种做法在程序卡顿 / 系统休眠后会走慢。
    这里只记录结束时刻（monotonic 时钟），剩余时间永远现算，误差只在显示刷新粒度内。
    """

    def __init__(self, minutes: int = 25, seconds: int = 0) -> None:
        self.total_seconds = 0
        self.running = False
        self._left = 0.0
        self._deadline = 0.0
        self.set_duration(minutes, seconds)

    def set_duration(self, minutes: int, seconds: int = 0) -> None:
        total = max(1, int(minutes) * 60 + int(seconds))
        self.total_seconds = total
        self._left = float(total)
        self.running = False

    @property
    def remaining(self) -> int:
        """剩余整秒（向上取整，显示更直观）。"""
        if not self.running:
            return max(0, int(self._left + 0.999))
        return max(0, int(max(0.0, self._deadline - time.monotonic()) + 0.999))

    @property
    def finished(self) -> bool:
        return (not self.running) and self._left <= 0

    def start(self) -> None:
        if self.running:
            return
        if self._left <= 0:
            self._left = float(self.total_seconds)
        self._deadline = time.monotonic() + self._left
        self.running = True

    def pause(self) -> None:
        if not self.running:
            return
        self._left = max(0.0, self._deadline - time.monotonic())
        self.running = False

    def reset(self) -> None:
        self.running = False
        self._left = float(self.total_seconds)

    def tick(self) -> bool:
        """检查是否到点；返回 True 表示这一次调用刚刚结束。"""
        if not self.running:
            return False
        if time.monotonic() >= self._deadline:
            self.running = False
            self._left = 0.0
            return True
        return False

    @staticmethod
    def format(seconds: int) -> str:
        seconds = max(0, int(seconds))
        return f"{seconds // 60:02d}:{seconds % 60:02d}"


def presets(store: DataStore) -> List[int]:
    values = store.get("timer.presets", _PRESETS)
    if not isinstance(values, list):
        values = list(_PRESETS)
    result = []
    for value in values:
        try:
            minutes = int(value)
            if 1 <= minutes <= 1440:
                result.append(minutes)
        except (TypeError, ValueError):
            continue
    return result or list(_PRESETS)


def save_presets(store: DataStore, values: List[int]) -> None:
    store.set("timer.presets", [int(v) for v in values if 1 <= int(v) <= 1440])


# ------------------------------ 提醒 ------------------------------
def parse_due(text: str) -> datetime | None:
    """从 'YYYY-MM-DD' + 'HH:MM' 组装时间。"""
    try:
        return datetime.strptime(f"{text[:10]} {text[11:16]}", "%Y-%m-%d %H:%M")
    except Exception:  # noqa: BLE001
        return None


def due_reminders(store: DataStore) -> List[Dict[str, Any]]:
    """返回到点且未完成的提醒。"""
    now = datetime.now()
    result = []
    for item in store.items("reminders"):
        if item.get("done"):
            continue
        due = parse_due(str(item.get("due", "")))
        if due is not None and due <= now:
            result.append(item)
    return result


def snooze(store: DataStore, item_id: str, minutes: int = 5) -> bool:
    due = (datetime.now() + timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M")
    return store.update("reminders", item_id, {"due": due, "snoozed": True})


def complete_reminder(store: DataStore, item_id: str) -> bool:
    ok = store.update("reminders", item_id, {"done": True})
    if ok:
        item = next((i for i in store.items("reminders") if i.get("id") == item_id), {})
        store.add_history("reminder", f"完成：{item.get('text', '')}")
    return ok


# ------------------------------ 待办 ------------------------------
def complete_todo(store: DataStore, item_id: str) -> bool:
    ok = store.update("todos", item_id, {"done": True})
    if ok:
        item = next((i for i in store.items("todos") if i.get("id") == item_id), {})
        store.add_history("todo", f"完成：{item.get('text', '')}")
    return ok
