"""Ouverture d'un addon téléchargé par Steam pour en regarder le contenu : modèles 3D et images."""

from __future__ import annotations

import logging
import os
import secrets
import time
import weakref
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Iterable

from ..i18n import tr
from .characters import Character
from .content import Content, open_source
from .errors import AddonNotFound, SamError, UnsupportedFormat
from .links import Availability
from .models import AddonModels, analyze_models
from .reporter import StageProgress
from .safefs import remove_tree
from .sources import SourceKind
from .sprites import ImageSet, find_images
from .workshop_id import extract_workshop_id

if TYPE_CHECKING:
    from .pipeline import AddonPipeline, LookupResult

log = logging.getLogger("sam.addon")

_FORGET_AFTER = 24 * 3600


class IsCollection(SamError):
    """Le lien est celui d'une collection : il faut choisir l'un de ses addons."""


@dataclass
class OpenedAddon:
    workshop_id: str
    title: str
    content: Content
    extra: list[Content] = field(default_factory=list)  # addons requis, déjà téléchargés
    lacking: list[str] = field(default_factory=list)  # addons requis que Steam n'a pas encore
    models: AddonModels = field(default_factory=AddonModels)
    images: list[ImageSet] = field(default_factory=list)

    @property
    def sprites(self) -> int:
        """Nombre d'images de procès de Shinri Trial reconnues."""
        return sum(1 for s in self.images if s.in_game for i in s.images if i.slot is not None)


def clean_previews(root: Path) -> None:
    """Supprime les fichiers Legacy décompressés qu'une fermeture brutale aurait laissés."""
    try:
        with os.scandir(root) as it:
            stale = [Path(e.path) for e in it if e.is_dir(follow_symlinks=False) and time.time() - e.stat().st_mtime > _FORGET_AFTER]
    except OSError:
        return
    for path in stale:
        remove_tree(path, ignore_errors=True)


def open_addon(
    pipeline: "AddonPipeline", link: str, characters: Iterable[Character], work_root: Path
) -> OpenedAddon:
    """Trouve l'addon dans les fichiers Steam et inspecte ses modèles et ses images, sans rien installer.

    Lève AddonNotFound s'il n'est pas téléchargé, IsCollection si c'est une collection. ``work_root`` reçoit les fichiers
    Legacy décompressés ; ils sont supprimés dès que l'addon ouvert ne sert plus.
    """
    say = pipeline.reporter
    characters = list(characters)
    workshop_id = extract_workshop_id(link)
    look = pipeline.lookup(workshop_id)
    if look.item_dir is None:
        found = pipeline.expand([workshop_id])
        if found.collections:
            raise IsCollection(
                tr("Ce lien est celui de la collection « {0} », pas d'un addon.", found.collections[0].title),
                hint=tr(
                    "Ouvrez l'addon qui vous intéresse sur sa page, et collez son lien ici. Pour installer toute la "
                    "collection, collez-la plutôt dans « Installer un addon »."
                ),
            )
        look = pipeline.lookup(workshop_id)
        raise AddonNotFound(tr("« {0} » : {1}", look.title, _lower_first(look.message)) if look.title else look.message)
    if look.source is None:
        raise UnsupportedFormat(look.message)
    say.step(tr("Lecture de l'addon {0}...", look.title or workshop_id))
    progress = StageProgress(say, [("open", 70), ("models", 30)])
    progress.begin("open", tr("Lecture de l'addon..."))
    content = _open(pipeline, look, work_root, progress)
    addon = OpenedAddon(workshop_id, look.title or content.title or tr("Addon {0}", workshop_id), content)
    addon.extra, addon.lacking = _required(pipeline, look, work_root)
    progress.begin("models", tr("Analyse des modèles et des images..."))
    official = {
        outfit.model: character.name if outfit.is_base else f"{character.name} ({outfit.name})"
        for character in characters for outfit in character.outfits
    }
    addon.models = analyze_models(content, pipeline.cancel.raise_if_cancelled, official)
    addon.images = find_images(content, characters)
    say.progress(1.0, tr("Analyse terminée."))
    say.success(tr("« {0} » : {1} playermodel{1||s}, {2} sprite{2||s} de procès reconnu{2||s}.", addon.title, len(addon.models.usable), addon.sprites))
    return addon


def _required(pipeline: "AddonPipeline", look: "LookupResult", work_root: Path) -> tuple[list[Content], list[str]]:
    """Addons dont celui-ci a besoin, et le nom de ceux que Steam n'a pas encore téléchargés."""
    found, lacking = [], []
    for need in pipeline.requirements_of([look]):
        if need.state is Availability.BASE_GAME:
            continue
        try:
            other = pipeline.lookup(need.addon.workshop_id)
            if other.source is None:
                lacking.append(need.addon.name)
            else:
                found.append(_open(pipeline, other, work_root, None))
        except (SamError, OSError) as exc:
            pipeline.cancel.raise_if_cancelled()
            log.warning("Addon requis illisible : %s (%s)", need.addon.workshop_id, exc)
    pipeline.cancel.raise_if_cancelled()
    return found, lacking


def addon_contents(pipeline: "AddonPipeline", workshop_id: str, work_root: Path) -> list[Content]:
    """Fichiers de cet addon, puis de ceux dont il a besoin, sans les analyser. Lève AddonNotFound s'il n'est plus sur ce PC."""
    look = pipeline.lookup(workshop_id)
    if look.source is None:
        raise AddonNotFound(look.message)
    return [_open(pipeline, look, work_root, None), *_required(pipeline, look, work_root)[0]]


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:]


def _open(pipeline: "AddonPipeline", look: "LookupResult", work_root: Path, progress: StageProgress | None) -> Content:
    assert look.source is not None
    folder = work_root / f"{look.workshop_id}_{secrets.token_hex(4)}"
    content = open_source(
        look.source,
        folder,
        title=look.title,
        sevenzip=pipeline.sevenzip,
        progress=progress.callback() if progress else None,
        cancel=pipeline.cancel,
    )
    if look.source.kind is SourceKind.LEGACY_BIN:
        weakref.finalize(content, remove_tree, folder, ignore_errors=True)
    return content
