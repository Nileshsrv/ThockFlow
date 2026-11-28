@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    python -m venv .venv
    if errorlevel 1 (
        echo Failed to create virtual environment.
        pause
        exit /b 1
    )
)
echo Installing dependencies...
.venv\Scripts\python.exe -m pip install --upgrade pip >nul
.venv\Scripts\pip.exe install --only-binary=:all: -r requirements.txt
if errorlevel 1 (
    echo Binary wheel install failed, retrying standard install...
    .venv\Scripts\pip.exe install -r requirements.txt
    if errorlevel 1 (
        echo Failed to install dependencies.
        pause
        exit /b 1
    )
)
echo Launching ThockFlow...
start "" .venv\Scripts\pythonw.exe app\main.py
