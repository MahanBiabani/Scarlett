@echo off
setlocal
set "PY=%~dp0Scarlett_env\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" "%~dp0backend\plugin_tools\cli.py" %*
