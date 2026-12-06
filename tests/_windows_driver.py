"""退出行为回归测试的驱动脚本（由 test_exit.py 通过子进程运行）。

场景：真实启动 Stone，在事件循环里依次打开并关闭「关于 / 设置 / 计时器 /
提醒 / 备忘录 / 待办 / 右键菜单」，然后：

  --no-quit ：不再点退出，1.5 秒后确认程序仍在运行并强制收尾；
  默认      ：通过右键菜单里的「退出程序」触发退出，检查事件循环干净结束。

如果关闭任意子窗口导致 Qt 自动 quit()，事件循环会提前结束，后续由 QTimer
调度的心跳标记就不会打印，测试据此判定失败。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import main as stone_main  # noqa: E402
from ui.context_menu import build_context_menu  # noqa: E402
from ui.pet_window import PetWindow  # noqa: E402
from ui.settings_window import SettingsDialog  # noqa: E402
from ui.tool_windows import (  # noqa: E402
    MemoWindow,
    ReminderWindow,
    TimerWindow,
    TodoWindow,
)
from utils.config_manager import ConfigManager  # noqa: E402


def main() -> int:
    no_quit = "--no-quit" in sys.argv[1:]
    app = QApplication(sys.argv)
    # 与生产完全相同的配置（含退出策略），避免测试与产品行为不一致
    stone_main.configure_application(app)

    config = ConfigManager()
    config.load()
    window = PetWindow(config)
    window.show()
    print("STARTED", flush=True)
    print(f"QUIT_ON_LAST_WINDOW_CLOSED {app.quitOnLastWindowClosed()}", flush=True)

    keep: list = []  # 防止窗口对象被 GC

    def callbacks() -> dict:
        noop = lambda: None
        return {
            "jump": noop,
            "happy": noop,
            "sleep": noop,
            "pause": noop,
            "settings": noop,
            "about": noop,
            "quit": window.action_quit,
            "timer": noop,
            "reminder": noop,
            "memo": noop,
            "todo": noop,
        }

    def close_about() -> None:
        """在 QMessageBox 的嵌套事件循环里模拟点击 OK。"""
        for widget in app.topLevelWidgets():
            if isinstance(widget, QMessageBox) and widget.isVisible():
                widget.accept()
                print("ABOUT_OK_CLICKED", flush=True)
                return
        print("ABOUT_BOX_NOT_FOUND", flush=True)

    def open_and_close(dialog, label: str) -> None:
        dialog.show()
        app.processEvents()
        dialog.close()          # 等价于点窗口右上角 X
        app.processEvents()
        print(f"{label}_CLOSED", flush=True)

    def quit_via_menu() -> None:
        """真实构造右键菜单并触发「退出程序」这一项。"""
        print("QUIT_VIA_CONTEXT_MENU", flush=True)
        menu = build_context_menu(window, False, False, callbacks())
        keep.append(menu)
        action = next(a for a in menu.actions() if a.text() == "退出程序")
        action.trigger()

    def alive_without_quit() -> None:
        print("STILL_ALIVE_WITHOUT_QUIT", flush=True)
        sys.stdout.flush()
        # app.exec() 本不会自己结束，这里由测试进程强制收尾
        os._exit(0)

    def sequence() -> None:
        # 1) 关于窗口：点 OK
        QTimer.singleShot(150, close_about)
        window.action_about()      # 模态，150ms 后由定时器 accept
        print("ABOUT_CLOSED", flush=True)

        # 2) 设置窗口：X 关闭
        settings = SettingsDialog(window.config, window)
        keep.append(settings)
        open_and_close(settings, "SETTINGS")

        # 3) 四个功能小窗口：X 关闭
        for label, dialog in (
            ("TIMER", TimerWindow(window.data, window.countdown, window)),
            ("REMINDER", ReminderWindow(window.data, window)),
            ("MEMO", MemoWindow(window.data, window)),
            ("TODO", TodoWindow(window.data, window)),
        ):
            keep.append(dialog)
            open_and_close(dialog, label)

        # 4) 右键菜单弹出后直接关掉，不选任何项
        menu = build_context_menu(window, False, False, callbacks())
        keep.append(menu)
        menu.popup(window.pos())
        app.processEvents()
        menu.close()
        app.processEvents()
        print("MENU_CLOSED", flush=True)

        print("ALL_CHILD_WINDOWS_CLOSED", flush=True)

        # 关键：这两个定时器只有在事件循环仍然存活时才会触发。
        # 若前面任何一步让 Qt 自动 quit()，app.exec() 会立刻返回，
        # 下面这些标记就永远不会打印。
        QTimer.singleShot(700, lambda: print("STILL_RUNNING", flush=True))
        if no_quit:
            QTimer.singleShot(1500, alive_without_quit)
        else:
            QTimer.singleShot(1000, quit_via_menu)

    QTimer.singleShot(250, sequence)
    code = app.exec()
    print(f"EXIT_CODE {code}", flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
