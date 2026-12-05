"""配置管理模块。

职责：
- 读取 / 保存 JSON 配置文件；
- 配置文件不存在、损坏、字段缺失时自动回退到默认值；
- 对数值做范围校验，避免异常值导致程序崩溃或物理失控。

不依赖 Qt，可在无界面环境下测试。
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, Optional

# ---------------------------------------------------------------------------
# 默认配置：所有字段的唯一真源，缺字段时用它补齐
# ---------------------------------------------------------------------------
DEFAULT_CONFIG: Dict[str, Any] = {
    "version": 2,   # V1.3：新增名称 / 行为开关 / 动画设置 / 功能开关
    "pet": {
        # 名称会出现在气泡、关于窗口和设置里
        "name": "Stone",
        # 身体绘制尺寸（像素，不含窗口边距）
        "width": 140,
        "height": 100,
        # 物理参数
        "walk_speed": 90.0,     # 行走速度 px/s
        "jump_speed": 820.0,    # 起跳初速度 px/s
        "gravity": 2400.0,      # 重力加速度 px/s^2
        "max_fall_speed": 2200.0,
    },
    "behavior": {
        "idle_min": 2.0,            # 待机时长下限（秒）
        "idle_max": 6.0,            # 待机时长上限
        "walk_min": 1.5,            # 单次行走时长下限
        "walk_max": 4.5,            # 单次行走时长上限
        "jump_probability": 0.2,    # 每次决策时原地起跳的概率
        "walk_probability": 0.65,   # 每次决策时开始行走的概率
        "auto_sleep": True,         # 长时间不动是否自动入睡
        "sleep_after": 45.0,        # 连续闲置多久后入睡（秒）
        # V1.3 行为总开关（概率仍保留，供想要更细控制的用户使用）
        "auto_move": True,
        "auto_jump": True,
        "random_actions": True,
    },
    "display": {
        "fps": 30,                  # 运动时的动画帧率上限
        "show_shadow": True,        # 是否绘制脚下阴影
        "click_through": True,      # 身体以外的区域是否让鼠标穿透
        "screen": -1,               # 所在显示器：-1 自动，0+ 指定序号
        "show_name": False,         # 是否在桌宠上方显示名字
        "show_bubble": True,        # 是否显示提醒 / 计时气泡
        "always_on_top": True,      # 是否始终置顶
        "mouse_interaction": True,  # 是否响应点击 / 拖动
    },
    "animation": {
        "speed": 1.0,               # 帧动画播放倍速
        "effects": True,            # 是否显示星星 / 汗滴 / zzz 等特效
    },
    "features": {
        "timer": True,
        "reminder": True,
        "memo": True,
        "todo": True,
        "pomodoro": False,          # 番茄钟：默认关闭，避免多一个定时器空转
    },
    "window": {
        "x": None,                  # 上次退出时的窗口位置，None 表示自动摆放
        "y": None,
    },
}

# 数值范围校验表：键为 "a.b" 形式的路径
_LIMITS: Dict[str, tuple] = {
    "pet.width": (60, 320),
    "pet.height": (45, 240),
    "pet.walk_speed": (20.0, 400.0),
    "pet.jump_speed": (300.0, 1600.0),
    "pet.gravity": (500.0, 5000.0),
    "pet.max_fall_speed": (600.0, 4000.0),
    "behavior.idle_min": (0.5, 60.0),
    "behavior.idle_max": (1.0, 120.0),
    "behavior.walk_min": (0.5, 60.0),
    "behavior.walk_max": (1.0, 120.0),
    "behavior.jump_probability": (0.0, 1.0),
    "behavior.walk_probability": (0.0, 1.0),
    "behavior.sleep_after": (5.0, 3600.0),
    "display.fps": (10, 60),
    "display.screen": (-1, 15),
    "animation.speed": (0.25, 3.0),
}


def default_config_path() -> Path:
    """返回配置文件路径。

    - 开发运行时：<项目根>/config/settings.json
    - PyInstaller 打包后：<exe 所在目录>/config/settings.json
    - 环境变量 STONE_CONFIG_DIR 可覆盖配置目录
    """
    env_dir = os.environ.get("STONE_CONFIG_DIR")
    if env_dir:
        return Path(env_dir) / "settings.json"
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
    else:
        base = Path(__file__).resolve().parents[1]
    return base / "config" / "settings.json"


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """把 override 合并进 base 的深拷贝，缺失字段保留 base 的默认值。"""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


class ConfigManager:
    """JSON 配置的加载、保存与校验。"""

    def __init__(self, path: Optional[Path | str] = None) -> None:
        self.path = Path(path) if path else default_config_path()
        self.data: Dict[str, Any] = copy.deepcopy(DEFAULT_CONFIG)
        # 记录最近一次加载是否触发了"损坏恢复"，供界面提示与测试断言
        self.recovered: bool = False
        self.last_error: str = ""

    # ------------------------------ 读取 ------------------------------
    def load(self) -> Dict[str, Any]:
        """加载配置。任何异常都回退到默认值，保证程序一定能启动。"""
        self.recovered = False
        self.last_error = ""
        if not self.path.exists():
            # 首次运行：写入一份默认配置
            self.data = copy.deepcopy(DEFAULT_CONFIG)
            self.save()
            return self.data

        try:
            raw = self.path.read_text(encoding="utf-8")
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                raise ValueError("配置文件根节点不是对象")
            self.data = _deep_merge(DEFAULT_CONFIG, parsed)
            self.validate()
        except Exception as exc:  # noqa: BLE001 - 配置损坏必须兜底
            self.last_error = f"{type(exc).__name__}: {exc}"
            self.recovered = True
            self._backup_broken_file()
            self.data = copy.deepcopy(DEFAULT_CONFIG)
            self.save()
        return self.data

    def _backup_broken_file(self) -> None:
        """把损坏的配置文件改名备份，便于事后排查。"""
        try:
            backup = self.path.with_suffix(self.path.suffix + ".broken")
            shutil.copy2(self.path, backup)
        except Exception:  # noqa: BLE001 - 备份失败不影响主流程
            pass

    # ------------------------------ 保存 ------------------------------
    def save(self) -> bool:
        """把当前配置写盘。失败返回 False（不抛异常，避免拖垮主流程）。"""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tmp.replace(self.path)
            return True
        except Exception as exc:  # noqa: BLE001
            self.last_error = f"{type(exc).__name__}: {exc}"
            return False

    # ------------------------------ 访问 ------------------------------
    def get(self, dotted: str, default: Any = None) -> Any:
        """按 "pet.width" 形式读取配置。"""
        node: Any = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted: str, value: Any) -> None:
        """按 "pet.width" 形式写入配置（不立即落盘）。"""
        parts = dotted.split(".")
        node = self.data
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value

    # ------------------------------ 校验 ------------------------------
    def validate(self) -> None:
        """把数值夹到合法区间，并修正明显不合理的组合。"""
        for dotted, (low, high) in _LIMITS.items():
            value = self.get(dotted)
            if value is None or isinstance(value, bool):
                continue
            try:
                number = float(value)
            except (TypeError, ValueError):
                self.set(dotted, DEFAULT_CONFIG[dotted.split(".")[0]][dotted.split(".")[1]])
                continue
            if number < low:
                number = low
            elif number > high:
                number = high
            # 保持整数类型字段为 int
            if isinstance(DEFAULT_CONFIG[dotted.split(".")[0]][dotted.split(".")[1]], int):
                self.set(dotted, int(number))
            else:
                self.set(dotted, float(number))

        # 时长下限不能大于上限
        if self.get("behavior.idle_min") > self.get("behavior.idle_max"):
            self.set("behavior.idle_max", self.get("behavior.idle_min"))
        if self.get("behavior.walk_min") > self.get("behavior.walk_max"):
            self.set("behavior.walk_max", self.get("behavior.walk_min"))
        # 跳跃 + 行走概率之和不超过 1
        total = self.get("behavior.jump_probability") + self.get("behavior.walk_probability")
        if total > 1.0:
            self.set("behavior.walk_probability", max(0.0, 1.0 - self.get("behavior.jump_probability")))

        # 窗口坐标必须是数字或 None
        for key in ("window.x", "window.y"):
            value = self.get(key)
            if value is not None and not isinstance(value, (int, float)):
                self.set(key, None)

    def reset(self) -> Dict[str, Any]:
        """恢复默认配置并写盘。"""
        self.data = copy.deepcopy(DEFAULT_CONFIG)
        self.save()
        return self.data
