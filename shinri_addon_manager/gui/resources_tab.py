"""« Sons, images et objets » : musiques, voix, sons, textures, images, éléments du HUD et objets 3D, remplacés un par un."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Callable, Iterable

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QImage, QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QLineEdit, QListWidgetItem, QMessageBox, QVBoxLayout, QWidget,
)

from ..core.environment import normalize_addons_dir
from ..core.errors import SamError
from ..core.fair_play import condition
from ..core.images import UnreadableImageError
from ..core.kept_images import FOLDER as IMAGES, KeptImages
from ..core.originals import Original
from ..core.overrides import ResourceChange, named, resource_changes, together
from ..core.pack_engine import shareable
from ..core.placement import Framing, Tweak
from ..core.priority import join_names
from ..core.reserve import Saved, Target
from ..core.resource_builder import Fit, ResourceSource
from ..core.resources import Kind, Resource, ResourceIndex, is_model, is_picture, is_sound
from ..core.sounds import OPENABLE
from ..core.sprite_builder import SpriteSource
from ..i18n import tr
from .context import AppContext
from .cutout_dialog import CutoutDialog
from .framing_dialog import FramingDialog
from .game import GameWatcher
from .navigation import Guide, page_header
from .originals import OriginalSaver
from .packs import resource_key
from .photos import MAX_FILE, Photo
from .player import SoundPlayer
from .replace_jobs import Workshop
from .replace_widgets import SEE_IN_GAME, JobBar, Recap, versions_text
from .resource_details import ResourceDetails
from .resource_import import ImportDialog
from .resource_jobs import (
    Look, Rendered, ResourceDraft, apply_job, bench_job, file_source, look_job, loops_job, plan_job, recover_resource_job, recover_thing_job,
    reloop_job, render_job, restore_resources_job, stage_job, thumbs_job,
)
from .resource_list import KindList, ResourceView, icon_of
from .sound_editor import SoundEditor
from .switch import Row, SwitchActions
from .theme import COLORS, picture_icon, search_icon, signals
from .widgets import Banner, hint_label, make_button, set_tip
from .workers import LatestTask

KINDS_WIDE, KINDS_NARROW = 238, 48  # colonne des rubriques : avec leur nom, ou leur icône seule
ROOM_FOR_NAMES = 960
PICTURES = ("*.png", "*.jpg", "*.jpeg", "*.webp", "*.bmp", "*.gif", "*.vtf", "*.tga")
_ALL, _MINE = "tout", "miennes"
_KEY, _ICON = Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1  # ce que retient une rubrique : sa clé, son icône
_TILES = {Kind.HUD, Kind.TRIAL, Kind.ITEMS, Kind.PROPS, Kind.MENUS, Kind.EMOTES, Kind.EFFECTS, Kind.TEXTURES, Kind.OTHER}


_MANY = 300  # fichiers : au-delà, on demande avant de tout copier


class ResourcesTab(QWidget):
    requestSettings = Signal()
    pendingChanged = Signal()
    shareRequested = Signal(object)  # ressources à partager : {clé}

    def __init__(self, ctx: AppContext, game: GameWatcher, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx, self._game = ctx, game
        self.index: ResourceIndex | None = None
        self.drafts: dict[str, ResourceDraft] = {}
        self.active: dict[str, ResourceChange] = {}
        self.apart: dict[str, list[Saved]] = {}  # remplacements désactivés
        self._rendered: dict[str, Rendered] = {}
        self._extra: dict[str, Resource] = {}  # ressources ouvertes par le mode avancé
        self._copyable: list[Resource] = []  # images et sons de la liste affichée
        self.player = SoundPlayer(self)
        self._tasks = {name: LatestTask(ctx, self, delay=delay) for name, delay in (("look", 0), ("render", 0), ("thumbs", 0), ("plan", 120), ("listen", 0), ("loops", 0))}
        self._build()
        self._tasks["look"].done.connect(self._on_look)
        self._tasks["render"].done.connect(self._on_rendered)
        self._tasks["thumbs"].item.connect(self._on_thumb)
        self._tasks["plan"].done.connect(self._on_planned)
        self._tasks["listen"].done.connect(self._on_listen)
        self._tasks["loops"].done.connect(self._on_loops)
        game.resourcesReady.connect(self._on_index)
        game.failed.connect(self._on_game_failed)
        ctx.replacementsChanged.connect(self.refresh_active)
        ctx.settingsChanged.connect(self.refresh_active)
        ctx.busyChanged.connect(self._show_details)
        signals.changed.connect(self._on_colors)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        """Sur une petite fenêtre, les rubriques se réduisent à leur icône : la liste reste lisible."""
        super().resizeEvent(event)
        self.kinds.setFixedWidth(KINDS_WIDE if self.width() >= ROOM_FOR_NAMES else KINDS_NARROW)

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 14)
        root.setSpacing(12)
        top = QHBoxLayout()
        header, _note = page_header(
            tr("Sons, images et objets"), tr("Musiques, voix, bruitages, textures, interface et objets 3D du jeu : choisissez, écoutez, remplacez."),
        )
        top.addLayout(header, 1)
        self.btn_import = make_button(tr("Importer un addon ou un dossier"), tooltip=tr("Remplacer d'un coup tout ce qu'un addon change : sons, textures, interface, objets"))
        self.btn_advanced = make_button(tr("Mode avancé"), "flat", tooltip=tr("Pour retrouver un fichier du jeu par son chemin exact"))
        self.btn_advanced.setCheckable(True)
        self.guide = Guide(self.ctx, "ressources", [
            (tr("Trouvez"), tr("Choisissez une rubrique à gauche, ou cherchez par nom. ▶ fait entendre un son.")),
            (tr("Remplacez"), tr("Cliquez sur la ligne, puis choisissez un fichier de votre PC, ou un objet dans un addon.")),
            (tr("Appliquez"), tr("Le bouton du bas met tout en place. Relancez le jeu s'il est ouvert.")),
        ])
        for button in (self.guide.button, self.btn_advanced, self.btn_import):
            top.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(top)
        root.addWidget(self.guide)
        self.banner = Banner()
        root.addWidget(self.banner)
        self.advanced = QWidget()
        line = QHBoxLayout(self.advanced)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        self.path_edit = QLineEdit()
        set_tip(self.path_edit, tr("Chemin exact du fichier, tel que le jeu le connaît"))
        self.path_edit.setPlaceholderText(tr("Chemin du fichier dans le jeu, par exemple : materials/dro/sprites/hud2/notify_gradient.png"))
        self.open_path = make_button(tr("Ouvrir"), tooltip=tr("Montrer ce fichier"))
        line.addWidget(self.path_edit, 1)
        line.addWidget(self.open_path)
        self.advanced.hide()
        root.addWidget(self.advanced)
        body = QHBoxLayout()
        body.setSpacing(14)
        left = QVBoxLayout()
        left.setSpacing(8)
        self.kinds = KindList()
        set_tip(self.kinds, tr("Cliquez sur une rubrique pour ne voir qu'elle"))
        self.kinds.setFixedWidth(KINDS_WIDE)
        self.kinds.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.kinds.setProperty("role", "menu")
        left.addWidget(self.kinds, 1)
        body.addLayout(left)
        middle = QVBoxLayout()
        middle.setSpacing(8)
        self.search = QLineEdit()
        set_tip(self.search, tr("Tapez une partie du nom : « procès », « monokuma », « bouton »…"))
        self.search.setPlaceholderText(tr("Chercher : « temps libre », « arc »…"))
        self.search.setClearButtonEnabled(True)
        search_icon(self.search)
        middle.addWidget(self.search)
        self.view = ResourceView(self.state)
        middle.addWidget(self.view, 1)
        self.count = hint_label("")
        self.btn_originals = make_button(tr("Enregistrer ces originaux…"), "link", tooltip=tr(
            "Copier sur votre PC les images et les sons du jeu affichés dans cette liste, tels qu'ils sont à l'origine"
        ))
        self.btn_originals.hide()
        below = QHBoxLayout()
        below.addWidget(self.count, 1)
        below.addWidget(self.btn_originals)
        middle.addLayout(below)
        body.addLayout(middle, 1)
        self.bar = JobBar(self.ctx)
        self.switches = SwitchActions(self.ctx, self, self.bar)
        self.switches.said.connect(self.banner.show_message)
        self.details = ResourceDetails(self.player, self.switches)
        self.originals = OriginalSaver(self.ctx, self, self.bar, self.banner)
        body.addWidget(self.details)
        root.addLayout(body, 1)
        self.recap = Recap()
        self.recap.hide()
        root.addWidget(self.recap)
        root.addWidget(self.bar)

        self._typing = QTimer(self)
        self._typing.setSingleShot(True)
        self._typing.setInterval(140)
        self._typing.timeout.connect(self._fill)
        self.search.textChanged.connect(lambda _t: self._typing.start())
        self.kinds.currentRowChanged.connect(lambda _r: self._fill())
        self.view.picked.connect(self.open)
        self.view.playRequested.connect(self._listen)
        self.view.imagesWanted.connect(self._want_images)
        self.player.changed.connect(self._show_playing)
        self.btn_import.clicked.connect(lambda: self.import_from(None))
        self.btn_advanced.toggled.connect(self.advanced.setVisible)
        self.open_path.clicked.connect(self._open_typed)
        self.path_edit.returnPressed.connect(self._open_typed)
        self.recap.confirmed.connect(self.apply)
        self.recap.discarded.connect(self.discard)
        details = self.details
        details.fileWanted.connect(self.choose_file)
        details.copyWanted.connect(self.copy_original)
        self.btn_originals.clicked.connect(self.copy_originals)
        details.addonWanted.connect(lambda: self.import_from(self.details.resource))
        details.dropped.connect(lambda paths: self.add_file(Path(paths[0])) if paths else None)
        details.fitChosen.connect(self._on_fit)
        details.adjustWanted.connect(self.adjust)
        details.cutWanted.connect(self.cut)
        details.levelChanged.connect(self._on_level)
        details.sizeChanged.connect(self._on_size)
        details.editWanted.connect(self.edit)
        details.versionToggled.connect(self._on_version)
        details.undoWanted.connect(self.undo)
        details.restoreWanted.connect(lambda: self.restore(self._versions(self.details.resource.path) if self.details.resource else []))
        details.shareWanted.connect(lambda: self._share(self._versions(self.details.resource.path) if self.details.resource else []))

    # ------------------------------------------------------------------ liste

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        if self.index is None:
            self.count.setText(tr("Lecture des fichiers du jeu…"))
        self.refresh_active()
        self._game.need_resources()

    def _addons_dir(self) -> Path | None:
        return normalize_addons_dir(self.ctx.settings.shinri_addons_dir)

    def _on_game_failed(self, message: str) -> None:
        self.banner.show_message("err", message, tr("Ouvrir les paramètres"), self.requestSettings.emit)

    def _on_index(self, index: ResourceIndex) -> None:
        if index is self.index:
            return
        self.index = index
        self.banner.hide()
        if not index.resources:
            self.banner.show_message(
                "warn", tr(
                    "Les fichiers officiels de Shinri Trial n'ont pas été trouvés dans le Workshop de Steam. Lancez le jeu une "
                    "fois pour qu'il les télécharge."
                ),
            )
        self.view.resources.images.clear()
        self._fill_kinds()
        self._fill()
        self._tasks["loops"].request(loops_job(index, self._addons_dir()))

    def _on_loops(self, paths: list[str]) -> None:
        """Des sons remplacés avec une ancienne version du logiciel s'arrêtent alors que l'original tourne en boucle."""
        if paths and not self.banner.isVisibleTo(self):
            self.banner.show_message(
                "warn", tr(
                    "{0} {0|son remplacé ne tourne|sons remplacés ne tournent} pas en boucle comme {0|l'original|les originaux} : {1}.",
                    len(paths), join_names([named(path) for path in paths], limit=3),
                ),
                tr("Remettre la boucle"), lambda: self._reloop(paths), tr("Plus tard"), self.banner.hide,
            )

    def _reloop(self, paths: list[str]) -> None:
        if self.index is None or self.ctx.busy:
            return
        self.player.stop()
        self.banner.hide()

        def done(changes: list[ResourceChange]) -> None:
            self.ctx.replacementsChanged.emit()
            self.banner.show_message(
                "ok", tr("{0} {0|son tourne|sons tournent} de nouveau en boucle. Si Shinri Trial est ouvert, relancez-le.", len(changes)),
                tr("Fermer"), self.banner.hide,
            )

        self.bar.run(reloop_job(Workshop.of(self.ctx), self.index, paths), done, self._on_failed)

    def _on_colors(self) -> None:
        for row in range(self.kinds.count()):  # leurs icônes sont teintées
            item = self.kinds.item(row)
            item.setIcon(picture_icon(item.data(_ICON), COLORS["accent_text"], 16))

    def _fill_kinds(self) -> None:
        assert self.index is not None
        current = self._kind_key()
        self.kinds.blockSignals(True)
        self.kinds.clear()
        for key, label, icon, count in (
            (_ALL, tr("Tout"), "tout", len(self.index.resources)),
            (_MINE, tr("Mes modifications"), "modifications", len(self._mine())),
            *((k.value, k.label, icon_of(k), self.index.counts[k]) for k in Kind),
        ):
            if not count and key not in (_ALL, _MINE):
                continue
            item = QListWidgetItem(picture_icon(icon, COLORS["accent_text"], 16), f"{label}  ({count})")
            item.setData(_KEY, key)
            item.setData(_ICON, icon)
            item.setToolTip(f"{label}  ({count})")
            self.kinds.addItem(item)
            if key == current:
                self.kinds.setCurrentItem(item)
        if self.kinds.currentRow() < 0:
            self.kinds.setCurrentRow(0)
        self.kinds.spread()
        self.kinds.blockSignals(False)

    def _kind_key(self) -> str:
        item = self.kinds.currentItem()
        return item.data(_KEY) if item is not None else _ALL

    def show_kind(self, key: str) -> None:
        for row in range(self.kinds.count()):
            if self.kinds.item(row).data(_KEY) == key:
                self.kinds.setCurrentRow(row)

    def _fill(self) -> None:
        if self.index is None:
            return
        key, text = self._kind_key(), self.search.text()
        kind = next((k for k in Kind if k.value == key), None)
        rows = self.index.find(text, kind)
        if key == _MINE:
            mine = self._mine()
            rows = [r for r in rows if r.path in mine] + [r for r in self._others(mine) if not text or text.lower() in r.path]
        chosen = self.details.resource.path if self.details.resource is not None else ""
        self.view.show_rows(rows, tiles=kind in _TILES, chosen=chosen)
        self._copyable = [row for row in rows if (row.sound or row.picture) and self.index.get(row.path) is not None]
        self.btn_originals.setVisible(bool(self._copyable))
        self.count.setText(
            tr("{0} ressource{1}", len(rows), 's' if len(rows) > 1 else '') if rows
            else tr("Ces fichiers du jeu ne se remplacent pas : cela pourrait donner un avantage sur les autres joueurs.")
            if self.index.refuses(text, kind)
            else tr("Rien ne correspond. Essayez un autre mot, ou le mode avancé si vous connaissez le nom du fichier.")
        )

    def _mine(self) -> set[str]:
        """En place, en attente ou désactivées."""
        return set(self.active) | set(self.drafts) | set(self.apart)

    def _others(self, paths: set[str]) -> list[Resource]:
        """Ressources absentes de la liste : mode avancé, ou retirées du jeu par une mise à jour."""
        assert self.index is not None
        return [self._extra.get(p) or Resource.of(p) for p in sorted(paths) if self.index.get(p) is None]

    def state(self, path: str) -> str:
        return "wait" if path in self.drafts else "on" if path in self.active else ""

    def _want_images(self, paths: list[str]) -> None:
        if self.index is not None:
            self._tasks["thumbs"].request(thumbs_job(self.index, paths, self._addons_dir()))

    def _on_thumb(self, path: str, _kind: str, info: dict) -> None:
        image = info["image"]
        assert isinstance(image, QImage)
        self.view.resources.keep(path, image)
        self.view.resources.touch(path)

    def _listen(self, path: str) -> None:
        """Écoute depuis la liste : le son en place, sinon l'original."""
        if self.player.key == path:
            self.player.stop()
        elif self.index is not None:
            self._tasks["listen"].request(look_job(self.index, path, self._addons_dir()))

    def _on_listen(self, look: Look) -> None:
        sound = look.current or look.original
        if sound is not None and look.path.startswith("sound/"):
            self.player.play(look.path, sound)  # type: ignore[arg-type]

    def _show_playing(self) -> None:
        playing = self.player.key if isinstance(self.player.key, str) else ""
        if self.view.resources.playing != playing:
            self.view.resources.playing = playing
            self.view.viewport().update()

    # ------------------------------------------------------------------ ressource choisie

    def open(self, path: str) -> None:
        assert self.index is not None
        resource = self.index.get(path) or self._extra.get(path) or Resource.of(path)
        self.details.show_resource(resource, self.index.variants(resource))
        self._show_details()
        self._tasks["look"].request(look_job(self.index, path, self._addons_dir()))
        self._render()

    def _open_typed(self) -> None:
        if self.index is None:
            return
        try:
            resource, known = self.index.locate(self.path_edit.text())
        except SamError as exc:
            self.banner.show_message("err", exc.message)
            return
        self.banner.hide()
        if not known:
            self.banner.show_message(
                "warn", tr(
                    "« {0} » ne figure pas dans les fichiers connus du jeu. Votre fichier n'aura d'effet que si Shinri "
                    "Trial cherche exactement ce nom.",
                    resource.path,
                ),
            )
        self._extra[resource.path] = resource
        self.view.choose(resource.path)
        self.open(resource.path)

    def _on_look(self, look: Look) -> None:
        if self.details.resource is not None and self.details.resource.path == look.path:
            self.details.show_look(look)
            self._show_details()

    def _render(self) -> None:
        resource = self.details.resource
        draft = self.drafts.get(resource.path) if resource is not None else None
        if resource is None or draft is None or self.index is None:
            return
        found = self._rendered.get(resource.path)
        if found is None or found.draft is not draft:
            self._tasks["render"].request(render_job(self.index, resource.path, draft))

    def _on_rendered(self, result: Rendered) -> None:
        if self.drafts.get(result.path) is result.draft:
            self._rendered[result.path] = result
            self._show_details()

    def _show_details(self) -> None:
        resource = self.details.resource
        if resource is None:
            return
        draft, found = self.drafts.get(resource.path), self._rendered.get(resource.path)
        change = self.active.get(resource.path)
        self.details.show_state(
            draft, found if found is not None and found.draft is draft else None,
            active=change.origin.label if change is not None else "",
            included={path for path in self.details.versions if path in self.drafts}, busy=self.ctx.busy,
            rows=self._rows_of(resource.path, change), notes=change.notes if change is not None else (),
            shareable=change is None or shareable(change),
        )

    def _rows_of(self, path: str, change: ResourceChange | None) -> list[Row]:
        """Vos remplacements de cette ressource : celui du jeu, et ceux que vous avez désactivés."""
        rows, paths = [], self._versions(path)
        if change is not None:
            rows.append(Row(change.origin.label, [versions_text(len(paths))], Target(paths=tuple(paths)), change.applied_at))
        for one in self.apart.get(path, []):
            mine = next(c for c in one.resources if c.path == path)
            rows.append(Row(mine.origin.label, [versions_text(len(one.resources))], one.id, one.saved_at))
        return rows

    def _versions(self, path: str) -> list[str]:
        """Versions remplacées de cette ressource (UHD, autre langue…), la principale d'abord."""
        return next(([c.path for c in group] for group in together(self.active.values()) if any(c.path == path for c in group)), [])

    # ------------------------------------------------------------------ choisir un fichier

    def copy_original(self) -> None:
        """« Enregistrer l'original » : le son tel quel, ou l'image en PNG à sa vraie taille."""
        resource = self.details.resource
        if resource is not None and self.index is not None:
            self.originals.save_one(self.index.game, Original(resource.path, resource.title))

    def copy_originals(self) -> None:
        """Toutes les images et tous les sons de la liste affichée."""
        if self.index is not None and self._copyable and (len(self._copyable) <= _MANY or self._confirm_copies(len(self._copyable))):
            row = self.kinds.currentItem()
            name = row.text() if row is not None else tr("Sons, images et objets")
            originals = [Original(row.path, f"{row.title} - {row.path.rsplit('/', 1)[-1].rsplit('.', 1)[0]}") for row in self._copyable]
            self.originals.save_all(self.index.game, tr("{0} (originaux)", name), originals)

    def _confirm_copies(self, count: int) -> bool:
        """Boîte de dialogue (remplacée dans les tests)."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle(tr("Enregistrer ces originaux"))
        box.setText(tr("Copier {0} fichiers sur votre PC ?", count))
        box.setInformativeText(tr("Cela peut prendre plusieurs minutes et beaucoup de place. Pour n'en copier qu'une partie, choisissez une rubrique ou cherchez un nom."))
        copy = box.addButton(tr("Tout copier"), QMessageBox.ButtonRole.AcceptRole)
        set_tip(copy, tr("Vous choisirez le dossier ensuite, et vous pourrez arrêter à tout moment"))
        cancel = box.addButton(tr("Annuler"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.exec()
        return box.clickedButton() is copy

    def choose_file(self) -> None:
        resource = self.details.resource
        if resource is None:
            return
        if resource.sound:
            kinds = tr("Sons ({})").format(" ".join(f"*{suffix}" for suffix in OPENABLE))
        elif resource.picture:
            kinds = tr("Images ({0})", ' '.join(PICTURES))
        else:
            kinds = tr("Fichiers {0} (*{0})", resource.suffix)
        name = self._ask_file(resource, kinds)
        if name:
            self.add_file(Path(name))

    def _ask_file(self, resource: Resource, kinds: str) -> str:
        """Boîte de dialogue (remplacée dans les tests)."""
        return QFileDialog.getOpenFileName(self, tr("Remplacer « {0} »", resource.title), "", kinds)[0]

    def add_file(self, path: Path) -> None:
        resource = self.details.resource
        if resource is None or self.index is None:
            return
        try:
            if path.stat().st_size > MAX_FILE:
                raise OSError(0, tr("ce fichier est trop volumineux"))
            source = file_source(path)
        except SamError as exc:
            self.banner.show_message("err", exc.full_message())
            return
        except OSError as exc:
            self.banner.show_message("err", tr("« {0} » n'a pas pu être lu : {1}.", path.name, exc.strerror or exc))
            return
        self.banner.hide()
        fit = Fit.AUTO if resource.picture or resource.sound else Fit.AS_IS
        self.add({r.path: ResourceDraft(path.name, source, fit) for r in (resource, *self.index.variants(resource))})

    def add(self, drafts: dict[str, ResourceDraft]) -> None:
        """Prépare ces remplacements : ils seront « en attente » jusqu'à « Appliquer les changements »."""
        self.drafts |= drafts
        self._changed()

    def import_from(self, resource: Resource | None) -> None:
        """Depuis un addon du Workshop, ou un dossier au format de Garry's Mod."""
        if self.index is None or self.ctx.busy:
            return
        dialog = ImportDialog(self.ctx, self._game, self.index, resource, set(self.active) | set(self.drafts), self)
        accepted = self._run_dialog(dialog)
        found = dialog.drafts if accepted else {}
        dialog.deleteLater()
        if found:
            self.add(found)
            if resource is None:
                self.show_kind(_MINE)
                self.open(next(iter(found)))

    def _run_dialog(self, dialog: QDialog) -> bool:
        """Remplacée dans les tests."""
        return dialog.exec() == QDialog.DialogCode.Accepted

    # ------------------------------------------------------------------ réglages

    def _same(self, path: str) -> list[str]:
        """Cette ressource et ses autres versions, quand elles reçoivent la même image."""
        draft = self.drafts[path]
        return [p for p in (path, *self.details.versions) if p in self.drafts and self.drafts[p].source.origin == draft.source.origin]

    def _update(self, paths: Iterable[str], **values: object) -> None:
        for path in paths:
            self.drafts[path] = replace(self.drafts[path], **values)
        self._changed()

    def _on_fit(self, fit: Fit) -> None:
        resource = self.details.resource
        if resource is not None and resource.path in self.drafts:
            self._update(self._same(resource.path), fit=fit, framing=None)

    def _on_level(self, on: bool) -> None:
        resource = self.details.resource
        if resource is not None and resource.path in self.drafts:
            self._update(self._same(resource.path), level=on)

    def _on_size(self, size: float) -> None:
        resource = self.details.resource
        if resource is not None and resource.path in self.drafts:
            self._update(self._same(resource.path), size=size)

    def edit(self) -> None:
        """Découpe d'un son choisi ou déjà en place, ou reprise d'une image ou d'un objet déjà en place."""
        resource = self.details.resource
        if resource is None or self.ctx.busy:
            return
        if resource.path in self.drafts:
            if resource.sound:
                self.edit_sound()
        else:
            self.edit_active(resource.path, self.edit_sound if resource.sound else None)

    def edit_sound(self) -> None:
        resource = self.details.resource
        if resource is None or self.index is None or resource.path not in self.drafts:
            return
        self.player.stop()
        draft = self.drafts[resource.path]
        job = bench_job(self.index, resource.path, draft)
        dialog = SoundEditor(
            self.ctx, resource.title, draft.name, job, draft.edit, draft.level, player=self.player, rule=condition(resource.path), parent=self,
        )
        accepted = self._run_dialog(dialog)
        edit, level = dialog.edit, dialog.level.isChecked()
        dialog.deleteLater()
        if accepted and (edit, level) != (draft.edit, draft.level):
            self._update(self._same(resource.path), edit=edit, level=level)

    def _on_version(self, path: str, on: bool) -> None:
        resource = self.details.resource
        if resource is None or resource.path not in self.drafts:
            return
        if on:
            self.drafts[path] = replace(self.drafts[resource.path], framing=None)
        else:
            self.drafts.pop(path, None)
        self._changed()

    def adjust(self) -> None:
        resource = self.details.resource
        if resource is None or self.index is None or resource.path not in self.drafts:
            return
        draft = self.drafts[resource.path]
        dialog = FramingDialog(self.ctx, resource.title, stage_job(self.index, resource.path, draft), person=False, parent=self)
        accepted, framing = self._run_dialog(dialog), dialog.framing
        dialog.deleteLater()
        if not accepted or framing is None:
            return
        same = self._same(resource.path)
        self.drafts[resource.path] = replace(draft, framing=framing)
        for path in same:
            if path != resource.path:
                self.drafts[path] = replace(self.drafts[path], framing=self._framing_for(path, draft, framing))
        self._changed()

    def _framing_for(self, path: str, draft: ResourceDraft, framing: Framing) -> Framing | None:
        """Même réglage pour une version aux dimensions différentes."""
        from ..core.resource_builder import ResourceBuilder

        assert self.index is not None
        try:
            auto = ResourceBuilder(self.index).frame(path, draft.source, draft.fit, 512)
        except (SamError, OSError):
            return None
        ratio = auto.auto.size[1] / framing.auto.size[1]
        tweak = framing.tweak
        return Framing(auto.auto, Tweak(tweak.scale, tweak.x * ratio, tweak.y * ratio))

    def cut(self) -> None:
        """« Supprimer le fond » : la même fenêtre que pour les sprites."""
        resource = self.details.resource
        if resource is None or resource.path not in self.drafts:
            return
        draft = self.drafts[resource.path]
        origin = draft.source.origin
        try:
            photo = draft.photo or Photo.of(draft.name, SpriteSource(draft.source.read(), origin))
            dialog = CutoutDialog(self.ctx, photo, self)
        except UnreadableImageError as exc:
            self.banner.show_message("err", tr("Image illisible : {0}. {1}", draft.name, exc.hint))
            return
        except (SamError, OSError) as exc:
            self.banner.show_message("err", str(exc))
            return
        accepted = self._run_dialog(dialog)
        dialog.deleteLater()
        if accepted:
            source = ResourceSource(photo.source().read(), origin)
            self._update(self._same(resource.path), source=source, photo=photo, framing=None)

    # ------------------------------------------------------------------ en attente

    def pending_count(self) -> int:
        return len(self.drafts)

    def undo(self) -> None:
        resource = self.details.resource
        if resource is not None and resource.path in self.drafts:
            for path in self._same(resource.path):
                self.drafts.pop(path, None)
            self._changed()

    def discard(self) -> None:
        self.drafts.clear()
        self._changed()

    def _changed(self) -> None:
        self._rendered = {path: found for path, found in self._rendered.items() if self.drafts.get(path) is found.draft}
        self.view.resources.touch()
        if self.index is not None:
            self._fill_kinds()
            if self._kind_key() == _MINE:
                self._fill()
        self._show_details()
        self._render()
        self._update_plan()
        self.pendingChanged.emit()

    def _update_plan(self) -> None:
        self._tasks["plan"].cancel()
        self.recap.setVisible(bool(self.drafts))
        if not self.drafts:
            return
        self._show_plan([], [])
        orders = [draft.order(path) for path, draft in self.drafts.items()]
        self._tasks["plan"].request(plan_job(Workshop.of(self.ctx), orders))

    def _show_plan(self, details: list[str], issues: list) -> None:
        count = len(self.drafts)
        self.recap.show_plan(
            tr("{0} modification{1} en attente", count, 's' if count > 1 else ''), details, issues, tr("Appliquer les changements"), discardable=True,
        )

    def _on_planned(self, result) -> None:  # noqa: ANN001
        if self.drafts:
            self._show_plan(result.plan.details() if result.plan is not None else [result.error], result.plan.issues if result.plan else [])

    def apply(self) -> None:
        if not self.drafts or self.index is None or self.ctx.busy:
            return
        done = dict(self.drafts)
        self.player.stop()
        self.banner.hide()
        orders, unfair = [draft.order(path) for path, draft in done.items()], {}
        self.bar.run(apply_job(Workshop.of(self.ctx), self.index, orders, unfair), lambda _r: self._on_applied(done, unfair), self._on_failed)

    def _on_applied(self, done: dict[str, ResourceDraft], unfair: dict[str, str]) -> None:
        """``unfair`` : ceux que l'on a refusés, et pourquoi. Ils restent en attente, à changer ou à annuler."""
        done = {path: draft for path, draft in done.items() if path not in unfair}
        if unfair:
            self.banner.show_message("warn", tr(
                "{0} {0|fichier n'a pas été mis en place|fichiers n'ont pas été mis en place} : {1}.\n{2}", len(unfair),
                join_names([named(path) for path in unfair], limit=3), next(iter(unfair.values())),
            ), tr("Fermer"), self.banner.hide)
        self.drafts = {path: draft for path, draft in self.drafts.items() if done.get(path) is not draft}
        self.ctx.replacementsChanged.emit()
        self._changed()
        if self.details.resource is not None:
            self.open(self.details.resource.path)
        many = len(done) > 1
        self.recap.show()
        self.recap.show_done(tr("{0} ressource{1} en place", len(done), 's' if many else ''), SEE_IN_GAME)
        self.recap.offer(tr("Partager"), lambda: self._share(done), tr("Dans un fichier, par un code, ou dans le Workshop communautaire"))

    def _share(self, paths: Iterable[str]) -> None:
        keys = {resource_key(path) for path in paths if path in self.active}
        if keys and not self.ctx.busy:
            self.shareRequested.emit(keys)

    def _on_failed(self, message: str, cancelled: bool) -> None:
        self.banner.show_message("info" if cancelled else "err", tr("{0}\nRien n'a été changé.", message))
        self._show_details()

    def restore(self, paths: list[str]) -> None:
        if paths and not self.ctx.busy:
            self.player.stop()
            self.banner.hide()
            self.switches.restore(restore_resources_job(Workshop.of(self.ctx), paths))

    def edit_active(self, path: str, then: Callable[[], None] | None = None) -> None:
        """Reprend une ressource déjà en place pour changer ses réglages. ``then`` : la suite, une fois son fichier relu."""
        change, addons = self.active.get(path), self._addons_dir()
        if change is None or addons is None or not (is_picture(path) or is_sound(path) or is_model(path)) or path in self.drafts:
            return
        kept = KeptImages(self.ctx.store.data_dir / IMAGES)

        def ready(found: tuple[ResourceDraft, bytes]) -> None:
            draft, raw = found
            if raw:
                source = SpriteSource(draft.source.read(), draft.source.origin)
                draft = replace(draft, photo=Photo.of(draft.name, source, raw))
            twins = [p for p in self.details.versions if p in self.active and self.active[p].origin == change.origin]  # autres langues
            self.add({p: replace(draft) for p in (path, *twins)} if is_sound(path) else {path: draft})
            if then is not None:
                then()

        shop = Workshop.of(self.ctx)
        job = recover_thing_job(shop, change, self.ctx.previews_dir) if is_model(path) else recover_resource_job(shop, change, kept, addons)
        self.bar.run(job, ready, self._on_failed)

    def refresh_active(self) -> None:
        before, shown = self.active, self.details.resource
        self.active, self.apart = resource_changes(self._addons_dir()), {}
        for saved in self.switches.saved:
            for change in saved.resources:
                self.apart.setdefault(change.path, []).append(saved)
        for path in {*before, *self.active}:
            if before.get(path) != self.active.get(path):
                self.view.resources.images.pop(path, None)  # ce que l'on voit en jeu a changé
        if self.index is not None:
            self._fill_kinds()
            if self._kind_key() == _MINE:
                self._fill()
        self.view.resources.touch()
        self.view.request_images()
        if shown is not None and self.index is not None and before.get(shown.path) != self.active.get(shown.path):
            self.open(shown.path)  # un interrupteur a changé ce que l'on entend ou voit en jeu
        self._show_details()

    def show_resource(self, path: str) -> None:
        """Depuis « Mes modifications »."""
        if self.index is not None:
            self.show_kind(_MINE)
            self.view.choose(path)
            self.open(path)


__all__ = ["ResourcesTab"]
