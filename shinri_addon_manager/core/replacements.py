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
import zlib
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable, Iterable

from ..constants import APP_NAME, APP_VERSION, REPLACEMENT_PREFIX as PREFIX
from .characters import Character, Outfit
from .content import Content, file_exists, normalize
from .errors import InstallError, SamError
from .folder_swap import FolderSwap, Payload, payload_size
from .game_files import Catalog
from .materials import MaterialCollector, look_there_first
from .mdl import InvalidModelError, Model, adapt_model, fit_physics, parse_model
from .models import MESHES, Issue, ModelInfo, companions, compatibility
from .priority import folders_in_mount_order, is_replacement, join_names, mount_key
from .reporter import CancelToken, Reporter
from .safefs import slugify
from .sprites import Slot, SpriteFolder, roles
from .store import now_iso
from .workshop_addon import OpenedAddon

log = logging.getLogger("sam.replacements")

RECORD_FILE = "sam_remplacement.json"


PATH_TOO_LONG = Issue(
    "warn",
    "Certains fichiers auront un chemin de plus de 260 caractères, que le jeu risque de ne pas pouvoir ouvrir : le dossier de "
    "Steam est trop profond sur ce disque.",
)


class Layer(str, Enum):
    MODEL = "modele"
    SPRITES = "sprites"


@dataclass(frozen=True)
class Origin:
    """D'où vient ce qui remplace l'original."""

    label: str  # titre de l'addon, ou nom du fichier du joueur
    workshop_id: str = ""  # vide : fichier du PC
    detail: str = ""  # modèle ou image précis dans l'addon

    def describe(self) -> str:
        return f"« {self.label} » (Workshop)" if self.workshop_id else f"« {self.label} » (votre PC)"

    @classmethod
    def load(cls, data: object) -> "Origin":
        data = data if isinstance(data, dict) else {}
        return cls(*(str(data.get(k) or "") for k in ("label", "workshop_id", "detail")))


@dataclass(frozen=True)
class SpriteChange:
    slot: Slot
    path: str  # fichier du jeu remplacé
    origin: Origin
    applied_at: str = ""
    follows: str = ""  # image créée automatiquement avec cette expression : retirée en même temps qu'elle
    extra: tuple[str, ...] = ()  # fichiers qui l'accompagnent (carte de relief)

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

    @property
    def managed(self) -> set[str]:
        return {rel for rel, _size in self.files} | {RECORD_FILE}

    @property
    def label(self) -> str:
        what = "modèle" if self.layer is Layer.MODEL else "sprites"
        return f"Remplacement de {self.character} ({what})"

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
            "info": f"Dossier créé par {APP_NAME}. Pour retrouver l'apparence d'origine, utilisez l'onglet "
                    "« Remplacements », ou supprimez ce dossier.",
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
        else:
            data["sprites"] = [
                {
                    "slot": c.slot.key, "path": c.path, "origin": vars(c.origin), "applied_at": c.applied_at,
                    "follows": c.follows, "extra": list(c.extra),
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
            found = cls(
                Layer(data["layer"]), text("character_id"), text("character"), text("outfit_id"), text("outfit"),
                text("applied_at"), text("model"), text("target"), bool(data.get("arms")), Origin.load(data.get("origin")),
                files=[(str(rel), int(size)) for rel, size in data["files"]],
                notes=[str(n) for n in data.get("notes") or []],
                folder=folder.name,
            )
            for item in data.get("sprites") or []:
                slot = Slot.parse(str(item["slot"]))
                if slot is not None:
                    found.sprites.append(SpriteChange(
                        slot, str(item["path"]), Origin.load(item.get("origin")), str(item.get("applied_at") or ""),
                        str(item.get("follows") or ""), tuple(str(e) for e in item.get("extra") or ()),
                    ))
            return found if found.character_id else None
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None


def active_replacements(addons_dir: Path | None) -> list[Replacement]:
    """Remplacements en place, d'après les dossiers réellement présents."""
    if addons_dir is None:
        return []
    names = [n for n in folders_in_mount_order(addons_dir) if (addons_dir / n / RECORD_FILE).is_file()]
    return [r for r in (Replacement.read(addons_dir / name) for name in names) if r is not None]


def folder_name(character: Character, outfit: Outfit, layer: Layer) -> str:
    number = character.id.removeprefix("character")
    extra = f"_{_outfit_slug(outfit)}" if not outfit.is_base else ""
    return f"{PREFIX}{number}_{slugify(character.name, 30)}_{layer.value}{extra}"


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

    @property
    def headline(self) -> str:
        return f"Remplacer le modèle de {self.character.name} par « {self.model.name} »"

    def details(self) -> list[str]:
        """Ce qui change et ce qui ne change pas, en phrases."""
        lines = [f"Provenance : {self.origin.describe()}."]
        if len(self.character.outfits) > 1:
            lines.append("Tenues concernées : " + ", ".join(o.name for o in self.outfits) + ".")
        if self.current:
            old = join_names(list(dict.fromkeys(r.model for r in self.current)), limit=3)
            lines.append(f"Remplace votre réglage actuel : {old}.")
        else:
            lines.append("Actuellement : modèle d'origine du jeu.")
        if self.arms is None:
            lines.append("Bras en vue subjective : ceux d'origine (l'addon n'en propose pas pour ce modèle).")
        elif not any(o.arms for o in self.outfits):
            lines.append("Bras en vue subjective : ceux d'origine (introuvables dans les fichiers du jeu).")
        else:
            lines.append("Bras en vue subjective : ceux du nouveau modèle.")
        lines.append(f"Les sprites de procès de {self.character.name} ne changent pas.")
        return lines + _rivals_line(self.others, "ce personnage")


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

    @property
    def main(self) -> list[SpriteChange]:
        return [c for c in self.changes if not c.follows]

    @property
    def headline(self) -> str:
        count = len(self.main)
        if count == 1:
            name = describe_slots([self.main[0].slot], self.folder)
            return f"Remplacer « {name} » de {self.character.name} par « {self.main[0].origin.label} »"
        return f"Remplacer {count} images de procès de {self.character.name}"

    def details(self) -> list[str]:
        """Ce qui change, en phrases. Tout ce qui n'est pas cité reste tel quel."""
        origins = list(dict.fromkeys(c.origin.describe() for c in self.main))
        names = ", ".join(origins[:3]) + (f" et {len(origins) - 3} autre(s) provenance(s)" if len(origins) > 3 else "")
        outfit = f" ({self.outfit.name})" if len(self.character.outfits) > 1 else ""
        lines = [f"{describe_slots([c.slot for c in self.main], self.folder)}{outfit} : {names}."]
        if self.replaced:
            title = self.folder.title if self.folder is not None else lambda slot: slot.label
            lines.append(
                "À la place de vos réglages actuels : "
                + " ; ".join(f"{title(c.slot)} ({c.origin.describe()})" for c in self.replaced[:4])
                + (f" ; et {len(self.replaced) - 4} autre(s)" if len(self.replaced) > 4 else "") + "."
            )
        return lines + _rivals_line(self.others, "ces images")


def _rivals_line(names: list[str], what: str) -> list[str]:
    if not names:
        return []
    many = len(names) > 1
    verb, stay = ("modifient", "ces addons restent installés") if many else ("modifie", "cet addon reste installé")
    return [f"{join_names(names)} {verb} aussi {what} : {stay}, mais votre remplacement passera devant."]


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
            parts.append(f"{_COUNTED[slot.kind]} {', '.join(numbers[:-1])} et {numbers[-1]}")
    return ", ".join(parts)


_COUNTED = {
    "ct_sprite": "Expressions", "ct_argue": "Visuels d'interruption", "ct_spriteico": "Icônes des expressions",
}


@dataclass
class RestoreResult:
    message: str
    kept: list[str] = field(default_factory=list)  # dossiers conservés : ils contiennent des fichiers de l'utilisateur


# --------------------------------------------------------------------------- moteur


class ReplacementEngine:
    def __init__(
        self,
        addons_dir: Path,
        catalog: Catalog,
        reporter: Reporter | None = None,
        cancel: CancelToken | None = None,
        *,
        titles: Callable[[list[str]], dict[str, str]] | None = None,
    ) -> None:
        self.addons_dir = Path(addons_dir)
        self.catalog = catalog
        self.reporter = reporter or Reporter()
        self.cancel = cancel or CancelToken()
        self._titles = titles or (lambda _folders: {})  # dossiers d'addons → titres lisibles

    def active(self) -> list[Replacement]:
        return active_replacements(self.addons_dir)

    def _find(self, layer: Layer, character_id: str, outfit_ids: Iterable[str] | None = None) -> list[Replacement]:
        wanted = None if outfit_ids is None else set(outfit_ids)
        return [
            r for r in self.active()
            if r.layer is layer and r.character_id == character_id and (wanted is None or r.outfit_id in wanted)
        ]

    def _rivals(self, folder: str, files: Iterable[str]) -> tuple[list[str], list[Issue]]:
        """Autres addons (installés par le logiciel ou à la main) qui fournissent l'un de ces fichiers du jeu.

        Le remplacement passe devant eux. Seule exception, à signaler : un dossier dont le nom viendrait encore avant.
        """
        files = list(files)
        names = [
            name for name in folders_in_mount_order(self.addons_dir)
            if not is_replacement(name) and any((self.addons_dir / name).joinpath(*f.split("/")).is_file() for f in files)
        ]
        titles = self._titles(names) if names else {}
        before = [titles.get(n, n) for n in names if mount_key(n) < mount_key(folder)]
        behind = [titles.get(n, n) for n in names if mount_key(n) >= mount_key(folder)]
        if not before:
            return behind, []
        text = f"{join_names(before)} passe avant ce remplacement et le masquera : renommez ou retirez son dossier."
        return behind, [Issue("warn", text)]

    def _too_long(self, folder: str, files: Iterable[str]) -> bool:
        return any(len(str(self.addons_dir / folder)) + 1 + len(rel) > 259 for rel in files)

    # ------------------------------------------------------------------ modèle 3D

    def _original(self, path: str) -> Model | None:
        if self.catalog.game.source(path) is None:
            return None
        try:
            return parse_model(self.catalog.game.read(path))
        except SamError as exc:
            log.warning("Modèle d'origine illisible : %s (%s)", path, exc.message)
            return None

    def plan_model(
        self, addon: OpenedAddon, info: ModelInfo, character: Character, outfits: Iterable[Outfit]
    ) -> ModelPlan:
        """Prépare le remplacement sans rien écrire."""
        outfits = list(outfits)
        if not info.usable or info.model is None:
            raise InstallError(info.problem or "Ce modèle ne peut pas servir de personnage.")
        if not outfits:
            raise InstallError("Choisissez au moins une tenue à remplacer.")
        arms = addon.models.get(info.arms) if info.arms else None
        origin = Origin(addon.title, addon.workshop_id, info.path)
        plan = ModelPlan(character, outfits, info, arms, origin)
        contents = [addon.content, *addon.extra]
        available = lambda path: path in self.catalog.game or any(path in c for c in contents)  # noqa: E731
        plan.issues += compatibility(info, self._original(character.base.model), available)
        missing: tuple[list[str], list[str]] = ([], [])
        targets: list[str] = []
        too_long = False
        for outfit in outfits:
            folder = folder_name(character, outfit, Layer.MODEL)
            collector = MaterialCollector(contents, available, f"sam/{zlib.crc32(folder.encode()):08x}")
            files = self._model_files(contents, info, outfit.model, collector)
            if arms is not None and outfit.arms:
                files |= self._model_files(contents, arms, outfit.arms, collector, skin=arms.skin)
            plan.files[outfit.id] = files | collector.result.files
            missing = (collector.result.missing_materials, collector.result.missing_textures)
            targets += [path for path in files if path not in collector.result.files]
            too_long |= self._too_long(folder, plan.files[outfit.id])
        if any(o.model not in self.catalog.game for o in outfits):
            plan.issues.append(Issue(
                "warn",
                "Le modèle d'origine est introuvable dans les fichiers du jeu : lancez Shinri Trial une fois pour qu'il se "
                "mette à jour. En attendant, ce remplacement peut rester sans effet.",
            ))
        plan.issues += _missing_issues(*missing, addon)
        if too_long:
            plan.issues.append(PATH_TOO_LONG)
        plan.current = self._find(Layer.MODEL, character.id, [o.id for o in outfits])
        plan.others, masked = self._rivals(folder_name(character, outfits[0], Layer.MODEL), targets)
        plan.issues = masked + plan.issues
        return plan

    def _model_files(
        self, contents: list[Content], info: ModelInfo, target: str, collector: MaterialCollector, *, skin: int = 0
    ) -> dict[str, Payload]:
        """Fichiers d'un modèle, renommés pour prendre la place de ``target``."""
        assert info.model is not None
        content = contents[0]
        collector.add_model(info.model)
        adapted = adapt_model(info.model, target, self._original(target), skin=skin)
        stem = target.removesuffix(".mdl")
        files = self._animations(contents, info.model)
        files[target] = look_there_first(adapted, collector.result.material_dir)
        found = companions(content, info.path)
        for suffix, path in found.items():
            files[stem + suffix] = (content, path)
        # Le jeu choisit une variante du maillage selon la carte graphique : aucune ne doit rester celle du personnage
        # d'origine, car mélangée au nouveau modèle elle le rendrait invisible.
        mesh = next((found[suffix] for suffix in MESHES if suffix in found), None)
        for suffix in MESHES:
            if mesh is not None and suffix not in found and (suffix == MESHES[0] or stem + suffix in self.catalog.game):
                files[stem + suffix] = (content, mesh)
        if self.catalog.game.source(f"{stem}.phy") is not None:
            fitted = fit_physics(self.catalog.game.read(f"{stem}.phy"), info.model)
            if fitted is not None:
                files[f"{stem}.phy"] = fitted
        return files

    def _animations(self, contents: list[Content], model: Model) -> dict[str, Payload]:
        """Fichiers d'animations livrés avec l'addon et que le jeu n'a pas. Ils gardent leur nom : rien n'est remplacé."""
        files: dict[str, Payload] = {}
        todo = list(model.includes)
        while todo:
            path = normalize(todo.pop())
            content = next((c for c in contents if path in c), None)
            if not path.endswith(".mdl") or path in files or content is None or path in self.catalog.game:
                continue
            files[path] = (content, path)
            files |= {path.removesuffix(".mdl") + suffix: (content, p) for suffix, p in companions(content, path).items()}
            try:
                todo += parse_model(content.read(path)).includes
            except SamError as exc:
                log.warning("Animations illisibles : %s (%s)", path, exc.message)
        return files

    def apply_model(self, plan: ModelPlan) -> list[Replacement]:
        """Met le modèle en place pour toutes les tenues choisies, ou ne change rien."""
        self._say("step", f"{plan.headline}...")
        swap = FolderSwap(self.addons_dir, self.cancel)
        done: list[Replacement] = []
        try:
            for index, outfit in enumerate(plan.outfits):
                self.reporter.progress(index / len(plan.outfits), f"{plan.character.name} : {outfit.name}")
                files = plan.files[outfit.id]
                record = Replacement(
                    Layer.MODEL, plan.character.id, plan.character.name, outfit.id, outfit.name, now_iso(),
                    plan.model.name, outfit.model, plan.arms is not None and bool(outfit.arms), plan.origin,
                    notes=[i.text for i in plan.issues if i.level == "warn"],
                    folder=folder_name(plan.character, outfit, Layer.MODEL),
                )
                self._stage(swap, record, files, self._find(Layer.MODEL, plan.character.id, [outfit.id]))
                done.append(record)
            self._check_staged(plan)
            self.reporter.progress(0.95, "Mise en place...")
            self._report_kept(swap.commit())
        except BaseException:
            swap.abort()
            raise
        self.reporter.progress(1.0, "Terminé")
        self._say("success", f"{plan.character.name} utilise maintenant « {plan.model.name} ».")
        return done

    @staticmethod
    def _check_staged(plan: ModelPlan) -> None:
        """Dernier contrôle : le modèle préparé se relit, et chacun de ses matériaux est bien là où il le cherchera."""
        for outfit in plan.outfits:
            files = plan.files[outfit.id]
            data = files[outfit.model]
            assert isinstance(data, bytes)
            try:
                model = parse_model(data)
            except InvalidModelError as exc:
                raise InstallError("Le modèle préparé est illisible : rien n'a été changé.", detail=exc.message) from exc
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
            raise InstallError("Choisissez au moins une image à remplacer.")
        sprites = self.sprites_of(outfit)
        existing = self.current_sprites(character.id, outfit.id)
        chosen = {c.slot for c in changes}
        plan = SpritePlan(character, outfit, changes, files, issues=list(issues))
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
        kept = _without(existing.sprites, chosen) if existing else []
        record = self._write_sprites(plan.character.id, plan.character.name, plan.outfit, kept + plan.changes, plan.files, existing)
        assert record is not None
        names = describe_slots((c.slot for c in plan.main), plan.folder)
        self._say("success", f"{plan.character.name}, sprites remplacés : {names}.")
        return record

    def _write_sprites(
        self,
        character_id: str,
        character: str,
        outfit: Outfit,
        changes: list[SpriteChange],
        new_files: dict[str, Payload],
        existing: Replacement | None,
    ) -> Replacement | None:
        """Reconstruit le dossier de sprites avec exactement ces images. None s'il n'en reste aucune."""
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
        swap = FolderSwap(self.addons_dir, self.cancel)
        try:
            if changes:
                self._stage(swap, record, files, [existing] if existing else [])
            elif existing is not None:
                swap.replace(existing.folder, existing.managed)
            self._report_kept(swap.commit())
        except BaseException:
            swap.abort()
            raise
        return record if changes else None

    # ------------------------------------------------------------------ restauration

    def restore_model(self, character_id: str, outfit_ids: Iterable[str] | None = None) -> RestoreResult:
        """Retrouve le modèle d'origine (de toutes les tenues par défaut)."""
        found = self._find(Layer.MODEL, character_id, outfit_ids)
        if not found:
            raise InstallError("Ce personnage utilise déjà son modèle d'origine.")
        return self._remove(found, f"Le modèle d'origine de {found[0].character} est de retour.")

    def restore_sprites(self, character_id: str, outfit_id: str, slots: Iterable[Slot] | None = None) -> RestoreResult:
        """Retrouve les images d'origine : toutes, ou seulement celles-ci."""
        existing = self.current_sprites(character_id, outfit_id)
        if existing is None:
            raise InstallError("Ce personnage utilise déjà ses sprites d'origine.")
        if slots is None:
            return self._remove([existing], f"Les sprites d'origine de {existing.character} sont de retour.")
        chosen = set(slots)
        scrum = [c for c in existing.sprites if c.slot.kind == "scrum_sprite"]
        if chosen & {c.slot for c in scrum} and not any(self.catalog.game.source(c.path) for c in scrum):
            chosen |= {c.slot for c in scrum}  # sans images d'origine, le jeu veut les quatre ou aucune
        kept = _without(existing.sprites, chosen)
        if len(kept) == len(existing.sprites):
            raise InstallError("Cette image est déjà celle d'origine.")
        outfit = Outfit(existing.outfit_id, existing.outfit, "")
        self._write_sprites(character_id, existing.character, outfit, kept, {}, existing)
        character = self.catalog.character(character_id)
        known = character.outfit(outfit_id) if character is not None else None
        names = describe_slots(chosen, self.sprites_of(known) if known is not None else None)
        message = f"{existing.character}, retour à l'original : {names}."
        self._say("success", message)
        return RestoreResult(message)

    def restore_all(self, character_id: str) -> RestoreResult:
        """Retrouve toute l'apparence d'origine du personnage : modèle et sprites, pour toutes ses tenues."""
        found = [r for r in self.active() if r.character_id == character_id]
        if not found:
            raise InstallError("Ce personnage a déjà son apparence d'origine.")
        return self._remove(found, f"{found[0].character} a retrouvé son apparence d'origine.")

    def _remove(self, replacements: list[Replacement], message: str) -> RestoreResult:
        self._say("step", f"Restauration de {replacements[0].character}...")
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

    def _stage(
        self, swap: FolderSwap, record: Replacement, files: dict[str, Payload], existing: Iterable[Replacement]
    ) -> None:
        swap.replace(record.folder, ())  # reste d'un ancien remplacement : ses fichiers ne sont pas à nous, on les garde
        for old in existing:
            swap.replace(old.folder, old.managed)
        record.files = sorted((rel, payload_size(payload)) for rel, payload in files.items())
        swap.add(record.folder, {**files, RECORD_FILE: record.to_bytes()})

    def _report_kept(self, kept: list[str]) -> None:
        for name in kept:
            self._say("info", f"Des fichiers que vous aviez ajoutés dans « {name} » ont été conservés.")

    def _say(self, level: str, message: str) -> None:
        self.reporter.log(level, message)
        log.info(message)


def _without(changes: list[SpriteChange], slots: set[Slot]) -> list[SpriteChange]:
    """Ces images, sauf celles-ci et les petites icônes créées avec elles."""
    keys = {slot.key for slot in slots}
    return [c for c in changes if c.slot not in slots and c.follows not in keys]


def _missing_issues(materials: list[str], textures: list[str], addon: OpenedAddon) -> list[Issue]:
    if not materials and not textures:
        return []
    count = len(materials) + len(textures)
    example = (materials + textures)[0].rsplit("/", 1)[-1]
    text = (
        f"{count} texture(s) introuvable(s), par ex. « {example} » : certaines parties du modèle peuvent s'afficher en "
        "damier rose et noir."
    )
    if addon.lacking:
        text += f" Cet addon a besoin de {join_names(addon.lacking)}, que Steam n'a pas encore téléchargé."
    else:
        text += " Elles viennent peut-être d'un autre addon ou d'un autre jeu (Counter-Strike: Source, par exemple)."
    return [Issue("warn", text)]

