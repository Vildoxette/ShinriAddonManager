"""Fichiers de base de Shinri Trial : ce que le jeu utilise quand rien n'est remplacé.

Le contenu officiel (« PlayerModels @ ST », « Sprites 1 @ ST »…) est téléchargé par Steam dans le Workshop de Garry's Mod.
On n'en lit que la table des fichiers, puis au besoin quelques fichiers précis : le modèle ou les sprites d'origine d'un
personnage. S'y ajoutent les archives ``.vpk`` de Garry's Mod et de Half-Life 2, dont on ne lit que la liste des noms.
"""

from __future__ import annotations

import logging
import os
import re
import struct
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterable

from ..constants import SHINRI_BASE_IDS, SHINRI_BASE_TITLE_ENDINGS, SHINRI_COLLECTION, SHINRI_TEAM_ACCOUNT
from ..i18n import tr
from .characters import Character, Outfit, load_characters, with_outfits
from .content import Content, GmaContent, file_exists
from .errors import InvalidGmaError
from .legacy import peek_legacy_header
from .reporter import CancelToken
from .steam_pages import SteamPages

log = logging.getLogger("sam.game")

_VPK_MAGIC = 0x55AA1234
_VARIANT_WORDS = {"big": tr("grande taille"), "jack": tr("Genocide Jack"), "usami": tr("Usami")}
# « UI @ ST », « Skins Sprites 2 @ ST », « Islands Map Content @ ST »… et non « 16x Pixel Art over UI @ ST », qui est un addon de joueur
_BASE_TITLE = re.compile(
    r"^(?:(?:BGM|Content|Environment|Islands?|Maps?|Misc|Player ?Animations|PlayerModels|Props|Skins|Sounds|Sprites|UI|Vehicles|Weapons|"
    r"Christmas|Halloween)\b[\w\s-]*)@"
)


def looks_official(title: str) -> bool:
    """Vrai pour un titre du style de ceux du contenu officiel. N'importe qui peut en choisir un pareil."""
    return title.endswith(SHINRI_BASE_TITLE_ENDINGS) and bool(_BASE_TITLE.match(title))


def is_base_content(workshop_id: str, title: str, pages: SteamPages | None = None) -> bool:
    """Vrai si cet objet du Workshop fait partie du jeu : il est déjà chargé, et ne doit jamais être recopié."""
    if workshop_id in SHINRI_BASE_IDS:
        return True
    official = pages.known(SHINRI_COLLECTION) if pages is not None else None  # seule l'équipe du jeu peut la modifier
    if official is not None and any(ref.workshop_id == workshop_id for ref in official.items):
        return True
    page = pages.known(workshop_id) if pages is not None else None
    if page is not None and page.creators:
        return SHINRI_TEAM_ACCOUNT in page.creators
    return looks_official(title)


def learn_base_content(pages: SteamPages, cancel: CancelToken | None = None) -> None:
    """Relit la liste officielle des paquets du jeu : ceux d'une mise à jour (nouvelle carte, nouveaux objets) sont reconnus sans
    attendre une nouvelle version du logiciel. Sans connexion, rien ne change."""
    pages.load([SHINRI_COLLECTION], cancel)


def vpk_names(path: Path) -> set[str]:
    """Noms des modèles et matériaux d'une archive ``*_dir.vpk``."""
    try:
        data = path.read_bytes()
        magic, version, tree = struct.unpack_from("<III", data, 0)
    except (OSError, struct.error):
        return set()
    if magic != _VPK_MAGIC:
        return set()
    names: set[str] = set()
    pos = 12 if version == 1 else 28
    end = min(len(data), pos + tree)

    def text() -> str:
        nonlocal pos
        stop = data.index(b"\0", pos, end)
        value, pos = data[pos:stop].decode("latin-1").lower(), stop + 1
        return value

    try:
        while extension := text():
            while folder := text():
                keep = folder.startswith(("materials", "models"))
                while name := text():
                    preload = struct.unpack_from("<H", data, pos + 4)[0]
                    pos += 18 + preload
                    if keep:
                        names.add(f"{folder}/{name}.{extension}")
    except (ValueError, struct.error):
        log.warning("Archive VPK incomplète : %s", path)
    return names


@dataclass
class GameFiles:
    packages: list[GmaContent] = field(default_factory=list)
    archived: set[str] = field(default_factory=set)  # noms trouvés dans les .vpk
    roots: list[Path] = field(default_factory=list)  # dossiers du jeu contenant des fichiers en vrac
    _index: dict[str, GmaContent] = field(default_factory=dict, repr=False)
    measures: dict[str, object] = field(default_factory=dict, repr=False, compare=False)  # images déjà mesurées

    def __post_init__(self) -> None:
        for package in self.packages:
            for name in package.names():
                self._index.setdefault(name, package)

    def source(self, path: str) -> Content | None:
        """Paquet officiel qui contient ce fichier."""
        return self._index.get(path)

    def __contains__(self, path: object) -> bool:
        """Vrai si le jeu fournit ce fichier, d'où qu'il vienne."""
        text = str(path)
        return text in self._index or text in self.archived or any(file_exists(root, text) for root in self.roots)

    def under(self, folder: str) -> list[str]:
        start = folder.rstrip("/") + "/"
        return sorted(name for name in self._index if name.startswith(start))

    def read(self, path: str) -> bytes:
        return self._index[path].read(path)


def _package_file(folder: Path) -> Path | None:
    try:
        files = [p for p in folder.iterdir() if p.suffix.lower() == ".gma" and p.is_file()]
        return max(files, key=lambda p: p.stat().st_size, default=None)
    except OSError:
        return None


def find_packages(workshop_dirs: Iterable[Path], pages: SteamPages | None = None) -> list[Path]:
    """Fichiers GMA du contenu officiel présents sur ce PC, le plus récent d'abord."""
    found: dict[str, Path] = {}
    for directory in workshop_dirs:
        try:
            folders = [f for f in directory.iterdir() if f.name.isdigit() and f.name not in found]
        except OSError:
            continue
        for folder in folders:
            path = _package_file(folder)
            if path is None:
                continue
            title = ""
            if folder.name not in SHINRI_BASE_IDS:
                header = peek_legacy_header(path)
                title = header.title.strip() if header else ""
            if is_base_content(folder.name, title, pages):
                found[folder.name] = path
    return sorted(found.values(), key=lambda p: p.stat().st_mtime, reverse=True)


def load_game_files(
    packages: Iterable[Path], garrysmod: Path | None, cancel: CancelToken | None = None
) -> GameFiles:
    contents: list[GmaContent] = []
    for path in packages:
        if cancel is not None:
            cancel.raise_if_cancelled()
        try:
            contents.append(GmaContent(path))
        except (InvalidGmaError, OSError) as exc:
            log.warning("Paquet officiel illisible, ignoré : %s (%s)", path, exc)
    archived: set[str] = set()
    roots: list[Path] = []
    if garrysmod is not None:
        roots = [d for d in (garrysmod, garrysmod.parent / "sourceengine", garrysmod.parent / "platform") if d.is_dir()]
        for root in roots:
            for archive in sorted(root.glob("*_dir.vpk")):
                archived |= vpk_names(archive)
    game = GameFiles(contents, archived, roots)
    log.info("Fichiers du jeu : %d paquets officiels, %d noms dans les archives.", len(contents), len(archived))
    for content in contents:  # de quoi comprendre, à distance, ce qu'une mise à jour du jeu a apporté
        tops = Counter("/".join(name.split("/")[:4][: name.count("/")]) for name in content.names())
        log.info("  « %s » : %d fichiers ; %s", content.title, len(content.names()), ", ".join(f"{d} {n}" for d, n in tops.most_common(12)))
    return game


# --------------------------------------------------------------------------- personnages et fichiers réunis


def _find_arms(model: str, siblings: list[str]) -> str:
    """Bras en vue subjective d'un modèle, d'après les fichiers réellement présents à côté de lui."""
    folder, _, name = model.rpartition("/")
    stem = name.removesuffix(".mdl")
    candidates = [p for p in siblings if p.endswith(".mdl") and "arms" in p.rsplit("/", 1)[-1]]
    for wanted in (f"c_arms/{stem}_arms", f"{stem}_arms", "c_arms/arms", "arms"):
        if f"{folder}/{wanted}.mdl" in candidates:
            return f"{folder}/{wanted}.mdl"
    return candidates[0] if len(candidates) == 1 else ""


def complete_characters(characters: list[Character], game: GameFiles) -> list[Character]:
    """Vérifie les chemins dans les fichiers du jeu, retrouve les bras, et ajoute les variantes d'un même modèle
    (« char1_big », « toko_fukawa_jack »…) que le jeu utilise aussi pour ce personnage."""
    used = {outfit.model for character in characters for outfit in character.outfits}
    absent: list[str] = []
    complete: list[Character] = []
    for character in characters:
        outfits: list[Outfit] = []
        for outfit in character.outfits:
            if outfit.model not in game:
                absent.append(outfit.model)
                if not outfit.is_base:
                    continue  # tenue retirée du jeu
            folder, _, name = outfit.model.rpartition("/")
            siblings = game.under(folder)
            arms = outfit.arms if outfit.arms in game else _find_arms(outfit.model, siblings)
            outfits.append(replace(outfit, arms=arms, sprites=outfit.sprites if game.under(outfit.sprites or "-") else ""))
            prefix = f"{folder}/{name.removesuffix('.mdl')}_"
            for path in siblings:
                rest = path.removeprefix(prefix)
                if path.endswith(".mdl") and path != rest and "/" not in rest and "arms" not in rest and path not in used:
                    used.add(path)
                    words = [_VARIANT_WORDS.get(w, w) for w in rest.removesuffix(".mdl").split("_")]
                    name_ = tr("Variante « {0} »", ' '.join(words))
                    outfits.append(Outfit(f"model:{path}", name_, path, _find_arms(path, siblings) or arms))
        complete.append(with_outfits(character, outfits))
    if absent:
        log.warning("%d modèle(s) absents des fichiers du jeu, par ex. %s", len(absent), absent[0])
    return complete


@dataclass
class Catalog:
    """Personnages du jeu et fichiers d'origine, prêts à l'emploi."""

    characters: list[Character]
    game: GameFiles
    live: bool = False  # lus dans les scripts du jeu (sinon : copie livrée avec le logiciel)

    def character(self, character_id: str) -> Character | None:
        return next((c for c in self.characters if c.id == character_id), None)


def load_catalog(
    workshop_dirs: Iterable[Path],
    garrysmod: Path | None,
    pages: SteamPages | None = None,
    cancel: CancelToken | None = None,
    known: "tuple[object, Catalog] | None" = None,
) -> tuple[object, Catalog]:
    """(empreinte, catalogue). ``known`` est repris tel quel si aucun fichier n'a changé."""
    packages = find_packages(workshop_dirs, pages)
    cache = garrysmod / "cache" / "lua" if garrysmod is not None else None
    stamp = (_stamp(packages), _stamp([cache] if cache else []))
    if known is not None and known[0] == stamp:
        return known
    game = load_game_files(packages, garrysmod, cancel)
    characters, live = load_characters(cache if cache and cache.is_dir() else None, cancel)
    return stamp, Catalog(complete_characters(characters, game), game, live)


def _stamp(paths: Iterable[Path]) -> tuple:
    found = []
    for path in paths:
        try:
            info = os.stat(path)
            found.append((os.fspath(path), info.st_size, info.st_mtime_ns))
        except OSError:
            continue
    return tuple(found)

