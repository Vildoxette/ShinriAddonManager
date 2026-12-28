"""Prendre des ressources dans un addon du Workshop, ou dans un dossier au format de Garry's Mod (« materials », « models »,
« sound »).

Sans ressource choisie : la liste de tout ce que cet addon remplace dans le jeu, à cocher. Avec une ressource : les images, les
sons ou les modèles 3D de l'addon, pour en choisir un.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QStackedWidget, QVBoxLayout, QWidget,
)

from ..core.content import Content, FolderContent
from ..core.drawing import picture_of
from ..core.errors import SamError
from ..core.game_files import GameFiles
from ..core.library import Holds
from ..core.replacements import Origin
from ..core.reporter import CancelToken, Reporter
from ..core.resource_builder import Fit, ResourceSource
from ..core.resources import MODEL_SUFFIX, Resource, ResourceIndex, is_model, is_picture, is_sound, is_thing, plain
from ..core.sounds import Sound
from ..core.things import reader
from ..core.workshop_addon import OpenedAddon
from ..i18n import tr
from .context import AppContext
from .game import GameWatcher
from .pictures import PictureView, Shown
from .player import SoundPlayer
from .replace_widgets import AddonLink, JobBar
from .resource_jobs import ResourceDraft, _load
from .resource_list import icon_of
from .theme import COLORS, picture_icon
from .widgets import Banner, hint_label, make_button, section_label, set_tip, text_label
from .workers import Job, LatestTask

log = logging.getLogger("sam.gui")

PATH = Qt.ItemDataRole.UserRole
_DRAWN = 46  # côté du dessin d'un modèle, dans la liste
_MOST_DRAWN = 200  # au-delà, seul le modèle choisi est dessiné
_ROOTS = ("materials", "models", "sound", "particles", "resource")
_MOVES = ("_anm.mdl", "_animations.mdl", "_postures.mdl", "_gestures.mdl")  # modèles sans rien à montrer


def game_root(folder: Path) -> Path | None:
    """Dossier qui contient « materials », « models » ou « sound » : celui-ci, ou l'un de ses sous-dossiers proches."""
    level = [folder]
    for _depth in range(3):
        for candidate in level:
            if any((candidate / name).is_dir() for name in _ROOTS):
                return candidate
        try:
            level = [child for parent in level for child in sorted(parent.iterdir()) if child.is_dir() and not child.is_symlink()][:200]
        except OSError:
            return None
    return None


def preview_job(content: Content, path: str, game: GameFiles, extra: tuple[Content, ...] = ()) -> Job:
    def job(_reporter: Reporter, _cancel: CancelToken) -> Shown | Sound | None:
        try:
            return _load(content, path, game, extra)
        except (SamError, OSError, KeyError) as exc:
            log.info("Aperçu impossible : %s (%s)", path, exc)
            return None

    return job


def models_job(content: Content, paths: list[str], game: GameFiles, extra: tuple[Content, ...]) -> Job:
    """Petit dessin de chacun de ces modèles, envoyé dès qu'il est prêt."""
    def job(reporter: Reporter, cancel: CancelToken) -> None:
        read = reader([content, *extra], game)
        for path in paths:
            if cancel.cancelled:
                return
            try:
                reporter.item(path, "thumb", "", {"image": picture_of(path, read, 2 * _DRAWN)[0]})
            except (SamError, OSError, KeyError) as exc:
                log.debug("Dessin impossible : %s (%s)", path, exc)

    return job


def _wanted(resource: Resource | None) -> Holds | None:
    """Ce que l'on cherche dans un addon pour remplacer cette ressource."""
    if resource is None:
        return None
    return Holds.SOUNDS if resource.sound else Holds.THINGS if is_model(resource.path) else Holds.PICTURES


class ImportDialog(QDialog):
    """``drafts`` : remplacements choisis, une fois la fenêtre validée."""

    def __init__(
        self, ctx: AppContext, game: GameWatcher, index: ResourceIndex, resource: Resource | None, taken: set[str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.drafts: dict[str, ResourceDraft] = {}
        self._index, self._resource, self._taken = index, resource, taken
        self._content: Content | None = None
        self._extra: tuple[Content, ...] = ()  # addons dont celui-ci a besoin
        self._origin = Origin("")
        self._player = SoundPlayer(self)
        self._reader = LatestTask(ctx, self)
        self._reader.done.connect(self._on_preview)
        self._artist = LatestTask(ctx, self)
        self._artist.item.connect(self._on_drawn)
        self.setWindowTitle(tr("Importer un addon ou un dossier") if resource is None else tr("Remplacer « {0} »", resource.title))
        self.resize(940, 660)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)
        self.bar = JobBar(ctx)
        self.link = AddonLink(ctx, game, self.bar, tr("Lien de l'addon sur le Steam Workshop"), _wanted(resource))
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(self.link, 1)
        self.folder = make_button(tr("Choisir un dossier"), tooltip=tr("Dossier qui contient « materials », « models » ou « sound »"))
        row.addWidget(self.folder, 0, Qt.AlignmentFlag.AlignBottom)
        root.addLayout(row)
        root.addWidget(self.bar)
        self.banner = Banner()
        root.addWidget(self.banner)
        self.body = QWidget()
        body = QHBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(18)
        left = QVBoxLayout()
        self.headline = text_label("", "headline")
        left.addWidget(self.headline)
        self.search = QLineEdit()
        set_tip(self.search, tr("Tapez une partie du nom du fichier"))
        self.search.setPlaceholderText(tr("Chercher…"))
        self.search.setClearButtonEnabled(True)
        left.addWidget(self.search)
        self.list = QListWidget()
        left.addWidget(self.list, 1)
        picks = QHBoxLayout()
        self.every = make_button(tr("Tout cocher"), "link", tooltip=tr("Prendre tous les fichiers de la liste"))
        self.none = make_button(tr("Tout décocher"), "link", tooltip=tr("Repartir de zéro, pour ne cocher que ce que vous voulez"))
        picks.addWidget(self.every)
        picks.addWidget(self.none)
        picks.addStretch(1)
        left.addLayout(picks)
        body.addLayout(left, 1)
        right = QVBoxLayout()
        right.addWidget(section_label(tr("Aperçu")))
        self.preview = QStackedWidget()
        self.picture = PictureView(280, 280)
        self.play = make_button(tr("▶  Écouter"), tooltip=tr("Écouter le son sélectionné avant de le choisir"))
        self.play.setEnabled(False)
        host = QWidget()
        column = QVBoxLayout(host)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.play)
        column.addStretch(1)
        self.preview.addWidget(self.picture)
        self.preview.addWidget(host)
        self.preview.setFixedWidth(284)
        right.addWidget(self.preview)
        self.target = hint_label("")
        self.target.setFixedWidth(280)
        right.addWidget(self.target)
        right.addStretch(1)
        body.addLayout(right)
        self.body.hide()
        root.addWidget(self.body, 1)
        self._spring = QWidget()
        root.addWidget(self._spring, 1)
        foot = QHBoxLayout()
        foot.addStretch(1)
        cancel = make_button(tr("Annuler"), tooltip=tr("Fermer sans rien changer"))
        self.ok = make_button(tr("Préparer le remplacement"), "primary", tooltip=tr("Mettre ces fichiers en attente. Vous les appliquerez ensuite, tous ensemble."))
        self.ok.setEnabled(False)
        foot.addWidget(cancel)
        foot.addWidget(self.ok)
        root.addLayout(foot)
        for button in (cancel, self.ok, self.every, self.none, self.folder, self.play, self.link.button):
            button.setAutoDefault(False)

        self.link.opened.connect(self._on_opened)
        self.folder.clicked.connect(self._choose_folder)
        self.search.textChanged.connect(self._filter)
        self.list.currentItemChanged.connect(lambda item, _old: self._on_item(item))
        self.list.itemChanged.connect(lambda _item: self._refresh())
        self.every.clicked.connect(lambda: self._check(True))
        self.none.clicked.connect(lambda: self._check(False))
        self.play.clicked.connect(self._on_play)
        self._player.changed.connect(self._show_playing)
        self._sound: Sound | None = None
        cancel.clicked.connect(self.reject)
        self.ok.clicked.connect(self._on_ok)
        self.finished.connect(lambda _r: self._close())

    def _close(self) -> None:
        self._player.stop()
        self._artist.cancel()

    def _on_drawn(self, path: str, _kind: str, info: dict) -> None:
        item = next((item for item in self._items() if item.data(PATH) == path), None)
        if item is not None:
            icon, drawn = QIcon(), QPixmap.fromImage(info["image"])
            for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected):  # Qt teinterait celui de la ligne choisie
                icon.addPixmap(drawn, mode)
            item.setIcon(icon)

    def _show_playing(self) -> None:
        self.play.setText(tr("■  Arrêter") if self._player.key else tr("▶  Écouter"))

    # ------------------------------------------------------------------ source

    def _on_opened(self, addon: OpenedAddon) -> None:
        self.show_content(addon.content, Origin(addon.title, addon.workshop_id), tuple(addon.extra))

    def _choose_folder(self) -> None:
        name = QFileDialog.getExistingDirectory(self, tr("Dossier qui contient « materials », « models » ou « sound »"))
        if name:
            self.open_folder(Path(name))

    def open_folder(self, folder: Path) -> None:
        root = game_root(folder)
        try:
            if root is None:
                raise SamError(tr("Ce dossier ne contient ni « materials », ni « models », ni « sound »."))
            content = FolderContent(root, folder.name)
        except (SamError, OSError) as exc:
            self.banner.show_message("err", str(exc))
            return
        self.show_content(content, Origin(folder.name, "", str(folder)))

    def show_content(self, content: Content, origin: Origin, extra: tuple[Content, ...] = ()) -> None:
        self.banner.hide()
        self._content, self._origin, self._extra = content, origin, extra
        self.list.blockSignals(True)
        self.list.clear()
        for path, title, note in self._rows(content):
            item = QListWidgetItem(picture_icon(icon_of(Resource.of(path).kind), COLORS["dim"], 18), f"{title}\n{note}")
            item.setData(PATH, path)
            item.setToolTip(path)
            if self._resource is None:
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked if path in self._taken else Qt.CheckState.Checked)
            self.list.addItem(item)
        self.list.blockSignals(False)
        count = self.list.count()
        if self._resource is None:
            self.headline.setText(tr("« {0} » remplace {1} ressource{2} du jeu", origin.label, count, 's' if count > 1 else ''))
        else:
            self.headline.setText(tr("« {0} » : {1} fichier{2} possible{2}", origin.label, count, 's' if count > 1 else ''))
        for button in (self.every, self.none):
            button.setVisible(self._resource is None)
        shapes = [item.data(PATH) for item in self._items() if is_model(item.data(PATH))][:_MOST_DRAWN]
        self.list.setIconSize(QSize(_DRAWN, _DRAWN) if shapes else QSize(18, 18))
        if shapes:
            self._artist.request(models_job(content, shapes, self._index.game, extra))
        self.body.setVisible(bool(count))
        self._spring.setVisible(not count)
        if count:
            self.list.setCurrentRow(0)
        else:
            self.banner.show_message(
                "warn", tr("« {0} » ne remplace aucune ressource du jeu.", origin.label) if self._resource is None
                else tr("« {0} » ne contient aucun fichier utilisable ici.", origin.label),
            )
        self._refresh()

    def _rows(self, content: Content) -> list[tuple[str, str, str]]:
        """(chemin, titre, précision), dans l'ordre d'affichage."""
        if self._resource is None:
            found = [self._index.get(path) for path in content.names()]
            rows = sorted((r for r in found if r is not None), key=lambda r: (r.kind.label, r.place, r.title, r.path))
            return [(
                r.path, r.title, f"{r.kind.label} · {r.place}" + (tr(" · remplacera votre réglage actuel") if r.path in self._taken else ""),
            ) for r in rows]
        if self._resource.solid:
            return self._models(content)
        same = is_sound if self._resource.sound else is_picture if self._resource.picture else lambda p: p.endswith(self._resource.suffix)
        paths = sorted((p for p in content.names() if same(p)), key=lambda p: (p != self._resource.path, p))
        return [(p, p.rsplit("/", 1)[-1], tr("Prévu pour cette ressource") if p == self._resource.path else p.rpartition("/")[0]) for p in paths]

    def _models(self, content: Content) -> list[tuple[str, str, str]]:
        """Modèles 3D complets : d'abord celui prévu pour cet objet, puis les objets, puis les personnages."""
        assert self._resource is not None
        target = self._resource.path
        paths = [p for p in content.names() if is_model(p) and not p.endswith(_MOVES) and p.removesuffix(MODEL_SUFFIX) + ".vvd" in content]
        paths.sort(key=lambda p: (p != target, not is_thing(p), p))
        return [(
            p, Resource.of(p).title,
            tr("Prévu pour cet objet") if p == target else p.rpartition("/")[0].removeprefix("models/"),
        ) for p in paths]

    # ------------------------------------------------------------------ choix

    def _items(self) -> list[QListWidgetItem]:
        return [self.list.item(row) for row in range(self.list.count())]

    def _filter(self, text: str) -> None:
        words = plain(text).split()
        for item in self._items():
            item.setHidden(not all(word in plain(f"{item.text()} {item.data(PATH)}") for word in words))

    def _check(self, on: bool) -> None:
        """Seulement les lignes visibles : la recherche sert aussi à cocher tout un groupe."""
        self.list.blockSignals(True)
        for item in self._items():
            if not item.isHidden():
                item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.list.blockSignals(False)
        self._refresh()

    @property
    def chosen(self) -> list[str]:
        if self._resource is not None:
            item = self.list.currentItem()
            return [item.data(PATH)] if item is not None and not item.isHidden() else []
        return [item.data(PATH) for item in self._items() if item.checkState() == Qt.CheckState.Checked]

    def _refresh(self) -> None:
        count = len(self.chosen)
        self.ok.setEnabled(bool(count))
        self.ok.setText(tr("Préparer le remplacement") if count <= 1 else tr("Préparer les {0} remplacements", count))

    def _on_item(self, item: QListWidgetItem | None) -> None:
        self._player.stop()
        self._sound = None
        self.play.setEnabled(False)
        self.picture.set_picture(None)
        self._refresh()
        if item is None or self._content is None:
            return
        path = item.data(PATH)
        self.preview.setCurrentIndex(1 if is_sound(path) else 0)
        self.target.setText(path)
        self._reader.request(preview_job(self._content, path, self._index.game, self._extra))

    def _on_preview(self, found: Shown | Sound | None) -> None:
        if isinstance(found, Sound):
            self._sound = found
            self.play.setEnabled(True)
        else:
            self.picture.set_picture(found)

    def _on_play(self) -> None:
        if self._player.key:
            self._player.stop()
        elif self._sound is not None:
            self._player.play(tr("aperçu"), self._sound)

    def _on_ok(self) -> None:
        assert self._content is not None
        for path in self.chosen:
            target = self._resource.path if self._resource is not None else path
            origin = Origin(self._origin.label, self._origin.workshop_id, path if self._origin.workshop_id else f"{self._origin.detail}/{path}")
            source = ResourceSource((self._content, path), origin, self._extra)
            fit = Fit.AS_IS if path == target or not (is_picture(target) or is_sound(target)) else Fit.AUTO
            self.drafts[target] = ResourceDraft(self._origin.label, source, fit, level=path != target)
        self.accept()
