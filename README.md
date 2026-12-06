# Stone 桌面宠物

> 一只可以陪伴你，也能帮你管理日常时间的小石头。住在你的 Windows 桌面上。

![Stone 桌面宠物](docs/hero.png)

它不占任务栏、不抢焦点、不挡你的鼠标；你不理它，它就在屏幕底部自己溜达，
累了就原地发呆，困了就睡着。你想玩它，可以拎起来、戳它、让它跳。
右键菜单里还有计时器、提醒、备忘录和待办事项——到点时它会自己弹气泡告诉你。

| | |
| --- | --- |
| ![八种表情](docs/expressions.png) | ![跳跃形变](docs/jump.png) |

**当前最新稳定版本：V1.4.0**（新增开机自启动 + Windows 安装包；体积 115MB → 53.7MB；512 高清逐帧动画、实用功能、侧边栏设置、U 盘便携版全部保留）

完整使用说明见 **[docs/USER_MANUAL.md](docs/USER_MANUAL.md)**，改动记录见 **[CHANGELOG.md](CHANGELOG.md)**。

## 这是什么

Stone 是一个用 Python + PySide6 写的 Windows 桌面宠物。它不是一张贴在桌面上的 GIF，
而是一个有物理、有状态、有情绪的小家伙：

- **会自己过日子**：在屏幕底部来回溜达，撞到边缘会掉头，走累了就停下发呆，
  冷不丁原地蹦一下，长时间没人理它就会犯困、打呼噜。
- **有重量感**：重力、起跳初速度、地面碰撞、屏幕边界碰撞都是自己算的。
  起跳时身体被拉长，落地时被压扁再弹回来——用的是弹簧阻尼模型，不是简单的缩放动画。
- **有表情**：待机、走路、跳跃、落地、开心、惊讶、困倦、睡觉八种逐帧动画，
  加上待机变体，动作之间自然衔接。
- **能帮你记事**：倒计时（5/10/25/45/60 分钟预设）、提醒、备忘录、待办事项，
  都是独立小窗口，数据存在程序目录里，跟着 U 盘走。
- **可以定制**：右键 → 设置，侧边栏分页改名字、大小、行为、动画速度、功能开关；
  关掉的功能连菜单入口一起消失。
- **不打扰你**：透明背景、无边框、始终置顶、不显示任务栏图标。
  身体以外的区域鼠标完全穿透，窗口不会挡住你点别的东西。
- **很省**：画面静止时自动降帧；512 高清帧按显示尺寸缩放缓存，
  实测待机 0.2%~0.8% CPU。

## V1.3 的高清素材与动画

V1.2 把动画从「参数平滑」升级成逐帧 PNG；V1.3 重制为 **512×512 高清矢量素材**
（75 帧 PNG + 76 个 SVG 源文件），轮廓四周留足安全边距，全部帧通过
「真透明 / 无裁切 / 锚点一致 / 三条纹理线存在 / 轮廓完整连续」五项自动校验。
最关键的设计没变：**帧索引由物理状态驱动，不是定时器机械播放**。

- **Jump**：帧索引由竖直速度直接算出。向上最快 → 拉伸帧；速度归零 → 顶点帧；
  向下越快 → 下落帧。物理算到哪一帧，画面就是哪一帧，不可能错位。
- **Land**：只在物理真正落地后才开始播。压缩深度由落地冲击速度决定，重落地压得更扁。
- **Walk**：播放速度跟随实际水平位移，走得快播得快，停下来动画也停。

实测验证（`python tools/verify_sync.py`）：上升段帧 3→6，顶点帧 6，下落段帧 7→10，
落地帧与物理落地**同一步**，窗口位置 140/140 步与物理完全一致。

帧序列用矢量渲染器作母版重新光栅化到 512（不是把 256 的图插值放大），
并用同一个母版导出 SVG 源文件，所以轮廓、描边、三条内部纹理线、五官位置
在所有帧里天然一致；纹理线画在身体路径内部，跟着形变一起缩放。

| 动作 | 帧数 | 帧率 | 播放方式 | 选帧依据 |
| --- | ---: | ---: | --- | --- |
| Idle | 8 | 8 FPS | 循环 | 时间 |
| Walk | 10 | 14 FPS | 循环 | 时间 × 实际位移 |
| Jump | 12（含 2 蓄力帧） | 18 FPS | 一次性 | **物理：竖直速度** |
| Land | 6 | 20 FPS | 一次性 | **物理：落地冲击** |
| Happy | 8 | 14 FPS | 一次性 | 时间 |
| Surprised | 6 | 16 FPS | 一次性 | 时间 |
| Sleepy | 8 | 6 FPS | 循环 | 时间 |
| Sleep | 8 | 6 FPS | 循环 | 时间 |

待机另有 9 帧变体（眨眼 / 换嘴型 / 歪头 / 换视线），随机触发，避免循环太机械。

V1.0 到 V1.2 的完整改动见 [CHANGELOG.md](CHANGELOG.md)。

## 几个技术上的取舍

- **不用游戏引擎**。物理只有几十行：固定子步积分 + 一个弹簧形变，够用且可预测。
- **核心逻辑零 Qt 依赖**。`core/` 里的物理、行为、状态机、帧动画都是纯 Python，
  能脱离界面跑自动化测试——这也是为什么它敢做 5 分钟随机操作压力测试。
- **点击穿透用窗口遮罩而不是 `WM_NCHITTEST`**。后者在 Qt 下会被覆盖返回值，实测无效。
- **阴影不烘进帧**。阴影必须随离地高度变化，烘进帧里的话石头跳起来阴影会跟着离地。
- **帧资源启动时预加载**。512 帧约 78MB，绘制前释放 QImage 只留 QPixmap；
  老机器可用 `STONE_SPRITE_CACHE_SCALE=0.75` 把缓存降到 384px。
- **用户数据跟着程序走**。配置在 `config/`，提醒 / 备忘录 / 待办在 `data/`，
  都相对 exe 定位，整个目录拷到 U 盘或别的电脑就能用。
- **打包用 onedir 而不是 onefile**。启动更快、内存更省，退出后不留临时文件。

## 快速开始

### 方式 1：下载安装包（推荐长期使用）

到 [Releases](https://github.com/liukexin2/stone-desktop-pet/releases) 下载
`Stone_Setup.exe`（18.29 MiB），双击按向导安装。默认装到 `%LOCALAPPDATA%\Programs\Stone`，
**不需要管理员权限**；桌面 / 开始菜单快捷方式与开机自启动都可以自己勾选（自启动默认关闭）。
卸载在「控制面板 → 应用 → Stone」，卸载时会问你是否保留数据。

### 方式 2：下载便携版（U 盘 / 免安装）

下载 `Stone_Portable.zip`（解压后 53.7MB），解压后进入 `Stone_Portable\`，双击 `Stone.exe` 即可。
目标机器不需要装 Python、不需要联网、不需要管理员权限。
**拷走时请复制整个 `Stone_Portable` 文件夹**，不要只拷 exe。

两种形态共享同一套程序与核心逻辑，只是发行方式不同：安装版固定装在本地，
便携版整个文件夹跟着 U 盘走。

### 方式 3：一键脚本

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

技术栈：Python 3.11+ / PySide6 / QPainter / QTimer / 自研轻量二维物理 / PyInstaller / Inno Setup。

## 开机自启动（V1.4.0 新增，默认关闭）

右键 → 设置 → 基本设置 → 「开机自启动」。当前用户级，**不需要管理员权限**，
不使用 `autorun.inf`，不把程序复制到电脑本地。

- **安装版**：登录 Windows 后自动启动。升级或移动安装目录后，程序启动时会自动修正
  过期的自启动路径，**开关状态不变**。
- **便携版（U 盘）**：登录时自动识别 U 盘里的 Stone 并启动；**登录之后才插 U 盘也会自动启动**。
  引导器扫描所有可移动盘，按「`Stone.exe` + 包内 `manifest.json`」这套目录特征识别，
  **不写死盘符**，盘符变了照样能找到。
- 开关状态**一律读系统实际值**，不缓存，保证与系统一致；写入时固定用 `Stone` 这个值名
  并先清理旧值，**不会产生重复项**。
- 关闭开关会同时删掉自启动项、引导器与配置，并通知常驻引导器自行退出，**不留失效入口**。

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
│   └── settings.json        配置（首次运行自动生成）
├── data/                    用户数据：提醒 / 备忘录 / 待办（已被 .gitignore 排除）
├── core/                    核心逻辑（不依赖 Qt，可单独测试）
│   ├── pet.py               Stone 本体：粘合物理 / 行为 / 动画 / 状态机
│   ├── physics.py           二维物理：重力、碰撞、跳跃、落地压扁、空中拉伸
│   ├── behavior.py          自主行为决策（发呆 / 行走 / 跳跃 / 入睡）
│   ├── state_machine.py     通用有限状态机
│   ├── animation.py         V1.0 参数动画：帧生成的母版 + 资源缺失时的兜底
│   ├── sprite_animation.py  帧动画：帧序列定义、播放控制、物理驱动选帧
│   ├── data_store.py        V1.3 用户数据：原子写入、损坏恢复、备份 / 恢复
│   └── productivity.py      V1.3 倒计时与提醒 / 待办逻辑（单调时钟）
├── ui/                      界面（依赖 PySide6）
│   ├── pet_window.py        桌面窗口：透明、置顶、鼠标交互、主循环
│   ├── renderer.py          QPainter 矢量绘制（母版与兜底）
│   ├── sprite_renderer.py   帧渲染器：预加载 PNG、双层缓存、统一锚点
│   ├── context_menu.py      右键菜单（功能开关决定入口）
│   ├── settings_window.py   V1.3 侧边栏设置窗口（8 页）
│   ├── tool_windows.py      V1.3 计时器 / 提醒 / 备忘录 / 待办独立窗口
│   └── bubble.py            V1.3 提醒气泡与名字标签
├── utils/
│   └── config_manager.py    配置读写、校验、损坏恢复
├── assets/
│   ├── characters/
│   │   ├── stone/           75 帧 512 高清 PNG + manifest.json + svg/ + sheets/
│   │   ├── stone_*.png      V1.0 静态预览图
│   │   └── stone.ico        程序图标
│   └── effects/             特效预览图
├── docs/                    USER_MANUAL.md + 展示图 / 界面截图
├── tools/                   验证与辅助工具
│   ├── build_frames.py      生成 512 高清 PNG 帧与 Sprite Sheet（自带五项校验）
│   ├── export_svg.py        用同一矢量母版导出 SVG 源文件
│   ├── verify_sync.py       验证动画帧与物理位置同步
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
│   ├── test_sprite_animation.py  帧动画：物理同步、播放控制、素材规范
│   ├── test_productivity.py V1.3 数据持久化与计时器（16 项）
│   ├── test_gui.py          Windows GUI 集成测试（真实窗口）
│   └── test_exit.py         进程级启动 / 退出 / 单实例测试
├── backup/v1.0.0/           V1.0 完整备份（代码 + 素材）
├── backup/v1.2.0/           V1.2 动画版完整备份（代码 + 素材）
├── logs/                    运行日志与验证截图（自动生成，已被 .gitignore 排除）
├── pytest.ini               限定测试收集范围为 tests/
├── CHANGELOG.md             V1.0 → V1.3 修改记录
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

**动画系统**：

帧动画由 `core/sprite_animation.py` 的 `SpriteAnimator` 驱动。它把动作分两类处理：

- **物理驱动（Jump / Land）**：帧索引由物理量直接算出，不走定时器。
  Jump 按竖直速度在「上升 → 顶点 → 下落」之间选帧；Land 只在物理落地后播，
  压缩深度由落地冲击速度决定。
- **时间驱动（其余）**：按帧率播。Walk 的播放速度额外乘上实际水平位移，
  走得快播得快，停下来动画也停。Idle 会随机插入眨眼 / 换嘴型 / 歪头 / 换视线。

帧资源在启动时全部预加载（75 帧 512×512，约 78MB），运行期零磁盘读取。
`ui/sprite_renderer.py` 用双层缓存：加载时存 QImage（无 GUI 环境也能用），
首次绘制时转成 QPixmap（实测比 QImage 快 2.1 倍）并缓存；有 GUI 时转换完释放 QImage，
避免两份缓存吃掉 156MB。老机器可设 `STONE_SPRITE_CACHE_SCALE=0.75` 把缓存降到 384px。

V1.0 的 `core/animation.py`（Pose 参数平滑）没有删除，它现在是帧生成的**母版**
和 PNG 资源缺失时的**兜底**——删掉 `assets/characters/stone/` 程序也不会黑屏。

**性能设计**：

- 画面静止时自动降帧（最低到 5 FPS），只在帧或参数变化时才重绘。
- `paintEvent` 只重绘有内容的区域，不重绘整块透明画布。
- 物理用固定子步（最大 1/60 秒），卡顿后也不会穿地。
- 窗口遮罩只在「有没有特效」变化时更新，量化步长放宽到 0.12——
  实测 `setMask` 是跳跃场景最大的开销（占 52% CPU），每帧调用系统接口代价很高。
- 没有任何后台线程，没有常驻的临时对象。

## 七、测试

```bat
pip install pytest
python -m pytest tests -q
```

共 **135 项测试**（V1.0 的 88 项 + 帧动画 31 项 + V1.3 数据 / 计时器 16 项），
全部通过。详见 `TEST_REPORT.md`。

另外有几个「真实环境」验证工具（需要 Windows 桌面）：

```bat
python tools/verify_sync.py         # 动画帧与物理位置是否同步（V1.2 最关键）
python tools/verify_desktop.py      # 透明窗口是否真的透明
python tools/verify_input.py        # 真实鼠标点击 / 拖动 / 穿透
python tools/verify_startup.py      # 真实启动 → 运行 → 关闭
python tools/measure_perf.py        # CPU 与内存实测
```

重新生成帧素材（改了帧定义或 Pose 参数之后）：

```bat
python tools/build_frames.py        # 生成 75 帧 512 PNG + Sprite Sheet，自带五项校验
python tools/export_svg.py          # 用同一矢量母版导出 76 个 SVG 源文件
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

产物在 `dist_v1.3\Stone\`；组装好的便携版在 `release\Stone_Portable\`
（以及 `G:\Stone_Portable\`），可执行文件是 `Stone.exe`（整个目录约 113MB）。
打包好的版本会作为 Release 附件发布，不进 Git 仓库。

打包说明：

- 采用 onedir（目录）模式而不是 onefile（单文件）：启动更快、内存更省、退出后不留临时文件。
- 排除了 WebEngine / QML / 3D / 多媒体等用不到的 Qt 模块，体积更小。
- 不使用 UPX 压缩（会拖慢启动，且容易被杀毒软件误报）。
- **V1.2 的 75 帧 PNG 会打进包**（位于 `_internal\assets\characters\stone\`），
  打包版启动时同样预加载全部帧，运行期零磁盘读取。
  `sheets\`（给人看的精灵表，约 850KB）运行期用不到，不打进包。
- 帧资源查找顺序（`ui/sprite_renderer.py` 的 `default_asset_dir()`）：
  1. 环境变量 `STONE_ASSET_DIR`；
  2. **exe 旁边**的 `assets\characters\stone\`（里面只要有 `manifest.json` 就优先用它，
     可以放自己的一套帧覆盖内置资源，等于换皮肤）；
  3. 包内 `_internal\assets\characters\stone\`；
  4. 开发运行时项目里的 `assets\characters\stone\`。
  任何一级都找不到时会自动退回 V1.0 的矢量绘制，程序照常运行，不会黑屏。


## 九、已知限制

- 面向 Windows 10 / Windows 11。macOS / Linux 上代码能导入，但窗口透明与置顶行为未适配、未测试。
- 多显示器：Stone 会在它所在的那块屏幕上活动；把它拖到另一块屏幕，它会在新屏幕落地。
  更细的跨屏边界处理没有做，屏幕插拔也只写了代码、没有实测。
- 鼠标穿透是通过窗口遮罩实现的：身体、脚下阴影、当前可见的特效（星星 / zzz / 汗滴）
  所在的小块区域会接收鼠标，其余区域完全穿透，不会挡住你点别的东西。
  如果你反而希望整个窗口都接收鼠标，可以在设置里关掉「点击穿透」。
- 参考图里的地面线条和小草没有画：窗口跟着 Stone 一起移动，地面装饰留在原地会显得错位，
  所以用一块随高度变化的阴影代替。
- 性能数据是在测试机（i7 级别，Win10 19045）上实测的，没有在 ThinkPad X240 上跑过。
  老机器上 CPU 占用会更高（按经验 1.5~2.5 倍）；连续跳跃场景在 X240 上可能达到 15~20%。
- **连续跳跃的 CPU 占用比 V1.0 高**（8~9.6% vs 4.68%）：窗口从 252×179 变成 256×256，
  重绘面积增加 45%。这是「连续不停跳」的极端场景，实际使用中跳跃是间歇的
  （自主行为混合场景只有 0~1%，与 V1.0 持平）。
- V1.3 换成 512 高清帧后，QPixmap 缓存约 78MB（V1.2 的 256 帧约 20MB）。
  转换完会释放 QImage，不会两份并存；老机器可用 `STONE_SPRITE_CACHE_SCALE=0.75`。
  **V1.4.0 实测（U 盘便携版）**：空闲 1.21% CPU / 126.5MB，动画播放 2.93% CPU / 126.5MB，
  从 U 盘冷启动 2.68 秒（首次冷启动含 U 盘读取约 8.3 秒）。
- **体积**：V1.4.0 把便携版目录从 115MB 压到 **53.7MB**（打包条目 257 → 129），Windows 安装包
  **18.29 MiB**。注意这两个数字量级不同——安装包 18.29 MiB 是压缩后的下载体积，
  安装后占用是 53.7MB。详见 [docs/SIZE_ANALYSIS.md](docs/SIZE_ANALYSIS.md)。
- **安装包向导界面是英文的**：制作时官方 `jrsoftware.org` 下载源全部返回 404，
  拿不到 `ChineseSimplified.isl` 语言文件；快捷方式与自启动选项的文字是中文。
- **自启动尚未在真实重启登录场景下验证**：已用脚本实测引导器能被 `wscript.exe` 拉起、
  能识别 U 盘、能启动 Stone、不重复启动、`stop.flag` 能让它自退出，
  但没有真的注销 / 重启过一遍。真实 U 盘插拔事件同样只用脚本模拟。
- 帧资源缺失时程序会退回 V1.0 的矢量绘制（不会黑屏），但就没有逐帧动画了。
- 「动画特效」开关控制星星 / 汗滴 / zzz / 腮红，对矢量绘制与特效命中区域生效；
  PNG 帧里烘进的装饰不变（Happy / Sleep 帧上的星星和 zzz 仍会显示）。
- 番茄钟目前复用计时器窗口，没有独立的循环阶段逻辑。
- **便携版尚未在第二台独立 Windows 电脑上验证**：开发机上已完成 17 项实测
  （G 盘启动 / 重启、75 帧加载、配置与备忘录 / 提醒跨重启保留、整个目录复制到
  别处再启动、无 Python 环境启动、运行时 0 网络连接），但不同 Windows 版本的
  运行库差异无法在这里保证。
- U 盘若是 FAT32，某些情况下「打开已存在文件再写入」会失败但删除后新建正常。
  程序用原子替换保存设置与数据，因此不会丢数据；日志会在打不开时把上一次
  归档为 `stone.prev.log` 再新建，属正常现象。详见 `docs/USER_MANUAL.md` 第 15 节。

## 十、许可证

[MIT](LICENSE)。你可以自由使用、修改、分发，包括商用。

## 十一、致谢

Stone 的造型来自一张手绘参考图：白色圆润的扁石头、黑色手绘描边、两颗黑点眼睛、ω 形嘴巴。
本项目把它用代码重新画了出来，并加上了表情、星星、汗滴、腮红这些小装饰。

