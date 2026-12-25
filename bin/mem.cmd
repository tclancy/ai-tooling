@echo off
setlocal EnableDelayedExpansion
set "SCRIPT=%~dp0mem.py"
py -3 -V >nul 2>&1
if not errorlevel 1 (
  py -3 -I "%SCRIPT%" %*
  exit /b !ERRORLEVEL!
)
python -V >nul 2>&1
if not errorlevel 1 (
  python -I "%SCRIPT%" %*
  exit /b !ERRORLEVEL!
)
python3 -V >nul 2>&1
if not errorlevel 1 (
  python3 -I "%SCRIPT%" %*
  exit /b !ERRORLEVEL!
)
echo mem: Python 3 is required on PATH 1>&2
exit /b 2
