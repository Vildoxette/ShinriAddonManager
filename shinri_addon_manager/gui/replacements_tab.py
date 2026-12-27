"""« Mes modifications » : ce qui est remplacé en ce moment, d'où cela vient, et comment revenir en arrière."""

from __future__ import annotations

from collections import Counter
from typing import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QMessageBox, QStackedLayout, QVBoxLayout, QWidget

from ..core.accessories import Choice
from ..core.environment import normalize_addons_dir
from ..core.overrides import ResourceChange, resource_changes
from ..core.pack_store import InstalledPack
from ..core.repair import refused
from ..core.replacements import Layer, Origin, Replacement, SpriteChange, active_replacements, outfit_lines, stuck_accessories
from ..core.resources import Kind, Resource, ResourceIndex, kind_of, natural
from ..core.sprites import Slot, SpriteFolder
from ..i18n import counted, tr
from .accessories_dialog import AccessoriesDialog
from .context import AppContext
from .game import GameWatcher
from .links import open_workshop_pages
from .navigation import page_header
from .pack_jobs import installed_packs
from .packs import PackActions, character_keys, resource_key
from .pictures import PictureView, Shown
from .replace_jobs import Workshop, applied_previews_job, dress_job, repair_job, restore_job, sprite_folder
from .replace_tab import MODEL, SPRITES, summary
from .replace_widgets import JobBar
from .resource_jobs import restore_resources_job, thumbs_job
from .theme import set_property
from .widgets import (
    Banner,
    FlowLayout,
    Thumb,
    clear_layout,
    format_date,
    hint_label,
    make_button,
    rule,
    scroll_area,
    section_label,
    text_label,
)
from .workers import Job, LatestTask


def origins_text(origins: list[Origin]) -> str:
    """« 24 images de « Cissia » (Workshop) et 1 de « surprise.png » (votre PC) »."""
    counts = Counter(o.describe() for o in origins)
    parts = [tr("{0} image{1} de {2}", n, 's' if n > 1 else '', where) for where, n in counts.most_common(3)]
    rest = len(counts) - len(parts)
    return ", ".join(parts) + (tr(" et {0} autre(s) provenance(s)", rest) if rest else "")


class SpriteTile(QWidget):
    """Une image remplacée, avec son bouton « Restaurer l'original »."""

    WIDTH = 142

    def __init__(self, change: SpriteChange, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        self.view = PictureView(self.WIDTH, 190, clickable=True)
        name = text_label(title)
        name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        name.setFixedWidth(self.WIDTH)
        self.restore = make_button(tr("Restaurer l'original"), "link")
        self.setToolTip(tr("{0} : {1}\nDepuis le {2}", title, change.origin.describe(), format_date(change.applied_at)))
        layout.addWidget(self.view)
        layout.addWidget(name)
        layout.addWidget(self.restore, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)


class ReplacementsTab(QWidget):
    editRequested = Signal(str, int)  # personnage, vue (modèle ou sprites)
    resourceRequested = Signal(str)  # ressource du jeu à modifier
    shareRequested = Signal(object)  # éléments à partager : {clé}, ou None pour tous
    collectionWanted = Signal()
    reframeRequested = Signal(str, str)  # personnage, tenue : sprites placés par une ancienne version

    def __init__(self, ctx: AppContext, game: GameWatcher, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx, self._game = ctx, game
        self._active: list[Replacement] = []
        self.resources: dict[str, ResourceChange] = {}
        self._thumbs: dict[str, Thumb] = {}
        self._tiles: dict[tuple[str, Slot], SpriteTile] = {}
        self._portraits: dict[str, Thumb] = {}
        self.cards: dict[str, QFrame] = {}
        self._viewer = LatestTask(ctx, self)
        self._viewer.done.connect(self._on_previews)
        self._miniatures = LatestTask(ctx, self)
        self._miniatures.item.connect(self._on_thumb)
        self._build()
        ctx.replacementsChanged.connect(self.refresh)
        ctx.settingsChanged.connect(self.refresh)
        ctx.busyChanged.connect(self._on_busy)
        game.loaded.connect(self._on_game)
        game.portraitsReady.connect(self._show_portraits)

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 14)
        root.setSpacing(10)
        top = QHBoxLayout()
        header, _note = page_header(tr("Mes modifications"), tr("Ce qui est remplacé dans Shinri Trial. Chaque élément se restaure séparément."))
        top.addLayout(header, 1)
        self.btn_refresh = make_button(tr("Actualiser"), "flat")
        self.btn_open = make_button(tr("Ouvrir un pack"), tooltip=tr("Un pack ou une collection enregistrés dans un fichier"))
        self.btn_code = make_button(tr("J'ai un code"), tooltip=tr("Coller le code qu'un ami vous a envoyé"))
        self.btn_collect = make_button(
            tr("Créer une collection"), tooltip=tr("Réunir plusieurs packs, à partager par un fichier, un code ou le Workshop communautaire"),
        )
        self.btn_export = make_button(tr("Partager"), "accent", tooltip=tr("Dans un fichier, par un code, ou dans le Workshop communautaire"))
        for button in (self.btn_refresh, self.btn_open, self.btn_code, self.btn_collect, self.btn_export):
            top.addWidget(button, 0, Qt.AlignmentFlag.AlignBottom)
        root.addLayout(top)
        self.banner = Banner()
        root.addWidget(self.banner)

        placeholder = QFrame()
        placeholder.setProperty("role", "empty")
        empty_layout = QVBoxLayout(placeholder)
        empty = hint_label(
            tr(
                "Rien n'est remplacé : le jeu a son apparence et ses sons d'origine.\n"
                "Ouvrez « Personnages » ou « Ressources » pour faire un premier remplacement."
            )
        )
        empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(empty)
        self._canvas = QWidget()
        self._list = QVBoxLayout(self._canvas)
        self._list.setContentsMargins(0, 0, 6, 0)
        self._list.setSpacing(12)
        self.area = scroll_area(self._canvas)
        host = QWidget()
        self._stack = QStackedLayout(host)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(placeholder)
        self._stack.addWidget(self.area)
        root.addWidget(host, 1)
        self.bar = JobBar(self.ctx)
        root.addWidget(self.bar)
        root.addWidget(
            hint_label(
                tr(
                    "Restaurer retire seulement les fichiers créés par ce logiciel. Les fichiers du jeu, du Steam Workshop et de vos "
                    "autres addons ne sont jamais modifiés."
                )
            )
        )
        self.packs = PackActions(self.ctx, self._game, self, self.bar)
        self.packs.said.connect(self._on_said)
        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_open.clicked.connect(self.packs.choose_file)
        self.btn_code.clicked.connect(self.packs.enter_code)
        self.btn_collect.clicked.connect(self.collectionWanted)
        self.btn_export.clicked.connect(lambda: self.shareRequested.emit(None))

    # ------------------------------------------------------------------ contenu

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh()
        self._game.refresh()

    def _on_game(self) -> None:
        if self.isVisible():
            self.refresh()

    def refresh(self) -> None:
        addons_dir = normalize_addons_dir(self.ctx.settings.shinri_addons_dir)
        self._active = active_replacements(addons_dir)
        self.resources = resource_changes(addons_dir)
        self.banner.hide()  # le message précédent ne correspond peut-être plus à ce qui est affiché
        clear_layout(self._list)
        self._tiles.clear()
        self._portraits.clear()
        self._thumbs.clear()
        self.cards.clear()
        self.installed = installed_packs(self.ctx.store.data_dir)
        if self.installed:
            self.cards["packs"] = self._packs_card()
            self._list.addWidget(self.cards["packs"])
        groups: dict[str, list[Replacement]] = {}
        for replacement in self._active:
            groups.setdefault(replacement.character_id, []).append(replacement)
        for character_id, found in sorted(groups.items(), key=lambda item: item[1][0].character):
            card = self._card(character_id, found)
            self.cards[character_id] = card
            self._list.addWidget(card)
        kinds: dict[Kind, list[ResourceChange]] = {}
        for change in self.resources.values():
            kinds.setdefault(kind_of(change.path), []).append(change)
        for kind in (k for k in Kind if k in kinds):
            self.cards[kind.value] = self._resource_card(kind, kinds[kind])
            self._list.addWidget(self.cards[kind.value])
        self._list.addStretch(1)
        self._stack.setCurrentIndex(1 if groups or kinds or self.installed else 0)
        self.btn_export.setEnabled(bool(groups or kinds) and not self.ctx.busy)
        self._show_portraits()
        self._on_busy(self.ctx.busy)
        if self._thumbs and addons_dir is not None:
            self._miniatures.request(thumbs_job(ResourceIndex(), self._thumbs, addons_dir))
        if addons_dir is not None and self._tiles:
            self._viewer.request(applied_previews_job(addons_dir))

    def show_character(self, character_id: str) -> None:
        card = self.cards.get(character_id)
        if card is not None:
            self._canvas.layout().activate()
            self.area.ensureWidgetVisible(card, 0, 20)

    def _card(self, character_id: str, found: list[Replacement]) -> QFrame:
        card = QFrame()
        card.setProperty("role", "card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(12)
        portrait = Thumb(48, 48)
        self._portraits[character_id] = portrait
        names = QVBoxLayout()
        names.setSpacing(1)
        names.addWidget(text_label(found[0].character, "title"))
        names.addWidget(hint_label(tr("Remplacé : {0}", summary(found))))
        share = make_button(tr("Partager"), "small", tooltip=tr("Partager seulement ce personnage"))
        share.setObjectName(f"share:{character_id}")
        share.clicked.connect(lambda: self.shareRequested.emit(character_keys(found)))
        everything = make_button(tr("Tout restaurer"), "danger", tooltip=tr("Retrouver toute l'apparence d'origine de ce personnage"))
        everything.setObjectName("restoreAll")
        everything.clicked.connect(lambda: self.restore_all(character_id))
        head.addWidget(portrait)
        head.addLayout(names, 1)
        head.addWidget(share)
        head.addWidget(everything)
        layout.addLayout(head)
        for text in self._problems(found):
            layout.addWidget(text_label(f"⚠  {text}", "warning"))
        models: dict[tuple[str, Origin], list[Replacement]] = {}
        for replacement in (r for r in found if r.layer is Layer.MODEL):
            models.setdefault((replacement.model, replacement.origin), []).append(replacement)
        for same in models.values():
            layout.addWidget(rule())
            layout.addLayout(self._model_row(same))
        for replacement in (r for r in found if r.layer is Layer.SPRITES):
            layout.addWidget(rule())
            layout.addLayout(self._sprites_row(replacement))
        return card

    def _packs_card(self) -> QFrame:
        card = QFrame()
        card.setProperty("role", "card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)
        layout.addWidget(text_label(tr("Packs installés"), "title"))
        groups: dict[str, list[InstalledPack]] = {}
        for pack in self.installed:
            groups.setdefault(pack.collection, []).append(pack)
        for collection, packs in sorted(groups.items(), key=lambda item: not item[0]):  # les collections d'abord
            if collection:
                title, ids = packs[0].collection_title, [p.id for p in packs]  # du dernier installé au premier
                note = tr("Collection de {0} pack{1}", len(packs), 's' if len(packs) > 1 else '')
                remove = lambda ids=ids, title=title: self.packs.remove(ids, title, collection=True)  # noqa: E731
                layout.addLayout(self._pack_row(title, note, tr("Tout retirer"), collection, remove))
            for pack in packs:
                note = tr("{0}appliqué le {1}", tr('Par {0} · ', pack.author) if pack.author else '', format_date(pack.applied_at))
                layout.addLayout(self._pack_row(
                    pack.title, note, tr("Retirer"), pack.id, lambda pack=pack: self.packs.remove([pack.id], pack.title), inside=bool(collection),
                ))
        return card

    @staticmethod
    def _pack_row(title: str, note: str, label: str, name: str, action: Callable[[], None], *, inside: bool = False) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setContentsMargins(26 if inside else 0, 0, 0, 0)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        texts.addWidget(text_label(title, "" if inside else "headline"))
        texts.addWidget(hint_label(note))
        row.addLayout(texts, 1)
        remove = make_button(label, "small", tooltip=tr("Retrouver votre configuration d'avant"))
        remove.setObjectName(f"remove:{name}")
        remove.clicked.connect(lambda _on=False: action())
        row.addWidget(remove)
        return row

    def _on_said(self, tone: str, text: str) -> None:
        if tone != "info":
            self.refresh()
        self.banner.show_message(tone, text)

    def _resource_card(self, kind: Kind, changes: list[ResourceChange]) -> QFrame:
        card = QFrame()
        card.setProperty("role", "card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(text_label(kind.label, "title"), 1)
        if len(changes) > 1:
            everything = make_button(tr("Tout restaurer"), "danger", tooltip=tr("Retrouver l'original de ces {0} ressources", len(changes)))
            everything.setObjectName("restoreAll")
            everything.clicked.connect(lambda: self._restore_resources([c.path for c in changes], kind.label))
            head.addWidget(everything)
        layout.addLayout(head)
        for change in sorted(changes, key=lambda c: natural(Resource.of(c.path).title)):
            resource = Resource.of(change.path)
            row = QHBoxLayout()
            row.setSpacing(12)
            thumb = Thumb(44, 44, "♪" if resource.sound else "")
            if resource.picture:
                self._thumbs[change.path] = thumb
            row.addWidget(thumb)
            texts = QVBoxLayout()
            texts.setSpacing(1)
            texts.addWidget(text_label(resource.title, "headline"))
            texts.addWidget(hint_label(tr("{0} · {1} · depuis le {2}", resource.place, change.origin.describe(), format_date(change.applied_at))))
            row.addLayout(texts, 1)
            if change.origin.workshop_id:
                page = make_button(tr("Page Workshop"), "flat")
                page.clicked.connect(lambda _on=False, wid=change.origin.workshop_id: open_workshop_pages([wid]))
                row.addWidget(page)
            edit, restore = make_button(tr("Modifier"), "small"), make_button(tr("Restaurer l'original"), "small")
            edit.clicked.connect(lambda _on=False, path=change.path: self.resourceRequested.emit(path))
            restore.setObjectName(f"restore:{change.path}")
            restore.clicked.connect(lambda _on=False, path=change.path: self._restore(restore_resources_job(Workshop.of(self.ctx), [path])))
            share = make_button(tr("Partager"), "small", tooltip=tr("Partager seulement cette ressource"))
            share.setObjectName(f"share:{change.path}")
            share.clicked.connect(lambda _on=False, path=change.path: self.shareRequested.emit({resource_key(path)}))
            edit.setObjectName(f"edit:{change.path}")
            row.addWidget(share)
            row.addWidget(edit)
            row.addWidget(restore)
            layout.addLayout(row)
        return card

    def _restore_resources(self, paths: list[str], label: str) -> None:
        if self._confirm(label, tr("{0} remplacements", len(paths)), what_for=tr("Rendre à cette rubrique ses fichiers d'origine ?")):
            self._restore(restore_resources_job(Workshop.of(self.ctx), paths))

    def _on_thumb(self, path: str, _kind: str, info: dict) -> None:
        if path in self._thumbs:
            self._thumbs[path].show_image(info["image"])

    def _problems(self, found: list[Replacement]) -> list[str]:
        addons_dir = normalize_addons_dir(self.ctx.settings.shinri_addons_dir)
        lines = []
        missing = sum(r.missing(addons_dir) for r in found) if addons_dir is not None else 0
        if missing:
            lines.append(tr("{0} fichier(s) ont disparu du dossier du jeu. Refaites ce remplacement, ou restaurez l'original.", missing))
        catalog = self._game.catalog
        if catalog is not None and any(r.outdated(catalog) for r in found):
            lines.append(tr("Le jeu a changé les fichiers de ce personnage : ce remplacement n'a plus d'effet. Refaites-le."))
        return lines

    def _model_row(self, same: list[Replacement]) -> QHBoxLayout:
        first = same[0]
        row = QHBoxLayout()
        row.setSpacing(10)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(section_label(tr("Modèle 3D")))
        texts.addWidget(text_label(first.model, "headline"))
        names = ", ".join(r.outfit for r in same)
        arms = tr("bras remplacés aussi") if first.arms else tr("bras d'origine")
        texts.addWidget(hint_label(tr("Provenance : {0}\n{1} · {2} · depuis le {3}", first.origin.describe(), names, arms, format_date(first.applied_at))))
        for note in first.notes[:3]:
            texts.addWidget(text_label(f"⚠  {note}", "warning"))
        addons_dir = normalize_addons_dir(self.ctx.settings.shinri_addons_dir)
        broken = any(refused(addons_dir, r) for r in same)
        if broken:
            texts.addWidget(text_label(tr("⚠  Le jeu refuse ce modèle : il affiche « ERROR » en rouge à sa place."), "warning"))
        stuck = not broken and any(stuck_accessories(addons_dir, r) for r in same)
        if stuck:
            texts.addWidget(text_label(
                tr(
                    "⚠  Une version précédente du logiciel a posé ce modèle : ses accessoires se retirent dans l'aperçu de l'inventaire, mais "
                    "pas en jeu."
                ), "warning",
            ))
        row.addLayout(texts, 1)
        if broken:
            fix = make_button(tr("Réparer"), "small", tooltip=tr("Prépare à nouveau ce modèle pour que le jeu l'accepte"))
            fix.setObjectName(f"repair:{first.character_id}")
            set_property(fix, "highlight", "yes")
            fix.clicked.connect(lambda: self._repair(same))
            row.addWidget(fix, 0, Qt.AlignmentFlag.AlignTop)
        if stuck or any(r.accessories for r in same):
            dress = make_button(tr("Corriger les accessoires") if stuck else tr("Accessoires…"), "small")
            dress.setToolTip(
                tr("Prépare à nouveau ce modèle pour que ses accessoires se retirent vraiment en jeu") if stuck
                else tr("Choisir ce que porte ce modèle, et ce qui se retire dans l'inventaire du jeu")
            )
            dress.setObjectName(f"accessories:{first.character_id}")
            if stuck:
                set_property(dress, "highlight", "yes")
            dress.clicked.connect(lambda: self._dress(same) if stuck else self.choose_accessories(same))
            row.addWidget(dress, 0, Qt.AlignmentFlag.AlignTop)
        self._add_buttons(row, first.character_id, MODEL, [first.origin])
        restore = make_button(tr("Restaurer le modèle d'origine"), "small")
        restore.setObjectName("restoreModel")
        restore.clicked.connect(lambda: self._restore(restore_job(Workshop.of(self.ctx), first.character_id, model=[r.outfit_id for r in same])))
        row.addWidget(restore, 0, Qt.AlignmentFlag.AlignTop)
        return row

    def _accessories_dialog(self, same: list[Replacement]) -> AccessoriesDialog:
        first = max(same, key=lambda r: len(r.switches))
        return AccessoriesDialog(
            first.model, first.character, first.accessories or [], [(r.outfit, r.switches) for r in same], first.choices,
            action=tr("Appliquer les changements"), parent=self.window(),
        )

    def choose_accessories(self, same: list[Replacement]) -> None:
        dialog = self._accessories_dialog(same)
        if dialog.exec() and dialog.choices != dict(same[0].choices):
            self._dress(same, dialog.choices)

    def _dress(self, same: list[Replacement], choices: dict[int, Choice] | None = None) -> None:
        if not self.ctx.busy:
            self.banner.hide()
            self.bar.run(dress_job(Workshop.of(self.ctx), same, choices, self.ctx.previews_dir), self._on_dressed, self._on_failed)

    def _repair(self, same: list[Replacement]) -> None:
        if not self.ctx.busy:
            self.banner.hide()
            self.bar.run(repair_job(Workshop.of(self.ctx), same, self.ctx.previews_dir), self._on_repaired, self._on_failed)

    def _on_repaired(self, done: list[Replacement]) -> None:
        self.ctx.replacementsChanged.emit()
        self.banner.show_message("ok", tr("« {0} » est réparé. Si Shinri Trial est ouvert, relancez-le.", done[0].model))

    def _on_dressed(self, done: list[Replacement]) -> None:
        first = max(done, key=lambda r: len(r.switches))
        lines = outfit_lines(first.character, first.accessories or [], first.choices, [(r.outfit, r.switches) for r in done])
        self.ctx.replacementsChanged.emit()
        self.banner.show_message("ok", " ".join([tr("Accessoires de « {0} » à jour.", first.model), *lines, tr("Si le jeu est ouvert, relancez-le.")]))

    def _sprites_row(self, replacement: Replacement) -> QVBoxLayout:
        column = QVBoxLayout()
        column.setSpacing(8)
        main = [c for c in replacement.sprites if not c.follows]
        row = QHBoxLayout()
        row.setSpacing(10)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(section_label(tr("Sprites de procès")))
        outfit = f"\n{replacement.outfit}" if replacement.outfit_id else ""
        icons = len(replacement.sprites) - len(main)
        created = "" if not icons else (tr(" Sa petite icône a été refaite.") if icons == 1 else tr(" Leurs {0} petites icônes ont été refaites.", icons))
        texts.addWidget(hint_label(tr("Provenance : {0}.{1}{2}", origins_text([c.origin for c in main]), created, outfit)))
        old = len(replacement.old_framings)
        if old:
            texts.addWidget(text_label(
                counted(
                    old, "⚠  1 image vient d'une version précédente du logiciel : le personnage peut y être trop petit ou décalé.",
                    "⚠  {0} images viennent d'une version précédente du logiciel : le personnage peut y être trop petit ou décalé.",
                ), "warning",
            ))
        row.addLayout(texts, 1)
        if old:
            again = make_button(tr("Recadrer automatiquement"), "small", tooltip=tr("Vous verrez le résultat avant de l'appliquer"))
            again.setObjectName(f"reframe:{replacement.character_id}")
            set_property(again, "highlight", "yes")
            again.clicked.connect(lambda: self.reframeRequested.emit(replacement.character_id, replacement.outfit_id))
            row.addWidget(again, 0, Qt.AlignmentFlag.AlignTop)
        self._add_buttons(row, replacement.character_id, SPRITES, [c.origin for c in main])
        restore = make_button(tr("Restaurer tous les sprites"), "small")
        restore.setObjectName("restoreSprites")
        restore.clicked.connect(lambda: self._restore_slots(replacement, None))
        row.addWidget(restore, 0, Qt.AlignmentFlag.AlignTop)
        column.addLayout(row)
        host = QWidget()
        flow = FlowLayout(host, 12)
        folder = self._folder(replacement)
        for change in main:
            tile = SpriteTile(change, folder.title(change.slot) if folder is not None else change.slot.label)
            tile.restore.clicked.connect(lambda _checked=False, slot=change.slot: self._restore_slots(replacement, slot))
            tile.view.clicked.connect(lambda: self.editRequested.emit(replacement.character_id, SPRITES))
            self._tiles[replacement.folder, change.slot] = tile
            flow.addWidget(tile)
        column.addWidget(host)
        return column

    def _folder(self, replacement: Replacement) -> SpriteFolder | None:
        """Images d'origine de cette tenue, quand les fichiers du jeu ont été lus."""
        catalog = self._game.catalog
        character = catalog.character(replacement.character_id) if catalog is not None else None
        outfit = character.outfit(replacement.outfit_id) if character is not None else None
        return sprite_folder(catalog, outfit.sprites) if outfit is not None else None

    def _add_buttons(self, row: QHBoxLayout, character_id: str, view: int, origins: list[Origin]) -> None:
        pages = list(dict.fromkeys(o.workshop_id for o in origins if o.workshop_id))
        if pages:
            page = make_button(tr("Page Workshop"), "flat")
            page.clicked.connect(lambda: open_workshop_pages(pages))
            row.addWidget(page, 0, Qt.AlignmentFlag.AlignTop)
        change = make_button(tr("Modifier"), "small")
        change.clicked.connect(lambda: self.editRequested.emit(character_id, view))
        row.addWidget(change, 0, Qt.AlignmentFlag.AlignTop)

    def _on_previews(self, images: dict[tuple[str, Slot], Shown]) -> None:
        for key, tile in self._tiles.items():
            tile.view.set_picture(images.get(key))

    def _show_portraits(self) -> None:
        for character_id, thumb in self._portraits.items():
            thumb.show_image(self._game.portraits.get(character_id))

    def _on_busy(self, busy: bool) -> None:
        self._canvas.setEnabled(not busy)
        for button in (self.btn_refresh, self.btn_open, self.btn_code, self.btn_collect):
            button.setEnabled(not busy)
        self.btn_export.setEnabled(not busy and bool(self._active or self.resources))

    # ------------------------------------------------------------------ restaurer

    def _restore(self, job: Job) -> None:
        if not self.ctx.busy:
            self.banner.hide()
            self.bar.run(job, self._on_restored, self._on_failed)

    def _restore_slots(self, replacement: Replacement, slot: Slot | None) -> None:
        slots = None if slot is None else [slot]
        shop = Workshop.of(self.ctx)
        self._restore(restore_job(shop, replacement.character_id, sprites=(replacement.outfit_id, slots)))

    def restore_all(self, character_id: str) -> None:
        found = [r for r in self._active if r.character_id == character_id]
        if found and self._confirm(found[0].character, summary(found)):
            self._restore(restore_job(Workshop.of(self.ctx), character_id))

    def _confirm(self, name: str, what: str, *, what_for: str = "") -> bool:
        """Boîte de dialogue (remplacée dans les tests)."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle(tr("Tout restaurer"))
        box.setText(f"{name}\n{what_for}" if what_for else tr("Rendre à {0} son apparence d'origine ?", name))
        box.setInformativeText(tr("Sera retiré : {0}. Vos images et les addons du Workshop ne sont pas touchés.", what))
        yes = box.addButton(tr("Tout restaurer"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("Annuler"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is yes

    def _on_restored(self, message: str) -> None:
        self.ctx.replacementsChanged.emit()
        self.banner.show_message("ok", tr("{0} Si le jeu est ouvert, relancez-le.", message))

    def _on_failed(self, message: str, cancelled: bool) -> None:
        self.refresh()
        self.banner.show_message("info" if cancelled else "err", tr("{0}\nRien n'a été changé.", message))
