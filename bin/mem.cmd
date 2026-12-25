@echo off
setlocal DisableDelayedExpansion
set "ERRORLEVEL="
set "SCRIPT=%~dp0mem.py"

py -3 -V >nul 2>&1
if %ERRORLEVEL% equ 0 goto :run_py

python -V >nul 2>&1
if %ERRORLEVEL% equ 0 goto :run_python

python3 -V >nul 2>&1
if %ERRORLEVEL% equ 0 goto :run_python3

echo mem: Python 3 is required on PATH 1>&2
exit /b 2

:run_py
py -3 -I "%SCRIPT%" %*
exit /b %ERRORLEVEL%

:run_python
python -I "%SCRIPT%" %*
exit /b %ERRORLEVEL%

:run_python3
python3 -I "%SCRIPT%" %*
exit /b %ERRORLEVEL%
