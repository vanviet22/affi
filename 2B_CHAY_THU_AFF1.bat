@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Chua cai dat moi truong! Hay chay 1_CAI_DAT.bat truoc.
    pause
    exit /b 1
)

echo Dang chay thu rieng san pham AFF_1...
".venv\Scripts\python.exe" -m src.pipeline --code AFF_1
echo.
pause
