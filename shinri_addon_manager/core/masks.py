"""Outils sur les masques : tableaux de booléens (hauteur × largeur) où ``True`` désigne les points qui comptent."""

from __future__ import annotations

import numpy as np


def dilate(mask: np.ndarray, times: int = 1) -> np.ndarray:
    """Épaissit une zone d'un point dans toutes les directions, plusieurs fois."""
    out = mask.copy()
    for _ in range(times):
        rows = out.copy()
        out[1:] |= rows[:-1]
        out[:-1] |= rows[1:]
        columns = out.copy()
        out[:, 1:] |= columns[:, :-1]
        out[:, :-1] |= columns[:, 1:]
    return out


def spread(seed: np.ndarray, allowed: np.ndarray, times: int) -> np.ndarray:
    """Étend une zone, de proche en proche, dans les seuls points permis."""
    out, count = seed, -1
    for _ in range(times):
        out = (dilate(out) & allowed) | out
        now = int(np.count_nonzero(out))
        if now == count:
            break
        count = now
    return out


def components(mask: np.ndarray) -> tuple[np.ndarray, int]:
    """(numéro de la zone de chaque point, nombre de zones) ; 0 : hors de toute zone.

    On relie les segments horizontaux d'une ligne à l'autre : c'est rapide, même pour quatre millions de points.
    """
    height, width = mask.shape
    padded = np.zeros((height, width + 2), np.int8)
    padded[:, 1:-1] = mask
    steps = np.diff(padded, axis=1)
    rows, starts = np.nonzero(steps == 1)
    ends = np.nonzero(steps == -1)[1]
    count = len(starts)
    if not count:
        return np.zeros((height, width), np.int32), 0
    stride = width + 2
    first = np.searchsorted(rows * stride + ends, (rows + 1) * stride + starts, side="right")
    last = np.searchsorted(rows * stride + starts, (rows + 1) * stride + ends, side="left")
    links = np.maximum(last - first, 0)
    above = np.repeat(np.arange(count), links)
    below = np.arange(links.sum()) - np.repeat(np.cumsum(links) - links, links) + np.repeat(first, links)
    parent = np.arange(count)
    while True:
        a, b = parent[above], parent[below]
        apart = a != b
        if not apart.any():
            break
        np.minimum.at(parent, np.maximum(a, b)[apart], np.minimum(a, b)[apart])
        while not np.array_equal(shorter := parent[parent], parent):
            parent = shorter
    roots, label = np.unique(parent, return_inverse=True)
    label = (label + 1).astype(np.int32)
    flat = np.zeros(height * width + 1, np.int32)
    flat[rows * width + starts] += label
    np.subtract.at(flat, rows * width + ends, label)
    return np.cumsum(flat[:-1], dtype=np.int32).reshape(height, width), len(roots)


def outside(mask: np.ndarray) -> np.ndarray:
    """Partie de ``mask`` reliée au bord du cadre."""
    label, _count = components(np.pad(mask, 1, constant_values=True))
    return (label == label[0, 0])[1:-1, 1:-1]


def is_thin(mask: np.ndarray, width: int) -> bool:
    """Vrai si la zone n'est nulle part plus large que ``2 × width`` points."""
    return bool(dilate(~np.pad(mask, 1), width).all())


def erode(mask: np.ndarray, times: int = 1) -> np.ndarray:
    """Amincit une zone. Le bord du cadre ne l'entame pas : une image coupée en bas reste entière."""
    return ~dilate(~mask, times)


def opened(mask: np.ndarray, radius: int) -> np.ndarray:
    """Zone débarrassée de ce qui est plus fin que ``2 × radius`` points : mèches, lames, rubans."""
    return dilate(erode(mask, radius), radius) & mask


def biggest(mask: np.ndarray) -> np.ndarray:
    """La plus grande des zones de ce masque."""
    label, count = components(mask)
    if count < 2:
        return mask
    sizes = np.bincount(label.ravel(), minlength=count + 1)
    sizes[0] = 0
    return label == sizes.argmax()
