@echo off
rem Double-cliquez pour preparer une nouvelle version a publier. Voir PUBLIER.md.
setlocal
cd /d "%~dp0"
if not exist "tools\preparer_version.py" (
    echo Extrayez d'abord tout le contenu du fichier .zip dans un dossier.
    pause
    exit /b 1
)
call tools\trouver_python.bat
if errorlevel 1 (
    pause
    exit /b 1
)
%PY% tools\preparer_version.py %*
set "RESULT=%errorlevel%"
echo.
pause
exit /b %RESULT%
