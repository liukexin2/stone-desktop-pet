"""动画模块：把「状态」翻译成一组连续的绘制参数（Pose）。

思路：
- 每种动画（Idle / Walk / Jump / Fall / Land / Blink / Happy / Surprised / Sleepy）
  对应一组目标参数；
- 当前参数用指数平滑逼近目标参数，因此状态切换不会突兀，而是自然过渡；
- 走路摇晃、呼吸起伏、眨眼、视线偏移这些"程序化动画"在这里按时间生成；
- 形变（拉伸 / 压扁）来自 physics，不在这里重复计算。

本模块不依赖 Qt，ui/renderer.py 只负责按 Pose 画图。
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, fields
from typing import Dict, Tuple

from .state_machine import State


@dataclass
class Pose:
    """一帧的绘制参数。所有表情量都是 0~1 的连续值，便于混合。"""

    eye_open: float = 1.0      # 眼睛睁开程度：1 全开，0 闭合
    eye_happy: float = 0.0     # 笑眼（弯月形）程度
    eye_wide: float = 0.0      # 惊讶（眼睛放大）程度
    blush: float = 0.0         # 腮红
    mouth_smile: float = 0.0   # 嘴角上扬
    mouth_open: float = 0.0    # 张嘴
    tilt: float = 0.0          # 身体倾斜角度（度）
    bob: float = 0.0           # 身体上下浮动（像素）
    stars: float = 0.0         # 星星特效
    sweat: float = 0.0         # 汗滴特效
    zzz: float = 0.0           # 睡觉的 zzz 特效
    look: float = 0.35         # 视线方向：-1 看左，1 看右
    phase: float = 0.0         # 特效相位（星星旋转 / zzz 飘动），不参与平滑


# 动画名 → 目标参数。缺失的字段按 0 处理，eye_open 默认 1。
_TARGETS: Dict[str, Dict[str, float]] = {
    "Idle": {"eye_open": 1.0, "look": 0.35},
    "Walk": {"eye_open": 1.0, "mouth_smile": 0.35, "look": 0.5},
    "Jump": {"eye_open": 1.0, "mouth_open": 0.55, "mouth_smile": 0.2, "look": 0.35},
    "Fall": {"eye_wide": 0.7, "mouth_open": 0.8, "sweat": 0.5, "look": 0.2},
    "Land": {"eye_open": 0.12, "mouth_open": 0.15},
    "Happy": {"eye_happy": 1.0, "blush": 1.0, "mouth_smile": 1.0, "stars": 1.0},
    "Surprised": {"eye_wide": 1.0, "mouth_open": 1.0, "sweat": 1.0, "look": 0.0},
    "Sleepy": {"eye_open": 0.3, "look": 0.0},
    "Sleep": {"eye_open": 0.0, "zzz": 1.0, "look": 0.0},
}

# 动画名 → 平滑速率（越大过渡越快）
_RATES: Dict[str, float] = {
    "Idle": 8.0,
    "Walk": 10.0,
    "Jump": 18.0,
    "Fall": 16.0,
    "Land": 24.0,
    "Happy": 14.0,
    "Surprised": 20.0,
    "Sleepy": 3.0,
    "Sleep": 3.5,
}

# 状态 → 动画名
_STATE_ANIMATION = {
    State.IDLE: "Idle",
    State.WALK: "Walk",
    State.JUMP: "Jump",
    State.FALL: "Fall",
    State.LAND: "Land",
    State.SLEEP: "Sleep",
    State.DRAG: "Surprised",
    State.INTERACT: "Happy",
}

# 判定「画面是否变化」的容差：小于它就不重绘，降低 CPU 占用
_TOLERANCE = {
    "eye_open": 0.02,
    "eye_happy": 0.02,
    "eye_wide": 0.02,
    "blush": 0.03,
    "mouth_smile": 0.03,
    "mouth_open": 0.03,
    "tilt": 0.25,
    "bob": 0.35,
    "stars": 0.03,
    "sweat": 0.03,
    "zzz": 0.03,
    "look": 0.04,
}


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _target_for(name: str) -> Dict[str, float]:
    """返回某个动画的完整目标参数（补齐默认值）。"""
    target = {f.name: 0.0 for f in fields(Pose)}
    target["eye_open"] = 1.0
    target["look"] = 0.35
    target.update(_TARGETS.get(name, {}))
    return target


class AnimationDirector:
    """动画导演：根据状态与物理状态产出每一帧的 Pose。"""

    def __init__(self, rng: random.Random | None = None) -> None:
        self._rng = rng or random.Random()
        self.pose = Pose()              # 内部平滑中的参数
        self.render_pose = Pose()       # 上一次真正绘制用的参数
        self.animation: str = "Idle"    # 当前动画名（供调试 / 测试读取）
        self._time = 0.0
        self._walk_phase = 0.0
        self._blink_timer = self._rng.uniform(2.0, 5.0)
        self._blink_left = 0.0          # 剩余眨眼时间
        self._blink_total = 0.16
        self._look_timer = self._rng.uniform(3.0, 6.0)
        self._look_target = 0.35
        self._phase_bucket = 0

    # ------------------------------ 动画名 ------------------------------
    def resolve_animation(self, state: State, drowsy: float, fall_speed: float) -> str:
        """根据状态决定用哪套动画。"""
        if state is State.IDLE:
            return "Sleepy" if drowsy > 0.35 else "Idle"
        if state is State.FALL:
            # 下落速度很快时露出惊讶表情
            return "Surprised" if fall_speed > 900.0 else "Fall"
        return _STATE_ANIMATION.get(state, "Idle")

    # ------------------------------ 更新 ------------------------------
    def update(
        self,
        dt: float,
        state: State,
        facing: int,
        vx: float,
        vy: float,
        on_ground: bool,
        drowsy: float = 0.0,
        overlay: str | None = None,
    ) -> Tuple[Pose, bool]:
        """推进动画，返回 (本帧 Pose, 画面是否需要重绘)。

        overlay：一次性表情覆盖（例如在空中被点击时显示 Happy）。
        """
        if dt <= 0:
            return self.render_pose, False

        self._time += dt
        name = self.resolve_animation(state, drowsy, vy)
        if overlay:
            name = overlay
        self.animation = name

        # ---- 目标参数：Idle 与 Sleepy 之间按困倦程度混合 ----
        if name == "Sleepy":
            base = _target_for("Idle")
            sleepy = _target_for("Sleepy")
            target = {k: _lerp(base[k], sleepy[k], drowsy) for k in base}
        else:
            target = _target_for(name)

        # ---- 程序化叠加：呼吸、走路摇晃、视线 ----
        if state is State.WALK:
            # 摇晃相位跟随实际位移，走得越快晃得越快
            self._walk_phase += abs(vx) * dt * 0.045
            target["tilt"] = math.sin(self._walk_phase) * 3.6
            target["bob"] = -abs(math.sin(self._walk_phase)) * 2.2
        elif state is State.SLEEP:
            target["bob"] = math.sin(self._time * 1.3) * 1.8
            target["tilt"] = math.sin(self._time * 0.65) * 1.2
        elif state is State.IDLE:
            target["bob"] = math.sin(self._time * 2.1) * 1.1
            self._update_look(dt, facing, drowsy)
            target["look"] = self._look_target
        elif state is State.LAND:
            target["tilt"] = 0.0

        # ---- 指数平滑逼近目标 ----
        rate = _RATES.get(name, 10.0)
        alpha = 1.0 - math.exp(-rate * dt)
        for key, value in target.items():
            current = getattr(self.pose, key)
            setattr(self.pose, key, _lerp(current, value, alpha))

        # ---- 眨眼（覆盖在所有状态之上，睡觉时除外）----
        blink_factor = 1.0
        if state is not State.SLEEP:
            self._blink_timer -= dt
            if self._blink_timer <= 0.0 and self._blink_left <= 0.0:
                self._blink_left = self._blink_total
                self._blink_timer = self._rng.uniform(2.0, 5.5)
            if self._blink_left > 0.0:
                self._blink_left = max(0.0, self._blink_left - dt)
                progress = 1.0 - self._blink_left / self._blink_total
                blink_factor = 1.0 - math.sin(math.pi * progress)

        # ---- 特效相位：按固定步长推进，避免每帧都重绘 ----
        self.pose.phase += dt
        bucket = int(self.pose.phase * 6.0)
        phase_changed = bucket != self._phase_bucket
        self._phase_bucket = bucket

        # ---- 计算本帧最终参数 ----
        frame = Pose(**{f.name: getattr(self.pose, f.name) for f in fields(Pose)})
        frame.eye_open = max(0.0, min(1.0, frame.eye_open * blink_factor))
        if blink_factor < 0.98:
            self.animation = "Blink" if name in ("Idle", "Walk") else self.animation

        # ---- 是否需要重绘：任一参数变化超过容差，或特效相位推进 ----
        changed = False
        for key, tol in _TOLERANCE.items():
            if abs(getattr(frame, key) - getattr(self.render_pose, key)) > tol:
                changed = True
                break
        if not changed and phase_changed:
            if frame.stars > 0.02 or frame.zzz > 0.02 or frame.sweat > 0.02:
                changed = True

        if changed:
            self.render_pose = frame
        return self.render_pose, changed

    # ------------------------------ 内部 ------------------------------
    def _update_look(self, dt: float, facing: int, drowsy: float) -> None:
        """待机时偶尔换个视线方向；犯困时眼神发直。"""
        if drowsy > 0.35:
            self._look_target = 0.0
            return
        self._look_timer -= dt
        if self._look_timer <= 0.0:
            self._look_timer = self._rng.uniform(2.5, 6.0)
            choice = self._rng.random()
            if choice < 0.35:
                self._look_target = 0.0
            elif choice < 0.7:
                self._look_target = 0.6 * facing
            else:
                self._look_target = -0.45 * facing
