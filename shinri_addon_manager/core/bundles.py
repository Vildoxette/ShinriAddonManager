"""Collections en un seul fichier : plusieurs packs réunis, à donner à un ami sans rien publier.

Même extension qu'un pack (``.shinripack``) : le destinataire n'a qu'un geste à connaître. L'archive contient une description
et les packs eux-mêmes, tels quels. Une version du logiciel qui ne connaît pas les collections répond qu'il faut la mettre à
jour, au lieu de dire que le fichier est abîmé.
"""

from __future__ import annotations

import json
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from ..constants import APP_VERSION
from ..i18n import tr
from .errors import SamError
from .packs import FORMAT, MANIFEST, MAX_ALL, MAX_AUTHOR, MAX_MANIFEST, MAX_TEXT, MAX_TITLE, SUFFIX, InvalidPackError
from .safefs import ensure_free_space, remove_tree
from .store import now_iso

KIND, VERSION = "collection", 2
MAX_PACKS = 100
_MEMBER = re.compile(rf"packs/\d{{1,3}}{re.escape(SUFFIX)}")
_COVER = "apercus/1.jpg"
_ID = re.compile(r"[0-9a-f]{32}")


@dataclass
class Bundle:
    title: str
    author: str = ""
    description: str = ""
    id: str = ""
    members: list[Path] = field(default_factory=list)  # packs, dans l'ordre
    cover: bytes = b""


def write_bundle(path: Path, bundle: Bundle) -> None:
    """Réunit ces packs dans un fichier. Tout est écrit, ou rien."""
    if not 1 <= len(bundle.members) <= MAX_PACKS:
        raise InvalidPackError(tr("Une collection contient de 1 à {0} packs.", MAX_PACKS))
    names = [f"packs/{number}{SUFFIX}" for number in range(1, len(bundle.members) + 1)]
    manifest = {
        "format": FORMAT, "version": VERSION, "kind": KIND, "id": bundle.id, "title": bundle.title, "author": bundle.author,
        "description": bundle.description, "created_at": now_iso(), "tool": APP_VERSION, "packs": names,
    }
    draft = path.with_name(f"{path.name}.partiel")
    try:
        with zipfile.ZipFile(draft, "w", zipfile.ZIP_STORED) as archive:  # les packs sont déjà compressés
            archive.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=1))
            if bundle.cover:
                archive.writestr(_COVER, bundle.cover)
            for name, member in zip(names, bundle.members):
                archive.write(member, name)
        draft.replace(path)
    except OSError as exc:
        raise SamError(tr("La collection n'a pas pu être enregistrée : {0}.", exc.strerror or exc)) from exc
    finally:
        draft.unlink(missing_ok=True)


def is_bundle(path: Path) -> bool:
    """Vrai si ce fichier est une collection, et non un pack seul."""
    try:
        with zipfile.ZipFile(path) as archive:
            return archive.getinfo(MANIFEST).file_size <= MAX_MANIFEST and json.loads(archive.read(MANIFEST)).get("kind") == KIND
    except (OSError, ValueError, KeyError, AttributeError, zipfile.BadZipFile, NotImplementedError, RuntimeError):
        return False


def read_bundle(path: Path, folder: Path) -> Bundle:
    """Ouvre une collection : ses packs sont copiés dans ``folder``, vidé d'abord. Lève InvalidPackError."""
    remove_tree(folder, ignore_errors=True)
    try:
        with zipfile.ZipFile(path) as archive:
            data = json.loads(archive.read(MANIFEST))
            if data.get("format") != FORMAT or data.get("kind") != KIND:
                raise InvalidPackError(tr("Ce fichier n'est pas une collection de packs."))
            if int(data["version"]) > VERSION:
                raise InvalidPackError(
                    tr("Cette collection a été créée par une version plus récente du logiciel."),
                    hint=tr("Mettez Shinri Addon Manager à jour, puis réessayez."),
                )
            names = [str(name) for name in data["packs"]]
            if not 1 <= len(names) <= MAX_PACKS or not all(_MEMBER.fullmatch(name) for name in names) or not _ID.fullmatch(str(data["id"])):
                raise ValueError("contenu")
            sizes = [archive.getinfo(name).file_size for name in names]
            if sum(sizes) > MAX_ALL:
                raise InvalidPackError(tr("Cette collection est anormalement volumineuse : elle n'a pas été ouverte."))
            folder.mkdir(parents=True, exist_ok=True)
            ensure_free_space(folder, sum(sizes), label=tr("votre disque"))
            members = []
            for name, size in zip(names, sizes):
                target = folder / name.rsplit("/", 1)[-1]
                with archive.open(name) as source, open(target, "wb") as handle:
                    shutil.copyfileobj(_Limited(source, size), handle)
                if target.stat().st_size != size:
                    raise ValueError("taille")
                members.append(target)
            cover = archive.read(_COVER) if _COVER in archive.namelist() and archive.getinfo(_COVER).file_size <= 4 * 1024 * 1024 else b""
            text = lambda key, most: str(data.get(key) or "").strip()[:most]  # noqa: E731
            return Bundle(
                text("title", MAX_TITLE) or tr("Collection sans titre"), text("author", MAX_AUTHOR), text("description", MAX_TEXT), str(data["id"]),
                members, cover,
            )
    except (zipfile.BadZipFile, ValueError, KeyError, TypeError, AttributeError, EOFError, NotImplementedError, RuntimeError) as exc:
        raise InvalidPackError(tr("Cette collection est abîmée."), hint=tr("Redemandez-la à votre ami."), detail=str(exc)) from exc
    except OSError as exc:
        raise InvalidPackError(tr("Cette collection n'a pas pu être ouverte : {0}.", exc.strerror or exc)) from exc


class _Limited:
    """Ne lit jamais plus que la taille annoncée : une archive piégée ne remplit pas le disque."""

    def __init__(self, source, size: int) -> None:  # noqa: ANN001
        self._source, self._left = source, size + 1

    def read(self, count: int = -1) -> bytes:
        data = self._source.read(self._left if count < 0 else min(count, self._left))
        self._left -= len(data)
        return data
