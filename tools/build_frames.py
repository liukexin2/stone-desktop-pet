"""生成 Stone 的逐帧动画 PNG 序列与 Sprite Sheet。

## 为什么用程序生成而不是手绘

需求要求「身体轮廓、纹理、五官在所有动画中保持一致」「纹理必须跟随身体变形」。
手绘 60 多帧很难保证一致；这里用 V1.0 的矢量渲染器（ui/renderer.py）作为**母版**，
逐帧喂入不同的 Pose 参数与形变量，渲染成 PNG。这样：

- 轮廓、描边粗细、三条内部纹理线、五官位置全部来自同一份代码 → 天然一致；
- 纹理线画在身体路径内部，跟着 scale 一起变形 → 满足「纹理跟随身体变形」；
- 每一帧都是真透明（ARGB32 + 透明填充），不会有白底或棋盘格。

## 关键设计

- **统一画布**：所有帧都是 CANVAS×CANVAS，脚底中心锚点固定在 ANCHOR。
  这样切换动作时角色位置不会跳动。
- **特效烘进帧里**：星星 / 汗滴 / zzz 属于对应帧（需求明确要求），
  不再由运行时单独绘制。阴影**不烘进帧**——必须随物理离地高度实时变化，
  所以由 ui/sprite_renderer.py 运行时单独绘制。
- **Jump / Land 的形变由物理量决定**：生成时按「竖直速度 → 帧」的映射排布，
  与 core/sprite_animation.py 的选帧逻辑一一对应。

## 产物

    assets/characters/stone/
    ├── manifest.json            帧数 / 帧率 / 锚点 / 画布尺寸（运行时读它）
    ├── idle/frame_001.png ...   各动作独立帧
    ├── idle/blink_001.png ...   待机变体帧
    ├── walk/ jump/ land/ happy/ surprised/ sleepy/ sleep/
    └── sheets/
        ├── stone_all.png        全部动作总览
        └── <动作>.png           单动作条带

运行：python tools/build_frames.py
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Dict, List, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core.animation import Pose  # noqa: E402
from core.sprite_animation import CLIPS, ClipSpec  # noqa: E402
from ui.renderer import StoneRenderer, _BODY_POINTS  # noqa: E402

# ---------------------------------------------------------------------------
# 画布与锚点。所有帧必须一致，否则切换动作时角色会跳动。
# ---------------------------------------------------------------------------
BODY_W = 280.0
BODY_H = 200.0
# V1.3 高清素材：512×512 画布。
# 关键点：这是用矢量渲染器**重新绘制**的高清帧，不是把 256 的 PNG 插值放大。
# 画布放大 2 倍、身体放大 2 倍，所有轮廓 / 纹理 / 五官都按 2 倍精度重新光栅化，
# 所以缩小到窗口尺寸显示时边缘依然干净。
CANVAS = 512
# 脚底中心在画布里的位置：左右居中；上方留 432px 给特效，下方留 80px 给阴影。
# 身体顶部在 y=232，距画布顶部 232px；最高的 zzz 大约在 y=30，
# 四周都有充足安全边距，不会出现轮廓被画布裁切的情况。
ANCHOR = (CANVAS / 2.0, CANVAS - 80.0)

OUT_DIR = PROJECT_ROOT / "assets" / "characters" / "stone"
SHEET_DIR = OUT_DIR / "sheets"

# 帧定义：(Pose, scale_x, scale_y, 离地高度)
Frame = Tuple[Pose, float, float, float]


def _p(**kwargs) -> Pose:
    """构造 Pose 的简写。"""
    return Pose(**kwargs)


# ---------------------------------------------------------------------------
# 各动作的帧序列。
# 设计原则：
#   - 形变量温和（scale 在 0.84~1.16 之间），避免像果冻；
#   - 相邻帧之间参数连续，不出现跳变；
#   - Idle / Sleep 首尾帧能接上，循环无跳帧。
# ---------------------------------------------------------------------------

def _idle_frames() -> List[Frame]:
    """待机：呼吸起伏（8 帧）。首尾相接，循环无跳帧。"""
    frames: List[Frame] = []
    for i in range(8):
        # 一个完整呼吸周期：phase 从 0 到 2π
        phase = (i / 8.0) * 2.0 * math.pi
        breathe = math.sin(phase)
        frames.append((
            _p(look=0.35),
            1.0 + 0.012 * breathe,      # 吸气时横向略收
            1.0 - 0.016 * breathe,      # 呼气时纵向略压
            0.0,
        ))
    return frames


def _idle_variants() -> Dict[str, List[Frame]]:
    """待机变体：眨眼 / 换嘴型 / 歪头 / 换视线。"""
    return {
        # 眨眼 3 帧：半闭 → 全闭 → 半闭
        "blink": [
            (_p(eye_open=0.45, look=0.35), 1.0, 1.0, 0.0),
            (_p(eye_open=0.0, look=0.35), 1.0, 1.0, 0.0),
            (_p(eye_open=0.45, look=0.35), 1.0, 1.0, 0.0),
        ],
        # 换个嘴型：嘴角上扬
        "smile": [
            (_p(mouth_smile=0.7, look=0.35), 1.0, 1.0, 0.0),
            (_p(mouth_smile=1.0, look=0.35), 1.0, 1.0, 0.0),
        ],
        # 歪一下头
        "tilt": [
            (_p(tilt=2.4, look=0.35), 1.0, 1.0, 0.0),
            (_p(tilt=3.2, look=0.35), 1.0, 1.0, 0.0),
        ],
        # 换个视线方向
        "look": [
            (_p(look=-0.5), 1.0, 1.0, 0.0),
            (_p(look=0.7), 1.0, 1.0, 0.0),
        ],
    }


def _walk_frames() -> List[Frame]:
    """走路：左右倾斜 + 底部压缩恢复 + 重心起伏（10 帧）。"""
    frames: List[Frame] = []
    for i in range(10):
        phase = (i / 10.0) * 2.0 * math.pi
        # 左右摇晃：一个周期两次落脚
        tilt = math.sin(phase) * 3.4
        # 身体起伏：落脚瞬间最低
        bob = -abs(math.sin(phase)) * 2.6
        # 底部压缩：与摇晃同相，落脚时略扁
        squash = 0.022 * abs(math.sin(phase))
        frames.append((
            _p(mouth_smile=0.3, look=0.5, tilt=tilt, bob=bob),
            1.0 + squash,
            1.0 - squash,
            0.0,
        ))
    return frames


def _jump_frames(spec: ClipSpec) -> List[Frame]:
    """跳跃：蓄力压缩 → 起跳拉伸 → 空中恢复 → 下落拉伸 → 落地前准备。

    帧排布必须与 core/sprite_animation.py 的选帧逻辑对应：
      蓄力帧 0..A-1          物理仍在地面
      主体帧按竖直速度排布    向上最快 → 顶点 → 向下最快
    """
    frames: List[Frame] = []

    # ---- 蓄力帧：下蹲压缩 ----
    for i in range(spec.anticipation):
        t = (i + 1) / max(1, spec.anticipation)
        frames.append((
            _p(eye_open=0.85, mouth_smile=0.2, look=0.35),
            1.0 + 0.10 * t,
            1.0 - 0.13 * t,
            0.0,
        ))

    # ---- 主体帧：按归一化速度排布 ----
    body = spec.frames
    for i in range(body):
        # ratio 与 sprite_animation._physics_frame 的映射一致
        ratio = i / max(1, body - 1)
        norm = ratio * 2.0 - 1.0        # -1 向上最快 → +1 向下最快
        # 拉伸量：速度越快越拉伸，顶点附近恢复自然
        stretch = abs(norm)
        if norm < 0:
            # 上升：起跳瞬间拉伸最明显
            sx = 1.0 - 0.13 * stretch
            sy = 1.0 + 0.16 * stretch
            pose = _p(mouth_open=0.45 + 0.2 * stretch, mouth_smile=0.2, look=0.35)
        else:
            # 下落：拉伸比上升温和，最后一帧为落地做准备（略压缩）
            sx = 1.0 - 0.09 * stretch
            sy = 1.0 + 0.11 * stretch
            pose = _p(eye_wide=0.35 * stretch, mouth_open=0.35, look=0.2)
        frames.append((pose, sx, sy, 0.0))

    # 落地前准备：最后一帧略微压缩
    if frames:
        pose, sx, sy, air = frames[-1]
        frames[-1] = (pose, 1.0 + 0.04, 1.0 - 0.05, air)

    return frames


def _land_frames(spec: ClipSpec) -> List[Frame]:
    """落地：压缩 → 回弹 → 恢复。

    squash_frames 帧是压缩阶段（帧 0 最深），其余是回弹。
    """
    frames: List[Frame] = []
    squash = spec.squash_frames
    rest = spec.frames - squash

    # ---- 压缩阶段：从最深到最浅 ----
    for i in range(squash):
        t = i / max(1, squash - 1) if squash > 1 else 0.0
        depth = 1.0 - 0.55 * t          # 1.0 → 0.45
        frames.append((
            _p(eye_open=0.12 + 0.3 * t, mouth_open=0.12),
            1.0 + 0.17 * depth,
            1.0 - 0.20 * depth,
            0.0,
        ))

    # ---- 回弹阶段：略微过冲再稳定 ----
    for i in range(rest):
        t = (i + 1) / max(1, rest)
        # 过冲：先略微拉长，再回到 1
        overshoot = math.sin(t * math.pi) * 0.045
        frames.append((
            _p(eye_open=0.5 + 0.5 * t, mouth_open=0.08 * (1 - t)),
            1.0 - overshoot * 0.6,
            1.0 + overshoot,
            0.0,
        ))

    return frames


def _happy_frames() -> List[Frame]:
    """开心：笑眼 + 腮红 + 星星，身体略微上扬（8 帧）。"""
    frames: List[Frame] = []
    for i in range(8):
        t = i / 7.0
        # 前半段快速进入状态，后半段保持并慢慢回落
        rise = min(1.0, t / 0.35) if t < 0.35 else 1.0
        fade = 1.0 if t < 0.75 else max(0.0, 1.0 - (t - 0.75) / 0.25)
        # 身体上扬：两次小弹跳
        hop = abs(math.sin(t * math.pi * 2.0)) * 4.0 * rise
        frames.append((
            _p(
                eye_happy=rise,
                blush=rise * fade,
                mouth_smile=rise,
                stars=rise * fade,
                bob=-hop,
                look=0.35,
                phase=i * 0.35,
            ),
            1.0,
            1.0 + 0.02 * rise,
            0.0,
        ))
    return frames


def _surprised_frames() -> List[Frame]:
    """惊讶：眼睛睁大 + 张嘴 + 汗滴，身体略微后缩（6 帧）。"""
    frames: List[Frame] = []
    for i in range(6):
        t = i / 5.0
        rise = min(1.0, t / 0.4)
        fade = 1.0 if t < 0.7 else max(0.0, 1.0 - (t - 0.7) / 0.3)
        frames.append((
            _p(
                eye_wide=rise * fade,
                mouth_open=rise * fade * 0.85,
                sweat=rise * fade,
                look=0.0,
                tilt=-1.6 * rise * fade,     # 身体略微后缩
                phase=i * 0.4,
            ),
            1.0 - 0.02 * rise * fade,
            1.0 + 0.03 * rise * fade,
            0.0,
        ))
    return frames


def _sleepy_frames() -> List[Frame]:
    """困倦：眼皮下垂 + 身体轻微倾斜 + 偶尔哈欠（8 帧）。"""
    frames: List[Frame] = []
    for i in range(8):
        t = i / 7.0
        # 眼皮逐渐下垂
        eye = 0.5 - 0.32 * t
        # 身体缓慢倾斜
        tilt = 1.2 + 1.4 * math.sin(t * math.pi)
        # 中段打一个哈欠
        yawn = math.sin(max(0.0, min(1.0, (t - 0.35) / 0.4)) * math.pi) if 0.35 < t < 0.75 else 0.0
        frames.append((
            _p(
                eye_open=eye,
                mouth_open=0.55 * yawn,
                tilt=tilt,
                look=0.0,
            ),
            1.0 + 0.012 * yawn,
            1.0 - 0.015 * yawn,
            0.0,
        ))
    return frames


def _sleep_frames() -> List[Frame]:
    """睡觉：眼睛闭合 + 身体摊开 + zzz + 呼吸起伏（8 帧）。"""
    frames: List[Frame] = []
    for i in range(8):
        phase = (i / 8.0) * 2.0 * math.pi
        breathe = math.sin(phase)
        frames.append((
            _p(eye_open=0.0, zzz=1.0, look=0.0, phase=i * 0.5),
            1.0 + 0.020 * breathe,     # 摊开：横向更宽
            1.0 - 0.024 * breathe,     # 呼吸：纵向起伏
            0.0,
        ))
    return frames


# ---------------------------------------------------------------------------
# 渲染
# ---------------------------------------------------------------------------
def _make_renderer() -> StoneRenderer:
    """创建母版渲染器。画布尺寸由我们自己控制，渲染器的 margin 只作参考。"""
    return StoneRenderer(BODY_W, BODY_H)


def render_frame(renderer: StoneRenderer, frame: Frame) -> QImage:
    """把一帧渲染成统一画布的透明 PNG。

    渲染器自己的 anchor 是按它的 window 尺寸算的；我们把画布平移，
    让脚底中心落在统一的 ANCHOR 上。

    注意：**不画阴影**。阴影必须随物理离地高度实时变化（跳得越高越小越淡），
    如果烘进帧里，石头跳起来时阴影会跟着离开地面。所以阴影由
    ui/sprite_renderer.py 在运行时按 physics.air_height 单独绘制。
    """
    pose, sx, sy, air = frame
    image = QImage(CANVAS, CANVAS, QImage.Format_ARGB32)
    image.fill(Qt.transparent)

    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing, True)
    # 把渲染器的锚点挪到统一锚点
    painter.translate(
        ANCHOR[0] - renderer.anchor.x(),
        ANCHOR[1] - renderer.anchor.y(),
    )
    renderer.draw(painter, pose, sx, sy, air, show_shadow=False)
    painter.end()
    return image


def _save(image: QImage, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(str(path), "PNG")


# ---------------------------------------------------------------------------
# 自动校验：生成后逐帧检查，不合格直接报错，避免带着坏素材进运行时。
# ---------------------------------------------------------------------------
class FrameCheckError(AssertionError):
    """帧素材不符合规范。"""


def _opaque_bounds(image: QImage):
    """返回不透明像素的包围盒 (left, top, right, bottom)；全透明返回 None。"""
    left, top, right, bottom = image.width(), image.height(), -1, -1
    for y in range(image.height()):
        for x in range(image.width()):
            if image.pixelColor(x, y).alpha() > 8:
                if x < left:
                    left = x
                if x > right:
                    right = x
                if y < top:
                    top = y
                if y > bottom:
                    bottom = y
    if right < 0:
        return None
    return left, top, right, bottom


def verify_frame(image: QImage, label: str) -> None:
    """校验单帧：真透明、无裁切、锚点处有身体、尺寸统一。"""
    if image.format() != QImage.Format_ARGB32:
        raise FrameCheckError(f"{label}: 格式不是 ARGB32")
    if image.width() != CANVAS or image.height() != CANVAS:
        raise FrameCheckError(
            f"{label}: 画布 {image.width()}x{image.height()}，应为 {CANVAS}x{CANVAS}"
        )

    # 四角必须完全透明（不允许白底或棋盘格底）
    for x, y in ((0, 0), (CANVAS - 1, 0), (0, CANVAS - 1), (CANVAS - 1, CANVAS - 1)):
        if image.pixelColor(x, y).alpha() != 0:
            raise FrameCheckError(f"{label}: 角落 ({x},{y}) 不透明，背景没清干净")

    bounds = _opaque_bounds(image)
    if bounds is None:
        raise FrameCheckError(f"{label}: 整帧全透明，什么都没画")
    left, top, right, bottom = bounds

    # 不能被画布边缘裁切。V1.3 要求合理安全边距：512 画布四周至少留 16px。
    # 最高的 zzz 大约在 y=30，所以 16px 是既能挡住裁切、又不会误报的阈值。
    margin = 16
    if (left <= margin or top <= margin
            or right >= CANVAS - margin or bottom >= CANVAS - margin):
        raise FrameCheckError(
            f"{label}: 内容贴到画布边缘 {bounds}（安全边距 {margin}px），可能被裁切"
        )

    # 锚点附近必须是身体（白色填充），证明锚点没跑偏。
    # 探测点选在「脸颊下方、靠近底部」的位置：这里既不会碰到眼睛和嘴，
    # 也不会因为拉伸 / 压扁而移出身体。
    probe_y = int(ANCHOR[1] - BODY_H * 0.22)
    probe_x = int(ANCHOR[0])
    color = image.pixelColor(probe_x, probe_y)
    if color.alpha() < 200:
        raise FrameCheckError(
            f"{label}: 锚点上方 ({probe_x},{probe_y}) 不是身体（alpha={color.alpha()}）"
        )
    if color.red() < 200 or color.green() < 200 or color.blue() < 200:
        raise FrameCheckError(
            f"{label}: 锚点上方不是白色身体（rgb={color.red()},{color.green()},{color.blue()}）"
        )


def verify_texture(image: QImage, label: str) -> None:
    """校验身体内部存在深色纹理线（Stone 的辨识特征）。

    做法：在身体内部（避开五官和描边）统计深色像素。
    三条纹理线很细，正常情况下身体内部深色像素只来自纹理线。
    """
    cx, cy = ANCHOR[0], ANCHOR[1] - BODY_H * 0.5
    hw, hh = BODY_W * 0.42, BODY_H * 0.42
    dark = 0
    for y in range(int(cy - hh), int(cy + hh)):
        for x in range(int(cx - hw), int(cx + hw)):
            c = image.pixelColor(x, y)
            if c.alpha() > 200 and c.red() < 140 and c.green() < 140 and c.blue() < 140:
                dark += 1
    # 纹理线很细：至少要有几十个深色像素，但不能多到把脸算进来
    if dark < 30:
        raise FrameCheckError(f"{label}: 身体内部找不到纹理线（深色像素仅 {dark} 个）")


def _body_outline_samples(frame: Frame):
    """沿身体闭合轮廓采样若干点（画布坐标）。

    用与 ui/renderer.py 相同的 Catmull-Rom 参数和相同的变换顺序
    （缩放 → 上下位移 → 旋转 → 平移到锚点），保证采样点正好落在描边上。
    """
    pose, sx, sy, _air = frame
    hw, hh = BODY_W / 2.0, BODY_H / 2.0

    def local(nx: float, ny: float):
        return nx * hw, (ny - 1.0) * hh

    points: list = []
    n = len(_BODY_POINTS)
    for i in range(n):
        p0 = local(*_BODY_POINTS[(i - 1) % n])
        p1 = local(*_BODY_POINTS[i])
        p2 = local(*_BODY_POINTS[(i + 1) % n])
        p3 = local(*_BODY_POINTS[(i + 2) % n])
        c1 = (p1[0] + (p2[0] - p0[0]) / 6.0, p1[1] + (p2[1] - p0[1]) / 6.0)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6.0, p2[1] - (p3[1] - p1[1]) / 6.0)
        for t in (0.0, 0.25, 0.5, 0.75):
            u = 1.0 - t
            x = u**3 * p1[0] + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t**3 * p2[0]
            y = u**3 * p1[1] + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t**3 * p2[1]
            # 与 QPainter: translate(anchor) → rotate → translate(0,-bob) → scale 一致
            x *= sx
            y = y * sy - pose.bob
            angle = math.radians(pose.tilt)
            rx = x * math.cos(angle) - y * math.sin(angle)
            ry = x * math.sin(angle) + y * math.cos(angle)
            points.append((ANCHOR[0] + rx, ANCHOR[1] + ry))
    return points


def verify_outline(image: QImage, label: str, frame: Frame) -> None:
    """校验主体外轮廓完整、连续，没有被装饰遮挡或自己断掉。

    沿闭合轮廓采样 44 个点，每个点附近必须能找到深色描边像素。
    这能挡住三类问题：轮廓被画布裁切、轮廓中途消失、装饰把轮廓盖住。
    """
    samples = _body_outline_samples(frame)
    radius = int(max(7, BODY_W * 0.026 * 1.8))  # 描边宽度约 7px，留一点余量
    hits = 0
    for sx, sy in samples:
        found = False
        for dy in range(-radius, radius + 1, 2):
            for dx in range(-radius, radius + 1, 2):
                x, y = int(sx + dx), int(sy + dy)
                if not (0 <= x < CANVAS and 0 <= y < CANVAS):
                    continue
                c = image.pixelColor(x, y)
                if (c.alpha() > 110 and c.red() < 120
                        and c.green() < 120 and c.blue() < 120):
                    found = True
                    break
            if found:
                break
        if found:
            hits += 1
    ratio = hits / max(1, len(samples))
    if ratio < 0.92:
        raise FrameCheckError(
            f"{label}: 主体外轮廓不完整（{hits}/{len(samples)} 个采样点有描边，"
            f"覆盖率 {ratio:.0%} < 92%）"
        )


def build_all() -> dict:
    """生成全部帧序列与 manifest。返回统计信息。"""
    renderer = _make_renderer()

    sequences: Dict[str, List[Frame]] = {
        "Idle": _idle_frames(),
        "Walk": _walk_frames(),
        "Jump": _jump_frames(CLIPS["Jump"]),
        "Land": _land_frames(CLIPS["Land"]),
        "Happy": _happy_frames(),
        "Surprised": _surprised_frames(),
        "Sleepy": _sleepy_frames(),
        "Sleep": _sleep_frames(),
    }
    variants = _idle_variants()

    manifest = {
        "version": 3,
        "canvas": CANVAS,
        "anchor": list(ANCHOR),
        "body": {"width": BODY_W, "height": BODY_H},
        "source": "svg/stone_master.svg",   # 可缩放矢量源文件
        "resolution": CANVAS,
        "clips": {},
        "variants": {},
    }

    images: Dict[str, List[QImage]] = {}
    count = 0

    for name, frames in sequences.items():
        spec = CLIPS[name]
        # 帧数必须与 core/sprite_animation.py 的定义一致，否则选帧会越界
        expected = spec.total_frames
        if len(frames) != expected:
            raise AssertionError(
                f"{name}: 生成了 {len(frames)} 帧，但 ClipSpec 要求 {expected} 帧"
            )

        paths: List[str] = []
        clip_images: List[QImage] = []
        for index, frame in enumerate(frames, start=1):
            image = render_frame(renderer, frame)
            label = f"{name}/frame_{index:03d}"
            verify_frame(image, label)
            verify_texture(image, label)
            verify_outline(image, label, frame)
            rel = f"{name.lower()}/frame_{index:03d}.png"
            _save(image, OUT_DIR / rel)
            paths.append(rel)
            clip_images.append(image)
            count += 1

        images[name] = clip_images
        manifest["clips"][name] = {
            "frames": spec.frames,
            "anticipation": spec.anticipation,
            "total": spec.total_frames,
            "fps": spec.fps,
            "mode": str(spec.mode),
            "physics_driven": spec.physics_driven,
            "squash_frames": spec.squash_frames,
            "files": paths,
        }

    # 待机变体帧
    for vname, frames in variants.items():
        paths = []
        for index, frame in enumerate(frames, start=1):
            image = render_frame(renderer, frame)
            label = f"idle/{vname}_{index:03d}"
            verify_frame(image, label)
            verify_texture(image, label)
            verify_outline(image, label, frame)
            rel = f"idle/{vname}_{index:03d}.png"
            _save(image, OUT_DIR / rel)
            paths.append(rel)
            count += 1
        manifest["variants"][vname] = {"files": paths}

    # Sprite Sheet
    _build_sheets(images, variants, renderer)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    return {
        "frames": count,
        "clips": {k: len(v) for k, v in sequences.items()},
        "variants": {k: len(v) for k, v in variants.items()},
    }


def _build_sheets(
    images: Dict[str, List[QImage]],
    variants: Dict[str, List[Frame]],
    renderer: StoneRenderer,
) -> None:
    """生成 Sprite Sheet：单动作条带 + 全部动作总览。"""
    SHEET_DIR.mkdir(parents=True, exist_ok=True)
    font = QFont("Microsoft YaHei UI", 11)
    # 精灵表是给人看的预览，不必用 512 原尺寸；缩到 256 格子，
    # 总览图才不会变成 6000×4000 的大图（原图仍是 512 高清素材，不受影响）。
    cell = 256
    small = {
        name: [img.scaled(cell, cell, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
               for img in frames]
        for name, frames in images.items()
    }

    # ---- 单动作条带 ----
    for name, frames in small.items():
        cols = len(frames)
        sheet = QImage(cols * cell, cell, QImage.Format_ARGB32)
        sheet.fill(Qt.transparent)
        painter = QPainter(sheet)
        painter.setRenderHint(QPainter.Antialiasing, True)
        for i, image in enumerate(frames):
            painter.drawImage(i * cell, 0, image)
        painter.end()
        sheet.save(str(SHEET_DIR / f"{name.lower()}.png"), "PNG")

    # ---- 全部动作总览（带标签和棋盘格底，方便肉眼检查透明度）----
    label_h = 30
    rows = len(images)
    cols = max(len(v) for v in images.values())
    sheet = QImage(cols * cell, rows * (cell + label_h), QImage.Format_ARGB32)
    painter = QPainter(sheet)
    # 棋盘格底：能一眼看出哪里是透明、哪里是白底
    _draw_checker(painter, sheet.width(), sheet.height())
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setFont(font)

    for row, (name, frames) in enumerate(images.items()):
        top = row * (CANVAS + label_h)
        painter.setPen(QColor(40, 44, 52))
        painter.drawText(10, top + 20, f"{name}  ({len(frames)} 帧)")
        for col, image in enumerate(small[name]):
            painter.drawImage(col * cell, top + label_h, image)
    painter.end()
    sheet.save(str(SHEET_DIR / "stone_all.png"), "PNG")


def _draw_checker(painter: QPainter, width: int, height: int, cell: int = 16) -> None:
    """画棋盘格背景，用来检查透明度。"""
    light = QColor(226, 230, 236)
    dark = QColor(204, 210, 218)
    for y in range(0, height, cell):
        for x in range(0, width, cell):
            painter.fillRect(
                x, y, cell, cell,
                light if ((x // cell) + (y // cell)) % 2 == 0 else dark,
            )


def main() -> int:
    app = QApplication(sys.argv)  # noqa: F841 - 绘制需要 QApplication
    stats = build_all()
    print(f"已生成 {stats['frames']} 帧")
    print("各动作帧数：", stats["clips"])
    print("待机变体：", stats["variants"])
    print(f"输出目录：{OUT_DIR}")
    print(f"Sprite Sheet：{SHEET_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
