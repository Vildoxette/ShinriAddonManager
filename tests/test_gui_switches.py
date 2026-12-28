"""Interrupteurs, clic par clic : retirer du jeu, garder, remettre, passer d'une version à l'autre."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("soundfile")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QLabel, QPushButton  # noqa: E402

from shinri_addon_manager.constants import PARKED_DIR_NAME  # noqa: E402
from shinri_addon_manager.core import folder_swap, pipeline as pipeline_module  # noqa: E402
from shinri_addon_manager.core.overrides import resource_changes  # noqa: E402
from shinri_addon_manager.core.replacements import Layer, active_replacements  # noqa: E402
from shinri_addon_manager.core.reserve import Reserve  # noqa: E402
from shinri_addon_manager.core.resources import kind_of  # noqa: E402
from shinri_addon_manager.core.sprites import Slot  # noqa: E402
from shinri_addon_manager.gui.addons_tab import COL_FOLDER, COL_PRIORITY, COL_STATUS, COL_SWITCH  # noqa: E402
from shinri_addon_manager.gui.context import AppContext  # noqa: E402
from shinri_addon_manager.gui.main_window import MainWindow  # noqa: E402
from shinri_addon_manager.gui.replace_tab import MODEL, SPRITES  # noqa: E402
from shinri_addon_manager.gui.sound_view import RIGHT  # noqa: E402
from shinri_addon_manager.gui.replacements_tab import SpriteTile  # noqa: E402
from shinri_addon_manager.gui.switch import MAX_OFF, Switch, SwitchCard  # noqa: E402
from shinri_addon_manager.gui.trash import TrashDialog  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .gamekit import KOTOKO, NAGISA, snapshot  # noqa: E402
from .test_gui import dialogs, install_via_ui, pump, qapp, ready_window  # noqa: E402,F401
from .test_gui_replace import PACK, PAGE, SPRITE_PACK, Player, player  # noqa: E402,F401

pytestmark = pytest.mark.gui


def shown(inside, name: str = "") -> list[Switch]:  # noqa: ANN001
    """Interrupteurs visibles : ceux d'avant la mise à jour de la page attendent d'être effacés par Qt."""
    return [s for s in inside.findChildren(Switch, *([name] if name else [])) if s.isVisible()]


def contents(root) -> dict:  # noqa: ANN001
    """Fichiers au bit près ; descriptions relues, car 12 et 12.0 s'écrivent différemment."""
    return {name: json.loads(data) if name.endswith(".json") else data for name, data in snapshot(root).items()}


class Owner(Player):
    """Joueur qui a déjà remplacé Kotoko, et une musique."""

    def settle(self) -> None:
        super().settle()
        for _ in range(3):
            self.app.processEvents()

    def model_is(self) -> list[str]:
        return [r.model for r in active_replacements(self.steam.addons) if r.layer is Layer.MODEL]

    def place(self, name: str) -> None:
        self.tab.segments.select(MODEL)
        if not self.model.table.rowCount():
            self.analyze(self.model, PAGE + PACK)
        self.pick_model(name)
        self.apply(self.model)

    def switch(self, name: str, inside=None) -> Switch:  # noqa: ANN001
        (found,) = shown(inside or self.done, name)
        return found

    def flip(self, switch: Switch) -> None:
        switch.click()
        self.settle()

    def rows(self, card: SwitchCard) -> list[tuple[str, bool]]:
        return [(row.title, row.on) for row in card.rows]

    def texts(self, widget) -> str:  # noqa: ANN001
        return " ".join(label.text() for label in widget.findChildren(QLabel))

    @property
    def saved(self) -> list[str]:
        return [saved.name for saved in Reserve(self.ctx.data_dir).all()]


@pytest.fixture
def owner(player) -> Owner:  # noqa: F811
    kit.install_resources(player.steam)
    player.__class__ = Owner
    player.choose(KOTOKO)
    player.place("Teto")
    player.tab.segments.select(SPRITES)
    player.import_pack(PAGE + SPRITE_PACK)
    player.apply(player.sprites)
    tab = player.window.resources_tab
    player.window.tabs.setCurrentWidget(tab)
    assert pump(player.app, lambda: tab.index is not None)
    song = player.steam.root.parent / "chanson.mp3"
    song.write_bytes(kit.sound(1.4))
    tab.open(kit.MUSIC)
    player.settle()
    tab.add_file(song)
    player.settle()
    tab.recap.button.click()
    player.settle()
    player.show_replacements()
    return player


# --------------------------------------------------------------------------- « Mes modifications »


def test_each_modification_has_its_switch(owner):
    before, page = snapshot(owner.steam.addons), owner.done
    assert page.counts.text() == "3 modifications actives" and page.btn_all_off.isVisible() and not page.btn_all_on.isVisible()
    folders = [r.folder for r in active_replacements(owner.steam.addons)]
    for name in (*folders, kit.MUSIC):
        switch = owner.switch(f"off:{name}")
        assert switch.isChecked() and "Il restera enregistré" in switch.toolTip()
        owner.flip(switch)
        assert "Désactivé : " in page.banner.label.text() and "relancez-le" in page.banner.label.text()
        assert page.counts.text() == "2 modifications actives · 1 désactivée" and page.btn_all_on.isVisible()
        (saved,) = page.saved
        assert "désactivé le" in owner.texts(page) and snapshot(owner.steam.addons) != before
        back = owner.switch(f"on:{saved.id}")
        assert not back.isChecked()
        owner.flip(back)
        assert snapshot(owner.steam.addons) == before and not page.saved and "Réactivé : " in page.banner.label.text()


def top_of(widget, area) -> int:  # noqa: ANN001
    """Hauteur de cet élément dans la partie visible de la liste."""
    return widget.mapTo(area.viewport(), QPoint(0, 0)).y()


def rows_of(card) -> list[str]:  # noqa: ANN001
    """Ce que règle chaque interrupteur d'une carte, de haut en bas."""
    found = sorted(shown(card), key=lambda s: s.mapTo(card, QPoint(0, 0)).y())
    return ["sprites" if "prites" in s.accessibleName() else s.accessibleName().partition(" (")[0] for s in found]


def test_a_row_keeps_its_place_when_switched_off(owner):
    page = owner.done
    assert rows_of(page.cards[KOTOKO]) == ["Teto", "sprites"]
    owner.flip(shown(page.cards[KOTOKO])[0])
    assert rows_of(page.cards[KOTOKO]) == ["Teto", "sprites"] and [s.isChecked() for s in shown(page.cards[KOTOKO])] == [False, True]
    owner.flip(owner.switch(f"on:{page.saved[0].id}"))
    assert rows_of(page.cards[KOTOKO]) == ["Teto", "sprites"] and all(s.isChecked() for s in shown(page.cards[KOTOKO]))


def test_sounds_keep_their_order_when_switched_off(owner):
    song = owner.steam.root.parent / "autre.mp3"
    song.write_bytes(kit.sound(0.4))
    tab = owner.window.resources_tab
    owner.window.tabs.setCurrentWidget(tab)
    for path in (kit.STEP, kit.CLICK):
        tab.open(path)
        owner.settle()
        tab.add_file(song)
        owner.settle()
    tab.recap.button.click()
    owner.settle()
    owner.show_replacements()
    page = owner.done
    kind = kind_of(kit.STEP).value
    order = [s.accessibleName() for s in sorted(shown(page.cards[kind]), key=lambda s: top_of(s, page.area))]
    assert len(order) == 2
    for name in order:
        owner.flip(next(s for s in shown(page.cards[kind]) if s.accessibleName().startswith(name)))
        now = [s.accessibleName() for s in sorted(shown(page.cards[kind]), key=lambda s: top_of(s, page.area))]
        assert [a.startswith(b) for a, b in zip(now, order)] == [True, True]
    assert not any(s.isChecked() for s in shown(page.cards[kind]))


def test_what_was_just_switched_stays_in_sight(owner):
    page = owner.done
    owner.window.resize(1000, 640)
    owner.settle()
    bar = page.area.verticalScrollBar()
    bar.setValue(bar.maximum())
    assert bar.value() > 40
    for _ in range(2):  # désactivé, puis réactivé, sans bouger la souris
        switch = next(s for s in shown(page.cards["musiques"]))
        seen, on = switch.mapTo(page, QPoint(0, 0)).y(), switch.isChecked()
        assert 0 <= top_of(switch, page.area) < page.area.viewport().height()
        owner.flip(switch)
        after = next(s for s in shown(page.cards["musiques"]))
        assert after.isChecked() is not on and 0 <= top_of(after, page.area) < page.area.viewport().height()
        assert abs(after.mapTo(page, QPoint(0, 0)).y() - seen) <= 24, "il a bougé sous la souris"
    place = bar.value()
    page.refresh()
    owner.settle()
    assert abs(bar.value() - place) <= 70  # le message a disparu, mais la liste n'est pas revenue en haut


def test_everything_in_one_click_even_after_a_restart(owner):
    before, page = snapshot(owner.steam.addons), owner.done
    page.btn_all_off.click()
    owner.settle()
    assert snapshot(owner.steam.addons) == {} and page.counts.text() == "Aucune modification active · 3 désactivées"
    assert not page.btn_all_off.isVisible() and not page.btn_export.isEnabled() and set(page.cards) == {KOTOKO, "musiques"}
    assert "Apparence d'origine" in owner.texts(page.cards[KOTOKO])
    assert all(view.picture is not None for view in page._tiles.values()) and page._tiles  # on reconnaît les sprites désactivés

    window = MainWindow(AppContext(owner.ctx.settings_store, owner.ctx.store))
    window.show()
    again = Owner(owner.app, window, owner.steam)
    again.show_replacements()
    assert again.done.counts.text() == "Aucune modification active · 3 désactivées"
    again.done.btn_all_on.click()
    again.settle()
    assert snapshot(owner.steam.addons) == before and again.done.counts.text() == "3 modifications actives"
    window.close()


def back(owner) -> None:  # noqa: ANN001
    """« Revenir en arrière », dans le bandeau."""
    button = owner.done.banner.action
    assert button.isVisible() and button.text() == "Revenir en arrière" and "avant ce clic" in button.toolTip()
    button.click()
    owner.settle()


def test_deleted_changes_go_to_the_trash(owner):
    page = owner.done
    assert not page.btn_trash.isVisible()
    page.btn_all_off.click()
    owner.settle()
    before = contents(owner.ctx.data_dir / "reserve")
    one = page.saved[0]
    page.findChild(QPushButton, f"forget:{one.id}").click()
    owner.settle()
    assert len(owner.saved) == 2 and one.name in page.banner.label.text() and page.counts.text().endswith("2 désactivées")
    assert page.btn_trash.isVisible() and page.btn_trash.text() == "Corbeille (1)"
    back(owner)  # même place dans la liste, même date
    assert contents(owner.ctx.data_dir / "reserve") == before and page.saved[0].id == one.id and not page.btn_trash.isVisible()
    assert page.btn_forget.isVisible()
    page.btn_forget.click()
    owner.settle()
    assert not owner.saved and "3 modifications désactivées sont dans la corbeille" in page.banner.label.text()
    assert not page.all_bar.isVisible() and not list((owner.ctx.data_dir / "reserve").iterdir())
    back(owner)
    assert contents(owner.ctx.data_dir / "reserve") == before


def test_every_restoration_can_be_undone(owner):
    """Un clic de trop sur « Restaurer… » ne coûte rien : le bandeau remet tout, au bit près."""
    before, page = contents(owner.steam.addons), owner.done
    for name in ("restoreModel", "restoreSprites", f"restore:{kit.MUSIC}"):
        page.findChild(QPushButton, name).click()
        owner.settle()
        assert contents(owner.steam.addons) != before and "original" in page.banner.label.text() or "origine" in page.banner.label.text()
        assert page.btn_trash.isVisible() and not owner.saved
        back(owner)
        assert contents(owner.steam.addons) == before and "Réactivé" in page.banner.label.text() and not page.btn_trash.isVisible()
    first = Slot("ct_sprite", 1)
    tile = next(t for t in page.findChildren(SpriteTile) if t.view.isVisible() and page._tiles.get(next(k for k in page._tiles if k[1] == first)) is t.view)
    tile.restore.click()
    owner.settle()
    (sprites,) = [r for r in active_replacements(owner.steam.addons) if r.layer is Layer.SPRITES]
    assert first not in {c.slot for c in sprites.sprites}
    back(owner)
    assert contents(owner.steam.addons) == before


def test_the_trash_gives_back_a_disabled_change(owner, monkeypatch):
    page, seen = owner.done, []
    page.findChild(QPushButton, "restoreModel").click()
    owner.settle()
    page.findChild(QPushButton, f"restore:{kit.MUSIC}").click()
    owner.settle()
    assert page.btn_trash.text() == "Corbeille (2)"

    def look(dialog) -> int:  # noqa: ANN001
        dialog.show()
        owner.settle()
        seen.append(owner.texts(dialog))
        teto = next(saved for saved in dialog.found if saved.models)
        dialog.findChild(QPushButton, f"take:{teto.id}").click()
        owner.settle()
        seen.append(dialog.banner.label.text())
        monkeypatch.setattr(TrashDialog, "_confirm", lambda _self: bool(seen.append("confirmer")) or len(seen) > 3)
        dialog.btn_empty.click()  # « Annuler »
        owner.settle()
        assert len(dialog.found) == 1
        dialog.btn_empty.click()
        owner.settle()
        assert not dialog.found and not dialog.btn_empty.isVisible()
        seen.append(owner.texts(dialog))
        dialog.close()
        return 0

    monkeypatch.setattr(TrashDialog, "exec", look)
    page.btn_trash.click()
    assert "Teto (Kotoko Utsugi)" in seen[0] and "Modèle 3D · « Pack Vocaloid » (Workshop)" in seen[0] and "Musiques" in seen[0]
    assert "de retour dans « Mes modifications », désactivé" in seen[1] and "La corbeille est vide" in seen[-1]
    assert owner.saved == ["Teto (Kotoko Utsugi)"] and not page.btn_trash.isVisible() and owner.model_is() == []
    owner.flip(owner.switch(f"on:{page.saved[0].id}"))
    assert owner.model_is() == ["Teto"]


def test_undo_from_the_other_pages(owner):
    before = contents(owner.steam.addons)
    owner.window.tabs.setCurrentWidget(owner.tab)
    owner.choose(KOTOKO)
    owner.tab.segments.select(SPRITES)
    owner.settle()
    first = Slot("ct_sprite", 1)
    owner.sprites.undo(first)
    owner.settle()
    assert first not in owner.sprites.sheet.active and owner.tab.banner.action.text() == "Revenir en arrière"
    owner.tab.banner.action.click()
    owner.settle()
    assert contents(owner.steam.addons) == before and first in owner.sprites.sheet.active
    tab = owner.window.resources_tab
    owner.window.tabs.setCurrentWidget(tab)
    tab.open(kit.MUSIC)
    owner.settle()
    tab.details.restore.click()
    owner.settle()
    assert kit.MUSIC not in tab.active and tab.banner.action.text() == "Revenir en arrière"
    tab.banner.action.click()
    owner.settle()
    assert kit.MUSIC in tab.active and contents(owner.steam.addons) == before


def test_locked_game_folder_gives_the_switch_back(owner, monkeypatch):
    before, page = snapshot(owner.steam.addons), owner.done
    with monkeypatch.context() as now:
        now.setattr(folder_swap, "rename_with_retry", lambda *_a: (_ for _ in ()).throw(PermissionError(13, "Accès refusé")))
        owner.flip(owner.switch(f"off:{kit.MUSIC}"))
    assert "rien n'a été changé" in page.banner.label.text() and snapshot(owner.steam.addons) == before
    assert owner.switch(f"off:{kit.MUSIC}").isChecked() and not owner.saved


def test_busy_software_gives_the_switch_back(owner):
    before = snapshot(owner.steam.addons)
    assert owner.ctx.begin_job()
    owner.done.switches.off()
    owner.ctx.end_job()
    owner.settle()
    assert snapshot(owner.steam.addons) == before and owner.switch(f"off:{kit.MUSIC}").isChecked()


def test_switch_from_the_keyboard(qapp):  # noqa: F811
    switch, seen = Switch(True, "Teto"), []
    switch.clicked.connect(lambda on: seen.append(on))
    switch.show()
    QTest.keyClick(switch, Qt.Key.Key_Return)
    QTest.keyClick(switch, Qt.Key.Key_Space)
    assert seen == [False, True] and switch.accessibleName() == "Teto" and switch.accessibleDescription() == switch.toolTip()


# --------------------------------------------------------------------------- pages d'un personnage


def test_two_models_for_the_same_character(owner):
    """Choisir un autre modèle garde le premier ; un clic suffit pour y revenir."""
    owner.window.tabs.setCurrentWidget(owner.tab)
    owner.choose(KOTOKO)
    card = owner.model.current
    assert owner.rows(card) == [("Teto", True)]
    owner.tab.segments.select(MODEL)
    owner.pick_model("Miku")
    assert "Ce réglage restera dans « Mes modifications », désactivé" in owner.model.recap.details.text()
    owner.apply(owner.model)
    assert owner.model_is() == ["Miku"] and owner.rows(card) == [("Miku", True), ("Teto", False)]
    owner.flip(owner.switch("on", card))
    assert owner.model_is() == ["Teto"] and owner.rows(card) == [("Teto", True), ("Miku", False)]
    text = owner.tab.banner.label.text()
    assert "Réactivé : « Teto (Kotoko Utsugi) »" in text and "Désactivé pour lui laisser la place : « Miku (Kotoko Utsugi) »" in text
    owner.flip(owner.switch("off", card))
    assert owner.model_is() == [] and owner.rows(card) == [("Teto", False), ("Miku", False)]
    assert "Remplacé : 3 images de procès" in owner.tab.status.text()
    owner.choose(NAGISA)
    assert not card.isVisible() and not owner.model.current_label.isVisible()


def test_a_long_list_of_versions_stays_short(owner):
    owner.window.tabs.setCurrentWidget(owner.tab)
    owner.choose(KOTOKO)
    names = [f"Modele{n}" for n in range(MAX_OFF + 2)]
    owner.steam.add_gma("3800000120", kit.player_addon(*names), title="Beaucoup")
    owner.tab.segments.select(MODEL)
    owner.analyze(owner.model, "3800000120")
    for name in names:
        owner.pick_model(name)
        owner.apply(owner.model)
    card = owner.model.current
    assert len(card.rows) == MAX_OFF + 3 and len(shown(card)) == MAX_OFF + 1
    assert "et 2 autres dans « Mes modifications »." in owner.texts(card)


def test_sprites_set_from_its_page(owner):
    owner.window.tabs.setCurrentWidget(owner.tab)
    owner.choose(KOTOKO)
    owner.tab.segments.select(SPRITES)
    owner.settle()
    card, first = owner.sprites.sets, Slot("ct_sprite", 1)
    assert owner.rows(card) == [("3 images remplacées", True)] and owner.sprites.area.cards[first].badge.text() == "● Actif"
    owner.flip(owner.switch("off", card))
    assert owner.rows(card) == [("3 images remplacées", False)] and owner.sprites.area.cards[first].badge.isHidden()
    assert "Sprites de Kotoko Utsugi" in owner.tab.banner.label.text()
    owner.flip(owner.switch("on", card))
    assert owner.rows(card) == [("3 images remplacées", True)] and owner.sprites.area.cards[first].badge.text() == "● Actif"


# --------------------------------------------------------------------------- ressources


def test_two_versions_of_a_sound(owner):
    tab = owner.window.resources_tab
    owner.window.tabs.setCurrentWidget(tab)
    tab.open(kit.MUSIC)
    owner.settle()
    card = tab.details.versions_card
    assert owner.rows(card) == [("chanson.mp3", True)]
    other = owner.steam.root.parent / "autre.mp3"
    other.write_bytes(kit.sound(0.6))
    tab.add_file(other)
    owner.settle()
    assert "Ce réglage restera dans « Mes modifications »" in tab.recap.details.text()
    tab.recap.button.click()
    owner.settle()
    assert owner.rows(card) == [("autre.mp3", True), ("chanson.mp3", False)]
    owner.flip(owner.switch("on", card))
    assert resource_changes(owner.steam.addons)[kit.MUSIC].origin.label == "chanson.mp3"
    assert owner.rows(card) == [("chanson.mp3", True), ("autre.mp3", False)] 
    assert abs(tab.details.sounds.sounds[RIGHT].info.seconds - 1.4) < 0.1  # on entend bien celui qui vient de revenir
    owner.flip(owner.switch("off", card))
    assert not resource_changes(owner.steam.addons) and owner.rows(card) == [("chanson.mp3", False), ("autre.mp3", False)]
    assert kit.MUSIC in tab._mine()  # toujours dans « Mes modifications » : on la retrouve pour la réactiver


def test_one_switch_for_all_the_versions_of_a_picture(owner):
    """Normale et UHD : le jeu choisit selon l'écran, mais pour le joueur c'est la même image."""
    tab = owner.window.resources_tab
    owner.window.tabs.setCurrentWidget(tab)
    tab.open(kit.HUD)
    owner.settle()
    picture = owner.steam.root.parent / "pomme.png"
    picture.write_bytes(kit.plate(60, 60, "#ff0000"))
    tab.add_file(picture)
    owner.settle()
    tab.recap.button.click()
    owner.settle()
    both = {kit.HUD, kit.HUD_UHD}
    assert both < set(resource_changes(owner.steam.addons))
    card = tab.details.versions_card
    assert owner.rows(card) == [("pomme.png", True)] and "2 versions" in owner.texts(card)
    owner.flip(owner.switch("off", card))
    assert not both & set(resource_changes(owner.steam.addons)) and len(owner.saved) == 1 and "2 versions" in owner.texts(card)
    tab.open(kit.HUD_UHD)  # depuis l'autre version : le même interrupteur
    owner.settle()
    owner.flip(owner.switch("on", card))
    assert both < set(resource_changes(owner.steam.addons)) and not owner.saved
    tab.details.restore.click()
    owner.settle()
    assert not both & set(resource_changes(owner.steam.addons))


# --------------------------------------------------------------------------- « Mes addons »

ICONS = {f"materials/dro/icons/semi_real/icone_{i}.png": b"icone %d" % i for i in range(3)}


def row_of(tab, title: str) -> int:  # noqa: ANN001
    return next(r for r in range(tab.table.rowCount()) if tab.table.item(r, 0).text() == title)


def switch_of(tab, title: str) -> Switch:  # noqa: ANN001
    return tab.table.cellWidget(row_of(tab, title), COL_SWITCH).findChild(Switch)


@pytest.fixture
def addons(qapp, ready_window, steam, web):  # noqa: F811
    for wid, title, files in (("81", "Icones roses", ICONS), ("82", "Sang rose", {"materials/decals/sang.vtf": b"sang"})):
        steam.add_gma(wid, files, title=title)
        web.add(wid, title)
    install_via_ui(qapp, ready_window, "81\n82")
    ready_window.tabs.setCurrentWidget(ready_window.addons_tab)
    qapp.processEvents()
    return ready_window.addons_tab


def test_addon_switched_off_then_on(qapp, addons, steam):  # noqa: F811
    window, before, workshop = addons.window(), snapshot(steam.addons), snapshot(steam.workshop)
    switch = switch_of(addons, "Icones roses")
    assert switch.isChecked() and addons.btn_all.text() == "Tout désactiver"
    switch.click()
    assert pump(qapp, lambda: not window.ctx.busy and "Désactivé" in addons.table.item(row_of(addons, "Icones roses"), COL_STATUS).text())
    assert [p.name for p in steam.addons.iterdir()] == ["sang_rose_82"] and (steam.addons.parent / PARKED_DIR_NAME / "icones_roses_81").is_dir()
    assert not switch_of(addons, "Icones roses").isChecked() and "désactivé" in addons.status_label.text() and "relancez-le" in addons.status_label.text()
    addons.table.selectRow(row_of(addons, "Icones roses"))
    assert "le jeu ne les voit plus" in addons.detail_label.text() and not addons.btn_priority.isEnabled() and addons.btn_switch.text() == "Réactiver"
    assert PARKED_DIR_NAME in addons.table.item(row_of(addons, "Icones roses"), COL_FOLDER).toolTip()
    addons.btn_switch.click()
    assert pump(qapp, lambda: not window.ctx.busy and switch_of(addons, "Icones roses").isChecked())
    assert snapshot(steam.addons) == before and snapshot(steam.workshop) == workshop and addons.btn_switch.text() == "Désactiver"


def test_a_long_list_of_addons_stays_where_it_is(qapp, ready_window, steam, web):  # noqa: F811
    for number in range(100, 122):
        steam.add_gma(str(number), {f"materials/decals/{number}.vtf": b"x"}, title=f"Addon {number}")
        web.add(str(number), f"Addon {number}")
    install_via_ui(qapp, ready_window, "\n".join(str(n) for n in range(100, 122)))
    tab = ready_window.addons_tab
    ready_window.tabs.setCurrentWidget(tab)
    ready_window.resize(1000, 640)
    for _ in range(4):
        qapp.processEvents()
    bar, last = tab.table.verticalScrollBar(), tab.table.item(tab.table.rowCount() - 1, 0).text()
    bar.setValue(bar.maximum())
    place = bar.value()
    assert place > 2
    switch_of(tab, last).click()
    assert pump(qapp, lambda: not ready_window.ctx.busy and not switch_of(tab, last).isChecked())
    for _ in range(4):
        qapp.processEvents()
    assert bar.value() == place


def test_all_addons_at_once(qapp, addons, steam):  # noqa: F811
    window, before = addons.window(), snapshot(steam.addons)
    addons.btn_all.click()
    assert pump(qapp, lambda: not window.ctx.busy and addons.btn_all.text() == "Tout réactiver")
    assert not list(steam.addons.iterdir()) and "2 addons désactivés : leurs fichiers sont gardés." in addons.status_label.text()
    addons.btn_all.click()
    assert pump(qapp, lambda: not window.ctx.busy and addons.btn_all.text() == "Tout désactiver")
    assert snapshot(steam.addons) == before and "2 addons réactivés." in addons.status_label.text()


def test_addon_in_use_stays_active(qapp, addons, steam, dialogs, monkeypatch):  # noqa: F811
    before = snapshot(steam.addons)
    monkeypatch.setattr(pipeline_module, "rename_with_retry", lambda *_a, **_k: (_ for _ in ()).throw(PermissionError(13, "Accès refusé")))
    switch_of(addons, "Sang rose").click()
    assert pump(qapp, lambda: not addons.ctx.busy and dialogs.warnings)
    assert "Fermez Shinri Trial" in dialogs.warnings[-1] and snapshot(steam.addons) == before and switch_of(addons, "Sang rose").isChecked()


def test_disabling_an_addon_that_another_one_needs(qapp, ready_window, steam, web):  # noqa: F811
    window, tab = ready_window, ready_window.addons_tab
    steam.add_gma("91", {"materials/decals/sang.vtf": b"sang"}, title="Pink Blood")
    steam.add_gma("92", ICONS, title="Pink blood for Shinri Trial")
    web.add("91", "Pink Blood")
    web.add("92", "Pink blood for Shinri Trial", ["91"])
    install_via_ui(qapp, window, "92")
    window.tabs.setCurrentWidget(tab)
    assert pump(qapp, lambda: tab.table.rowCount() == 2)
    switch_of(tab, "Pink Blood").click()
    banner = tab.links_banner
    assert pump(qapp, lambda: banner.isVisible() and "Vous avez désactivé « Pink Blood »" in banner.label.text())
    assert "requis désactivé" in tab.table.item(row_of(tab, "Pink blood for Shinri Trial"), COL_STATUS).text()
    banner.action.click()
    assert pump(qapp, lambda: not window.ctx.busy and switch_of(tab, "Pink Blood").isChecked() and not banner.isVisible())
    # Désactiver les deux : plus personne n'en a besoin, donc aucune alerte
    tab.btn_all.click()
    assert pump(qapp, lambda: not window.ctx.busy and tab.btn_all.text() == "Tout réactiver")
    assert pump(qapp, lambda: not window.ctx.background)
    assert not banner.isVisible() and all("Désactivé" in tab.table.item(r, COL_STATUS).text() for r in range(2))


def test_priority_comes_back_with_the_addon(qapp, addons, steam):  # noqa: F811
    addons.table.selectRow(row_of(addons, "Sang rose"))
    addons.btn_priority.click()
    assert pump(qapp, lambda: not addons.ctx.busy and "Prioritaire" in addons.table.item(row_of(addons, "Sang rose"), COL_PRIORITY).text())
    switch_of(addons, "Sang rose").click()
    assert pump(qapp, lambda: not addons.ctx.busy and not switch_of(addons, "Sang rose").isChecked())
    assert "★" not in addons.table.item(row_of(addons, "Sang rose"), COL_PRIORITY).text()
    switch_of(addons, "Sang rose").click()
    assert pump(qapp, lambda: not addons.ctx.busy and "Prioritaire" in addons.table.item(row_of(addons, "Sang rose"), COL_PRIORITY).text())
