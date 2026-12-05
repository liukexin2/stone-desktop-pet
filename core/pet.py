"""Stone 本体：把物理、行为、动画、状态机粘合在一起。

这一层完全不依赖 Qt，所以可以在无界面环境下跑自动化测试。

对外接口（供 ui/pet_window.py 调用）：
- update(dt)                 每帧推进
- set_bounds(...)            屏幕边界变化（切换显示器、分辨率变化）
- apply_settings()           配置变更后热更新
- begin_drag / drag_to / end_drag   鼠标拖动
- poke / jump / happy / sleep / wake / toggle_pause   互动与菜单动作
- pose / physics / state / dirty / target_fps          供绘制与性能调节
"""

from __future__ import annotations

import random
from dataclasses import replace
from typing import Any, Callable, Optional, Tuple

from .animation import AnimationDirector, Pose
from .behavior import BehaviorBrain, BehaviorConfig, Decision, Intent, WorldContext
from .physics import PhysicsBody, PhysicsConfig, PhysicsEvent
from .sprite_animation import AnimatorConfig, SpriteAnimator
from .state_machine import State, StateMachine


def _make_getter(config: Any) -> Callable[[str, Any], Any]:
    """把 dict 或带 get(dotted, default) 的对象统一成取值函数。"""
    if isinstance(config, dict):
        def getter(dotted: str, default: Any = None) -> Any:
            node: Any = config
            for part in dotted.split("."):
                if not isinstance(node, dict) or part not in node:
                    return default
                node = node[part]
            return node
        return getter
    return lambda dotted, default=None: config.get(dotted, default)


class StonePet:
    """一块会自己动的小石头。"""

    def __init__(
        self,
        config: Any,
        bounds: Tuple[float, float, float],
        rng: random.Random | None = None,
    ) -> None:
        self._get = _make_getter(config)
        self._config = config
        self._rng = rng or random.Random()

        width = float(self._get("pet.width", 140))
        height = float(self._get("pet.height", 100))
        left, right, ground_y = bounds

        self.physics_config = PhysicsConfig()
        self.behavior_config = BehaviorConfig()
        self._load_configs()

        self.physics = PhysicsBody(
            x=(left + right) / 2.0,
            y=ground_y,
            width=width,
            height=height,
            ground_y=ground_y,
            left=left,
            right=right,
            config=self.physics_config,
        )
        self.brain = BehaviorBrain(self.behavior_config, self._rng)
        # V1.0 的参数平滑导演：现在是兜底（PNG 帧缺失时用）与母版
        self.anim = AnimationDirector(self._rng)
        # V1.2 的逐帧动画播放器：正常情况下由它决定显示哪一帧
        self.sprite = SpriteAnimator(self._rng, AnimatorConfig())
        self._load_animation_config()
        self.fsm = StateMachine()
        self._register_states()

        self.facing: int = 1               # 1 朝右，-1 朝左
        self.paused: bool = False          # 是否暂停了自动移动
        self.pose: Pose = self.anim.render_pose
        self.dirty: bool = True            # 本帧是否需要重绘
        self.target_fps: int = 30          # 建议的刷新帧率
        self._interact_left: float = 0.0
        self._land_left: float = 0.0
        self._land_impact: float = 0.0     # 最近一次落地冲击速度（给帧动画用）
        self._overlay_name: Optional[str] = None
        self._overlay_left: float = 0.0
        self._sprite_changed: bool = True

        self.fsm.start(State.IDLE)

    # ------------------------------ 配置 ------------------------------
    def _load_configs(self) -> None:
        """把配置里的数值灌进物理与行为参数对象。"""
        pc = self.physics_config
        pc.gravity = float(self._get("pet.gravity", pc.gravity))
        pc.jump_speed = float(self._get("pet.jump_speed", pc.jump_speed))
        pc.walk_speed = float(self._get("pet.walk_speed", pc.walk_speed))
        pc.max_fall_speed = float(self._get("pet.max_fall_speed", pc.max_fall_speed))

        bc = self.behavior_config
        bc.idle_min = float(self._get("behavior.idle_min", bc.idle_min))
        bc.idle_max = float(self._get("behavior.idle_max", bc.idle_max))
        bc.walk_min = float(self._get("behavior.walk_min", bc.walk_min))
        bc.walk_max = float(self._get("behavior.walk_max", bc.walk_max))
        bc.jump_probability = float(self._get("behavior.jump_probability", bc.jump_probability))
        bc.walk_probability = float(self._get("behavior.walk_probability", bc.walk_probability))
        bc.auto_sleep = bool(self._get("behavior.auto_sleep", bc.auto_sleep))
        bc.sleep_after = float(self._get("behavior.sleep_after", bc.sleep_after))

        # V1.3 行为总开关
        self.auto_move = bool(self._get("behavior.auto_move", True))
        self.auto_jump = bool(self._get("behavior.auto_jump", True))
        self.random_actions = bool(self._get("behavior.random_actions", True))

    def _load_animation_config(self) -> None:
        """把动画速度 / 随机小动作设置应用到帧播放器。"""
        if not hasattr(self, "sprite"):
            return
        cfg = self.sprite.config
        cfg.speed = float(self._get("animation.speed", cfg.speed))
        cfg.walk_reference_speed = float(
            self._get("pet.walk_speed", cfg.walk_reference_speed)
        )
        if getattr(self, "random_actions", True):
            cfg.blink_min = 2.0
            cfg.blink_max = 5.5
            cfg.variant_min = 4.0
            cfg.variant_max = 9.0
        else:
            # 间隔拉到极大，等于关掉随机眨眼 / 换表情
            cfg.blink_min = 3600.0
            cfg.blink_max = 7200.0
            cfg.variant_min = 3600.0
            cfg.variant_max = 7200.0
        self.effects_enabled = bool(self._get("animation.effects", True))

    def apply_settings(self) -> None:
        """配置被修改后热更新（设置窗口点确定时调用）。"""
        self._load_configs()
        self._load_animation_config()
        self.physics.set_size(
            float(self._get("pet.width", self.physics.width)),
            float(self._get("pet.height", self.physics.height)),
        )
        # 参数变了，重新开始计算下一次自主决策
        self.brain.reset_quiet()
        self.dirty = True

    def set_bounds(self, left: float, right: float, ground_y: float) -> None:
        """屏幕边界或地面高度变化。"""
        self.physics.set_bounds(left, right, ground_y)
        self.dirty = True

    # ------------------------------ 状态注册 ------------------------------
    def _register_states(self) -> None:
        fsm = self.fsm
        fsm.register(State.IDLE, enter=self._enter_idle, update=self._update_idle)
        fsm.register(State.WALK, enter=self._enter_walk, update=self._update_walk)
        fsm.register(State.JUMP, update=self._update_jump)
        fsm.register(State.FALL, update=self._update_fall)
        fsm.register(State.LAND, enter=self._enter_land, update=self._update_land)
        fsm.register(State.SLEEP, enter=self._enter_sleep, update=self._update_sleep)
        fsm.register(State.DRAG, enter=self._enter_drag)
        fsm.register(State.INTERACT, enter=self._enter_interact, update=self._update_interact)

    # ---- IDLE ----
    def _enter_idle(self, ctx: dict) -> None:
        self.dirty = True

    def _update_idle(self, dt: float, ctx: dict) -> None:
        self.physics.apply_ground_friction(dt)

    # ---- WALK ----
    def _enter_walk(self, ctx: dict) -> None:
        direction = ctx.get("direction")
        if direction in (1, -1):
            self.facing = direction
        self.physics.vx = self.facing * self.physics_config.walk_speed
        self.dirty = True

    def _update_walk(self, dt: float, ctx: dict) -> None:
        # 保持匀速行走；一旦离地（例如地面变化）立即转入下落
        if not self.physics.on_ground:
            self.fsm.change(State.FALL)
            return
        self.physics.vx = self.facing * self.physics_config.walk_speed

    # ---- JUMP / FALL ----
    def _update_jump(self, dt: float, ctx: dict) -> None:
        # 上升到最高点（竖直速度变为向下）后转入下落
        if self.physics.vy >= 0.0:
            self.fsm.change(State.FALL)

    def _update_fall(self, dt: float, ctx: dict) -> None:
        pass

    # ---- LAND ----
    def _enter_land(self, ctx: dict) -> None:
        impact = float(ctx.get("impact", 0.0))
        # 落地越重，缓冲时间越长
        self._land_left = max(0.12, min(0.28, impact / 4000.0))
        self._land_impact = impact
        self.dirty = True

    def _update_land(self, dt: float, ctx: dict) -> None:
        self.physics.apply_ground_friction(dt)
        self._land_left -= dt
        if self._land_left <= 0.0:
            self.fsm.change(State.IDLE)

    # ---- SLEEP ----
    def _enter_sleep(self, ctx: dict) -> None:
        self.physics.stop()
        self.brain.reset_quiet()
        self.dirty = True

    def _update_sleep(self, dt: float, ctx: dict) -> None:
        self.physics.apply_ground_friction(dt)

    # ---- DRAG ----
    def _enter_drag(self, ctx: dict) -> None:
        self.physics.vx = 0.0
        self.physics.vy = 0.0
        self.physics.on_ground = False
        self.brain.reset_quiet()
        self.dirty = True

    # ---- INTERACT ----
    def _enter_interact(self, ctx: dict) -> None:
        self._interact_left = float(ctx.get("duration", 1.2))
        self.brain.reset_quiet()
        self.dirty = True

    def _update_interact(self, dt: float, ctx: dict) -> None:
        self.physics.apply_ground_friction(dt)
        self._interact_left -= dt
        if self._interact_left <= 0.0:
            self.fsm.change(State.IDLE)

    # ------------------------------ 主循环 ------------------------------
    def update(self, dt: float) -> None:
        """推进一帧：决策 → 物理 → 事件 → 状态逻辑 → 动画。"""
        if dt <= 0:
            return

        # 1. 自主决策
        ctx = WorldContext(
            state=self.fsm.state,
            on_ground=self.physics.on_ground,
            x=self.physics.x,
            left=self.physics.left,
            right=self.physics.right,
            half_width=self.physics.half_width,
            facing=self.facing,
        )
        decision = self.brain.update(dt, ctx)
        self._apply_decision(decision)

        # 2. 物理推进 + 事件处理（被拖动时物理完全由鼠标接管）
        if self.fsm.state is State.DRAG:
            events = []
        else:
            events = self.physics.update(dt)
            self._handle_events(events)

        # 3. 状态内逻辑（计时、切换）
        self.fsm.update(dt)

        # 4. 一次性表情覆盖（空中被点击等情况）
        if self._overlay_left > 0.0:
            self._overlay_left -= dt
            if self._overlay_left <= 0.0:
                self._overlay_name = None

        # 5. 动画
        pose, changed = self.anim.update(
            dt=dt,
            state=self.fsm.state,
            facing=self.facing,
            vx=self.physics.vx,
            vy=self.physics.vy,
            on_ground=self.physics.on_ground,
            drowsy=self.brain.drowsy,
            overlay=self._overlay_name,
        )
        # 动画特效开关：星星 / 汗滴 / zzz / 腮红不画，但身体动作照常
        if not getattr(self, "effects_enabled", True):
            pose = replace(pose, stars=0.0, zzz=0.0, sweat=0.0, blush=0.0)
        self.pose = pose

        # 6. 逐帧动画：帧索引由物理状态驱动（跳跃高度与动画不会错位）
        self._sprite_changed = self.sprite.update(
            dt=dt,
            state=self.fsm.state,
            vx=self.physics.vx,
            vy=self.physics.vy,
            on_ground=self.physics.on_ground,
            drowsy=self.brain.drowsy,
            overlay=self._overlay_name,
            land_impact=self._land_impact if self.fsm.state is State.LAND else 0.0,
        )
        self._update_activity(changed)

    def _apply_decision(self, decision: Decision) -> None:
        intent = decision.intent
        if intent is Intent.NONE:
            return
        if intent is Intent.JUMP:
            if self.auto_jump:
                self.jump()
        elif intent in (Intent.START_WALK, Intent.STOP_WALK):
            if not self.auto_move:
                return
            if intent is Intent.START_WALK:
                if self.fsm.state in (State.IDLE, State.LAND, State.INTERACT):
                    self.fsm.change(State.WALK, direction=decision.direction)
            elif self.fsm.state is State.WALK:
                self.physics.stop()
                self.fsm.change(State.IDLE)
        elif intent is Intent.SLEEP:
            if self.behavior_config.auto_sleep:
                self.sleep()

    def _handle_events(self, events) -> None:
        for kind, value in events:
            if kind is PhysicsEvent.LANDED:
                # 只有在空中状态才需要落地缓冲；其它情况（例如地面抬高）忽略
                if self.fsm.state in (State.JUMP, State.FALL):
                    self.fsm.change(State.LAND, impact=value)
            elif kind in (PhysicsEvent.HIT_LEFT, PhysicsEvent.HIT_RIGHT):
                # 撞墙：转身并继续走
                self.facing = 1 if kind is PhysicsEvent.HIT_LEFT else -1
                if self.fsm.state is State.WALK:
                    self.physics.vx = self.facing * self.physics_config.walk_speed
                self.dirty = True

    def _update_activity(self, anim_changed: bool) -> None:
        """决定本帧是否需要重绘，以及下一帧建议的刷新帧率。"""
        state = self.fsm.state
        moving = (
            not self.physics.on_ground
            or abs(self.physics.vx) > 1.0
            or state in (State.WALK, State.JUMP, State.FALL, State.LAND, State.DRAG)
        )
        # 帧动画变了也要重绘
        self.dirty = bool(anim_changed or self._sprite_changed or moving)

        max_fps = int(self._get("display.fps", 30))
        if moving:
            self.target_fps = max_fps
        elif state is State.SLEEP:
            self.target_fps = min(max_fps, 12)
        elif anim_changed or self._sprite_changed:
            self.target_fps = min(max_fps, 20)
        else:
            # 画面完全静止时把刷新率降到很低，几乎不占 CPU
            self.target_fps = 5

    # ------------------------------ 互动 ------------------------------
    def poke(self) -> None:
        """单击：给一个开心的表情反馈。"""
        self._react(1.2)

    def happy(self, duration: float = 2.0) -> None:
        """菜单「开心」。"""
        self._react(duration)

    def _react(self, duration: float) -> None:
        self.brain.reset_quiet()
        if self.fsm.state is State.DRAG:
            return
        if self.fsm.state is State.SLEEP:
            self.wake()
        if self.physics.on_ground:
            self.fsm.change(State.INTERACT, force=True, duration=duration)
        else:
            # 空中没法进入互动状态，用一次性表情覆盖代替
            self._overlay_name = "Happy"
            self._overlay_left = duration
            self.dirty = True

    def jump(self) -> bool:
        """起跳（双击 / 菜单 / 自主决策）。返回是否成功。"""
        if self.fsm.state is State.DRAG:
            return False
        if not self.physics.on_ground:
            return False
        if self.fsm.state is State.SLEEP:
            self.wake()
        if self.physics.jump(self.physics_config.jump_speed):
            self.fsm.change(State.JUMP, force=True)
            self.brain.reset_quiet()
            self.dirty = True
            return True
        return False

    def sleep(self) -> bool:
        """入睡。空中不允许入睡。"""
        if self.fsm.state is State.SLEEP or self.fsm.state is State.DRAG:
            return False
        if not self.physics.on_ground:
            return False
        self.physics.stop()
        self.fsm.change(State.SLEEP, force=True)
        return True

    def wake(self) -> bool:
        """叫醒。"""
        if self.fsm.state is not State.SLEEP:
            return False
        self.fsm.change(State.IDLE, force=True)
        self.brain.reset_quiet()
        return True

    def toggle_pause(self) -> bool:
        """暂停 / 恢复自动移动。返回暂停后的状态。"""
        self.paused = not self.paused
        self.brain.set_enabled(not self.paused)
        if self.paused and self.fsm.state is State.WALK:
            self.physics.stop()
            self.fsm.change(State.IDLE)
        self.dirty = True
        return self.paused

    # ------------------------------ 拖动 ------------------------------
    def begin_drag(self) -> None:
        """鼠标按住开始拖动。"""
        self.fsm.change(State.DRAG, force=True)
        self.dirty = True

    def drag_to(self, x: float, y: float) -> None:
        """拖动过程中更新位置（脚底中心）。"""
        if self.fsm.state is not State.DRAG:
            return
        self.physics.place(x, y)
        self.dirty = True

    def end_drag(self, vx: float = 0.0, vy: float = 0.0) -> None:
        """松手。若离地则带着抛掷速度下落。"""
        if self.fsm.state is not State.DRAG:
            return
        self.physics.launch(vx, vy)
        if self.physics.y >= self.physics.ground_y - 1.0:
            # 就放在地面上：直接落地
            self.physics.y = self.physics.ground_y
            self.physics.vy = 0.0
            self.physics.on_ground = True
            self.fsm.change(State.IDLE, force=True)
        else:
            self.fsm.change(State.FALL, force=True)
        self.brain.reset_quiet()
        self.dirty = True

    # ------------------------------ 查询 ------------------------------
    @property
    def state(self) -> Optional[State]:
        return self.fsm.state

    @property
    def x(self) -> float:
        return self.physics.x

    @property
    def y(self) -> float:
        return self.physics.y

    @property
    def is_sleeping(self) -> bool:
        return self.fsm.state is State.SLEEP

    @property
    def is_dragging(self) -> bool:
        return self.fsm.state is State.DRAG

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"<StonePet state={self.fsm.state} x={self.x:.0f} y={self.y:.0f}>"
