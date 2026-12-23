@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Chua cai dat moi truong! Hay chay 1_CAI_DAT.bat truoc.
    pause
    exit /b 1
)

echo Dang quet Google Sheet va xu ly cac san pham dang "Cho lam"...
".venv\Scripts\python.exe" -m src.pipeline --once
echo.
pause
