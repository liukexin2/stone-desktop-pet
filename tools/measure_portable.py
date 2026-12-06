"""实测打包便携版性能：冷启动时间、空闲/动画 CPU 与内存、各目录体积。

用法：python tools/measure_portable.py G:\\Stone_Portable

测量对象是打包后的 exe（不是源码）。源码版请看 tools/measure_perf.py。
为了拿到可控的「动画播放」场景，会临时把配置改成高频活动 / 全静止两种，
测完一定恢复原配置。所有写盘都用 os.replace（U 盘上唯一可靠的方式）。
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

import psutil

user32 = ctypes.windll.user32
try:
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:  # noqa: BLE001
    pass
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def find_window() -> bool:
    found = []

    def cb(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n > 0:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if buf.value == "Stone":
                    found.append(hwnd)
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return bool(found)


def atomic_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def dir_size(root: Path, exclude: tuple[str, ...] = ()) -> int:
    total = 0
    for p in root.rglob("*"):
        if p.is_file() and not any(part in exclude for part in p.relative_to(root).parts):
            total += p.stat().st_size
    return total


def sample(proc: psutil.Process, seconds: float = 9.0, interval: float = 0.5) -> dict:
    cpu, rss = [], []
    proc.cpu_percent(None)
    for _ in range(int(seconds / interval)):
        time.sleep(interval)
        try:
            cpu.append(proc.cpu_percent(None))
            rss.append(proc.memory_info().rss / 1024 / 1024)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            break
    if not cpu:
        return {"cpu_avg": 0.0, "cpu_max": 0.0, "rss_avg": 0.0, "rss_max": 0.0}
    return {
        "cpu_avg": round(sum(cpu) / len(cpu), 2),
        "cpu_max": round(max(cpu), 2),
        "rss_avg": round(sum(rss) / len(rss), 1),
        "rss_max": round(max(rss), 1),
    }


def run_scenario(exe: Path, cfg_path: Path, name: str, patch: dict) -> dict:
    original = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg = json.loads(json.dumps(original))
    for key, value in patch.items():
        cfg.setdefault("behavior", {})[key] = value
    atomic_json(cfg_path, cfg)

    log = exe.parent / "_internal" / "logs" / "stone.log"
    before = ""
    if log.exists():
        try:
            before = log.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    t0 = time.perf_counter()
    p = subprocess.Popen([str(exe), "--allow-multiple"], cwd=str(exe.parent))
    to_window = None
    to_log = None
    ps = None
    for _ in range(60):
        time.sleep(0.2)
        if to_window is None and find_window():
            to_window = time.perf_counter() - t0
        if to_log is None and log.exists():
            try:
                txt = log.read_text(encoding="utf-8", errors="replace")
                # U 盘上旧日志会被归档，计数不累加；内容刷新即可判定为本次就绪
                if "Stone 已启动" in txt and txt != before:
                    to_log = time.perf_counter() - t0
            except OSError:
                pass
        if ps is None:
            try:
                ps = psutil.Process(p.pid)
            except psutil.NoSuchProcess:
                continue
        if to_window and to_log:
            break
    if ps is None:
        try:
            ps = psutil.Process(p.pid)
        except psutil.NoSuchProcess:
            pass
    perf = sample(ps) if ps else {}
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(timeout=8)
        except subprocess.TimeoutExpired:
            p.kill()
    atomic_json(cfg_path, original)
    time.sleep(0.3)
    return {
        "场景": name,
        "冷启动到窗口(s)": round(to_window, 2) if to_window else None,
        "冷启动到就绪(s)": round(to_log, 2) if to_log else None,
        **perf,
    }


def main() -> int:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("G:/Stone_Portable")
    exe = target / "Stone.exe"
    cfg = target / "config" / "settings.json"
    project = Path(__file__).resolve().parents[1]

    print(f"=== 便携版性能与体积实测：{target} ===")
    rows = [
        run_scenario(
            exe,
            cfg,
            "空闲（禁止自主行为）",
            {"auto_move": False, "auto_jump": False, "random_actions": False, "auto_sleep": False},
        ),
        run_scenario(
            exe,
            cfg,
            "动画播放（持续行走+跳跃）",
            {
                "auto_move": True,
                "auto_jump": True,
                "random_actions": True,
                "auto_sleep": False,
                "idle_min": 0.2,
                "idle_max": 0.4,
                "walk_min": 0.5,
                "walk_max": 1.0,
                "jump_probability": 1.0,
                "walk_probability": 1.0,
            },
        ),
    ]
    for r in rows:
        print(" ", r)

    frame_root = target / "_internal" / "assets" / "characters" / "stone"
    sizes = {
        "便携版总大小(MB)": round(dir_size(target) / 1024 / 1024, 1),
        "包内帧资源PNG(MB)": round(
            sum(p.stat().st_size for p in frame_root.rglob("*.png")) / 1024 / 1024, 2
        ),
        "源代码(MB)": round(
            dir_size(
                project,
                exclude=("assets", "backup", "dist", "dist_v1.2", "dist_v1.3", "build", "release", "logs", "data", ".git", "__pycache__", ".pytest_cache", "venv", ".venv"),
            )
            / 1024 / 1024,
            2,
        ),
        "美术素材(MB)": round(dir_size(project / "assets") / 1024 / 1024, 2),
    }
    print("\n=== 体积 ===")
    for k, v in sizes.items():
        print(f"  {k}: {v}")

    out = project / "logs" / "perf_portable.json"
    out.write_text(
        json.dumps({"性能": rows, "体积": sizes, "目标": str(target)}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print("\n结果已写入", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
