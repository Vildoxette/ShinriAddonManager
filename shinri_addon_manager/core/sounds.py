"""Sons du jeu : lecture, comparaison et conversion.

Le jeu attend un fichier du même nom que l'original : même format (MP3, OGG ou WAV), même fréquence, et un seul canal
quand l'original n'en a qu'un (sinon le son ne viendrait plus d'un endroit précis de la salle). Un fichier déjà conforme
est repris tel quel, sans perte. Les autres sont convertis avec la bibliothèque libre libsndfile.

Un WAV tourne en boucle dans le jeu quand il contient un repère (bloc « cue » ou « smpl »). Le remplacement en reçoit un si l'original
en a un, et perd les siens sinon : un repère oublié ferait tourner sans fin un son qui doit s'arrêter.
"""

from __future__ import annotations

import io
import math
import struct
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Callable

from ..i18n import decimal, tr
from .errors import SamError
from .reporter import CancelToken

if TYPE_CHECKING:
    import numpy as np

OPENABLE = (".mp3", ".ogg", ".wav", ".flac", ".opus", ".aif", ".aiff")
MAX_SECONDS = 20 * 60
_FORMATS = {".mp3": ("MP3", "MPEG_LAYER_III"), ".ogg": ("OGG", "VORBIS"), ".wav": ("WAV", "PCM_16")}
_BLOCK = 65536  # libsndfile ne supporte pas d'écrire un long OGG d'un seul coup
_SILENCE = -60.0
_LOUDEST = 0.97
MAX_GAIN = 20.0  # dB : au-delà, on n'amplifierait plus que du souffle
MAX_CUT = 40.0  # dB : un morceau très fort à la place d'un son très discret, comme de petites flammes


class UnreadableSoundError(SamError):
    """Son illisible, ou d'un format inconnu."""


@dataclass(frozen=True)
class SoundInfo:
    rate: int
    channels: int
    seconds: float
    kind: str  # « MP3 », « OGG »…
    loudness: float  # volume moyen perçu, en dB ; -inf : silence
    peak: float
    loop: float | None = None  # WAV : instant (s) où il reprend une fois fini ; None : il ne se joue qu'une fois
    split: bool = False  # le jeu joue un canal de près, et l'autre de loin

    @property
    def summary(self) -> str:
        kind = f"{duration(self.seconds)} · {self.kind} · {tr('mono') if self.channels == 1 else tr('stéréo')}"
        return kind if self.loop is None else f"{kind} · {tr('en boucle')}"


@dataclass(frozen=True)
class Sound:
    samples: "np.ndarray"  # (instants, canaux), entre -1 et 1
    info: SoundInfo


def duration(seconds: float) -> str:
    """« 2:05 », « 0:03 », ou « 0,4 s » pour un son très court."""
    if seconds < 1:
        return tr("{0} s", decimal(f"{seconds:.1f}"))
    whole = round(seconds)
    return f"{whole // 60}:{whole % 60:02}"


def read_sound(data: bytes) -> Sound:
    """Décode ce son en entier. Lève UnreadableSoundError."""
    import numpy as np
    import soundfile

    try:
        with soundfile.SoundFile(io.BytesIO(data)) as file:
            rate, channels, kind = file.samplerate, file.channels, file.format
            if file.frames > MAX_SECONDS * rate:
                raise UnreadableSoundError(tr("Ce son dure plus de {0} minutes : raccourcissez-le.", MAX_SECONDS // 60))
            if not 4000 <= rate <= 192000:
                raise UnreadableSoundError(tr("La fréquence de ce son n'est pas prise en charge."))
            samples = file.read(dtype="float32", always_2d=True)
    except (RuntimeError, ValueError, TypeError) as exc:  # LibsndfileError est une RuntimeError
        raise UnreadableSoundError(
            tr("Ce son est illisible."), detail=str(exc),
            hint=tr("Formats acceptés : MP3, OGG, WAV, FLAC, OPUS et AIFF. Convertissez les autres (M4A, WMA…) en MP3."),
        ) from exc
    if not len(samples):
        raise UnreadableSoundError(tr("Ce son est vide."))
    if channels > 2:
        samples = np.stack([samples[:, ::2].mean(axis=1), samples[:, 1::2].mean(axis=1)], axis=1)
    samples = np.nan_to_num(samples, copy=False)
    start = loop_of(data)
    return Sound(samples, SoundInfo(
        rate, samples.shape[1], len(samples) / rate, kind, loudness(samples, rate), float(np.abs(samples).max()),
        None if start is None else min(start, len(samples) - 1) / rate,
    ))


# --------------------------------------------------------------------------- boucles


def _chunks(data: bytes) -> list[tuple[bytes, int, int]]:
    """(nom, début, taille) de chaque bloc d'un WAV. Liste vide si ce n'en est pas un."""
    found: list[tuple[bytes, int, int]] = []
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return found
    at = 20
    while at <= len(data):
        size = min(struct.unpack_from("<I", data, at - 4)[0], len(data) - at)
        found.append((data[at - 8 : at - 4], at, size))
        at += size + (size & 1) + 8
    return found


def loop_of(data: bytes) -> int | None:
    """Instant (en échantillons) où le jeu fait reprendre ce WAV une fois fini, lu dans ses repères comme le fait le moteur du jeu.
    None : il ne se joue qu'une fois."""
    start = None
    for name, at, size in _chunks(data):
        if name == b"cue " and size >= 4:  # le premier repère est le début de la boucle
            start = struct.unpack_from("<I", data, at + 24)[0] if size >= 28 and struct.unpack_from("<I", data, at)[0] else None
        elif name == b"smpl" and size >= 60 and struct.unpack_from("<I", data, at + 28)[0]:
            kind, first = struct.unpack_from("<II", data, at + 40)
            start = first if kind == 0 else start  # 0 : boucle ordinaire, toujours dans le même sens
    return start


def with_loop(data: bytes, start: int | None) -> bytes:
    """Ce WAV, le son inchangé, avec un seul repère de boucle à cet instant (en échantillons), ou sans aucun."""
    chunks = _chunks(data)
    if not chunks or loop_of(data) == start:
        return data
    parts = []
    for name, at, size in chunks:
        if name not in (b"cue ", b"smpl"):
            parts.append(name + struct.pack("<I", size) + data[at : at + size] + b"\0" * (size & 1))
    if start is not None:
        parts.append(b"cue " + struct.pack("<III", 28, 1, 1) + struct.pack("<I4sIII", start, b"data", 0, 0, start))
    body = b"WAVE" + b"".join(parts)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def loudness(samples: "np.ndarray", rate: int) -> float:
    """Volume moyen perçu, en dB. Les silences ne comptent pas : sans cela, une réplique suivie d'un blanc paraîtrait
    moins forte que la même sans blanc."""
    import numpy as np

    block = max(1, rate // 5)
    count = max(1, math.ceil(len(samples) / block))
    power = np.array([float(np.square(samples[n * block : (n + 1) * block]).mean()) for n in range(count)])
    levels = 10 * np.log10(np.maximum(power, 1e-12))
    heard = power[levels > _SILENCE]
    if not len(heard):
        return -math.inf
    average = 10 * math.log10(float(heard.mean()))
    steady = heard[10 * np.log10(heard) > average - 10]
    return 10 * math.log10(float(steady.mean()))


def matching_gain(sound: SoundInfo, original: SoundInfo, margin: float = 0.0) -> float:
    """Correction (dB) pour que ce son soit perçu aussi fort que l'original. Ses pointes dépassent le maximum possible
    d'au plus ``margin`` : elles seront retenues à la conversion."""
    if math.isinf(sound.loudness) or math.isinf(original.loudness):
        return 0.0
    gain = min(MAX_GAIN, max(-MAX_CUT, original.loudness - sound.loudness))
    return max(0.0, min(gain, 20 * math.log10(_LOUDEST / max(sound.peak, 1e-6)) + margin)) if gain > 0 else gain


# --------------------------------------------------------------------------- conversion


@lru_cache(maxsize=4)
def _filters(up: int, down: int) -> "np.ndarray":
    """Filtre passe-bas, une ligne par position entre deux instants."""
    import numpy as np

    half = 24 if up >= down else math.ceil(24 * down / up)
    cut = min(1.0, up / down) * 0.95
    at = np.arange(-half + 1, half + 1)[None, :] - np.arange(up)[:, None] / up
    window = np.kaiser(2 * half * 512 + 1, 9.0)
    shape = window[np.clip(np.round((at + half) * 512).astype(int), 0, len(window) - 1)]
    taps = np.sinc(at * cut) * cut * shape
    return (taps / taps.sum(axis=1, keepdims=True)).astype(np.float32)


def resampled(samples: "np.ndarray", rate: int, wanted: int) -> "np.ndarray":
    """Même son, à une autre fréquence."""
    import numpy as np

    if rate == wanted:
        return samples
    common = math.gcd(rate, wanted)
    up, down = wanted // common, rate // common
    taps = _filters(up, down)
    width = taps.shape[1]
    length = len(samples) * up // down
    out = np.empty((length, samples.shape[1]), np.float32)
    for channel in range(samples.shape[1]):
        padded = np.pad(samples[:, channel], (width // 2 - 1, width + down))
        windows = np.lib.stride_tricks.sliding_window_view(padded, width)
        for phase in range(up):
            spots = np.arange(phase, length, up)
            if len(spots):
                # instant de sortie « phase + k·up » : position (phase + k·up)·down/up dans l'original
                starts = spots * down // up
                offset = (phase * down) % up
                out[spots, channel] = windows[starts] @ taps[offset]
    return out


def convert(
    sound: Sound, like: SoundInfo, suffix: str, gain: float = 0.0,
    cancel: CancelToken | None = None, progress: Callable[[float], None] | None = None,
) -> bytes:
    """Fichier prêt pour le jeu, avec les caractéristiques de l'original ``like``. ``gain`` : correction du volume (dB)."""
    import numpy as np
    import soundfile

    samples = sound.samples
    if like.channels == 1 and samples.shape[1] == 2:
        samples = samples.mean(axis=1, keepdims=True)
    elif like.channels == 2 and samples.shape[1] == 1:
        samples = np.repeat(samples, 2, axis=1)
    samples = resampled(samples, sound.info.rate, like.rate)
    if gain:
        samples = samples * 10 ** (gain / 20)
    peak = float(np.abs(samples).max(initial=0.0))
    if peak > 1:
        samples = samples / peak * _LOUDEST
    kind, subtype = _FORMATS[suffix]
    settings: dict = {}
    if suffix == ".mp3":
        settings = {"compression_level": 0.45, "bitrate_mode": "CONSTANT"}  # 192 kbit/s, comme la plupart de ceux du jeu
    elif suffix == ".ogg":
        settings = {"compression_level": 0.4}
    buffer = io.BytesIO()
    try:
        with soundfile.SoundFile(buffer, "w", like.rate, samples.shape[1], format=kind, subtype=subtype, **settings) as file:
            for start in range(0, len(samples), _BLOCK):
                if cancel is not None:
                    cancel.raise_if_cancelled()
                file.write(samples[start : start + _BLOCK])
                if progress is not None:
                    progress(min(1.0, (start + _BLOCK) / len(samples)))
    except RuntimeError as exc:
        raise UnreadableSoundError(tr("Ce son n'a pas pu être converti pour le jeu."), detail=str(exc)) from exc
    data, loop = buffer.getvalue(), sound.info.loop
    return with_loop(data, min(len(samples) - 1, round(loop * like.rate))) if suffix == ".wav" and loop is not None else data


def without_tags(data: bytes) -> bytes:
    """MP3 sans ses étiquettes (titre, pochette) : certaines font plusieurs mégaoctets et retardent la lecture."""
    while data[:3] == b"ID3" and len(data) > 10:
        size = sum((byte & 0x7F) << shift for byte, shift in zip(data[6:10], (21, 14, 7, 0)))
        data = data[10 + size + (10 if data[5] & 0x10 else 0) :]
    return data[:-128] if data[-128:-125] == b"TAG" else data


def is_ready(data: bytes, sound: SoundInfo, like: SoundInfo, suffix: str) -> bool:
    """Vrai si ce fichier peut être utilisé par le jeu tel quel."""
    kind = _FORMATS[suffix][0]
    if sound.kind != kind or sound.rate != like.rate or sound.channels != like.channels:
        return False
    if suffix == ".ogg":
        return b"\x01vorbis" in data[:200]  # l'extension .ogg peut aussi contenir de l'Opus ou du FLAC
    return suffix != ".wav" or _plain_wav(data)


def _plain_wav(data: bytes) -> bool:
    """Vrai pour un WAV que le moteur du jeu sait lire : PCM sur 8 ou 16 bits. Il refuse ceux de 24 bits, courants en musique."""
    shape = next((data[at : at + size] for name, at, size in _chunks(data) if name == b"fmt "), b"")
    return len(shape) >= 16 and struct.unpack_from("<H", shape)[0] == 1 and struct.unpack_from("<H", shape, 14)[0] in (8, 16)


def to_wav(sound: Sound, start: float = 0.0, volume: float = 1.0) -> bytes:
    """WAV à écouter depuis l'instant ``start`` (secondes)."""
    import soundfile

    buffer = io.BytesIO()
    first = min(len(sound.samples) - 1, max(0, round(start * sound.info.rate)))
    soundfile.write(buffer, sound.samples[first:] * volume, sound.info.rate, format="WAV", subtype="PCM_16")
    return buffer.getvalue()


def outline(sound: Sound, points: int) -> list[float]:
    """Contour du son, pour le dessiner : ``points`` valeurs entre 0 et 1."""
    import numpy as np

    level = np.abs(sound.samples).max(axis=1)
    edges = np.linspace(0, len(level), points + 1).astype(int)
    return [float(level[a : max(a + 1, b)].max()) for a, b in zip(edges, edges[1:])]
