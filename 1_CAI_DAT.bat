@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================================
echo   CAI DAT LAN DAU - TU DONG HOA AFFILIATE (GOOGLE FLOW)
echo ============================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Dang tao moi truong Python (.venv)...
    python -m venv .venv
    if errorlevel 1 (
        echo [LOI] Khong tim thay Python. Hay cai Python 3.10+ va tick "Add Python to PATH".
        pause
        exit /b 1
    )
)

echo [2/3] Dang cai dat cac thu vien can thiet...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [LOI] Cai thu vien that bai. Kiem tra ket noi mang va thu lai.
    pause
    exit /b 1
)

if not exist ".env" (
    copy /Y ".env.example" ".env" >nul
)

echo.
echo [3/3] Dang mo trinh dang nhap 1 lan (Google API + Google Flow Chrome)...
".venv\Scripts\python.exe" -m src.pipeline --login

echo.
echo ============================================================
echo   HOAN TAT CAI DAT!
echo   - Bam 2B_CHAY_THU_AFF1.bat de chay thu rieng ma AFF_1
echo   - Bam 2_CHAY_NGAY.bat de chay tat ca ma dang "Cho lam"
echo   - Bam 3_BAT_TU_DONG_KHI_MO_MAY.bat de bat may la tu chay
echo ============================================================
pause
