"""用户数据持久化：配置以外的计时器预设、提醒、备忘录、待办。

设计要点：

- **便携优先**：数据目录永远相对程序位置（打包后是 exe 所在目录），
  整个文件夹拷到别的电脑 / U 盘后数据跟着走。可用 STONE_DATA_DIR 覆盖。
- **原子写入**：先写临时文件再 os.replace，异常退出不会留下半个 JSON。
- **损坏恢复**：解析失败时把坏文件另存为 `.broken`，然后用默认数据继续运行。
- **不依赖 Qt**：可以在无界面环境里单元测试。
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

DATA_FILE_NAME = "stone_data.json"

DEFAULT_DATA: Dict[str, Any] = {
    "schema": 1,
    "timer": {
        "presets": [5, 10, 25, 45, 60],   # 分钟
        "last_minutes": 25,
    },
    "reminders": [],   # [{id, text, due, done, created, snoozed}]
    "memos": [],       # [{id, title, body, updated}]
    "todos": [],       # [{id, text, done, created}]
    "history": [],     # [{id, kind, text, at}] 最近 50 条完成/提醒记录
}


def default_data_dir() -> Path:
    """返回用户数据目录，便携优先。"""
    env = os.environ.get("STONE_DATA_DIR")
    if env:
        return Path(env)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "data"
    return Path(__file__).resolve().parents[1] / "data"


def _clone_defaults() -> Dict[str, Any]:
    return copy.deepcopy(DEFAULT_DATA)


def _merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """浅层按 key 合并；列表以 override 为准，字典递归补齐缺失字段。"""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = value
    return result


class DataStore:
    """一个 JSON 文件的轻量数据仓库。所有写操作都会立即落盘。"""

    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir else default_data_dir()
        self.path = self.data_dir / DATA_FILE_NAME
        self.last_error = ""
        self.data: Dict[str, Any] = _clone_defaults()
        self._load()

    # ------------------------------ 读写 ------------------------------
    def _load(self) -> None:
        if not self.path.exists():
            self.save()
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("数据文件根节点不是对象")
            self.data = _merge(_clone_defaults(), raw)
        except Exception as exc:  # noqa: BLE001 - 数据坏了也不能阻止程序启动
            self.last_error = str(exc)
            broken = self.path.with_suffix(".json.broken")
            try:
                shutil.copy2(self.path, broken)
            except Exception:  # noqa: BLE001
                pass
            self.data = _clone_defaults()
            self.save()

    def save(self) -> bool:
        """原子写入。返回是否成功。"""
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(tmp, self.path)
            self.last_error = ""
            return True
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc)
            return False

    def get(self, key: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in key.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, key: str, value: Any) -> bool:
        parts = key.split(".")
        node = self.data
        for part in parts[:-1]:
            if part not in node or not isinstance(node[part], dict):
                node[part] = {}
            node = node[part]
        node[parts[-1]] = value
        return self.save()

    # ------------------------------ 列表 CRUD ------------------------------
    def items(self, kind: str) -> List[Dict[str, Any]]:
        value = self.data.get(kind, [])
        return value if isinstance(value, list) else []

    def add(self, kind: str, item: Dict[str, Any]) -> Dict[str, Any]:
        item = dict(item)
        item.setdefault("id", self.new_id())
        items = self.items(kind)
        items.append(item)
        self.data[kind] = items
        self.save()
        return item

    def update(self, kind: str, item_id: str, changes: Dict[str, Any]) -> bool:
        for item in self.items(kind):
            if item.get("id") == item_id:
                item.update(changes)
                return self.save()
        return False

    def remove(self, kind: str, item_id: str) -> bool:
        items = self.items(kind)
        kept = [item for item in items if item.get("id") != item_id]
        if len(kept) == len(items):
            return False
        self.data[kind] = kept
        return self.save()

    def new_id(self) -> str:
        return datetime.now().strftime("%Y%m%d%H%M%S%f")

    def add_history(self, kind: str, text: str) -> None:
        history = self.get("history", [])
        if not isinstance(history, list):
            history = []
        history.append({
            "id": self.new_id(),
            "kind": kind,
            "text": str(text),
            "at": datetime.now().isoformat(timespec="seconds"),
        })
        self.data["history"] = history[-50:]
        self.save()

    # ------------------------------ 备份 / 恢复 ------------------------------
    def backup(self, target_dir: Path | None = None) -> Path:
        """把数据文件复制到指定目录（默认 数据目录/backups/文件名-时间戳）。"""
        target = Path(target_dir) if target_dir else self.data_dir / "backups"
        target.mkdir(parents=True, exist_ok=True)
        name = f"stone_data-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
        dest = target / name
        shutil.copy2(self.path, dest)
        return dest

    def restore(self, source: Path) -> bool:
        """从备份文件恢复。恢复前会先把当前数据备份一份。"""
        source = Path(source)
        if not source.exists():
            return False
        try:
            raw = json.loads(source.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return False
            if self.path.exists():
                self.backup()
            shutil.copy2(source, self.path)
            self.data = _merge(_clone_defaults(), raw)
            self.last_error = ""
            return True
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc)
            return False
