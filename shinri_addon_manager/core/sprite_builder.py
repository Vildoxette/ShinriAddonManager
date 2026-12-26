"""Fabrication des images de procès : une image choisie par le joueur → les fichiers attendus par le jeu."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Collection, Iterable, Union

from PySide6.QtGui import QImage

from .characters import Character, Outfit
from .content import Content
from .errors import InstallError, SamError
from .folder_swap import Payload
from .game_files import GameFiles
from .images import (
    Box, cover_image, fit_image, fit_zoom, from_rgba, has_transparency, head_icon, opaque_box, read_image, shrink, to_png,
    to_rgba,
)
from .models import Issue
from .replacements import Origin, SpriteChange
from .reporter import CancelToken, Reporter
from .sprites import TALL, Slot, SpriteFolder, complete_debate, roles
from .store import now_iso
from .vtf import HEAD_SIZE, VtfInfo, decode, encode, flat_normal_map, read_info

log = logging.getLogger("sam.sprites")

DEFAULT_SIZE = (1024, 1024)
BLURRY_ZOOM = 2.2
_SAMPLE = 512  # taille de la réduction examinée pour connaître la silhouette d'origine
_CUT_OUT = {"ct_sprite", "scrum_sprite", "vote_sprite"}  # sprites qui doivent être détourés


@dataclass(frozen=True)
class SpriteSource:
    """Image choisie pour remplacer celle d'un personnage."""

    data: Union[bytes, tuple[Content, str]]
    origin: Origin
    kind: str = ""  # rôle d'origine de l'image dans son addon (« ct_sprite »…), si on le connaît
    relief: tuple[Content, str] | None = None  # carte de relief fournie avec elle

    def read(self) -> bytes:
        return self.data if isinstance(self.data, bytes) else self.data[0].read(self.data[1])

    def fits(self, slot: Slot, path: str) -> bool:
        """Déjà préparée pour ce rôle par l'auteur de l'addon : le jeu peut l'utiliser telle quelle."""
        return isinstance(self.data, tuple) and self.data[1].endswith(".vtf") and path.endswith(".vtf") and self.kind == slot.kind


@dataclass(frozen=True)
class Preview:
    """Ce qu'il faut savoir d'une image avant de l'utiliser."""

    size: tuple[int, int]  # dimensions réelles
    box: Box | None  # partie visible ; None : entièrement transparente
    transparent: bool  # le fond est transparent


@dataclass(frozen=True)
class Reference:
    """Image d'origine : ses réglages, et la place qu'y occupe le personnage."""

    info: VtfInfo | None
    size: tuple[int, int]
    silhouette: Box | None


def load_preview(content: Content, path: str, side: int) -> QImage:
    """Aperçu d'une image d'un addon ou du jeu. Pour un VTF, on ne lit que la réduction utile."""
    if not path.endswith(".vtf"):
        return read_image(content.read(path))
    info = read_info(content.head(path, HEAD_SIZE))
    level = info.level_for(side)
    at, size = info.location(level)
    width, height = info.level_size(level)
    return from_rgba(width, height, decode(info, content.head(path, size, at), width, height))


def open_picture(source: SpriteSource, side: int) -> tuple[QImage, Preview]:
    """Image choisie par le joueur, et ses caractéristiques. Pour un VTF, une réduction de ``side`` points suffit.
    Lève SamError si elle est illisible."""
    size = None
    if isinstance(source.data, tuple):
        content, path = source.data
        image = load_preview(content, path, side)
        if path.endswith(".vtf"):
            info = read_info(content.head(path, HEAD_SIZE))
            size = info.width, info.height
    else:
        image = read_image(source.data)
    size = size or (image.width(), image.height())
    return image, Preview(size, _scaled(opaque_box(image), image, size), has_transparency(image))


def _scaled(box: Box | None, image: QImage, size: tuple[int, int]) -> Box | None:
    if box is None:
        return None
    across, down = size[0] / image.width(), size[1] / image.height()
    return round(box[0] * across), round(box[1] * down), round(box[2] * across), round(box[3] * down)


def icon_of(slot: Slot) -> Slot | None:
    """Petite icône qui représente cette expression."""
    return Slot("ct_spriteico", slot.index) if slot.is_expression else None


class SpriteBuilder:
    """Convertit des images pour une tenue précise, aux dimensions de ses sprites d'origine."""

    def __init__(
        self,
        game: GameFiles,
        characters: Iterable[Character],
        outfit: Outfit,
        reporter: Reporter | None = None,
        cancel: CancelToken | None = None,
    ) -> None:
        self._game = game
        self._characters = list(characters)
        self._reporter = reporter or Reporter()
        self._cancel = cancel or CancelToken()
        self.target: SpriteFolder = roles(outfit.sprites, game.under(outfit.sprites)) if outfit.sprites else SpriteFolder("")
        self._references: dict[Slot, Reference] = {}

    # ------------------------------------------------------------------ image d'origine

    def _reference(self, slot: Slot) -> Reference:
        if slot not in self._references:
            self._references[slot] = self._measure(slot)
        return self._references[slot]

    def _measure(self, slot: Slot) -> Reference:
        """Réglages à reprendre : ceux de l'image remplacée, sinon ceux de la même image chez un autre personnage."""
        path = self.target.images.get(slot) or self._elsewhere(slot)
        if path is None:
            return Reference(None, DEFAULT_SIZE, None)
        source = self._game.source(path)
        assert source is not None
        try:
            image = load_preview(source, path, _SAMPLE)
            info = read_info(source.head(path, HEAD_SIZE)) if path.endswith(".vtf") else None
        except SamError as exc:
            log.warning("Image d'origine illisible : %s (%s)", path, exc.message)
            return Reference(None, DEFAULT_SIZE, None)
        size = (info.width, info.height) if info else (image.width(), image.height())
        return Reference(info, size, _scaled(opaque_box(image), image, size))

    def _elsewhere(self, slot: Slot) -> str | None:
        for character in self._characters:
            folder = character.base.sprites
            images = roles(folder, self._game.under(folder)).images if folder else {}
            if slot in images:
                return images[slot]
        return None

    def render(self, slot: Slot, source: SpriteSource, side: int) -> tuple[QImage, Preview]:
        """(image telle que le jeu l'affichera, caractéristiques de celle du joueur). ``side`` : plus grand côté voulu."""
        image, seen = open_picture(source, side)
        if source.fits(slot, self.target.file_for(slot)):
            return shrink(image, side), seen
        if seen.box is None:
            raise InstallError(f"« {source.origin.label} » est entièrement transparente : choisissez une autre image.")
        reference = self._reference(slot)
        scale = min(1.0, side / max(reference.size))
        return self._place(slot, image, seen.transparent, reference, scale), seen

    @staticmethod
    def _place(slot: Slot, image: QImage, transparent: bool, reference: Reference, scale: float = 1.0) -> QImage:
        """Cadre l'image comme celle qu'elle remplace : même taille à l'écran, même point d'appui."""
        size = max(1, round(reference.size[0] * scale)), max(1, round(reference.size[1] * scale))
        if not transparent and slot.kind not in TALL:
            return cover_image(image, size)  # image avec décor : elle occupe tout le cadre
        box = reference.silhouette
        silhouette = None if box is None else tuple(round(v * scale) for v in box)
        if silhouette is not None and (silhouette[2] <= silhouette[0] or silhouette[3] <= silhouette[1]):
            silhouette = None
        return fit_image(image, size, silhouette).image  # type: ignore[arg-type]

    # ------------------------------------------------------------------ ce qui va changer

    def outline(
        self, choices: dict[Slot, SpriteSource], *, icons: dict[Slot, SpriteSource] | None = None,
        locked: Collection[Slot] = (),
    ) -> list[SpriteChange]:
        """Images qui seraient remplacées, sans rien convertir.

        En jeu, on choisit son expression grâce à une petite icône : elle change en même temps que l'expression. C'est
        celle du pack (``icons``), ou à défaut un portrait découpé dans la nouvelle image. Celles que le joueur a
        choisies lui-même (``locked``) ne bougent pas.
        """
        changes = []
        for slot, source in sorted(complete_debate(choices, self.target).items(), key=lambda item: item[0].order):
            changes.append(SpriteChange(slot, self.target.file_for(slot), source.origin, now_iso()))
            icon = icon_of(slot)
            if icon in self.target.images and icon not in choices and icon not in locked:
                origin = (icons or {}).get(icon, source).origin
                changes.append(SpriteChange(icon, self.target.images[icon], origin, now_iso(), follows=slot.key))
        return changes

    def check(self, choices: dict[Slot, SpriteSource], previews: dict[int, Preview]) -> list[Issue]:
        """Ce qui risque de décevoir en jeu. ``previews`` : miniature de chaque source, par ``id(source)``."""
        issues: list[Issue] = []
        for slot, source in sorted(choices.items(), key=lambda item: item[0].order):
            seen = previews.get(id(source))
            if seen is None:
                continue
            if seen.box is None:
                issues.append(Issue("warn", f"« {source.origin.label} » est entièrement transparente : elle sera invisible."))
                continue
            if not seen.transparent and slot.kind in _CUT_OUT:
                issues.append(Issue(
                    "warn",
                    f"« {source.origin.label} » a gardé son fond : un rectangle apparaîtra derrière le personnage.",
                ))
            if not source.fits(slot, self.target.file_for(slot)):
                reference = self._reference(slot)
                if fit_zoom(seen.box, reference.size, reference.silhouette) > BLURRY_ZOOM:
                    issues.append(Issue(
                        "info", f"« {source.origin.label} » est petite ({seen.size[0]} × {seen.size[1]}) : elle paraîtra floue."
                    ))
        return list(dict.fromkeys(issues))

    # ------------------------------------------------------------------ conversion

    def build(
        self, choices: dict[Slot, SpriteSource], *, icons: dict[Slot, SpriteSource] | None = None,
        locked: Collection[Slot] = (),
    ) -> tuple[list[SpriteChange], dict[str, Payload]]:
        """(changements, fichiers à écrire)."""
        sources = (icons or {}) | complete_debate(choices, self.target)
        changes: list[SpriteChange] = []
        files: dict[str, Payload] = {}
        converted: dict[str, QImage] = {}
        outline = self.outline(choices, icons=icons, locked=locked)
        for index, change in enumerate(outline):
            self._cancel.raise_if_cancelled()
            self._reporter.progress(index / len(outline), f"Conversion : {change.slot.label}")
            if change.slot not in sources:  # petite icône à découper dans la nouvelle expression
                main = Slot.parse(change.follows)
                assert main is not None
                picture = converted.get(change.follows) or read_image(sources[main].read())
                written = self._write(change.slot, head_icon(picture, self._reference(change.slot).size))
            else:
                written, image = self._convert(change.slot, sources[change.slot])
                if image is not None:
                    converted[change.slot.key] = image
            files |= written
            extra = tuple(path for path in written if path != change.path)
            changes.append(SpriteChange(change.slot, change.path, change.origin, now_iso(), change.follows, extra))
        return changes, files

    def _convert(self, slot: Slot, source: SpriteSource) -> tuple[dict[str, Payload], QImage | None]:
        """(fichiers à écrire, image convertie si elle a dû l'être)."""
        path = self.target.file_for(slot)
        if source.fits(slot, path):
            assert isinstance(source.data, tuple)
            read_info(source.data[0].head(source.data[1], HEAD_SIZE))  # refuse une image abîmée
            files: dict[str, Payload] = {path: source.data}
            relief = self.target.reliefs.get(slot)
            if source.relief is not None:
                files[relief or f"{path.removesuffix('.vtf')}_n.vtf"] = source.relief
            elif relief is not None:
                files[relief] = flat_normal_map()
            return files, None
        image = read_image(source.read())
        if opaque_box(image) is None:
            raise InstallError(f"« {source.origin.label} » est entièrement transparente : choisissez une autre image.")
        fitted = self._place(slot, image, has_transparency(image), self._reference(slot))
        return self._write(slot, fitted), fitted

    def _write(self, slot: Slot, image: QImage) -> dict[str, Payload]:
        """Fichiers à écrire pour que le jeu affiche cette image à cet emplacement."""
        path = self.target.file_for(slot)
        files: dict[str, Payload] = {}
        if path.endswith((".vtf", ".vmt")):
            texture = encode(image.width(), image.height(), to_rgba(image), self._reference(slot).info)
            if path.endswith(".vtf"):
                files[path] = texture
            else:  # le jeu lit l'image désignée par ce matériau : on en désigne une à nous
                name = path.removeprefix("materials/").removesuffix(".vmt")
                files[f"materials/sam/{name}.vtf"] = texture
                files[path] = (
                    f'"UnlitGeneric"\n{{\n\t"$basetexture" "sam/{name}"\n\t"$translucent" "1"\n}}\n'.encode("latin-1", "replace")
                )
        else:
            files[path] = to_png(image)
        if slot in self.target.reliefs:
            files[self.target.reliefs[slot]] = flat_normal_map()
        return files
