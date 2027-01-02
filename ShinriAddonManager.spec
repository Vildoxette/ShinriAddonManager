# -*- mode: python ; coding: utf-8 -*-
#
# Spécification PyInstaller de Shinri Addon Manager.
#
#   pyinstaller --noconfirm --clean ShinriAddonManager.spec        -> dist\ShinriAddonManager.exe (fichier unique)
#   (avec la variable d'environnement SAM_ONEDIR=1)                -> dist\ShinriAddonManager\    (dossier, pour l'installateur)
#
# Aucun droit administrateur n'est demandé (pas de « uac_admin »).
import os
import sys

from PyInstaller.utils.hooks import collect_submodules

sys.path.insert(0, SPECPATH)
from shinri_addon_manager.constants import APP_NAME, APP_VERSION

ONEDIR = os.environ.get("SAM_ONEDIR") == "1"
EXE_NAME = "ShinriAddonManager"

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=[],
    datas=[
        *((f"assets/{name}", "assets") for name in (
            "icon.png", "coche.png", "fleche.png", "fleche_haut.png", "personnages.json", "personnages_langues.json", "licences.txt",
            "silhouette.onnx", "titres.ttf", "visages.npz",
        )),
        ("assets/icones/*.png", "assets/icones"),
        ("assets/langues/*.json", "assets/langues"),
    ],
    hiddenimports=[*collect_submodules("shinri_addon_manager"), "srctools._cy_vtf_readwrite", "_cffi_backend"],
    hookspath=[],
    runtime_hooks=[],
    # Modules inutiles ici : pas de Tk, pas de base de données. « ssl » non plus : les pages Steam sont lues par Qt,
    # avec le chiffrement de Windows (greffon qschannelbackend).
    excludes=[
        "tkinter", "pytest", "PIL", "ssl", "_ssl", "_hashlib", "sqlite3", "unittest", "pydoc", "doctest",
        "multiprocessing", "asyncio", "xml", "pkg_resources", "setuptools", "distutils",
        "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtSvg", "PySide6.QtOpenGL",
        # NumPy : seuls le calcul sur les tableaux (images) et celui des fréquences (sons) sont utilisés.
        "numpy.random", "numpy.polynomial", "numpy.f2py", "numpy.testing", "numpy.distutils",
        "numpy.tests", "numpy._pyinstaller",
        # ONNX Runtime : seul le calcul d'un modèle déjà prêt est utilisé.
        "onnxruntime.quantization", "onnxruntime.tools", "onnxruntime.transformers", "onnxruntime.datasets",
        "onnxruntime.backend", "onnx", "google", "flatbuffers", "sympy", "mpmath", "coloredlogs", "humanfriendly", "packaging",
    ],
    noarchive=False,
)

# Qt livre beaucoup de fichiers que l'application n'utilise jamais (rendu 3D logiciel, 60 langues…).
UNUSED_DLLS = ("opengl32sw", "qt6qml", "qt6quick", "qt6svg", "qt6pdf", "qt6opengl", "qt6virtualkeyboard", "d3dcompiler")
USED_PLUGINS = (
    "platforms/qwindows", "platforms/qoffscreen", "platforms/qxcb", "styles/",
    "imageformats/qjpeg", "imageformats/qwebp", "imageformats/qgif",  # images du joueur (PNG et BMP : déjà dans Qt)
    "imageformats/libqjpeg", "imageformats/libqwebp", "imageformats/libqgif",
    "tls/qschannelbackend" if sys.platform == "win32" else "tls/",
)


def is_useful(entry):
    name = entry[0].replace("\\", "/").lower()
    base = name.rsplit("/", 1)[-1]
    if "/translations/" in name:
        return base in ("qtbase_fr.qm", "qtbase_ru.qm")  # l'anglais est la langue de Qt
    if base.removeprefix("lib").startswith(UNUSED_DLLS):
        return False
    if base in ("onnxruntime.dll", "onnxruntime_providers_shared.dll"):
        return False  # pour les programmes en C et les cartes graphiques : le module Python contient déjà tout le calcul
    if "/plugins/" in name:
        return any(part in name for part in USED_PLUGINS)
    return True


a.binaries = [entry for entry in a.binaries if is_useful(entry)]
if sys.platform == "win32":
    # ONNX Runtime a besoin d'une bibliothèque Visual C++ récente, que tous les PC n'ont pas : on lui donne celle de Qt.
    import PySide6

    runtime = {name.lower(): name for name in os.listdir(PySide6.__path__[0]) if name.lower().startswith(("msvcp140", "vcruntime140"))}
    a.binaries = [entry for entry in a.binaries if entry[0].lower() not in runtime]
    a.binaries += [(name, os.path.join(PySide6.__path__[0], name), "BINARY") for name in runtime.values()]
a.datas = [entry for entry in a.datas if is_useful(entry)]
pyz = PYZ(a.pure)

version_info = None
if sys.platform == "win32":
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
    )

    numbers = tuple(int(n) for n in APP_VERSION.split(".")) + (0,)
    version_info = VSVersionInfo(
        ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
        kids=[
            StringFileInfo([
                StringTable("040C04B0", [
                    StringStruct("FileDescription", APP_NAME),
                    StringStruct("ProductName", APP_NAME),
                    StringStruct("FileVersion", APP_VERSION),
                    StringStruct("ProductVersion", APP_VERSION),
                    StringStruct("OriginalFilename", EXE_NAME + ".exe"),
                    StringStruct("Comments", "Outil communautaire non officiel, sans lien avec Valve, Facepunch ou Spike Chunsoft."),
                ])
            ]),
            VarFileInfo([VarStruct("Translation", [0x040C, 1200])]),
        ],
    )

common = dict(
    name=EXE_NAME,
    debug=False,
    strip=False,
    upx=False,  # UPX augmente les faux positifs antivirus
    console=False,  # application graphique : pas de fenêtre noire
    icon="assets/icon.ico",
    version=version_info,
)
if ONEDIR:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, **common)
    coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=EXE_NAME)
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], runtime_tmpdir=None, **common)
