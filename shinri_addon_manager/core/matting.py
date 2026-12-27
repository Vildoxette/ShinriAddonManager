"""Détourage d'après une silhouette proposée par un réseau de neurones (voir ``segmenter``).

Le réseau dit, pour chaque point, s'il appartient au personnage : cela marche sur n'importe quel décor, mais ses contours
sont un peu flous. On les resserre sur ceux de l'image, puis on retire la couleur du décor restée sur les bords.
"""

from __future__ import annotations

import numpy as np

from .masks import components, dilate, erode


def _blur(values: np.ndarray, radius: int) -> np.ndarray:
    """Moyenne sur un carré de côté ``2 × radius + 1``, bords compris."""
    size = 2 * radius + 1
    for axis in (0, 1):
        pad = [(0, 0)] * values.ndim
        pad[axis] = (radius + 1, radius)
        total = np.cumsum(np.pad(values, pad, mode="edge"), axis=axis, dtype=np.float64)
        ahead = [slice(None)] * values.ndim
        behind = list(ahead)
        ahead[axis], behind[axis] = slice(size, None), slice(None, -size)
        values = ((total[tuple(ahead)] - total[tuple(behind)]) / size).astype(np.float32)
    return values


def snap(silhouette: np.ndarray, rgb: np.ndarray, radius: int, softness: float = 1e-4) -> np.ndarray:
    """Recale une silhouette floue sur les contours de l'image (« filtre guidé » : près de chaque point, la silhouette est
    expliquée par les couleurs de l'image)."""
    guide = rgb.astype(np.float32) / 255
    mean_guide, mean_mask = _blur(guide, radius), _blur(silhouette, radius)
    shared = _blur(guide * silhouette[..., None], radius) - mean_guide * mean_mask[..., None]
    products = np.stack([guide[..., i] * guide[..., j] for i, j in ((0, 0), (0, 1), (0, 2), (1, 1), (1, 2), (2, 2))], axis=-1)
    spread = _blur(products, radius)
    rr, rg, rb, gg, gb, bb = (
        spread[..., n] - mean_guide[..., i] * mean_guide[..., j]
        for n, (i, j) in enumerate(((0, 0), (0, 1), (0, 2), (1, 1), (1, 2), (2, 2)))
    )
    rr, gg, bb = rr + softness, gg + softness, bb + softness
    # Inverse d'une matrice 3 × 3 symétrique, écrite en toutes lettres : bien plus rapide que np.linalg.solve
    a, b, c = gg * bb - gb * gb, gb * rb - rg * bb, rg * gb - gg * rb
    d, e, f = rr * bb - rb * rb, rb * rg - rr * gb, rr * gg - rg * rg
    determinant = rr * a + rg * b + rb * c
    x, y, z = shared[..., 0], shared[..., 1], shared[..., 2]
    slopes = np.stack([a * x + b * y + c * z, b * x + d * y + e * z, c * x + e * y + f * z], axis=-1)
    slopes /= np.maximum(determinant, 1e-12)[..., None]
    offset = mean_mask - (slopes * mean_guide).sum(axis=-1)
    result = (_blur(slopes, radius) * guide).sum(axis=-1) + _blur(offset, radius)
    return np.clip(result, 0, 1)


def matte(rgb: np.ndarray, silhouette: np.ndarray, *, coarse: bool, strength: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """(opacité, couleur) de chaque point, de 0 à 255. ``coarse`` : silhouette calculée sur une petite image."""
    height, width = silhouette.shape
    share = silhouette
    if coarse:
        radius = max(4, round(max(height, width) / 90))
        edge = dilate((silhouette > 0.02) & (silhouette < 0.98), 2)
        refined = snap(silhouette, rgb, radius)
        # Loin de tout doute, la silhouette fait foi : le filtre ne sert que sur les contours.
        share = np.where(edge, refined, np.round(silhouette))
        share = np.clip((share - 0.5) * 1.6 + 0.5, 0, 1)
    middle, room = 0.5 + 0.1 * strength, 0.36 if coarse else 0.4
    alpha = np.clip((share - middle) / (2 * room) + 0.5, 0, 1)
    alpha = _tidy(alpha)
    return alpha * 255, _clean_colour(rgb, alpha)


def _tidy(alpha: np.ndarray) -> np.ndarray:
    """Retire les miettes et bouche les trous minuscules."""
    seen = alpha > 0.5
    label, count = components(seen)
    if count > 1:
        sizes = np.bincount(label.ravel(), minlength=count + 1)
        sizes[0] = 0
        crumbs = sizes < max(30, 0.004 * sizes.max())
        crumbs[0] = False
        alpha = np.where(dilate(crumbs[label], 2) & ~dilate(~crumbs[label] & seen, 2), 0, alpha)
    label, count = components(~seen)
    if count > 1:
        sizes = np.bincount(label.ravel(), minlength=count + 1)
        pinholes = sizes < max(12, 2e-5 * alpha.size)
        pinholes[0] = False
        alpha = np.where(pinholes[label], 1, alpha)
    return alpha.astype(np.float32)


def _clean_colour(rgb: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    """Couleur propre du personnage sur ses bords, une fois retirée celle du décor."""
    colour = rgb.astype(np.float32)
    border = dilate((alpha > 0.004) & (alpha < 0.996), 1)
    if not border.any():
        return colour
    radius = max(4, round(max(alpha.shape) / 130))
    behind = erode(alpha < 0.01, 1).astype(np.float32)  # décor certain, tout autour
    inside = erode(alpha > 0.99, 1).astype(np.float32)
    near_behind, near_inside = (
        _blur(colour * mask[..., None], radius) / np.maximum(_blur(mask, radius), 1e-4)[..., None] for mask in (behind, inside)
    )
    known_behind, known_inside = _blur(behind, radius) > 0.004, _blur(inside, radius) > 0.004
    part = np.clip(alpha, 0.05, 1)[..., None]
    pure = np.clip(near_behind + (colour - near_behind) / part, 0, 255)
    pure = np.where((known_behind & border)[..., None], pure, colour)
    # Presque transparent : la division amplifierait le bruit, on se rapproche de la couleur voisine
    trust = np.clip((alpha - 0.1) / 0.35, 0, 1)[..., None]
    mixed = pure * trust + near_inside * (1 - trust)
    return np.where((border & known_inside)[..., None], mixed, pure)
