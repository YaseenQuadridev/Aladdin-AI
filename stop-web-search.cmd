@echo off
rem Turns web search off, by stopping SearXNG.
setlocal DisableDelayedExpansion
if not defined ALADDIN_SEARXNG set "ALADDIN_SEARXNG=D:\SearXNG"
rem Only a full path on a drive counts, as in src\aladdin\places.py.
set "ALADDIN_PLACE=%ALADDIN_SEARXNG:~1,2%"
if not "%ALADDIN_PLACE:/=\%"==":\" set "ALADDIN_SEARXNG=D:\SearXNG"
if not exist "%ALADDIN_SEARXNG%\searxng\" goto missing
call "%ALADDIN_SEARXNG%\stop.bat"
exit /b %errorlevel%

:missing
echo SearXNG is not installed, so web search is off.
pause
exit /b 0
