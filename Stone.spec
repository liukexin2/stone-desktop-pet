# -*- mode: python ; coding: utf-8 -*-
"""Stone 桌面宠物的 PyInstaller 打包配置。

用法：
    python -m PyInstaller Stone.spec --noconfirm
或直接双击 build.bat

产物：dist/Stone/Stone.exe（onedir 模式）
为什么用 onedir 而不是 onefile：
- 启动更快（onefile 每次启动都要解压到临时目录）；
- 内存占用更低（老机器更友好）；
- 只有一个 Stone.exe 进程，退出后不会残留临时文件。
"""

from pathlib import Path

PROJECT_ROOT = Path(SPECPATH).resolve()

# ---------------------------------------------------------------- 帧动画资源
# V1.2 的 75 帧 PNG 必须打进包，否则打包版会退回矢量绘制（能跑，但没有逐帧动画）。
# manifest.json 里记的是「相对 assets/characters/stone 的路径」，
# 所以这里必须保持目录结构不变，不能把帧平铺到一层。
ASSET_ROOT = PROJECT_ROOT / "assets" / "characters" / "stone"
ASSET_DEST = "assets/characters/stone"
ASSET_DIRS = [
    "idle", "walk", "jump", "land",
    "happy", "surprised", "sleepy", "sleep",
]

asset_datas = [(str(ASSET_ROOT / "manifest.json"), ASSET_DEST)]
for _sub in ASSET_DIRS:
    _dir = ASSET_ROOT / _sub
    if _dir.is_dir():
        asset_datas.append((str(_dir), f"{ASSET_DEST}/{_sub}"))
    else:
        print(f"[Stone.spec] 警告：缺少帧目录 {_dir}，打包版将退回矢量绘制")

# sheets/ 是给人看的精灵表（约 850KB），运行期不读取，不打进包

# 只打包用到的 Qt 模块，排除掉 WebEngine / QML / 3D 等体积大又用不到的组件
EXCLUDES = [
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DExtras",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtGraphs",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtSpatialAudio",
    "PySide6.QtTextToSpeech",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtSql",
    "PySide6.QtPrintSupport",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtDesigner",
    "PySide6.QtUiTools",
    "PySide6.QtHelp",
    "PySide6.QtTest",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtSerialBus",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtStateMachine",
    "PySide6.QtHttpServer",
    "PySide6.QtNetworkAuth",
    "PySide6.QtConcurrent",
    "PySide6.QtDBus",
    "tkinter",
    "unittest",
    "pydoc",
    "pytest",
]

analysis = Analysis(
    [str(PROJECT_ROOT / "main.py")],
    pathex=[str(PROJECT_ROOT)],
    binaries=[],
    # 把默认配置作为「参考副本」打进包内（位于 _internal/config/）。
    # 程序实际读写的是 exe 旁边的 config/settings.json，首次运行会自动生成。
    # 帧资源放在 _internal/assets/characters/stone/，
    # 运行时由 ui/sprite_renderer.py 的 default_asset_dir() 定位（兼容 _MEIPASS 与 exe 旁边的覆盖目录）。
    datas=[
        (str(PROJECT_ROOT / "config" / "settings.json"), "config"),
        # V1.3：说明书与界面截图随便携版一起走
        (str(PROJECT_ROOT / "docs"), "docs"),
    ] + asset_datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(analysis.pure)

exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="Stone",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,          # 不用 UPX：压缩会拖慢启动，还容易被杀毒软件误报
    console=False,      # 不显示控制台窗口
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(PROJECT_ROOT / "assets" / "characters" / "stone.ico")
    if (PROJECT_ROOT / "assets" / "characters" / "stone.ico").exists()
    else None,
)

collect = COLLECT(
    exe,
    analysis.binaries,
    analysis.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Stone",
)
