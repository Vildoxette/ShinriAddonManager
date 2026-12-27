"""Mise en place de plusieurs dossiers d'un coup : tout réussit, ou rien ne change.

Les nouveaux dossiers sont préparés à côté des anciens sous un nom provisoire, puis échangés par de simples renommages.
Si l'un d'eux échoue (jeu ouvert, disque plein…), tout est remis comme avant. Les noms provisoires sont ceux que
``recover_interrupted_installs`` sait réparer au prochain lancement si l'ordinateur s'éteint au mauvais moment.
"""

from __future__ import annotations

import hashlib
import logging
import os
import secrets
import shutil
from pathlib import Path
from typing import Iterable, Mapping, Union

from ..constants import BACKUP_MARKER, STAGING_MARKER
from ..i18n import tr
from .content import Content
from .errors import InstallError, VerificationError
from .reporter import CancelToken
from .safefs import (
    describe_oserror,
    ensure_free_space,
    long_path,
    remove_tree,
    rename_with_retry,
    safe_join,
    scan_tree,
)

log = logging.getLogger("sam.swap")

Payload = Union[bytes, tuple[Content, str], Path]  # contenu, fichier d'un addon, ou fichier existant à reprendre
_WORTH_SHARING = 256 * 1024
GAME_OPEN_HINT = tr("Si Shinri Trial est ouvert, fermez-le puis réessayez.")


def payload_size(payload: Payload) -> int:
    if isinstance(payload, bytes):
        return len(payload)
    return payload.stat().st_size if isinstance(payload, Path) else payload[0].size(payload[1])


class FolderSwap:
    """Ensemble de dossiers à créer, remplacer ou retirer dans ``addons``."""

    def __init__(self, addons_dir: Path, cancel: CancelToken | None = None) -> None:
        self._root = Path(addons_dir)
        self._cancel = cancel or CancelToken()
        self._token = secrets.token_hex(4)
        self._new: dict[str, Path] = {}  # nom final → dossier provisoire
        self._old: dict[str, set[str]] = {}  # dossier à retirer ou remplacer → fichiers qui nous appartiennent
        self._written: dict[tuple[int, str], Path] = {}

    # ------------------------------------------------------------------ préparation

    def replace(self, name: str, managed: Iterable[str]) -> None:
        """Annonce que ce dossier existant va disparaître. ``managed`` : fichiers créés par le logiciel, les seuls
        qui seront supprimés."""
        if (self._root / name).is_dir():
            self._old[name] = set(managed)

    def add(self, name: str, files: Mapping[str, Payload]) -> list[tuple[str, int]]:
        """Prépare un dossier avec ce contenu. Retourne la liste vérifiée des fichiers écrits."""
        ensure_free_space(
            self._root, int(sum(map(payload_size, files.values())) * 1.05) + 16 * 1024 * 1024, label=tr("le disque de Shinri Trial")
        )
        staging = self._root / f"{name}.{STAGING_MARKER}{self._token}"
        self._new[name] = staging
        try:
            self._root.mkdir(parents=True, exist_ok=True)
            staging.mkdir()
            for rel, payload in files.items():
                self._cancel.raise_if_cancelled()
                self._write(safe_join(staging, rel), payload)
        except OSError as exc:
            raise InstallError(tr("Écriture impossible : {0}", describe_oserror(exc)), hint=GAME_OPEN_HINT) from exc
        expected = sorted((rel, payload_size(payload)) for rel, payload in files.items())
        found = scan_tree(staging).files
        if [(r.lower(), s) for r, s in found] != sorted((r.lower(), s) for r, s in expected):
            raise VerificationError(
                tr("Les fichiers écrits dans Shinri Trial ne correspondent pas à ce qui était prévu."),
                hint=tr("Vérifiez l'espace disque et qu'aucun antivirus ne bloque les fichiers, puis réessayez."),
            )
        return found

    def _write(self, target: Path, payload: Payload) -> None:
        os.makedirs(long_path(target.parent), exist_ok=True)
        if isinstance(payload, Path):
            _link_or_copy(payload, target)
            return
        if isinstance(payload, bytes):
            key = (len(payload), hashlib.sha1(payload).hexdigest()) if len(payload) > _WORTH_SHARING else None
        else:
            key = (id(payload[0]), payload[1])
        known = self._written.get(key) if key is not None else None  # même fichier pour plusieurs tenues : une seule copie
        if known is not None:
            _link_or_copy(known, target)
            return
        with open(long_path(target), "wb") as handle:
            handle.write(payload if isinstance(payload, bytes) else payload[0].read(payload[1]))
        if key is not None:
            self._written[key] = target

    # ------------------------------------------------------------------ échange

    def abort(self) -> None:
        """Abandonne : rien n'a été changé dans le jeu."""
        for staging in self._new.values():
            remove_tree(staging, ignore_errors=True)

    def commit(self) -> list[str]:
        """Met tout en place. En cas d'échec, remet exactement l'état précédent et lève InstallError.

        Retourne les dossiers conservés parce qu'ils contiennent des fichiers ajoutés à la main.
        """
        done: list[tuple[Path, Path]] = []  # renommages effectués, à défaire en cas d'échec
        try:
            self._cancel.raise_if_cancelled()
            for name in {**self._old, **self._new}:
                final = self._root / name
                if not os.path.lexists(final):
                    continue
                if name not in self._old:
                    raise InstallError(tr("Un dossier « {0} » existe déjà dans addons et n'a pas été créé par ce logiciel.", name))
                self._rename(final, self._backup(name), done)
            for name, staging in self._new.items():
                self._rename(staging, self._root / name, done)
        except BaseException as exc:
            self._undo(done)
            self.abort()
            if isinstance(exc, OSError):
                raise InstallError(
                    tr("Mise en place impossible, rien n'a été changé : {0}", describe_oserror(exc)), hint=GAME_OPEN_HINT
                ) from exc
            raise
        return self._clean()

    def _backup(self, name: str) -> Path:
        return self._root / f"{name}.{BACKUP_MARKER}{self._token}"

    @staticmethod
    def _rename(source: Path, target: Path, done: list[tuple[Path, Path]]) -> None:
        rename_with_retry(source, target)
        done.append((source, target))

    @staticmethod
    def _undo(done: list[tuple[Path, Path]]) -> None:
        for source, target in reversed(done):
            try:
                rename_with_retry(target, source)
            except OSError as exc:  # sera réparé au prochain lancement grâce au nom provisoire
                log.error("Retour arrière impossible pour %s : %s", source, exc)

    def _clean(self) -> list[str]:
        """Supprime les anciennes versions, sauf les fichiers que l'utilisateur y avait ajoutés."""
        kept: list[str] = []
        for name, managed in self._old.items():
            backup = self._backup(name)
            try:
                known = {rel.lower() for rel in managed}
                added = [rel for rel, _size in scan_tree(backup).files if rel.lower() not in known]
                if added:
                    _give_back(backup, self._root / name, added)
                    kept.append(name)
                # Renommé en brouillon avant d'être supprimé : même interrompu, il ne pourra plus être remis en service.
                trash = self._root / f"{name}.{STAGING_MARKER}{secrets.token_hex(4)}"
                rename_with_retry(backup, trash)
                remove_tree(trash)
            except OSError as exc:  # l'opération a réussi : ce reste sera rangé au prochain lancement
                log.warning("Ancienne version de %s non nettoyée : %s", name, exc)
        return kept


def _link_or_copy(source: Path, target: Path) -> None:
    """Lien physique (instantané, sans place supplémentaire) si le disque le permet, sinon copie.

    Sans danger ici : les fichiers d'un remplacement ne sont jamais modifiés sur place, seulement remplacés.
    """
    try:
        os.link(long_path(source), long_path(target))
    except OSError:
        shutil.copyfile(long_path(source), long_path(target))


def _give_back(source: Path, target: Path, files: list[str]) -> None:
    """Remet dans ``target`` des fichiers ajoutés à la main, sans écraser ceux qui portent déjà ce nom."""
    for rel in files:
        destination = target.joinpath(*rel.split("/"))
        while os.path.lexists(long_path(destination)):
            destination = destination.with_name(destination.name + ".ancien")
        os.makedirs(long_path(destination.parent), exist_ok=True)
        os.replace(long_path(source.joinpath(*rel.split("/"))), long_path(destination))
