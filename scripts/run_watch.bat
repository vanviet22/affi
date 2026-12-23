@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Chua cai dat moi truong! Hay chay 1_CAI_DAT.bat truoc.
    exit /b 1
)

".venv\Scripts\python.exe" -m src.pipeline --watch
