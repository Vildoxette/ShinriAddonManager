"""Poser l'image du joueur dans le cadre du jeu, à la taille et à l'endroit du personnage d'origine.

En procès, le jeu étire chaque sprite sur un panneau de hauteur fixe : ce qui compte est la place que le personnage occupe
*dans* le cadre, pas les dimensions du fichier. Redimensionner l'image entière, marges vides comprises, donne donc un
personnage minuscule. On compare ici les personnages eux-mêmes (``figure``) :

* debout tous les deux : même hauteur des yeux au-dessus du sol, les pieds au même endroit ;
* coupé aux cuisses ou au buste : même taille de tête, les yeux à la même hauteur ;
* une mascotte, ou une tête introuvable (oreilles, bras levé, coiffure énorme) : même hauteur de silhouette, les pieds au même
  endroit, et rien ne dépasse du cadre.

Les expressions d'un même personnage ont toutes la même taille de tête : il ne grandit ni ne rétrécit de l'une à l'autre.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from statistics import median
from typing import Iterable, Sequence

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter

from .figure import EYES, Figure, Head, likely_human
from .images import clean_edges, from_rgba, to_rgba

_STEADY = 0.04  # écart de taille toléré entre deux expressions d'un même personnage
_SAME = 0.06  # têtes de même taille, à une mesure près : les images ont la même échelle
_ROUGH = 0.08  # la même chose quand un chapeau cache la tête : sa taille est estimée d'après le visage
_DRIFT = 0.04  # décalage de la tête d'une expression à l'autre que l'on reprend de l'original (part du cadre)
_ALIKE = 0.2  # écart de proportions toléré entre deux images d'un même personnage : une pose, un bras levé
_LIKELY = 0.7, 1.45  # hauteur de la silhouette par rapport à l'original : en dehors, la tête a été mal trouvée
_UNSEEN = 0.86, 1.16  # la même chose quand aucun visage n'a confirmé la tête : une oreille peut en avoir la taille
_SCALE = 0.6, 1.6  # la même chose, entre l'échelle d'une image et celle des autres images de son personnage
_ALPHA_TEST = 204  # en procès, le jeu n'affiche que les points au moins aussi opaques (« $alphatestreference 0.8 »)
MAX_SIDE = 4096


@dataclass(frozen=True)
class Tweak:
    """Réglage du joueur, par rapport au placement automatique."""

    scale: float = 1.0  # taille du personnage
    x: float = 0.0  # décalage, en points du cadre
    y: float = 0.0
    wide: bool = False  # cadre élargi : rien n'est coupé sur les côtés

    @property
    def neutral(self) -> bool:
        return self == Tweak()

    def close(self, other: "Tweak") -> bool:
        """Même taille et même place, à ce que l'œil peut voir. L'élargissement du cadre n'y change rien."""
        return abs(self.scale / other.scale - 1) < 0.004 and abs(self.x - other.x) < 1 and abs(self.y - other.y) < 1

    def to_json(self) -> dict:
        return {"scale": self.scale, "x": self.x, "y": self.y, "wide": self.wide}  # sans arrondi : même image, au point près

    @classmethod
    def load(cls, data: object) -> "Tweak | None":
        """None si ce n'est pas un réglage lisible."""
        try:
            assert isinstance(data, dict)
            scale, x, y = (float(data.get(key, usual)) for key, usual in (("scale", 1.0), ("x", 0.0), ("y", 0.0)))
            return cls(scale, x, y, bool(data.get("wide"))) if 0.02 <= scale <= 50 and abs(x) + abs(y) < 1e5 else None
        except (AssertionError, TypeError, ValueError):
            return None


@dataclass(frozen=True)
class Placement:
    """Point du cadre = ``zoom`` × point de l'image + (``x``, ``y``)."""

    zoom: float
    x: float
    y: float
    size: tuple[int, int]  # cadre
    anchor: tuple[float, float]  # milieu des yeux, dans le cadre : il ne bouge pas quand on change la taille

    def adjusted(self, tweak: Tweak | None) -> "Placement":
        if tweak is None or tweak.neutral:
            return self
        (ax, ay), grow = self.anchor, tweak.scale
        moved = Placement(
            self.zoom * grow, ax + tweak.x - (ax - self.x) * grow, ay + tweak.y - (ay - self.y) * grow, self.size,
            (ax + tweak.x, ay + tweak.y),
        )
        return moved.widened() if tweak.wide else moved

    def widened(self) -> "Placement":
        """Cadre deux fois plus large, de même hauteur : le personnage garde sa taille et sa place à l'écran."""
        width, height = self.size
        wider = min(MAX_SIDE, 2 * width)
        shift = (wider - width) / 2
        return replace(self, x=self.x + shift, size=(wider, height), anchor=(self.anchor[0] + shift, self.anchor[1]))

    def close(self, other: "Placement") -> bool:
        """Même image, à ce que l'œil peut voir."""
        tweak, unit = self.tweak_from(other), self.size[1] / 512
        return self.size == other.size and replace(tweak, x=tweak.x / unit, y=tweak.y / unit).close(Tweak())

    def tweak_from(self, auto: "Placement") -> Tweak:
        """Réglage qui mène de ``auto`` à ce placement."""
        wide = self.size[0] > auto.size[0]
        shift = (self.size[0] - auto.size[0]) / 2 if wide else 0.0
        grow = self.zoom / auto.zoom
        ax, ay = auto.anchor
        x, y = self.x - shift - ax + (ax - auto.x) * grow, self.y - ay + (ay - auto.y) * grow
        return Tweak(grow, x, y, wide)

    def scaled(self, factor: float) -> "Placement":
        width, height = max(1, round(self.size[0] * factor)), max(1, round(self.size[1] * factor))
        return Placement(
            self.zoom * factor, self.x * factor, self.y * factor, (width, height),
            (self.anchor[0] * factor, self.anchor[1] * factor),
        )

    def of_source(self, factor: float) -> "Placement":
        """Même résultat, pour une version ``factor`` fois plus petite de l'image."""
        return replace(self, zoom=self.zoom / factor)

    def beyond(self, box: Sequence[float]) -> tuple[float, float, float, float]:
        """De combien ce rectangle de l'image dépasse du cadre : (gauche, haut, droite, bas), en points du cadre."""
        left, top, right, bottom = box
        width, height = self.size
        return (
            max(0.0, -(left * self.zoom + self.x)), max(0.0, -(top * self.zoom + self.y)),
            max(0.0, right * self.zoom + self.x - width), max(0.0, bottom * self.zoom + self.y - height),
        )


@dataclass(frozen=True)
class Measure:
    """Taille d'un personnage dans l'image du joueur."""

    head: float
    body: float  # des yeux aux pieds ; 0 : l'image s'arrête avant
    placed: float = 0.0  # taille de sa tête dans le cadre du jeu, une fois l'image placée
    hat: float = 0.0  # hauteur de la tête coiffée, s'il porte un chapeau
    outline: float = 0.0  # hauteur de la silhouette entière ; 0 : inconnue
    wide: float = 0.0  # largeur de tout ce qui est visible
    canvas: tuple[int, int] = (0, 0)  # dimensions de l'image : les expressions d'un même jeu ont les mêmes, et la même échelle
    human: bool = True  # sa tête a une taille crédible
    seen: bool = True  # et un visage l'a confirmée

    def alike(self, other: "Measure") -> bool:
        """Les deux images sont à la même échelle : leurs têtes ont la même taille."""
        return bool(self.hat) == bool(other.hat) and abs((other.hat or other.head) / (self.hat or self.head) - 1) <= _SAME


@dataclass(frozen=True)
class Usual:
    """Place habituelle du personnage d'origine dans le cadre."""

    size: tuple[int, int]
    eyes: float
    floor: float
    head: float  # taille de la tête
    middle: float
    cut: bool
    outline: float  # hauteur de la silhouette entière
    centre: float  # son milieu
    human: bool = True  # ses têtes sont crédibles
    seen: bool = True  # et des visages les ont confirmées

    @property
    def body(self) -> float:
        return self.floor - self.eyes

    @classmethod
    def of(cls, figures: Iterable[Figure]) -> "Usual":
        """D'après plusieurs expressions : une pose inhabituelle, ou une tête mal trouvée, ne compte pas."""
        figures = list(figures)
        human = [f for f in figures if f.human]
        trusted = 2 * len(human) > len(figures) and _steady([f.outline / f.head.size for f in human])
        heads = human if trusted else figures
        return cls(
            figures[0].size, median(f.head.eyes for f in heads), median(f.floor for f in figures),
            median(f.head.size for f in heads), median(f.head.middle for f in heads),
            2 * sum(f.cut for f in figures) > len(figures), median(f.outline for f in figures), median(f.centre for f in figures),
            trusted, 2 * sum(f.seen for f in heads) >= len(heads),
        )

    @classmethod
    def standing(cls, size: tuple[int, int]) -> "Usual":
        """Personnage de taille moyenne, quand on ne connaît pas l'original."""
        width, height = size
        return cls(size, 0.26 * height, float(height), 0.14 * height, width / 2, False, 0.83 * height, width / 2)


def measure(figure: Figure) -> Measure:
    left, _top, right, _bottom = figure.box
    return Measure(
        figure.head.size, 0.0 if figure.cut else figure.floor - figure.head.eyes, 0.0, figure.hat, figure.outline, float(right - left),
        figure.size, figure.human, figure.seen,
    )


def head_size(usual: Usual, company: Iterable[Measure]) -> float:
    """Taille de la tête dans le cadre, commune à toutes les images d'un même personnage."""
    company = list(company)
    placed = [m.placed for m in company if m.placed and m.body]  # les bustes ont pu être agrandis
    if placed:
        return median(placed)
    if not usual.cut:
        standing = [m.head * usual.body / m.body for m in company if m.body > 0]
        if standing:
            return median(standing)
    return usual.head


def on_screen(top: float, height: float) -> float:
    """Ligne du cadre au-dessous de laquelle la caméra du procès ne montre plus rien. ``top`` : première ligne visible.

    Calcul du jeu : caméra à 100 unités, champ de 50°, à la hauteur « 70 × (part visible + 0,05) », devant un panneau de 72.
    """
    seen = 1 - top / height
    return min(height, height * (1.419 - 0.972 * seen))


def automatic(
    figure: Figure, original: Figure | None, usual: Usual, company: Iterable[Measure] = (), bottom: float | None = None
) -> Placement:
    """Placement d'un personnage détouré. ``company`` : les autres images du même personnage, y compris celle-ci.
    ``bottom`` : ligne que l'image doit atteindre pour que sa coupe ne se voie pas (par défaut, d'après la caméra)."""
    company = [*company] or [measure(figure)]
    known, seen = _has_head(company), usual.seen and 2 * sum(m.seen for m in company) >= len(company)
    if usual.human and figure.human and known:
        found = _by_head(figure, original if original is not None and original.human else None, usual, [m for m in company if m.human], bottom)
        if _likely(figure, found, usual, seen):
            return found
    return _by_outline(figure, original, usual, company, usual.human and known and seen)


def _steady(shares: Sequence[float]) -> bool:
    """La plupart de ces têtes ont la même taille par rapport au corps : on a trouvé la même chose sur chaque image."""
    usual = median(shares)
    return 5 * sum(abs(share / usual - 1) <= _ALIKE for share in shares) >= 3 * len(shares)


def _has_head(company: Iterable[Measure]) -> bool:
    """On sait mesurer la tête de ce personnage. Toutes ses images se placent alors de la même façon."""
    standing = [m for m in company if m.body > 0 and m.outline > 0]
    human = [m for m in standing if m.human]
    return not standing or (2 * len(human) > len(standing) and _steady([m.outline / m.head for m in human]))


def _likely(figure: Figure, found: Placement, usual: Usual, seen: bool) -> bool:
    """Le personnage ainsi posé a une taille plausible. Sinon, c'est que l'on a pris autre chose pour sa tête. ``seen`` : des
    visages ont été reconnus."""
    width, height = usual.size
    if figure.cut or usual.cut:
        left, _top, right, _bottom = figure.box
        return -(figure.top * found.zoom + found.y) <= 0.15 * height and (right - left) * found.zoom <= 1.8 * max(width, 0.5 * height)
    least, most = _LIKELY if seen else _UNSEEN
    return least <= figure.outline * found.zoom / max(usual.outline, 1.0) <= most


def _by_outline(figure: Figure, original: Figure | None, usual: Usual, company: Iterable[Measure], known: bool) -> Placement:
    """Même hauteur de silhouette que l'original, les pieds au même endroit, et rien ne dépasse du cadre. ``known`` : les autres
    images de ce personnage, elles, ont une tête : autant garder leur échelle."""
    width, height = usual.size
    left, top, right, _bottom = figure.box
    own, zoom = usual.outline / max(figure.outline, 1.0), 0.0
    mates = [m for m in company if m.outline > 0 and m.canvas == figure.size]  # même échelle : une seule taille pour toutes
    placed = [m.placed / m.head for m in mates if m.placed and m.head > 0]
    by_body = [usual.body / m.body for m in mates if m.human and m.body > 0] if known else []
    for found in (placed, by_body, [usual.outline / m.outline for m in mates]):
        if found and _SCALE[0] <= median(found) / own <= _SCALE[1]:
            zoom = median(found)
            break
    floor = _near(original.floor, usual.floor, _DRIFT * height) if original is not None else usual.floor
    widest = max([m.wide for m in mates] + [float(right - left), 1.0])
    room = 2 * width if width < height else width  # une peluche est aussi large que haute : le jeu accepte un cadre élargi
    zoom = min(zoom or own, 0.98 * room / widest, floor / max(figure.floor - top, 1.0))
    middle = _near(original.centre, usual.centre, _DRIFT * width) if original is not None else usual.centre
    aside = 0.0 if (right - left) * zoom <= width else (room - width) / 2
    x = min(max(middle - figure.centre * zoom, -aside - left * zoom), width + aside - right * zoom)
    return Placement(zoom, x, floor - figure.floor * zoom, usual.size, (middle, floor))


def _by_head(figure: Figure, original: Figure | None, usual: Usual, company: list[Measure], bottom: float | None) -> Placement:
    width, height = usual.size
    mine = measure(figure)
    company = company or [mine]
    head, target = figure.head, head_size(usual, company)
    same = [m for m in company if mine.alike(m)] or [mine]
    size = median(m.head for m in ([m for m in same if m.placed] or same))  # d'abord comme celles qui sont déjà en place
    if not figure.cut and not usual.cut:
        by_head, steady = target / size, _ROUGH if figure.hat else _STEADY
        zoom = usual.body / max(figure.floor - head.eyes, 1.0)
        zoom = min(max(zoom, by_head * (1 - steady)), by_head * (1 + steady))
        y = usual.floor - figure.floor * zoom
    else:
        zoom = target / size
        eyes = _near(original.head.eyes, usual.eyes, _DRIFT * height) if original is not None else usual.eyes
        busts = [m for m in company if m.placed and not m.body]
        if figure.cut and busts:  # comme les bustes déjà en place, qui ont été agrandis s'il le fallait
            mates = [m.placed / m.head for m in busts if mine.alike(m)]
            zoom = median(mates) if mates else median(m.placed for m in busts) / size
        elif figure.cut:
            top = eyes - (head.eyes - figure.box[1]) * zoom
            needed = min(height, on_screen(max(top, 0.0), height) + 0.03 * height) if bottom is None else bottom
            reached = figure.floor - head.eyes
            if eyes + reached * zoom < needed:  # on l'agrandit un peu pour que sa coupe ne se voie pas
                zoom = min((needed - eyes) / max(reached, 1.0), zoom * (1.3 if bottom is None else 1.6))
        y = eyes - head.eyes * zoom
    above = -(figure.top * zoom + y)
    if above > 0 and not figure.cut:  # grand chapeau, bras levé : les pieds sont de toute façon derrière le pupitre
        y += min(above, 0.05 * height)
        above -= 0.05 * height
        if above > 0 and not usual.cut:  # ce qui dépasse encore serait coupé : ce personnage-là est un peu plus petit
            floor, less = figure.floor * zoom + y, max(0.88, 1 - above / (figure.outline * zoom))
            zoom *= less
            y = floor - figure.floor * zoom
    middle = _near(original.head.middle, usual.middle, _DRIFT * width) if original is not None else usual.middle
    x = middle - head.middle * zoom
    return Placement(zoom, x, y, usual.size, (middle, head.eyes * zoom + y))


def _near(value: float, usual: float, most: float) -> float:
    return min(max(value, usual - most), usual + most)


def covering(image: tuple[int, int], size: tuple[int, int]) -> Placement:
    """Image avec décor : elle remplit tout le cadre, et ce qui dépasse est rogné."""
    zoom = max(size[0] / image[0], size[1] / image[1])
    return _centred(image, size, zoom, (size[1] - image[1] * zoom) / 2)


def contained(image: tuple[int, int], size: tuple[int, int], top: float = 0.0, floor: float | None = None) -> Placement:
    """Image avec décor, à la place d'un personnage en pied : elle reste entière."""
    floor = size[1] if floor is None else floor
    zoom = min(size[0] / image[0], (floor - top) / image[1])
    return _centred(image, size, zoom, floor - image[1] * zoom)


def untouched(image: tuple[int, int], size: tuple[int, int]) -> Placement:
    """Image déjà composée pour cet emplacement : ses marges sont voulues."""
    zoom = min(size[0] / image[0], size[1] / image[1])
    return _centred(image, size, zoom, (size[1] - image[1] * zoom) / 2)


def as_drawn(image: tuple[int, int], size: tuple[int, int]) -> Placement:
    """Sprite de procès tel que le jeu l'afficherait sans rien changer : étiré sur toute la hauteur du cadre."""
    drawn = _centred(image, size, size[1] / image[1], 0.0)
    return drawn.widened() if image[0] * drawn.zoom > size[0] + 1 else drawn


def around(box: Sequence[float], size: tuple[int, int]) -> Placement:
    """Ce rectangle de l'image (la tête) occupe tout le cadre."""
    left, top, right, bottom = box
    zoom = min(size) / max(right - left, bottom - top, 1)
    x, y = (size[0] - (left + right) * zoom) / 2, (size[1] - (top + bottom) * zoom) / 2
    return Placement(zoom, x, y, size, (size[0] / 2, size[1] / 2))


def fitted(box: Sequence[float], place: Sequence[float], size: tuple[int, int]) -> Placement:
    """La partie visible de l'image (``box``) prend la place de celle de l'original (``place``)."""
    left, top, right, bottom = box
    zoom = min((place[2] - place[0]) / (right - left), (place[3] - place[1]) / (bottom - top))
    x = (place[0] + place[2]) / 2 - (left + right) / 2 * zoom
    y = place[3] - bottom * zoom if place[3] >= 0.97 * size[1] else (place[1] + place[3]) / 2 - (top + bottom) / 2 * zoom
    return Placement(zoom, x, y, size, ((place[0] + place[2]) / 2, y + (top + bottom) / 2 * zoom))


def _centred(image: tuple[int, int], size: tuple[int, int], zoom: float, y: float) -> Placement:
    x = (size[0] - image[0] * zoom) / 2
    return Placement(zoom, x, y, size, (size[0] / 2, y + image[1] * zoom / 2))


# --------------------------------------------------------------------------- dessin


def paint(image: QImage, placement: Placement, *, crisp: bool = False) -> QImage:
    """L'image telle qu'elle sera écrite pour le jeu. ``crisp`` : sprite de procès (voir ``_firm``)."""
    width, height = placement.size
    out = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(0)
    source, zoom = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied), placement.zoom
    if zoom < 0.5:  # réduction forte : Qt lisse mieux en réduisant d'abord l'image entière
        small = max(1, round(image.width() * zoom)), max(1, round(image.height() * zoom))
        source = source.scaled(*small, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.translate(placement.x, placement.y)
    painter.scale(image.width() * zoom / source.width(), image.height() * zoom / source.height())
    painter.drawImage(0, 0, source)
    painter.end()
    return clean_edges(_firm(out) if crisp else out)


_FIRM = bytes(
    0 if v < 10 else v if v <= 90 else round(90 + (v - 90) * (_ALPHA_TEST - 90) / (128 - 90)) if v <= 128
    else round(_ALPHA_TEST + (v - 128) * (255 - _ALPHA_TEST) / (255 - 128)) for v in range(256)
)


def _firm(image: QImage) -> QImage:
    """Garde en procès les cheveux et les contours fins : le jeu y efface tout point opaque à moins de 80 %.

    Un point à moitié couvert (le bord d'une mèche) est donc porté à ce seuil ; les ombres légères restent légères.
    """
    straight = to_rgba(image)
    data = bytearray(straight)
    data[3::4] = straight[3::4].translate(_FIRM)
    return from_rgba(image.width(), image.height(), bytes(data))


def figure_in_frame(figure: Figure, placement: Placement) -> Figure:
    """Repères du personnage une fois posé dans le cadre."""
    zoom, x, y, head = placement.zoom, placement.x, placement.y, figure.head
    left, top, right, bottom = figure.box
    return Figure(
        placement.size, (round(left * zoom + x), round(top * zoom + y), round(right * zoom + x), round(bottom * zoom + y)),
        figure.floor * zoom + y, figure.cut, Head(head.crown * zoom + y, head.chin * zoom + y, head.middle * zoom + x),
        figure.top * zoom + y, figure.hat * zoom, figure.centre * zoom + x, figure.seen,
    )


# --------------------------------------------------------------------------- cadrage retenu


@dataclass(frozen=True)
class Framing:
    """Cadrage d'une image : placement automatique, et réglage du joueur. Enregistré avec le remplacement."""

    auto: Placement
    tweak: Tweak = Tweak()
    measure: Measure | None = None  # taille du personnage dans l'image du joueur

    @property
    def placement(self) -> Placement:
        return self.auto.adjusted(self.tweak)

    @property
    def placed(self) -> Measure | None:
        """Repère pour les prochaines images du même personnage."""
        return replace(self.measure, placed=self.measure.head * self.auto.zoom) if self.measure is not None else None

    def to_json(self) -> dict:
        auto, known = self.auto, self.measure
        return {
            "zoom": auto.zoom, "x": auto.x, "y": auto.y, "size": list(auto.size), "anchor": list(auto.anchor),
            "tweak": self.tweak.to_json(),
            "measure": [round(v, 2) for v in (known.head, known.body, known.hat)] if known is not None else None,
            "outline": [round(known.outline, 2), round(known.wide, 2), *known.canvas, int(known.seen)] if known is not None else None,
        }

    @classmethod
    def load(cls, data: object) -> "Framing | None":
        try:
            assert isinstance(data, dict)
            width, height = (int(v) for v in data["size"])
            left, top = (float(v) for v in data["anchor"])
            zoom, x, y = (float(data[key]) for key in ("zoom", "x", "y"))
            assert zoom > 0 and 0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE
            head, body, hat = (*(float(v) for v in data["measure"]), 0.0)[:3] if data.get("measure") else (0.0, 0.0, 0.0)
            outline, wide, across, down, seen = (float(v) for v in data.get("outline") or (0, 0, 0, 0, 1))
            human = body <= 0 or likely_human(body / head + EYES) if head > 0 else True
            known = Measure(head, body, 0.0, hat, outline, wide, (int(across), int(down)), human, bool(seen)) if head > 0 else None
            return cls(Placement(zoom, x, y, (width, height), (left, top)), Tweak.load(data.get("tweak")) or Tweak(), known)
        except (AssertionError, KeyError, TypeError, ValueError):
            return None
