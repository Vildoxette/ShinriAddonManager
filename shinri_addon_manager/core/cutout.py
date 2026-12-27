"""Suppression automatique du fond d'une image (sprite trouvé sur Internet, dessin scanné…).

Principe : on reconnaît le fond à ce qu'il a de régulier (couleur unie, dégradé, ou faux damier « transparent »), on
l'efface en partant des bords de l'image, puis on recalcule la transparence du contour, point par point. Ce qui se trouve
*à l'intérieur* du personnage n'est donc jamais effacé pour sa seule couleur : le blanc des yeux ou une chemise blanche
restent, même sur un fond blanc. Les vides fermés (entre un bras et le corps) sont traités à part, et chacun peut être
enlevé ou remis d'un clic.

Une silhouette proposée par un réseau de neurones (``segmenter``) départage les cas ambigus : sur un fond uni, elle dit si
une zone de la même couleur est un vêtement ou un vide. Sur un décor détaillé, qui n'a rien de régulier, c'est elle qui sert
de base. Sans elle, un tel décor est annoncé comme tel, et l'image est laissée intacte.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field, replace
from typing import Iterable

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from ..i18n import tr
from .images import from_rgba, has_transparency, to_rgba
from .masks import components, dilate, erode, is_thin, opened, outside, spread
from .matting import matte

WORK_SIDE = 2048  # les sprites du jeu ne dépassent pas cette taille
STRENGTHS = range(-3, 4)  # réglage fin laissé au joueur : plus prudent … plus énergique

_STEPS = (3, 4, 5, 6, 8, 10, 12, 15, 18, 22, 26, 31, 37, 44, 52, 62)  # tolérances essayées (écart de couleur sur 255)
_MOST_STRANGE = 0.04  # part du fond qui peut ne pas ressembler au fond reconnu
_AROUND = [(y, x) for y in (-1, 0, 1) for x in (-1, 0, 1) if y or x]


# --------------------------------------------------------------------------- reconnaître le fond


@dataclass(frozen=True)
class Backdrop:
    """Ce qu'on sait du fond d'une image."""

    kind: str  # transparent, plain, gradient, checker, detailed
    colours: tuple[tuple[float, float, float], ...] = ()
    noise: float = 0.0
    fit: np.ndarray | None = field(default=None, compare=False, repr=False)  # dégradé : un polynôme par couleur
    guided: bool = False  # une silhouette est connue : on peut donc retirer n'importe quel décor

    @property
    def removable(self) -> bool:
        return self.guided or self.kind in ("plain", "gradient", "checker")

    @property
    def label(self) -> str:
        """« fond blanc uni », « fond en dégradé »…"""
        if self.kind == "plain":
            return _plain_name(self.colours[0])
        return {
            "gradient": tr("fond en dégradé"), "checker": tr("faux damier de transparence"), "detailed": tr("décor détaillé"),
        }.get(self.kind, tr("fond déjà transparent"))


def _plain_name(colour: Iterable[float]) -> str:
    red, green, blue = colour
    high, low = max(red, green, blue), min(red, green, blue)
    if high - low < 26:
        if low > 238:
            return tr("fond blanc uni")
        return tr("fond noir uni") if high < 26 else tr("fond gris clair uni") if low > 170 else tr("fond gris uni")
    if red < high:
        return tr("fond vert uni") if green == high else tr("fond bleu uni")
    if green > 0.75 * red and blue < 0.75 * green:
        return tr("fond jaune uni")
    return tr("fond orange uni") if green > blue + 40 else tr("fond rose uni") if low > 120 else tr("fond rouge uni")


def _border(height: int, width: int, depth: int) -> tuple[np.ndarray, np.ndarray]:
    ring = np.ones((height, width), bool)
    ring[depth:-depth, depth:-depth] = False
    return np.nonzero(ring)


def _main_colour(pixels: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    """(couleur la plus répandue, points qui s'en approchent, grain)."""
    cell = (pixels + 8) >> 4
    key = (cell[:, 0].astype(np.int32) << 10) | (cell[:, 1] << 5) | cell[:, 2]
    values, counts = np.unique(key, return_counts=True)
    colour = np.median(pixels[key == values[counts.argmax()]], axis=0)
    for _ in range(3):
        near = np.abs(pixels - colour).max(axis=1) <= 20
        colour = np.median(pixels[near], axis=0)
    near = np.abs(pixels - colour).max(axis=1) <= 20
    return colour, near, float(np.percentile(np.abs(pixels[near] - colour).max(axis=1), 90))


def _terms(rows: np.ndarray, columns: np.ndarray, height: int, width: int) -> np.ndarray:
    y, x = (rows / height - 0.5).astype(np.float32), (columns / width - 0.5).astype(np.float32)
    return np.stack([np.ones_like(x), x, y, x * x, y * y, x * y], axis=-1)


def _colour_tuple(colour: np.ndarray) -> tuple[float, float, float]:
    return float(colour[0]), float(colour[1]), float(colour[2])


def recognise(rgb: np.ndarray) -> Backdrop:
    """Examine le pourtour de l'image."""
    height, width = rgb.shape[:2]
    rows, columns = _border(height, width, max(2, round(min(height, width) * 0.008)))
    pixels = rgb[rows, columns].astype(np.int16)
    if (tones := _two_tones(pixels)) is not None and any(_checker_axes(rgb.astype(np.float32), *tones[:2])):
        return Backdrop("checker", (_colour_tuple(tones[0]), _colour_tuple(tones[1])), tones[2])
    colour, near, noise = _main_colour(pixels)
    share = float(near.mean())
    if share >= 0.9:
        return Backdrop("plain", (_colour_tuple(colour),), noise)
    terms, kept = _terms(rows, columns, height, width), np.ones(len(pixels), bool)
    for _ in range(8):  # le personnage touche souvent un bord : on écarte peu à peu les points qui ne suivent pas
        fit, *_rest = np.linalg.lstsq(terms[kept], pixels[kept].astype(np.float32), rcond=None)
        gap = np.abs(pixels - terms @ fit).max(axis=1)
        again = gap <= max(8.0, min(40.0, 2.5 * float(np.median(gap[kept]))))
        if again.sum() < 50 or np.array_equal(again, kept):
            break
        kept = again
    smooth = float((gap <= 10).mean())
    if share >= 0.45 and share >= smooth - 0.12:
        return Backdrop("plain", (_colour_tuple(colour),), noise)
    if smooth >= 0.55:
        middle = np.median(pixels[kept], axis=0)
        return Backdrop("gradient", (_colour_tuple(middle),), float(np.percentile(gap[gap <= 10], 90)), fit)
    return Backdrop("plain", (_colour_tuple(colour),), noise) if share >= 0.3 else Backdrop("detailed")


def _two_tones(pixels: np.ndarray) -> tuple[np.ndarray, np.ndarray, float] | None:
    """(première couleur, seconde, grain) si le pourtour n'a guère que deux couleurs, à parts comparables."""
    light = pixels @ np.array([0.299, 0.587, 0.114])
    low, high = np.percentile(light, 20), np.percentile(light, 80)
    for _ in range(8):
        upper = light > (low + high) / 2
        if not upper.any() or upper.all():
            return None
        low, high = float(np.median(light[~upper])), float(np.median(light[upper]))
    gap = high - low
    if not 5 <= gap <= 120:
        return None
    groups = [np.abs(light - tone) <= max(2.5, 0.35 * gap) for tone in (low, high)]
    if min(g.mean() for g in groups) < 0.2 or sum(g.mean() for g in groups) < 0.72:
        return None
    colours = [np.median(pixels[g], axis=0) for g in groups]
    noise = max(float(np.percentile(np.abs(pixels[g] - c).max(axis=1), 90)) for g, c in zip(groups, colours))
    return colours[0], colours[1], min(noise, gap / 3)


@dataclass(frozen=True)
class _Axis:
    """Cases d'un damier le long d'un côté de l'image."""

    period: float
    start: float

    def cells(self, count: int) -> tuple[np.ndarray, np.ndarray]:
        """(numéro de la case, distance au joint le plus proche) de chaque point."""
        place = (np.arange(count) + 0.5 - self.start) / self.period
        return np.floor(place).astype(np.int64), np.abs((place + 0.5) % 1 - 0.5) * self.period


def _axis(lines: Iterable[np.ndarray], first: np.ndarray, second: np.ndarray) -> _Axis | None:
    best: tuple[int, _Axis] | None = None
    for pixels in lines:
        a, b = np.abs(pixels - first).max(axis=1), np.abs(pixels - second).max(axis=1)
        side = np.where(np.minimum(a, b) <= 14, np.where(a < b, 1, -1), 0)
        known = np.nonzero(side)[0]
        change = np.nonzero(np.diff(side[known]))[0]
        close = known[change + 1] - known[change] <= 4
        joints = (known[change] + known[change + 1] + 1)[close] / 2
        into = side[known][change + 1][close]
        if len(joints) < 6 or (period := float(np.median(np.diff(joints)))) < 3:
            continue
        rank = np.round((joints - joints[0]) / period)
        good = np.abs(joints - joints[0] - rank * period) < period * 0.35
        start = float(joints[0])
        for _ in range(3):
            if good.sum() < 5:
                break
            period, start = (float(v) for v in np.polyfit(rank[good], joints[good], 1))
            rank = np.round((joints - start) / period)
            good = np.abs(joints - start - rank * period) < 1.6
        if good.sum() < 6:
            continue
        regular = abs(float((into * np.where(rank.astype(np.int64) % 2 == 0, 1, -1))[good].mean())) >= 0.8
        if regular and (best is None or good.sum() > best[0]):
            best = int(good.sum()), _Axis(period, start)
    return best[1] if best else None


def _checker_axes(pixels: np.ndarray, first: np.ndarray, second: np.ndarray) -> tuple[_Axis | None, _Axis | None]:
    """Cases du damier en largeur et en hauteur, lues sur les lignes les plus proches du bord."""
    height, width = pixels.shape[:2]
    return (
        _axis([pixels[y] for y in (1, 2, 3, height - 2, height - 3)], first, second),
        _axis([pixels[:, x] for x in (1, 2, 3, width - 2, width - 3)], first, second),
    )


def _checker_image(rgb: np.ndarray, backdrop: Backdrop) -> np.ndarray:
    """Damier reconstitué derrière le personnage, d'après ses cases visibles au bord de l'image."""
    height, width = rgb.shape[:2]
    pixels = rgb.astype(np.float32)
    first, second = (np.asarray(c, np.float32) for c in backdrop.colours)
    step = second - first
    along = np.clip(((pixels - first) @ step) / float(step @ step), 0, 1)
    between = first + along[..., None] * step  # couleur du damier la plus proche, joints flous compris
    across, down = _checker_axes(pixels, first, second)
    if across is None or down is None or abs(across.period - down.period) > 0.08 * max(across.period, down.period):
        return between
    (columns, near_x), (rows, near_y) = across.cells(width), down.cells(height)
    even = (columns[None, :] + rows[:, None]) % 2 == 0
    ys, xs = _border(height, width, 3)
    is_first = np.abs(pixels[ys, xs] - first).max(axis=1) < np.abs(pixels[ys, xs] - second).max(axis=1)
    agree = float((even[ys, xs] == is_first).mean())
    if max(agree, 1 - agree) < 0.75:
        return between
    expected = np.where((even if agree >= 0.5 else ~even)[..., None], first, second)
    joint = (near_x[None, :] < 1.6) | (near_y[:, None] < 1.6)
    return np.where(joint[..., None], between, expected)


def _backdrop_image(rgb: np.ndarray, backdrop: Backdrop) -> np.ndarray:
    """Le fond seul, tel qu'il serait sans le personnage."""
    height, width = rgb.shape[:2]
    if backdrop.kind == "checker":
        return _checker_image(rgb, backdrop)
    if backdrop.kind == "gradient" and backdrop.fit is not None:
        rows, columns = np.arange(height)[:, None], np.arange(width)[None, :]
        terms = _terms(*np.broadcast_arrays(rows, columns), height, width)
        return np.clip(terms @ backdrop.fit.astype(np.float32), 0, 255)
    return np.broadcast_to(np.asarray(backdrop.colours[0], np.float32), (height, width, 3))


# --------------------------------------------------------------------------- détourage


@dataclass(frozen=True)
class Zone:
    """Zone fermée de la couleur du fond, à l'intérieur du personnage : vide entre un bras et le corps, ou tissu blanc."""

    label: int
    share: float  # part de la surface du personnage
    box: tuple[int, int, int, int]
    removed: bool


@dataclass
class Cutout:
    image: QImage
    zones: list[Zone]
    doubtful: int  # zones dont la nature n'est pas certaine : à vérifier à l'œil
    visible: float  # part de l'image qui reste ; 0 : rien ne se détachait du fond


@dataclass(frozen=True)
class Silhouette:
    """Part du personnage en chaque point, de 0 à 1, d'après un réseau de neurones."""

    share: np.ndarray
    coarse: bool  # calculée sur une petite image : ses contours sont flous

    def sized(self, width: int, height: int) -> np.ndarray:
        if self.share.shape == (height, width):
            return self.share
        values = (np.clip(self.share, 0, 1) * 255).astype(np.uint8)
        image = QImage(values.tobytes(), values.shape[1], values.shape[0], values.shape[1], QImage.Format.Format_Grayscale8)
        image = image.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        image = image.convertToFormat(QImage.Format.Format_Grayscale8)
        rows = np.frombuffer(bytes(image.constBits()), np.uint8).reshape(height, image.bytesPerLine())
        return rows[:, :width].astype(np.float32) / 255


class Cutter:
    """Détourage d'une image. ``render`` peut être rappelé avec d'autres réglages : l'analyse n'est pas refaite."""

    def __init__(self, image: QImage, silhouette: Silhouette | None = None) -> None:
        self._lock = threading.Lock()  # une demande abandonnée peut encore être en cours dans un autre thread
        if max(image.width(), image.height()) > WORK_SIDE:
            image = image.scaled(
                WORK_SIDE, WORK_SIDE, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
        self.width, self.height = image.width(), image.height()
        if has_transparency(image) or min(self.width, self.height) < 24:
            self.backdrop = Backdrop("transparent" if has_transparency(image) else "detailed")
            return
        pixels = np.frombuffer(to_rgba(image), np.uint8).reshape(self.height, self.width, 4)
        self._rgb = pixels[..., :3]
        self._ready: _Difference | None = None
        self._regions: dict[int, _Regions] = {}
        self._share, self._coarse = None, silhouette is not None and silhouette.coarse
        self.backdrop = recognise(self._rgb)
        self._inside = _inside_frame(self._rgb, self.backdrop)  # bandes noires, passe-partout…
        if self._inside is not None:
            inner = recognise(self._rgb[self._inside])
            if _is_subject(self._rgb[self._inside], inner, self.backdrop):
                self._inside = None
            else:
                self._rgb, self.backdrop = self._rgb[self._inside], inner
        if silhouette is not None:
            self._use(silhouette.sized(self.width, self.height)[self._inside or ...])

    def _use(self, share: np.ndarray) -> None:
        """Retient la silhouette si elle montre bien quelque chose, et vérifie que le fond reconnu en est vraiment un."""
        covered = float((share > 0.5).mean())
        if not 0.004 <= covered <= 0.97:
            return
        self._share = share
        if self.backdrop.removable:
            self._ready = _Difference(self._rgb, self.backdrop)
            margin = max(3, round(max(share.shape) / 100))
            behind = ~dilate(share > 0.05, margin)
            strange = float((self._ready.total[behind] > 26).mean()) if behind.any() else 1.0
            if strange > _MOST_STRANGE:  # dégradé circulaire, sol et mur… : ce n'est pas un fond régulier
                self.backdrop, self._ready = Backdrop("detailed"), None
        self.backdrop = replace(self.backdrop, guided=True)

    def render(self, strength: int = 0, flips: Iterable[tuple[int, int]] = ()) -> Cutout:
        """``strength`` : de -3 (prudent) à 3 (énergique). ``flips`` : points cliqués, dont la zone change d'état."""
        if not self.backdrop.removable:
            raise ValueError("ce fond ne peut pas être supprimé")
        with self._lock:
            zones: list[Zone] = []
            doubtful = 0
            if self.backdrop.kind == "detailed":
                assert self._share is not None
                alpha, colour = matte(self._rgb, self._share, coarse=self._coarse, strength=strength)
            else:
                if self._ready is None:
                    self._ready = _Difference(self._rgb, self.backdrop)
                if strength not in self._regions:
                    self._regions[strength] = _Regions(self._ready, self.backdrop.noise, strength, self._share)
                regions = self._regions[strength]
                if self._inside is not None:
                    flips = [(x - self._inside[1].start, y - self._inside[0].start) for x, y in flips]
                empty, zones = regions.choose(flips)
                alpha, colour = _soften(self._rgb, self._ready, empty, regions.tolerance, regions.reach)
                doubtful = regions.doubtful
        rgba = np.zeros((self.height, self.width, 4), np.uint8)
        rgba[self._inside or ...] = np.dstack([colour, alpha]).astype(np.uint8)
        return Cutout(from_rgba(self.width, self.height, rgba.tobytes()), zones, doubtful, float((alpha > 127).mean()))

    def touches(self, x: int, y: int, strength: int = 0) -> bool:
        """Vrai si cliquer à cet endroit change quelque chose (après un premier ``render``)."""
        regions = self._regions.get(strength)
        if regions is None:
            return False
        if self._inside is not None:
            x, y = x - self._inside[1].start, y - self._inside[0].start
        return regions.element_at(x, y) != 0


def _inside_frame(rgb: np.ndarray, backdrop: Backdrop) -> tuple[slice, slice] | None:
    """Partie de l'image entourée d'une bordure unie. None s'il n'y en a pas."""
    if backdrop.kind != "plain":
        return None
    like = np.abs(rgb.astype(np.int16) - np.asarray(backdrop.colours[0], np.int16)).max(axis=2) <= 24
    thick = []
    for side in range(4):  # haut, droite, bas, gauche : lignes unies, suivies d'une ligne qui ne l'est plus du tout
        full = np.rot90(like, side).mean(axis=1)
        edge = int(np.argmax(full < 0.97)) if (full < 0.97).any() else 0
        after = float(full[min(edge + 2, len(full) - 1)])
        thick.append(edge + 2 if edge and after < 0.35 else 0)
    if sum(t > 0 for t in thick) < 2:
        return None
    top, right, bottom, left = thick
    box = slice(top, rgb.shape[0] - bottom), slice(left, rgb.shape[1] - right)
    return box if box[0].stop - box[0].start > 48 and box[1].stop - box[1].start > 48 else None


def _is_subject(rgb: np.ndarray, inner: Backdrop, border: Backdrop) -> bool:
    """Vrai si ce « fond » entouré d'une bordure est en fait le sujet : sans lui, il ne reste que la bordure."""
    if inner.kind != "plain":
        return False
    gaps = [np.abs(rgb.astype(np.int16) - np.asarray(b.colours[0], np.int16)).max(axis=2) for b in (inner, border)]
    rest = gaps[0] > 40
    return not rest.any() or float((gaps[1][rest] <= 40).mean()) > 0.9


class _Difference:
    """Écart entre chaque point de l'image et le fond."""

    def __init__(self, rgb: np.ndarray, backdrop: Backdrop) -> None:
        self.back = _backdrop_image(rgb, backdrop)
        self.vector = rgb.astype(np.float32) - self.back
        light = self.vector @ np.array([0.299, 0.587, 0.114], np.float32)
        self.total = np.abs(self.vector).max(axis=2)
        for side, thick in enumerate(_frame(self.total)):  # liseré autour de l'image : il part avec le fond
            if thick:
                line = np.rot90(self.total, side)[:thick]  # vue sur le tableau : la modification s'y applique
                line[:] = 0
        self.light = np.abs(light)
        self.tint = np.abs(self.vector - light[..., None]).max(axis=2)  # le JPG abîme surtout la teinte


def _frame(total: np.ndarray) -> list[int]:
    """Épaisseur du cadre éventuel, pour chaque côté (haut, droite, bas, gauche) : lignes sans fond avant le fond."""
    found = []
    for side in range(4):
        lines = np.rot90(total, side)[: max(2, round(max(total.shape) * 0.03))]
        clear = (lines <= 14).mean(axis=1)
        inside = np.nonzero(clear > 0.4)[0]
        found.append(int(inside[0]) if len(inside) and clear[0] < 0.1 else 0)
    return found


def _tolerance(total: np.ndarray, noise: float, strength: int) -> int:
    """Écart de couleur encore considéré comme du fond.

    On essaie des tolérances croissantes : la surface effacée grandit d'abord (grain de l'image), se stabilise quand tout
    le fond est pris, puis bondit quand l'effacement déborde dans le personnage. On se place au début du palier.
    """
    factor = max(1, round(max(total.shape) / 700))
    if factor > 1:
        rows, columns = total.shape[0] // factor, total.shape[1] // factor
        cells = total[: rows * factor, : columns * factor].reshape(rows, factor, columns, factor)
        total = cells.max(axis=(1, 3))  # le contour, même fin, reste une barrière
    areas = np.array([np.count_nonzero(outside(total <= step)) for step in _STEPS], float)
    growth = np.diff(areas) / np.maximum(areas[:-1], 1)
    first = next(i for i, step in enumerate(_STEPS) if step >= min(max(3.0, noise * 1.6 + 1), 40))
    while first < len(growth) - 1 and growth[first] > 0.004:
        first += 1
    last = first
    while last < len(growth) - 1 and growth[last] <= 0.006:
        last += 1
    return _STEPS[min(max(first + (last - first) // 3 + strength, 0), len(_STEPS) - 1)]


class _Regions:
    """Partage de l'image entre le fond, le personnage et les zones incertaines."""

    def __init__(self, difference: _Difference, noise: float, strength: int, share: np.ndarray | None = None) -> None:
        """``share`` : silhouette connue. Une zone de la couleur du fond qui s'y trouve est un vêtement, pas un vide."""
        self._total = total = difference.total
        corner = np.median(difference.back[:4].reshape(-1, 3), axis=0)
        self._vivid = float(corner.max() - corner.min()) >= 60  # fond vert, rose… : seul un vide a cette couleur
        # Écart d'un trait de contour : sur un fond sombre, même des vêtements foncés tranchent assez avec 28 niveaux.
        self._contrast = 60 if float(np.median(difference.back[:4])) > 90 else 28
        self.tolerance = tolerance = _tolerance(total, noise, strength)
        self.reach = reach = max(3, round(max(total.shape) / 260))
        like = total <= tolerance
        self._share = share
        if share is not None:
            kept = erode(share > 0.75, reach)
            like &= ~kept
        # Tout près du fond, on admet le grain du JPG et un léger halo, tant que la luminosité reste celle du fond.
        self._soft = (difference.light <= tolerance + 5) & (difference.tint <= 3 * tolerance + 14)
        if share is not None:
            self._soft &= ~kept
        empty = spread(spread(self._main(like), like, 4), self._soft, reach)
        if share is not None:  # entre un bras et le corps, par exemple
            empty |= opened((total <= 3 * tolerance + 14) & (share < 0.12), 2)
        self._label, count = components(like & ~empty)
        self._drop = np.zeros(count + 1, bool)
        self._zones: list[Zone] = []
        self.doubtful = 0
        self._empty = self._sort_zones(empty, count, noise)
        self._pieces, self._gone = self._loose_pieces(self._empty | self._drop[self._label])

    @staticmethod
    def _main(like: np.ndarray) -> np.ndarray:
        """Fond relié au haut ou aux côtés de l'image, sans passer par une brèche étroite du contour.

        Le bas ne compte pas : un buste y est souvent coupé, et sa chemise blanche n'est pas du fond.
        """
        clear = ~dilate(~like, 2)
        label, _count = components(np.pad(clear, ((1, 0), (1, 1)), constant_values=True))
        return (label == label[0, 0])[1:, 1:-1] & clear

    def _sort_zones(self, empty: np.ndarray, count: int, noise: float) -> np.ndarray:
        body = ~empty
        surface = max(1, int(np.count_nonzero(body)))
        lines = np.nonzero(body.any(axis=1))[0]
        if not count or not len(lines):
            return empty
        top, tall = int(lines[0]), int(lines[-1] - lines[0] + 1)
        sizes = np.bincount(self._label.ravel(), minlength=count + 1)
        rows, columns = np.nonzero(self._label)
        labels = self._label[rows, columns]
        low, high = np.full((2, count + 1), 1 << 30), np.zeros((2, count + 1), np.int64)
        for axis, values in enumerate((rows, columns)):
            np.minimum.at(low[axis], labels, values)
            np.maximum.at(high[axis], labels, values + 1)
        # Zones reliées au fond par une ouverture dont le grain du JPG cachait la couleur (entre deux mèches, par exemple)
        loose, _count = components(~dilate(self._total > max(32, 2 * self.tolerance)))
        outside = np.unique(loose[empty & (loose > 0)])
        linked = np.zeros(count + 1, bool)
        linked[np.unique(self._label[np.isin(loose, outside) & (self._label > 0)])] = True
        cropped = float(body[-1].mean()) > 0.12  # buste ou plan à mi-cuisses : l'image coupe le personnage
        touching = np.zeros(count + 1, bool)
        touching[np.unique(self._label[dilate(empty) & (self._label > 0)])] = True
        for index in np.nonzero(sizes >= 6)[0]:
            if not index:
                continue
            box = int(low[1, index]), int(low[0, index]), int(high[1, index]), int(high[0, index])
            inside = self._label[box[1] : box[3], box[0] : box[2]] == index
            if touching[index] and (sizes[index] < 80 or is_thin(inside, 3)):
                self._drop[index] = True  # filet de fond entre deux mèches
                continue
            share = sizes[index] / surface
            if share < 1.5e-4 or not (linked[index] or self._same_colour(box, inside, noise, share)):
                continue
            if self._share is not None:
                hole = float(np.median(self._share[box[1] : box[3], box[0] : box[2]][inside])) < 0.5
                sure = True
            else:
                hole, sure = self._is_hole(box, int(index), share, empty, top, tall, bool(linked[index]), cropped)
            self._drop[index] = hole
            self.doubtful += not sure
            self._zones.append(Zone(int(index), float(share), box, hole))
        return empty

    def _same_colour(self, box: tuple[int, int, int, int], inside: np.ndarray, noise: float, share: float) -> bool:
        """Une vraie ouverture a exactement la couleur du fond. Un tissu blanc est presque toujours un peu teinté."""
        core = ~dilate(~np.pad(inside, 1), 2)[1:-1, 1:-1]
        values = self._total[box[1] : box[3], box[0] : box[2]][core if np.count_nonzero(core) > 20 else inside]
        limit = max(self.tolerance * 0.7, 6) if self._vivid else max(1.6, noise + 1.0)
        return float(np.percentile(values, 60 if share > 0.004 else 80)) <= limit

    def _is_hole(
        self, box: tuple[int, int, int, int], index: int, share: float, empty: np.ndarray, top: int, tall: int,
        opened: bool, cropped: bool,
    ) -> tuple[bool, bool]:
        """(vide à travers lequel on voit le fond, vrai si c'est à peu près sûr)."""
        if self._vivid:
            return True, True
        height, width = empty.shape
        far = max(12, round(tall * 0.09))
        y0, y1 = max(0, box[1] - far), min(height, box[3] + far)
        x0, x1 = max(0, box[0] - far), min(width, box[2] + far)
        zone = self._label[y0:y1, x0:x1] == index
        around, total = empty[y0:y1, x0:x1], self._total[y0:y1, x0:x1]
        rim = dilate(zone, 6) & ~dilate(zone)
        clear_edge = float((total[rim] > self._contrast).mean()) if rim.any() else 0.0
        drawn = ~outside(~zone) & ~zone & (total > self._contrast * 0.7)  # traits tracés à l'intérieur
        folds = float(np.count_nonzero(drawn)) / max(1, np.count_nonzero(zone))
        line = max(5, round(tall * 0.007))  # épaisseur d'un simple trait de contour
        edge = zone & dilate(~zone)
        behind_line = float(dilate(around, line)[edge].mean()) if edge.any() else 0.0
        wall, grown = 0, zone
        while wall < far and not (grown & around).any():
            grown, wall = dilate(grown, 3), wall + 3
        if clear_edge < 0.35 or folds > 0.12:
            return False, True  # pas de contour net, ou des plis : c'est du tissu
        if opened:
            return True, True
        if behind_line > 0.15:
            return False, share < 6e-4  # séparée du fond par un seul trait : gant, manchette, chaussette…
        if share < 0.003:  # yeux, dents, boutons : on n'enlève que les petits vides tout proches de l'extérieur
            return wall < tall * 0.028, share < 4e-4
        high = cropped or (box[1] + box[3]) / 2 - top < tall * 0.62
        if share > 0.17:
            return True, False  # si grand, c'est presque toujours l'espace entre les jambes
        if wall >= far or (high and self._centred(box, index, empty)):
            return False, False  # au milieu du corps : chemise, tablier… Un vide est toujours d'un côté
        return True, share > 0.004

    def _centred(self, box: tuple[int, int, int, int], index: int, empty: np.ndarray) -> bool:
        """Vrai s'il y a à peu près autant de matière à gauche qu'à droite de la zone."""
        quarter = max(1, (box[3] - box[1]) // 4)
        sides = []
        for y in np.unique(np.linspace(box[1] + quarter, box[3] - 1 - quarter, 24).astype(np.int64)):
            inside = np.nonzero(self._label[y] == index)[0]
            if not len(inside):
                continue
            left, right = int(inside[0]), int(inside[-1])
            before, after = np.nonzero(empty[y, :left])[0], np.nonzero(empty[y, right + 1 :])[0]
            sides.append((left - before[-1] if len(before) else left, after[0] + 1 if len(after) else empty.shape[1] - right))
        if not sides:
            return False
        first, second = np.median(np.array(sides, float), axis=0)
        return min(first, second) > 0.45 * max(first, second)

    def _loose_pieces(self, empty: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Morceaux séparés du personnage. Les poussières pâles sont retirées d'office."""
        label, count = components(~empty)
        sizes = np.bincount(label.ravel(), minlength=count + 1)
        sizes[0] = 0
        strongest = np.zeros(count + 1, np.float32)
        rows, columns = np.nonzero(label)
        np.maximum.at(strongest, label[rows, columns], self._total[rows, columns])
        surface = int(sizes.sum())
        gone = (sizes < max(12, surface * 1.2e-5)) | ((sizes < surface * 6e-4) & (strongest < 60))
        gone[0] = False
        self._largest = int(sizes.argmax())
        return label, gone

    # ------------------------------------------------------------------ choix du joueur

    def element_at(self, x: int, y: int) -> int:
        """Élément cliquable : numéro de zone, ou numéro négatif d'un morceau détaché. 0 : rien à changer ici."""
        if not (0 <= y < self._label.shape[0] and 0 <= x < self._label.shape[1]):
            return 0
        zone = int(self._label[y, x])
        if zone and any(z.label == zone for z in self._zones):
            return zone
        piece = int(self._pieces[y, x])
        return -piece if piece and piece != self._largest else 0

    def choose(self, flips: Iterable[tuple[int, int]]) -> tuple[np.ndarray, list[Zone]]:
        """(points à effacer, zones) après les clics du joueur."""
        drop, gone = self._drop.copy(), self._gone.copy()
        for x, y in flips:
            element = self.element_at(x, y)
            if element > 0:
                drop[element] ^= True
            elif element < 0:
                gone[-element] ^= True
        holes = drop[self._label]
        empty = self._empty | spread(holes, self._soft & ~self._empty, self.reach) | gone[self._pieces]
        return empty, [Zone(z.label, z.share, z.box, bool(drop[z.label])) for z in self._zones]


# --------------------------------------------------------------------------- contour


def _soften(
    rgb: np.ndarray, difference: _Difference, empty: np.ndarray, tolerance: int, reach: int
) -> tuple[np.ndarray, np.ndarray]:
    """(opacité, couleur) de chaque point, de 0 à 255.

    Un point du contour est un mélange du fond et du personnage. En allant du fond vers l'intérieur, l'écart au fond
    grandit jusqu'à la vraie couleur du trait : le rapport entre les deux donne la part du personnage, et permet de
    retirer la part du fond. C'est ce qui évite le liseré clair autour du sprite sur un fond sombre.
    """
    height, width = empty.shape
    alpha = np.where(empty, 0.0, 255.0).astype(np.float32)
    colour = rgb.astype(np.float32)
    limit = min(48, 3 * tolerance + 14)  # en dessous : halo ou grain, trop pâle pour être un trait
    faint = (difference.total <= limit) & ~empty
    depth = _rising_edge(difference.total, empty, reach + 3)
    depth[_specks(faint, empty, depth > 0, reach + 4)] = 1
    rows, columns = np.nonzero(depth)
    if not len(rows):
        return alpha, colour
    plain = _wide(faint, reach // 2 + 2)[rows, columns]  # cheveux très clairs, tissu blanc : ce n'est pas un halo
    vector = difference.vector[rows, columns]
    own = np.sqrt((vector * vector).sum(axis=1)) + 1e-6
    # Force de chaque point du contour, propagée depuis l'intérieur le long des points de même direction de couleur
    strength = np.zeros((height, width), np.float32)
    strength[rows, columns] = own
    best = own.copy()
    for y in range(-3, 4):
        for x in range(-3, 4):
            apart = y * y + x * x
            if not 0 < apart <= 10:
                continue
            ys, xs = np.clip(rows + y, 0, height - 1), np.clip(columns + x, 0, width - 1)
            other = difference.vector[ys, xs]
            size = np.sqrt((other * other).sum(axis=1)) + 1e-6
            along = (other * vector).sum(axis=1) / own
            same_way = (along / size > (0.93 if apart <= 5 else 0.97)) & ~empty[ys, xs]
            best = np.where(same_way, np.maximum(best, along), best)
    strength[rows, columns] = best
    for _ in range(reach):  # contour adouci sur plusieurs points : la vraie couleur est un peu plus loin
        for y, x in _AROUND:
            ys, xs = np.clip(rows + y, 0, height - 1), np.clip(columns + x, 0, width - 1)
            other = difference.vector[ys, xs]
            size = np.sqrt((other * other).sum(axis=1)) + 1e-6
            closer = (size > own + 3) & ((other * vector).sum(axis=1) / (own * size) > 0.93)
            best = np.where(closer, np.maximum(best, strength[ys, xs]), best)
        strength[rows, columns] = best
    share = np.clip(own / best, 0, 1)
    share[(best < 90) & (depth[rows, columns] > 2)] = 1  # contour sans trait foncé : adouci sur deux points seulement
    share[plain] = np.where(depth[rows, columns][plain] > 1, 1, np.maximum(share[plain], 0.5))
    pale = (share > 0.9) & faint[rows, columns] & ~plain
    if pale.any():  # halo ou grain sans trait à côté : la plus faible opacité qui explique cette couleur
        back = difference.back[rows, columns][pale]
        room = np.maximum(np.where(vector[pale] > 0, 255 - back, back), 1)
        share[pale] = np.clip((np.abs(vector[pale]) / room).max(axis=1), 0, 1)
    share = _without_outliers(share, rows, columns, empty)
    alpha[rows, columns] = np.clip((share - 0.05) / 0.9, 0, 1) * 255
    colour[rows, columns] = np.clip(difference.back[rows, columns] + vector / np.maximum(share, 0.02)[:, None], 0, 255)
    return alpha, colour


def _without_outliers(share: np.ndarray, rows: np.ndarray, columns: np.ndarray, empty: np.ndarray) -> np.ndarray:
    """Ramène un point isolé, bien plus clair ou plus opaque que ses huit voisins, au niveau de ceux-ci.

    On compare au deuxième voisin le plus fort et le plus faible : une mèche d'un seul point de large est conservée.
    """
    height, width = empty.shape
    whole = np.where(empty, 0.0, 1.0).astype(np.float32)
    whole[rows, columns] = share
    around = np.stack([
        whole[np.clip(rows + y, 0, height - 1), np.clip(columns + x, 0, width - 1)] for y, x in _AROUND
    ])
    around.sort(axis=0)
    return np.clip(share, around[1], around[-2])


def _wide(mask: np.ndarray, radius: int) -> np.ndarray:
    """Zones de ``mask`` plus larges que ``2 × radius`` points quelque part."""
    label, count = components(mask)
    wide = np.zeros(count + 1, bool)
    wide[np.unique(label[~dilate(~mask, radius)])] = True
    wide[0] = False
    return wide[label]


def _rising_edge(total: np.ndarray, empty: np.ndarray, width: int) -> np.ndarray:
    """Points du contour : en partant du fond, ceux dont l'écart au fond augmente à chaque pas. Leur valeur est leur
    distance au fond ; 0 pour les autres points."""
    height, columns_count = empty.shape
    slope = min(4.0, 4400 / max(empty.shape))  # sur une grande image, le contour s'étale sur plus de points
    front, found = empty, np.zeros(empty.shape, np.uint8)
    for step in range(width):
        rows, columns = np.nonzero(dilate(front) & ~empty & (found == 0))
        if step and len(rows):
            before = np.full(len(rows), np.inf, np.float32)
            for y, x in _AROUND:
                ys, xs = np.clip(rows + y, 0, height - 1), np.clip(columns + x, 0, columns_count - 1)
                before = np.where(front[ys, xs], np.minimum(before, total[ys, xs]), before)
            rising = total[rows, columns] > before + slope
            rows, columns = rows[rising], columns[rising]
        if not len(rows):
            break
        front = np.zeros_like(empty)
        front[rows, columns] = True
        found[rows, columns] = step + 1
    return found


def _specks(pale: np.ndarray, empty: np.ndarray, edge: np.ndarray, width: int) -> np.ndarray:
    """Creux isolés dans un contour adouci (grain du JPG) : pâles, minuscules, et tout près du fond.

    Une grande zone pâle est au contraire un vrai morceau du personnage : cheveux clairs, tissu blanc.
    """
    label, count = components(pale & ~edge)
    if not count:
        return np.zeros_like(empty)
    sizes = np.bincount(label.ravel(), minlength=count + 1)
    small = sizes <= 60
    small[0] = False
    small[np.unique(label[~dilate(empty, width) & (label > 0)])] = False  # va plus loin que le contour
    beside = np.zeros(count + 1, bool)
    beside[np.unique(label[dilate(edge | empty) & (label > 0)])] = True
    return (small & beside)[label]
