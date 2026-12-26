@echo off
rem Range dans PY un Python qui convient : 3.10 a 3.13, 64 bits. Appele par les autres fichiers .bat.
set "PY="
for %%V in (3.12 3.13 3.11 3.10) do call :essai "py -%%V"
call :essai python
if defined PY exit /b 0
echo.
echo Python 3.12 est introuvable. Les versions 3.14 et suivantes ne conviennent pas encore.
echo Pour l'installer, ouvrez l'Invite de commandes, tapez la ligne suivante, puis relancez ce fichier :
echo.
echo     winget install -e --id Python.Python.3.12
echo.
exit /b 1

:essai
if defined PY exit /b 0
%~1 -c "import sys; sys.exit(not (3, 10) <= sys.version_info[:2] <= (3, 13) or sys.maxsize < 2**32)" >nul 2>nul
if not errorlevel 1 set "PY=%~1"
exit /b 0
