"""Préparer le fichier qui prendra la place d'une ressource du jeu : image au bon format et aux bonnes dimensions, son
avec les caractéristiques de l'original."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Iterable

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, Qt
from PySide6.QtGui import QImage, QPainter

from .content import Content
from .errors import InstallError, SamError
from .folder_swap import Payload
from .images import Box, has_transparency, opaque_box, read_image, shrink, to_png, to_rgba
from .models import Issue
from .overrides import ResourceChange
from .placement import MAX_SIDE, Framing, Placement, covering, fitted, paint, untouched
from .replacements import Origin
from .reporter import CancelToken, Reporter
from .resources import PICTURE_SUFFIXES, RAW_SUFFIXES, SOUND_SUFFIXES, Resource, ResourceIndex, is_picture, is_sound
from .sounds import Sound, SoundInfo, convert, is_ready, matching_gain, read_sound, without_tags
from .sprite_builder import BLURRY_ZOOM, Preview, Proof, load_preview
from .vtf import HEAD_SIZE, VtfInfo, encode, read_info

log = logging.getLogger("sam.resources")

_FULL = 1 << 16
_ENVMAP = 0x4000
_UNHEARD = 1.0  # dB : en dessous, on garde le fichier du joueur plutôt que de le recompresser


class Fit(str, Enum):
    """Façon de poser une image dans le cadre de l'originale."""

    AUTO = "auto"
    FILL = "remplir"
    WHOLE = "entiere"
    STRETCH = "etirer"
    AS_IS = "telle_quelle"  # fichier déjà prêt pour le jeu : copié sans conversion

    @property
    def label(self) -> str:
        return _FIT_LABELS[self]


_FIT_LABELS = {
    Fit.AUTO: "Automatique", Fit.FILL: "Remplir", Fit.WHOLE: "Entière", Fit.STRETCH: "Étirer", Fit.AS_IS: "Fichier tel quel",
}


@dataclass(eq=False)
class ResourceSource:
    """Fichier choisi par le joueur."""

    data: bytes | tuple[Content, str]
    origin: Origin

    def read(self) -> bytes:
        return self.data if isinstance(self.data, bytes) else self.data[0].read(self.data[1])

    @property
    def name(self) -> str:
        return (self.data[1] if isinstance(self.data, tuple) else self.origin.detail or self.origin.label).lower()

    @property
    def suffix(self) -> str:
        return self.name[self.name.rfind(".") :] if "." in self.name.rsplit("/", 1)[-1] else ""


@dataclass(frozen=True)
class Original:
    """Image du jeu à remplacer."""

    size: tuple[int, int]
    box: Box | None  # partie visible
    transparent: bool
    info: VtfInfo | None = None


@dataclass
class ResourceOrder:
    path: str
    source: ResourceSource
    fit: Fit = Fit.AUTO
    framing: Framing | None = None  # cadrage montré au joueur
    level: bool = True  # son : même volume que l'original
    raw: bytes = b""  # image avant suppression de son fond
    pack: str = ""
    gain: float | None = None  # correction déjà connue (pack reçu d'un autre joueur)


@dataclass
class _Read:
    image: QImage
    seen: Preview


class ResourceBuilder:
    def __init__(
        self, index: ResourceIndex, reporter: Reporter | None = None, cancel: CancelToken | None = None
    ) -> None:
        self._index = index
        self._reporter = reporter or Reporter()
        self._cancel = cancel or CancelToken()
        self._originals: dict[str, Original | None] = {}
        self._pictures: dict[tuple[int, int], _Read] = {}
        self._sounds: dict[int, Sound] = {}

    # ------------------------------------------------------------------ originaux

    def original_picture(self, path: str) -> Original | None:
        """None : introuvable ou illisible. L'image du joueur gardera alors ses dimensions."""
        if path not in self._originals:
            self._originals[path] = self._measure(path)
        return self._originals[path]

    def _measure(self, path: str) -> Original | None:
        source = self._index.source(path)
        if source is None:
            return None
        try:
            info = read_info(source.head(path, HEAD_SIZE)) if path.endswith(".vtf") else None
            image = load_preview(source, path, 512)
        except (SamError, OSError) as exc:
            log.info("Original illisible : %s (%s)", path, exc)
            return None
        size = (info.width, info.height) if info is not None else (image.width(), image.height())
        box = opaque_box(image)
        if box is not None:
            across, down = size[0] / image.width(), size[1] / image.height()
            box = round(box[0] * across), round(box[1] * down), round(box[2] * across), round(box[3] * down)
        return Original(size, box, has_transparency(image), info)

    def original_sound(self, path: str) -> SoundInfo | None:
        source = self._index.source(path)
        try:
            return read_sound(source.read(path)).info if source is not None else None
        except (SamError, OSError) as exc:
            log.info("Original illisible : %s (%s)", path, exc)
            return None

    # ------------------------------------------------------------------ image

    def usual_fit(self, path: str, source: ResourceSource) -> Fit:
        """Un fichier fait pour cette ressource par l'auteur d'un addon n'a pas besoin d'être converti."""
        return Fit.AS_IS if isinstance(source.data, tuple) and source.data[1] == path else Fit.AUTO

    def _open(self, source: ResourceSource, side: int) -> _Read:
        key = id(source), side
        if key not in self._pictures:
            if isinstance(source.data, tuple):
                image = load_preview(source.data[0], source.data[1], side)
                size = image.width(), image.height()
                if source.data[1].endswith(".vtf"):
                    info = read_info(source.data[0].head(source.data[1], HEAD_SIZE))
                    size = info.width, info.height
            else:
                image = read_image(source.data)
                size = image.width(), image.height()
            image = shrink(image, side)
            box = opaque_box(image)
            if box is not None:
                across, down = size[0] / image.width(), size[1] / image.height()
                box = round(box[0] * across), round(box[1] * down), round(box[2] * across), round(box[3] * down)
            self._pictures[key] = _Read(image, Preview(size, box, has_transparency(image)))
        return self._pictures[key]

    def frame(self, path: str, source: ResourceSource, fit: Fit, side: int = _FULL) -> Framing:
        """Cadrage de cette image dans celle du jeu."""
        read, original = self._open(source, side), self.original_picture(path)
        size, box = read.seen.size, read.seen.box
        if box is None:
            raise InstallError(f"« {source.origin.label} » est entièrement transparente : choisissez une autre image.")
        if original is None:
            return Framing(_alone(size, path))
        if fit is Fit.FILL:
            auto = covering(size, original.size)
        elif fit is Fit.WHOLE:
            auto = untouched(size, original.size)
        elif original.transparent and original.box is not None:  # icône : même place et même taille que l'originale
            auto = fitted(box if read.seen.transparent else (0, 0, *size), original.box, original.size)
        else:
            auto = covering(size, original.size)
        return Framing(auto)

    def render(self, path: str, source: ResourceSource, side: int, fit: Fit = Fit.AUTO, framing: Framing | None = None) -> Proof:
        """Ce que le jeu affichera. ``side`` : plus grand côté voulu."""
        read = self._open(source, side)
        if fit is Fit.AS_IS:
            return Proof(read.image, read.seen)
        original = self.original_picture(path)
        if fit is Fit.STRETCH and original is not None:
            width, height = original.size
            reduced = min(1.0, side / max(width, height))
            image = read.image.scaled(
                max(1, round(width * reduced)), max(1, round(height * reduced)), Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            return Proof(image, read.seen)
        framing = framing or self.frame(path, source, fit, side)
        placement = framing.placement
        shown = placement.scaled(min(1.0, side / max(placement.size))).of_source(read.image.width() / read.seen.size[0])
        return Proof(paint(read.image, shown), read.seen, framing)

    def stage(
        self, path: str, source: ResourceSource, side: int, fit: Fit, framing: Framing | None = None
    ) -> tuple[QImage, Preview, Framing]:
        """De quoi régler le cadrage à la main."""
        read = self._open(source, side)
        return read.image, read.seen, framing or self.frame(path, source, fit, side)

    def check_picture(self, path: str, source: ResourceSource, fit: Fit, proof: Proof) -> list[Issue]:
        issues = []
        original, label = self.original_picture(path), source.origin.label
        if original is None:
            issues.append(Issue("warn", "L'image d'origine n'a pas pu être lue : la vôtre garde ses propres dimensions."))
        elif original.transparent and not proof.seen.transparent and fit is not Fit.AS_IS:
            issues.append(Issue("info", f"L'original a un fond transparent, et pas « {label} » : un rectangle peut apparaître."))
        elif fit is Fit.AS_IS and proof.seen.size != original.size:
            sizes = f"{proof.seen.size[0]} × {proof.seen.size[1]} au lieu de {original.size[0]} × {original.size[1]}"
            issues.append(Issue("info", f"« {label} » n'a pas les dimensions de l'original ({sizes}) : elle peut être mal placée."))
        if proof.framing is not None and proof.framing.placement.zoom > BLURRY_ZOOM:
            size = proof.seen.size
            issues.append(Issue("info", f"« {label} » est petite ({size[0]} × {size[1]}) : elle paraîtra floue."))
        return issues

    # ------------------------------------------------------------------ son

    def sound(self, source: ResourceSource) -> Sound:
        if id(source) not in self._sounds:
            self._sounds[id(source)] = read_sound(source.read())
        return self._sounds[id(source)]

    # ------------------------------------------------------------------ conversion

    def build(self, orders: Iterable[ResourceOrder]) -> tuple[list[ResourceChange], dict[str, Payload]]:
        orders = list(orders)
        changes, files = [], {}
        for number, order in enumerate(orders):
            self._cancel.raise_if_cancelled()
            title = Resource.of(order.path).title
            step = lambda part, at=number: self._reporter.progress((at + part) / len(orders), f"Conversion : {title}")  # noqa: E731,B023
            step(0.0)
            check_kinds(order.path, order.source)
            if is_sound(order.path):
                files[order.path], gain = self._sound_file(order, step)
                changes.append(ResourceChange(order.path, order.source.origin, gain=gain, pack=order.pack))
            elif is_picture(order.path):
                files[order.path], framing = self._picture_file(order)
                fit = order.fit if framing is None or order.fit is not Fit.AS_IS else Fit.AUTO
                changes.append(ResourceChange(order.path, order.source.origin, fit=fit.value, framing=framing, pack=order.pack))
            else:
                files[order.path] = order.source.data
                changes.append(ResourceChange(order.path, order.source.origin, fit=Fit.AS_IS.value, pack=order.pack))
            self._pictures.clear()  # une image en pleine définition pèse lourd
        return changes, files

    def _sound_file(self, order: ResourceOrder, step: Callable[[float], None]) -> tuple[Payload, float]:
        suffix = Resource.of(order.path).suffix
        data, like = order.source.read(), self.original_sound(order.path)
        sound = read_sound(data)
        if like is None:
            like = SoundInfo(44100, sound.info.channels, 0.0, "", sound.info.loudness, 1.0)
        gain = order.gain if order.gain is not None else matching_gain(sound.info, like) if order.level else 0.0
        if abs(gain) < _UNHEARD:
            gain = 0.0
        if not gain and is_ready(data, sound.info, like, suffix):
            return without_tags(data) if suffix == ".mp3" else data, 0.0
        return convert(sound, like, suffix, gain, self._cancel, step), gain

    def _picture_file(self, order: ResourceOrder) -> tuple[Payload, Framing | None]:
        path, source = order.path, order.source
        if order.fit is Fit.AS_IS:
            if source.suffix != Resource.of(path).suffix:
                raise InstallError(f"« {source.origin.label} » n'est pas un fichier {Resource.of(path).suffix} : il doit être converti.")
            self._open(source, 256)  # refuse un fichier abîmé
            return source.data, None
        original = self.original_picture(path)
        info = original.info if original is not None else None
        if info is not None and (info.frames > 1 or info.flags & _ENVMAP):
            raise InstallError(
                "Cette texture est animée ou à plusieurs faces : une image fixe ne peut pas la remplacer.",
                hint="Choisissez un fichier .vtf fait pour elle, avec « Fichier tel quel ».",
            )
        proof = self.render(path, source, _FULL, order.fit, order.framing)
        return write_picture(proof.image, path, info), proof.framing


def check_kinds(path: str, source: ResourceSource) -> None:
    """Lève InstallError si ce fichier ne peut pas remplacer cette ressource."""
    suffix = Resource.of(path).suffix
    if is_sound(path) and source.suffix in PICTURE_SUFFIXES or is_picture(path) and source.suffix in SOUND_SUFFIXES:
        raise InstallError("Un son se remplace par un son, et une image par une image.")
    if suffix in RAW_SUFFIXES and source.suffix != suffix:
        raise InstallError(f"Cette ressource ne peut être remplacée que par un fichier {suffix}.")


def _alone(size: tuple[int, int], path: str) -> Placement:
    """Original inconnu : l'image garde ses dimensions, ramenées à ce que le format permet."""
    width, height = size
    shrunk = min(1.0, MAX_SIDE / max(size))
    width, height = max(1, round(width * shrunk)), max(1, round(height * shrunk))
    if path.endswith(".vtf"):  # la compression du jeu travaille par blocs de 4 points
        width, height = max(4, round(width / 4) * 4), max(4, round(height / 4) * 4)
    return covering(size, (width, height))


def write_picture(image: QImage, path: str, info: VtfInfo | None) -> bytes:
    """Fichier au format de l'original."""
    if path.endswith(".vtf"):
        return encode(image.width(), image.height(), to_rgba(image), info)
    if path.endswith((".jpg", ".jpeg")):
        opaque = QImage(image.size(), QImage.Format.Format_RGB32)
        opaque.fill(Qt.GlobalColor.black)
        painter = QPainter(opaque)
        painter.drawImage(QPoint(0, 0), image)
        painter.end()
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not opaque.save(buffer, "JPG", 93):
            raise InstallError("Cette image n'a pas pu être enregistrée en JPG.")
        return bytes(data.data())
    return to_png(image)
