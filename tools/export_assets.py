"""导出 Stone 的角色预览图（透明 PNG）与表情一览图。

运行方式：
    python tools/export_assets.py

产物：
    assets/characters/stone_*.png   各种表情的透明 PNG（参考 / 备用素材）
    assets/effects/*.png            星星、汗滴、zzz 特效的透明 PNG
    logs/preview_sheet.png          表情一览图（带浅色背景，方便肉眼检查）

程序运行时并不读取这些图片——Stone 完全由 ui/renderer.py 实时矢量绘制。
这个脚本的作用是：1) 方便核对造型；2) 需要静态素材时可以直接用。
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtCore import QByteArray, QBuffer, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core.animation import Pose  # noqa: E402
from ui.renderer import StoneRenderer  # noqa: E402

BODY_W = 140
BODY_H = 100

# 名称 → (Pose, 形变 x, 形变 y, 离地高度)
POSES = {
    "idle": (Pose(), 1.0, 1.0, 0.0),
    "walk": (Pose(mouth_smile=0.35, look=0.5, tilt=3.0, bob=-1.5), 1.0, 1.0, 0.0),
    "jump": (Pose(mouth_open=0.55, mouth_smile=0.2), 0.88, 1.14, 120.0),
    "land": (Pose(eye_open=0.12, mouth_open=0.15), 1.16, 0.84, 0.0),
    "happy": (Pose(eye_happy=1.0, blush=1.0, mouth_smile=1.0, stars=1.0, phase=0.4), 1.0, 1.0, 0.0),
    "surprised": (Pose(eye_wide=1.0, mouth_open=1.0, sweat=1.0, look=0.0, phase=0.2), 1.0, 1.0, 0.0),
    "sleepy": (Pose(eye_open=0.3, look=0.0), 1.0, 1.0, 0.0),
    "sleep": (Pose(eye_open=0.0, zzz=1.0, look=0.0, phase=0.6), 1.0, 1.0, 0.0),
}


def render_pose(name: str, pose: Pose, sx: float, sy: float, air: float) -> QImage:
    """渲染单个表情为透明 PNG。"""
    renderer = StoneRenderer(BODY_W, BODY_H)
    image = QImage(renderer.window_width, renderer.window_height, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing, True)
    renderer.draw(painter, pose, sx, sy, air, show_shadow=True)
    painter.end()
    return image


def export_characters(out_dir: Path) -> list:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, (pose, sx, sy, air) in POSES.items():
        image = render_pose(name, pose, sx, sy, air)
        path = out_dir / f"stone_{name}.png"
        image.save(str(path))
        paths.append(path)
    return paths


def export_effects(out_dir: Path) -> list:
    """单独导出特效贴图（复用渲染器里的画法）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    renderer = StoneRenderer(BODY_W, BODY_H)
    paths = []

    # 星星
    image = QImage(64, 64, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing, True)
    renderer._draw_star(painter, QPointF(32, 32), 22, 0.0)
    painter.end()
    path = out_dir / "star.png"
    image.save(str(path))
    paths.append(path)

    # 汗滴
    image = QImage(64, 64, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing, True)
    pose = Pose(sweat=1.0, phase=0.0)
    painter.translate(-renderer.anchor.x() + 32, -renderer.anchor.y() + 40)
    renderer._draw_sweat(painter, renderer.anchor, pose)
    painter.end()
    path = out_dir / "sweat.png"
    image.save(str(path))
    paths.append(path)

    return paths


def export_sheet(out_path: Path, images: dict) -> None:
    """把所有表情拼成一张带浅色背景的一览图。"""
    cols = 4
    rows = (len(images) + cols - 1) // cols
    cell_w, cell_h = 300, 240
    sheet = QImage(cols * cell_w, rows * cell_h, QImage.Format_ARGB32)
    sheet.fill(QColor(236, 240, 245))

    painter = QPainter(sheet)
    painter.setRenderHint(QPainter.Antialiasing, True)
    for index, (name, image) in enumerate(images.items()):
        col, row = index % cols, index // cols
        x = col * cell_w + (cell_w - image.width()) // 2
        y = row * cell_h + (cell_h - image.height()) // 2
        # 画一条"地面线"，方便看出阴影与离地效果
        ground_y = row * cell_h + cell_h - 42
        painter.setPen(QColor(200, 206, 214))
        painter.drawLine(col * cell_w + 20, ground_y, (col + 1) * cell_w - 20, ground_y)
        painter.drawImage(QPointF(x, y), image)
        painter.setPen(QColor(60, 66, 74))
        painter.drawText(col * cell_w + 16, row * cell_h + 26, name)
    painter.end()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(str(out_path))


def export_icon(out_path: Path, sizes=(16, 32, 48, 64, 128, 256)) -> Path:
    """生成 Windows 图标（.ico），内部用 PNG 编码。

    ICO 格式很简单：文件头 + 每个尺寸一条目录项 + 图片数据，
    这里直接手写，避免依赖第三方库。
    """
    entries = []
    for size in sizes:
        renderer = StoneRenderer(BODY_W, BODY_H)
        image = QImage(size, size, QImage.Format_ARGB32)
        image.fill(Qt.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.Antialiasing, True)
        # 把整只石头（含特效边距）等比缩放塞进方形画布
        scale = size / max(renderer.window_width, renderer.window_height)
        painter.scale(scale, scale)
        painter.translate(
            (size / scale - renderer.window_width) / 2.0,
            (size / scale - renderer.window_height) / 2.0,
        )
        renderer.draw(painter, Pose(), 1.0, 1.0, 0.0, show_shadow=False)
        painter.end()

        buffer = QByteArray()
        buf = QBuffer(buffer)
        buf.open(QBuffer.WriteOnly)
        image.save(buf, "PNG")
        buf.close()
        entries.append((size, bytes(buffer)))

    header = struct.pack("<HHH", 0, 1, len(entries))
    offset = 6 + 16 * len(entries)
    directory = b""
    data = b""
    for size, payload in entries:
        dimension = 0 if size >= 256 else size
        directory += struct.pack(
            "<BBBBHHII", dimension, dimension, 0, 0, 1, 32, len(payload), offset
        )
        data += payload
        offset += len(payload)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(header + directory + data)
    return out_path


def main() -> int:
    app = QApplication(sys.argv)  # noqa: F841 - 绘制需要 QApplication
    images = {
        name: render_pose(name, pose, sx, sy, air)
        for name, (pose, sx, sy, air) in POSES.items()
    }
    export_characters(PROJECT_ROOT / "assets" / "characters")
    export_effects(PROJECT_ROOT / "assets" / "effects")
    export_icon(PROJECT_ROOT / "assets" / "characters" / "stone.ico")
    export_sheet(PROJECT_ROOT / "logs" / "preview_sheet.png", images)
    print("已导出角色预览图、图标与表情一览图：logs/preview_sheet.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
