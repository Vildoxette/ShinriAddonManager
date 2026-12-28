"""Addons qui vont ensemble : ceux dont un addon a besoin, et ceux qui ont besoin de lui.

Exemple réel : « Pink blood for Shinri Trial » déclare avoir besoin de « Pink Blood ». Installer l'un sans l'autre
réussit, mais le résultat en jeu est incomplet : le logiciel doit donc le savoir et compléter l'installation.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Iterable

from ..constants import SHINRI_TEAM_ACCOUNT
from .environment import normalize_addons_dir
from .errors import SamError
from .game_files import is_base_content
from .priority import find_copy, folders_in_mount_order, is_replacement, split_name
from .safefs import slugify
from .sources import SourceInfo, SourceKind
from .steam_pages import AddonRef, SteamPages

if TYPE_CHECKING:
    from .pipeline import AddonPipeline

log = logging.getLogger("sam.links")

MAX_LINKS = 60  # garde-fou : aucune chaîne réelle d'addons requis n'approche ce nombre
MAX_SIMILAR = 5


class Availability(str, Enum):
    INSTALLED = "installed"  # déjà dans Shinri Trial, par le logiciel ou à la main
    DISABLED = "disabled"  # installé, mais désactivé par le joueur
    BASE_GAME = "base_game"  # contenu de base de Shinri Trial : le jeu le charge déjà
    DOWNLOADED = "downloaded"  # présent dans les fichiers Steam : installable tout de suite
    NOT_DOWNLOADED = "not_downloaded"


@dataclass(frozen=True)
class Requirement:
    """``addon`` figure dans les « Éléments requis » de ``owner``."""

    addon: AddonRef
    owner: AddonRef
    state: Availability

    @property
    def lacking(self) -> bool:
        return self.state in (Availability.DISABLED, Availability.DOWNLOADED, Availability.NOT_DOWNLOADED)


@dataclass(frozen=True)
class Companion:
    """``addon`` est téléchargé mais pas installé, et déclare avoir besoin de ``base``, qui l'est."""

    addon: AddonRef
    base: AddonRef

    @property
    def key(self) -> str:
        """Identifiant de cette suggestion, pour pouvoir l'ignorer."""
        return f"{self.base.workshop_id}>{self.addon.workshop_id}"


@dataclass
class LinkReport:
    lacking: list[Requirement] = field(default_factory=list)  # requis par un addon installé, mais pas installés
    companions: list[Companion] = field(default_factory=list)  # suggestions

    def within(self, installed: set[str]) -> "LinkReport":
        """Le même bilan, sans ce qui ne concerne plus les addons installés (il a pu vieillir entre-temps)."""
        concerned = set(installed)
        lacking = []
        for need in self.lacking:  # un addon requis vient toujours après celui qui le demande
            if need.owner.workshop_id in concerned and need.addon.workshop_id not in installed:
                concerned.add(need.addon.workshop_id)
                lacking.append(need)
        return LinkReport(
            lacking,
            [c for c in self.companions if c.base.workshop_id in installed and c.addon.workshop_id not in installed],
        )


class LocalAddons:
    """Ce qui est déjà sur ce PC : addons installés dans Shinri Trial et addons téléchargés par Steam."""

    def __init__(self, pipeline: "AddonPipeline") -> None:
        self._pipeline = pipeline
        self._sources: dict[str, SourceInfo | None] = {}
        self._titles: dict[str, str] = {}
        self._addons_dir = normalize_addons_dir(pipeline.settings.shinri_addons_dir)
        ours = pipeline.managed_folders(self._addons_dir) if self._addons_dir else {}
        self._ours = {record.workshop_id for record in ours.values() if not record.disabled and record.location.is_dir()}
        self._disabled = {record.workshop_id for record in ours.values() if record.disabled and record.location.is_dir()}
        folders = folders_in_mount_order(self._addons_dir) if self._addons_dir else []
        self._manual = [n for n in folders if n not in ours and not is_replacement(n)]

    def downloaded_ids(self) -> set[str]:
        """Dossiers présents dans le Workshop (certains peuvent être vides : voir ``source``)."""
        try:
            dirs = self._pipeline.workshop_dirs()
        except SamError:
            return set()
        found: set[str] = set()
        for directory in dirs:
            try:
                found.update(p.name for p in directory.iterdir() if p.name.isdigit())
            except OSError:
                continue
        return found

    def source(self, workshop_id: str) -> SourceInfo | None:
        """Fichier de l'addon téléchargé par Steam, s'il est là."""
        if workshop_id not in self._sources:
            try:
                look = self._pipeline.lookup(workshop_id)
            except (SamError, OSError):
                self._sources[workshop_id], self._titles[workshop_id] = None, ""
            else:
                self._sources[workshop_id], self._titles[workshop_id] = look.source, look.title
        return self._sources[workshop_id]

    def title(self, workshop_id: str) -> str:
        self.source(workshop_id)
        return self._titles[workshop_id]

    def is_installed(self, ref: AddonRef) -> bool:
        if ref.workshop_id in self._ours:
            return True
        return bool(self._manual) and self._is_manual(ref)

    def is_disabled(self, ref: AddonRef) -> bool:
        return ref.workshop_id in self._disabled

    def _is_manual(self, ref: AddonRef) -> bool:
        """Addon installé à la main : reconnu à son ID, à son titre, sinon à son contenu."""
        id_in_name = re.compile(rf"(?<!\d){ref.workshop_id}(?!\d)")
        title = slugify(ref.title)
        for name in self._manual:
            base = split_name(name)[1]
            if id_in_name.search(base) or (title and slugify(base) == title):
                return True
        source = self.source(ref.workshop_id)
        if source is None:
            return False
        if source.kind is SourceKind.GMA:
            return find_copy(source.path, self._addons_dir, self._manual) is not None
        # 865113525176909441_legacy.bin extrait à la main donne un dossier « 865113525176909441_legacy »
        return source.kind is SourceKind.LEGACY_BIN and source.path.stem.lower() in {n.lower() for n in self._manual}

    def similar(self, title: str) -> list[str]:
        """Addons téléchargés dont le titre contient celui-ci (« Pink Blood » → « Pink blood for Shinri Trial »)."""
        wanted = f"_{slugify(title, 200)}_"
        if len(wanted) < 6:
            return []
        return [
            wid for wid in sorted(self.downloaded_ids())
            if wanted in (other := f"_{slugify(self.title(wid), 200)}_") and other != wanted
        ][:MAX_SIMILAR]


class LinkFinder:
    """Croise les pages Steam avec ce qui est installé et téléchargé sur ce PC."""

    def __init__(self, pipeline: "AddonPipeline", pages: SteamPages) -> None:
        self._cancel = pipeline.cancel
        self._pages = pages
        self.local = LocalAddons(pipeline)
        self.unverified: list[AddonRef] = []  # addons sur lesquels Steam n'a rien pu nous dire

    # ------------------------------------------------------------------ ce dont un addon a besoin

    def requirements(self, owners: Iterable[AddonRef]) -> list[Requirement]:
        """Addons requis par ``owners``, directement ou en chaîne. Chacun n'est cité qu'une fois."""
        level = list(owners)
        seen = {owner.workshop_id for owner in level}
        found: list[Requirement] = []
        while level and len(found) < MAX_LINKS:
            self._pages.load([owner.workshop_id for owner in level], self._cancel)
            needs: list[tuple[AddonRef, AddonRef]] = []
            for owner in level:
                page = self._pages.page(owner.workshop_id, self._cancel)
                if page is None:
                    self.unverified.append(owner)
                    continue
                named = owner if owner.title else AddonRef(owner.workshop_id, page.title)
                for ref in page.required:
                    if ref.workshop_id not in seen:
                        seen.add(ref.workshop_id)
                        needs.append((ref, named))
            self._pages.load([ref.workshop_id for ref, _owner in needs], self._cancel)  # auteurs, et suite de la chaîne
            level = []
            for ref, owner in needs:
                need = Requirement(ref, owner, self._availability(ref))
                found.append(need)
                if need.state is not Availability.BASE_GAME:
                    level.append(ref)
        return found

    def _availability(self, ref: AddonRef) -> Availability:
        if self.local.is_installed(ref):
            return Availability.INSTALLED
        if self.local.is_disabled(ref):
            return Availability.DISABLED
        if self._is_base_game(ref):
            return Availability.BASE_GAME
        return Availability.DOWNLOADED if self.local.source(ref.workshop_id) else Availability.NOT_DOWNLOADED

    def _is_base_game(self, ref: AddonRef) -> bool:
        self._pages.page(ref.workshop_id, self._cancel)
        return is_base_content(ref.workshop_id, ref.title, self._pages)

    # ------------------------------------------------------------------ ce qui a besoin d'un addon

    def companions(self, bases: Iterable[AddonRef]) -> list[Companion]:
        """Addons déjà téléchargés, pas installés, qui déclarent avoir besoin de l'un de ceux-ci."""
        bases = list(bases)
        self._pages.load_dependents([base.workshop_id for base in bases], self._cancel)
        downloaded = self.local.downloaded_ids()
        candidates: list[tuple[str, AddonRef]] = []
        for base in bases:
            ids = self._pages.dependents(base.workshop_id, self._cancel)
            if ids is None:  # recherche Steam indisponible : on se rabat sur les titres, à confirmer juste après
                ids = tuple(self.local.similar(base.title))
            candidates += [(wid, base) for wid in ids if wid in downloaded]
        self._pages.load([wid for wid, _base in candidates], self._cancel)
        found: dict[str, Companion] = {}
        for wid, base in candidates:
            page = self._pages.page(wid, self._cancel)
            if wid in found or page is None or SHINRI_TEAM_ACCOUNT in page.creators:
                continue
            if all(ref.workshop_id != base.workshop_id for ref in page.required):
                continue  # la page de l'addon fait foi
            addon = AddonRef(wid, page.title)
            if self.local.source(wid) is not None and not self.local.is_installed(addon) and not self.local.is_disabled(addon):
                found[wid] = Companion(addon, base)
        return list(found.values())

    def report(self, installed: Iterable[AddonRef], ignored: Iterable[str] = ()) -> LinkReport:
        """Tout ce qui manque ou qui va avec ces addons installés, sauf les suggestions que l'utilisateur a ignorées."""
        installed, ignored = list(installed), set(ignored)
        lacking = [need for need in self.requirements(installed) if need.lacking]
        needed = {need.addon.workshop_id for need in lacking}
        return LinkReport(
            lacking,
            [c for c in self.companions(installed) if c.key not in ignored and c.addon.workshop_id not in needed],
        )
