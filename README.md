# Stone 桌面宠物

> 一块会走、会跳、会发呆、会睡觉的小石头，住在你的 Windows 桌面上。

![Stone 桌面宠物](docs/hero.png)

它不占任务栏、不抢焦点、不挡你的鼠标；你不理它，它就在屏幕底部自己溜达，
累了就原地发呆，困了就睡着。你想玩它，可以拎起来、戳它、让它跳。

| | |
| --- | --- |
| ![八种表情](docs/expressions.png) | ![跳跃形变](docs/jump.png) |

## 这是什么

Stone 是一个用 Python + PySide6 写的 Windows 桌面宠物。它不是一张贴在桌面上的 GIF，
而是一个有物理、有状态、有情绪的小家伙：

- **会自己过日子**：在屏幕底部来回溜达，撞到边缘会掉头，走累了就停下发呆，
  冷不丁原地蹦一下，长时间没人理它就会犯困、打呼噜。
- **有重量感**：重力、起跳初速度、地面碰撞、屏幕边界碰撞都是自己算的。
  起跳时身体被拉长，落地时被压扁再弹回来——用的是弹簧阻尼模型，不是简单的缩放动画。
- **有表情**：待机、走路、跳跃、下落、落地、眨眼、开心、惊讶、困倦、睡觉，
  所有表情之间是渐变的，不会突然切换。
- **不打扰你**：透明背景、无边框、始终置顶、不显示任务栏图标。
  身体以外的区域鼠标完全穿透，窗口不会挡住你点别的东西。
- **很省**：纯矢量绘制，没有任何图片素材；画面静止时自动降帧。
  实测待机 0.4%~1.6% CPU、约 50MB 内存。

## 几个技术上的取舍

- **不用游戏引擎**。物理只有几十行：固定子步积分 + 一个弹簧形变，够用且可预测。
- **不用图片素材**。全部用 QPainter 实时画，任意缩放不糊，也省掉了素材加载。
- **核心逻辑零 Qt 依赖**。`core/` 里的物理、行为、状态机都是纯 Python，
  能脱离界面跑自动化测试——这也是为什么它敢做 5 分钟随机操作压力测试。
- **点击穿透用窗口遮罩而不是 `WM_NCHITTEST`**。后者在 Qt 下会被覆盖返回值，实测无效。
- **打包用 onedir 而不是 onefile**。启动更快、内存更省，退出后不留临时文件。

## 快速开始

### 方式 1：下载可执行文件（推荐）

到 [Releases](https://github.com/liukexin2/stone-desktop-pet/releases) 下载
`Stone-v1.0.0-win64.zip`，解压到任意目录，双击 `Stone.exe` 即可。
目标机器不需要装 Python。

### 方式 2：一键脚本

```bat
git clone https://github.com/liukexin2/stone-desktop-pet.git
cd stone-desktop-pet
run.bat
```

首次运行会自动安装依赖，然后启动 Stone。

### 方式 3：手动运行

```bat
pip install -r requirements.txt
python main.py
```

技术栈：Python 3.11+ / PySide6 / QPainter / QTimer / 自研轻量二维物理 / PyInstaller。

## 二、Windows 环境安装教程

1. 安装 Python
   - 打开 <https://www.python.org/downloads/>，下载 Python 3.11 / 3.12 / 3.13（64 位）。
   - 安装时**务必勾选** `Add python.exe to PATH`。
   - 验证：打开命令提示符，输入 `python --version`，应显示 3.11 或更高。

2. 获取项目
   - `git clone https://github.com/liukexin2/stone-desktop-pet.git`，
     或直接下载 ZIP 解压。
   - 把整个文件夹放到任意位置（路径尽量不要含空格和中文，虽然已做兼容）。

3. 安装依赖
   ```bat
   cd Stone
   pip install -r requirements.txt
   ```
   如果下载很慢，用国内镜像：
   ```bat
   pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
   ```

4. 启动
   ```bat
   python main.py
   ```
   或直接双击 `run.bat`。

5. 常见问题
   - 提示找不到 Python：说明安装时没勾选 PATH，重新安装并勾选，或用 `py -3 main.py` 启动。
   - 提示缺少 PySide6：执行 `pip install PySide6`。
   - 看不到 Stone：它默认站在屏幕底部、任务栏上方；被别的窗口盖住时点一下桌面即可看到（窗口始终置顶）。
   - 透明背景变成黑色：这是 Windows 显卡驱动在极老版本下的已知问题，升级显卡驱动即可；本项目已按规范设置了分层窗口属性，正常不会出现。

## 三、怎么玩

| 操作 | 效果 |
| --- | --- |
| 左键按住拖动 | 把 Stone 拎起来，松手后它会带着惯性掉回地面 |
| 左键单击 | 开心一下（笑眼 + 腮红 + 星星） |
| 左键双击 | 跳起来 |
| 右键 | 打开菜单 |

右键菜单：

- 跳跃
- 开心
- 睡觉 / 叫醒
- 暂停自动移动 / 恢复自动移动
- 设置
- 关于 Stone
- 退出程序

Stone 自己会做的事：在屏幕底部左右溜达、撞到屏幕边缘自动掉头、随机停下发呆、
随机原地起跳、偶尔眨眼、长时间没人理它就犯困然后睡着（点它一下就醒）。

## 四、配置

配置文件：`config/settings.json`（首次运行时自动生成）。可以在右键菜单的「设置」里改，
也可以直接编辑这个文件（程序退出时会重写它，所以手改请在程序未运行时进行）。

| 字段 | 含义 | 默认值 |
| --- | --- | --- |
| `pet.width` / `pet.height` | 身体尺寸（像素） | 140 / 100 |
| `pet.walk_speed` | 行走速度（像素/秒） | 90 |
| `pet.jump_speed` | 起跳初速度 | 820 |
| `pet.gravity` | 重力加速度 | 2400 |
| `pet.max_fall_speed` | 下落速度上限 | 2200 |
| `behavior.idle_min` / `idle_max` | 每次发呆时长范围（秒） | 2 / 6 |
| `behavior.walk_min` / `walk_max` | 每次行走时长范围（秒） | 1.5 / 4.5 |
| `behavior.walk_probability` | 每次决策时开始行走的概率 | 0.65 |
| `behavior.jump_probability` | 每次决策时原地起跳的概率 | 0.2 |
| `behavior.auto_sleep` | 长时间不动是否自动入睡 | true |
| `behavior.sleep_after` | 闲置多久后入睡（秒） | 45 |
| `display.fps` | 运动时的动画帧率上限 | 30 |
| `display.show_shadow` | 是否画脚下阴影 | true |
| `display.click_through` | 身体以外的区域是否让鼠标穿透 | true |
| `display.screen` | 所在显示器，-1 表示自动 | -1 |
| `window.x` / `window.y` | 上次退出时的窗口位置（自动保存） | null |

配置损坏、字段缺失、数值越界时，程序会自动回退到默认值（损坏的文件会备份成
`settings.json.broken`），不会崩溃。

## 五、项目结构

```
Stone/
├── main.py                  程序入口：日志、单实例、启动窗口
├── requirements.txt         运行依赖
├── run.bat                  一键启动脚本
├── build.bat                一键打包脚本
├── Stone.spec               PyInstaller 打包配置
├── README.md                本文件
├── TEST_REPORT.md           测试报告
├── config/
│   └── settings.json        配置文件
├── core/                    核心逻辑（不依赖 Qt，可单独测试）
│   ├── pet.py               Stone 本体：粘合物理 / 行为 / 动画 / 状态机
│   ├── physics.py           二维物理：重力、碰撞、跳跃、落地压扁、空中拉伸
│   ├── behavior.py          自主行为决策（发呆 / 行走 / 跳跃 / 入睡）
│   ├── state_machine.py     通用有限状态机
│   └── animation.py         动画：状态 → 绘制参数，带平滑过渡
├── ui/                      界面（依赖 PySide6）
│   ├── pet_window.py        桌面窗口：透明、置顶、鼠标交互、主循环
│   ├── renderer.py          QPainter 矢量绘制 Stone 与特效
│   ├── context_menu.py      右键菜单
│   └── settings_window.py   设置对话框
├── utils/
│   └── config_manager.py    配置读写、校验、损坏恢复
├── assets/
│   ├── characters/          角色预览图与图标（运行时不读取，仅供参考/打包图标）
│   └── effects/             特效预览图
├── docs/                    README 用的展示图（由 make_docs_images.py 生成）
├── tools/                   验证与辅助工具
│   ├── make_docs_images.py  生成 README 展示图（不抓真实桌面，可安全公开）
│   ├── export_assets.py     导出预览图、图标、表情一览图
│   ├── capture_desktop.py   抓取含透明窗口的桌面截图
│   ├── verify_desktop.py    验证透明窗口在真实桌面上是否真的透明
│   ├── verify_input.py      用真实鼠标输入验证点击 / 拖动 / 穿透
│   ├── verify_startup.py    验证真实启动 → 运行 → 关闭流程
│   └── measure_perf.py      实测 CPU 与内存占用
├── tests/                   自动化测试（pytest）
│   ├── test_physics.py      物理系统
│   ├── test_behavior.py     行为决策与状态机
│   ├── test_pet.py          Stone 本体整合（含随机压力测试）
│   ├── test_config.py       配置系统
│   ├── test_gui.py          Windows GUI 集成测试（真实窗口）
│   └── test_exit.py         进程级启动 / 退出 / 单实例测试
├── logs/                    运行日志与验证截图（自动生成，已被 .gitignore 排除）
├── LICENSE                  MIT 许可证
└── CONTRIBUTING.md          贡献指南
```

## 六、架构说明

**分层原则**：`core/` 里全是纯 Python 逻辑，一行 Qt 都不 import，所以物理、行为、状态机
都能脱离界面跑自动化测试；`ui/` 只负责「把状态画出来」和「把输入喂进去」。

**状态机**（`core/state_machine.py` + `core/pet.py`）：

```
IDLE ──决策: 走──▶ WALK ──走够了 / 撞墙──▶ IDLE
  │                  │
  ├──决策: 跳 / 双击──┴──▶ JUMP ──到最高点──▶ FALL ──落地──▶ LAND ──缓冲结束──▶ IDLE
  │
  ├──闲置太久──▶ SLEEP ──点击 / 拖动 / 菜单──▶ IDLE
  │
  ├──单击 / 菜单──▶ INTERACT ──表演结束──▶ IDLE
  └──鼠标按下拖动──▶ DRAG ──松手──▶ FALL / IDLE
```

**动画过渡**：每种动画对应一组目标参数（睁眼程度、笑眼、惊讶、腮红、嘴角、张嘴、
身体倾斜、上下浮动、星星、汗滴、zzz），当前参数用指数平滑逼近目标参数，
所以状态切换是渐变的，不会突然跳变。走路摇晃、呼吸起伏、眨眼这些「程序化动画」
按时间叠加在上面。

**性能设计**：

- 画面静止时自动降帧（最低到 5 FPS），只在参数变化超过阈值时才重绘。
- 物理用固定子步（最大 1/60 秒），卡顿后也不会穿地。
- 窗口遮罩只在形变或特效变化时更新，不每帧调用系统接口。
- 没有任何后台线程，没有常驻的临时对象。

## 七、测试

```bat
pip install pytest
python -m pytest tests -q
```

共 88 项测试，全部通过。详见 `TEST_REPORT.md`。

另外有几个「真实环境」验证工具（需要 Windows 桌面）：

```bat
python tools/verify_desktop.py     # 透明窗口是否真的透明
python tools/verify_input.py       # 真实鼠标点击 / 拖动 / 穿透
python tools/verify_startup.py     # 真实启动 → 运行 → 关闭
python tools/measure_perf.py       # CPU 与内存实测
```

## 八、打包

```bat
build.bat
```

等价于：

```bat
pip install pyinstaller
python -m PyInstaller Stone.spec --noconfirm
```

产物在 `dist\Stone\`，可执行文件是 `dist\Stone\Stone.exe`（整个目录约 113MB）。
打包好的版本会作为 Release 附件发布，不进 Git 仓库。

打包说明：

- 采用 onedir（目录）模式而不是 onefile（单文件）：启动更快、内存更省、退出后不留临时文件。
- 排除了 WebEngine / QML / 3D / 多媒体等用不到的 Qt 模块，体积更小。
- 不使用 UPX 压缩（会拖慢启动，且容易被杀毒软件误报）。

## 九、已知限制

- 面向 Windows 10 / Windows 11。macOS / Linux 上代码能导入，但窗口透明与置顶行为未适配、未测试。
- 多显示器：Stone 会在它所在的那块屏幕上活动；把它拖到另一块屏幕，它会在新屏幕落地。
  更细的跨屏边界处理没有做，屏幕插拔也只写了代码、没有实测。
- 鼠标穿透是通过窗口遮罩实现的：身体、脚下阴影、当前可见的特效（星星 / zzz / 汗滴）
  所在的小块区域会接收鼠标，其余区域完全穿透，不会挡住你点别的东西。
  如果你反而希望整个窗口都接收鼠标，可以在设置里关掉「点击穿透」。
- 参考图里的地面线条和小草没有画：窗口跟着 Stone 一起移动，地面装饰留在原地会显得错位，
  所以用一块随高度变化的阴影代替。
- 性能数据是在测试机（i7 级别，Win10 19045）上实测的，没有在 ThinkPad X240 上跑过，
  老机器上 CPU 占用会更高一些。

## 十、许可证

[MIT](LICENSE)。你可以自由使用、修改、分发，包括商用。

## 十一、致谢

Stone 的造型来自一张手绘参考图：白色圆润的扁石头、黑色手绘描边、两颗黑点眼睛、ω 形嘴巴。
本项目把它用代码重新画了出来，并加上了表情、星星、汗滴、腮红这些小装饰。

