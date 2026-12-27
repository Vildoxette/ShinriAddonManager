"""Créer un pack à partir de ses modifications, et vérifier un pack reçu avant de l'appliquer."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Collection as Collection_, Iterable

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLineEdit, QPlainTextEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ..core.community import MAX_MEMBERS, Collection
from ..core.errors import SamError
from ..core.pack_engine import Exportable, Review, ReviewItem
from ..core.packs import MAX_AUTHOR, MAX_TITLE, MODEL, RESOURCE, SPRITE, SUFFIX, Dependency, Pack, PackItem, new_id
from ..core.priority import join_names
from ..core.resources import kind_of
from .context import AppContext
from .links import open_workshop_pages
from .pack_jobs import (
    Export, ExportList, PackShop, Parcel, Received, cover, encoded, export_job, exportable_job, preview_from_file,
)
from .replace_widgets import JobBar
from .resource_list import icon_of
from .theme import COLORS, picture_icon, set_property
from .widgets import Banner, Segments, Thumb, clear_layout, hint_label, make_button, section_label, text_label
from .workers import LatestTask

log = logging.getLogger("sam.gui")

PREVIEWS = 4
_ITEM = Qt.ItemDataRole.UserRole


class CheckTree(QTreeWidget):
    """Éléments à cocher, rangés par personnage ou par catégorie. Cocher un groupe coche tout ce qu'il contient."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.setIndentation(18)
        self.setIconSize(QSize(34, 34))
        self.setUniformRowHeights(False)
        self.setVerticalScrollMode(QTreeWidget.ScrollMode.ScrollPerPixel)
        self.itemChanged.connect(lambda _item, _column: self.changed.emit())

    def fill(self, rows: Iterable[tuple[str, str, str, QIcon | None, object, bool, bool]]) -> None:
        """(groupe, titre, précision, icône, valeur, cochée, utilisable)."""
        self.blockSignals(True)
        self.clear()
        groups: dict[str, QTreeWidgetItem] = {}
        for group, title, note, icon, value, checked, usable in rows:
            if group not in groups:
                top = groups[group] = QTreeWidgetItem([group])
                top.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
                font = top.font(0)
                font.setBold(True)
                top.setFont(0, font)
                self.addTopLevelItem(top)
            item = QTreeWidgetItem([f"{title}\n{note}" if note else title])
            item.setData(0, _ITEM, value)
            item.setToolTip(0, note)
            if icon is not None:
                item.setIcon(0, icon)
            item.setFlags((Qt.ItemFlag.ItemIsEnabled if usable else Qt.ItemFlag.NoItemFlags) | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
            item.setCheckState(0, Qt.CheckState.Checked if checked and usable else Qt.CheckState.Unchecked)
            groups[group].addChild(item)
        self.expandAll()
        self.blockSignals(False)
        self.changed.emit()

    def _items(self) -> list[QTreeWidgetItem]:
        return [self.topLevelItem(g).child(n) for g in range(self.topLevelItemCount()) for n in range(self.topLevelItem(g).childCount())]

    @property
    def chosen(self) -> list:
        return [item.data(0, _ITEM) for item in self._items() if item.checkState(0) == Qt.CheckState.Checked and not item.isDisabled()]

    def check(self, wanted: Callable[[object], bool]) -> None:
        self.blockSignals(True)
        for item in self._items():
            if not item.isDisabled():
                item.setCheckState(0, Qt.CheckState.Checked if wanted(item.data(0, _ITEM)) else Qt.CheckState.Unchecked)
        self.blockSignals(False)
        self.changed.emit()


def _icon(kind: str, path: str = "") -> QIcon:
    name = "personnages" if kind == MODEL else "proces" if kind == SPRITE else icon_of(kind_of(path))
    return QIcon(picture_icon(name, COLORS["dim"], 22))


def _framed(image: QImage) -> QIcon:
    """Vignette au centre d'un carré : les titres restent alignés, quelle que soit la forme de l'image."""
    side = 68
    square = QPixmap(side, side)
    square.fill(Qt.GlobalColor.transparent)
    small = image.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    painter = QPainter(square)
    painter.drawImage((side - small.width()) // 2, (side - small.height()) // 2, small)
    painter.end()
    return QIcon(square)


def file_name(title: str) -> str:
    """Nom de fichier accepté par Windows."""
    return (re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", title).strip(" .") or "Mon pack")[:80] + SUFFIX


class ExportDialog(QDialog):
    """Partager ses modifications. ``saved`` : fichier enregistré, ou bien ``parcels`` (et ``collection``) : à publier dans le
    Workshop communautaire."""

    def __init__(
        self, ctx: AppContext, packs: PackShop, *, publishing: bool = False, can_publish: bool = False, pack: Pack | None = None,
        only: Collection_[tuple] | None = None, parent: QWidget | None = None,
    ) -> None:
        """``publishing`` : seulement publier. ``can_publish`` : au choix, un fichier ou le Workshop communautaire.
        ``pack`` : publication à mettre à jour. ``only`` : éléments cochés au départ."""
        super().__init__(parent)
        self._ctx, self._packs = ctx, packs
        self._publishing, self._can_publish = publishing, publishing or can_publish
        self._base, self._only = pack, only
        self.parcels: list[Parcel] = []
        self.collection: Collection | None = None
        self.covers: list[bytes] = []
        self._found = ExportList()
        self._covers: list[bytes] = []
        self._own_covers = False
        self.saved: Path | None = None
        self._reader = LatestTask(ctx, self)
        self._reader.done.connect(self._on_found)
        self._reader.failed.connect(lambda text: self.banner.show_message("err", text))
        name = "Mettre à jour ma publication" if pack is not None else "Publier dans le Workshop communautaire" if publishing else "Partager mes modifications"
        self.setWindowTitle(name)
        self.resize(1000, 720)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)
        root.addWidget(text_label(name, "page"))
        self.banner = Banner()
        root.addWidget(self.banner)
        body = QHBoxLayout()
        body.setSpacing(22)
        left = QVBoxLayout()
        left.setSpacing(8)
        left.addWidget(section_label("Que voulez-vous partager ?"))
        self.tree = CheckTree()
        left.addWidget(self.tree, 1)
        links = QHBoxLayout()
        every, none = make_button("Tout cocher", "link"), make_button("Tout décocher", "link")
        every.clicked.connect(lambda: self.tree.check(lambda _v: True))
        none.clicked.connect(lambda: self.tree.check(lambda _v: False))
        links.addWidget(every)
        links.addWidget(none)
        links.addStretch(1)
        left.addLayout(links)
        body.addLayout(left, 3)
        right = QVBoxLayout()
        right.setSpacing(8)
        right.addWidget(section_label("Titre"))
        self.title = QLineEdit(pack.title if pack else "")
        self.title.setMaxLength(MAX_TITLE)
        self.title.setPlaceholderText("Yuma à la place de Chihiro")
        right.addWidget(self.title)
        right.addWidget(section_label("Votre pseudo"))
        self.author = QLineEdit(pack.author if pack else ctx.settings.author_name)
        self.author.setMaxLength(MAX_AUTHOR)
        right.addWidget(self.author)
        right.addWidget(section_label("Description"))
        self.description = QPlainTextEdit(pack.description if pack else "")
        self.description.setPlaceholderText("Ce que change votre pack, d'où viennent les images…")
        self.description.setFixedHeight(110)
        self.description.setTabChangesFocus(True)
        right.addWidget(self.description)
        right.addWidget(section_label("Aperçus"))
        self._pictures = QHBoxLayout()
        self._pictures.setSpacing(8)
        right.addLayout(self._pictures)
        self.pick = make_button("Choisir mes images", "small", tooltip=f"Jusqu'à {PREVIEWS} captures d'écran ou images")
        right.addWidget(self.pick, 0, Qt.AlignmentFlag.AlignLeft)
        right.addWidget(hint_label(
            "Les fichiers des addons du Workshop ne sont pas recopiés : le pack retient leur lien, et vos amis s'y abonnent. Ne mettez "
            "dans un pack que des images et des sons que vous avez le droit de partager."
        ))
        self.promise = QCheckBox("J'ai le droit de partager ces images et ces sons")
        self.promise.setToolTip("Les packs signalés peuvent être retirés, et leur auteur banni.")
        self.promise.toggled.connect(lambda _on: self._refresh())
        self.way_box = QWidget()
        way = QVBoxLayout(self.way_box)
        way.setContentsMargins(0, 0, 0, 0)
        way.setSpacing(6)
        way.addWidget(section_label("Dans le Workshop communautaire"))
        self.way = Segments(["Un seul pack", "Une collection"])
        self.way.changed.connect(lambda _index: self._refresh())
        line = QHBoxLayout()
        line.addWidget(self.way)
        line.addStretch(1)
        way.addLayout(line)
        self.way_note = hint_label("")
        way.addWidget(self.way_note)
        right.addWidget(self.way_box)
        right.addWidget(self.promise)
        right.addStretch(1)
        body.addLayout(right, 2)
        root.addLayout(body, 1)
        self.bar = JobBar(ctx)
        root.addWidget(self.bar)
        foot = QHBoxLayout()
        self.count = hint_label("Lecture de vos modifications…")
        foot.addWidget(self.count, 1)
        cancel = make_button("Annuler")
        self.ok = make_button("Enregistrer un fichier")
        self.ok.setVisible(not publishing)
        self.publish = make_button("Publier dans le Workshop", "primary")
        for button in (self.ok, self.publish):
            button.setEnabled(False)
        foot.addWidget(cancel)
        foot.addWidget(self.ok)
        foot.addWidget(self.publish)
        root.addLayout(foot)
        for button in (cancel, self.ok, self.publish, self.pick, every, none):
            button.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.ok.clicked.connect(self._save)
        self.publish.clicked.connect(self._prepare)
        self.pick.clicked.connect(self._choose_pictures)
        self.tree.changed.connect(self._refresh)
        self.title.textChanged.connect(lambda _t: self._refresh())
        self.author.textChanged.connect(lambda _t: self._refresh())
        self.offer_publishing(self._can_publish)
        self._reader.request(exportable_job(packs))

    def offer_publishing(self, on: bool) -> None:
        """Propose de publier, en plus d'enregistrer un fichier : le Workshop communautaire est ouvert."""
        self._can_publish = self._publishing or on
        for widget in (self.promise, self.publish):
            widget.setVisible(self._can_publish)
        set_property(self.ok, "variant", "" if self._can_publish else "primary")
        self._refresh()

    def _on_found(self, found: ExportList) -> None:
        self._found = found
        wanted = {item.key[:2] + item.key[-2:] for item in self._base.items} if self._base and self._base.items else None
        rows = []
        for element in found.elements:
            image = found.images.get(element.key)
            icon = _framed(image) if image is not None else _icon(element.key[0], element.key[-1])
            known = element.key in self._only if self._only is not None else wanted is None or element.key[:2] + element.key[-2:] in wanted
            rows.append((element.group, element.title, element.origin.describe(), icon, element, known, True))
        self.tree.fill(rows)
        if not rows:
            self.banner.show_message("info", "Vous n'avez encore rien remplacé : faites d'abord une modification, puis revenez ici.")
        elif self._only is not None and not self.title.text():
            self.title.setText(self._suggested())

    def _suggested(self) -> str:
        """Titre proposé quand le joueur partage un seul élément, ou un seul personnage."""
        chosen, groups = self.tree.chosen, self._groups()
        if len(groups) != 1:
            return ""
        group = next(iter(groups))
        return (chosen[0].title if len(chosen) == 1 and chosen[0].key[0] == RESOURCE else group)[:MAX_TITLE]

    def _groups(self) -> dict[str, list[Exportable]]:
        """Éléments cochés, par personnage et par catégorie : les futures fiches d'une collection."""
        groups: dict[str, list[Exportable]] = {}
        for element in self.tree.chosen:
            groups.setdefault(element.group, []).append(element)
        return groups

    @property
    def _collecting(self) -> bool:
        return not self.way_box.isHidden() and self.way.current == 1

    def _refresh(self) -> None:
        chosen: list[Exportable] = self.tree.chosen
        groups = self._groups()
        lacking = [text for text, here in (
            ("un titre", len(self.title.text().strip()) >= 3), ("votre pseudo", bool(self.author.text().strip())),
            ("la case « J'ai le droit de partager »", self.promise.isChecked()),
        ) if not here]
        self.count.setText(f"{len(chosen)} élément{'s' if len(chosen) > 1 else ''} à partager" + (
            f"\nPour publier, il manque : {', '.join(lacking)}" if self._can_publish and chosen and lacking else ""
        ))
        self.way_box.setVisible(self._can_publish and self._base is None and len(groups) > 1)
        self.way_note.setText(
            f"{len(groups)} fiches ({join_names(list(groups), limit=3)}), que chacun peut installer séparément ou d'un coup."
            if self.way.current == 1 else "Une seule fiche, avec tout ce que vous avez coché."
        )
        self.ok.setEnabled(bool(chosen and self.title.text().strip()))
        self.publish.setEnabled(bool(chosen) and not lacking)
        if not self._own_covers:
            self._covers = self._cover_of(chosen)
            self._show_covers()

    def _cover_of(self, elements: list[Exportable]) -> list[bytes]:
        picture = cover([self._found.images[e.key] for e in elements if e.key in self._found.images])
        return [encoded(picture)] if picture is not None else []

    def _show_covers(self) -> None:
        clear_layout(self._pictures)
        for data in self._covers:
            thumb = Thumb(84, 56)
            thumb.show_image(QImage.fromData(data))
            self._pictures.addWidget(thumb)
        if not self._covers:
            self._pictures.addWidget(hint_label("Aucune image : vous pouvez en choisir."))
        self._pictures.addStretch(1)

    def _choose_pictures(self) -> None:
        names, _kind = QFileDialog.getOpenFileNames(self, "Aperçus du pack", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        self.set_pictures([Path(name) for name in names])

    def set_pictures(self, paths: list[Path]) -> None:
        if not paths:
            return
        try:
            self._covers = [preview_from_file(path) for path in paths[:PREVIEWS]]
        except (SamError, OSError) as exc:
            self.banner.show_message("err", f"Une image n'a pas pu être lue : {exc}")
            return
        self._own_covers = True
        self._show_covers()

    def _ask_path(self) -> str:
        """Boîte de dialogue (remplacée dans les tests)."""
        start = str(Path.home() / "Documents" / file_name(self.title.text()))
        return QFileDialog.getSaveFileName(self, "Enregistrer le pack", start, f"Pack Shinri Addon Manager (*{SUFFIX})")[0]

    def _pack(self, title: str, pack_id: str = "") -> Pack:
        return Pack(title[:MAX_TITLE], self.author.text().strip(), self.description.toPlainText().strip(), id=pack_id or new_id())

    def _run(self, exports: list[Export], finish: Callable[[], None]) -> None:
        self._ctx.remember(author_name=self.author.text().strip())
        for button in (self.ok, self.publish):
            button.setEnabled(False)

        def failed(message: str, _cancelled: bool) -> None:
            self._refresh()
            self.banner.show_message("err", message)

        self.bar.run(export_job(self._packs, exports), lambda _packs: (finish(), self.accept()), failed)

    def _save(self) -> None:
        name = self._ask_path()
        if not name:
            return
        target = Path(name if name.lower().endswith(SUFFIX) else name + SUFFIX)

        def finish() -> None:
            self.saved = target

        self._run([Export(self._pack(self.title.text().strip()), self.tree.chosen, target, self._covers)], finish)

    def _prepare(self) -> None:
        """Fabrique le pack, ou ceux de la collection, avant de les envoyer."""
        folder, title = self._packs.work / "publication", self.title.text().strip()
        folder.mkdir(parents=True, exist_ok=True)
        if self._collecting:
            exports = []
            for group, elements in self._groups().items():
                pack = self._pack(f"{title[:max(MAX_TITLE - len(group) - 3, 20)]} : {group}")
                exports.append(Export(pack, elements, folder / f"{pack.id}{SUFFIX}", self._cover_of(elements)))
            collection = Collection(title, self.author.text().strip(), self.description.toPlainText().strip(), [e.pack.id for e in exports], new_id())
        else:
            pack = self._pack(title, self._base.id if self._base is not None else "")
            exports, collection = [Export(pack, self.tree.chosen, folder / f"{pack.id}{SUFFIX}", self._covers)], None

        def finish() -> None:
            self.parcels = [Parcel(e.pack, e.path, list(e.previews)) for e in exports]
            self.collection, self.covers = collection, list(self._covers)

        self._run(exports, finish)


@dataclass(frozen=True)
class Heading:
    """En-tête de la fenêtre, quand plusieurs packs arrivent ensemble."""

    title: str
    author: str = ""
    description: str = ""
    cover: QImage | None = None


class ReviewDialog(QDialog):
    """Contenu d'un pack reçu, ou de tous ceux d'une collection. ``selection`` : ce qu'il faut appliquer, une fois la fenêtre
    validée."""

    recheck = Signal()

    def __init__(self, received: list[Received], heading: Heading | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.received, self._heading = received, heading
        self.setWindowTitle("Contenu de la collection" if heading is not None else "Contenu du pack")
        self.resize(900, 720)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(18)
        self.cover = Thumb(214, 120)
        head.addWidget(self.cover, 0, Qt.AlignmentFlag.AlignTop)
        names = QVBoxLayout()
        names.setSpacing(4)
        self.title = text_label("", "page")
        self.author = hint_label("")
        self.description = text_label("")
        for label in (self.title, self.author, self.description):
            names.addWidget(label)
        names.addStretch(1)
        head.addLayout(names, 1)
        root.addLayout(head)
        self.banner = Banner()
        root.addWidget(self.banner)
        self.needs = QWidget()
        self._needs = QVBoxLayout(self.needs)
        self._needs.setContentsMargins(0, 0, 0, 0)
        self._needs.setSpacing(6)
        root.addWidget(self.needs)
        root.addWidget(section_label("Que voulez-vous appliquer ?"))
        self.tree = CheckTree()
        root.addWidget(self.tree, 1)
        foot = QHBoxLayout()
        self.count = hint_label("")
        foot.addWidget(self.count, 1)
        cancel = make_button("Annuler")
        self.ok = make_button("Appliquer les changements", "primary")
        foot.addWidget(cancel)
        foot.addWidget(self.ok)
        root.addLayout(foot)
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.ok.clicked.connect(self.accept)
        self.tree.changed.connect(self._refresh)
        self.show_received(received)

    @property
    def reviews(self) -> list[Review]:
        return [one.review for one in self.received if one.review is not None]

    def show_received(self, received: list[Received]) -> None:
        self.received = received
        reviews = self.reviews
        self._show_heading(reviews)
        needs = list({d.id: d for review in reviews for d in review.missing}.values())
        self._show_needs(needs)
        self._show_state(reviews)
        rows, taken = [], {}
        for one in received:
            alone = one.review is not None and len({item.group for item in one.review.items}) == 1
            for item in one.review.items if one.review is not None else ():
                rival = next((taken[t] for t in _targets(item) if t in taken), "")
                if item.ready and not rival:
                    taken |= {target: one.title for target in _targets(item)}
                group = item.group if self._heading is None else one.title if alone else f"{one.title} › {item.group}"
                note = self._note(item) + (f" · déjà fourni par « {rival} »" if rival else "")
                rows.append((group, item.title, note, _icon(item.item.kind, item.item.path), (one, item), not item.note and not rival, item.ready))
        self.tree.fill(rows)

    def _show_heading(self, reviews: list[Review]) -> None:
        total = sum(len(review.items) for review in reviews)
        elements = f"{total} élément{'s' if total > 1 else ''}"
        heading = self._heading
        if heading is None:
            pack = reviews[0].pack
            image = QImage()
            for name in pack.previews[:1]:
                try:
                    image = QImage.fromData(reviews[0].opened.content.read(name))
                except SamError as exc:
                    log.info("Aperçu du pack illisible : %s", exc)
            heading = Heading(pack.title, pack.author, pack.description, image)
        else:
            elements = f"{len(reviews)} packs, {elements}"
        self.title.setText(heading.title)
        self.author.setText(f"{f'Par {heading.author} · ' if heading.author else ''}{elements}")
        self.description.setText(heading.description[:600])
        self.description.setVisible(bool(heading.description))
        shown = heading.cover is not None and not heading.cover.isNull()
        self.cover.show_image(heading.cover if shown else None)
        self.cover.setVisible(shown)

    def _show_state(self, reviews: list[Review]) -> None:
        lines, tone = [], "info"
        broken = [one for one in self.received if one.error]
        if broken:
            tone = "warn"
            lines.append(f"{'Ce pack est indisponible' if len(broken) == 1 else 'Ces packs sont indisponibles'} : {join_names([o.title for o in broken], limit=4)}.")
        conflicts = sum(bool(item.current) for review in reviews for item in review.items)
        if conflicts:
            tone = "warn"
            what, whole = ("Cette collection", "la collection") if self._heading is not None else ("Ce pack", "le pack")
            some = "l'un de vos réglages actuels" if conflicts == 1 else f"{conflicts} de vos réglages actuels"
            lines.append(f"{what} remplacera {some}. Vous pourrez les retrouver en retirant {whole}.")
        here = [review for review in reviews if review.installed is not None]
        if here and self._heading is None:
            lines.append("Ce pack est déjà installé. L'appliquer à nouveau remplacera la version en place.")
        elif here:
            lines.append(f"{len(here)} de ces packs {'est' if len(here) == 1 else 'sont'} déjà en place : la version de la collection les remplacera.")
        if lines:
            self.banner.show_message(tone, "\n".join(lines))
        else:
            self.banner.hide()

    @staticmethod
    def _note(item: ReviewItem) -> str:
        if item.problem:
            return f"Impossible : {item.problem}"
        if item.missing:
            return "Il manque l'addon " + " et ".join(f"« {d.title} »" for d in item.missing)
        source = item.item.source
        where = f"de l'addon « {source.label} »" if source.workshop_id else f"« {source.label} »"
        return " · ".join(t for t in (where, item.note, f"remplacera votre réglage : {item.current}" if item.current else "") if t)

    def _show_needs(self, missing: list[Dependency]) -> None:
        clear_layout(self._needs)
        self.needs.setVisible(bool(missing))
        if not missing:
            return
        many = len(missing) > 1
        self._needs.addWidget(text_label(
            f"⚠  {'Ces addons' if many else 'Cet addon'} du Workshop {'manquent' if many else 'manque'}. Abonnez-vous sur Steam, attendez la "
            "fin du téléchargement, puis vérifiez à nouveau.", "warning",
        ))
        for need in missing[:6]:
            host = QWidget()
            row = QHBoxLayout(host)
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(text_label(need.title, "headline"), 1)
            page = make_button("Page Workshop", "small")
            page.setAutoDefault(False)
            page.clicked.connect(lambda _on=False, wid=need.id: open_workshop_pages([wid]))
            row.addWidget(page)
            self._needs.addWidget(host)
        foot = QWidget()
        row = QHBoxLayout(foot)
        row.setContentsMargins(0, 0, 0, 0)
        if many:
            every = make_button(f"Ouvrir les {len(missing)} pages", "small")
            every.setAutoDefault(False)
            every.clicked.connect(lambda: open_workshop_pages([need.id for need in missing]))
            row.addWidget(every)
        again = make_button("Vérifier à nouveau", "accent")
        again.setObjectName("recheck")
        again.setAutoDefault(False)
        again.clicked.connect(self.recheck)
        row.addWidget(again)
        row.addStretch(1)
        self._needs.addWidget(foot)

    @property
    def chosen(self) -> list[ReviewItem]:
        return [item for _one, item in self.tree.chosen]

    @property
    def selection(self) -> list[tuple[Received, list[PackItem]]]:
        """Pour chaque pack, ce qu'il faut en appliquer."""
        found: dict[int, tuple[Received, list[PackItem]]] = {}
        for one, item in self.tree.chosen:
            found.setdefault(id(one), (one, []))[1].append(item.item)
        return list(found.values())

    def _refresh(self) -> None:
        count = len(self.chosen)
        self.count.setText(f"{count} élément{'s' if count > 1 else ''} à appliquer")
        self.ok.setEnabled(bool(count))


def _targets(item: ReviewItem) -> list[tuple[str, ...]]:
    """Ce que cet élément remplace, une tenue à la fois."""
    one = item.item
    return [(one.kind, one.character, outfit, one.slot, one.path if one.kind == RESOURCE else "") for outfit in one.outfits or ("",)]


class CollectionDialog(QDialog):
    """Composer une collection avec des packs déjà publiés. ``collection`` : le résultat, une fois la fenêtre validée."""

    def __init__(
        self, ctx: AppContext, groups: dict[str, list[tuple[str, str, str]]], base: Collection | None = None, parent: QWidget | None = None,
    ) -> None:
        """``groups`` : {provenance: [(numéro, titre, auteur)]}. ``base`` : collection à modifier."""
        super().__init__(parent)
        self._base = base
        self.collection: Collection | None = None
        self.setWindowTitle("Modifier la collection" if base is not None and base.id else "Créer une collection")
        self.resize(760, 640)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(10)
        root.addWidget(text_label(self.windowTitle(), "page"))
        root.addWidget(hint_label(
            "Une collection réunit des packs déjà publiés, les vôtres et ceux des autres : on peut tout installer d'un coup. Pour ajouter le "
            "pack de quelqu'un d'autre, ouvrez sa fiche et cliquez sur « Ajouter à une collection »."
        ))
        form = QHBoxLayout()
        form.setSpacing(12)
        for title, name, value, most, share in (
            ("Titre", "title", base.title if base else "", MAX_TITLE, 3), ("Votre pseudo", "author", base.author if base and base.author else ctx.settings.author_name, MAX_AUTHOR, 2),
        ):
            column = QVBoxLayout()
            column.setSpacing(4)
            column.addWidget(section_label(title))
            edit = QLineEdit(value)
            edit.setMaxLength(most)
            edit.textChanged.connect(lambda _t: self._refresh())
            setattr(self, name, edit)
            column.addWidget(edit)
            form.addLayout(column, share)
        root.addLayout(form)
        root.addWidget(section_label("Description"))
        self.description = QPlainTextEdit(base.description if base else "")
        self.description.setFixedHeight(74)
        self.description.setTabChangesFocus(True)
        root.addWidget(self.description)
        root.addWidget(section_label("Packs de la collection"))
        self.tree = CheckTree()
        root.addWidget(self.tree, 1)
        foot = QHBoxLayout()
        self.count = hint_label("")
        foot.addWidget(self.count, 1)
        cancel = make_button("Annuler")
        self.ok = make_button("Enregistrer" if base is not None and base.id else "Publier la collection", "primary")
        for button in (cancel, self.ok):
            button.setAutoDefault(False)
            foot.addWidget(button)
        root.addLayout(foot)
        cancel.clicked.connect(self.reject)
        self.ok.clicked.connect(self._on_ok)
        self._ctx = ctx
        self.tree.changed.connect(self._refresh)
        seen: set[str] = set()
        rows = []
        wanted = set(base.members) if base is not None else set()
        for group, packs in groups.items():
            for pack_id, title, author in packs:
                if pack_id not in seen:
                    seen.add(pack_id)
                    rows.append((group, title, f"Par {author}" if author else "", QIcon(picture_icon("addons", COLORS["dim"], 22)), pack_id, pack_id in wanted, True))
        self.tree.fill(rows)

    def _refresh(self) -> None:
        count = len(self.tree.chosen)
        self.count.setText(f"{count} pack{'s' if count > 1 else ''}" + (" : il en faut au moins deux" if count < 2 else ""))
        self.ok.setEnabled(2 <= count <= MAX_MEMBERS and len(self.title.text().strip()) >= 3 and bool(self.author.text().strip()))

    def _on_ok(self) -> None:
        author = self.author.text().strip()
        self._ctx.remember(author_name=author)
        before = self._base.members if self._base is not None else []
        chosen = self.tree.chosen
        members = [m for m in before if m in chosen] + [m for m in chosen if m not in before]  # l'ordre choisi la première fois
        self.collection = Collection(
            self.title.text().strip(), author, self.description.toPlainText().strip(), members, self._base.id if self._base is not None and self._base.id else new_id(),
        )
        self.accept()
