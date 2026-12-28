"""Import d'un pack du Workshop ou d'un lot d'images du PC : ce qui est proposé, et ce que le joueur en garde.

Rien n'est appliqué ici : les images retenues passent « en attente » dans la fiche du personnage.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QStackedLayout, QVBoxLayout, QWidget

from ..core.library import Holds
from ..core.replacements import Origin
from ..core.sprite_builder import SpriteSource, icon_of
from ..core.sprites import (
    AddonImage, Group, ImageSet, Slot, complete_debate, fill_interruptions, guess_slots, match_slots,
)
from ..core.workshop_addon import OpenedAddon
from ..i18n import tr
from .compare_dialog import CompareDialog, Pair
from .photos import Photo
from .replace_widgets import AddonLink
from .sprite_cards import CardArea, Draft, PairCard
from .widgets import Banner, hint_label, make_button, section_label, set_tip, text_label
from .workers import Job

if TYPE_CHECKING:
    from .sprites_panel import SpritesPanel

START = (
    tr(
        "Collez le lien d'un pack de sprites, ou cliquez sur « Déjà téléchargés… ».\n"
        "Chaque image s'affichera à côté de celle qu'elle remplace."
    )
)
MAX_IMAGES = 250  # certains addons contiennent des milliers de textures sans rapport
MAX_LOOSE = 60


class ImportPage(QWidget):
    prepared = Signal(object)  # {Slot: Draft}
    closed = Signal()
    modelsOffered = Signal(object)  # OpenedAddon

    def __init__(self, panel: "SpritesPanel") -> None:
        super().__init__(panel)
        self._panel = panel
        self.addon: OpenedAddon | None = None
        self.pool: list[Draft] = []  # images proposées
        self.pairs: dict[Slot, Draft] = {}  # ce que remplace chacune
        self.included: set[Slot] = set()
        self._images: dict[AddonImage, Draft] = {}
        self._from_pc = False
        self._build()

    def _build(self) -> None:
        panel = self._panel
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)
        self.title = text_label("", "headline")
        root.addWidget(self.title)
        self.link = AddonLink(panel.ctx, panel.game, panel.bar, "", Holds.SPRITES)
        self.link.started.connect(self._forget_addon)
        self.link.opened.connect(self.use_addon)
        root.addWidget(self.link)
        self.set_row = QWidget()
        row = QHBoxLayout(self.set_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.set_combo = QComboBox()
        set_tip(self.set_combo, tr("Cet addon contient plusieurs personnages ou tenues : choisissez ses images ici"))
        row.addWidget(section_label(tr("Images du pack à utiliser")))
        row.addWidget(self.set_combo, 1)
        root.addWidget(self.set_row)
        self.set_row.hide()

        self.tools = QWidget()
        tools = QHBoxLayout(self.tools)
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(16)
        self.all_button = make_button(tr("Tout inclure"), "link", tooltip=tr("Cocher toutes les images"))
        self.none_button = make_button(tr("Ne rien inclure"), "link", tooltip=tr("Repartir de zéro, pour ne cocher que ce que vous voulez"))
        self.fill_button = make_button("", "link", tooltip=tr("Compléter les emplacements vides avec les images qui restent dans le pack"))
        self.models_button = make_button("", "link", tooltip=tr("Passer au modèle 3D, avec ceux de ce même addon"))
        self.decor_button = make_button(tr("Garder le décor de certaines images…"), "link", tooltip=tr("Choisir les images dont le décor doit rester"))
        self.decor_button.clicked.connect(panel.choose_kept)
        self.remove_box = QCheckBox(tr("Supprimer le fond des images"))
        set_tip(self.remove_box, tr("Le logiciel ne garde que le personnage, comme sur les images du jeu"))
        self.remove_box.setChecked(panel.ctx.settings.remove_background)
        for widget in (self.remove_box, self.decor_button, self.all_button, self.none_button, self.fill_button, self.models_button):
            tools.addWidget(widget)
        tools.addStretch(1)
        root.addWidget(self.tools)

        self.empty = hint_label(START)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.area = CardArea(panel.look_bar)
        host = QWidget()
        self._stack = QStackedLayout(host)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(self.empty)
        self._stack.addWidget(self.area)
        root.addWidget(host, 1)
        self.banner = Banner()
        root.addWidget(self.banner)

        footer = QHBoxLayout()
        footer.setSpacing(12)
        self.summary = hint_label("")
        self.cancel_button = make_button(tr("Annuler"), tooltip=tr("Revenir au personnage sans rien changer"))
        self.prepare_button = make_button("", "primary", tooltip=tr("Mettre ces images en attente. Vous les appliquerez ensuite, toutes ensemble."))
        footer.addWidget(self.summary, 1)
        footer.addWidget(self.cancel_button)
        footer.addWidget(self.prepare_button)
        root.addLayout(footer)

        self.set_combo.activated.connect(lambda _index: self._load_set())
        self.remove_box.clicked.connect(panel.set_removal)
        self.all_button.clicked.connect(lambda: self._include_all(True))
        self.none_button.clicked.connect(lambda: self._include_all(False))
        self.fill_button.clicked.connect(self._fill)
        self.models_button.clicked.connect(lambda: self.modelsOffered.emit(self.addon))
        self.cancel_button.clicked.connect(self._on_cancel)
        self.prepare_button.clicked.connect(self.prepare)
        self.area.enlarged.connect(self._enlarge)
        self.area.picked.connect(lambda key: self.pick(key) if isinstance(key, Slot) else self.pick_for(key))
        self.area.included.connect(self.include)
        self.area.backdropKept.connect(lambda key, on: panel.keep_backdrop(self._draft(key).photo, on))
        self.area.backdropRequested.connect(self._retouch)
        self.area.framingRequested.connect(self.adjust)
        panel.ctx.busyChanged.connect(self._refresh_footer)

    def _draft(self, key: Slot | Draft) -> Draft:
        return self.pairs[key] if isinstance(key, Slot) else key

    # ------------------------------------------------------------------ ce qu'on importe

    def show_pack(self) -> None:
        """Page « Importer un pack ». Le dernier pack ouvert est encore là."""
        self._from_pc = False
        self._load_set()
        if self.addon is None:
            self.link.edit.setFocus()

    def _show_kind(self) -> None:
        self.title.setText(tr("Importer des images de mon PC") if self._from_pc else tr("Importer un pack : collez son lien Workshop"))
        self.link.setVisible(not self._from_pc)
        self.set_row.setVisible(not self._from_pc and self.set_combo.count() > 1)
        self.banner.hide()

    def show_photos(self, photos: list[Photo]) -> None:
        """Page « Importer des images de mon PC ». D'autres images s'ajoutent à celles déjà affichées."""
        if not self._from_pc:
            self._from_pc = True
            self.pool, self.pairs, self.included = [], {}, set()
        self.pool = self.pool + [Draft.from_photo(photo) for photo in photos]
        self._show_kind()
        self._match()

    def forget_photos(self) -> None:
        if self._from_pc:
            self.pool, self.pairs, self.included = [], {}, set()

    @property
    def accepts_photos(self) -> bool:
        return self._from_pc

    @property
    def pack_images(self) -> list[Draft]:
        """Images du dernier pack ouvert."""
        return list(self._images.values())

    def _forget_addon(self) -> None:
        """Un autre lien est en cours d'analyse : on ne montre plus les images du précédent."""
        self.addon = None
        self.set_combo.clear()
        self._load_set()

    def use_addon(self, addon: OpenedAddon) -> None:
        self.addon = addon
        self._from_pc = False
        self.link.edit.setText(self.link.edit.text() or addon.workshop_id)
        outfit = self._panel.sheet.outfit
        self.set_combo.clear()
        for images in addon.images:
            self.set_combo.addItem(f"{images.title} ({len(images.images)})", images)
        own = next((n for n, s in enumerate(addon.images) if outfit is not None and s.folder == outfit.sprites), 0)
        self.set_combo.setCurrentIndex(own if addon.images else -1)
        if not addon.images:
            self.link.banner.show_message("warn", tr("Cet addon ne contient aucune image utilisable comme sprite de procès."))
        elif not any(image.sure for images in addon.images for image in images.images):
            self.link.banner.show_message(
                "info", tr("Ce pack n'a pas été préparé pour Shinri Trial : vérifiez, pour chaque image, celle qu'elle remplace."),
            )
        else:
            self.link.banner.hide()
        self._load_set()

    def _load_set(self) -> None:
        images: ImageSet | None = self.set_combo.currentData()
        self._images = {}
        if images is not None and self.addon is not None:
            sources = {image: self._source(image) for image in images.images[:MAX_IMAGES]}
            icons = {image.slot: source for image, source in sources.items() if image.slot is not None}
            for image, source in sources.items():
                icon = icons.get(icon_of(image.slot)) if image.slot is not None else None
                self._images[image] = Draft(image.name, source, icon=icon, owner=self.addon)
        self.pool, self.pairs = list(self._images.values()), {}
        self._show_kind()
        self._match()

    def _source(self, image: AddonImage) -> SpriteSource:
        assert self.addon is not None
        content = self.addon.content
        return SpriteSource(
            (content, image.path),
            Origin(self.addon.title, self.addon.workshop_id, image.path),
            image.slot.kind if image.slot is not None and image.group.startswith("materials/dro/") else "",
            (content, image.relief) if image.relief else None,
        )

    # ------------------------------------------------------------------ correspondance

    def retarget(self) -> None:
        """Un autre personnage, ou une autre tenue."""
        self.pairs = {}
        self._match()

    def _match(self) -> None:
        """Propose ce que remplace chaque image, d'après son nom. Les choix du joueur sont conservés."""
        sheet = self._panel.sheet
        mine = {slot: draft for slot, draft in self.pairs.items() if self._from_pc and sheet.accepts(slot)}
        if self._from_pc:
            free = [d for d in self.pool if d not in mine.values()]
            found: dict[Slot, Draft] = {}
            for draft, slot in zip(free, guess_slots([d.name for d in free], sheet.target)):
                if slot is not None:
                    found.setdefault(slot, draft)
        else:
            found = {slot: self._images[image] for slot, image in match_slots(list(self._images), sheet.target).items()}
            # la petite icône d'une expression change avec elle : inutile de la proposer à part
            found = {s: d for s, d in found.items() if s.kind != "ct_spriteico" or Slot("ct_sprite", s.index) not in found}
        whole = complete_debate(fill_interruptions(found | mine, sheet.target), sheet.target)
        added = {slot: draft for slot, draft in whole.items() if slot not in mine}
        self.pairs = mine | added
        self.included = (self.included & set(mine)) | {s for s, d in added.items() if not self._in_place(s, d)}
        self.rebuild()

    def _in_place(self, slot: Slot, draft: Draft) -> bool:
        """Cette image du pack est déjà celle que le jeu affiche ici."""
        change = self._panel.sheet.active.get(slot)
        return change is not None and bool(change.origin.workshop_id) and change.origin == draft.source.origin

    def _loose(self) -> list[Draft]:
        used = {id(draft) for draft in self.pairs.values()}
        icons = {id(draft.icon) for draft in self.pool if draft.icon is not None}
        return [d for d in self.pool if id(d) not in used and id(d.source) not in icons]

    def _missing(self) -> list[Slot]:
        """Expressions et visuels d'interruption pour lesquels le pack n'a rien."""
        target = self._panel.sheet.target
        return [s for s in target.interruptions + target.expressions if s not in self.pairs]

    # ------------------------------------------------------------------ cartes

    def rebuild(self) -> None:
        bar = self.area.view.verticalScrollBar()
        place = bar.value()
        self.area.clear()
        target, loose, missing = self._panel.sheet.target, self._loose(), self._missing()
        if self._from_pc:
            self._add_loose(loose)
        for group in Group:
            slots = sorted((s for s in self.pairs if s.group is group), key=lambda s: s.order)
            if not slots:
                continue
            section = self.area.add_section(group.label if len(slots) == 1 else f"{group.label} ({len(slots)})")
            for slot in slots:
                self._add_card(section, slot, target.title(slot))
        if not self._from_pc:
            if missing and self.pairs:
                kept = tr("Elle gardera son image actuelle.") if len(missing) == 1 else tr("Elles garderont leur image actuelle.")
                section = self.area.add_section(tr("Sans image dans ce pack ({0})", len(missing)), kept, folded=len(missing) > 4)
                for slot in missing:
                    self._add_card(section, slot, target.title(slot))
            self._add_loose(loose)
        ready = bool(target.images)  # sinon : aucun personnage choisi, ou sprites introuvables
        self.empty.setText(START if ready else self._panel.empty.text())
        self._stack.setCurrentIndex(1 if self.pool and ready else 0)
        self.area.view.widget().layout().activate()
        bar.setValue(place)
        for key in self.area.cards:
            self._refresh_card(key)
        self._refresh_footer()
        self.request_previews()

    def _add_card(self, section, slot: Slot, title: str) -> None:  # noqa: ANN001
        self.area.add_card(section, slot, PairCard(slot, title, selectable=True)).setAcceptDrops(False)

    def _add_loose(self, loose: list[Draft]) -> None:
        if not loose:
            return
        what = tr("Images à associer") if self._from_pc else tr("Images du pack sans correspondance")
        note = "" if self._from_pc or len(loose) <= MAX_LOOSE else (
            tr(
                "Les {0} premières sont affichées ici. Pour voir les autres, cliquez sur « Choisir dans le pack » ou "
                "« Changer d'image » sous l'expression voulue.",
                MAX_LOOSE,
            )
        )
        section = self.area.add_section(f"{what} ({len(loose)})", note, folded=not self._from_pc and bool(self.pairs))
        for draft in loose[:MAX_LOOSE]:
            self.area.add_card(section, draft, PairCard(None, draft.name)).setAcceptDrops(False)

    def request_previews(self) -> None:
        wanted: list = [(slot, self.pairs[slot].source) for slot in sorted(self.pairs, key=lambda s: s.order)]
        self._panel.renderer.want(wanted + [(None, d.source) for d in self._loose()[:MAX_LOOSE]])

    def _refresh_card(self, key: Slot | Draft) -> None:
        card, sheet = self.area.cards.get(key), self._panel.sheet
        if card is None:
            return
        if isinstance(key, Draft):
            found = self._panel.renderer.get(None, key.source)
            card.show_loose(found.shown if found else None, key.name)
            card.show_photo(key.photo, found.seen.transparent if found is not None and found.seen is not None else None)
            card.show_framing(False)
            return
        draft = self.pairs.get(key)
        found = self._panel.renderer.get(key, draft.source) if draft is not None else None
        note = ""
        if found is not None and found.error:
            note = f"⚠  {found.error}"
            self.included.discard(key)
        elif draft is not None and self._in_place(key, draft):
            note = tr("Déjà active en jeu")
        elif draft is not None and key in sheet.active and key in self.included:
            note = tr("À la place de votre image actuelle ({0})", sheet.active[key].origin.label)
        card.show_choice(
            sheet.look.originals.get(key), found.shown if found else None, draft.name if draft else "",
            included=key in self.included, usable=draft is not None and not (found and found.error), note=note,
        )
        seen = found.seen if found is not None else None
        card.show_photo(draft.photo if draft else None, seen.transparent if seen is not None else None)
        card.show_framing(found is not None and not found.error)

    def _refresh_footer(self) -> None:
        count = len(self.included)
        self.prepare_button.setText(tr("Préparer l'image") if count == 1 else tr("Préparer les {0} images", count) if count else tr("Préparer"))
        self.prepare_button.setEnabled(bool(count) and not self._panel.ctx.busy)  # les fonds sont peut-être en cours d'examen
        loose = len(self._loose()) if self._from_pc else 0
        self.tools.setVisible(bool(self.pool))
        self.remove_box.setVisible(self._from_pc)
        self.decor_button.setVisible(self._from_pc and sum(bool(d.photo and d.photo.cut) for d in self.pool) > 1)
        self.all_button.setVisible(len(self.included) < len(self.pairs))
        self.none_button.setVisible(bool(self.included))
        first, missing = self._filler(), [s for s in self._missing() if s.is_expression]
        self.fill_button.setVisible(first is not None and bool(missing) and not self._from_pc)
        if first is not None:
            self.fill_button.setText(
                tr("Utiliser aussi « {0} » pour l'expression sans image", first.label) if len(missing) == 1
                else tr("Utiliser aussi « {0} » pour les {1} expressions sans image", first.label, len(missing))
            )
        models = len(self.addon.models.usable) if self.addon is not None and not self._from_pc else 0
        self.models_button.setVisible(bool(models))
        self.models_button.setText(tr("Ce pack contient aussi {0} playermodel{0||s} : {0|l'utiliser|en utiliser un}", models))
        if not self.pool:
            self.summary.setText("")
        elif loose == 1:
            self.summary.setText(tr("1 image reste à associer : indiquez ce qu'elle remplace, ou ignorez-la."))
        elif loose:
            self.summary.setText(tr("{0} images restent à associer : indiquez ce qu'elles remplacent, ou ignorez-les.", loose))
        else:
            self.summary.setText(tr("Vous pourrez encore tout vérifier : rien ne change en jeu avant « Appliquer »."))

    def on_rendered(self, slot: Slot | None, source: SpriteSource) -> None:
        if slot is None:
            for draft in self._loose():
                if draft.source is source:
                    self._refresh_card(draft)
        elif slot in self.pairs:
            self._refresh_card(slot)
            self._refresh_footer()

    def on_original(self, slot: Slot) -> None:
        self._refresh_card(slot)

    def on_photo(self, photo: Photo) -> None:
        """Une image du PC vient d'être examinée, ou son fond revu."""
        draft = next((d for d in self.pool if d.photo is photo), None)
        if draft is None:
            return
        if photo.error:
            self.pool.remove(draft)
            self.pairs = {slot: d for slot, d in self.pairs.items() if d is not draft}
            self.included &= set(self.pairs)
            self.rebuild()
            return
        self._panel.refresh_source(photo)
        for key in [draft, *(slot for slot, d in self.pairs.items() if d is draft)]:
            self._refresh_card(key)
        self.request_previews()

    def on_removal(self, on: bool) -> None:
        """L'option vaut pour tout le lot ; « Garder le fond » reste possible image par image."""
        self.remove_box.setChecked(on)
        if not self._from_pc:
            return
        photos = [draft.photo for draft in self.pool if draft.photo is not None]
        for photo in photos:
            photo.keep = not on
            self.on_photo(photo)
        todo = [p for p in photos if on and not p.cut and (p.backdrop is None or p.removable)]
        if todo:
            self._panel.examine(todo)

    # ------------------------------------------------------------------ choix du joueur

    def pick(self, slot: Slot) -> None:
        """Une autre image pour cet emplacement."""
        draft = self._panel.ask_image(slot, self.pool, self.pairs.get(slot))
        if draft is not None:
            self.pairs[slot] = draft
            self.included.add(slot)
            self.rebuild()

    def pick_for(self, draft: Draft) -> None:
        """Ce que remplace cette image."""
        slots = self._panel.ask_slots(draft, [])
        if slots:
            self.pairs |= {slot: draft for slot in slots}
            self.included |= slots
            self.rebuild()

    def _retouch(self, key: Slot | Draft) -> None:
        if self._panel.retouch_draft(key if isinstance(key, Slot) else None, self._draft(key)):
            self._refresh_card(key)
            self.request_previews()

    def adjust(self, slot: Slot) -> None:
        """Taille et place de cette image, avant même de la préparer."""
        if slot in self.pairs:
            others = {s: d for s, d in self.pairs.items() if s != slot and s in self.included}
            if self._panel.edit_framing(slot, self.pairs[slot], others):
                self.request_previews()

    def include(self, slot: Slot, on: bool) -> None:
        if slot in self.pairs:
            (self.included.add if on else self.included.discard)(slot)
            self._refresh_card(slot)
            self._refresh_footer()

    def _include_all(self, on: bool) -> None:
        self.included = set(self.pairs) if on else set()
        for slot in self.pairs:
            self._refresh_card(slot)
        self._refresh_footer()

    def _filler(self) -> Slot | None:
        return min((slot for slot in self.included if slot.is_expression), default=None)

    def _fill(self) -> None:
        """Pack incomplet : sa première expression sert aussi pour celles qui n'ont pas d'image."""
        first = self._filler()
        if first is not None:
            slots = [slot for slot in self._missing() if slot.is_expression]
            self.pairs |= {slot: self.pairs[first] for slot in slots}
            self.included |= set(slots)
            self.rebuild()

    def prepare(self) -> None:
        chosen = {}
        for slot in sorted(self.included, key=lambda s: s.order):
            draft = self.pairs[slot]
            chosen[slot] = Draft(draft.name, draft.source, draft.photo, draft.icon if slot.is_expression else None, draft.owner)
        self.forget_photos()
        self.prepared.emit(chosen)

    def _on_cancel(self) -> None:
        self._panel.bar.stop()  # analyse ou examen des fonds encore en cours
        self.forget_photos()
        self.closed.emit()

    # ------------------------------------------------------------------ comparaison en grand

    def _enlarge(self, key: Slot | Draft) -> None:
        if isinstance(key, Draft):
            self.pick_for(key)
        elif key in self.pairs:
            dialog = CompareDialog(self._panel.ctx, self, key, faces=self._panel.look_bar.faces, parent=self)
            self._panel.show_compare(dialog)
        else:
            self.pick(key)

    def slots(self) -> list[Slot]:
        return [key for key in self.area.cards if isinstance(key, Slot) and key in self.pairs]

    def pair(self, slot: Slot) -> Pair:
        sheet, draft = self._panel.sheet, self.pairs[slot]
        found = self._panel.renderer.get(slot, draft.source)
        return Pair(
            sheet.target.title(slot), sheet.look.originals.get(slot), found.shown if found else None, draft.name,
            has_original=slot in sheet.target.images, included=slot in self.included, adjustable=True,
        )

    def full_job(self, slot: Slot) -> Job | None:
        return self._panel.full_pair(slot, self.pairs[slot].source)

    def visible_part(self, slot: Slot) -> list[tuple[float, float]] | None:
        return self._panel.sheet.visible_part(slot)

    def undo(self, slot: Slot) -> None:
        """Sans objet ici : décocher suffit."""
