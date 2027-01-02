"""Image de fond du logiciel : une bannière de Shinri Trial, ou une image du joueur."""

from __future__ import annotations

import logging
import random
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QImage, QPixmap

from ..core.ambience import MENU, NO_BANNER, Banner, banners, known_package, remember_package, source_of
from ..core.content import GmaContent
from ..core.environment import normalize_addons_dir
from ..core.errors import SamError
from ..core.game_files import Catalog, GameFiles
from ..core.reporter import CancelToken, Reporter
from .banner_view import Place, View
from .context import AppContext
from .game import GameWatcher
from .workers import Job, LatestTask

log = logging.getLogger("sam.gui")

STRONGEST = 40  # présence maximale derrière les pages, en pour cent : au-delà, les textes se lisent mal
TILE = (188, 106)  # vignettes, en pixels
_WIDEST, _MOST = 1920, 1920 * 1200  # une bannière, très longue mais basse, garde toute sa finesse
_VIEWS = 200  # cadrages retenus


def of_the_game(path: str) -> bool:
    return path.startswith("materials/")


def _read(path: str, game: GameFiles | None, garrysmod: Path | None, data_dir: Path) -> QImage:
    if not of_the_game(path):
        return QImage(path)
    source = source_of(path, game, garrysmod)
    if source is None and (package := known_package(data_dir, path)) is not None:
        source = GmaContent(package)
    if source is None or path not in source:
        return QImage()
    if isinstance(source, GmaContent):
        remember_package(data_dir, path, source.path)
    return QImage.fromData(source.read(path))


def picture_job(path: str, game: GameFiles | None, garrysmod: Path | None, data_dir: Path) -> Job:
    """Cette image, prête à être affichée ; si elle a disparu, le menu de Shinri Trial."""

    def job(_reporter: Reporter, _cancel: CancelToken) -> tuple[str, QImage]:
        for wanted in dict.fromkeys((path, MENU)):
            try:
                image = _read(wanted, game, garrysmod, data_dir)
            except (SamError, OSError, KeyError) as exc:
                log.info("Image de fond illisible : %s (%s)", wanted, exc)
                continue
            if not image.isNull():
                if image.width() * image.height() > _MOST:
                    image = image.scaledToWidth(min(_WIDEST, image.width()), Qt.TransformationMode.SmoothTransformation)
                return wanted, image
        return "", QImage()

    return job


def tiles_job(found: list[Banner], game: GameFiles | None, garrysmod: Path | None, data_dir: Path) -> Job:
    """Vignettes de la galerie, envoyées une à une. Le signal porte le chemin de l'image."""

    def job(reporter: Reporter, cancel: CancelToken) -> None:
        for banner in found:
            if cancel.cancelled:
                return
            try:
                image = _read(banner.path, game, garrysmod, data_dir)
            except (SamError, OSError, KeyError) as exc:
                log.info("Bannière illisible : %s (%s)", banner.path, exc)
                image = QImage()
            if not image.isNull():
                image = image.scaled(
                    TILE[0] * 2, TILE[1] * 2, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation,
                )
            reporter.item(banner.path, "vignette", "", {"image": image})

    return job


class Scenery(QObject):
    changed = Signal()  # autre image, ou autre présence
    listed = Signal()  # bannières du jeu trouvées

    def __init__(self, ctx: AppContext, game: GameWatcher, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ctx, self._watcher = ctx, game
        self.picture = QPixmap()
        self.banners: list[Banner] = []
        self.shown = ""  # image affichée en ce moment
        self._today = ""  # « Une autre à chaque ouverture » : l'image de cette fois-ci, quand la suivante est déjà enregistrée
        self._reader = LatestTask(ctx, self)
        self._reader.done.connect(self._on_read)
        game.loaded.connect(self._on_game)
        ctx.settingsChanged.connect(self.reload)
        if game.catalog is not None:
            self._on_game(game.catalog)
        else:
            self.reload()

    # ------------------------------------------------------------------ choix du joueur

    @property
    def path(self) -> str:
        """Image choisie, ou NO_BANNER."""
        return self._today or self._ctx.settings.banner or MENU

    @property
    def strength(self) -> int:
        """Présence derrière les pages, de 0 à STRONGEST."""
        return min(STRONGEST, max(0, self._ctx.settings.backdrop))

    @property
    def shuffled(self) -> bool:
        return self._ctx.settings.banner_shuffle

    def choose(self, path: str) -> None:
        self._today = ""
        self._ctx.remember(banner=path)
        self.reload()
        self._draw_next()

    def set_strength(self, strength: int) -> None:
        self._ctx.remember(soon=True, backdrop=strength)
        self.changed.emit()

    def view(self, place: Place) -> View:
        """Cadrage choisi par le joueur pour l'image affichée."""
        return View.read(self._ctx.settings.banner_views.get(f"{place.value}|{self.shown}"))

    def set_views(self, views: dict[Place, View]) -> None:
        kept = dict(self._ctx.settings.banner_views)
        for place, view in views.items():
            key = f"{place.value}|{self.shown}"
            kept.pop(key, None)
            if view != View():
                kept[key] = view.saved()
        self._ctx.remember(banner_views=dict(list(kept.items())[-_VIEWS:]))
        self.changed.emit()

    def set_shuffled(self, on: bool) -> None:
        shown, self._today = self.path, ""
        self._ctx.remember(banner_shuffle=on, banner=shown)  # la case décochée, l'image que l'on voit reste
        self._draw_next()

    def _draw_next(self) -> None:
        """Tire au sort l'image de la prochaine ouverture. Celle d'aujourd'hui reste jusque-là."""
        others = [banner.path for banner in self.banners if banner.path != self.path]
        if not self.shuffled or self._today or not others:
            return
        chosen = random.choice(others)
        if self.game is not None and isinstance(source := self.game.source(chosen), GmaContent):
            remember_package(self._ctx.data_dir, chosen, source.path)
        self._today = self.path
        self._ctx.remember(banner=chosen)

    # ------------------------------------------------------------------ lecture

    @property
    def folder(self) -> Path | None:
        """Dossier « garrysmod » de Shinri Trial."""
        addons = normalize_addons_dir(self._ctx.settings.shinri_addons_dir)
        return addons.parent if addons is not None else None

    @property
    def game(self) -> GameFiles | None:
        return self._watcher.catalog.game if self._watcher.catalog is not None else None

    def look_for_banners(self) -> None:
        """Relit les fichiers du jeu s'ils ont changé."""
        self._watcher.refresh()

    def reload(self) -> None:
        if self.path == NO_BANNER:
            self._reader.cancel()
            self._show("", QPixmap())
        else:
            self._reader.request(picture_job(self.path, self.game, self.folder, self._ctx.data_dir))

    def _on_read(self, found: tuple[str, QImage]) -> None:
        if self.path != NO_BANNER:
            self._show(found[0], QPixmap.fromImage(found[1]))

    def _show(self, path: str, picture: QPixmap) -> None:
        self.shown, self.picture = path, picture
        self.changed.emit()

    def _on_game(self, catalog: Catalog) -> None:
        found = banners(catalog.game, self.folder)
        if found != self.banners:
            self.banners = found
            self.listed.emit()
        if self.shown != self.path and self.path != NO_BANNER:  # pas trouvée tant que les fichiers du jeu n'étaient pas lus
            self.reload()
        self._draw_next()
