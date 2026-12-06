"""生成 v1.4.0 的三个 Release 资产。

用法：
    python tools/make_release_assets.py

产物（都在 release/ 下）：
    Stone_Setup.exe      安装包（由 Inno Setup 编译，已存在则直接复用）
    Stone_Portable.zip   便携版（release/Stone_Portable 的完整压缩）
    Stone_Source.zip     源代码（按 .gitignore 规则排除构建产物与私人数据）

约束：
- 不上传任何私人数据：config/settings.json、data/、logs/、备份目录一律不进包；
- 源码包不包含 dist/build/release 等产物，也不包含 backup/（本地备份）。
"""

from __future__ import annotations

import fnmatch
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RELEASE = PROJECT_ROOT / "release"
PORTABLE_DIR = RELEASE / "Stone_Portable"

# 源码包要排除的路径模式（相对项目根，/ 分隔）
SOURCE_EXCLUDES = [
    "__pycache__/*",
    "*.pyc",
    "*.pyo",
    ".pytest_cache/*",
    ".git/*",
    ".venv/*",
    "venv/*",
    "build/*",
    "build_v*/*",
    "dist/*",
    "dist_v*/*",
    "Stone_V1.3/*",
    "release/*",
    "backup/*",
    "logs/*",
    "data/*",
    "config/settings.json",
    "config/settings.json.broken",
    "config/settings.json.tmp",
    ".vscode/*",
    ".idea/*",
    "Thumbs.db",
    "Desktop.ini",
    ".DS_Store",
    "*.spec.bak",
]

# 便携包里运行期才生成的东西不打进去（避免把测试日志带进发布包）
PORTABLE_EXCLUDES = [
    "_internal/logs/*",
    "data/backups/*",
    "*.broken",
    "*.tmp",
]


def excluded(rel: str, patterns: list[str]) -> bool:
    parts = rel.split("/")
    for pat in patterns:
        if fnmatch.fnmatch(rel, pat):
            return True
        # 目录模式：任意一级命中即排除其下全部内容
        if pat.endswith("/*"):
            head = pat[:-2]
            if head in parts:
                return True
            if any(fnmatch.fnmatch(p, head) for p in parts):
                return True
        elif "/" not in pat and any(fnmatch.fnmatch(p, pat) for p in parts):
            return True
    return False


def add_tree(zf: zipfile.ZipFile, src: Path, arc_root: str, patterns: list[str]) -> int:
    count = 0
    for path in sorted(src.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(src).as_posix()
        if excluded(rel, patterns):
            continue
        zf.write(path, f"{arc_root}/{rel}")
        count += 1
    return count


def main() -> int:
    RELEASE.mkdir(parents=True, exist_ok=True)

    # ---- 便携版 ----
    if not PORTABLE_DIR.exists():
        print(f"缺少 {PORTABLE_DIR}，先运行 tools/build_portable.py")
        return 1
    portable_zip = RELEASE / "Stone_Portable.zip"
    if portable_zip.exists():
        portable_zip.unlink()
    with zipfile.ZipFile(portable_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        n = add_tree(zf, PORTABLE_DIR, "Stone_Portable", PORTABLE_EXCLUDES)
    print(f"Stone_Portable.zip  {n} 文件  {portable_zip.stat().st_size / 1024 / 1024:.2f} MiB")

    # ---- 源代码 ----
    source_zip = RELEASE / "Stone_Source.zip"
    if source_zip.exists():
        source_zip.unlink()
    with zipfile.ZipFile(source_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        n = add_tree(zf, PROJECT_ROOT, "stone-desktop-pet", SOURCE_EXCLUDES)
    print(f"Stone_Source.zip  {n} 文件  {source_zip.stat().st_size / 1024 / 1024:.2f} MiB")

    # ---- 安装包 ----
    setup = RELEASE / "Stone_Setup.exe"
    if setup.exists():
        print(f"Stone_Setup.exe  {setup.stat().st_size / 1024 / 1024:.2f} MiB（复用已编译产物）")
    else:
        print("缺少 Stone_Setup.exe，先运行 ISCC.exe installer/Stone.iss")
        return 1

    # ---- 私密性自检 ----
    print("\n=== 私密性自检 ===")
    bad = []
    with zipfile.ZipFile(source_zip) as zf:
        for name in zf.namelist():
            low = name.lower()
            segs = low.split("/")
            # 只看目录段，避免把 build.bat / build_portable.py 这类文件名误判
            if (
                "data" in segs
                or "logs" in segs
                or "backup" in segs
                or any(s.startswith("dist") for s in segs)
                or any(s.startswith("build_v") for s in segs)
                or "build" in segs
                or low.endswith("config/settings.json")
            ):
                bad.append(name)
    if bad:
        print("发现不该进包的文件：")
        for b in bad[:20]:
            print("  ", b)
        return 1
    print("通过：源码包不含 data / 私人配置 / 日志 / 备份 / 构建产物")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
