"""开机自启动管理（当前用户级，不需要管理员权限）。

两种模式，按 exe 所在位置自动判断：

1. **本地安装模式**（exe 在固定磁盘）
   直接写 ``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run``，
   值为 ``"<exe>" --autostart``。路径固定，不会失效。

2. **便携模式**（exe 在可移动盘，例如 U 盘）
   不能把盘符写死。做法是在用户目录放一个很小的引导器脚本
   ``%LOCALAPPDATA%\\Stone\\stone_autostart.vbs``，Run 项只指向这个脚本。
   引导器登录后扫描**所有可移动盘**，按「Stone.exe + 包内 manifest.json」
   这套目录特征识别 Stone 便携版，因此盘符变了也能找到；找到且 Stone
   未运行就启动，没找到（U 盘还没插）就低频继续检测，登录后才插 U 盘
   同样能启动。

安全约束（与需求一致）：
- 不使用 autorun.inf，不绕过任何 Windows 安全机制；
- 只用固定值名 ``Stone``，写入前先清理旧值，不会产生重复自启动项；
- 不把程序复制到电脑本地；
- 关闭开关时删除 Run 项、引导器与配置，并通知常驻引导器自行退出，
  不会留下失效入口；
- 开关状态一律**读系统实际值**，不缓存到配置文件，保证与系统一致。
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "Stone"
HELPER_DIR_NAME = "Stone"
HELPER_NAME = "stone_autostart.vbs"
CONFIG_NAME = "autostart.json"
STOP_FLAG_NAME = "stop.flag"
AUTOSTART_ARG = "--autostart"
DEFAULT_DIR_NAME = "Stone_Portable"

# GetDriveTypeW 返回值
DRIVE_UNKNOWN = 0
DRIVE_NO_ROOT_DIR = 1
DRIVE_REMOVABLE = 2
DRIVE_FIXED = 3
DRIVE_REMOTE = 4
DRIVE_CDROM = 5
DRIVE_RAMDISK = 6

MODE_INSTALLED = "installed"
MODE_PORTABLE = "portable"
MODE_UNSUPPORTED = "unsupported"


class Registry(Protocol):
    """注册表读写接口。生产用 winreg，测试用内存实现，避免污染开发机。"""

    def get(self) -> str | None: ...

    def set(self, value: str) -> None: ...

    def delete(self) -> None: ...


class WinRegRegistry:
    """HKCU 下的 Run 项读写。"""

    def __init__(self, key: str = RUN_KEY, name: str = VALUE_NAME) -> None:
        self._key = key
        self._name = name

    def get(self) -> str | None:
        import winreg  # 仅 Windows 可用

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self._key, 0, winreg.KEY_READ) as k:
                value, _kind = winreg.QueryValueEx(k, self._name)
                return str(value)
        except (FileNotFoundError, OSError):
            return None

    def set(self, value: str) -> None:
        import winreg

        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, self._key, 0, winreg.KEY_SET_VALUE
        ) as k:
            winreg.SetValueEx(k, self._name, 0, winreg.REG_SZ, value)

    def delete(self) -> None:
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, self._key, 0, winreg.KEY_SET_VALUE
            ) as k:
                winreg.DeleteValue(k, self._name)
        except FileNotFoundError:
            pass
        except OSError as exc:  # 值不存在或权限问题
            raise RuntimeError(f"无法删除自启动项：{exc}") from exc


class MemoryRegistry:
    """测试用的内存注册表。"""

    def __init__(self, initial: str | None = None) -> None:
        self.value = initial
        self.deleted = 0

    def get(self) -> str | None:
        return self.value

    def set(self, value: str) -> None:
        self.value = value

    def delete(self) -> None:
        self.value = None
        self.deleted += 1


@dataclass(frozen=True)
class AutostartStatus:
    supported: bool
    enabled: bool
    mode: str
    detail: str


def drive_type(path: str | os.PathLike[str]) -> int:
    """返回路径所在盘的 GetDriveTypeW 值；非 Windows 返回 DRIVE_UNKNOWN。"""
    if os.name != "nt":
        return DRIVE_UNKNOWN
    root = os.path.splitdrive(os.path.abspath(str(path)))[0] + "\\"
    try:
        return int(ctypes.windll.kernel32.GetDriveTypeW(root))
    except Exception:  # noqa: BLE001 - 任何异常都当作未知，不影响主流程
        return DRIVE_UNKNOWN


def is_removable(path: str | os.PathLike[str]) -> bool:
    return drive_type(path) == DRIVE_REMOVABLE


def default_exe() -> Path | None:
    """当前可执行文件路径；未打包（源码运行）时返回 None。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve()
    return None


def default_local_appdata() -> Path:
    env = os.environ.get("LOCALAPPDATA")
    if env:
        return Path(env)
    return Path.home() / "AppData" / "Local"


# 引导器模板。只扫描可移动盘，按目录特征识别，不依赖固定盘符。
# 全 ASCII，避免 VBS 引擎编码问题；引号一律用 Chr(34)，避免与 Python 冲突。
_HELPER_TEMPLATE = r"""' Stone desktop pet - portable autostart helper (generated, do not edit)
' Toggle it from Stone settings instead of editing this file.
Option Explicit

Dim shell, fso, wmi, Q
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
On Error Resume Next
Set wmi = GetObject("winmgmts:\\.\root\cimv2")
On Error GoTo 0
Q = Chr(34)

Dim baseDir, cfgPath, stopFlag, dirName, relPath, exe
baseDir = shell.ExpandEnvironmentStrings("%LOCALAPPDATA%\Stone")
cfgPath = baseDir & "\__CONFIG_NAME__"
stopFlag = baseDir & "\__STOP_FLAG__"
dirName = "__DEFAULT_DIR__"

Function ReadField(fieldName)
  Dim f, line, v, p
  ReadField = ""
  On Error Resume Next
  Set f = fso.OpenTextFile(cfgPath, 1)
  If Err.Number <> 0 Then
    Err.Clear
    On Error GoTo 0
    Exit Function
  End If
  Do Until f.AtEndOfStream
    line = Trim(f.ReadLine)
    p = InStr(line, Q & fieldName & Q)
    If p > 0 Then
      v = Mid(line, InStr(line, ":") + 1)
      v = Replace(v, Q, "")
      v = Replace(v, ",", "")
      ReadField = Trim(v)
      f.Close
      On Error GoTo 0
      Exit Function
    End If
  Loop
  f.Close
  On Error GoTo 0
End Function

Function StoneRunning()
  Dim procs
  StoneRunning = False
  If IsEmpty(wmi) Then Exit Function
  On Error Resume Next
  Set procs = wmi.ExecQuery("SELECT ProcessId FROM Win32_Process WHERE Name = 'Stone.exe'")
  If Err.Number <> 0 Then
    Err.Clear
    On Error GoTo 0
    Exit Function
  End If
  StoneRunning = (procs.Count > 0)
  On Error GoTo 0
End Function

Function LooksLikeStone(root)
  LooksLikeStone = False
  On Error Resume Next
  If fso.FileExists(root & "\Stone.exe") Then
    If fso.FileExists(root & "\_internal\assets\characters\stone\manifest.json") Then
      LooksLikeStone = True
    End If
  End If
  On Error GoTo 0
End Function

Function FindStone()
  Dim d, root, subFolder
  FindStone = ""
  On Error Resume Next
  For Each d In fso.Drives
    ' FileSystemObject DriveType enum differs from Win32 GetDriveTypeW:
    ' 0=Unknown 1=Removable 2=Fixed 3=Network 4=CD-ROM 5=RAMDisk
    ' Only removable media can hold the portable copy.
    If d.DriveType = 1 Then
      root = d.Path & "\"
      ' 1) exact relative path: the portable copy autostart was enabled from
      If relPath <> "" Then
        If LooksLikeStone(root & relPath) Then
          FindStone = root & relPath & "\Stone.exe"
          On Error GoTo 0
          Exit Function
        End If
      End If
      ' 2) folder name recorded in config
      If LooksLikeStone(root & dirName) Then
        FindStone = root & dirName & "\Stone.exe"
        On Error GoTo 0
        Exit Function
      End If
      ' 3) one level below the drive root as a fallback
      If fso.FolderExists(root) Then
        For Each subFolder In fso.GetFolder(root).SubFolders
          If LooksLikeStone(subFolder.Path) Then
            FindStone = subFolder.Path & "\Stone.exe"
            On Error GoTo 0
            Exit Function
          End If
        Next
      End If
    End If
  Next
  On Error GoTo 0
End Function

relPath = Replace(ReadField("rel_path"), "/", "\")
dirName = ReadField("dir_name")
If dirName = "" Then dirName = "__DEFAULT_DIR__"

Do
  If fso.FileExists(stopFlag) Then
    On Error Resume Next
    fso.DeleteFile stopFlag, True
    On Error GoTo 0
    WScript.Quit 0
  End If
  If Not StoneRunning() Then
    exe = FindStone()
    If exe <> "" Then
      shell.Run Q & exe & Q & " __AUTOSTART_ARG__", 0, False
      WScript.Sleep 8000
    End If
  End If
  WScript.Sleep 10000
Loop
"""


class AutostartManager:
    """开机自启动开关。状态一律以系统实际值为准。"""

    def __init__(
        self,
        exe: Path | None = None,
        local_appdata: Path | None = None,
        registry: Registry | None = None,
    ) -> None:
        self._exe = exe if exe is not None else default_exe()
        self._appdata = local_appdata if local_appdata is not None else default_local_appdata()
        self._registry: Registry = registry if registry is not None else WinRegRegistry()

    # ------------------------------------------------------------------ 路径
    @property
    def exe(self) -> Path | None:
        return self._exe

    @property
    def helper_dir(self) -> Path:
        return self._appdata / HELPER_DIR_NAME

    @property
    def helper_path(self) -> Path:
        return self.helper_dir / HELPER_NAME

    @property
    def config_path(self) -> Path:
        return self.helper_dir / CONFIG_NAME

    @property
    def stop_flag(self) -> Path:
        return self.helper_dir / STOP_FLAG_NAME

    # ------------------------------------------------------------------ 模式
    def mode(self) -> str:
        if os.name != "nt" or self._exe is None or not self._exe.exists():
            return MODE_UNSUPPORTED
        return MODE_PORTABLE if is_removable(self._exe) else MODE_INSTALLED

    def _installed_command(self) -> str:
        assert self._exe is not None
        return f'"{self._exe}" {AUTOSTART_ARG}'

    def _helper_command(self) -> str:
        return f'wscript.exe "{self.helper_path}"'

    # ------------------------------------------------------------------ 状态
    def _owns_entry(self, value: str | None) -> bool:
        """注册表里的值是否确实属于本程序（防止误认别人的自启动项）。"""
        if not value:
            return False
        if self._exe is not None and str(self._exe).lower() in value.lower():
            return True
        return HELPER_NAME.lower() in value.lower()

    def status(self) -> AutostartStatus:
        mode = self.mode()
        if mode == MODE_UNSUPPORTED:
            return AutostartStatus(False, False, mode, "当前环境不支持开机自启动")
        try:
            value = self._registry.get()
        except Exception as exc:  # noqa: BLE001
            return AutostartStatus(True, False, mode, f"读取自启动项失败：{exc}")
        enabled = self._owns_entry(value)
        if not enabled:
            return AutostartStatus(True, False, mode, "未启用")
        detail = (
            "已启用（便携模式：登录时自动识别 U 盘，插盘后也会启动）"
            if mode == MODE_PORTABLE
            else "已启用"
        )
        return AutostartStatus(True, True, mode, detail)

    def is_enabled(self) -> bool:
        return self.status().enabled

    def sync_if_enabled(self) -> AutostartStatus:
        """启动时调用：开关状态保持不变，只修正指向旧路径的自启动项。

        覆盖升级或移动安装目录后，Run 项里的路径会过期；这里按当前 exe
        重写，保证「更新程序后自启动路径不失效」。未启用时什么都不做。
        """
        mode = self.mode()
        if mode == MODE_UNSUPPORTED:
            return AutostartStatus(False, False, mode, "当前环境不支持开机自启动")
        current = self.status()
        if not current.enabled:
            return current
        expected = (
            self._installed_command() if mode == MODE_INSTALLED else self._helper_command()
        )
        try:
            written = self._registry.get()
        except Exception as exc:  # noqa: BLE001
            return AutostartStatus(True, True, mode, f"已启用（未能校验路径：{exc}）")
        if written == expected:
            return current
        # 路径过期（升级 / 移动目录 / 便携目录名变了）：按当前状态重写
        return self.enable()

    # ------------------------------------------------------------------ 操作
    def enable(self) -> AutostartStatus:
        mode = self.mode()
        if mode == MODE_UNSUPPORTED:
            return AutostartStatus(False, False, mode, "当前环境不支持开机自启动")
        try:
            # 先清理旧值，保证只有一个自启动项
            self._registry.delete()
            if mode == MODE_INSTALLED:
                command = self._installed_command()
            else:
                self._write_helper()
                command = self._helper_command()
            self._registry.set(command)
            written = self._registry.get()
            if written != command:
                raise RuntimeError("写入后读回的值不一致")
        except Exception as exc:  # noqa: BLE001 - 把系统错误原样告诉用户
            return AutostartStatus(True, False, mode, f"启用失败：{exc}")
        detail = (
            "已启用（便携模式：登录时自动识别 U 盘，插盘后也会启动）"
            if mode == MODE_PORTABLE
            else "已启用"
        )
        return AutostartStatus(True, True, mode, detail)

    def disable(self) -> AutostartStatus:
        mode = self.mode()
        if mode == MODE_UNSUPPORTED:
            return AutostartStatus(False, False, mode, "当前环境不支持开机自启动")
        errors: list[str] = []
        try:
            self._registry.delete()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"删除自启动项失败：{exc}")
        # 通知常驻引导器自行退出，再清理文件
        try:
            self.helper_dir.mkdir(parents=True, exist_ok=True)
            self.stop_flag.write_text("stop\n", encoding="ascii")
        except OSError as exc:
            errors.append(f"写入停止标记失败：{exc}")
        for path in (self.helper_path, self.config_path):
            try:
                if path.exists():
                    path.unlink()
            except OSError as exc:
                errors.append(f"删除 {path.name} 失败：{exc}")
        if errors:
            return AutostartStatus(True, False, mode, "；".join(errors))
        return AutostartStatus(True, False, mode, "未启用")

    # ------------------------------------------------------------------ 引导器
    def _write_helper(self) -> None:
        assert self._exe is not None
        self.helper_dir.mkdir(parents=True, exist_ok=True)
        if self.stop_flag.exists():
            try:
                self.stop_flag.unlink()
            except OSError:
                pass
        dir_name = self._exe.parent.name or DEFAULT_DIR_NAME
        drive_root = Path(os.path.splitdrive(str(self._exe))[0] + "\\")
        try:
            rel_path = self._exe.parent.relative_to(drive_root).as_posix()
        except ValueError:
            rel_path = ""
        config = {
            "dir_name": dir_name,
            "rel_path": rel_path,
            "note": "Portable autostart config. rel_path is the exact folder of the "
                    "portable copy (relative to the drive root, '/' separated); "
                    "dir_name is the fallback used when rel_path is not found.",
        }
        self.config_path.write_text(
            json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        script = (
            _HELPER_TEMPLATE.replace("__CONFIG_NAME__", CONFIG_NAME)
            .replace("__STOP_FLAG__", STOP_FLAG_NAME)
            .replace("__DEFAULT_DIR__", DEFAULT_DIR_NAME)
            .replace("__AUTOSTART_ARG__", AUTOSTART_ARG)
        )
        # 模板只有 ASCII 字符，VBS 引擎读起来最稳
        self.helper_path.write_text(script, encoding="ascii")
