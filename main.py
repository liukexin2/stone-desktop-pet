"""Stone 桌面宠物 —— 程序入口。

用法：
    python main.py                # 正常启动
    python main.py --reset-config  # 恢复默认配置后启动
    python main.py --version       # 打印版本号
    python main.py --allow-multiple  # 允许同时运行多个实例
"""

from __future__ import annotations

import argparse
import logging
import sys
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path

# 保证从任意目录启动都能导入项目内模块
PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from utils.config_manager import ConfigManager, default_config_path  # noqa: E402

VERSION = "1.4.0"
LOG_MAX_BYTES = 512 * 1024
LOG_BACKUP_COUNT = 2


def setup_logging() -> None:
    """日志写到 logs/stone.log，超过 512KB 自动轮转，最多保留 2 个备份。

    便携版（尤其 FAT32 U 盘）上有个特殊情况：已存在的文件可能无法以
    追加模式打开，而新建文件和 os.replace 都正常。此时 RotatingFileHandler
    会悄悄退化成只输出控制台，U 盘版就完全没有日志了。
    所以先探测一次：只有确实打不开时才把旧日志归档、改用新文件。
    本地 NTFS 环境行为完全不变。
    """
    log_dir = PROJECT_ROOT / "logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / "stone.log"
        if log_path.exists():
            try:
                with open(log_path, "a", encoding="utf-8"):
                    pass
            except OSError:
                # 归档旧日志：replace 是「删除 + 重命名」，U 盘上可用
                try:
                    log_path.replace(log_dir / "stone.prev.log")
                except OSError:
                    try:
                        log_path.unlink()
                    except OSError:
                        pass
        handler = RotatingFileHandler(
            log_dir / "stone.log",
            maxBytes=LOG_MAX_BYTES,
            backupCount=LOG_BACKUP_COUNT,
            encoding="utf-8",
        )
    except Exception:  # noqa: BLE001 - 日志目录不可写时退化为仅控制台
        handler = logging.StreamHandler()
    handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    )
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)


def install_excepthook() -> None:
    """未捕获异常写进日志而不是直接弹窗崩溃。"""

    def hook(exc_type, exc_value, exc_tb):
        logging.getLogger("stone").error(
            "未捕获异常:\n%s", "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        )

    sys.excepthook = hook


def acquire_single_instance(allow_multiple: bool) -> bool:
    """用命名互斥量保证只运行一个实例。返回 True 表示可以继续启动。"""
    if allow_multiple:
        return True
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        handle = kernel32.CreateMutexW(None, False, "StoneDesktopPet_SingleInstance")
        # ERROR_ALREADY_EXISTS = 183
        if kernel32.GetLastError() == 183:
            return False
        # 句柄故意不关闭：进程退出时由系统回收
        _ = handle
        return True
    except Exception:  # noqa: BLE001 - 拿不到互斥量就不做限制
        return True


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Stone 桌面宠物")
    parser.add_argument("--reset-config", action="store_true", help="恢复默认配置后启动")
    parser.add_argument("--allow-multiple", action="store_true", help="允许运行多个实例")
    parser.add_argument("--version", action="store_true", help="打印版本号并退出")
    parser.add_argument(
        "--autostart",
        action="store_true",
        help="由开机自启动引导器调用（内部使用，不影响正常使用）",
    )
    parser.add_argument(
        "--disable-autostart",
        action="store_true",
        help="清除开机自启动配置后退出（卸载程序调用）",
    )
    # 自动化验证用：启动后自动弹出「关于」窗口，便于外部脚本确认关闭子窗口
    # 不会让整个程序退出。默认不启用，帮助里也不显示，不影响正常使用。
    parser.add_argument("--selftest-about", action="store_true", help=argparse.SUPPRESS)
    # 自动化验证用：依次打开计时器 / 提醒 / 备忘录 / 待办 / 设置五个窗口，
    # 用于确认打包版（裁剪依赖后）所有功能窗口都能正常创建。
    parser.add_argument("--selftest-windows", action="store_true", help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def configure_application(app) -> None:
    """应用级设置：生产启动与自动化验证共用同一份，避免退出策略不一致。"""
    app.setApplicationName("Stone")
    app.setApplicationVersion(VERSION)
    # 主窗口是 Qt.Tool（无边框、不进任务栏），Qt 不把它算作「最后一个窗口」。
    # 如果这里保持 True，关闭「关于 / 设置 / 计时器」这类普通对话框时 Qt 会认为
    # 最后一个窗口被关掉，直接 quit()，整个桌宠连同所有窗口一起退出。
    # 因此必须关掉这个行为：只有右键菜单「退出程序」显式调用 app.quit() 才结束。
    app.setQuitOnLastWindowClosed(False)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    if args.version:
        print(f"Stone {VERSION}")
        return 0

    if args.disable_autostart:
        # 卸载程序调用：只清理自启动配置，不启动界面、不写日志目录
        from core.autostart import AutostartManager

        status = AutostartManager().disable()
        print(status.detail)
        return 0

    setup_logging()
    install_excepthook()
    logger = logging.getLogger("stone")

    # 自启动路径自愈：覆盖升级或移动安装目录后，Run 项里的路径会过期。
    # 这里只修正路径，不改变用户的开关状态。
    try:
        from core.autostart import AutostartManager

        status = AutostartManager().sync_if_enabled()
        if status.enabled:
            logger.info("开机自启动已启用（%s）", status.mode)
    except Exception as exc:  # noqa: BLE001 - 自启动异常不能影响正常启动
        logger.warning("同步开机自启动状态失败：%s", exc)

    if not acquire_single_instance(args.allow_multiple):
        print("Stone 已经在运行了。右键菜单里可以退出它。")
        return 0

    # 配置：损坏或缺失都会自动恢复默认值
    config = ConfigManager()
    config.load()
    if args.reset_config:
        config.reset()
    if config.recovered:
        logger.warning("配置文件损坏，已恢复默认配置：%s", config.last_error)

    try:
        from PySide6.QtWidgets import QApplication

        from ui.pet_window import PetWindow
    except ImportError as exc:
        print(f"缺少依赖：{exc}\n请先执行：pip install -r requirements.txt")
        return 1

    app = QApplication(sys.argv)
    configure_application(app)

    window = PetWindow(config)
    window.show()
    if args.selftest_about:
        from PySide6.QtCore import QTimer

        QTimer.singleShot(800, window.action_about)
    if args.selftest_windows:
        from PySide6.QtCore import QTimer

        tools = ["timer", "reminder", "memo", "todo"]
        for index, tool in enumerate(tools):
            QTimer.singleShot(1200 + index * 500, lambda t=tool: window._open_tool(t))
        QTimer.singleShot(1200 + len(tools) * 500, window.action_settings)
    logger.info("Stone 已启动，配置文件：%s", default_config_path())

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
