"""« Enregistrer l'original » : une image ou un son du jeu, copié dans un dossier du joueur.

Les fichiers du jeu et du Workshop sont seulement lus. Une image devient un PNG, à sa vraie taille et avec sa transparence ; un son reste
tel quel, dans son format.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from ..i18n import tr
from .errors import SamError
from .game_files import GameFiles
from .images import to_png
from .reporter import CancelToken, Reporter
from .resources import is_picture
from .safefs import unique_dir_name
from .sprite_builder import load_preview

FULL = 1 << 16  # côté : sans réduction


@dataclass(frozen=True)
class Original:
    path: str  # fichier du jeu
    name: str  # nom de la copie, sans son extension

    @property
    def suffix(self) -> str:
        return ".png" if is_picture(self.path) else self.path[self.path.rfind(".") :]

    @property
    def file(self) -> str:
        return plain_name(self.name) + self.suffix


@dataclass
class Saved:
    folder: Path
    files: list[Path] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)  # noms des fichiers illisibles


def plain_name(text: str) -> str:
    """Nom de fichier accepté par Windows."""
    return re.sub(r"\s+", " ", re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", text)).strip(" .")[:110] or tr("Original")


def original_data(game: GameFiles, path: str) -> bytes:
    """Contenu de la copie. Lève SamError ou OSError."""
    source = game.source(path)
    if source is None:
        raise SamError(tr("Ce fichier est introuvable dans le jeu : {0}", path))
    if not is_picture(path) or path.endswith(".png"):
        return source.read(path)
    data = to_png(load_preview(source, path, FULL), quick=True)
    if not data:
        raise SamError(tr("Cette image du jeu ne peut pas être convertie en PNG : {0}", path))
    return data


def refuse_game_folders(target: Path, folders: Iterable[Path | str]) -> None:
    """On n'ajoute rien dans le dossier du jeu ni dans celui du Workshop : ils sont à Steam."""
    place = Path(os.path.realpath(target))
    for folder in folders:
        if str(folder) and place.is_relative_to(os.path.realpath(folder)):
            raise SamError(tr("Choisissez un autre dossier : celui-ci appartient au jeu ou à Steam."))


def save_original(game: GameFiles, original: Original, target: Path) -> Path:
    """Écrit la copie à cet endroit. Un fichier de ce nom n'est remplacé qu'une fois la copie complète."""
    data, beside = original_data(game, original.path), target.with_name(target.name + ".sam_tmp")
    try:
        beside.write_bytes(data)
        os.replace(beside, target)
    finally:
        beside.unlink(missing_ok=True)
    return target


def save_originals(
    game: GameFiles, originals: Sequence[Original], parent: Path, name: str, reporter: Reporter, cancel: CancelToken
) -> Saved:
    """Toutes ces copies, dans un nouveau dossier. Annuler les retire."""
    saved = Saved(parent / unique_dir_name(parent, plain_name(name)))
    saved.folder.mkdir()
    taken: set[str] = set()
    try:
        for index, original in enumerate(originals):
            cancel.raise_if_cancelled()
            reporter.progress(index / len(originals), tr("Copie des originaux : {0} sur {1}", index + 1, len(originals)))
            stem, suffix, number = plain_name(original.name), original.suffix, 2
            file = stem + suffix
            while file.lower() in taken:
                file, number = f"{stem} ({number}){suffix}", number + 1
            taken.add(file.lower())
            try:
                saved.files.append(save_original(game, original, saved.folder / file))
            except SamError:
                saved.failed.append(original.name)
        if not saved.files:
            raise SamError(tr("Aucun de ces fichiers n'a pu être lu."))
    except BaseException:
        for file in saved.files:  # seulement ce que l'on vient d'écrire
            file.unlink(missing_ok=True)
        try:
            saved.folder.rmdir()
        except OSError:
            pass  # le joueur y a mis autre chose entre-temps
        raise
    return saved
