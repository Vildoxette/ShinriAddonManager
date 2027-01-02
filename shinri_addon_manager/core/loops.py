"""Sons déjà remplacés qui ne tournent pas en boucle comme l'original.

Jusqu'à la version 1.8.0, un remplacement perdait le repère de boucle de l'original : un feu ou un moteur se taisait au bout de quelques
secondes. Le son posé est bon pour le reste : il suffit d'y écrire le repère, sans le recompresser. L'inverse se corrige aussi : un repère
venu du fichier du joueur, qui ferait tourner sans fin un son que le jeu ne joue qu'une fois.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Iterable

from .content import Content, FolderContent
from .errors import SamError
from .fair_play import blocked
from .overrides import folder_of, resource_changes
from .reporter import CancelToken
from .resources import ResourceIndex
from .sound_edit import looping
from .sounds import loop_of, read_sound, with_loop

log = logging.getLogger("sam.sounds")


def _mark(content: Content | None, path: str) -> int | None:
    return loop_of(content.read(path)) if content is not None else None


def out_of_step(index: ResourceIndex, addons_dir: Path | None, cancel: CancelToken | None = None) -> list[str]:
    """Sons en place qui bouclent alors que l'original s'arrête, ou l'inverse."""
    found = []
    for path in resource_changes(addons_dir):
        if cancel is not None and cancel.cancelled:
            return []
        source = index.source(path)
        if addons_dir is None or source is None or not path.endswith(".wav") or blocked(path):
            continue
        try:
            if (_mark(source, path) is None) != (_mark(FolderContent(addons_dir / folder_of(path)), path) is None):
                found.append(path)
        except (SamError, OSError, KeyError) as exc:
            log.debug("Boucle non comparée : %s (%s)", path, exc)
    return found


def relooped(index: ResourceIndex, addons_dir: Path, paths: Iterable[str]) -> dict[str, bytes]:
    """Ces sons, avec la même boucle que l'original. Le son lui-même ne change pas."""
    files = {}
    for path in paths:
        source = index.source(path)
        if source is None:
            continue
        data = FolderContent(addons_dir / folder_of(path)).read(path)
        info = read_sound(data).info
        start = looping(info, read_sound(source.read(path)).info)
        files[path] = with_loop(data, None if start is None else round(start * info.rate))
    return files
