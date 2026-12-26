"""Point d'entrée : « python main.py » (ou ShinriAddonManager.exe une fois compilé)."""

import sys

from shinri_addon_manager.gui.app import main

if __name__ == "__main__":
    sys.exit(main())
