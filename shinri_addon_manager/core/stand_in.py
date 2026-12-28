"""Fichiers d'un modèle 3D d'addon, préparés pour prendre la place d'un modèle du jeu : un personnage, ses bras, un objet.

Le jeu charge ses modèles par leur chemin : la copie porte donc le nom exact de l'original, elle et tous les fichiers qui vont
avec. L'addon du Workshop n'est que lu.
"""

from __future__ import annotations

import logging
from typing import Iterable

from .bodyparts import ModelFiles
from .content import Content, normalize
from .errors import SamError
from .folder_swap import Payload
from .game_files import GameFiles
from .materials import MaterialCollector, look_there_first
from .mdl import Model, adapt_model, fit_physics, parse_model, same_collisions
from .models import GEOMETRY, MESHES, companions

log = logging.getLogger("sam.replacements")

PHYSICS = ".phy"


def original_model(game: GameFiles, path: str) -> Model | None:
    """Le modèle du jeu à ce chemin. None s'il est introuvable ou illisible."""
    if game.source(path) is None:
        return None
    try:
        return parse_model(game.read(path))
    except SamError as exc:
        log.warning("Modèle d'origine illisible : %s (%s)", path, exc.message)
        return None


def stand_in(
    contents: list[Content], path: str, model: Model, target: str, game: GameFiles, collector: MaterialCollector, *, skin: int = 0,
    dressed: ModelFiles | None = None, thing: bool = False,
) -> dict[str, Payload]:
    """Fichiers du modèle ``path``, renommés pour prendre la place de ``target``. Ses textures vont dans ``collector``.

    ``dressed`` : ses fichiers, une fois ses accessoires accordés à ceux du personnage d'origine. ``thing`` : un objet, qui garde
    la forme de l'original pour les collisions. C'est le serveur qui les calcule, avec la sienne : une autre ferait trembler le
    joueur qui la touche.
    """
    content = contents[0]
    collector.add_model(model)
    worn = parse_model(dressed.mdl) if dressed is not None else model
    adapted = adapt_model(worn, target, original_model(game, target), skin=skin, arranged=dressed is not None)
    stem = target.removesuffix(".mdl")
    files = _animations(contents, model, game)
    files[target] = look_there_first(adapted, collector.result.material_dir)
    found: dict[str, Payload] = {suffix: (content, name) for suffix, name in companions(content, path).items()}
    if dressed is not None:
        found |= {GEOMETRY: dressed.vvd, **dressed.vtx}
    for suffix, payload in found.items():
        files[stem + suffix] = payload
    # Le jeu choisit une variante du maillage selon la carte graphique : aucune ne doit rester celle de l'original, car
    # mélangée au nouveau modèle elle le rendrait invisible.
    mesh = next((found[suffix] for suffix in MESHES if suffix in found), None)
    for suffix in MESHES:
        if mesh is not None and suffix not in found and (suffix == MESHES[0] or stem + suffix in game):
            files[stem + suffix] = mesh
    solid = game.read(stem + PHYSICS) if game.source(stem + PHYSICS) is not None else None
    if solid is not None:
        fitted = fit_physics(solid, model) or (same_collisions(solid, model) if thing else None)
        if fitted is not None:
            files[stem + PHYSICS] = fitted
    elif thing and target in game:
        files.pop(stem + PHYSICS, None)  # on passe à travers l'original : on passera à travers celui-ci
    return files


def _animations(contents: Iterable[Content], model: Model, game: GameFiles) -> dict[str, Payload]:
    """Fichiers d'animations livrés avec l'addon et que le jeu n'a pas. Ils gardent leur nom : rien n'est remplacé."""
    contents = list(contents)
    files: dict[str, Payload] = {}
    todo = list(model.includes)
    while todo:
        path = normalize(todo.pop())
        content = next((c for c in contents if path in c), None)
        if not path.endswith(".mdl") or path in files or content is None or path in game:
            continue
        files[path] = (content, path)
        files |= {path.removesuffix(".mdl") + suffix: (content, p) for suffix, p in companions(content, path).items()}
        try:
            todo += parse_model(content.read(path)).includes
        except SamError as exc:
            log.warning("Animations illisibles : %s (%s)", path, exc.message)
    return files
