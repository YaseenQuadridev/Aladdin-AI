@echo off
rem Adds Aladdin to the Start menu and to the list of installed apps, for this user only.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
