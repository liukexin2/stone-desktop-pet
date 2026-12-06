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


WINDOWS_DRIVER = Path(__file__).resolve().parent / "_windows_driver.py"


def _run_windows_driver(tmp_path: Path, *extra: str) -> tuple[int, str, str]:
    """在隔离的配置 / 数据目录里真实启动一次 Stone 驱动。"""
    env = dict(os.environ)
    env["STONE_CONFIG_DIR"] = str(tmp_path)
    env["STONE_DATA_DIR"] = str(tmp_path)
    env["PYTHONIOENCODING"] = "utf-8"

    process = subprocess.Popen(
        [sys.executable, str(WINDOWS_DRIVER), *extra],
        cwd=str(PROJECT_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        stdout, stderr = process.communicate(timeout=45)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        pytest.fail("驱动进程超时（可能卡在模态窗口，或退出后仍有残留）")
    return process.returncode, stdout, stderr


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows 图形环境")
def test_closing_child_windows_does_not_quit(tmp_path: Path) -> None:
    """回归：关掉「关于 / 设置 / 计时器 / 提醒 / 备忘录 / 待办 / 右键菜单」
    之后程序必须继续运行，不能整个退出（V1.3.1 修复的 bug）。
    """
    code, out, err = _run_windows_driver(tmp_path, "--no-quit")
    assert "QUIT_ON_LAST_WINDOW_CLOSED False" in out, out + err
    assert "ABOUT_OK_CLICKED" in out, f"关于窗口没有正常弹出 / 点 OK：\n{out}\n{err}"
    assert "ALL_CHILD_WINDOWS_CLOSED" in out, out + err
    assert "STILL_ALIVE_WITHOUT_QUIT" in out, (
        "关闭子窗口后事件循环提前结束了 —— 程序被意外退出！\n" + out + err
    )
    assert "EXIT_CODE" not in out, (
        "没有点退出，app.exec() 却自己返回了 —— 程序被意外退出！\n" + out + err
    )
    assert code == 0, out + err


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows 图形环境")
def test_only_context_menu_quit_exits(tmp_path: Path) -> None:
    """只有右键菜单「退出程序」能结束程序，且必须干净退出、不留残留。"""
    code, out, err = _run_windows_driver(tmp_path)
    assert "QUIT_ON_LAST_WINDOW_CLOSED False" in out, out + err
    assert "ALL_CHILD_WINDOWS_CLOSED" in out, out + err
    assert "STILL_RUNNING" in out, "关闭子窗口后事件循环提前结束：\n" + out + err
    assert "QUIT_VIA_CONTEXT_MENU" in out, "右键退出路径没有走到：\n" + out + err
    assert "EXIT_CODE 0" in out, f"没有干净退出：\n{out}\n{err}"
    assert code == 0, out + err


# 最小复现：Qt.Tool 主窗口 + 一个模态对话框。关闭对话框时，若
# quitOnLastWindowClosed 为 True，Qt 会认为「最后一个窗口已关闭」直接 quit()，
# 事件循环提前结束，STILL_RUNNING 永远不会打印。
QUIT_POLICY_SCRIPT = '''
from __future__ import annotations
import sys
sys.path.insert(0, r"__ROOT__")
from PySide6.QtWidgets import QApplication, QWidget, QMessageBox
from PySide6.QtCore import QTimer, Qt
import main as stone_main

app = QApplication(sys.argv)
stone_main.configure_application(app)
w = QWidget()
w.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
w.setWindowTitle("Stone Minimal")
w.resize(200, 150)
w.show()

def close_box():
    for m in app.topLevelWidgets():
        if isinstance(m, QMessageBox) and m.isVisible():
            m.accept()
            print("BOX_ACCEPTED", flush=True)
            return

def go():
    QTimer.singleShot(150, close_box)
    QMessageBox.information(w, "关于 Stone", "test")
    print("BOX_CLOSED", flush=True)
    QTimer.singleShot(600, lambda: print("STILL_RUNNING", flush=True))
    QTimer.singleShot(1200, app.quit)

QTimer.singleShot(200, go)
code = app.exec()
print("EXIT_CODE", code, flush=True)
'''


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows 图形环境")
def test_quit_policy_keeps_event_loop_alive() -> None:
    """核心回归：关闭对话框后事件循环必须继续运行（V1.3.1 修复）。"""
    script = QUIT_POLICY_SCRIPT.replace("__ROOT__", str(PROJECT_ROOT))
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=40,
    )
    out, err = result.stdout, result.stderr
    assert "BOX_ACCEPTED" in out, f"对话框没有正常关闭：\n{out}\n{err}"
    assert "BOX_CLOSED" in out, f"对话框没有返回：\n{out}\n{err}"
    assert "STILL_RUNNING" in out, (
        "关闭对话框后事件循环提前结束 —— 退出策略被改回 True 了！\n" + out + err
    )
    assert "EXIT_CODE 0" in out, f"没有干净退出：\n{out}\n{err}"
    assert result.returncode == 0, out + err


def test_quit_policy_is_configured_off() -> None:
    """静态兜底：退出策略只能是 False，且 app.quit() 只有一处。"""
    src = (PROJECT_ROOT / "main.py").read_text(encoding="utf-8")
    assert "setQuitOnLastWindowClosed(False)" in src
    assert "setQuitOnLastWindowClosed(True)" not in src
    pet = (PROJECT_ROOT / "ui" / "pet_window.py").read_text(encoding="utf-8")
    assert pet.count("app.quit()") == 1, "退出调用必须只保留 app.quit() 一处"
    assert "event.ignore()" in pet, "主窗口 closeEvent 必须忽略外部关闭"
