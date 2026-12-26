"""Onglet « Remplacements » : ce qui est remplacé en ce moment, d'où cela vient, et comment revenir en arrière."""

from __future__ import annotations

from collections import Counter

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QMessageBox, QStackedLayout, QVBoxLayout, QWidget

from ..core.environment import normalize_addons_dir
from ..core.replacements import Layer, Origin, Replacement, SpriteChange, active_replacements
from ..core.sprites import Slot, SpriteFolder
from .addons_tab import format_date
from .context import AppContext
from .game import GameWatcher
from .links import open_workshop_pages
from .pictures import PictureView, Shown
from .replace_jobs import Workshop, applied_previews_job, restore_job, sprite_folder
from .replace_tab import MODEL, SPRITES, summary
from .replace_widgets import JobBar
from .widgets import (
    Banner,
    FlowLayout,
    Thumb,
    clear_layout,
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
    parts = [f"{n} image{'s' if n > 1 else ''} de {where}" for where, n in counts.most_common(3)]
    rest = len(counts) - len(parts)
    return ", ".join(parts) + (f" et {rest} autre(s) provenance(s)" if rest else "")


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
        self.restore = make_button("Restaurer l'original", "link")
        self.setToolTip(f"{title} : {change.origin.describe()}\nDepuis le {format_date(change.applied_at)}")
        layout.addWidget(self.view)
        layout.addWidget(name)
        layout.addWidget(self.restore, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)


class ReplacementsTab(QWidget):
    editRequested = Signal(str, int)  # personnage, vue (modèle ou sprites)

    def __init__(self, ctx: AppContext, game: GameWatcher, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx, self._game = ctx, game
        self._active: list[Replacement] = []
        self._tiles: dict[tuple[str, Slot], SpriteTile] = {}
        self._portraits: dict[str, Thumb] = {}
        self.cards: dict[str, QFrame] = {}
        self._viewer = LatestTask(ctx, self)
        self._viewer.done.connect(self._on_previews)
        self._build()
        ctx.replacementsChanged.connect(self.refresh)
        ctx.settingsChanged.connect(self.refresh)
        ctx.busyChanged.connect(self._on_busy)
        game.loaded.connect(lambda _catalog: self.refresh() if self.isVisible() else None)
        game.portraitsReady.connect(self._show_portraits)

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 14)
        root.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(section_label("Personnages remplacés"))
        top.addStretch(1)
        self.btn_refresh = make_button("Actualiser", "flat")
        top.addWidget(self.btn_refresh)
        root.addLayout(top)
        self.banner = Banner()
        root.addWidget(self.banner)

        placeholder = QFrame()
        placeholder.setProperty("role", "empty")
        empty_layout = QVBoxLayout(placeholder)
        empty = hint_label(
            "Aucun personnage remplacé : tous ont leur apparence d'origine.\n"
            "Utilisez l'onglet « Remplacer un personnage » pour changer un modèle 3D ou des sprites de procès."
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
                "Restaurer retire seulement les fichiers créés par ce logiciel. Les fichiers du jeu, du Steam Workshop et de vos "
                "autres addons ne sont jamais modifiés."
            )
        )
        self.btn_refresh.clicked.connect(self.refresh)

    # ------------------------------------------------------------------ contenu

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh()
        self._game.refresh()

    def refresh(self) -> None:
        addons_dir = normalize_addons_dir(self.ctx.settings.shinri_addons_dir)
        self._active = active_replacements(addons_dir)
        self.banner.hide()  # le message précédent ne correspond peut-être plus à ce qui est affiché
        clear_layout(self._list)
        self._tiles.clear()
        self._portraits.clear()
        self.cards.clear()
        groups: dict[str, list[Replacement]] = {}
        for replacement in self._active:
            groups.setdefault(replacement.character_id, []).append(replacement)
        for character_id, found in sorted(groups.items(), key=lambda item: item[1][0].character):
            card = self._card(character_id, found)
            self.cards[character_id] = card
            self._list.addWidget(card)
        self._list.addStretch(1)
        self._stack.setCurrentIndex(1 if groups else 0)
        self._show_portraits()
        self._on_busy(self.ctx.busy)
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
        names.addWidget(hint_label(f"Remplacé : {summary(found)}"))
        everything = make_button("Tout restaurer", "danger", tooltip="Retrouver toute l'apparence d'origine de ce personnage")
        everything.setObjectName("restoreAll")
        everything.clicked.connect(lambda: self.restore_all(character_id))
        head.addWidget(portrait)
        head.addLayout(names, 1)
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

    def _problems(self, found: list[Replacement]) -> list[str]:
        addons_dir = normalize_addons_dir(self.ctx.settings.shinri_addons_dir)
        lines = []
        missing = sum(r.missing(addons_dir) for r in found) if addons_dir is not None else 0
        if missing:
            lines.append(f"{missing} fichier(s) ont disparu du dossier du jeu. Refaites ce remplacement, ou restaurez l'original.")
        catalog = self._game.catalog
        if catalog is not None and any(r.outdated(catalog) for r in found):
            lines.append("Le jeu a changé les fichiers de ce personnage : ce remplacement n'a plus d'effet. Refaites-le.")
        return lines

    def _model_row(self, same: list[Replacement]) -> QHBoxLayout:
        first = same[0]
        row = QHBoxLayout()
        row.setSpacing(10)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(section_label("Modèle 3D"))
        texts.addWidget(text_label(first.model, "headline"))
        names = ", ".join(r.outfit for r in same)
        arms = "bras remplacés aussi" if first.arms else "bras d'origine"
        texts.addWidget(hint_label(f"Provenance : {first.origin.describe()}\n{names} · {arms} · depuis le {format_date(first.applied_at)}"))
        for note in first.notes[:3]:
            texts.addWidget(text_label(f"⚠  {note}", "warning"))
        row.addLayout(texts, 1)
        self._add_buttons(row, first.character_id, MODEL, [first.origin])
        restore = make_button("Restaurer le modèle d'origine", "small")
        restore.setObjectName("restoreModel")
        restore.clicked.connect(lambda: self._restore(restore_job(Workshop.of(self.ctx), first.character_id, model=[r.outfit_id for r in same])))
        row.addWidget(restore, 0, Qt.AlignmentFlag.AlignTop)
        return row

    def _sprites_row(self, replacement: Replacement) -> QVBoxLayout:
        column = QVBoxLayout()
        column.setSpacing(8)
        main = [c for c in replacement.sprites if not c.follows]
        row = QHBoxLayout()
        row.setSpacing(10)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(section_label("Sprites de procès"))
        outfit = f"\n{replacement.outfit}" if replacement.outfit_id else ""
        icons = len(replacement.sprites) - len(main)
        created = "" if not icons else (" Sa petite icône a été refaite." if icons == 1 else f" Leurs {icons} petites icônes ont été refaites.")
        texts.addWidget(hint_label(f"Provenance : {origins_text([c.origin for c in main])}.{created}{outfit}"))
        row.addLayout(texts, 1)
        self._add_buttons(row, replacement.character_id, SPRITES, [c.origin for c in main])
        restore = make_button("Restaurer tous les sprites", "small")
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
            page = make_button("Page Workshop", "flat")
            page.clicked.connect(lambda: open_workshop_pages(pages))
            row.addWidget(page, 0, Qt.AlignmentFlag.AlignTop)
        change = make_button("Modifier", "small")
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
        self.btn_refresh.setEnabled(not busy)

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

    def _confirm(self, name: str, what: str) -> bool:
        """Boîte de dialogue (remplacée dans les tests)."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle("Tout restaurer")
        box.setText(f"Rendre à {name} son apparence d'origine ?")
        box.setInformativeText(f"Sera retiré : {what}. Vos images et les addons du Workshop ne sont pas touchés.")
        yes = box.addButton("Tout restaurer", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Annuler", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is yes

    def _on_restored(self, message: str) -> None:
        self.ctx.replacementsChanged.emit()
        self.banner.show_message("ok", f"{message} Si le jeu est ouvert, relancez-le.")

    def _on_failed(self, message: str, cancelled: bool) -> None:
        self.refresh()
        self.banner.show_message("info" if cancelled else "err", f"{message}\nRien n'a été changé.")
