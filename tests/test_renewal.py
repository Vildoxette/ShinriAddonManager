"""« Son auteur l'a modifié depuis » : remarquer la nouvelle version d'un addon, la prendre sans perdre ses réglages, ou s'en passer."""

from __future__ import annotations

import os
from dataclasses import replace

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("soundfile")

from PySide6.QtWidgets import QPushButton  # noqa: E402

from shinri_addon_manager.core.accessories import Choice  # noqa: E402
from shinri_addon_manager.core.drawing import read_shape  # noqa: E402
from shinri_addon_manager.core.freshness import SourceCheck, signature  # noqa: E402
from shinri_addon_manager.core.images import read_image  # noqa: E402
from shinri_addon_manager.core.overrides import resource_changes  # noqa: E402
from shinri_addon_manager.core.placement import Tweak  # noqa: E402
from shinri_addon_manager.core.replacements import Layer, Origin, active_replacements  # noqa: E402
from shinri_addon_manager.core.reporter import CancelToken, Reporter  # noqa: E402
from shinri_addon_manager.core.reserve import Reserve, Trash  # noqa: E402
from shinri_addon_manager.core.resource_builder import ResourceOrder, ResourceSource  # noqa: E402
from shinri_addon_manager.core.sound_edit import Cut, SoundEdit  # noqa: E402
from shinri_addon_manager.core.sprite_builder import SpriteSource  # noqa: E402
from shinri_addon_manager.core.sprites import Slot  # noqa: E402
from shinri_addon_manager.core.content import GmaContent  # noqa: E402
from shinri_addon_manager.gui.replace_jobs import SpriteOrder, Workshop, apply_sprites_job  # noqa: E402
from shinri_addon_manager.gui.resource_jobs import apply_job  # noqa: E402
from shinri_addon_manager.gui.switch import BACK  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .gamekit import KOTOKO, KOTOKO_SPRITES, player_addon, png, yuma_addon  # noqa: E402
from .objects import BOARD, ISLAND, crate, island  # noqa: E402
from .test_gui import dialogs, pump, qapp, ready_window  # noqa: E402,F401
from .test_gui_replace import PACK, PAGE, SPRITE_PACK, YUMA, Player, dressed, player  # noqa: E402,F401

pytestmark = pytest.mark.gui
TETO = "models/player/pack/teto"


# --------------------------------------------------------------------------- remarquer


def test_only_what_the_author_touched_is_reported(steam):
    files = player_addon("Miku", "Teto")
    path = steam.add_gma(PACK, files, title="Pack Vocaloid")
    marks = {name: signature(GmaContent(path), f"models/player/pack/{name}.mdl") for name in ("miku", "teto")}
    assert all(marks.values()) and marks["miku"] != marks["teto"] and signature(GmaContent(path), "models/rien.mdl") == ""
    places = [(name, Origin("Pack Vocaloid", PACK, f"models/player/pack/{name}.mdl", mark=mark)) for name, mark in marks.items()]
    places.append(("sans empreinte", Origin("Pack Vocaloid", PACK, f"{TETO}.mdl")))  # mis en place par une version plus ancienne du logiciel
    places.append(("désabonné", Origin("Parti", "3800000999", "models/a.mdl", mark="12345678")))
    check = SourceCheck()
    assert check.changed([steam.workshop], places) == {}

    os.utime(path, (1, 1))  # Steam a revérifié ses fichiers : le même contenu n'est pas une nouvelle version
    assert check.changed([steam.workshop], places) == {}
    steam.add_gma(PACK, files | {f"{TETO}.vvd": files[f"{TETO}.vvd"] + b" plus fin"}, title="Pack Vocaloid")
    (version,) = check.changed([steam.workshop], places).values()
    assert set(check.changed([steam.workshop], places)) == {"teto"} and version.startswith(f"{PACK}|{TETO}.mdl|")
    steam.add_gma(PACK, files | {"materials/models/perso/corps.vtf": kit.make_vtf(4, 4, (0, 0, 255, 255))}, title="Pack Vocaloid")
    assert set(check.changed([steam.workshop], places)) == {"miku", "teto"}  # leur texture commune a changé
    path.write_bytes(path.read_bytes()[:200])  # Steam est en train de le télécharger
    assert check.changed([steam.workshop], places) == {}


# --------------------------------------------------------------------------- le parcours du joueur


class Fan(Player):
    """Joueur qui utilise l'addon de quelqu'un d'autre."""

    @property
    def home(self):  # noqa: ANN201
        return self.window.home_tab

    def notice(self) -> bool:
        """L'auteur vient de publier quelque chose : que dit l'accueil quand le joueur revient ?"""
        self.window.sources.refresh()
        self.settle()
        self.window.tabs.setCurrentWidget(self.home)
        self.settle()
        return self.home.newer.isVisible()

    def find(self, name: str) -> list[QPushButton]:
        self.show_replacements()
        return [b for b in self.done.findChildren(QPushButton) if b.isVisible() and b.objectName().startswith(f"{name}:")]

    def press(self, name: str) -> None:
        (button,) = self.find(name)
        button.click()
        self.settle()

    def back(self) -> None:
        assert self.done.banner.action.isVisible() and self.done.banner.action.text() == BACK
        self.done.banner.action.click()
        self.settle()

    def said(self) -> str:
        return self.done.banner.label.text() if self.done.banner.isVisible() else ""

    def run(self, job):  # noqa: ANN001, ANN201
        found = job(Reporter(), CancelToken())
        self.ctx.replacementsChanged.emit()
        self.settle()
        return found

    def worn(self):  # noqa: ANN201
        return next(r for r in active_replacements(self.steam.addons) if r.layer is Layer.MODEL)


@pytest.fixture
def fan(player) -> Fan:  # noqa: F811
    return Fan(player.app, player.window, player.steam)


def test_a_new_version_of_a_model(fan, web, monkeypatch):
    def skin() -> bytes:
        (file,) = (fan.steam.addons / fan.worn().folder).rglob("*_corps.vtf")
        return file.read_bytes()

    files = yuma_addon()
    fan.steam.add_gma(YUMA, files, title="Rain Code")
    web.add(YUMA, "Rain Code")
    fan.choose(KOTOKO)
    fan.analyze(fan.tab.model_panel, PAGE + YUMA)
    fan.apply(fan.tab.model_panel)
    fan.show_replacements()
    dressed(monkeypatch, {2: Choice(1, False), 3: Choice(0, True), 4: Choice(0, False)}, [])
    fan.button(f"accessories:{KOTOKO}").click()
    fan.settle()
    first, texture = fan.worn(), "materials/models/perso/corps.vtf"
    assert first.origin.mark and not fan.notice() and not fan.find("renew")

    fresh = files | {texture: kit.make_vtf(4, 4, (0, 0, 255, 255))}
    fan.steam.add_gma(YUMA, fresh, title="Rain Code")
    assert fan.notice() and "1 modification a une nouvelle version" in fan.home.newer.text()
    fan.home.newer.click()
    fan.settle()
    assert fan.window.tabs.currentWidget() is fan.done
    fan.press("renew")
    second = fan.worn()
    assert second.origin.mark != first.origin.mark and dict(second.choices) == dict(first.choices)  # accessoires conservés
    assert skin() == fresh[texture]
    assert "Mis à jour : « Yuma" in fan.said() and "corbeille" in fan.said() and not fan.find("renew")
    assert not Reserve(fan.ctx.data_dir).all() and len(Trash(fan.ctx.data_dir).all()) == 1
    assert not fan.notice()

    fan.show_replacements()
    fan.steam.add_gma(YUMA, files | {texture: kit.make_vtf(4, 4, (0, 255, 0, 255))}, title="Rain Code")
    fan.window.sources.refresh()
    fan.settle()
    fan.press("renew")
    fan.back()  # la dernière ne plaît pas
    assert fan.worn().origin.mark == second.origin.mark and skin() == fresh[texture]
    assert not fan.notice() and not fan.find("renew")  # refusée : on n'en parle plus
    fan.steam.add_gma(YUMA, files | {texture: kit.make_vtf(4, 4, (9, 9, 9, 255))}, title="Rain Code")
    assert fan.notice() and fan.find("renew")  # la suivante, si


def test_my_version_is_fine(fan):
    fan.choose(KOTOKO)
    fan.analyze(fan.tab.model_panel, PAGE + PACK)
    fan.pick_model("Teto")
    fan.apply(fan.tab.model_panel)
    files, before = player_addon("Miku", "Teto"), kit.snapshot(fan.steam.addons)
    fan.steam.add_gma(PACK, files | {f"{TETO}.vvd": files[f"{TETO}.vvd"] + b" plus fin"}, title="Pack Vocaloid")
    assert fan.notice()
    fan.press("keep")
    assert "Vous gardez votre version" in fan.said() and not fan.find("renew") and not fan.notice()
    assert kit.snapshot(fan.steam.addons) == before


def test_a_model_the_author_removed(fan):
    """Une nouvelle version sans ce modèle n'est pas à prendre : ce qui est en place continue de servir."""
    fan.choose(KOTOKO)
    fan.analyze(fan.tab.model_panel, PAGE + PACK)
    fan.pick_model("Teto")
    fan.apply(fan.tab.model_panel)
    fan.steam.add_gma(PACK, player_addon("Miku"), title="Pack Vocaloid")
    assert not fan.notice() and not fan.find("renew")


def test_sprites_keep_their_framing(fan):
    """Taille et place choisies par le joueur : conservées, même si l'auteur a doublé la définition de ses images."""
    shop, catalog = Workshop.of(fan.ctx), fan.window.game.catalog
    character = catalog.character(KOTOKO)
    slots = {n: Slot("ct_sprite", n) for n in (1, 2, 3)}
    path = fan.steam.workshop / SPRITE_PACK / f"{SPRITE_PACK}.gma"
    names = {n: f"{KOTOKO_SPRITES}/ct_sprite_{n}.png" for n in slots}
    choices = {slots[n]: SpriteSource((GmaContent(path), names[n]), Origin("Kotoko sprites", SPRITE_PACK, names[n])) for n in slots}
    fan.run(apply_sprites_job(shop, SpriteOrder(character, character.base, choices)))
    (one,) = active_replacements(fan.steam.addons)
    chosen = {c.slot: replace(c.framing, tweak=Tweak(1.25, 3.0, -2.0)) for c in one.sprites if c.framing is not None}
    fan.run(apply_sprites_job(shop, SpriteOrder(character, character.base, choices, framings=chosen)))
    before = {c.slot: c for c in active_replacements(fan.steam.addons)[0].sprites}
    assert before[slots[1]].framing.tweak == Tweak(1.25, 3.0, -2.0) and not fan.notice()

    fan.steam.add_gma(SPRITE_PACK, {
        names[1]: png(60, 120, (200, 0, 0)), names[2]: png(120, 240, (0, 0, 200)), names[3]: png(60, 120, (0, 120, 0)),
    }, title="Kotoko sprites")
    assert fan.notice()
    fan.press("renew")
    after = {c.slot: c for c in active_replacements(fan.steam.addons)[0].sprites}
    assert after.keys() == before.keys() and "Sprites de Kotoko Utsugi" in fan.said()
    assert after[slots[1]].framing == before[slots[1]].framing  # mêmes dimensions : au point près
    zooms = [found[slots[2]].framing for found in (before, after)]
    assert zooms[1].tweak == zooms[0].tweak and zooms[1].auto.zoom == pytest.approx(zooms[0].auto.zoom / 2, rel=0.02)
    assert after[slots[3]] == before[slots[3]]  # celle-là n'avait pas changé
    folder = fan.steam.addons / active_replacements(fan.steam.addons)[0].folder
    shown = read_image((folder / after[slots[1]].path).read_bytes()) if after[slots[1]].path.endswith(".png") else None
    assert shown is None or shown.pixelColor(shown.width() // 2, shown.height() // 2).red() > 150


def test_a_sound_keeps_its_cut_and_volume(fan):
    kit.install_resources(fan.steam)
    fan.window.game.refresh()
    tab = fan.window.resources_tab
    fan.window.tabs.setCurrentWidget(tab)
    assert pump(fan.app, lambda: tab.index is not None and tab.index.source(kit.VOICE) is not None)
    path = fan.steam.add_gma("777", {"sound/autre/voix.mp3": kit.sound(0.9), "sound/autre/b.mp3": kit.sound(0.4)}, title="Voix")
    edit = SoundEdit((Cut(0.1, 0.5),), fade_in=0.05, volume=2.0)
    source = ResourceSource((GmaContent(path), "sound/autre/voix.mp3"), Origin("Voix", "777", "sound/autre/voix.mp3"))
    fan.run(apply_job(Workshop.of(fan.ctx), tab.index, [ResourceOrder(p, source, edit=edit) for p in (kit.VOICE, kit.VOICE_EN)]))
    before = resource_changes(fan.steam.addons)
    assert set(before) == {kit.VOICE, kit.VOICE_EN} and not fan.notice()
    fan.steam.add_gma("777", {"sound/autre/voix.mp3": kit.sound(0.7, pitch=330.0), "sound/autre/b.mp3": kit.sound(0.4)}, title="Voix")
    assert fan.notice() and "1 modification" in fan.home.newer.text()  # deux langues, une seule modification
    fan.press("renew")
    after = resource_changes(fan.steam.addons)
    assert all(after[p].edit == edit and after[p].origin.mark != before[p].origin.mark for p in before)
    assert all((fan.steam.addons / "!!ressource_sons" / p).read_bytes() for p in after) and not fan.notice()
    fan.show_replacements()


def test_an_object_keeps_its_size(fan):
    board, sofa = f"{BOARD}.mdl", "models/deco/canape"
    fan.steam.add_gma(ISLAND, island(), title="Content 4 @ ST")
    fan.window.game.refresh()
    tab = fan.window.resources_tab
    fan.window.tabs.setCurrentWidget(tab)
    assert pump(fan.app, lambda: tab.index is not None and tab.index.source(board) is not None)
    path = fan.steam.add_gma("778", crate(sofa, (4, 200, 100), checksum=501), title="Déco")
    source = ResourceSource((GmaContent(path), f"{sofa}.mdl"), Origin("Déco", "778", f"{sofa}.mdl"))
    fan.run(apply_job(Workshop.of(fan.ctx), tab.index, [ResourceOrder(board, source, size=1.5)]))
    path = fan.steam.add_gma("778", crate(sofa, (4, 300, 150), checksum=502), title="Déco")
    os.utime(path, (path.stat().st_mtime + 60,) * 2)  # une minute plus tard : c'est à sa date que l'on voit un fichier de même taille changer
    assert fan.notice()
    fan.press("renew")
    change = resource_changes(fan.steam.addons)[board]
    assert change.size == 1.5 and "Tableau blanc" in fan.said() and not fan.notice()
    folder = fan.steam.addons / "!!ressource_objets"
    shape = read_shape(*((folder / f"{BOARD}{suffix}").read_bytes() for suffix in (".mdl", ".vvd", ".dx90.vtx")))
    assert max(shape.size) == pytest.approx(90, abs=0.01)  # le tableau mesure 60, l'objet le dépasse toujours de moitié


def test_an_addon_steam_is_still_downloading(fan, monkeypatch):
    """La nouvelle version n'est pas lisible au moment du clic : rien ne change, et on le dit."""
    fan.choose(KOTOKO)
    fan.analyze(fan.tab.model_panel, PAGE + PACK)
    fan.pick_model("Teto")
    fan.apply(fan.tab.model_panel)
    files = player_addon("Miku", "Teto")
    path = fan.steam.add_gma(PACK, files | {f"{TETO}.vvd": files[f"{TETO}.vvd"] + b" plus fin"}, title="Pack Vocaloid")
    assert fan.notice() and fan.find("renew")
    before = kit.snapshot(fan.steam.addons)
    path.write_bytes(path.read_bytes()[:300])
    fan.press("renew")
    assert "Pas mis à jour, rien n'a changé" in fan.said() and kit.snapshot(fan.steam.addons) == before
    assert not Trash(fan.ctx.data_dir).all()
