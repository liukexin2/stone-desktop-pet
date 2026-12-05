"""物理系统单元测试。"""

from __future__ import annotations

import pytest

from core.physics import PhysicsBody, PhysicsConfig, PhysicsEvent


@pytest.fixture
def body() -> PhysicsBody:
    """一个站在地面中央的石头：屏幕 0~1920，地面 y=1000。"""
    return PhysicsBody(
        x=960.0,
        y=1000.0,
        width=140.0,
        height=100.0,
        ground_y=1000.0,
        left=0.0,
        right=1920.0,
        config=PhysicsConfig(),
    )


def test_initial_state(body: PhysicsBody) -> None:
    assert body.on_ground is True
    assert body.vx == 0.0 and body.vy == 0.0
    assert body.scale_x == 1.0 and body.scale_y == 1.0
    assert body.is_at_rest is True


def test_gravity_makes_it_fall(body: PhysicsBody) -> None:
    body.y = 800.0
    body.on_ground = False
    events = []
    for _ in range(60):
        events += body.update(1 / 60)
    kinds = [kind for kind, _ in events]
    assert PhysicsEvent.LANDED in kinds
    assert body.y == pytest.approx(1000.0)
    assert body.on_ground is True
    assert body.vy == 0.0
    # 落地速度应接近 sqrt(2*g*h)
    impact = [value for kind, value in events if kind is PhysicsEvent.LANDED][0]
    assert impact == pytest.approx((2 * 2400 * 200) ** 0.5, rel=0.05)


def test_jump_apex_and_landing(body: PhysicsBody) -> None:
    assert body.jump() is True
    assert body.on_ground is False
    assert body.vy < 0

    min_y = body.y
    landed = False
    steps = 0
    while not landed and steps < 600:
        for kind, _ in body.update(1 / 60):
            if kind is PhysicsEvent.LANDED:
                landed = True
        min_y = min(min_y, body.y)
        steps += 1

    assert landed, "跳跃后必须能正常落地"
    assert body.on_ground is True
    assert body.y == pytest.approx(1000.0)
    # 理论最高点：v² / 2g = 820² / 4800 ≈ 140 像素
    apex = 1000.0 - min_y
    assert 120.0 < apex < 160.0
    # 总滞空时间约 2v/g ≈ 0.68 秒
    assert 0.6 < steps / 60.0 < 0.8


def test_cannot_jump_in_air(body: PhysicsBody) -> None:
    body.jump()
    body.update(1 / 60)
    assert body.jump() is False


def test_no_tunneling_with_large_dt(body: PhysicsBody) -> None:
    """大步长（系统卡顿）也不能穿过地面。"""
    body.y = 500.0
    body.on_ground = False
    body.vy = 2000.0
    events = body.update(0.25)
    assert any(kind is PhysicsEvent.LANDED for kind, _ in events)
    assert body.y == 1000.0


def test_wall_collision_left(body: PhysicsBody) -> None:
    body.vx = -200.0
    hit = False
    for _ in range(600):
        for kind, _ in body.update(1 / 60):
            if kind is PhysicsEvent.HIT_LEFT:
                hit = True
        if hit:
            break
    assert hit, "向左走必须撞到左边界"
    assert body.x == pytest.approx(body.min_x)
    assert body.vx > 0, "撞墙后速度应反向"


def test_wall_collision_right(body: PhysicsBody) -> None:
    body.vx = 200.0
    hit = False
    for _ in range(600):
        for kind, _ in body.update(1 / 60):
            if kind is PhysicsEvent.HIT_RIGHT:
                hit = True
        if hit:
            break
    assert hit
    assert body.x == pytest.approx(body.max_x)
    assert body.vx < 0


def test_stays_inside_bounds(body: PhysicsBody) -> None:
    """任意速度下都不会跑出屏幕。"""
    body.vx = 5000.0
    for _ in range(120):
        body.update(1 / 60)
    assert body.min_x <= body.x <= body.max_x
    body.vx = -5000.0
    for _ in range(120):
        body.update(1 / 60)
    assert body.min_x <= body.x <= body.max_x


def test_narrow_screen_centers_body() -> None:
    """屏幕比身体还窄时居中，而不是算出 min_x > max_x。"""
    narrow = PhysicsBody(
        x=50.0, y=500.0, width=140.0, height=100.0,
        ground_y=500.0, left=0.0, right=100.0,
    )
    narrow.update(1 / 60)
    assert narrow.x == pytest.approx(50.0)


def test_squash_on_landing_then_recover(body: PhysicsBody) -> None:
    body.y = 700.0
    body.on_ground = False
    min_scale = 1.0
    # 从 300 像素高处落到地面约需 0.5 秒，之后再留出压扁的时间
    for _ in range(60):
        body.update(1 / 60)
        min_scale = min(min_scale, body.scale_y)
    assert min_scale < 0.9, "落地时应被压扁"
    # 面积守恒：横向变宽
    assert body.scale_x > 1.0

    for _ in range(90):
        body.update(1 / 60)
    assert body.scale_y == pytest.approx(1.0, abs=0.02)
    assert body.scale_x == pytest.approx(1.0, abs=0.02)
    assert body.is_at_rest is True


def test_stretch_while_rising(body: PhysicsBody) -> None:
    body.jump()
    max_scale = 1.0
    for _ in range(20):
        body.update(1 / 60)
        max_scale = max(max_scale, body.scale_y)
    assert max_scale > 1.05, "起跳上升时身体应被拉长"


def test_ground_friction(body: PhysicsBody) -> None:
    body.vx = 300.0
    for _ in range(120):
        body.apply_ground_friction(1 / 60)
    assert body.vx == 0.0


def test_set_bounds_ground_raised(body: PhysicsBody) -> None:
    """地面被抬高（比如换了屏幕）时贴到新地面。"""
    body.set_bounds(0.0, 1920.0, 900.0)
    assert body.y == 900.0
    assert body.on_ground is True


def test_set_bounds_ground_lowered(body: PhysicsBody) -> None:
    """地面降低时进入下落，最终落回地面。"""
    body.set_bounds(0.0, 1920.0, 1100.0)
    assert body.on_ground is False
    landed = False
    for _ in range(120):
        for kind, _ in body.update(1 / 60):
            if kind is PhysicsEvent.LANDED:
                landed = True
    assert landed
    assert body.y == 1100.0


def test_launch_and_place(body: PhysicsBody) -> None:
    body.place(300.0, 400.0)
    assert body.on_ground is False
    assert body.vx == 0.0 and body.vy == 0.0
    body.launch(100.0, -300.0)
    body.update(1 / 60)
    assert body.x > 300.0
    assert body.y < 400.0


def test_update_with_zero_dt_is_noop(body: PhysicsBody) -> None:
    body.vx = 100.0
    assert body.update(0.0) == []
    assert body.x == 960.0
