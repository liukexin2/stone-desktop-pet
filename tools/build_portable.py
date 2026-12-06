"""把 PyInstaller onedir 产物组装成完整的便携目录。

用法：
    python tools/build_portable.py [目标目录]

默认目标：<项目根>/release/Stone_Portable
部署到 U 盘：python tools/build_portable.py G:\\Stone_Portable

不会删除目标目录里的任何已有文件（只覆盖我们自己的产物），
更不会碰 U 盘上的其它文件。
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from utils.config_manager import DEFAULT_CONFIG  # noqa: E402

SOURCE = Path(os.environ.get("STONE_DIST_DIR", str(PROJECT_ROOT / "dist_v1.4" / "Stone")))
DEFAULT_TARGET = PROJECT_ROOT / "release" / "Stone_Portable"

README_TEXT = """Stone 桌面宠物 V1.4.0 —— 便携版
================================

直接双击 Stone.exe 即可运行。不需要安装 Python、不需要联网、不需要管理员权限。

【怎么带走】
把整个 Stone_Portable 文件夹拷到 U 盘或另一台 Windows 电脑，双击 Stone.exe。
不要只拷 Stone.exe —— 运行依赖在 _internal 文件夹里。

【基本操作】
左键按住身体拖动；单击互动；双击跳跃；右键打开菜单。
右键 -> 设置：改名字、大小、行为、功能开关，或备份 / 恢复数据。
右键 -> 计时器 / 提醒 / 备忘录 / 待办事项：独立小窗口，到点由 Stone 弹气泡。
右键 -> 退出程序：正常退出。

【开机自启动】
右键 -> 设置 -> 基本设置 -> 开机自启动（默认关闭）。
便携模式开启后：登录 Windows 时会自动识别 U 盘里的 Stone 并启动；
登录之后才插入 U 盘也会自动启动。不会写死盘符，也不需要把程序复制到电脑本地。
关闭开关会同时清掉自启动项与引导器，不会留下失效入口。

【数据放在哪里】
config\\settings.json   名称、大小、行为、功能开关
data\\stone_data.json   提醒、备忘录、待办、计时器预设
docs\\USER_MANUAL.md    完整中文说明书
以上目录都相对本文件夹，跟着整个文件夹一起移动，不会写到别的地方。

【备份】
设置 -> 关于软件 -> 备份用户数据 / 恢复用户数据。

【开源】
https://github.com/liukexin2/stone-desktop-pet

"""


def prune_stale(dest: Path, src: Path) -> None:
    """删除目标里「源中已不存在」的旧产物。

    例如上一版还没裁剪掉的 Qt 组件与多余语言包。只在源对应的产物目录里
    递归清理，target 顶层的 config/ 与 data/ 不在源里，因此不会被触碰。
    """
    if not dest.is_dir() or not src.is_dir():
        return
    src_names = {p.name for p in src.iterdir()}
    for path in list(dest.iterdir()):
        if path.name not in src_names:
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                try:
                    path.unlink()
                except OSError:
                    pass
        elif path.is_dir() and (src / path.name).is_dir():
            prune_stale(path, src / path.name)


def portable_copy(src: str, dst: str) -> str:
    """复制单个文件，目标已存在时先删再建。

    FAT32 U 盘上「打开已存在文件写入」会 PermissionError，但删除 + 新建、
    os.replace 都正常。所有部署写入都必须走这条路，才能重复部署不报错。
    """
    d = Path(dst)
    if d.exists() and d.is_file():
        d.unlink()
    return shutil.copy2(src, dst)


def atomic_write(path: Path, text: str) -> None:
    """用临时文件 + os.replace 写文本，U 盘与本地盘都可靠。"""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def ensure_default_config(target: Path) -> None:
    """首次运行时程序会自己生成配置；这里预置一份，方便用户直接改。
    已有配置绝不覆盖，保护用户在 U 盘上的个性化设置。"""
    config_dir = target / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    path = config_dir / "settings.json"
    if not path.exists():
        atomic_write(path, json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=2))


def main() -> int:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_TARGET
    if not SOURCE.exists():
        print(f"找不到打包产物：{SOURCE}")
        print("请先运行：python -m PyInstaller Stone.spec --noconfirm --distpath dist_v1.3")
        return 1

    target.mkdir(parents=True, exist_ok=True)
    print(f"组装便携目录：{target}")

    # 复制 onedir 产物（覆盖我们自己的产物，但绝不覆盖用户 config / data）
    for item in SOURCE.iterdir():
        if item.name == "logs":
            continue
        dest = target / item.name
        if item.is_dir():
            shutil.copytree(item, dest, dirs_exist_ok=True, copy_function=portable_copy)
        else:
            portable_copy(str(item), str(dest))

    # 清掉目标里源中已不存在的旧产物（上一版未裁剪的 Qt 组件、多余语言包、
    # 运行日志等），否则升级后体积不会降下来。config/ 与 data/ 不在源里，不会被碰。
    for item in SOURCE.iterdir():
        if item.name == "logs":
            continue
        prune_stale(target / item.name, item)

    # 清掉打包时测试留下的运行日志（_internal/logs），不带给用户
    logs = target / "_internal" / "logs"
    if logs.exists():
        for log in logs.iterdir():
            if log.is_file():
                log.unlink()

    ensure_default_config(target)

    data_dir = target / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    atomic_write(
        data_dir / "README.txt",
        "这个目录存放你的提醒、备忘录和待办数据。\n"
        "整个 Stone_Portable 文件夹拷走时，数据会一起带走。\n",
    )

    docs_dir = target / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    manual = PROJECT_ROOT / "docs" / "USER_MANUAL.md"
    if manual.exists():
        portable_copy(str(manual), str(docs_dir / "USER_MANUAL.md"))
    atomic_write(target / "README.txt", README_TEXT)

    exe = target / "Stone.exe"
    print("完成：", exe)
    total = sum(f.stat().st_size for f in target.rglob("*") if f.is_file())
    print(f"总大小：{total / 1024 / 1024:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
