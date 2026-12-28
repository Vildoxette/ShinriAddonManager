"""Un addon change parfois après coup : son auteur corrige un modèle, refait une image. On le remarque, sans rien changer tout seul.

Chaque remplacement garde l'empreinte du fichier dont il vient, et de ce qui va avec lui. Plus tard, on refait ce calcul sur
l'addon tel que Steam l'a maintenant : s'il diffère, une nouvelle version est à prendre.
"""

from __future__ import annotations

import logging
import zlib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Iterable, Union

from .content import Content, FolderContent, GmaContent, normalize
from .errors import SamError
from .mdl import parse_model
from .models import companions
from .reporter import CancelToken
from .sources import SourceInfo, SourceKind, identify_source

if TYPE_CHECKING:
    from .replacements import Origin

log = logging.getLogger("sam.addon")


def signature(content: Content, path: str) -> str:
    """Empreinte de ce fichier. Pour un modèle : de sa géométrie et de ses matières aussi. « » : introuvable ou illisible."""
    if path not in content:
        return ""
    names = {path}
    try:
        if path.endswith(".mdl"):
            names |= set(companions(content, path).values())
            folders = tuple(f"materials/{name}/" for f in parse_model(content.read(path)).material_dirs if (name := normalize(f).strip("/")))
            names |= {name for name in content.names() if name.startswith(folders)} if folders else set()
        text = "\n".join(f"{name} {content.crc(name):08x}" for name in sorted(names))
    except (SamError, OSError) as exc:
        log.info("Empreinte impossible : %s (%s)", path, exc)
        return ""
    return f"{zlib.crc32(text.encode()):08x}"


def marked(origin: "Origin", data: Union[bytes, tuple[Content, str]]) -> "Origin":
    """La même provenance, avec l'empreinte de son fichier s'il vient d'un addon du Workshop. Une image déjà en place que l'on
    recadre (``data`` : son contenu) garde la sienne."""
    if not isinstance(data, tuple):
        return origin
    return replace(origin, mark=signature(*data) if origin.workshop_id and data[1] == origin.detail else "")


@dataclass
class SourceCheck:
    """Ce qu'on sait déjà des addons, pour ne relire que ceux que Steam a touchés."""

    _known: dict[tuple[str, str], tuple[tuple, str]] = field(default_factory=dict)  # (addon, fichier) → (état de l'addon, empreinte)

    def changed(self, dirs: Iterable[Path], origins: Iterable[tuple[str, "Origin"]], cancel: CancelToken | None = None) -> dict[str, str]:
        """``origins`` : (nom du remplacement, provenance). Retourne ceux dont l'addon a changé depuis, et le nom de leur nouvelle
        version."""
        dirs, found = list(dirs), {}
        sources: dict[str, SourceInfo | None] = {}
        contents: dict[str, Content | None] = {}
        for name, origin in origins:
            if cancel is not None:
                cancel.raise_if_cancelled()
            addon = origin.workshop_id
            if not (addon and origin.detail and origin.mark):
                continue
            if addon not in sources:
                sources[addon] = _source(dirs, addon)
            source = sources[addon]
            if source is None:
                continue
            stamp, known = (str(source.path), *source.fingerprint), self._known.get((addon, origin.detail))
            if known is None or known[0] != stamp:
                if addon not in contents:
                    contents[addon] = _opened(source)
                content = contents[addon]
                if content is None:
                    continue
                known = self._known[addon, origin.detail] = stamp, signature(content, origin.detail)
            if known[1] and known[1] != origin.mark:
                found[name] = "|".join((addon, origin.detail, known[1]))
        return found


def _source(dirs: Iterable[Path], addon: str) -> SourceInfo | None:
    """Un addon compressé à l'ancienne n'est pas vérifié : il faudrait le décompresser en entier, et ceux-là ne changent plus."""
    for root in dirs:
        source = identify_source(Path(root) / addon)
        if source is not None and source.kind is not SourceKind.LEGACY_BIN:
            return source
    return None


def _opened(source: SourceInfo) -> Content | None:
    try:
        return GmaContent(source.path) if source.kind is SourceKind.GMA else FolderContent(source.path)
    except (SamError, OSError) as exc:
        log.info("Addon non vérifié : %s (%s)", source.path, exc)
        return None
