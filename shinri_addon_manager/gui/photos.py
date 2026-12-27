"""Images à détourer : lecture, et suppression automatique du fond. La fenêtre de vérification est dans ``cutout_dialog``."""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from functools import cached_property
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING, Iterable, Iterator

from PySide6.QtGui import QImage

from ..core.errors import SamError
from ..core.images import has_transparency, read_image, to_png
from ..core.replacements import Origin
from ..core.reporter import CancelToken, Reporter
from ..core.retouch import Stroke, retouched
from ..core.sprite_builder import SpriteSource
from ..i18n import tr
from .workers import Job

if TYPE_CHECKING:  # numpy n'est chargé qu'à la première image
    from ..core.cutout import Backdrop, Cutter, Silhouette
    from ..core.segmenter import Segmenter

log = logging.getLogger("sam.gui")

MAX_FILE = 64 * 1024 * 1024
LEAST_VISIBLE = 0.004  # en dessous, rien ne se détachait du fond


@dataclass(eq=False)
class Photo:
    """Image dont on peut retirer le fond : un fichier du PC, ou l'image d'un pack. Son contenu n'est jamais modifié : la
    version sans fond est une copie, que l'on peut abandonner à tout moment."""

    name: str
    path: str
    data: bytes
    backdrop: "Backdrop | None" = None  # None : pas encore examinée
    cut: bytes = b""  # version sans fond
    keep: bool = False  # le joueur préfère garder le fond
    strength: int = 0
    flips: tuple[tuple[int, int], ...] = ()
    strokes: tuple[Stroke, ...] = ()  # retouches au pinceau
    doubtful: int = 0
    error: str = ""
    cutter: "Cutter | None" = None  # gardé un instant, pour la fenêtre « avant / après »
    template: SpriteSource | None = None  # image d'un pack : provenance et rôle à conserver

    @classmethod
    def of(cls, name: str, source: SpriteSource, raw: bytes = b"", *, composed: bool = False) -> "Photo":
        """Image d'un pack, ou déjà en place. ``raw`` : la même avec son fond, s'il a déjà été supprimé.
        ``composed`` : son auteur l'a cadrée pour le jeu."""
        data = source.read()
        if data[:4] == b"VTF\0":
            data = to_png(read_image(data), quick=True)
        template = replace(source, data=b"", relief=None, composed=composed or source.composed)
        return cls(name, source.origin.detail, raw or data, cut=data if raw else b"", template=template)

    @cached_property
    def mark(self) -> str:
        return sha256(self.data).hexdigest()

    @property
    def removed(self) -> bool:
        return bool(self.cut) and not self.keep

    @property
    def removable(self) -> bool:
        return self.backdrop is not None and self.backdrop.removable

    def source(self) -> SpriteSource:
        """Ce qui sera converti pour le jeu."""
        data = self.cut if self.removed else self.data
        if self.template is not None:
            return replace(self.template, data=data)
        return SpriteSource(data, Origin(self.name, detail=self.path))

    @property
    def note(self) -> str:
        """Pourquoi le fond n'a pas été supprimé."""
        kept = self.backdrop is not None and self.backdrop.kind == "detailed" and not self.backdrop.guided
        return tr("Aucun personnage ne se détache de ce fond : il est conservé") if kept else ""


def read_photo(path: Path) -> Photo:
    """Lit un fichier du joueur. Lève OSError."""
    if path.stat().st_size > MAX_FILE:
        raise OSError(0, tr("fichier trop volumineux"))
    return Photo(path.name, str(path), path.read_bytes())


def examine_job(photos: Iterable[Photo], remove: bool, segmenter: "Segmenter") -> Job:
    """Reconnaît le fond de chaque image et, si ``remove``, prépare sa version sans fond."""
    photos = list(photos)

    def job(reporter: Reporter, cancel: CancelToken) -> list[Photo]:
        def tell(photo: Photo) -> None:
            reporter.item("", "examined", "", {"photo": photo})

        images: list[tuple[Photo, QImage]] = []
        for photo in photos:
            try:
                image = read_image(photo.data)
                if remove and not has_transparency(image):
                    images.append((photo, image))
                    continue
                examine(photo, image, False)  # déjà détourée, ou fond à garder : c'est immédiat
            except SamError as exc:
                photo.error = exc.message
            tell(photo)
        reporter.progress(0, tr("Recherche des personnages..."))
        silhouettes = segmenter.run([(photo.mark, image) for photo, image in images], cancel)
        for index, ((photo, image), silhouette) in enumerate(zip(images, _padded(silhouettes))):
            if cancel.cancelled:
                break
            reporter.progress(index / len(images), tr("Suppression du fond de « {0} »", photo.name))
            cutter = examine(photo, image, True, silhouette)
            photo.cutter = cutter if len(photos) == 1 else None
            tell(photo)
        return photos

    return job


def _padded(found: "Iterator[Silhouette | None]") -> "Iterator[Silhouette | None]":
    yield from found
    while True:
        yield None


def examine(photo: Photo, image: QImage, remove: bool, silhouette: "Silhouette | None" = None) -> "Cutter":
    from ..core.cutout import Cutter

    cutter = Cutter(image, silhouette)
    photo.backdrop = cutter.backdrop
    if remove and cutter.backdrop.removable:
        result = cutter.render(photo.strength, photo.flips)
        if result.visible >= LEAST_VISIBLE:
            found = retouched(result.image, image, photo.strokes)
            photo.cut, photo.doubtful = to_png(found, quick=True), result.doubtful
        else:  # rien ne se détache de ce fond : c'est l'image elle-même
            photo.backdrop = replace(cutter.backdrop, kind="detailed", guided=False)
    return cutter
