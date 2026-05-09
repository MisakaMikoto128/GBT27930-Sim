@echo off
:: ============================================================
:: GB/T 27930 Charger Simulator - Build as single .exe file
:: Output: release\v<version>\GBT27930Sim.exe
:: ============================================================
cd /d "%~dp0"
python build.py onefile
if errorlevel 1 (
    echo.
    echo [ERROR] Build failed. See output above.
    pause
    exit /b 1
)
pause
