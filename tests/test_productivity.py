"""V1.3 实用功能与数据持久化测试（不依赖 Qt）。"""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from core.data_store import DataStore, default_data_dir
from core.productivity import (
    CountdownTimer,
    complete_reminder,
    complete_todo,
    due_reminders,
    parse_due,
    presets,
    save_presets,
    snooze,
)
from utils.config_manager import DEFAULT_CONFIG


@pytest.fixture
def store(tmp_path: Path) -> DataStore:
    return DataStore(tmp_path / "data")


# ------------------------------ 持久化 ------------------------------
def test_data_file_created(store: DataStore) -> None:
    assert store.path.exists()
    data = json.loads(store.path.read_text(encoding="utf-8"))
    assert data["schema"] == 1
    assert data["timer"]["presets"] == [5, 10, 25, 45, 60]


def test_add_update_remove_persist(store: DataStore) -> None:
    item = store.add("memos", {"title": "第一", "body": "内容"})
    assert item["id"]
    store.update("memos", item["id"], {"title": "改名"})
    reloaded = DataStore(store.data_dir)
    assert reloaded.items("memos")[0]["title"] == "改名"
    assert reloaded.remove("memos", item["id"])
    assert DataStore(store.data_dir).items("memos") == []


def test_no_data_leaked_to_repo_when_env_set(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("STONE_DATA_DIR", str(tmp_path / "portable" / "data"))
    assert default_data_dir() == tmp_path / "portable" / "data"


def test_corrupted_data_recovers(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "stone_data.json").write_text("{ 坏掉的 json", encoding="utf-8")
    store = DataStore(data_dir)
    assert store.items("todos") == []
    assert (data_dir / "stone_data.json.broken").exists()
    assert json.loads((data_dir / "stone_data.json").read_text(encoding="utf-8"))


def test_backup_and_restore(store: DataStore, tmp_path: Path) -> None:
    store.add("todos", {"text": "要保留的任务"})
    backup = store.backup(tmp_path / "backups")
    assert backup.exists()
    store.remove("todos", store.items("todos")[0]["id"])
    assert store.items("todos") == []
    assert store.restore(backup)
    assert DataStore(store.data_dir).items("todos")[0]["text"] == "要保留的任务"


def test_atomic_save_leaves_no_tmp(store: DataStore) -> None:
    store.add("memos", {"title": "x"})
    assert not (store.data_dir / "stone_data.json.tmp").exists()


# ------------------------------ 倒计时 ------------------------------
def test_timer_uses_wall_time_not_tick_count() -> None:
    timer = CountdownTimer(0, 1)
    timer.start()
    time.sleep(1.15)
    # 不调用 tick 之外的任何推进；剩余时间也应该自己走到 0
    assert timer.remaining == 0
    assert timer.tick() is True
    assert timer.finished


def test_timer_pause_resume_reset() -> None:
    timer = CountdownTimer(1, 0)
    timer.start()
    time.sleep(0.15)
    timer.pause()
    remaining = timer.remaining
    time.sleep(0.2)
    assert timer.remaining == remaining  # 暂停后不再流逝
    timer.start()
    time.sleep(1.1)   # remaining 是向上取整的秒数，至少跨过 1 秒才能看出变化
    assert timer.remaining < remaining
    timer.reset()
    assert timer.remaining == 60
    assert not timer.running


def test_timer_format() -> None:
    assert CountdownTimer.format(0) == "00:00"
    assert CountdownTimer.format(61) == "01:01"
    assert CountdownTimer.format(3600) == "60:00"


def test_presets_roundtrip(store: DataStore) -> None:
    assert presets(store) == [5, 10, 25, 45, 60]
    save_presets(store, [3, 15, 999999])
    assert presets(store) == [3, 15]


# ------------------------------ 提醒 / 待办 ------------------------------
def test_due_reminders(store: DataStore) -> None:
    past = (datetime.now() - timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M")
    future = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
    store.add("reminders", {"text": "过期", "due": past, "done": False})
    store.add("reminders", {"text": "未来", "due": future, "done": False})
    store.add("reminders", {"text": "完成", "due": past, "done": True})
    due = due_reminders(store)
    assert len(due) == 1
    assert due[0]["text"] == "过期"


def test_snooze_and_complete_reminder(store: DataStore) -> None:
    item = store.add("reminders", {
        "text": "作业", "due": "2020-01-01 08:00", "done": False,
    })
    assert snooze(store, item["id"], 5)
    assert due_reminders(store) == []
    assert complete_reminder(store, item["id"])
    assert store.items("reminders")[0]["done"] is True
    assert store.items("history")


def test_complete_todo_writes_history(store: DataStore) -> None:
    item = store.add("todos", {"text": "买牛奶", "done": False})
    assert complete_todo(store, item["id"])
    assert store.items("todos")[0]["done"] is True
    assert "买牛奶" in store.items("history")[0]["text"]


def test_parse_due() -> None:
    assert parse_due("2026-12-06 20:30") == datetime(2026, 12, 6, 20, 30)
    assert parse_due("乱写") is None


# ------------------------------ 配置 ------------------------------
def test_v13_config_defaults() -> None:
    assert DEFAULT_CONFIG["version"] == 2
    assert DEFAULT_CONFIG["pet"]["name"] == "Stone"
    assert DEFAULT_CONFIG["display"]["show_bubble"] is True
    assert DEFAULT_CONFIG["display"]["always_on_top"] is True
    assert set(DEFAULT_CONFIG["features"]) == {
        "timer", "reminder", "memo", "todo", "pomodoro",
    }
    assert DEFAULT_CONFIG["animation"]["speed"] == 1.0


def test_v13_defaults_survive_old_config(tmp_path: Path) -> None:
    """老版本配置文件缺少新字段时，必须自动补齐。"""
    from utils.config_manager import ConfigManager

    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"version": 1, "pet": {"width": 150}}), encoding="utf-8")
    config = ConfigManager(path)
    config.load()
    assert config.get("pet.name") == "Stone"
    assert config.get("features.timer") is True
    assert config.get("pet.width") == 150
