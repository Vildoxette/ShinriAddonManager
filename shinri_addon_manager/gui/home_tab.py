"""Accueil : par où commencer, et ce qui est en place."""

from __future__ import annotations

import logging

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPaintEvent, QPixmap, QPolygonF, QRegion, QResizeEvent, QShowEvent,
)
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QVBoxLayout, QWidget

from ..constants import APP_NAME, APP_VERSION, AUTHOR
from ..core.environment import check_environment, normalize_addons_dir
from ..core.overrides import resource_changes
from ..core.replacements import active_replacements, stuck_accessories
from ..core.reporter import CancelToken, Reporter
from ..i18n import listed, tr
from .context import AppContext
from .theme import COLORS, dot_icon, picture_icon, title_font
from .widgets import hint_label, make_button, text_label
from .workers import Job, LatestTask

log = logging.getLogger("sam.gui")

# Illustration du menu de Shinri Trial, lue dans le jeu installé sur ce PC. Elle n'est pas copiée dans le logiciel.
_PICTURES = ("materials/st/menu/background.png", "materials/st/menu/background_blur.png")
_LEAN = 34  # biais des cartes
_GAP = 10


def picture_job(garrysmod) -> Job:  # noqa: ANN001
    def job(_reporter: Reporter, _cancel: CancelToken) -> QImage | None:
        for name in _PICTURES:
            path = garrysmod.joinpath(*name.split("/"))
            if path.is_file():
                image = QImage(str(path))
                if not image.isNull() and image.width() >= 600:
                    return image.scaledToWidth(min(1920, image.width()), Qt.TransformationMode.SmoothTransformation)
        return None

    return job


class Hero(QWidget):
    """Bandeau : illustration du jeu, assombrie du côté du texte."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(230)
        self._picture = QPixmap()
        column = QVBoxLayout(self)
        column.setContentsMargins(34, 30, 34, 26)
        column.setSpacing(8)
        column.addStretch(1)
        self.title = text_label(APP_NAME, "hero", wrap=False)
        self.subtitle = text_label(tr("Addons du Workshop, personnages, musiques, voix et interface de Shinri Trial."))
        self.subtitle.setMaximumWidth(430)
        self.credit = text_label(tr("Fait par {0}", AUTHOR), "headline", wrap=False)
        self.credit.setStyleSheet(f"color: {COLORS['link']};")
        for label in (self.title, self.subtitle, self.credit):
            column.addWidget(label)

    def set_picture(self, image: QImage | None) -> None:
        self._picture = QPixmap.fromImage(image) if image is not None else QPixmap()
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        width, height = self.width(), self.height()
        painter.fillRect(self.rect(), QColor(COLORS["side"]))
        painter.setPen(Qt.PenStyle.NoPen)
        if not self._picture.isNull():
            across = max(width * 0.82, height * self._picture.width() / self._picture.height())
            down = across * self._picture.height() / self._picture.width()
            painter.drawPixmap(QRectF(width - across, -(down - height) * 0.25, across, down), self._picture, QRectF(self._picture.rect()))
        else:
            for place, color in ((0.62, "#3a0d16"), (0.76, "#64111f"), (0.90, "#8d1428")):
                left = width * place
                painter.setBrush(QColor(color))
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
        left = 26 + (0 if self.first else _LEAN - 6)
        painter.drawPixmap(QPointF(left, 22), picture_icon(self._icon, ink if self._strong else COLORS["accent_text"], 30))
        room = self.width() - left - 18 - (0 if self.last else _LEAN)
        size = 19
        font = title_font(size)
        while size > 13 and QFontMetrics(font).horizontalAdvance(self.text()) > room:
            size -= 1
            font = title_font(size)
        painter.setFont(font)
        painter.setPen(QColor(ink))
        painter.drawText(QRectF(left, 62, room, 28), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text())
        note = QFont(self.font())
        note.setPixelSize(12)
        painter.setFont(note)
        painter.setPen(QColor("#ffdfe3" if self._strong else COLORS["dim"]))
        painter.drawText(QRectF(left - 4, 94, room, 50), Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignTop, self._note)


class ActionStrip(QWidget):
    """Les cartes côte à côte, séparées par un trait en biais."""

    def __init__(self, cards: list[ActionCard], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.cards = cards
        cards[0].first = cards[-1].last = True
        for card in cards:
            card.setParent(self)
        self.setFixedHeight(156)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(780, 156)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        count = len(self.cards)
        share = (self.width() + (count - 1) * (_LEAN - _GAP)) / count
        for number, card in enumerate(self.cards):
            card.setGeometry(round(number * (share - _LEAN + _GAP)), 0, round(share), self.height())


class HomeTab(QWidget):
    opened = Signal(str)  # « installer », « ressources », « communaute », « personnages », « modifications »…

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._seen: object = None
        self._painter = LatestTask(ctx, self)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.hero = Hero()
        self._painter.done.connect(self.hero.set_picture)
        root.addWidget(self.hero, 1)
        body = QVBoxLayout()
        body.setContentsMargins(34, 6, 34, 20)
        body.setSpacing(18)
        self.install = ActionCard(
            tr("Installer un addon"), tr("Collez un lien du Workshop : un addon, ou une collection entière."), "installer", strong=True,
        )
        self.resource = ActionCard(
            tr("Remplacer une ressource"), tr("Musiques, voix de Monokuma, sons, textures et éléments du HUD."), "ressources",
        )
        self.community = ActionCard(
            tr("Workshop communautaire"), tr("Les packs des autres joueurs, à installer en quelques clics."), "communaute",
        )
        body.addWidget(ActionStrip([self.install, self.resource, self.community]))
        more = QHBoxLayout()
        more.setSpacing(10)
        self.characters = make_button(tr("  Remplacer un personnage"))
        self.changes = make_button("")
        self.open_pack = make_button(tr("  Ouvrir un pack reçu"))
        self.enter_code = make_button(tr("  J'ai un code"))
        for button, icon in (
            (self.characters, "personnages"), (self.changes, "modifications"), (self.open_pack, "partager"), (self.enter_code, "partager"),
        ):
            button.setIcon(picture_icon(icon, COLORS["accent_text"], 18))
            more.addWidget(button)
        more.addStretch(1)
        body.addLayout(more)
        self.pending, self.older = make_button("", "small"), make_button("", "small")
        news = QHBoxLayout()
        news.setSpacing(10)
        for button in (self.pending, self.older):
            button.setProperty("highlight", "yes")
            button.hide()
            news.addWidget(button)
        news.addStretch(1)
        body.addLayout(news)
        body.addSpacing(4)
        foot = QHBoxLayout()
        self.state = make_button("", "pill")
        foot.addWidget(self.state)
        foot.addStretch(1)
        foot.addWidget(hint_label(tr("Version {0}", APP_VERSION), wrap=False))
        self.about = make_button(tr("À propos"), "flat")
        foot.addWidget(self.about)
        body.addLayout(foot)
        root.addLayout(body)
        for button, goal in (
            (self.install, "installer"), (self.resource, "ressources"), (self.community, "communaute"),
            (self.characters, "personnages"), (self.changes, "modifications"), (self.pending, "attente"), (self.older, "modifications"),
            (self.open_pack, "pack"), (self.enter_code, "code"), (self.state, "parametres"), (self.about, "apropos"),
        ):
            button.clicked.connect(lambda _checked=False, goal=goal: self.opened.emit(goal))
        ctx.replacementsChanged.connect(self.refresh)
        ctx.settingsChanged.connect(self.refresh)
        self.refresh()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh()

    def refresh(self) -> None:
        addons = normalize_addons_dir(self.ctx.settings.shinri_addons_dir)
        active = active_replacements(addons)
        characters = {r.character_id for r in active}
        old = sum(len(r.old_framings) for r in active)
        stuck = sum(stuck_accessories(addons, r) for r in active)
        self.older.setVisible(bool(old or stuck))
        self.older.setText(
            tr("{0} sprite{1} d'une ancienne version : corriger la taille et la place", old, 's' if old > 1 else '') if old
            else tr("{0} modèle{1} 3D d'une ancienne version : corriger les accessoires", stuck, 's' if stuck > 1 else '')
        )
        resources = len(resource_changes(addons))
        parts = []
        if characters:
            parts.append(tr("{0} personnage{1}", len(characters), 's' if len(characters) > 1 else ''))
        if resources:
            parts.append(tr("{0} ressource{1}", resources, 's' if resources > 1 else ''))
        count = len(characters) + resources
        self.changes.setText(tr("  Mes modifications ({0})", count) if count else tr("  Mes modifications"))
        self.changes.setToolTip(listed(parts))
        status = check_environment(self.ctx.settings)
        self.state.setIcon(dot_icon(COLORS["ok"] if status.ready else COLORS["err"]))
        self.state.setText(tr("Shinri Trial et Steam sont détectés") if status.ready else tr("Configuration incomplète : ouvrir les paramètres"))
        if addons is not None and self._seen != addons.parent:
            self._seen = addons.parent
            self._painter.request(picture_job(addons.parent))

    def set_pending(self, count: int) -> None:
        self.pending.setVisible(bool(count))
        many = count > 1
        self.pending.setText(tr("{0} modification{1} en attente : voir et appliquer", count, 's' if many else ''))


__all__ = ["ActionCard", "ActionStrip", "Hero", "HomeTab"]
