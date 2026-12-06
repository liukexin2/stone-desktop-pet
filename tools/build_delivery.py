"""按最终交付要求整理 Stone_V1.3/ 汇总目录。

用法：python tools/build_delivery.py

产出（项目根下的 Stone_V1.3/）：
    source/        完整项目源代码
    docs/          中文说明书、修改记录、界面截图
    assets/        全部美术素材（512 PNG / SVG / Sprite Sheet）
    tests/         全部测试
    release/       Stone_Portable/ 便携版
    TEST_REPORT.md 测试报告与交付清单

该目录是本地交付汇总，体积大，已在 .gitignore 中排除，不进 Git 仓库。
"""
from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "Stone_V1.3"
PORTABLE = ROOT / "release" / "Stone_Portable"

SOURCE_ITEMS = [
    "core", "ui", "utils", "tools", "main.py", "requirements.txt",
    "Stone.spec", "run.bat", "build.bat", "pytest.ini",
    "README.md", "LICENSE", "CONTRIBUTING.md", ".gitignore",
]


def copy_dir(src: Path, dst: Path) -> None:
    shutil.copytree(src, dst, dirs_exist_ok=True)


def main() -> int:
    if not PORTABLE.exists():
        print("找不到便携版：", PORTABLE)
        return 1
    OUT.mkdir(parents=True, exist_ok=True)

    source = OUT / "source"
    source.mkdir(exist_ok=True)
    for name in SOURCE_ITEMS:
        p = ROOT / name
        if not p.exists():
            continue
        if p.is_dir():
            copy_dir(p, source / name)
        else:
            shutil.copy2(p, source / name)

    for name in ("docs", "assets", "tests"):
        copy_dir(ROOT / name, OUT / name)
    shutil.copy2(ROOT / "CHANGELOG.md", OUT / "docs" / "CHANGELOG.md")
    shutil.copy2(ROOT / "TEST_REPORT.md", OUT / "TEST_REPORT.md")

    copy_dir(PORTABLE, OUT / "release" / "Stone_Portable")

    (OUT / "README.md").write_text(
        "# Stone 桌面宠物 V1.3.0 —— 最终交付目录\n\n"
        "> 版本说明：任务书中目录名为 Stone_V1.2，但上一版已作为 v1.2.0 发布，\n"
        "> 本次经确认发布为 v1.3.0，故目录相应命名为 Stone_V1.3。\n\n"
        "- `source/` 完整项目源代码（含 tools/、打包配置、一键脚本）\n"
        "- `docs/` 中文使用说明书、修改记录、界面截图\n"
        "- `assets/` 75 帧 512 高清 PNG、76 个 SVG、9 张 Sprite Sheet\n"
        "- `tests/` 135 项自动化测试\n"
        "- `release/Stone_Portable/` 可直接放 U 盘运行的便携版\n"
        "- `TEST_REPORT.md` 测试报告，第七节是完整交付清单\n\n"
        "同一份便携版也已部署到 `G:\\Stone_Portable\\`。\n",
        encoding="utf-8",
    )

    total = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
    n = sum(1 for p in OUT.rglob("*") if p.is_file())
    print(f"交付目录：{OUT}")
    print(f"文件数：{n} | 总大小：{total / 1024 / 1024:.1f} MB")
    for sub in ("source", "docs", "assets", "tests", "release"):
        d = OUT / sub
        s = sum(p.stat().st_size for p in d.rglob("*") if p.is_file())
        print(f"  {sub}/: {s / 1024 / 1024:.2f} MB")
    return 0


if __name__ == "__main__":
    sys_exit = main()
    raise SystemExit(sys_exit)
