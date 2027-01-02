"""« Sprites de procès » : choisir, voir, appliquer, restaurer. Les parcours demandés par les joueurs, clic par clic."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QFileDialog, QPushButton  # noqa: E402

from shinri_addon_manager.constants import REPLACEMENT_PREFIX  # noqa: E402
from shinri_addon_manager.core.characters import embedded_characters  # noqa: E402
from shinri_addon_manager.core.images import opaque_box, read_image  # noqa: E402
from shinri_addon_manager.core.placement import Tweak  # noqa: E402
from shinri_addon_manager.core.sprites import INTERRUPTION_WINDOW, Slot  # noqa: E402
from shinri_addon_manager.gui import sprites_panel  # noqa: E402
from shinri_addon_manager.gui.compare_dialog import CompareDialog  # noqa: E402
from shinri_addon_manager.gui.cutout_dialog import CutoutDialog  # noqa: E402
from shinri_addon_manager.gui.photos import read_photo  # noqa: E402
from shinri_addon_manager.gui.picture_grid import ChoiceDialog  # noqa: E402
from shinri_addon_manager.gui.replace_tab import SPRITES  # noqa: E402
from shinri_addon_manager.gui.sprite_cards import Draft, State  # noqa: E402
from shinri_addon_manager.gui.sprites_panel import FROM_OTHER_PACK, FROM_PACK, FROM_PC, SpritesPanel  # noqa: E402

from .gamekit import KOTOKO, KOTOKO_SPRITES, NAGISA, install_game, png, sprite_files  # noqa: E402
from .test_gui import closed, dialogs, pump, qapp, ready_window  # noqa: E402,F401
from .test_gui_replace import SPRITE_PACK, Player  # noqa: E402

pytestmark = pytest.mark.gui

FIRST, SECOND, FOURTH = Slot("ct_sprite", 1), Slot("ct_sprite", 2), Slot("ct_sprite", 4)


def argue(n: int) -> Slot:
    return Slot("ct_argue", n)


class Sprites(Player):
    """Joueur devant la fiche de Kotoko."""

    def __init__(self, qapp, window, steam, monkeypatch) -> None:
        super().__init__(qapp, window, steam)
        self.panel, self.importer = self.sprites, self.sprites.importer
        self.windows: list = []  # fenêtres ouvertes, dans l'ordre
        self.answers: list = []  # ce que le joueur fait dans chacune
        self.where = FROM_PC
        monkeypatch.setattr(SpritesPanel, "_run_dialog", lambda _panel, dialog: self._run(dialog))
        monkeypatch.setattr(SpritesPanel, "_ask_where", lambda _panel: self.where)

    def _run(self, dialog) -> bool:
        self.windows.append(type(dialog))
        dialog.show()
        self.settle()
        return closed(dialog, bool(self.answers.pop(0)(dialog)) if self.answers else True)

    def card(self, slot: Slot):
        return (self.importer.area if self.panel.importing else self.panel.area).cards[slot]

    def states(self) -> dict[str, State]:
        return {slot.key: self.panel.state(slot) for slot in self.panel.slots() if self.panel.state(slot) is not State.ORIGINAL}

    def seen(self, slot: Slot):
        """Image que le jeu affichera, lue dans le dossier d'addons."""
        folder = self.steam.addons / f"{REPLACEMENT_PREFIX}4_5_kotoko_utsugi_sprites"
        path = folder.joinpath(*self.panel.sheet.target.file_for(slot).split("/"))
        return read_image(path.read_bytes()) if path.is_file() else None


@pytest.fixture
def sprites(qapp, steam, web, ready_window, monkeypatch) -> Sprites:
    install_game(steam, argues=3)
    steam.add_gma(SPRITE_PACK, {
        f"{KOTOKO_SPRITES}/ct_sprite_{n}.png": png(60, 120, (0, 40 * n, 0)) for n in (1, 2, 3)
    } | {f"{KOTOKO_SPRITES}/ct_argue_1.png": png(60, 60, (200, 0, 0))}, title="Kotoko sprites")
    web.add(SPRITE_PACK, "Kotoko sprites")
    found = Sprites(qapp, ready_window, steam, monkeypatch)
    found.open_tab()
    found.choose(KOTOKO)
    found.tab.segments.select(SPRITES)
    found.settle()
    return found


def write(folder, name: str, data: bytes):
    path = folder / name
    path.write_bytes(data)
    return path


# --------------------------------------------------------------------------- le parcours en cinq étapes


def test_choose_an_image_then_apply_then_restore(sprites, tmp_path, monkeypatch):
    """1. le personnage ; 2. « Choisir une image » ; 3. en attente ; 4. « Appliquer » ; 5. actif, et « Restaurer l'original »."""
    drawing = write(tmp_path, "surprise.png", png(300, 600, (250, 40, 40)))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a: (str(drawing), ""))
    card, recap = sprites.card(FOURTH), sprites.panel.recap
    assert card.title.text() == "Expression 4" and card.pair.left is not None and card.pair.right is None
    assert card.pick.text() == "Choisir une image" and not card.undo.isVisible() and not recap.button.isVisible()

    card.pick.click()
    sprites.settle()
    assert card.badge.text() == "● Modification en attente" and card.pair.right is not None
    assert card.right_name.text() == "surprise.png" and card.undo.text() == "Annuler"
    assert recap.headline.text() == "1 modification en attente" and recap.button.text() == "Appliquer les changements"
    assert sprites.windows == [] and sprites.folders == []  # déjà transparente : rien à demander ; rien n'est écrit

    recap.button.click()
    sprites.settle()
    assert card.badge.text() == "● Actif" and card.undo.text() == "Restaurer l'original" and card.pair.right is not None
    assert "1 modification appliquée à Kotoko Utsugi" in recap.headline.text() and not recap.button.isVisible()
    assert sprites.seen(FOURTH).pixelColor(16, 32).red() > 230

    card.undo.click()
    sprites.settle()
    assert card.badge.isHidden() and card.pair.right is None and sprites.folders == []
    assert "Expression 4" in sprites.tab.banner.label.text()


def test_importing_a_pack(sprites):
    """La sélection n'existe qu'à l'import, avec un libellé explicite."""
    sprites.analyze(sprites.sprites, SPRITE_PACK)
    page = sprites.importer
    card = sprites.card(SECOND)
    assert sprites.panel.importing and card.include.text() == "Inclure cette expression" and card.include.isChecked()
    assert sprites.card(argue(1)).include.text() == "Inclure cette image"
    assert card.pair.left is not None and card.pair.right is not None  # original et remplacement, côte à côte
    assert page.prepare_button.text() == "Préparer les 6 images"  # 3 expressions, et le visuel d'interruption 3 fois
    card.include.click()
    assert page.prepare_button.text() == "Préparer les 5 images"
    page.prepare_button.click()
    sprites.settle()
    assert not sprites.panel.importing and sprites.panel.recap.button.text() == "Appliquer les changements"
    assert set(sprites.states()) == {"ct_sprite:1", "ct_sprite:3", "ct_argue:1", "ct_argue:2", "ct_argue:3"}
    assert not any(c.include.isVisible() for c in sprites.panel.area.cards.values())
    sprites.apply(sprites.panel)
    assert set(sprites.states().values()) == {State.ACTIVE} and len(sprites.states()) == 5

    sprites.panel.show_import()  # le même pack : ce qui est déjà en place n'est pas compté deux fois
    sprites.settle()
    assert page.included == {SECOND} and page.prepare_button.text() == "Préparer l'image"
    assert sprites.card(FIRST).note.text() == "Déjà active en jeu"
    page.none_button.click()
    assert not page.prepare_button.isEnabled()
    page.all_button.click()
    assert len(page.included) == 6
    page.cancel_button.click()
    assert not sprites.panel.importing and set(sprites.states().values()) == {State.ACTIVE}


def test_incomplete_pack_can_fill_the_rest(sprites):
    sprites.analyze(sprites.sprites, SPRITE_PACK)
    page = sprites.importer
    assert page.fill_button.text() == "Utiliser aussi « Expression 1 » pour les 2 expressions sans image"
    page.pairs[FOURTH] = page.pairs[FIRST]
    page.rebuild()
    assert page.fill_button.text() == "Utiliser aussi « Expression 1 » pour l'expression sans image"
    del page.pairs[FOURTH]
    page.fill_button.click()
    sprites.settle()
    assert page.pairs[FOURTH] is page.pairs[FIRST] and not page.fill_button.isVisible()
    page.prepare_button.click()
    sprites.settle()
    assert len(sprites.panel.drafts) == 8


def test_match_can_be_corrected(sprites):
    """« Changer d'image » dans l'import : la grille montre les images du pack, et où elles servent déjà."""
    sprites.analyze(sprites.sprites, SPRITE_PACK)
    seen = []

    def choose(dialog: ChoiceDialog) -> bool:
        seen.extend((dialog.grid.item(row).text(), choice.note) for row, choice in enumerate(dialog.grid._choices))
        assert dialog.chosen[0].name == "ct_sprite_1.png" and dialog._single.picture is not None
        dialog.grid.choose([choice.key for choice in dialog.grid._choices if choice.title == "ct_sprite_3.png"])
        return True

    sprites.answers = [choose]
    sprites.card(FIRST).pick.click()
    assert ("ct_sprite_2.png", "→ Expression 2") in seen and len(seen) == 4
    assert sprites.importer.pairs[FIRST].name == "ct_sprite_3.png"


def test_images_with_unknown_names(sprites, web):
    """Pack qui n'est pas prévu pour Shinri Trial : on indique ce que remplace chaque image."""
    sprites.steam.add_gma("907", {f"materials/lina/{n}.png": png(60, 120, (0, 0, 90)) for n in ("joie", "peur")}, title="Lina")
    web.add("907", "Lina")
    sprites.analyze(sprites.sprites, "907")
    page = sprites.importer
    assert page.link.banner.isVisible() and not page.pairs and not page.prepare_button.isEnabled()
    loose = [key for key in page.area.cards if not isinstance(key, Slot)]
    assert [draft.name for draft in loose] == ["joie.png", "peur.png"]
    sprites.answers = [lambda dialog: dialog.grid.choose([FIRST, FOURTH]) or True]
    page.area.cards[loose[0]].pick.click()
    sprites.settle()
    assert set(page.pairs) == {FIRST, FOURTH} and page.prepare_button.text() == "Préparer les 2 images"


def test_a_single_image_from_a_pack(sprites):
    """« Choisir une image » → un pack : on revient à la fiche avec cette seule image en attente."""
    sprites.where = FROM_OTHER_PACK
    sprites.card(FOURTH).pick.click()
    assert sprites.panel.importing
    sprites.answers = [lambda dialog: dialog.grid.choose([dialog.grid._choices[1].key]) or True]
    sprites.panel.link.edit.setText(SPRITE_PACK)
    sprites.panel.link.button.click()
    assert pump(sprites.app, lambda: not sprites.panel.importing)
    sprites.settle()
    assert {s.key: d.name for s, d in sprites.panel.drafts.items()} == {"ct_sprite:4": "ct_sprite_2.png"}
    sprites.where = FROM_PACK  # le pack reste ouvert : plus besoin de son lien
    chosen = []
    sprites.answers = [lambda dialog: chosen.append(dialog.chosen[0].name) or False]
    sprites.card(FOURTH).pick.click()
    assert chosen == ["ct_sprite_2.png"]  # le choix actuel est déjà sélectionné
    sprites.answers = [lambda dialog: dialog.grid.choose([dialog.grid._choices[0].key]) or True]
    sprites.card(FIRST).pick.click()
    assert sprites.panel.drafts[FIRST].name == "ct_sprite_1.png" and not sprites.panel.importing


# --------------------------------------------------------------------------- visuel d'interruption


def test_interruption_visual_is_shown_first_and_replaced_everywhere(sprites, tmp_path):
    """Le jeu en a trois et montre l'un ou l'autre : une seule image choisie les remplace tous."""
    panel = sprites.panel
    assert panel.slots()[:3] == [argue(1), argue(2), argue(3)] and "Il en a 3" in panel._interruption.note.text()
    panel.add_files([write(tmp_path, "non.png", png(200, 200, (10, 10, 200)))], argue(2))
    sprites.settle()
    assert {s.key: d.name for s, d in panel.drafts.items()} == {f"ct_argue:{n}": "non.png" for n in (1, 2, 3)}
    assert not panel._interruption.warning.isVisible()
    sprites.card(argue(3)).undo.click()
    assert "Visuel d'interruption 3 est encore d'origine" in panel._interruption.warning.text()
    sprites.apply(panel)
    assert panel._interruption.warning.isVisible() and sprites.seen(argue(3)) is None

    panel._spread.click()  # « Mettre la même image partout », à partir de ce qui est déjà en place
    sprites.settle()
    assert panel.recap.button.text() == "Appliquer les changements"
    sprites.apply(panel)
    for n in (1, 2, 3):
        assert sprites.seen(argue(n)).pixelColor(16, 20).blue() > 180
    assert not panel._interruption.warning.isVisible() and not panel._spread.isVisible()

    sprites.card(argue(2)).undo.click()  # restauré indépendamment des autres
    sprites.settle()
    assert set(sprites.states()) == {"ct_argue:1", "ct_argue:3"} and sprites.seen(argue(2)) is None


def test_single_interruption_visual_has_no_number(qapp, steam, ready_window, monkeypatch):
    install_game(steam)
    found = Sprites(qapp, ready_window, steam, monkeypatch)
    found.open_tab()
    found.choose(KOTOKO)
    assert found.card(argue(1)).title_text == "Visuel d'interruption"


# --------------------------------------------------------------------------- images du PC


def test_white_background_is_removed_and_shown(sprites, tmp_path):
    """Un JPG sur fond blanc : avant / après, puis « que remplace-t-elle ? », puis « Appliquer »."""
    drawing = write(tmp_path, "kotoko.jpg", png(300, 600, (250, 40, 40), transparent=False, suffix="JPG"))
    before = drawing.read_bytes()
    checked = []

    def check(dialog: CutoutDialog) -> bool:
        checked.append((dialog.state.text(), dialog.view._pictures[0] is not None, dialog.view._pictures[1] is not None))
        dialog.use_button.click()
        return True

    sprites.answers = [check, lambda dialog: dialog.grid.choose([FOURTH]) or True]
    sprites.panel.add_files([drawing])
    sprites.settle()
    assert sprites.windows == [CutoutDialog, ChoiceDialog]
    assert [(state.split(".")[0], *rest) for state, *rest in checked] == [("Fond blanc uni détecté", True, True)]
    card = sprites.card(FOURTH)
    assert card.badge.text() == "● Modification en attente" and card.keep.isVisible() and not card.keep.isChecked()
    sprites.apply(sprites.panel)
    image = sprites.seen(FOURTH)
    assert image.pixelColor(0, 0).alpha() == 0 and image.pixelColor(16, 32).alpha() == 255  # transparent jusque dans le jeu
    assert not card.keep.isVisible() and drawing.read_bytes() == before


def test_background_can_be_kept_or_brought_back(sprites, tmp_path):
    drawing = write(tmp_path, "decor.png", png(300, 300, (250, 40, 40), transparent=False))
    sprites.answers = [lambda dialog: dialog.use_button.click() or True]
    sprites.panel.add_files([drawing], argue(1))
    sprites.settle()
    card, draft = sprites.card(argue(1)), sprites.panel.drafts[argue(1)]
    assert draft.photo.removed and draft.source.data != drawing.read_bytes()
    card.keep.click()  # retour à l'image d'origine avant d'appliquer
    sprites.settle()
    assert not draft.photo.removed and draft.source.data == drawing.read_bytes()
    assert sprites.panel.drafts[argue(3)].source is draft.source  # même image partout
    sprites.apply(sprites.panel)
    assert sprites.seen(argue(1)).pixelColor(0, 0).alpha() == 255


def test_cancelling_the_check_changes_nothing(sprites, tmp_path):
    sprites.answers = [lambda dialog: False]
    sprites.panel.add_files([write(tmp_path, "a.png", png(90, 180, (9, 9, 200), transparent=False))], FIRST)
    sprites.settle()
    assert sprites.panel.pending_count() == 0 and sprites.panel.recap.button.isHidden()


def test_batch_import(sprites, tmp_path):
    """Plusieurs images à la fois : fond supprimé, sauf où le joueur préfère le garder."""
    files = [
        write(tmp_path, "ct_sprite_1.png", png(60, 120, (200, 0, 0), transparent=False)),
        write(tmp_path, "ct_sprite_2.png", png(60, 120, (0, 200, 0), transparent=False)),
        write(tmp_path, "kotoko 4.png", png(60, 120, (0, 0, 200))),
        write(tmp_path, "rire.png", png(60, 120, (0, 90, 200), transparent=False)), write(tmp_path, "cassee.png", b"rien"),
    ]
    sprites.panel.add_files(files)
    sprites.settle()
    page = sprites.importer
    assert sprites.panel.importing and sprites.windows == []  # rien n'est demandé image par image
    assert "« cassee.png »" in page.banner.label.text() and len(page.pool) == 4
    assert {s.key: d.name for s, d in page.pairs.items()} == {
        "ct_sprite:1": "ct_sprite_1.png", "ct_sprite:2": "ct_sprite_2.png", "ct_sprite:4": "kotoko 4.png",
    }
    assert "1 image reste à associer" in page.summary.text()
    assert page.pairs[FIRST].photo.removed and page.pairs[FOURTH].source.data == files[2].read_bytes()  # déjà transparente
    assert sprites.card(FOURTH).review.text() == "Retoucher le détourage" and not sprites.card(FOURTH).keep.isVisible()
    sprites.answers = [lambda dialog: dialog.grid.choose([page.pairs[SECOND]]) or True]
    page.decor_button.click()  # « Garder le décor de certaines images… »
    sprites.settle()
    assert sprites.card(SECOND).keep.isChecked() and not sprites.card(FIRST).keep.isChecked()
    loose = next(key for key in page.area.cards if not isinstance(key, Slot))
    sprites.answers = [lambda dialog: dialog.grid.choose([Slot("ct_sprite", 5)]) or True]
    page.area.cards[loose].pick.click()
    page.prepare_button.click()
    sprites.settle()
    sprites.apply(sprites.panel)
    corners = {n: sprites.seen(Slot("ct_sprite", n)).pixelColor(5, 6).alpha() for n in (1, 2, 4, 5)}
    assert corners == {1: 0, 2: 255, 4: 0, 5: 0}
    assert sprites.importer.pool == []


def test_removal_can_be_turned_off_for_everything(sprites, tmp_path):
    sprites.panel.remove_box.click()
    assert not sprites.ctx.settings.remove_background
    files = [write(tmp_path, f"ct_sprite_{n}.png", png(60, 120, (200, 0, 0), transparent=False)) for n in (1, 2)]
    sprites.panel.add_files(files)
    sprites.settle()
    page, card = sprites.importer, sprites.card(FIRST)
    assert not page.pairs[FIRST].photo.removed and card.review.text() == "Supprimer le fond" and not card.keep.isVisible()
    page.remove_box.click()  # l'option s'applique aussi aux images déjà là
    assert not page.prepare_button.isEnabled()  # tant que les fonds sont examinés
    sprites.settle()
    assert all(d.photo.removed for d in page.pool) and sprites.panel.remove_box.isChecked()
    assert page.prepare_button.isEnabled() and not page.banner.isVisible()
    page.remove_box.click()
    sprites.settle()
    assert not any(d.photo.removed for d in page.pool)


def test_one_image_dropped_on_the_page(sprites, tmp_path):
    """Nom sans numéro : la fenêtre demande ce qu'elle remplace. Nom du jeu : la réponse est déjà proposée."""
    asked = []
    sprites.answers = [lambda d: asked.append(d.chosen) or False, lambda d: asked.append(d.chosen) or True]
    sprites.panel.add_files([write(tmp_path, "rire.png", png(60, 120, (200, 0, 0)))])
    sprites.settle()
    assert sprites.panel.pending_count() == 0
    sprites.panel.add_files([write(tmp_path, "ct_argue_1.png", png(60, 60, (200, 0, 0)))])
    sprites.settle()
    assert asked == [[], [argue(1)]] and len(sprites.panel.drafts) == 3


# --------------------------------------------------------------------------- comparer en grand


def test_compare_two_expressions_without_closing(sprites, tmp_path):
    panel = sprites.panel
    panel.add_files([write(tmp_path, "a.png", png(60, 120, (200, 0, 0)))], FIRST)
    sprites.settle()
    dialog = CompareDialog(sprites.ctx, panel, FIRST, parent=panel)
    dialog.show()
    sprites.settle()
    assert dialog.names.currentText() == "Expression 1" and dialog.badge.text() == "● Modification en attente"
    assert dialog.right_title.text() == "a.png" and dialog.view._pictures[1].size == (32, 64)  # tel qu'en jeu
    dialog.view.zoom_by(4, QPointF(dialog.view.panes()[0].center()))
    assert dialog.view.mode == "free"
    dialog.next.click()
    sprites.settle()
    assert dialog.slot == SECOND and dialog.view.mode == "free"  # le zoom est conservé d'une expression à l'autre
    assert dialog.badge.isHidden() and dialog.undo.isHidden() and dialog.pick.text() == "Choisir une image"
    dialog.step(-9)
    assert dialog.slot == SECOND  # hors de la liste : on ne bouge pas
    dialog.step(-1)
    dialog.undo.click()
    assert panel.pending_count() == 0 and dialog.badge.isHidden()
    dialog.show_slot(argue(1))
    assert dialog.window_box.isVisible() and dialog.view._window.count() == len(INTERRUPTION_WINDOW)
    dialog.window_box.click()
    assert dialog.view._window is None and not dialog.previous.isEnabled()
    dialog.close()


def test_compare_while_importing(sprites):
    sprites.analyze(sprites.sprites, SPRITE_PACK)
    dialog = CompareDialog(sprites.ctx, sprites.importer, FIRST, parent=sprites.panel)
    dialog.show()
    sprites.settle()
    assert dialog.include.isVisible() and dialog.include.isChecked() and dialog.undo.isHidden()
    dialog.include.click()
    assert FIRST not in sprites.importer.included and not sprites.card(FIRST).include.isChecked()
    dialog.close()


def test_look_is_remembered(sprites):
    bar, card = sprites.panel.look_bar, sprites.card(FIRST)
    assert bar.isVisible()
    wide = card.width()
    bar.views.button(1).click()
    assert sprites.ctx.settings.sprite_faces and card.width() > wide  # cadre carré autour du visage
    bar.slider.setValue(500)
    assert card.pair.height() == 500 and sprites.card(argue(1)).pair.height() == 360
    sprites.tab.segments.select(0)
    assert not bar.isVisible()


# --------------------------------------------------------------------------- choix en attente


def test_cancel_everything_and_change_your_mind(sprites):
    sprites.import_pack(SPRITE_PACK)
    panel = sprites.panel
    assert panel.pending_count() == 6
    panel.recap.discard.click()
    assert panel.pending_count() == 0 and "6 modifications annulées" in panel.banner.label.text() and not sprites.states()
    panel.banner.action.click()
    assert panel.pending_count() == 6 and not panel.banner.isVisible()


def test_waiting_changes_follow_the_character_and_outfit(sprites, tmp_path, dialogs):
    panel = sprites.panel
    panel.add_files([write(tmp_path, "a.png", png(60, 120, (200, 0, 0)))], FIRST)
    sprites.settle()
    sprites.choose(NAGISA)
    assert not panel.recap.button.isVisible() and panel.outfit_row.isVisible()
    panel.add_files([write(tmp_path, "b.png", png(60, 120, (200, 0, 0)))], SECOND)
    sprites.settle()
    panel.outfit_combo.setCurrentIndex(1)
    panel.outfit_combo.activated.emit(1)
    sprites.settle()
    assert not sprites.states() and panel.pending_count() == 2  # chaque tenue a ses propres images
    assert panel.pending_by_character() == {KOTOKO: 1, NAGISA: 1}
    items = {i.text(): i.toolTip() for i in sprites.tab.characters._items()}
    assert "1 modification en attente" in items["Kotoko Utsugi"]
    dialogs.leave_answer = False
    assert not sprites.window.close() and dialogs.leaving == [2] and sprites.window.isVisible()
    dialogs.leave_answer = True
    sprites.choose(KOTOKO)
    assert sprites.states() == {"ct_sprite:1": State.PENDING}


def test_replacing_something_already_replaced(sprites, tmp_path):
    panel = sprites.panel
    for name in ("a.png", "b.png"):
        panel.add_files([write(tmp_path, name, png(60, 120, (200, 0, 0)))], FIRST)
        sprites.settle()
        if name == "a.png":
            sprites.apply(panel)
    assert sprites.card(FIRST).note.text() == "À la place de votre image actuelle (a.png)"
    assert "À la place de vos réglages actuels : Expression 1 (« a.png » (votre PC))." in panel.recap.details.text()
    sprites.card(FIRST).undo.click()  # « Annuler » : retour à ce qui est actif, pas à l'original
    assert sprites.states() == {"ct_sprite:1": State.ACTIVE} and sprites.card(FIRST).undo.text() == "Restaurer l'original"


def test_missing_images_can_be_added(sprites, tmp_path):
    """Kotoko n'a pas d'image « Objection » : le jeu l'affiche pourtant dès qu'elle existe."""
    panel, objection = sprites.panel, Slot("ct_objection")
    assert objection not in panel.slots()
    panel._show_more()
    sprites.settle()
    assert "n'en a pas" in sprites.card(objection).pair._empty[0]
    panel.add_files([write(tmp_path, "o.png", png(60, 60, (200, 0, 0)))], objection)
    sprites.settle()
    sprites.apply(panel)
    assert sprites.states() == {"ct_objection:1": State.ACTIVE} and sprites.card(objection).undo.text() == "Retirer"


def test_replacement_of_an_image_the_game_no_longer_has(sprites, tmp_path):
    """Après une mise à jour du jeu : la carte reste, pour pouvoir la retirer, et la fiche n'est pas refaite sans cesse."""
    panel, gone = sprites.panel, Slot("vote_ico")
    panel.add_drafts({gone: Draft.from_photo(read_photo(write(tmp_path, "v.png", png(60, 60, (200, 0, 0)))))})
    sprites.settle()
    sprites.apply(panel)
    card, first = sprites.card(gone), sprites.card(FIRST)
    assert card.badge.text() == "● Actif" and card.undo.text() == "Retirer"
    panel.add_files([write(tmp_path, "a.png", png(60, 120, (200, 0, 0)))], Slot("ct_sprite", 5))
    sprites.settle()
    assert sprites.card(FIRST) is first and panel.area.view.verticalScrollBar().value() > 0  # on voit l'image choisie
    shown = panel.area.view.viewport().rect()
    top = sprites.card(Slot("ct_sprite", 5)).mapTo(panel.area.view.viewport(), first.rect().topLeft())
    assert shown.contains(top)


def test_unusable_image_is_dropped_with_an_explanation(sprites, tmp_path):
    panel = sprites.panel
    panel.add_files([write(tmp_path, "cassee.png", b"rien")], FIRST)
    sprites.settle()
    assert "« cassee.png »" in panel.banner.label.text() and panel.pending_count() == 0
    panel.add_files([write(tmp_path, "vide.png", _empty_png())], FIRST)
    sprites.settle()
    assert "entièrement transparente" in panel.banner.label.text() and panel.pending_count() == 0
    panel.add_files([tmp_path / "absente.png"], FIRST)
    assert "Lecture impossible" in panel.banner.label.text()


def _empty_png() -> bytes:
    from PySide6.QtGui import QImage

    from shinri_addon_manager.core.images import to_png

    image = QImage(60, 120, QImage.Format.Format_ARGB32)
    image.fill(0)
    return to_png(image)


def test_character_without_sprites(sprites):
    absent = next(c for c in embedded_characters() if c.id not in (KOTOKO, NAGISA))
    sprites.choose(absent.id)
    panel = sprites.panel
    assert "introuvables" in panel.empty.text() and not panel.btn_pack.isEnabled()
    panel.show_import()
    assert not panel.importing and "introuvables" in panel.banner.label.text()


def test_icons_follow_their_expression(sprites, web):
    """Le pack fournit ses petites icônes : elles accompagnent leur expression, sans compter comme des modifications."""
    folder = sprite_files(KOTOKO_SPRITES, 2, size=(40, 80))
    sprites.steam.add_gma("908", {k: v for k, v in folder.items() if "ct_sprite" in k}, title="Avec icônes")
    web.add("908", "Avec icônes")
    sprites.analyze(sprites.sprites, "908")
    assert set(sprites.importer.pairs) == {FIRST, SECOND} and not sprites.importer._loose()
    sprites.importer.prepare_button.click()
    sprites.settle()
    assert sprites.panel.recap.button.text() == "Appliquer les changements"
    sprites.apply(sprites.panel)
    active = sprites.panel.sheet.active
    icon = Slot("ct_spriteico", 1)
    assert active[icon].follows == "ct_sprite:1" and active[icon].origin.detail.endswith("ct_spriteico_1.vtf")
    sprites.card(FIRST).undo.click()
    sprites.settle()
    assert set(sprites.panel.sheet.active) == {SECOND, Slot("ct_spriteico", 2)}


def test_opacity_reaches_the_game(sprites, tmp_path):
    """La transparence n'est pas réduite à « tout ou rien ». En procès, le jeu n'affiche que les points opaques à 80 % : une
    partie à moitié transparente est portée à ce seuil, sinon elle disparaîtrait."""
    from PySide6.QtGui import QColor, QImage, QPainter

    from shinri_addon_manager.core.images import to_png

    image = QImage(64, 128, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    painter.fillRect(16, 8, 32, 112, QColor(200, 0, 0, 255))
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
    painter.fillRect(16, 60, 32, 30, QColor(200, 0, 0, 128))
    painter.fillRect(4, 100, 8, 20, QColor(200, 0, 0, 40))  # ombre légère
    painter.end()
    hud = Slot("hud_ico")
    path = write(tmp_path, "a.png", to_png(image))
    sprites.panel.add_files([path], FIRST)
    sprites.settle()
    sprites.panel.add_files([path], hud)
    sprites.settle()
    sprites.apply(sprites.panel)

    def opacities(slot: Slot) -> set[int]:
        found = sprites.seen(slot)
        assert opaque_box(found) is not None
        return {found.pixelColor(x, y).alpha() for x in range(found.width()) for y in range(found.height())}

    assert {a for a in opacities(FIRST) if 0 < a < 255} and any(200 <= a <= 210 for a in opacities(FIRST))
    assert any(10 < a < 60 for a in opacities(FIRST))  # l'ombre reste une ombre
    assert any(110 < a < 140 for a in opacities(hud))  # une icône, elle, garde sa transparence exacte
    assert sprites_panel.SEE_IN_GAME in sprites.panel.recap.details.text()


def test_wide_pictures_can_be_widened_in_one_click(sprites, tmp_path):
    """Une grande cape dépasse du cadre du jeu : il s'élargit tout seul. Si le joueur a refusé, un bouton le lui propose encore."""
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage, QPainter

    image = QImage(480, 600, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    painter.drawImage(90, 0, QImage.fromData(png(300, 600, (250, 40, 40))))
    painter.fillRect(0, 330, 480, 60, QColor(250, 40, 40))
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    recap = sprites.panel.recap
    for slot in (FIRST, SECOND):
        sprites.panel.add_files([write(tmp_path, f"cape{slot.index}.png", bytes(buffer.data().data()))], slot)
        sprites.settle()
    assert "Plus large" not in recap.details.text() and recap.extra.isHidden()
    for slot in (FIRST, SECOND):  # « Élargir le cadre » décoché
        source = sprites.panel.drafts[slot].source
        framing = sprites.panel.renderer.framing(slot, source)
        assert framing.tweak == Tweak(wide=True)
        sprites.panel.renderer.set_framing(slot, source, replace(framing, tweak=Tweak()))
    sprites.panel._changed()
    sprites.settle()
    assert "Plus large que le cadre du jeu : Expressions 1 et 2" in recap.details.text() and recap.extra.isVisible()
    recap.extra.click()
    sprites.settle()
    assert recap.extra.isHidden() and "Plus large" not in recap.details.text()
    recap.button.click()
    sprites.settle()
    seen = sprites.seen(FIRST)
    assert (seen.width(), seen.height()) == (64, 64)  # deux fois plus large que l'original (32 × 64)
    assert max(seen.pixelColor(12, y).alpha() for y in range(64)) > 200  # la cape dépasse de l'ancien cadre


# --------------------------------------------------------------------------- sprites placés par une version précédente


def forget_framing(steam) -> None:  # noqa: ANN001
    """Remplacement tel que le décrivaient les versions 1.4 et 1.5 : sans cadrage ni image de départ."""
    record = steam.addons / f"{REPLACEMENT_PREFIX}4_5_kotoko_utsugi_sprites" / "sam_remplacement.json"
    data = json.loads(record.read_text("utf-8"))
    for sprite in data["sprites"]:
        for key in ("framing", "kept", "raw"):
            sprite.pop(key, None)
    record.write_text(json.dumps(data), "utf-8")


def test_old_sprites_are_offered_the_new_placement(sprites):
    """Après la mise à jour : l'accueil le dit, « Mes modifications » aussi, et un clic prépare le nouveau cadrage."""
    window, home, page = sprites.window, sprites.window.home_tab, sprites.window.replacements_tab
    sprites.import_pack(SPRITE_PACK)
    sprites.apply(sprites.panel)
    window.tabs.setCurrentWidget(home)
    sprites.settle()
    assert home.older.isHidden()  # placés par cette version : rien à reprendre
    forget_framing(sprites.steam)
    home.refresh()
    assert not home.older.isHidden() and home.older.text().startswith("3 sprites d'une ancienne version")
    sprites.choose(NAGISA)  # une autre fiche est ouverte
    window.tabs.setCurrentWidget(home)
    home.older.click()
    assert window.tabs.currentWidget() is page
    page.refresh()
    sprites.settle()
    page.findChild(QPushButton, f"reframe:{KOTOKO}").click()
    sprites.settle()
    assert window.tabs.currentWidget() is sprites.tab and sprites.panel.sheet.character.id == KOTOKO
    assert set(sprites.panel.drafts) == {FIRST, SECOND, Slot("ct_sprite", 3)} and sprites.card(FIRST).badge.text() == "● Modification en attente"
    sprites.panel.recap.button.click()
    sprites.settle()
    home.refresh()
    assert home.older.isHidden() and all(change.framing is not None for change in sprites.panel.sheet.current.sprites if change.slot.kind == "ct_sprite")


# --------------------------------------------------------------------------- « Tout recadrer automatiquement »


def test_reframe_every_expression_then_go_back(sprites, tmp_path, monkeypatch):
    """Toutes les expressions d'un coup, en attente ou en place. Celles réglées à la main : on demande d'abord. Et on peut revenir."""
    panel, renderer, asked = sprites.panel, sprites.panel.renderer, []
    answer: list[bool | None] = [False]
    monkeypatch.setattr(SpritesPanel, "_ask_by_hand", lambda _panel, slots: asked.append([s.index for s in slots]) or answer[0])
    button, back = panel._reframe, panel._unframe
    assert button.isHidden() and back.isHidden()  # rien n'est remplacé

    for slot in (FIRST, SECOND, FOURTH):
        panel.add_files([write(tmp_path, f"moi{slot.index}.png", png(300, 600, (250, 40, 40)))], slot)
        sprites.settle()
    whole = renderer.framing(FIRST, panel.drafts[FIRST].source)
    assert button.isVisible() and button.toolTip() and back.isHidden()
    button.click()
    sprites.settle()
    assert "Rien à recadrer" in panel.banner.label.text() and not asked  # déjà bien placées

    def small(slot: Slot) -> None:
        source = panel.drafts[slot].source
        renderer.set_framing(slot, source, replace(renderer.framing(slot, source), tweak=Tweak(0.3)))

    small(SECOND)
    panel._changed()
    sprites.settle()
    panel.recap.button.click()
    sprites.settle()
    tiny, right = opaque_box(sprites.seen(SECOND)), opaque_box(sprites.seen(FIRST))
    assert tiny[3] - tiny[1] < 0.4 * (right[3] - right[1]) and not panel.drafts

    button.click()  # le joueur garde son réglage : rien d'autre à changer
    sprites.settle()
    assert asked == [[2]] and not panel.drafts and "Rien à recadrer" in panel.banner.label.text() and back.isHidden()
    answer[0] = None  # « Annuler »
    button.click()
    sprites.settle()
    assert not panel.drafts and back.isHidden()

    answer[0] = True
    button.click()
    sprites.settle()
    assert list(panel.drafts) == [SECOND] and "1 expression recadrée" in panel.banner.label.text() and back.isVisible()
    assert renderer.framing(SECOND, panel.drafts[SECOND].source).placement.close(whole.placement)
    panel.banner.action.click()  # « Revenir au cadrage d'avant », tout de suite
    sprites.settle()
    assert not panel.drafts and back.isHidden() and "rétabli" in panel.banner.label.text()

    button.click()
    sprites.settle()
    panel.recap.button.click()
    sprites.settle()
    assert opaque_box(sprites.seen(SECOND)) == right and back.isVisible()
    back.click()  # une fois appliqué, c'est encore possible
    sprites.settle()
    assert list(panel.drafts) == [SECOND]
    panel.recap.button.click()
    sprites.settle()
    assert opaque_box(sprites.seen(SECOND)) == tiny


def test_reframe_question(sprites, monkeypatch):
    """Trois réponses possibles, chacune expliquée."""
    from PySide6.QtWidgets import QMessageBox

    seen: list = []

    def answer(box: QMessageBox) -> int:
        seen.append((box.text(), box.informativeText(), [b.toolTip() for b in box.buttons() if b.text() != "Annuler"]))
        next(b for b in box.buttons() if b.text() == wanted).click()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", answer)
    for wanted, expected in (("Tout recadrer", True), ("Garder mes réglages", False), ("Annuler", None)):
        assert sprites.panel._ask_by_hand([FIRST, SECOND]) is expected
    text, more, tips = seen[0]
    assert "de 2 expressions" in text and "Expressions 1 et 2" in more and len(tips) == 2 and all(tips)


def test_the_character_can_become_very_small(sprites, tmp_path):
    """La taille descend bien au-dessous de 25 %, et le curseur reste précis."""
    from shinri_addon_manager.gui.framing_dialog import BIGGEST, SMALLEST, size_at, step_of

    assert SMALLEST == 2 and size_at(step_of(100)) == 100
    for size in (2, 3.7, 10, 25, 60, 140, 400, BIGGEST):
        assert abs(size_at(step_of(size)) / size - 1) < 0.005
    sprites.panel.add_files([write(tmp_path, "moi.png", png(300, 600, (250, 40, 40)))], FIRST)
    sprites.settle()

    def shrink(dialog) -> bool:
        assert dialog.size_spin.minimum() == 2
        dialog.size_spin.setValue(5)
        assert dialog.tweak.scale == 0.05 and dialog.auto.isEnabled()
        dialog.auto.click()
        assert dialog.tweak.neutral and not dialog.auto.isEnabled()
        dialog.size_slider.setValue(step_of(5))
        assert abs(dialog.tweak.scale - 0.05) < 0.001
        dialog.ok.click()
        return True

    sprites.answers = [shrink]
    sprites.panel.adjust(FIRST)
    sprites.settle()
    sprites.panel.recap.button.click()
    sprites.settle()
    box = opaque_box(sprites.seen(FIRST))
    assert 1 <= box[3] - box[1] <= 5  # 5 % de 64 points


# --------------------------------------------------------------------------- « Enregistrer l'original »


def test_save_originals_then_put_them_back(sprites, tmp_path, monkeypatch):
    """Une image, puis toutes d'un coup ; et les remettre : chacune retrouve sa place toute seule."""
    from shinri_addon_manager.gui.originals import OriginalSaver

    panel, opened = sprites.panel, []
    monkeypatch.setattr(OriginalSaver, "_ask_file", lambda _saver, original: str(tmp_path / original.file))
    monkeypatch.setattr(OriginalSaver, "_ask_folder", lambda _saver: str(tmp_path))
    monkeypatch.setattr(OriginalSaver, "_open", staticmethod(opened.append))
    link = sprites.card(SECOND).copy_original
    assert link.isVisible() and link.text() == "Enregistrer l'original" and link.toolTip()
    link.click()
    sprites.settle()
    single = tmp_path / "Kotoko Utsugi - Expression 2 - ct_sprite_2.png"
    image = read_image(single.read_bytes())
    assert (image.width(), image.height()) == (32, 64) and "Original enregistré" in panel.banner.label.text()
    panel.banner.action.click()
    assert opened == [tmp_path]

    panel.btn_originals.click()
    sprites.settle()
    folder = tmp_path / "Kotoko Utsugi (originaux)"
    names = sorted(p.name for p in folder.iterdir())
    assert len(names) == len([s for s in panel.sheet.target.images if s.kind != "ct_spriteico"]) and str(len(names)) in panel.banner.label.text()
    assert not any("spriteico" in name for name in names)

    panel.add_files(sorted(folder.iterdir()))
    sprites.settle()
    assert panel.importing
    assert {slot for slot, draft in panel.importer.pairs.items()} >= {s for s in panel.sheet.target.images if s.kind in ("ct_sprite", "ct_argue")}


def test_save_original_from_the_large_view(sprites, tmp_path, monkeypatch):
    from shinri_addon_manager.gui.originals import OriginalSaver

    monkeypatch.setattr(OriginalSaver, "_ask_file", lambda _saver, original: str(tmp_path / original.file))

    def save(dialog: CompareDialog) -> bool:
        assert dialog.copy_original.isVisible() and dialog.copy_original.toolTip()
        dialog.copy_original.click()
        sprites.settle()
        return True

    sprites.answers = [save]
    sprites.panel.compare(FIRST)
    sprites.settle()
    assert [p.name for p in tmp_path.glob("*.png")] == ["Kotoko Utsugi - Expression 1 - ct_sprite_1.png"]


def test_never_in_a_steam_folder(sprites, monkeypatch):
    """Le joueur choisit par erreur le dossier du Workshop ou celui du jeu : rien n'y est écrit."""
    from shinri_addon_manager.gui.originals import OriginalSaver

    for place in (sprites.steam.workshop, sprites.steam.addons):
        before = sorted(place.rglob("*"))
        monkeypatch.setattr(OriginalSaver, "_ask_folder", lambda _saver, place=place: str(place))
        sprites.panel.btn_originals.click()
        sprites.settle()
        assert "autre dossier" in sprites.panel.banner.label.text() and sorted(place.rglob("*")) == before
