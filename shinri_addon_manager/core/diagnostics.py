"""De quoi comprendre un problème sur le PC d'un joueur : le journal, les arrêts brutaux, et le rapport qu'il peut envoyer.

Rien ne part tout seul : le rapport est un texte que le joueur copie lui-même. Le nom de son compte Windows, qui se trouve dans
les chemins, en est retiré.
"""

from __future__ import annotations

import faulthandler
import logging
import platform
import re
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import IO, Iterable

from ..constants import APP_NAME, APP_VERSION

log = logging.getLogger("sam")

LOG = "sam.log"
_CRASH = "arret_brutal.txt"  # écrit par Python au moment où le programme s'arrête net
_RUNNING = "en_cours"  # présent tant que le logiciel est ouvert
_ENTRY = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3} (\w+) +(\S+?): ", re.MULTILINE)
REPORT_MOST = 1900  # un message Discord en accepte 2000
_TAIL = 7  # lignes gardées d'une erreur : la fin dit où elle s'est produite


def setup_logging(data_dir: Path) -> None:
    """Journal technique dans ``<données>/logs/sam.log`` (3 fichiers de 1 Mo maximum)."""
    logs = data_dir / "logs"
    try:
        logs.mkdir(parents=True, exist_ok=True)
        log.setLevel(logging.INFO)
        if not any(isinstance(h, RotatingFileHandler) for h in log.handlers):
            handler = RotatingFileHandler(logs / LOG, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
            log.addHandler(handler)
    except OSError:
        pass  # pas de journal plutôt que pas de logiciel


def system() -> str:
    """« Windows 11 (26100) »."""
    if sys.platform != "win32":
        return f"{platform.system()} {platform.release()}"
    found = sys.getwindowsversion()  # type: ignore[attr-defined]
    name = "11" if found.build >= 22000 else str(found.major)
    return f"Windows {name} ({found.build})"


class CrashWatch:
    """Garde la trace d'un arrêt brutal, et la retrouve au lancement suivant."""

    def __init__(self, data_dir: Path) -> None:
        self._crash, self._running = data_dir / "logs" / _CRASH, data_dir / "logs" / _RUNNING
        self._handle: IO[str] | None = None

    def start(self) -> str:
        """À appeler une fois sûr d'être seul. Retourne la trace du lancement précédent, s'il s'est arrêté net."""
        try:
            left = self._crash.read_text(encoding="utf-8", errors="replace").strip() if self._running.is_file() and self._crash.is_file() else ""
            if left:
                log.critical("Le lancement précédent s'est arrêté brutalement :\n%s", left)
            self._handle = open(self._crash, "w", encoding="utf-8")  # noqa: SIM115 - reste ouvert jusqu'à la fin du programme
            # Seulement le thread fautif : pour noter les autres, Python les lirait pendant qu'ils tournent, et s'arrêterait net lui-même.
            faulthandler.enable(self._handle, all_threads=False)
            self._running.touch()
            return left
        except OSError as exc:
            log.warning("Arrêts brutaux non surveillés : %s", exc)
            return ""

    def stop(self) -> None:
        """Le logiciel se ferme normalement."""
        if self._handle is None:
            return
        faulthandler.disable()
        self._handle.close()
        self._handle = None
        for path in (self._running, self._crash):
            path.unlink(missing_ok=True)


# --------------------------------------------------------------------------- rapport


def private(text: str) -> str:
    """Sans le dossier personnel du joueur, qui contient le nom de son compte Windows."""
    home = Path.home()
    for form in {str(home), str(home).replace("\\", "/"), str(home).replace("\\", "\\\\")}:
        text = re.sub(re.escape(form), "~", text, flags=re.IGNORECASE)
    return re.sub(r"(?i)([a-z]:[\\/]+Users[\\/]+)[^\\/\r\n\"'<>|]+", r"\1…", text)


def entries(text: str) -> list[tuple[str, str]]:
    """Notes du journal : (niveau, texte complet, lignes suivantes comprises)."""
    starts = list(_ENTRY.finditer(text))
    return [
        (one[1], text[one.start() : after.start() if after is not None else len(text)].rstrip())
        for one, after in zip(starts, [*starts[1:], None])
    ]


def last_problems(data_dir: Path, most: int = 4) -> list[str]:
    """Dernières erreurs du journal, de la plus ancienne à la plus récente. À défaut, ses derniers avertissements."""
    try:
        text = (data_dir / "logs" / LOG).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    found = entries(text)
    chosen = [one for level, one in found if level in ("ERROR", "CRITICAL")] or [one for level, one in found if level == "WARNING"]
    unique = {_ENTRY.sub("", one, count=1): one for one in chosen}  # la même, plusieurs fois : la dernière
    return [_short(one) for one in unique.values()][-most:]


def _short(entry: str) -> str:
    lines = entry.split("\n")
    return entry if len(lines) <= _TAIL + 2 else "\n".join([lines[0], "…", *lines[-_TAIL:]])


def report(facts: Iterable[str], problems: Iterable[str], story: str = "") -> str:
    """Texte à coller dans un message. ``facts`` : une ligne chacun. Les erreurs les plus récentes passent d'abord."""
    head = "\n".join([*([story.strip(), ""] if story.strip() else []), f"**{APP_NAME} {APP_VERSION}** · {system()}", *facts])
    room, kept = REPORT_MOST - len(head) - 12, []
    for one in reversed(list(problems)):
        one = one.replace("```", "'''")
        if room < 60:
            break
        one = one if len(one) <= room else "…" + one[-(room - 1) :]
        kept.insert(0, one)
        room -= len(one) + 1
    return private(head + ("\n```\n" + "\n".join(kept) + "\n```" if kept else ""))


def whole_log(data_dir: Path, facts: Iterable[str]) -> str:
    """Journal complet, à joindre à un message."""
    parts = [f"{APP_NAME} {APP_VERSION} · {system()}", *facts, ""]
    for name in (f"{LOG}.1", LOG):
        try:
            parts.append((data_dir / "logs" / name).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    return private("\n".join(parts))
