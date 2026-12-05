"""帧序列渲染器：加载 PNG 帧并按帧绘制。

## 与 V1.0 渲染器的关系

V1.0 的 `ui/renderer.py`（矢量绘制）现在是**母版**与**兜底**：
- 母版：PNG 帧由它生成（tools/build_frames.py）；
- 兜底：PNG 资源缺失或损坏时，本模块自动退回矢量绘制，程序不会黑屏。

## 关键设计

- **启动时预加载全部帧**到内存（75 帧 × 256×256×4 ≈ 19MB），
  运行期零磁盘读取。X240 上也只占这点内存。
- **锚点统一**：所有帧的脚底中心都在画布同一位置，切换动作时角色不跳动。
- **阴影运行时画**：阴影必须随物理离地高度变化（跳得越高越小越淡），
  所以不烘进帧里，由本模块按 `air_height` 实时绘制。
- **形变不叠加**：帧里已经包含形变，运行时不再套 physics 的 scale，
  否则会双重形变。命中测试用帧自身的形变量。
"""

from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPainterPath, QPixmap

from core.animation import Pose
from ui.renderer import StoneRenderer, _BODY_POINTS, _catmull_rom_closed

logger = logging.getLogger("stone")

# 开发运行时项目里的帧资源目录（也供 tools/ 与测试直接引用）
DEFAULT_ASSET_DIR = Path(__file__).resolve().parents[1] / "assets" / "characters" / "stone"

# 打包后帧资源在包内的相对位置（与 Stone.spec 的 datas 目标目录一致）
_BUNDLED_ASSET_RELPATH = Path("assets") / "characters" / "stone"


def default_asset_dir() -> Path:
    """返回帧资源目录，按下面的优先级依次尝试。

    1. 环境变量 `STONE_ASSET_DIR`：调试 / 换皮肤用；
    2. 打包后 **exe 旁边**的 `assets/characters/stone/`：
       里面只要有 manifest.json 就优先用它——用户可以放自己的一套帧覆盖内置资源；
    3. 打包后包内（`sys._MEIPASS`）的内置帧；
    4. 开发运行时项目里的 `assets/characters/stone/`。

    任何一级找不到都不会报错：`SpriteLibrary` 会把 `available` 置 False，
    上层自动退回 V1.0 的矢量绘制，程序照常运行（不会黑屏）。
    """
    env_dir = os.environ.get("STONE_ASSET_DIR")
    if env_dir:
        return Path(env_dir)

    if getattr(sys, "frozen", False):
        beside = Path(sys.executable).resolve().parent / _BUNDLED_ASSET_RELPATH
        if (beside / "manifest.json").exists():
            return beside
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            return Path(meipass) / _BUNDLED_ASSET_RELPATH

    return DEFAULT_ASSET_DIR


class SpriteLibrary:
    """加载并缓存 PNG 帧。

    对外只提供 `frames(clip)` / `variant_frames(name)` / `available`。
    加载失败不抛异常——`available` 为 False 时上层会退回矢量绘制。

    ## 为什么分两层缓存

    - **加载用 QImage**：QPixmap 依赖 QApplication（需要 GUI 资源），
      在无界面环境（纯逻辑测试、CI）里创建会让进程静默退出。QImage 不依赖 GUI。
    - **绘制用 QPixmap**：实测 QPixmap 绘制比 QImage 快约 2.1 倍
      （0.046ms vs 0.097ms），因为 QPixmap 是原生位图，不用每帧做格式转换。

    所以这里加载时存 QImage，第一次真正要画时才转成 QPixmap 并缓存。
    这样无界面环境能加载，有界面时又能拿到 QPixmap 的性能。
    """

    def __init__(
        self,
        asset_dir: Optional[Path] = None,
        cache_scale: float = 1.0,
    ) -> None:
        self.asset_dir = Path(asset_dir) if asset_dir else default_asset_dir()
        # 512 高清帧在内存里可以按比例缩一点再缓存（例如 0.75 → 384px）。
        # 绘制时会自动补偿这个比例，所以画面大小不变，只是缓存更小。
        self.cache_scale = max(0.25, min(1.0, float(cache_scale)))
        self.manifest: dict = {}
        self.available: bool = False
        self.load_error: str = ""
        self._images: Dict[str, List[QImage]] = {}
        self._variants_img: Dict[str, List[QImage]] = {}
        # QPixmap 缓存：key 与上面一致，值是「已转换」的列表
        self._pixmaps: Dict[str, List["QPixmap"]] = {}
        self._variants_px: Dict[str, List["QPixmap"]] = {}

        self._load()

    # ------------------------------ 加载 ------------------------------
    def _load(self) -> None:
        manifest_path = self.asset_dir / "manifest.json"
        if not manifest_path.exists():
            self.load_error = f"找不到 {manifest_path}"
            logger.warning("帧资源缺失，将退回矢量绘制：%s", self.load_error)
            return

        try:
            self.manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001 - 资源坏了也要能启动
            self.load_error = f"manifest 解析失败：{exc}"
            logger.warning("帧资源损坏，将退回矢量绘制：%s", self.load_error)
            return

        try:
            self._load_clips()
            self._load_variants()
        except Exception as exc:  # noqa: BLE001
            self.load_error = f"帧加载失败：{exc}"
            self._images.clear()
            self._variants_img.clear()
            logger.warning("帧加载失败，将退回矢量绘制：%s", self.load_error)
            return

        self.available = True
        total = sum(len(v) for v in self._images.values()) + sum(
            len(v) for v in self._variants_img.values()
        )
        logger.info("已预加载 %d 帧动画资源", total)

    def _load_clips(self) -> None:
        for name, info in self.manifest.get("clips", {}).items():
            frames: List[QImage] = []
            for rel in info.get("files", []):
                image = self._load_image(rel)
                if image is None:
                    raise RuntimeError(f"{name} 的帧 {rel} 读取失败")
                frames.append(image)
            if not frames:
                raise RuntimeError(f"{name} 没有任何帧")
            self._images[name] = frames

    def _load_variants(self) -> None:
        for name, info in self.manifest.get("variants", {}).items():
            frames: List[QImage] = []
            for rel in info.get("files", []):
                image = self._load_image(rel)
                if image is None:
                    raise RuntimeError(f"变体 {name} 的帧 {rel} 读取失败")
                frames.append(image)
            if frames:
                self._variants_img[name] = frames

    def _load_image(self, rel: str) -> Optional[QImage]:
        path = self.asset_dir / rel
        if not path.exists():
            return None
        image = QImage(str(path))
        if image.isNull():
            return None
        # 高清帧按缓存比例缩放（SmoothTransformation，缩小显示更锐利）
        if self.cache_scale < 1.0:
            size = max(1, int(round(image.width() * self.cache_scale)))
            image = image.scaled(size, size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        # 转成预乘 alpha：QPainter 合成时不用再做逐像素预乘，老机器上省不少开销
        if image.format() != QImage.Format_ARGB32_Premultiplied:
            image = image.convertToFormat(QImage.Format_ARGB32_Premultiplied)
        return image

    # ------------------------------ 查询 ------------------------------
    def frames(self, clip: str) -> List[QImage]:
        """原始 QImage 帧（无 GUI 环境也能用）。"""
        return self._images.get(clip, [])

    def variant_frames(self, name: str) -> List[QImage]:
        return self._variants_img.get(name, [])

    def pixmaps(self, clip: str) -> List["QPixmap"]:
        """QPixmap 帧（绘制用）。第一次调用时才从 QImage 转换并缓存。"""
        if clip not in self._pixmaps:
            self._pixmaps[clip] = [
                QPixmap.fromImage(img) for img in self._images.get(clip, [])
            ]
        return self._pixmaps[clip]

    def variant_pixmaps(self, name: str) -> List["QPixmap"]:
        if name not in self._variants_px:
            self._variants_px[name] = [
                QPixmap.fromImage(img) for img in self._variants_img.get(name, [])
            ]
        return self._variants_px[name]

    def warm_up(self, release_images: bool = False) -> None:
        """把所有帧提前转成 QPixmap，避免第一次播放某个动作时卡一下。

        release_images=True 时转换完成后释放 QImage 缓存：
        512 帧 × 512×512×4 ≈ 78MB，两份缓存并存会翻倍。
        有 GUI 时绘制只需要 QPixmap，所以可以放心把 QImage 丢掉。
        无 GUI 的逻辑测试保持默认 False，还能用 frames() 检查像素。
        """
        for name in list(self._images):
            self.pixmaps(name)
        for name in list(self._variants_img):
            self.variant_pixmaps(name)
        if release_images:
            self._images.clear()
            self._variants_img.clear()

    def has_clip(self, clip: str) -> bool:
        return clip in self._images or clip in self._pixmaps

    @property
    def canvas(self) -> int:
        return int(self.manifest.get("canvas", 256))

    @property
    def anchor(self) -> Tuple[float, float]:
        a = self.manifest.get("anchor", [128.0, 216.0])
        return float(a[0]), float(a[1])

    @property
    def body_size(self) -> Tuple[float, float]:
        body = self.manifest.get("body", {})
        return float(body.get("width", 140.0)), float(body.get("height", 100.0))

    def clip_info(self, clip: str) -> dict:
        return dict(self.manifest.get("clips", {}).get(clip, {}))


class SpriteRenderer:
    """按帧绘制 Stone。

    接口与 V1.0 的 StoneRenderer 保持兼容（window_width / window_height / anchor /
    hit_path / hit_test / draw），这样 pet_window.py 的遮罩与命中测试逻辑不用大改。
    """

    def __init__(
        self,
        width: float,
        height: float,
        library: Optional[SpriteLibrary] = None,
    ) -> None:
        self.library = library or SpriteLibrary()
        # 兜底用的矢量渲染器（资源缺失时才真正用到）
        self._vector = StoneRenderer(width, height)

        self.width = float(width)
        self.height = float(height)
        self._apply_geometry()

    # ------------------------------ 几何 ------------------------------
    def set_size(self, width: float, height: float) -> None:
        """身体尺寸变化（设置里改大小时）。帧按新尺寸缩放绘制。"""
        self.width = float(width)
        self.height = float(height)
        self._vector.set_size(width, height)
        self._apply_geometry()

    def _apply_geometry(self) -> None:
        """根据帧画布与身体尺寸，算出窗口尺寸和锚点。

        帧画布是按 manifest 里的 body 尺寸生成的。用户在设置里把身体改大 / 改小后，
        窗口要按同样比例缩放——否则身体变大时会超出画布被裁切，变小时又白占一圈透明区。
        """
        if self.library.available:
            self._canvas = self.library.canvas
            self._frame_anchor = self.library.anchor
            self._frame_body = self.library.body_size
            frame_w, frame_h = self._frame_body
            # 身体尺寸相对帧原始尺寸的缩放比
            self._scale_x = self.width / frame_w if frame_w > 0 else 1.0
            self._scale_y = self.height / frame_h if frame_h > 0 else 1.0
            # 窗口按比例缩放，锚点跟着缩放（脚底中心的相对位置不变）
            self.window_width = int(round(self._canvas * self._scale_x))
            self.window_height = int(round(self._canvas * self._scale_y))
            self.anchor = QPointF(
                self._frame_anchor[0] * self._scale_x,
                self._frame_anchor[1] * self._scale_y,
            )
        else:
            self.window_width = self._vector.window_width
            self.window_height = self._vector.window_height
            self.anchor = QPointF(self._vector.anchor)
            self._scale_x = 1.0
            self._scale_y = 1.0
        self.hw = self.width / 2.0
        self.hh = self.height / 2.0

    def content_rect(self, effects: bool) -> QRectF:
        """窗口里「真正有内容」的区域（窗口坐标）。

        窗口本身必须容纳全部帧内容（特效随时可能出现），但**重绘**只需要
        覆盖真正有像素的地方。这个矩形给 paintEvent 用来裁剪绘制范围，
        避免每帧把整块 256×256 的透明区域也重绘一遍——那部分纯属浪费。

        effects=True 时把头顶特效区（星星 / zzz / 汗滴）也算进去。
        """
        if not self.library.available:
            return QRectF(0, 0, float(self.window_width), float(self.window_height))

        top = 0.0 if effects else self.anchor.y() - self.height * 1.05
        left = self.anchor.x() - self.hw * 1.25
        right = self.anchor.x() + self.hw * 1.25
        bottom = float(self.window_height)
        return QRectF(
            max(0.0, left),
            max(0.0, top),
            min(float(self.window_width), right) - max(0.0, left),
            min(float(self.window_height), bottom) - max(0.0, top),
        )

    def has_effects(self, clip: str, variant: str) -> bool:
        """当前动作是否会画出头顶特效（决定重绘范围要不要含头顶）。"""
        if not self.library.available:
            return True
        if clip in ("Happy", "Sleep"):
            return True
        return bool(variant)

    @property
    def using_sprites(self) -> bool:
        return self.library.available

    # ------------------------------ 命中测试 ------------------------------
    def hit_path(self, scale_x: float = 1.0, scale_y: float = 1.0) -> QPainterPath:
        """身体命中区域（窗口坐标）。

        有帧资源时用矢量母版的轮廓（与帧的轮廓同源），保证点中范围与画面一致。
        """
        if not self.library.available:
            return self._vector.hit_path(scale_x, scale_y)

        grow = 1.08
        points = []
        for nx, ny in _BODY_POINTS:
            local_x = nx * self.hw * grow * scale_x
            local_y = (ny - 1.0) * self.hh * grow * scale_y
            points.append((self.anchor.x() + local_x, self.anchor.y() + local_y))
        return _catmull_rom_closed(points)

    def hit_test(
        self, point: QPointF, scale_x: float = 1.0, scale_y: float = 1.0
    ) -> bool:
        return self.hit_path(scale_x, scale_y).contains(point)

    def shadow_rect(self) -> QRectF:
        """脚下阴影可能占据的区域（窗口坐标）。"""
        if not self.library.available:
            return self._vector.shadow_rect()
        hw = self.hw
        return QRectF(
            self.anchor.x() - hw * 0.95,
            self.anchor.y() - 2,
            hw * 1.9,
            max(4.0, self.window_height - self.anchor.y() + 2),
        )

    def effect_rects(self, pose: Pose) -> List[QRectF]:
        """特效已烘进帧里，所以只要给一个覆盖特效区域的大矩形即可。

        这里返回帧画布上方的区域（星星 / zzz 都在头顶）。
        """
        if not self.library.available:
            return self._vector.effect_rects(pose)
        if pose.stars <= 0.02 and pose.zzz <= 0.02 and pose.sweat <= 0.02:
            return []
        # 头顶到画布顶部
        return [
            QRectF(0.0, 0.0, float(self.window_width), self.anchor.y() - self.height * 0.7)
        ]

    # ------------------------------ 绘制 ------------------------------
    def draw(
        self,
        painter: QPainter,
        pose: Pose,
        scale_x: float = 1.0,
        scale_y: float = 1.0,
        air_height: float = 0.0,
        show_shadow: bool = True,
        clip: str = "Idle",
        frame: int = 0,
        variant: str = "",
        variant_frame: int = 0,
        facing: int = 1,
    ) -> None:
        """绘制一帧。

        clip / frame / variant / variant_frame 来自 core/sprite_animation.py。
        资源缺失时自动退回矢量绘制（此时 clip 等参数被忽略）。
        """
        if not self.library.available:
            self._vector.draw(painter, pose, scale_x, scale_y, air_height, show_shadow)
            return

        if show_shadow:
            self._draw_shadow(painter, air_height)

        pixmap = self._pick_pixmap(clip, frame, variant, variant_frame)
        if pixmap is None:
            # 帧索引越界等异常情况：退回矢量绘制，绝不黑屏
            self._vector.draw(painter, pose, scale_x, scale_y, air_height, False)
            return

        # 帧里的身体是按 manifest 的 body 尺寸画的；
        # 用户在设置里改了大小，就按比例缩放（锚点保持不动）
        sx, sy = self._scale_x, self._scale_y
        # 缓存若按 cache_scale 缩小过，这里把比例补回去，画面大小不变。
        k = getattr(self.library, "cache_scale", 1.0)

        painter.save()
        painter.translate(self.anchor)
        painter.scale(sx / k, sy / k)
        # 锚点：帧画布上的脚底中心（缓存坐标里要乘 k）
        painter.translate(-self._frame_anchor[0] * k, -self._frame_anchor[1] * k)
        # 朝左走时水平翻转，让身体倾斜方向与行进方向一致
        if facing < 0:
            painter.translate(self._canvas * k, 0)
            painter.scale(-1.0, 1.0)
        painter.drawPixmap(0, 0, pixmap)
        painter.restore()

    def _pick_pixmap(
        self, clip: str, frame: int, variant: str, variant_frame: int
    ) -> Optional["QPixmap"]:
        """按动作 / 帧索引 / 变体挑出要画的图（QPixmap，绘制更快）。"""
        # 待机变体优先（眨眼、换嘴型等）
        if variant:
            frames = self.library.variant_pixmaps(variant)
            if frames:
                return frames[max(0, min(len(frames) - 1, variant_frame))]

        frames = self.library.pixmaps(clip)
        if not frames:
            frames = self.library.pixmaps("Idle")
        if not frames:
            return None
        return frames[max(0, min(len(frames) - 1, frame))]

    def _draw_shadow(self, painter: QPainter, air_height: float) -> None:
        """脚下阴影：离地越高越小越淡。这是运行时画的，不在帧里。"""
        shrink = max(0.3, 1.0 - air_height / 420.0)
        half_w = self.hw * 0.82 * shrink
        half_h = max(2.0, self.hh * 0.13 * shrink)
        center_y = self.anchor.y() + air_height + half_h * 0.4
        rect = QRectF(
            self.anchor.x() - half_w, center_y - half_h, half_w * 2, half_h * 2
        )
        painter.save()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(0, 0, 0, int(52 * shrink))))
        painter.drawEllipse(rect)
        painter.restore()
