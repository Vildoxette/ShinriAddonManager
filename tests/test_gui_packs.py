"""Packs dans l'interface : exporter, ouvrir, appliquer, retirer."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("soundfile")

from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QPushButton  # noqa: E402

from shinri_addon_manager.core.overrides import resource_changes  # noqa: E402
from shinri_addon_manager.core.packs import open_pack  # noqa: E402
from shinri_addon_manager.gui.code_dialogs import CodeDialog, CodeEntry  # noqa: E402
from shinri_addon_manager.gui.pack_dialogs import ExportDialog, ReviewDialog, file_name  # noqa: E402
from shinri_addon_manager.gui.packs import PackActions  # noqa: E402
from shinri_addon_manager.gui.single import PackInbox, asked_pack, hand_over  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .test_gui import dialogs, pump, qapp, ready_window  # noqa: E402,F401
from .test_gui_resources import Screen  # noqa: E402

pytestmark = [pytest.mark.gui, pytest.mark.usefixtures("qapp")]


@pytest.fixture
def screen(qapp, ready_window, steam, monkeypatch) -> Screen:  # noqa: F811
    kit.install_game(steam)
    kit.install_resources(steam)
    found = Screen(qapp, ready_window, steam, monkeypatch)
    monkeypatch.setattr(PackActions, "_run_dialog", lambda _self, dialog: found._dialog(dialog))
    monkeypatch.setattr(PackActions, "_confirm", lambda _self, _title: True)
    return found


@pytest.fixture
def pack(screen, tmp_path, monkeypatch) -> Path:
    """Deux ressources remplacées, exportées par l'interface, puis restaurées."""
    page = screen.window.replacements_tab
    screen.replace(kit.MUSIC, "theme.wav", kit.sound(1.1, kind="WAV"))
    screen.replace(kit.PANEL, "vote.png", kit.plate(120, 60, "#ff0000"))
    screen.apply()
    target = tmp_path / "mon pack"
    monkeypatch.setattr(ExportDialog, "_ask_path", lambda _self: str(target))

    def fill(dialog: ExportDialog) -> bool:
        assert len(dialog.tree.chosen) == 2 and not dialog.ok.isEnabled()  # il manque un titre
        dialog.title.setText("Procès rouge")
        dialog.author.setText("Vildox")
        dialog.description.setPlainText("Un vote tout rouge.")
        assert dialog.ok.isEnabled() and len(dialog._covers) == 1 and dialog.publish.isHidden()  # le Workshop n'est pas ouvert
        dialog.ok.click()
        screen.settle()
        return dialog.result() == ExportDialog.DialogCode.Accepted

    screen.window.tabs.setCurrentWidget(page)
    screen.answers = [fill]
    page.btn_export.click()
    assert pump(screen.qapp, lambda: not screen.answers)
    screen.settle()
    assert "mon pack.shinripack" in page.banner.label.text()
    screen.tab.restore([kit.MUSIC, kit.PANEL])
    screen.settle()
    assert not screen.active
    return target.with_name("mon pack.shinripack")


def test_open_apply_and_remove(screen, pack):
    opened = open_pack(pack)
    assert (opened.pack.title, opened.pack.author, len(opened.pack.items)) == ("Procès rouge", "Vildox", 2) and opened.pack.previews
    assert screen.window.ctx.settings.author_name == "Vildox"
    screen.replace(kit.PANEL, "bleu.png", kit.plate(120, 60, "#0000ff"))
    screen.apply()
    page = screen.window.replacements_tab

    def accept(dialog: ReviewDialog) -> bool:
        assert dialog.title.text() == "Procès rouge" and "Par Vildox" in dialog.author.text()
        assert "l'un de vos réglages actuels" in dialog.banner.label.text() and len(dialog.chosen) == 2
        assert dialog.needs.isHidden() and dialog.cover.isVisible()
        return True

    screen.answers = [accept]
    screen.window.open_pack(pack)
    screen.settle()
    assert set(screen.active) == {kit.MUSIC, kit.PANEL} and "appliqué" in screen.window.share_tab.banner.label.text()
    screen.window.share_tab.banner.action.click()  # « Voir mes modifications »
    assert screen.window.tabs.currentWidget() is page
    assert page.installed[0].title == "Procès rouge" and "packs" in page.cards
    page.findChild(QPushButton, f"remove:{opened.pack.id}").click()
    screen.settle()
    left = resource_changes(screen.steam.addons)
    assert set(left) == {kit.PANEL} and left[kit.PANEL].origin.label == "bleu.png" and "packs" not in page.cards


def test_choose_what_to_apply(screen, pack):
    def only_music(dialog: ReviewDialog) -> bool:
        dialog.tree.check(lambda pair: pair[1].item.path == kit.MUSIC)
        assert dialog.count.text() == "1 élément à appliquer"
        return True

    screen.answers = [only_music]
    screen.window.open_pack(pack)
    screen.settle()
    assert set(screen.active) == {kit.MUSIC}


def test_missing_addon_then_downloaded(screen, tmp_path):
    screen.steam.add_gma("777", {"sound/autre/voix.mp3": kit.sound(0.9)}, title="Voix")
    screen.tab.open(kit.VOICE)
    screen.settle()
    screen.answers = [lambda d: d.link.edit.setText("777") or d.link.analyze() or screen.settle() or d.ok.click() or True]
    screen.tab.details.from_addon.click()
    screen.settle()
    screen.apply()
    path = tmp_path / "voix.shinripack"
    shop = screen.window.replacements_tab.packs.shop
    from shinri_addon_manager.core.packs import Pack
    from shinri_addon_manager.core.reporter import CancelToken, Reporter

    engine = shop.engine(Reporter(), CancelToken())
    engine.export(Pack("Voix"), engine.exportable(), path)
    screen.tab.restore([kit.VOICE])
    screen.settle()
    gma = screen.steam.workshop / "777" / "777.gma"
    data = gma.read_bytes()
    gma.unlink()

    def subscribe(dialog: ReviewDialog) -> bool:
        assert not dialog.needs.isHidden() and not dialog.chosen and not dialog.ok.isEnabled()
        gma.write_bytes(data)  # Steam vient de le télécharger
        dialog.findChild(QPushButton, "recheck").click()
        screen.settle()
        assert dialog.needs.isHidden() and len(dialog.chosen) == 1
        return True

    screen.answers = [subscribe]
    screen.window.open_pack(path)
    screen.settle()
    assert set(screen.active) == {kit.VOICE}


def test_damaged_pack_is_explained(screen, tmp_path):
    path = tmp_path / "abime.shinripack"
    path.write_bytes(b"rien")
    screen.window.open_pack(path)
    screen.settle()
    assert "pas un pack" in screen.window.share_tab.banner.label.text()


def test_double_click_reaches_the_open_window(qapp, tmp_path):  # noqa: F811
    pack = tmp_path / "a.shinripack"
    pack.write_bytes(b"x")
    assert asked_pack(["prog", "--x", str(pack)]) == pack and asked_pack(["prog", str(tmp_path / "b.shinripack")]) is None
    assert not hand_over(tmp_path, pack)  # personne n'écoute
    inbox, found = PackInbox(tmp_path), []
    inbox.received.connect(found.append)
    call = "import sys; from pathlib import Path; from shinri_addon_manager.gui.single import hand_over; folder, *pack = map(Path, sys.argv[1:]); "
    call += "sys.exit(not hand_over(folder, pack[0] if pack else None))"
    for given, seen in (([str(pack)], [pack.resolve()]), ([], [pack.resolve(), None])):
        other = subprocess.Popen([sys.executable, "-c", call, str(tmp_path), *given], cwd=Path(__file__).parents[1])  # second lancement
        assert pump(qapp, lambda other=other: other.poll() is not None) and other.returncode == 0
        assert pump(qapp, lambda seen=seen: found == seen)
    inbox.close()
    assert not hand_over(tmp_path, pack)


def test_file_names():
    assert file_name('Yuma : "le" pack ?') == "Yuma    le  pack.shinripack" and file_name(" .. ") == "Mon pack.shinripack"


# --------------------------------------------------------------------------- codes et collections


def test_share_by_code_then_paste_it(screen, tmp_path):
    """Un son pris dans un addon tient dans un code. Une image du PC, non : on l'explique, et on propose de la décocher."""
    addon = "3800000105"
    screen.steam.add_gma(addon, {kit.VOICE: kit.sound(0.7, pitch=700)}, title="Voix de Yuma")
    page = screen.window.replacements_tab
    screen.answers = [lambda dialog: _pick_addon(screen, dialog, addon)]
    screen.tab.import_from(None)
    screen.settle()
    screen.replace(kit.PANEL, "vote.png", kit.plate(120, 60, "#ff0000"))
    screen.apply()
    assert set(screen.active) == {kit.VOICE, kit.PANEL}
    codes: list[str] = []

    def share(dialog: ExportDialog) -> bool:
        assert dialog.copy.isVisible() and not dialog.copy.isEnabled() and dialog.way.current == 0
        dialog.title.setText("Voix de Yuma")
        dialog.author.setText("Vildox")
        dialog.copy.click()
        assert "vient de votre PC" in dialog.banner.label.text() and dialog.banner.action.text() == "Le décocher"
        dialog.banner.action.click()
        assert [e.key[-1] for e in dialog.tree.chosen] == [kit.VOICE] and dialog.banner.isHidden()
        dialog.copy.click()
        screen.settle()
        return bool(dialog.code)

    def shown(dialog: CodeDialog) -> bool:
        codes.append(QGuiApplication.clipboard().text())
        assert codes[0].startswith("SHINRI1") and dialog.view.toPlainText() == codes[0] and dialog.banner.isHidden() and len(codes[0]) < 200
        return True

    screen.window.tabs.setCurrentWidget(page)
    screen.settle()
    screen.answers = [share, shown]
    page.btn_export.click()
    assert pump(screen.qapp, lambda: not screen.answers)
    screen.settle()
    assert "Code copié" in page.banner.label.text()
    screen.tab.restore([kit.VOICE, kit.PANEL])
    screen.settle()

    def paste(dialog: CodeEntry) -> bool:
        assert dialog.code == codes[0] and dialog.ok.isEnabled()  # le code du presse-papiers est déjà là
        dialog.edit.setPlainText("bonjour")
        assert not dialog.ok.isEnabled() and "SHINRI1" in dialog.note.text()
        dialog.edit.setPlainText(f"Tiens : {codes[0]} à plus")
        return dialog.ok.isEnabled()

    def review(dialog: ReviewDialog) -> bool:
        assert dialog.title.text() == "Voix de Yuma" and "Par Vildox" in dialog.author.text() and len(dialog.chosen) == 1
        return True

    screen.window.tabs.setCurrentWidget(screen.window.home_tab)
    screen.answers = [paste, review]
    screen.window.home_tab.enter_code.click()
    assert pump(screen.qapp, lambda: not screen.answers)
    screen.settle()
    assert set(screen.active) == {kit.VOICE}
    desk = screen.window.share_tab
    assert screen.window.tabs.currentWidget() is desk and "appliqué" in desk.banner.label.text() and desk.btn_packs.text() == "1 pack installé"
    screen.window.tabs.setCurrentWidget(page)  # cette page ne se remplit que quand on la voit
    assert page.installed[0].title == "Voix de Yuma"
    screen.window.tabs.setCurrentWidget(desk)
    screen.answers = [lambda dialog: dialog.edit.setPlainText(codes[0][:-4]) or True]
    desk.btn_code.click()
    screen.settle()
    assert "incomplet" in desk.banner.label.text() and set(screen.active) == {kit.VOICE}


def _pick_addon(screen, dialog, addon: str) -> bool:  # noqa: ANN001
    dialog.link.edit.setText(addon)
    dialog.link.button.click()
    screen.settle()
    dialog.ok.click()
    return bool(dialog.drafts)


def test_make_a_collection_without_publishing(screen, pack, tmp_path, monkeypatch):
    """Un pack déjà enregistré et une modification en place, réunis dans un fichier que l'on rouvre ensuite."""
    page = screen.window.replacements_tab
    screen.replace(kit.PANEL, "bleu.png", kit.plate(120, 60, "#0000ff"))
    screen.apply()
    target = tmp_path / "Mes packs"
    monkeypatch.setattr(ExportDialog, "_ask_path", lambda _self: str(target))
    monkeypatch.setattr(ExportDialog, "_ask_packs", lambda _self: [str(pack), str(pack), str(tmp_path / "absent.shinripack")])

    def compose(dialog: ExportDialog) -> bool:
        assert dialog.windowTitle() == "Créer une collection" and dialog.way.current == 1 and dialog.add_files.isVisible()
        dialog.title.setText("Mes packs")
        dialog.author.setText("Vildox")
        assert not dialog.ok.isEnabled() and "au moins deux" in dialog.way_note.text()
        dialog.add_files.click()
        assert "absent.shinripack" in dialog.banner.label.text() and len(dialog.files) == 1  # le même pack n'est pris qu'une fois
        assert dialog.count.text() == "2 packs dans la collection" and "Procès rouge" in dialog.way_note.text()
        dialog.ok.click()
        screen.settle()
        return dialog.saved is not None

    screen.window.tabs.setCurrentWidget(page)
    screen.settle()
    screen.answers = [compose]
    screen.window.share_tab.btn_collect.click()
    assert pump(screen.qapp, lambda: not screen.answers)
    screen.settle()
    screen.tab.restore([kit.PANEL])
    screen.settle()

    def everything(dialog: ReviewDialog) -> bool:
        assert dialog.title.text() == "Mes packs" and dialog.author.text().startswith("Par Vildox · 2 packs") and dialog.cover.isVisible()
        return True

    screen.answers = [everything]
    screen.window.open_pack(target.with_name("Mes packs.shinripack"))
    assert pump(screen.qapp, lambda: not screen.answers)
    screen.settle()
    assert "Collection « Mes packs »" in screen.window.share_tab.banner.label.text() and set(screen.active) == {kit.MUSIC, kit.PANEL}
    screen.window.tabs.setCurrentWidget(page)
    assert {p.collection_title for p in page.installed} == {"Mes packs"} and len(page.installed) == 2


# --------------------------------------------------------------------------- partager depuis la page où l'on vient de remplacer


def test_share_from_the_page_of_the_resource(screen, tmp_path, monkeypatch):
    window, details = screen.window, screen.tab.details
    screen.tab.open(kit.PANEL)
    screen.settle()
    assert details.share.isHidden()  # rien n'est encore remplacé
    screen.replace(kit.PANEL, "vote.png", kit.plate(120, 60, "#ff0000"))
    assert details.share.isHidden()  # en attente : il faut d'abord l'appliquer
    screen.apply()
    screen.replace(kit.MUSIC, "theme.wav", kit.sound(1.1, kind="WAV"))
    screen.apply()
    recap = screen.tab.recap
    assert recap.extra.isVisible() and recap.extra.text() == "Partager" and details.share.isVisible()
    seen = []

    def give_up(dialog: ExportDialog) -> bool:
        seen.append([e.item.path if hasattr(e, "item") else e.key[-1] for e in dialog.tree.chosen])
        assert dialog.waiting.isHidden()
        return False

    screen.answers = [give_up, give_up]
    recap.extra.click()  # ce qui vient d'être mis en place
    screen.tab.open(kit.PANEL)
    screen.settle()
    details.share.click()  # la ressource affichée
    assert seen == [[kit.MUSIC], [kit.PANEL]] and window.tabs.currentWidget() is screen.tab  # il a renoncé : on reste ici

    monkeypatch.setattr(ExportDialog, "_ask_path", lambda _self: str(tmp_path / "vote"))
    screen.replace(kit.HUD, "a.png", kit.plate(9, 9, "#ffffff"))  # pas encore appliquée, avec sa version UHD

    def save(dialog: ExportDialog) -> bool:
        assert dialog.waiting.text() == "2 modifications en attente ne sont pas dans cette liste : appliquez-les d'abord."
        assert dialog.waiting.isVisible()
        dialog.title.setText("Vote rouge")
        dialog.ok.click()
        screen.settle()
        return dialog.saved is not None

    screen.tab.open(kit.PANEL)
    screen.settle()
    screen.answers = [save]
    details.share.click()
    page = window.replacements_tab
    assert window.tabs.currentWidget() is page and "Fichier enregistré" in page.banner.label.text()
    assert [i.path for i in open_pack(tmp_path / "vote.shinripack").pack.items] == [kit.PANEL]


def test_share_from_the_page_of_the_character(screen):
    window, tab = screen.window, screen.window.replace_tab
    screen.steam.add_gma("3800000104", kit.yuma_addon(), title="Rain Code")
    window.tabs.setCurrentWidget(tab)
    screen.settle()
    tab.characters.select(kit.KOTOKO)
    screen.settle()
    assert tab.btn_share.isHidden()
    tab.model_panel.link.edit.setText("3800000104")
    tab.model_panel.link.button.click()
    screen.settle()
    tab.model_panel.recap.button.click()
    screen.settle()
    seen = []
    screen.answers = [lambda dialog: seen.append([e.group for e in dialog.tree.chosen])]
    assert tab.btn_share.isVisible()
    tab.btn_share.click()
    assert seen == [["Kotoko Utsugi"]] and window.tabs.currentWidget() is tab
