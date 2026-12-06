"""便携盘保护（U 盘被强制拔出后的兜底）测试。"""

from __future__ import annotations

import pytest


def _window(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("STONE_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("STONE_DATA_DIR", str(tmp_path / "data"))
    from ui.pet_window import PetWindow
    from utils.config_manager import ConfigManager

    config = ConfigManager()
    config.load()
    return PetWindow(config)


def test_no_media_watch_when_not_frozen(qapp, tmp_path, monkeypatch):
    """源码运行（非打包）时不启用便携盘保护，避免影响开发与测试。"""
    window = _window(qapp, tmp_path, monkeypatch)
    try:
        assert window._media_root is None
        assert window._media_available() is True
        window._check_media()  # 不应有任何副作用
        assert window._media_failures == 0
    finally:
        window.cleanup()


def test_media_watch_requires_three_consecutive_failures(qapp, tmp_path, monkeypatch):
    """单次/两次不可访问不算拔出（U 盘偶发瞬时锁），连续三次才退出。"""
    window = _window(qapp, tmp_path, monkeypatch)
    calls: list[int] = []
    monkeypatch.setattr(window, "shutdown", lambda: calls.append(1))
    try:
        window._media_root = "Z:\\"  # 不存在的盘符
        window._media_failures = 0

        window._check_media()
        assert window._media_failures == 1
        assert not calls

        window._check_media()
        assert window._media_failures == 2
        assert not calls

        window._check_media()
        assert window._media_failures == 3
        # 退出流程已启动：检测定时器停止，shutdown 由 2.5 秒后的单次定时器调用
        # （留时间把「U 盘已被拔出」气泡显示出来），这里不跑事件循环所以不等待它。
        assert not window._media_timer.isActive()
    finally:
        window.cleanup()


def test_media_watch_resets_counter_on_success(qapp, tmp_path, monkeypatch):
    """盘恢复可访问后计数清零，不会因为历史失败而误退出。"""
    window = _window(qapp, tmp_path, monkeypatch)
    calls: list[int] = []
    monkeypatch.setattr(window, "shutdown", lambda: calls.append(1))
    try:
        window._media_root = str(tmp_path) + "\\"  # 一定可访问
        window._media_failures = 2
        window._check_media()
        assert window._media_failures == 0
        assert not calls
    finally:
        window.cleanup()
