"""生成 README 用的展示图（不含任何真实桌面内容，可安全公开）。

运行方式：
    python tools/make_docs_images.py

产物：
    docs/hero.png          首屏主图：一只大号 Stone + 几只小号表情
    docs/expressions.png   八种表情一览
    docs/walk.png          跳跃 → 下落 → 落地 三个瞬间

背景全部是程序自己画的渐变与"假任务栏"，不抓真实桌面，
所以图里不会带出任何本机窗口、路径或聊天内容。
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPen  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core.animation import Pose  # noqa: E402
from ui.renderer import StoneRenderer  # noqa: E402

BODY_W = 140
BODY_H = 100
DOCS_DIR = PROJECT_ROOT / "docs"

# 名称 → (Pose, 横向形变, 纵向形变, 离地高度)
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

LABELS = {
    "idle": "待机 Idle",
    "walk": "走路 Walk",
    "jump": "跳跃 Jump",
    "land": "落地 Land",
    "happy": "开心 Happy",
    "surprised": "惊讶 Surprised",
    "sleepy": "困倦 Sleepy",
    "sleep": "睡觉 Sleep",
}


def render_pose(pose: Pose, sx: float, sy: float, air: float, scale: float = 1.0) -> QImage:
    """渲染单个姿态为透明图，scale 用来放大展示。"""
    renderer = StoneRenderer(BODY_W, BODY_H)
    width = int(renderer.window_width * scale)
    height = int(renderer.window_height * scale)
    image = QImage(width, height, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.scale(scale, scale)
    renderer.draw(painter, pose, sx, sy, air, show_shadow=True)
    painter.end()
    return image


def paint_backdrop(painter: QPainter, width: int, height: int, taskbar: bool = True) -> int:
    """画一个柔和的"假桌面"背景，返回地面线的 y 坐标。"""
    gradient = QLinearGradient(0, 0, 0, height)
    gradient.setColorAt(0.0, QColor(232, 238, 246))
    gradient.setColorAt(1.0, QColor(206, 216, 230))
    painter.fillRect(0, 0, width, height, gradient)

    bar_h = 44 if taskbar else 0
    ground_y = height - bar_h
    if taskbar:
        painter.fillRect(0, ground_y, width, bar_h, QColor(244, 246, 250))
        painter.setPen(QPen(QColor(210, 216, 226), 1))
        painter.drawLine(0, ground_y, width, ground_y)
        # 几个假图标，只为示意"这是任务栏"
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(206, 213, 224))
        for index in range(5):
            painter.drawRoundedRect(
                QRectF(24 + index * 40, ground_y + 12, 20, 20), 5, 5
            )
    return ground_y


def draw_label(painter: QPainter, text: str, x: float, y: float, size: int = 15) -> None:
    painter.setPen(QColor(74, 84, 98))
    font = QFont("Microsoft YaHei UI", size)
    painter.setFont(font)
    painter.drawText(QPointF(x, y), text)


def make_hero(out_path: Path) -> None:
    """首屏主图：左侧一只大号 Stone，右侧三只小号表情。"""
    width, height = 1440, 520
    sheet = QImage(width, height, QImage.Format_ARGB32)
    painter = QPainter(sheet)
    painter.setRenderHint(QPainter.Antialiasing, True)
    ground_y = paint_backdrop(painter, width, height)

    big = render_pose(*POSES["idle"], scale=2.2)
    painter.drawImage(QPointF(60, ground_y - big.height() + 4), big)

    # 三只小号表情，间距按图片实际宽度算，保证不出画布右边
    small = [("happy", 680), ("jump", 925), ("sleep", 1170)]
    for name, x in small:
        pose, sx, sy, air = POSES[name]
        image = render_pose(pose, sx, sy, air, scale=0.95)
        painter.drawImage(QPointF(x, ground_y - image.height() + 4), image)

    draw_label(painter, "Stone 桌面宠物", 60, 62, 26)
    draw_label(painter, "一块住在 Windows 桌面上的小石头", 60, 96, 15)
    painter.end()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(str(out_path))


def make_expressions(out_path: Path) -> None:
    """八种表情一览，两行四列。"""
    cols, rows = 4, 2
    cell_w, cell_h = 300, 250
    sheet = QImage(cols * cell_w, rows * cell_h, QImage.Format_ARGB32)
    painter = QPainter(sheet)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.fillRect(0, 0, sheet.width(), sheet.height(), QColor(238, 242, 248))

    for index, name in enumerate(POSES):
        pose, sx, sy, air = POSES[name]
        col, row = index % cols, index // cols
        image = render_pose(pose, sx, sy, air, scale=1.15)
        x = col * cell_w + (cell_w - image.width()) / 2.0
        ground_y = row * cell_h + cell_h - 52
        painter.setPen(QPen(QColor(204, 211, 222), 1))
        painter.drawLine(
            col * cell_w + 24, ground_y, (col + 1) * cell_w - 24, ground_y
        )
        painter.drawImage(QPointF(x, ground_y - image.height() + 4), image)
        draw_label(painter, LABELS[name], col * cell_w + 24, row * cell_h + 34)
    painter.end()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(str(out_path))


def make_jump_strip(out_path: Path) -> None:
    """跳跃 → 下落 → 落地 三个瞬间，说明形变效果。"""
    steps = [
        ("起跳（身体被拉长）", Pose(mouth_open=0.55, mouth_smile=0.2), 0.88, 1.14, 130.0),
        ("下落", Pose(eye_wide=0.5, mouth_open=0.3), 0.92, 1.10, 90.0),
        ("落地（身体被压扁）", Pose(eye_open=0.12, mouth_open=0.15), 1.16, 0.84, 0.0),
    ]
    cell_w, cell_h = 320, 300
    sheet = QImage(cell_w * len(steps), cell_h, QImage.Format_ARGB32)
    painter = QPainter(sheet)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.fillRect(0, 0, sheet.width(), sheet.height(), QColor(238, 242, 248))

    for index, (label, pose, sx, sy, air) in enumerate(steps):
        image = render_pose(pose, sx, sy, air, scale=1.2)
        ground_y = cell_h - 56
        painter.setPen(QPen(QColor(204, 211, 222), 1))
        painter.drawLine(index * cell_w + 24, ground_y, (index + 1) * cell_w - 24, ground_y)
        x = index * cell_w + (cell_w - image.width()) / 2.0
        painter.drawImage(QPointF(x, ground_y - image.height() + 4), image)
        draw_label(painter, label, index * cell_w + 24, 36)
    painter.end()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(str(out_path))


def main() -> int:
    app = QApplication(sys.argv)  # noqa: F841 - 绘制需要 QApplication
    make_hero(DOCS_DIR / "hero.png")
    make_expressions(DOCS_DIR / "expressions.png")
    make_jump_strip(DOCS_DIR / "jump.png")
    print("已生成展示图：docs/hero.png、docs/expressions.png、docs/jump.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
