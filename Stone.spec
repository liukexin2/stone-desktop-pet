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

# ---------------------------------------------------------------- 体积裁剪
# 引用分析结论（见 docs/SIZE_ANALYSIS.md）：运行时代码只 import
# QtCore / QtGui / QtWidgets，网络、SVG、OpenGL、QML/Quick、PDF 一律没有用到，
# 图片只读写 PNG（Qt 内置支持）。但 PySide6 的 hook 会把整个 Qt 目录拉进来，
# 所以这里显式剔除。每一项删除后都经过完整运行验证。
DROP_FILES = {
    # 软件 OpenGL（19.7MB）：桌宠是纯 2D 光栅绘制，不需要
    "opengl32sw.dll",
    # QML / Quick：未使用
    "Qt6Qml.dll", "Qt6QmlModels.dll", "Qt6QmlMeta.dll", "Qt6QmlWorkerScript.dll",
    "Qt6Quick.dll", "Qt6QuickWidgets.dll", "Qt6QuickTemplates2.dll",
    # PDF / SVG / 虚拟键盘 / OpenGL：未使用
    "Qt6Pdf.dll", "Qt6PdfQuick.dll", "Qt6Svg.dll", "Qt6SvgWidgets.dll",
    "Qt6VirtualKeyboard.dll", "Qt6OpenGL.dll", "Qt6OpenGLWidgets.dll",
    # 网络：程序运行时 0 个网络连接，QtNetwork 与其 OpenSSL 依赖都不需要
    "Qt6Network.dll", "QtNetwork.pyd",
    "libcrypto-3-x64.dll", "libssl-3-x64.dll",
    # 开发期组件
    "Qt6Test.dll", "QtTest.pyd", "Qt6Help.dll", "Qt6Designer.dll",
}

DROP_PLUGINS = {
    # 平台：只保留 qwindows（外加 offscreen/minimal 供无显示环境测试）
    "platforms/qdirect2d.dll",
    # 图片格式：程序只读写 PNG，保留 qico 供窗口图标
    "imageformats/qjpeg.dll", "imageformats/qtiff.dll", "imageformats/qwebp.dll",
    "imageformats/qgif.dll", "imageformats/qicns.dll", "imageformats/qpdf.dll",
    "imageformats/qsvg.dll", "imageformats/qtga.dll", "imageformats/qwbmp.dll",
    # TLS 后端：不用网络
    "tls/qcertonlybackend.dll", "tls/qopensslbackend.dll", "tls/qschannelbackend.dll",
    "networkinformation/qnetworklistmanager.dll",
    # 触摸 / SVG 图标 / 虚拟键盘输入法：桌面端用不到
    "generic/qtuiotouchplugin.dll",
    "iconengines/qsvgicon.dll",
    "platforminputcontexts/qtvirtualkeyboardplugin.dll",
}

# 界面是中文，标准对话框按钮翻译来自 qtbase_zh_CN.qm；其余 97 个语言包不需要
KEEP_TRANSLATIONS = {"qt_zh_CN.qm", "qtbase_zh_CN.qm"}


def _keep(entry) -> bool:
    name = str(entry[0]).replace("\\", "/")
    base = name.rsplit("/", 1)[-1]
    if base in DROP_FILES:
        return False
    for pattern in DROP_PLUGINS:
        if name.endswith(pattern):
            return False
    if base.endswith(".qm") and base not in KEEP_TRANSLATIONS:
        return False
    return True


_before = len(analysis.binaries) + len(analysis.datas)
analysis.binaries = TOC([e for e in analysis.binaries if _keep(e)])
analysis.datas = TOC([e for e in analysis.datas if _keep(e)])
_after = len(analysis.binaries) + len(analysis.datas)
print(f"[Stone.spec] 体积裁剪：{_before} -> {_after} 个条目")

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
