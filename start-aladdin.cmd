@echo off
rem Starts Aladdin from any folder, or with a double click.
rem It looks for a Python that has the packages from pyproject.toml. It installs nothing.
setlocal
set "PYTHONPATH=%~dp0src"
set "PYTHONUTF8=1"
set "CHECK=import pydantic, yaml, httpx, keyring, rich"

set "PY=D:\Aladdin-browser-venv\Scripts\python.exe"
"%PY%" -c "%CHECK%" >nul 2>nul && goto start
set "PY=%LOCALAPPDATA%\Python\bin\python.exe"
"%PY%" -c "%CHECK%" >nul 2>nul && goto start
set "PY=python"
"%PY%" -c "%CHECK%" >nul 2>nul && goto start

echo No Python with the packages that Aladdin needs was found.
echo The packages are listed in pyproject.toml, under "dependencies".
pause
exit /b 1

:start
"%PY%" -m aladdin %*
if errorlevel 1 pause
