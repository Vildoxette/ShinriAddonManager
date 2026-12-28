"""Musique d'ambiance : une OST du jeu, en boucle et en douceur, pendant qu'on utilise le logiciel.

Elle s'efface dès qu'on écoute un son dans le logiciel, quand la fenêtre est réduite et pendant une partie de Shinri Trial.
"""

from __future__ import annotations

import io
import logging
import random
import threading
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal

from ..core.ambience import DEFAULT_TRACK, Track, known_package, remember_package, spoken, track_for, tracks
from ..core.content import Content, GmaContent
from ..core.environment import normalize_addons_dir
from ..core.errors import SamError
from ..core.game_files import Catalog
from ..core.running import is_open
from ..i18n import tr
from .audio_out import Output, system_output
from .context import AppContext
from .game import GameWatcher
from .player import listening

log = logging.getLogger("sam.gui")

SHUFFLE = "hasard"  # une autre musique à chaque fin de morceau
_BLOCK = 0.12  # secondes par morceau envoyé
_FADE = 0.7  # secondes pour passer du silence au volume voulu
_CALM_MS = 900  # silence gardé après l'écoute d'un son : on en écoute souvent plusieurs de suite
_LOOK = 4.0  # secondes entre deux regards vers Shinri Trial

# Raisons de se taire un moment
LISTENING, HIDDEN, GAME = "écoute", "réduite", "partie"

Load = Callable[[], bytes]


class Deck(threading.Thread):
    """Décode et joue, à part : l'interface ne ralentit jamais la musique, ni l'inverse."""

    def __init__(self, output: Callable[[], Output], said: Callable[[str, str], None]) -> None:
        super().__init__(name="musique", daemon=True)
        self._new_output, self._said = output, said
        self._lock, self._wake = threading.Lock(), threading.Event()
        self._key, self._load, self._level, self._over = "", None, 0.0, False
        self.loops = True

    def ask(self, key: str, load: Load | None, level: float) -> None:
        """Musique voulue et volume voulu (0 à 1). Tout changement se fait en fondu."""
        with self._lock:
            self._key, self._load, self._level = key, load, level
        self._wake.set()

    def finish(self) -> None:
        self._over = True
        self._wake.set()

    def _asked(self) -> tuple[str, Load | None, float]:
        with self._lock:
            return self._key, self._load, self._level

    def run(self) -> None:
        output = file = None
        playing, gain, rate = "", 0.0, 0
        while not self._over:
            key, load, level = self._asked()
            goal = level if key == playing and file is not None and load is not None else 0.0
            if goal <= 0 and gain <= 0:
                if key != playing and load is not None and level > 0:
                    file, playing = self._opened(key, load), key
                    if file is None:
                        self._rest()
                    continue
                if output is not None:
                    while output.full() and not self._over:  # laisse finir le fondu
                        self._wake.wait(0.02)
                    output.close()
                    output, rate = None, 0
                if file is None and (load is None or level <= 0):
                    playing = ""  # illisible tout à l'heure : on réessaiera à la prochaine demande
                self._rest()
                continue
            try:
                if output is None or rate != file.samplerate:
                    output = output or self._new_output()
                    rate = file.samplerate
                    output.open(rate)
                if output.full():
                    self._wake.wait(0.03)
                    self._wake.clear()
                    continue
                data, gain, ended = _block(file, gain, goal, self.loops)
                if data:
                    output.write(data)
            except Exception as exc:  # noqa: BLE001 - quoi qu'il arrive, la musique doit pouvoir reprendre sans relancer le logiciel
                log.warning("Musique interrompue : %s (%s)", exc, type(exc).__name__)
                self._said("silence", key)
                output, playing, gain, rate, file = None, "", 0.0, 0, None
                self._wake.clear()
                self._wake.wait(5)  # haut-parleurs débranchés, par exemple : on réessaiera
                continue
            if ended:
                playing, gain = "", 0.0
                self._said("fin", key)
                self._rest(1.0)
        if output is not None:
            output.close()

    def _rest(self, limit: float | None = None) -> None:
        if not self._over:
            self._wake.wait(limit)
            self._wake.clear()

    def _opened(self, key: str, load: Load):  # noqa: ANN202
        import soundfile

        try:
            return soundfile.SoundFile(io.BytesIO(load()))
        except (SamError, OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
            log.warning("Musique illisible : %s (%s)", key, exc)
            self._said("illisible", key)
            return None


def _block(file, gain: float, goal: float, loops: bool) -> tuple[bytes, float, bool]:  # noqa: ANN001
    """Morceau suivant, prêt pour les haut-parleurs. Le volume glisse de ``gain`` vers ``goal``. (données, volume atteint, terminée)"""
    import numpy as np

    count = max(256, round(file.samplerate * _BLOCK))
    samples = file.read(count, dtype="float32", always_2d=True)
    ended = False
    if len(samples) < count:
        ended = not loops
        file.seek(0)
        if not ended:
            samples = np.concatenate([samples, file.read(count - len(samples), dtype="float32", always_2d=True)])
    if not len(samples):
        return b"", gain, True
    if samples.shape[1] != 2:
        samples = np.repeat(samples[:, :1], 2, axis=1) if samples.shape[1] == 1 else samples[:, :2]
    step = len(samples) / file.samplerate / _FADE
    reached = min(goal, gain + step) if goal > gain else max(goal, gain - step)
    ramp = np.linspace(gain, reached, len(samples), dtype=np.float32)[:, None]
    return (np.clip(samples * ramp, -1, 1) * 32767).astype("<i2").tobytes(), reached, ended


class Lookout(threading.Thread):
    """Guette Shinri Trial : pendant une partie, le logiciel se tait."""

    def __init__(self, folder: Callable[[], Path | None], seen: Callable[[bool], None]) -> None:
        super().__init__(name="guet", daemon=True)
        self._folder, self._seen, self._over = folder, seen, threading.Event()

    def run(self) -> None:
        before = False
        while True:
            now = is_open(self._folder())
            if now != before:
                before = now
                self._seen(now)
            if self._over.wait(_LOOK):
                return

    def finish(self) -> None:
        self._over.set()


class MusicBox(QObject):
    """La musique vue par l'interface : choix, volume, marche et arrêt."""

    changed = Signal()  # musique, lecture ou volume
    _heard = Signal(str, str)  # nouvelles du lecteur, depuis son thread
    _gameSeen = Signal(bool)

    def __init__(
        self, ctx: AppContext, game: GameWatcher, parent: QObject | None = None, *, output: Callable[[], Output] = system_output,
    ) -> None:
        super().__init__(parent)
        self._ctx, self._output = ctx, output
        self._deck: Deck | None = None
        self._closed = False
        self.tracks: list[Track] = []
        self.track: Track | None = None
        self.problem = ""  # pourquoi on n'entend rien
        self._source: Content | None = None  # paquet qui contient la musique choisie
        self._quiet: set[str] = set()  # raisons de se taire pour le moment
        self._chance = random.Random()
        self._calm = QTimer(self)
        self._calm.setSingleShot(True)
        self._calm.setInterval(_CALM_MS)
        self._calm.timeout.connect(lambda: self.hush(LISTENING, False))
        self._heard.connect(self._on_heard)
        self._gameSeen.connect(self._on_game_seen)
        self._lookout: Lookout | None = None
        listening.changed.connect(self._on_listening)
        game.loaded.connect(self._on_game)
        if game.catalog is not None:
            self._on_game(game.catalog)
        else:
            self._start_early()

    # ------------------------------------------------------------------ choix du joueur

    @property
    def on(self) -> bool:
        return self._ctx.settings.music_on

    @property
    def volume(self) -> int:
        """De 0 à 100."""
        return min(100, max(0, self._ctx.settings.music_volume))

    @property
    def shuffled(self) -> bool:
        return self._ctx.settings.music_track == SHUFFLE

    @property
    def playing(self) -> bool:
        """Vrai si on l'entend en ce moment."""
        return self.on and self.volume > 0 and self.track is not None and not self._quiet and not self.problem

    def state(self) -> str:
        """Ce qu'on entend, ou pourquoi on n'entend rien."""
        if self.track is None:
            return tr("Aucune musique")
        if self.problem:
            return self.problem
        if not self.on:
            return tr("Musique en pause")
        if GAME in self._quiet:
            return tr("En pause pendant la partie")
        return self.track.title if self.volume else tr("Son coupé : {0}", self.track.title)

    def set_on(self, on: bool) -> None:
        self._ctx.remember(music_on=on)
        self.problem = ""
        self._apply()

    def toggle(self) -> None:
        self.set_on(not self.on)

    def set_volume(self, volume: int) -> None:
        self._ctx.remember(soon=True, music_volume=min(100, max(0, volume)))
        self._apply()

    def choose(self, path: str) -> None:
        """Une musique, ou SHUFFLE. La choisir la fait entendre."""
        self._ctx.remember(music_track=path, music_on=True)
        self.problem = ""
        self._pick(self._any(self.track) if path == SHUFFLE else track_for(path, self.tracks))
        self._apply()

    def next(self) -> None:
        """Une autre, au hasard, sans changer le choix du joueur."""
        self._pick(self._any(self.track))
        self._apply()

    def hush(self, reason: str, on: bool = True) -> None:
        """Se tait tant qu'une raison demeure : écoute d'un son, fenêtre réduite, partie en cours."""
        before = set(self._quiet)
        (self._quiet.add if on else self._quiet.discard)(reason)
        if before != self._quiet:
            self._apply()

    def close(self) -> None:
        self._closed = True
        deck, self._deck = self._deck, None
        if self._lookout is not None:
            self._lookout.finish()
        if deck is not None:
            deck.finish()
            deck.join(2)

    # ------------------------------------------------------------------ musiques du jeu

    def _start_early(self) -> None:
        """La musique d'hier, sans attendre la liste complète des fichiers du jeu."""
        path = self._ctx.settings.music_track or DEFAULT_TRACK
        package = known_package(self._ctx.data_dir, path) if path != SHUFFLE else None
        if package is not None and self.on:
            try:
                source = GmaContent(package)
            except (SamError, OSError):
                return
            if path in source:
                self._source, self.track = source, Track(path, spoken(path.rpartition("/")[2].rpartition(".")[0]), "")
                self._apply()

    def _on_game(self, catalog: Catalog) -> None:
        self._game = catalog.game
        found = tracks(catalog.game)
        if found != self.tracks:  # la même liste n'est pas redessinée : on y cherche peut-être une musique
            self.tracks = found
        chosen = self._ctx.settings.music_track
        if self.track is None or self.track.path not in {t.path for t in self.tracks}:
            self._pick(self._any() if chosen == SHUFFLE else track_for(chosen or DEFAULT_TRACK, self.tracks))
        else:
            self._pick(next(t for t in self.tracks if t.path == self.track.path))  # son groupe est maintenant connu
        self._apply()

    def _any(self, but: Track | None = None) -> Track | None:
        others = [t for t in self.tracks if t != but] or self.tracks
        return self._chance.choice(others) if others else None

    def _pick(self, track: Track | None) -> None:
        self.track = track
        if track is None:
            self._source = None
            return
        self._source = self._game.source(track.path)
        if isinstance(self._source, GmaContent):
            remember_package(self._ctx.data_dir, track.path, self._source.path)

    # ------------------------------------------------------------------ lecture

    def _apply(self) -> None:
        level = (self.volume / 100) ** 2 if self.playing else 0.0
        track, source = self.track, self._source
        if level and self._deck is None and not self._closed:
            self._deck = Deck(self._output, self._heard.emit)
            self._deck.start()
            self._lookout = Lookout(self._game_folder, self._gameSeen.emit)
            self._lookout.start()
        if self._deck is not None:
            self._deck.loops = not self.shuffled
            known = track is not None and source is not None
            self._deck.ask(track.path if known else "", (lambda: source.read(track.path)) if known else None, level)
        self.changed.emit()

    def _game_folder(self) -> Path | None:
        """Dossier du programme de Shinri Trial (celui qui contient « garrysmod »)."""
        addons = normalize_addons_dir(self._ctx.settings.shinri_addons_dir)
        return addons.parent.parent if addons is not None else None

    def _on_game_seen(self, on: bool) -> None:
        self.hush(GAME, on)

    def _on_listening(self, on: bool) -> None:
        if on:
            self._calm.stop()
            self.hush(LISTENING)
        else:
            self._calm.start()

    def _on_heard(self, news: str, path: str) -> None:
        if self.track is None or path != self.track.path:
            return
        if news == "fin" and self.shuffled:
            self.next()
        elif news == "illisible":
            self.problem = tr("Cette musique est illisible : choisissez-en une autre.")
            self._apply()
        elif news == "silence":
            log.info("Pas de sortie audio pour la musique : nouvel essai dans quelques secondes.")
