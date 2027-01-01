@echo off
rem Runs the lint checks, the fixed checks and every test of Aladdin. Changes nothing.
setlocal
cd /d "%~dp0"
"D:\Aladdin-browser-venv\Scripts\python.exe" check.py %*
set "result=%errorlevel%"
echo.
if "%result%"=="0" (echo Everything passed.) else (echo Something needs a look. See the lines marked FAIL or NO RESULT.)
if "%~1"=="" pause
exit /b %result%
