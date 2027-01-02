"""« Personnaliser » : l'image de fond, les couleurs et la musique du logiciel. Rien ici ne change le jeu."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPaintEvent, QPen, QPixmap, QPolygonF, QShowEvent
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QButtonGroup, QCheckBox, QColorDialog, QFileDialog, QHBoxLayout, QSlider, QStackedWidget, QVBoxLayout, QWidget,
)

from ..core.ambience import NO_BANNER, Banner
from ..i18n import counted, tr
from .banner_dialog import BannerDialog
from .banner_view import Place
from .context import AppContext
from .music import SHUFFLE, MusicBox
from .music_view import MusicButtons, TrackList
from .navigation import Guide, page_header
from .palette import PRESETS, Look, colors_of
from .scenery import STRONGEST, TILE, Scenery, of_the_game, tiles_job
from .theme import COLORS, apply_look, picture_icon, set_icon
from .widgets import FlowLayout, Segments, hint_label, make_button, scroll_area, section_label, set_tip, text_label
from .workers import LatestTask

BANNER, LOOK, MUSIC = 0, 1, 2  # onglets
_LIVE_MS = 40  # les couleurs suivent la souris, sans redessiner à chaque pixel


def look_of(ctx: AppContext) -> Look:
    settings = ctx.settings
    return Look.of(settings.color_accent, settings.color_second, settings.color_ground)


def _checked(owner: QAbstractButton, painter: QPainter, area: QRectF) -> None:
    """Contour d'une vignette : choisie, survolée, ou au repos."""
    key = "accent" if owner.isChecked() else "dim_off" if owner.underMouse() or owner.hasFocus() else "line"
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor(COLORS[key]), 3 if owner.isChecked() else 1.5))
    painter.drawRoundedRect(area, 8, 8)


class _Tile(QAbstractButton):
    def __init__(self, text: str, size: QSize, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setText(text)
        self.setAccessibleName(text)
        self.setCheckable(True)
        self.setFixedSize(size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def enterEvent(self, event) -> None:  # noqa: N802, ANN001
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802, ANN001
        super().leaveEvent(event)
        self.update()

    def _name(self, painter: QPainter, area: QRectF) -> None:
        font = QFont(self.font())
        font.setPixelSize(12)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(COLORS["text" if self.isChecked() else "dim"]))
        text = painter.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, int(area.width()))
        painter.drawText(area, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)


class BannerTile(_Tile):
    """Une image de la galerie."""

    def __init__(self, path: str, title: str, parent: QWidget | None = None) -> None:
        super().__init__(title, QSize(TILE[0] + 4, TILE[1] + 26), parent)
        self.path = path
        self._picture = QPixmap()
        set_tip(self, tr("Ne montrer aucune image de fond") if path == NO_BANNER else tr("Mettre cette image en fond : {0}", title))

    def show_image(self, image: QImage) -> None:
        self._picture = QPixmap.fromImage(image)
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        area = QRectF(2, 2, *TILE)
        shape = QPainterPath()
        shape.addRoundedRect(area, 8, 8)
        painter.fillPath(shape, QColor(COLORS["ink"]))
        if not self._picture.isNull():
            painter.save()
            painter.setClipPath(shape)
            wide, tall = self._picture.width(), self._picture.height()
            share = max(area.width() / wide, area.height() / tall)
            part = QRectF((wide - area.width() / share) / 2, (tall - area.height() / share) / 2, area.width() / share, area.height() / share)
            painter.drawPixmap(area, self._picture, part)
            painter.restore()
        elif self.path == NO_BANNER:
            painter.setPen(QPen(QColor(COLORS["dim_off"]), 2))
            painter.drawLine(area.center() + QPointF(-16, 16), area.center() + QPointF(16, -16))
        _checked(self, painter, area)
        self._name(painter, QRectF(5, TILE[1] + 5, TILE[0] - 4, 20))


class LookTile(_Tile):
    """Un ensemble de couleurs, montré comme une petite fenêtre du logiciel."""

    def __init__(self, name: str, look: Look, parent: QWidget | None = None) -> None:
        super().__init__(tr(name), QSize(152, 104), parent)
        self.look = look
        set_tip(self, tr("Utiliser les couleurs « {0} »", tr(name)))

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors, area = colors_of(self.look), QRectF(2, 2, 148, 74)
        shape = QPainterPath()
        shape.addRoundedRect(area, 8, 8)
        painter.save()
        painter.setClipPath(shape)
        painter.fillRect(area, QColor(colors["ink"]))
        painter.fillRect(QRectF(2, 2, 42, 74), QColor(colors["side"]))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colors["accent"]))
        painter.drawPolygon(QPolygonF([QPointF(2, 14), QPointF(40, 14), QPointF(36, 25), QPointF(2, 25)]))
        painter.drawRoundedRect(QRectF(54, 54, 38, 13), 4, 4)
        painter.setBrush(QColor(colors["panel"]))
        painter.drawRoundedRect(QRectF(54, 12, 88, 34), 4, 4)
        painter.setBrush(QColor(colors["text"]))
        painter.drawRoundedRect(QRectF(60, 19, 48, 4), 2, 2)
        painter.setBrush(QColor(colors["dim"]))
        painter.drawRoundedRect(QRectF(60, 28, 66, 3), 1.5, 1.5)
        painter.drawRoundedRect(QRectF(8, 34, 26, 4), 2, 2)
        painter.drawRoundedRect(QRectF(8, 44, 22, 4), 2, 2)
        painter.setBrush(QColor(colors["link"]))
        painter.drawRoundedRect(QRectF(60, 36, 30, 3), 1.5, 1.5)
        painter.drawRoundedRect(QRectF(100, 58, 34, 4), 2, 2)
        painter.restore()
        _checked(self, painter, area)
        self._name(painter, QRectF(5, 80, 142, 20))


class ColorRow(QWidget):
    """Une couleur du joueur : son nom, à quoi elle sert, et le bouton qui la change."""

    chosen = Signal(str)  # « #rrggbb »
    trying = Signal(str)  # pendant que le joueur cherche

    def __init__(self, title: str, note: str, tip: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._title, self.color = title, "#000000"
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        self.button = make_button("", tooltip=tip)
        self.button.setMinimumWidth(132)
        self.button.setAccessibleName(title)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        texts.addWidget(text_label(title, "headline"))
        texts.addWidget(hint_label(note))
        row.addWidget(self.button)
        row.addLayout(texts, 1)
        self.button.clicked.connect(self._ask)

    def show_color(self, color: str) -> None:
        self.color = color
        pixmap = QPixmap(40, 40)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(COLORS["dim_off"]), 2))
        painter.setBrush(QColor(color))
        painter.drawRoundedRect(QRectF(2, 2, 36, 36), 8, 8)
        painter.end()
        pixmap.setDevicePixelRatio(2)
        self.button.setIcon(pixmap)
        self.button.setText(f"  {color.upper()}")

    def _dialog(self) -> QColorDialog:
        dialog = QColorDialog(QColor(self.color), self.window())
        dialog.setWindowTitle(self._title)
        return dialog

    def _ask(self) -> None:
        dialog = self._dialog()
        dialog.currentColorChanged.connect(lambda color: self.trying.emit(color.name()))
        if self._run(dialog):
            self.chosen.emit(dialog.currentColor().name())
        else:
            self.chosen.emit("")  # il a renoncé
        dialog.deleteLater()

    def _run(self, dialog: QColorDialog) -> bool:
        """Remplacée dans les tests."""
        return bool(dialog.exec())


class PersonalizeTab(QWidget):
    def __init__(self, ctx: AppContext, scenery: Scenery, music: MusicBox, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx, self.scenery, self.music = ctx, scenery, music
        self.tiles: dict[str, BannerTile] = {}
        self._images: dict[str, QImage] = {}  # vignettes déjà lues
        self._painter = LatestTask(ctx, self)
        self._painter.item.connect(self._on_tile)
        self._trying = look_of(ctx)
        self._live = QTimer(self)
        self._live.setSingleShot(True)
        self._live.setInterval(_LIVE_MS)
        self._live.timeout.connect(lambda: self._paint(self._trying))
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 16, 22, 14)
        root.setSpacing(10)
        top = QHBoxLayout()
        header, _note = page_header(tr("Personnaliser"), tr("L'image de fond, les couleurs et la musique du logiciel. Rien ici ne change le jeu."))
        top.addLayout(header, 1)
        self.guide = Guide(ctx, "personnaliser", [
            (tr("Choisissez un onglet"), tr("L'image de fond, les couleurs, ou la musique.")),
            (tr("Cliquez sur ce qui vous plaît"), tr("Le changement se voit et s'entend tout de suite.")),
            (tr("C'est enregistré"), tr("Le logiciel s'en souvient à la prochaine ouverture.")),
        ])
        top.addWidget(self.guide.button, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(top)
        root.addWidget(self.guide)
        self.views = Segments([tr("Image de fond"), tr("Couleurs"), tr("Musique")])
        for number, tip in enumerate((
            tr("Toutes les bannières de Shinri Trial, ou une image à vous"), tr("Des ensembles tout prêts, ou vos propres couleurs"),
            tr("Les musiques de Danganronpa présentes dans le jeu, le volume, ou le silence"),
        )):
            set_tip(self.views.button(number), tip)
        root.addWidget(self.views)
        self._pages = QStackedWidget()
        for page in (self._build_banners(), self._build_colors(), self._build_music()):
            self._pages.addWidget(page)
        self.views.changed.connect(self._pages.setCurrentIndex)
        root.addWidget(self._pages, 1)
        scenery.listed.connect(self._list_banners)
        scenery.changed.connect(self._show_banner)
        music.changed.connect(self._show_music)
        self._list_banners()
        self._show_colors()
        self._show_music()

    def open(self, view: int) -> None:
        self.views.select(view)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self._need_tiles()
        self.scenery.look_for_banners()

    # ------------------------------------------------------------------ image de fond

    def _build_banners(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 6, 0, 0)
        column.setSpacing(10)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.count = hint_label("")
        row.addWidget(self.count, 1)
        self.shuffle_banner = QCheckBox(tr("Une autre à chaque ouverture"))
        set_tip(self.shuffle_banner, tr("Le logiciel choisit une bannière au hasard chaque fois qu'il s'ouvre"))
        self.shuffle_banner.setChecked(self.scenery.shuffled)
        self.shuffle_banner.toggled.connect(self.scenery.set_shuffled)
        row.addWidget(self.shuffle_banner)
        self.own = make_button(tr("Une image de mon PC"), "small", tooltip=tr("Mettre une de vos images en fond. Elle n'est pas copiée : ne la déplacez pas."))
        set_icon(self.own, "image", size=16)
        self.own.clicked.connect(self._choose_own)
        row.addWidget(self.own)
        column.addLayout(row)
        canvas = QWidget()
        self._gallery = FlowLayout(canvas, 10)
        self._gallery_group = QButtonGroup(self)
        self.area = scroll_area(canvas)
        column.addWidget(self.area, 1)
        behind = QHBoxLayout()
        behind.setSpacing(10)
        behind.addWidget(text_label(tr("Derrière les pages"), wrap=False))
        self.strength = QSlider(Qt.Orientation.Horizontal)
        self.strength.setRange(0, STRONGEST)
        self.strength.setMaximumWidth(260)
        self.strength.setAccessibleName(tr("Présence de l'image derrière les pages"))
        set_tip(self.strength, tr("Vers la gauche, l'image s'efface derrière les pages ; vers la droite, elle se voit davantage. L'accueil la montre toujours en grand."))
        self.strength.setValue(self.scenery.strength)
        self.strength.valueChanged.connect(self._on_strength)
        self.strength_note = hint_label("", wrap=False)
        behind.addWidget(self.strength)
        behind.addWidget(self.strength_note)
        behind.addStretch(1)
        self.reframe = make_button(tr("Cadrer l'image…"), "small", tooltip=tr("Déplacer l'image et changer sa taille, sur l'accueil et derrière les pages"))
        self.reframe.clicked.connect(self._reframe)
        behind.addWidget(self.reframe)
        column.addLayout(behind)
        self._on_strength(self.scenery.strength)
        return page

    def _on_strength(self, value: int) -> None:
        self.strength_note.setText(tr("{0} %", value) if value else tr("Cachée"))
        if value != self.scenery.strength:
            self.scenery.set_strength(value)

    def _own_banners(self) -> list[Banner]:
        """Images du joueur, montrées à côté de celles du jeu. Celle que l'on voit n'est plus celle qui est choisie quand une autre
        est déjà tirée au sort pour la prochaine ouverture."""
        found = dict.fromkeys((self.scenery.path, self.scenery.shown))
        return [Banner(path, Path(path).name) for path in found if path and path != NO_BANNER and not of_the_game(path)]

    def _list_banners(self) -> None:
        found = [*self._own_banners(), *self.scenery.banners]
        for tile in self.tiles.values():
            self._gallery_group.removeButton(tile)
            tile.setParent(None)
            tile.deleteLater()
        while self._gallery.count():
            self._gallery.takeAt(0)
        self.tiles.clear()
        for banner in [Banner(NO_BANNER, tr("Aucune image")), *found]:
            tile = BannerTile(banner.path, banner.title)
            tile.clicked.connect(lambda _on=False, path=banner.path: self.scenery.choose(path))
            if banner.path in self._images:
                tile.show_image(self._images[banner.path])
            self._gallery_group.addButton(tile)
            self._gallery.addWidget(tile)
            self.tiles[banner.path] = tile
        count = len(self.scenery.banners)
        self.count.setText(
            counted(count, "1 image trouvée dans votre jeu.", "{0} images trouvées dans votre jeu.") if count
            else tr("Les bannières du jeu apparaîtront ici dès que ses fichiers seront lus.")
        )
        self._show_banner()
        if self.isVisible():
            self._need_tiles()

    def _need_tiles(self) -> None:
        """Les images ne sont lues que si le joueur ouvre cette page."""
        missing = [b for b in (*self._own_banners(), *self.scenery.banners) if b.path not in self._images]
        if missing and not self._painter.running:
            self._painter.request(tiles_job(missing, self.scenery.game, self.scenery.folder, self.ctx.data_dir))

    def _on_tile(self, path: str, _kind: str, info: dict) -> None:
        self._images[path] = info["image"]
        if path in self.tiles:
            self.tiles[path].show_image(info["image"])

    def _reframe(self) -> None:
        scenery = self.scenery
        if scenery.picture.isNull():
            return
        title = next((tile.text() for path, tile in self.tiles.items() if path == scenery.shown), "")
        dialog = BannerDialog(
            scenery.picture, title, self.window().banner_frames(), {place: scenery.view(place) for place in Place}, scenery.strength, self,
        )
        if self._run_reframe(dialog):
            scenery.set_views(dialog.views)
        dialog.deleteLater()

    def _run_reframe(self, dialog: BannerDialog) -> bool:
        """Boîte de dialogue (remplacée dans les tests)."""
        return bool(dialog.exec())

    def _show_banner(self) -> None:
        self.reframe.setEnabled(not self.scenery.picture.isNull())
        if any(banner.path not in self.tiles for banner in self._own_banners()):
            self._list_banners()  # une image du joueur : elle prend place dans la galerie
            return
        shown = NO_BANNER if self.scenery.path == NO_BANNER else self.scenery.shown
        for path, tile in self.tiles.items():
            tile.setChecked(path == shown)

    def _ask_image(self) -> str:
        """Boîte de dialogue (remplacée dans les tests)."""
        return QFileDialog.getOpenFileName(self, tr("Choisir une image de fond"), "", tr("Images") + " (*.png *.jpg *.jpeg *.webp *.bmp)")[0]

    def _choose_own(self) -> None:
        path = self._ask_image()
        if path:
            self.scenery.choose(path)

    # ------------------------------------------------------------------ couleurs

    def _build_colors(self) -> QWidget:
        canvas = QWidget()
        column = QVBoxLayout(canvas)
        column.setContentsMargins(0, 6, 6, 0)
        column.setSpacing(12)
        column.addWidget(section_label(tr("Ensembles tout prêts")))
        host = QWidget()
        flow = FlowLayout(host, 10)
        self.looks: list[LookTile] = []
        for name, look in PRESETS:
            tile = LookTile(name, look)
            tile.setAutoExclusive(False)
            tile.clicked.connect(lambda _on=False, look=look: self.set_look(look))
            self.looks.append(tile)
            flow.addWidget(tile)
        column.addWidget(host)
        column.addSpacing(6)
        column.addWidget(section_label(tr("Vos couleurs")))
        self.accent = ColorRow(
            tr("Couleur principale"), tr("Boutons importants, page ouverte, sélection."), tr("Choisir la couleur principale. Le logiciel change pendant que vous cherchez."),
        )
        self.second = ColorRow(
            tr("Couleur secondaire"), tr("Liens, et ce qui attend d'être appliqué."), tr("Choisir la couleur secondaire. Le logiciel change pendant que vous cherchez."),
        )
        self.ground = ColorRow(
            tr("Teinte du fond"), tr("Fond, panneaux et colonne de gauche. Il reste sombre pour que tout se lise."), tr("Choisir la teinte du fond. Le logiciel change pendant que vous cherchez."),
        )
        for row, part in ((self.accent, "accent"), (self.second, "second"), (self.ground, "ground")):
            row.trying.connect(lambda color, part=part: self._try(part, color))
            row.chosen.connect(lambda color, part=part: self._keep(part, color))
            column.addWidget(row)
        self.reset = make_button(tr("Revenir aux couleurs d'origine"), tooltip=tr("Retrouver le noir et le cramoisi de Shinri Trial"))
        self.reset.clicked.connect(lambda: self.set_look(Look()))
        column.addWidget(self.reset, 0, Qt.AlignmentFlag.AlignLeft)
        column.addWidget(hint_label(tr("Une couleur trop sombre ou trop pâle est ajustée pour que les textes restent lisibles.")))
        column.addStretch(1)
        return scroll_area(canvas)

    def _with(self, part: str, color: str) -> Look:
        now = look_of(self.ctx)
        parts = {"accent": now.accent, "second": now.second, "ground": now.ground, part: color}
        return Look.of(**parts)

    def _try(self, part: str, color: str) -> None:
        self._trying = self._with(part, color)
        if not self._live.isActive():  # le relancer à chaque mouvement attendrait que la souris s'arrête
            self._live.start()

    def _keep(self, part: str, color: str) -> None:
        self.set_look(self._with(part, color) if color else look_of(self.ctx))

    def set_look(self, look: Look) -> None:
        self._live.stop()
        self.ctx.remember(color_accent=look.accent, color_second=look.second, color_ground=look.ground)
        self._paint(look)
        self._show_colors()

    @staticmethod
    def _paint(look: Look) -> None:
        app = QApplication.instance()
        assert isinstance(app, QApplication)
        apply_look(app, look)

    def _show_colors(self) -> None:
        look = look_of(self.ctx)
        for tile in self.looks:
            tile.setChecked(tile.look == look)
        for row, color, key in ((self.accent, look.accent, "accent"), (self.second, look.second, "link"), (self.ground, look.ground, "ink")):
            row.show_color(color or COLORS[key])
        self.reset.setEnabled(look != Look())

    # ------------------------------------------------------------------ musique

    def _build_music(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 6, 0, 0)
        column.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(14)
        self.note = text_label("", "title")
        self.controls = MusicButtons(self.music, large=True)
        self.controls.setFixedWidth(330)
        head.addWidget(self.note, 1)
        head.addWidget(self.controls)
        column.addLayout(head)
        options = QHBoxLayout()
        options.setSpacing(18)
        self.shuffle_music = QCheckBox(tr("Au hasard, l'une après l'autre"))
        set_tip(self.shuffle_music, tr("À la fin d'une musique, en lancer une autre. Sinon, la même recommence."))
        self.shuffle_music.clicked.connect(self._on_shuffle)
        self.minimized = QCheckBox(tr("Continuer quand la fenêtre est réduite"))
        set_tip(self.minimized, tr("Sinon, la musique se met en pause tant que le logiciel est réduit dans la barre des tâches"))
        self.minimized.setChecked(self.ctx.settings.music_minimized)
        self.minimized.toggled.connect(lambda on: self.ctx.remember(music_minimized=on))
        options.addWidget(self.shuffle_music)
        options.addWidget(self.minimized)
        options.addStretch(1)
        column.addLayout(options)
        self.tracks = TrackList(self.music)
        column.addWidget(self.tracks, 1)
        column.addWidget(hint_label(tr(
            "Ces musiques sont lues dans le jeu installé sur ce PC. Elles se taisent toutes seules quand vous écoutez un son dans le logiciel."
        )))
        return page

    def _on_shuffle(self, on: bool) -> None:
        if on:
            self.music.choose(SHUFFLE)
        else:
            self.music.choose(self.music.track.path if self.music.track is not None else "")

    def _show_music(self) -> None:
        self.note.setText(self.music.state())
        self.shuffle_music.setChecked(self.music.shuffled)


__all__ = ["BANNER", "LOOK", "MUSIC", "PersonalizeTab", "look_of", "picture_icon"]
