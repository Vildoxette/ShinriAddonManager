"""Communication entre le cœur métier et l'interface (journal, progression, annulation).

Le cœur n'importe jamais Qt : l'interface fournit simplement une sous-classe de
:class:`Reporter` qui transforme ces appels en signaux Qt.
"""

from __future__ import annotations

import threading
from typing import Callable

from .errors import OperationCancelled

# Niveaux de journal : info, step (étape en cours), success, warning, error


class CancelToken:
    """Jeton d'annulation partagé entre l'interface et le thread de travail."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        if self._event.is_set():
            raise OperationCancelled()


class Reporter:
    """Interface de rapport. Les méthodes par défaut ne font rien."""

    def log(self, level: str, message: str) -> None:  # pragma: no cover - interface
        pass

    def progress(self, fraction: float, message: str = "") -> None:  # pragma: no cover
        pass

    def stage(self, name: str) -> None:  # pragma: no cover
        pass

    def item(self, workshop_id: str, state: str, text: str = "", info: dict | None = None) -> None:
        pass  # pragma: no cover

    # raccourcis pratiques
    def info(self, message: str) -> None:
        self.log("info", message)

    def step(self, message: str) -> None:
        self.log("step", message)

    def success(self, message: str) -> None:
        self.log("success", message)

    def warning(self, message: str) -> None:
        self.log("warning", message)

    def error(self, message: str) -> None:
        self.log("error", message)


class ListReporter(Reporter):
    """Reporter qui mémorise tout (utile pour les tests)."""

    def __init__(self) -> None:
        self.logs: list[tuple[str, str]] = []
        self.progresses: list[tuple[float, str]] = []
        self.stages: list[str] = []
        self.items: list[tuple[str, str, str, dict]] = []

    def log(self, level: str, message: str) -> None:
        self.logs.append((level, message))

    def progress(self, fraction: float, message: str = "") -> None:
        self.progresses.append((fraction, message))

    def stage(self, name: str) -> None:
        self.stages.append(name)

    def item(self, workshop_id: str, state: str, text: str = "", info: dict | None = None) -> None:
        self.items.append((workshop_id, state, text, info or {}))

    def messages(self, level: str | None = None) -> list[str]:
        return [m for lv, m in self.logs if level is None or lv == level]


class SubReporter(Reporter):
    """Redirige un sous-ensemble [lo, hi] de la progression (installation groupée)."""

    def __init__(self, parent: Reporter, lo: float, hi: float, prefix: str = "") -> None:
        self.parent = parent
        self.lo = lo
        self.hi = hi
        self.prefix = prefix

    def log(self, level: str, message: str) -> None:
        self.parent.log(level, message)

    def progress(self, fraction: float, message: str = "") -> None:
        f = min(max(fraction, 0.0), 1.0)
        self.parent.progress(self.lo + (self.hi - self.lo) * f, (self.prefix + message) if message else "")

    def stage(self, name: str) -> None:
        self.parent.stage(name)

    def item(self, workshop_id: str, state: str, text: str = "", info: dict | None = None) -> None:
        self.parent.item(workshop_id, state, text, info)


class StageProgress:
    """Répartit la progression globale (0 → 1) entre des étapes pondérées."""

    def __init__(
        self,
        reporter: Reporter,
        weights: list[tuple[str, float]],
        *,
        start: float = 0.0,
        end: float = 1.0,
    ) -> None:
        total = float(sum(w for _, w in weights)) or 1.0
        self.reporter = reporter
        self._ranges: dict[str, tuple[float, float]] = {}
        acc = start
        for name, weight in weights:
            span = (end - start) * weight / total
            self._ranges[name] = (acc, acc + span)
            acc += span
        self.current: str | None = None

    def begin(self, name: str, message: str = "") -> None:
        self.current = name
        self.reporter.stage(name)
        self.reporter.progress(self._ranges[name][0], message)

    def update(self, fraction: float, message: str = "") -> None:
        if self.current is None:
            return
        lo, hi = self._ranges[self.current]
        f = min(max(fraction, 0.0), 1.0)
        self.reporter.progress(lo + (hi - lo) * f, message)

    def callback(self) -> Callable[[float, str], None]:
        """Fonction (fraction, message) à passer aux utilitaires bas niveau."""
        return lambda fraction, message="": self.update(fraction, message)

    def end(self, message: str = "") -> None:
        if self.current is not None:
            self.reporter.progress(self._ranges[self.current][1], message)
