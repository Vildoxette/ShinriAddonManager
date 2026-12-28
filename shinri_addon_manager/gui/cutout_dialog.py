"""« Supprimer le fond » : avant et après, en grand, avec un pinceau pour effacer ou restaurer une zone."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import (
    QColor, QImage, QKeySequence, QMouseEvent, QPainter, QPaintEvent, QPen, QShortcut,
)
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QSlider, QVBoxLayout, QWidget

from ..core.images import has_transparency, read_image, to_png
from ..core.reporter import CancelToken, Reporter
from ..core.retouch import Stroke, draw, ready, retouched
from ..i18n import counted, tr
from .context import AppContext
from .photos import LEAST_VISIBLE, Photo
from .pictures import DARK, LIGHT, NEUTRAL, Shown, SyncView, shown
from .widgets import Segments, hint_label, make_button, section_label, set_tip, text_label
from .workers import LatestTask

if TYPE_CHECKING:
    from ..core.cutout import Cutter

CLICK, ERASE, RESTORE = range(3)
_HINTS = {
    CLICK: tr("Un bout de fond est resté, ou une partie du personnage a disparu ? Cliquez dessus dans l'image de droite, ou prenez le pinceau."),
    ERASE: tr("Peignez dans l'image de droite ce qu'il faut effacer."),
    RESTORE: tr("Peignez dans l'image de droite ce qu'il faut faire revenir : l'image de départ réapparaît sous le pinceau."),
}


@dataclass
class _Step:
    """Détourage automatique, avant les retouches au pinceau."""

    cutter: "Cutter | None"
    image: QImage
    empty: bool
    doubtful: int
    text: str


class RetouchView(SyncView):
    """Avant et après côte à côte ; on peint directement dans l'image de droite."""

    painted = Signal(object)  # Stroke

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.tool, self.brush = CLICK, 24  # taille du pinceau, en points de l'écran
        self._canvas: QImage | None = None  # résultat en cours, retouches comprises
        self._original: QImage | None = None
        self._points: list[tuple[float, float]] = []
        self._mouse: QPointF | None = None
        self._pan: QPointF | None = None

    def set_images(self, left: Shown, canvas: QImage | None, original: QImage, frame: Shown | None, empty: str = "") -> None:
        """``frame`` : cadrage de l'image de droite, d'après sa partie visible."""
        self._canvas, self._original = canvas, original
        self.set_pair(left, frame, ("", empty))

    def set_tool(self, tool: int) -> None:
        self.tool, self.pickable = tool, tool == CLICK
        self.setCursor(Qt.CursorShape.OpenHandCursor if tool == CLICK else Qt.CursorShape.CrossCursor)
        self.update()

    @property
    def _painting(self) -> bool:
        return self.tool != CLICK and self._canvas is not None

    def _spot(self, position: QPointF) -> tuple[float, float] | None:
        found = self.image_point(position)
        if found is None or found[0] != 1 or self._canvas is None:
            return None
        return found[1].x(), found[1].y()

    def _radius(self) -> float:
        """Rayon du pinceau en points de l'image : en agrandissant l'aperçu, on travaille plus finement."""
        assert self._canvas is not None
        return max(0.6, self.brush / 2 / (self._scale / self._canvas.height()))

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        if self._mouse is None or not self._painting or not self.panes()[1].contains(self._mouse):
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for colour, width in (("#101318", 3), ("#ffffff", 1.4)):
            painter.setPen(QPen(QColor(colour), width))
            painter.drawEllipse(self._mouse, self.brush / 2, self.brush / 2)

    def _draw_pane(self, painter: QPainter, index: int, area: QRectF) -> bool:
        """Dessine l'image de droite telle qu'elle est en ce moment, coups de pinceau compris."""
        if index != 1 or self._canvas is None or self._pictures[1] is None:
            return False
        height = self._canvas.height()
        zoom = self._scale / height
        corner = area.center() + (QPointF(-self._canvas.width() / 2 / height, 0) - self._centres[1]) * self._scale
        target = QRectF(corner.x(), corner.y(), self._canvas.width() * zoom, self._scale)
        seen = target.intersected(area)
        if not seen.isEmpty():
            part = QRectF((seen.x() - target.x()) / zoom, (seen.y() - target.y()) / zoom, seen.width() / zoom, seen.height() / zoom)
            painter.drawImage(seen, self._canvas, part)
        return True

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() is not Qt.MouseButton.LeftButton:
            self._pan = event.position()
            return
        if not self._painting:
            super().mousePressEvent(event)
            return
        spot = self._spot(event.position())
        if spot is not None:
            self._points = [spot]
            self._paint_last()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._mouse = event.position()
        if self._pan is not None:
            delta = event.position() - self._pan
            self._pan, self._mode = event.position(), "free"
            self._centres = [centre - delta / self._scale for centre in self._centres]
        elif self._points:
            spot = self._spot(event.position())
            if spot is not None and spot != self._points[-1]:
                self._points.append(spot)
                self._paint_last()
        elif not self._painting:
            super().mouseMoveEvent(event)
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() is not Qt.MouseButton.LeftButton:
            self._pan = None
        elif self._points:
            points, self._points = tuple(self._points), []
            self.painted.emit(Stroke(self.tool == ERASE, self._radius(), points))
        elif not self._painting:
            super().mouseReleaseEvent(event)

    def leaveEvent(self, _event) -> None:  # noqa: N802, ANN001
        self._mouse = None
        self.update()

    def _paint_last(self) -> None:
        """Le trait apparaît au fur et à mesure."""
        assert self._canvas is not None and self._original is not None
        draw(self._canvas, self._original, Stroke(self.tool == ERASE, self._radius(), tuple(self._points[-2:])))
        self.update()


class CutoutDialog(QDialog):
    """Le joueur accepte le détourage, le retouche, ou garde le décor. Rien ne change dans ``photo`` avant sa validation.
    Lève SamError si l'image est abîmée : il n'y a alors rien à montrer."""

    def __init__(self, ctx: AppContext, photo: Photo, parent: QWidget | None = None) -> None:
        before = read_image(photo.data)
        super().__init__(parent)
        self._ctx, self._photo = ctx, photo
        self._strength, self._flips = photo.strength, list(photo.flips)
        self._strokes = list(photo.strokes)
        self._before = before
        self._left = shown(self._before)
        self._step: _Step | None = None
        self._canvas: QImage | None = None
        self._cutter, photo.cutter = photo.cutter, None  # le calcul qui vient d'être fait sert encore
        self._worker = LatestTask(ctx, self, delay=30)
        self._worker.done.connect(self._on_step)
        self._worker.failed.connect(lambda text: self.state.setText(text))
        self.setWindowTitle(tr("Supprimer le fond"))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        screen = parent.window().size() if parent is not None else None
        self.resize(max(960, round(screen.width() * 0.92)) if screen else 1140, max(640, round(screen.height() * 0.94)) if screen else 800)
        self._build()
        self._set_tool(CLICK)
        self.view.set_images(self._left, None, self._before, None, tr("Suppression du fond…"))
        self._compute()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 16)
        root.setSpacing(9)
        self.title = text_label(self._photo.name, "title")
        self.state = hint_label(tr("Recherche du personnage…"))
        root.addWidget(self.title)
        root.addWidget(self.state)
        self.offer = QWidget()
        offer = QHBoxLayout(self.offer)
        offer.setContentsMargins(0, 0, 0, 0)
        self.offer_text = text_label("", "warning")
        self.offer_button = make_button(tr("Télécharger le détourage précis"), "small", tooltip=tr("Un outil facultatif, qui reconnaît bien mieux les personnages sur un décor"))
        offer.addWidget(self.offer_text, 1)
        offer.addWidget(self.offer_button)
        root.addWidget(self.offer)
        heads = QHBoxLayout()
        heads.addWidget(section_label(tr("Avant")), 1)
        heads.addSpacing(SyncView.GAP)
        heads.addWidget(section_label(tr("Après")), 1)
        root.addLayout(heads)
        self.view = RetouchView()
        root.addWidget(self.view, 1)
        tools = QHBoxLayout()
        tools.setSpacing(10)
        self.tools = Segments([tr("Automatique"), tr("Effacer"), tr("Restaurer")], [tr("Laisser le logiciel trouver le personnage"), tr("Pinceau : effacer ce qui reste du fond"), tr("Pinceau : faire réapparaître une partie du personnage")])
        tools.addWidget(self.tools)
        self.size_label = hint_label(tr("Pinceau"), wrap=False)
        self.brush_size = QSlider(Qt.Orientation.Horizontal)
        set_tip(self.brush_size, tr("Taille du pinceau"))
        self.brush_size.setRange(4, 160)
        self.brush_size.setValue(self.view.brush)
        self.brush_size.setFixedWidth(110)
        self.strength_label = hint_label(tr("Suppression prudente"), wrap=False)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(-3, 3)
        self.slider.setValue(self._strength)
        self.slider.setFixedWidth(120)
        set_tip(self.slider, tr("Vers la gauche si le personnage est entamé, vers la droite s'il reste du fond"))
        self.strong_label = hint_label(tr("énergique"), wrap=False)
        self.back = make_button(tr("Annuler le dernier coup"), "small", tooltip=tr("Ctrl + Z"))
        self.reset = make_button(tr("Tout recommencer"), "link", tooltip=tr("Oublier tous vos coups de pinceau"))
        for widget in (self.size_label, self.brush_size, self.strength_label, self.slider, self.strong_label, self.back, self.reset):
            tools.addWidget(widget)
        tools.addStretch(1)
        tools.addWidget(hint_label(tr("Voir sur"), wrap=False))
        self.backdrops = Segments([tr("Damier"), tr("Clair"), tr("Sombre")], [tr("Les parties transparentes en damier"), tr("Fond clair, pour repérer ce qui dépasse en sombre"), tr("Fond sombre, pour repérer ce qui dépasse en clair")])
        tools.addWidget(self.backdrops)
        root.addLayout(tools)
        self.hint = hint_label("")
        root.addWidget(self.hint)
        buttons = QHBoxLayout()
        cancel = make_button(tr("Annuler"), tooltip=tr("Fermer sans rien changer"))
        self.keep_button = make_button(tr("Garder le décor"), tooltip=tr("Utiliser l'image telle qu'elle est"))
        self.use_button = make_button(tr("Utiliser l'image sans fond"), "primary", tooltip=tr("Garder l'image telle qu'elle est affichée, sans son fond"))
        buttons.addWidget(cancel)
        buttons.addStretch(1)
        buttons.addWidget(self.keep_button)
        buttons.addWidget(self.use_button)
        root.addLayout(buttons)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.tools.changed.connect(self._set_tool)
        self.brush_size.valueChanged.connect(self._on_size)
        self.backdrops.changed.connect(lambda index: self.view.set_backdrop((NEUTRAL, LIGHT, DARK)[index]))
        self.slider.valueChanged.connect(self._on_strength)
        self.view.pointClicked.connect(self._on_point)
        self.view.painted.connect(self._on_painted)
        self.back.clicked.connect(self._undo)
        QShortcut(QKeySequence(QKeySequence.StandardKey.Undo), self, self._undo)
        self.reset.clicked.connect(self._on_reset)
        self.offer_button.clicked.connect(self._get_precise)
        cancel.clicked.connect(self.reject)
        self.keep_button.clicked.connect(lambda: self._finish(True))
        self.use_button.clicked.connect(lambda: self._finish(False))
        self._refresh_offer()

    # ------------------------------------------------------------------ détourage automatique

    def _compute(self) -> None:
        self.use_button.setEnabled(False)
        known, before, strength, flips = self._cutter, self._before, self._strength, tuple(self._flips)
        photo, segmenter = self._photo, self._ctx.segmenter

        def job(_reporter: Reporter, cancel: CancelToken) -> _Step:
            from ..core.cutout import Cutter

            if has_transparency(before):  # déjà détourée : il ne reste que les retouches
                return _Step(None, before, False, 0, tr("Cette image est déjà détourée : vous pouvez encore la retoucher."))
            cutter = known or Cutter(before, next(segmenter.run([(photo.mark, before)], cancel), None))
            label = cutter.backdrop.label
            label = f"{label[:1].upper()}{label[1:]}"
            if not cutter.backdrop.removable:
                return _Step(cutter, before, True, 0, tr("{0} : aucun personnage ne s'en détache. Vous pouvez effacer le fond au pinceau.", label))
            result = cutter.render(strength, flips)
            if result.visible < LEAST_VISIBLE:
                return _Step(cutter, before, True, 0, tr("{0} : aucun personnage ne s'en détache. Vous pouvez effacer le fond au pinceau.", label))
            text = tr("{0} détecté.", label)
            if result.doubtful:
                text += " " + counted(
                    result.doubtful, "1 zone de la même couleur à l'intérieur du personnage : vérifiez-la.",
                    "{0} zones de la même couleur à l'intérieur du personnage : vérifiez-les.",
                )
            return _Step(cutter, result.image, False, result.doubtful, text)

        self._worker.request(job)

    def _on_step(self, step: _Step) -> None:
        self._step, self._cutter = step, step.cutter
        self.state.setText(step.text)
        self._rebuild()

    def _rebuild(self) -> None:
        """Refait l'image de droite : détourage automatique, puis coups de pinceau."""
        if self._step is None:
            return
        self._canvas = ready(retouched(self._step.image, self._before, self._strokes))
        self.view.set_images(self._left, self._canvas, self._same_size(), shown(self._canvas))
        self._refresh_buttons()

    def _same_size(self) -> QImage:
        assert self._canvas is not None
        width, height = self._canvas.width(), self._canvas.height()
        if (self._before.width(), self._before.height()) == (width, height):
            return self._before
        return self._before.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)

    def _refresh_buttons(self) -> None:
        step = self._step
        self.use_button.setEnabled(step is not None and (not step.empty or bool(self._strokes)))
        self.back.setVisible(bool(self._strokes or self._flips))
        self.reset.setVisible(bool(self._strokes or self._flips) or self._strength != 0)
        automatic = self.view.tool == CLICK and (step is None or step.cutter is not None and not step.empty)
        for widget in (self.strength_label, self.slider, self.strong_label):
            widget.setVisible(automatic)
        for widget in (self.size_label, self.brush_size):
            widget.setVisible(self.view.tool != CLICK)

    # ------------------------------------------------------------------ retouches

    def _set_tool(self, tool: int) -> None:
        self.view.set_tool(tool)
        self.hint.setText(tr("{0} Molette : agrandir. Clic droit : se déplacer. Votre image d'origine n'est jamais modifiée.", _HINTS[tool]))
        self._refresh_buttons()

    def _on_size(self, value: int) -> None:
        self.view.brush = value
        self.view.update()

    def _on_painted(self, stroke: Stroke) -> None:
        self._strokes.append(stroke)
        self._refresh_buttons()

    def _undo(self) -> None:
        if self._strokes:
            self._strokes.pop()
            self._rebuild()
        elif self._flips:
            self._flips.pop()
            self._compute()

    def _on_strength(self, value: int) -> None:
        self._strength = value
        self._flips.clear()  # les zones ne sont plus les mêmes
        self._compute()

    def _on_point(self, pane: int, point: QPointF) -> None:
        cutter = self._cutter
        if self._step is None or self._step.empty or cutter is None:
            return
        size = (1.0, 1.0) if pane == 1 else (cutter.width / self._before.width(), cutter.height / self._before.height())
        spot = int(point.x() * size[0]), int(point.y() * size[1])
        if not cutter.touches(*spot, self._strength):
            self.state.setText(tr("Rien à changer d'un clic ici : prenez le pinceau « Effacer » ou « Restaurer »."))
            return
        self._flips.append(spot)
        self._compute()

    def _on_reset(self) -> None:
        self._flips.clear()
        self._strokes.clear()
        self._strength = 0
        with QSignalBlocker(self.slider):
            self.slider.setValue(0)
        self._compute()

    # ------------------------------------------------------------------ détourage précis

    def _refresh_offer(self) -> None:
        from .precise_cutout import offer_text

        text = offer_text(self._ctx)
        self.offer_text.setText(text)
        self.offer.setVisible(bool(text) and not has_transparency(self._before))

    def _get_precise(self) -> None:
        from .precise_cutout import PreciseDialog

        dialog = PreciseDialog(self._ctx, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._cutter = None
            self.state.setText(tr("Nouveau détourage, plus précis…"))
            self._compute()
        dialog.deleteLater()
        self._refresh_offer()

    # ------------------------------------------------------------------ fin

    def _finish(self, keep: bool) -> None:
        photo = self._photo
        if not keep and self._canvas is not None and self._step is not None:
            photo.cut = to_png(self._canvas.convertToFormat(QImage.Format.Format_RGBA8888), quick=True)
            photo.strength, photo.flips, photo.doubtful = self._strength, tuple(self._flips), self._step.doubtful
            photo.strokes = tuple(self._strokes)
        if self._cutter is not None:
            photo.backdrop = self._cutter.backdrop
        photo.keep = keep
        self.accept()
