@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist "runtime\python.exe" (
    echo runtime\python.exe not found. Run from source with: python -B -X utf8 zmk_main.py hub
    pause
    popd
    exit /b 1
)
"runtime\python.exe" -B -X utf8 "zmk_main.py" hub %*
if errorlevel 1 (
    echo Desktop failed. Check the message above.
    pause
)
popd
exit /b
