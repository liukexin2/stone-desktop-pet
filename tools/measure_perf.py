"""实测 Stone 的 CPU 与内存占用。

在真实窗口 + 真实事件循环里跑几种典型场景，用 Win32 API 读取进程的
CPU 时间与工作集内存（不依赖第三方库）。

用法：
    python tools/measure_perf.py [每个场景的秒数]
"""

from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

from core.state_machine import State  # noqa: E402
from ui.pet_window import PetWindow  # noqa: E402
from utils.config_manager import ConfigManager  # noqa: E402


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def _handle():
    kernel32 = ctypes.windll.kernel32
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    return kernel32.GetCurrentProcess()


def cpu_time_seconds() -> float:
    """当前进程累计消耗的 CPU 时间（用户态 + 内核态），单位秒。"""
    kernel32 = ctypes.windll.kernel32
    kernel32.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
    ]
    creation = wintypes.FILETIME()
    exit_time = wintypes.FILETIME()
    kernel = wintypes.FILETIME()
    user = wintypes.FILETIME()
    kernel32.GetProcessTimes(
        _handle(),
        ctypes.byref(creation),
        ctypes.byref(exit_time),
        ctypes.byref(kernel),
        ctypes.byref(user),
    )
    total = (kernel.dwHighDateTime << 32 | kernel.dwLowDateTime) + (
        user.dwHighDateTime << 32 | user.dwLowDateTime
    )
    return total / 10_000_000.0


def working_set_mb() -> float:
    """当前进程的工作集内存（MB）。"""
    counters = PROCESS_MEMORY_COUNTERS()
    counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
    psapi = ctypes.windll.psapi
    psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(PROCESS_MEMORY_COUNTERS),
        wintypes.DWORD,
    ]
    ok = psapi.GetProcessMemoryInfo(_handle(), ctypes.byref(counters), counters.cb)
    if not ok:
        return 0.0
    return counters.WorkingSetSize / (1024 * 1024)


def run_for(app: QApplication, window: PetWindow, seconds: float, on_tick=None) -> None:
    """让真实事件循环跑一段时间。"""
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        if on_tick is not None:
            on_tick()
        app.processEvents()
        time.sleep(0.005)


def measure(app: QApplication, window: PetWindow, name: str, seconds: float, on_tick=None) -> tuple:
    cpu0 = cpu_time_seconds()
    wall0 = time.perf_counter()
    run_for(app, window, seconds, on_tick)
    wall = time.perf_counter() - wall0
    cpu = cpu_time_seconds() - cpu0
    return name, cpu / wall * 100.0, working_set_mb()


def main() -> int:
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 8.0
    app = QApplication(sys.argv)
    config = ConfigManager()
    config.load()
    window = PetWindow(config)
    window.show()
    app.processEvents()

    results = []

    # 1. 待机静止：暂停自主行为，画面几乎不变
    window.pet.toggle_pause()
    run_for(app, window, 2.0)
    results.append(measure(app, window, "待机（静止）", seconds))

    # 2. 睡觉：低频刷新 + zzz 动画
    window.pet.sleep()
    results.append(measure(app, window, "睡觉（zzz 动画）", seconds))
    window.pet.wake()

    # 3. 连续行走
    def keep_walking():
        if window.pet.state is not State.WALK:
            window.pet.fsm.change(State.WALK, force=True, direction=window.pet.facing)

    results.append(measure(app, window, "连续行走", seconds, keep_walking))

    # 4. 连续跳跃
    def keep_jumping():
        if window.pet.physics.on_ground and window.pet.state is not State.JUMP:
            window.pet.jump()

    results.append(measure(app, window, "连续跳跃", seconds, keep_jumping))

    # 5. 自主行为（恢复自动移动）
    window.pet.toggle_pause()
    results.append(measure(app, window, "自主行为混合", seconds))

    print("\n=== Stone 性能实测 ===")
    print(f"每个场景运行 {seconds:.0f} 秒，CPU 为单核百分比\n")
    print(f"{'场景':<20}{'CPU 占用':>12}{'工作集内存':>14}")
    for name, cpu, mem in results:
        print(f"{name:<20}{cpu:>11.2f}%{mem:>12.1f}MB")

    # 内存增长检查：连续运行一段时间，比较前后内存
    print("\n=== 长时间运行内存检查 ===")
    window.pet.toggle_pause()   # 关掉自主行为，专心看内存是否增长
    baseline = working_set_mb()
    for round_index in range(1, 4):
        run_for(app, window, 10.0, keep_jumping)
        print(f"第 {round_index * 10:>3} 秒：{working_set_mb():.1f}MB")
    growth = working_set_mb() - baseline
    print(f"内存增长：{growth:+.1f}MB（{'正常' if growth < 8 else '需要关注'}）")

    window.cleanup()
    window.hide()
    return 0


if __name__ == "__main__":
    sys.exit(main())
