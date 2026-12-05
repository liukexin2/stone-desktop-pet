"""验证「动画帧与物理位置同步」——V1.2 最关键的验收项。

需求原文：「Stone 跳多高，图片就应该显示在对应的位置；落地时身体才开始压缩。」

做法：在真实窗口里驱动一次完整跳跃，逐帧记录
- 物理状态（离地高度、竖直速度、状态）
- 帧动画状态（动作名、帧索引）
然后检查三件事：

1. **空中帧索引随竖直速度单调变化**：上升 → 顶点 → 下落，
   帧索引由速度决定，不是定时器。
2. **落地帧只在物理真正落地后出现**：落地之前一帧都不能播 Land。
3. **画面位置与物理位置一致**：窗口位置始终等于物理脚底坐标换算值。

运行：python tools/verify_sync.py
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core.state_machine import State  # noqa: E402
from ui.pet_window import PetWindow  # noqa: E402
from utils.config_manager import ConfigManager  # noqa: E402


def main() -> int:
    app = QApplication(sys.argv)
    config = ConfigManager()
    config.load()
    window = PetWindow(config)
    window.show()
    app.processEvents()
    window._timer.stop()          # 手动驱动，结果才稳定
    window.pet.toggle_pause()     # 排除自主行为干扰

    print("=== 动画与物理同步验证 ===")
    print(f"帧资源：{'已加载' if window.renderer.using_sprites else '未加载（退回矢量）'}")
    print(f"窗口：{window.width()}x{window.height()}")
    print()

    # ---- 1. 起跳前：应在地面，播蓄力帧 ----
    window.pet.jump()
    rows = []
    step = 1 / 60.0
    for i in range(140):
        window.advance(step)
        sprite = window.pet.sprite
        phys = window.pet.physics
        rows.append({
            "i": i,
            "state": window.pet.state,
            "clip": sprite.clip,
            "frame": sprite.frame,
            "air": phys.air_height,
            "vy": phys.vy,
            "on_ground": phys.on_ground,
            "win_y": window.y(),
            "expect_y": window._top_left_for(window.pet.x, window.pet.y).y(),
        })

    # ---- 检查 1：空中帧索引随速度变化 ----
    air_rows = [r for r in rows if not r["on_ground"] and r["clip"] == "Jump"]
    print(f"空中帧数：{len(air_rows)}")
    if air_rows:
        rising = [r for r in air_rows if r["vy"] < -50]
        apex = [r for r in air_rows if abs(r["vy"]) <= 50]
        falling = [r for r in air_rows if r["vy"] > 50]
        if rising:
            print(f"  上升段：帧 {rising[0]['frame']} → {rising[-1]['frame']}"
                  f"（vy {rising[0]['vy']:.0f} → {rising[-1]['vy']:.0f}）")
        if apex:
            print(f"  顶点段：帧 {apex[0]['frame']}（vy≈0，离地 {apex[0]['air']:.0f}px）")
        if falling:
            print(f"  下落段：帧 {falling[0]['frame']} → {falling[-1]['frame']}"
                  f"（vy {falling[0]['vy']:.0f} → {falling[-1]['vy']:.0f}）")

        ok_monotonic = True
        if rising and apex and falling:
            ok_monotonic = rising[-1]["frame"] <= apex[0]["frame"] <= falling[0]["frame"]
            print(f"  帧随速度单调：{'是' if ok_monotonic else '否'}")

        # 帧索引必须真的在变（不是卡在一帧）
        distinct = len({r["frame"] for r in air_rows})
        print(f"  空中用到的不同帧数：{distinct}")
        ok_varied = distinct >= 3

        # 顶点帧应该在序列中段
        ok_apex = True
        if apex:
            total = window.pet.sprite.total_frames
            mid = total / 2.0
            ok_apex = abs(apex[0]["frame"] - mid) <= 2.0
            print(f"  顶点帧位置：{apex[0]['frame']}（序列中点 {mid:.1f}）"
                  f"{'合理' if ok_apex else '偏离'}")
    else:
        ok_monotonic = ok_varied = ok_apex = False
        print("  警告：没有采到空中帧")

    print()

    # ---- 检查 2：落地帧只在落地后出现 ----
    land_rows = [r for r in rows if r["clip"] == "Land"]
    first_land = land_rows[0] if land_rows else None
    if first_land is None:
        print("落地帧：未出现（异常）")
        ok_land_timing = False
    else:
        # 找到第一次 on_ground 变 True 的行
        first_ground = next((r for r in rows if r["on_ground"]), None)
        print(f"落地帧首次出现：第 {first_land['i']} 步")
        if first_ground:
            print(f"物理首次落地：第 {first_ground['i']} 步")
            ok_land_timing = first_land["i"] >= first_ground["i"] - 1
            print(f"  落地帧不早于物理落地：{'是' if ok_land_timing else '否'}")
        else:
            ok_land_timing = False
        print(f"  落地时离地高度：{first_land['air']:.1f}px（应为 0）")
        if first_land["air"] > 1.0:
            ok_land_timing = False
            print("  异常：离地时就播了落地帧")

    print()

    # ---- 检查 3：画面位置与物理位置一致 ----
    mismatched = [r for r in rows if r["win_y"] != r["expect_y"]]
    print(f"位置同步：{len(rows) - len(mismatched)}/{len(rows)} 步一致")
    ok_position = len(mismatched) == 0
    if mismatched:
        print(f"  不一致示例：第 {mismatched[0]['i']} 步 "
              f"窗口 y={mismatched[0]['win_y']} 期望 {mismatched[0]['expect_y']}")

    print()

    # ---- 检查 4：跳跃全程窗口确实移动了 ----
    ys = [r["win_y"] for r in rows]
    moved = max(ys) - min(ys)
    print(f"跳跃过程窗口最大位移：{moved}px")
    ok_moved = moved > 50

    print()
    all_ok = all([ok_monotonic, ok_varied, ok_apex, ok_land_timing, ok_position, ok_moved])
    print("结论：", "动画与物理完全同步" if all_ok else "存在不同步问题")
    print(f"  帧随速度单调={ok_monotonic} 帧有变化={ok_varied} "
          f"顶点帧合理={ok_apex} 落地时机={ok_land_timing} "
          f"位置一致={ok_position} 有位移={ok_moved}")

    window.cleanup()
    window.hide()
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
