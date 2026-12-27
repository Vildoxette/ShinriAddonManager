"""Point d'entrée : « python main.py » (ou ShinriAddonManager.exe une fois compilé)."""

import sys

from shinri_addon_manager.core.silhouette_worker import run_if_asked

if __name__ == "__main__":
    code = run_if_asked()  # calcul confié à un programme à part (voir core/segmenter.py)
    if code is None:
        from shinri_addon_manager.gui.app import main

        code = main()
    sys.exit(code)
