"""配置管理测试：缺失、损坏、越界都要能兜住。"""

from __future__ import annotations

import json
from pathlib import Path

from utils.config_manager import DEFAULT_CONFIG, ConfigManager


def test_missing_file_creates_defaults(tmp_path: Path) -> None:
    path = tmp_path / "config" / "settings.json"
    manager = ConfigManager(path)
    data = manager.load()
    assert data == DEFAULT_CONFIG
    assert path.exists(), "首次运行应写出默认配置"
    assert manager.recovered is False


def test_corrupt_file_recovers(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("{ this is not json ", encoding="utf-8")
    manager = ConfigManager(path)
    data = manager.load()
    assert manager.recovered is True
    assert data == DEFAULT_CONFIG
    assert path.with_suffix(".json.broken").exists(), "损坏文件应被备份"
    # 恢复后写回的文件必须是合法 JSON
    assert json.loads(path.read_text(encoding="utf-8"))["pet"]["width"] == 140


def test_wrong_root_type_recovers(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("[1, 2, 3]", encoding="utf-8")
    manager = ConfigManager(path)
    manager.load()
    assert manager.recovered is True
    assert manager.data == DEFAULT_CONFIG


def test_partial_file_is_merged(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"pet": {"walk_speed": 123.0}}), encoding="utf-8")
    manager = ConfigManager(path)
    data = manager.load()
    assert data["pet"]["walk_speed"] == 123.0
    assert data["pet"]["width"] == DEFAULT_CONFIG["pet"]["width"]
    assert data["behavior"]["sleep_after"] == DEFAULT_CONFIG["behavior"]["sleep_after"]


def test_out_of_range_values_are_clamped(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"pet": {"width": 99999, "walk_speed": -5}, "display": {"fps": 9999}}),
        encoding="utf-8",
    )
    manager = ConfigManager(path)
    manager.load()
    assert manager.get("pet.width") == 320
    assert manager.get("pet.walk_speed") == 20.0
    assert manager.get("display.fps") == 60


def test_bad_value_type_falls_back_to_default(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"pet": {"gravity": "fast"}}), encoding="utf-8")
    manager = ConfigManager(path)
    manager.load()
    assert manager.get("pet.gravity") == DEFAULT_CONFIG["pet"]["gravity"]


def test_idle_range_is_fixed(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"behavior": {"idle_min": 30.0, "idle_max": 5.0}}), encoding="utf-8"
    )
    manager = ConfigManager(path)
    manager.load()
    assert manager.get("behavior.idle_max") >= manager.get("behavior.idle_min")


def test_probabilities_do_not_exceed_one(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"behavior": {"jump_probability": 0.8, "walk_probability": 0.8}}),
        encoding="utf-8",
    )
    manager = ConfigManager(path)
    manager.load()
    total = manager.get("behavior.jump_probability") + manager.get("behavior.walk_probability")
    assert total <= 1.0 + 1e-6


def test_save_and_reload_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    manager = ConfigManager(path)
    manager.load()
    manager.set("pet.walk_speed", 150.0)
    manager.set("window.x", 123)
    assert manager.save() is True

    again = ConfigManager(path)
    again.load()
    assert again.get("pet.walk_speed") == 150.0
    assert again.get("window.x") == 123


def test_reset_restores_defaults(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    manager = ConfigManager(path)
    manager.load()
    manager.set("pet.width", 300)
    manager.save()
    manager.reset()
    assert manager.data == DEFAULT_CONFIG
    assert ConfigManager(path).load() == DEFAULT_CONFIG


def test_get_missing_key_returns_default(tmp_path: Path) -> None:
    manager = ConfigManager(tmp_path / "settings.json")
    manager.load()
    assert manager.get("nope.nothing", "fallback") == "fallback"
    assert manager.get("pet.nope", 42) == 42
