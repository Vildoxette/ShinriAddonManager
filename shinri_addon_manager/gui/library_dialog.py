"""« Mes addons téléchargés » : choisir un addon que Steam a déjà mis sur ce PC, sans chercher son lien."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Iterable

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget,
)

from ..core.drawing import Sketch, View, body_of
from ..core.errors import SamError
from ..core.game_files import Catalog
from ..core.images import shrink
from ..core.library import Holds, Library, Shelved, open_shelved
from ..core.reporter import CancelToken, Reporter
from ..core.resources import is_model
from ..core.safefs import human_size
from ..core.sources import identify_source
from ..core.sprite_builder import load_preview
from ..core.things import reader
from ..i18n import counted, tr
from .context import AppContext
from .replace_jobs import Workshop
from .theme import COLORS, picture_icon, search_icon
from .widgets import hint_label, make_button, set_tip, text_label
from .workers import Job, LatestTask

log = logging.getLogger("sam.gui")

ROW, FACE = 84, 68
_ADDON, _TEXT = Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1
_ICONS = {Holds.PEOPLE: "personnages", Holds.SPRITES: "personnages", Holds.SOUNDS: "sons", Holds.THINGS: "modeles", Holds.PICTURES: "textures"}


def library_job(shop: Workshop) -> Job:
    """Liste les addons téléchargés, au fur et à mesure qu'ils sont lus."""

    def job(reporter: Reporter, cancel: CancelToken) -> int:
        pipeline, count = shop.pipeline(Reporter(), cancel), 0
        for addon in Library(shop.store.data_dir).scan(
            pipeline.workshop_dirs(), shop.pages, cancel, lambda done, whole: reporter.item("", "progress", "", {"done": done, "all": whole}),
        ):
            reporter.item(addon.id, "addon", "", {"addon": addon})
            count += 1
        return count

    return job


def faces_job(addons: Iterable[Shelved], catalog: Catalog | None, side: int) -> Job:
    """Image de chacun de ces addons : un de ses personnages, un sprite, un objet."""
    addons = list(addons)

    def draw(addon: Shelved) -> QImage:
        source = identify_source(addon.source if addon.source.is_dir() else addon.source.parent)
        if source is None or not addon.face:
            return QImage()
        content = open_shelved(source)[1]
        if not is_model(addon.face):
            return shrink(load_preview(content, addon.face, side), side)
        read = reader([content], catalog.game) if catalog is not None else lambda path: content.read(path) if path in content else None
        sketch = Sketch(body_of(addon.face, read), read, 256)
        return sketch.portrait(side, side, View(sketch.body.facing + 20, 8))

    def job(reporter: Reporter, cancel: CancelToken) -> None:
        for addon in addons:
            if cancel.cancelled:
                return
            try:
                image = draw(addon)
            except (SamError, OSError, KeyError) as exc:
                log.info("Addon sans image : %s (%s)", addon.id, exc)
                image = QImage()
            reporter.item(addon.id, "face", "", {"image": image})

    return job


class _Row(QStyledItemDelegate):
    def __init__(self, dialog: "LibraryDialog") -> None:
        super().__init__(dialog)
        self._faces = dialog.faces

    def sizeHint(self, _option, _index) -> QSize:  # noqa: N802, ANN001
        return QSize(300, ROW)

    def paint(self, painter: QPainter, option, index) -> None:  # noqa: ANN001
        addon: Shelved = index.data(_ADDON)
        painter.save()
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        area = QRectF(option.rect).adjusted(4, 3, -4, -3)
        chosen = bool(option.state & QStyle.StateFlag.State_Selected)
        if chosen or option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(COLORS["select"] if chosen else COLORS["raised"]))
            painter.drawRoundedRect(area, 7, 7)
        frame = QRectF(area.left() + 6, area.center().y() - FACE / 2, FACE, FACE)
        shape = QPainterPath()
        shape.addRoundedRect(frame, 6, 6)
        painter.fillPath(shape, QColor("#625d67"))
        image = self._faces.get(addon.id)
        if image is not None and not image.isNull():
            painter.save()
            painter.setClipPath(shape)
            zoom = min(frame.width() / image.width(), frame.height() / image.height())
            size = QSize(round(image.width() * zoom), round(image.height() * zoom))
            painter.drawImage(QRectF(frame.center().x() - size.width() / 2, frame.center().y() - size.height() / 2, size.width(), size.height()), image)
            painter.restore()
        else:
            kind = next((k for k in Holds if addon.holds.get(k)), None)
            painter.drawPixmap(QPointF(frame.center().x() - 13, frame.center().y() - 13), picture_icon(_ICONS.get(kind, "addons"), "#d9d2dc", 26))
        texts = QRectF(frame.right() + 14, area.top() + 9, area.right() - frame.right() - 26, area.height() - 18)
        font = QFont(option.font)
        lines = ((addon.title, 14, QFont.Weight.DemiBold, "text"), (addon.summary or tr("Contenu inconnu"), 12, QFont.Weight.Normal, "text"), (index.data(_TEXT), 11, QFont.Weight.Normal, "dim"))
        top = texts.top()
        for text, size_, weight, colour in lines:
            font.setPixelSize(size_)
            font.setWeight(weight)
            painter.setFont(font)
            painter.setPen(QColor(COLORS[colour]))
            metrics = painter.fontMetrics()
            painter.drawText(QRectF(texts.left(), top, texts.width(), metrics.height()), metrics.elidedText(text, Qt.TextElideMode.ElideRight, int(texts.width())))
            top += metrics.height() + 3
        painter.restore()


class LibraryDialog(QDialog):
    """``chosen`` : numéros des addons choisis, une fois la fenêtre acceptée."""

    def __init__(self, ctx: AppContext, want: Holds | None = None, *, several: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx, self._several = ctx, several
        self.faces: dict[str, QImage] = {}
        self._asked: set[str] = set()  # images déjà demandées
        self._ready = False
        self.setWindowTitle(tr("Mes addons téléchargés"))
        self.resize(720, 640)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(10)
        root.addWidget(text_label(tr("Mes addons téléchargés"), "page"))
        root.addWidget(hint_label(
            tr("Les addons auxquels vous êtes abonné sur Steam. Cliquez sur ceux que vous voulez.") if several
            else tr("Les addons auxquels vous êtes abonné sur Steam. Double-cliquez sur celui que vous voulez.")
        ))
        line = QHBoxLayout()
        line.setSpacing(8)
        self.search = QLineEdit()
        set_tip(self.search, tr("Tapez une partie du nom de l'addon, ou son numéro"))
        self.search.setPlaceholderText(tr("Chercher un addon…"))
        self.search.setClearButtonEnabled(True)
        search_icon(self.search)
        self.kind = QComboBox()
        set_tip(self.kind, tr("Ne montrer que les addons qui contiennent cela"))
        self.kind.addItem(tr("Tous"), None)
        for kind in Holds:
            self.kind.addItem(kind.label, kind)
        self.kind.setCurrentIndex(max(0, self.kind.findData(want)))
        line.addWidget(self.search, 1)
        line.addWidget(self.kind)
        root.addLayout(line)
        self.list = QListWidget()
        self.list.setItemDelegate(_Row(self))
        self.list.setMouseTracking(True)
        self.list.setUniformItemSizes(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection if several else QAbstractItemView.SelectionMode.SingleSelection)
        root.addWidget(self.list, 1)
        self.state = hint_label(tr("Lecture de vos addons…"))
        root.addWidget(self.state)
        foot = QHBoxLayout()
        cancel = make_button(tr("Annuler"), tooltip=tr("Fermer sans rien changer"))
        self.ok = make_button(tr("Choisir"), "primary", tooltip=tr("Utiliser cet addon"))
        foot.addStretch(1)
        foot.addWidget(cancel)
        foot.addWidget(self.ok)
        root.addLayout(foot)
        cancel.setAutoDefault(False)
        self.ok.setDefault(True)
        cancel.clicked.connect(self.reject)
        self.ok.clicked.connect(self.accept)
        self.list.itemSelectionChanged.connect(self._refresh_button)
        self.list.itemDoubleClicked.connect(self._on_double)
        self.search.textChanged.connect(lambda _text: self._filter())
        self.kind.currentIndexChanged.connect(lambda _index: self._filter())
        self._look = QTimer(self)  # images des addons visibles, une fois la liste immobile
        self._look.setSingleShot(True)
        self._look.setInterval(90)
        self._look.timeout.connect(self._ask_faces)
        self.list.verticalScrollBar().valueChanged.connect(lambda _value: self._look.start())
        self._reader = LatestTask(ctx, self)
        self._reader.item.connect(self._on_item)
        self._reader.done.connect(self._on_read)
        self._reader.failed.connect(self._on_failed)
        self._artist = LatestTask(ctx, self)
        self._artist.item.connect(self._on_face)
        self._artist.done.connect(lambda _none: self._look.start())
        self._refresh_button()
        self._reader.request(library_job(Workshop.of(ctx)))

    @property
    def chosen(self) -> list[str]:
        return [item.data(_ADDON).id for item in self.list.selectedItems() if not item.isHidden()]

    # ------------------------------------------------------------------ liste

    def _on_item(self, _key: str, kind: str, info: dict) -> None:
        if kind == "progress":
            self.state.setText(tr("Lecture de vos addons… {0} sur {1}", info["done"], info["all"]))
            return
        addon: Shelved = info["addon"]
        item = QListWidgetItem(addon.title)
        installed = self._ctx.store.get(addon.id) is not None
        parts = [human_size(addon.size) if addon.size else "", tr("téléchargé le {0}", datetime.fromtimestamp(addon.stamp).strftime(tr("%d/%m/%Y"))), tr("déjà installé") if installed else ""]
        item.setData(_ADDON, addon)
        item.setData(_TEXT, " · ".join(part for part in parts if part))
        item.setToolTip(f"{addon.title}\n{addon.id}")
        self.list.addItem(item)
        item.setHidden(not self._wanted(addon))
        self._look.start()

    def _wanted(self, addon: Shelved) -> bool:
        text, kind = self.search.text().strip().casefold(), self.kind.currentData()
        return (kind is None or bool(addon.holds.get(kind))) and (not text or text in addon.title.casefold() or text == addon.id)

    def _filter(self) -> None:
        for row in range(self.list.count()):
            item = self.list.item(row)
            item.setHidden(not self._wanted(item.data(_ADDON)))
        self._refresh_button()
        self._tell()
        self._look.start()

    def _on_read(self, _count: int) -> None:
        self._ready = True
        self._tell()

    def _on_failed(self, message: str) -> None:
        self._ready = True
        self.state.setText(message)

    def _tell(self) -> None:
        if not self._ready:
            return
        shown = sum(not self.list.item(row).isHidden() for row in range(self.list.count()))
        self.state.setText(
            tr("{0} Il en manque un ? Abonnez-vous sur sa page Steam : il apparaîtra ici une fois téléchargé.", counted(shown, "1 addon.", "{0} addons."))
            if shown or not self.list.count()
            else tr("Aucun de vos addons ne correspond. Essayez « Tous », ou un autre mot.")
        )

    def _refresh_button(self) -> None:
        count = len(self.chosen)
        self.ok.setEnabled(count > 0)
        self.ok.setText(tr("Choisir ({0})", count) if self._several and count else tr("Choisir"))

    def _on_double(self, item: QListWidgetItem) -> None:
        if not self._several:
            item.setSelected(True)
            self.accept()

    # ------------------------------------------------------------------ images

    def _ask_faces(self) -> None:
        if self._artist.running:
            return
        seen = self.list.viewport().rect().adjusted(0, -ROW, 0, 3 * ROW)
        rows = (self.list.item(row) for row in range(self.list.count()))
        wanted = [item.data(_ADDON) for item in rows if not item.isHidden() and self.list.visualItemRect(item).intersects(seen)]
        missing = [addon for addon in wanted if addon.id not in self._asked][:12]
        if missing:
            self._asked |= {addon.id for addon in missing}
            catalog = self._ctx.catalog[1] if self._ctx.catalog else None
            self._artist.request(faces_job(missing, catalog, round(FACE * self.devicePixelRatioF())))

    def _on_face(self, addon_id: str, _kind: str, info: dict) -> None:
        self.faces[addon_id] = info["image"]
        self.list.viewport().update()

    def resizeEvent(self, event) -> None:  # noqa: N802, ANN001
        super().resizeEvent(event)
        self._look.start()


def choose_addons(ctx: AppContext, want: Holds | None, parent: QWidget, *, several: bool = False) -> list[str]:
    """Ouvre la fenêtre. Numéros des addons choisis ; aucun si le joueur a renoncé (remplacée dans les tests)."""
    dialog = LibraryDialog(ctx, want, several=several, parent=parent.window())
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    found = dialog.chosen if accepted else []
    dialog.deleteLater()
    return found
