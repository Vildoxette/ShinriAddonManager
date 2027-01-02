"""Tâches des packs : exporter, vérifier un pack reçu, l'appliquer, le retirer."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from ..core.bundles import Bundle, is_bundle, read_bundle, write_bundle
from ..core.content import FolderContent
from ..core.errors import OperationCancelled, SamError
from ..core.images import read_image, shrink
from ..core.kept_images import FOLDER as IMAGES, KeptImages
from ..core.pack_engine import Exportable, PackEngine, Review
from ..core.pack_sample import Sampler
from ..core.pack_store import InstalledPack, PackStore
from ..core.packs import SUFFIX, Pack, PackItem, PackWriter, open_pack
from ..core.reporter import CancelToken, Reporter
from ..core.resources import ResourceIndex, build_index
from ..core.safefs import remove_tree
from ..core.share_code import InvalidCodeError, Shared, decode, encode, fits
from ..core.sprite_builder import load_preview
from ..core.workshop_addon import OpenedAddon, open_addon
from ..i18n import tr
from .replace_jobs import Workshop
from .palette import ORIGINAL
from .workers import Job

log = logging.getLogger("sam.gui")

PREVIEW_SIDE = 900


@dataclass
class PackShop:
    """Tout ce dont une tâche de pack a besoin."""

    shop: Workshop
    index: ResourceIndex | None
    work: Path  # dossier temporaire des addons Legacy

    def engine(self, reporter: Reporter, cancel: CancelToken) -> PackEngine:
        shop = self.shop
        pipeline = shop.pipeline(reporter, cancel)
        engine = shop.engine(reporter, cancel)
        index = self.index or build_index(engine.catalog, pipeline.addons_dir().parent)
        quiet = shop.pipeline(Reporter(), cancel)

        def opener(workshop_id: str) -> OpenedAddon:
            return open_addon(quiet, workshop_id, engine.catalog.characters, self.work / str(os.getpid()))

        def downloaded(workshop_id: str) -> bool:
            return quiet.lookup(workshop_id).source is not None

        data = shop.store.data_dir
        return PackEngine(engine, index, PackStore(data), KeptImages(data / IMAGES), opener=opener, downloaded=downloaded)

    def sampler(self) -> Sampler:
        """De quoi montrer le contenu d'un pack reçu, avant de l'installer."""
        return Sampler(lambda cancel: self.engine(Reporter(), cancel))


@dataclass
class ExportList:
    elements: list[Exportable] = field(default_factory=list)
    images: dict[tuple[str, ...], QImage] = field(default_factory=dict)


def exportable_job(packs: PackShop) -> Job:
    """Ce qui peut être mis dans un pack, avec une vignette de chaque image."""

    def job(reporter: Reporter, cancel: CancelToken) -> ExportList:
        found = ExportList(packs.engine(Reporter(), cancel).exportable())
        for element in found.elements:
            if cancel.cancelled:
                break
            if element.picture is not None:
                try:
                    found.images[element.key] = shrink(load_preview(FolderContent(element.picture[0]), element.picture[1], 256), 256)
                except (SamError, OSError, KeyError) as exc:
                    log.info("Aperçu impossible : %s (%s)", element.title, exc)
        return found

    return job


@dataclass
class Export:
    """Un pack à fabriquer."""

    pack: Pack
    elements: list[Exportable]
    path: Path
    previews: list[bytes] = field(default_factory=list)


@dataclass
class Parcel:
    """Un pack prêt à être envoyé."""

    pack: Pack
    file: Path
    previews: list[bytes] = field(default_factory=list)


def export_job(packs: PackShop, exports: list[Export]) -> Job:
    def job(reporter: Reporter, cancel: CancelToken) -> list[Pack]:
        engine = packs.engine(reporter, cancel)
        done = []
        for number, one in enumerate(exports):
            engine.reporter = Part(reporter, number / len(exports), 1 / len(exports), "")
            done.append(engine.export(one.pack, one.elements, one.path, one.previews))
        return done

    return job


def bundle_job(packs: PackShop, exports: list[Export], extra: list[Path], bundle: Bundle, target: Path) -> Job:
    """Fabrique les packs d'une collection, puis les réunit dans un seul fichier avec ceux déjà enregistrés."""

    def job(reporter: Reporter, cancel: CancelToken) -> None:
        export_job(packs, exports)(Part(reporter, 0.0, 0.9, ""), cancel)
        for path in extra:
            open_pack(path)  # mieux vaut découvrir maintenant qu'il est abîmé
        reporter.progress(0.92, tr("Écriture de la collection..."))
        bundle.members = [one.path for one in exports] + extra
        write_bundle(target, bundle)
        reporter.progress(1.0, tr("Terminé"))

    return job


def code_job(packs: PackShop, exports: list[Export], extra: list[Path], shared: Shared) -> Job:
    """Code qui contient ces packs. Rien n'est envoyé nulle part."""

    def job(reporter: Reporter, cancel: CancelToken) -> str:
        for number, one in enumerate(exports):
            cancel.raise_if_cancelled()
            reporter.progress(number / max(1, len(exports)), one.pack.title)
            one.pack.items = [element.make(PackWriter()) for element in one.elements]
            shared.packs.append(one.pack)
        for path in extra:
            pack = open_pack(path).pack
            if not all(fits(item) for item in pack.items):
                raise InvalidCodeError(
                    tr("« {0} » contient des images ou des sons d'un PC : un code ne peut pas les transporter.", pack.title),
                    hint=tr("Retirez ce pack de la collection, ou enregistrez un fichier."),
                )
            shared.packs.append(pack)
        return encode(shared)

    return job


@dataclass
class Arrival:
    """Ce qu'un ami a envoyé : un ou plusieurs packs, et la collection qui les réunit s'il y en a une."""

    received: list["Received"]
    title: str = ""
    author: str = ""
    description: str = ""
    cover: bytes = b""
    collection: tuple[str, str] = ("", "")


def arrival_job(packs: PackShop, source: Path | str) -> Job:
    """Ouvre un fichier (pack ou collection) ou un code. Rien n'est encore installé."""

    def job(_reporter: Reporter, _cancel: CancelToken) -> Arrival:
        folder = packs.work / "recus"
        if isinstance(source, Path):
            if not is_bundle(source):
                return Arrival([Received(source)])
            bundle = read_bundle(source, folder)
            received = [Received(path, tr("Pack {0}", number)) for number, path in enumerate(bundle.members, 1)]
            return Arrival(received, bundle.title, bundle.author, bundle.description, bundle.cover, (bundle.id, bundle.title))
        shared = decode(source)
        remove_tree(folder, ignore_errors=True)
        folder.mkdir(parents=True, exist_ok=True)
        received = []
        for number, pack in enumerate(shared.packs, 1):
            path = folder / f"{number}{SUFFIX}"
            PackWriter().write(pack, path)
            received.append(Received(path, pack.title))
        if not shared.collection:
            return Arrival(received)
        return Arrival(received, shared.title, shared.author, shared.description, b"", (shared.id, shared.title))

    return job


@dataclass
class Received:
    """Un pack reçu : son fichier, et sa fiche s'il vient du Workshop communautaire."""

    path: Path | None
    title: str = ""
    published: str = ""
    version: int = 0
    error: str = ""  # il n'a pas pu être téléchargé ou lu
    review: Review | None = None


def review_job(packs: PackShop, received: list[Received]) -> Job:
    """Vérifie un ou plusieurs packs. S'il y en a plusieurs, un pack illisible n'empêche pas d'ouvrir les autres."""

    def job(reporter: Reporter, cancel: CancelToken) -> list[Received]:
        engine = packs.engine(Reporter(), cancel)
        for number, one in enumerate(received):
            cancel.raise_if_cancelled()
            reporter.progress(number / len(received), tr("Lecture du pack...") if len(received) == 1 else tr("Lecture de « {0} »...", one.title))
            one.review = None
            if one.path is None:
                continue
            try:
                one.review, one.error = engine.review(open_pack(one.path)), ""
                one.title = one.review.pack.title
            except OperationCancelled:
                raise
            except SamError as exc:
                if len(received) == 1:
                    raise
                one.error = exc.message
        return received

    return job


Chosen = tuple[Received, list[PackItem]]


def apply_job(packs: PackShop, chosen: list[Chosen], collection: tuple[str, str] = ("", ""), siblings: Iterable[str] = ()) -> Job:
    """Applique ces packs l'un après l'autre. Chacun réussit entièrement ou ne change rien, et n'empêche pas les suivants.
    ``siblings`` : tous les packs de la collection, même ceux que le joueur n'a pas pris. Résultat : le bilan, en toutes lettres."""
    siblings = list(siblings)

    def job(reporter: Reporter, cancel: CancelToken) -> str:
        done, failed = [], []
        for number, (one, items) in enumerate(chosen):
            assert one.review is not None
            part = reporter if len(chosen) == 1 else Part(reporter, number / len(chosen), 1 / len(chosen), f"{number + 1}/{len(chosen)} · {one.title}")
            try:
                message = packs.engine(part, cancel).apply(
                    one.review.opened, items, published=one.published, version=one.version, collection=collection, siblings=siblings,
                )
                if len(chosen) == 1:
                    return message
                done.append(one.title)
            except OperationCancelled:
                raise
            except SamError as exc:
                if len(chosen) == 1:
                    raise
                log.warning("Pack « %s » non appliqué : %s", one.title, exc)
                reporter.log("warning", tr("« {0} » n'a pas pu être appliqué : {1}", one.title, exc.message))
                failed.append(tr("« {0} » ({1})", one.title, exc.message))
        if not done:
            raise SamError(tr("Aucun pack n'a pu être appliqué : ") + tr(" ; ").join(failed))
        name = tr("Collection « {0} » : ", collection[1]) if collection[1] else ""
        many = "s" if len(done) > 1 else ""
        return tr("{0}{1} pack{2} installé{2}.", name, len(done), many) + (tr(" En échec : {0}.", tr(' ; ').join(failed)) if failed else "")

    return job


def remove_pack_job(packs: PackShop, pack_ids: list[str], title: str = "") -> Job:
    """Retire ces packs, du dernier installé au premier. ``title`` : collection à laquelle ils appartiennent."""

    def job(reporter: Reporter, cancel: CancelToken) -> str:
        message = ""
        for number, pack_id in enumerate(pack_ids):
            message = packs.engine(Part(reporter, number / len(pack_ids), 1 / len(pack_ids), ""), cancel).remove(pack_id)
        return tr("Collection « {0} » retirée : votre configuration précédente est de retour.", title) if title else message

    return job


class Part(Reporter):
    """Progression d'une étape parmi plusieurs."""

    def __init__(self, whole: Reporter, start: float, share: float, name: str) -> None:
        self._whole, self._start, self._share, self._name = whole, start, share, name

    def log(self, level: str, message: str) -> None:
        self._whole.log(level, message)

    def progress(self, fraction: float, message: str = "") -> None:
        self._whole.progress(self._start + self._share * fraction, " : ".join(t for t in (self._name, message) if t))


def installed_packs(data_dir: Path) -> list[InstalledPack]:
    return PackStore(data_dir).installed()


# --------------------------------------------------------------------------- aperçus d'un pack


def encoded(image: QImage, *, limit: int = 1_500_000) -> bytes:
    """Aperçu léger : JPG, sur le fond sombre du logiciel si l'image est transparente."""
    image = shrink(image, PREVIEW_SIDE)
    opaque = QImage(image.size(), QImage.Format.Format_RGB32)
    opaque.fill(QColor(ORIGINAL["panel"]))
    painter = QPainter(opaque)
    painter.drawImage(0, 0, image)
    painter.end()
    for quality in (88, 75, 60, 40):
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        opaque.save(buffer, "JPG", quality)
        if data.size() <= limit:
            break
    return bytes(data.data())


def cover(images: list[QImage], width: int = 900, height: int = 506) -> QImage | None:
    """Couverture d'un pack : jusqu'à quatre de ses images, côte à côte entre des traits en biais."""
    images = [image for image in images if not image.isNull()][:4]
    if not images:
        return None
    out = QImage(width, height, QImage.Format.Format_RGB32)
    out.fill(QColor(ORIGINAL["panel"]))
    painter = QPainter(out)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    share = width / len(images)
    for number, image in enumerate(images):
        area = QRectF(number * share, 0, share, height)
        painter.save()
        painter.setClipRect(area)
        zoom = max(share / image.width(), height / image.height()) if image.height() < 1.5 * image.width() else share * 1.15 / image.width()
        w, h = image.width() * zoom, image.height() * zoom
        painter.drawImage(QRectF(area.center().x() - w / 2, max(0.0, (height - h) / 2) if h < height else 0.03 * height, w, h), image)
        painter.restore()
        if number:
            painter.fillRect(QRectF(area.left() - 2, 0, 4, height), QColor(ORIGINAL["accent"]))
    painter.end()
    return out


def preview_from_file(path: Path) -> bytes:
    """Aperçu choisi par l'auteur. Lève SamError ou OSError."""
    return encoded(read_image(path.read_bytes()))


