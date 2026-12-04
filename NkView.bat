@echo off
setlocal
cd /d "%~dp0"

where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw run.py %*
    exit /b 0
)

where python >nul 2>&1
if %errorlevel%==0 (
    python run.py %*
    exit /b 0
)

if exist "dist\NkView-Windows\NkView\NkView.exe" (
    start "" "dist\NkView-Windows\NkView\NkView.exe" %*
    exit /b 0
)

echo [NkView] Python 3.9+ was not found in PATH.
pause
exit /b 1
