@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" (
    echo .NET Framework 4 csc.exe not found.
    pause
    exit /b 1
)
set "ICON_ARG="
if exist "portable\zmk.ico" set "ICON_ARG=/win32icon:portable\zmk.ico"
"%CSC%" /nologo /codepage:65001 /r:System.Web.Extensions.dll /target:winexe /optimize+ /platform:anycpu %ICON_ARG% /out:ZIM_Maker_Kit.exe portable\launcher.cs portable\control.cs
if errorlevel 1 (
    echo Build failed.
    pause
    exit /b 1
)
echo Built ZIM_Maker_Kit.exe successfully!
popd
