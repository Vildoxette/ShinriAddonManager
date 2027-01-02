"""Ce qui, dans un addon du Workshop, donnerait un avantage sur les autres joueurs en prenant la place d'un fichier du jeu.

On ne regarde jamais le nom de l'addon, seulement chacun de ses fichiers. Une copie du fichier du jeu ne change rien : elle passe. Ce qui sert pendant la
partie est comparé à l'original (``fair_play.py``, ``likeness.py``). Le reste se juge aussi sur son contenu : une matière que l'on voit à travers les
murs, ou qui laisse voir au travers ; une texture trouée ; un objet bien plus grand, bien plus petit, ou qui cache bien moins. Ce que l'addon apporte en
plus, sans rien remplacer, reste permis. Un son trop long ou trop fort n'est pas perdu : on peut le ramener à la durée et au volume de celui du jeu
(``adjusted``). L'addon n'est que lu.
"""

from __future__ import annotations

import logging
import re
from typing import Iterable

from .content import Content, normalize
from .errors import OperationCancelled, SamError
from .fair_play import UnfairError, reserved, sought, watched
from .game_files import GameFiles
from .images import clearer
from .likeness import SIDE, Heard, images_gap, sound_gap
from .materials import Look, look_of, parse_vmt, places_of
from .mdl import parse_model
from .reporter import CancelToken
from .resource_builder import as_played, sound_file
from .resources import is_backdrop, is_model, is_picture, is_sound, is_thing
from .sounds import read_sound
from .sprite_builder import load_preview
from .things import reader, unfair

log = logging.getLogger("sam.fair")

_FLAT = ("materials/vgui/", "materials/gui/", "materials/console/", "materials/hud/")  # menus et icônes : se dessinent toujours par-dessus
_IMAGES = {"$basetexture", "$texture2", "$normalmap", "$dudvmap", "$detail"}
_FADES = {  # réglages d'une matière d'effet qui décident de ce que l'on voit, et leur valeur quand elle ne les écrit pas
    "$alpha": 1.0, "$color": 1.0, "$color2": 1.0, "$additive": 0.0, "$translucent": 0.0, "$alphatest": 0.0, "$mod2x": 0.0, "$addself": 0.0,
    "$overbrightfactor": 0.0, "$depthblend": 0.0, "$minsize": 0.0, "$maxsize": 20.0, "$minfadesize": 0.0, "$maxfadesize": 0.0, "$startfadesize": 10.0,
    "$endfadesize": 20.0, "$farfadeinterval": 0.0, "$refractamount": 0.0, "$bluramount": 0.0, "$no_draw": 0.0,
}
_NUMBER = re.compile(r"-?\d*\.?\d+")


def may_matter(path: str) -> bool:
    """Vrai s'il faut savoir si le jeu a déjà ce fichier. Un addon qui n'en a aucun n'a pas besoin que l'on lise la liste du jeu."""
    return path.endswith((".vmt", ".vtf")) or path.startswith("models/") or reserved(path) or watched(path)


def unfair_files(names: Iterable[str], content: Content, game: GameFiles, cancel: CancelToken | None = None) -> set[str]:
    """Ceux de ces fichiers (minuscules, « / ») à ne pas installer."""
    whole: dict[str, list[str]] = {}  # un modèle va avec ses sommets : on les juge, et on les écarte, ensemble
    for path in names:
        if may_matter(path):
            whole.setdefault(f"{_stem(path)}.mdl" if path.startswith("models/") else path, []).append(path)
    out: set[str] = set()
    for path, files in whole.items():
        if cancel is not None:
            cancel.raise_if_cancelled()
        if path in game and not all(_same(file, content, game) for file in files) and _unfair(path, content, game):
            out |= set(files)
    return out


def _stem(path: str) -> str:
    """« models/porte.dx90.vtx » → « models/porte »."""
    dot = path.find(".", path.rfind("/"))
    return path if dot < 0 else path[:dot]


def _same(path: str, content: Content, game: GameFiles) -> bool:
    """Une simple copie du fichier du jeu : beaucoup d'addons en contiennent."""
    source = game.original(path)
    try:
        return source is not None and source.size(path) == content.size(path) and source.read(path) == content.read(path)
    except (SamError, OSError):
        return False


def _unfair(path: str, content: Content, game: GameFiles) -> bool:
    if reserved(path):
        return True
    try:
        if is_model(path):
            return _over_walls(path, content, game) or is_thing(path) and unfair([content], path, game)
        if path.endswith(".vmt"):
            return not path.startswith(_FLAT) and (_shows_more(path, content, game) or watched(path) and _other_effect(path, content, game))
        if watched(path):
            return bool(_gap(path, content, game))
        return path.endswith(".vtf") and is_backdrop(path) and _clearer(path, content, game)
    except UnfairError:
        return True
    except (SamError, OSError) as exc:
        log.info("Fichier d'addon illisible : %s (%s)", path, exc)
        return watched(path) or is_thing(path)  # un son muet, un objet invisible : le fichier du jeu reste à sa place


# --------------------------------------------------------------------------- ce qui sert pendant la partie


def _gap(path: str, content: Content, game: GameFiles) -> str:
    """Pourquoi ce son ou cette image aiderait à tricher. Vide : rien à lui reprocher."""
    if is_sound(path):
        source = game.original(path)
        return sound_gap(Heard.of(read_sound(content.read(path))), Heard.of(read_sound(source.read(path)))) if source is not None else "original introuvable"
    return images_gap(content, path, path, game.original) if is_picture(path) else ""


def adjusted(path: str, content: Content, game: GameFiles, cancel: CancelToken | None = None) -> bytes | None:
    """Ce son, ramené à la durée et au volume de celui du jeu. None : ce n'est pas un son à comparer, ou cela ne suffit pas."""
    source = game.original(path) if is_sound(path) and watched(path) else None
    try:
        if source is not None:
            return sound_file(path, content.read(path), as_played(path, read_sound(source.read(path))), cancel=cancel)[0]
    except OperationCancelled:
        raise
    except (SamError, OSError) as exc:
        log.info("Son non ajusté : %s (%s)", path, exc)
    return None


def _values(text: str) -> tuple[dict[str, str], set[str]]:
    """(réglages d'une matière d'effet, réglages qu'elle anime). « !lowfill?$x » vaut « $x » ; « lowfill?$x » ne sert qu'aux vieux ordinateurs."""
    found: dict[str, str] = {}
    moving = set()
    for item in parse_vmt(text)[1]:
        condition, mark, key = item.key.rpartition("?")
        if not mark or condition.startswith("!"):
            found.setdefault(key, item.value.lower())
        if item.value.startswith("$"):
            moving.add(item.value.lower())
    return found, moving


def _amount(value: str) -> float:
    """« [0.5 0.5 1] » et « {128 128 255} » : leur clarté."""
    numbers = [float(one) for one in _NUMBER.findall(value)][:3]
    if len(numbers) == 3:
        numbers = [0.3 * numbers[0] + 0.59 * numbers[1] + 0.11 * numbers[2]]
    return (numbers[0] if numbers else 0.0) / (255 if value.startswith("{") else 1)


def _other_effect(path: str, content: Content, game: GameFiles) -> bool:
    """Cette matière dessine-t-elle l'effet autrement que celle du jeu ? Un petit réglage en plus ou en moins ne compte pas."""
    source = game.original(path)
    if source is None:
        return True
    (new, moving), (old, moved) = (_values(one.read(path).decode("latin-1")) for one in (content, source))
    if not moving <= moved or sought(path) and _look(content.read(path), content, game).glows and not _look(source.read(path), None, game).glows:
        return True
    for key, usual in _FADES.items():
        one, other = (_amount(values[key]) if key in values else usual for values in (new, old))
        if abs(one - other) > 0.05 and not (one * other > 0 and 0.6 <= one / other <= 1.67):
            return True
    for key in _IMAGES:
        one, other = (normalize(values.get(key, "")).strip("/").removesuffix(".vtf") for values in (new, old))
        if one != other and not _like(one, other, content, game):
            return True
    return False


def _like(name: str, usual: str, content: Content, game: GameFiles) -> bool:
    """Cette matière utilise une autre texture que celle du jeu. Peut-elle prendre sa place ?"""
    mine = f"materials/{name}.vtf"
    given = content if mine in content else game.original(mine)
    return given is not None and not images_gap(given, mine, f"materials/{usual}.vtf", game.original)


# --------------------------------------------------------------------------- ce qui laisse voir au travers


def _look(data: bytes | None, content: Content | None, game: GameFiles, *, doubt: bool = False) -> Look:
    return look_of(data.decode("latin-1"), reader([content] if content is not None else [], game), doubt=doubt) if data is not None else Look()


def _shows_more(path: str, content: Content, game: GameFiles) -> bool:
    """Cette matière laisse-t-elle voir ce que celle du jeu cache ?"""
    new = _look(content.read(path), content, game, doubt=True)
    if not (new.over_walls or new.clear or new.holed):
        return False
    source = game.original(path)
    old = _look(source.read(path) if source is not None else None, None, game)
    surface = is_backdrop(path.removesuffix(".vmt") + ".vtf")  # une tache ou des éclaboussures sont toujours transparentes, pas un mur
    return new.over_walls and not old.over_walls or surface and (new.clear or new.holed) and not (old.clear or old.holed)


def _clearer(path: str, content: Content, game: GameFiles) -> bool:
    """Cette texture est-elle plus transparente que celle du jeu, là où cela se voit ?"""
    source, beside = game.original(path), path.removesuffix(".vtf") + ".vmt"
    if source is None:
        return False
    drawn = game.original(beside)
    if drawn is not None and not (look := _look(drawn.read(beside), None, game)).holed and not look.clear:
        return False  # le jeu la dessine pleine, quoi qu'elle contienne
    return clearer(load_preview(content, path, SIDE), load_preview(source, path, SIDE))


def _over_walls(path: str, content: Content, game: GameFiles) -> bool:
    """Ce modèle se verrait-il à travers les murs ?"""
    read = reader([content], game)
    model = parse_model(read(path) or b"")
    for name in dict.fromkeys(model.textures):
        data = next((found for place in places_of(model, name) if (found := read(place)) is not None), None)
        if _look(data, content, game).over_walls:
            return True
    return False
