"""Permet de lancer l'application avec « python -m shinri_addon_manager »."""

import sys

from .core.silhouette_worker import run_if_asked

if __name__ == "__main__":
    code = run_if_asked()  # calcul confié à un programme à part (voir core/segmenter.py)
    if code is None:
        from .gui.app import main

        code = main()
    sys.exit(code)
