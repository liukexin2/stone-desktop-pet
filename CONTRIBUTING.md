# 贡献指南

感谢你愿意给 Stone 出点力。这份指南只讲几件实际会用到的事。

## 环境

```bat
git clone https://github.com/liukexin2/stone-desktop-pet.git
cd stone-desktop-pet
pip install -r requirements.txt
pip install pytest
python main.py
```

要求 Windows 10 / 11 + Python 3.11~3.13（64 位）。

## 提交前请跑一遍测试

```bat
python -m pytest tests -q
```

目前 88 项，其中 `tests/test_gui.py` 和 `tests/test_exit.py` 需要真实 Windows 桌面会话，
在无界面环境（CI 容器、远程无桌面会话）里会失败或跳过——这是预期的，不是你的改动导致的。

## 代码约定

- **分层不能破**：`core/` 里不许 `import` 任何 Qt 东西。物理、行为、状态机必须能脱离界面单独测试。
- **注释用中文**，关键逻辑要写「为什么这么做」，不要只复述代码。
- **不要引入新依赖**。运行时只允许 PySide6；测试用 pytest，打包用 PyInstaller。
- **不要每帧调系统接口**。老机器（ThinkPad X240 级别）是明确的目标硬件。
- 新增动画参数请加到 `core/animation.py` 的 `Pose` 里，走平滑过渡，不要在渲染器里写死突变。

## 改完记得同步文档

- 加了新功能 → 更新 `README.md` 的「怎么玩」和「项目结构」。
- 加了新测试 → 更新 `TEST_REPORT.md` 里的项数与覆盖说明。
- 改了配置字段 → 更新 `README.md` 的配置表。

## 报 Bug

请带上：Windows 版本、Python 版本、复现步骤、`logs/stone.log` 里相关的那几行。
如果是透明窗口或鼠标穿透的问题，说明一下系统缩放比例和是否多显示器。

## 关于形象

Stone 的造型（白色扁圆身体、黑色手绘描边、两颗黑点眼睛、ω 形嘴巴）是这个项目的身份，
请不要把它改成别的生物。可以加表情、加装饰，但本体还是一块石头。
