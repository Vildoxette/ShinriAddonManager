"""Accueil : par où commencer, et ce qui est en place."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPaintEvent, QPixmap, QPolygonF, QRegion, QResizeEvent, QShowEvent,
)
from PySide6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QVBoxLayout, QWidget

from ..constants import APP_NAME, AUTHOR
from ..core.environment import check_environment, normalize_addons_dir
from ..core.overrides import resource_changes, together
from ..core.replacements import active_replacements, deaf_to_emotes, stuck_accessories
from ..i18n import counted, listed, tr
from .banner_view import Framed, Place, View
from .context import AppContext
from .palette import mix
from .renewal import SourceWatcher
from .scenery import Scenery
from .theme import COLORS, picture_icon, set_icon, title_font
from .widgets import FlowLayout, make_button, scroll_area, set_tip, text_label

_LEAN = 22  # biais des cartes
_GAP = 10
_TALL = 104


class Hero(QWidget):
    """Bandeau : l'image choisie par le joueur, assombrie du côté du texte."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(124)
        self._framed = Framed(Place.HOME)
        column = QVBoxLayout(self)
        column.setContentsMargins(34, 14, 34, 14)
        column.setSpacing(6)
        column.addStretch(1)
        self.title = text_label(APP_NAME, "hero", wrap=False)
        self.subtitle = text_label(tr("Addons du Workshop, personnages, musiques, voix et interface de Shinri Trial."))
        self.subtitle.setMaximumWidth(640)
        self.credit = text_label(tr("Fait par {0}", AUTHOR), "credit", wrap=False)
        for label in (self.title, self.subtitle, self.credit):
            column.addWidget(label)

    def set_picture(self, picture: QPixmap, view: View = View()) -> None:
        self._framed.set(picture, view)
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        width, height = self.width(), self.height()
        painter.fillRect(self.rect(), QColor(COLORS["side"]))
        painter.setPen(Qt.PenStyle.NoPen)
        if not self._framed.picture.isNull():
            painter.drawPixmap(0, 0, self._framed.at(self.size(), self.devicePixelRatioF()))
        else:
            for place, share in ((0.62, 0.22), (0.76, 0.43), (0.90, 0.63)):
                left = width * place
                painter.setBrush(QColor(mix(COLORS["side"], COLORS["accent"], share)))
                painter.drawPolygon(QPolygonF([
                    QPointF(left + 90, 0), QPointF(left + 200, 0), QPointF(left + 110, height), QPointF(left, height),
                ]))
        shade = QLinearGradient(0, 0, width, 0)
        dark = QColor(COLORS["side"])
        for at, alpha in ((0.0, 255), (0.30, 246), (0.62, 90), (1.0, 40)):
            dark.setAlpha(alpha)
            shade.setColorAt(at, dark)
        painter.fillRect(self.rect(), shade)
        fade = QLinearGradient(0, height - 70, 0, height)
        night = QColor(COLORS["ink"])
        night.setAlpha(0)
        fade.setColorAt(0, night)
        night.setAlpha(255)
        fade.setColorAt(1, night)
        painter.fillRect(QRectF(0, height - 70, width, 70), fade)


class ActionCard(QAbstractButton):
    """Grande carte aux côtés en biais. ``first`` et ``last`` : bord droit de ce côté."""

    def __init__(self, title: str, text: str, icon: str, *, strong: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setText(title)
        self._note, self._icon, self._strong = text, icon, strong
        self.first = self.last = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(title)
        self.setAccessibleDescription(text)

    def set_note(self, text: str) -> None:
        self._note = text
        self.setAccessibleDescription(text)
        self.update()

    def outline(self, inset: float = 0.0) -> QPolygonF:
        width, height = self.width(), self.height()
        left, right = 0 if self.first else _LEAN, 0 if self.last else _LEAN
        return QPolygonF([
            QPointF(left + inset, inset), QPointF(width - inset, inset), QPointF(width - right - inset, height - inset),
            QPointF(inset, height - inset),
        ])

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.setMask(QRegion(self.outline().toPolygon()))

    def event(self, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.Enter, QEvent.Type.Leave):
            self.update()
        return super().event(event)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        hovered = self.underMouse() or self.hasFocus()
        painter.setPen(Qt.PenStyle.NoPen)
        base = QColor(COLORS["accent_hover" if hovered else "accent"] if self._strong else COLORS["raised" if hovered else "panel"])
        painter.setBrush(base)
        shape = self.outline(1.5)
        painter.drawPolygon(shape)
        if not self._strong:  # liseré cramoisi sur le bord en biais
            top, bottom, thick = shape[0], shape[3], 7 if hovered else 4
            painter.setBrush(QColor(COLORS["accent"]))
            painter.drawPolygon(QPolygonF([top, top + QPointF(thick, 0), bottom + QPointF(thick, 0), bottom]))
        ink = COLORS["on_accent"] if self._strong else COLORS["text"]
        left = 22 + (0 if self.first else _LEAN - 4)
        painter.drawPixmap(QPointF(left, 17), picture_icon(self._icon, ink if self._strong else COLORS["accent_text"], 26))
        room = self.width() - left - 38 - (12 if self.last else 16)
        size = 17
        font = title_font(size)
        while size > 11 and QFontMetrics(font).horizontalAdvance(self.text()) > room:
            size -= 1
            font = title_font(size)
        painter.setFont(font)
        painter.setPen(QColor(ink))
        painter.drawText(QRectF(left + 38, 16, room, 28), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text())
        note = QFont(self.font())
        note.setPixelSize(12)
        painter.setFont(note)
        painter.setPen(QColor(COLORS["on_accent_soft" if self._strong else "dim"]))
        wide = self.width() - left - 18 - (0 if self.last else _LEAN)
        painter.drawText(QRectF(left, 51, wide, _TALL - 55), Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignTop, self._note)


class ActionStrip(QWidget):
    """Les cartes côte à côte, séparées par un trait en biais."""

    def __init__(self, cards: list[ActionCard], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.cards = cards
        cards[0].first = cards[-1].last = True
        for card in cards:
            card.setParent(self)
        self.setFixedHeight(_TALL)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(780, _TALL)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        count = len(self.cards)
        share = (self.width() + (count - 1) * (_LEAN - _GAP)) / count
        for number, card in enumerate(self.cards):
            card.setGeometry(round(number * (share - _LEAN + _GAP)), 0, round(share), self.height())


class FairPlay(QFrame):
    """Rappel bien visible : ce logiciel n'est pas fait pour tricher."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "banner")
        self.setProperty("tone", "warn")
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 9, 14, 10)
        row.setSpacing(14)
        row.addWidget(text_label("⚠", "caution", wrap=False), 0, Qt.AlignmentFlag.AlignVCenter)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.title = text_label(tr("N'utilisez pas ce logiciel pour tricher."), "caution")
        self.text = text_label(tr(
            "Modifier le jeu pour prendre l'avantage sur les autres joueurs, par exemple avec un son amplifié, peut vous valoir une "
            "sanction dans Shinri Trial."
        ))
        texts.addWidget(self.title)
        texts.addWidget(self.text)
        row.addLayout(texts, 1)


class HomeTab(QWidget):
    opened = Signal(str)  # « installer », « ressources », « communaute », « personnages », « modifications »…

    def __init__(self, ctx: AppContext, scenery: Scenery, sources: SourceWatcher, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx, self._scenery, self._sources = ctx, scenery, sources
        sources.changed.connect(self.refresh)
        whole = QVBoxLayout(self)
        whole.setContentsMargins(0, 0, 0, 0)
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.hero = Hero()
        scenery.changed.connect(self._show_banner)
        self._show_banner()
        root.addWidget(self.hero, 1)
        body = QVBoxLayout()
        body.setContentsMargins(34, 4, 34, 18)
        body.setSpacing(10)
        self.fair_play = FairPlay()
        body.addWidget(self.fair_play)
        body.addWidget(text_label(tr("Que voulez-vous faire ?"), "title"))
        self.characters = ActionCard(
            tr("Changer un personnage"), tr("Son modèle 3D, ses expressions de procès, son image d'interruption."), "personnages", strong=True,
        )
        self.resource = ActionCard(
            tr("Changer un son, une image"), tr("Musiques, voix, bruitages, textures, interface, objets 3D."), "ressources",
        )
        self.install = ActionCard(
            tr("Installer un addon"), tr("Collez un lien du Workshop : un addon, ou une collection entière."), "installer",
        )
        self.changes = ActionCard("", "", "modifications")
        self.sharing = ActionCard(
            tr("Envoyer et recevoir"), tr("Partagez vos modifications avec un ami, ou appliquez les siennes."), "partager",
        )
        self.community = ActionCard(
            tr("Workshop communautaire"), tr("Les packs des autres joueurs, à installer en quelques clics."), "communaute",
        )
        body.addWidget(ActionStrip([self.characters, self.resource, self.install]))
        body.addWidget(ActionStrip([self.changes, self.sharing, self.community]))
        self.pending, self.older, self.newer = (make_button("", "small") for _ in range(3))
        self.enter_code = make_button(tr("J'ai un code"), "small")
        self.open_pack = make_button(tr("Ouvrir un pack reçu"), "small")
        self.personalize = make_button(tr("Personnaliser le logiciel"), "small")
        more = FlowLayout(spacing=10, level=True)  # quand il y a quelque chose à signaler, la place peut manquer
        self.state = make_button(tr("Configuration incomplète : ouvrir les paramètres"), "small")
        for button in (self.state, self.pending, self.older, self.newer):
            button.setProperty("highlight", "yes")
            button.hide()
            more.addWidget(button)
        for button, icon in ((self.enter_code, "code"), (self.open_pack, "dossier"), (self.personalize, "personnaliser")):
            set_icon(button, icon, size=16)
            more.addWidget(button)
        self.about = make_button(tr("À propos"), "flat")
        foot = QHBoxLayout()
        foot.addLayout(more, 1)
        foot.addWidget(self.about, 0, Qt.AlignmentFlag.AlignTop)
        body.addLayout(foot)
        root.addLayout(body)
        self.area = scroll_area(page)  # petite fenêtre, et un bandeau au-dessus : on fait défiler, rien ne se chevauche
        whole.addWidget(self.area)
        for button, goal, tip in (
            (self.characters, "personnages", tr("Choisir un personnage, puis lui donner un autre modèle 3D ou d'autres sprites")),
            (self.resource, "ressources", tr("Remplacer une musique, une voix, un son ou une image du jeu par les vôtres")),
            (self.install, "installer", tr("Installer dans Shinri Trial des addons de Garry's Mod auxquels vous êtes abonné sur Steam")),
            (self.changes, "modifications", tr("Voir tout ce que vous avez changé, l'activer, le désactiver ou retrouver l'original")),
            (self.sharing, "partager", tr("Partager par un fichier, un code ou le Workshop communautaire, et ouvrir ce que vous avez reçu")),
            (self.community, "communaute", tr("Parcourir et installer ce que les autres joueurs ont publié, ou publier vos packs")),
            (self.pending, "attente", tr("Ces changements sont prêts mais ne sont pas encore dans le jeu : ouvrir la page pour les appliquer")),
            (self.older, "modifications", tr("Ouvrir « Mes modifications », où un bouton le fait pour vous")),
            (self.newer, "modifications", tr("L'auteur d'un addon que vous utilisez l'a amélioré : ouvrir « Mes modifications » pour en profiter")),
            (self.open_pack, "pack", tr("Un fichier .shinripack envoyé par un ami")),
            (self.enter_code, "code", tr("Coller le code qu'un ami vous a envoyé")),
            (self.personalize, "personnaliser", tr("Changer l'image de fond, les couleurs et la musique du logiciel")),
            (self.state, "parametres", tr("Vérifier les dossiers de Steam et du jeu, dans les paramètres")),
            (self.about, "apropos", tr("Auteur, licence, code source et bibliothèques utilisées")),
        ):
            set_tip(button, tip)
            button.clicked.connect(lambda _checked=False, goal=goal: self.opened.emit(goal))
        ctx.replacementsChanged.connect(self.refresh)
        ctx.settingsChanged.connect(self.refresh)
        self.refresh()

    def _show_banner(self) -> None:
        self.hero.set_picture(self._scenery.picture, self._scenery.view(Place.HOME))

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh()

    def refresh(self) -> None:
        addons = normalize_addons_dir(self.ctx.settings.shinri_addons_dir)
        active = active_replacements(addons)
        characters = {r.character_id for r in active}
        old = sum(len(r.old_framings) for r in active)
        stuck = sum(stuck_accessories(addons, r) for r in active)
        deaf = len({(r.character_id, r.model) for r in active if deaf_to_emotes(addons, r)})
        self.older.setVisible(bool(old or stuck or deaf))
        self.older.setText(
            tr("{0} sprite{1} d'une ancienne version : corriger la taille et la place", old, 's' if old > 1 else '') if old
            else tr("{0} modèle{1} 3D d'une ancienne version : corriger les accessoires", stuck, 's' if stuck > 1 else '') if stuck
            else counted(deaf, "1 modèle 3D peut maintenant suivre les emotes du jeu", "{0} modèles 3D peuvent maintenant suivre les emotes du jeu")
        )
        newer = self._sources.count()
        self.newer.setVisible(bool(newer))
        self.newer.setText(counted(newer, "1 modification a une nouvelle version", "{0} modifications ont une nouvelle version"))
        resources = len(together(resource_changes(addons).values()))
        parts = []
        if characters:
            parts.append(tr("{0} personnage{1}", len(characters), 's' if len(characters) > 1 else ''))
        if resources:
            parts.append(tr("{0} ressource{1}", resources, 's' if resources > 1 else ''))
        count = len(characters) + resources
        self.changes.setText(tr("Mes modifications ({0})", count) if count else tr("Mes modifications"))
        self.changes.set_note(
            tr("En place : {0}. À activer, désactiver ou retirer ici.", listed(parts)) if parts
            else tr("Rien n'est changé pour l'instant. Vous pourrez tout activer ou retirer ici.")
        )
        self.state.setVisible(not check_environment(self.ctx.settings).ready)

    def set_pending(self, count: int) -> None:
        self.pending.setVisible(bool(count))
        many = count > 1
        self.pending.setText(tr("{0} modification{1} en attente : voir et appliquer", count, 's' if many else ''))


__all__ = ["ActionCard", "ActionStrip", "FairPlay", "Hero", "HomeTab"]
