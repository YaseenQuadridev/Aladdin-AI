@echo off
rem Turns web search on, by starting SearXNG on this computer only (127.0.0.1:8890).
rem Aladdin still shows the words and asks before every search.
setlocal DisableDelayedExpansion
if not defined ALADDIN_SEARXNG set "ALADDIN_SEARXNG=D:\SearXNG"
rem Only a full path on a drive counts, as in src\aladdin\places.py.
set "ALADDIN_PLACE=%ALADDIN_SEARXNG:~1,2%"
if not "%ALADDIN_PLACE:/=\%"==":\" set "ALADDIN_SEARXNG=D:\SearXNG"
if not exist "%ALADDIN_SEARXNG%\searxng\" goto missing
call "%ALADDIN_SEARXNG%\start.bat"
exit /b %errorlevel%

:missing
echo SearXNG is not installed yet. It belongs in "%ALADDIN_SEARXNG%".
pause
exit /b 1
