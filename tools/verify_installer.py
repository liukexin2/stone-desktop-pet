"""Windows 安装包端到端验证（真实安装 / 覆盖升级 / 卸载）。

覆盖任务书要求的：
- 默认安装路径、桌面与开始菜单快捷方式、开机自启动选项
- 安装后首次启动（75 帧 + 窗口）
- 覆盖升级不清空用户配置与数据
- 卸载删除程序文件 / 快捷方式 / 自启动项，且默认保留用户数据

用法：
    python tools/verify_installer.py <Stone_Setup.exe>
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import winreg
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "Stone"


def run_key_value() -> str | None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as k:
            value, _ = winreg.QueryValueEx(k, VALUE_NAME)
            return str(value)
    except (FileNotFoundError, OSError):
        return None


def install(setup: Path, target: Path, tasks: str, log: Path) -> int:
    cmd = [
        str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
        f"/DIR={target}", f"/TASKS={tasks}", f"/LOG={log}",
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    return r.returncode


def uninstall(target: Path) -> int:
    unins = target / "unins000.exe"
    if not unins.exists():
        return -1
    r = subprocess.run(
        [str(unins), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
        capture_output=True, text=True, timeout=600,
    )
    return r.returncode


def kill_stone() -> None:
    subprocess.run(["taskkill", "/F", "/IM", "Stone.exe"], capture_output=True)
    time.sleep(1.0)


def main() -> int:
    if len(sys.argv) < 2:
        print("用法: python tools/verify_installer.py <Stone_Setup.exe>")
        return 2
    setup = Path(sys.argv[1]).resolve()
    if not setup.exists():
        print(f"找不到安装包：{setup}")
        return 2

    target = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Stone"
    desktop = Path(os.environ["USERPROFILE"]) / "Desktop" / "Stone.lnk"
    start_menu = (
        Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu"
        / "Programs" / "Stone.lnk"
    )
    log_dir = Path("logs")
    log_dir.mkdir(exist_ok=True)

    results: list[tuple[str, bool, str]] = []
    kill_stone()

    # ---- 1. 默认路径安装（不勾自启动）----
    print(f"安装到：{target}")
    code = install(setup, target, "desktopicon,startmenuicon", log_dir / "install1.log")
    results.append(("静默安装成功", code == 0, f"exit={code}"))
    exe = target / "Stone.exe"
    results.append(("程序文件已安装", exe.exists(), str(exe)))
    results.append(("运行依赖已安装", (target / "_internal" / "python313.dll").exists(), ""))
    results.append(("桌面快捷方式已创建", desktop.exists(), str(desktop)))
    results.append(("开始菜单快捷方式已创建", start_menu.exists(), str(start_menu)))
    results.append(("未勾选自启动时无 Run 项", run_key_value() is None, str(run_key_value())))

    # ---- 2. 首次启动 ----
    kill_stone()
    proc = subprocess.Popen([str(exe), "--allow-multiple"])
    time.sleep(8)
    log_file = target / "_internal" / "logs" / "stone.log"
    log_text = log_file.read_text(encoding="utf-8", errors="replace") if log_file.exists() else ""
    results.append(("安装后首次启动成功", proc.poll() is None, f"poll={proc.poll()}"))
    results.append(("75 帧动画资源已加载", "已预加载 75 帧动画资源" in log_text, ""))
    kill_stone()

    # ---- 3. 写入用户数据后覆盖升级 ----
    cfg = target / "config" / "settings.json"
    data = target / "data" / "stone_data.json"
    cfg_data = json.loads(cfg.read_text(encoding="utf-8"))
    cfg_data.setdefault("pet", {})["name"] = "安装测试"
    cfg.write_text(json.dumps(cfg_data, ensure_ascii=False, indent=2), encoding="utf-8")
    data_json = json.loads(data.read_text(encoding="utf-8")) if data.exists() else {}
    data_json.setdefault("memos", []).append({"id": "t1", "title": "保留测试", "body": "x"})
    data.write_text(json.dumps(data_json, ensure_ascii=False, indent=2), encoding="utf-8")

    code = install(setup, target, "desktopicon,startmenuicon", log_dir / "install2.log")
    results.append(("覆盖升级成功", code == 0, f"exit={code}"))
    cfg_after = json.loads(cfg.read_text(encoding="utf-8"))
    data_after = json.loads(data.read_text(encoding="utf-8"))
    results.append(("升级后配置保留", cfg_after.get("pet", {}).get("name") == "安装测试",
                    str(cfg_after.get("pet", {}).get("name"))))
    results.append(("升级后备忘录数据保留",
                    any(m.get("title") == "保留测试" for m in data_after.get("memos", [])), ""))

    # ---- 4. 带自启动任务安装 ----
    code = install(setup, target, "desktopicon,startmenuicon,autostart", log_dir / "install3.log")
    run_value = run_key_value()
    results.append(("勾选自启动后写入 Run 项",
                    run_value is not None and str(exe) in run_value, str(run_value)))

    # ---- 5. 卸载 ----
    kill_stone()
    code = uninstall(target)
    results.append(("静默卸载成功", code == 0, f"exit={code}"))
    results.append(("程序文件已删除", not exe.exists(), ""))
    results.append(("桌面快捷方式已删除", not desktop.exists(), ""))
    results.append(("开始菜单快捷方式已删除", not start_menu.exists(), ""))
    results.append(("自启动 Run 项已清理", run_key_value() is None, str(run_key_value())))
    results.append(("用户数据默认保留", cfg.exists() and data.exists(), ""))

    # ---- 6. 重新安装 ----
    code = install(setup, target, "desktopicon,startmenuicon", log_dir / "install4.log")
    results.append(("重新安装成功", code == 0 and exe.exists(), f"exit={code}"))
    kill_stone()
    if target.exists():
        subprocess.run(["cmd", "/c", "rmdir", "/s", "/q", str(target)], capture_output=True)

    print("\n=== 结果 ===")
    ok = True
    for name, passed, detail in results:
        print(f"[{'PASS' if passed else 'FAIL'}] {name}  {detail}")
        ok = ok and passed
    print("总体:", "全部通过" if ok else "存在失败项")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
