"""« Sprites de procès » : la fiche d'un personnage, image par image.

Chaque image du jeu a sa carte, dans l'un de ces trois états : originale, modification en attente, ou active. Choisir une
image la met en attente ; « Appliquer les changements » la rend active ; « Restaurer l'original » revient en arrière.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterable

from PySide6.QtCore import QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QMenu, QMessageBox, QStackedLayout, QStackedWidget, QVBoxLayout, QWidget,
)

from ..core.characters import HOSTS, Character, Outfit
from ..core.content import FolderContent
from ..core.environment import normalize_addons_dir
from ..core.errors import SamError
from ..core.game_files import Catalog
from ..core.images import IMAGE_SUFFIXES, UnreadableImageError
from ..core.kept_images import FOLDER as IMAGES, KeptImages
from ..core.originals import Original
from ..core.placement import Framing, Measure
from ..core.replacements import Layer, Origin, Replacement, SpriteChange, SpritePlan, active_replacements, describe_slots
from ..core.reserve import Reserve, Target
from ..core.sprite_builder import Reframed, SpriteSource, family_of, icon_of
from ..core.sprites import (
    HOST_INTERRUPTION_WINDOW, INTERRUPTION_WINDOW, OPTIONAL, TALL, Group, Slot, SpriteFolder, complete_debate,
    fill_interruptions, guess_slots, needs_whole_debate,
)
from ..core.workshop_addon import OpenedAddon
from ..i18n import counted, tr
from .compare_dialog import CompareDialog, Pair
from .context import AppContext
from .cutout_dialog import CutoutDialog
from .framing_dialog import FramingDialog
from .game import GameWatcher
from .originals import OriginalSaver
from .photos import Photo, examine_job, read_photo
from .picture_grid import Choice, ChoiceDialog
from .renderer import Renderer
from .replace_jobs import (
    Look, PlanResult, SpriteOrder, Workshop, apply_sprites_job, full_pair_job, look_job, plan_sprites_job, recover_job,
    reframe_job, restore_job, shown_file, sprite_folder, stage_job,
)
from .replace_widgets import SEE_IN_GAME, JobBar, Recap, origins_text
from .sprite_cards import CardArea, Draft, LookBar, PairCard, Section, State, dropped_files, origin_text
from .sprite_import import ImportPage
from .switch import Row, SwitchActions, SwitchCard
from .widgets import Banner, FlowLayout, hint_label, make_button, section_label, set_tip
from .workers import Job, LatestTask

@dataclass(frozen=True)
class _Before:
    """Une expression, telle qu'elle était avant « Tout recadrer automatiquement »."""

    draft: Draft
    framing: Framing | None
    waiting: bool  # elle était déjà en attente : sinon, c'est l'image en place


FROM_PC, FROM_PACK, FROM_OTHER_PACK = "pc", "pack", tr("autre pack")
_FILTER = tr("Images (") + " ".join(f"*{suffix}" for suffix in IMAGE_SUFFIXES) + ")"
_INTERRUPTION = tr("L'image en biais qui traverse l'écran quand ce personnage interrompt un débat.")


@dataclass
class Sheet:
    """La tenue affichée : ses images d'origine, et celles que le jeu montre à la place."""

    character: Character | None = None
    outfit: Outfit | None = None
    target: SpriteFolder = field(default_factory=lambda: SpriteFolder(""))
    look: Look = field(default_factory=Look)
    current: Replacement | None = None  # remplacement en place, d'après le dossier du jeu
    active: dict[Slot, SpriteChange] = field(default_factory=dict)  # ce qu'il change
    loading: bool = False

    @property
    def key(self) -> tuple[str, str]:
        return (self.character.id, self.outfit.id) if self.character and self.outfit else ("", "")

    def accepts(self, slot: Slot) -> bool:
        return slot in self.target.images or slot.kind in OPTIONAL

    def optional(self) -> list[Slot]:
        """Images que le jeu affiche dès qu'elles existent, et que ce personnage n'a pas."""
        slots = [Slot("ct_objection")]
        if needs_whole_debate(self.target):
            slots += [Slot("scrum_sprite", n) for n in range(1, 5)]
        return [slot for slot in slots if slot not in self.target.images]

    def visible_part(self, slot: Slot) -> list[tuple[float, float]] | None:
        if slot.kind != "ct_argue" or self.character is None:
            return None
        return HOST_INTERRUPTION_WINDOW if self.character.series == HOSTS else INTERRUPTION_WINDOW


class SpritesPanel(QWidget):
    applied = Signal(object)  # Character
    pendingChanged = Signal()
    lookChanged = Signal()  # une image d'origine vient d'être lue
    modelsOffered = Signal(object)  # OpenedAddon : ses modèles peuvent servir dans l'autre vue

    def __init__(self, ctx: AppContext, game: GameWatcher, bar: JobBar, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx, self.game, self.bar = ctx, game, bar
        self.sheet = Sheet()
        self._catalog: Catalog | None = None
        self._drafts: dict[tuple[str, str], dict[Slot, Draft]] = {}  # gardés quand on change de personnage
        self._wanted: Slot | None = None  # emplacement pour lequel on ouvre un pack
        self._reframe_wanted: tuple[str, str] | None = None  # tenue à recadrer dès que possible
        self._before: dict[tuple[str, str], dict[Slot, _Before]] = {}  # par tenue : cadrages d'avant « Tout recadrer »
        self._more = False  # montrer aussi les images que le personnage n'a pas
        self._icons: Section | None = None
        self._interruption: Section | None = None
        self._expressions: Section | None = None
        self._compare: CompareDialog | None = None
        self._planned: tuple[list[str], list] | None = None  # derniers détails du récapitulatif
        self._done = False
        self._folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
        self.renderer = Renderer(ctx, game, self._company, self)
        self.renderer.ready.connect(self._on_rendered)
        self._planner = LatestTask(ctx, self, delay=60)
        self._planner.done.connect(self._on_planned)
        self._reader = LatestTask(ctx, self)
        self._reader.item.connect(self._on_look_item)
        self._reader.done.connect(self._on_look)
        self.setAcceptDrops(True)
        self._build()
        ctx.busyChanged.connect(self._on_busy)
        ctx.replacementsChanged.connect(self._on_replacements)
        self._changed()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)
        self.look_bar = LookBar(self.ctx)  # placée par l'onglet, à côté du choix de la vue
        self.outfit_row = QWidget()
        outfits = QHBoxLayout(self.outfit_row)
        outfits.setContentsMargins(0, 0, 0, 0)
        outfits.setSpacing(12)
        self.outfit_combo = QComboBox()
        set_tip(self.outfit_combo, tr("La tenue dont vous changez les images"))
        self.outfit_combo.setMinimumWidth(220)
        outfits.addWidget(section_label(tr("Tenue")))
        outfits.addWidget(self.outfit_combo)
        outfits.addWidget(hint_label(tr("Chaque tenue a ses propres images : choisissez celle que vous portez en jeu.")), 1)
        self.outfit_row.hide()
        root.addWidget(self.outfit_row)
        self.pages = QStackedWidget()
        self.board = self._build_board()
        self.importer = ImportPage(self)
        self.link = self.importer.link
        self.pages.addWidget(self.board)
        self.pages.addWidget(self.importer)
        root.addWidget(self.pages, 1)
        self.outfit_combo.activated.connect(lambda _index: self._open_sheet())
        self.importer.prepared.connect(self._on_prepared)
        self.importer.closed.connect(self.show_board)
        self.importer.modelsOffered.connect(self.modelsOffered)
        self.link.opened.connect(self._on_pack_opened)

    def _build_board(self) -> QWidget:
        board = QWidget()
        layout = QVBoxLayout(board)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.switches = SwitchActions(self.ctx, self, self.bar)
        self.sets = SwitchCard(self.switches)
        tools_host = QWidget()
        tools = FlowLayout(tools_host, 12, even=True)
        self.btn_pack = make_button(tr("Importer un pack"), "accent", tooltip=tr("Un addon de sprites du Workshop"))
        self.btn_files = make_button(
            tr("Importer des images de mon PC"), tooltip=tr("PNG, JPG ou WebP, une ou plusieurs à la fois. Vous pouvez aussi les glisser ici.")
        )
        self.remove_box = QCheckBox(tr("Supprimer le fond des images"))
        self.remove_box.setChecked(self.ctx.settings.remove_background)
        set_tip(self.remove_box, tr("Automatiquement, pour les images de votre PC. Un fond déjà transparent est conservé tel quel."))
        self.btn_originals = make_button(tr("Enregistrer tous les originaux…"), "flat", tooltip=tr(
            "Copier toutes les images de cette tenue dans un nouveau dossier de votre PC, en PNG, à leur vraie taille. Vous pourrez les "
            "modifier, puis les remettre toutes d'un coup."
        ))
        for widget in (self.btn_pack, self.btn_files, self.btn_originals, self.remove_box):
            tools.addWidget(widget)
        layout.addWidget(tools_host)
        self.empty = hint_label("")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.area = CardArea(self.look_bar, header=self.sets)  # les cartes gardent toute la hauteur
        host = QWidget()
        self._stack = QStackedLayout(host)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(self.empty)
        self._stack.addWidget(self.area)
        layout.addWidget(host, 1)
        self.banner = Banner()
        layout.addWidget(self.banner)
        self.recap = Recap()
        layout.addWidget(self.recap)
        self.btn_pack.clicked.connect(lambda: self.show_import())
        self.btn_files.clicked.connect(self.choose_files)
        self.originals = OriginalSaver(self.ctx, self, self.bar, self.banner)
        self.btn_originals.clicked.connect(self.copy_originals)
        self.area.copyRequested.connect(self.copy_original)
        self.remove_box.clicked.connect(self.set_removal)
        self.area.enlarged.connect(self.compare)
        self.area.picked.connect(self.pick)
        self.area.undone.connect(self.undo)
        self.area.backdropKept.connect(lambda slot, on: self.keep_backdrop(self.drafts[slot].photo, on))
        self.area.backdropRequested.connect(self.retouch)
        self.area.framingRequested.connect(self.adjust)
        self.area.filesDropped.connect(lambda slot, paths: self.add_files(paths, slot))
        self.recap.confirmed.connect(self.apply)
        self.recap.discarded.connect(self.discard)
        return board

    def _on_busy(self, busy: bool) -> None:
        self._refresh_buttons()
        if not busy:
            QTimer.singleShot(0, self._reframe_asked)

    # ------------------------------------------------------------------ pages

    @property
    def importing(self) -> bool:
        return self.pages.currentWidget() is self.importer

    def show_board(self) -> None:
        self._wanted = None
        if self.importing:
            self.pages.setCurrentWidget(self.board)
            self._changed()
        self.renderer.forget(d.source for drafts in self._drafts.values() for d in drafts.values())

    def show_import(self, wanted: Slot | None = None) -> None:
        """Import d'un pack du Workshop. ``wanted`` : le joueur n'y cherche qu'une image."""
        if not self._ready():
            return
        self._wanted = wanted
        self.pages.setCurrentWidget(self.importer)
        self.importer.show_pack()

    def open_addon(self, addon: OpenedAddon) -> None:
        """Addon déjà analysé dans l'autre vue : inutile de recoller son lien."""
        self._wanted = None
        self.link.edit.setText(addon.workshop_id)
        self.pages.setCurrentWidget(self.importer)
        self.importer.use_addon(addon)

    def _on_pack_opened(self, _addon: OpenedAddon) -> None:
        if self._wanted is not None and self.importer.pack_images:
            QTimer.singleShot(0, self._pick_wanted)

    def _pick_wanted(self) -> None:
        wanted, self._wanted = self._wanted, None
        if wanted is not None and self._pick_in_pack(wanted):
            self.show_board()
            self.area.show_card(wanted)

    def _ready(self) -> bool:
        if self.sheet.target.images:
            return True
        self.banner.show_message(
            "warn", tr("Choisissez d'abord un personnage dans la liste de gauche.") if self.sheet.character is None else self.empty.text()
        )
        return False

    # ------------------------------------------------------------------ personnage et tenue

    @property
    def outfit(self) -> Outfit | None:
        return self.outfit_combo.currentData()

    @property
    def drafts(self) -> dict[Slot, Draft]:
        """Modifications en attente pour la tenue affichée."""
        return self._drafts.setdefault(self.sheet.key, {})

    def pending_count(self) -> int:
        """Modifications en attente, tous personnages confondus."""
        return sum(len(drafts) for drafts in self._drafts.values())

    def pending_by_character(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for (character_id, _outfit), drafts in self._drafts.items():
            if drafts:
                counts[character_id] = counts.get(character_id, 0) + len(drafts)
        return counts

    def set_character(self, character: Character | None) -> None:
        if character == self.sheet.character and self.game.catalog is self._catalog:
            return
        before = self.outfit if character is not None and character == self.sheet.character else None
        self._catalog = self.game.catalog
        folders: dict[str, list[Outfit]] = {}  # deux tenues peuvent partager les mêmes sprites
        for outfit in character.outfits if character else ():
            if outfit.sprites:
                folders.setdefault(outfit.sprites, []).append(outfit)
        self.outfit_combo.clear()
        for outfits in folders.values():
            self.outfit_combo.addItem(", ".join(o.name for o in outfits), outfits[0])
        if before is not None:
            self.outfit_combo.setCurrentIndex(max(0, self.outfit_combo.findText(before.name, Qt.MatchFlag.MatchStartsWith)))
        self.outfit_row.setVisible(len(folders) > 1)
        self.sheet = Sheet(character)
        self._open_sheet()

    def _open_sheet(self) -> None:
        """Affiche les images de cette tenue. Ses modifications en attente sont encore là."""
        outfit, catalog = self.outfit, self.game.catalog
        found = sprite_folder(catalog, outfit.sprites) if outfit is not None and catalog is not None else SpriteFolder("")
        self.sheet = Sheet(self.sheet.character, outfit, found, loading=bool(found.images))
        self._done = self._more = False
        self._planned = None
        self.banner.hide()
        self.renderer.set_outfit(outfit)
        self._find_active()
        self._fill_board()
        self._read_look()
        if self.importing:
            self.importer.retarget()
        self._changed()
        QTimer.singleShot(0, self._reframe_asked)

    def _find_active(self) -> None:
        """Relit ce qui est en place : c'est décrit dans le dossier du jeu lui-même."""
        sheet = self.sheet
        sheet.current = next(
            (r for r in active_replacements(self._addons_dir)
             if r.layer is Layer.SPRITES and (r.character_id, r.outfit_id) == sheet.key), None,
        )
        sheet.active = {change.slot: change for change in sheet.current.sprites} if sheet.current else {}
        sheet.look.replaced = {slot: picture for slot, picture in sheet.look.replaced.items() if slot in sheet.active}
        rows = [self._row_of(sheet.current, Target((sheet.current.folder,)), sheet.current.applied_at)] if sheet.current else []
        for saved in Reserve(self.ctx.data_dir).all():
            if saved.sprites is not None and (saved.sprites.character_id, saved.sprites.outfit_id) == sheet.key:
                rows.append(self._row_of(saved.sprites, saved.id, saved.saved_at))
        self.sets.show_rows(rows)

    @staticmethod
    def _row_of(sprites: Replacement, key: Target | str, date: str) -> Row:
        main = [change for change in sprites.sprites if not change.follows]
        return Row(counted(len(main), "1 image remplacée", "{0} images remplacées"), [origins_text([c.origin for c in main])], key, date)

    @property
    def _addons_dir(self) -> Path | None:
        return normalize_addons_dir(self.ctx.settings.shinri_addons_dir)

    @property
    def _applied_folder(self) -> Path | None:
        """Dossier du remplacement en place."""
        addons_dir, current = self._addons_dir, self.sheet.current
        return addons_dir / current.folder if addons_dir is not None and current is not None else None

    def _read_look(self) -> None:
        """Lit les images du personnage : celles d'origine (une seule fois), et celles déjà remplacées."""
        catalog, sheet = self.game.catalog, self.sheet
        if catalog is None or sheet.outfit is None or not sheet.target.images:
            return
        self._reader.request(look_job(catalog, sheet.outfit, sheet.current, self._addons_dir, set(sheet.look.originals)))

    def _on_look_item(self, key: str, kind: str, info: dict) -> None:
        slot, look = Slot.parse(key), self.sheet.look
        assert slot is not None
        (look.originals if kind == "original" else look.replaced)[slot] = info["shown"]
        self._refresh_card(slot)
        if kind == "original":
            if self.importing:
                self.importer.on_original(slot)
            self.lookChanged.emit()
        self._refresh_compare(slot)

    def _on_look(self, _look: Look) -> None:
        self.sheet.loading = False
        for slot in self.area.cards:
            if slot not in self.sheet.look.originals:
                self._refresh_card(slot)

    def _on_replacements(self) -> None:
        self._find_active()
        self._read_look()
        self._changed()

    # ------------------------------------------------------------------ fiche

    def _fill_board(self) -> None:
        """Une carte par image du personnage : le visuel d'interruption d'abord, puis les expressions."""
        self.area.clear()
        self._icons = self._interruption = self._expressions = None
        sheet = self.sheet
        target = sheet.target
        self._stack.setCurrentIndex(1 if target.images else 0)
        if sheet.character is None:
            self.empty.setText(tr("Choisissez d'abord un personnage dans la liste de gauche."))
        else:
            self.empty.setText(
                tr(
                    "Les sprites de {0} sont introuvables dans les fichiers du jeu.\n"
                    "Lancez Shinri Trial une fois pour que Steam les télécharge, puis revenez ici.",
                    sheet.character.name,
                )
            )
        if not target.images:
            return
        groups = {group: self._slots_of(group) for group in Group}
        self._interruption = self._add_section(Group.INTERRUPTION.label, groups[Group.INTERRUPTION])
        self._spread = self._interruption.add_action(tr("Mettre la même image partout"))
        self._spread.clicked.connect(self._spread_interruption)
        self._expressions = self._add_section(
            f"{Group.EXPRESSIONS.label} ({len(groups[Group.EXPRESSIONS])})", groups[Group.EXPRESSIONS]
        )
        self._reframe = self._expressions.add_action(tr("Tout recadrer automatiquement"), tr(
            "Redonner la taille et la place de l'original à toutes les expressions remplacées, en attente ou déjà en place"
        ))
        self._reframe.clicked.connect(self.reframe_all)
        self._unframe = self._expressions.add_action(tr("Revenir au cadrage d'avant"), tr(
            "Remettre la taille et la place que ces images avaient avant « Tout recadrer automatiquement »"
        ))
        self._unframe.clicked.connect(self.undo_reframe)
        others = self._add_section(Group.OTHERS.label, groups[Group.OTHERS])
        if any(slot not in groups[Group.OTHERS] for slot in sheet.optional()):
            more = others.add_action(tr("Ajouter une image que ce personnage n'a pas"), tr("Objection, débat d'équipe"))
            more.clicked.connect(self._show_more)
        if groups[Group.ICONS]:
            self._icons = self.area.add_section(
                f"{Group.ICONS.label} ({len(groups[Group.ICONS])})",
                tr("Le jeu contient ces petites images, mais d'après ses scripts il ne les montre nulle part. Elles suivent toutes seules leur expression : vous pouvez les ignorer."),
                folded=True,
            )
            self._icons.unfolded.connect(self._add_icons)

    def _slots_of(self, group: Group) -> list[Slot]:
        """Images de cette rubrique : celles du personnage, celles qu'on lui a données, et celles qu'on peut lui ajouter."""
        sheet = self.sheet
        found = {*sheet.target.images, *sheet.active, *self.drafts, *(sheet.optional() if self._more else ())}
        return sorted((slot for slot in found if slot.group is group), key=lambda s: s.order)

    def _add_section(self, title: str, slots: list[Slot]) -> Section:
        section = self.area.add_section(title)
        self._add_cards(section, slots)
        return section

    def _add_cards(self, section: Section, slots: Iterable[Slot]) -> None:
        for slot in slots:
            self.area.add_card(section, slot, PairCard(slot, self.sheet.target.title(slot)))
            self._refresh_card(slot)

    def _add_icons(self) -> None:
        if self._icons is not None:
            self._add_cards(self._icons, [s for s in self._slots_of(Group.ICONS) if s not in self.area.cards])

    def _show_more(self) -> None:
        self._more = True
        self._fill_board()
        self.area.show_card(self.sheet.optional()[-1])

    def state(self, slot: Slot) -> State:
        if slot in self.drafts:
            return State.PENDING
        return State.ACTIVE if slot in self.sheet.active else State.ORIGINAL

    def _refresh_card(self, slot: Slot) -> None:
        card, sheet = self.area.cards.get(slot), self.sheet
        if card is None:
            return
        pair, draft, change = self.pair(slot), self.drafts.get(slot), sheet.active.get(slot)
        note = ""
        if draft is not None and change is not None:
            note = tr("À la place de votre image actuelle ({0})", change.origin.label)
        elif slot.kind == "ct_spriteico" and Slot("ct_sprite", slot.index) in self.drafts and not (change and not change.follows):
            note = tr("Changera avec l'expression {0}", slot.index)
        card.show_state(
            pair.state, pair.left, pair.right, pair.right_name, has_original=pair.has_original, loading=sheet.loading, note=note,
        )
        found = self.renderer.get(slot, draft.source) if draft is not None else None
        possible = self._adjustable(slot)
        card.show_photo(
            draft.photo if draft is not None else None,
            None if not possible else found.seen.transparent if found is not None and found.seen is not None else True,
        )
        card.show_framing(possible)
        card.copy_original.setVisible(slot in self.sheet.target.images and slot.group is not Group.ICONS)

    def _adjustable(self, slot: Slot) -> bool:
        """Une petite icône créée avec son expression suit le cadrage de celle-ci."""
        change = self.sheet.active.get(slot)
        return slot in self.drafts or (change is not None and not change.follows)

    def _old_framings(self) -> list[SpriteChange]:
        """Sprites placés par une version précédente, et pas encore repris."""
        current = self.sheet.current
        return [change for change in current.old_framings if change.slot not in self.drafts] if current is not None else []

    def _refresh_old_framings(self) -> None:
        if self._expressions is None:
            return
        count = len(self._old_framings())
        self._reframe.setVisible(bool(self._replaced()))
        self._unframe.setVisible(self.sheet.key in self._before)
        self._expressions.set_note("", counted(
            count, "1 image en place vient d'une version précédente du logiciel : le personnage peut y être trop petit ou décalé.",
            "{0} images en place viennent d'une version précédente du logiciel : le personnage peut y être trop petit ou décalé.",
        ) if count else "")

    def _refresh_interruption(self) -> None:
        """Le jeu montre l'un ou l'autre de ces visuels : tant qu'il en reste un d'origine, il réapparaîtra."""
        if self._interruption is None:
            return
        slots = self.sheet.target.interruptions
        if not slots:
            self._interruption.set_note(tr("Cette tenue n'a pas de visuel d'interruption dans les fichiers du jeu."))
            self._spread.hide()
            return
        left = [slot for slot in slots if self.state(slot) is State.ORIGINAL]
        several = tr(" Il en a {0} : le jeu en montre un à chaque interruption.", len(slots)) if len(slots) > 1 else ""
        partly = 0 < len(left) < len(slots)
        warning = ""
        if partly:
            names = describe_slots(left, self.sheet.target)
            warning = (
                tr("{0} sont encore d'origine : vous les verrez donc de temps en temps en jeu.", names) if len(left) > 1
                else tr("{0} est encore d'origine : vous le verrez donc de temps en temps en jeu.", names)
            )
        self._interruption.set_note(_INTERRUPTION + several, warning)
        self._spread.setVisible(partly)

    def _spread_interruption(self) -> None:
        """Le visuel déjà choisi (ou déjà en place) sert aussi pour ceux qui sont encore d'origine."""
        slots, applied = self.sheet.target.interruptions, self._applied_folder
        first = next((slot for slot in slots if self.state(slot) is not State.ORIGINAL), None)
        if first is None:
            return
        draft = self.drafts.get(first)
        if draft is None and applied is not None:
            change = self.sheet.active[first]
            source = SpriteSource((FolderContent(applied), shown_file(change)), change.origin, first.kind)
            draft = Draft(origin_text(change.origin), source)
        if draft is not None:
            self.add_drafts({slot: draft for slot in slots if self.state(slot) is State.ORIGINAL}, fill=False)

    # ------------------------------------------------------------------ comparaison en grand

    def slots(self) -> list[Slot]:
        return list(self.area.cards)

    def pair(self, slot: Slot) -> Pair:
        sheet, draft, change = self.sheet, self.drafts.get(slot), self.sheet.active.get(slot)
        right, name = sheet.look.replaced.get(slot), origin_text(change.origin) if change is not None else ""
        if draft is not None:
            found = self.renderer.get(slot, draft.source)
            right, name = found.shown if found is not None else None, draft.name
        return Pair(
            sheet.target.title(slot), sheet.look.originals.get(slot), right, name, self.state(slot),
            slot in sheet.target.images, adjustable=self._adjustable(slot),
            copy_original=(lambda: self.copy_original(slot)) if slot in sheet.target.images else None,
        )

    def full_job(self, slot: Slot) -> Job | None:
        draft = self.drafts.get(slot)
        return self.full_pair(slot, draft.source if draft is not None else None)

    def full_pair(self, slot: Slot, source: SpriteSource | None) -> Job | None:
        """(original, remplacement) en pleine définition. Sans ``source`` : celui qui est en place."""
        catalog, sheet, change, folder = self.game.catalog, self.sheet, self.sheet.active.get(slot), self._applied_folder
        if catalog is None or sheet.outfit is None:
            return None
        applied = (folder, shown_file(change)) if source is None and folder is not None and change is not None else None
        framing = self.renderer.framing(slot, source) if source is not None else None
        return full_pair_job(catalog, sheet.outfit, slot, source, applied, framing)

    def visible_part(self, slot: Slot) -> list[tuple[float, float]] | None:
        return self.sheet.visible_part(slot)

    def include(self, slot: Slot, on: bool) -> None:
        """Sans objet dans la fiche."""

    def compare(self, slot: Slot) -> None:
        self.show_compare(CompareDialog(self.ctx, self, slot, faces=self.look_bar.faces, parent=self))

    def show_compare(self, dialog: CompareDialog) -> None:
        self._compare = dialog
        self._run_dialog(dialog)
        self._compare = None
        dialog.deleteLater()

    def _run_dialog(self, dialog: QDialog) -> bool:
        """Boîte de dialogue (remplacée dans les tests)."""
        return dialog.exec() == QDialog.DialogCode.Accepted

    def _refresh_compare(self, slot: Slot | None = None) -> None:
        if self._compare is not None and self._compare.isVisible() and slot in (None, self._compare.slot):
            self._compare.refresh()

    @property
    def _host(self) -> QWidget:
        """Fenêtre sur laquelle ouvrir une boîte de dialogue."""
        return self._compare if self._compare is not None and self._compare.isVisible() else self

    # ------------------------------------------------------------------ cadrage

    def _company(self) -> dict[str, list[Measure]]:
        """Taille en jeu des images déjà choisies ou en place : les suivantes, du même pack ou dossier, auront la même."""
        found: dict[str, list[Measure]] = {}
        chosen = {**self.drafts, **(self.importer.pairs if self.importing else {})}
        framings = [(d.source.family, self.renderer.framing(slot, d.source)) for slot, d in chosen.items() if slot.kind in TALL]
        framings += [
            (family_of(change.origin), change.framing) for slot, change in self.sheet.active.items()
            if slot.kind in TALL and slot not in chosen
        ]
        for family, framing in framings:
            if framing is not None and framing.placed is not None:
                found.setdefault(family, []).append(framing.placed)
        return found

    def adjust(self, slot: Slot) -> None:
        """« Ajuster le cadrage » d'une image en attente, ou déjà en place."""
        draft = self.drafts.get(slot)
        if draft is None:
            change = self.sheet.active.get(slot)
            if change is not None:
                self._recover([change], lambda found: self._adjust_active(change, found))
            return
        others = {s: d for s, d in self.drafts.items() if s != slot}
        if self.edit_framing(slot, draft, others):
            self._changed()

    def _adjust_active(self, change: SpriteChange, found: dict[Slot, Draft]) -> None:
        draft = found.get(change.slot)
        if draft is not None and self.edit_framing(change.slot, draft, self.drafts):
            self.add_drafts({change.slot: draft}, fill=False)

    def _recover(self, changes: list[SpriteChange], then) -> None:  # noqa: ANN001
        """Images de départ de ces sprites déjà en place, prêtes à être modifiées de nouveau."""
        folder, key = self._applied_folder, self.sheet.key
        if folder is None or self.ctx.busy:
            return

        def ready(found: list[tuple[Slot, SpriteSource, bytes]]) -> None:
            if self.sheet.key != key:
                return
            by_slot = {change.slot: change for change in changes}
            drafts = {}
            for slot, source, raw in found:
                change = by_slot[slot]
                drafts[slot] = Draft(origin_text(change.origin), source, Photo.revived(change.origin, source, raw) if raw else None)
                if change.framing is not None:
                    self.renderer.set_framing(slot, source, change.framing)
            then(drafts)

        kept = KeptImages(self.ctx.data_dir / IMAGES)
        self.bar.run(recover_job(Workshop.of(self.ctx), folder, changes, kept), ready, self._on_failed)

    def edit_framing(self, slot: Slot, draft: Draft, others: dict[Slot, Draft]) -> bool:
        """Fenêtre de cadrage. ``others`` : images auxquelles le même réglage peut s'appliquer. Vrai s'il est validé."""
        catalog, sheet = self.game.catalog, self.sheet
        if catalog is None or sheet.outfit is None:
            return False
        others = {s: d for s, d in others.items() if s.kind == slot.kind}
        job = stage_job(catalog, sheet.outfit, slot, draft.source, self.renderer.framing(slot, draft.source), self._company())
        dialog = FramingDialog(
            self.ctx, sheet.target.title(slot), job, window=sheet.visible_part(slot), parent=self._host,
            ask_others=(lambda: self._ask_same(slot, draft, others)) if others else None,
        )
        accepted = self._run_dialog(dialog) and dialog.framing is not None
        if accepted:
            assert dialog.framing is not None
            self.renderer.set_framing(slot, draft.source, dialog.framing)
            for other in dialog.also:
                self.renderer.set_tweak(other, others[other].source, dialog.framing.tweak)
        dialog.deleteLater()
        return accepted

    def _ask_same(self, slot: Slot, draft: Draft, others: dict[Slot, Draft]) -> list[Slot]:
        """Expressions qui recevront le même réglage."""
        def picture(key: Slot, source: SpriteSource):  # noqa: ANN202
            found = self.renderer.get(key, source)
            return found.shown if found is not None else None

        target = self.sheet.target
        choices = [
            Choice(s, target.title(s), lambda s=s, d=d: picture(s, d.source)) for s, d in sorted(others.items(), key=lambda i: i[0].order)
        ]
        dialog = ChoiceDialog(
            tr("Appliquer ce réglage à d'autres expressions"),
            Choice(slot, target.title(slot), lambda: picture(slot, draft.source), tr("Réglage de")),
            tr("Même agrandissement et même décalage pour les expressions sélectionnées"), choices, list(others),
            several=True, toggles=True, action=tr("Appliquer le réglage"), parent=self._host,
        )
        found = dialog.chosen if self._run_dialog(dialog) else []
        dialog.deleteLater()
        return found

    def reframe_outfit(self, character_id: str, outfit_id: str) -> None:
        """Depuis « Mes modifications » : recadre cette tenue dès que sa fiche est ouverte et qu'aucune opération n'est en cours."""
        self._reframe_wanted = character_id, outfit_id
        self._find_active()
        self._reframe_asked()

    def _reframe_asked(self) -> None:
        character = self.sheet.character
        if self._reframe_wanted is None or character is None or character.id != self._reframe_wanted[0] or self.ctx.busy:
            return
        if self.sheet.key != self._reframe_wanted:
            outfits = [self.outfit_combo.itemData(n).id for n in range(self.outfit_combo.count())]
            if self._reframe_wanted[1] in outfits:
                self.outfit_combo.setCurrentIndex(outfits.index(self._reframe_wanted[1]))
                self._open_sheet()  # on revient ici juste après
                return
        self._reframe_wanted = None
        self.show_board()
        self.reframe()

    def reframe(self) -> None:
        """Reprend, avec le nouveau placement, les sprites mis en place par une version précédente."""
        def prepared(found: dict[Slot, Draft]) -> None:
            self.add_drafts(found, fill=False)
            if found:
                self.area.show_card(min(found))

        changes = self._old_framings()
        if changes:
            self._recover(changes, prepared)

    def _replaced(self) -> list[Slot]:
        """Expressions remplacées, en attente ou déjà en place."""
        return [slot for slot in self._slots_of(Group.EXPRESSIONS) if self._adjustable(slot)]

    def reframe_all(self) -> None:
        """« Tout recadrer automatiquement » : toutes les expressions d'un coup. Rien ne change en jeu avant « Appliquer »."""
        slots = self._replaced()
        waiting = {slot: self.drafts[slot] for slot in slots if slot in self.drafts}
        placed = [self.sheet.active[slot] for slot in slots if slot not in waiting]
        if placed:
            self._recover(placed, lambda found: self._measure_again(waiting, found))
        elif waiting and not self.ctx.busy:
            self._measure_again(waiting, {})

    def _measure_again(self, waiting: dict[Slot, Draft], placed: dict[Slot, Draft]) -> None:
        catalog, outfit, key = self.game.catalog, self.sheet.outfit, self.sheet.key
        if catalog is None or outfit is None:
            return
        drafts = waiting | placed
        before = {slot: self.renderer.framing(slot, draft.source) for slot, draft in drafts.items()}

        def ready(found: dict[Slot, Reframed]) -> None:
            if self.sheet.key == key:
                self._put_again({slot: _Before(drafts[slot], before[slot], slot in waiting) for slot in found}, found)

        self.bar.run(reframe_job(catalog, outfit, {s: (d.source, before[s]) for s, d in drafts.items()}), ready, self._on_failed)

    def _put_again(self, before: dict[Slot, "_Before"], found: dict[Slot, Reframed]) -> None:
        moved = {slot: again for slot, again in found.items() if again.moved}
        by_hand = sorted(slot for slot, again in moved.items() if again.by_hand)
        if by_hand:
            too = self._ask_by_hand(by_hand)
            if too is None:
                return
            if not too:
                moved = {slot: again for slot, again in moved.items() if slot not in by_hand}
        if not moved:
            self.banner.show_message("info", tr("Rien à recadrer : ces expressions ont déjà la taille et la place de l'original."))
            return
        self._before[self.sheet.key] = {slot: before[slot] for slot in moved}
        for slot, again in moved.items():
            self.renderer.set_framing(slot, before[slot].draft.source, again.framing)
        self.add_drafts({slot: before[slot].draft for slot in moved}, fill=False)
        self.banner.show_message(
            "ok", counted(len(moved), "1 expression recadrée.", "{0} expressions recadrées.") + " "
            + tr("Vérifiez-les, puis cliquez sur « Appliquer les changements »."), tr("Revenir au cadrage d'avant"), self.undo_reframe,
        )

    def _ask_by_hand(self, slots: list[Slot]) -> bool | None:
        """Vrai : recadrer aussi ces images, que le joueur a réglées lui-même. None : ne toucher à rien."""
        box = QMessageBox(self._host)
        box.setIcon(QMessageBox.Icon.Question)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle(tr("Tout recadrer automatiquement"))
        box.setText(counted(
            len(slots), "Vous avez réglé vous-même le cadrage d'une expression. La recadrer aussi ?",
            "Vous avez réglé vous-même le cadrage de {0} expressions. Les recadrer aussi ?",
        ))
        box.setInformativeText(describe_slots(slots, self.sheet.target) + "\n" + tr("Vous pourrez revenir au cadrage d'avant."))
        too = box.addButton(tr("Tout recadrer"), QMessageBox.ButtonRole.AcceptRole)
        set_tip(too, tr("Vos réglages sont remplacés par le placement automatique"))
        rest = box.addButton(tr("Garder mes réglages"), QMessageBox.ButtonRole.ActionRole)
        set_tip(rest, tr("Recadrer seulement les autres expressions"))
        box.addButton(tr("Annuler"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(rest)
        box.exec()
        return {too: True, rest: False}.get(box.clickedButton())

    def undo_reframe(self) -> None:
        """Remet les cadrages d'avant, même si les images ont été appliquées entre-temps."""
        before = self._before.pop(self.sheet.key, {})
        placed = []
        for slot, old in before.items():
            draft, change = self.drafts.get(slot), self.sheet.active.get(slot)
            if draft is not None and draft.source is old.draft.source:
                if old.waiting:
                    self._frame_like(slot, draft, old.framing)
                else:
                    del self.drafts[slot]  # l'image en place, elle, n'a pas bougé
            elif draft is None and change is not None and old.framing is not None and change.framing != old.framing:
                placed.append(change)

        def recovered(found: dict[Slot, Draft]) -> None:
            for slot, draft in found.items():
                self._frame_like(slot, draft, before[slot].framing)
            self.add_drafts(found, fill=False)
            self.banner.show_message("info", tr("Ancien cadrage rétabli.") + " " + tr("Cliquez sur « Appliquer les changements » pour le remettre en jeu."))

        self._changed()
        self.banner.show_message("info", tr("Ancien cadrage rétabli."))
        if placed:
            self._recover(placed, recovered)

    def _frame_like(self, slot: Slot, draft: Draft, framing: Framing | None) -> None:
        if framing is not None:
            self.renderer.set_framing(slot, draft.source, framing)
        else:
            self.renderer.drop_framing(slot, draft.source)

    # ------------------------------------------------------------------ enregistrer les images d'origine

    def _original(self, slot: Slot) -> Original:
        return Original(self.sheet.target.images[slot], self.sheet.target.copy_name(slot))

    def copy_original(self, slot: Slot) -> None:
        """« Enregistrer l'original » : l'image du jeu en PNG, à sa vraie taille."""
        catalog, character = self.game.catalog, self.sheet.character
        if catalog is not None and character is not None and slot in self.sheet.target.images:
            original = self._original(slot)
            self.originals.save_one(catalog.game, replace(original, name=f"{character.name} - {original.name}"))

    def copy_originals(self) -> None:
        """Toutes les images de cette tenue. Les petites icônes suivent leur expression : inutile de les copier."""
        catalog, character, outfit = self.game.catalog, self.sheet.character, self.sheet.outfit
        if catalog is None or character is None or outfit is None:
            return
        slots = sorted(slot for slot in self.sheet.target.images if slot.group is not Group.ICONS)
        name = character.name if outfit.is_base else f"{character.name} - {outfit.name}"
        self.originals.save_all(catalog.game, tr("{0} (originaux)", name), [self._original(slot) for slot in slots])

    # ------------------------------------------------------------------ choisir une image

    def pick(self, slot: Slot) -> None:
        where = self._ask_where()
        if where == FROM_PC:
            path, _filter = QFileDialog.getOpenFileName(
                self._host, tr("Nouvelle image : {0}", self.sheet.target.title(slot)), self._folder, _FILTER
            )
            if path:
                self._folder = str(Path(path).parent)
                self.add_files([Path(path)], slot)
        elif where == FROM_PACK:
            self._pick_in_pack(slot)
        elif where == FROM_OTHER_PACK:
            if self._compare is not None:
                self._compare.accept()
            self.show_import(slot)

    def _ask_where(self) -> str:
        """Menu sous le bouton « Choisir une image » (remplacé dans les tests)."""
        menu = QMenu(self._host)
        actions = {menu.addAction(tr("Une image de mon PC…")): FROM_PC}
        if self.importer.pack_images and self.importer.addon is not None:
            title = self.importer.addon.title
            shown = title if len(title) < 40 else title[:38] + "…"
            actions[menu.addAction(tr("Une image du pack « {0} »…", shown).replace("&", "&&"))] = FROM_PACK
            actions[menu.addAction(tr("Une image d'un autre pack du Workshop…"))] = FROM_OTHER_PACK
        else:
            actions[menu.addAction(tr("Une image d'un pack du Workshop…"))] = FROM_OTHER_PACK
        return actions.get(menu.exec(QCursor.pos()), "")

    def _pick_in_pack(self, slot: Slot) -> bool:
        draft = self.ask_image(slot, self.importer.pack_images, self.drafts.get(slot))
        if draft is not None:
            self.add_drafts({slot: draft})
        return draft is not None

    def choose_files(self) -> None:
        if self._ready():
            paths, _filter = QFileDialog.getOpenFileNames(self, tr("Importer des images de mon PC"), self._folder, _FILTER)
            if paths:
                self._folder = str(Path(paths[0]).parent)
                self.add_files([Path(p) for p in paths])

    def add_files(self, paths: list[Path], slot: Slot | None = None) -> None:
        """Images du PC. Une seule : on vérifie son fond, puis on choisit ce qu'elle remplace (sauf si ``slot`` le dit déjà).
        Plusieurs : on les passe en revue dans la page d'import."""
        if not self._ready():
            return
        photos: list[Photo] = []
        problems: list[str] = []
        for path in paths:
            try:
                photos.append(read_photo(path))
            except OSError as exc:
                problems.append(tr("« {0} » : {1}", path.name, exc.strerror or exc))
        banner = self.importer.banner if self.importing else self.banner
        if problems:
            banner.show_message("err", tr("Lecture impossible. ") + tr(" ; ").join(problems))
        else:
            banner.hide()
        if len(photos) == 1 and not (self.importing and self.importer.accepts_photos):
            key = self.sheet.key
            self.examine(photos, lambda: self._place(photos[0], slot) if self.sheet.key == key else None)
        elif photos:
            self.pages.setCurrentWidget(self.importer)
            self.importer.show_photos(photos)
            self.examine(photos)

    def examine(self, photos: list[Photo], then=None) -> None:  # noqa: ANN001
        """Reconnaît le fond de ces images, et le supprime si l'option est cochée."""
        banner = self.importer.banner if self.importing else self.banner

        def finish(_result: object) -> None:
            broken = [photo for photo in photos if photo.error]
            if broken:
                names = ", ".join(tr("« {0} »", photo.name) for photo in broken[:3]) + ("…" if len(broken) > 3 else "")
                banner.show_message("err", tr("Image illisible : {0}. {1}", names, broken[0].error))
            elif then is not None:
                then()

        self.bar.run(
            examine_job(photos, self.ctx.settings.remove_background, self.ctx.segmenter), finish,
            lambda message, cancelled: banner.show_message("info" if cancelled else "err", message),
            lambda _key, _kind, _text, info: self.importer.on_photo(info["photo"]),
        )

    def _place(self, photo: Photo, slot: Slot | None) -> None:
        """Image seule : avant / après si son fond a été supprimé, puis ce qu'elle remplace."""
        if photo.cut and not self._check_backdrop(photo):
            return
        photo.cutter = None
        draft = Draft.from_photo(photo)
        if slot is None:
            guess = guess_slots([photo.name], self.sheet.target)[0]
            slots = self.ask_slots(draft, [guess] if guess is not None else [])
        else:
            slots = {slot}
        if slots:
            self.pages.setCurrentWidget(self.board)
            self.add_drafts({s: draft for s in slots})
            self.area.show_card(min(slots, key=lambda s: s.order))

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if dropped_files(event):
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        event.acceptProposedAction()
        self.add_files(dropped_files(event))

    # ------------------------------------------------------------------ boîtes de dialogue

    def ask_slots(self, draft: Draft, chosen: Iterable[Slot]) -> set[Slot]:
        """« Que remplace cette image ? » Vide si le joueur annule."""
        sheet = self.sheet
        target = sheet.target
        slots = target.interruptions + target.expressions
        slots += [s for s in target.ordered() if s.group is Group.OTHERS] + sheet.optional()
        notes = {State.PENDING: tr("en attente"), State.ACTIVE: tr("déjà remplacée"), State.ORIGINAL: ""}
        choices = [
            Choice(
                slot, target.title(slot), lambda s=slot: sheet.look.originals.get(s),
                notes[self.state(slot)] if slot in target.images else tr("ce personnage n'en a pas"),
            )
            for slot in slots
        ]
        reference = Choice(None, draft.name, lambda: self._picture(draft), tr("Votre image") if draft.photo else tr("Image du pack"))
        name = sheet.character.name if sheet.character is not None else ""
        found = self._choose(tr("Que remplace cette image ?"), reference, tr("Images de {0}", name), choices, chosen, [draft], several=True)
        return set(found)

    def ask_image(self, slot: Slot, pool: list[Draft], current: Draft | None) -> Draft | None:
        """« Quelle image du pack ? » None si le joueur annule."""
        used: dict[Origin, list[Slot]] = {}
        for other, draft in (self.importer.pairs if self.importing else self.drafts).items():
            used.setdefault(draft.source.origin, []).append(other)
        choices = [
            Choice(
                draft, draft.name, lambda d=draft: self._picture(d),
                f"→ {describe_slots(used[draft.source.origin], self.sheet.target)}" if draft.source.origin in used else "",
            )
            for draft in pool
        ]
        title = self.sheet.target.title(slot)
        reference = Choice(slot, title, lambda: self.sheet.look.originals.get(slot), tr("Image à remplacer"))
        same = [draft for draft in pool if current is not None and draft.source.origin == current.source.origin]
        found = self._choose(tr("Choisir une image du pack"), reference, tr("Images du pack"), choices, same, pool)
        return found[0] if found else None

    def _picture(self, draft: Draft):  # noqa: ANN202
        found = self.renderer.get(None, draft.source)
        return found.shown if found is not None else None

    def _choose(
        self, title: str, reference: Choice, question: str, choices: list[Choice], chosen: Iterable, drafts: list[Draft],
        *, several: bool = False,
    ) -> list:
        dialog = ChoiceDialog(
            title, reference, question, choices, chosen, several=several, faces=self.look_bar.faces, parent=self._host
        )
        self.renderer.ready.connect(dialog.refresh)
        self.lookChanged.connect(dialog.refresh)
        self.renderer.want([(None, draft.source) for draft in drafts])
        found = dialog.chosen if self._run_dialog(dialog) else []
        dialog.deleteLater()
        self._request_previews()
        return found

    def _check_backdrop(self, photo: Photo) -> bool:
        """Avant / après, en grand. Faux si le joueur annule."""
        try:
            dialog = CutoutDialog(self.ctx, photo, self._host)
        except UnreadableImageError as exc:
            self.banner.show_message("err", tr("Image illisible : {0}. {1}", photo.name, exc.hint))
            return False
        accepted = self._run_dialog(dialog)
        dialog.deleteLater()
        return accepted

    # ------------------------------------------------------------------ fond des images du PC

    def set_removal(self, on: bool) -> None:
        self.ctx.remember(remove_background=on)
        self.remove_box.setChecked(on)
        self.importer.on_removal(on)

    def retouch(self, slot: Slot) -> None:
        """« Supprimer le fond » ou « Retoucher le détourage » : image du PC, d'un pack, ou déjà en place."""
        draft = self.drafts.get(slot)
        if draft is not None:
            self.retouch_draft(slot, draft)
            return
        change = self.sheet.active.get(slot)
        if change is not None:
            self._recover([change], lambda found: self._retouch_active(slot, found))

    def _retouch_active(self, slot: Slot, found: dict[Slot, Draft]) -> None:
        draft = found.get(slot)
        if draft is not None and self.retouch_draft(slot, draft):
            self.add_drafts({slot: draft}, fill=False)

    def retouch_draft(self, slot: Slot | None, draft: Draft) -> bool:
        """Vrai si le joueur a validé. Le cadrage choisi est conservé."""
        photo = draft.photo
        if photo is None:
            try:
                as_is = slot is not None and draft.source.fits(slot, self.sheet.target.file_for(slot))
                photo = Photo.of(draft.name, draft.source, composed=as_is and self.renderer.framing(slot, draft.source) is None)
            except (SamError, OSError) as exc:
                self.banner.show_message("err", str(exc))
                return False
        if not self._check_backdrop(photo):
            return False
        draft.photo = photo
        self._photo_changed(photo)
        return True

    def choose_kept(self) -> None:
        """Import en lot : les images dont le joueur veut garder le décor."""
        page = self.importer
        photos = [draft for draft in page.pool if draft.photo is not None and draft.photo.cut]
        slots = {id(draft): slot for slot, draft in page.pairs.items()}

        def picture(draft: Draft):  # noqa: ANN202
            found = self.renderer.get(slots.get(id(draft)), draft.source)
            return found.shown if found is not None else None

        choices = [Choice(draft, draft.name, lambda draft=draft: picture(draft)) for draft in photos]
        dialog = ChoiceDialog(
            tr("Garder le décor"), None, tr("Sélectionnez les images dont il faut garder le décor"), choices,
            [draft for draft in photos if draft.photo is not None and draft.photo.keep], toggles=True, action=tr("Valider"), parent=self._host,
        )
        accepted, chosen = self._run_dialog(dialog), dialog.chosen
        dialog.deleteLater()
        for draft in photos if accepted else ():
            assert draft.photo is not None
            if draft.photo.keep != (draft in chosen):
                self.keep_backdrop(draft.photo, draft in chosen)

    def keep_backdrop(self, photo: Photo, on: bool) -> None:
        photo.keep = on
        self._photo_changed(photo)

    def refresh_source(self, photo: Photo) -> None:
        """L'image à convertir a changé : son fond vient d'être retiré, retouché ou rétabli. Elle peut servir à plusieurs
        endroits ; le cadrage choisi par le joueur est conservé."""
        source = photo.source()
        everywhere = [d for drafts in self._drafts.values() for d in drafts.values()]
        for draft in {id(d): d for d in everywhere + self.importer.pool + list(self.importer.pairs.values())}.values():
            if draft.photo is photo and draft.source.data is not source.data:
                self.renderer.hand_over(draft.source, source)
                draft.source = source

    def _photo_changed(self, photo: Photo) -> None:
        self.refresh_source(photo)
        if self.importing:
            self.importer.on_photo(photo)
        else:
            self._changed()

    # ------------------------------------------------------------------ modifications en attente

    def add_drafts(self, new: dict[Slot, Draft], *, fill: bool = True) -> None:
        """Met ces images en attente. ``fill`` : un visuel d'interruption sert aussi pour ceux qui sont encore d'origine."""
        target = self.sheet.target
        if fill:
            new = fill_interruptions(new, target, {*self.drafts, *self.sheet.active})
        self.drafts.update(complete_debate(self.drafts | new, target))
        self._done = False
        self.banner.hide()
        self._changed()

    def _on_prepared(self, chosen: dict[Slot, Draft]) -> None:
        self.pages.setCurrentWidget(self.board)
        self.add_drafts(chosen, fill=False)
        self.show_board()
        self.area.show_card(next((slot for slot in self.area.cards if slot in chosen), None))

    def undo(self, slot: Slot) -> None:
        """« Annuler » un choix en attente, ou « Restaurer l'original »."""
        if slot in self.drafts:
            whole = slot.kind == "scrum_sprite" and needs_whole_debate(self.sheet.target)
            for other in [s for s in self.drafts if s == slot or (whole and s.kind == slot.kind)]:
                del self.drafts[other]
            self._changed()
        elif slot in self.sheet.active:
            self.restore([slot])

    def discard(self) -> None:
        """« Tout annuler », avec possibilité de se raviser."""
        dropped, key = dict(self.drafts), self.sheet.key

        def bring_back() -> None:
            self._drafts.setdefault(key, {}).update(dropped)
            self.banner.hide()
            self._changed()

        self.drafts.clear()
        self._changed()
        count = len(dropped)
        text = tr("1 modification annulée.") if count == 1 else tr("{0} modifications annulées.", count)
        self.banner.show_message("info", tr("{0} Rien n'a changé en jeu.", text), tr("Rétablir"), bring_back)

    def _changed(self) -> None:
        """À appeler après tout changement des choix ou de ce qui est en place."""
        cards, given = self.area.cards, (*self.drafts, *self.sheet.active)
        if self.sheet.target.images and any(s not in cards and s.group is not Group.ICONS for s in given):
            self._fill_board()  # image que le personnage n'avait pas : il lui faut une carte
        for slot in self.area.cards:
            self._refresh_card(slot)
        self._refresh_interruption()
        self._refresh_old_framings()
        self._request_previews()
        self._update_plan()
        self._refresh_buttons()
        self._refresh_compare()
        self.pendingChanged.emit()

    def _request_previews(self) -> None:
        if self.importing:
            self.importer.request_previews()
        else:
            self.renderer.want([(slot, draft.source) for slot, draft in sorted(self.drafts.items(), key=lambda i: i[0].order)])

    def _on_rendered(self, slot: Slot | None, source: SpriteSource) -> None:
        if self.importing:
            self.importer.on_rendered(slot, source)
        draft = self.drafts.get(slot) if slot is not None else None
        if draft is None or draft.source is not source:
            return
        found = self.renderer.get(slot, source)
        if found is not None and found.error:
            del self.drafts[slot]
            self._changed()
            self.banner.show_message("err", found.error)
            return
        self._refresh_card(slot)
        self._refresh_compare(slot)
        if all(self.renderer.current(s, d.source) for s, d in self.drafts.items()):
            self._update_plan()  # on connaît maintenant les images : place aux avertissements

    # ------------------------------------------------------------------ récapitulatif

    def _order(self) -> SpriteOrder | None:
        sheet, drafts = self.sheet, self.drafts
        if sheet.character is None or sheet.outfit is None or not drafts:
            return None
        framings = {slot: self.renderer.framing(slot, draft.source) for slot, draft in drafts.items()}
        found = {slot: self.renderer.get(slot, draft.source) for slot, draft in drafts.items()}
        return SpriteOrder(
            sheet.character, sheet.outfit, {slot: draft.source for slot, draft in drafts.items()},
            {icon_of(slot): draft.icon for slot, draft in drafts.items() if draft.icon is not None},
            {slot: framing for slot, framing in framings.items() if framing is not None},
            {slot: result.proof for slot, result in found.items() if result is not None and result.proof is not None},
            {slot: draft.photo.data for slot, draft in drafts.items() if draft.photo is not None and draft.photo.removed},
        )

    def _update_plan(self) -> None:
        self._planner.cancel()
        order, sheet = self._order(), self.sheet
        if order is not None:
            names = f"{describe_slots(order.choices, sheet.target)}."
            self._show_plan(*(self._planned or ([names], [])))  # en attendant les détails, une fraction de seconde
            self._planner.request(plan_sprites_job(Workshop.of(self.ctx), order))
            return
        self._planned = None
        if self._done:
            return  # le bilan reste affiché jusqu'au prochain choix
        elif sheet.character is None:
            self.recap.show_hint(tr("Choisissez le personnage à modifier dans la liste de gauche."))
        elif not sheet.target.images:
            self.recap.show_hint(tr("Rien à remplacer pour l'instant."))
        else:
            self.recap.show_hint(
                tr("Cliquez sur « Choisir une image » sous une expression, ou importez un pack. Une seule image suffit.")
            )

    def _show_plan(self, details: list[str], issues: list) -> None:
        count = len(self.drafts)
        waiting = tr("1 modification en attente") if count == 1 else tr("{0} modifications en attente", count)
        self.recap.show_plan(waiting, details, issues, tr("Appliquer les changements"), discardable=True)
        if self._too_wide():
            self.recap.offer(
                tr("Élargir leur cadre"), self.widen, tr(
                    "L'image enregistrée est deux fois plus large : plus rien n'est coupé sur les côtés, et le "
                    "personnage garde sa taille et sa place en jeu."
                ),
            )

    def _too_wide(self) -> dict[Slot, Framing]:
        """Images en attente que le cadre du jeu coupe sur les côtés."""
        found = {}
        for slot, draft in self.drafts.items():
            result, framing = self.renderer.get(slot, draft.source), self.renderer.framing(slot, draft.source)
            if result is not None and result.proof is not None and result.proof.cropped[0] and framing is not None and not framing.tweak.wide:
                found[slot] = framing
        return found

    def widen(self) -> None:
        """« Élargir leur cadre » : la même option que dans « Ajuster le cadrage », pour toutes ces images d'un coup."""
        for slot, framing in self._too_wide().items():
            self.renderer.set_framing(slot, self.drafts[slot].source, replace(framing, tweak=replace(framing.tweak, wide=True)))
        self._changed()

    def _on_planned(self, result: PlanResult) -> None:
        if isinstance(result.plan, SpritePlan):
            self._planned = result.plan.details(), result.plan.issues
            self._show_plan(*self._planned)
        elif result.error:
            self.recap.show_hint(result.error)

    def _refresh_buttons(self) -> None:
        free = not self.ctx.busy
        self.recap.button.setEnabled(free)
        self.recap.discard.setEnabled(free)
        for button in (self.btn_pack, self.btn_files):
            button.setEnabled(free and bool(self.sheet.target.images))
        self.area.setEnabled(free)

    # ------------------------------------------------------------------ mise en place et retour en arrière

    def apply(self) -> None:
        order = self._order()
        if order is not None and not self.ctx.busy:
            key = self.sheet.key
            self.bar.run(apply_sprites_job(Workshop.of(self.ctx), order), lambda record: self._on_applied(key, order, record), self._on_failed)

    def _on_applied(self, key: tuple[str, str], order: SpriteOrder, _record: Replacement) -> None:
        drafts = self._drafts.get(key, {})
        for slot in order.choices:
            draft = drafts.pop(slot, None)
            found = self.renderer.get(slot, draft.source) if draft is not None else None
            if found is not None and found.shown is not None and key == self.sheet.key:
                self.sheet.look.replaced[slot] = found.shown  # en attendant de relire les fichiers écrits
                self.sheet.active.setdefault(slot, SpriteChange(slot, "", order.choices[slot].origin))
        count = len(order.choices)
        name = order.character.name
        done = tr("1 modification appliquée à {0}", name) if count == 1 else tr("{0} modifications appliquées à {1}", count, name)
        self._done = True
        self.recap.show_done(done, SEE_IN_GAME)
        self.ctx.replacementsChanged.emit()
        self.applied.emit(order.character)

    def restore(self, slots: list[Slot]) -> None:
        character, outfit = self.sheet.character, self.sheet.outfit
        if character is not None and outfit is not None and not self.ctx.busy:
            self.banner.hide()
            self._done = False
            self.switches.restore(restore_job(Workshop.of(self.ctx), character.id, sprites=(outfit.id, slots)))

    def _on_failed(self, message: str, cancelled: bool) -> None:
        character = self.sheet.character
        unchanged = tr("Les sprites de {0} n'ont pas été modifiés.", character.name) if character is not None else tr("Les sprites n'ont pas été modifiés.")
        self.banner.show_message("info" if cancelled else "err", f"{message}\n{unchanged}")
