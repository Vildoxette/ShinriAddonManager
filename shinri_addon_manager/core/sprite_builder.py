"""Fabrication des images de procès : une image choisie par le joueur → les fichiers attendus par le jeu."""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from pathlib import PurePath
from typing import Collection, Iterable, Mapping, Union

from PySide6.QtGui import QImage

from ..i18n import tr
from .characters import Character, Outfit
from .content import Content
from .errors import InstallError, SamError
from .figure import EYES, Figure, find_figure
from .folder_swap import Payload
from .freshness import marked
from .game_files import GameFiles
from .images import (
    Box, from_rgba, has_transparency, head_box, head_icon, opaque_box, read_image, shrink, to_png, to_rgba, without_dust,
)
from .models import Issue
from .placement import (
    Framing, Measure, Placement, Tweak, Usual, around, as_drawn, automatic, contained, covering, figure_in_frame, fitted, measure,
    paint, untouched,
)
from .replacements import Origin, SpriteChange, describe_slots
from .reporter import CancelToken, Reporter
from .sprites import TALL, Slot, SpriteFolder, complete_debate, roles
from .store import now_iso
from .vtf import HEAD_SIZE, VtfInfo, decode, encode, flat_normal_map, read_info

log = logging.getLogger("sam.sprites")

DEFAULT_SIZE = (1024, 1024)
BLURRY_ZOOM = 2.2
_SAMPLE = 512  # taille de la réduction examinée pour connaître la place du personnage d'origine
_SAMPLES = 7  # expressions examinées pour connaître sa place habituelle
_CUT_OUT = {"ct_sprite", "scrum_sprite", "vote_sprite"}  # sprites qui doivent être détourés
_BUSTS = {"ct_argue", "ct_objection"}  # visage et buste, dans un cadre carré
_FACES = {"ct_spriteico", "vote_ico", "ct_hudico", "hud_ico"}  # petites icônes : le visage seul
_CROPPED = 0.012  # part du cadre qui peut dépasser sans que cela se remarque
_BAND_BOTTOM = 0.87  # bas de la bande que le jeu montre pendant une interruption


def family_of(origin: Origin) -> str:
    """Images du même pack ou du même dossier : en général, un seul et même personnage."""
    return origin.workshop_id or str(PurePath(origin.detail.replace("\\", "/")).parent).casefold()


@dataclass(frozen=True)
class SpriteSource:
    """Image choisie pour remplacer celle d'un personnage."""

    data: Union[bytes, tuple[Content, str]]
    origin: Origin
    kind: str = ""  # rôle d'origine de l'image dans son addon (« ct_sprite »…), si on le connaît
    relief: tuple[Content, str] | None = None  # carte de relief fournie avec elle
    composed: bool = False  # sprite de procès déjà cadré par l'auteur du pack : on garde sa composition

    def read(self) -> bytes:
        return self.data if isinstance(self.data, bytes) else self.data[0].read(self.data[1])

    def fits(self, slot: Slot, path: str) -> bool:
        """Déjà préparée pour ce rôle par l'auteur de l'addon : le jeu peut l'utiliser telle quelle."""
        return isinstance(self.data, tuple) and self.data[1].endswith(".vtf") and path.endswith(".vtf") and self.kind == slot.kind

    @property
    def family(self) -> str:
        return family_of(self.origin)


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
    figure: Figure | None  # None : inconnue, ou image avec décor


@dataclass(frozen=True)
class Proof:
    """Épreuve : l'image telle que le jeu l'affichera."""

    image: QImage
    seen: Preview
    framing: Framing | None = None  # None : fichier de l'addon, utilisé tel quel

    @property
    def blurry(self) -> bool:
        return self.framing is not None and self.framing.placement.zoom > BLURRY_ZOOM

    @property
    def cropped(self) -> tuple[bool, bool]:
        """(coupée sur les côtés, coupée en haut) par le cadre."""
        if self.framing is None or self.seen.box is None or not self.seen.transparent:
            return False, False
        placement = self.framing.placement
        left, top, right, _bottom = placement.beyond(self.seen.box)
        return max(left, right) > _CROPPED * placement.size[1], top > _CROPPED * placement.size[1]


@dataclass
class _Opened:
    """Image du joueur, lue et mesurée."""

    source: SpriteSource  # gardée : son identité sert de clé, et Python redonne vite celle d'un objet disparu à un autre
    image: QImage
    seen: Preview
    figure: Figure | None


def frames_of(content: Content, path: str) -> int:
    """Nombre d'images de cette texture : plusieurs si elle est animée."""
    return read_info(content.head(path, HEAD_SIZE)).frames if path.endswith(".vtf") else 1


def load_preview(content: Content, path: str, side: int, frame: int = 0) -> QImage:
    """Aperçu d'une image d'un addon ou du jeu. Pour un VTF, on ne lit que la réduction utile. ``frame`` : laquelle, si elle est animée."""
    if not path.endswith(".vtf"):
        return read_image(content.read(path))
    info = read_info(content.head(path, HEAD_SIZE))
    level = info.level_for(side)
    at, size = info.location(level)
    width, height = info.level_size(level)
    return from_rgba(width, height, decode(info, content.head(path, size, at + frame * size), width, height))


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


def _repainted(opened: "_Opened", reference: "Reference") -> bool:
    """L'image d'origine, dont le joueur n'a changé que les couleurs : même cadre, même silhouette. Elle garde exactement sa place."""
    if opened.figure is None or reference.figure is None:
        return False
    (width, height), (wide, tall) = opened.seen.size, reference.size
    return abs(width / height - wide / tall) < 0.004 and all(
        abs(mine / height - its / tall) < 0.012 for mine, its in zip(opened.figure.box, reference.figure.box)
    )


def automatic_tweak(auto: Placement, box: Box | None) -> Tweak:
    """Placement automatique. Des bras ou une cape dépassent sur les côtés ? Le jeu accepte aussi un cadre deux fois plus large."""
    if box is None or auto.size[0] >= auto.size[1]:
        return Tweak()
    left, _top, right, _bottom = auto.beyond(box)
    return Tweak(wide=max(left, right) > _CROPPED * auto.size[1])


@dataclass(frozen=True)
class Reframed:
    """Cadrage automatique refait pour une image déjà placée."""

    framing: Framing
    moved: bool  # le personnage change de taille ou de place
    by_hand: bool  # l'ancien cadrage avait été réglé par le joueur


def face_box(figure: Figure | None, found: Box) -> Box:
    """Carré à montrer dans une petite icône. ``found`` : tête d'après la silhouette seule, à qui il arrive de prendre une oreille ou
    un poing pour elle."""
    if figure is None:
        return found
    if not figure.human:  # une mascotte est presque toute en tête
        side = min(figure.box[2] - figure.box[0], figure.outline)
        return round(figure.centre - side / 2), round(figure.top), round(figure.centre + side / 2), round(figure.top + side)
    head, side = figure.head, max(found[2] - found[0], found[3] - found[1])
    if 0.6 <= side / head.size <= 1.9 and found[0] <= head.middle <= found[2] and found[1] < head.eyes < found[3]:
        return found
    half = 0.6 * head.size
    centre = (head.crown + head.chin) / 2
    return round(head.middle - half), round(centre - half), round(head.middle + half), round(centre + half)


def icon_of(slot: Slot) -> Slot | None:
    """Petite icône qui représente cette expression."""
    return Slot("ct_spriteico", slot.index) if slot.is_expression else None


class SpriteBuilder:
    """Convertit des images pour une tenue précise, dans le cadre exact de ses sprites d'origine."""

    def __init__(
        self,
        game: GameFiles,
        characters: Iterable[Character],
        outfit: Outfit,
        reporter: Reporter | None = None,
        cancel: CancelToken | None = None,
        company: Mapping[str, Iterable[Measure]] | None = None,
    ) -> None:
        """``company`` : images déjà placées du même personnage, par famille (voir ``SpriteSource.family``)."""
        self._game = game
        self._characters = list(characters)
        self._reporter = reporter or Reporter()
        self._cancel = cancel or CancelToken()
        self._company = {family: list(measures) for family, measures in (company or {}).items()}
        self._cuts: dict[str, list[Measure]] = {}
        self._opened: dict[tuple[int, int], _Opened] = {}
        self._usual: Usual | None = None
        self.target: SpriteFolder = roles(outfit.sprites, game.under(outfit.sprites)) if outfit.sprites else SpriteFolder("")

    # ------------------------------------------------------------------ image d'origine

    def _reference(self, slot: Slot) -> Reference:
        """Réglages à reprendre : ceux de l'image remplacée, sinon ceux de la même image chez un autre personnage."""
        path = self.target.images.get(slot) or self._elsewhere(slot)
        if path is None:
            return Reference(None, DEFAULT_SIZE, None)
        known = self._game.measures.get(path)
        if not isinstance(known, Reference):
            known = self._game.measures[path] = self._measure(path)
        return known

    def frame_size(self, slot: Slot) -> tuple[int, int]:
        """Dimensions du cadre du jeu à cet emplacement."""
        return self._reference(slot).size

    def _measure(self, path: str) -> Reference:
        source = self._game.source(path)
        assert source is not None
        try:
            image = load_preview(source, path, _SAMPLE)
            info = read_info(source.head(path, HEAD_SIZE)) if path.endswith(".vtf") else None
        except SamError as exc:
            log.warning("Image d'origine illisible : %s (%s)", path, exc.message)
            return Reference(None, DEFAULT_SIZE, None)
        size = (info.width, info.height) if info else (image.width(), image.height())
        figure = find_figure(image) if has_transparency(image) else None
        return Reference(info, size, figure.scaled(size) if figure is not None else None)

    def _elsewhere(self, slot: Slot) -> str | None:
        for character in self._characters:
            folder = character.base.sprites
            images = roles(folder, self._game.under(folder)).images if folder else {}
            if slot in images:
                return images[slot]
        return None

    def _usual_place(self, slot: Slot, reference: Reference) -> Usual:
        """Place habituelle du personnage. Pour une expression, on en regarde plusieurs : la pose de l'une d'elles peut
        être particulière."""
        if slot.is_expression:
            if self._usual is None:
                slots = self.target.expressions
                step = max(1, len(slots) // _SAMPLES)
                figures = [self._reference(s).figure for s in slots[::step][:_SAMPLES]]
                known = [f for f in figures if f is not None and f.size == reference.size]
                self._usual = Usual.of(known) if known else Usual.standing(reference.size)
            if self._usual.size == reference.size:
                return self._usual
        return Usual.of([reference.figure]) if reference.figure is not None else Usual.standing(reference.size)

    # ------------------------------------------------------------------ image du joueur

    def _open(self, source: SpriteSource, side: int) -> _Opened:
        """Lève SamError si l'image est illisible ou vide."""
        key = id(source), side
        if key not in self._opened:
            image, seen = open_picture(source, side)
            if seen.box is None:
                raise InstallError(tr("« {0} » est entièrement transparente : choisissez une autre image.", source.origin.label))
            image = shrink(image, side)
            figure = None
            if seen.transparent:
                image = without_dust(image)
                figure = find_figure(image)
            self._opened[key] = _Opened(source, image, seen, figure.scaled(seen.size) if figure is not None else None)
        return self._opened[key]

    def drop(self, source: SpriteSource) -> None:
        """Oublie cette image : ouverte en grand, elle pèse lourd."""
        for key in [key for key in self._opened if key[0] == id(source)]:
            del self._opened[key]

    def study(self, choices: Iterable[tuple[Slot, SpriteSource]], side: int = 1 << 16) -> None:
        """Mesure ces images avant de les placer : celles d'un même personnage auront toutes la même taille en jeu."""
        found: dict[str, list[Measure]] = {}
        seen: set[int] = set()
        for slot, source in list(choices):
            if self._cancel.cancelled:
                return
            if slot.kind not in TALL or id(source) in seen or source.fits(slot, self.target.file_for(slot)):
                continue
            seen.add(id(source))
            try:
                opened = self._open(source, side)
            except (SamError, OSError):
                continue  # l'erreur sera expliquée quand on voudra la placer
            if opened.figure is not None:
                found.setdefault(source.family, []).append(measure(opened.figure))
        for family, measures in found.items():
            self._company.setdefault(family, []).extend(measures)

    def frame(self, slot: Slot, source: SpriteSource, tweak: Tweak | None = None, side: int = 1 << 16) -> Framing:
        """Cadrage automatique de cette image à cet emplacement."""
        opened, reference = self._open(source, side), self._reference(slot)
        known = measure(opened.figure) if slot.kind in TALL and opened.figure is not None else None
        if _repainted(opened, reference):
            size, frame = opened.seen.size, reference.size
            return Framing(as_drawn(size, frame) if slot.kind in TALL else untouched(size, frame), Tweak(), known)
        if slot.kind in TALL:
            auto = self._in_full(slot, source, opened, reference, known)
        elif source.kind == slot.kind:
            auto = untouched(opened.seen.size, reference.size)  # dessinée pour cet emplacement par l'auteur du pack
        elif opened.figure is None:
            auto = covering(opened.seen.size, reference.size)  # image avec décor : elle occupe tout le cadre
        elif slot.kind in _BUSTS:
            auto = self._as_bust(slot, opened.figure, reference)
        elif slot.kind in _FACES:
            auto = around(face_box(opened.figure, _scaled(head_box(opened.image), opened.image, opened.seen.size)), reference.size)
        else:
            box = reference.figure.box if reference.figure is not None else (0, 0, *reference.size)
            auto = fitted(opened.figure.box, box, reference.size)
        if tweak is None and source.composed and slot.kind in TALL:
            tweak = as_drawn(opened.seen.size, reference.size).tweak_from(auto)
        elif tweak is None and slot.kind in TALL and opened.figure is not None:
            tweak = automatic_tweak(auto, opened.seen.box)
        return Framing(auto, tweak or Tweak(), known)

    def again(self, slot: Slot, source: SpriteSource, before: Framing | None, side: int = 1 << 16) -> Reframed | None:
        """« Tout recadrer automatiquement » : le personnage est aligné sur celui d'origine, même si l'auteur du pack l'avait placé
        autrement. None : fichier dessiné pour cet emplacement et utilisé tel quel, il n'y a rien à cadrer."""
        if before is None and source.fits(slot, self.target.file_for(slot)):
            return None
        opened, framing = self._open(source, side), self.frame(slot, source, None, side)
        if not _repainted(opened, self._reference(slot)):
            framing = replace(framing, tweak=automatic_tweak(framing.auto, opened.seen.box) if opened.figure is not None else Tweak())
        if before is None:
            return Reframed(framing, True, False)
        usual = [Tweak()]
        if source.composed and slot.kind in TALL:  # placée par l'auteur du pack, et non par le joueur
            usual.append(as_drawn(opened.seen.size, framing.auto.size).tweak_from(before.auto))
        return Reframed(
            framing, not framing.placement.close(before.placement), not any(before.tweak.close(tweak) for tweak in usual)
        )

    def _in_full(
        self, slot: Slot, source: SpriteSource, opened: _Opened, reference: Reference, known: Measure | None
    ) -> Placement:
        """Sprite de procès : personnage en pied."""
        usual = self._usual_place(slot, reference)
        if opened.figure is None:  # image avec décor : elle reste entière
            return contained(opened.seen.size, reference.size, max(0.0, usual.eyes - EYES * usual.head), usual.floor)
        known = known or measure(opened.figure)
        company = self._company.get(source.family) or [known]
        if not opened.figure.cut:
            return automatic(opened.figure, reference.figure, usual, company)
        cuts = self._cuts.setdefault(source.family, [])  # bustes déjà placés : les suivants auront exactement leur échelle
        auto = automatic(opened.figure, reference.figure, usual, [*company, *cuts])
        cuts.append(replace(known, placed=known.head * auto.zoom))
        return auto

    @staticmethod
    def _as_bust(slot: Slot, figure: Figure, reference: Reference) -> Placement:
        """Interruption, objection : le visage prend la place de celui de l'image d'origine. Une mascotte y tient tout entière."""
        width, height = reference.size
        original = reference.figure
        if not figure.human:
            return fitted(figure.box, original.box if original is not None else (0, 0, width, height), reference.size)
        if original is not None and not 0.14 * height <= original.head.size <= 0.6 * height:
            original = None  # composition dont on ne sait pas lire le visage
        usual = Usual.of([original]) if original is not None else Usual(
            reference.size, 0.36 * height, float(height), 0.34 * height, width / 2 + 0.15 * height, True, 0.86 * height, width / 2,
        )
        bottom = _BAND_BOTTOM * height if slot.kind == "ct_argue" else float(height)
        return automatic(figure, original, replace(usual, cut=True), (), bottom)

    def render(
        self, slot: Slot, source: SpriteSource, side: int, tweak: Tweak | None = None, framing: Framing | None = None
    ) -> Proof:
        """Ce que le jeu affichera. ``side`` : plus grand côté voulu. ``framing`` : cadrage déjà connu."""
        if tweak is None and framing is None and source.fits(slot, self.target.file_for(slot)):
            image, seen = open_picture(source, side)
            return Proof(shrink(image, side), seen)
        opened = self._open(source, side)
        framing = framing or self.frame(slot, source, tweak, side)
        placement = framing.placement
        reduced = placement.scaled(min(1.0, side / max(placement.size)))
        shown = reduced.of_source(opened.image.width() / opened.seen.size[0])
        return Proof(paint(opened.image, shown, crisp=slot.kind in TALL), opened.seen, framing)

    def stage(
        self, slot: Slot, source: SpriteSource, side: int, framing: Framing | None = None
    ) -> tuple[Figure | None, QImage, Preview, Framing, Placement | None]:
        """De quoi régler le cadrage à la main : (repères de l'original, image du joueur, ses caractéristiques, cadrage,
        cadrage voulu par l'auteur du pack). Le cadrage part du placement automatique, même pour une image prête à l'emploi."""
        opened, reference = self._open(source, side), self._reference(slot)
        size = opened.seen.size
        drawn = as_drawn(size, reference.size) if slot.kind in TALL else untouched(size, reference.size)
        ours = framing or self.frame(slot, source, None, side)
        if framing is not None and slot.kind in TALL and (framing.measure is None or not framing.measure.outline):
            fresh = self.frame(slot, source, None, side)  # cadrage d'une version précédente : même image, mais « 100 % » est la taille d'aujourd'hui
            ours = Framing(fresh.auto, framing.placement.tweak_from(fresh.auto), fresh.measure)
        if framing is None and source.fits(slot, self.target.file_for(slot)):
            ours = Framing(ours.auto, drawn.tweak_from(ours.auto), ours.measure)
        return reference.figure, opened.image, opened.seen, ours, drawn if source.kind == slot.kind else None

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
            changes.append(SpriteChange(slot, self.target.file_for(slot), marked(source.origin, source.data), now_iso()))
            icon = icon_of(slot)
            if icon in self.target.images and icon not in choices and icon not in locked:
                origin = (icons or {}).get(icon, source).origin
                changes.append(SpriteChange(icon, self.target.images[icon], origin, now_iso(), follows=slot.key))
        return changes

    def check(self, choices: dict[Slot, SpriteSource], proofs: Mapping[Slot, Proof]) -> list[Issue]:
        """Ce qui risque de décevoir en jeu."""
        issues: list[Issue] = []
        known = {slot: proofs[slot] for slot in sorted(choices, key=lambda s: s.order) if slot in proofs}
        for slot, proof in known.items():
            label = choices[slot].origin.label
            if proof.seen.box is None:
                issues.append(Issue("warn", tr("« {0} » est entièrement transparente : elle sera invisible.", label)))
            elif not proof.seen.transparent and slot.kind in _CUT_OUT:
                issues.append(Issue("warn", tr("« {0} » a gardé son fond : un rectangle apparaîtra derrière le personnage.", label)))
            elif proof.blurry:
                size = proof.seen.size
                issues.append(Issue("info", tr("« {0} » est petite ({1} × {2}) : elle paraîtra floue.", label, size[0], size[1])))
        sides = [slot for slot, proof in known.items() if proof.cropped[0]]
        wide = [slot for slot in sides if known[slot].framing.tweak.wide]
        for slots, advice in (([s for s in sides if s not in wide], tr(", sauf si vous élargissez leur cadre")), (wide, "")):
            if slots:
                which = tr("Plus large que le cadre du jeu, même élargi") if slots is wide else tr("Plus large que le cadre du jeu")
                issues.append(Issue("info", tr("{0} : {1}. Ce qui dépasse sera coupé{2}.", which, describe_slots(slots, self.target), advice)))
        above = [slot for slot, proof in known.items() if proof.cropped[1]]
        if above:
            issues.append(Issue("info", tr("Coupé en haut par le cadre du jeu : {0}.", describe_slots(above, self.target))))
        return list(dict.fromkeys(issues))

    # ------------------------------------------------------------------ conversion

    def build(
        self, choices: dict[Slot, SpriteSource], *, icons: dict[Slot, SpriteSource] | None = None,
        locked: Collection[Slot] = (), framings: Mapping[Slot, Framing] | None = None,
    ) -> tuple[list[SpriteChange], dict[str, Payload]]:
        """(changements, fichiers à écrire). ``framings`` : cadrages déjà montrés au joueur, repris à l'identique."""
        framings = dict(framings or {})
        whole = complete_debate(choices, self.target)
        sources = (icons or {}) | whole
        changes: list[SpriteChange] = []
        files: dict[str, Payload] = {}
        converted: dict[str, QImage] = {}
        faces: dict[str, Figure] = {}  # où se trouve le personnage dans ces images
        self.study([(slot, source) for slot, source in whole.items() if slot not in framings])
        outline = self.outline(choices, icons=icons, locked=locked)
        for index, change in enumerate(outline):
            self._cancel.raise_if_cancelled()
            self._reporter.progress(index / len(outline), tr("Conversion : {0}", change.slot.label))
            framing = None
            if change.slot not in sources:  # petite icône à découper dans la nouvelle expression
                main = Slot.parse(change.follows)
                assert main is not None
                picture = converted.get(change.follows) or read_image(sources[main].read())
                box = face_box(faces.get(change.follows) or find_figure(picture), head_box(picture))
                written = self._write(change.slot, head_icon(picture, self._reference(change.slot).size, box))
            else:
                source = sources[change.slot]
                written, image, framing = self._convert(change.slot, source, framings.get(change.slot))
                if image is not None:
                    converted[change.slot.key] = image
                    opened = self._opened.get((id(source), 1 << 16))
                    if opened is not None and opened.figure is not None and framing is not None:
                        faces[change.slot.key] = figure_in_frame(opened.figure, framing.placement)
                self._opened.pop((id(source), 1 << 16), None)  # une image en pleine définition pèse lourd
            files |= written
            extra = tuple(path for path in written if path != change.path)
            changes.append(replace(change, applied_at=now_iso(), extra=extra, framing=framing))
        return changes, files

    def _convert(
        self, slot: Slot, source: SpriteSource, framing: Framing | None
    ) -> tuple[dict[str, Payload], QImage | None, Framing | None]:
        """(fichiers à écrire, image convertie si elle a dû l'être, son cadrage)."""
        path = self.target.file_for(slot)
        if framing is None and source.fits(slot, path):
            assert isinstance(source.data, tuple)
            read_info(source.data[0].head(source.data[1], HEAD_SIZE))  # refuse une image abîmée
            files: dict[str, Payload] = {path: source.data}
            relief = self.target.reliefs.get(slot)
            if source.relief is not None:
                files[relief or f"{path.removesuffix('.vtf')}_n.vtf"] = source.relief
            elif relief is not None:
                files[relief] = flat_normal_map()
            return files, None, None
        proof = self.render(slot, source, 1 << 16, framing=framing)
        return self._write(slot, proof.image), proof.image, proof.framing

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
