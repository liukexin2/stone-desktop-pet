"""进程级测试：真实启动 Stone 再退出，确认进程干净结束、配置已保存。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DRIVER = Path(__file__).resolve().parent / "_exit_driver.py"


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows 图形环境")
def test_process_exits_cleanly(tmp_path: Path) -> None:
    """启动 → 运行 1.5 秒 → 调用退出 → 进程必须自己结束，不能残留。"""
    env = dict(os.environ)
    env["STONE_CONFIG_DIR"] = str(tmp_path)   # 不污染真实配置
    env["PYTHONIOENCODING"] = "utf-8"

    process = subprocess.Popen(
        [sys.executable, str(DRIVER)],
        cwd=str(PROJECT_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        stdout, stderr = process.communicate(timeout=40)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        pytest.fail("进程没有在 40 秒内退出（可能残留）")

    assert "STARTED" in stdout, f"窗口没有正常启动：{stderr}"
    assert "EXIT_CODE 0" in stdout, f"退出码异常：{stdout}\n{stderr}"
    assert process.returncode == 0
    # 退出时应当把窗口位置写进配置
    assert (tmp_path / "settings.json").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows 图形环境")
def test_single_instance_guard(tmp_path: Path) -> None:
    """第二个实例应当直接退出，而不是再开一个窗口。"""
    env = dict(os.environ)
    env["STONE_CONFIG_DIR"] = str(tmp_path)
    env["PYTHONIOENCODING"] = "utf-8"

    first = subprocess.Popen(
        [sys.executable, str(DRIVER)],
        cwd=str(PROJECT_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        # 等第一个实例真正跑起来
        line = first.stdout.readline() if first.stdout else ""
        assert "STARTED" in line

        second = subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "main.py")],
            cwd=str(PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=40,
        )
        assert second.returncode == 0
        assert "已经在运行" in second.stdout
    finally:
        first.wait(timeout=40)
