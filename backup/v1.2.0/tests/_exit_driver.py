"""退出测试用的驱动脚本。

真实启动一个 Stone 窗口，跑 1.5 秒后调用「退出程序」（等价于点右键菜单里的退出），
然后让事件循环自然结束。测试通过子进程运行它，检查进程是否干净退出。
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ui.pet_window import PetWindow  # noqa: E402
from utils.config_manager import ConfigManager  # noqa: E402


def main() -> int:
    app = QApplication(sys.argv)

    # 与 main.py 保持一致：占用单实例互斥量
    import main as stone_main

    if not stone_main.acquire_single_instance(False):
        print("ALREADY_RUNNING", flush=True)
        return 0

    config = ConfigManager()
    config.load()
    window = PetWindow(config)
    window.show()
    print("STARTED", flush=True)
    # 1.5 秒后触发退出
    QTimer.singleShot(1500, window.action_quit)
    code = app.exec()
    print(f"EXIT_CODE {code}", flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
