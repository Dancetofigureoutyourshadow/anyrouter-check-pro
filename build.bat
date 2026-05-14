@echo off
setlocal enabledelayedexpansion

set NAME=AnyRouterCheckPro
set VERSION=0.1.0
set PYI=.venv\Scripts\pyinstaller.exe
set ZIP=dist\%NAME%-%VERSION%.zip

if not exist "%PYI%" (
    echo [ERROR] PyInstaller not found: %PYI%
    echo Run: .venv\Scripts\pip install pyinstaller
    exit /b 1
)
if not exist build.spec (
    echo [ERROR] build.spec not found
    exit /b 1
)

echo [1/3] Cleaning old artifacts...
if exist "dist\%NAME%" rmdir /s /q "dist\%NAME%"
if exist build rmdir /s /q build
if exist "%ZIP%" del /q "%ZIP%"

echo [2/3] Running PyInstaller...
"%PYI%" build.spec --noconfirm
if errorlevel 1 (
    echo [ERROR] PyInstaller build failed
    exit /b 1
)

echo [3/3] Compressing to zip...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Compress-Archive -Path 'dist\%NAME%' -DestinationPath '%ZIP%' -Force"
if errorlevel 1 (
    echo [ERROR] Compress-Archive failed
    exit /b 1
)

echo.
echo [OK] Build done.
echo      Folder: dist\%NAME%\
echo      Zip:    %ZIP%
echo.
echo Tip: distribute the zip. Users must extract the whole folder,
echo      keeping AnyRouterCheckPro.exe and _internal\ together.
endlocal
