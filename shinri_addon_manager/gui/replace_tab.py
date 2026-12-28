"""Onglet « Remplacer un personnage » : à gauche le personnage, à droite son modèle 3D ou ses sprites de procès."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QResizeEvent, QShowEvent
from PySide6.QtWidgets import QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget

from ..core.characters import Character
from ..core.environment import normalize_addons_dir
from ..core.game_files import Catalog
from ..core.replacements import Layer, Replacement, active_replacements
from ..core.reserve import Reserve, Saved
from ..core.workshop_addon import OpenedAddon
from ..i18n import listed, tr
from .character_list import CharacterList
from .context import AppContext
from .game import GameWatcher
from .model_panel import ModelPanel
from .navigation import SHORT, Guide, page_header
from .packs import character_keys
from .replace_widgets import JobBar
from .sprites_panel import SpritesPanel
from .widgets import Banner, FlowLayout, Segments, hint_label, make_button, set_tip, text_label

MODEL, SPRITES = 0, 1


def summary(replacements: list[Replacement]) -> str:
    """« modèle 3D et 3 images » pour les remplacements d'un même personnage."""
    images = sum(1 for r in replacements for c in r.sprites if not c.follows)
    parts = [tr("modèle 3D")] if any(r.layer is Layer.MODEL for r in replacements) else []
    if images:
        parts.append(tr("{0} image{1} de procès", images, 's' if images > 1 else ''))
    return listed(parts)


class ReplaceTab(QWidget):
    showReplacements = Signal(str)  # ID du personnage
    shareRequested = Signal(object)  # éléments à partager : {clé}
    requestSettings = Signal()

    def __init__(self, ctx: AppContext, game: GameWatcher, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx, self._game = ctx, game
        self._active: list[Replacement] = []
        self._saved: list[Saved] = []  # modifications désactivées
        self._marks: dict[str, str] = {}  # personnages remplacés
        self._short = False
        self._build()
        game.loaded.connect(self._on_game)
        game.failed.connect(self._on_game_failed)
        game.portraitsReady.connect(self._show_portraits)
        ctx.replacementsChanged.connect(self.refresh_state)
        ctx.settingsChanged.connect(self.refresh_state)

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 14)
        root.setSpacing(10)
        top = QHBoxLayout()
        header, _note = page_header(tr("Personnages"), tr("Donnez à un personnage un autre modèle 3D, d'autres expressions de procès, une autre image d'interruption."))
        top.addLayout(header, 1)
        self.guide = Guide(self.ctx, "personnages", [
            (tr("Choisissez un personnage"), tr("Dans la liste de gauche : ce sont les noms affichés en jeu.")),
            (tr("Choisissez quoi changer"), tr("« Modèle 3D » pour son corps, « Sprites de procès » pour ses images.")),
            (tr("Appliquez"), tr("Le bouton du bas met tout en place. Relancez le jeu s'il est ouvert.")),
        ])
        top.addWidget(self.guide.button, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(top)
        root.addWidget(self.guide)
        self.banner = Banner()
        root.addWidget(self.banner)
        columns = QHBoxLayout()
        columns.setSpacing(18)
        root.addLayout(columns, 1)

        left = QVBoxLayout()
        left.setSpacing(8)
        self.characters = CharacterList()
        left.addWidget(self.characters, 1)
        self.origin_hint = hint_label("")
        self.origin_hint.hide()
        left.addWidget(self.origin_hint)
        host = QWidget()
        host.setLayout(left)
        left.setContentsMargins(0, 0, 0, 0)
        host.setFixedWidth(250)
        columns.addWidget(host)

        right = QVBoxLayout()
        right.setSpacing(10)
        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(1)
        self.title = text_label(tr("Aucun personnage choisi"), "title")
        self.status = hint_label(tr("Cliquez sur un personnage dans la liste : elle suit les noms affichés en jeu."))
        titles.addWidget(self.title)
        titles.addWidget(self.status)
        header.addLayout(titles, 1)
        self.btn_restore = make_button(tr("Voir ou restaurer"), "small", tooltip=tr("Ouvrir « Mes modifications » sur ce personnage, pour retrouver son apparence d'origine"))
        self.btn_share = make_button(tr("Partager"), "small", tooltip=tr("Partager seulement ce personnage"))
        for button in (self.btn_share, self.btn_restore):
            button.hide()
            header.addWidget(button)
        right.addLayout(header)
        self.segments = Segments([tr("Modèle 3D"), tr("Sprites de procès")])
        set_tip(self.segments.button(MODEL), tr("Le corps du personnage dans le jeu, et ses accessoires"))
        set_tip(self.segments.button(SPRITES), tr("Les images du personnage pendant un procès : ses expressions, et l'image de ses interruptions"))
        views = QWidget()
        bar = FlowLayout(views, 14, even=True)  # sur une petite fenêtre, la taille des images passe dessous
        bar.addWidget(self.segments)
        right.addWidget(views)
        self.bar = JobBar(self.ctx)
        self.model_panel = ModelPanel(self.ctx, self._game, self.bar)
        self.sprites_panel = SpritesPanel(self.ctx, self._game, self.bar)
        self.views = QStackedWidget()
        self.views.addWidget(self.model_panel)
        self.views.addWidget(self.sprites_panel)
        bar.addWidget(self.sprites_panel.look_bar)
        self.sprites_panel.look_bar.hide()
        right.addWidget(self.views, 1)
        right.addWidget(self.bar)
        columns.addLayout(right, 1)

        self.segments.changed.connect(self.views.setCurrentIndex)
        self.segments.changed.connect(lambda index: self.sprites_panel.look_bar.setVisible(index == SPRITES))
        self.characters.chosen.connect(self._on_character)
        self.btn_restore.clicked.connect(self._on_restore)
        self.btn_share.clicked.connect(lambda: self.shareRequested.emit(character_keys(self._mine())))
        for panel in (self.model_panel, self.sprites_panel):
            panel.switches.said.connect(self.banner.show_message)
        self.model_panel.care.started.connect(self.banner.hide)
        self.model_panel.care.said.connect(self.banner.show_message)
        self.model_panel.spritesOffered.connect(lambda addon: self._hand_over(SPRITES, addon))
        self.sprites_panel.modelsOffered.connect(lambda addon: self._hand_over(MODEL, addon))
        self.sprites_panel.pendingChanged.connect(self._show_state)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        if (self.height() < SHORT) is not self._short:
            self._short = not self._short
            self._show_state()

    # ------------------------------------------------------------------ fichiers du jeu

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self.banner.hide()  # le message de la dernière visite ne correspond peut-être plus à ce qui est affiché
        self.refresh_state()
        if self._game.catalog is None:
            self.status.setText(tr("Lecture des personnages du jeu…"))
        else:
            self._warn_if_empty(self._game.catalog)
        self._game.refresh()

    def _warn_if_empty(self, catalog: Catalog) -> None:
        if not catalog.game.packages:
            self.banner.show_message(
                "warn",
                tr(
                    "Les fichiers officiels de Shinri Trial (modèles et sprites) n'ont pas été trouvés dans le Workshop de Steam. "
                    "Lancez le jeu une fois pour qu'il les télécharge : sans eux, un remplacement peut rester sans effet."
                ),
            )

    def _on_game(self, catalog: Catalog) -> None:
        self.banner.hide()
        current = self.characters.current
        self.characters.set_characters(catalog.characters)
        self.characters.set_portraits(self._game.portraits)
        self.origin_hint.setVisible(not catalog.live)
        self.origin_hint.setText(tr("Liste livrée avec le logiciel. Rejoignez une partie de Shinri Trial pour qu'elle se mette à jour."))
        self._warn_if_empty(catalog)
        if current is None or self.characters.current is None:
            self._on_character(None)
        self.refresh_state()

    def _show_portraits(self) -> None:
        self.characters.set_portraits(self._game.portraits)

    def _on_game_failed(self, message: str) -> None:
        self.status.setText("")
        self.banner.show_message("err", message, tr("Ouvrir les paramètres"), self.requestSettings.emit)

    # ------------------------------------------------------------------ personnage choisi

    def _on_character(self, character: Character | None) -> None:
        self.model_panel.set_character(character)
        self.sprites_panel.set_character(character)
        self._show_state()

    def refresh_state(self) -> None:
        """Relit les remplacements en place : ils sont décrits dans les dossiers du jeu eux-mêmes."""
        self._active = active_replacements(normalize_addons_dir(self.ctx.settings.shinri_addons_dir))
        self._saved = Reserve(self.ctx.data_dir).all()
        marks: dict[str, list[Replacement]] = {}
        for replacement in self._active:
            marks.setdefault(replacement.character_id, []).append(replacement)
        self._marks = {cid: tr("Remplacé : {0}", summary(found)) for cid, found in marks.items()}
        self._show_state()

    def _show_state(self) -> None:
        pending = self.sprites_panel.pending_by_character()
        self.characters.set_marks(self._marks, {cid: tr("{0} modification{1} en attente", n, 's' if n > 1 else '') for cid, n in pending.items()})
        character = self.characters.current
        mine = self._mine()
        mine_off = [one for one in self._saved if character is not None and one.character is not None and one.character.character_id == character.id]
        self.model_panel.set_current([r for r in mine if r.layer is Layer.MODEL], [one for one in mine_off if one.models])
        for button in (self.btn_share, self.btn_restore):
            button.setVisible(bool(mine))
        if character is None:
            self.title.setText(tr("Aucun personnage choisi"))
            self.status.setText(tr("Cliquez sur un personnage dans la liste : elle suit les noms affichés en jeu."))
            return
        self.title.setText(character.name)
        where = " · ".join(t for t in (character.title, character.series) if t)
        look = tr("Remplacé : {0}", summary(mine)) if mine else tr("Apparence d'origine")
        self.status.setText(look if self._short else f"{where}\n{look}")
        set_tip(self.title, where)

    def _mine(self) -> list[Replacement]:
        """Remplacements en place pour le personnage choisi."""
        character = self.characters.current
        return [r for r in self._active if character is not None and r.character_id == character.id]

    def _on_restore(self) -> None:
        character = self.characters.current
        if character is not None:
            self.showReplacements.emit(character.id)

    def open_character(self, character_id: str, view: int) -> None:
        """Depuis l'onglet « Remplacements » : changer encore ce personnage."""
        self.characters.select(character_id)
        self.segments.select(view)

    def _hand_over(self, view: int, addon: OpenedAddon) -> None:
        """Un même addon contient souvent le modèle et les sprites : inutile de recoller son lien."""
        (self.sprites_panel if view == SPRITES else self.model_panel).open_addon(addon)
        self.segments.select(view)
