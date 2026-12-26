@echo off
setlocal
cd /d "%~dp0"
echo ===== Shinri Addon Manager : compilation de l'executable Windows =====
echo Pour publier une mise a jour, utilisez plutot preparer_version.bat.
echo.
echo Usage : build_exe.bat [onedir] [test]
echo   onedir : produit un dossier (demarrage plus rapide, moins de faux positifs antivirus)
echo   test   : lance d'abord les tests automatiques et s'arrete s'ils echouent
echo.

call tools\trouver_python.bat || exit /b 1

if not exist ".venv\Scripts\python.exe" (
    echo Creation de l'environnement virtuel...
    %PY% -m venv .venv || exit /b 1
)
call ".venv\Scripts\activate.bat"

python -m pip install --upgrade pip || exit /b 1
python -m pip install -r requirements-dev.txt || exit /b 1

set "RUN_TESTS="
set "SAM_ONEDIR="
for %%A in (%*) do (
    if /i "%%A"=="test" set "RUN_TESTS=1"
    if /i "%%A"=="onedir" set "SAM_ONEDIR=1"
)

if defined RUN_TESTS (
    echo.
    echo ----- Tests automatiques -----
    python -m pytest -q || (echo Les tests ont echoue : compilation annulee. & exit /b 1)
)

echo.
echo ----- Compilation ^(PyInstaller^) -----
pyinstaller --noconfirm --clean ShinriAddonManager.spec || exit /b 1

echo.
if defined SAM_ONEDIR (
    echo Termine : dist\ShinriAddonManager\ShinriAddonManager.exe ^(distribuez tout le dossier, par exemple en .zip^)
) else (
    echo Termine : dist\ShinriAddonManager.exe ^(fichier unique a distribuer^)
)
endlocal
