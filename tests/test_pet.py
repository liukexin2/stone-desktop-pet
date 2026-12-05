"""Stone 本体（状态机 + 物理 + 行为 + 动画整合）测试。"""

from __future__ import annotations

import random

import pytest

from core.pet import StonePet
from core.state_machine import State
from utils.config_manager import DEFAULT_CONFIG

BOUNDS = (0.0, 1920.0, 1000.0)   # 左边界、右边界、地面 y


def make_pet(seed: int = 7, **overrides) -> StonePet:
    config = {
        "pet": dict(DEFAULT_CONFIG["pet"]),
        "behavior": dict(DEFAULT_CONFIG["behavior"]),
        "display": dict(DEFAULT_CONFIG["display"]),
    }
    for key, value in overrides.items():
        section, field = key.split(".")
        config[section][field] = value
    return StonePet(config, BOUNDS, random.Random(seed))


def run(pet: StonePet, seconds: float, step: float = 1 / 60) -> None:
    for _ in range(int(seconds / step)):
        pet.update(step)


def test_initial_state() -> None:
    pet = make_pet()
    assert pet.state is State.IDLE
    assert pet.physics.on_ground is True
    assert pet.y == pytest.approx(1000.0)


def test_jump_full_cycle() -> None:
    pet = make_pet()
    assert pet.jump() is True
    assert pet.state is State.JUMP
    seen = {pet.state}
    for _ in range(120):
        pet.update(1 / 60)
        seen.add(pet.state)
        if pet.state is State.IDLE:
            break
    assert State.FALL in seen, "上升到顶点后应转入 FALL"
    assert State.LAND in seen, "落地后应进入 LAND 缓冲"
    assert pet.state is State.IDLE
    assert pet.physics.on_ground is True
    assert pet.y == pytest.approx(1000.0)


def test_jump_twice_in_air_is_rejected() -> None:
    pet = make_pet()
    pet.jump()
    pet.update(1 / 60)
    assert pet.jump() is False


def test_click_gives_interact_then_idle() -> None:
    pet = make_pet()
    pet.poke()
    assert pet.state is State.INTERACT
    pet.update(1 / 60)
    assert pet.anim.animation == "Happy"
    run(pet, 2.0)
    assert pet.state is State.IDLE


def test_click_in_air_uses_overlay() -> None:
    pet = make_pet()
    pet.jump()
    pet.update(1 / 60)
    pet.poke()
    # 空中不进入 INTERACT 状态，但表情覆盖为 Happy
    assert pet.state in (State.JUMP, State.FALL)
    pet.update(1 / 60)
    assert pet.anim.animation == "Happy"


def test_drag_pauses_autonomy_and_release_falls() -> None:
    pet = make_pet()
    pet.begin_drag()
    assert pet.state is State.DRAG
    pet.drag_to(500.0, 600.0)
    run(pet, 0.5)
    # 拖动期间不会自己走，也不会自己掉下来
    assert pet.state is State.DRAG
    assert pet.x == pytest.approx(500.0)
    assert pet.y == pytest.approx(600.0)

    pet.end_drag()
    assert pet.state is State.FALL
    run(pet, 1.0)
    assert pet.physics.on_ground is True
    assert pet.y == pytest.approx(1000.0)
    assert pet.state in (State.IDLE, State.LAND)


def test_release_on_ground_goes_idle() -> None:
    pet = make_pet()
    pet.begin_drag()
    pet.drag_to(700.0, 1000.0)
    pet.end_drag()
    assert pet.state is State.IDLE
    assert pet.physics.on_ground is True


def test_throw_keeps_horizontal_speed() -> None:
    pet = make_pet()
    pet.begin_drag()
    pet.drag_to(500.0, 500.0)
    pet.end_drag(vx=600.0, vy=0.0)
    run(pet, 0.2)
    assert pet.x > 500.0


def test_pause_stops_walking() -> None:
    pet = make_pet(**{"behavior.idle_min": 0.5, "behavior.idle_max": 0.5,
                      "behavior.walk_probability": 1.0, "behavior.jump_probability": 0.0})
    run(pet, 1.5)
    assert pet.state is State.WALK
    assert pet.paused is False

    assert pet.toggle_pause() is True
    assert pet.state is State.IDLE
    x_before = pet.x
    run(pet, 3.0)
    assert pet.x == pytest.approx(x_before), "暂停后不应自主移动"

    assert pet.toggle_pause() is False
    run(pet, 1.5)
    assert pet.state is State.WALK


def test_sleep_and_wake() -> None:
    pet = make_pet()
    assert pet.sleep() is True
    assert pet.state is State.SLEEP
    x_before = pet.x
    run(pet, 5.0)
    assert pet.x == pytest.approx(x_before), "睡觉时不应移动"
    assert pet.wake() is True
    assert pet.state is State.IDLE


def test_click_wakes_up() -> None:
    pet = make_pet()
    pet.sleep()
    pet.poke()
    assert pet.state is State.INTERACT


def test_auto_sleep_after_long_idle() -> None:
    pet = make_pet(**{"behavior.idle_min": 999.0, "behavior.idle_max": 999.0,
                      "behavior.sleep_after": 5.0})
    run(pet, 6.0)
    assert pet.state is State.SLEEP


def test_walk_reaches_edge_and_turns() -> None:
    pet = make_pet(**{"behavior.idle_min": 0.2, "behavior.idle_max": 0.2,
                      "behavior.walk_probability": 1.0, "behavior.jump_probability": 0.0,
                      "behavior.walk_min": 30.0, "behavior.walk_max": 30.0,
                      "pet.walk_speed": 400.0})
    run(pet, 12.0)
    # 撞墙后应掉头，不会卡在边缘
    assert pet.physics.min_x <= pet.x <= pet.physics.max_x
    assert pet.state in (State.WALK, State.IDLE, State.LAND, State.JUMP, State.FALL)


def test_animation_follows_state() -> None:
    pet = make_pet()
    assert pet.anim.animation in ("Idle", "Blink", "Sleepy")
    pet.jump()
    pet.update(1 / 60)
    assert pet.anim.animation == "Jump"
    pet.begin_drag()
    pet.update(1 / 60)
    assert pet.anim.animation == "Surprised"


def test_idle_lowers_fps_when_static() -> None:
    pet = make_pet(**{"behavior.idle_min": 999.0, "behavior.idle_max": 999.0,
                      "behavior.auto_sleep": False})
    run(pet, 3.0)
    # 待机且画面基本静止时，刷新率应低于运动时的上限
    assert pet.target_fps <= 20


def test_fuzz_never_escapes_bounds() -> None:
    """随机操作 5 分钟（模拟），不变量必须始终成立。"""
    rng = random.Random(1234)
    pet = make_pet(seed=99)
    for step in range(60 * 300):
        roll = rng.random()
        if roll < 0.002:
            pet.jump()
        elif roll < 0.004:
            pet.poke()
        elif roll < 0.006:
            pet.begin_drag()
            pet.drag_to(rng.uniform(-200, 2200), rng.uniform(0, 1200))
            pet.end_drag(rng.uniform(-1500, 1500), rng.uniform(-1500, 500))
        elif roll < 0.008:
            pet.toggle_pause()
        elif roll < 0.010:
            pet.sleep()
        elif roll < 0.012:
            pet.wake()
        pet.update(1 / 60)

        assert pet.physics.min_x - 0.01 <= pet.x <= pet.physics.max_x + 0.01, "跑出屏幕"
        assert pet.y <= pet.physics.ground_y + 0.01, "穿过地面"
        assert pet.state is not None


def test_fuzz_always_lands() -> None:
    """反复起跳，每次都必须落回地面并回到地面状态。"""
    pet = make_pet(seed=5)
    pet.toggle_pause()   # 关掉自主行为，排除「自己又跳了」的干扰
    for _ in range(30):
        pet.jump()
        for _ in range(240):
            pet.update(1 / 60)
        assert pet.physics.on_ground is True
        assert pet.y == pytest.approx(1000.0)
        assert pet.state in (State.IDLE, State.LAND)
