@echo off
setlocal
set "PY=python"
if exist "%~dp0runtime\python.exe" set "PY=%~dp0runtime\python.exe"
"%PY%" -I -B "%~dp0native\setup.py" "%~dp0extension"
if errorlevel 1 goto failed
where aria2c.exe >nul 2>&1 && goto ready
if exist "%LOCALAPPDATA%\Microsoft\WinGet\Packages\aria2.aria2_*" goto ready
echo Shuttle needs aria2c for parallel downloads.
choice /M "Install aria2 with WinGet now (requires Internet)"
if errorlevel 2 goto ready
winget install --id aria2.aria2 --exact --source winget
if errorlevel 1 goto failed
:ready
echo Open edge://extensions or chrome://extensions and load or reload:
echo "%~dp0extension"
pause
exit /b 0
:failed
echo Setup failed. See README.md for requirements.
pause
exit /b 1
