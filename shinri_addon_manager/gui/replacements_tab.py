"""« Mes modifications » : ce qui est remplacé, d'où cela vient, l'interrupteur de chacun, et comment revenir en arrière."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable, Collection

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QShowEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QMessageBox, QPushButton, QStackedLayout, QVBoxLayout, QWidget

from ..core.environment import normalize_addons_dir
from ..core.overrides import ResourceChange, folder_of, resource_changes, together
from ..core.pack_engine import shareable
from ..core.pack_store import InstalledPack
from ..core.reserve import TRASH_DAYS, Saved, Target, Trash
from ..core.replacements import Layer, Origin, Replacement, SpriteChange, active_replacements
from ..core.resources import Kind, Resource, ResourceIndex, kind_of, natural
from ..core.sprites import Slot, SpriteFolder
from ..i18n import counted, tr
from .context import AppContext
from .figure_view import Figure, figure_in_place, portraits_job
from .game import GameWatcher
from .links import open_workshop_pages
from .model_care import ModelCare
from .navigation import Guide, page_header
from .pack_jobs import installed_packs
from .packs import PackActions, character_keys, resource_key
from .pictures import PictureView, Shown
from .renewal import Renewals, SourceWatcher, sprite_key
from .replace_jobs import Switched, Workshop, applied_previews_job, restore_job, sprite_folder
from .replace_tab import MODEL, SPRITES, summary
from .replace_widgets import JobBar, origins_text, versions_text
from .resource_jobs import restore_resources_job, thumbs_job
from .switch import Switch, SwitchActions
from .theme import set_property
from .trash import TrashDialog
from .widgets import (
    Banner,
    FlowLayout,
    Thumb,
    clear_layout,
    format_date,
    hint_label,
    make_button,
    rule,
    same_place,
    scroll_area,
    section_label,
    text_label,
)
from .workers import Job, LatestTask


MAX_SAVED_TILES = 8  # miniatures d'un jeu de sprites désactivé : de quoi le reconnaître
_AT_ONCE = 8  # sons et images présents dès l'ouverture : de quoi remplir l'écran, les autres suivent
_SLICE, _PAUSE = 0.01, 12  # secondes de travail d'affilée, puis millisecondes laissées à la fenêtre pour répondre
FIGURE = 78, 104  # personnage en 3D, à côté de son nom
_RENEWED = tr("Son auteur l'a modifié depuis : une nouvelle version est disponible.")


def _put_below(texts: QVBoxLayout, buttons: list[QPushButton]) -> None:
    """Ces boutons, sous le texte : il garde toute la largeur, même dans une petite fenêtre."""
    line = FlowLayout(spacing=8, level=True)
    for button in buttons:
        line.addWidget(button)
    texts.addSpacing(5)
    texts.addLayout(line)
    texts.addSpacing(3)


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
        self.restore = make_button(tr("Restaurer l'original"), "link", tooltip=tr("Remettre l'image d'origine du jeu à cet endroit"))
        self.setToolTip(tr("{0} : {1}\nDepuis le {2}", title, change.origin.describe(), format_date(change.applied_at)))
        layout.addWidget(self.view)
        layout.addWidget(name)
        layout.addWidget(self.restore, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)


class ReplacementsTab(QWidget):
    editRequested = Signal(str, int)  # personnage, vue (modèle ou sprites)
    resourceRequested = Signal(str)  # ressource du jeu à modifier
    shareRequested = Signal(object)  # éléments à partager : {clé}, ou None pour tous
    reframeRequested = Signal(str, str)  # personnage, tenue : sprites placés par une ancienne version

    def __init__(self, ctx: AppContext, game: GameWatcher, sources: SourceWatcher, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx, self._game, self._sources = ctx, game, sources
        self._active: list[Replacement] = []
        self.resources: dict[str, ResourceChange] = {}
        self._thumbs: dict[str, Thumb] = {}
        self._tiles: dict[tuple[str, Slot], PictureView] = {}
        self.saved: list[Saved] = []  # modifications désactivées
        self._eye: int | None = None  # hauteur, dans la page, de l'interrupteur que le joueur vient de toucher
        self._portraits: dict[str, Thumb] = {}
        self.cards: dict[str, QFrame] = {}
        self._viewer = LatestTask(ctx, self)
        self._viewer.done.connect(self._on_previews)
        self._miniatures = LatestTask(ctx, self)
        self._miniatures.item.connect(self._on_thumb)
        self._figures: list[tuple[Figure, Thumb]] = []  # modèles 3D affichés
        self._drawn: dict[tuple, QImage] = {}  # leurs images : elles ne changent pas quand on actualise la page
        self._shown: tuple | None = None  # ce que la page montre
        self._later: list[tuple[QVBoxLayout, Callable[[Any], QHBoxLayout], Any]] = []  # lignes pas encore faites
        self._room = 0  # lignes à faire tout de suite
        self._slices = QTimer(self)
        self._slices.setInterval(_PAUSE)
        self._slices.timeout.connect(self._go_on)
        self._sculptor = LatestTask(ctx, self)
        self._sculptor.item.connect(self._on_figure)
        self._build()
        ctx.replacementsChanged.connect(self._on_changed)
        ctx.settingsChanged.connect(self._on_changed)
        ctx.busyChanged.connect(self._on_busy)
        sources.changed.connect(self._on_sources)
        game.loaded.connect(self._on_game)
        game.portraitsReady.connect(self._show_portraits)

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 14)
        root.setSpacing(10)
        top = QHBoxLayout()
        header, _note = page_header(tr("Mes modifications"), tr("Tout ce que vous avez changé dans le jeu. Activez ou désactivez chaque élément quand vous voulez."))
        top.addLayout(header, 1)
        self.guide = Guide(self.ctx, "modifications", [
            (tr("L'interrupteur"), tr("Retire la modification du jeu ou l'y remet. Elle reste enregistrée ici.")),
            (tr("Les boutons"), tr("« Modifier » rouvre la page de cet élément. « Partager » l'envoie à un ami.")),
            (tr("Restaurer l'original"), tr("Met la modification à la corbeille : le jeu retrouve son fichier d'origine.")),
        ])
        self.btn_refresh = make_button(tr("Actualiser"), "flat", tooltip=tr("Relire le dossier du jeu, si vous l'avez modifié en dehors du logiciel"))
        self.btn_trash = make_button("", "flat", tooltip=tr("Récupérer ce que vous avez restauré ou supprimé depuis {0} jours", TRASH_DAYS))
        self.btn_export = make_button(tr("Partager"), "accent", tooltip=tr("Dans un fichier, par un code, ou dans le Workshop communautaire"))
        for button in (self.guide.button, self.btn_trash, self.btn_refresh, self.btn_export):
            top.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(top)
        root.addWidget(self.guide)
        self.banner = Banner()
        root.addWidget(self.banner)
        self.counts = hint_label("")
        self.btn_renew = make_button("", "small", tooltip=tr("Refaire ces modifications avec la nouvelle version de leur addon. Vos réglages sont conservés."))
        set_property(self.btn_renew, "highlight", "yes")
        self.btn_all_on = make_button(tr("Tout réactiver"), "small", tooltip=tr("Remettre en jeu tout ce qui est désactivé, sans remplacer ce qui est en place"))
        self.btn_all_off = make_button(tr("Tout désactiver"), "small", tooltip=tr("Retrouver le jeu d'origine. Tout reste enregistré ici."))
        self.btn_forget = make_button(tr("Supprimer les désactivées"), "link", tooltip=tr("Mettre toutes les modifications désactivées à la corbeille"))
        self.all_bar = QWidget()
        together = QHBoxLayout(self.all_bar)
        together.setContentsMargins(0, 0, 0, 0)
        together.setSpacing(10)
        together.addWidget(self.counts, 1)
        together.addWidget(self.btn_renew)
        together.addWidget(self.btn_forget)
        together.addWidget(self.btn_all_on)
        together.addWidget(self.btn_all_off)
        root.addWidget(self.all_bar)

        placeholder = QFrame()
        placeholder.setProperty("role", "empty")
        empty_layout = QVBoxLayout(placeholder)
        empty = hint_label(
            tr(
                "Rien n'est remplacé : le jeu a son apparence et ses sons d'origine.\n"
                "Ouvrez « Personnages » ou « Sons, images, objets » pour faire un premier remplacement."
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
                    "Désactiver garde votre modification ici, prête à revenir. Restaurer l'original la met à la corbeille, où elle reste "
                    "{0} jours. Les fichiers du jeu, du Steam Workshop et de vos autres addons ne sont jamais modifiés.", TRASH_DAYS,
                )
            )
        )
        self.packs = PackActions(self.ctx, self._game, self, self.bar)
        self.packs.said.connect(self._on_said)
        self.switches = SwitchActions(self.ctx, self, self.bar)
        self.switches.said.connect(self.banner.show_message)
        self.switches.switched.connect(self._follow)
        self.care = ModelCare(self.ctx, self, self.bar)
        self.care.started.connect(self.banner.hide)
        self.care.said.connect(self.banner.show_message)
        self.renewals = Renewals(self.ctx, self._sources, self.switches, self.bar, self)
        self.renewals.said.connect(self.banner.show_message)
        self.btn_renew.clicked.connect(lambda: self._renew(self._sources.stale))
        self.btn_all_off.clicked.connect(lambda: self.switches.off())
        self.btn_all_on.clicked.connect(lambda: self.switches.on())
        self.btn_forget.clicked.connect(lambda: self.switches.forget(self.saved))
        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_trash.clicked.connect(self.open_trash)
        self.btn_export.clicked.connect(lambda: self.shareRequested.emit(None))

    # ------------------------------------------------------------------ contenu

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self.banner.hide()
        if self._shown != self._content():
            self._redraw()
        self._game.refresh()

    def _on_changed(self) -> None:
        """Cachée, la page attend : elle se refera à son retour, au lieu de figer celle que le joueur regarde."""
        if self.isVisible():
            self.refresh()

    def _on_sources(self) -> None:
        """L'auteur d'un addon l'a mis à jour, ou ses nouveautés viennent d'être prises. Le message affiché reste valable."""
        if self.isVisible():
            self._redraw()

    def _renew(self, names: Collection[str]) -> None:
        """Prend la nouvelle version de ce que ces addons ont changé."""
        self.banner.hide()
        self.renewals.renew(names, self._game.resources)

    def _add_news(self, texts: QVBoxLayout, names: Collection[str], news: str) -> None:
        """Une nouvelle version existe : de quoi la prendre, ou n'en plus entendre parler."""
        if not names:
            return
        texts.addWidget(text_label(f"↻  {news}", "news"))
        take = make_button(tr("Mettre à jour"), "small", tooltip=tr(
            "Refaire cette modification avec la nouvelle version de son addon. Vos réglages sont conservés, et vous pourrez revenir en arrière."
        ))
        set_property(take, "highlight", "yes")
        take.clicked.connect(lambda _on=False: self._renew(names))
        leave = make_button(tr("Garder la mienne"), "link", tooltip=tr("Ne plus proposer cette version-là. Les prochaines le seront."))
        leave.clicked.connect(lambda _on=False: self.renewals.keep(names))
        for button, called in ((take, "renew"), (leave, "keep")):
            button.setObjectName(f"{called}:{min(names)}")
        _put_below(texts, [take, leave])

    def _on_game(self) -> None:
        if self.isVisible():
            self._redraw()

    def refresh(self) -> None:
        self.banner.hide()  # le message précédent ne correspond peut-être plus à ce qui est affiché
        self._redraw()

    def _redraw(self) -> None:
        with same_place(self.area):
            self._fill()

    def _content(self) -> tuple:
        """Tout ce que la page montre. Tant que rien n'y change, elle reste telle quelle : la refaire prend un tiers de seconde."""
        addons_dir = normalize_addons_dir(self.ctx.settings.shinri_addons_dir)
        return (
            addons_dir, active_replacements(addons_dir), resource_changes(addons_dir), self.switches.saved, installed_packs(self.ctx.store.data_dir),
            len(Trash(self.ctx.data_dir).folders()), sorted(self._sources.stale), self._sources.count(), id(self._game.catalog), id(self._game.resources),
        )

    def _fill(self) -> None:
        self._shown = self._content()
        addons_dir, self._active, self.resources, self.saved, self.installed, thrown, *_rest = self._shown
        clear_layout(self._list)
        self._later.clear()
        kept = self._eye is not None or self.area.verticalScrollBar().value() > 0  # rester au même endroit demande la page entière
        self._room = len(self.resources) + len(self.saved) if kept else _AT_ONCE
        self._tiles.clear()
        self._portraits.clear()
        self._thumbs.clear()
        self._figures.clear()
        self.cards.clear()
        if self.installed:
            self.cards["packs"] = self._packs_card()
            self._list.addWidget(self.cards["packs"])
        groups: dict[str, list[Replacement]] = {}
        for replacement in self._active:
            groups.setdefault(replacement.character_id, []).append(replacement)
        people: dict[str, list[Saved]] = {}
        kinds: dict[Kind, list[ResourceChange]] = {}
        apart: dict[Kind, list[Saved]] = {}
        for one in self.saved:
            if one.character is not None:
                people.setdefault(one.character.character_id, []).append(one)
            elif one.resource is not None:
                apart.setdefault(kind_of(one.resource.path), []).append(one)
        for change in self.resources.values():
            kinds.setdefault(kind_of(change.path), []).append(change)
        names = {cid: found[0].character for cid, found in groups.items()} | {
            cid: found[0].character.character for cid, found in people.items() if found[0].character is not None
        }
        for character_id in sorted(names, key=names.__getitem__):
            card = self._card(character_id, names[character_id], groups.get(character_id, []), people.get(character_id, []))
            self.cards[character_id] = card
            self._list.addWidget(card)
        for kind in (k for k in Kind if k in kinds or k in apart):
            self.cards[kind.value] = self._resource_card(kind, kinds.get(kind, []), apart.get(kind, []))
            self._list.addWidget(self.cards[kind.value])
        self._list.addStretch(1)
        self._stack.setCurrentIndex(1 if names or kinds or apart or self.installed else 0)
        sprites = sum(r.layer is Layer.SPRITES for r in self._active)
        self._show_counts(len(self._models(self._active)) + sprites + len(together(self.resources.values())))
        self.btn_trash.setText(tr("Corbeille ({0})", thrown))
        self.btn_trash.setVisible(bool(thrown))
        self.btn_export.setEnabled(bool(groups or kinds) and not self.ctx.busy)
        self._show_portraits()
        self._on_busy(self.ctx.busy)
        if self._later:
            self._slices.start()
        else:
            self._slices.stop()
            self._ask_thumbs(addons_dir)
        self._drawn = {figure.key: self._drawn[figure.key] for figure, _thumb in self._figures if figure.key in self._drawn}
        missing = [figure for figure, _thumb in self._figures if figure.key not in self._drawn]
        if missing:
            ratio = self.devicePixelRatioF()
            self._sculptor.request(portraits_job(missing, round((FIGURE[0] - 8) * ratio), round((FIGURE[1] - 8) * ratio)))
        if addons_dir is not None and self._tiles:
            places = [(r.folder, addons_dir, r) for r in self._active if r.sprites]
            places += [(one.id, one.root, one.sprites) for one in self.saved if one.sprites is not None]
            self._viewer.request(applied_previews_job(places))

    def _go_on(self) -> None:
        """Fait les lignes suivantes, quelques-unes à la fois."""
        end = time.perf_counter() + _SLICE
        while self._later and time.perf_counter() < end:
            card = self._later[0][0]
            block = QWidget()  # monté à part : posée sur une page visible, chaque pièce en ferait refaire toute la mise en page
            rows = QVBoxLayout(block)
            rows.setContentsMargins(0, 0, 0, 0)
            rows.setSpacing(card.spacing())
            while self._later and self._later[0][0] is card and (not rows.count() or time.perf_counter() < end):
                _card, build, content = self._later.pop(0)
                rows.addLayout(build(content))
            card.addWidget(block)
        if not self._later:
            self._slices.stop()
            self._ask_thumbs(normalize_addons_dir(self.ctx.settings.shinri_addons_dir))

    def _ask_thumbs(self, addons_dir: Path | None) -> None:
        if not self._thumbs or addons_dir is None:
            return
        pictures = {
            one.id: (one.root / folder_of(one.resource.path), one.resource.path) for one in self.saved if one.id in self._thumbs and one.resource
        }
        index = self._game.resources or ResourceIndex()
        self._miniatures.request(thumbs_job(index, [path for path in self._thumbs if path not in pictures], addons_dir, pictures))

    def _figure(self, replacement: Replacement, root: Path) -> Thumb:
        """Emplacement du modèle en 3D ; son image arrive dès qu'elle est dessinée."""
        thumb = Thumb(*FIGURE)
        thumb.setProperty("ground", "middle")
        if self._game.catalog is not None:
            figure = figure_in_place(replacement, root, self._game.catalog.game)
            self._figures.append((figure, thumb))
            thumb.show_image(self._drawn.get(figure.key))
        return thumb

    def _on_figure(self, _number: str, _kind: str, info: dict) -> None:
        self._drawn[info["key"]] = info["image"]
        for figure, thumb in self._figures:
            if figure.key == info["key"]:
                thumb.show_image(info["image"])

    @staticmethod
    def _models(found: list[Replacement]) -> list[list[Replacement]]:
        """Modèles en place ; un même modèle sert souvent à plusieurs tenues."""
        models: dict[tuple[str, str, Origin], list[Replacement]] = {}
        for replacement in (r for r in found if r.layer is Layer.MODEL):
            models.setdefault((replacement.character_id, replacement.model, replacement.origin), []).append(replacement)
        return list(models.values())

    def _show_counts(self, active: int) -> None:
        off = len(self.saved)
        parts = [counted(active, "1 modification active", "{0} modifications actives") if active else tr("Aucune modification active")]
        parts += [counted(off, "1 désactivée", "{0} désactivées")] if off else []
        self.counts.setText(" · ".join(parts))
        self.all_bar.setVisible(bool(active or off))
        newer = self._sources.count() if self._sources.stale else 0
        self.btn_renew.setVisible(newer > 1)
        self.btn_renew.setText(tr("Tout mettre à jour ({0})", newer))
        self.btn_all_off.setVisible(bool(active))
        self.btn_all_on.setVisible(bool(off))
        self.btn_forget.setVisible(off > 1)

    def show_character(self, character_id: str) -> None:
        card = self.cards.get(character_id)
        if card is not None:
            self._canvas.layout().activate()
            self.area.ensureWidgetVisible(card, 0, 20)

    def _card(self, character_id: str, name: str, found: list[Replacement], saved: list[Saved]) -> QFrame:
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
        names.addWidget(text_label(name, "title"))
        names.addWidget(hint_label(tr("Remplacé : {0}", summary(found)) if found else tr("Apparence d'origine")))
        head.addWidget(portrait)
        head.addLayout(names, 1)
        if found:
            share = make_button(tr("Partager"), "small", tooltip=tr("Partager seulement ce personnage"))
            share.setObjectName(f"share:{character_id}")
            share.clicked.connect(lambda: self.shareRequested.emit(character_keys(found)))
            everything = make_button(tr("Tout restaurer"), "danger", tooltip=tr("Retrouver toute l'apparence d'origine de ce personnage"))
            everything.setObjectName("restoreAll")
            everything.clicked.connect(lambda: self.restore_all(character_id))
            head.addWidget(share)
            head.addWidget(everything)
        layout.addLayout(head)
        for text in self._problems(found):
            layout.addWidget(text_label(f"⚠  {text}", "warning"))
        # Ce qui est désactivé reste avec ce qui lui ressemble : en touchant un interrupteur, on ne perd pas l'élément de vue.
        rows = [self._model_row(same) for same in self._models(found)]
        rows += [self._saved_row(one) for one in saved if one.models]
        rows += [self._sprites_row(replacement) for replacement in found if replacement.layer is Layer.SPRITES]
        rows += [self._saved_row(one) for one in saved if not one.models]
        for row in rows:
            layout.addWidget(rule())
            layout.addLayout(row)
        return card

    # ------------------------------------------------------------------ interrupteurs

    def _switch(self, name: str, target: Target) -> Switch:
        """Allumé : cette modification est dans le jeu."""
        switch = Switch(True, name)
        switch.setObjectName(f"off:{(target.paths or target.folders)[0]}")
        switch.clicked.connect(lambda _on=False, called=switch.objectName(): self._flip(called, lambda: self.switches.off([target])))
        return switch

    def _found(self, names: set[str]) -> Switch | None:
        return next((s for s in self._canvas.findChildren(Switch) if s.objectName() in names and s.isVisibleTo(self._canvas)), None)

    def _flip(self, name: str, act: Callable[[], None]) -> None:
        switch = self._found({name})
        self._eye = switch.mapTo(self, QPoint(0, 0)).y() if switch is not None else None
        act()

    def _follow(self, done: Switched) -> None:
        """La liste est refaite et un message est apparu : l'interrupteur touché reste au même endroit de l'écran."""
        eye, self._eye = self._eye, None
        if eye is None or not (done.on or done.off):
            return
        if done.on:
            names = {f"off:{name}" for one in done.on for name in (*(r.folder for r in one.models), *(c.path for c in one.resources))}
            names |= {f"off:{one.sprites.folder}" for one in done.on if one.sprites is not None}
        else:
            names = {f"on:{one.id}" for one in done.off}
        self.layout().activate()
        with same_place(self.area):
            pass
        switch = self._found(names)
        if switch is not None:
            bar = self.area.verticalScrollBar()
            bar.setValue(bar.value() + switch.mapTo(self, QPoint(0, 0)).y() - eye)
            self.area.ensureWidgetVisible(switch, 0, 20)

    def _saved_row(self, saved: Saved) -> QHBoxLayout:
        """Une modification désactivée : la remettre en jeu, ou l'oublier."""
        row = QHBoxLayout()
        row.setSpacing(12)
        switch = Switch(False, saved.name)
        switch.setObjectName(f"on:{saved.id}")
        switch.clicked.connect(lambda _on=False: self._flip(f"on:{saved.id}", lambda: self.switches.on([saved.id])))
        edge = Qt.AlignmentFlag.AlignVCenter if saved.resource is not None else Qt.AlignmentFlag.AlignTop
        row.addWidget(switch, 0, edge)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        date = tr("désactivé le {0}", format_date(saved.saved_at))
        if saved.models:
            first = saved.models[0]
            row.addWidget(self._figure(first, saved.root), 0, edge)
            texts.addWidget(section_label(tr("Modèle 3D")))
            texts.addWidget(text_label(first.model, "off"))
            texts.addWidget(hint_label(tr("{0} · {1} · {2}", first.origin.describe(), ", ".join(r.outfit for r in saved.models), date)))
            texts.addStretch(1)
        elif saved.sprites is not None:
            main = [c for c in saved.sprites.sprites if not c.follows]
            texts.addWidget(section_label(tr("Sprites de procès")))
            texts.addWidget(text_label(counted(len(main), "1 image", "{0} images"), "off"))
            outfit = [saved.sprites.outfit] if saved.sprites.outfit_id else []
            texts.addWidget(hint_label(" · ".join([origins_text([c.origin for c in main]), *outfit, date])))
            texts.addWidget(self._saved_tiles(saved.id, main))
        elif saved.resource is not None:
            resource = Resource.of(saved.resource.path)
            thumb = Thumb(44, 44, "♪" if resource.sound else "")
            if resource.drawn:
                self._thumbs[saved.id] = thumb
            row.addWidget(thumb)
            texts.addWidget(text_label(resource.title, "off"))
            parts = [resource.place, origins_text([c.origin for c in saved.resources], short=True), versions_text(len(saved.resources)), date]
            texts.addWidget(hint_label(" · ".join(part for part in parts if part)))
        row.addLayout(texts, 1)
        forget = make_button(tr("Supprimer"), "small", tooltip=tr("Mettre cette modification désactivée à la corbeille"))
        forget.setObjectName(f"forget:{saved.id}")
        forget.clicked.connect(lambda _on=False: self.switches.forget([saved]))
        row.addWidget(forget, 0, edge)
        return row

    def _saved_tiles(self, key: str, changes: list[SpriteChange]) -> QWidget:
        host = QWidget()
        flow = FlowLayout(host, 6)
        for change in changes[:MAX_SAVED_TILES]:
            view = PictureView(52, 70)
            view.setEnabled(False)
            self._tiles[key, change.slot] = view
            flow.addWidget(view)
        if len(changes) > MAX_SAVED_TILES:
            flow.addWidget(hint_label(tr("et {0} autre{0||s}.", len(changes) - MAX_SAVED_TILES), wrap=False))
        return host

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

    def _resource_card(self, kind: Kind, changes: list[ResourceChange], saved: list[Saved]) -> QFrame:
        card = QFrame()
        card.setProperty("role", "card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(text_label(kind.label, "title"), 1)
        groups = together(changes)
        if len(groups) > 1:
            everything = make_button(tr("Tout restaurer"), "danger", tooltip=tr("Retrouver l'original de ces {0} ressources", len(groups)))
            everything.setObjectName("restoreAll")
            everything.clicked.connect(lambda: self._restore_resources([c.path for c in changes], len(groups), kind.label))
            head.addWidget(everything)
        layout.addLayout(head)
        rows = [(natural(Resource.of(group[0].path).title), 0, self._resource_row, group) for group in groups]
        rows += [(natural(Resource.of(one.resource.path).title), 1, self._saved_row, one) for one in saved if one.resource is not None]
        for _title, _off, build, content in sorted(rows, key=lambda row: row[:2]):  # chacune garde sa place, activée ou non
            if self._room > 0:
                self._room -= 1
                layout.addLayout(build(content))
            else:
                self._later.append((layout, build, content))
        return card

    def _resource_row(self, group: list[ResourceChange]) -> QHBoxLayout:
        """Une ressource, avec toutes ses versions remplacées."""
        change, paths = group[0], [c.path for c in group]
        resource = Resource.of(change.path)
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(self._switch(resource.title, Target(paths=tuple(paths))))
        thumb = Thumb(44, 44, "♪" if resource.sound else "")
        if resource.drawn:
            self._thumbs[change.path] = thumb
        row.addWidget(thumb)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        texts.addWidget(text_label(resource.title, "headline"))
        parts = [
            resource.place, origins_text([c.origin for c in group], short=True), versions_text(len(group)),
            tr("depuis le {0}", format_date(change.applied_at)),
        ]
        texts.addWidget(hint_label(" · ".join(part for part in parts if part)))
        self._add_news(texts, self._sources.stale & set(paths), _RENEWED)
        for note in change.notes:
            texts.addWidget(text_label(f"⚠  {note}", "warning"))
        row.addLayout(texts, 1)
        if change.origin.workshop_id:
            page = make_button(tr("Page Workshop"), "flat", tooltip=tr("Ouvrir la page Steam de l'addon d'où cela vient, dans votre navigateur"))
            page.clicked.connect(lambda _on=False, wid=change.origin.workshop_id: open_workshop_pages([wid]))
            row.addWidget(page)
        share = make_button(tr("Partager"), "small", tooltip=tr("Partager seulement cette ressource"))
        share.setObjectName(f"share:{change.path}")
        share.clicked.connect(lambda: self.shareRequested.emit({resource_key(path) for path in paths}))
        edit = make_button(tr("Modifier"), "small", tooltip=tr("Rouvrir ce son ou cette image, pour en mettre un autre ou changer ses réglages"))
        edit.setObjectName(f"edit:{change.path}")
        edit.clicked.connect(lambda: self.resourceRequested.emit(change.path))
        restore = make_button(tr("Restaurer l'original"), "small", tooltip=tr("Effacer cette modification : le jeu retrouve son fichier d'origine"))
        restore.setObjectName(f"restore:{change.path}")
        restore.clicked.connect(lambda: self._restore(restore_resources_job(Workshop.of(self.ctx), paths)))
        for button in (share, edit, restore) if shareable(change) else (edit, restore):
            row.addWidget(button)
        return row

    def _restore_resources(self, paths: list[str], count: int, label: str) -> None:
        if self._confirm(label, tr("{0} remplacements", count), what_for=tr("Rendre à cette rubrique ses fichiers d'origine ?")):
            self._restore(restore_resources_job(Workshop.of(self.ctx), paths))

    def _on_thumb(self, path: str, _kind: str, info: dict) -> None:
        if path in self._thumbs:
            self._thumbs[path].show_image(info["image"])

    def _problems(self, found: list[Replacement]) -> list[str]:
        addons_dir = normalize_addons_dir(self.ctx.settings.shinri_addons_dir)
        lines = []
        missing = sum(r.missing(addons_dir) for r in found) if addons_dir is not None else 0
        if missing:
            lines.append(tr("{0} fichier{0||s} {0|a|ont} disparu du dossier du jeu. Refaites ce remplacement, ou restaurez "
                            "l'original.", missing))
        catalog = self._game.catalog
        if catalog is not None and any(r.outdated(catalog) for r in found):
            lines.append(tr("Le jeu a changé les fichiers de ce personnage : ce remplacement n'a plus d'effet. Refaites-le."))
        return lines

    def _model_row(self, same: list[Replacement]) -> QHBoxLayout:
        first = same[0]
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(self._switch(first.model, Target(tuple(r.folder for r in same))), 0, Qt.AlignmentFlag.AlignTop)
        addons_dir = normalize_addons_dir(self.ctx.settings.shinri_addons_dir)
        if addons_dir is not None:
            row.addWidget(self._figure(first, addons_dir), 0, Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(section_label(tr("Modèle 3D")))
        texts.addWidget(text_label(first.model, "headline"))
        names = ", ".join(r.outfit for r in same)
        arms = tr("bras remplacés aussi") if first.arms else tr("bras d'origine")
        texts.addWidget(hint_label(tr("Provenance : {0}\n{1} · {2} · depuis le {3}", first.origin.describe(), names, arms, format_date(first.applied_at))))
        for note in first.notes[:3]:
            texts.addWidget(text_label(f"⚠  {note}", "warning"))
        self._add_news(texts, self._sources.stale & {r.folder for r in same}, _RENEWED)
        broken, stuck = self.care.problems(same)
        if broken:
            texts.addWidget(text_label(tr("⚠  Le jeu refuse ce modèle : il affiche « ERROR » en rouge à sa place."), "warning"))
        if stuck:
            texts.addWidget(text_label(
                tr(
                    "⚠  Une version précédente du logiciel a posé ce modèle : ses accessoires se retirent dans l'aperçu de l'inventaire, mais "
                    "pas en jeu."
                ), "warning",
            ))
        row.addLayout(texts, 1)
        own = []
        for care in self.care.buttons(same):
            button = make_button(care.text, "small", tooltip=care.tip)
            button.setObjectName(care.name)
            if care.urgent:
                set_property(button, "highlight", "yes")
            button.clicked.connect(lambda _on=False, action=care.action: action())
            own.append(button)
        restore = make_button(tr("Restaurer le modèle d'origine"), "small", tooltip=tr("Effacer cette modification : le personnage retrouve son modèle 3D d'origine"))
        restore.setObjectName("restoreModel")
        restore.clicked.connect(lambda: self._restore(restore_job(Workshop.of(self.ctx), first.character_id, model=[r.outfit_id for r in same])))
        _put_below(texts, [*own, self._edit_button(first.character_id, MODEL), restore, *self._page_button([first.origin])])
        texts.addStretch(1)
        return row

    def _sprites_row(self, replacement: Replacement) -> QVBoxLayout:
        column = QVBoxLayout()
        column.setSpacing(8)
        main = [c for c in replacement.sprites if not c.follows]
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(self._switch(tr("Sprites de procès"), Target((replacement.folder,))), 0, Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(section_label(tr("Sprites de procès")))
        outfit = f"\n{replacement.outfit}" if replacement.outfit_id else ""
        icons = len(replacement.sprites) - len(main)
        created = "" if not icons else (tr(" Sa petite icône a été refaite.") if icons == 1 else tr(" Leurs {0} petites icônes ont été refaites.", icons))
        texts.addWidget(hint_label(tr("Provenance : {0}.{1}{2}", origins_text([c.origin for c in main]), created, outfit)))
        fresh = self._sources.stale & {sprite_key(replacement.folder, c) for c in main}
        self._add_news(texts, fresh, counted(
            len(fresh), "Leur auteur a refait 1 de ces images : une nouvelle version est disponible.",
            "Leur auteur a refait {0} de ces images : une nouvelle version est disponible.",
        ))
        old = len(replacement.old_framings)
        if old:
            texts.addWidget(text_label(
                counted(
                    old, "⚠  1 image vient d'une version précédente du logiciel : le personnage peut y être trop petit ou décalé.",
                    "⚠  {0} images viennent d'une version précédente du logiciel : le personnage peut y être trop petit ou décalé.",
                ), "warning",
            ))
        row.addLayout(texts, 1)
        own = []
        if old:
            again = make_button(tr("Recadrer automatiquement"), "small", tooltip=tr("Vous verrez le résultat avant de l'appliquer"))
            again.setObjectName(f"reframe:{replacement.character_id}")
            set_property(again, "highlight", "yes")
            again.clicked.connect(lambda: self.reframeRequested.emit(replacement.character_id, replacement.outfit_id))
            own.append(again)
        restore = make_button(tr("Restaurer tous les sprites"), "small", tooltip=tr("Effacer ces modifications : le personnage retrouve toutes ses images d'origine"))
        restore.setObjectName("restoreSprites")
        restore.clicked.connect(lambda: self._restore_slots(replacement, None))
        _put_below(texts, [*own, self._edit_button(replacement.character_id, SPRITES), restore, *self._page_button([c.origin for c in main])])
        column.addLayout(row)
        host = QWidget()
        flow = FlowLayout(host, 12)
        folder = self._folder(replacement)
        for change in main:
            tile = SpriteTile(change, folder.title(change.slot) if folder is not None else change.slot.label)
            tile.restore.clicked.connect(lambda _checked=False, slot=change.slot: self._restore_slots(replacement, slot))
            tile.view.clicked.connect(lambda: self.editRequested.emit(replacement.character_id, SPRITES))
            self._tiles[replacement.folder, change.slot] = tile.view
            flow.addWidget(tile)
        column.addWidget(host)
        return column

    def _folder(self, replacement: Replacement) -> SpriteFolder | None:
        """Images d'origine de cette tenue, quand les fichiers du jeu ont été lus."""
        catalog = self._game.catalog
        character = catalog.character(replacement.character_id) if catalog is not None else None
        outfit = character.outfit(replacement.outfit_id) if character is not None else None
        return sprite_folder(catalog, outfit.sprites) if outfit is not None else None

    def _edit_button(self, character_id: str, view: int) -> QPushButton:
        change = make_button(tr("Modifier"), "small", tooltip=tr("Rouvrir la page de ce personnage, pour changer encore quelque chose"))
        change.clicked.connect(lambda: self.editRequested.emit(character_id, view))
        return change

    def _page_button(self, origins: list[Origin]) -> list[QPushButton]:
        """Aucun bouton pour ce qui ne vient pas du Workshop."""
        pages = list(dict.fromkeys(o.workshop_id for o in origins if o.workshop_id))
        if not pages:
            return []
        page = make_button(tr("Page Workshop"), "flat", tooltip=tr("Ouvrir la page Steam de l'addon d'où cela vient, dans votre navigateur"))
        page.clicked.connect(lambda: open_workshop_pages(pages))
        return [page]

    def _on_previews(self, images: dict[tuple[str, Slot], Shown]) -> None:
        for key, view in self._tiles.items():
            view.set_picture(images.get(key))

    def _show_portraits(self) -> None:
        for character_id, thumb in self._portraits.items():
            thumb.show_image(self._game.portraits.get(character_id))

    def _on_busy(self, busy: bool) -> None:
        self._canvas.setEnabled(not busy)
        for button in (self.btn_refresh, self.btn_trash, self.btn_renew, self.btn_all_on, self.btn_all_off, self.btn_forget):
            button.setEnabled(not busy)
        self.btn_export.setEnabled(not busy and bool(self._active or self.resources))

    # ------------------------------------------------------------------ restaurer

    def _restore(self, job: Job) -> None:
        self.banner.hide()
        self.switches.restore(job)

    def open_trash(self) -> None:
        dialog = TrashDialog(self.ctx, self.window())
        dialog.exec()
        dialog.deleteLater()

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
