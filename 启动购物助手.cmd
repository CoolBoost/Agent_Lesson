@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================================
echo   樱町制服馆 · JK 智能购物助手（一键启动）
echo ============================================================

if not exist "shop.db" goto missing_db
if not exist "chroma_db" goto missing_chroma
if not exist "bge-small-zh-v1.5" goto missing_model

rem 1. 按优先级查找可用 Python（优先项目内 .venv，其次 3.12/3.11/3.10/3.13，最后默认 python）
set "PY="
if exist "%~dp0.venv\Scripts\python.exe" (
    set "PY=%~dp0.venv\Scripts\python.exe"
    goto found_py
)

for %%V in (3.12 3.11 3.10 3.13) do (
    py -%%V -c "import sys" >nul 2>nul
    if not errorlevel 1 (
        set "PY=py -%%V"
        goto found_py
    )
)

python -c "import sys" >nul 2>nul
if not errorlevel 1 (
    set "PY=python"
    goto found_py
)

goto missing_py

:found_py
echo [信息] 检测到 Python：%PY%

rem 2. 检查核心依赖；缺失时自动创建 .venv 并安装，免去手动敲命令
%PY% -c "import flask, openai" >nul 2>nul
if not errorlevel 1 goto launch

echo [信息] 首次运行未检测到项目依赖，正在自动创建虚拟环境并安装...
echo        （优先使用清华镜像源，预计 1-3 分钟，请保持联网）

if not exist "%~dp0.venv\Scripts\python.exe" (
    %PY% -m venv "%~dp0.venv"
    if not errorlevel 1 set "PY=%~dp0.venv\Scripts\python.exe"
)

%PY% -m pip install --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple >nul 2>nul
%PY% -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
if errorlevel 1 (
    echo [提示] 清华源安装未完全成功，尝试默认 PyPI 源...
    %PY% -m pip install -r requirements.txt
)

%PY% -c "import flask, openai" >nul 2>nul
if errorlevel 1 (
    echo [提示] 完整依赖安装失败，尝试安装最小核心依赖（flask / openai）以降级模式启动...
    %PY% -m pip install "flask>=3.0" "openai>=1.0" -i https://pypi.tuna.tsinghua.edu.cn/simple
)

%PY% -c "import flask, openai" >nul 2>nul
if errorlevel 1 goto missing_deps

:launch
echo [信息] 正在启动后端（5000）与前端（5001），就绪后将自动打开浏览器...
echo [提示] 如需接入真实 DeepSeek 模型，可另开终端运行：configure_backend.py
echo        不配置 Key 也可直接使用本地演示模式体验全部核心流程。
echo.
%PY% __init__.py
if errorlevel 1 (
    echo.
    echo [错误] 服务异常退出（退出码 %ERRORLEVEL%），请查看上方日志。
    pause
    exit /b %ERRORLEVEL%
)
exit /b 0

:missing_py
echo [错误] 未检测到 Python，请先安装 Python 3.12（64 位）并勾选 Add python.exe to PATH。
echo        下载地址：https://www.python.org/downloads/windows/
pause
exit /b 1

:missing_db
echo [错误] 缺少商品数据库 shop.db，请确认压缩包已完整解压。
pause
exit /b 1

:missing_chroma
echo [错误] 缺少向量库目录 chroma_db，请确认压缩包已完整解压。
pause
exit /b 1

:missing_model
echo [错误] 缺少嵌入模型目录 bge-small-zh-v1.5，请确认压缩包已完整解压。
echo        手动拉取：modelscope download --model BAAI/bge-small-zh-v1.5 --local_dir ./bge-small-zh-v1.5
pause
exit /b 1

:missing_deps
echo [错误] 自动安装依赖失败，请检查网络连接后手动执行：
echo        %PY% -m pip install -r requirements.txt
pause
exit /b 1
