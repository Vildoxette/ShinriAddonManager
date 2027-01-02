"""Faux fichiers du jeu qui servent pendant la partie : ce que l'on entend, ce qui cache, ce qui éclaire, ce que l'on cherche."""

from __future__ import annotations

import io
from typing import Callable

import numpy as np

from .gamekit import png_of, vtf_of
from .helpers import FakeSteam
from .objects import crate

EFFECTS_PACKAGE = "3865021607"
DOOR = "models/dro/props/room_door_001_first_floor/room_door_001_first_floor"
TRAP = "models/dro/weapons/kapkan"  # piège à ours : il ne se remplace pas
SMOKE = "materials/particle/particle_smokegrenade.vtf"
GLOW = "materials/effects/fire_cloud1.vtf"  # ajoute sa lumière, au lieu de cacher
HEADBAG = "materials/dro/sprites/overlay/headbag_overlay.png"
TORCH = "materials/effects/flashlight/flashlight_led.vtf"
PRINT = "materials/dro/sprites/investigation/footprints/footprint_1.vtf"
WALL = "materials/metal/mur01.vtf"

Ink = Callable[[np.ndarray, np.ndarray], tuple]


def beside(path: str) -> str:
    """La matière de cette texture."""
    return path.replace(".vtf", ".vmt")


def material(path: str, *settings: str, shader: str = "UnlitGeneric") -> bytes:
    """Matière qui dessine cette texture. ``settings`` : « $additive 1 »…"""
    name = path.removeprefix("materials/").removesuffix(".vtf").removesuffix(".vmt")
    lines = "".join('\t"{}" "{}"\n'.format(*one.split(" ", 1)) for one in settings)
    return f'"{shader}"\n{{\n\t"$basetexture" "{name}"\n{lines}}}\n'.encode()


# --------------------------------------------------------------------------- images


def drawing(ink: Ink, side: int = 64):  # noqa: ANN201
    """Image calculée : ``ink`` reçoit la place de chaque point, de -1 à 1, et rend (rouge, vert, bleu, opacité), de 0 à 1."""
    from PySide6.QtGui import QImage

    down, across = (np.mgrid[0:side, 0:side] + 0.5) / side * 2 - 1
    pixels = np.stack([np.broadcast_to(np.asarray(value, float), across.shape) for value in ink(across, down)], axis=-1)
    data = (np.clip(pixels, 0, 1) * 255).round().astype(np.uint8).tobytes()
    return QImage(data, side, side, 4 * side, QImage.Format.Format_RGBA8888).copy()


def disc(x: np.ndarray, y: np.ndarray, radius: float = 0.95, edge: float = 0.5) -> np.ndarray:
    """1 au milieu, 0 au-delà du rayon, avec un bord doux."""
    return np.clip((radius - np.hypot(x, y)) / edge, 0, 1)


def smoke(colour: tuple[float, float, float] = (0.7, 0.7, 0.7), strength: float = 0.9):  # noqa: ANN201
    return drawing(lambda x, y: (*colour, strength * disc(x, y)))


def star(colour: tuple[float, float, float] = (1.0, 0.4, 0.7)):  # noqa: ANN201
    """Une étoile aux bords nets : rien à voir avec de la fumée."""
    return drawing(lambda x, y: (*colour, (np.hypot(x, y) < 0.72 + 0.25 * np.cos(5 * np.arctan2(y, x))).astype(float)))


def photo():  # noqa: ANN201
    """Une image pleine, de toutes les couleurs."""
    return drawing(lambda x, y: (0.5 + x / 2, 0.5 + y / 2, 0.5 - x * y / 2, 1.0))


def glow(colour: tuple[float, float, float] = (1.0, 0.6, 0.2)):  # noqa: ANN201
    """Lumière d'une flamme : sur fond noir, car le noir n'ajoute rien."""
    return drawing(lambda x, y: (*(value * disc(x, y) for value in colour), 1.0))


def sack():  # noqa: ANN201
    """Le sac sur la tête : il couvre tout l'écran."""
    return drawing(lambda x, y: (0.25, 0.2 + 0.03 * np.sin(20 * x), 0.1, 0.97))


def footprint(colour: tuple[float, float, float] = (1.0, 1.0, 1.0), strength: float = 0.2):  # noqa: ANN201
    """Une trace de pas : à peine visible, comme les vraies."""
    return drawing(lambda x, y: (*colour, strength * ((x / 0.4) ** 2 + (y / 0.85) ** 2 < 1)))


def holed(image, *, radius: float):  # noqa: ANN001, ANN201
    """La même image, avec un trou rond au milieu. ``radius`` : 1 pour un trou qui touche les bords."""
    from PySide6.QtGui import QImage

    image = image.convertToFormat(QImage.Format.Format_RGBA8888)
    pixels = np.frombuffer(bytes(image.constBits()), np.uint8).reshape(image.height(), image.width(), 4).copy()
    down, across = (np.mgrid[0 : image.height(), 0 : image.width()] + 0.5) / image.height() * 2 - 1
    pixels[np.hypot(across, down) < radius, 3] = 0
    return QImage(pixels.tobytes(), image.width(), image.height(), 4 * image.width(), QImage.Format.Format_RGBA8888).copy()


def empty():  # noqa: ANN201
    return drawing(lambda x, y: (1.0, 1.0, 1.0, 0.0))


def black():  # noqa: ANN201
    return drawing(lambda x, y: (0.0, 0.0, 0.0, 1.0))


def effects() -> dict[str, bytes]:
    """De la fumée, une flamme, un sac sur la tête, une lampe, une empreinte, un mur, une porte et un piège."""
    return {
        SMOKE: vtf_of(smoke()), beside(SMOKE): material(SMOKE, "$translucent 1", "$vertexcolor 1"),
        GLOW: vtf_of(glow()), beside(GLOW): material(GLOW, "$additive 1", "$vertexcolor 1"),
        HEADBAG: png_of(sack()), TORCH: vtf_of(glow((0.7, 0.7, 0.7))), PRINT: vtf_of(footprint()),
        WALL: vtf_of(photo()), beside(WALL): material(WALL, shader="LightmappedGeneric"),
    } | crate(DOOR, (4, 50, 100), (120, 80, 40), checksum=61) | crate(TRAP, (30, 30, 6), (90, 90, 90), checksum=62)


def install_effects(steam: FakeSteam) -> None:
    steam.add_gma(EFFECTS_PACKAGE, effects(), title="Effects @ ST")


# --------------------------------------------------------------------------- sons


def wav(samples: np.ndarray, rate: int = 44100) -> bytes:
    import soundfile

    buffer = io.BytesIO()
    soundfile.write(buffer, np.asarray(samples, np.float32), rate, format="WAV", subtype="PCM_16")
    return buffer.getvalue()


def tone(pitch: float, seconds: float, level: float = 0.3, rate: int = 44100) -> np.ndarray:
    return level * np.sin(2 * np.pi * pitch * np.arange(round(seconds * rate)) / rate)


def thud(seconds: float = 0.5, level: float = 0.5, *, seed: int = 1, rate: int = 44100) -> np.ndarray:
    """Bruit sourd qui s'éteint : une porte que l'on ferme."""
    time = np.arange(round(seconds * rate)) / rate
    rumble = sum(np.sin(2 * np.pi * pitch * time + phase) for pitch, phase in zip((70, 110, 160, 230, 340), np.random.default_rng(seed).uniform(0, 6, 5)))
    return level / 3 * rumble * np.exp(-4 * time / seconds)


def hiss(seconds: float = 0.5, level: float = 0.3, *, seed: int = 2, rate: int = 44100) -> np.ndarray:
    """Bruit qui occupe toutes les hauteurs : un coup de feu, une éclaboussure."""
    count = round(seconds * rate)
    return level * np.random.default_rng(seed).uniform(-1, 1, count) * np.exp(-3 * np.arange(count) / count)
