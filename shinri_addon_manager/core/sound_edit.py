"""Découper un son et régler son volume.

Un réglage ne touche jamais au fichier du joueur : il dit quels morceaux garder et dans quel ordre, avec quels fondus, et de
combien monter ou baisser le volume. La même fonction prépare l'écoute dans le logiciel et le fichier du jeu : ce que le
joueur entend est ce qu'il aura.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Mapping

from .sounds import MAX_CUT, MAX_GAIN, Sound, SoundInfo, loudness, matching_gain

if TYPE_CHECKING:
    import numpy as np

SHORTEST = 0.02  # secondes : un morceau plus court ne s'entend pas
MAX_CUTS = 60
MAX_FADE = 20.0
MAX_VOLUME = 24.0
_SEAM = 0.006  # fondu très court à chaque raccord : couper au milieu d'une onde ferait un « clic »
_CEILING = 0.97
_CLICK = 0.02  # écart entre la fin et le début d'une boucle, à partir duquel la reprise s'entendrait
_MARGIN = 6.0  # dB : au-delà, retenir les pointes s'entendrait
_UNHEARD = 1.0  # dB : en dessous, on garde le volume du fichier plutôt que de le recompresser


@dataclass(frozen=True)
class Cut:
    """Morceau gardé, en secondes depuis le début du fichier."""

    start: float
    end: float

    @property
    def seconds(self) -> float:
        return max(0.0, self.end - self.start)


@dataclass(frozen=True)
class SoundEdit:
    cuts: tuple[Cut, ...] = ()  # dans l'ordre où on les entend ; aucun : tout le fichier
    fade_in: float = 0.0
    fade_out: float = 0.0
    volume: float = 0.0  # dB ajoutés à « même volume que l'original », ou au volume du fichier

    @property
    def shaped(self) -> bool:
        """Vrai si le son lui-même change, et pas seulement son volume."""
        return bool(self.cuts or self.fade_in or self.fade_out)

    @property
    def neutral(self) -> bool:
        return not self.shaped and not self.volume

    def to_json(self) -> dict:
        data: dict[str, Any] = {"cuts": [[round(c.start, 4), round(c.end, 4)] for c in self.cuts]} if self.cuts else {}
        return data | {key: round(value, 3) for key in ("fade_in", "fade_out", "volume") if (value := getattr(self, key))}

    @classmethod
    def load(cls, data: object) -> "SoundEdit":
        """Réglage vide si la description est absente ou inutilisable."""
        if not isinstance(data, Mapping):
            return cls()
        try:
            cuts = tuple(Cut(max(0.0, float(start)), float(end)) for start, end in data.get("cuts") or ())
            fades = [min(MAX_FADE, max(0.0, float(data.get(key) or 0.0))) for key in ("fade_in", "fade_out")]
            volume = min(2 * MAX_VOLUME, max(-2 * MAX_VOLUME, float(data.get("volume") or 0.0)))
        except (TypeError, ValueError):
            return cls()
        good = tuple(c for c in cuts if math.isfinite(c.end) and c.seconds >= SHORTEST)[:MAX_CUTS]
        return cls(good, *fades, volume)


def whole(edit: SoundEdit, seconds: float) -> bool:
    """Vrai si ces morceaux reviennent à garder tout le fichier."""
    return not edit.cuts or len(edit.cuts) == 1 and edit.cuts[0].start <= 0.001 and edit.cuts[0].end >= seconds - 0.001


def trimmed(sound: Sound, edit: SoundEdit) -> Sound:
    """Morceaux gardés, mis bout à bout, avec les fondus demandés."""
    import numpy as np

    if not edit.shaped:
        return sound
    rate, total = sound.info.rate, len(sound.samples)
    pieces = []
    for cut in edit.cuts or (Cut(0.0, sound.info.seconds),):
        first, last = max(0, round(cut.start * rate)), min(total, round(cut.end * rate))
        if last - first < 1:
            continue
        piece = sound.samples[first:last]
        seam = min(round(_SEAM * rate), len(piece) // 2)
        if seam and (first > 0 or last < total):
            piece = piece.copy()
            if first > 0:
                piece[:seam] *= _ramp(seam)
            if last < total:
                piece[-seam:] *= _ramp(seam)[::-1]
        pieces.append(piece)
    if not pieces:  # le fichier a changé depuis : mieux vaut tout garder que du silence
        pieces = [sound.samples]
    samples = np.concatenate(pieces) if len(pieces) > 1 else pieces[0].copy()
    for fade, start in ((edit.fade_in, True), (edit.fade_out, False)):
        length = min(len(samples), round(fade * rate))
        if length > 1:
            if start:
                samples[:length] *= _ramp(length)
            else:
                samples[-length:] *= _ramp(length)[::-1]
    return _measured(Sound(samples, replace(sound.info, loop=None)), samples)  # les instants du fichier ne sont plus les mêmes


def _ramp(length: int) -> "np.ndarray":
    """De 0 à 1, sans départ ni arrivée brusque."""
    import numpy as np

    return (0.5 - 0.5 * np.cos(np.pi * (np.arange(length, dtype=np.float32) + 0.5) / length))[:, None]


def _measured(sound: Sound, samples: "np.ndarray") -> Sound:
    import numpy as np

    info = replace(
        sound.info, seconds=len(samples) / sound.info.rate, loudness=loudness(samples, sound.info.rate),
        peak=float(np.abs(samples).max(initial=0.0)),
    )
    return Sound(samples, info)


def _reworked(sound: SoundInfo, original: SoundInfo) -> bool:
    """Vrai si ce son est sans doute l'original, retravaillé : il dure le même temps."""
    return abs(sound.seconds - original.seconds) <= 0.02 * original.seconds


def looping(sound: SoundInfo, original: SoundInfo, whole: bool = True) -> float | None:
    """Instant (s) où ce son doit reprendre une fois fini. None : il s'arrête, comme l'original. ``whole`` : on n'en a rien coupé."""
    if original.loop is None:
        return None
    if sound.loop is not None:  # le joueur a préparé sa boucle
        return sound.loop
    return original.loop if whole and _reworked(sound, original) else 0.0


def like_original(sound: Sound, original: SoundInfo, whole: bool = True) -> Sound:
    """Ce son, avec ce que le jeu attend à cet endroit : une boucle si l'original tourne en boucle, et la même chose dans les deux canaux
    si le jeu joue l'un de près et l'autre de loin."""
    import numpy as np

    samples, loop = sound.samples, looping(sound.info, original, whole)
    if original.split and samples.shape[1] == 2 and not (whole and _reworked(sound.info, original)):
        samples = np.repeat(samples.mean(axis=1, keepdims=True), 2, axis=1)
    if loop == 0.0 and sound.info.loop is None and float(np.abs(samples[-1] - samples[0]).max()) > _CLICK:
        seam = min(round(_SEAM * sound.info.rate), len(samples) // 2)
        if seam:
            samples = samples.copy()
            samples[:seam] *= _ramp(seam)
            samples[-seam:] *= _ramp(seam)[::-1]
    if samples is not sound.samples:
        return _measured(Sound(samples, replace(sound.info, loop=loop)), samples)
    return sound if loop == sound.info.loop else Sound(samples, replace(sound.info, loop=loop))


def amplified(sound: Sound, gain: float) -> Sound:
    """Même son, plus ou moins fort (en dB). Les pointes qui satureraient sont retenues, sans baisser tout le reste."""
    if not gain:
        return sound
    factor = 10 ** (gain / 20)
    if sound.info.peak * factor <= _CEILING:
        return _measured(sound, sound.samples * factor)
    return _measured(sound, _limited(sound.samples * factor, sound.info.rate))


def _limited(samples: "np.ndarray", rate: int) -> "np.ndarray":
    """Baisse le volume autour de chaque pointe, progressivement : on n'entend ni saturation, ni changement brusque."""
    import numpy as np

    block = max(1, rate // 1000)
    count = math.ceil(len(samples) / block)
    level = np.abs(samples).max(axis=1)
    peaks = np.maximum.reduceat(level, np.arange(0, len(level), block))
    needed = np.minimum(1.0, _CEILING / np.maximum(peaks, 1e-9))
    reach = 40  # blocs d'une milliseconde, avant et après la pointe
    padded = np.pad(needed, reach, constant_values=1.0)
    lowest = np.lib.stride_tricks.sliding_window_view(padded, 2 * reach + 1).min(axis=1)
    window = np.hanning(2 * (reach - 1) + 3)[1:-1]
    smooth = np.convolve(np.pad(lowest, reach - 1, mode="edge"), window / window.sum(), mode="valid")
    at = (np.arange(count) + 0.5) * block
    curve = np.interp(np.arange(len(samples)), at, smooth).astype(np.float32)
    return np.clip(samples * curve[:, None], -1.0, 1.0)


def wanted_gain(sound: SoundInfo, like: SoundInfo | None, edit: SoundEdit, level: bool) -> float:
    """Correction du volume (dB). ``level`` : partir du même volume que l'original."""
    gain = matching_gain(sound, like, _MARGIN) if level and like is not None else 0.0
    if abs(gain) < _UNHEARD and not edit.volume and not edit.shaped:
        gain = 0.0
    return round(min(MAX_GAIN + MAX_VOLUME, max(-MAX_CUT - MAX_VOLUME, gain + edit.volume)), 2)  # tel qu'il sera écrit dans un pack


def prepared(sound: Sound, like: SoundInfo | None, edit: SoundEdit, level: bool, gain: float | None = None) -> tuple[Sound, float]:
    """(son tel qu'on l'entendra en jeu, correction de volume). ``gain`` : correction déjà connue (pack reçu)."""
    kept = trimmed(sound, edit)
    if like is not None:
        kept = like_original(kept, like, len(kept.samples) == len(sound.samples))
    gain = wanted_gain(kept.info, like, edit, level) if gain is None else gain
    return amplified(kept, gain), gain


def compared(sound: SoundInfo, original: SoundInfo | None) -> float | None:
    """Écart de volume perçu avec l'original, en dB. None : l'un des deux est muet ou inconnu."""
    if original is None or math.isinf(sound.loudness) or math.isinf(original.loudness):
        return None
    return sound.loudness - original.loudness
