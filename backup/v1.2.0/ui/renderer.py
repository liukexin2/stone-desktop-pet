"""Stone 的矢量绘制器（QPainter）。

全部用代码画，不依赖任何图片素材：
- 身体：一条手绘感的闭合曲线（Catmull-Rom 平滑），白色填充 + 黑色描边；
- 脸部：两颗黑色圆眼睛 + 一个 ω 形嘴巴，位置与参考图一致；
- 装饰：内部排线、腮红、星星、汗滴、zzz、脚下阴影。

坐标系：本地坐标原点是「脚底中心」，身体向上延伸到 y = -height。
绘制时由调用方传入窗口内的锚点（脚底中心），缩放 / 旋转都围绕锚点进行，
这样压扁时脚底始终贴地。
"""

from __future__ import annotations

import math
from typing import List, Sequence, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)

from core.animation import Pose

# ---------------------------------------------------------------------------
# 参考图轮廓（归一化坐标：x ∈ [-1,1] 对应半宽，y ∈ [-1,1] 对应半高，-1 为顶部）
# 形状特征：顶部圆拱、左右略鼓、底部扁平，整体扁圆。
# ---------------------------------------------------------------------------
_BODY_POINTS: Sequence[Tuple[float, float]] = (
    (-0.09, -1.00),   # 顶部
    (0.55, -0.78),
    (0.89, -0.18),
    (1.00, 0.41),
    (0.82, 0.85),     # 右下角
    (0.29, 0.99),     # 底部
    (-0.47, 0.93),
    (-0.89, 0.63),    # 左下角
    (-1.00, 0.14),
    (-0.77, -0.46),
    (-0.43, -0.89),
)

# 身体内部的手绘排线（归一化坐标的三点曲线）
_HATCHES: Sequence[Sequence[Tuple[float, float]]] = (
    ((0.58, -0.52), (0.68, -0.38), (0.70, -0.20)),   # 右上
    ((-0.80, 0.36), (-0.72, 0.56), (-0.55, 0.70)),   # 左下
    ((0.40, 0.80), (0.50, 0.78), (0.60, 0.70)),      # 右下短线
)

# 特效位置（归一化：x 相对半宽，y 相对半高，原点在脚底中心）
_STAR_SPOTS: Sequence[Tuple[float, float, float]] = (
    (-0.72, -2.02, 0.105),
    (0.02, -2.30, 0.135),
    (0.74, -2.00, 0.095),
)
_ZZZ_GLYPHS: Sequence[Tuple[float, float, float]] = (
    (0.42, -2.12, 0.15),
    (0.76, -2.42, 0.20),
    (1.10, -2.76, 0.26),
)
_SWEAT_SPOT = (0.98, -1.55, 0.075)   # x, y, 半径（相对半宽）
_SWEAT_SLIDE = 16.0                  # 汗滴下滑距离（像素）

_INK = QColor(26, 26, 26)          # 描边墨色
_BODY_FILL = QColor(255, 255, 255)  # 身体纯白
_BLUSH = QColor(255, 154, 168)
_STAR = QColor(255, 200, 61)
_SWEAT = QColor(142, 201, 240)


def _catmull_rom_closed(points: Sequence[Tuple[float, float]]) -> QPainterPath:
    """把一串点用 Catmull-Rom 样条连成闭合平滑曲线。"""
    path = QPainterPath()
    n = len(points)
    path.moveTo(*points[0])
    for i in range(n):
        p0 = points[(i - 1) % n]
        p1 = points[i]
        p2 = points[(i + 1) % n]
        p3 = points[(i + 2) % n]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6.0, p1[1] + (p2[1] - p0[1]) / 6.0)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6.0, p2[1] - (p3[1] - p1[1]) / 6.0)
        path.cubicTo(c1[0], c1[1], c2[0], c2[1], p2[0], p2[1])
    path.closeSubpath()
    return path


class StoneRenderer:
    """负责把 Pose 画成 Stone。尺寸变化时调用 set_size 重建缓存路径。"""

    def __init__(self, width: float, height: float) -> None:
        self.set_size(width, height)

    # ------------------------------ 尺寸 ------------------------------
    def set_size(self, width: float, height: float) -> None:
        """重建与尺寸相关的缓存（身体路径、排线、窗口边距）。"""
        self.width = float(width)
        self.height = float(height)
        self.hw = self.width / 2.0
        self.hh = self.height / 2.0

        # 窗口边距：给星星、zzz、汗滴、阴影留出空间
        self.margin_x = int(round(self.width * 0.40))
        self.margin_top = int(round(self.height * 0.55))
        self.margin_bottom = int(round(self.height * 0.24))
        self.window_width = int(round(self.width)) + 2 * self.margin_x
        self.window_height = int(round(self.height)) + self.margin_top + self.margin_bottom
        # 脚底中心在窗口内的位置
        self.anchor = QPointF(self.window_width / 2.0, self.window_height - self.margin_bottom)

        self._body_path = self._build_body(jitter=0.0)
        self._sketch_path = self._build_body(jitter=1.0)
        self._hatch_paths = [self._build_hatch(points) for points in _HATCHES]
        self._outline_width = max(2.0, self.width * 0.026)

    def _to_local(self, nx: float, ny: float) -> Tuple[float, float]:
        """归一化坐标 → 本地坐标（原点为脚底中心）。"""
        return nx * self.hw, (ny - 1.0) * self.hh

    def _build_body(self, jitter: float) -> QPainterPath:
        """生成身体轮廓。jitter>0 时给每个点加一点固定偏移，模拟手绘的随意感。"""
        pts: List[Tuple[float, float]] = []
        for index, (nx, ny) in enumerate(_BODY_POINTS):
            # 用确定性的伪随机偏移，保证每次重建结果一致（不会闪烁）
            dx = math.sin(index * 12.9898 + jitter * 4.1) * 0.016 * jitter
            dy = math.cos(index * 78.233 + jitter * 2.7) * 0.022 * jitter
            pts.append(self._to_local(nx + dx, ny + dy))
        return _catmull_rom_closed(pts)

    def _build_hatch(self, points: Sequence[Tuple[float, float]]) -> QPainterPath:
        p0, p1, p2 = (self._to_local(*p) for p in points)
        path = QPainterPath()
        path.moveTo(*p0)
        path.quadTo(p1[0], p1[1], p2[0], p2[1])
        return path

    # ------------------------------ 命中测试 ------------------------------
    def hit_path(self, scale_x: float = 1.0, scale_y: float = 1.0) -> QPainterPath:
        """返回当前形变下的身体命中区域（窗口坐标）。

        每次都按当前缩放重新生成曲线（只有 11 个控制点，开销很小）。
        命中区域比可见身体略大一圈，保证描边和抗锯齿边缘也能点中。
        """
        grow = 1.08
        points = []
        for nx, ny in _BODY_POINTS:
            local_x = nx * self.hw * grow * scale_x
            local_y = (ny - 1.0) * self.hh * grow * scale_y
            points.append((self.anchor.x() + local_x, self.anchor.y() + local_y))
        return _catmull_rom_closed(points)

    def hit_test(self, point: QPointF, scale_x: float = 1.0, scale_y: float = 1.0) -> bool:
        """判断窗口坐标 point 是否落在 Stone 身上。"""
        return self.hit_path(scale_x, scale_y).contains(point)

    def effect_rects(self, pose: Pose) -> List[QRectF]:
        """返回当前可见特效占据的矩形（窗口坐标），用于生成窗口遮罩。"""
        rects: List[QRectF] = []
        hw, hh = self.hw, self.hh
        ax, ay = self.anchor.x(), self.anchor.y()

        if pose.stars > 0.02:
            for nx, ny, size in _STAR_SPOTS:
                r = size * hw * 1.35
                cx, cy = ax + nx * hw, ay + ny * hh
                rects.append(QRectF(cx - r, cy - r, r * 2, r * 2))

        if pose.zzz > 0.02:
            for nx, ny, size in _ZZZ_GLYPHS:
                r = size * hw * 0.9
                cx, cy = ax + nx * hw, ay + ny * hh
                rects.append(QRectF(cx - r, cy - r, r * 2, r * 2))

        if pose.sweat > 0.02:
            nx, ny, radius = _SWEAT_SPOT
            r = radius * hw * 1.4
            cx = ax + nx * hw
            top = ay + ny * hh - r * 2.4
            rects.append(QRectF(cx - r, top, r * 2, r * 4 + _SWEAT_SLIDE))

        return rects

    def shadow_rect(self) -> QRectF:
        """脚下阴影可能占据的区域（窗口坐标）：脚底以下直到窗口底部。"""
        hw = self.hw
        return QRectF(
            self.anchor.x() - hw * 0.95,
            self.anchor.y() - 2,
            hw * 1.9,
            max(4.0, self.window_height - self.anchor.y() + 2),
        )

    # ------------------------------ 绘制 ------------------------------
    def draw(
        self,
        painter: QPainter,
        pose: Pose,
        scale_x: float = 1.0,
        scale_y: float = 1.0,
        air_height: float = 0.0,
        show_shadow: bool = True,
    ) -> None:
        """在 painter 上绘制一帧。painter 的坐标原点是窗口左上角。"""
        anchor = self.anchor

        if show_shadow:
            self._draw_shadow(painter, anchor, air_height, scale_x)

        painter.save()
        painter.translate(anchor)
        painter.rotate(pose.tilt)
        painter.translate(0.0, -pose.bob)
        painter.scale(scale_x, scale_y)

        self._draw_body(painter)
        self._draw_face(painter, pose)
        painter.restore()

        # 特效不受身体缩放影响，画在窗口坐标里
        if pose.stars > 0.01:
            self._draw_stars(painter, anchor, pose)
        if pose.sweat > 0.01:
            self._draw_sweat(painter, anchor, pose)
        if pose.zzz > 0.01:
            self._draw_zzz(painter, anchor, pose)

    # ---- 阴影 ----
    def _draw_shadow(
        self, painter: QPainter, anchor: QPointF, air_height: float, scale_x: float
    ) -> None:
        """脚下的阴影：离地越高越小越淡。"""
        shrink = max(0.3, 1.0 - air_height / 420.0)
        half_w = self.hw * 0.82 * shrink * scale_x
        half_h = max(2.0, self.hh * 0.13 * shrink)
        center_y = anchor.y() + air_height + half_h * 0.4
        rect = QRectF(anchor.x() - half_w, center_y - half_h, half_w * 2, half_h * 2)
        painter.save()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(0, 0, 0, int(52 * shrink))))
        painter.drawEllipse(rect)
        painter.restore()

    # ---- 身体 ----
    def _draw_body(self, painter: QPainter) -> None:
        painter.setRenderHint(QPainter.Antialiasing, True)

        # 白色填充
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(_BODY_FILL))
        painter.drawPath(self._body_path)

        # 主描边：圆头圆角，模拟马克笔的手绘线条
        pen = QPen(_INK, self._outline_width)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(self._body_path)

        # 第二遍细线：略微抖动，让轮廓有"画了两笔"的手绘感
        sketch_pen = QPen(QColor(26, 26, 26, 140), self._outline_width * 0.45)
        sketch_pen.setCapStyle(Qt.RoundCap)
        painter.setPen(sketch_pen)
        painter.drawPath(self._sketch_path)

        # 内部排线
        hatch_pen = QPen(_INK, max(1.4, self._outline_width * 0.55))
        hatch_pen.setCapStyle(Qt.RoundCap)
        painter.setPen(hatch_pen)
        for path in self._hatch_paths:
            painter.drawPath(path)

    # ---- 脸 ----
    def _draw_face(self, painter: QPainter, pose: Pose) -> None:
        hw, hh = self.hw, self.hh
        eye_y = -0.90 * hh
        eye_dx = 0.27 * hw
        look_offset = 0.10 * hw * pose.look
        eye_r = 0.055 * hw

        # 腮红（画在眼睛下方）
        if pose.blush > 0.01:
            painter.save()
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(_BLUSH))
            painter.setOpacity(0.55 * pose.blush)
            for side in (-1, 1):
                cx = look_offset + side * (eye_dx + 0.08 * hw)
                rect = QRectF(cx - 0.15 * hw, eye_y + 0.16 * hh, 0.30 * hw, 0.13 * hh)
                painter.drawEllipse(rect)
            painter.restore()

        ink_pen = QPen(_INK, max(1.6, self._outline_width * 0.75))
        ink_pen.setCapStyle(Qt.RoundCap)

        # 眼睛
        for side in (-1, 1):
            ex = look_offset + side * eye_dx
            r = eye_r * (1.0 + 0.55 * pose.eye_wide)
            open_factor = max(0.0, min(1.0, pose.eye_open))

            # 正常睁眼：黑色圆点，眨眼时纵向压扁
            circle_alpha = open_factor * (1.0 - pose.eye_happy)
            if circle_alpha > 0.02:
                painter.save()
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(_INK))
                painter.setOpacity(circle_alpha)
                ry = r * max(0.18, open_factor)
                painter.drawEllipse(QRectF(ex - r, eye_y - ry, r * 2, ry * 2))
                # 惊讶时加一点高光
                if pose.eye_wide > 0.3:
                    painter.setBrush(QBrush(QColor(255, 255, 255)))
                    painter.setOpacity(circle_alpha * (pose.eye_wide - 0.3) / 0.7)
                    hr = r * 0.30
                    painter.drawEllipse(QRectF(ex - r * 0.45 - hr, eye_y - r * 0.45 - hr, hr * 2, hr * 2))
                painter.restore()

            # 闭眼：一条向下弯的短线
            closed_alpha = (1.0 - open_factor) * (1.0 - pose.eye_happy)
            if closed_alpha > 0.02:
                painter.save()
                painter.setOpacity(closed_alpha)
                painter.setPen(ink_pen)
                painter.setBrush(Qt.NoBrush)
                path = QPainterPath()
                path.moveTo(ex - r * 1.15, eye_y - r * 0.1)
                path.quadTo(ex, eye_y + r * 0.75, ex + r * 1.15, eye_y - r * 0.1)
                painter.drawPath(path)
                painter.restore()

            # 笑眼：向上弯的弧线
            if pose.eye_happy > 0.02:
                painter.save()
                painter.setOpacity(pose.eye_happy)
                painter.setPen(ink_pen)
                painter.setBrush(Qt.NoBrush)
                path = QPainterPath()
                path.moveTo(ex - r * 1.2, eye_y + r * 0.35)
                path.quadTo(ex, eye_y - r * 1.25, ex + r * 1.2, eye_y + r * 0.35)
                painter.drawPath(path)
                painter.restore()

        # 嘴：ω 形；张嘴时变成小圆圈
        mouth_x = look_offset * 0.6
        mouth_y = eye_y + 0.17 * hh
        mw = 0.135 * hw * (1.0 + 0.35 * pose.mouth_smile)
        md = 0.065 * hh
        lift = pose.mouth_smile * 0.05 * hh
        if pose.mouth_open < 0.98:
            painter.save()
            painter.setOpacity(1.0 - pose.mouth_open)
            painter.setPen(ink_pen)
            painter.setBrush(Qt.NoBrush)
            path = QPainterPath()
            path.moveTo(mouth_x - mw, mouth_y - lift)
            path.quadTo(mouth_x - mw * 0.5, mouth_y + md * 2.0, mouth_x, mouth_y - lift * 0.3)
            path.quadTo(mouth_x + mw * 0.5, mouth_y + md * 2.0, mouth_x + mw, mouth_y - lift)
            painter.drawPath(path)
            painter.restore()
        if pose.mouth_open > 0.02:
            painter.save()
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(_INK))
            painter.setOpacity(pose.mouth_open)
            rx = 0.075 * hw * (0.55 + 0.45 * pose.mouth_open)
            ry = 0.10 * hh * pose.mouth_open
            painter.drawEllipse(QRectF(mouth_x - rx, mouth_y + 0.02 * hh - ry, rx * 2, ry * 2))
            painter.restore()

    # ---- 星星 ----
    def _draw_stars(self, painter: QPainter, anchor: QPointF, pose: Pose) -> None:
        hw, hh = self.hw, self.hh
        painter.save()
        painter.setOpacity(min(1.0, pose.stars))
        for index, (nx, ny, size) in enumerate(_STAR_SPOTS):
            center = QPointF(anchor.x() + nx * hw, anchor.y() + ny * hh)
            radius = size * hw
            rotation = pose.phase * 1.6 + index * 0.9
            self._draw_star(painter, center, radius, rotation)
        painter.restore()

    def _draw_star(self, painter: QPainter, center: QPointF, radius: float, rotation: float) -> None:
        polygon = QPolygonF()
        for i in range(10):
            angle = rotation + i * math.pi / 5.0 - math.pi / 2.0
            r = radius if i % 2 == 0 else radius * 0.45
            polygon.append(QPointF(center.x() + math.cos(angle) * r, center.y() + math.sin(angle) * r))
        pen = QPen(_INK, max(1.2, self._outline_width * 0.5))
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(QBrush(_STAR))
        painter.drawPolygon(polygon)

    # ---- 汗滴 ----
    def _draw_sweat(self, painter: QPainter, anchor: QPointF, pose: Pose) -> None:
        hw, hh = self.hw, self.hh
        # 汗滴沿着头侧缓缓下滑
        slide = (pose.phase * 14.0) % _SWEAT_SLIDE
        nx, ny, radius = _SWEAT_SPOT
        cx = anchor.x() + nx * hw
        cy = anchor.y() + ny * hh + slide
        r = radius * hw
        path = QPainterPath()
        path.moveTo(cx, cy - r * 2.1)
        path.cubicTo(cx + r * 1.1, cy - r * 0.6, cx + r, cy + r, cx, cy + r)
        path.cubicTo(cx - r, cy + r, cx - r * 1.1, cy - r * 0.6, cx, cy - r * 2.1)
        painter.save()
        painter.setOpacity(min(1.0, pose.sweat))
        pen = QPen(_INK, max(1.2, self._outline_width * 0.45))
        painter.setPen(pen)
        painter.setBrush(QBrush(_SWEAT))
        painter.drawPath(path)
        painter.restore()

    # ---- zzz ----
    def _draw_zzz(self, painter: QPainter, anchor: QPointF, pose: Pose) -> None:
        hw, hh = self.hw, self.hh
        pen = QPen(_INK, max(1.6, self._outline_width * 0.6))
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.save()
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        for index, (nx, ny, size) in enumerate(_ZZZ_GLYPHS):
            # 每个 z 缓慢上下飘动
            drift = math.sin(pose.phase * 1.4 + index * 1.1) * 0.05 * hh
            cx = anchor.x() + nx * hw
            cy = anchor.y() + ny * hh + drift
            s = size * hw
            path = QPainterPath()
            path.moveTo(cx - s * 0.5, cy - s * 0.5)
            path.lineTo(cx + s * 0.5, cy - s * 0.5)
            path.lineTo(cx - s * 0.5, cy + s * 0.5)
            path.lineTo(cx + s * 0.5, cy + s * 0.5)
            painter.setOpacity(min(1.0, pose.zzz) * (0.55 + 0.15 * index))
            painter.drawPath(path)
        painter.restore()
