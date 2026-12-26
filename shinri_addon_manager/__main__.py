"""Permet de lancer l'application avec « python -m shinri_addon_manager »."""

import sys

from .gui.app import main

if __name__ == "__main__":
    sys.exit(main())
