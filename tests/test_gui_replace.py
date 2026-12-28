"""Onglets « Remplacer un personnage » et « Remplacements » : les parcours du joueur, du lien collé à la restauration."""

from __future__ import annotations

import json
import shutil

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QLabel, QPushButton  # noqa: E402

from shinri_addon_manager.constants import REPLACEMENT_PREFIX, SHINRI_COLLECTION  # noqa: E402
from shinri_addon_manager.core import folder_swap  # noqa: E402
from shinri_addon_manager.core.accessories import Choice  # noqa: E402
from shinri_addon_manager.core.engine_check import refusal  # noqa: E402
from shinri_addon_manager.core.repair import refused  # noqa: E402
from shinri_addon_manager.core.replacements import RECORD_FILE, active_replacements  # noqa: E402
from shinri_addon_manager.core.sprites import Slot  # noqa: E402
from shinri_addon_manager.gui import replace_widgets, replacements_tab  # noqa: E402
from shinri_addon_manager.gui.accessories_dialog import AccessoriesDialog  # noqa: E402
from shinri_addon_manager.gui.context import AppContext  # noqa: E402
from shinri_addon_manager.gui.main_window import MainWindow  # noqa: E402
from shinri_addon_manager.gui.replace_tab import MODEL, SPRITES  # noqa: E402
from shinri_addon_manager.gui.replacements_tab import ReplacementsTab  # noqa: E402
from shinri_addon_manager.gui.workers import LatestTask  # noqa: E402

from .faces import shown  # noqa: E402
from .gamekit import (  # noqa: E402
    KOTOKO, KOTOKO_SPRITES, NAGISA, give_faces, install_game, player_addon, png, snapshot, with_face, yuma_addon,
)
from .test_engine_check import version_1_7_0  # noqa: E402
from .test_gui import dialogs, pump, qapp, ready_window  # noqa: E402,F401

pytestmark = pytest.mark.gui

PACK, SPRITE_PACK, YUMA = "3800000101", "3800000102", "3800000104"
PAGE = "https://steamcommunity.com/sharedfiles/filedetails/?id="


class Player:
    """Ce que fait un joueur, et ce qu'il voit."""

    def __init__(self, qapp, window, steam) -> None:
        self.app, self.window, self.steam, self.ctx = qapp, window, steam, window.ctx
        self.tab, self.done = window.replace_tab, window.replacements_tab
        self.model, self.sprites = self.tab.model_panel, self.tab.sprites_panel

    def settle(self) -> None:
        """Attend que tout soit calculé et affiché."""
        self.app.processEvents()
        idle = lambda: not self.ctx.busy and not any(t.running for t in self.window.findChildren(LatestTask))  # noqa: E731
        assert pump(self.app, idle), "le logiciel ne répond plus"

    def open_tab(self) -> None:
        self.window.tabs.setCurrentWidget(self.tab)
        assert pump(self.app, lambda: self.window.game.catalog is not None)
        self.settle()

    def choose(self, character_id: str) -> None:
        assert self.tab.characters.select(character_id)
        self.settle()

    def analyze(self, panel, link: str) -> None:
        if panel is self.sprites:
            panel.show_import()
        panel.link.edit.setText(link)
        panel.link.button.click()
        self.settle()

    def import_pack(self, link: str) -> None:
        """Tout le pack, comme il est proposé."""
        self.analyze(self.sprites, link)
        self.sprites.importer.prepare_button.click()
        self.settle()

    def pick_model(self, name: str) -> None:
        table = self.model.table
        row = next(r for r in range(table.rowCount()) if table.item(r, 0).text() == name)
        table.selectRow(row)
        self.settle()

    def apply(self, panel) -> None:
        assert panel.recap.button.isVisible() and panel.recap.button.isEnabled()
        panel.recap.button.click()
        self.settle()

    def show_replacements(self) -> None:
        self.window.tabs.setCurrentWidget(self.done)
        self.settle()

    def button(self, name: str) -> QPushButton:
        """Bouton nommé, dans la fiche du seul personnage remplacé."""
        (card,) = self.done.cards.values()
        return next(b for b in card.findChildren(QPushButton, name))

    @property
    def folders(self) -> list[str]:
        return sorted(p.name.removeprefix(REPLACEMENT_PREFIX) for p in self.steam.addons.iterdir())


@pytest.fixture
def player(qapp, steam, web, ready_window) -> Player:
    install_game(steam)
    steam.add_gma(PACK, player_addon("Miku", "Teto"), title="Pack Vocaloid")
    web.add(PACK, "Pack Vocaloid")
    steam.add_gma(SPRITE_PACK, {
        f"{KOTOKO_SPRITES}/ct_sprite_{n}.png": png(60, 120, (0, 40 * n, 0)) for n in (1, 2, 3)
    }, title="Kotoko sprites")
    web.add(SPRITE_PACK, "Kotoko sprites")
    found = Player(qapp, ready_window, steam)
    found.open_tab()
    return found


# --------------------------------------------------------------------------- personnages


def test_characters_are_listed_by_their_name_in_game(player):
    names = player.tab.characters
    assert len(names._items()) == 63
    names.search.setText("kôtoko")
    assert [i.text() for i in names._items() if not i.isHidden()] == ["Kotoko Utsugi"]
    names.search.returnPressed.emit()
    assert names.current.id == KOTOKO and player.tab.title.text() == "Kotoko Utsugi"
    assert "Danganronpa Another Episode" in player.tab.status.text()
    names.search.setText("personne")
    assert names.none.isVisible()


def test_a_game_update_appears_by_itself(player, web):
    """Le jeu a reçu un paquet que cette version du logiciel ne connaît pas : la liste officielle, sur Steam, suffit."""
    player.steam.add_gma("4000000003", {"sound/dro/bgm/tropiques.mp3": b"x"}, title="Тропики")
    game = player.window.game
    game.refresh()
    player.settle()
    assert game.catalog.game.source("sound/dro/bgm/tropiques.mp3") is None
    web.add_collection(SHINRI_COLLECTION, "Shinri Trial", ["4000000003"])
    again = MainWindow(AppContext(player.ctx.settings_store, player.ctx.store))  # au démarrage suivant
    again.show()
    assert pump(player.app, lambda: again.game.catalog is not None and again.game.catalog.game.source("sound/dro/bgm/tropiques.mp3") is not None)
    again.close()


def test_reading_the_game_again_disturbs_nothing(player):
    """Les fichiers du jeu sont relus chaque fois qu'on ouvre une page : ce qu'on tape et le message affiché restent."""
    names, game, told = player.tab.characters, player.window.game, []
    game.loaded.connect(told.append)
    player.choose(KOTOKO)
    names.search.setText("nagisa")
    player.show_replacements()
    player.done.banner.show_message("ok", "Restauré.")
    for changed in (False, True):
        if changed:
            player.ctx.catalog = None  # comme si Steam venait de mettre le jeu à jour
        game.refresh()
        player.settle()
        assert len(told) == changed and player.done.banner.isVisible()
        assert names.search.text() == "nagisa" and names.current.id == KOTOKO
    player.open_tab()
    game._on_failed("Dossier introuvable.")
    assert player.tab.banner.isVisible()
    game.refresh()  # lisible de nouveau : l'erreur s'efface, même si rien n'a changé
    player.settle()
    assert len(told) == 2 and not player.tab.banner.isVisible()


def test_missing_game_files_are_said_at_each_visit(qapp, steam, ready_window):  # noqa: F811
    player = Player(qapp, ready_window, steam)  # aucun paquet du jeu dans le Workshop
    for _ in range(2):
        player.open_tab()
        assert player.tab.banner.isVisible() and "Lancez le jeu une fois" in player.tab.banner.label.text()
        player.show_replacements()
    player.open_tab()
    player.tab.banner.show_message("ok", "Restauré.")
    player.show_replacements()
    install_game(steam)  # il les a téléchargés
    player.open_tab()
    assert not player.tab.banner.isVisible()


# --------------------------------------------------------------------------- modèle 3D


def test_replace_a_model_then_restore_it(player):
    player.analyze(player.model, PAGE + PACK)
    table = player.model.table
    shown = [(table.item(r, 0).text(), table.item(r, 1).text()) for r in range(table.rowCount())]
    assert shown[:2] == [("Miku", "Playermodel"), ("Teto", "Playermodel")] and len(shown) == 7
    assert not table.item(3, 0).flags() & Qt.ItemFlag.ItemIsSelectable  # bras, ragdolls et accessoires en grisé
    assert "Choisissez le modèle" in player.model.recap.details.text()
    player.pick_model("Teto")
    assert "Choisissez le personnage" in player.model.recap.details.text() and not player.model.recap.button.isVisible()
    player.choose(KOTOKO)
    assert player.model.recap.headline.text() == "Modification en attente : remplacer le modèle de Kotoko Utsugi par « Teto »"
    assert player.folders == []  # rien n'est écrit avant la confirmation
    player.apply(player.model)
    assert player.folders == ["4_5_kotoko_utsugi_modele"]
    recap = player.model.recap
    assert "Kotoko Utsugi utilise maintenant « Teto »" in recap.headline.text() and not recap.button.isVisible()
    assert "ne peut pas vérifier l'affichage en jeu" in recap.details.text()
    assert "Remplacé : modèle 3D" in player.tab.status.text()

    player.tab.btn_restore.click()
    player.settle()
    assert player.window.tabs.currentWidget() is player.done
    player.button("restoreModel").click()
    player.settle()
    assert player.folders == [] and not player.done.cards
    assert "de retour" in player.done.banner.label.text()


def dressed(monkeypatch, choices: dict[int, Choice], seen: list) -> None:
    """Le joueur ouvre « Accessoires », fait ces choix et valide."""

    def answer(dialog) -> int:
        seen.append((dialog.windowTitle(), dialog.summary.text(), {i: box.isChecked() for i, box in dialog.boxes.items()}))
        for index, choice in choices.items():
            dialog.lists[index].setCurrentIndex(choice.start)
            dialog.boxes[index].setChecked(choice.linked)
        seen.append(dialog.summary.text())
        return 1

    monkeypatch.setattr(AccessoriesDialog, "exec", answer)


def test_accessories_are_chosen_before_and_after(player, web, monkeypatch):
    player.steam.add_gma(YUMA, yuma_addon(), title="Rain Code")
    web.add(YUMA, "Rain Code")
    player.choose(KOTOKO)
    player.analyze(player.model, PAGE + YUMA)
    recap = player.model.recap
    assert recap.extra.isVisible() and "« hat » et « raincoat »" in recap.details.text()
    seen: list = []
    dressed(monkeypatch, {2: Choice(0, True), 3: Choice(2, False), 4: Choice(0, False)}, seen)
    recap.extra.click()
    player.settle()
    assert seen[0][0] == "Accessoires de « Yuma »" and seen[0][2] == {2: True, 3: True, 4: False}
    assert "« hat »" in seen[1] and "raincoat" not in seen[1] and "raincoat" not in recap.details.text()
    player.apply(player.model)
    record = active_replacements(player.steam.addons)[0]
    assert dict(record.choices) == {2: Choice(0, True), 3: Choice(2, False), 4: Choice(0, False)}

    player.show_replacements()
    dressed(monkeypatch, {2: Choice(1, False), 3: Choice(0, True), 4: Choice(0, False)}, seen)
    player.button(f"accessories:{KOTOKO}").click()
    player.settle()
    record = active_replacements(player.steam.addons)[0]
    assert dict(record.choices)[3] == Choice(0, True) and record.model == "Yuma" and record.origin.workshop_id == YUMA
    assert "« raincoat »" in player.done.banner.label.text() and "à jour" in player.done.banner.label.text()


def test_emotes_move_the_face_of_the_new_model(player, web):
    """Le jeu appelle « All.Happy » : le modèle du Workshop, lui, a nommé ce mouvement « smile »."""
    give_faces(player.steam, ["All.Happy", "Blink"])
    lively = yuma_addon()
    lively["models/raincode/yuma/yuma.mdl"] = with_face(lively["models/raincode/yuma/yuma.mdl"], ["mouth_smile", "eye_close"])
    player.steam.add_gma(YUMA, lively, title="Rain Code")
    web.add(YUMA, "Rain Code")
    player.window.tabs.setCurrentWidget(player.done)
    player.open_tab()
    player.choose(KOTOKO)
    player.analyze(player.model, PAGE + YUMA)
    assert "elles feront bouger son visage" in player.model.recap.details.text()
    player.apply(player.model)
    (record,) = active_replacements(player.steam.addons)
    target = player.steam.addons.joinpath(record.folder, *record.target.split("/"))
    assert record.emotes == "oui" and shown(target.read_bytes(), {"All.Happy": 1.0}) == {"mouth_smile": 1.0}
    assert shown(target.read_bytes(), {"Blink": 1.0}) == {"eye_close": 1.0} and not refusal(target.read_bytes())
    player.show_replacements()
    assert not player.done.cards[KOTOKO].findChildren(QPushButton, f"emotes:{KOTOKO}")

    # Posé par une version précédente : le même modèle, sans ses noms
    path = target.parents[len(record.target.split("/")) - 1] / RECORD_FILE
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["emotes"]
    path.write_text(json.dumps(data), encoding="utf-8")
    target.write_bytes(with_face(target.read_bytes(), ["mouth_smile", "eye_close"]))
    player.ctx.replacementsChanged.emit()
    assert player.window.home_tab.older.text() == "1 modèle 3D peut maintenant suivre les emotes du jeu"
    player.open_tab()
    player.choose(KOTOKO)
    names = [b.objectName() for b in player.model.current.findChildren(QPushButton) if b.objectName()]
    assert names == [f"emotes:{KOTOKO}", f"accessories:{KOTOKO}", "extra"]  # sur la page du personnage aussi
    player.show_replacements()
    player.button(f"emotes:{KOTOKO}").click()
    player.settle()
    assert "font maintenant bouger le visage de « Yuma »" in player.done.banner.label.text() and player.window.home_tab.older.isHidden()
    assert shown(target.read_bytes(), {"All.Happy": 1.0}) == {"mouth_smile": 1.0}


def test_accessories_button_on_the_character_page(player, web, monkeypatch):
    player.steam.add_gma(YUMA, yuma_addon(), title="Rain Code")
    web.add(YUMA, "Rain Code")
    player.choose(KOTOKO)
    player.analyze(player.model, PAGE + YUMA)
    player.apply(player.model)
    seen: list = []
    dressed(monkeypatch, {2: Choice(1, False), 3: Choice(0, True), 4: Choice(0, False)}, seen)
    player.model.current.findChild(QPushButton, f"accessories:{KOTOKO}").click()
    player.settle()
    assert seen[0][0] == "Accessoires de « Yuma »" and dict(active_replacements(player.steam.addons)[0].choices)[2] == Choice(1, False)
    assert "Accessoires de « Yuma » à jour" in player.tab.banner.label.text()


def test_model_from_an_older_version_is_fixed_in_one_click(player, web):
    player.steam.add_gma(YUMA, yuma_addon(), title="Rain Code")
    web.add(YUMA, "Rain Code")
    player.choose(KOTOKO)
    player.analyze(player.model, PAGE + YUMA)
    player.apply(player.model)
    path = player.steam.addons / f"{REPLACEMENT_PREFIX}4_5_kotoko_utsugi_modele" / RECORD_FILE
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in ("accessories", "switches", "choices"):
        del data[key]
    path.write_text(json.dumps(data), encoding="utf-8")
    player.ctx.replacementsChanged.emit()
    assert player.window.home_tab.older.text().startswith("1 modèle 3D d'une ancienne version")
    player.show_replacements()
    assert any("pas en jeu" in label.text() for label in player.done.cards[KOTOKO].findChildren(QLabel))
    player.button(f"accessories:{KOTOKO}").click()
    player.settle()
    assert "« hat » et « raincoat »" in player.done.banner.label.text() and player.window.home_tab.older.isHidden()
    assert active_replacements(player.steam.addons)[0].accessories
    # L'addon a disparu de Steam : on l'explique, sans rien casser
    shutil.rmtree(player.steam.workshop / YUMA)
    before = snapshot(player.steam.addons)
    player.done.care.dress(active_replacements(player.steam.addons))
    player.settle()
    assert "n'est plus sur votre PC" in player.done.banner.label.text() and snapshot(player.steam.addons) == before


def placed_by_1_7_0(player, web, monkeypatch) -> None:
    """Un modèle que le jeu refuse : la 1.7.0 laissait les expressions du visage avant les morceaux."""
    player.steam.add_gma(YUMA, yuma_addon(), title="Rain Code")
    web.add(YUMA, "Rain Code")
    player.choose(KOTOKO)
    with version_1_7_0(monkeypatch):
        player.analyze(player.model, PAGE + YUMA)
        player.apply(player.model)


def test_model_refused_by_the_game_is_repaired_in_one_click(player, web, monkeypatch):
    placed_by_1_7_0(player, web, monkeypatch)
    shutil.rmtree(player.steam.workshop / YUMA)  # l'addon n'est pas nécessaire
    player.show_replacements()
    assert any("« ERROR »" in label.text() for label in player.done.cards[KOTOKO].findChildren(QLabel))
    player.button(f"repair:{KOTOKO}").click()
    player.settle()
    assert "« Yuma » est réparé" in player.done.banner.label.text()
    assert not player.done.cards[KOTOKO].findChildren(QPushButton, f"repair:{KOTOKO}")
    assert not refused(player.steam.addons, active_replacements(player.steam.addons)[0])


def test_damaged_model_is_prepared_again_from_its_addon(player, web, monkeypatch):
    placed_by_1_7_0(player, web, monkeypatch)
    record = active_replacements(player.steam.addons)[0]
    path = player.steam.addons.joinpath(record.folder, *record.target.split("/"))
    path.write_bytes(path.read_bytes()[:900])
    player.show_replacements()
    player.button(f"repair:{KOTOKO}").click()
    player.settle()
    assert "est réparé" in player.done.banner.label.text()
    assert not refused(player.steam.addons, active_replacements(player.steam.addons)[0])


def test_models_are_repaired_when_the_software_starts(player, web, monkeypatch):
    placed_by_1_7_0(player, web, monkeypatch)
    window = player.window
    window._after_detection()
    player.settle()
    assert window.repairs.isVisible() and "« Yuma (Kotoko Utsugi) »" in window.repairs.label.text()
    assert not refused(player.steam.addons, active_replacements(player.steam.addons)[0])
    window.repairs.action.click()
    window._after_detection()
    player.settle()
    assert not window.repairs.isVisible()  # une seule fois

    # Le jeu est ouvert : rien ne change, et le bouton reste proposé
    player.model.link.edit.setText("")
    shutil.rmtree(player.steam.addons / active_replacements(player.steam.addons)[0].folder)
    placed_by_1_7_0(player, web, monkeypatch)
    with monkeypatch.context() as now:
        now.setattr(folder_swap, "rename_with_retry", lambda *_args: (_ for _ in ()).throw(PermissionError(13, "Accès refusé")))
        window._after_detection()
        player.settle()
    assert window.repairs.isVisible() and "Fermez Shinri Trial" in window.repairs.label.text()
    window.repairs.action.click()
    player.settle()
    assert window.tabs.currentWidget() is player.done
    assert pump(player.app, lambda: player.button(f"repair:{KOTOKO}").isVisible())


def test_the_model_in_place_stays_on_its_page(player, web):
    """Après un redémarrage, la page vide laissait croire que le modèle avait été supprimé."""
    card = player.model.current
    player.choose(KOTOKO)
    assert not card.isVisible()
    player.analyze(player.model, PAGE + PACK)
    player.pick_model("Teto")
    player.apply(player.model)
    assert card.isVisible() and [(row.title, row.on) for row in card.rows] == [("Teto", True)]

    again = MainWindow(AppContext(player.ctx.settings_store, player.ctx.store))
    again.show()
    new = Player(player.app, again, player.steam)
    new.open_tab()
    new.choose(KOTOKO)
    card = new.model.current
    texts = " ".join(label.text() for label in card.findChildren(QLabel))
    assert card.isVisible() and "Teto" in texts and "« Pack Vocaloid » (Workshop)" in texts
    assert "« Teto » est en place" in new.model.recap.details.text()
    new.choose(NAGISA)
    assert not card.isVisible() and "Commencez par choisir l'addon" in new.model.recap.details.text()
    # Rouvrir l'addon : le modèle en place y est déjà choisi
    new.choose(KOTOKO)
    card.findChildren(QPushButton, "extra")[0].click()
    new.settle()
    assert new.model.model.name == "Teto" and "Remplacer" in new.model.recap.headline.text().replace("remplacer", "Remplacer")
    again.close()


def test_missing_addon_is_picked_up_when_steam_is_done(player, web, monkeypatch):
    opened = []
    monkeypatch.setattr(replace_widgets, "open_workshop_pages", lambda ids: opened.append(ids))
    web.add("900", "Rin P.M.")
    player.analyze(player.model, PAGE + "900")
    banner = player.model.link.banner
    assert "« Rin P.M. »" in banner.label.text() and banner.action.text() == "Ouvrir la page Workshop"
    assert banner.dismiss.text() == "Relancer la détection"
    banner.action.click()
    assert opened == [["900"]]
    player.model.link._check_download()
    assert not player.ctx.busy  # toujours pas là : on attend
    player.steam.add_gma("900", player_addon("Rin"), title="Rin P.M.")
    player.model.link._check_download()
    player.settle()
    assert player.model.model.name == "Rin" and not banner.isVisible()  # un seul playermodel : déjà choisi


def test_links_that_cannot_work(player, web):
    web.add_collection("901", "Plein de modèles", [PACK])
    player.steam.add_gma("902", {"models/props/chaise.mdl": b"IDST", "lua/autorun/a.lua": b""}, title="Chaise")
    web.add("902", "Chaise")
    for link, expected in (("", "Collez d'abord"), ("bonjour", "ID"), ("901", "collection « Plein de modèles »"),
                           ("902", "aucun modèle 3D")):
        player.analyze(player.model, link)
        assert player.model.link.banner.isVisible() and expected in player.model.link.banner.label.text(), link
        assert not player.model.recap.button.isVisible()


def test_failure_is_explained_and_changes_nothing(player, monkeypatch):
    player.choose(KOTOKO)
    player.analyze(player.model, PACK)
    player.pick_model("Miku")
    before = snapshot(player.steam.addons)

    def locked(*_args, **_options):
        raise PermissionError(13, "Accès refusé")

    monkeypatch.setattr(folder_swap, "rename_with_retry", locked)
    player.apply(player.model)
    text = player.model.banner.label.text()
    assert "Si Shinri Trial est ouvert, fermez-le" in text and "Kotoko Utsugi n'a pas été modifié." in text
    assert snapshot(player.steam.addons) == before and player.model.recap.button.isEnabled()  # on peut réessayer


# --------------------------------------------------------------------------- les deux ensemble


def test_success_criterion(player, tmp_path, monkeypatch):
    """Lien d'un playermodel, « Remplacer Kotoko », sprites d'un autre addon et du PC, puis retour à l'origine."""
    answers = []
    monkeypatch.setattr(ReplacementsTab, "_confirm", lambda self, name, what: answers.append((name, what)) or True)
    player.choose(KOTOKO)
    player.analyze(player.model, PAGE + PACK)
    player.pick_model("Miku")
    player.apply(player.model)
    player.tab.segments.select(SPRITES)
    player.import_pack(PAGE + SPRITE_PACK)
    player.apply(player.sprites)
    drawing = tmp_path / "surprise.png"
    drawing.write_bytes(png(50, 100, (9, 9, 9)))
    player.sprites.add_files([drawing], Slot("ct_sprite", 5))
    player.settle()
    player.apply(player.sprites)
    assert player.folders == ["4_5_kotoko_utsugi_modele", "4_5_kotoko_utsugi_sprites"]

    player.show_replacements()
    text = " ".join(w.text() for w in player.done.cards[KOTOKO].findChildren(replacements_tab.QWidget) if hasattr(w, "text"))
    assert "Miku" in text and "« Pack Vocaloid » (Workshop)" in text and "« surprise.png » (votre PC)" in text
    assert "3 images de « Kotoko sprites » (Workshop)" in text and len(player.done._tiles) == 4
    player.button("restoreModel").click()
    player.settle()
    assert player.folders == ["4_5_kotoko_utsugi_sprites"]  # indépendants
    assert player.done.banner.isVisible()
    player.done.editRequested.emit(KOTOKO, MODEL)
    assert player.window.tabs.currentWidget() is player.tab and player.tab.segments.current == MODEL
    player.show_replacements()
    assert not player.done.banner.isVisible()  # message d'une restauration passée
    player.button("restoreAll").click()
    player.settle()
    assert answers == [("Kotoko Utsugi", "4 images de procès")] and player.folders == []


def test_broken_or_outdated_replacements_are_reported(player):
    player.choose(KOTOKO)
    player.analyze(player.model, PACK)
    player.pick_model("Miku")
    player.apply(player.model)
    folder = player.steam.addons / f"{REPLACEMENT_PREFIX}4_5_kotoko_utsugi_modele"
    next(folder.rglob("*.vvd")).unlink()
    player.show_replacements()

    def warnings() -> str:
        return " ".join(w.text() for w in player.done.cards[KOTOKO].findChildren(QLabel) if w.property("role") == "warning")

    assert "1 fichier a disparu" in warnings() and "n'a plus d'effet" not in warnings()
    record = folder / RECORD_FILE
    record.write_text(record.read_text(encoding="utf-8").replace("char5/char5.mdl", "ancien/char5.mdl"), encoding="utf-8")
    player.done.btn_refresh.click()
    assert "n'a plus d'effet" in warnings()


def test_addon_with_both_is_reused(player, web):
    both = player_addon("Lina") | {f"{KOTOKO_SPRITES}/ct_sprite_1.png": png(60, 120, (0, 40, 0))}
    player.steam.add_gma("905", both, title="Lina complète")
    web.add("905", "Lina complète")
    player.choose(KOTOKO)
    player.analyze(player.model, "905")
    assert player.model.sprites_button.isVisible()
    player.model.sprites_button.click()
    player.settle()
    importer = player.sprites.importer
    assert player.tab.segments.current == SPRITES and player.sprites.importing
    assert {s.key for s in importer.pairs} == {"ct_sprite:1"} and importer.models_button.isVisible()
    importer.models_button.click()
    assert player.tab.segments.current == MODEL and player.model.model.name == "Lina"


def test_game_folder_not_configured(qapp, steam, ready_window):
    ctx = ready_window.ctx
    settings = ctx.snapshot_settings()
    settings.shinri_addons_dir = ""
    ctx.update_settings(settings)
    ready_window.tabs.setCurrentWidget(ready_window.replace_tab)
    assert pump(qapp, lambda: ready_window.replace_tab.banner.isVisible())
    assert "n'est pas défini" in ready_window.replace_tab.banner.label.text()
    ready_window.replace_tab.banner.action.click()
    assert ready_window.tabs.currentWidget() is ready_window.settings_tab
