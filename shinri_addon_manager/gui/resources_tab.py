"""« Remplacer une ressource » : musiques, voix, sons, textures, images et éléments du HUD."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Callable, Iterable

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QImage, QShowEvent
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget,
)

from ..core.environment import normalize_addons_dir
from ..core.errors import SamError
from ..core.kept_images import FOLDER as IMAGES, KeptImages
from ..core.overrides import ResourceChange, resource_changes
from ..core.placement import Framing, Tweak
from ..core.resource_builder import Fit, ResourceSource
from ..core.resources import Kind, Resource, ResourceIndex, is_picture, is_sound
from ..core.sounds import OPENABLE
from ..core.sprite_builder import SpriteSource
from ..i18n import tr
from .context import AppContext
from .cutout_dialog import CutoutDialog
from .framing_dialog import FramingDialog
from .game import GameWatcher
from .navigation import page_header
from .packs import resource_key
from .photos import MAX_FILE, Photo
from .player import SoundPlayer
from .replace_jobs import Workshop
from .replace_widgets import SEE_IN_GAME, JobBar, Recap
from .resource_details import ResourceDetails
from .resource_import import ImportDialog
from .resource_jobs import (
    Look, Rendered, ResourceDraft, apply_job, bench_job, file_source, look_job, plan_job, recover_resource_job, render_job,
    restore_resources_job, stage_job, thumbs_job,
)
from .resource_list import ResourceView, icon_of
from .sound_editor import SoundEditor
from .theme import COLORS, picture_icon
from .widgets import Banner, hint_label, make_button
from .workers import LatestTask

PICTURES = ("*.png", "*.jpg", "*.jpeg", "*.webp", "*.bmp", "*.gif", "*.vtf", "*.tga")
_ALL, _MINE = "tout", "miennes"
_TILES = {Kind.HUD, Kind.TRIAL, Kind.ITEMS, Kind.MENUS, Kind.EMOTES, Kind.EFFECTS, Kind.TEXTURES, Kind.OTHER}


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
        self._rendered: dict[str, Rendered] = {}
        self._extra: dict[str, Resource] = {}  # ressources ouvertes par le mode avancé
        self.player = SoundPlayer(self)
        self._tasks = {name: LatestTask(ctx, self, delay=delay) for name, delay in (("look", 0), ("render", 0), ("thumbs", 0), ("plan", 120), ("listen", 0))}
        self._build()
        self._tasks["look"].done.connect(self._on_look)
        self._tasks["render"].done.connect(self._on_rendered)
        self._tasks["thumbs"].item.connect(self._on_thumb)
        self._tasks["plan"].done.connect(self._on_planned)
        self._tasks["listen"].done.connect(self._on_listen)
        game.resourcesReady.connect(self._on_index)
        game.failed.connect(self._on_game_failed)
        ctx.replacementsChanged.connect(self.refresh_active)
        ctx.settingsChanged.connect(self.refresh_active)
        ctx.busyChanged.connect(self._show_details)

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 14)
        root.setSpacing(12)
        top = QHBoxLayout()
        header, _note = page_header(tr("Remplacer une ressource"), tr("Musiques, voix, sons, textures et interface : choisissez, écoutez, remplacez."))
        top.addLayout(header, 1)
        self.btn_import = make_button(tr("Importer un addon ou un dossier"))
        self.btn_advanced = make_button(tr("Mode avancé"), "flat")
        self.btn_advanced.setCheckable(True)
        top.addWidget(self.btn_import, 0, Qt.AlignmentFlag.AlignBottom)
        top.addWidget(self.btn_advanced, 0, Qt.AlignmentFlag.AlignBottom)
        root.addLayout(top)
        self.banner = Banner()
        root.addWidget(self.banner)
        self.advanced = QWidget()
        line = QHBoxLayout(self.advanced)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText(tr("Chemin du fichier dans le jeu, par exemple : materials/dro/sprites/hud2/notify_gradient.png"))
        self.open_path = make_button(tr("Ouvrir"))
        line.addWidget(self.path_edit, 1)
        line.addWidget(self.open_path)
        self.advanced.hide()
        root.addWidget(self.advanced)
        body = QHBoxLayout()
        body.setSpacing(14)
        left = QVBoxLayout()
        left.setSpacing(8)
        self.kinds = QListWidget()
        self.kinds.setFixedWidth(226)
        self.kinds.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.kinds.setStyleSheet("QListWidget { background: transparent; border: none; } QListWidget::item { padding: 7px 6px; border-radius: 6px; }"
                                 f"QListWidget::item:selected {{ background: {COLORS['select']}; color: {COLORS['text']}; }}")
        left.addWidget(self.kinds, 1)
        body.addLayout(left)
        middle = QVBoxLayout()
        middle.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Chercher : « temps libre », « arc »…"))
        self.search.setClearButtonEnabled(True)
        self.search.addAction(picture_icon("chercher", COLORS["dim"], 16), QLineEdit.ActionPosition.LeadingPosition)
        middle.addWidget(self.search)
        self.view = ResourceView(self.state)
        middle.addWidget(self.view, 1)
        self.count = hint_label("")
        middle.addWidget(self.count)
        body.addLayout(middle, 1)
        self.details = ResourceDetails(self.player)
        body.addWidget(self.details)
        root.addLayout(body, 1)
        self.recap = Recap()
        self.recap.hide()
        root.addWidget(self.recap)
        self.bar = JobBar(self.ctx)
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
        details.addonWanted.connect(lambda: self.import_from(self.details.resource))
        details.dropped.connect(lambda paths: self.add_file(Path(paths[0])) if paths else None)
        details.fitChosen.connect(self._on_fit)
        details.adjustWanted.connect(self.adjust)
        details.cutWanted.connect(self.cut)
        details.levelChanged.connect(self._on_level)
        details.editWanted.connect(self.edit)
        details.versionToggled.connect(self._on_version)
        details.undoWanted.connect(self.undo)
        details.restoreWanted.connect(lambda: self.restore([self.details.resource.path] if self.details.resource else []))
        details.shareWanted.connect(lambda: self._share([self.details.resource.path] if self.details.resource else []))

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

    def _fill_kinds(self) -> None:
        assert self.index is not None
        current = self._kind_key()
        self.kinds.blockSignals(True)
        self.kinds.clear()
        for key, label, icon, count in (
            (_ALL, tr("Tout"), "tout", len(self.index.resources)),
            (_MINE, tr("Mes modifications"), "modifications", len(set(self.active) | set(self.drafts))),
            *((k.value, k.label, icon_of(k), sum(r.kind is k for r in self.index.resources)) for k in Kind),
        ):
            if not count and key not in (_ALL, _MINE):
                continue
            item = QListWidgetItem(picture_icon(icon, COLORS["accent_text"], 16), f"{label}  ({count})")
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.kinds.addItem(item)
            if key == current:
                self.kinds.setCurrentItem(item)
        if self.kinds.currentRow() < 0:
            self.kinds.setCurrentRow(0)
        self.kinds.blockSignals(False)

    def _kind_key(self) -> str:
        item = self.kinds.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else _ALL

    def show_kind(self, key: str) -> None:
        for row in range(self.kinds.count()):
            if self.kinds.item(row).data(Qt.ItemDataRole.UserRole) == key:
                self.kinds.setCurrentRow(row)

    def _fill(self) -> None:
        if self.index is None:
            return
        key, text = self._kind_key(), self.search.text()
        kind = next((k for k in Kind if k.value == key), None)
        rows = self.index.find(text, kind)
        if key == _MINE:
            mine = set(self.active) | set(self.drafts)
            rows = [r for r in rows if r.path in mine] + [r for r in self._others(mine) if not text or text.lower() in r.path]
        chosen = self.details.resource.path if self.details.resource is not None else ""
        self.view.show_rows(rows, tiles=kind in _TILES, chosen=chosen)
        self.count.setText(
            tr("{0} ressource{1}", len(rows), 's' if len(rows) > 1 else '') if rows
            else tr("Rien ne correspond. Essayez un autre mot, ou le mode avancé si vous connaissez le nom du fichier.")
        )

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
        self.view.resources.images[path] = image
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
        )

    # ------------------------------------------------------------------ choisir un fichier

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

    def edit(self) -> None:
        """Découpe d'un son choisi ou déjà en place, ou reprise d'une image déjà en place."""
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
        dialog = SoundEditor(self.ctx, resource.title, draft.name, job, draft.edit, draft.level, player=self.player, parent=self)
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
        except (SamError, OSError) as exc:
            self.banner.show_message("err", str(exc))
            return
        dialog = CutoutDialog(self.ctx, photo, self)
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
        orders = [draft.order(path) for path, draft in done.items()]
        self.bar.run(apply_job(Workshop.of(self.ctx), self.index, orders), lambda _r: self._on_applied(done), self._on_failed)

    def _on_applied(self, done: dict[str, ResourceDraft]) -> None:
        self.drafts = {path: draft for path, draft in self.drafts.items() if done.get(path) is not draft}
        for path in done:
            self.view.resources.images.pop(path, None)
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
        if not paths or self.ctx.busy:
            return
        self.player.stop()

        def finish(message: str) -> None:
            for path in paths:
                self.view.resources.images.pop(path, None)
            self.ctx.replacementsChanged.emit()
            if self.details.resource is not None:
                self.open(self.details.resource.path)
            self.banner.show_message("ok", tr("{0} Si le jeu est ouvert, relancez-le.", message))

        self.bar.run(restore_resources_job(Workshop.of(self.ctx), paths), finish, self._on_failed)

    def edit_active(self, path: str, then: Callable[[], None] | None = None) -> None:
        """Reprend une ressource déjà en place pour changer ses réglages. ``then`` : la suite, une fois son fichier relu."""
        change, addons = self.active.get(path), self._addons_dir()
        if change is None or addons is None or not (is_picture(path) or is_sound(path)) or path in self.drafts:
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

        self.bar.run(recover_resource_job(Workshop.of(self.ctx), change, kept, addons), ready, self._on_failed)

    def refresh_active(self) -> None:
        self.active = resource_changes(self._addons_dir())
        if self.index is not None:
            self._fill_kinds()
            if self._kind_key() == _MINE:
                self._fill()
        self.view.resources.touch()
        self.view.request_images()
        self._show_details()

    def show_resource(self, path: str) -> None:
        """Depuis « Mes modifications »."""
        if self.index is not None:
            self.show_kind(_MINE)
            self.view.choose(path)
            self.open(path)


__all__ = ["ResourcesTab"]
