"""状态机模块。

只负责"当前处于哪个状态、状态持续了多久、进出状态时调用谁"，
不包含任何业务判断——业务逻辑由 core/pet.py 注册的回调提供。
"""

from __future__ import annotations

from enum import Enum
from typing import Callable, Dict, Optional


class State(str, Enum):
    """Stone 的行为状态。"""

    IDLE = "idle"            # 待机
    WALK = "walk"            # 行走
    JUMP = "jump"            # 起跳上升
    FALL = "fall"            # 下落
    LAND = "land"            # 落地缓冲
    SLEEP = "sleep"          # 睡觉
    DRAG = "drag"            # 被鼠标拖动
    INTERACT = "interact"    # 被点击后的互动反馈

    def __str__(self) -> str:  # 方便日志输出
        return self.value


# 回调签名：enter(ctx) / exit(ctx) / update(dt, ctx)
EnterFunc = Callable[[dict], None]
ExitFunc = Callable[[dict], None]
UpdateFunc = Callable[[float, dict], None]


class StateMachine:
    """极简有限状态机。"""

    def __init__(self) -> None:
        self._enter: Dict[State, EnterFunc] = {}
        self._exit: Dict[State, ExitFunc] = {}
        self._update: Dict[State, UpdateFunc] = {}
        self.state: Optional[State] = None
        self.previous: Optional[State] = None
        self.elapsed: float = 0.0        # 当前状态已持续时间（秒）
        self.context: dict = {}          # 进入当前状态时携带的参数
        # 状态变化回调：on_change(old_state, new_state)
        self.on_change: Optional[Callable[[Optional[State], State], None]] = None

    # ------------------------------ 注册 ------------------------------
    def register(
        self,
        state: State,
        enter: Optional[EnterFunc] = None,
        update: Optional[UpdateFunc] = None,
        exit: Optional[ExitFunc] = None,
    ) -> None:
        if enter is not None:
            self._enter[state] = enter
        if update is not None:
            self._update[state] = update
        if exit is not None:
            self._exit[state] = exit

    # ------------------------------ 切换 ------------------------------
    def start(self, state: State, **ctx) -> None:
        """设置初始状态（不触发 exit 回调）。"""
        self.state = state
        self.previous = None
        self.elapsed = 0.0
        self.context = dict(ctx)
        handler = self._enter.get(state)
        if handler:
            handler(self.context)

    def change(self, state: State, force: bool = False, **ctx) -> bool:
        """切换到新状态。

        - 目标状态与当前相同且 force=False 时不切换，返回 False；
        - 切换顺序：旧状态 exit → 更新 state → 新状态 enter。
        """
        if self.state is state and not force:
            return False
        old = self.state
        if old is not None:
            exit_handler = self._exit.get(old)
            if exit_handler:
                exit_handler(self.context)
        self.previous = old
        self.state = state
        self.elapsed = 0.0
        self.context = dict(ctx)
        enter_handler = self._enter.get(state)
        if enter_handler:
            enter_handler(self.context)
        if self.on_change:
            self.on_change(old, state)
        return True

    # ------------------------------ 更新 ------------------------------
    def update(self, dt: float) -> None:
        """推进状态计时并调用当前状态的 update 回调。"""
        if self.state is None:
            return
        self.elapsed += dt
        handler = self._update.get(self.state)
        if handler:
            handler(dt, self.context)

    # ------------------------------ 查询 ------------------------------
    def is_state(self, *states: State) -> bool:
        return self.state in states

    @property
    def in_air(self) -> bool:
        return self.state in (State.JUMP, State.FALL)

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"<StateMachine state={self.state} elapsed={self.elapsed:.2f}>"
