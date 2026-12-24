@echo off
setlocal
set "PY=python"
if exist "%~dp0runtime\python.exe" set "PY=%~dp0runtime\python.exe"
"%PY%" -I -B "%~dp0native\setup.py" --remove
pause
