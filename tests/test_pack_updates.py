"""Packs installés dont l'auteur publie une nouvelle version : tout le monde l'a, et rien de ce que le joueur a choisi ne bouge."""

from __future__ import annotations

import os
import time
from hashlib import sha256
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("soundfile")

from shinri_addon_manager.core.community import PART, Card, described  # noqa: E402
from shinri_addon_manager.core.pack_store import InstalledPack, PackStore  # noqa: E402
from shinri_addon_manager.core.pack_updates import Latest, headline, newcomers, pending  # noqa: E402
from shinri_addon_manager.core.packs import DOWNLOADS, MODEL, SPRITE, Pack, forget_downloads, open_pack  # noqa: E402
from shinri_addon_manager.core.replacements import Origin, active_replacements  # noqa: E402
from shinri_addon_manager.core.reserve import ReserveEngine, Target  # noqa: E402
from shinri_addon_manager.core.sprite_builder import SpriteSource  # noqa: E402
from shinri_addon_manager.gui.pack_dialogs import ReviewDialog  # noqa: E402
from shinri_addon_manager.gui.pack_updates import PackUpdates, UpdatesDialog  # noqa: E402
from shinri_addon_manager.gui.resource_jobs import restore_resources_job  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .community_server import FakeCommunity  # noqa: E402
from .test_community import choose, screen, server  # noqa: E402,F401
from .test_gui import dialogs, qapp, ready_window  # noqa: E402,F401
from .test_packs import (  # noqa: E402,F401
    ARGUE, FIRST, MODELS, SECOND, SOUND_ADDON, SPRITES_ADDON, THIRD, Pc, creator, qapp_core,
)

pytestmark = pytest.mark.usefixtures("qapp_core")
ONE, TWO, THREE, MANY = (letter * 32 for letter in "abcd")


def own(name: str, colour: tuple[int, int, int]) -> SpriteSource:
    return SpriteSource(kit.png(100, 200, colour), Origin(name, "", f"C:/{name}"))


def card(number: str, version: int, title: str = "Pack", *, collection: bool = False) -> Card:
    return Card(number, title, "Vildox", version, 100, collection=collection)


# --------------------------------------------------------------------------- ce qui change, et ce qui reste


def owners(pc: Pc) -> dict[str, str]:
    """{ce qui est remplacé: d'où cela vient}."""
    from shinri_addon_manager.core.overrides import resource_changes

    found = {c.slot.key: c.origin.label for r in active_replacements(pc.steam.addons) for c in r.sprites if not c.follows}
    found |= {path: change.origin.label for path, change in resource_changes(pc.steam.addons).items()}
    return found | {MODEL: r.model for r in active_replacements(pc.steam.addons) if r.layer.value == "modele" or r.model}


def test_only_what_is_left_of_the_pack_is_updated(creator, tmp_path):
    pack = Pack("Yuma complet", "Vildox")
    first = creator.export("v1.shinripack", pack=pack)
    friend = Pc(tmp_path / "ami")
    friend.resource(kit.TICK, kit.sound(0.4), Origin("mon horloge.wav", "", "C:/mon horloge.wav"))
    opened, engine = open_pack(first), friend.engine()
    engine.apply(opened, [i for i in opened.pack.items if i.path != kit.HUD], published=ONE, version=1)  # l'icône : décochée
    friend.sprites({FIRST: own("bleu.png", (0, 0, 250))})  # changée depuis
    sprites = next(r.folder for r in active_replacements(friend.steam.addons) if r.sprites)
    ReserveEngine(friend.steam.addons, friend.engine().reserve).disable([Target((sprites,), slots=(SECOND,))])  # désactivée
    friend.run(restore_resources_job(friend.shop, [kit.VOICE]))  # retirée

    creator.sprites({FIRST: own("a.png", (9, 9, 9)), SECOND: own("b.png", (9, 9, 9)), THIRD: own("neuf.png", (200, 9, 9))})
    for path, label in ((kit.MUSIC, "theme 2.wav"), (kit.VOICE, "voix 2.wav"), (kit.TICK, "horloge.wav"), (kit.CLICK, "clic.wav")):
        creator.resource(path, kit.sound(0.6, kind="WAV"), Origin(label, "", f"C:/{label}"))
    second = creator.export("v2.shinripack", pack=pack, only=lambda e: e.key[3] != ARGUE.key)  # l'auteur a retiré une image

    workshop = kit.snapshot(friend.steam.workshop)
    engine, opened = friend.engine(), open_pack(second)
    installed = friend.packs.get(pack.id)
    review = engine.review(opened)
    assert {i.item.slot or i.item.path for i in review.items if i.refused} == {FIRST.key, SECOND.key, kit.VOICE, kit.HUD}
    found = engine.renewal(review, installed)
    assert not found.blocked
    assert sorted(i.slot or i.path or i.kind for i in found.items) == sorted([MODEL, THIRD.key, kit.MUSIC, kit.CLICK])
    engine.apply(opened, found.items, published=ONE, version=2, renewing=True)

    now = owners(friend)
    assert now[FIRST.key] == "bleu.png" and now[THIRD.key] == "neuf.png" and now[kit.MUSIC] == "theme 2.wav" and now[kit.CLICK] == "clic.wav"
    assert now[kit.TICK] == "mon horloge.wav" and not {SECOND.key, ARGUE.key, kit.VOICE, kit.HUD} & set(now)
    (asleep,) = friend.engine().reserve.all()  # toujours désactivée, et toujours là
    assert [c.slot for c in asleep.sprites.sprites if not c.follows] == [SECOND]
    after = friend.packs.get(pack.id)
    assert (after.version, after.published) == (2, ONE) and len(after.offered) == len(friend.engine().offered(opened.pack))
    assert kit.snapshot(friend.steam.workshop) == workshop
    again = friend.engine()
    assert {i.slot or i.path or i.kind for i in again.renewal(again.review(opened), after).items} == {MODEL, THIRD.key, kit.MUSIC, kit.CLICK}


def test_a_new_version_that_needs_a_missing_addon_waits(creator, tmp_path):
    """Plutôt garder l'ancienne version entière qu'en perdre un morceau."""
    pack = Pack("Voix", "Vildox")
    creator.resource(kit.VOICE, kit.sound(0.5, kind="WAV"), Origin("voix.wav", "", "C:/voix.wav"))
    first = creator.export("v1.shinripack", pack=pack, only=lambda e: e.key[3] in (kit.VOICE, kit.MUSIC))
    content = creator.engine()._opener(SOUND_ADDON).content
    creator.resource(kit.VOICE, (content, "sound/x/bonjour.mp3"), Origin("Voix", SOUND_ADDON, "sound/x/bonjour.mp3"))
    second = creator.export("v2.shinripack", pack=pack, only=lambda e: e.key[3] in (kit.VOICE, kit.MUSIC))
    friend = Pc(tmp_path / "ami", (SPRITES_ADDON,))
    friend.install(first)
    engine = friend.engine()
    found = engine.renewal(engine.review(open_pack(second)), friend.packs.get(pack.id))
    assert [d.id for one in found.blocked for d in one.missing] == [SOUND_ADDON]


def test_a_pack_installed_before_this_version(creator, tmp_path):
    """On ne sait pas ce que le joueur avait décoché : ce qui est désactivé le reste, le reste est pris là où le jeu est d'origine."""
    pack = Pack("Yuma", "Vildox")
    path = creator.export(pack=pack, only=lambda e: e.key[0] == SPRITE)
    friend = Pc(tmp_path / "ami")
    friend.install(path)
    installed = friend.packs.get(pack.id)
    installed.offered = []
    friend.packs._save(installed)
    sprites = next(r.folder for r in active_replacements(friend.steam.addons) if r.sprites)
    ReserveEngine(friend.steam.addons, friend.engine().reserve).disable([Target((sprites,), slots=(SECOND,))])
    engine = friend.engine()
    found = engine.renewal(engine.review(open_pack(path)), friend.packs.get(pack.id))
    assert sorted(i.slot for i in found.items) == sorted([FIRST.key, ARGUE.key])


# --------------------------------------------------------------------------- ce qu'on propose


def test_what_is_proposed():
    mine = [
        InstalledPack("1", "Un", published=ONE, version=1, collection=MANY, collection_title="Tous", siblings=[ONE, TWO]),
        InstalledPack("2", "Fichier d'un ami"), InstalledPack("3", "Trois", published=THREE, version=4),
    ]
    cards = {ONE: card(ONE, 2, "Un"), TWO: card(TWO, 1), THREE: card(THREE, 4), MANY: card(MANY, 3, "Tous", collection=True)}
    latest = Latest("https://x", cards, {MANY: (ONE, TWO)})
    (one,) = pending(mine, latest)
    assert one.pack is mine[0] and one.what == "Version 1 → version 2"  # le deuxième de la collection avait été refusé
    assert headline([one]) == "1 pack installé a une nouvelle version : « Un »."
    assert not pending(mine, latest, [one.mark])
    extra = "e" * 32
    latest.members[MANY], latest.cards[extra] = (ONE, TWO, extra), card(extra, 1, "Neuf")
    one, new = pending(mine, latest)
    assert new.pack is None and new.collection == (MANY, "Tous") and new.what == "Nouveau dans la collection « Tous »"
    assert headline([one, new]) == "1 pack installé a une nouvelle version : « Un ». 1 pack a été ajouté à une collection installée : « Neuf »."
    mine[0].siblings = []
    assert not newcomers(mine, latest.members)  # installée par une ancienne version : on ne sait pas encore ce qu'elle contenait


def test_damaged_state_is_read(tmp_path):
    assert InstalledPack.load({"id": "1", "title": "t", "offered": "abc", "siblings": [1, "x"]}).siblings == ["x"]
    assert InstalledPack.load({"id": "1", "title": "t", "offered": "abc"}).offered == []


def test_old_downloads_are_forgotten(tmp_path):
    folder = tmp_path.joinpath(*DOWNLOADS)
    folder.mkdir(parents=True)
    for name, days in (("vieux.shinripack", 9), ("coupe.partiel", 9), ("recent.shinripack", 1), ("autre.txt", 90)):
        path = folder / name
        path.write_bytes(b"x")
        os.utime(path, (time.time() - days * 86400,) * 2)
    forget_downloads(tmp_path)
    assert sorted(path.name for path in folder.iterdir()) == ["autre.txt", "recent.shinripack"]
    forget_downloads(tmp_path / "absent")


# --------------------------------------------------------------------------- dans la fenêtre


def put_online(server: FakeCommunity, path: Path, number: str, *, title: str = "") -> None:  # noqa: F811
    """Publie ce fichier, comme le ferait son auteur depuis son PC."""
    opened, data = open_pack(path), path.read_bytes()
    sheet = described(opened.pack, len(data), sha256(data).hexdigest(), 0) | {"id": number}
    version = server.packs.get(number, {"version": 0})["version"] + 1
    for part in range(sheet["parts"]):
        server.files[number, "parties", version, part + 1] = data[part * PART : (part + 1) * PART]
    server.packs[number] = {"type": "pack", "members": []} | sheet | {
        "who": "auteur", "version": version, "state": "visible", "downloads": 0, "updated_at": server.date, "created_at": server.date,
    } | ({"title": title} if title else {})


class Author:
    """Un autre joueur, qui publie des packs d'un ou deux sons ou images."""

    def __init__(self, base: Path, server: FakeCommunity) -> None:  # noqa: F811
        self.pc, self.server, self.packs = Pc(base, ()), server, {}

    def publish(self, number: str, title: str, **colours: str) -> None:
        for name, colour in colours.items():
            path = {"panneau": kit.PANEL, "icone": kit.HUD}[name]
            self.pc.resource(path, kit.plate(80, 80, colour), Origin(f"{colour}.png", "", f"C:/{colour}.png"))
        pack = self.packs.setdefault(number, Pack(title, "Zed"))
        wanted = {{"panneau": kit.PANEL, "icone": kit.HUD}[name] for name in colours}
        path = self.pc.export(f"{number[:4]}.shinripack", pack=pack, only=lambda e: e.key[3] in wanted)
        put_online(self.server, path, number)


@pytest.fixture
def author(tmp_path, server) -> Author:  # noqa: F811
    return Author(tmp_path / "auteur", server)


def install(screen, number: str, accept=lambda _dialog: True) -> None:  # noqa: ANN001, F811
    """Le joueur installe ce pack depuis sa fiche."""
    tab = screen.window.community_tab
    screen.window.tabs.setCurrentWidget(tab)
    screen.settle()
    screen.answers = [choose("installer"), accept]
    tab.open(number)
    screen.settle()
    assert not screen.answers


def labels(screen) -> dict[str, str]:  # noqa: ANN001, F811
    return {path: change.origin.label for path, change in screen.active.items()}


def reopen(screen) -> PackUpdates:  # noqa: ANN001, F811
    """Comme à l'ouverture du logiciel."""
    screen.window._after_detection()
    screen.settle()
    return screen.window.pack_updates


@pytest.mark.gui
@pytest.mark.parametrize("old_server", [False, True])
def test_told_at_opening_then_updated_in_one_click(screen, server, author, old_server):  # noqa: F811
    server.before_versions = old_server
    author.publish(ONE, "Procès rouge", panneau="#ff0000")
    author.publish(TWO, "Icônes", icone="#00ff00")
    install(screen, ONE)
    install(screen, TWO)
    updates = reopen(screen)
    assert updates.isHidden() or updates.banner.isHidden()  # tout est à jour : rien à dire
    author.publish(ONE, "Procès rouge", panneau="#aa0000")
    author.publish(TWO, "Icônes", icone="#00aa00")
    installs = list(server.installs)
    reopen(screen)
    assert updates.banner.isVisible() and "2 packs installés ont une nouvelle version : " in updates.banner.label.text()
    assert updates.banner.action.text() == "Tout mettre à jour" and updates.banner.action.toolTip() and updates.automatic.isVisible()
    assert labels(screen) == {kit.PANEL: "#ff0000.png", kit.HUD: "#00ff00.png"}  # prévenu, mais rien n'a encore bougé
    updates.banner.action.click()
    screen.settle()
    assert labels(screen) == {kit.PANEL: "#aa0000.png", kit.HUD: "#00aa00.png"}
    assert "Mis à jour : " in updates.banner.label.text() and not updates.automatic.isVisible()
    assert {p.version for p in PackStore(screen.window.ctx.data_dir).installed()} == {2} and server.installs == installs
    assert {c.badge.text() for c in screen.window.community_tab.cards.values()} == {"● Installé"}
    updates.banner.dismiss.click()
    assert not reopen(screen).banner.isVisible()


@pytest.mark.gui
def test_later_ignored_or_automatic(screen, server, author, monkeypatch):  # noqa: F811
    author.publish(ONE, "Procès rouge", panneau="#ff0000")
    install(screen, ONE)
    author.publish(ONE, "Procès rouge", panneau="#aa0000")
    updates = reopen(screen)
    updates.banner.dismiss.click()
    screen.window.ctx.replacementsChanged.emit()
    assert not updates.banner.isVisible() and reopen(screen).banner.isVisible()  # « Plus tard » : jusqu'à la prochaine ouverture

    def ignore(dialog: UpdatesDialog) -> bool:
        assert [one.what for one in dialog.updates] == ["Version 1 → version 2"] and dialog.all.isEnabled()
        dialog.buttons[ONE][1].click()
        screen.qapp.processEvents()
        assert not dialog.updates and not dialog.all.isEnabled()
        return False

    monkeypatch.setattr(PackUpdates, "_run_dialog", lambda _self, dialog: screen._dialog(dialog))
    screen.answers = [ignore]
    updates.details.click()
    assert not updates.banner.isVisible() and not reopen(screen).banner.isVisible()
    author.publish(ONE, "Procès rouge", panneau="#bb0000")
    assert reopen(screen).banner.isVisible()  # la suivante est proposée
    screen.answers = [lambda dialog: dialog.buttons[ONE][0].click() or True, lambda sheet: sheet.buttons["installer"].text() == "Autre"]
    updates.details.click()  # « Voir la fiche »
    screen.settle()
    assert not screen.answers and screen.window.tabs.currentWidget() is screen.window.community_tab
    updates.automatic.click()
    assert screen.window.ctx.settings.packs_auto and labels(screen) == {kit.PANEL: "#ff0000.png"}
    reopen(screen)
    assert labels(screen) == {kit.PANEL: "#bb0000.png"} and "Mis à jour : « Procès rouge »" in updates.banner.label.text()
    settings = screen.window.settings_tab
    screen.window.tabs.setCurrentWidget(settings)
    assert settings.chk_packs_auto.isChecked()
    settings.chk_packs.click()
    server.calls.clear()
    author.publish(ONE, "Procès rouge", panneau="#cc0000")
    reopen(screen)
    assert not settings.chk_packs_auto.isEnabled() and not server.calls and labels(screen) == {kit.PANEL: "#bb0000.png"}


@pytest.mark.gui
def test_a_pack_added_to_a_collection(screen, server, author):  # noqa: F811
    author.publish(ONE, "Procès rouge", panneau="#ff0000")
    author.publish(TWO, "Icônes", icone="#00ff00")
    server.packs[MANY] = server.packs[ONE] | {
        "id": MANY, "type": "collection", "title": "Tout en rouge", "members": [ONE], "size": 0, "parts": 0, "sha256": "", "items": [], "version": 1,
    }
    install(screen, MANY)
    assert labels(screen) == {kit.PANEL: "#ff0000.png"}
    server.packs[MANY] |= {"members": [ONE, TWO], "version": 2}
    updates = reopen(screen)
    assert "1 pack a été ajouté à une collection installée : « Icônes »" in updates.banner.label.text()
    updates.banner.action.click()
    screen.settle()
    assert labels(screen) == {kit.PANEL: "#ff0000.png", kit.HUD: "#00ff00.png"}
    store = PackStore(screen.window.ctx.data_dir)
    assert {p.collection_title for p in store.installed()} == {"Tout en rouge"}
    updates.banner.dismiss.click()
    screen.window.community_tab.packs.remove([next(p.id for p in store.installed() if p.published == TWO)], "Icônes")
    screen.settle()
    assert labels(screen) == {kit.PANEL: "#ff0000.png"} and not reopen(screen).banner.isVisible()  # il n'en veut pas : il ne revient pas


@pytest.mark.gui
def test_a_failure_is_explained_and_changes_nothing(screen, server, author):  # noqa: F811
    author.publish(ONE, "Procès rouge", panneau="#ff0000")
    author.publish(TWO, "Icônes", icone="#00ff00")
    install(screen, ONE)
    install(screen, TWO)
    author.publish(ONE, "Procès rouge", panneau="#aa0000")
    author.publish(TWO, "Icônes", icone="#00aa00")
    key = (ONE, "parties", 2, 1)
    server.files[key] = server.files[key][:-1] + b"?"
    updates = reopen(screen)
    updates.banner.action.click()
    screen.settle()
    text = updates.banner.label.text()
    assert "Mis à jour : « Icônes »" in text and "« Procès rouge » garde sa version actuelle : Le pack téléchargé est abîmé" in text
    assert labels(screen) == {kit.PANEL: "#ff0000.png", kit.HUD: "#00aa00.png"} and updates.banner.action.text() == "Voir la fiche"
    server.offline = True
    assert reopen(screen).banner.label.text() == text  # hors connexion : rien à signaler


@pytest.mark.gui
def test_looked_at_twice_downloaded_once(screen, server, author):  # noqa: F811
    author.publish(ONE, "Procès rouge", panneau="#ff0000")
    tab = screen.window.community_tab
    screen.window.tabs.setCurrentWidget(tab)
    screen.settle()
    screen.answers = [lambda dialog: dialog.look.click() or True, lambda _dialog: False]
    tab.open(ONE)
    screen.settle()
    assert not screen.active
    install(screen, ONE)
    assert labels(screen) == {kit.PANEL: "#ff0000.png"} and server.calls.count(f"GET packs/{ONE}/parties/1") == 1


@pytest.mark.gui
def test_refused_before_is_not_ticked(screen, server, author):  # noqa: F811
    """Mise à jour depuis la fiche : ce que le joueur avait décoché la première fois ne revient pas coché."""
    author.publish(ONE, "Tout", panneau="#ff0000", icone="#00ff00")

    def only_the_panel(dialog: ReviewDialog) -> bool:
        dialog.tree.check(lambda value: value[1].item.path == kit.PANEL)
        return True

    install(screen, ONE, only_the_panel)
    author.publish(ONE, "Tout", panneau="#aa0000", icone="#00aa00")

    def look(dialog: ReviewDialog) -> bool:
        assert [item.item.path for _one, item in dialog.tree.chosen] == [kit.PANEL]
        notes = [dialog.tree.topLevelItem(g).child(0).text(0) for g in range(dialog.tree.topLevelItemCount())]
        assert sum("vous ne l'aviez pas gardé" in note for note in notes) == 1
        return True

    install(screen, ONE, look)
    assert labels(screen) == {kit.PANEL: "#aa0000.png"}
