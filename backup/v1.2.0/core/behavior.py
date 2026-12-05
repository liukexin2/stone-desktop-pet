"""自主行为模块（Stone 的"大脑"）。

职责：在没有外部干预时，决定 Stone 接下来做什么——
继续发呆、开始走动、原地起跳，还是干脆睡着。

它只产生"意图（Decision）"，不直接改动物理状态；
真正的状态切换由 core/pet.py 根据意图完成。这样行为逻辑可以脱离界面单独测试。
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from enum import Enum
from typing import Optional

from .state_machine import State


class Intent(str, Enum):
    """行为决策产生的意图。"""

    NONE = "none"                # 保持现状
    START_WALK = "start_walk"    # 开始朝某个方向走
    STOP_WALK = "stop_walk"      # 停下来发呆
    JUMP = "jump"                # 原地起跳
    SLEEP = "sleep"              # 入睡


@dataclass
class Decision:
    """一次决策的结果。"""

    intent: Intent = Intent.NONE
    direction: int = 0           # 行走方向：1 向右，-1 向左
    duration: float = 0.0        # 这次行走打算持续多久


@dataclass
class WorldContext:
    """决策时需要了解的世界信息（由上层每帧传入）。"""

    state: Optional[State] = None
    on_ground: bool = True
    x: float = 0.0
    left: float = 0.0            # 屏幕左边界
    right: float = 0.0           # 屏幕右边界
    half_width: float = 0.0
    facing: int = 1


@dataclass
class BehaviorConfig:
    """自主行为参数。"""

    idle_min: float = 2.0
    idle_max: float = 6.0
    walk_min: float = 1.5
    walk_max: float = 4.5
    jump_probability: float = 0.2
    walk_probability: float = 0.65
    auto_sleep: bool = True
    sleep_after: float = 45.0


class BehaviorBrain:
    """Stone 的自主行为决策器。"""

    def __init__(
        self,
        config: BehaviorConfig | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self.config = config or BehaviorConfig()
        self._rng = rng or random.Random()
        self.enabled: bool = True        # False 表示"暂停自动移动"
        self.quiet_time: float = 0.0     # 距离上一次自主行动 / 互动过去了多久
        self._decision_timer: float = self._rand_idle()
        self._walk_left: float = 0.0     # 本次行走剩余时间

    # ------------------------------ 工具 ------------------------------
    def _rand_idle(self) -> float:
        return self._rng.uniform(self.config.idle_min, self.config.idle_max)

    def _rand_walk(self) -> float:
        return self._rng.uniform(self.config.walk_min, self.config.walk_max)

    def set_enabled(self, enabled: bool) -> None:
        """暂停 / 恢复自主移动。"""
        self.enabled = bool(enabled)
        if not self.enabled:
            self._walk_left = 0.0
            self.quiet_time = 0.0
            self._decision_timer = self._rand_idle()

    def reset_quiet(self) -> None:
        """有互动或自主行动发生时调用：重置"闲置计时"。"""
        self.quiet_time = 0.0
        self._decision_timer = self._rand_idle()

    @property
    def drowsy(self) -> float:
        """困倦程度 0~1：闲置时间接近 sleep_after 时逐渐升高。"""
        if not self.config.auto_sleep or self.config.sleep_after <= 0:
            return 0.0
        start = self.config.sleep_after * 0.55
        if self.quiet_time <= start:
            return 0.0
        span = max(0.001, self.config.sleep_after - start)
        return min(1.0, (self.quiet_time - start) / span)

    # ------------------------------ 决策 ------------------------------
    def update(self, dt: float, ctx: WorldContext) -> Decision:
        """每帧调用，返回本帧的决策。"""
        if dt <= 0:
            return Decision()

        # 暂停自动移动：什么都不做
        if not self.enabled:
            return Decision()

        state = ctx.state

        # 被拖动、被点击互动时不做自主决策
        if state in (State.DRAG, State.INTERACT):
            self.reset_quiet()
            return Decision()

        # 睡觉时保持睡眠，直到外部唤醒
        if state is State.SLEEP:
            return Decision()

        # 空中不做决策（跳跃中 / 下落中）
        if not ctx.on_ground or state in (State.JUMP, State.FALL):
            return Decision()

        # ---- 行走中：计时走完就停，撞到边缘就掉头 ----
        if state is State.WALK:
            self._walk_left -= dt
            if self._walk_left <= 0.0:
                self.reset_quiet()
                return Decision(Intent.STOP_WALK)
            if self._hitting_edge(ctx):
                duration = self._rand_walk()
                self._walk_left = duration
                return Decision(Intent.START_WALK, direction=-ctx.facing, duration=duration)
            return Decision()

        # ---- 待机 / 落地缓冲：累计闲置时间，到点做一次决策 ----
        self.quiet_time += dt
        self._decision_timer -= dt

        if self.config.auto_sleep and self.quiet_time >= self.config.sleep_after:
            return Decision(Intent.SLEEP)

        if self._decision_timer <= 0.0:
            roll = self._rng.random()
            if roll < self.config.jump_probability:
                self.reset_quiet()
                return Decision(Intent.JUMP)
            if roll < self.config.jump_probability + self.config.walk_probability:
                direction = self._pick_direction(ctx)
                duration = self._rand_walk()
                self._walk_left = duration
                self.quiet_time = 0.0
                return Decision(Intent.START_WALK, direction=direction, duration=duration)
            # 这次什么都不做，继续发呆
            self._decision_timer = self._rand_idle()

        return Decision()

    # ------------------------------ 内部 ------------------------------
    def _hitting_edge(self, ctx: WorldContext) -> bool:
        """判断是否正朝着已经很近的屏幕边缘走。"""
        margin = max(24.0, (ctx.right - ctx.left) * 0.04)
        if ctx.facing > 0 and ctx.x >= ctx.right - ctx.half_width - margin:
            return True
        if ctx.facing < 0 and ctx.x <= ctx.left + ctx.half_width + margin:
            return True
        return False

    def _pick_direction(self, ctx: WorldContext) -> int:
        """挑一个行走方向：靠近边缘时往回走，否则随机。"""
        width = max(1.0, ctx.right - ctx.left)
        left_gap = ctx.x - ctx.left
        right_gap = ctx.right - ctx.x
        if left_gap < width * 0.18:
            return 1
        if right_gap < width * 0.18:
            return -1
        return 1 if self._rng.random() < 0.5 else -1
