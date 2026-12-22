@echo off
setlocal
set "py=python"
if exist "%~dp0runtime\python.exe" set "py=%~dp0runtime\python.exe"
if exist "%~dp0.venv\Scripts\python.exe" set "py=%~dp0.venv\Scripts\python.exe"
"%py%" -B -X utf8 "%~dp0zims.py" %*
exit /b %errorlevel%
