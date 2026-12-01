@echo off
setlocal
if not exist "%~dp0.venv\Scripts\inknote.exe" (
    echo Inknote is not installed in this bundle. Run setup.ps1 first. 1>&2
    exit /b 2
)
"%~dp0.venv\Scripts\inknote.exe" %*
exit /b %ERRORLEVEL%
