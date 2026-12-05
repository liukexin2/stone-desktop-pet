"""导出 Stone 的 SVG 矢量源文件。

PNG 帧由 ui/renderer.py 的矢量母版光栅化生成；这里用同一个母版 +
Qt 的 QSvgGenerator 导出等价的 SVG，所以 SVG 与 PNG **天然完全一致**，
不需要手写一套转换逻辑，也不会出现「源文件和成品长得不一样」的问题。

产物：

    assets/characters/stone/svg/
    ├── stone_master.svg              基准姿态（Idle 第 1 帧），给人改图用
    └── frames/
        ├── idle/frame_001.svg ...    每个 PNG 帧都有对应的 SVG
        ├── blink_001.svg ...         待机变体
        └── ...

运行：python tools/export_svg.py
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtCore import QRect, QSize  # noqa: E402
from PySide6.QtGui import QPainter  # noqa: E402
from PySide6.QtSvg import QSvgGenerator  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core.sprite_animation import CLIPS  # noqa: E402
from tools import build_frames as bf  # noqa: E402

OUT_DIR = bf.OUT_DIR / "svg"


def export_svg(renderer, frame: bf.Frame, path: Path, title: str) -> None:
    """把一帧导出成 SVG。变换与 build_frames.render_frame 完全一致。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    generator = QSvgGenerator()
    generator.setFileName(str(path))
    generator.setSize(QSize(bf.CANVAS, bf.CANVAS))
    generator.setViewBox(QRect(0, 0, bf.CANVAS, bf.CANVAS))
    generator.setTitle(title)
    generator.setDescription(
        "Stone 桌面宠物矢量源文件。白色身体、黑色手绘轮廓、三条内部纹理线。"
    )

    pose, sx, sy, air = frame
    painter = QPainter(generator)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.translate(
        bf.ANCHOR[0] - renderer.anchor.x(),
        bf.ANCHOR[1] - renderer.anchor.y(),
    )
    renderer.draw(painter, pose, sx, sy, air, show_shadow=False)
    painter.end()


def build_all() -> dict:
    renderer = bf._make_renderer()
    sequences = {
        "Idle": bf._idle_frames(),
        "Walk": bf._walk_frames(),
        "Jump": bf._jump_frames(CLIPS["Jump"]),
        "Land": bf._land_frames(CLIPS["Land"]),
        "Happy": bf._happy_frames(),
        "Surprised": bf._surprised_frames(),
        "Sleepy": bf._sleepy_frames(),
        "Sleep": bf._sleep_frames(),
    }
    variants = bf._idle_variants()

    count = 0
    for name, frames in sequences.items():
        for i, frame in enumerate(frames, start=1):
            rel = f"{name.lower()}/frame_{i:03d}.svg"
            export_svg(renderer, frame, OUT_DIR / "frames" / rel, f"Stone - {name} {i}/{len(frames)}")
            count += 1
            if name == "Idle" and i == 1:
                # 基准姿态：给人直接改图用的主源文件
                export_svg(renderer, frame, OUT_DIR / "stone_master.svg", "Stone - 基准姿态")

    for vname, frames in variants.items():
        for i, frame in enumerate(frames, start=1):
            export_svg(
                renderer, frame,
                OUT_DIR / "frames" / "idle" / f"{vname}_{i:03d}.svg",
                f"Stone - Idle 变体 {vname} {i}/{len(frames)}",
            )
            count += 1

    return {"frames": count, "out": OUT_DIR}


def main() -> int:
    app = QApplication(sys.argv)  # noqa: F841 - 绘制需要 QApplication
    stats = build_all()
    print(f"已导出 {stats['frames']} 个 SVG 帧 + 1 个基准源文件")
    print(f"输出目录：{stats['out']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
