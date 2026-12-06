# Stone 体积分析报告

**分析对象**：V1.3.1 便携版打包产物（`dist_v1.3_1/Stone`，PyInstaller onedir）
**优化后**：V1.4.0（`dist_v1.4b/Stone`）
**结论**：115 MB → 53.7 MB（减少 61.3 MB，-53%），功能与素材零损失。

---

## 一、总体分布（优化前 115 MB）

| 类型 | 文件数 | 合计 |
| --- | --- | --- |
| `.dll`（Qt + Python + 运行库） | 53 | 87.43 MB |
| `.pyd`（Python 扩展） | 15 | 14.40 MB |
| `.qm`（Qt 翻译语言包） | 99 | 6.79 MB |
| `Stone.exe` | 1 | 1.92 MB |
| `.png`（75 帧动画 + 图标） | 85 | 1.51 MB |
| `base_library.zip` | 1 | 1.34 MB |
| 文档 / JSON | 3 | 0.02 MB |

按目录：

| 目录 | 文件数 | 合计 |
| --- | --- | --- |
| `PySide6/` | 24 | 80.90 MB |
| `_internal/` 根 | 18 | 15.55 MB |
| `PySide6/translations/` | 99 | 6.79 MB |
| `PySide6/plugins/imageformats/` | 10 | 2.34 MB |
| `PySide6/plugins/platforms/` | 4 | 2.16 MB |
| `shiboken6/` | 5 | 1.09 MB |
| `PySide6/plugins/tls/` | 3 | 0.63 MB |
| `assets/`（75 帧 + manifest） | 77 | 1.24 MB |
| `docs/`（说明书 + 截图） | 11 | 0.28 MB |

## 二、占用最大的 20 个文件

| 文件 | 大小 | 是否必需 |
| --- | --- | --- |
| `PySide6/opengl32sw.dll` | 19.68 MB | **否**（软件 OpenGL，桌宠是纯 2D） |
| `PySide6/Qt6Core.dll` | 10.02 MB | 是 |
| `PySide6/Qt6Gui.dll` | 9.34 MB | 是 |
| `PySide6/Qt6Quick.dll` | 6.41 MB | **否**（QML/Quick 未使用） |
| `PySide6/Qt6Widgets.dll` | 6.19 MB | 是 |
| `python313.dll` | 5.86 MB | 是 |
| `libcrypto-3-x64.dll` | 5.54 MB | **否**（OpenSSL，仅 QtNetwork 需要） |
| `PySide6/Qt6Qml.dll` | 5.12 MB | **否** |
| `PySide6/QtWidgets.pyd` | 4.68 MB | 是 |
| `PySide6/Qt6Pdf.dll` | 4.41 MB | **否** |
| `PySide6/QtGui.pyd` | 3.76 MB | 是 |
| `PySide6/QtCore.pyd` | 3.36 MB | 是 |
| `PySide6/Qt6OpenGL.dll` | 1.90 MB | **否** |
| `PySide6/Qt6Network.dll` | 1.67 MB | **否**（程序运行时 0 网络连接） |
| `base_library.zip` | 1.34 MB | 是 |
| `plugins/platforms/qdirect2d.dll` | 1.03 MB | **否**（默认用 qwindows） |
| `PySide6/QtNetwork.pyd` | 0.99 MB | **否** |
| `libssl-3-x64.dll` | 0.98 MB | **否** |
| `PySide6/Qt6QmlModels.dll` | 0.97 MB | **否** |
| `plugins/platforms/qwindows.dll` | 0.96 MB | 是 |
| `plugins/imageformats/qtiff.dll` | 0.95 MB | **否**（只用 PNG） |

## 三、按类别归因

| 类别 | 优化前 | 说明 |
| --- | --- | --- |
| Python 运行环境 | 约 8.6 MB | `python313.dll` 5.86 + `base_library.zip` 1.34 + `unicodedata.pyd` 等标准库扩展 |
| PySide6 / Qt 必需部分 | 约 38.4 MB | `Qt6Core/Gui/Widgets` + 三个 `.pyd` + shiboken + qwindows + 样式插件 |
| PySide6 / Qt 未使用部分 | 约 49.3 MB | opengl32sw、QML/Quick、PDF、OpenGL、Network、SVG、虚拟键盘、多余平台与图片插件 |
| 第三方依赖 | 0 | 运行期只依赖 PySide6 一个第三方库，没有重复依赖 |
| 图片与动画资源 | 1.24 MB | 75 帧 512×512 PNG + manifest，已是最小必要 |
| DLL 与运行库 | 约 1.5 MB | MSVCP140 / VCRUNTIME140 系列 |
| 重复文件 | 0 | 对 >100 KB 的文件做 SHA-256 比对，未发现内容重复 |
| 无用模块 | 约 6.65 MB | 99 个语言包里只用到中文，保留 `qt_zh_CN.qm` + `qtbase_zh_CN.qm` |
| 打包冗余 | 约 2.3 MB | 未使用的图片格式插件、TLS 后端、触摸/虚拟键盘插件 |

## 四、裁剪依据（不是盲删）

**引用分析**：全仓库 `grep` 统计，运行时源码（`main.py` / `core` / `ui` / `utils`）只 import
`PySide6.QtWidgets`、`PySide6.QtGui`、`PySide6.QtCore` 三个模块；对
`QtNetwork` / `QtSvg` / `QOpenGL` / `QtQml` / `QtQuick` / `QtPdf` 的引用数为 **0**；
图片读写只用 PNG（Qt 内置支持，不依赖插件）。`QtSvg` 与 `QtTest` 仅出现在
`tools/export_svg.py` 与测试代码里，不进安装包。

**运行验证**（裁剪后全部通过）：

| 验证 | 结果 |
| --- | --- |
| 全量 pytest（源码版，含 158 项） | 全部通过 |
| 便携版 17 项（启动 / 75 帧 / 配置便携 / 持久化 / 无残留进程） | 全部通过 |
| 打包版退出行为（关闭「关于」与外部关闭主窗口都不退出） | 通过 |
| 打包版真实渲染（身体画出、白色像素存在、背景透明） | 通过 |
| 打包版五个功能窗口（计时器 / 提醒 / 备忘录 / 待办 / 设置） | 通过 |
| 无 Python 环境、运行时 0 网络连接 | 通过 |

## 五、优化结果（实测）

| 项目 | 优化前（V1.3.1） | 优化后（V1.4.0） |
| --- | --- | --- |
| 便携版目录 | 113.4 MB | **53.7 MB** |
| 文件数 | 262 | 135 |
| PyInstaller 条目 | 256 | 128 |
| 打包版 zip | 48.4 MB | 见 `TEST_REPORT.md` |
| 安装包 `Stone_Setup.exe` | — | 见 `TEST_REPORT.md` |

裁剪掉的主要文件：`opengl32sw.dll` 19.68 MB、`Qt6Quick.dll` 6.41 MB、
`libcrypto-3-x64.dll` 5.54 MB、`Qt6Qml.dll` 5.12 MB、`Qt6Pdf.dll` 4.41 MB、
`Qt6OpenGL.dll` 1.90 MB、`Qt6Network.dll` 1.67 MB、97 个语言包 6.65 MB、
图片格式插件 2.30 MB、`qdirect2d.dll` 1.03 MB、`libssl-3-x64.dll` 0.98 MB、
`Qt6QmlModels.dll` 0.97 MB、其余小插件约 1.5 MB。

## 六、关于 20 MB 目标

**20 MB 可以作为「安装包」的量级，但无法作为「安装后实际占用」的量级。**
两者不能混为一谈：

- 安装后实际占用 **53.7 MB**。其中真正必需的运行时是
  `Qt6Core` 10.02 + `Qt6Gui` 9.34 + `Qt6Widgets` 6.19 + 三个 PySide6 `.pyd` 11.80 +
  `python313.dll` 5.86 + `base_library.zip` 1.34 + 75 帧贴图 1.24 + 其余约 8 MB。
  这些是 Qt6 + CPython 的最小可运行集合，删任何一项都会导致程序无法启动或动画退化为矢量绘制。
- 安装包用 Inno Setup 的 LZMA2 + 固实压缩，体积见 `TEST_REPORT.md` 实测值；
  它是压缩后的传输体积，解压后仍是 53.7 MB。
- **未使用 UPX**：UPX 能把 DLL 再压 40%~50%，但会让冷启动变慢（每次启动都要解压），
  且极易触发杀毒软件误报（Qt DLL 被 UPX 打包后特征明显）。稳定性优先，因此保持 `upx=False`。

## 七、未做的优化及原因

| 项 | 原因 |
| --- | --- |
| 重新压缩 75 帧 PNG | 已是 1.24 MB，占优化后总体积 2.3%；重新压缩收益 <0.2 MB，却要重新生成并重跑素材校验，且有损失透明度的风险 |
| 删除 `docs/`（说明书 + 截图） | 0.28 MB，属于交付要求的中文说明书 |
| 改用 Nuitka / 精简 Qt 子集 | 等于重写打包链，风险远大于收益，违反「不重新开发」原则 |
| 合并两个 `MSVCP140.dll` | 两者内容哈希不同（不同版本），合并有加载失败风险 |
