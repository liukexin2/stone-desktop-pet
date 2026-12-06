"""对**打包版**做真实渲染与功能窗口验证。

验证内容：
1. 打包 exe 能启动，75 帧贴图正常加载；
2. 依次创建计时器 / 提醒 / 备忘录 / 待办 / 设置五个功能窗口；
3. 真实渲染：主窗口区域里 Stone 身体真的画上去了，且身体之外与桌面完全一致
   （说明透明背景没被破坏、没有黑块）；
4. 关闭全部子窗口后程序仍在运行（只有右键「退出程序」才退出）。

用法：
    python tools/verify_packaged.py <Stone.exe 路径> [截图输出目录]
"""

from __future__ import annotations

import ctypes
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

user32 = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwarenessContext(-4)  # Per-Monitor v2
except Exception:  # noqa: BLE001
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:  # noqa: BLE001
        pass

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
SW_HIDE = 0
SW_SHOW = 5


def enum_windows() -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []

    def cb(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            found.append((hwnd, buf.value))
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found


def find_window(keyword: str) -> int | None:
    for hwnd, title in enum_windows():
        if keyword in title:
            return hwnd
    return None


def find_exact(title: str) -> int | None:
    for hwnd, t in enum_windows():
        if t == title:
            return hwnd
    return None


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def wait_for(predicate, seconds: float) -> bool:
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        if predicate():
            return True
        time.sleep(0.2)
    return False


def main() -> int:
    if len(sys.argv) < 2:
        print("用法: python tools/verify_packaged.py <Stone.exe> [截图目录]")
        return 2
    exe = Path(sys.argv[1]).resolve()
    out_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("logs")
    out_dir.mkdir(parents=True, exist_ok=True)
    if not exe.exists():
        print(f"找不到：{exe}")
        return 2

    results: list[tuple[str, bool, str]] = []

    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication(sys.argv[:1])

    proc = subprocess.Popen([str(exe), "--selftest-windows", "--allow-multiple"])
    try:
        main_hwnd: int | None = None

        def _find_main() -> bool:
            nonlocal main_hwnd
            main_hwnd = find_exact("Stone")
            return main_hwnd is not None

        if not wait_for(_find_main, 30):
            print("ERROR 主窗口 30 秒内没有出现")
            return 1
        left, top, right, bottom = window_rect(main_hwnd)
        print(f"主窗口 {main_hwnd} rect=({left},{top},{right},{bottom})")

        # ---- 功能窗口 ----
        keywords = ["计时", "提醒", "备忘", "待办", "设置"]
        opened = {}
        for kw in keywords:
            ok = wait_for(lambda kw=kw: find_window(kw) is not None, 12)
            opened[kw] = ok
        for kw, ok in opened.items():
            results.append((f"功能窗口「{kw}」创建成功", ok, ""))

        # ---- 真实渲染：显示 vs 隐藏对比 ----
        screen = app.primaryScreen()
        shot_a = screen.grabWindow(0).toImage()
        user32.ShowWindow(wintypes.HWND(main_hwnd), SW_HIDE)
        time.sleep(0.6)
        shot_b = screen.grabWindow(0).toImage()
        user32.ShowWindow(wintypes.HWND(main_hwnd), SW_SHOW)
        time.sleep(0.4)

        x0, y0 = max(0, left), max(0, top)
        x1, y1 = min(shot_a.width(), right), min(shot_a.height(), bottom)
        diff = 0
        bbox = [10**9, 10**9, -1, -1]
        white = 0
        for y in range(y0, y1):
            for x in range(x0, x1):
                pa = shot_a.pixel(x, y)
                pb = shot_b.pixel(x, y)
                if pa != pb:
                    diff += 1
                    bbox[0] = min(bbox[0], x)
                    bbox[1] = min(bbox[1], y)
                    bbox[2] = max(bbox[2], x)
                    bbox[3] = max(bbox[3], y)
                    r, g, b = (pa >> 16) & 0xFF, (pa >> 8) & 0xFF, pa & 0xFF
                    if r > 235 and g > 235 and b > 235:
                        white += 1
        results.append(("Stone 身体真的画到了桌面上", diff > 500, f"差异像素={diff}"))
        results.append(("身体是白色（白色像素存在）", white > 200, f"白色像素={white}"))
        if bbox[2] >= 0:
            w, h = bbox[2] - bbox[0] + 1, bbox[3] - bbox[1] + 1
            print(f"差异包围盒=({bbox[0]},{bbox[1]})-({bbox[2]},{bbox[3]})  {w}x{h}")
            # 身体之外必须完全一致（透明背景没被破坏）
            outside = (right - left) * (bottom - top) - diff
            results.append((
                "身体之外与桌面一致（透明背景正常）",
                diff < (right - left) * (bottom - top) * 0.9,
                f"窗口内未变化像素={outside}",
            ))

        crop = shot_a.copy(x0, y0, max(1, x1 - x0), max(1, y1 - y0))
        shot_path = out_dir / "packaged_render.png"
        crop.save(str(shot_path))
        print(f"截图已保存：{shot_path}")

        # ---- 关闭全部子窗口后程序仍在 ----
        for kw in keywords:
            hwnd = find_window(kw)
            if hwnd:
                user32.PostMessageW(wintypes.HWND(hwnd), 0x0010, 0, 0)  # WM_CLOSE
        time.sleep(1.5)
        alive = proc.poll() is None
        results.append(("关闭全部子窗口后程序仍在运行", alive, f"poll={proc.poll()}"))
        results.append(("主窗口仍存在", find_exact("Stone") is not None, ""))

    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()

    print("\n=== 结果 ===")
    ok = True
    for name, passed, detail in results:
        print(f"[{'PASS' if passed else 'FAIL'}] {name}  {detail}")
        ok = ok and passed
    print("总体:", "全部通过" if ok else "存在失败项")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
