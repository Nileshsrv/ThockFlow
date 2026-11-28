@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 (
        echo Failed to create virtual environment.
        pause
        exit /b 1
    )
)
.venv\Scripts\python.exe -m pip install --upgrade pip >nul
.venv\Scripts\pip.exe install -r requirements-dev.txt
if errorlevel 1 (
    echo Failed to install build dependencies.
    pause
    exit /b 1
)
.venv\Scripts\pyinstaller.exe --noconfirm --clean ThockFlow.spec
if errorlevel 1 (
    echo PyInstaller build failed.
    pause
    exit /b 1
)
echo.
echo One-file EXE:   dist\ThockFlow.exe
echo One-folder dir: dist\ThockFlow-Portable\
pause
