"""验证便携目录能否真正独立运行（进程 / 日志 / 配置 / 数据 / 相对路径）。

用法：
    python tools/verify_portable.py G:\\Stone_Portable
    python tools/verify_portable.py G:\\Stone_Portable --copy-check [副本目录]

检查：
1. 目录结构完整（exe / _internal / 75 帧 / config / data / docs / README）；
2. 从该目录启动 exe，窗口出现，日志显示 75 帧全部加载；
3. 日志里的配置路径指向该便携目录本身（不是开发机绝对路径）；
4. 已存在的日志文件不会让程序失去日志（U 盘 FAT32 兼容性）；
5. 配置与用户数据（备忘录 / 提醒）在重启后仍在，且不被启动过程覆盖；
6. 退出后无残留进程；
7. 可选：把整个目录复制到别处再启动，确认日志路径跟着变，没有绝对路径依赖。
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


def read_text_retry(path: Path, attempts: int = 6) -> str:
    """U 盘在刚写完 / 后台扫描时可能瞬时锁住文件，重试几次即可。"""
    for i in range(attempts):
        try:
            return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
        except OSError:
            if i == attempts - 1:
                return ""
            time.sleep(0.25)
    return ""


def log_text(exe: Path) -> str:
    p = exe.parent / "_internal" / "logs" / "stone.log"
    return read_text_retry(p)


def starts(text: str) -> int:
    return text.count("Stone 已启动")


def run_once(exe: Path, label: str, seed_old_log: bool = False) -> dict:
    """启动一次并返回各项判定。seed_old_log=True 时先放入旧日志内容，
    用来验证「已有日志文件时程序仍能写日志」的 U 盘兼容修复。"""
    log_path = exe.parent / "_internal" / "logs" / "stone.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if seed_old_log:
        tmp = log_path.with_suffix(".log.seed")
        tmp.write_text(
            "2026-01-01 00:00:00,000 [INFO] stone: 上一次会话留下的旧日志\n",
            encoding="utf-8",
        )
        os.replace(tmp, log_path)
        time.sleep(0.4)
    before_text = log_text(exe)
    before_n = starts(before_text)

    proc = subprocess.Popen([str(exe), "--allow-multiple"], cwd=str(exe.parent))
    window_ok = False
    new_start = False
    # 512 帧从 U 盘加载需要几秒；以「日志写出本次启动记录」为准，不能只看窗口。
    # 注意：U 盘上程序会归档旧日志再新建，启动次数不会累加，因此不能只数行数，
    # 要同时比较日志内容是否刷新。
    for _ in range(80):
        time.sleep(0.5)
        if find_window():
            window_ok = True
        txt = log_text(exe)
        if "Stone 已启动" in txt and (starts(txt) > before_n or txt != before_text):
            new_start = True
        if window_ok and new_start:
            break
    time.sleep(0.4)
    proc.terminate()
    try:
        proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=8)

    text = log_text(exe)
    # 取本次会话的两条 INFO（75 帧预加载 + 启动配置路径）
    tail = "\n".join(text.strip().splitlines()[-3:])
    frames_ok = "已预加载 75 帧动画资源" in tail
    expected = str(exe.parent / "config" / "settings.json").replace("/", "\\")
    path_ok = expected.lower() in tail.replace("/", "\\").lower()
    print(
        f"  [{label}] 窗口:{window_ok} | 75帧:{frames_ok} | "
        f"配置路径便携:{path_ok} | 新增启动记录:{new_start}"
    )
    print("    日志尾:", " / ".join(x.strip() for x in tail.strip().splitlines()[-2:]))
    return {
        "window": window_ok,
        "frames": frames_ok,
        "path": path_ok,
        "new_log": new_start,
        "ok": window_ok and frames_ok and path_ok and new_start,
    }


def atomic_write_json(path: Path, data: dict) -> None:
    """用与程序相同的原子替换方式写入（U 盘上唯一可靠的写盘方式）。"""
    tmp = path.with_suffix(path.suffix + ".tmp")
    for i in range(6):
        try:
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, path)
            return
        except OSError:
            if i == 5:
                raise
            time.sleep(0.25)


def persistence_check(target: Path) -> list[tuple[str, bool]]:
    """验证配置与用户数据跨重启保留，且不被启动过程覆盖。"""
    cfg_path = target / "config" / "settings.json"
    data_path = target / "data" / "stone_data.json"
    out = []
    # 先留底，验证结束后恢复，不在用户 U 盘上留下测试内容
    cfg_original = read_text_retry(cfg_path)
    data_original = read_text_retry(data_path) if data_path.exists() else None

    cfg = json.loads(cfg_original)
    cfg.setdefault("pet", {})["name"] = "U盘小石头"
    atomic_write_json(cfg_path, cfg)

    data = json.loads(read_text_retry(data_path)) if data_path.exists() else {}
    data.setdefault("memos", []).append({"title": "便携测试", "body": "重启后应仍在"})
    data.setdefault("reminders", []).append(
        {"text": "便携提醒测试", "due": "2026-12-31 20:30", "done": False}
    )
    atomic_write_json(data_path, data)

    exe = target / "Stone.exe"
    r = run_once(exe, "持久化验证启动")
    out.append(("写入数据后仍能启动", r["ok"]))

    cfg2 = json.loads(read_text_retry(cfg_path))
    out.append(("Stone 名称跨重启保留", cfg2.get("pet", {}).get("name") == "U盘小石头"))
    data2 = json.loads(read_text_retry(data_path)) if data_path.exists() else {}
    out.append(("备忘录跨重启保留", any(m.get("title") == "便携测试" for m in data2.get("memos", []))))
    out.append(("提醒跨重启保留", any(m.get("text") == "便携提醒测试" for m in data2.get("reminders", []))))

    # 恢复出厂数据，测试数据不留在用户盘上
    atomic_write_json(cfg_path, json.loads(cfg_original))
    if data_original is not None:
        atomic_write_json(data_path, json.loads(data_original))
    return out


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    target = Path(args[0]) if args else Path("G:/Stone_Portable")
    exe = target / "Stone.exe"
    results = []

    print(f"=== 便携版验证：{target} ===")
    frames_root = target / "_internal" / "assets" / "characters" / "stone"
    frames = list(frames_root.rglob("*.png")) if frames_root.exists() else []
    results.append(("Stone.exe 存在", exe.exists()))
    results.append((f"包内 75 帧（实际 {len(frames)}）", len(frames) == 75))
    results.append(("config 目录", (target / "config").is_dir()))
    results.append(("data 目录", (target / "data").is_dir()))
    results.append(("说明书", (target / "docs" / "USER_MANUAL.md").exists()))
    results.append(("README.txt", (target / "README.txt").exists()))

    if not exe.exists():
        for label, ok in results:
            print(f"  {'通过' if ok else '失败'}  {label}")
        return 1

    first = run_once(exe, "第一次启动", seed_old_log=True)
    results.append(("从便携目录启动", first["ok"]))
    results.append(("已有旧日志仍能写日志（U盘兼容）", first["new_log"]))
    second = run_once(exe, "重启")
    results.append(("重启正常", second["ok"]))
    results.extend(persistence_check(target))

    # 可选：复制到另一目录，验证没有绝对路径依赖
    if "--copy-check" in sys.argv:
        import shutil

        ci = sys.argv.index("--copy-check")
        copy_to = Path(sys.argv[ci + 1]) if ci + 1 < len(sys.argv) else target.parent / "Stone_Portable_Copy"
        if copy_to.exists():
            shutil.rmtree(copy_to)
        shutil.copytree(target, copy_to)
        print(f"\n=== 副本验证：{copy_to} ===")
        r = run_once(copy_to / "Stone.exe", "副本启动")
        results.append(("复制到别处仍能启动", r["ok"]))
        results.append(("副本日志不含原目录绝对路径", r["path"]))

    # 残留进程检查
    time.sleep(0.5)
    leftover = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq Stone.exe"], capture_output=True
    )
    no_leftover = b"Stone.exe" not in leftover.stdout
    results.append(("退出后无残留进程", no_leftover))

    print()
    for label, ok in results:
        print(f"  {'通过' if ok else '失败'}  {label}")
    ok = all(flag for _, flag in results)
    print("结论：", "全部通过" if ok else "有失败项")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
