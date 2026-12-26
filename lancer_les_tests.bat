@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Environnement absent : lancez d'abord build_exe.bat.
    exit /b 1
)
".venv\Scripts\python.exe" -m pytest -q %*
