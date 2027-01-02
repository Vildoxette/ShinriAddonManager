"""Remplacer un objet 3D du jeu (décor, objet tenu en main, véhicule) par celui d'un addon.

Même méthode que pour un personnage, sans squelette à accorder : le modèle de l'addon prend le chemin de l'original, et ses
textures vont dans un dossier à lui. Ce que le jeu décide (où se trouve l'objet, ce qu'il fait, sa forme pour les collisions) ne
change pas : seule son apparence est remplacée, sur ce PC.

Il garde à peu près la taille de l'original, et cache à peu près autant : une armoire minuscule ou trouée ne cacherait plus personne. Une porte a
exactement la même taille, et cache tout ce que l'original cachait : un trou suffirait à voir qui est derrière (``fair_play.py``).
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass, field, replace
from typing import Iterable

import numpy as np

from ..i18n import decimal, tr
from .content import Content
from .drawing import Read, Shape, middle_of, outlines, shape_of
from .engine_check import refusal
from .errors import InstallError, SamError
from .fair_play import BIGGEST, LEAST_HIDDEN, SMALLEST, UnfairError, near, watched
from .folder_swap import Payload
from .game_files import GameFiles
from .materials import MaterialCollector
from .mdl import Model, parse_model
from .models import GEOMETRY, MESHES, Issue, companions
from .resize import Resize, resized, stubborn
from .stand_in import original_model, stand_in

_HAND = "valvebiped.bip01_r_hand"
_WORTH_HIDING = 600.0  # unités du jeu au carré, soit 45 cm de côté environ : plus petit, l'original ne cachait rien
_SAME = 0.07  # une porte : écart de taille que l'on ne remarque pas
_GAP = 0.01  # une porte : part du bord que l'on peut découvrir, pour une poignée ou un arrondi
_RIM, _CRACK = 3, 2  # points : largeur de ce bord ; au milieu, un trou plus grand que cela laisserait voir
_THIN = 0.35  # une porte vue par la tranche cache bien moins que de face : elle peut être un peu plus en avant
_LEANING = 0.12  # part de l'objet : plus près que cela de son origine, c'est par ce côté qu'il est posé, accroché ou appuyé


@dataclass
class Thing:
    """Tout ce qu'il faut mettre en place, et ce que le joueur doit savoir."""

    files: dict[str, Payload]
    issues: list[Issue] = field(default_factory=list)
    size: float = 0.0  # par rapport à l'original ; 0 : celle que son auteur lui a donnée
    stuck: str = ""  # pourquoi sa taille ne peut pas changer
    shape: Shape | None = None  # tel qu'on le verra en jeu. None : illisible
    original: Shape | None = None


def reader(contents: Iterable[Content], game: GameFiles):  # noqa: ANN201
    """Lit un fichier là où le jeu le trouverait : dans l'addon, sinon dans son propre contenu. None s'il n'existe pas."""
    contents = list(contents)

    def read(path: str) -> bytes | None:
        source = next((c for c in contents if path in c), None) or game.original(path)
        return source.read(path) if source is not None else None

    return read


def build_thing(contents: list[Content], path: str, target: str, game: GameFiles, size: float | None = 0.0) -> Thing:
    """Prépare le modèle ``path`` pour qu'il prenne la place de ``target``. Lève SamError s'il est inutilisable.

    ``size`` : 1 pour la taille de l'original, 1.5 pour moitié plus grand, 0 pour laisser celle de l'addon. None : au logiciel de
    choisir. Un objet bien plus grand ou plus petit que l'original est toujours ramené à une taille proche de la sienne. Lève UnfairError si
    ce n'est pas possible, ou si l'on verrait bien mieux derrière lui.
    """
    content = contents[0]
    model = parse_model(content.read(path))
    beside = companions(content, path)
    if GEOMETRY not in beside or not any(suffix in beside for suffix in MESHES):
        raise InstallError(
            tr("Il manque des fichiers à ce modèle : le jeu afficherait « ERROR » à sa place."),
            hint=tr("Un modèle va avec ses fichiers .vvd et .vtx, qui portent le même nom."),
        )
    available = lambda name: name in game or any(name in c for c in contents)  # noqa: E731
    collector = MaterialCollector(contents, available, f"sam/{zlib.crc32(target.encode()):08x}", game.source)
    files = stand_in(contents, path, model, target, game, collector, thing=True)
    found = Thing(files, shape=_shape(path, contents, game), original=_shape(target, (), game))
    ratio = _ratio(found)
    found.stuck = stubborn(parse_model(_whole(files[target]))) if ratio else tr("La taille de l'original est inconnue.")
    strict = watched(target)
    size = _fair_size(size, ratio) if not (strict and ratio) else 1.0
    if size and not found.stuck:
        _put_to_size(found, target, size, held=_is_held(game, target))
    reason = refusal(_whole(files[target]))
    if reason:
        raise InstallError(tr("Le jeu refuserait ce modèle : il afficherait « ERROR » à sa place."), detail=reason)
    _stay_fair(found, reader(contents, game), reader((), game), strict)
    found.files |= collector.result.files
    lost = collector.result.missing_materials + collector.result.missing_textures
    if lost:
        found.issues.append(Issue("warn", tr(
            "{0} {0|texture introuvable|textures introuvables}, par ex. « {1} » : une partie de l'objet peut s'afficher en damier rose et noir.",
            len(lost), lost[0].rsplit("/", 1)[-1],
        )))
    found.issues += _differences(found, ratio, model, target, game)
    return found


# --------------------------------------------------------------------------- taille


def _shape(path: str, contents: Iterable[Content], game: GameFiles) -> Shape | None:
    try:
        return shape_of(path, reader(contents, game))
    except SamError:
        return None


def _ratio(found: Thing) -> float:
    """Combien de fois le nouvel objet est plus grand que l'original. 0 : on ne sait pas."""
    if found.shape is None or found.original is None:
        return 0.0
    mine, theirs = max(found.shape.size), max(found.original.size)
    return mine / theirs if mine > 0 and theirs > 0 else 0.0


def _fair_size(size: float | None, ratio: float) -> float:
    """Taille à donner à l'objet : celle que l'on demande, si elle reste proche de l'original."""
    if size is None:
        return 0.0 if not ratio or near(ratio) else 1.0
    wanted = size or ratio  # 0 : celle de l'addon
    return size if not wanted or near(wanted) else min(max(wanted, SMALLEST), BIGGEST)


def _stay_fair(found: Thing, read: Read, read_original: Read, strict: bool) -> None:
    """Lève UnfairError si ce nouvel objet donnerait un avantage. ``strict`` : une porte, ou ce qui cache un joueur comme elle."""
    size = _ratio(found)
    if not size:
        if found.original is not None and max(found.original.size) > 0:
            raise UnfairError(tr("Cet objet est vide ou abîmé : on verrait au travers."))
        if strict:
            raise UnfairError(tr("L'original est illisible : impossible de savoir si cet objet cacherait autant que lui."))
        return  # rien à comparer
    if abs(size - 1) > _SAME if strict else not near(size):
        raise UnfairError(
            tr("Cet objet est {0} fois plus grand que l'original, et sa taille ne peut pas changer : il se verrait de trop loin.", _times(size)) if size > 1
            else tr("Cet objet est {0} fois plus petit que l'original, et sa taille ne peut pas changer : on verrait derrière.", _times(1 / size)),
            hint=found.stuck,
        )
    assert found.shape is not None and found.original is not None
    extent = max(*found.shape.size, *found.original.size)
    before, area = outlines(found.original, read_original, extent)
    if not strict and max(view.sum() for view in before) * area < _WORTH_HIDING:
        return
    after, _area = outlines(found.shape, read, extent, middle_of(found.original) if strict else None)
    widest = max(view.sum() for view in before)
    if any(_uncovers(new, old, old.sum() < _THIN * widest) if strict else old.sum() * area >= _WORTH_HIDING and new.sum() < LEAST_HIDDEN * old.sum() for new, old in zip(after, before)):
        raise UnfairError(
            tr("On verrait mieux derrière cet objet que derrière l'original, ce qui pourrait donner un avantage sur les autres joueurs."),
            hint=tr("Choisissez-en un qui couvre toute la surface de l'original, sans trou ni vitre.") if strict
            else tr("Choisissez un objet plus large, ou moins transparent."),
        )


def _uncovers(new: np.ndarray, old: np.ndarray, thin: bool) -> bool:
    """Vrai si l'on voit, à travers ``new``, une partie de ce que ``old`` cachait. ``thin`` : vus par la tranche."""
    seen = ~_grown(new, _RIM if thin else 0)
    edge, middle = ~_grown(~old, 1), ~_grown(~old, _RIM)
    return bool((edge & seen).sum() > _GAP * edge.sum() + 1 or (middle & seen).sum() > _CRACK)


def _grown(mask: np.ndarray, points: int) -> np.ndarray:
    """La même forme, plus large de quelques points de chaque côté."""
    for _ in range(points):
        mask = mask | np.roll(mask, 1, 0) | np.roll(mask, -1, 0) | np.roll(mask, 1, 1) | np.roll(mask, -1, 1)
    return mask


def unfair(contents: list[Content], path: str, game: GameFiles) -> bool:
    """Vrai si ce modèle, qu'un addon met à la place de celui du jeu qui porte le même nom, donnerait un avantage."""
    try:
        found = Thing({}, shape=_shape(path, contents, game), original=_shape(path, (), game))
        _stay_fair(found, reader(contents, game), reader((), game), watched(path))
    except UnfairError:
        return True
    return False


def _whole(payload: Payload) -> bytes:
    return payload if isinstance(payload, bytes) else payload[0].read(payload[1])


def _is_held(game: GameFiles, target: str) -> bool:
    original = original_model(game, target)
    return original is not None and original.has_bone(_HAND)


def _put_to_size(found: Thing, target: str, size: float, *, held: bool) -> None:
    assert found.shape is not None and found.original is not None
    change = _fit(found.shape, found.original, size, held)
    vertices = target.removesuffix(".mdl") + GEOMETRY
    if not change.neutral:
        found.files[target], found.files[vertices] = resized(_whole(found.files[target]), _whole(found.files[vertices]), change)
        found.shape = replace(found.shape, places=change.apply(found.shape.places))
    found.size = size


def _fit(mine: Shape, theirs: Shape, size: float, held: bool) -> Resize:
    """Même encombrement que l'original (``size`` fois), et même place : posé, accroché ou appuyé par le même côté, sinon centré sur
    lui. Un objet tenu en main garde la sienne : c'est la main qui le porte."""
    scale = size * max(theirs.size) / max(mine.size)
    if held:
        return Resize(scale)
    (low, high), (their_low, their_high) = (np.array([s.places.min((0, 1)), s.places.max((0, 1))]) for s in (mine, theirs))
    shift = []
    for axis in range(3):
        near = _LEANING * max(their_high[axis] - their_low[axis], 1e-6)
        if abs(their_low[axis]) > near and abs(their_high[axis]) <= near:  # accroché au plafond, ou appuyé de ce côté
            shift.append(their_high[axis] - scale * high[axis])
        elif axis == 2 or abs(their_low[axis]) <= near:
            shift.append(their_low[axis] - scale * low[axis])
        else:
            shift.append((their_low[axis] + their_high[axis] - scale * (low[axis] + high[axis])) / 2)
    return Resize(float(scale), (float(shift[0]), float(shift[1]), float(shift[2])))


def _times(ratio: float) -> str:
    """« 3 », « 1,5 »."""
    return decimal(f"{ratio:.1f}".removesuffix(".0") if ratio < 10 else str(round(ratio)))


def _differences(found: Thing, ratio: float, model: Model, target: str, game: GameFiles) -> list[Issue]:
    """Ce qui peut surprendre en jeu, quand le nouvel objet n'est pas fait comme l'original."""
    original = original_model(game, target)
    if original is None:
        return []
    issues = []
    if ratio and not near(ratio):
        issues.append(Issue("info", (
            tr("Il était {0} fois plus grand que l'original : il a été réduit.", _times(ratio)) if ratio > 1
            else tr("Il était {0} fois plus petit que l'original : il a été agrandi.", _times(1 / ratio))
        )))
    if original.has_bone(_HAND) and not model.has_bone(_HAND):
        issues.append(Issue("warn", tr("Cet objet se tient en main, et le nouveau modèle n'est pas prévu pour : il peut être mal placé dans la main.")))
    if original.sequences > 1 and model.sequences < original.sequences:
        issues.append(Issue("info", tr("L'original est animé. Le nouveau modèle a moins d'animations : il peut rester immobile.")))
    return issues
