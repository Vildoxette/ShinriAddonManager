"""Regarder et écouter tout le contenu d'un pack avant de l'installer : ce que l'on voit est ce que le jeu montrera, et rien n'est écrit."""

from __future__ import annotations

import os
import threading

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("soundfile")

import numpy as np  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from shinri_addon_manager.core.errors import OperationCancelled, SamError  # noqa: E402
from shinri_addon_manager.core.images import from_rgba, to_rgba  # noqa: E402
from shinri_addon_manager.core.pack_sample import Sampler, Worn, kinds_of  # noqa: E402
from shinri_addon_manager.core.packs import MODEL, RESOURCE, SPRITE, open_pack  # noqa: E402
from shinri_addon_manager.core.reporter import CancelToken, Reporter  # noqa: E402
from shinri_addon_manager.core.sounds import Sound, read_sound  # noqa: E402
from shinri_addon_manager.core.replacements import Origin  # noqa: E402
from shinri_addon_manager.core.sprite_builder import SpriteSource  # noqa: E402
from shinri_addon_manager.core.sprites import Slot  # noqa: E402
from shinri_addon_manager.core.vtf import decode_file  # noqa: E402
from shinri_addon_manager.gui.pack_dialogs import ReviewDialog  # noqa: E402
from shinri_addon_manager.gui.pack_jobs import Received  # noqa: E402
from shinri_addon_manager.gui.pack_preview import FIGURE, MESSAGE, PICTURES, SOUNDS, preview_job  # noqa: E402
from shinri_addon_manager.gui.packs import PackActions  # noqa: E402
from shinri_addon_manager.gui.sound_view import LEFT, RIGHT  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .test_figures import visible  # noqa: E402
from .test_gui import dialogs, pump, qapp, ready_window  # noqa: E402,F401
from .test_gui_packs import pack, screen  # noqa: E402,F401
from .test_packs import FIRST, MODELS, SECOND, SOUND_ADDON, SPRITES_ADDON, Pc as PlainPc, furnished, qapp_core  # noqa: E402,F401

pytestmark = pytest.mark.usefixtures("qapp_core")


def subscribe(player, wid: str) -> None:  # noqa: ANN001
    """Avec un personnage que l'on peut vraiment dessiner."""
    if wid == MODELS:
        player.steam.add_gma(wid, visible(kit.yuma_addon()), title="Yuma")
    else:
        PlainPc.subscribe(player, wid)


class Pc(PlainPc):
    subscribe = subscribe


@pytest.fixture
def creator(tmp_path) -> Pc:
    return furnished(Pc(tmp_path / "auteur"))


def look(pc: Pc, path) -> tuple[Sampler, list]:  # noqa: ANN001
    """(de quoi regarder, éléments du pack) sur le PC de ce joueur."""
    opened = open_pack(path)
    return pc.pack_shop.sampler(), [(opened, item) for item in opened.pack.items]


def same(first: QImage, second: QImage) -> float:
    """Écart moyen entre deux images, transparence comprise."""
    assert (first.width(), first.height()) == (second.width(), second.height())
    a, b = (np.frombuffer(to_rgba(image), np.uint8).reshape(-1, 4).astype(float) for image in (first, second))
    shown = np.maximum(a[:, 3], b[:, 3]) > 0
    return float(np.abs(a - b)[shown].mean()) if shown.any() else 0.0


def test_what_is_shown_is_what_the_game_gets(creator, tmp_path):
    """Chaque image et chaque son montrés sont ceux que l'installation pose ensuite. Et regarder n'écrit rien, nulle part."""
    path, friend = creator.export(), Pc(tmp_path / "ami")
    workshop, addons = kit.snapshot(friend.steam.workshop), kit.snapshot(friend.steam.addons)
    sampler, elements = look(friend, path)
    seen, kinds = {}, set()
    with sampler.turn(CancelToken()):
        for opened, item in elements:
            sample = sampler.sample(opened, item, 1 << 16)
            kinds.add((item.kind, type(sample.after)))
            assert type(sample.before) is type(sample.after) and not sample.owner and not sample.updating
            thumb = sampler.thumb(opened, item, 64)
            assert (thumb is None) == isinstance(sample.after, Sound)
            assert thumb is None or max(thumb.width(), thumb.height()) <= 64
            seen[item.key] = sample
    assert kinds == {(MODEL, Worn), (SPRITE, QImage), (RESOURCE, QImage), (RESOURCE, Sound)}
    assert kit.snapshot(friend.steam.workshop) == workshop and kit.snapshot(friend.steam.addons) == addons
    friend.install(path)
    placed, engine = friend.seen(), friend.engine().characters
    names = engine.sprites_of(engine.catalog.character(kit.KOTOKO).base).images
    assert kit.snapshot(friend.steam.workshop) == workshop
    for opened, item in elements:
        after = seen[item.key].after
        if item.kind == RESOURCE and isinstance(after, Sound):
            real = read_sound(placed[item.path])
            assert abs(real.info.seconds - after.info.seconds) < 0.1 and abs(real.info.loudness - after.info.loudness) < 1.5
        elif item.kind == RESOURCE:
            assert same(after, QImage.fromData(placed[item.path])) < 1
        elif item.kind == SPRITE:
            real = from_rgba(*decode_file(placed[names[Slot.parse(item.slot)]]))
            assert same(after, real) < 6, item.slot  # la compression du jeu change un peu les couleurs


def test_before_is_what_the_player_has_today(creator, tmp_path):
    """À gauche : son propre réglage s'il en a un, ou la version déjà en place de ce même pack."""
    path, friend = creator.export(), Pc(tmp_path / "ami")
    friend.sprites({FIRST: SpriteSource(kit.png(300, 500, (1, 2, 250)), Origin("bleu.png", "", "C:/bleu.png"))})
    friend.resource(kit.VOICE, kit.sound(2.0), Origin("long.wav", "", "C:/long.wav"))

    def samples() -> dict:
        sampler, elements = look(friend, path)
        with sampler.turn(CancelToken()):
            return {item.key: sampler.sample(opened, item, 512) for opened, item in elements}

    found = samples()
    mine = {key: sample for key, sample in found.items() if sample.owner}
    assert {sample.owner for sample in mine.values()} == {"« bleu.png » (votre PC)", "« long.wav » (votre PC)"} and len(mine) == 2
    (voice,) = [s for s in mine.values() if isinstance(s.before, Sound)]
    assert abs(voice.before.info.seconds - 2.0) < 0.1 and abs(voice.after.info.seconds - 0.7) < 0.1
    friend.install(path)
    assert all(sample.updating and not sample.owner for sample in samples().values())


def test_what_cannot_be_shown_is_explained(creator, tmp_path):
    """Un addon manquant n'empêche pas de regarder le reste."""
    path, friend = creator.export(), Pc(tmp_path / "ami", (SPRITES_ADDON, SOUND_ADDON))
    sampler, elements = look(friend, path)
    lost, shown = [], []

    class Notes(Reporter):
        def item(self, _id, state, _text="", info=None) -> None:  # noqa: ANN001
            if state == "drawn":
                (lost if info["drawn"].error else shown).append(info["key"])

    wanted = {item.key: (opened, item) for opened, item in elements}
    preview_job(sampler, wanted, wanted)(Notes(), CancelToken())
    assert [key[0] for key in lost] == [MODEL] and len(shown) == len(elements) - 1


def test_a_new_request_stops_the_previous_one(creator, tmp_path):
    """Les addons déjà ouverts servent encore, et deux demandes ne travaillent jamais en même temps."""
    path, friend = creator.export(), Pc(tmp_path / "ami")
    sampler, elements = look(friend, path)
    model = next(e for e in elements if e[1].kind == MODEL)
    first, inside, release = CancelToken(), threading.Event(), threading.Event()

    def hold() -> None:
        with sampler.turn(first):
            sampler.sample(*model, 64)
            inside.set()
            release.wait(10)

    worker = threading.Thread(target=hold)
    worker.start()
    assert inside.wait(10)
    first.cancel()
    release.set()
    opened = dict(sampler._engine._addons)
    with sampler.turn(CancelToken()):
        assert not worker.is_alive() or worker.join(5) is None
        assert isinstance(sampler.sample(*model, 64).after, Worn) and sampler._engine._addons == opened and MODELS in opened
    with pytest.raises(OperationCancelled), sampler.turn(first):
        pass


def test_summary(creator):
    items = open_pack(creator.export()).pack.items
    assert kinds_of(items) == {"Modèle 3D": 1, "Expressions de procès": 2, "Visuel d'interruption": 1, "Voix de Monokuma": 1, "Musiques": 1} | {
        name: count for name, count in kinds_of(items).items() if name not in ("Modèle 3D", "Expressions de procès", "Visuel d'interruption", "Voix de Monokuma", "Musiques")
    }
    assert sum(kinds_of(items).values()) == len(items)


# --------------------------------------------------------------------------- dans la fenêtre


@pytest.mark.gui
def test_browse_a_pack(creator, qapp, ready_window, steam, monkeypatch, screen):  # noqa: F811
    """Le pack complet d'un autre joueur, ouvert dans la fenêtre : tout se regarde au clavier, et rien ne change."""
    path = creator.export()
    for wid in (MODELS, SPRITES_ADDON, SOUND_ADDON):
        subscribe(screen, wid)
    before = kit.snapshot(steam.addons), kit.snapshot(steam.workshop)
    seen = []

    def browse(dialog: ReviewDialog) -> bool:
        preview, values = dialog.preview, dialog.tree.values()
        assert len(values) == 7 and "Expressions de procès (2)" in dialog.changes.text()
        assert not preview.previous.isEnabled() and preview.next.isEnabled() and preview.count.text() == "1 sur 7"
        for _ in values:
            screen.settle()
            view = preview.views.currentIndex()
            seen.append(view)
            assert preview.drawn is not None and not preview.drawn.error, preview.message.text()
            if view == PICTURES:
                assert all(preview.pictures._pictures) and "Avant : l'original du jeu" in preview.names[0].text()
                assert (preview.pictures._window is not None) == ("interruption" in preview.title.text())
            elif view == SOUNDS:
                assert all(preview.sounds.sounds) and preview.sounds.buttons[LEFT].isEnabled() and preview.sounds.buttons[RIGHT].isEnabled()
            else:
                assert view == FIGURE and pump(qapp, lambda: preview.figure.image is not None)
                assert preview.figure.figure.key[0] == "pack" and preview.sight.current == 1
                preview.sight.select(0)
                assert preview.figure.figure.key[0] == "jeu"
                preview.sight.select(1)
                assert preview.figure.figure.key[0] == "pack"
            QTest.keyClick(preview, Qt.Key.Key_Right)
        assert not preview.next.isEnabled() and preview.count.text() == "7 sur 7"
        assert all(not dialog.tree.topLevelItem(g).child(0).icon(0).isNull() for g in range(dialog.tree.topLevelItemCount()))
        dialog.tree.setCurrentItem(dialog.tree.topLevelItem(0))  # le nom d'un groupe : l'aperçu ne bouge pas
        assert preview.drawn is not None
        return False  # on referme sans rien appliquer

    screen.answers = [browse]
    screen.window.open_pack(path)
    screen.settle()
    assert not screen.answers and sorted(set(seen)) == [PICTURES, SOUNDS, FIGURE]
    assert (kit.snapshot(steam.addons), kit.snapshot(steam.workshop)) == before


@pytest.mark.gui
def test_choosing_while_looking(screen, pack):  # noqa: F811
    """Décocher ce que l'on vient de voir, puis appliquer le reste."""
    def choose(dialog: ReviewDialog) -> bool:
        one = dialog.tree.values()[0]
        dialog.tree.check(lambda value: value is not one)
        dialog.step(1)
        screen.settle()
        assert dialog.preview.drawn is not None and dialog.count.text() == "1 élément à appliquer"
        assert "Remplace l'original par" in dialog.tree.topLevelItem(0).child(0).text(0)
        return True

    screen.answers = [choose]
    screen.window.open_pack(pack)
    screen.settle()
    assert len(screen.active) == 1


@pytest.mark.gui
def test_nothing_to_look_at(screen, monkeypatch, tmp_path):  # noqa: F811
    """Tous les addons manquent : la fenêtre l'explique au lieu de rester vide."""
    creator = Pc(tmp_path / "auteur")
    creator.model()
    path = creator.export()

    def alone(dialog: ReviewDialog) -> bool:
        assert not dialog.tree.values() and dialog.preview.views.currentIndex() == MESSAGE and dialog.preview.message.text()
        assert not dialog.needs.isHidden() and not dialog.preview.next.isEnabled()
        return False

    screen.answers = [alone]
    screen.window.open_pack(path)
    screen.settle()
    assert not screen.answers


def test_unreadable_pack_element(creator, tmp_path):
    """Une image abîmée dans le pack donne une phrase, pas une fenêtre vide."""
    path, friend = creator.export(), Pc(tmp_path / "ami")
    sampler, elements = look(friend, path)
    opened, item = next(e for e in elements if e[1].kind == SPRITE and e[1].slot == SECOND.key)
    opened.content.read = lambda _name: b"abimee"
    with sampler.turn(CancelToken()), pytest.raises(SamError):
        sampler.sample(opened, item, 256)
    assert Received(path).review is None and PackActions is not None
