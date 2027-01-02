"""Préparer le fichier qui prendra la place d'une ressource du jeu : image au bon format et aux bonnes dimensions, son
avec les caractéristiques de l'original."""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from enum import Enum
from typing import Callable, Iterable

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, Qt
from PySide6.QtGui import QImage, QPainter

from ..i18n import tr
from .content import Content
from .errors import InstallError, SamError
from .fair_play import UnfairError
from .folder_swap import Payload
from .freshness import marked
from .images import Box, clearer, has_transparency, opaque_box, painted_over, read_image, shrink, solidity, to_png, to_rgba
from .likeness import check_picture, settled
from .models import Issue
from .overrides import ResourceChange
from .placement import MAX_SIDE, Framing, Placement, covering, fitted, paint, untouched
from .replacements import Origin
from .reporter import CancelToken, Reporter
from .resources import MODEL_SUFFIX, PICTURE_SUFFIXES, RAW_SUFFIXES, SOUND_SUFFIXES, Resource, ResourceIndex, is_backdrop, is_model, is_picture, is_sound
from .sound_edit import SoundEdit
from .base_sounds import NEAR_AND_FAR
from .sounds import Sound, SoundInfo, convert, is_ready, read_sound, with_loop, without_tags
from .sprite_builder import BLURRY_ZOOM, Preview, Proof, load_preview
from .things import Thing, build_thing
from .vtf import HEAD_SIZE, VtfInfo, encode, read_info

log = logging.getLogger("sam.resources")

_FULL = 1 << 16
_ENVMAP = 0x4000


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

    @property
    def note(self) -> str:
        return _FIT_NOTES[self]


_FIT_LABELS = {
    Fit.AUTO: tr("Automatique"), Fit.FILL: tr("Remplir"), Fit.WHOLE: tr("Entière"), Fit.STRETCH: tr("Étirer"), Fit.AS_IS: tr("Fichier tel quel"),
}
_FIT_NOTES = {
    Fit.AUTO: tr("Laisser le logiciel placer votre image au mieux"),
    Fit.FILL: tr("Remplir tout le cadre, quitte à couper les bords de votre image"),
    Fit.WHOLE: tr("Montrer votre image entière, quitte à laisser des bords vides"),
    Fit.STRETCH: tr("Étirer votre image pour qu'elle occupe exactement le cadre"),
    Fit.AS_IS: tr("Utiliser votre fichier sans aucune conversion"),
}


@dataclass(eq=False)
class ResourceSource:
    """Fichier choisi par le joueur."""

    data: bytes | tuple[Content, str]
    origin: Origin
    extra: tuple[Content, ...] = ()  # addons dont celui-ci a besoin : un objet 3D y trouve parfois ses textures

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
    edit: SoundEdit = SoundEdit()  # son : morceaux gardés, fondus, volume choisi à la main
    size: float | None = None  # objet 3D : 1 pour la taille de l'original, 0 pour celle de l'addon. None : au logiciel de choisir


@dataclass
class _Read:
    source: ResourceSource  # gardée : son identité sert de clé, et Python redonne vite celle d'un objet disparu à un autre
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
        self._sounds: dict[int, tuple[ResourceSource, Sound]] = {}
        self._behind: tuple[tuple[str, int], QImage | None] | None = None  # dernière texture du décor relue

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

    def original_sound(self, path: str) -> Sound | None:
        """Le son du jeu, tel qu'il le joue. None : introuvable ou illisible."""
        source = self._index.source(path)
        try:
            return as_played(path, read_sound(source.read(path))) if source is not None else None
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
            self._pictures[key] = _Read(source, image, Preview(size, box, has_transparency(image)))
        return self._pictures[key]

    def frame(self, path: str, source: ResourceSource, fit: Fit, side: int = _FULL) -> Framing:
        """Cadrage de cette image dans celle du jeu."""
        read, original = self._open(source, side), self.original_picture(path)
        size, box = read.seen.size, read.seen.box
        if box is None:
            raise InstallError(tr("« {0} » est entièrement transparente : choisissez une autre image.", source.origin.label))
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
        if fit is Fit.AS_IS and not self._too_clear(path, source):
            return Proof(read.image, read.seen)
        original = self.original_picture(path)
        if fit in (Fit.STRETCH, Fit.AS_IS) and original is not None:
            width, height = original.size
            reduced = min(1.0, side / max(width, height))
            image = read.image.scaled(
                max(1, round(width * reduced)), max(1, round(height * reduced)), Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            return Proof(self._on_original(path, image), read.seen)
        framing = framing or self.frame(path, source, fit, side)
        placement = framing.placement
        shown = placement.scaled(min(1.0, side / max(placement.size))).of_source(read.image.width() / read.seen.size[0])
        return Proof(self._on_original(path, paint(read.image, shown)), read.seen, framing)

    # Une texture du décor n'est jamais plus transparente que l'originale : on verrait derrière un mur troué ou un buisson effacé.

    def _backdrop(self, path: str, side: int) -> QImage | None:
        """L'originale d'une texture du décor. None : ce n'en est pas une, ou elle est illisible."""
        if not is_backdrop(path):
            return None
        if self._behind is None or self._behind[0] != (path, side):
            given = self._index.source(path)
            try:
                image = load_preview(given, path, side) if given is not None else None
            except (SamError, OSError):
                image = None
            self._behind = (path, side), image
        return self._behind[1]

    def _too_clear(self, path: str, source: ResourceSource) -> bool:
        """Vrai si ce fichier, tel quel, laisserait voir ce que l'original cache."""
        before = self._backdrop(path, 256)
        return before is not None and clearer(self._open(source, 256).image, before)

    def _on_original(self, path: str, image: QImage) -> QImage:
        """Là où l'image est transparente, on verra la texture du jeu."""
        if not is_backdrop(path) or solidity(image) > 0.999:
            return image
        before = self._backdrop(path, max(image.width(), image.height()))
        return painted_over(image, before) if before is not None else image

    def stage(
        self, path: str, source: ResourceSource, side: int, fit: Fit, framing: Framing | None = None
    ) -> tuple[QImage, Preview, Framing]:
        """De quoi régler le cadrage à la main."""
        read = self._open(source, side)
        return read.image, read.seen, framing or self.frame(path, source, fit, side)

    def check_alike(self, path: str, source: ResourceSource, fit: Fit, image: QImage) -> None:
        """Lève UnfairError si ``image``, telle que le jeu l'affichera, donnerait un avantage."""
        ready = source.data if fit is Fit.AS_IS and isinstance(source.data, tuple) else None
        check_picture(path, image, self._index.source, ready)

    def check_picture(self, path: str, source: ResourceSource, fit: Fit, proof: Proof) -> list[Issue]:
        issues = []
        original, label = self.original_picture(path), source.origin.label
        if original is None:
            issues.append(Issue("warn", tr("L'image d'origine n'a pas pu être lue : la vôtre garde ses propres dimensions.")))
        elif original.transparent and not proof.seen.transparent and fit is not Fit.AS_IS:
            issues.append(Issue("info", tr("L'original a un fond transparent, et pas « {0} » : un rectangle peut apparaître.", label)))
        elif fit is Fit.AS_IS and proof.seen.size != original.size:
            sizes = tr("{0} × {1} au lieu de {2} × {3}", proof.seen.size[0], proof.seen.size[1], original.size[0], original.size[1])
            issues.append(Issue("info", tr("« {0} » n'a pas les dimensions de l'original ({1}) : elle peut être mal placée.", label, sizes)))
        if is_backdrop(path) and original is not None and proof.seen.transparent and (fit is not Fit.AS_IS or self._too_clear(path, source)):
            issues.append(Issue("info", tr("Là où « {0} » est transparente, on verra la texture du jeu : personne ne doit voir à travers le décor.", label)))
        if proof.framing is not None and proof.framing.placement.zoom > BLURRY_ZOOM:
            size = proof.seen.size
            issues.append(Issue("info", tr("« {0} » est petite ({1} × {2}) : elle paraîtra floue.", label, size[0], size[1])))
        return issues

    # ------------------------------------------------------------------ son

    def sound(self, source: ResourceSource) -> Sound:
        if id(source) not in self._sounds:
            self._sounds[id(source)] = source, read_sound(source.read())
        return self._sounds[id(source)][1]

    # ------------------------------------------------------------------ objet 3D

    def thing(self, path: str, source: ResourceSource, size: float | None = None) -> Thing:
        """Ce modèle, avec tous ses fichiers, prêt à prendre la place de l'objet du jeu. ``size`` : voir ``build_thing``."""
        if not isinstance(source.data, tuple):
            raise InstallError(
                tr("Un modèle 3D va avec d'autres fichiers : ses sommets et ses textures."),
                hint=tr("Prenez-le dans un addon du Workshop, ou dans le dossier complet d'un addon."),
            )
        return build_thing([source.data[0], *source.extra], source.data[1], path, self._index.game, size)

    # ------------------------------------------------------------------ conversion

    def build(
        self, orders: Iterable[ResourceOrder], unfair: list[tuple[ResourceOrder, str]] | None = None
    ) -> tuple[list[ResourceChange], dict[str, Payload]]:
        """Fabrique tout, ou lève une erreur. ``unfair`` : reçoit ce qui donnerait un avantage, avec la raison, et le reste est fabriqué quand même."""
        orders = list(orders)
        changes, files = [], {}
        for number, order in enumerate(orders):
            self._cancel.raise_if_cancelled()
            title = Resource.of(order.path).title
            step = lambda part, at=number: self._reporter.progress((at + part) / len(orders), tr("Conversion : {0}", title))  # noqa: E731,B023
            step(0.0)
            check_kinds(order.path, order.source)
            origin = marked(order.source.origin, order.source.data)
            try:
                thing = self.thing(order.path, order.source, order.size) if is_model(order.path) else None
                picture = self._picture_file(order) if is_picture(order.path) else None
                sound = self._sound_file(order, step) if is_sound(order.path) else None
            except UnfairError as exc:
                if unfair is None:
                    raise
                unfair.append((order, exc.message))
                continue
            if sound is not None:
                files[order.path], gain = sound
                level, edit = order.level, order.edit
                if order.gain is not None:  # reçu d'un ami : son réglage devient celui de ce joueur
                    level, edit = False, replace(edit, volume=round(gain, 2))
                changes.append(ResourceChange(order.path, origin, gain=gain, pack=order.pack, level=level, edit=edit))
            elif picture is not None:
                files[order.path], framing = picture
                fit = order.fit if framing is None or order.fit is not Fit.AS_IS else Fit.AUTO
                changes.append(ResourceChange(order.path, origin, fit=fit.value, framing=framing, pack=order.pack))
            elif thing is not None:
                files |= thing.files
                changes.append(ResourceChange(
                    order.path, origin, fit=Fit.AS_IS.value, pack=order.pack, parts=tuple(sorted(thing.files.keys() - {order.path})),
                    notes=tuple(issue.text for issue in thing.issues if issue.level == "warn"), size=thing.size,
                ))
            else:
                files[order.path] = order.source.data
                changes.append(ResourceChange(order.path, origin, fit=Fit.AS_IS.value, pack=order.pack))
            self._pictures.clear()  # une image en pleine définition pèse lourd
        return changes, files

    def _sound_file(self, order: ResourceOrder, step: Callable[[float], None]) -> tuple[Payload, float]:
        return sound_file(
            order.path, order.source.read(), self.original_sound(order.path), order.edit, order.level, order.gain, cancel=self._cancel, step=step,
        )

    def _picture_file(self, order: ResourceOrder) -> tuple[Payload, Framing | None]:
        path, source = order.path, order.source
        if order.fit is Fit.AS_IS:
            if source.suffix != Resource.of(path).suffix:
                raise InstallError(tr("« {0} » n'est pas un fichier {1} : il doit être converti.", source.origin.label, Resource.of(path).suffix))
            self.check_alike(path, source, order.fit, self._open(source, 256).image)  # refuse aussi un fichier abîmé
            if not self._too_clear(path, source):
                return source.data, None
        original = self.original_picture(path)
        info = original.info if original is not None else None
        if info is not None and (info.frames > 1 or info.flags & _ENVMAP):
            if order.fit is Fit.AS_IS:
                raise UnfairError(tr("« {0} » est bien plus transparente que la texture du jeu : on verrait derrière.", source.origin.label))
            raise InstallError(
                tr("Cette texture est animée ou à plusieurs faces : une image fixe ne peut pas la remplacer."),
                hint=tr("Choisissez un fichier .vtf fait pour elle, avec « Fichier tel quel »."),
            )
        proof = self.render(path, source, _FULL, order.fit, order.framing)
        self.check_alike(path, source, Fit.AUTO, proof.image)
        return write_picture(proof.image, path, info), proof.framing


def sound_file(
    path: str, data: bytes, original: Sound | None, edit: SoundEdit = SoundEdit(), level: bool = False, gain: float | None = None, *,
    cancel: CancelToken | None = None, step: Callable[[float], None] | None = None,
) -> tuple[bytes, float]:
    """(ce son, prêt à prendre la place de ``path``, correction de volume). Voir ``likeness.settled``."""
    suffix, sound = Resource.of(path).suffix, read_sound(data)
    ready, gain = settled(path, sound, original, edit, level, gain)
    like = original.info if original is not None else SoundInfo(44100, sound.info.channels, 0.0, "", sound.info.loudness, 1.0, sound.info.loop)
    if ready.samples is sound.samples and is_ready(data, sound.info, like, suffix):
        if suffix == ".wav":
            return with_loop(data, None if ready.info.loop is None else round(ready.info.loop * sound.info.rate)), 0.0
        return without_tags(data) if suffix == ".mp3" else data, 0.0
    return convert(ready, like, suffix, 0.0, cancel, step), gain


def as_played(path: str, sound: Sound) -> Sound:
    """Ce son d'origine, et la façon dont le jeu le joue."""
    return replace(sound, info=replace(sound.info, split=True)) if path in NEAR_AND_FAR and sound.info.channels == 2 else sound


def check_kinds(path: str, source: ResourceSource) -> None:
    """Lève InstallError si ce fichier ne peut pas remplacer cette ressource."""
    suffix = Resource.of(path).suffix
    if is_model(path) != (source.suffix == MODEL_SUFFIX):
        raise InstallError(tr("Un objet 3D se remplace par un autre objet 3D (.mdl)."))
    if is_sound(path) and source.suffix in PICTURE_SUFFIXES or is_picture(path) and source.suffix in SOUND_SUFFIXES:
        raise InstallError(tr("Un son se remplace par un son, et une image par une image."))
    if suffix in RAW_SUFFIXES and source.suffix != suffix:
        raise InstallError(tr("Cette ressource ne peut être remplacée que par un fichier {0}.", suffix))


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
            raise InstallError(tr("Cette image n'a pas pu être enregistrée en JPG."))
        return bytes(data.data())
    return to_png(image)
