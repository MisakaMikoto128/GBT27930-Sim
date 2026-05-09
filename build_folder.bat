@echo off
:: ============================================================
:: GB/T 27930 Charger Simulator - Build as standalone folder
:: Output: release\v<version>\GBT27930Sim_v<version>\
:: ============================================================
cd /d "%~dp0"
python build.py folder
if errorlevel 1 (
    echo.
    echo [ERROR] Build failed. See output above.
    pause
    exit /b 1
)
pause
