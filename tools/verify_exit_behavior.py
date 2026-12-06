"""真实进程验证：关闭「关于」窗口 / 外部关闭主窗口都不能退出 Stone。

启动 Stone 时带 --selftest-about（自动化验证用、默认不启用），程序会在启动
后自动弹出「关于」窗口。脚本用真实 Windows 消息关闭它，然后检查进程是否
仍然存活；再向主窗口发 WM_CLOSE，确认外部关闭主窗口也不会结束程序。
这样可以直接验证 U 盘上的打包版 exe，不需要进程内钩子或键盘抢焦点。

用法：
    python tools/verify_exit_behavior.py --exe "G:\\Stone_Portable\\Stone.exe"
    python tools/verify_exit_behavior.py --source
    python tools/verify_exit_behavior.py --exe "..." --close-with-esc

输出以 RESULT 开头的判定行；退出码 0 表示验证通过。
"""
from __future__ import annotations

import argparse
import ctypes
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
user32 = ctypes.windll.user32
try:
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:  # noqa: BLE001
    pass

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

VK_RETURN = 0x0D
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_CLOSE = 0x0010


def enum_windows() -> list[tuple[int, str, str]]:
    found: list[tuple[int, str, str]] = []

    def cb(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            cls = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(wintypes.HWND(hwnd), cls, 256)
            found.append((hwnd, buf.value, cls.value))
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found


def titled(title: str, prefix: bool = False) -> int | None:
    for hwnd, text, _cls in enum_windows():
        if (text.startswith(title) if prefix else text == title):
            return hwnd
    return None


def about_hwnd() -> int | None:
    return titled("关于", prefix=True)


def post_key(hwnd: int, vk: int) -> None:
    scan = user32.MapVirtualKeyW(vk, 0)
    down_lp = 1 | (scan << 16)
    user32.PostMessageW(wintypes.HWND(hwnd), WM_KEYDOWN, vk, down_lp)
    time.sleep(0.06)
    user32.PostMessageW(wintypes.HWND(hwnd), WM_KEYUP, vk, down_lp | 0xC0000000)
    time.sleep(0.15)


def post_close(hwnd: int) -> None:
    user32.PostMessageW(wintypes.HWND(hwnd), WM_CLOSE, 0, 0)


def wait_for(predicate, seconds: float) -> bool:
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        if predicate():
            return True
        time.sleep(0.15)
    return False


def main() -> int:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--exe", help="便携版 Stone.exe 路径")
    group.add_argument("--source", action="store_true", help="用 python main.py 启动源码版")
    parser.add_argument(
        "--close-with-esc", action="store_true",
        help="用 WM_CLOSE / 窗口 X 关闭关于窗口（默认按 Enter 点 OK）",
    )
    args = parser.parse_args()

    if args.source:
        label = "源码版 python main.py"
        proc = subprocess.Popen(
            [sys.executable, "main.py", "--selftest-about", "--allow-multiple"],
            cwd=str(PROJECT_ROOT),
        )
    else:
        exe = Path(args.exe)
        label = f"便携版 {exe}"
        proc = subprocess.Popen(
            [str(exe), "--selftest-about", "--allow-multiple"], cwd=str(exe.parent)
        )

    print(f"TARGET {label}", flush=True)
    print(f"CLOSE_MODE {'X/WM_CLOSE' if args.close_with_esc else 'OK'}", flush=True)
    try:
        if not wait_for(lambda: about_hwnd() is not None, 25.0):
            print("ERROR 25 秒内没有出现「关于」窗口", flush=True)
            return 1
        about = about_hwnd()
        main_hwnd = titled("Stone")
        print(f"ABOUT_OPENED about={about} main={main_hwnd}", flush=True)
        time.sleep(0.3)

        # 关闭「关于」窗口：默认按 Enter 点 OK，--close-with-esc 用 WM_CLOSE 模拟点 X
        if args.close_with_esc:
            post_close(about)
        else:
            post_key(about, VK_RETURN)
        # 若输入法/焦点导致 Enter 没生效，兜底保证窗口确实被关掉
        if not wait_for(lambda: about_hwnd() is None, 1.5):
            again = about_hwnd()
            if again:
                post_close(again)
            wait_for(lambda: about_hwnd() is None, 1.5)
        closed = about_hwnd() is None
        print(f"ABOUT_CLOSED {closed}", flush=True)
        if not closed:
            print("RESULT FAIL 「关于」窗口没能关闭，无法判定", flush=True)
            return 1

        # 给足时间让可能的 quit() 生效
        time.sleep(1.5)
        alive = proc.poll() is None
        print(f"AFTER_ABOUT_CLOSED alive={alive} stone_window={titled('Stone') is not None}", flush=True)
        if not alive:
            print("RESULT FAIL 关闭「关于」窗口导致整个程序退出（复现了 bug）", flush=True)
            return 1

        # 外部直接关闭主窗口也不允许结束程序（closeEvent 必须忽略）
        if main_hwnd:
            post_close(main_hwnd)
            time.sleep(1.0)
            alive = proc.poll() is None
            print(f"AFTER_MAIN_WM_CLOSE alive={alive}", flush=True)
            if not alive:
                print("RESULT FAIL 外部 WM_CLOSE 主窗口导致程序退出", flush=True)
                return 1

        print("RESULT PASS 关闭「关于」窗口与外部关闭主窗口都不会退出程序", flush=True)
        return 0
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    sys.exit(main())
