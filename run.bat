@echo off
chcp 65001 >nul
rem ==========================================================
rem  Stone 桌面宠物 —— 一键启动脚本
rem  首次运行会自动安装依赖；已安装则直接启动。
rem ==========================================================
setlocal
cd /d "%~dp0"

rem ---- 1. 找 Python ----
set "PY="
where python >nul 2>nul && set "PY=python"
if "%PY%"=="" (
    where py >nul 2>nul && set "PY=py -3"
)
if "%PY%"=="" (
    echo [错误] 没有找到 Python。请先安装 Python 3.11 或更高版本，
    echo        并在安装时勾选 "Add Python to PATH"。
    echo        下载地址：https://www.python.org/downloads/
    pause
    exit /b 1
)

rem ---- 2. 检查依赖 ----
%PY% -c "import PySide6" >nul 2>nul
if errorlevel 1 (
    echo [提示] 首次运行，正在安装依赖 PySide6 ...
    %PY% -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [错误] 依赖安装失败。可以尝试使用国内镜像：
        echo        %PY% -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
        pause
        exit /b 1
    )
)

rem ---- 3. 启动（优先用 pythonw，避免弹出黑窗口）----
if exist "%~dp0dist\Stone\Stone.exe" (
    echo [提示] 检测到已打包的可执行文件，正在启动 dist\Stone\Stone.exe
    start "" "%~dp0dist\Stone\Stone.exe"
    exit /b 0
)

where pythonw >nul 2>nul
if not errorlevel 1 (
    start "" pythonw "%~dp0main.py"
) else (
    start "" %PY% "%~dp0main.py"
)
exit /b 0
