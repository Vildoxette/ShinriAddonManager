"""Historique local des addons installés par le logiciel.

* ``installed.json``      : index (un enregistrement par ID Workshop) ;
* ``manifests/<id>.json`` : liste exacte des fichiers installés (chemin relatif + taille).

La désinstallation ne supprime que les fichiers listés dans le manifeste : c'est ce qui
définit les fichiers « dont le logiciel a enregistré la responsabilité ».
"""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass, field, fields
from datetime import datetime
from pathlib import Path

from ..i18n import tr
from .config import app_data_dir
from .safefs import atomic_write_json


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


@dataclass
class InstalledAddon:
    workshop_id: str
    title: str = ""
    author: str = ""
    format: str = ""  # gma | legacy_bin | folder
    folder_name: str = ""
    install_dir: str = ""
    addons_dir: str = ""
    installed_at: str = ""
    updated_at: str = ""
    file_count: int = 0
    total_bytes: int = 0
    source_path: str = ""
    source_size: int = 0
    source_mtime: int = 0
    tool_version: str = ""
    warnings: list[str] = field(default_factory=list)
    parked_dir: str = ""  # désactivé : dossier où attendent ses fichiers. ``install_dir`` reste sa place dans « addons »

    def to_dict(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self)}

    @classmethod
    def from_dict(cls, data: dict) -> "InstalledAddon | None":
        workshop_id = data.get("workshop_id")
        if not isinstance(workshop_id, str) or not workshop_id.isdigit():
            return None
        record = cls(workshop_id=workshop_id)
        for f in fields(cls):
            if f.name == "workshop_id" or f.name not in data:
                continue
            value = data[f.name]
            default = getattr(record, f.name)
            if isinstance(default, list):
                if isinstance(value, list) and all(isinstance(v, str) for v in value):
                    setattr(record, f.name, list(value))
            elif isinstance(value, type(default)) and not isinstance(value, bool):
                setattr(record, f.name, value)
        return record

    @property
    def disabled(self) -> bool:
        return bool(self.parked_dir)

    @property
    def location(self) -> Path:
        """Où se trouvent ses fichiers en ce moment."""
        return Path(self.parked_dir or self.install_dir)

    @property
    def display_title(self) -> str:
        return self.title or tr("Addon {0}", self.workshop_id)


class InstallStore:
    """Accès thread-safe à l'historique. Toutes les écritures sont atomiques."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir else app_data_dir()
        self.index_path = self.data_dir / "installed.json"
        self.manifest_dir = self.data_dir / "manifests"
        self._lock = threading.RLock()
        self._records: dict[str, InstalledAddon] = {}
        self.load_warning: str | None = None
        self.load()

    # ------------------------------------------------------------------ lecture

    def load(self) -> None:
        with self._lock:
            self._records = {}
            self.load_warning = None
            if not self.index_path.is_file():
                return
            try:
                data = json.loads(self.index_path.read_text(encoding="utf-8"))
                items = data.get("addons") if isinstance(data, dict) else None
                if not isinstance(items, dict):
                    raise ValueError("structure inattendue")
                for raw in items.values():
                    record = InstalledAddon.from_dict(raw) if isinstance(raw, dict) else None
                    if record is not None:
                        self._records[record.workshop_id] = record
            except (OSError, ValueError) as exc:
                backup = self.index_path.with_name(
                    f"{self.index_path.name}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}"
                )
                try:
                    os.replace(self.index_path, backup)
                    self.load_warning = (
                        tr(
                            "L'historique des installations était illisible ({0}) : "
                            "il a été conservé sous « {1} ».",
                            exc, backup.name,
                        )
                    )
                except OSError:
                    self.load_warning = tr("L'historique des installations est illisible ({0}).", exc)
                self._records = {}

    def all(self) -> list[InstalledAddon]:
        with self._lock:
            return sorted(self._records.values(), key=lambda r: (r.installed_at, r.workshop_id), reverse=True)

    def get(self, workshop_id: str) -> InstalledAddon | None:
        with self._lock:
            return self._records.get(workshop_id)

    def find_by_install_dir(self, path: str) -> InstalledAddon | None:
        key = os.path.normcase(os.path.normpath(path))
        with self._lock:
            for record in self._records.values():
                if os.path.normcase(os.path.normpath(record.install_dir)) == key:
                    return record
        return None

    # ------------------------------------------------------------------ écriture

    def _save_index(self) -> None:
        payload = {
            "version": 1,
            "addons": {wid: rec.to_dict() for wid, rec in sorted(self._records.items())},
        }
        atomic_write_json(self.index_path, payload)

    def manifest_path(self, workshop_id: str) -> Path:
        return self.manifest_dir / f"{workshop_id}.json"

    def put(self, record: InstalledAddon, files: list[tuple[str, int]]) -> None:
        """Enregistre (ou remplace) un addon et son manifeste. Le manifeste est écrit en premier."""
        with self._lock:
            atomic_write_json(
                self.manifest_path(record.workshop_id),
                {
                    "workshop_id": record.workshop_id,
                    "install_dir": record.install_dir,
                    "files": [[rel, size] for rel, size in files],
                },
            )
            previous = self._records.get(record.workshop_id)
            self._records[record.workshop_id] = record
            try:
                self._save_index()
            except BaseException:
                if previous is None:
                    self._records.pop(record.workshop_id, None)
                else:
                    self._records[record.workshop_id] = previous
                raise

    def remove(self, workshop_id: str) -> None:
        with self._lock:
            previous = self._records.pop(workshop_id, None)
            if previous is None:
                return
            try:
                self._save_index()
            except BaseException:
                self._records[workshop_id] = previous
                raise
            try:
                self.manifest_path(workshop_id).unlink()
            except OSError:
                pass

    def read_manifest(self, workshop_id: str) -> list[tuple[str, int]] | None:
        """Fichiers enregistrés pour cet addon (None si le manifeste est absent ou illisible)."""
        try:
            data = json.loads(self.manifest_path(workshop_id).read_text(encoding="utf-8"))
            files = data["files"]
            return [(str(rel), int(size)) for rel, size in files]
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def write_manifest(self, workshop_id: str, install_dir: str, files: list[tuple[str, int]]) -> None:
        atomic_write_json(
            self.manifest_path(workshop_id),
            {"workshop_id": workshop_id, "install_dir": install_dir, "files": [[r, s] for r, s in files]},
        )
