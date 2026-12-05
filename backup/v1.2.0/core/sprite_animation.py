"""逐帧动画核心：帧序列定义 + 播放控制 + 物理驱动选帧。

本模块不依赖 Qt，纯逻辑，可脱离界面做单元测试。

## 为什么帧索引要由物理驱动

需求里最硬的一条是「物理运动与动画同步：Stone 跳多高，图片就应该显示在对应的位置；
落地时身体才开始压缩」。如果用定时器机械播帧，动画和物理各走各的，迟早对不上。

所以这里把动作分成两类：

1. **物理驱动（Jump / Land）**：帧索引不是「时间到了换下一帧」，而是**由物理量直接算出来**。
   - Jump：按竖直速度在「上升 → 顶点 → 下落」之间的位置选帧。
     物理算到哪一帧，画面就是哪一帧，不可能错位。
   - Land：落地瞬间才开始播，压缩深度由落地速度决定（重落地压得更扁）。
     物理没落地之前，一帧都不会播。

2. **时间驱动（Idle / Walk / Happy / Surprised / Sleepy / Sleep）**：
   这些动作物理上不产生姿态变化，用定时器按帧率播是合理的。
   其中 Walk 的播放速度跟随实际水平速度：走得快播得快，停下来动画也停。

## 与 V1.0 的关系

V1.0 的 `core/animation.py`（Pose 参数平滑）没有被删除——它现在承担两个职责：
1. 作为「母版」：PNG 帧序列由它逐帧渲染生成（见 tools/build_frames.py）；
2. 作为兜底：PNG 资源缺失时程序仍能靠它画出来，不会黑屏。

本模块只负责「该显示哪一帧」。
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from enum import Enum
from typing import Dict, Optional, Tuple

from .state_machine import State


class PlayMode(str, Enum):
    """动画的播放方式。"""

    LOOP = "loop"          # 循环播放
    ONCE = "once"          # 播完停在最后一帧

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True)
class ClipSpec:
    """一个动作的帧序列定义。

    fps 单位是「帧/秒」。physics_driven 为 True 时 fps 只用于回弹阶段的推进，
    主动画由物理量选帧（见 SpriteAnimator._physics_frame）。
    """

    name: str
    frames: int                      # 主体帧数（不含蓄力帧）
    fps: float                       # 播放帧率
    mode: PlayMode = PlayMode.LOOP
    physics_driven: bool = False     # 是否由物理状态选帧
    anticipation: int = 0            # 前缀帧数：起跳前的蓄力帧（不占 frames）
    squash_frames: int = 0           # 落地序列里「压缩阶段」占的帧数

    @property
    def total_frames(self) -> int:
        return self.anticipation + self.frames


# ---------------------------------------------------------------------------
# 八种动作的帧序列定义。
# 帧数按需求建议值取上限附近：动作越快、越关键，帧数越多。
# 这些值会被 tools/build_frames.py 写进 assets 下的 manifest.json，
# 运行时以 manifest 为准（方便改帧率不改代码），本表是兜底默认值。
# ---------------------------------------------------------------------------
CLIPS: Dict[str, ClipSpec] = {
    # 待机：呼吸起伏，循环播放（另有 blink / smile / tilt / look 变体帧）
    "Idle": ClipSpec("Idle", frames=8, fps=8.0, mode=PlayMode.LOOP),
    # 走路：左右倾斜 + 底部压缩恢复，循环；播放速度跟随实际位移
    "Walk": ClipSpec("Walk", frames=10, fps=14.0, mode=PlayMode.LOOP),
    # 跳跃：蓄力 2 帧 + 上升/顶点/下落 10 帧，由物理速度选帧
    "Jump": ClipSpec(
        "Jump", frames=10, fps=18.0, mode=PlayMode.ONCE,
        physics_driven=True, anticipation=2,
    ),
    # 落地：压缩 → 回弹 → 恢复，一次性；压缩深度由落地速度决定
    "Land": ClipSpec(
        "Land", frames=6, fps=20.0, mode=PlayMode.ONCE,
        physics_driven=True, squash_frames=3,
    ),
    # 开心：一次性，播完回到原状态
    "Happy": ClipSpec("Happy", frames=8, fps=14.0, mode=PlayMode.ONCE),
    # 惊讶：一次性，帧数少、节奏快
    "Surprised": ClipSpec("Surprised", frames=6, fps=16.0, mode=PlayMode.ONCE),
    # 困倦：眼皮下垂 + 偶尔哈欠，循环但很慢
    "Sleepy": ClipSpec("Sleepy", frames=8, fps=6.0, mode=PlayMode.LOOP),
    # 睡觉：呼吸起伏 + zzz，循环
    "Sleep": ClipSpec("Sleep", frames=8, fps=6.0, mode=PlayMode.LOOP),
}

# 状态 → 动作名
_STATE_CLIP = {
    State.IDLE: "Idle",
    State.WALK: "Walk",
    State.JUMP: "Jump",
    State.FALL: "Jump",        # 下落沿用跳跃序列的后半段（物理选帧会落在下落帧）
    State.LAND: "Land",
    State.SLEEP: "Sleep",
    State.DRAG: "Surprised",
    State.INTERACT: "Happy",
}

# 落地冲击速度达到这个值时压缩到最深（像素/秒）
_LAND_IMPACT_FULL = 1800.0
# 落地压缩阶段的最短停留时间（秒），之后进入回弹
_LAND_SQUASH_HOLD = 0.06
# 跳跃选帧的速度归一化基准（像素/秒）
_JUMP_SPEED_REF = 1000.0


@dataclass
class AnimatorConfig:
    """帧动画的可调参数。"""

    speed: float = 1.0                  # 全局播放速度倍率
    walk_reference_speed: float = 90.0  # 走路帧率对应的参考速度（像素/秒）
    walk_min_scale: float = 0.35        # 走路播放速度下限倍率
    walk_max_scale: float = 2.0         # 走路播放速度上限倍率
    blink_min: float = 2.0              # 眨眼间隔下限（秒）
    blink_max: float = 5.5              # 眨眼间隔上限（秒）
    blink_duration: float = 0.18        # 一次眨眼持续时间
    variant_min: float = 4.0            # 待机小动作最小间隔（秒）
    variant_max: float = 9.0            # 待机小动作最大间隔（秒）
    variant_duration_min: float = 0.8
    variant_duration_max: float = 1.6


class SpriteAnimator:
    """帧动画播放器：决定「当前该显示哪一帧」。

    对外查询：
    - clip       当前动作名
    - frame      当前帧索引（0 基，含蓄力帧）
    - variant    待机变体（"" / blink / smile / tilt / look）
    - finished   一次性动作是否已播完
    """

    def __init__(
        self,
        rng: Optional[random.Random] = None,
        config: Optional[AnimatorConfig] = None,
        clips: Optional[Dict[str, ClipSpec]] = None,
    ) -> None:
        self._rng = rng or random.Random()
        self.config = config or AnimatorConfig()
        self._clips: Dict[str, ClipSpec] = dict(clips or CLIPS)

        self.clip: str = "Idle"
        self.frame: int = 0
        self.variant: str = ""
        self.finished: bool = False

        self._spec: ClipSpec = self._clips["Idle"]
        self._time_in_clip: float = 0.0
        self._acc: float = 0.0

        # 待机小动作计时
        self._blink_timer = self._rng.uniform(
            self.config.blink_min, self.config.blink_max
        )
        self._variant_timer = self._rng.uniform(
            self.config.variant_min, self.config.variant_max
        )
        self._variant_left: float = 0.0

        # 落地压缩深度 0~1（1 = 压到最深），由落地冲击速度决定
        self._land_depth: float = 0.5
        # 起跳蓄力是否已完成（蓄力帧播完才真正离地）
        self._anticipation_done: bool = False

        self._last_signature: Tuple = ()

    # ------------------------------ 查询 ------------------------------
    @property
    def spec(self) -> ClipSpec:
        return self._spec

    @property
    def total_frames(self) -> int:
        return self._spec.total_frames

    def frame_count(self, name: str) -> int:
        spec = self._clips.get(name)
        return spec.total_frames if spec else self._clips["Idle"].total_frames

    # ------------------------------ 切换 ------------------------------
    def play(self, name: str, restart: bool = False) -> None:
        """切换到指定动作。同一动作默认不重播，避免抖动。"""
        spec = self._clips.get(name)
        if spec is None:
            spec = self._clips["Idle"]
            name = "Idle"
        if name == self.clip and not restart:
            return
        self.clip = name
        self._spec = spec
        self._time_in_clip = 0.0
        self._acc = 0.0
        self.finished = False
        self.frame = 0
        if name == "Jump":
            self._anticipation_done = False
        if name != "Idle":
            self.variant = ""
            self._variant_left = 0.0

    def _resolve_clip(self, state: Optional[State], drowsy: float) -> str:
        if state is State.IDLE:
            return "Sleepy" if drowsy > 0.35 else "Idle"
        return _STATE_CLIP.get(state, "Idle")

    # ------------------------------ 更新 ------------------------------
    def update(
        self,
        dt: float,
        state: Optional[State],
        vx: float = 0.0,
        vy: float = 0.0,
        on_ground: bool = True,
        drowsy: float = 0.0,
        overlay: Optional[str] = None,
        land_impact: float = 0.0,
    ) -> bool:
        """推进一帧，返回「画面是否需要重绘」。"""
        if dt <= 0:
            return False

        name = overlay or self._resolve_clip(state, drowsy)
        is_new = name != self.clip
        # 一次性动作在重新进入时必须重播，否则会停在最后一帧
        self.play(name, restart=is_new and name in ("Land", "Happy", "Surprised"))
        self._time_in_clip += dt

        if land_impact > 0.0 and name == "Land":
            self._land_depth = max(
                0.15, min(1.0, land_impact / _LAND_IMPACT_FULL)
            )

        if self._spec.physics_driven:
            self.frame = self._physics_frame(state, vy, on_ground)
            self.finished = (
                name == "Land" and self.frame >= self._spec.total_frames - 1
            )
        else:
            self._advance_by_time(dt, self._spec, vx)
            self._update_idle_variants(dt, state, name)

        signature = (self.clip, self.frame, self.variant)
        changed = signature != self._last_signature
        if changed:
            self._last_signature = signature
        return changed

    # ---- 时间驱动 ----
    def _advance_by_time(self, dt: float, spec: ClipSpec, vx: float) -> None:
        fps = spec.fps
        if self.clip == "Walk":
            # 走路动画速度跟随实际水平位移：走多快播多快，停下就停
            if abs(vx) <= 1.0:
                return
            base = max(1.0, self.config.walk_reference_speed)
            scale = abs(vx) / base
            scale = max(self.config.walk_min_scale, min(self.config.walk_max_scale, scale))
            fps = spec.fps * scale

        fps *= max(0.1, self.config.speed)
        self._acc += dt * fps
        while self._acc >= 1.0:
            self._acc -= 1.0
            self._step_frame(spec)

    def _step_frame(self, spec: ClipSpec) -> None:
        if spec.mode is PlayMode.LOOP:
            self.frame = (self.frame + 1) % max(1, spec.frames)
            self.finished = False
        else:  # ONCE
            if self.frame < spec.frames - 1:
                self.frame += 1
            else:
                self.finished = True

    # ---- 物理驱动 ----
    def _physics_frame(
        self, state: Optional[State], vy: float, on_ground: bool
    ) -> int:
        """由物理量直接算出帧索引。

        Jump 序列排布（anticipation=2, frames=10）：
          帧 0-1   蓄力压缩（物理仍在地面）
          帧 2-3   起跳拉伸（竖直速度最大）
          帧 4-5   上升中段
          帧 6     顶点（竖直速度 ≈ 0）
          帧 7-8   下落拉伸
          帧 9     落地前准备压缩

        Land 序列（squash_frames=3, frames=6）：
          帧 0-2   压缩阶段，帧 0 最深、帧 2 最浅
          帧 3-5   回弹 → 稳定

        选帧依据是竖直速度：向上最快 → 最靠前的拉伸帧；速度归零 → 顶点帧；
        向下越快 → 越靠后的下落帧。动画与物理位置因此不可能错位。
        """
        spec = self._spec

        if self.clip == "Jump":
            # 蓄力帧：物理还没离地
            if on_ground:
                if spec.anticipation <= 0:
                    return 0
                # 蓄力帧按时间推进，播完才允许离地
                step = int(self._time_in_clip * spec.fps)
                return min(spec.anticipation - 1, max(0, step))
            self._anticipation_done = True
            body = spec.frames
            if body <= 0:
                return spec.anticipation
            # 归一化速度：-1（向上最快）→ 0（顶点）→ +1（向下最快）
            norm = max(-1.0, min(1.0, vy / _JUMP_SPEED_REF))
            ratio = (norm + 1.0) / 2.0
            index = int(round(ratio * (body - 1)))
            # 下落速度足够快时强制落到最后一帧（落地前压缩准备），
            # 否则按起跳速度 820 归一化后 vy=800 只到倒数第二帧，那一帧永远播不到。
            if norm >= 0.75:
                index = body - 1
            return spec.anticipation + max(0, min(body - 1, index))

        if self.clip == "Land":
            total = spec.total_frames
            squash = spec.squash_frames
            if squash <= 0 or total <= 0:
                return 0
            rest = total - squash
            if self._time_in_clip < _LAND_SQUASH_HOLD:
                # 冲击瞬间：压缩深度由落地速度决定
                # depth=1（重落地）→ 帧 0（最深）；depth 越小 → 越靠后的浅压缩帧
                start = int(round((1.0 - self._land_depth) * (squash - 1)))
                return max(0, min(squash - 1, start))
            # 之后按时间回弹
            if rest <= 0:
                return total - 1
            step = int((self._time_in_clip - _LAND_SQUASH_HOLD) * spec.fps)
            return min(total - 1, squash + min(rest - 1, step))

        return 0

    # ---- 待机小动作 ----
    def _update_idle_variants(
        self, dt: float, state: Optional[State], name: str
    ) -> None:
        """待机时偶尔眨眼 / 换嘴型 / 歪一下，避免循环动作太机械。"""
        if name != "Idle" or state is not State.IDLE:
            return

        if self._variant_left > 0.0:
            self._variant_left -= dt
            if self._variant_left <= 0.0:
                self.variant = ""
            return

        self._blink_timer -= dt
        if self._blink_timer <= 0.0:
            self._blink_timer = self._rng.uniform(
                self.config.blink_min, self.config.blink_max
            )
            self.variant = "blink"
            self._variant_left = self.config.blink_duration
            return

        self._variant_timer -= dt
        if self._variant_timer <= 0.0:
            self._variant_timer = self._rng.uniform(
                self.config.variant_min, self.config.variant_max
            )
            self.variant = self._rng.choice(["smile", "tilt", "look"])
            self._variant_left = self._rng.uniform(
                self.config.variant_duration_min, self.config.variant_duration_max
            )

    # ------------------------------ 调试 ------------------------------
    def describe(self) -> dict:
        return {
            "clip": self.clip,
            "frame": self.frame,
            "total": self.total_frames,
            "finished": self.finished,
            "variant": self.variant,
            "land_depth": round(self._land_depth, 3),
        }


def clip_frame_count(name: str) -> int:
    """某个动作的总帧数（含蓄力帧）。未知动作返回 Idle 的帧数。"""
    spec = CLIPS.get(name)
    return spec.total_frames if spec else CLIPS["Idle"].total_frames
