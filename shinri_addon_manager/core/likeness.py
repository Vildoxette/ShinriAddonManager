"""Un remplacement aide-t-il à tricher ? On le compare au fichier du jeu, quand celui-ci sert pendant la partie (``fair_play.py``).

Un **son** peut être très différent, mais garde à peu près la durée et le volume de l'original. Le volume ne suffit pas : à volume égal, un bip aigu
s'entend de plus loin qu'un bruit sourd. On compare donc ce que l'oreille perçoit, hauteur par hauteur, et l'on baisse ce qui percerait. Il ne peut pas
non plus être muet, ou bien plus court : on entendrait mieux tout le reste.

Une **image** peut aussi être très différente. On ne refuse que celle qui aide à tricher : vide ou trouée, elle laisserait voir ce que l'originale cache,
où que ce soit ; plus claire, une lampe éclairerait mieux ; et ce que l'on cherche, empreinte ou piège, ne doit pas sauter aux yeux.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

import numpy as np
from numpy.fft import rfft, rfftfreq
from PySide6.QtGui import QImage

from ..i18n import tr
from .content import Content
from .errors import SamError
from .fair_play import UnfairError, lamp, on_screen, sought, watched
from .images import from_rgba, shrink, to_rgba
from .materials import look_of
from .sound_edit import Cut, SoundEdit, amplified, like_original, prepared, trimmed, wanted_gain
from .sounds import MAX_GAIN, Sound, SoundInfo
from .sprite_builder import frames_of, load_preview

# --------------------------------------------------------------------------- sons

_PITCHES = np.array([90, 180, 355, 710, 1400, 2800, 5600, 11200])  # Hz : frontières entre les hauteurs comparées, d'octave en octave
_EAR = np.array([-26.0, -16.0, -9.0, -3.0, 0.0, 1.0, 1.0, -1.0, -7.0])  # dB : l'oreille entend moins bien les graves (courbe A)
_SHRILL = 4  # première hauteur qui perce : au-dessus de 710 Hz
_MOMENT, _GRAIN = 0.2, 0.02  # secondes
_SILENCE = -60.0  # dB
_GONE = 40.0  # dB sous le moment le plus fort : il est fini
_FAINT = 30.0  # dB : il ne couvre plus les autres bruits

_ABOVE, _BESIDE = 6.0, 12.0  # dB : une hauteur peut dépasser un peu l'original ; nouvelle, elle reste loin sous l'ensemble
_LOUDER, _WEAKER, _SOFTER = 3.0, 13.0, 6.0  # dB : trop fort, trop faible (sous ``_BESIDE``, sinon un bip ramené à sa limite serait refusé ou non
# selon l'arrondi), et jusqu'où le joueur peut baisser le sien
_DEEPER = 6.0  # dB : à volume perçu égal, un son grave a besoin de plus de puissance
_SHORTER = 1 / 3
_PADDING = 0.1  # secondes : ce qu'un fichier MP3 ajoute à la fin
_BLANK = 30  # secondes : on ne cherche pas plus loin la fin d'un blanc, une longue musique prendrait du temps
_UNHEARD = 0.5  # dB : en dessous, on garde le fichier tel quel plutôt que de le recompresser
_ENOUGH = 120  # moments à étudier : au-delà, une longue musique prendrait du temps pour le même résultat


@dataclass(frozen=True)
class Heard:
    """Ce que l'oreille retient d'un son."""

    level: float  # volume moyen, en dB ; -inf : silence
    volume: float  # le même, tel qu'on le perçoit
    pitches: tuple[float, ...]  # le même, pour chaque hauteur, des graves aux aigus
    start: float  # instant (s) où on commence à l'entendre
    end: float  # instant (s) où il s'éteint
    seconds: float  # temps pendant lequel il couvre les autres bruits
    span: float  # durée du fichier
    loops: bool

    @classmethod
    def of(cls, sound: Sound) -> "Heard":
        samples, rate, info = sound.samples, sound.info.rate, sound.info
        grains = _levels(samples, max(1, round(rate * _GRAIN)))
        loudest = float(grains.max())
        if math.isinf(info.loudness) or loudest <= _SILENCE:
            return cls(-math.inf, -math.inf, (-math.inf,) * len(_EAR), 0.0, 0.0, 0.0, info.seconds, info.loop is not None)
        present, covering = (np.flatnonzero(grains > max(loudest - below, _SILENCE)) for below in (_GONE, _FAINT))
        pitches = info.loudness + 10 * np.log10(np.maximum(_shares(samples, rate), 1e-12)) + _EAR
        return cls(
            info.loudness, 10 * math.log10(float((10 ** (pitches / 10)).sum())), tuple(pitches.tolist()),
            int(covering[0]) * _GRAIN, min(info.seconds, (int(present[-1]) + 1) * _GRAIN), len(covering) * _GRAIN,
            info.seconds, info.loop is not None,
        )


def _levels(samples: np.ndarray, block: int) -> np.ndarray:
    """Volume (dB) de chaque petit morceau."""
    starts = np.arange(0, len(samples), block)
    power = np.add.reduceat(np.square(samples).mean(axis=1, dtype=np.float64), starts) / np.diff(np.append(starts, len(samples)))
    return 10 * np.log10(np.maximum(power, 1e-12))


def _shares(samples: np.ndarray, rate: int) -> np.ndarray:
    """Part de chaque hauteur dans ce son, aux moments qui font son volume (les mêmes que ``loudness``)."""
    block = max(1, round(rate * _MOMENT))
    levels = _levels(samples, block)
    power = 10 ** (levels / 10)
    heard = levels > _SILENCE
    average = 10 * math.log10(float(power[heard].mean())) if heard.any() else _SILENCE
    where = np.searchsorted(_PITCHES, rfftfreq(block, 1 / rate))
    energy = np.zeros(len(_EAR))
    chosen = np.flatnonzero(levels > average - 10)
    for number in chosen[:: math.ceil(len(chosen) / _ENOUGH) or 1]:
        spectrum = rfft(samples[number * block : (number + 1) * block], block, axis=0)
        energy += np.bincount(where, (spectrum.real**2 + spectrum.imag**2).sum(axis=1), len(_EAR))
    return energy / max(float(energy.sum()), 1e-30)


def _ceilings(original: Heard) -> np.ndarray:
    """Volume à ne pas dépasser, pour chaque hauteur qui perce."""
    return np.maximum(np.array(original.pitches[_SHRILL:]) + _ABOVE, original.volume - _BESIDE)


def settled(path: str, sound: Sound, original: Sound | None, edit: SoundEdit, level: bool, gain: float | None = None) -> tuple[Sound, float]:
    """(son tel qu'on l'entendra en jeu à la place de ``path``, correction de volume). ``original`` : celui du jeu, tel qu'il le joue ; None :
    inconnu. ``gain`` : correction déjà connue (pack reçu). Lève UnfairError s'il sert pendant la partie et aiderait à tricher quoi que l'on règle."""
    if not watched(path):
        return prepared(sound, original.info if original is not None else sound.info, edit, level, gain)
    if original is None:
        raise UnfairError(tr("L'original est illisible : impossible de savoir si ce son donnerait un avantage."))
    return reined_in(sound, original.info, Heard.of(original), edit, level, gain)


def reined_in(
    sound: Sound, like: SoundInfo, original: Heard, edit: SoundEdit, level: bool, gain: float | None = None
) -> tuple[Sound, float]:
    """(son tel qu'on l'entendra en jeu, correction de volume), ramené à la durée et au volume de l'original. Lève UnfairError si cela ne suffit
    pas."""
    kept = trimmed(sound, edit)
    longest, hint = 1.05 * original.end + 0.05, None
    if like.loop is None and kept.info.seconds > longest + _PADDING:
        first = max(0.0, _start(kept) - original.start - _GRAIN)  # souvent, un fichier commence par un blanc : il prendrait la place du son
        fade = min(0.25, longest / 4) if first + longest < kept.info.seconds else 0.0
        kept = trimmed(kept, SoundEdit((Cut(first, first + longest),), fade_out=fade))
        hint = tr("Gardez un autre passage de votre son.")
    kept = like_original(kept, like, len(kept.samples) == len(sound.samples))
    mine = Heard.of(kept)
    if math.isinf(mine.volume) or math.isinf(original.volume):
        raise UnfairError(unlike(sound_gap(mine, original)))
    shrill = float(np.min(_ceilings(original) - np.array(mine.pitches[_SHRILL:])))
    most = min(original.level - mine.level + _DEEPER, original.volume - mine.volume, shrill, MAX_GAIN)
    wanted = wanted_gain(kept.info, like, edit, level) if gain is None else gain
    gain = round(min(most, max(wanted, original.volume - mine.volume - _SOFTER)), 2)
    if abs(gain) < _UNHEARD:
        gain = 0.0
    ready = amplified(kept, gain)
    gap = sound_gap(Heard.of(ready), original)
    if gap:
        raise UnfairError(unlike(
            tr("il est bien plus aigu que l'original, et s'entendrait de plus loin.") if most == shrill and mine.volume + gain < original.volume - _WEAKER else gap
        ), hint=hint)
    return ready, gain


def _start(sound: Sound) -> float:
    """Instant (s) où on commence à l'entendre."""
    grains = _levels(sound.samples[: _BLANK * sound.info.rate], max(1, round(sound.info.rate * _GRAIN)))
    return int(np.argmax(grains > max(float(grains.max()) - _FAINT, _SILENCE))) * _GRAIN


def sound_gap(mine: Heard, original: Heard) -> str:
    """Pourquoi ce son aiderait à tricher. Vide : il n'y aide pas."""
    if math.isinf(original.volume):
        return "" if math.isinf(mine.volume) else tr("l'original est muet.")
    if mine.volume < original.volume - _WEAKER:
        return tr("il est muet, ou bien plus faible que l'original : on entendrait mieux les autres bruits.")
    if mine.loops != original.loops:
        return tr("l'original tourne en boucle, et pas lui.") if original.loops else tr("il tourne en boucle, et pas l'original.")
    if not original.loops and mine.end > 1.25 * original.end + 0.25:
        return tr("il est bien plus long que l'original.")
    lasting = mine.seconds / max(mine.span, 1e-6) * original.span if original.loops else mine.seconds  # en boucle : la part du temps où on l'entend
    if lasting < _SHORTER * original.seconds:
        return tr("il est bien plus court que l'original : on entendrait mieux les autres bruits.")
    if max(mine.volume - original.volume, mine.level - original.level - _DEEPER) > _LOUDER:
        return tr("il est bien plus fort que l'original.")
    if (np.array(mine.pitches[_SHRILL:]) > _ceilings(original) + _LOUDER).any():
        return tr("il est bien plus aigu que l'original, et s'entendrait de plus loin.")
    return ""


def unlike(gap: str) -> str:
    return tr("Ce son pourrait donner un avantage : {0}", gap)


# --------------------------------------------------------------------------- images

SIDE = 128  # points : assez pour comparer deux images
_FRAMES = 24  # images lues, au plus, dans une texture animée
_COARSE, _FINE = 12, 48  # cases comparées, dans chaque sens ; plus petites pour ce qui couvre l'écran, où un petit trou suffit
_EMPTY, _FULL = 0.02, 0.98  # opacité d'une image vide, et d'une image pleine
_LESS, _LESS_ON_SCREEN, _DIMMER = 0.25, 0.1, 0.4  # part de ce que l'originale cachait que l'on peut perdre. Lumière : une autre teinte est plus sombre
_BRIGHTER = 0.25  # part de lumière en plus
_LIGHT = np.array([0.3, 0.59, 0.11], np.float32)
_FLOORS = (0.12, 0.35, 0.6)  # clarté d'un sol ou d'un mur : sombre, moyen, clair
_STRIKING, _NOTICED = 1.35, 0.15  # une chose que l'on cherche peut se voir un peu mieux, surtout si l'originale se voyait à peine

Find = Callable[[str], Content | None]  # où lire un fichier du jeu


def check_picture(path: str, image: QImage, find: Find, ready: tuple[Content, str] | None = None) -> None:
    """Lève UnfairError si cette image, telle que le jeu l'affichera à la place de ``path``, aiderait à tricher. ``ready`` : le fichier d'un
    addon, utilisé tel quel."""
    if watched(path):
        gap = picture_gap(_frames(*ready) if ready is not None else [image], _originals(path, find), path, _adds(path, find))
        if gap:
            raise UnfairError(tr("Cette image pourrait donner un avantage : {0}", gap))


def images_gap(content: Content, name: str, path: str, find: Find) -> str:
    """Pourquoi l'image ``name`` d'un addon aiderait à tricher, à la place de celle du jeu, ``path``. Vide : elle n'y aide pas."""
    return picture_gap(_frames(content, name), _originals(path, find), path, _adds(path, find))


def picture_gap(new: list[QImage], old: list[QImage], path: str, added: bool | None = None) -> str:
    """Pourquoi cette image aiderait à tricher. Vide : elle n'y aide pas, même si elle n'a rien à voir avec l'originale. Une texture animée a
    plusieurs images. ``path`` : le fichier du jeu, qui dit à quoi elle sert. ``added`` : le jeu ajoute sa lumière à ce qu'il y a derrière, au lieu
    de le cacher ; None : on ne sait pas."""
    theirs = [_seen(one) for one in old]
    flat = max(float(one[..., 3].max()) for one in theirs) < _EMPTY  # transparence inutilisée par le jeu : seules les couleurs comptent
    if flat:
        theirs = [_seen(one, flat=True) for one in old]
    mine = [_seen(one, flat=flat) for one in new]
    if lamp(path):
        was, now = (_spread([one[..., :3] @ _LIGHT * one[..., 3] for one in some], _COARSE) for some in (theirs, mine))
        return tr("elle éclaire bien plus que l'originale.") if np.clip(now - was, 0, None).mean() > _BRIGHTER * was.mean() + 0.03 else ""
    if sought(path):
        before, size = _noticed(theirs), float(np.mean([one[..., 3].mean() for one in theirs]))
        return tr("elle se voit bien mieux que l'originale.") if _noticed(mine) > max(_STRIKING * before, before + _NOTICED * size) + 0.01 else ""
    if added is None:
        added = min(float(one[..., 3].min()) for one in theirs) > _FULL  # un effet est rarement un rectangle plein : il ne fait qu'éclairer
    screen = on_screen(path)
    was, now = (
        _spread([one[..., 3] * one[..., :3].max(axis=-1) if added else one[..., 3] for one in some], _FINE if screen else _COARSE) for some in (theirs, mine)
    )
    lost, least = float(np.clip(was - now, 0, None).mean()), _DIMMER if added else _LESS_ON_SCREEN if screen else _LESS
    if lost > least * float(was.mean()) + 0.02 or screen and now[1] < 0.6 * was[1] - 0.02:
        return tr("elle laisse voir ce que l'originale cache.")
    return ""


def _originals(path: str, find: Find) -> list[QImage]:
    source = find(path)
    try:
        if source is not None:
            return _frames(source, path)
    except (SamError, OSError):
        pass
    raise UnfairError(tr("L'originale est illisible : impossible de savoir si cette image donnerait un avantage."))


def _adds(path: str, find: Find) -> bool | None:
    """Voir ``added`` dans ``picture_gap`` : c'est la matière du même nom qui le dit."""
    beside = path[: path.rfind(".")] + ".vmt"
    source = find(beside)
    if source is None:
        return None
    look = look_of(source.read(beside).decode("latin-1"), lambda name: given.read(name) if (given := find(name)) is not None else None)
    return True if look.added else None if look.clear else False


def _frames(content: Content, path: str) -> list[QImage]:
    count = frames_of(content, path)
    return [load_preview(content, path, SIDE, frame) for frame in range(0, count, count // _FRAMES + 1)]


def _seen(image: QImage, *, flat: bool = False) -> np.ndarray:
    """(hauteur, largeur, RVBA), entre 0 et 1. ``flat`` : sans sa transparence."""
    if flat:
        pixels = bytearray(to_rgba(image))
        pixels[3::4] = b"\xff" * (len(pixels) // 4)
        image = from_rgba(image.width(), image.height(), bytes(pixels))
    image = shrink(image, SIDE)
    return np.frombuffer(to_rgba(image), np.uint8).reshape(image.height(), image.width(), 4).astype(np.float32) / 255


def _spread(frames: list[np.ndarray], cells: int) -> np.ndarray:
    """Valeurs de chaque case, toutes images confondues, de la plus faible à la plus forte : peu importe où, et quand."""
    return np.quantile(np.concatenate([_cells(one, cells).ravel() for one in frames]), np.linspace(0, 1, 201))


def _cells(values: np.ndarray, cells: int) -> np.ndarray:
    """Moyenne de chaque case."""
    for axis in (0, 1):
        length = values.shape[axis]
        starts = np.arange(cells) * length // cells
        counts = np.maximum(1, np.diff(np.append(starts, length)))
        values = np.add.reduceat(values, starts, axis=axis) / counts.reshape((-1, 1) if axis == 0 else (1, -1))
    return values


def _noticed(frames: list[np.ndarray]) -> float:
    """À quel point cette image se remarque sur un sol ou un mur : par son contraste, et par ses couleurs vives."""
    total = 0.0
    for one in frames:
        light, vivid = one[..., :3] @ _LIGHT, one[..., :3].max(axis=-1) - one[..., :3].min(axis=-1)
        total += sum(float((one[..., 3] * np.hypot(light - floor, vivid)).mean()) for floor in _FLOORS) / len(_FLOORS)
    return total / len(frames)
