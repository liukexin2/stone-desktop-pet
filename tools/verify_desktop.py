"""在真实桌面上验证「透明窗口」是否真的透明。

做法：
1. 隐藏 Stone 窗口，抓一张桌面；
2. 显示 Stone 窗口，再抓一张桌面；
3. 比较两张图：
   - 窗口矩形内、身体之外的像素必须完全一致 → 说明背景是透明的，没有黑块；
   - 身体所在区域必须有明显变化 → 说明 Stone 真的画上去了；
4. 把窗口区域裁出来存成 PNG，方便肉眼检查。

用法：
    python tools/verify_desktop.py
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtCore import QRect  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tools.capture_desktop import capture  # noqa: E402
from ui.pet_window import PetWindow  # noqa: E402
from utils.config_manager import ConfigManager  # noqa: E402


def main() -> int:
    app = QApplication(sys.argv)
    config = ConfigManager()
    config.load()

    window = PetWindow(config)
    window.pet.toggle_pause()          # 排除自主移动的干扰
    window.show()
    for _ in range(30):
        app.processEvents()

    # 把 Stone 摆到一个确定的位置（屏幕中间偏下）
    geo = app.primaryScreen().availableGeometry()
    window.pet.physics.x = geo.left() + geo.width() * 0.5
    window.pet.physics.y = window.pet.physics.ground_y
    window.pet.physics.settle()
    window.advance(1 / 60)
    app.processEvents()

    rect = QRect(window.pos(), window.size())
    ratio = window.devicePixelRatioF()
    device_rect = QRect(
        int(rect.x() * ratio), int(rect.y() * ratio),
        int(rect.width() * ratio), int(rect.height() * ratio),
    )
    print(f"屏幕可用区域：{geo.width()}x{geo.height()}，缩放：{ratio}")
    print(f"窗口（逻辑）：{rect.x()},{rect.y()} {rect.width()}x{rect.height()}")

    out_dir = PROJECT_ROOT / "logs"

    # 第一次：隐藏窗口
    window.hide()
    app.processEvents()
    if not capture(out_dir / "desktop_without_stone.png"):
        print("截图失败")
        return 1

    # 第二次：显示窗口
    window.show()
    for _ in range(20):
        app.processEvents()
    window.advance(1 / 60)
    if not capture(out_dir / "desktop_with_stone.png"):
        print("截图失败")
        return 1

    without = QImage(str(out_dir / "desktop_without_stone.png"))
    with_stone = QImage(str(out_dir / "desktop_with_stone.png"))

    # 身体命中区域（逻辑坐标 → 物理坐标），外扩 4 像素覆盖抗锯齿边缘
    body = window.renderer.hit_path(1.0, 1.0).boundingRect()
    pad = 4
    body_rect = QRect(
        int((rect.x() + body.x()) * ratio) - pad, int((rect.y() + body.y()) * ratio) - pad,
        int(body.width() * ratio) + pad * 2, int(body.height() * ratio) + pad * 2,
    )
    # 脚底以下的区域有阴影，不参与「必须完全透出桌面」的判定
    feet_y = int((rect.y() + window.renderer.anchor.y()) * ratio)
    shadow_top = min(feet_y - 2, body_rect.bottom())

    changed_inside_body = 0
    total_body = 0
    changed_transparent = 0
    total_transparent = 0
    for y in range(device_rect.top(), device_rect.bottom()):
        for x in range(device_rect.left(), device_rect.right()):
            if not (0 <= x < with_stone.width() and 0 <= y < with_stone.height()):
                continue
            differs = with_stone.pixelColor(x, y) != without.pixelColor(x, y)
            if body_rect.contains(x, y):
                total_body += 1
                if differs:
                    changed_inside_body += 1
            elif y < shadow_top:
                total_transparent += 1
                if differs:
                    changed_transparent += 1

    print(f"身体区域：{changed_inside_body}/{total_body} 像素发生变化")
    print(f"身体以外的空白区域：{changed_transparent}/{total_transparent} 像素发生变化")

    crop = with_stone.copy(device_rect)
    crop.save(str(out_dir / "desktop_stone_crop.png"))

    window.cleanup()
    window.hide()

    ok = changed_inside_body > total_body * 0.2 and changed_transparent <= total_transparent * 0.005
    print("结论：", "透明窗口正常（身体可见、背景透出桌面）" if ok else "透明窗口异常")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
