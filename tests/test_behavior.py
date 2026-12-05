"""行为决策与状态机单元测试。"""

from __future__ import annotations

import random

import pytest

from core.behavior import BehaviorBrain, BehaviorConfig, Intent, WorldContext
from core.state_machine import State, StateMachine


# ---------------------------------------------------------------------------
# 状态机
# ---------------------------------------------------------------------------
def test_state_machine_basic_transitions() -> None:
    fsm = StateMachine()
    log = []
    fsm.register(State.IDLE, enter=lambda ctx: log.append("enter_idle"))
    fsm.register(State.WALK, enter=lambda ctx: log.append("enter_walk"),
                 exit=lambda ctx: log.append("exit_walk"))
    fsm.register(State.WALK, update=lambda dt, ctx: log.append("update_walk"))

    fsm.start(State.IDLE)
    assert fsm.state is State.IDLE
    assert log == ["enter_idle"]

    assert fsm.change(State.WALK) is True
    assert fsm.state is State.WALK
    assert fsm.previous is State.IDLE
    assert log == ["enter_idle", "enter_walk"]

    # 重复切到同一状态默认不触发
    assert fsm.change(State.WALK) is False
    assert fsm.change(State.WALK, force=True) is True

    fsm.update(0.5)
    assert fsm.elapsed == pytest.approx(0.5)
    assert "update_walk" in log

    fsm.change(State.IDLE)
    assert "exit_walk" in log


def test_state_machine_on_change_callback() -> None:
    fsm = StateMachine()
    changes = []
    fsm.on_change = lambda old, new: changes.append((old, new))
    fsm.start(State.IDLE)
    fsm.change(State.JUMP)
    fsm.change(State.FALL)
    assert changes == [(State.IDLE, State.JUMP), (State.JUMP, State.FALL)]


def test_state_machine_in_air() -> None:
    fsm = StateMachine()
    fsm.start(State.JUMP)
    assert fsm.in_air is True
    fsm.change(State.LAND)
    assert fsm.in_air is False


# ---------------------------------------------------------------------------
# 行为决策
# ---------------------------------------------------------------------------
def make_brain(**overrides) -> BehaviorBrain:
    cfg = BehaviorConfig(**overrides)
    return BehaviorBrain(cfg, random.Random(42))


def ctx(state=State.IDLE, on_ground=True, x=960.0, facing=1) -> WorldContext:
    return WorldContext(
        state=state, on_ground=on_ground, x=x,
        left=0.0, right=1920.0, half_width=70.0, facing=facing,
    )


def test_idle_then_walk() -> None:
    brain = make_brain(idle_min=1.0, idle_max=1.0, walk_probability=1.0, jump_probability=0.0)
    decisions = []
    for _ in range(120):
        decisions.append(brain.update(1 / 60, ctx()))
    intents = [d.intent for d in decisions]
    assert Intent.START_WALK in intents
    first = decisions[intents.index(Intent.START_WALK)]
    assert first.direction in (1, -1)
    assert first.duration > 0


def test_idle_then_jump() -> None:
    brain = make_brain(idle_min=1.0, idle_max=1.0, walk_probability=0.0, jump_probability=1.0)
    intents = [brain.update(1 / 60, ctx()).intent for _ in range(120)]
    assert Intent.JUMP in intents


def test_walk_stops_after_duration() -> None:
    brain = make_brain(walk_min=1.0, walk_max=1.0)
    brain._walk_left = 1.0
    intents = [brain.update(1 / 60, ctx(state=State.WALK)).intent for _ in range(120)]
    assert Intent.STOP_WALK in intents


def test_walk_turns_at_edge() -> None:
    brain = make_brain(walk_min=5.0, walk_max=5.0)
    brain._walk_left = 5.0   # 模拟「刚开始走」
    # 贴着右边缘往右走 → 应该掉头
    decision = brain.update(1 / 60, ctx(state=State.WALK, x=1850.0, facing=1))
    assert decision.intent is Intent.START_WALK
    assert decision.direction == -1
    # 贴着左边缘往左走 → 掉头向右
    brain._walk_left = 5.0
    decision = brain.update(1 / 60, ctx(state=State.WALK, x=80.0, facing=-1))
    assert decision.direction == 1


def test_walk_stops_before_edge_check() -> None:
    """行走时间用完时优先停下，而不是掉头。"""
    brain = make_brain(walk_min=1.0, walk_max=1.0)
    brain._walk_left = 0.0
    decision = brain.update(1 / 60, ctx(state=State.WALK, x=1850.0, facing=1))
    assert decision.intent is Intent.STOP_WALK


def test_direction_avoids_edges() -> None:
    brain = make_brain()
    assert brain._pick_direction(ctx(x=100.0)) == 1
    assert brain._pick_direction(ctx(x=1800.0)) == -1


def test_paused_brain_makes_no_decisions() -> None:
    brain = make_brain(idle_min=0.5, idle_max=0.5, walk_probability=1.0, jump_probability=0.0)
    brain.set_enabled(False)
    for _ in range(600):
        assert brain.update(1 / 60, ctx()).intent is Intent.NONE
    # 恢复后重新开始决策
    brain.set_enabled(True)
    intents = [brain.update(1 / 60, ctx()).intent for _ in range(120)]
    assert Intent.START_WALK in intents


def test_no_decisions_while_dragging_or_sleeping() -> None:
    brain = make_brain(idle_min=0.5, idle_max=0.5, walk_probability=1.0, jump_probability=0.0)
    for state in (State.DRAG, State.INTERACT, State.SLEEP):
        for _ in range(300):
            assert brain.update(1 / 60, ctx(state=state)).intent is Intent.NONE


def test_no_decisions_in_air() -> None:
    brain = make_brain(idle_min=0.5, idle_max=0.5, walk_probability=1.0)
    for state in (State.JUMP, State.FALL):
        for _ in range(300):
            assert brain.update(1 / 60, ctx(state=state, on_ground=False)).intent is Intent.NONE


def test_sleep_after_long_idle() -> None:
    brain = make_brain(idle_min=100.0, idle_max=100.0, sleep_after=5.0)
    intents = [brain.update(1 / 60, ctx()).intent for _ in range(600)]
    assert Intent.SLEEP in intents


def test_auto_sleep_disabled() -> None:
    brain = make_brain(idle_min=100.0, idle_max=100.0, sleep_after=5.0, auto_sleep=False)
    for _ in range(600):
        assert brain.update(1 / 60, ctx()).intent is not Intent.SLEEP
    assert brain.drowsy == 0.0


def test_drowsy_ramps_up() -> None:
    brain = make_brain(idle_min=100.0, idle_max=100.0, sleep_after=10.0)
    assert brain.drowsy == 0.0
    for _ in range(60 * 6):  # 6 秒
        brain.update(1 / 60, ctx())
    assert 0.0 < brain.drowsy < 1.0


def test_interaction_resets_quiet_time() -> None:
    brain = make_brain(idle_min=100.0, idle_max=100.0, sleep_after=5.0)
    for _ in range(240):
        brain.update(1 / 60, ctx())
    assert brain.quiet_time > 3.0
    brain.update(1 / 60, ctx(state=State.INTERACT))
    assert brain.quiet_time == 0.0
