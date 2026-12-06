"""开机自启动端到端验证（真实环境）。

验证内容：
1. 生成的引导器 VBS 语法正确、cscript 能实际执行；
2. 它能按目录特征在**可移动盘**上找到 Stone（不依赖固定盘符）；
3. Stone 未运行时它会启动 Stone；
4. Stone 已在运行时它不会重复启动；
5. 写入 stop.flag 后常驻引导器会自行退出。

安全：不写注册表（用内存实现），只在 %LOCALAPPDATA%\\Stone\\ 下临时放引导器，
验证结束后清理；不会改动 U 盘上的任何文件。
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import psutil  # noqa: E402

from core.autostart import (  # noqa: E402
    AutostartManager,
    MemoryRegistry,
    default_local_appdata,
)

USB_EXE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("G:/Stone_Portable/Stone.exe")


def stone_pids() -> list[int]:
    return [p.pid for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() == "stone.exe"]


def helper_pids(script_name: str) -> list[int]:
    out = []
    for p in psutil.process_iter(["name", "cmdline"]):
        try:
            if (p.info["name"] or "").lower() not in {"wscript.exe", "cscript.exe"}:
                continue
            cmd = " ".join(p.info["cmdline"] or [])
            if script_name.lower() in cmd.lower():
                out.append(p.pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return out


def kill_stone() -> None:
    for pid in stone_pids():
        try:
            psutil.Process(pid).terminate()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    for _ in range(40):
        if not stone_pids():
            return
        time.sleep(0.25)
    for pid in stone_pids():
        try:
            psutil.Process(pid).kill()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass


def main() -> int:
    results: list[tuple[str, bool, str]] = []

    if not USB_EXE.exists():
        print(f"跳过：没有找到 {USB_EXE}")
        return 0

    mgr = AutostartManager(exe=USB_EXE, registry=MemoryRegistry())
    mode = mgr.mode()
    results.append(("模式判定为便携", mode == "portable", f"mode={mode}"))

    st = mgr.enable()
    results.append(("生成引导器与配置", st.enabled and mgr.helper_path.exists(), st.detail))
    helper = mgr.helper_path
    print(f"引导器: {helper}")
    print(f"Run 值: {mgr._registry.get()}")  # noqa: SLF001 - 仅验证用
    print(f"配置内容: {mgr.config_path.read_text(encoding='utf-8').strip()}")

    # ---- 1. 语法与扫描逻辑：把主循环换成一次性输出 ----
    script = helper.read_text(encoding="ascii")
    # 主循环从顶层 "Do" 开始；之前是全部函数定义 + 读取配置，保留即可
    head = script.split("\nDo\n", 1)[0]
    probe = (
        head
        + 'WScript.Echo "RELPATH=" & relPath\n'
        + 'WScript.Echo "DIRNAME=" & dirName\n'
        + 'WScript.Echo "RUNNING=" & StoneRunning()\n'
        + 'WScript.Echo "FOUND=" & FindStone()\n'
    )
    probe_path = helper.parent / "_stone_probe.vbs"
    probe_path.write_text(probe, encoding="ascii")
    try:
        r = subprocess.run(
            ["cscript", "//nologo", str(probe_path)],
            capture_output=True, text=True, timeout=60,
            encoding="mbcs", errors="replace",
        )
        out = (r.stdout or "") + (r.stderr or "")
        print("--- probe 输出 ---")
        print(out.strip())
        found = ""
        for line in out.splitlines():
            if line.startswith("FOUND="):
                found = line.split("=", 1)[1].strip()
        results.append((
            "VBS 可执行且能识别 U 盘上的 Stone",
            r.returncode == 0 and found.lower() == str(USB_EXE).lower(),
            f"returncode={r.returncode} FOUND={found}",
        ))
    finally:
        if probe_path.exists():
            probe_path.unlink()

    # ---- 2. 未运行时启动 ----
    kill_stone()
    results.append(("启动前 Stone 未运行", not stone_pids(), f"pids={stone_pids()}"))
    proc = subprocess.Popen(["wscript.exe", str(helper)])
    print(f"引导器已启动 pid={proc.pid}")
    started = False
    for _ in range(60):
        if stone_pids():
            started = True
            break
        time.sleep(0.5)
    results.append(("引导器自动启动了 Stone", started, f"pids={stone_pids()}"))

    # ---- 3. 已在运行时不重复启动 ----
    before = set(stone_pids())
    time.sleep(16)  # 至少覆盖一轮 10 秒检测
    after = set(stone_pids())
    results.append(("Stone 运行时引导器不重复启动", after == before, f"{before} -> {after}"))

    # ---- 4. stop.flag 让引导器自行退出 ----
    mgr.stop_flag.write_text("stop\n", encoding="ascii")
    exited = False
    for _ in range(40):
        if not helper_pids(helper.name):
            exited = True
            break
        time.sleep(0.5)
    results.append(("写入 stop.flag 后引导器自行退出", exited, f"helper_pids={helper_pids(helper.name)}"))

    # ---- 清理 ----
    kill_stone()
    mgr.disable()
    left = [p for p in (mgr.helper_path, mgr.config_path) if p.exists()]
    results.append(("清理引导器文件", not left, f"残留={left}"))

    print("\n=== 结果 ===")
    ok = True
    for name, passed, detail in results:
        print(f"[{'PASS' if passed else 'FAIL'}] {name}  ({detail})")
        ok = ok and passed
    print("总体:", "全部通过" if ok else "存在失败项")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
