"""Créer un pack à partir de ses modifications, et vérifier un pack reçu avant de l'appliquer."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Collection as Collection_, Iterable

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLineEdit, QPlainTextEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ..core.bundles import Bundle
from ..core.community import MAX_MEMBERS, Collection
from ..core.errors import SamError
from ..core.pack_engine import Exportable, Review, ReviewItem
from ..core.pack_sample import kinds_of
from ..core.packs import MAX_AUTHOR, MAX_TITLE, MODEL, RESOURCE, SPRITE, SUFFIX, Dependency, Pack, PackItem, new_id, open_pack
from ..core.priority import join_names
from ..core.resources import kind_of
from ..core.safefs import remove_tree
from ..core.share_code import Shared
from ..i18n import counted, listed, tr
from .context import AppContext
from .links import open_workshop_pages
from .pack_jobs import (
    Export, ExportList, PackShop, Parcel, Received, bundle_job, code_job, cover, encoded, export_job, exportable_job, preview_from_file,
)
from .pack_preview import PackPreview
from .pictures import NEUTRAL, fill_pane
from .replace_widgets import JobBar
from .resource_list import icon_of
from .theme import COLORS, picture_icon, set_property
from .widgets import Banner, Segments, Thumb, clear_layout, hint_label, make_button, section_label, set_tip, text_label
from .workers import Job, LatestTask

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

    @property
    def current(self) -> object:
        """Valeur de la ligne choisie. None : aucune, ou le nom d'un groupe."""
        item = self.currentItem()
        return item.data(0, _ITEM) if item is not None else None

    def values(self) -> list:
        """Éléments que l'on peut regarder, dans l'ordre de la liste."""
        return [item.data(0, _ITEM) for item in self._items() if not item.isDisabled()]

    def go(self, value: object) -> None:
        for item in self._items():
            if item.data(0, _ITEM) is value:
                self.setCurrentItem(item)
                self.scrollToItem(item)

    def picture(self, value: object, image: QImage) -> None:
        """Remplace l'icône de cet élément par sa vignette."""
        self.blockSignals(True)
        for item in self._items():
            if item.data(0, _ITEM) is value:
                item.setIcon(0, _framed(image))
        self.blockSignals(False)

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
    """Vignette au centre d'un carré : les titres restent alignés, quelle que soit la forme de l'image. Le fond est neutre : une
    icône noire s'y voit aussi bien qu'une blanche."""
    side, edge = 92, 4
    square = QPixmap(side, side)
    square.fill(Qt.GlobalColor.transparent)
    room = side - 2 * edge
    small = image.scaled(room, room, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    painter = QPainter(square)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    fill_pane(painter, QRectF(0, 0, side, side), NEUTRAL, 10)
    painter.drawImage((side - small.width()) // 2, (side - small.height()) // 2, small)
    painter.end()
    return QIcon(square)


def file_name(title: str) -> str:
    """Nom de fichier accepté par Windows."""
    return (re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", title).strip(" .") or tr("Mon pack"))[:80] + SUFFIX


class ExportDialog(QDialog):
    """Partager ses modifications, en un seul pack ou en collection. ``saved`` : fichier enregistré ; ``code`` : code à donner ;
    ou bien ``parcels`` (et ``collection``) : à publier dans le Workshop communautaire."""

    def __init__(
        self, ctx: AppContext, packs: PackShop, *, publishing: bool = False, can_publish: bool = False, pack: Pack | None = None,
        only: Collection_[tuple] | None = None, collecting: bool = False, waiting: int = 0, parent: QWidget | None = None,
    ) -> None:
        """``publishing`` : seulement publier. ``can_publish`` : au choix, un fichier, un code ou le Workshop communautaire.
        ``pack`` : publication à mettre à jour. ``only`` : éléments cochés au départ. ``collecting`` : partir d'une collection.
        ``waiting`` : modifications en attente, que l'on ne peut pas partager avant de les appliquer."""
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
        self.code = ""
        self.files: list[tuple[Path, Pack]] = []  # packs enregistrés, ajoutés à la collection
        self._reader = LatestTask(ctx, self)
        self._reader.done.connect(self._on_found)
        self._reader.failed.connect(lambda text: self.banner.show_message("err", text))
        name = (
            tr("Mettre à jour ma publication") if pack is not None else tr("Publier dans le Workshop communautaire") if publishing
            else tr("Créer une collection") if collecting else tr("Partager mes modifications")
        )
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
        self.way_box = QWidget()
        way = QVBoxLayout(self.way_box)
        way.setContentsMargins(0, 0, 0, 0)
        way.setSpacing(6)
        way.addWidget(section_label(tr("Sous quelle forme ?")))
        self.way = Segments([tr("Un seul pack"), tr("Une collection")], [tr("Partager ce que vous cochez ci-dessous"), tr("Réunir plusieurs packs, les vôtres et ceux de vos amis")])
        self.way.changed.connect(lambda _index: self._refresh())
        line = QHBoxLayout()
        line.addWidget(self.way)
        line.addStretch(1)
        way.addLayout(line)
        self.way_note = hint_label("")
        way.addWidget(self.way_note)
        self.way_box.setVisible(pack is None)
        if collecting:
            self.way.mark(1)
        left.addWidget(self.way_box)
        left.addWidget(section_label(tr("Que voulez-vous partager ?")))
        self.tree = CheckTree()
        left.addWidget(self.tree, 1)
        self.waiting = text_label(
            counted(
                waiting, "1 modification en attente n'est pas dans cette liste : appliquez-la d'abord.",
                "{0} modifications en attente ne sont pas dans cette liste : appliquez-les d'abord.",
            ), "warning",
        )
        self.waiting.setVisible(bool(waiting))
        left.addWidget(self.waiting)
        links = QHBoxLayout()
        every = make_button(tr("Tout cocher"), "link", tooltip=tr("Partager toutes vos modifications"))
        none = make_button(tr("Tout décocher"), "link", tooltip=tr("Repartir de zéro, pour ne cocher que ce que vous voulez"))
        every.clicked.connect(lambda: self.tree.check(lambda _v: True))
        none.clicked.connect(lambda: self.tree.check(lambda _v: False))
        self.add_files = make_button(tr("Ajouter des packs enregistrés"), "small", tooltip=tr("Vos fichiers .shinripack, ou ceux de vos amis"))
        self.add_files.clicked.connect(self._choose_packs)
        links.addWidget(every)
        links.addWidget(none)
        links.addStretch(1)
        links.addWidget(self.add_files)
        left.addLayout(links)
        self.files_box = QWidget()
        self._files = QVBoxLayout(self.files_box)
        self._files.setContentsMargins(0, 0, 0, 0)
        self._files.setSpacing(3)
        left.addWidget(self.files_box)
        body.addLayout(left, 3)
        right = QVBoxLayout()
        right.setSpacing(8)
        right.addWidget(section_label(tr("Titre")))
        self.title = QLineEdit(pack.title if pack else "")
        set_tip(self.title, tr("Le nom sous lequel vos amis verront ce pack"))
        self.title.setMaxLength(MAX_TITLE)
        self.title.setPlaceholderText(tr("Yuma à la place de Chihiro"))
        right.addWidget(self.title)
        right.addWidget(section_label(tr("Votre pseudo")))
        self.author = QLineEdit(pack.author if pack else ctx.settings.author_name)
        set_tip(self.author, tr("Votre pseudo, affiché avec le pack"))
        self.author.setMaxLength(MAX_AUTHOR)
        right.addWidget(self.author)
        right.addWidget(section_label(tr("Description")))
        self.description = QPlainTextEdit(pack.description if pack else "")
        set_tip(self.description, tr("Quelques mots pour dire ce que change ce pack"))
        self.description.setPlaceholderText(tr("Ce que change votre pack, d'où viennent les images…"))
        self.description.setFixedHeight(110)
        self.description.setTabChangesFocus(True)
        right.addWidget(self.description)
        right.addWidget(section_label(tr("Aperçus")))
        self._pictures = QHBoxLayout()
        self._pictures.setSpacing(8)
        right.addLayout(self._pictures)
        self.pick = make_button(tr("Choisir mes images"), "small", tooltip=tr("Jusqu'à {0} captures d'écran ou images", PREVIEWS))
        right.addWidget(self.pick, 0, Qt.AlignmentFlag.AlignLeft)
        right.addWidget(hint_label(
            tr(
                "Les fichiers des addons du Workshop ne sont pas recopiés : le pack retient leur lien, et vos amis s'y abonnent. Ne mettez "
                "dans un pack que des images et des sons que vous avez le droit de partager."
            )
        ))
        self.promise = QCheckBox(tr("J'ai le droit de partager ces images et ces sons"))
        set_tip(self.promise, tr("Les packs signalés peuvent être retirés, et leur auteur banni."))
        self.promise.toggled.connect(lambda _on: self._refresh())
        right.addWidget(self.promise)
        right.addStretch(1)
        body.addLayout(right, 2)
        root.addLayout(body, 1)
        self.bar = JobBar(ctx)
        root.addWidget(self.bar)
        foot = QHBoxLayout()
        self.count = hint_label(tr("Lecture de vos modifications…"))
        foot.addWidget(self.count, 1)
        cancel = make_button(tr("Annuler"), tooltip=tr("Fermer sans rien changer"))
        self.ok = make_button(tr("Enregistrer un fichier"), tooltip=tr("Créer un fichier .shinripack, à envoyer comme vous voulez"))
        self.ok.setVisible(not publishing)
        self.copy = make_button(tr("Créer un code"), tooltip=tr("Un texte à coller dans un message : rien à envoyer, rien à héberger"))
        self.copy.setVisible(not publishing)
        self.publish = make_button(tr("Publier dans le Workshop"), "primary", tooltip=tr("Mettre ce pack dans le Workshop communautaire, pour tous les joueurs"))
        for button in (self.ok, self.copy, self.publish):
            button.setEnabled(False)
        foot.addWidget(cancel)
        foot.addWidget(self.copy)
        foot.addWidget(self.ok)
        foot.addWidget(self.publish)
        root.addLayout(foot)
        for button in (cancel, self.ok, self.copy, self.publish, self.pick, self.add_files, every, none):
            button.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.ok.clicked.connect(self._save)
        self.copy.clicked.connect(self._make_code)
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
            self.banner.show_message("info", tr("Vous n'avez encore rien remplacé : faites d'abord une modification, puis revenez ici."))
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
        return self._base is None and self.way.current == 1

    def _refresh(self) -> None:
        chosen: list[Exportable] = self.tree.chosen
        groups, collecting = self._groups(), self._collecting
        members = len(groups) + len(self.files)
        ready = members >= 2 if collecting else bool(chosen)
        lacking = [text for text, here in (
            (tr("un titre"), len(self.title.text().strip()) >= 3), (tr("votre pseudo"), bool(self.author.text().strip())),
            (tr("la case « J'ai le droit de partager »"), self.promise.isChecked()),
        ) if not here]
        count = (
            tr("{0} pack{1} dans la collection", members, "s" if members > 1 else "") if collecting
            else tr("{0} élément{1} à partager", len(chosen), "s" if len(chosen) > 1 else "")
        )
        self.count.setText(count + (
            tr("\nPour publier, il manque : {0}", ', '.join(lacking)) if self._can_publish and ready and lacking else ""
        ))
        names = [*groups, *(pack.title for _path, pack in self.files)]
        self.way_note.setText(
            tr("Tout ce que vous avez coché, dans un seul pack.") if not collecting
            else tr("{0} packs ({1}), que chacun peut installer séparément ou d'un coup.", members, join_names(names, limit=3)) if members >= 2
            else tr("Un pack par personnage et par catégorie. Il en faut au moins deux : cochez autre chose, ou ajoutez des packs enregistrés.")
        )
        self.add_files.setVisible(collecting)
        self.files_box.setVisible(collecting and bool(self.files))
        self.ok.setEnabled(ready and bool(self.title.text().strip()))
        self.copy.setEnabled(self.ok.isEnabled())
        self.publish.setEnabled(ready and not lacking and not (collecting and self.files))
        set_tip(
            self.publish,
            tr("Les packs enregistrés se publient séparément : retirez-les de cette collection, ou publiez-les d'abord") if collecting and self.files
            else tr("Mettre ce pack dans le Workshop communautaire, pour tous les joueurs"),
        )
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
            self._pictures.addWidget(hint_label(tr("Aucune image : vous pouvez en choisir.")))
        self._pictures.addStretch(1)

    def _choose_pictures(self) -> None:
        names, _kind = QFileDialog.getOpenFileNames(self, tr("Aperçus du pack"), "", tr("Images (*.png *.jpg *.jpeg *.webp *.bmp)"))
        self.set_pictures([Path(name) for name in names])

    def set_pictures(self, paths: list[Path]) -> None:
        if not paths:
            return
        try:
            self._covers = [preview_from_file(path) for path in paths[:PREVIEWS]]
        except (SamError, OSError) as exc:
            self.banner.show_message("err", tr("Une image n'a pas pu être lue : {0}", exc))
            return
        self._own_covers = True
        self._show_covers()

    def _ask_path(self) -> str:
        """Boîte de dialogue (remplacée dans les tests)."""
        start = str(Path.home() / tr("Documents") / file_name(self.title.text()))
        return QFileDialog.getSaveFileName(self, tr("Enregistrer le pack"), start, tr("Pack Shinri Addon Manager (*{0})", SUFFIX))[0]

    def _ask_packs(self) -> list[str]:
        """Boîte de dialogue (remplacée dans les tests)."""
        return QFileDialog.getOpenFileNames(self, tr("Ajouter des packs"), "", tr("Pack Shinri Addon Manager (*{0})", SUFFIX))[0]

    def _choose_packs(self) -> None:
        self.add_packs([Path(name) for name in self._ask_packs()])

    def add_packs(self, paths: list[Path]) -> None:
        """Ajoute à la collection des packs déjà enregistrés."""
        self.banner.hide()
        known = {pack.id for _path, pack in self.files}
        for path in paths:
            try:
                pack = open_pack(path).pack
            except SamError as exc:
                self.banner.show_message("err", tr("« {0} » : {1}", path.name, exc.message))
                continue
            if pack.id not in known:
                known.add(pack.id)
                self.files.append((path, pack))
        self._show_files()

    def _show_files(self) -> None:
        clear_layout(self._files)
        for number, (path, pack) in enumerate(self.files):
            host = QWidget()
            row = QHBoxLayout(host)
            row.setContentsMargins(0, 0, 0, 0)
            label = text_label(pack.title)
            label.setToolTip(str(path))
            row.addWidget(label, 1)
            drop = make_button(tr("Retirer"), "link", tooltip=tr("Ne pas mettre ce pack dans la collection"))
            drop.setAutoDefault(False)
            drop.clicked.connect(lambda _on=False, number=number: self._drop_file(number))
            row.addWidget(drop)
            self._files.addWidget(host)
        self._refresh()

    def _drop_file(self, number: int) -> None:
        del self.files[number]
        self._show_files()

    def _pack(self, title: str, pack_id: str = "") -> Pack:
        return Pack(title[:MAX_TITLE], self.author.text().strip(), self.description.toPlainText().strip(), id=pack_id or new_id())

    def _exports(self, folder: Path) -> list[Export]:
        """Le pack, ou ceux de la collection : un par personnage et par catégorie."""
        title = self.title.text().strip()
        if not self._collecting:
            pack = self._pack(title, self._base.id if self._base is not None else "")
            return [Export(pack, self.tree.chosen, folder / f"{pack.id}{SUFFIX}", self._covers)]
        found = []
        for group, elements in self._groups().items():
            pack = self._pack(tr("{0} : {1}", title[:max(MAX_TITLE - len(group) - 3, 20)], group))
            found.append(Export(pack, elements, folder / f"{pack.id}{SUFFIX}", self._cover_of(elements)))
        return found

    def _run(self, job: Job, finish: Callable[[Any], None]) -> None:
        self._ctx.remember(author_name=self.author.text().strip())
        for button in (self.ok, self.copy, self.publish):
            button.setEnabled(False)

        def failed(message: str, _cancelled: bool) -> None:
            self._refresh()
            self.banner.show_message("err", message)

        def done(result: Any) -> None:
            finish(result)
            self.accept()

        self.bar.run(job, done, failed)

    def _workshop(self, name: str) -> Path:
        folder = self._packs.work / name
        remove_tree(folder, ignore_errors=True)
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def _save(self) -> None:
        name = self._ask_path()
        if not name:
            return
        target = Path(name if name.lower().endswith(SUFFIX) else name + SUFFIX)

        def finish(_result: object) -> None:
            self.saved = target

        if self._collecting:
            exports = self._exports(self._workshop("collection"))
            bundle = Bundle(
                self.title.text().strip(), self.author.text().strip(), self.description.toPlainText().strip(), new_id(),
                cover=self._covers[0] if self._covers else b"",
            )
            self._run(bundle_job(self._packs, exports, [path for path, _pack in self.files], bundle, target), finish)
        else:
            (one,) = self._exports(target.parent)
            self._run(export_job(self._packs, [replace(one, path=target)]), finish)

    def _make_code(self) -> None:
        """Un code ne contient que des références au Workshop de Steam : ni image, ni son du PC."""
        own = [element for element in self.tree.chosen if element.own]
        if own:
            names = join_names([e.title for e in own], limit=3)
            many = len(own) > 1
            self.banner.show_message(
                "warn",
                tr(
                    "Ces éléments viennent de votre PC ({0}) : un code est trop petit pour les transporter. Décochez-les, ou enregistrez plutôt "
                    "un fichier.",
                    names,
                ) if many else
                tr(
                    "Cet élément vient de votre PC ({0}) : un code est trop petit pour le transporter. Décochez-le, ou enregistrez plutôt un "
                    "fichier.",
                    names,
                ),
                tr("Les décocher") if many else tr("Le décocher"), self._uncheck_own,
            )
            return
        self.banner.hide()
        shared = Shared(
            self.title.text().strip(), self.author.text().strip(), self.description.toPlainText().strip(), collection=self._collecting,
        )

        def finish(code: str) -> None:
            self.code = code

        self._run(code_job(self._packs, self._exports(self._packs.work), [path for path, _pack in self.files], shared), finish)

    def _uncheck_own(self) -> None:
        chosen = {e.key for e in self.tree.chosen if not e.own}
        self.tree.check(lambda element: element.key in chosen)
        self.banner.hide()

    def _prepare(self) -> None:
        """Fabrique le pack, ou ceux de la collection, avant de les envoyer."""
        exports, collection = self._exports(self._workshop("publication")), None
        if self._collecting:
            collection = Collection(
                self.title.text().strip(), self.author.text().strip(), self.description.toPlainText().strip(), [e.pack.id for e in exports], new_id(),
            )

        def finish(_result: object) -> None:
            self.parcels = [Parcel(e.pack, e.path, list(e.previews)) for e in exports]
            self.collection, self.covers = collection, list(self._covers)

        self._run(export_job(self._packs, exports), finish)


@dataclass(frozen=True)
class Heading:
    """En-tête de la fenêtre, quand plusieurs packs arrivent ensemble."""

    title: str
    author: str = ""
    description: str = ""
    cover: QImage | None = None


_BRIEF = 240  # caractères d'une description, au-dessus de la liste


class ReviewDialog(QDialog):
    """Contenu d'un pack reçu, ou de tous ceux d'une collection : chaque élément se regarde et s'écoute, avant et après.
    ``selection`` : ce qu'il faut appliquer, une fois la fenêtre validée."""

    recheck = Signal()

    def __init__(
        self, ctx: AppContext, packs: PackShop, received: list[Received], heading: Heading | None = None, parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.received, self._heading = received, heading
        self.setWindowTitle(tr("Contenu de la collection") if heading is not None else tr("Contenu du pack"))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        host = parent.window().size() if parent is not None else QSize(1160, 800)
        self.resize(max(960, round(host.width() * 0.92)), max(520, round(host.height() * 0.94)))
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 14)
        root.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(16)
        self.cover = Thumb(160, 90)
        head.addWidget(self.cover, 0, Qt.AlignmentFlag.AlignTop)
        names = QVBoxLayout()
        names.setSpacing(2)
        self.title = text_label("", "title")
        self.author = hint_label("")
        self.description = text_label("")
        self.changes = text_label("", "headline")
        for label in (self.title, self.author, self.description, self.changes):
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
        body = QHBoxLayout()
        body.setSpacing(16)
        choose = QVBoxLayout()
        choose.setSpacing(6)
        choose.addWidget(section_label(tr("Que voulez-vous appliquer ?")))
        self.tree = CheckTree()
        self.tree.setIconSize(QSize(46, 46))
        self.tree.setMinimumWidth(280)
        choose.addWidget(self.tree, 1)
        body.addLayout(choose, 4)
        look = QVBoxLayout()
        look.setSpacing(6)
        look.addWidget(section_label(tr("Aperçu : rien n'est encore installé")))
        self.preview = PackPreview(ctx, packs.sampler())
        look.addWidget(self.preview, 1)
        body.addLayout(look, 7)
        root.addLayout(body, 1)
        foot = QHBoxLayout()
        self.count = hint_label("")
        foot.addWidget(self.count, 1)
        cancel = make_button(tr("Annuler"), tooltip=tr("Fermer sans rien changer"))
        self.ok = make_button(tr("Appliquer les changements"), "primary", tooltip=tr("Mettre en place tout ce qui est coché. Vous pourrez le retirer ensuite."))
        foot.addWidget(cancel)
        foot.addWidget(self.ok)
        root.addLayout(foot)
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.ok.clicked.connect(self.accept)
        self.tree.changed.connect(self._refresh)
        self.tree.currentItemChanged.connect(lambda _now, _before: self._show_current())
        self.preview.stepped.connect(self.step)
        self.preview.thumbed.connect(self._on_thumb)
        self.show_received(received)

    # ------------------------------------------------------------------ regarder

    def step(self, by: int) -> None:
        """Élément suivant (1) ou précédent (−1)."""
        values = self.tree.values()
        index = next((n for n, value in enumerate(values) if value is self.tree.current), -1) + by
        if 0 <= index < len(values):
            self.tree.go(values[index])

    def _show_current(self) -> None:
        value, values = self.tree.current, self.tree.values()
        rank = next((n for n, one in enumerate(values) if one is value), None)
        if rank is None:
            if value is None and values and self.preview.drawn is not None:
                return  # le nom d'un groupe : ce qu'on regardait reste affiché
            self.preview.show_nothing(tr("Choisissez un élément dans la liste pour le voir ou l'écouter."))
            return
        ahead = [(id(one), (one[0].review.opened, one[1].item)) for one in values[rank : rank + 2]]
        item: ReviewItem = value[1]
        self.preview.show_element(id(value), tr("{0} : {1}", item.group, item.title), (rank + 1, len(values)), ahead)

    def _on_thumb(self, key: object, image: QImage) -> None:
        for value in self.tree.values():
            if id(value) == key:
                self.tree.picture(value, image)

    # ------------------------------------------------------------------ contenu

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
                here = one.review.installed
                refused = item.refused and item.ready and here is not None and one.version > here.version
                note = self._note(item) + (tr(" · déjà fourni par « {0} »", rival) if rival else "")
                note += tr(" · vous ne l'aviez pas gardé") if refused else ""
                checked = not item.note and not rival and not refused
                rows.append((group, item.title, note, _icon(item.item.kind, item.item.path), (one, item), checked, item.ready))
        self.tree.fill(rows)
        values = self.tree.values()
        self.preview.set_elements({id(value): (value[0].review.opened, value[1].item) for value in values})
        if values:
            self.tree.go(values[0])
        else:
            self._show_current()

    def _show_heading(self, reviews: list[Review]) -> None:
        total = sum(len(review.items) for review in reviews)
        elements = tr("{0} élément{1}", total, 's' if total > 1 else '')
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
            elements = tr("{0} packs, {1}", len(reviews), elements)
        self.title.setText(heading.title)
        self.author.setText(f"{tr('Par {0} · ', heading.author) if heading.author else ''}{elements}")
        brief = " ".join(heading.description.split())
        self.description.setText(brief if len(brief) <= _BRIEF else brief[:_BRIEF].rstrip() + "…")
        set_tip(self.description, heading.description[:1500])
        self.description.setVisible(bool(brief))
        kinds = kinds_of(item.item for review in reviews for item in review.items)
        self.changes.setText(tr("Ce qui change : {0}", " · ".join(tr("{0} ({1})", name, count) for name, count in kinds.items())))
        self.changes.setVisible(bool(kinds))
        shown = heading.cover is not None and not heading.cover.isNull()
        self.cover.show_image(heading.cover if shown else None)
        self.cover.setVisible(shown)

    def _show_state(self, reviews: list[Review]) -> None:
        lines, tone = [], "info"
        broken = [one for one in self.received if one.error]
        if broken:
            tone = "warn"
            names = join_names([o.title for o in broken], limit=4)
            lines.append(tr("Ce pack est indisponible : {0}.", names) if len(broken) == 1 else tr("Ces packs sont indisponibles : {0}.", names))
        conflicts = sum(bool(item.current) for review in reviews for item in review.items)
        if conflicts:
            tone = "warn"
            some = tr("l'un de vos réglages actuels") if conflicts == 1 else tr("{0} de vos réglages actuels", conflicts)
            lines.append(
                tr("Cette collection remplacera {0}. Vous pourrez les retrouver en retirant la collection.", some) if self._heading is not None
                else tr("Ce pack remplacera {0}. Vous pourrez les retrouver en retirant le pack.", some)
            )
        here = [review for review in reviews if review.installed is not None]
        if here and self._heading is None:
            lines.append(tr("Ce pack est déjà installé. L'appliquer à nouveau remplacera la version en place."))
        elif here:
            lines.append(counted(
                len(here), "1 de ces packs est déjà en place : la version de la collection le remplacera.",
                "{0} de ces packs sont déjà en place : la version de la collection les remplacera.",
            ))
        if lines:
            self.banner.show_message(tone, "\n".join(lines))
        else:
            self.banner.hide()

    @staticmethod
    def _note(item: ReviewItem) -> str:
        if item.problem:
            return tr("Impossible : {0}", item.problem)
        if item.missing:
            return tr("Il manque l'addon ") + listed([tr("« {0} »", d.title) for d in item.missing])
        source = item.item.source
        where = tr("« {0} » (Workshop)", source.label) if source.workshop_id else tr("« {0} »", source.label)
        if item.current:
            what = tr("Remplace votre réglage {0} par {1}", item.current, where)
        elif item.placed:
            what = tr("Déjà en place avec ce pack : {0}", where)
        else:
            what = where if item.note else tr("Remplace l'original par {0}", where)
        return " · ".join(t for t in (what, item.note) if t)

    def _show_needs(self, missing: list[Dependency]) -> None:
        clear_layout(self._needs)
        self.needs.setVisible(bool(missing))
        if not missing:
            return
        many = len(missing) > 1
        self._needs.addWidget(text_label(
            tr("⚠  Ces addons du Workshop manquent. Abonnez-vous sur Steam, attendez la fin du téléchargement, puis vérifiez à nouveau.") if many
            else tr("⚠  Cet addon du Workshop manque. Abonnez-vous sur Steam, attendez la fin du téléchargement, puis vérifiez à nouveau."), "warning",
        ))
        for need in missing[:6]:
            host = QWidget()
            row = QHBoxLayout(host)
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(text_label(need.title, "headline"), 1)
            page = make_button(tr("Page Workshop"), "small", tooltip=tr("Ouvrir la page Steam de cet addon, pour vous y abonner"))
            page.setAutoDefault(False)
            page.clicked.connect(lambda _on=False, wid=need.id: open_workshop_pages([wid]))
            row.addWidget(page)
            self._needs.addWidget(host)
        foot = QWidget()
        row = QHBoxLayout(foot)
        row.setContentsMargins(0, 0, 0, 0)
        if many:
            every = make_button(tr("Ouvrir les {0} pages", len(missing)), "small", tooltip=tr("Ouvrir la page Steam de chaque addon manquant, pour vous y abonner"))
            every.setAutoDefault(False)
            every.clicked.connect(lambda: open_workshop_pages([need.id for need in missing]))
            row.addWidget(every)
        again = make_button(tr("Vérifier à nouveau"), "accent", tooltip=tr("À cliquer une fois que Steam a téléchargé les addons manquants"))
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
        self.count.setText(tr("{0} élément{1} à appliquer", count, 's' if count > 1 else ''))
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
        self.setWindowTitle(tr("Modifier la collection") if base is not None and base.id else tr("Créer une collection"))
        self.resize(760, 640)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(10)
        root.addWidget(text_label(self.windowTitle(), "page"))
        root.addWidget(hint_label(
            tr(
                "Une collection réunit des packs déjà publiés, les vôtres et ceux des autres : on peut tout installer d'un coup. Pour ajouter le "
                "pack de quelqu'un d'autre, ouvrez sa fiche et cliquez sur « Ajouter à une collection »."
            )
        ))
        form = QHBoxLayout()
        form.setSpacing(12)
        for title, name, value, most, share, tip in (
            (tr("Titre"), "title", base.title if base else "", MAX_TITLE, 3, tr("Le nom sous lequel les joueurs verront cette collection")),
            (tr("Votre pseudo"), "author", base.author if base and base.author else ctx.settings.author_name, MAX_AUTHOR, 2,
             tr("Votre pseudo, affiché avec la collection")),
        ):
            column = QVBoxLayout()
            column.setSpacing(4)
            column.addWidget(section_label(title))
            edit = QLineEdit(value)
            edit.setMaxLength(most)
            edit.textChanged.connect(lambda _t: self._refresh())
            set_tip(edit, tip)
            setattr(self, name, edit)
            column.addWidget(edit)
            form.addLayout(column, share)
        root.addLayout(form)
        root.addWidget(section_label(tr("Description")))
        self.description = QPlainTextEdit(base.description if base else "")
        set_tip(self.description, tr("Quelques mots pour dire ce que réunit cette collection"))
        self.description.setFixedHeight(74)
        self.description.setTabChangesFocus(True)
        root.addWidget(self.description)
        root.addWidget(section_label(tr("Packs de la collection")))
        self.tree = CheckTree()
        root.addWidget(self.tree, 1)
        foot = QHBoxLayout()
        self.count = hint_label("")
        foot.addWidget(self.count, 1)
        cancel = make_button(tr("Annuler"), tooltip=tr("Fermer sans rien changer"))
        self.ok = make_button(
            tr("Enregistrer") if base is not None and base.id else tr("Publier la collection"), "primary",
            tooltip=tr("Mettre cette collection dans le Workshop communautaire, pour tous les joueurs"),
        )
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
                    icon = QIcon(picture_icon("addons", COLORS["dim"], 22))
                    rows.append((group, title, tr("Par {0}", author) if author else "", icon, pack_id, pack_id in wanted, True))
        self.tree.fill(rows)

    def _refresh(self) -> None:
        count = len(self.tree.chosen)
        self.count.setText(tr("{0} pack{1}", count, 's' if count > 1 else '') + (tr(" : il en faut au moins deux") if count < 2 else ""))
        self.ok.setEnabled(2 <= count <= MAX_MEMBERS and len(self.title.text().strip()) >= 3 and bool(self.author.text().strip()))

    def _on_ok(self) -> None:
        author = self.author.text().strip()
        self._ctx.remember(author_name=author)
        before = self._base.members if self._base is not None else []
        chosen = self.tree.chosen
        members = [m for m in before if m in chosen] + [m for m in chosen if m not in before]  # l'ordre choisi la première fois
        self.collection = Collection(
            self.title.text().strip(), author, self.description.toPlainText().strip(), members,
            self._base.id if self._base is not None and self._base.id else new_id(),
        )
        self.accept()
