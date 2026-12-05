"""轻量二维物理模块。

约定：
- 坐标系与屏幕一致：x 向右为正，y 向下为正；
- 物体位置用「脚底中心点」表示，这样落地、压扁都以地面为基准；
- 重力、地面碰撞、左右边界碰撞、落地压扁 / 空中拉伸都在这里完成；
- 不依赖 Qt，也不依赖任何游戏引擎，纯数值逻辑，方便单元测试。

物理更新返回事件列表，由上层状态机决定如何响应（落地 → LAND、撞墙 → 转向）。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import List, Tuple


class PhysicsEvent(str, Enum):
    """物理更新过程中产生的事件。"""

    LANDED = "landed"        # 落地，附带落地瞬间的竖直速度
    HIT_LEFT = "hit_left"    # 撞到左边界
    HIT_RIGHT = "hit_right"  # 撞到右边界


@dataclass
class PhysicsConfig:
    """物理参数。数值单位：像素、秒。"""

    gravity: float = 2400.0         # 重力加速度
    jump_speed: float = 820.0       # 起跳初速度（向上为正）
    walk_speed: float = 90.0        # 行走速度（供上层参考）
    max_fall_speed: float = 2200.0  # 下落速度上限，防止穿地
    wall_bounce: float = 0.35       # 撞墙后的速度保留比例
    max_step: float = 1.0 / 60.0    # 单个子步的最大时间步长，防止大步长穿模

    # 形变弹簧（落地压扁 / 空中拉伸）
    spring_k: float = 260.0
    spring_c: float = 18.0
    land_squash_per_speed: float = 0.00018   # 落地速度 → 压扁幅度
    min_land_squash: float = 0.05            # 再轻的落地也至少压扁这么多
    max_land_squash: float = 0.25            # 压扁上限
    jump_stretch_impulse: float = 2.0


def _clamp(value: float, low: float, high: float) -> float:
    return low if value < low else (high if value > high else value)


class PhysicsBody:
    """一块会走会跳的小石头的物理躯干。"""

    def __init__(
        self,
        x: float,
        y: float,
        width: float,
        height: float,
        ground_y: float,
        left: float,
        right: float,
        config: PhysicsConfig | None = None,
        edge_padding: float = 6.0,
    ) -> None:
        self.config = config or PhysicsConfig()
        self.x = float(x)                 # 脚底中心 x
        self.y = float(y)                 # 脚底中心 y
        self.vx = 0.0
        self.vy = 0.0
        self.width = float(width)
        self.height = float(height)
        self.ground_y = float(ground_y)
        self.left = float(left)           # 屏幕左边界
        self.right = float(right)         # 屏幕右边界
        self.edge_padding = float(edge_padding)
        self.on_ground = True
        self.last_impact = 0.0            # 最近一次落地速度

        # 形变：scale_y > 1 表示拉长，< 1 表示压扁；scale_x 由面积守恒推出
        self.scale_x = 1.0
        self.scale_y = 1.0
        self._scale_vel = 0.0

    # ------------------------------ 几何 ------------------------------
    @property
    def half_width(self) -> float:
        return self.width / 2.0

    @property
    def min_x(self) -> float:
        """脚底中心允许的最小 x。"""
        return self.left + self.half_width + self.edge_padding

    @property
    def max_x(self) -> float:
        """脚底中心允许的最大 x。"""
        return self.right - self.half_width - self.edge_padding

    @property
    def air_height(self) -> float:
        """离地高度（>=0）。"""
        return max(0.0, self.ground_y - self.y)

    # ------------------------------ 边界 ------------------------------
    def set_bounds(self, left: float, right: float, ground_y: float) -> None:
        """更新屏幕边界与地面高度，并处理由此产生的高度差。"""
        self.left = float(left)
        self.right = float(right)
        self.ground_y = float(ground_y)

        # 屏幕太窄时居中，避免 min_x > max_x
        if self.min_x > self.max_x:
            center = (self.left + self.right) / 2.0
            self.x = center
        else:
            self.x = _clamp(self.x, self.min_x, self.max_x)

        # 地面被抬高：直接贴上去；地面降低：进入下落
        if self.on_ground:
            if self.y > self.ground_y:
                self.y = self.ground_y
            elif self.ground_y - self.y > 1.0:
                self.on_ground = False
        elif self.y > self.ground_y:
            self.y = self.ground_y

    def set_size(self, width: float, height: float) -> None:
        """更新身体尺寸（设置里改大小时调用），并保证不出界。"""
        self.width = float(width)
        self.height = float(height)
        if self.min_x <= self.max_x:
            self.x = _clamp(self.x, self.min_x, self.max_x)

    # ------------------------------ 动作 ------------------------------
    def jump(self, speed: float | None = None) -> bool:
        """起跳。只有站在地面时才能起跳，返回是否成功。"""
        if not self.on_ground:
            return False
        self.vy = -abs(speed if speed is not None else self.config.jump_speed)
        self.on_ground = False
        # 起跳瞬间给一点拉伸冲量，让身体"窜"起来
        self._scale_vel += self.config.jump_stretch_impulse
        return True

    def launch(self, vx: float, vy: float) -> None:
        """直接赋予速度（拖动松手后的抛掷）。"""
        self.vx = float(vx)
        self.vy = float(vy)
        if self.vy < 0 or self.y < self.ground_y - 0.5:
            self.on_ground = False

    def place(self, x: float, y: float) -> None:
        """直接摆放位置（拖动过程中调用）。"""
        self.x = float(x)
        self.y = float(y)
        self.vx = 0.0
        self.vy = 0.0
        self.on_ground = False

    def apply_ground_friction(self, dt: float, rate: float = 8.0) -> None:
        """落地后衰减水平速度（仅在非行走状态下由上层调用）。"""
        if self.on_ground and self.vx != 0.0:
            self.vx *= math.exp(-rate * dt)
            if abs(self.vx) < 2.0:
                self.vx = 0.0

    def stop(self) -> None:
        """水平速度清零。"""
        self.vx = 0.0

    def settle(self) -> None:
        """把形变立即复位（切换显示器等场景使用）。"""
        self.scale_x = 1.0
        self.scale_y = 1.0
        self._scale_vel = 0.0

    # ------------------------------ 更新 ------------------------------
    def update(self, dt: float) -> List[Tuple[PhysicsEvent, float]]:
        """推进物理状态，返回本次产生的事件列表。"""
        events: List[Tuple[PhysicsEvent, float]] = []
        if dt <= 0:
            return events
        dt = min(dt, 0.25)  # 防止系统卡顿后一次跳过太多
        steps = max(1, int(math.ceil(dt / self.config.max_step)))
        step = dt / steps
        for _ in range(steps):
            self._step(step, events)
        return events

    def _step(self, h: float, events: List[Tuple[PhysicsEvent, float]]) -> None:
        cfg = self.config

        # ---- 竖直方向：重力 + 地面碰撞 ----
        if not self.on_ground:
            self.vy = min(self.vy + cfg.gravity * h, cfg.max_fall_speed)
            self.y += self.vy * h
            if self.y >= self.ground_y:
                impact = self.vy
                self.y = self.ground_y
                self.vy = 0.0
                self.on_ground = True
                self.last_impact = impact
                # 落地越重压得越扁：直接把身体压下去，再交给弹簧回弹
                squash = _clamp(
                    impact * cfg.land_squash_per_speed,
                    cfg.min_land_squash,
                    cfg.max_land_squash,
                )
                self.scale_y = 1.0 - squash
                self._scale_vel = -squash * 4.0
                events.append((PhysicsEvent.LANDED, impact))

        # ---- 水平方向：移动 + 屏幕边界碰撞 ----
        if self.vx != 0.0:
            self.x += self.vx * h
            if self.min_x <= self.max_x:
                if self.x <= self.min_x:
                    self.x = self.min_x
                    if self.vx < 0:
                        self.vx = -self.vx * cfg.wall_bounce
                        events.append((PhysicsEvent.HIT_LEFT, self.vx))
                elif self.x >= self.max_x:
                    self.x = self.max_x
                    if self.vx > 0:
                        self.vx = -self.vx * cfg.wall_bounce
                        events.append((PhysicsEvent.HIT_RIGHT, self.vx))

        # ---- 形变弹簧：空中按竖直速度拉伸，落地后回弹到 1 ----
        stretch = 0.0
        if not self.on_ground:
            stretch = min(abs(self.vy) / 2000.0, 0.2)
        target = 1.0 + stretch
        acc = -cfg.spring_k * (self.scale_y - target) - cfg.spring_c * self._scale_vel
        self._scale_vel += acc * h
        self.scale_y = _clamp(self.scale_y + self._scale_vel * h, 0.55, 1.45)
        self.scale_x = _clamp(1.0 / self.scale_y, 0.7, 1.6)

    # ------------------------------ 查询 ------------------------------
    @property
    def is_at_rest(self) -> bool:
        """完全静止（用于判断是否可以降低刷新频率）。"""
        return (
            self.on_ground
            and abs(self.vx) < 1.0
            and abs(self.scale_y - 1.0) < 0.004
            and abs(self._scale_vel) < 0.02
        )

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return (
            f"<PhysicsBody x={self.x:.1f} y={self.y:.1f} vx={self.vx:.1f} "
            f"vy={self.vy:.1f} ground={self.on_ground}>"
        )
