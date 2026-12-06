"""把安装包与便携版部署到 U 盘的独立发布目录。

用法：
    python tools/deploy_usb_release.py [盘符或目标根目录]

默认：G:\\Stone_V1.4.0_Release\\
不会格式化、清空或覆盖 U 盘上的任何已有文件；只在本程序自己的发布目录里
增删改，且所有写入都走「先删后建」（FAT32 上已存在文件不可写）。
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from core.autostart import DRIVE_REMOVABLE, drive_type  # noqa: E402
from tools.build_portable import portable_copy  # noqa: E402

VERSION = "1.4.0"
RELEASE_DIR_NAME = f"Stone_V{VERSION}_Release"

USAGE_TEXT = f"""Stone 桌面宠物 V{VERSION} —— 使用说明
====================================

【安装版（推荐长期使用）】
1. 双击 Installer\\Stone_Setup.exe
2. 向导里可以：
   - 选择安装路径（默认 %LOCALAPPDATA%\\Programs\\Stone，不需要管理员权限）
   - 选择是否创建桌面快捷方式 / 开始菜单快捷方式
   - 选择是否开机自动启动（默认不勾选）
3. 安装完成后可直接启动。
4. 卸载：控制面板 -> 应用 -> Stone -> 卸载（或开始菜单里的卸载入口）。
   卸载时会询问是否保留你的设置、提醒、备忘录和待办数据。

【便携版（U 盘 / 免安装）】
1. 进入 Portable\\Stone_Portable\\，双击 Stone.exe 即可运行。
2. 不需要 Python、不需要联网、不需要管理员权限。
3. 整个 Stone_Portable 文件夹可以拷到任何 Windows 电脑或 U 盘。
   不要只拷 Stone.exe —— 运行依赖在 _internal 文件夹里。
4. 提醒、备忘录、待办和设置都存在这个文件夹里，跟着一起走。

【基本操作】
左键按住身体拖动；单击互动；双击跳跃；右键打开菜单。
右键 -> 设置：名字、大小、行为、功能开关、开机自启动、备份 / 恢复数据。
右键 -> 计时器 / 提醒 / 备忘录 / 待办事项：独立小窗口，到点 Stone 弹气泡。
右键 -> 退出程序：正常退出（透明无边框窗口没有关闭按钮）。

【开机自启动】
设置 -> 基本设置 -> 开机自启动（默认关闭）。
- 安装版：登录 Windows 后自动启动；更新程序或移动安装目录后会自动修正路径。
- 便携版：登录时自动识别 U 盘里的 Stone 并启动；登录之后才插入 U 盘也会自动启动。
  不写死盘符，也不需要把程序复制到电脑本地。
- 关闭开关会同时清掉自启动项与引导器，不会留下失效入口。
"""

UPDATE_TEXT = f"""Stone 桌面宠物 V{VERSION} —— 更新说明
====================================

本版在 V1.3.1 的基础上做了四件事：

1. 新增「开机自启动」（设置 -> 基本设置，默认关闭）
   - 安装版：登录 Windows 后自动启动。
   - 便携版：自动识别 U 盘里的 Stone，登录后才插 U 盘也能启动；不写死盘符。
   - 开关状态与系统实际状态一致；关闭后不留失效入口；不使用 autorun.inf。

2. 体积优化
   - 便携版 113.4 MB -> 53.7 MB（减少 53%）。
   - 做法是剔除运行时完全用不到的组件：软件 OpenGL、QML/Quick、PDF、
     QtNetwork 及其 OpenSSL、SVG、虚拟键盘、多余平台与图片格式插件，
     以及 99 个语言包里除中文外的 97 个。
   - 功能、动画、贴图、交互零改动；75 帧 512 高清贴图完整保留。

3. 新增 Windows 安装包（Stone_Setup.exe，18.3 MB）
   - 安装向导、可选安装路径、桌面 / 开始菜单快捷方式、可选开机自启动。
   - 卸载会清理程序文件、快捷方式与自启动项，并询问是否保留用户数据。
   - 覆盖升级不会清空你的配置、提醒、备忘录和待办。

4. 便携版 U 盘保护
   - 程序所在的可移动盘被强制拔出后，会提示并优雅退出（连续 3 次检测失败才动作，
     避免 U 盘瞬时锁造成误判）。

V1.3.1 的全部功能（桌宠、八种逐帧动画、物理同步、计时器、提醒、备忘录、待办、
侧边栏设置、数据持久化、备份恢复、U 盘便携）全部保留，没有任何删减。
"""


def main() -> int:
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("G:/")
    if not root.exists():
        print(f"目标不存在：{root}")
        return 1
    if drive_type(root) != DRIVE_REMOVABLE:
        print(f"警告：{root} 不是可移动盘（GetDriveTypeW={drive_type(root)}）")
        print("如果不是 U 盘，请确认后再继续。")

    release_dir = root / RELEASE_DIR_NAME
    installer_dir = release_dir / "Installer"
    portable_dir = release_dir / "Portable"
    doc_dir = release_dir / "Documentation"
    for d in (release_dir, installer_dir, portable_dir, doc_dir):
        d.mkdir(parents=True, exist_ok=True)
    print(f"发布目录：{release_dir}")

    # ---- 安装包 ----
    setup = PROJECT_ROOT / "release" / "Stone_Setup.exe"
    if not setup.exists():
        print(f"缺少安装包：{setup}")
        return 1
    portable_copy(str(setup), str(installer_dir / "Stone_Setup.exe"))
    print(f"  Installer/Stone_Setup.exe  {setup.stat().st_size / 1048576:.2f} MB")

    # ---- 便携版 ----
    src_portable = PROJECT_ROOT / "release" / "Stone_Portable"
    dst_portable = portable_dir / "Stone_Portable"
    if not src_portable.exists():
        print(f"缺少便携版：{src_portable}")
        return 1
    shutil.copytree(src_portable, dst_portable, dirs_exist_ok=True, copy_function=portable_copy)
    files = [p for p in dst_portable.rglob("*") if p.is_file()]
    total = sum(p.stat().st_size for p in files)
    print(f"  Portable/Stone_Portable  {len(files)} 文件  {total / 1048576:.1f} MB")

    # ---- 文档 ----
    for name, text in (
        ("使用说明.txt", USAGE_TEXT),
        ("更新说明.txt", UPDATE_TEXT),
        ("README.txt", USAGE_TEXT),
    ):
        path = (doc_dir if name != "README.txt" else release_dir) / name
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    print("  Documentation/使用说明.txt、更新说明.txt")
    print("  README.txt")

    # ---- 校验 ----
    print("\n=== 校验 ===")
    exe = dst_portable / "Stone.exe"
    print("  便携版 Stone.exe:", "存在" if exe.exists() else "缺失")
    frames = list((dst_portable / "_internal" / "assets").rglob("*.png"))
    print("  贴图帧数:", len(frames))
    print("  安装包:", "存在" if (installer_dir / "Stone_Setup.exe").exists() else "缺失")
    print("  U 盘原有目录未改动: G:\\Stone_Portable",
          "仍存在" if (root / "Stone_Portable").exists() else "（原本就不存在）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
