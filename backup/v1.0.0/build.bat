@echo off
chcp 65001 >nul
rem ==========================================================
rem  Stone 桌面宠物 —— 打包脚本（PyInstaller）
rem  产物：dist\Stone\Stone.exe（免安装，绿色目录）
rem ==========================================================
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 没有找到 Python，无法打包。
    pause
    exit /b 1
)

echo [1/3] 安装打包工具与依赖 ...
python -m pip install pyinstaller -r requirements.txt
if errorlevel 1 (
    echo [错误] 依赖安装失败。
    pause
    exit /b 1
)

echo [2/3] 清理旧的构建产物 ...
if exist build rd /s /q build
if exist dist rd /s /q dist

echo [3/3] 开始打包 ...
python -m PyInstaller Stone.spec --noconfirm
if errorlevel 1 (
    echo [错误] 打包失败。
    pause
    exit /b 1
)

echo.
echo 打包完成：dist\Stone\Stone.exe
echo 提示：把整个 dist\Stone 目录拷给别人即可运行，不要只拷 exe。
pause
exit /b 0
