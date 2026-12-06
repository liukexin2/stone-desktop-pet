"""开机自启动模块测试。

注册表一律用内存实现，不碰开发机真实配置。
"""

from __future__ import annotations

import json

import pytest

from core import autostart as au


def _make_exe(root, sub="Programs/Stone"):
    exe = root / sub / "Stone.exe"
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_bytes(b"MZ")
    return exe


@pytest.fixture
def installed(tmp_path):
    exe = _make_exe(tmp_path)
    reg = au.MemoryRegistry()
    mgr = au.AutostartManager(
        exe=exe, local_appdata=tmp_path / "AppData", registry=reg
    )
    return mgr, reg


@pytest.fixture
def portable(tmp_path, monkeypatch):
    exe = _make_exe(tmp_path, "Stone_Portable")
    monkeypatch.setattr(au, "drive_type", lambda _p: au.DRIVE_REMOVABLE)
    reg = au.MemoryRegistry()
    mgr = au.AutostartManager(
        exe=exe, local_appdata=tmp_path / "AppData", registry=reg
    )
    return mgr, reg


# ------------------------------------------------------------------ 模式判定
def test_mode_is_installed_on_fixed_disk(installed):
    mgr, _ = installed
    assert mgr.mode() == au.MODE_INSTALLED


def test_mode_is_portable_on_removable_disk(portable):
    mgr, _ = portable
    assert mgr.mode() == au.MODE_PORTABLE


def test_mode_unsupported_without_exe(tmp_path):
    mgr = au.AutostartManager(
        exe=None, local_appdata=tmp_path, registry=au.MemoryRegistry()
    )
    assert mgr.mode() == au.MODE_UNSUPPORTED
    st = mgr.enable()
    assert st.supported is False
    assert st.enabled is False


def test_real_drive_type_detects_usb_as_removable():
    """真实环境：U 盘（若存在）应被识别为可移动盘。"""
    from pathlib import Path

    usb = Path("G:/")
    if not usb.exists():
        pytest.skip("当前没有 G: 盘")
    assert au.is_removable(usb) is True
    assert au.is_removable(Path("C:/")) is False


# ------------------------------------------------------------------ 本地安装模式
def test_installed_enable_writes_run_value(installed):
    mgr, reg = installed
    st = mgr.enable()
    assert st.supported and st.enabled
    assert reg.value == f'"{mgr.exe}" {au.AUTOSTART_ARG}'
    assert mgr.is_enabled() is True
    # 本地模式不写引导器
    assert not mgr.helper_path.exists()


def test_installed_disable_removes_entry(installed):
    mgr, reg = installed
    mgr.enable()
    st = mgr.disable()
    assert st.enabled is False
    assert reg.value is None
    assert mgr.is_enabled() is False


def test_enable_twice_keeps_single_entry(installed):
    mgr, reg = installed
    mgr.enable()
    first = reg.value
    mgr.enable()
    assert reg.value == first
    assert reg.deleted >= 1  # 第二次写入前清理过旧值


# ------------------------------------------------------------------ 便携模式
def test_portable_enable_creates_helper_and_run_points_to_it(portable):
    mgr, reg = portable
    st = mgr.enable()
    assert st.supported and st.enabled
    assert mgr.helper_path.exists()
    assert mgr.config_path.exists()
    assert reg.value == f'wscript.exe "{mgr.helper_path}"'
    # 不写死盘符：Run 值里不能出现 exe 的盘符路径
    assert str(mgr.exe) not in reg.value


def test_portable_helper_contains_required_logic(portable):
    mgr, _ = portable
    mgr.enable()
    script = mgr.helper_path.read_text(encoding="ascii")
    # 只扫可移动盘（FileSystemObject 枚举里 1 = Removable）
    assert "d.DriveType = 1" in script
    assert "manifest.json" in script
    assert "Stone.exe" in script
    # 不使用 autorun.inf
    assert "autorun" not in script.lower()
    # 已运行则不重复启动
    assert "StoneRunning" in script
    assert "Win32_Process" in script
    # 低频检测，不高频扫描
    assert "WScript.Sleep 10000" in script
    # 关闭开关后能自行退出
    assert au.STOP_FLAG_NAME in script


def test_portable_config_records_dir_name(portable):
    mgr, _ = portable
    mgr.enable()
    data = json.loads(mgr.config_path.read_text(encoding="utf-8"))
    assert data["dir_name"] == "Stone_Portable"


def test_portable_disable_cleans_files_and_signals_helper(portable):
    mgr, reg = portable
    mgr.enable()
    st = mgr.disable()
    assert st.enabled is False
    assert reg.value is None
    assert not mgr.helper_path.exists()
    assert not mgr.config_path.exists()
    # 停止标记先写出，让常驻引导器在下一轮自行退出
    assert mgr.stop_flag.exists()


def test_portable_enable_clears_stale_stop_flag(portable):
    mgr, _ = portable
    mgr.enable()
    mgr.disable()
    assert mgr.stop_flag.exists()
    mgr.enable()
    assert not mgr.stop_flag.exists()


# ------------------------------------------------------------------ 状态一致性
def test_status_reflects_actual_registry_value(installed):
    """开关状态必须读系统实际值，而不是缓存。"""
    mgr, reg = installed
    mgr.enable()
    assert mgr.is_enabled() is True
    # 模拟用户在任务管理器里禁用了启动项
    reg.value = None
    assert mgr.is_enabled() is False
    assert mgr.status().detail == "未启用"


def test_foreign_run_entry_is_not_considered_ours(installed):
    mgr, reg = installed
    reg.value = r'"C:\Other\App\other.exe"'
    assert mgr.is_enabled() is False


def test_registry_failure_is_reported_not_raised(installed):
    mgr, reg = installed

    def boom():
        raise OSError("拒绝访问")

    reg.get = boom  # type: ignore[method-assign]
    st = mgr.status()
    assert st.supported is True
    assert st.enabled is False
    assert "读取自启动项失败" in st.detail


def test_enable_failure_is_reported_not_raised(installed):
    mgr, reg = installed

    def boom(_value):
        raise PermissionError("拒绝访问")

    reg.set = boom  # type: ignore[method-assign]
    st = mgr.enable()
    assert st.enabled is False
    assert "启用失败" in st.detail
