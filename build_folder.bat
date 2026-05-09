@echo off
:: ============================================================
:: 250kW Motor Controller HMI - Build as standalone folder
:: Output: release\v<version>\MotorController_v<version>\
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
