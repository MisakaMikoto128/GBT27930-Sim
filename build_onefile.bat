@echo off
:: ============================================================
:: 250kW Motor Controller HMI - Build as single .exe file
:: Output: release\v<version>\MotorController.exe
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
