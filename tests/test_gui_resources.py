"""Accueil, « Remplacer une ressource » et « Mes modifications », pilotés comme le ferait le joueur."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("soundfile")

from PySide6.QtWidgets import QLabel, QPushButton  # noqa: E402

from shinri_addon_manager.constants import APP_VERSION  # noqa: E402
from shinri_addon_manager.core.images import read_image  # noqa: E402
from shinri_addon_manager.core.overrides import resource_changes  # noqa: E402
from shinri_addon_manager.core.resource_builder import Fit  # noqa: E402
from shinri_addon_manager.core.sounds import read_sound  # noqa: E402
from shinri_addon_manager.gui.about import AboutDialog  # noqa: E402
from shinri_addon_manager.gui.framing_dialog import FramingDialog  # noqa: E402
from shinri_addon_manager.gui.player import SoundPlayer  # noqa: E402
from shinri_addon_manager.gui.resource_import import ImportDialog, game_root  # noqa: E402
from shinri_addon_manager.gui.resources_tab import ResourcesTab  # noqa: E402
from shinri_addon_manager.gui.sound_view import LEFT, RIGHT  # noqa: E402
from shinri_addon_manager.gui.workers import LatestTask  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .test_gui import closed, dialogs, pump, qapp, ready_window  # noqa: E402,F401

pytestmark = [pytest.mark.gui, pytest.mark.usefixtures("qapp")]


class Screen:
    def __init__(self, qapp, window, steam, monkeypatch) -> None:  # noqa: ANN001, F811
        self.qapp, self.window, self.steam = qapp, window, steam
        self.tab: ResourcesTab = window.resources_tab
        self.answers: list = []
        monkeypatch.setattr(ResourcesTab, "_run_dialog", lambda _tab, dialog: self._dialog(dialog))
        window.tabs.setCurrentWidget(self.tab)
        assert pump(qapp, lambda: self.tab.index is not None)
        self.settle()

    def settle(self) -> None:
        idle = lambda: not self.window.ctx.busy and not any(t.running for t in self.window.findChildren(LatestTask))  # noqa: E731
        for _ in range(3):
            self.qapp.processEvents()
        assert pump(self.qapp, idle, 30)
        for _ in range(3):
            self.qapp.processEvents()

    def _dialog(self, dialog) -> bool:  # noqa: ANN001
        dialog.show()
        self.settle()
        return closed(dialog, bool(self.answers.pop(0)(dialog)))

    def file(self, name: str, data: bytes):  # noqa: ANN201
        path = self.steam.root.parent / name
        path.write_bytes(data)
        return path

    def replace(self, resource: str, name: str, data: bytes) -> None:
        self.tab.open(resource)
        self.settle()
        self.tab.add_file(self.file(name, data))
        self.settle()

    def apply(self) -> None:
        self.tab.recap.button.click()
        self.settle()

    @property
    def active(self) -> dict:
        return resource_changes(self.steam.addons)


@pytest.fixture
def screen(qapp, ready_window, steam, monkeypatch) -> Screen:  # noqa: F811
    kit.install_game(steam)
    kit.install_resources(steam)
    return Screen(qapp, ready_window, steam, monkeypatch)


# --------------------------------------------------------------------------- accueil


def test_home_leads_everywhere(qapp, ready_window):  # noqa: F811
    window, home = ready_window, ready_window.home_tab
    window.tabs.setCurrentWidget(home)
    assert [home.install.text(), home.resource.text(), home.community.text()] == [
        "Installer un addon", "Remplacer une ressource", "Workshop communautaire",
    ]
    assert any(label.text() == "Fait par Vildox" for label in home.findChildren(QLabel))
    for button, page in ((home.install, window.install_tab), (home.resource, window.resources_tab), (home.characters, window.replace_tab)):
        window.tabs.setCurrentWidget(home)
        button.click()
        assert window.tabs.currentWidget() is page


def test_about(qapp):  # noqa: F811
    dialog = AboutDialog("compte/depot")
    texts = [label.text() for label in dialog.findChildren(QLabel)]
    assert "Fait par Vildox" in texts and f"Version {APP_VERSION}" in texts


# --------------------------------------------------------------------------- remplacer


def test_sound_from_choice_to_restoration(screen):
    tab, details = screen.tab, screen.tab.details
    screen.replace(kit.VOICE, "ma voix.flac", kit.sound(0.8, kind="FLAC", level=0.05))
    assert details.badge.text() == "● Modification en attente" and not screen.active
    assert details.sounds.sounds[LEFT] is not None and "volume monté" in details.sounds.notes[RIGHT].text()
    assert set(tab.drafts) == {kit.VOICE, kit.VOICE_EN}  # la voix anglaise suit, sauf si on la décoche
    details.versions[kit.VOICE_EN].click()
    screen.settle()
    assert set(tab.drafts) == {kit.VOICE} and tab.recap.headline.text() == "1 modification en attente"
    assert tab.recap.button.text() == "Appliquer les changements" and "ma voix.flac" in tab.recap.details.text()
    screen.apply()
    assert details.badge.text() == "● Actif" and set(screen.active) == {kit.VOICE} and not tab.drafts
    assert "en place" in tab.recap.headline.text()
    placed = screen.steam.addons / "!!ressource_sons" / kit.VOICE
    assert abs(read_sound(placed.read_bytes()).info.seconds - 0.8) < 0.08
    details.restore.click()
    screen.settle()
    assert not screen.active and details.badge.isHidden() and "Retour à l'original" in tab.banner.label.text()


def test_picture_options(screen):
    tab, details = screen.tab, screen.tab.details
    screen.replace(kit.PANEL, "photo.png", kit.plate(100, 200, "#0000ff"))
    assert details.fits.current == 0 and details.adjust.isVisible() and details.cut.text() == "Supprimer le fond"
    details.fits.button(3).click()  # étirer
    screen.settle()
    assert tab.drafts[kit.PANEL].fit is Fit.STRETCH and details.adjust.isHidden()
    details.fits.button(0).click()
    screen.settle()

    def move(dialog: FramingDialog) -> bool:
        assert dialog.wide.isHidden() and any(label.text() == "Taille de l'image en jeu" for label in dialog.findChildren(QLabel))
        dialog._change(scale=0.5)
        dialog.ok.click()
        return True

    screen.answers = [move]
    details.adjust.click()
    screen.settle()
    assert tab.drafts[kit.PANEL].framing.tweak.scale == 0.5
    screen.apply()
    image = read_image((screen.steam.addons / "!!ressource_images" / kit.PANEL).read_bytes())
    assert (image.width(), image.height()) == (120, 60)
    assert image.pixelColor(60, 30).blue() > 200 and image.pixelColor(4, 30).alpha() == 0  # réduite de moitié

    tab.edit_active(kit.PANEL)  # reprise depuis « Mes modifications »
    screen.settle()
    assert tab.drafts[kit.PANEL].framing.tweak.scale == 0.5 and tab.drafts[kit.PANEL].name == "photo.png"


def test_background_can_be_removed(screen):
    screen.replace(kit.HUD, "pomme.jpg", kit.png(300, 400, (200, 30, 30), transparent=False, suffix="JPG"))
    screen.answers = [lambda dialog: pump(screen.qapp, lambda: dialog.use_button.isEnabled()) and (dialog.use_button.click() or True)]
    screen.tab.details.cut.click()
    screen.settle()
    draft = screen.tab.drafts[kit.HUD]
    assert draft.photo.removed and screen.tab.details.cut.text() == "Retoucher le détourage"
    assert screen.tab.drafts[kit.HUD_UHD].source is draft.source  # la version UHD aussi
    screen.apply()
    assert read_image((screen.steam.addons / "!!ressource_images" / kit.HUD).read_bytes()).pixelColor(0, 0).alpha() == 0


def test_search_and_categories(screen):
    tab = screen.tab
    tab.show_kind("voix")
    assert [r.path for r in tab.view.resources.rows] == [kit.VOICE, kit.VOICE_EN] and not tab.view.tiles
    tab.show_kind("hud")
    assert tab.view.tiles
    tab.show_kind("tout")
    tab.search.setText("contre interrogatoire")
    assert pump(screen.qapp, lambda: [r.path for r in tab.view.resources.rows] == [kit.MUSIC])
    tab.search.setText("zzz")
    assert pump(screen.qapp, lambda: "Rien ne correspond" in tab.count.text())


def test_advanced_mode(screen):
    tab = screen.tab
    tab.btn_advanced.click()
    tab.path_edit.setText("materials/dro/sprites/nouveau.png")
    tab.open_path.click()
    screen.settle()
    assert "ne figure pas" in tab.banner.label.text() and tab.details.resource.path == "materials/dro/sprites/nouveau.png"
    tab.add_file(screen.file("a.png", kit.plate(30, 20, "#ff0000")))
    screen.settle()
    screen.apply()
    assert "materials/dro/sprites/nouveau.png" in screen.active
    tab.path_edit.setText(f"{kit.KOTOKO_SPRITES}/ct_sprite_1.vtf")
    tab.open_path.click()
    assert "Kotoko Utsugi" in tab.banner.label.text()


def test_whole_addon_or_folder(screen, tmp_path):
    """Un dossier au format de Garry's Mod : tout ce qu'il remplace est proposé, le joueur décoche ce qu'il ne veut pas."""
    folder = tmp_path / "mon override" / "interieur"
    for path, data in ((kit.ITEM_PNG, kit.plate(64, 64, "#00ff00")), (kit.CLICK, kit.sound(0.3, kind="OGG")), ("materials/inconnu.png", b"x")):
        target = folder.joinpath(*path.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    assert game_root(tmp_path / "mon override") == folder and game_root(tmp_path / "rien") is None

    def pick(dialog: ImportDialog) -> bool:
        dialog.open_folder(tmp_path / "mon override")
        assert "remplace 2 ressources" in dialog.headline.text() and sorted(dialog.chosen) == sorted([kit.ITEM_PNG, kit.CLICK])
        dialog.search.setText("clic")
        dialog.none.click()  # ne décoche que les lignes visibles
        assert dialog.chosen == [kit.ITEM_PNG]
        dialog.ok.click()
        return True

    screen.answers = [pick]
    screen.tab.btn_import.click()
    screen.settle()
    assert set(screen.tab.drafts) == {kit.ITEM_PNG} and screen.tab.drafts[kit.ITEM_PNG].fit is Fit.AS_IS
    screen.apply()
    assert (screen.steam.addons / "!!ressource_images" / kit.ITEM_PNG).read_bytes() == kit.plate(64, 64, "#00ff00")


def test_file_of_an_addon_for_one_resource(screen):
    screen.steam.add_gma("777", {"sound/autre/voix.mp3": kit.sound(0.9), "materials/a.png": kit.plate(9, 9, "#fff")}, title="Voix")
    screen.tab.open(kit.VOICE)
    screen.settle()

    def pick(dialog: ImportDialog) -> bool:
        dialog.link.edit.setText("777")
        dialog.link.analyze()
        screen.settle()
        assert dialog.list.count() == 1 and dialog.play.isEnabled()
        dialog.ok.click()
        return True

    screen.answers = [pick]
    screen.tab.details.from_addon.click()
    screen.settle()
    origin = screen.tab.drafts[kit.VOICE].source.origin
    assert (origin.label, origin.workshop_id, origin.detail) == ("Voix", "777", "sound/autre/voix.mp3")


@pytest.mark.parametrize("whole", [True, False])
def test_the_import_window_leaves_nothing_behind(screen, whole):
    """Message reçu par un joueur après avoir fermé cette fenêtre : « Internal C++ object already deleted », à chaque opération."""
    screen.tab.open(kit.VOICE)
    screen.settle()
    screen.answers = [lambda _dialog: False]
    screen.tab.import_from(None if whole else screen.tab.details.resource)
    screen.settle()
    screen.window.game.refresh()
    screen.replace(kit.VOICE, "a.mp3", kit.sound(0.5))
    screen.apply()  # toute erreur ici fait échouer le test : voir « no_hidden_error »
    assert kit.VOICE in screen.active


def test_unreadable_file_is_explained(screen):
    screen.replace(kit.VOICE, "faux.mp3", b"rien du tout")
    assert "illisible" in screen.tab.details.error.text() and "MP3, OGG, WAV" in screen.tab.details.error.text()
    screen.apply()
    assert not screen.active and "Rien n'a été changé" in screen.tab.banner.label.text() and screen.tab.drafts


# --------------------------------------------------------------------------- écoute


class Speaker:
    def __init__(self) -> None:
        self.played: list[bytes] = []
        self.on = False

    def play(self, path) -> None:  # noqa: ANN001
        self.played.append(path.read_bytes())
        self.on = True

    def stop(self) -> None:
        self.on = False


def test_comparative_listening(screen):
    speaker = Speaker()
    screen.tab.player._output = speaker
    screen.replace(kit.VOICE, "ma voix.wav", kit.sound(2.0, kind="WAV"))
    pair = screen.tab.details.sounds
    pair.buttons[LEFT].click()
    assert speaker.on and pair.buttons[LEFT].text() == "■"
    pair.buttons[RIGHT].click()  # l'autre s'arrête tout seul
    assert pair.buttons[LEFT].text() == "▶" and pair.buttons[RIGHT].text() == "■" and len(speaker.played) == 2
    pair.waves[RIGHT].clicked.emit(1.5)  # un clic dans la forme du son écoute à partir de là
    assert abs(read_sound(speaker.played[-1]).info.seconds - 0.5) < 0.05
    assert pump(screen.qapp, lambda: not speaker.on, 3) and pair.buttons[RIGHT].text() == "▶"  # arrivé à la fin
    screen.tab.view.playRequested.emit(kit.MUSIC)
    screen.settle()
    assert speaker.on and screen.tab.view.resources.playing == kit.MUSIC
    screen.tab.view.playRequested.emit(kit.MUSIC)
    assert not speaker.on


def test_volume_applies_to_the_sound_being_played(qapp):  # noqa: F811
    speaker = Speaker()
    player = SoundPlayer(output=lambda: speaker)
    sound = read_sound(kit.sound(5, kind="WAV"))
    player.play("a", sound, 1.0)
    player.set_volume(0.2)
    loud, soft = (read_sound(data).info.peak for data in speaker.played)
    assert soft < loud / 3
    player.stop()
    player.stop()
    assert not speaker.on


# --------------------------------------------------------------------------- mes modifications


def test_modifications_page(screen):
    screen.replace(kit.MUSIC, "chanson.mp3", kit.sound(1.4))
    screen.tab.open(kit.HUD)
    screen.settle()
    screen.tab.add_file(screen.file("pomme.png", kit.plate(30, 30, "#ff0000")))
    screen.settle()
    assert screen.window.tabs.button(screen.tab).badge == 3 and not screen.window.home_tab.pending.isHidden()
    screen.apply()
    assert screen.window.tabs.button(screen.tab).badge == 0
    page = screen.window.replacements_tab
    screen.window.tabs.setCurrentWidget(page)
    screen.settle()
    assert set(page.cards) == {"musiques", "hud"}
    edited = []
    page.resourceRequested.connect(edited.append)
    page.findChild(QPushButton, f"edit:{kit.MUSIC}").click()
    assert edited == [kit.MUSIC] and screen.window.tabs.currentWidget() is screen.tab
    screen.window.tabs.setCurrentWidget(page)
    page.findChild(QPushButton, f"restore:{kit.MUSIC}").click()
    screen.settle()
    assert set(screen.active) == {kit.HUD, kit.HUD_UHD} and set(page.cards) == {"hud"}
    assert screen.window.home_tab.changes.text() == "  Mes modifications (2)" and screen.window.home_tab.changes.toolTip() == "2 ressources"


def test_leaving_with_pending_changes(screen, dialogs):  # noqa: F811
    screen.replace(kit.HUD, "a.png", kit.plate(9, 9, "#fff"))
    dialogs.leave_answer = False
    assert not screen.window.close() and dialogs.leaving == [2]
    assert screen.window.tabs.currentWidget() is screen.tab
    dialogs.leave_answer = True
