"""Modèles 3D contenus dans un addon : lesquels peuvent servir de personnage, sous quel nom, avec quels bras.

Tout est déduit des fichiers eux-mêmes (squelette, animations déclarées) et des noms que l'auteur a inscrits dans ses
scripts. Les scripts sont seulement lus comme du texte, jamais exécutés.
"""

from __future__ import annotations

import logging
import re
import struct
from collections import Counter
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable

from ..i18n import tr
from .content import Content, normalize
from .engine_check import refusal
from .errors import VerificationError
from .mdl import MAX_BONES, InvalidModelError, Model, parse_model

log = logging.getLogger("sam.models")

MAX_SCRIPT = 1024 * 1024
# Fichiers qui accompagnent un .mdl et portent le même nom
GEOMETRY = ".vvd"
MESHES = (".dx90.vtx", ".vtx", ".dx80.vtx", ".sw.vtx")  # maillage, selon la carte graphique ; le premier est le plus courant
_COMPANIONS = (GEOMETRY, *MESHES, ".phy", ".ani")

_HEAD, _PELVIS, _HAND = "valvebiped.bip01_head1", "valvebiped.bip01_pelvis", "valvebiped.bip01_r_hand"
_LIMBS = {
    f"valvebiped.bip01_{name}"
    for name in (
        "spine", "spine1", "spine2", "neck1", "head1", "pelvis", "l_upperarm", "l_forearm", "l_hand", "r_upperarm",
        "r_forearm", "r_hand", "l_thigh", "l_calf", "l_foot", "r_thigh", "r_calf", "r_foot",
    )
}
_PLAYER_ANIMATIONS = re.compile(r"(?:^|/)[mfz]_anm\.mdl$")
_ARMS_ANIMATIONS = "c_arms_animations.mdl"
_NAMED_MODEL = re.compile(
    r"""(["'])((?:(?!\1)[^\\\n]|\\.){1,120}?)\1\s*,\s*(["'])(models[/\\][^"'\n]{1,240}?\.mdl)\3(?:\s*,\s*(\d+))?""", re.IGNORECASE
)


class ModelKind(str, Enum):
    PLAYER = "player"
    ARMS = "arms"
    NPC = "npc"
    RAGDOLL = "ragdoll"
    PROP = "prop"
    ANIMATIONS = "animations"
    BROKEN = "broken"

    @property
    def label(self) -> str:
        return {
            ModelKind.PLAYER: tr("Playermodel"),
            ModelKind.ARMS: tr("Bras (vue subjective)"),
            ModelKind.NPC: tr("Personnage non-joueur"),
            ModelKind.RAGDOLL: tr("Ragdoll"),
            ModelKind.PROP: tr("Objet"),
            ModelKind.ANIMATIONS: tr("Animations"),
            ModelKind.BROKEN: tr("Illisible"),
        }[self]


@dataclass
class ModelInfo:
    path: str
    kind: ModelKind
    name: str
    model: Model | None = None
    arms: str = ""  # bras prévus pour ce playermodel, dans le même addon
    skin: int = 0  # variante de couleur prévue par l'auteur (bras)
    problem: str = ""

    @property
    def usable(self) -> bool:
        """Peut remplacer un personnage."""
        return self.kind is ModelKind.PLAYER and not self.problem


@dataclass
class AddonModels:
    models: list[ModelInfo] = field(default_factory=list)

    def of(self, *kinds: ModelKind) -> list[ModelInfo]:
        return [m for m in self.models if m.kind in kinds]

    def get(self, path: str) -> ModelInfo | None:
        return next((m for m in self.models if m.path == path), None)

    @property
    def usable(self) -> list[ModelInfo]:
        return [m for m in self.models if m.usable]


def companions(content: Content, path: str) -> dict[str, str]:
    """Fichiers qui vont avec un modèle : extension → chemin."""
    stem = path.removesuffix(".mdl")
    return {suffix: stem + suffix for suffix in _COMPANIONS if stem + suffix in content}


def _names_in_scripts(content: Content) -> dict[str, tuple[str, int]]:
    """Nom donné par l'auteur à chaque modèle : chemin → (nom, variante de couleur)."""
    named: dict[str, tuple[str, int]] = {}
    for script in sorted(n for n in content.names() if n.endswith(".lua")):
        if content.size(script) > MAX_SCRIPT:
            continue
        text = content.head(script, MAX_SCRIPT).decode("utf-8", "replace")
        for match in _NAMED_MODEL.finditer(text):
            name = " ".join(match[2].split())
            path = normalize(match[4])
            if name and not name.lower().startswith(("models/", "models\\")) and path not in named:
                named[path] = (name, int(match[5] or 0) if len(match[5] or "") < 4 else 0)
    return named


def _classify(model: Model) -> ModelKind:
    includes = [normalize(i) for i in model.includes]
    if model.has_bone(_HEAD) and model.has_bone(_PELVIS):
        if any(_PLAYER_ANIMATIONS.search(i) for i in includes):
            return ModelKind.PLAYER
        if not includes and model.sequences <= 3:
            return ModelKind.RAGDOLL
        return ModelKind.NPC
    if any(i.endswith(_ARMS_ANIMATIONS) for i in includes) or model.has_bone(_HAND):
        return ModelKind.ARMS
    if not model.textures and model.sequences > 1:
        return ModelKind.ANIMATIONS
    return ModelKind.PROP


def _check_files(content: Content, path: str, model: Model) -> str:
    """Un modèle est fait de trois fichiers issus de la même compilation : sans eux, il est invisible en jeu."""
    files = companions(content, path)
    meshes = next((files[s] for s in MESHES if s in files), None)
    if GEOMETRY not in files or meshes is None:
        return tr("Il manque une partie des fichiers de ce modèle (.vvd ou .vtx).")
    try:
        geometry = struct.unpack("<4sii", content.head(files[GEOMETRY], 12))
        mesh_sum = struct.unpack_from("<i", content.head(meshes, 20), 16)[0]
    except struct.error:
        return tr("Les fichiers de ce modèle sont incomplets.")
    if geometry[2] != model.checksum or mesh_sum != model.checksum:
        return tr("Les fichiers de ce modèle ne vont pas ensemble : le jeu refuserait de l'afficher.")
    reason = refusal(model.data)
    if reason:
        log.info("Modèle refusé par le jeu : %s (%s)", path, reason)
        return tr("Ce modèle est abîmé : le jeu refuserait de l'afficher.")
    return ""


def _title(path: str) -> str:
    """Nom lisible tiré du chemin : « models/player/x/lina_chan/default_p.mdl » → « Lina Chan »."""
    parts = path.removesuffix(".mdl").split("/")
    stem = parts[-1]
    generic = re.fullmatch(r"(?:default|player|playermodel|pm|model|main|body|c_arms|arms|\w{1,3})(?:_[pefm]m?)?", stem)
    folders = [p for p in parts[1:-1] if p not in ("player", "players", "c_arms", "arms", "npc", "models", "humans")]
    words = re.sub(r"[_\s]+", " ", folders[-1] if generic and folders else stem)
    return " ".join(w[:1].upper() + w[1:] for w in words.split())


def analyze_models(
    content: Content, cancelled: Callable[[], None] = lambda: None, names: dict[str, str] | None = None
) -> AddonModels:
    """Inspecte tous les modèles d'un addon. ``names`` : noms déjà connus (personnages officiels du jeu)."""
    named = {path: (name, 0) for path, name in (names or {}).items()} | _names_in_scripts(content)
    found: list[ModelInfo] = []
    for path in sorted(n for n in content.names() if n.startswith("models/") and n.endswith(".mdl")):
        cancelled()
        name, skin = named.get(path, ("", 0))
        try:
            model = parse_model(content.read(path))
        except (InvalidModelError, VerificationError) as exc:
            found.append(ModelInfo(path, ModelKind.BROKEN, name or _title(path), problem=exc.message))
            continue
        info = ModelInfo(path, _classify(model), name or _title(path), model, skin=skin)
        if info.kind in (ModelKind.PLAYER, ModelKind.ARMS):
            info.problem = _check_files(content, path, model)
            if not info.problem and len(model.bones) > MAX_BONES:
                info.problem = tr("Ce modèle a trop d'os ({0}) pour le jeu.", len(model.bones))
        found.append(info)
    _pair_arms(found, named)
    _tell_apart(found)
    order = list(ModelKind)
    found.sort(key=lambda m: (order.index(m.kind), bool(m.problem), m.name.lower(), m.path))
    return AddonModels(found)


def _pair_arms(models: list[ModelInfo], named: dict[str, tuple[str, int]]) -> None:
    """Associe à chaque playermodel ses bras : même nom dans les scripts, sinon fichiers voisins."""
    arms = [m for m in models if m.kind is ModelKind.ARMS and not m.problem]
    by_name = {named[a.path][0].lower(): a.path for a in arms if a.path in named}
    for model in models:
        if model.kind is not ModelKind.PLAYER or not arms:
            continue
        if model.path in named and named[model.path][0].lower() in by_name:
            model.arms = by_name[named[model.path][0].lower()]
            continue
        folder, _, name = model.path.rpartition("/")
        stem = name.removesuffix(".mdl")
        near = [a.path for a in arms if a.path.startswith(folder + "/")]
        same_name = [p for p in near if stem in p.rsplit("/", 1)[-1]]
        if same_name:
            model.arms = min(same_name, key=len)  # « char1_arms » plutôt que « char1_big_arms »
        elif len(near) == 1 or len(arms) == 1:
            model.arms = near[0] if near else arms[0].path


def _tell_apart(models: list[ModelInfo]) -> None:
    """Deux modèles du même type ne doivent pas porter le même nom."""
    counts = Counter((m.kind, m.name.lower()) for m in models)
    for model in models:
        if counts[model.kind, model.name.lower()] > 1:
            model.name = f"{model.name} ({model.path.rsplit('/', 1)[-1].removesuffix('.mdl').replace('_', ' ')})"


# --------------------------------------------------------------------------- compatibilité


@dataclass(frozen=True)
class Issue:
    level: str  # « info » ou « warn »
    text: str


def compatibility(info: ModelInfo, original: Model | None, available: Callable[[str], bool]) -> list[Issue]:
    """Ce qui risque de mal se passer en jeu avec ce modèle. ``available`` dit si un fichier existe dans le jeu."""
    model = info.model
    assert model is not None
    issues: list[Issue] = []
    missing = sorted(b.removeprefix("valvebiped.bip01_") for b in _LIMBS if not model.has_bone(b))
    if missing:
        issues.append(Issue(
            "warn",
            tr(
                "Son squelette est incomplet ({0}{1}) : certaines "
                "animations de Shinri Trial, comme porter un corps, peuvent mal s'afficher.",
                ', '.join(missing[:4]), '…' if len(missing) > 4 else '',
            ),
        ))
    animations = [i for i in (normalize(i) for i in model.includes) if i.endswith(".mdl") and not available(i)]
    if animations:
        issues.append(Issue(
            "info",
            tr(
                "Il fait appel à des animations supplémentaires que vous n'avez pas "
                "({0}{1}) : les animations du jeu suffisent "
                "en principe.",
                animations[0].rsplit('/', 1)[-1], '…' if len(animations) > 1 else '',
            ),
        ))
    if original is not None and original.height > 20 and model.height > 20:
        ratio = model.height / original.height
        if ratio > 1.25 or ratio < 0.8:
            size = tr("Il est nettement plus grand que le personnage d'origine.") if ratio > 1 else tr("Il est nettement plus petit que le personnage d'origine.")
            issues.append(Issue("info", tr("{0} La caméra et les collisions restent celles d'origine, car elles dépendent du serveur.", size)))
    return issues
