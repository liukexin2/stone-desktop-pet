"""验证「正常启动 → 自主活动 → 正常关闭」的完整流程。

步骤：
1. 用 python main.py 启动真实程序（不带任何测试开关）；
2. 等它跑几秒，抓一张桌面截图，确认 Stone 真的出现在桌面上；
3. 找到窗口并发送 WM_CLOSE（等价于用户关闭它），确认进程自己退出；
4. 检查退出后没有残留进程。

用法：
    python tools/verify_startup.py [运行秒数]
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tools.capture_desktop import capture  # noqa: E402

WM_CLOSE = 0x0010


def find_stone_window() -> int:
    """按窗口标题查找 Stone 的窗口句柄。"""
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    return user32.FindWindowW(None, "Stone") or 0


def main() -> int:
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 8.0
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    # 用独立的配置目录，不动用户自己的配置
    config_dir = PROJECT_ROOT / "logs" / "_verify_config"
    config_dir.mkdir(parents=True, exist_ok=True)
    env["STONE_CONFIG_DIR"] = str(config_dir)

    process = subprocess.Popen(
        [sys.executable, str(PROJECT_ROOT / "main.py")],
        cwd=str(PROJECT_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    hwnd = 0
    deadline = time.perf_counter() + 20
    while time.perf_counter() < deadline and not hwnd:
        time.sleep(0.3)
        hwnd = find_stone_window()

    if not hwnd:
        process.kill()
        print("失败：20 秒内没有找到 Stone 窗口")
        return 1
    print(f"已启动：进程 PID={process.pid}，窗口句柄={hex(hwnd)}")

    # 让它自己活动一会儿
    time.sleep(seconds)

    # 抓桌面截图
    shot = PROJECT_ROOT / "logs" / "desktop_running.png"
    if capture(shot):
        print(f"已抓取桌面截图：{shot}")
    else:
        print("警告：桌面截图失败")

    # 发送关闭消息
    user32 = ctypes.windll.user32
    user32.PostMessageW(wintypes.HWND(hwnd), WM_CLOSE, 0, 0)
    print("已发送关闭消息")

    try:
        stdout, stderr = process.communicate(timeout=20)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        print("失败：进程没有在 20 秒内退出")
        return 1

    print(f"进程已退出，退出码 {process.returncode}")
    if stderr.strip():
        print("stderr:", stderr.strip()[:500])

    # 确认没有同名残留窗口
    time.sleep(1.0)
    leftover = find_stone_window()
    print(f"残留窗口：{'有' if leftover else '无'}")
    ok = process.returncode == 0 and not leftover
    print("\n结论：", "启动与关闭流程正常" if ok else "存在问题")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
