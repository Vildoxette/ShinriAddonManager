"""Interrupteur : allumé, la modification est dans le jeu ; éteint, elle est gardée de côté. Et de quoi se raviser."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Collection

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QVBoxLayout, QWidget

from ..core.priority import join_names
from ..core.reserve import Reserve, Saved, Target
from ..i18n import tr
from .context import AppContext
from .replace_jobs import Restored, Switched, Workshop, disable_job, enable_job, take_out_job, throw_away_job, undo_restore_job
from .replace_widgets import JobBar
from .theme import COLORS, set_property
from .widgets import FlowLayout, clear_layout, format_date, hint_label, make_button, set_tip, text_label
from .workers import Job

WIDTH, HEIGHT = 40, 22
MAX_OFF = 3  # versions désactivées montrées sur la page d'un élément ; « Mes modifications » les montre toutes
BACK = tr("Revenir en arrière")


class Switch(QAbstractButton):
    """Se commande à la souris, ou au clavier avec Espace et Entrée. ``name`` : ce qu'il commande, pour les lecteurs d'écran."""

    def __init__(self, on: bool, name: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(on)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(WIDTH, HEIGHT)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._name = name
        self._describe(on)
        self.toggled.connect(self._describe)

    def _describe(self, on: bool) -> None:
        state = tr("Activé : cliquez pour le retirer du jeu. Il restera enregistré.") if on else tr("Désactivé : cliquez pour le remettre en jeu.")
        set_tip(self, state)
        self.setAccessibleName(self._name)
        self.setAccessibleDescription(state)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(WIDTH, HEIGHT)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        on, usable = self.isChecked(), self.isEnabled()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(1, 1, WIDTH - 2, HEIGHT - 2)
        fill = QColor(COLORS["ok_soft"] if on else COLORS["raised"])
        edge = QColor(COLORS["ok"] if on else COLORS["dim_off"])
        knob = QColor(COLORS["ok"] if on else COLORS["dim"])
        if self.underMouse() and usable:
            fill = fill.lighter(125)
        if not usable:
            for colour in (fill, edge, knob):
                colour.setAlphaF(0.45)
        if self.hasFocus():
            edge = QColor(COLORS["text"])
        painter.setPen(QPen(edge, 1.4))
        painter.setBrush(fill)
        painter.drawRoundedRect(track, track.height() / 2, track.height() / 2)
        size = HEIGHT - 9
        left = WIDTH - size - 4.5 if on else 4.5
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(knob)
        painter.drawEllipse(QRectF(left, 4.5, size, size))
        if on:  # la couleur n'est jamais le seul indicateur : une coche dans la partie libre
            painter.setPen(QPen(knob, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.drawPolyline([QPointF(9, 11.5), QPointF(12, 14.5), QPointF(17, 8.5)])


@dataclass(frozen=True)
class RowButton:
    """Bouton en plus au bout d'une ligne. ``urgent`` : quelque chose est à corriger."""

    text: str
    tip: str
    name: str
    action: Callable[[], None]
    urgent: bool = False


@dataclass
class Row:
    """Une ligne de la carte : ce qui est en place (``key`` : Target), ou désactivé (``key`` : son numéro)."""

    title: str
    details: list[str]
    key: Target | str
    date: str = ""
    buttons: list["RowButton"] = field(default_factory=list)

    @property
    def on(self) -> bool:
        return isinstance(self.key, Target)


class SwitchCard(QFrame):
    """Les versions du joueur pour un même élément du jeu : une seule allumée, on passe de l'une à l'autre."""

    def __init__(self, switches: "SwitchActions", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "card")
        self._switches = switches
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(14, 10, 14, 10)
        self._layout.setSpacing(9)
        self.rows: list[Row] = []
        self.hide()

    def show_rows(self, rows: list[Row]) -> None:
        self.rows = rows
        clear_layout(self._layout)
        self.setVisible(bool(rows))
        set_property(self, "tone", "on" if any(row.on for row in rows) else "")
        off = [row for row in rows if not row.on]
        for row in [row for row in rows if row.on] + off[:MAX_OFF]:
            self._layout.addLayout(self._line(row))
        if len(off) > MAX_OFF:
            self._layout.addWidget(hint_label(tr("et {0} autre{0||s} dans « Mes modifications ».", len(off) - MAX_OFF)))

    def _line(self, row: Row) -> QHBoxLayout:
        line, texts = QHBoxLayout(), QVBoxLayout()
        line.setSpacing(12)
        texts.setSpacing(1)
        switch = Switch(row.on, row.title)
        switch.setObjectName("off" if row.on else "on")
        switch.clicked.connect(lambda _on=False: self._switches.off([row.key]) if row.on else self._switches.on([row.key]))
        line.addWidget(switch, 0, Qt.AlignmentFlag.AlignVCenter)
        texts.addWidget(text_label(row.title, "headline" if row.on else "off"))
        date = tr("depuis le {0}", format_date(row.date)) if row.on else tr("désactivé le {0}", format_date(row.date))
        texts.addWidget(hint_label(" · ".join([*(d for d in row.details if d), date])))
        line.addLayout(texts, 1)
        below = FlowLayout(spacing=8, level=True)  # sous le texte : il garde toute la largeur
        for one in row.buttons:
            button = make_button(one.text, "small", tooltip=one.tip)
            button.setObjectName(one.name)
            if one.urgent:
                button.setProperty("highlight", "yes")
            button.clicked.connect(lambda _on=False, action=one.action: action())
            below.addWidget(button)
        if row.buttons:
            texts.addSpacing(4)
            texts.addLayout(below)
        return line


class SwitchActions(QObject):
    """Désactiver, réactiver, restaurer ou supprimer une modification, depuis n'importe quelle page."""

    said = Signal(str, str, str, object)  # ton, message, bouton à proposer (« » : aucun) et ce qu'il fait
    switched = Signal(object)  # Switched, une fois les pages à jour et le message affiché

    def __init__(self, ctx: AppContext, host: QWidget, bar: JobBar) -> None:
        super().__init__(host)
        self._ctx, self._host, self._bar = ctx, host, bar

    @property
    def saved(self) -> list[Saved]:
        """Modifications désactivées, de la plus récente à la plus ancienne."""
        return Reserve(self._ctx.data_dir).all()

    def off(self, targets: list[Target] | None = None) -> None:
        """None : tout ce qui est en place."""
        self._run(disable_job(Workshop.of(self._ctx), targets))

    def on(self, ids: list[str] | None = None) -> None:
        """None : tout ce qui peut revenir sans rien remplacer."""
        self._run(enable_job(Workshop.of(self._ctx), ids))

    def _run(self, job) -> None:  # noqa: ANN001
        if self._ctx.busy:
            self._ctx.replacementsChanged.emit()  # l'interrupteur a déjà bougé : il reprend sa place
        else:
            self._bar.run(job, self._on_done, self._on_failed)

    def _on_done(self, done: Switched) -> None:
        self._ctx.replacementsChanged.emit()
        names = lambda found: join_names([saved.name for saved in found], limit=3)  # noqa: E731
        if not done.on:
            text = tr("Désactivé : {0}. Le jeu reprend l'original. Tout reste enregistré ici, prêt à revenir.", names(done.off))
        elif done.off:
            text = tr("Réactivé : {0}. Désactivé pour lui laisser la place : {1}.", names(done.on), names(done.off))
        else:
            text = tr("Réactivé : {0}.", names(done.on))
        self.said.emit("ok", text + tr(" Si le jeu est ouvert, relancez-le."), "", None)
        self.switched.emit(done)

    def _on_failed(self, message: str, cancelled: bool) -> None:
        self._ctx.replacementsChanged.emit()
        self.said.emit("info" if cancelled else "err", message, "", None)

    # ------------------------------------------------------------------ retrouver l'original, et se raviser

    def restore(self, job: Job) -> None:
        """``job`` : un retour à l'original. Le bandeau propose ensuite de revenir en arrière."""

        def finish(done: Restored) -> None:
            self._ctx.replacementsChanged.emit()
            button, action = (BACK, lambda: self.undo(done.ids)) if done.ids else ("", None)
            self.said.emit("ok", tr("{0} Si le jeu est ouvert, relancez-le.", done.message), button, action)

        if not self._ctx.busy:
            self._bar.run(job, finish, lambda message, cancelled: self._on_failed(tr("{0}\nRien n'a été changé.", message), cancelled))

    def undo(self, ids: Collection[str]) -> None:
        """Remet en jeu ce qui vient d'être restauré."""
        self._run(undo_restore_job(Workshop.of(self._ctx), ids))

    # ------------------------------------------------------------------ supprimer

    def forget(self, found: list[Saved]) -> None:
        """Met ces modifications désactivées à la corbeille."""
        ids = [saved.id for saved in found]
        done = (
            tr("« {0} » est dans la corbeille.", found[0].name) if len(found) == 1
            else tr("{0} modifications désactivées sont dans la corbeille.", len(found))
        )

        def put_back() -> None:
            self._bar.run(take_out_job(Workshop.of(self._ctx), ids), lambda _moved: self._ctx.replacementsChanged.emit(), self._on_failed)

        def finish(_moved: list[str]) -> None:
            self._ctx.replacementsChanged.emit()
            self.said.emit("ok", done, BACK, put_back)

        if ids and not self._ctx.busy:
            self._bar.run(throw_away_job(Workshop.of(self._ctx), ids), finish, self._on_failed)
