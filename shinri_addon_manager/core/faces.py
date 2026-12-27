"""Visages dessinés : où ils sont, et de quelle taille.

Détecteur en cascade entraîné sur des visages de manga par nagadomi (« lbpcascade_animeface », licence MIT). Une fenêtre
glisse sur l'image, à toutes les tailles ; vingt filtres de plus en plus exigeants écartent ce qui n'est pas un visage. Il
reconnaît un visage quelles que soient la peau, la coiffure et l'expression, ce que la couleur seule ne permet pas.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from ..resources import resource_path

_WINDOW = 24  # côté de la fenêtre, en points de l'image réduite
_GROWTH = 1.07  # d'une taille de fenêtre à la suivante
_EVEN = 0.25  # écart de gris, par point, en dessous duquel deux cases sont aussi claires l'une que l'autre
_SURE = 40  # votes à partir desquels il est inutile de regarder aussi l'image en miroir
# Huit cases autour d'une case centrale, dans l'ordre des bits du motif
_AROUND = ((1, 0), (2, 0), (2, 1), (2, 2), (1, 2), (0, 2), (0, 1), (0, 0))

Zone = tuple[float, float, float, float]  # gauche, haut, droite, bas


@dataclass(frozen=True)
class Spot:
    """Carré qui encadre un visage, de la frange au col."""

    left: float
    top: float
    side: float
    votes: int  # fenêtres voisines qui l'ont reconnu


@lru_cache(maxsize=1)
def _stages() -> tuple[list[tuple[np.ndarray, ...]], np.ndarray]:
    """([pour chaque filtre : coins des cases (y, x), tolérance, valeur de chaque motif, seuil], coins → écarts avec le centre)."""
    with np.load(resource_path("assets/visages.npz")) as data:
        boxes, starts, least = data["traits"].astype(np.int64)[data["choix"]], data["etages"], data["seuils"]
        bits = (data["motifs"][:, np.arange(256) >> 5] >> (np.arange(256) & 31).astype(np.uint32)) & 1
        values = np.where(bits == 1, data["valeurs"][:, :1], data["valeurs"][:, 1:]).astype(np.float32)
    x, y, across, down = boxes.T[:, :, None]
    step_down, step_across = np.repeat(np.arange(4), 4), np.tile(np.arange(4), 4)
    corners = np.stack((y + down * step_down, x + across * step_across), -1)
    even = (-_EVEN * boxes[:, 2] * boxes[:, 3]).astype(np.float32)[:, None]

    def case(row: int, column: int) -> np.ndarray:
        """Somme d'une case, à partir des seize coins de la grille."""
        grid = np.zeros((4, 4), np.float32)
        grid[row, column] = grid[row + 1, column + 1] = 1
        grid[row, column + 1] = grid[row + 1, column] = -1
        return grid.ravel()

    gaps = np.stack([case(*place) - case(1, 1) for place in _AROUND], 1)
    return [(corners[a:b], even[a:b], values[a:b], floor) for a, b, floor in zip(starts[:-1], starts[1:], least)], gaps


def _windows(total: np.ndarray, side: float, centres: Zone) -> np.ndarray:
    """(gauche, haut) des fenêtres de ce côté où tous les filtres voient un visage."""
    height, width = total.shape[0] - 1, total.shape[1] - 1
    step, half = side / _WINDOW, side / 2
    left, top = max(0.0, centres[0] - half), max(0.0, centres[1] - half)
    right, bottom = min(float(width), centres[2] + half), min(float(height), centres[3] + half)
    rows, columns = int((bottom - top) / step), int((right - left) / step)
    if min(rows, columns) < _WINDOW:
        return np.empty((0, 2))
    table = _sampled(_sampled(total, top + step * np.arange(rows + 1)).T, left + step * np.arange(columns + 1)).T
    flat = ((table - table[0, 0]) / step**2).astype(np.float32).ravel()
    stride = 1 if step > 2 else 2
    y, x = np.mgrid[0 : rows - _WINDOW + 1 : stride, 0 : columns - _WINDOW + 1 : stride]
    at = (y * (columns + 1) + x).ravel()
    stages, gaps = _stages()
    for corners, even, values, least in stages:
        offsets = corners[..., 0] * (columns + 1) + corners[..., 1]
        pattern = np.packbits(flat[at[:, None, None] + offsets] @ gaps >= even, axis=-1, bitorder="little")[..., 0]
        at = at[values[np.arange(len(values)), pattern].sum(1) >= least]
        if not len(at):
            break
    return np.stack((left + step * (at % (columns + 1)), top + step * (at // (columns + 1))), 1)


def _sampled(total: np.ndarray, marks: np.ndarray) -> np.ndarray:
    """Lignes de ``total`` à des hauteurs qui tombent entre deux lignes."""
    lower = np.minimum(marks.astype(int), len(total) - 2)
    part = (marks - lower)[:, None]
    return total[lower] * (1 - part) + total[lower + 1] * part


def find_faces(pixels: np.ndarray, centres: Zone, least: float, most: float) -> list[Spot]:
    """Visages d'une image RVBA, du plus sûr au moins sûr. ``centres`` : où chercher leur milieu ; ``least``, ``most`` : leur côté."""
    opacity = pixels[..., 3:].astype(np.float32) / 255
    colour = pixels[..., :3] * opacity + 128 * (1 - opacity)
    grey = np.rint(colour @ np.array((0.299, 0.587, 0.114), np.float32)).astype(np.int64)
    width, found, spots = grey.shape[1], [], []
    for mirrored in (False, True):
        total = np.zeros((grey.shape[0] + 1, width + 1))
        total[1:, 1:] = (grey[:, ::-1] if mirrored else grey).cumsum(0).cumsum(1)
        zone = (width - centres[2], centres[1], width - centres[0], centres[3]) if mirrored else centres
        side = max(float(_WINDOW), least)
        while side <= most:
            for left, top in _windows(total, side, zone):
                found.append((width - left - side if mirrored else left, top, side))
            side *= _GROWTH
        spots = _gathered(np.array(found).reshape(-1, 3))
        if spots and spots[0].votes >= _SURE:
            break
    return spots


def _gathered(boxes: np.ndarray) -> list[Spot]:
    """Un visage est reconnu par des fenêtres de même centre, un peu plus petites ou un peu plus grandes : leur moyenne donne sa
    taille, bien plus sûrement qu'une seule d'entre elles."""
    if not len(boxes):
        return []
    middle, side = boxes[:, :2] + boxes[:, 2:] / 2, boxes[:, 2]
    away = np.hypot(*(middle[:, None] - middle[None]).transpose(2, 0, 1))
    same = (np.abs(np.log(side[:, None] / side[None])) < 0.45) & (away < 0.18 * side[:, None])
    left, spots = np.ones(len(boxes), bool), []
    while left.any():
        near = same & left
        near = near[int(np.argmax(np.where(left, near.sum(1), -1)))]
        size = float(np.exp(np.log(side[near]).mean()))
        x, y = np.median(middle[near], 0)
        spots.append(Spot(float(x) - size / 2, float(y) - size / 2, size, int(near.sum())))
        left &= ~near
    return sorted(spots, key=lambda spot: -spot.votes)
