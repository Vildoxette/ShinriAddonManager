"""Contexte partagé entre les onglets : paramètres, historique, journal unique et verrou d'opération."""

from __future__ import annotations

import copy
import logging
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QTimer, Signal

from ..core.config import Settings, SettingsStore
from ..core.game_files import Catalog
from ..core.steam_pages import Fetch, SteamPages
from ..core.store import InstallStore
from .net import fetch_pages

if TYPE_CHECKING:
    from ..core.segmenter import Segmenter

log = logging.getLogger("sam.gui")


class AppContext(QObject):
    settingsChanged = Signal()
    historyChanged = Signal()
    replacementsChanged = Signal()  # apparence d'un personnage modifiée ou restaurée
    busyChanged = Signal(bool)
    logMessage = Signal(str, str)  # niveau, texte

    def __init__(
        self,
        settings_store: SettingsStore,
        store: InstallStore,
        parent: QObject | None = None,
        *,
        fetch: Fetch | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings_store = settings_store
        self.store = store
        self.settings: Settings = settings_store.load()
        self._busy = False
        self.active_worker = None  # JobWorker en cours (pour la fermeture de la fenêtre)
        self.background: set = set()  # lectures en arrière-plan, sans effet sur « busy »
        self.workers: set = set()  # tous les threads en marche : un thread oublié avant sa fin arrêterait le logiciel
        self.closing = False  # le logiciel se ferme : plus rien ne commence
        self.pages = SteamPages(store.data_dir / "steam_pages.json", fetch or fetch_pages)
        self.catalog: tuple[object, Catalog] | None = None  # personnages et fichiers du jeu, lus par GameWatcher
        self._segmenter: Segmenter | None = None
        self._later = QTimer(self)
        self._later.setSingleShot(True)
        self._later.setInterval(400)
        self._later.timeout.connect(self._save_settings)

    @property
    def data_dir(self) -> Path:
        return self.store.data_dir

    @property
    def previews_dir(self) -> Path:
        """Fichiers Legacy décompressés le temps de regarder un addon."""
        return self.data_dir / "apercus"

    @property
    def segmenter(self) -> "Segmenter":
        """Reconnaît les personnages sur les images à détourer. Chargé à la première image : il amène NumPy avec lui."""
        if self._segmenter is None:
            from ..core.segmenter import Segmenter

            self._segmenter = Segmenter(self.data_dir)
        return self._segmenter

    @property
    def busy(self) -> bool:
        return self._busy

    def begin_job(self) -> bool:
        """Réserve l'exécution : une seule opération longue à la fois (évite les conflits sur le disque)."""
        if self._busy or self.closing:
            return False
        self._busy = True
        self.busyChanged.emit(True)
        return True

    def end_job(self) -> None:
        if self._busy:
            self._busy = False
            self.active_worker = None
            self.busyChanged.emit(False)

    def log(self, level: str, text: str) -> None:
        self.logMessage.emit(level, text)

    def snapshot_settings(self) -> Settings:
        """Copie indépendante, confiée au thread de travail (l'interface peut modifier les originaux)."""
        return copy.deepcopy(self.settings)

    def remember(self, *, soon: bool = False, **preferences: object) -> None:
        """Retient des préférences sans relancer les vérifications liées aux chemins. ``soon`` : pour un curseur qu'on déplace,
        le fichier n'est écrit qu'une fois le geste terminé."""
        for name, value in preferences.items():
            setattr(self.settings, name, value)
        if soon:
            self._later.start()
        else:
            self._save_settings()

    def flush(self) -> None:
        """Écrit ce qui attendait encore (fermeture du logiciel)."""
        if self._later.isActive():
            self._save_settings()

    def _save_settings(self) -> None:
        self._later.stop()
        try:
            self.settings_store.save(self.settings)
        except OSError as exc:  # confort seulement : l'application continue avec le réglage choisi
            log.warning("Préférence non enregistrée : %s", exc)

    def update_settings(self, new_settings: Settings) -> None:
        self.settings = new_settings
        self.settings_store.save(new_settings)
        self.settingsChanged.emit()
