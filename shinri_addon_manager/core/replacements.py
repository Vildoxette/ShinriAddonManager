"""Remplacer l'apparence d'un personnage, et revenir en arrière.

Chaque remplacement est un dossier à part dans ``addons`` (« !!perso_4_5_kotoko_utsugi_modele », « …_sprites »). Le jeu
prend le premier fichier qu'il trouve en parcourant ``addons`` par ordre alphabétique, puis son contenu de base : ces
dossiers passent donc devant tout le reste, et aucun fichier du jeu, du Workshop ou d'un autre addon n'est modifié.
Retirer le dossier suffit à retrouver l'apparence précédente.

La description du remplacement (provenance, expressions modifiées, liste des fichiers) est rangée dans le dossier
lui-même : elle est donc toujours en accord avec ce que le jeu voit, même après une interruption ou une copie manuelle.
"""

from __future__ import annotations

import json
import logging
import struct
import zlib
from dataclasses import dataclass, field
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Callable, Iterable

from ..constants import APP_NAME, APP_VERSION, REPLACEMENT_PREFIX as PREFIX
from ..i18n import listed, tr
from . import expressions
from .accessories import (
    SKIN, Accessory, Choice, Choices, Switch, accessories, arrange, complete, describe, dump, dump_choices, load_accessories,
    load_choices, load_switches, switches,
)
from .bodyparts import ModelFiles, Part, rebuild
from .characters import Character, Outfit, shown_names
from .content import Content, file_exists
from .engine_check import refusal
from .errors import InstallError, SamError
from .folder_swap import FolderSwap, Payload, payload_size
from .freshness import marked
from .game_files import Catalog
from .materials import MaterialCollector
from .mdl import InvalidModelError, Model, parse_model
from .models import GEOMETRY, MESHES, Issue, ModelInfo, companions, compatibility
from .overlay import PATH_TOO_LONG, OverlayEngine, Titles, kept_line, rivals_line
from .placement import Framing
from .priority import folders_in_mount_order, join_names
from .reporter import CancelToken, Reporter
from .safefs import slugify
from .sprites import TALL, Slot, SpriteFolder, roles
from .stand_in import original_model, stand_in
from .store import now_iso
from .workshop_addon import OpenedAddon

log = logging.getLogger("sam.replacements")

RECORD_FILE = "sam_remplacement.json"
LIVELY, STILL = "oui", "non"  # le visage du modèle suit les emotes du jeu, ou non


class Layer(str, Enum):
    MODEL = "modele"
    SPRITES = "sprites"


@dataclass(frozen=True)
class Origin:
    """D'où vient ce qui remplace l'original."""

    label: str  # titre de l'addon, ou nom du fichier du joueur
    workshop_id: str = ""  # vide : fichier du PC
    detail: str = ""  # modèle ou image précis dans l'addon
    pack: str = ""  # titre du pack qui l'apporte
    mark: str = field(default="", compare=False)  # empreinte de ce fichier : son auteur l'a-t-il changé depuis ? (voir freshness.py)

    @property
    def source(self) -> tuple[str, str]:
        """Le fichier lui-même, quels que soient ses réglages et le titre que son addon porte aujourd'hui."""
        return self.workshop_id, self.detail or self.label

    def describe(self) -> str:
        if self.pack:
            return tr("« {0} » (pack « {1} »)", self.label, self.pack)
        return tr("« {0} » (Workshop)", self.label) if self.workshop_id else tr("« {0} » (votre PC)", self.label)

    @classmethod
    def load(cls, data: object) -> "Origin":
        data = data if isinstance(data, dict) else {}
        return cls(*(str(data.get(k) or "") for k in ("label", "workshop_id", "detail", "pack", "mark")))


@dataclass(frozen=True)
class SpriteChange:
    slot: Slot
    path: str  # fichier du jeu remplacé
    origin: Origin
    applied_at: str = ""
    follows: str = ""  # image créée automatiquement avec cette expression : retirée en même temps qu'elle
    extra: tuple[str, ...] = ()  # fichiers qui l'accompagnent (carte de relief)
    framing: Framing | None = None  # cadrage : on peut le reprendre plus tard
    kept: str = ""  # image utilisée, conservée par le logiciel pour pouvoir la recadrer
    raw: str = ""  # la même avant suppression du fond
    pack: str = ""  # pack qui l'a mise en place : « Retirer le pack » la retrouvera

    @property
    def files(self) -> set[str]:
        return {self.path, *self.extra}


@dataclass
class Replacement:
    """Contenu d'un dossier de remplacement."""

    layer: Layer
    character_id: str
    character: str
    outfit_id: str = ""
    outfit: str = ""
    applied_at: str = ""
    model: str = ""  # nom du modèle utilisé
    target: str = ""  # modèle du jeu remplacé
    arms: bool = False  # bras remplacés aussi
    origin: Origin = Origin("")
    sprites: list[SpriteChange] = field(default_factory=list)
    files: list[tuple[str, int]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    folder: str = ""  # nom du dossier dans addons
    pack: str = ""  # modèle : pack qui l'a mis en place
    accessories: list[Accessory] | None = None  # modèle : ce qui se change. None : posé par une version qui figeait tout
    switches: list[Switch] = field(default_factory=list)  # réglages que le jeu transmet pour ce personnage
    choices: Choices = field(default_factory=dict)
    emotes: str = ""  # modèle : LIVELY, STILL, ou « » s'il a été posé par une version qui ne s'en occupait pas

    @property
    def managed(self) -> set[str]:
        return {rel for rel, _size in self.files} | {RECORD_FILE}

    @property
    def old_framings(self) -> list[SpriteChange]:
        """Sprites mis en place par une version qui comptait les marges, les capes et les armes dans la taille du personnage."""
        return [c for c in self.sprites if c.slot.kind in TALL and c.framing is None and not c.origin.detail.lower().endswith(".vtf")]

    @property
    def label(self) -> str:
        what = tr("modèle") if self.layer is Layer.MODEL else "sprites"
        return tr("Remplacement de {0} ({1})", self.character, what)

    def missing(self, addons_dir: Path) -> int:
        """Nombre de fichiers disparus depuis la mise en place (supprimés à la main, antivirus…)."""
        root = addons_dir / self.folder
        return sum(not file_exists(root, rel) for rel, _size in self.files)

    def outdated(self, catalog: Catalog) -> bool:
        """Vrai si une mise à jour du jeu a changé les fichiers de ce personnage : ce remplacement n'a plus d'effet."""
        character = catalog.character(self.character_id)
        outfit = character.outfit(self.outfit_id) if character else None
        if outfit is None:
            return True
        if self.layer is Layer.MODEL:
            return outfit.model != self.target
        return any(not change.path.startswith(f"{outfit.sprites}/") for change in self.sprites)

    # ------------------------------------------------------------------ fichier de description

    def to_bytes(self) -> bytes:
        data: dict = {
            "info": tr(
                "Dossier créé par {0}. Pour retrouver l'apparence d'origine, ouvrez "
                "« Mes modifications », ou supprimez ce dossier.",
                APP_NAME,
            ),
            "version": 1,
            "tool_version": APP_VERSION,
            "layer": self.layer.value,
            "character_id": self.character_id, "character": self.character,
            "outfit_id": self.outfit_id, "outfit": self.outfit,
            "applied_at": self.applied_at,
            "notes": self.notes,
            "files": [[rel, size] for rel, size in self.files],
        }
        if self.layer is Layer.MODEL:
            data |= {"model": self.model, "target": self.target, "arms": self.arms, "origin": vars(self.origin)}
            data |= {"pack": self.pack} if self.pack else {}
            data |= {"emotes": self.emotes} if self.emotes else {}
            if self.accessories is not None:
                data |= {
                    "accessories": dump(self.accessories), "switches": dump(self.switches), "choices": dump_choices(self.choices),
                }
        else:
            data["sprites"] = [
                {
                    "slot": c.slot.key, "path": c.path, "origin": vars(c.origin), "applied_at": c.applied_at,
                    "follows": c.follows, "extra": list(c.extra),
                    **({"framing": c.framing.to_json()} if c.framing is not None else {}),
                    **{key: name for key, name in (("kept", c.kept), ("raw", c.raw), ("pack", c.pack)) if name},
                }
                for c in self.sprites
            ]
        return json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8")

    @classmethod
    def read(cls, folder: Path) -> "Replacement | None":
        """None si ce dossier n'est pas un remplacement, ou si sa description est illisible."""
        try:
            data = json.loads((folder / RECORD_FILE).read_text(encoding="utf-8"))
            text: Callable[[str], str] = lambda key: str(data.get(key) or "")
            character, outfit = shown_names(text("character_id"), text("character"), text("outfit_id"), text("outfit"))
            found = cls(
                Layer(data["layer"]), text("character_id"), character, text("outfit_id"), outfit,
                text("applied_at"), text("model"), text("target"), bool(data.get("arms")), Origin.load(data.get("origin")),
                files=[(str(rel), int(size)) for rel, size in data["files"]],
                notes=[str(n) for n in data.get("notes") or []],
                folder=folder.name, pack=text("pack"),
                accessories=load_accessories(data["accessories"]) if "accessories" in data else None,
                switches=load_switches(data.get("switches")), choices=load_choices(data.get("choices")) or {}, emotes=text("emotes"),
            )
            for item in data.get("sprites") or []:
                slot = Slot.parse(str(item["slot"]))
                if slot is not None:
                    found.sprites.append(SpriteChange(
                        slot, str(item["path"]), Origin.load(item.get("origin")), str(item.get("applied_at") or ""),
                        str(item.get("follows") or ""), tuple(str(e) for e in item.get("extra") or ()),
                        Framing.load(item.get("framing")), *(str(item.get(key) or "") for key in ("kept", "raw", "pack")),
                    ))
            return found if found.character_id else None
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None


def stuck_accessories(addons_dir: Path | None, replacement: Replacement) -> bool:
    """Modèle posé par une version du logiciel qui figeait tous les accessoires : les retirer en jeu reste sans effet."""
    if addons_dir is None or replacement.layer is not Layer.MODEL or replacement.accessories is not None or not replacement.target:
        return False
    path = addons_dir.joinpath(replacement.folder, *replacement.target.split("/"))
    try:
        stat = path.stat()
        return _has_accessories(path, stat.st_size, stat.st_mtime_ns)
    except (OSError, SamError):
        return False


@lru_cache(maxsize=64)
def _has_accessories(path: Path, _size: int, _date: int) -> bool:
    return any(a.index != SKIN for a in accessories(parse_model(path.read_bytes())))


def deaf_to_emotes(addons_dir: Path | None, replacement: Replacement) -> bool:
    """Modèle posé avant que le logiciel sache relier son visage aux emotes du jeu."""
    if addons_dir is None or replacement.layer is not Layer.MODEL or replacement.emotes or not replacement.target:
        return False
    try:
        with open(addons_dir.joinpath(replacement.folder, *replacement.target.split("/")), "rb") as handle:
            return expressions.has_face(handle.read(408))
    except OSError:
        return False


def active_replacements(addons_dir: Path | None) -> list[Replacement]:
    """Remplacements en place, d'après les dossiers réellement présents."""
    if addons_dir is None:
        return []
    names = [n for n in folders_in_mount_order(addons_dir) if (addons_dir / n / RECORD_FILE).is_file()]
    return [r for r in (Replacement.read(addons_dir / name) for name in names) if r is not None]


def folder_name(character: Character, outfit: Outfit, layer: Layer) -> str:
    number = character.id.removeprefix("character")
    extra = f"_{_outfit_slug(outfit)}" if not outfit.is_base else ""
    return f"{PREFIX}{number}_{slugify(character.common_name, 30)}_{layer.value}{extra}"


def _outfit_slug(outfit: Outfit) -> str:
    name = outfit.id.rsplit("/", 1)[-1].removesuffix(".mdl")
    return slugify(name, 40) if len(name) <= 24 else f"{slugify(name, 15)}_{zlib.crc32(name.encode()):08x}"


# --------------------------------------------------------------------------- projets de remplacement


@dataclass
class ModelPlan:
    """Tout ce qui va changer si on applique ce modèle. Rien n'est encore écrit."""

    character: Character
    outfits: list[Outfit]
    model: ModelInfo
    arms: ModelInfo | None
    origin: Origin
    files: dict[str, dict[str, Payload]] = field(default_factory=dict)  # tenue → fichiers
    issues: list[Issue] = field(default_factory=list)
    current: list[Replacement] = field(default_factory=list)  # remplacements qui vont disparaître
    others: list[str] = field(default_factory=list)  # autres addons qui modifient les mêmes fichiers
    accessories: list[Accessory] = field(default_factory=list)  # ce qui peut se retirer ou changer sur ce modèle
    switches: dict[str, list[Switch]] = field(default_factory=dict)  # tenue → réglages que le jeu transmet
    choices: Choices = field(default_factory=dict)  # choix du joueur, ou automatiques
    emotes: dict[str, str] = field(default_factory=dict)  # tenue → LIVELY ou STILL

    def wearing(self) -> list[str]:
        """Ce que l'inventaire du jeu permettra de changer. Les tenues n'ont pas toutes les mêmes accessoires."""
        return outfit_lines(self.character.name, self.accessories, self.choices, [(o.name, self.switches.get(o.id, [])) for o in self.outfits])

    def record(self, outfit: Outfit, pack: str = "") -> Replacement:
        """Description de ce remplacement pour une tenue."""
        return Replacement(
            Layer.MODEL, self.character.id, self.character.name, outfit.id, outfit.name, now_iso(),
            self.model.name, outfit.model, self.arms is not None and bool(outfit.arms), self.origin,
            notes=[i.text for i in self.issues if i.level == "warn"],
            folder=folder_name(self.character, outfit, Layer.MODEL), pack=pack,
            accessories=self.accessories, switches=self.switches.get(outfit.id, []), choices=self.choices, emotes=self.emotes.get(outfit.id, ""),
        )

    @property
    def kept(self) -> list[Replacement]:
        """Modèles actuels dont un autre prend la place : ils seront désactivés, pas perdus. Le même, réglé autrement, est
        simplement mis à jour."""
        return [r for r in self.current if r.origin.source != self.origin.source]

    @property
    def headline(self) -> str:
        return tr("Remplacer le modèle de {0} par « {1} »", self.character.name, self.model.name)

    def details(self) -> list[str]:
        """Ce qui change et ce qui ne change pas, en phrases."""
        lines = [tr("Provenance : {0}.", self.origin.describe())]
        if len(self.character.outfits) > 1:
            lines.append(tr("Tenues concernées : ") + ", ".join(o.name for o in self.outfits) + ".")
        if self.current:
            old = join_names(list(dict.fromkeys(r.model for r in self.current)), limit=3)
            lines.append(tr("Remplace votre réglage actuel : {0}.", old))
            lines += kept_line(len({(r.model, r.origin) for r in self.kept}))
        else:
            lines.append(tr("Actuellement : modèle d'origine du jeu."))
        if self.arms is None:
            lines.append(tr("Bras en vue subjective : ceux d'origine (l'addon n'en propose pas pour ce modèle)."))
        elif not any(o.arms for o in self.outfits):
            lines.append(tr("Bras en vue subjective : ceux d'origine (introuvables dans les fichiers du jeu)."))
        else:
            lines.append(tr("Bras en vue subjective : ceux du nouveau modèle."))
        lines += self.wearing()
        if LIVELY in self.emotes.values():
            lines.append(tr("Emotes du jeu : elles feront bouger son visage."))
        elif STILL in self.emotes.values():
            lines.append(tr("Emotes du jeu : ce modèle n'a pas les expressions qu'il faut, son visage ne bougera pas."))
        lines.append(tr("Les sprites de procès de {0} ne changent pas.", self.character.name))
        return lines + rivals_line(self.others, tr("ce personnage"))


def outfit_lines(character: str, found: list[Accessory], choices: Choices, outfits: list[tuple[str, list[Switch]]]) -> list[str]:
    """Phrases sur les accessoires, tenue par tenue quand elles diffèrent."""
    texts = {name: describe(found, known, choices, character) for name, known in outfits}
    if len({tuple(lines) for lines in texts.values()}) <= 1:
        return next(iter(texts.values()), [])
    return [tr("{0} : {1}{2}", name, line[0].lower(), line[1:]) for name, lines in texts.items() for line in lines[:1]]


@dataclass
class SpritePlan:
    character: Character
    outfit: Outfit
    changes: list[SpriteChange]
    files: dict[str, Payload]
    replaced: list[SpriteChange] = field(default_factory=list)  # réglages actuels qui vont disparaître
    issues: list[Issue] = field(default_factory=list)
    others: list[str] = field(default_factory=list)
    folder: SpriteFolder | None = None  # images d'origine de cette tenue
    current: Replacement | None = None  # sprites déjà en place pour cette tenue

    @property
    def main(self) -> list[SpriteChange]:
        return [c for c in self.changes if not c.follows]

    @property
    def kept(self) -> list[SpriteChange]:
        """Images actuelles dont d'autres prennent la place : ce jeu sera désactivé, pas perdu. Une image seule, que l'on change
        jusqu'à trouver la bonne, n'encombre pas les modifications du joueur."""
        new = {c.slot: c.origin.source for c in self.changes}
        gone = [c for c in self.replaced if c.origin.source != new[c.slot]]
        return gone if len({c.origin.source for c in gone}) > 1 else []

    @property
    def headline(self) -> str:
        count = len(self.main)
        if count == 1:
            name = describe_slots([self.main[0].slot], self.folder)
            return tr("Remplacer « {0} » de {1} par « {2} »", name, self.character.name, self.main[0].origin.label)
        return tr("Remplacer {0} images de procès de {1}", count, self.character.name)

    def details(self) -> list[str]:
        """Ce qui change, en phrases. Tout ce qui n'est pas cité reste tel quel."""
        origins = list(dict.fromkeys(c.origin.describe() for c in self.main))
        names = ", ".join(origins[:3]) + (tr(" et {0} autre{0||s} provenance{0||s}", len(origins) - 3) if len(origins) > 3 else "")
        outfit = f" ({self.outfit.name})" if len(self.character.outfits) > 1 else ""
        lines = [tr("{0}{1} : {2}.", describe_slots([c.slot for c in self.main], self.folder), outfit, names)]
        if self.replaced:
            title = self.folder.title if self.folder is not None else lambda slot: slot.label
            lines.append(
                tr("À la place de vos réglages actuels : ")
                + tr(" ; ").join(f"{title(c.slot)} ({c.origin.describe()})" for c in self.replaced[:4])
                + (tr(" ; et {0} autre{0||s}", len(self.replaced) - 4) if len(self.replaced) > 4 else "") + "."
            )
        return lines + kept_line(len(self.kept)) + rivals_line(self.others, tr("ces images"))


def describe_slots(slots: Iterable[Slot], folder: SpriteFolder | None = None) -> str:
    """« Expressions 1, 3 et 5, Visuel d'interruption »."""
    slots = sorted(set(slots), key=lambda s: s.order)
    title = folder.title if folder is not None else lambda slot: slot.label
    parts, done = [], set()
    for slot in slots:
        same = [s for s in slots if s.kind == slot.kind]
        if slot.kind not in _COUNTED or len(same) == 1:
            parts.append(title(slot))
        elif slot.kind not in done:
            done.add(slot.kind)
            numbers = [str(s.index) for s in same]
            parts.append(f"{_COUNTED[slot.kind]} {listed(numbers)}")
    return ", ".join(parts)


_COUNTED = {
    "ct_sprite": tr("Expressions"), "ct_argue": tr("Visuels d'interruption"), "ct_spriteico": tr("Icônes des expressions"),
}


@dataclass
class RestoreResult:
    message: str
    kept: list[str] = field(default_factory=list)  # dossiers conservés : ils contiennent des fichiers de l'utilisateur


# --------------------------------------------------------------------------- moteur


class ReplacementEngine(OverlayEngine):
    def __init__(
        self, addons_dir: Path, catalog: Catalog, reporter: Reporter | None = None, cancel: CancelToken | None = None,
        *, titles: Titles | None = None,
    ) -> None:
        super().__init__(addons_dir, reporter, cancel, titles=titles)
        self.catalog = catalog

    def active(self) -> list[Replacement]:
        return active_replacements(self.addons_dir)

    def _find(self, layer: Layer, character_id: str, outfit_ids: Iterable[str] | None = None) -> list[Replacement]:
        wanted = None if outfit_ids is None else set(outfit_ids)
        return [
            r for r in self.active()
            if r.layer is layer and r.character_id == character_id and (wanted is None or r.outfit_id in wanted)
        ]

    # ------------------------------------------------------------------ modèle 3D

    def _original(self, path: str) -> Model | None:
        return original_model(self.catalog.game, path)

    def plan_model(
        self, addon: OpenedAddon, info: ModelInfo, character: Character, outfits: Iterable[Outfit], choices: Choices | None = None,
    ) -> ModelPlan:
        """Prépare le remplacement sans rien écrire. ``choices`` : accessoires, tels que le joueur les a réglés."""
        outfits = list(outfits)
        if not info.usable or info.model is None:
            raise InstallError(info.problem or tr("Ce modèle ne peut pas servir de personnage."))
        if not outfits:
            raise InstallError(tr("Choisissez au moins une tenue à remplacer."))
        arms = addon.models.get(info.arms) if info.arms else None
        origin = marked(Origin(addon.title, addon.workshop_id, info.path), (addon.content, info.path))
        plan = ModelPlan(character, outfits, info, arms, origin)
        plan.accessories = accessories(info.model)
        plan.switches = {o.id: switches(self._original(o.model)) for o in outfits}
        plan.choices = complete(plan.accessories, max(plan.switches.values(), key=len), choices)
        dresser = _Dresser(addon.content, info, plan.choices)
        contents = [addon.content, *addon.extra]
        available = lambda path: path in self.catalog.game or any(path in c for c in contents)  # noqa: E731
        plan.issues += compatibility(info, self._original(character.base.model), available)
        missing: tuple[list[str], list[str]] = ([], [])
        targets: list[str] = []
        too_long = False
        for outfit in outfits:
            folder = folder_name(character, outfit, Layer.MODEL)
            collector = MaterialCollector(contents, available, f"sam/{zlib.crc32(folder.encode()):08x}", self.catalog.game.source)
            files = stand_in(
                contents, info.path, info.model, outfit.model, self.catalog.game, collector, skin=plan.choices.get(SKIN, Choice()).start,
                dressed=dresser.wear(plan.switches[outfit.id]) if plan.accessories else None,
            )
            plan.emotes[outfit.id] = self._enliven(files, outfit.model)
            if arms is not None and arms.model is not None and outfit.arms:
                files |= stand_in(contents, arms.path, arms.model, outfit.arms, self.catalog.game, collector, skin=arms.skin)
            plan.files[outfit.id] = files | collector.result.files
            missing = (collector.result.missing_materials, collector.result.missing_textures)
            targets += [path for path in files if path not in collector.result.files]
            too_long |= self._too_long(folder, plan.files[outfit.id])
        if any(o.model not in self.catalog.game for o in outfits):
            plan.issues.append(Issue(
                "warn",
                tr(
                    "Le modèle d'origine est introuvable dans les fichiers du jeu : lancez Shinri Trial une fois pour qu'il se "
                    "mette à jour. En attendant, ce remplacement peut rester sans effet."
                ),
            ))
        plan.issues += _missing_issues(*missing, addon)
        if dresser.failed:
            plan.issues.append(Issue(
                "warn", tr("Les accessoires de ce modèle n'ont pas pu être préparés : ils garderont tous leur apparence par défaut."),
            ))
            plan.accessories = []
        if too_long:
            plan.issues.append(PATH_TOO_LONG)
        plan.current = self._find(Layer.MODEL, character.id, [o.id for o in outfits])
        plan.others, masked = self._rivals(folder_name(character, outfits[0], Layer.MODEL), targets)
        plan.issues = masked + plan.issues
        return plan

    def _enliven(self, files: dict[str, Payload], target: str) -> str:
        """Relie le visage de ce modèle aux emotes du jeu. « » : le personnage d'origine n'en a pas, ou n'est pas lisible."""
        original = self._original(target)
        wanted = expressions.names(original.data) if original is not None else []
        if not wanted:
            return ""
        payload = files.get(target.removesuffix(".mdl") + GEOMETRY)
        mdl = files[target]
        if payload is None or not isinstance(mdl, bytes):
            return STILL
        try:
            taught = expressions.teach(mdl, payload if isinstance(payload, bytes) else payload[0].read(payload[1]), wanted)
        except (InvalidModelError, struct.error, ValueError, IndexError) as exc:  # un fichier inhabituel ne doit pas empêcher le remplacement
            log.warning("Emotes non reliées : %s (%s)", target, exc)
            return STILL
        log.info("Emotes de %s : %d mouvements reliés, %d sans équivalent.", target, len(taught.known), len(taught.deaf))
        files[target] = taught.mdl
        return LIVELY if taught.lively else STILL

    def apply_model(self, plan: ModelPlan, pack: str = "") -> list[Replacement]:
        """Met le modèle en place pour toutes les tenues choisies, ou ne change rien. ``pack`` : pack qui l'apporte."""
        self._say("step", f"{plan.headline}...")
        swap = FolderSwap(self.addons_dir, self.cancel)
        try:
            done = self.stage_model(swap, plan, pack)
            self.reporter.progress(0.95, tr("Mise en place..."))
            self._report_kept(swap.commit())
        except BaseException:
            swap.abort()
            raise
        self.reporter.progress(1.0, tr("Terminé"))
        self._say("success", tr("{0} utilise maintenant « {1} ».", plan.character.name, plan.model.name))
        return done

    def stage_model(self, swap: FolderSwap, plan: ModelPlan, pack: str = "") -> list[Replacement]:
        """Prépare les dossiers de ce modèle, sans rien changer dans le jeu. ``pack`` : pack qui l'apporte."""
        done: list[Replacement] = []
        for index, outfit in enumerate(plan.outfits):
            self.reporter.progress(index / len(plan.outfits), tr("{0} : {1}", plan.character.name, outfit.name))
            files, record = plan.files[outfit.id], plan.record(outfit, pack)
            self.stage(swap, record, files, self._find(Layer.MODEL, plan.character.id, [outfit.id]))
            done.append(record)
        self._check_staged(plan)
        return done

    @staticmethod
    def _check_staged(plan: ModelPlan) -> None:
        """Dernier contrôle : le jeu acceptera ce modèle, et chacun de ses matériaux est bien là où il le cherchera."""
        for outfit in plan.outfits:
            files = plan.files[outfit.id]
            for path, payload in files.items():
                reason = refusal(payload) if path.endswith(".mdl") and isinstance(payload, bytes) else ""
                if reason:
                    raise InstallError(tr("Le jeu refuserait le modèle préparé (« ERROR ») : rien n'a été changé."), detail=f"{path}: {reason}")
            data = files[outfit.model]
            assert isinstance(data, bytes)
            try:
                model = parse_model(data)
            except InvalidModelError as exc:
                raise InstallError(tr("Le modèle préparé est illisible : rien n'a été changé."), detail=exc.message) from exc
            first = model.material_dirs[0].replace("\\", "/")
            if not any(name.startswith(f"materials/{first}") for name in files) and model.textures:
                log.info("Aucun matériau propre à %s : le jeu fournit tout.", outfit.model)

    # ------------------------------------------------------------------ sprites de procès

    def sprites_of(self, outfit: Outfit) -> SpriteFolder:
        """Images d'origine de cette tenue, d'après les fichiers du jeu."""
        return roles(outfit.sprites, self.catalog.game.under(outfit.sprites)) if outfit.sprites else SpriteFolder("")

    def current_sprites(self, character_id: str, outfit_id: str) -> Replacement | None:
        return next(iter(self._find(Layer.SPRITES, character_id, [outfit_id])), None)

    def plan_sprites(
        self,
        character: Character,
        outfit: Outfit,
        changes: list[SpriteChange],
        files: dict[str, Payload],
        issues: Iterable[Issue] = (),
    ) -> SpritePlan:
        if not changes:
            raise InstallError(tr("Choisissez au moins une image à remplacer."))
        sprites = self.sprites_of(outfit)
        existing = self.current_sprites(character.id, outfit.id)
        chosen = {c.slot for c in changes}
        plan = SpritePlan(character, outfit, changes, files, issues=list(issues), current=existing)
        plan.replaced = [c for c in existing.sprites if c.slot in chosen and not c.follows] if existing else []
        plan.folder = sprites
        plan.others, masked = self._rivals(folder_name(character, outfit, Layer.SPRITES), [c.path for c in changes])
        plan.issues = masked + plan.issues
        return plan

    def apply_sprites(self, plan: SpritePlan) -> Replacement:
        """Ajoute ces images aux remplacements déjà en place pour cette tenue. Les autres ne changent pas."""
        self._say("step", f"{plan.headline}...")
        chosen = {c.slot for c in plan.changes}
        existing = self.current_sprites(plan.character.id, plan.outfit.id)
        kept = without(existing.sprites, chosen) if existing else []
        record = self._write_sprites(plan.character.id, plan.character.name, plan.outfit, kept + plan.changes, plan.files, existing)
        assert record is not None
        names = describe_slots((c.slot for c in plan.main), plan.folder)
        self._say("success", tr("{0}, sprites remplacés : {1}.", plan.character.name, names))
        return record

    def _write_sprites(
        self, character_id: str, character: str, outfit: Outfit, changes: list[SpriteChange], new_files: dict[str, Payload],
        existing: Replacement | None,
    ) -> Replacement | None:
        """Reconstruit le dossier de sprites avec exactement ces images. None s'il n'en reste aucune."""
        swap = FolderSwap(self.addons_dir, self.cancel)
        try:
            record = self.stage_sprites(swap, character_id, character, outfit, changes, new_files, existing)
            self._report_kept(swap.commit())
        except BaseException:
            swap.abort()
            raise
        return record

    def stage_sprites(
        self, swap: FolderSwap, character_id: str, character: str, outfit: Outfit, changes: list[SpriteChange],
        new_files: dict[str, Payload], existing: Replacement | None,
    ) -> Replacement | None:
        """Prépare ce dossier, sans rien changer dans le jeu."""
        name = folder_name(Character(character_id, character, outfits=(outfit,)), outfit, Layer.SPRITES)
        files: dict[str, Payload] = {}
        if existing is not None:
            root = self.addons_dir / existing.folder
            wanted = set().union(*(c.files for c in changes)) if changes else set()
            files = {
                rel: path for rel, _size in existing.files
                if rel in wanted and (path := root.joinpath(*rel.split("/"))).is_file()
            }
        files |= new_files
        changes = [c for c in changes if c.path in files]
        record = Replacement(
            Layer.SPRITES, character_id, character, outfit.id, outfit.name, now_iso(),
            sprites=sorted(changes, key=lambda c: c.slot.order), folder=name,
        )
        if changes:
            self.stage(swap, record, files, [existing] if existing else [])
        elif existing is not None:
            swap.replace(existing.folder, existing.managed)
        return record if changes else None

    # ------------------------------------------------------------------ restauration

    def restore_model(self, character_id: str, outfit_ids: Iterable[str] | None = None) -> RestoreResult:
        """Retrouve le modèle d'origine (de toutes les tenues par défaut)."""
        found = self._find(Layer.MODEL, character_id, outfit_ids)
        if not found:
            raise InstallError(tr("Ce personnage utilise déjà son modèle d'origine."))
        return self._remove(found, tr("Le modèle d'origine de {0} est de retour.", found[0].character))

    def restore_sprites(self, character_id: str, outfit_id: str, slots: Iterable[Slot] | None = None) -> RestoreResult:
        """Retrouve les images d'origine : toutes, ou seulement celles-ci."""
        existing = self.current_sprites(character_id, outfit_id)
        if existing is None:
            raise InstallError(tr("Ce personnage utilise déjà ses sprites d'origine."))
        if slots is None:
            return self._remove([existing], tr("Les sprites d'origine de {0} sont de retour.", existing.character))
        chosen = self.leaving(existing, slots)
        kept = without(existing.sprites, chosen)
        if len(kept) == len(existing.sprites):
            raise InstallError(tr("Cette image est déjà celle d'origine."))
        outfit = Outfit(existing.outfit_id, existing.outfit, "")
        self._write_sprites(character_id, existing.character, outfit, kept, {}, existing)
        character = self.catalog.character(character_id)
        known = character.outfit(outfit_id) if character is not None else None
        names = describe_slots(chosen, self.sprites_of(known) if known is not None else None)
        message = tr("{0}, retour à l'original : {1}.", existing.character, names)
        self._say("success", message)
        return RestoreResult(message)

    def leaving(self, existing: Replacement, slots: Iterable[Slot]) -> set[Slot]:
        """Images qui s'en vont avec celles-ci."""
        chosen = set(slots)
        scrum = [c for c in existing.sprites if c.slot.kind == "scrum_sprite"]
        if chosen & {c.slot for c in scrum} and not any(self.catalog.game.source(c.path) for c in scrum):
            chosen |= {c.slot for c in scrum}  # sans images d'origine, le jeu veut les quatre ou aucune
        return chosen

    def restore_all(self, character_id: str) -> RestoreResult:
        """Retrouve toute l'apparence d'origine du personnage : modèle et sprites, pour toutes ses tenues."""
        found = [r for r in self.active() if r.character_id == character_id]
        if not found:
            raise InstallError(tr("Ce personnage a déjà son apparence d'origine."))
        return self._remove(found, tr("{0} a retrouvé son apparence d'origine.", found[0].character))

    def _remove(self, replacements: list[Replacement], message: str) -> RestoreResult:
        self._say("step", tr("Restauration de {0}...", replacements[0].character))
        swap = FolderSwap(self.addons_dir, self.cancel)
        for replacement in replacements:
            swap.replace(replacement.folder, replacement.managed)
        try:
            kept = swap.commit()
        except BaseException:
            swap.abort()
            raise
        self._report_kept(kept)
        self._say("success", message)
        return RestoreResult(message, kept)

    # ------------------------------------------------------------------ outils

    def stage(
        self, swap: FolderSwap, record: Replacement, files: dict[str, Payload], existing: Iterable[Replacement]
    ) -> None:
        swap.replace(record.folder, ())  # reste d'un ancien remplacement : ses fichiers ne sont pas à nous, on les garde
        for old in existing:
            swap.replace(old.folder, old.managed)
        record.files = sorted((rel, payload_size(payload)) for rel, payload in files.items())
        swap.add(record.folder, {**files, RECORD_FILE: record.to_bytes()})


class _Dresser:
    """Accorde les accessoires d'un modèle à ceux du personnage d'origine. Un même résultat sert à toutes les tenues qui
    ont les mêmes réglages."""

    def __init__(self, content: Content, info: ModelInfo, choices: Choices) -> None:
        self._content, self._info, self._choices = content, info, choices
        self._files: ModelFiles | None = None
        self._done: dict[tuple[Part, ...], ModelFiles] = {}
        self.failed = False

    def wear(self, known: list[Switch]) -> ModelFiles | None:
        """None si les fichiers de ce modèle ne se laissent pas réorganiser."""
        assert self._info.model is not None
        if self.failed or all(a.index == SKIN for a in accessories(self._info.model)):
            return None
        parts = tuple(arrange(self._info.model, known, self._choices))
        if parts not in self._done:
            try:
                self._done[parts] = rebuild(self._read(), parts)
            except InvalidModelError as exc:
                log.warning("Accessoires de %s non accordés : %s", self._info.path, exc.message)
                self.failed = True
                return None
        return self._done[parts]

    def _read(self) -> ModelFiles:
        if self._files is None:
            found = companions(self._content, self._info.path)
            read = self._content.read
            self._files = ModelFiles(
                read(self._info.path), read(found[GEOMETRY]), {suffix: read(found[suffix]) for suffix in MESHES if suffix in found}
            )
        return self._files


def without(changes: list[SpriteChange], slots: set[Slot]) -> list[SpriteChange]:
    """Ces images, sauf celles-ci et les petites icônes créées avec elles."""
    keys = {slot.key for slot in slots}
    return [c for c in changes if c.slot not in slots and c.follows not in keys]


def _missing_issues(materials: list[str], textures: list[str], addon: OpenedAddon) -> list[Issue]:
    if not materials and not textures:
        return []
    count = len(materials) + len(textures)
    example = (materials + textures)[0].rsplit("/", 1)[-1]
    text = (
        tr(
            "{0} texture{0||s} introuvable{0||s}, par ex. « {1} » : certaines parties du modèle peuvent s'afficher "
            "en damier rose et noir.",
            count, example,
        )
    )
    if addon.lacking:
        text += tr(" Cet addon a besoin de {0}, que Steam n'a pas encore téléchargé.", join_names(addon.lacking))
    else:
        text += tr(" Elles viennent peut-être d'un autre addon ou d'un autre jeu (Counter-Strike: Source, par exemple).")
    return [Issue("warn", text)]

