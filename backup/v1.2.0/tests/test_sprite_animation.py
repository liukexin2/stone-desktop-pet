"""V1.2 帧动画系统的测试。

重点验证三件事：
1. **物理同步**：跳跃帧索引必须由竖直速度决定，不能是定时器机械播放；
   落地帧必须等物理真正落地才开始。
2. **素材规范**：真透明、无裁切、锚点一致、纹理线存在、帧数与定义相符。
3. **播放控制**：循环 / 一次性 / 中断切换 / 速度倍率 / 走路跟随位移。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.sprite_animation import (
    CLIPS,
    AnimatorConfig,
    PlayMode,
    SpriteAnimator,
    clip_frame_count,
)
from core.state_machine import State

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ASSET_DIR = PROJECT_ROOT / "assets" / "characters" / "stone"


def make_animator(seed: int = 1) -> SpriteAnimator:
    return SpriteAnimator(rng=__import__("random").Random(seed))


# ---------------------------------------------------------------------------
# 一、帧序列定义
# ---------------------------------------------------------------------------
def test_eight_clips_defined() -> None:
    """需求要求八种动作都要有帧序列。"""
    required = {
        "Idle", "Walk", "Jump", "Land",
        "Happy", "Surprised", "Sleepy", "Sleep",
    }
    assert required <= set(CLIPS)


def test_frame_counts_within_suggested_range() -> None:
    """帧数应落在需求建议的区间内（允许蓄力帧超出）。"""
    # 需求建议：Idle 6~8, Walk 8~12, Jump 8~12, Land 5~8,
    #           Happy 6~8, Surprised 4~6, Sleepy 6~8, Sleep 6~8
    ranges = {
        "Idle": (6, 8), "Walk": (8, 12), "Jump": (8, 12), "Land": (5, 8),
        "Happy": (6, 8), "Surprised": (4, 6), "Sleepy": (6, 8), "Sleep": (6, 8),
    }
    for name, (low, high) in ranges.items():
        spec = CLIPS[name]
        assert low <= spec.frames <= high, f"{name} 帧数 {spec.frames} 超出建议区间"


def test_loop_and_once_modes() -> None:
    """循环 / 一次性动作的划分符合需求。"""
    assert CLIPS["Idle"].mode is PlayMode.LOOP
    assert CLIPS["Walk"].mode is PlayMode.LOOP
    assert CLIPS["Sleep"].mode is PlayMode.LOOP
    assert CLIPS["Sleepy"].mode is PlayMode.LOOP
    assert CLIPS["Jump"].mode is PlayMode.ONCE
    assert CLIPS["Land"].mode is PlayMode.ONCE
    assert CLIPS["Happy"].mode is PlayMode.ONCE
    assert CLIPS["Surprised"].mode is PlayMode.ONCE


def test_fps_in_suggested_range() -> None:
    """帧率建议：普通 10~15，跳跃等快速动作 15~20，待机可更低。"""
    assert 10.0 <= CLIPS["Walk"].fps <= 15.0
    assert 10.0 <= CLIPS["Happy"].fps <= 15.0
    assert 15.0 <= CLIPS["Jump"].fps <= 20.0
    assert 15.0 <= CLIPS["Land"].fps <= 20.0
    # 待机 / 睡觉允许更低
    assert CLIPS["Idle"].fps <= 15.0
    assert CLIPS["Sleep"].fps <= 15.0


def test_clip_frame_count_helper() -> None:
    assert clip_frame_count("Idle") == CLIPS["Idle"].total_frames
    assert clip_frame_count("Jump") == CLIPS["Jump"].total_frames
    # 未知动作退回 Idle
    assert clip_frame_count("不存在") == CLIPS["Idle"].total_frames


# ---------------------------------------------------------------------------
# 二、物理同步（最关键）
# ---------------------------------------------------------------------------
def test_jump_frame_follows_vertical_speed() -> None:
    """跳跃帧索引必须由竖直速度决定：向上最快 → 前段，顶点 → 中间，向下最快 → 末段。"""
    anim = make_animator()
    spec = CLIPS["Jump"]
    body = spec.frames

    # 模拟物理：起跳后 vy 从 -820 线性变到 +820
    def frame_for(vy: float) -> int:
        anim.play("Jump", restart=True)
        anim._time_in_clip = 1.0
        anim._anticipation_done = True
        return anim._physics_frame(State.JUMP, vy, on_ground=False)

    rising = frame_for(-800.0)
    apex = frame_for(0.0)
    falling = frame_for(800.0)

    # 主体帧必须落在蓄力帧之后
    assert spec.anticipation <= rising < apex < falling
    # 顶点帧应在主体帧的中点附近（允许取整误差 1 帧）
    middle = spec.anticipation + (body - 1) / 2.0
    assert abs(apex - middle) <= 1.0, f"顶点帧 {apex} 应在中点 {middle} 附近"
    # 向下最快时落在最后一帧
    assert falling == spec.anticipation + body - 1


def test_jump_never_exceeds_bounds() -> None:
    """任何速度下帧索引都不能越界。"""
    anim = make_animator()
    spec = CLIPS["Jump"]
    for vy in (-3000.0, -820.0, -100.0, 0.0, 100.0, 820.0, 3000.0):
        anim.play("Jump", restart=True)
        anim._anticipation_done = True
        index = anim._physics_frame(State.JUMP, vy, on_ground=False)
        assert 0 <= index < spec.total_frames, f"vy={vy} 时帧索引 {index} 越界"


def test_jump_anticipation_plays_on_ground() -> None:
    """蓄力帧只在物理仍在地面时播放。"""
    anim = make_animator()
    spec = CLIPS["Jump"]
    anim.play("Jump", restart=True)
    index = anim._physics_frame(State.JUMP, 0.0, on_ground=True)
    assert index < spec.anticipation, "离地前必须停在蓄力帧"


def test_land_frame_waits_for_landing() -> None:
    """落地帧必须等物理真正落地才开始——空中不能播。"""
    anim = make_animator()
    # 空中时不应该进入 Land 动作
    anim.update(1 / 60, State.FALL, vy=500.0, on_ground=False)
    assert anim.clip != "Land"

    # 落地后才进入
    anim.update(1 / 60, State.LAND, on_ground=True, land_impact=900.0)
    assert anim.clip == "Land"


def test_land_squash_depth_scales_with_impact() -> None:
    """落地越重，压缩帧走得越深（帧 0 最深）。"""
    def first_frame(impact: float) -> int:
        anim = make_animator()
        anim.play("Land", restart=True)
        anim.update(1 / 60, State.LAND, on_ground=True, land_impact=impact)
        return anim.frame

    light = first_frame(300.0)
    heavy = first_frame(1800.0)
    assert heavy < light, f"重落地帧 {heavy} 应比轻落地帧 {light} 更靠前（更深）"
    assert heavy == 0, "最重的落地应压到最深帧"


def test_land_recovers_over_time() -> None:
    """落地压缩后会回弹到稳定帧。"""
    anim = make_animator()
    anim.play("Land", restart=True)
    anim.update(1 / 60, State.LAND, on_ground=True, land_impact=1500.0)
    start = anim.frame
    for _ in range(60):
        anim.update(1 / 60, State.LAND, on_ground=True)
    assert anim.frame > start, "落地后应回弹到更靠后的帧"


# ---------------------------------------------------------------------------
# 三、播放控制
# ---------------------------------------------------------------------------
def test_idle_loops_without_jump() -> None:
    """循环动作首尾相接，不能出现跳帧。"""
    anim = make_animator()
    anim.play("Idle", restart=True)
    spec = CLIPS["Idle"]
    seen = []
    for _ in range(int(spec.frames * 3)):
        anim.update(1 / spec.fps, State.IDLE, on_ground=True)
        seen.append(anim.frame)
    # 帧索引必须都在合法范围内，且循环连续（相邻帧差 1 或回到 0）
    for index in seen:
        assert 0 <= index < spec.frames
    for a, b in zip(seen, seen[1:]):
        assert b == (a + 1) % spec.frames, f"帧序列不连续：{a} → {b}"


def test_walk_speed_follows_displacement() -> None:
    """走路动画速度跟随实际位移：走得快播得快，停下就停。"""
    anim = make_animator()
    anim.play("Walk", restart=True)

    # 停着不动：帧不变
    for _ in range(30):
        anim.update(1 / 60, State.WALK, vx=0.0, on_ground=True)
    assert anim.frame == 0, "停下时走路动画不应推进"

    # 慢慢走
    anim.play("Walk", restart=True)
    for _ in range(60):
        anim.update(1 / 60, State.WALK, vx=30.0, on_ground=True)
    slow = anim.frame

    # 快速走
    anim.play("Walk", restart=True)
    for _ in range(60):
        anim.update(1 / 60, State.WALK, vx=300.0, on_ground=True)
    fast = anim.frame

    assert fast > slow, f"快速走的帧进度 {fast} 应超过慢速 {slow}"


def test_once_clip_stops_at_last_frame() -> None:
    """一次性动作播完停在最后一帧，不越界。"""
    anim = make_animator()
    spec = CLIPS["Happy"]
    anim.play("Happy", restart=True)
    for _ in range(200):
        anim.update(1 / 60, State.INTERACT, on_ground=True)
    assert anim.frame == spec.frames - 1
    assert anim.finished is True


def test_interrupt_switch() -> None:
    """动作可以被随时打断切换，不会卡住。"""
    anim = make_animator()
    anim.play("Idle", restart=True)
    for _ in range(10):
        anim.update(1 / 60, State.IDLE, on_ground=True)
    anim.update(1 / 60, State.WALK, vx=90.0, on_ground=True)
    assert anim.clip == "Walk"
    anim.update(1 / 60, State.SLEEP, on_ground=True)
    assert anim.clip == "Sleep"


def test_speed_multiplier() -> None:
    """全局速度倍率生效。"""
    def frames_after(speed: float) -> int:
        anim = SpriteAnimator(
            rng=__import__("random").Random(1),
            config=AnimatorConfig(speed=speed),
        )
        anim.play("Happy", restart=True)
        for _ in range(30):
            anim.update(1 / 60, State.INTERACT, on_ground=True)
        return anim.frame

    slow = frames_after(0.5)
    fast = frames_after(2.0)
    assert fast > slow


def test_switch_does_not_reset_position() -> None:
    """切换动作不影响锚点——位置由物理决定，帧只管姿态。"""
    anim = make_animator()
    # 帧动画模块不持有任何位置状态，所以切换动作不可能造成位置跳动
    anim.play("Idle", restart=True)
    anim.play("Walk", restart=True)
    anim.play("Jump", restart=True)
    assert not hasattr(anim, "x")
    assert not hasattr(anim, "y")


def test_overlay_expression() -> None:
    """空中被点击时用一次性表情覆盖。"""
    anim = make_animator()
    anim.update(1 / 60, State.FALL, vy=200.0, on_ground=False, overlay="Happy")
    assert anim.clip == "Happy"


def test_sleepy_when_drowsy() -> None:
    """困倦时待机动作换成 Sleepy。"""
    anim = make_animator()
    anim.update(1 / 60, State.IDLE, on_ground=True, drowsy=0.0)
    assert anim.clip == "Idle"
    anim.update(1 / 60, State.IDLE, on_ground=True, drowsy=0.8)
    assert anim.clip == "Sleepy"


def test_idle_variants_appear() -> None:
    """待机时偶尔会眨眼 / 换嘴型，避免循环太机械。"""
    anim = make_animator(seed=7)
    variants = set()
    for _ in range(3000):
        anim.update(1 / 60, State.IDLE, on_ground=True)
        if anim.variant:
            variants.add(anim.variant)
    assert variants, "长时间待机应至少出现一次小动作"
    assert variants <= {"blink", "smile", "tilt", "look"}


# ---------------------------------------------------------------------------
# 四、素材规范
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def manifest() -> dict:
    path = ASSET_DIR / "manifest.json"
    assert path.exists(), "缺少 manifest.json，请先运行 python tools/build_frames.py"
    return json.loads(path.read_text(encoding="utf-8"))


def test_manifest_has_all_clips(manifest: dict) -> None:
    """八种动作在 manifest 里都有帧文件。"""
    for name in CLIPS:
        assert name in manifest["clips"], f"{name} 不在 manifest 里"
        files = manifest["clips"][name]["files"]
        assert len(files) == CLIPS[name].total_frames, (
            f"{name}: manifest 有 {len(files)} 帧，定义要求 {CLIPS[name].total_frames} 帧"
        )


def test_manifest_frame_files_exist(manifest: dict) -> None:
    """manifest 里列出的每个文件都真实存在。"""
    for name, info in manifest["clips"].items():
        for rel in info["files"]:
            assert (ASSET_DIR / rel).exists(), f"{name} 的帧文件缺失：{rel}"
    for name, info in manifest.get("variants", {}).items():
        for rel in info["files"]:
            assert (ASSET_DIR / rel).exists(), f"变体 {name} 的帧文件缺失：{rel}"


def test_manifest_matches_clip_specs(manifest: dict) -> None:
    """manifest 里的帧数 / 帧率与代码定义一致（避免选帧越界）。"""
    for name, spec in CLIPS.items():
        info = manifest["clips"][name]
        assert info["frames"] == spec.frames
        assert info["anticipation"] == spec.anticipation
        assert info["total"] == spec.total_frames
        assert info["fps"] == pytest.approx(spec.fps)
        assert info["physics_driven"] == spec.physics_driven


def test_canvas_and_anchor_unified(manifest: dict) -> None:
    """所有帧画布尺寸统一、锚点统一（切换动作时角色不跳动）。"""
    assert manifest["canvas"] > 0
    assert len(manifest["anchor"]) == 2
    # 锚点必须在画布内
    assert 0 < manifest["anchor"][0] < manifest["canvas"]
    assert 0 < manifest["anchor"][1] < manifest["canvas"]


def test_sprite_sheets_exist() -> None:
    """Sprite Sheet 已生成。"""
    sheets = ASSET_DIR / "sheets"
    assert (sheets / "stone_all.png").exists()
    for name in CLIPS:
        assert (sheets / f"{name.lower()}.png").exists(), f"缺少 {name} 的条带图"


def test_frames_are_real_transparent_png() -> None:
    """每一帧都是真透明 PNG：四角透明、无白底。"""
    from PySide6.QtGui import QImage

    canvas = None
    checked = 0
    for name, spec in CLIPS.items():
        for index in range(1, spec.total_frames + 1):
            path = ASSET_DIR / name.lower() / f"frame_{index:03d}.png"
            assert path.exists(), f"缺少 {path}"
            image = QImage(str(path))
            assert not image.isNull(), f"{path} 读不出来"
            assert image.hasAlphaChannel(), f"{path} 没有 alpha 通道"

            if canvas is None:
                canvas = (image.width(), image.height())
            assert (image.width(), image.height()) == canvas, (
                f"{path} 画布 {image.width()}x{image.height()} 与其它帧不一致"
            )

            # 四角必须完全透明
            for x, y in ((0, 0), (image.width() - 1, 0),
                         (0, image.height() - 1),
                         (image.width() - 1, image.height() - 1)):
                assert image.pixelColor(x, y).alpha() == 0, (
                    f"{path} 角落 ({x},{y}) 不透明，背景没清干净"
                )
            checked += 1
    assert checked == sum(s.total_frames for s in CLIPS.values())


def test_no_frame_is_clipped() -> None:
    """角色不能被画布边缘裁切：四周必须留白。"""
    from PySide6.QtGui import QImage

    for name, spec in CLIPS.items():
        for index in range(1, spec.total_frames + 1):
            path = ASSET_DIR / name.lower() / f"frame_{index:03d}.png"
            image = QImage(str(path))
            left, top = image.width(), image.height()
            right = bottom = -1
            for y in range(image.height()):
                for x in range(image.width()):
                    if image.pixelColor(x, y).alpha() > 8:
                        left = min(left, x)
                        right = max(right, x)
                        top = min(top, y)
                        bottom = max(bottom, y)
            assert right > 0, f"{path} 整帧全透明"
            assert left >= 2 and top >= 2, f"{path} 左边/上边贴边：{left},{top}"
            assert right <= image.width() - 3, f"{path} 右边贴边：{right}"
            assert bottom <= image.height() - 3, f"{path} 下边贴边：{bottom}"


def test_texture_lines_preserved() -> None:
    """身体内部的三条纹理线必须保留（Stone 的辨识特征）。"""
    from PySide6.QtGui import QImage

    manifest = json.loads((ASSET_DIR / "manifest.json").read_text(encoding="utf-8"))
    canvas = manifest["canvas"]
    ax, ay = manifest["anchor"]
    body_w = manifest["body"]["width"]
    body_h = manifest["body"]["height"]

    for name, spec in CLIPS.items():
        for index in range(1, spec.total_frames + 1):
            path = ASSET_DIR / name.lower() / f"frame_{index:03d}.png"
            image = QImage(str(path))
            # 在身体内部（避开五官和描边）统计深色像素
            cx, cy = ax, ay - body_h * 0.5
            hw, hh = body_w * 0.42, body_h * 0.42
            dark = 0
            for y in range(int(cy - hh), int(cy + hh)):
                for x in range(int(cx - hw), int(cx + hw)):
                    c = image.pixelColor(x, y)
                    if (c.alpha() > 200 and c.red() < 140
                            and c.green() < 140 and c.blue() < 140):
                        dark += 1
            assert dark >= 30, (
                f"{path.name} 身体内部找不到纹理线（深色像素仅 {dark} 个）"
            )


def test_body_proportion_consistent() -> None:
    """所有动作的身体比例一致。

    只量「身体」本身：特效（星星 / zzz / 汗滴）会伸出身体之外，
    如果把整个不透明包围盒当身体，Sleep 的 zzz 会让高度虚高。
    这里用「白色填充区域」来量身体——特效都是彩色的或细线条，
    只有身体是大片纯白。
    """
    from PySide6.QtGui import QImage

    def body_box(path: Path):
        image = QImage(str(path))
        left, top = image.width(), image.height()
        right = bottom = -1
        for y in range(image.height()):
            for x in range(image.width()):
                c = image.pixelColor(x, y)
                # 身体是白色填充（描边和纹理线是深色，特效是彩色）
                if (c.alpha() > 240 and c.red() > 235
                        and c.green() > 235 and c.blue() > 235):
                    left = min(left, x)
                    right = max(right, x)
                    top = min(top, y)
                    bottom = max(bottom, y)
        assert right > 0, f"{path} 找不到白色身体"
        return right - left + 1, bottom - top + 1

    # 用「待机」第 1 帧作为基准
    base_w, base_h = body_box(ASSET_DIR / "idle" / "frame_001.png")
    for name, spec in CLIPS.items():
        if name in ("Jump", "Land"):
            continue  # 这两个动作有大幅形变，单独测
        for index in range(1, spec.total_frames + 1):
            w, h = body_box(ASSET_DIR / name.lower() / f"frame_{index:03d}.png")
            # 允许呼吸 / 走路带来的小幅形变，但比例不能差太多
            assert abs(w - base_w) <= base_w * 0.12, (
                f"{name} 第 {index} 帧身体宽度 {w} 与基准 {base_w} 相差过大"
            )
            assert abs(h - base_h) <= base_h * 0.15, (
                f"{name} 第 {index} 帧身体高度 {h} 与基准 {base_h} 相差过大"
            )


def test_jump_and_land_deformation_is_reasonable() -> None:
    """Jump / Land 有大幅形变，但不能夸张到像果冻。"""
    from PySide6.QtGui import QImage

    def body_box(path: Path):
        image = QImage(str(path))
        left, top = image.width(), image.height()
        right = bottom = -1
        for y in range(image.height()):
            for x in range(image.width()):
                c = image.pixelColor(x, y)
                if (c.alpha() > 240 and c.red() > 235
                        and c.green() > 235 and c.blue() > 235):
                    left = min(left, x)
                    right = max(right, x)
                    top = min(top, y)
                    bottom = max(bottom, y)
        return right - left + 1, bottom - top + 1

    base_w, base_h = body_box(ASSET_DIR / "idle" / "frame_001.png")
    for name in ("Jump", "Land"):
        spec = CLIPS[name]
        for index in range(1, spec.total_frames + 1):
            w, h = body_box(ASSET_DIR / name.lower() / f"frame_{index:03d}.png")
            # 形变上限：宽度 ±30%，高度 ±35%（需求要求"不要像果冻一样过度抖动"）
            assert abs(w - base_w) <= base_w * 0.30, (
                f"{name} 第 {index} 帧宽度形变过大：{w} vs {base_w}"
            )
            assert abs(h - base_h) <= base_h * 0.35, (
                f"{name} 第 {index} 帧高度形变过大：{h} vs {base_h}"
            )


def test_no_text_or_watermark() -> None:
    """帧里不能有多余文字、标题或水印。

    做法：帧里除了身体、阴影、特效，不应出现大块与身体无关的深色区域。
    这里检查画布四个象限的边缘区域（身体不会出现在这里）是否干净。
    """
    from PySide6.QtGui import QImage

    manifest = json.loads((ASSET_DIR / "manifest.json").read_text(encoding="utf-8"))
    canvas = manifest["canvas"]
    for name, spec in CLIPS.items():
        for index in range(1, spec.total_frames + 1):
            path = ASSET_DIR / name.lower() / f"frame_{index:03d}.png"
            image = QImage(str(path))
            # 左下角、右下角各取一块：只有阴影可能出现在这里，
            # 而阴影是半透明的，不应出现纯黑不透明像素（那是文字/水印）
            for x0, y0 in ((0, canvas - 40), (canvas - 40, canvas - 40)):
                for y in range(y0, y0 + 30):
                    for x in range(x0, x0 + 30):
                        c = image.pixelColor(x, y)
                        if c.alpha() > 200 and c.red() < 60 and c.green() < 60 and c.blue() < 60:
                            pytest.fail(
                                f"{path.name} 角落出现不透明深色像素，可能是文字或水印"
                            )
