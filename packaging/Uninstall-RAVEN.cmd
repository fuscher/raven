@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "ERRORLEVEL="
if not exist "%~dp0RAVEN.exe" (
    echo Place this script beside RAVEN.exe before running it.
    pause
    exit /b 1
)
"%~dp0RAVEN.exe" --uninstall
if not "%errorlevel%"=="42" exit /b %errorlevel%
del /q "%~dp0RAVEN.exe"
if exist "%~dp0RAVEN.exe" (
    echo Could not remove RAVEN.exe. Close it and retry.
    pause
    exit /b 1
)
exit /b 0
