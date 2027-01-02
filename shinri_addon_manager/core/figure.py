"""Repérer un personnage dans une image détourée : sa tête, ses yeux, ses pieds.

Deux images d'une même expression n'ont ni les mêmes marges ni les mêmes accessoires : comparer leurs rectangles visibles
ne dit donc rien de la taille du *personnage*. On cherche ici des repères qui, eux, se comparent :

* la silhouette, une fois retiré ce qui est fin (mèche, lame, ruban, pointe de cape), donne la tête et le bas du corps ;
* le visage, qu'un détecteur reconnaît quelle que soit la coiffure, révèle qu'on a pris un grand chapeau pour la tête.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from .faces import find_faces
from .images import Box, to_rgba
from .masks import biggest, components, dilate, erode, opened, outside

WORK_HEIGHT = 512  # hauteur à laquelle on examine le personnage
_LEAST = 40
SOLID = 128  # opacité à partir de laquelle un point fait partie du personnage
_WHOLE = 5.2  # nombre de têtes à partir duquel un personnage est forcément entier, ou presque
_HUMAN = 4.2, 9.5  # hauteur d'un humain, en têtes. En deçà : une mascotte, ou une coiffure prise pour la tête ; au-delà : une oreille, un poing levé
EYES = 0.65  # hauteur des yeux entre le sommet de la tête (0) et le menton (1)


def likely_human(heads: float) -> bool:
    """Un personnage haut d'autant de têtes peut être un humain."""
    return _HUMAN[0] <= heads <= _HUMAN[1]


@dataclass(frozen=True)
class Head:
    crown: float  # sommet, cheveux compris, mais sans une mèche isolée, une antenne ou un chapeau
    chin: float
    middle: float

    @property
    def size(self) -> float:
        return self.chin - self.crown

    @property
    def eyes(self) -> float:
        return self.crown + EYES * self.size


@dataclass(frozen=True)
class Figure:
    """Repères d'un personnage, en points de l'image entière."""

    size: tuple[int, int]
    box: Box  # tout ce qui est visible
    floor: float  # bas du personnage
    cut: bool  # l'image s'arrête avant les pieds (buste, mi-cuisses)
    head: Head
    top: float = 0.0  # haut du personnage, chapeau compris, mais sans ce qui est fin
    hat: float = 0.0  # chapeau : hauteur de la tête coiffée. Celle de la tête, estimée d'après le visage, est moins précise
    centre: float = 0.0  # milieu de la silhouette : lui, on le trouve toujours
    seen: bool = False  # un visage a confirmé la tête

    @property
    def tall(self) -> float:
        """Du sommet de la tête au bas du personnage."""
        return self.floor - self.head.crown

    @property
    def outline(self) -> float:
        """Hauteur de la silhouette entière, chapeau et oreilles compris."""
        return self.floor - self.top

    @property
    def human(self) -> bool:
        """La tête trouvée a la taille de celle d'un humain. Sinon, mieux vaut ne pas s'y fier et comparer les silhouettes."""
        heads = self.tall / max(self.head.size, 0.01)
        return bool(heads <= _HUMAN[1] if self.cut else likely_human(heads))

    def scaled(self, size: tuple[int, int]) -> "Figure":
        """Les mêmes repères, pour une version de l'image d'une autre taille."""
        across, down = size[0] / self.size[0], size[1] / self.size[1]
        left, top, right, bottom = self.box
        head = self.head
        return Figure(
            size, (round(left * across), round(top * down), round(right * across), round(bottom * down)),
            self.floor * down, self.cut, Head(head.crown * down, head.chin * down, head.middle * across), self.top * down,
            self.hat * down, self.centre * across, self.seen,
        )


def find_figure(image: QImage) -> Figure | None:
    """None si l'image est entièrement transparente."""
    width, height = image.width(), image.height()
    alpha = np.frombuffer(to_rgba(image), np.uint8).reshape(height, width, 4)[..., 3]
    solid = alpha >= SOLID
    rows, columns = np.nonzero(solid.any(1))[0], np.nonzero(solid.any(0))[0]
    if not len(rows):
        return None
    left, top, right, bottom = int(columns[0]), int(rows[0]), int(columns[-1]) + 1, int(rows[-1]) + 1
    factor = min(1.0, WORK_HEIGHT / (bottom - top))
    small = image.copy(left, top, right - left, bottom - top).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    if factor < 1:
        small = small.scaled(
            max(1, round((right - left) * factor)), max(1, round((bottom - top) * factor)),
            Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation,
        )
    pixels = np.frombuffer(to_rgba(small), np.uint8).reshape(small.height(), small.width(), 4)
    figure = _examine(pixels)
    across, down = (right - left) / small.width(), (bottom - top) / small.height()
    head = figure.head
    return Figure(
        (width, height), (left, top, right, bottom), top + figure.floor * down, figure.cut,
        Head(top + head.crown * down, top + head.chin * down, left + head.middle * across), top + figure.top * down,
        figure.hat * down, left + figure.centre * across, figure.seen,
    )


def _examine(pixels: np.ndarray) -> Figure:
    """Repères, dans l'image réduite à sa partie visible."""
    height, width = pixels.shape[:2]
    solid = pixels[..., 3] >= SOLID
    if height < _LEAST:  # trop petite pour y reconnaître quoi que ce soit : proportions habituelles
        return Figure((width, height), (0, 0, width, height), float(height), False, Head(0.0, height / 6, width / 2), centre=width / 2)
    radius = max(1, round(height * 0.012))
    margin = radius + 1
    thick = opened(np.pad(solid, margin), radius)[margin:-margin, margin:-margin]
    body = biggest(thick)
    if not body.any():
        body = biggest(solid)
    body = body | _loose_head(thick, body)
    head = _head(body)
    top = float(np.nonzero(body.any(1))[0][0])
    floor, cut = _bottom(solid, body, head)
    bare, seen = _bare_head(pixels, solid, body, head, floor)
    hat = 0.0
    if bare is not None and floor - bare.crown < 8.5 * bare.size:  # personne n'a la tête plus petite que cela
        hat, head = max(bare.chin, head.chin) - head.crown, bare
        floor, cut = _bottom(solid, body, head)
    centre = float(np.average(np.arange(width) + 0.5, weights=body.sum(0)))
    return Figure((width, height), (0, 0, width, height), floor, cut, head, top, hat, centre, seen)


# --------------------------------------------------------------------------- silhouette


def _loose_head(thick: np.ndarray, body: np.ndarray) -> np.ndarray:
    """Tête séparée du corps par un vide ou par un cou très fin : elle est assez grande, et juste au-dessus."""
    found = np.zeros_like(body)
    rows, columns = np.nonzero(body.any(1))[0], np.nonzero(body.any(0))[0]
    if not len(rows):
        return found
    label, count = components(thick & ~body)
    for number in range(1, count + 1):
        part = label == number
        if part.sum() >= 0.06 * body.sum():
            down, across = np.nonzero(part)
            if down.max() <= rows[0] + 0.05 * len(body) and columns[0] <= across.mean() <= columns[-1]:
                found |= part
    return found


def _runs(row: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(débuts, fins) des segments visibles d'une ligne."""
    steps = np.diff(np.concatenate(([0], row.astype(np.int8), [0])))
    return np.nonzero(steps == 1)[0], np.nonzero(steps == -1)[0]


def _head(body: np.ndarray) -> Head:
    """La première masse large en partant du haut. Bien trop petite pour ce corps, c'est une oreille ou un poing levé : la tête est la suivante."""
    height, least = len(body), max(3.0, len(body) * 0.085)
    bottom = float(np.nonzero(body.any(1))[0][-1]) + 1
    first = None
    for _turn in range(5):
        head, breadth = _mass(body, least)
        first = first or head
        if (bottom - head.crown) / head.size <= _HUMAN[1]:
            return head
        least = 1.25 * max(breadth, least)
        if least > 0.5 * height:
            break
    return first


def _mass(body: np.ndarray, least: float) -> tuple[Head, float]:
    """(première masse d'au moins cette largeur, suivie jusqu'au cou ; sa largeur)."""
    height = len(body)
    first, track = None, []
    for y in range(height):
        starts, ends = _runs(body[y])
        if not len(starts):
            if first is not None:
                break
            continue
        if first is None:
            widest = int(np.argmax(ends - starts))
            if ends[widest] - starts[widest] < least:
                continue
            first = y
            track.append((int(starts[widest]), int(ends[widest])))
            continue
        shared = np.minimum(ends, track[-1][1]) - np.maximum(starts, track[-1][0])
        best = int(np.argmax(shared))
        if shared[best] <= 0:
            break
        track.append((int(starts[best]), int(ends[best])))
    if first is None:
        rows, columns = np.nonzero(body.any(1))[0], np.nonzero(body.any(0))[0]
        top, bottom = int(rows[0]), int(rows[-1]) + 1
        side = min(bottom - top, int(columns[-1]) + 1 - int(columns[0]))
        return Head(top, top + side, (columns[0] + columns[-1] + 1) / 2), float(side)
    edges = np.array(track, np.float32)
    spans = edges[:, 1] - edges[:, 0]
    breadth, y = float(spans[0]), 0
    while y < len(spans) and y < 0.8 * breadth:  # la tête est à peu près aussi haute que large
        breadth = max(breadth, float(spans[y]))
        y += 1
    chin = _neck(spans, breadth)
    if chin is None:
        chin = min(float(breadth), len(spans) - 1.0)
    upper = slice(round(chin * 0.25), max(round(chin * 0.25) + 1, round(chin * 0.9)))
    middle = float(np.median(edges[upper].mean(1)))
    return Head(float(first), first + max(chin, 2.0), middle), float(breadth)


def _neck(spans: np.ndarray, breadth: float) -> float | None:
    """Rétrécissement suivi d'un élargissement (les épaules). None si les cheveux ou un col le cachent."""
    low, high = round(0.55 * breadth), min(len(spans), round(1.6 * breadth))
    if high - low < 3:
        return None
    at = low + int(np.argmin(spans[low:high]))
    narrow = float(spans[at])
    after = spans[at : at + max(2, round(0.6 * breadth))]
    if narrow > 0.82 * breadth or float(after.max()) < 1.2 * narrow:
        return None
    return max(at - 0.04 * breadth, 0.5 * breadth)  # le menton est juste au-dessus du cou


def _bottom(solid: np.ndarray, body: np.ndarray, head: Head) -> tuple[float, bool]:
    """(bas du personnage, vrai s'il est coupé net au lieu d'avoir des pieds)."""
    height = len(solid)
    label, _count = components(solid)
    kept = np.unique(label[body])
    whole = np.isin(label, kept[kept > 0])
    cover = whole.sum(1)
    rows = np.nonzero(cover >= max(2, height * 0.012))[0]
    if not len(rows):
        return float(height), False
    floor = int(rows[-1]) + 1
    if floor - head.crown > _WHOLE * head.size:
        return float(floor), False  # cinq têtes et plus : on voit au moins ses chevilles
    return float(floor), _cut_off(whole, floor, height)


def _cut_off(whole: np.ndarray, floor: int, height: int) -> bool:
    """Vrai si le personnage s'arrête net : une jupe, un buste ou deux cuisses, plutôt que des chaussures."""
    thin = max(2, round(height * 0.012))
    edge, above = whole[max(0, floor - thin) : floor], whole[max(0, floor - round(height * 0.055))]
    if float(np.median(edge.sum(1))) < 0.72 * above.sum():
        return False
    parts = []
    for start, end in zip(*_runs(edge[0])):
        if end - start >= height * 0.02:
            flat = edge[-1, start:end].mean() + edge[-2, start:end].mean() > 1.2
            parts.append((int(end - start), int(above[start:end].sum()), flat))
    if not parts:
        return False
    widest = max(parts)
    if widest[0] >= height * 0.12 and widest[2]:
        return True
    # Deux jambes coupées à la même hauteur ont partout la même largeur ; une chaussure déborde de la cheville.
    return all(flat and width <= 1.15 * max(before, 1) for width, before, flat in parts)


# --------------------------------------------------------------------------- visage

_SEEN = 8  # votes à partir desquels un visage est crédible
_CLEAR = 10  # votes à partir desquels on le croit même s'il est plus bas que la tête supposée
_TALL = 1.17  # au-delà, ce que l'on a pris pour la tête est trop haut pour ce visage (sans chapeau : 0,95 à 1,07)
_EYES, _CHIN = 0.42, 0.72  # hauteur des yeux et du menton dans le carré qui encadre un visage


def _bare_head(pixels: np.ndarray, solid: np.ndarray, body: np.ndarray, head: Head, floor: float) -> tuple[Head | None, bool]:
    """(la tête sous un chapeau ou une coiffure démesurée, d'après son visage ; vrai si un visage a été vu). None si la silhouette a
    déjà la bonne taille."""
    size, middle = head.size, head.middle
    centres = (middle - 0.7 * size, head.crown + 0.2 * size, middle + 0.7 * size, min(0.75 * len(body), head.crown + 1.9 * size))
    spots = find_faces(pixels, centres, 0.35 * size, 1.4 * size)
    if spots and spots[0].votes >= _SEEN:
        face = spots[0]
        eyes, centre = face.top + _EYES * face.side, face.left + face.side / 2
        across = _across(body, eyes, centre)
        real = face.side  # sans chapeau, une tête est aussi haute que ce carré, et que la chevelure est large à hauteur des yeux
        if 0.6 * real < across < 1.35 * real:
            real = (real * across) ** 0.5
        below = eyes > head.chin and face.votes >= _CLEAR and face.side > 0.85 * size  # la silhouette s'est arrêtée au chapeau
        if size < _TALL * real and not below:
            return None, True
        chin = head.chin if 0.55 < (head.chin - face.top) / face.side < 0.95 else face.top + _CHIN * face.side
        return Head(chin - real, chin, centre), True
    seen = _face(pixels, solid, body)  # visage trop simple ou trop caché : on se fie à la couleur de la peau
    if seen is None or not _under_hat(head, seen, floor - head.crown):
        return None, seen is not None
    return Head(seen.chin - 1.4 * seen.size, seen.chin, seen.middle), True


def _across(body: np.ndarray, y: float, x: float) -> float:
    """Largeur de la silhouette à cette hauteur, autour de ce point."""
    spans = []
    for row in body[max(0, round(y) - 3) : round(y) + 4]:
        starts, ends = _runs(row)
        around = np.nonzero((starts <= x) & (ends > x))[0]
        if len(around):
            spans.append(int(ends[around[0]] - starts[around[0]]))
    return float(np.median(spans)) if spans else 0.0


@dataclass(frozen=True)
class _Face:
    eyes: float
    chin: float
    middle: float
    size: float  # largeur


def _skin(pixels: np.ndarray) -> np.ndarray:
    """Points dont la couleur est celle d'une peau, claire ou foncée."""
    red, green, blue = (pixels[..., i].astype(np.int16) for i in range(3))
    span = red - blue
    hue = 60.0 * (green - blue) / np.maximum(span, 1)
    share = span / np.maximum(red, 1)
    return (
        (pixels[..., 3] >= SOLID) & (red >= 110) & (red >= green) & (green >= blue - 4) & (span >= 7)
        & (red - green <= 85) & (share <= np.where(red >= 215, 0.42, 0.58)) & (hue <= 44)
    )


def _face(pixels: np.ndarray, solid: np.ndarray, body: np.ndarray) -> _Face | None:
    """La tache de peau la plus haute où l'on distingue deux yeux. Une main ou une épaule n'en ont pas."""
    height = len(pixels)
    skin = _skin(pixels) & dilate(body, 2)
    skin[round(height * 0.7) :] = False
    reach = max(1, round(height * 0.006))
    joined = erode(dilate(np.pad(skin, reach), reach), reach)[reach:-reach, reach:-reach] & solid
    joined = ~outside(~joined)  # les yeux et la bouche sont des trous dans le visage
    joined = opened(np.pad(joined, reach + 1), reach)[reach + 1 : -reach - 1, reach + 1 : -reach - 1]
    label, count = components(joined)
    found = []
    for number in range(1, count + 1):
        spot = label == number
        rows = np.nonzero(spot.any(1))[0]
        if len(rows) >= height * 0.03:
            face = _as_face(spot[rows[0] : rows[-1] + 1], skin[rows[0] : rows[-1] + 1])
            if face is not None:
                found.append(replace(face, eyes=face.eyes + rows[0], chin=face.chin + rows[0]))
    if not found:
        return None
    largest = max(face.size for face in found)
    return min((face for face in found if face.size >= 0.4 * largest), key=lambda face: face.eyes)


def _as_face(spot: np.ndarray, skin: np.ndarray) -> _Face | None:
    """Repères de cette tache, si c'est un visage. Le cou, de la même couleur, est écarté parce qu'il est plus étroit."""
    rows = len(spot)
    starts = spot.argmax(1)
    ends = spot.shape[1] - spot[:, ::-1].argmax(1)
    spans = (ends - starts).astype(np.float32)
    size = float(np.percentile(spans[: max(3, round(0.8 * rows))], 92))
    if size < 8:
        return None
    widest = int(np.argmax(spans >= size * 0.97))
    narrow = np.nonzero(spans[widest + 1 :] < 0.62 * size)[0]
    chin = widest + 1 + int(narrow[0]) if len(narrow) else rows
    middle = float(np.average(((starts + ends) / 2)[:chin], weights=spans[:chin]))
    pattern = []
    for y in range(max(0, chin - round(1.25 * size)), max(0, chin - round(0.2 * size))):
        left, right, centre = int(starts[y]), int(ends[y]), round((starts[y] + ends[y]) / 2)
        if right - left < 0.6 * size:
            continue
        line, bridge = skin[y], max(1, round(0.05 * size))
        sides = line[left:centre], line[centre:right]
        dark = [1 - float(side.mean()) for side in sides]  # part de l'œil (iris, cils) de chaque côté du nez
        if line[centre - bridge : centre + bridge + 1].mean() > 0.6 and all(0.18 <= share <= 0.85 for share in dark):
            pattern.append(y)
    if len(pattern) < max(3, 0.05 * size):
        return None
    return _Face(float(np.median(pattern)), float(chin), middle, size)


def _under_hat(head: Head, face: _Face, tall: float) -> bool:
    """Vrai si un chapeau fausse la tête : il la cache, ou la rend bien plus haute que ne le veut ce visage."""
    if abs(face.middle - head.middle) > 0.5 * max(head.size, face.size) or face.eyes > head.crown + 0.45 * tall:
        return False
    if face.eyes < head.chin:
        return head.size > 1.6 * face.size
    return face.chin - face.size < head.chin + 0.25 * head.size
