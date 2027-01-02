"""Accueil, « Remplacer une ressource » et « Mes modifications », pilotés comme le ferait le joueur."""

from __future__ import annotations

import os
import shutil
import struct

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("soundfile")

from PySide6.QtWidgets import QLabel, QPushButton  # noqa: E402

from shinri_addon_manager.constants import APP_VERSION  # noqa: E402
from shinri_addon_manager.core.images import read_image  # noqa: E402
from shinri_addon_manager.core.overrides import resource_changes  # noqa: E402
from shinri_addon_manager.core.resource_builder import Fit  # noqa: E402
from shinri_addon_manager.core.sounds import loop_of, read_sound, with_loop  # noqa: E402
from shinri_addon_manager.gui.about import AboutDialog  # noqa: E402
from shinri_addon_manager.gui.framing_dialog import FramingDialog  # noqa: E402
from shinri_addon_manager.gui.player import SoundPlayer  # noqa: E402
from shinri_addon_manager.gui.resource_import import ImportDialog, game_root  # noqa: E402
from shinri_addon_manager.gui.resource_jobs import loops_job  # noqa: E402
from shinri_addon_manager.gui.resources_tab import ResourcesTab  # noqa: E402
from shinri_addon_manager.gui.sound_view import LEFT, RIGHT  # noqa: E402
from shinri_addon_manager.gui.switch import Switch  # noqa: E402
from shinri_addon_manager.gui.workers import LatestTask  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .effects import SMOKE, TRAP, beside, install_effects, smoke  # noqa: E402
from .objects import BOARD, CART, ISLAND, crate, island  # noqa: E402
from .test_base_sounds import HEARTH  # noqa: E402
from .test_gui import closed, dialogs, pump, qapp, ready_window  # noqa: E402,F401

pytestmark = [pytest.mark.gui, pytest.mark.usefixtures("qapp")]
SOFA, LAMP = "models/deco/canape", "models/deco/lampe"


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
    assert [card.text() for card in (home.characters, home.resource, home.install, home.changes, home.sharing, home.community)] == [
        "Changer un personnage", "Changer un son, une image", "Installer un addon", "Mes modifications", "Envoyer et recevoir",
        "Workshop communautaire",
    ]
    assert any(label.text() == "Fait par Vildox" for label in home.findChildren(QLabel))
    for button, page in (
        (home.characters, window.replace_tab), (home.resource, window.resources_tab), (home.install, window.install_tab),
        (home.changes, window.replacements_tab), (home.sharing, window.share_tab), (home.community, window.community_tab),
        (home.personalize, window.personalize_tab), (home.state, window.settings_tab),
    ):
        window.tabs.setCurrentWidget(home)
        button.click()
        assert window.tabs.currentWidget() is page


def test_home_warns_against_cheating_and_never_overlaps(qapp, ready_window):  # noqa: F811
    window, home = ready_window, ready_window.home_tab
    window.tabs.setCurrentWidget(home)
    assert f"{home.fair_play.title.text()} {home.fair_play.text.text()}" == (
        "N'utilisez pas ce logiciel pour tricher. Modifier le jeu pour prendre l'avantage sur les autres joueurs, par exemple avec un son "
        "amplifié, peut vous valoir une sanction dans Shinri Trial."
    )
    window.resize(1080, 560)
    for _ in range(4):
        qapp.processEvents()
    assert home.fair_play.isVisible() and home.area.verticalScrollBar().maximum() == 0  # tout tient, même dans la plus petite fenêtre
    window.news.show_message("info", "Un long message d'information.\n" * 5)
    for _ in range(4):
        qapp.processEvents()
    order = [home.hero, home.fair_play, home.characters.parentWidget(), home.changes.parentWidget(), home.enter_code]
    edges = [(w.mapTo(home, w.rect().topLeft()).y(), w.mapTo(home, w.rect().bottomLeft()).y()) for w in order]
    assert all(low < high for (_, low), (high, _) in zip(edges, edges[1:])) and home.area.verticalScrollBar().maximum() > 0
    window.news.hide()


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


def test_removing_the_background_of_a_damaged_image(screen):
    """Fichier coupé en cours de téléchargement : son début est celui d'une image."""
    screen.replace(kit.HUD, "coupee.png", kit.png(300, 400, (200, 30, 30), transparent=False)[:90])
    screen.tab.details.cut.click()
    screen.settle()
    text = screen.tab.banner.label.text()
    assert "Image illisible : coupee.png" in text and "Paint" in text


def test_search_and_categories(screen):
    tab = screen.tab
    tab.show_kind("voix")
    assert [r.path for r in tab.view.resources.rows] == [kit.VOICE, kit.VOICE_EN] and not tab.view.tiles
    tab.show_kind("hud")
    assert tab.view.tiles
    tab.show_kind("tout")
    tab.search.setText("rebuttal")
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


@pytest.fixture
def noisy(qapp, ready_window, steam, monkeypatch) -> Screen:  # noqa: F811
    """Le même faux jeu, avec les archives de Garry's Mod et un feu de cheminée, qui tourne en boucle."""
    kit.install_game(steam)
    kit.install_resources(steam)
    kit.install_base_sounds(steam)
    install_effects(steam)
    steam.add_gma("2560008590", {HEARTH: with_loop(kit.sound(0.5, channels=1, kind="WAV"), 0)}, title="Vehicles @ ST")
    return Screen(qapp, ready_window, steam, monkeypatch)


def test_sounds_drawn_at_random_are_replaced_together(noisy):
    tab, details, speaker = noisy.tab, noisy.tab.details, Speaker()
    tab.player._output = speaker
    tab.search.setText("pandemonium")
    assert pump(noisy.qapp, lambda: [r.path for r in tab.view.resources.rows] == kit.METAL)
    tab.open(kit.METAL[0])
    noisy.settle()
    assert details.title.text() == "Pandemonium 1" and "Danses" in details.place.text()
    assert [box.text() for box in details.versions.values()] == ["Pandemonium 2", "Pandemonium 3"]
    assert any("au hasard" in label.text() for label in details.findChildren(QLabel))
    details.sounds.buttons[LEFT].click()
    assert speaker.on and len(speaker.played) == 1  # l'original s'écoute avant de le remplacer
    noisy.replace(kit.METAL[0], "boum.wav", kit.sound(0.6, kind="WAV"))
    assert all(box.isChecked() for box in details.versions.values())  # sinon l'original s'entendrait encore une fois sur deux
    noisy.apply()
    assert set(noisy.active) == set(kit.METAL)


def test_traps_and_materials_are_not_offered(noisy):
    tab = noisy.tab
    for text, told in (("piège", "un avantage"), ("introuvable", "Rien ne correspond")):
        tab.search.setText(text)
        assert pump(noisy.qapp, lambda told=told: told in tab.count.text()) and not tab.view.resources.rows  # noqa: B023
    tab.btn_advanced.click()
    for typed in (f"{TRAP}.mdl", beside(SMOKE), "particles/fire_01.pcf"):
        tab.path_edit.setText(typed)
        tab.open_path.click()
        noisy.settle()
        assert "un avantage" in tab.banner.label.text() and tab.details.resource is None


def test_a_gunshot_changes_but_not_its_length_nor_its_volume(noisy):
    tab, details = noisy.tab, noisy.tab.details
    tab.search.setText("bow fire")
    assert pump(noisy.qapp, lambda: kit.SHOT in [r.path for r in tab.view.resources.rows])
    noisy.replace(kit.SHOT, "boum.wav", kit.sound(5.0, kind="WAV", level=0.9))
    assert details.rule.isVisible() and "la durée et le volume de l'original" in details.rule.text() and not details.level.isVisible()
    assert "coupé au bout de" in details.note.text() and "volume baissé de" in details.sounds.notes[RIGHT].text() and not details.error.isVisible()
    noisy.apply()
    placed = read_sound((noisy.steam.addons / "!!ressource_sons" / kit.SHOT).read_bytes())
    assert placed.info.seconds < 0.3 and details.rule.isVisible()
    tab.open(kit.MUSIC)
    noisy.settle()
    assert not details.rule.isVisible()


def test_what_helps_to_cheat_stays_out_and_the_rest_goes_in(noisy):
    tab, details = noisy.tab, noisy.tab.details
    noisy.replace(kit.MUSIC, "chanson.wav", kit.sound(0.6, kind="WAV"))
    noisy.replace(kit.SHOT, "muet.wav", kit.sound(0.2, kind="WAV", level=0.0))
    assert details.error.isVisible() and "muet" in details.error.text()
    noisy.apply()
    assert set(noisy.active) == {kit.MUSIC} and set(tab.drafts) == {kit.SHOT} and details.badge.text() == "● Modification en attente"
    assert tab.banner.label.text().startswith("1 fichier n'a pas été mis en place : ") and "muet" in tab.banner.label.text()
    assert tab.banner.action.text() == "Fermer" and tab.banner.action.toolTip()
    before = kit.snapshot(noisy.steam.addons)
    noisy.apply()  # il ne reste que lui
    assert "muet" in tab.banner.label.text() and "Rien n'a été changé" in tab.banner.label.text() and kit.snapshot(noisy.steam.addons) == before
    noisy.replace(SMOKE, "voile.png", kit.png_of(smoke(strength=0.2)))
    assert details.rule.isVisible() and "doit cacher autant" in details.rule.text() and details.error.isVisible()


def test_a_sound_that_no_longer_loops_is_repaired_from_the_banner(noisy):
    tab = noisy.tab
    noisy.replace(HEARTH, "feu.wav", kit.sound(1.2, channels=1, kind="WAV"))
    noisy.apply()
    placed = noisy.steam.addons / "!!ressource_sons" / HEARTH
    assert loop_of(placed.read_bytes()) == 0  # comme l'original
    once = with_loop(placed.read_bytes(), None)  # tel que le posait la version 1.8.0
    placed.unlink()
    placed.write_bytes(once)
    tab.banner.hide()
    tab._tasks["loops"].request(loops_job(tab.index, tab._addons_dir()))
    noisy.settle()
    assert "1 son remplacé ne tourne pas en boucle comme l'original" in tab.banner.label.text()
    assert tab.banner.action.text() == "Remettre la boucle" and tab.banner.action.toolTip()
    tab.banner.action.click()
    noisy.settle()
    assert loop_of(placed.read_bytes()) == 0 and "de nouveau en boucle" in tab.banner.label.text()
    assert set(noisy.active) == {HEARTH}
    tab.banner.hide()
    tab._tasks["loops"].request(loops_job(tab.index, tab._addons_dir()))
    noisy.settle()
    assert not tab.banner.isVisibleTo(tab)  # plus rien à réparer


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
    # Version normale et version UHD : pour le joueur, c'est une seule image
    assert page.counts.text() == "1 modification active" and screen.window.home_tab.changes.text() == "Mes modifications (1)"
    assert "2 versions" in " ".join(label.text() for label in page.cards["hud"].findChildren(QLabel))
    page.findChild(QPushButton, f"restore:{kit.HUD}").click()
    screen.settle()
    assert not screen.active and not page.cards


def test_leaving_with_pending_changes(screen, dialogs):  # noqa: F811
    screen.replace(kit.HUD, "a.png", kit.plate(9, 9, "#fff"))
    dialogs.leave_answer = False
    assert not screen.window.close() and dialogs.leaving == [2]
    assert screen.window.tabs.currentWidget() is screen.tab
    dialogs.leave_answer = True


# --------------------------------------------------------------------------- objets 3D


@pytest.fixture
def furnished(qapp, ready_window, steam, web, monkeypatch) -> Screen:  # noqa: F811
    kit.install_game(steam)
    kit.install_resources(steam)
    steam.add_gma(ISLAND, island(), title="Content 4 @ ST")
    steam.add_gma("778", crate(SOFA, (4, 200, 130), (200, 30, 30), checksum=501) | crate(LAMP, (60, 45, 90), checksum=502, painted=False)
                  | kit.player_addon("Miku", arms=False), title="Déco")
    web.add("778", "Déco")
    return Screen(qapp, ready_window, steam, monkeypatch)


def choose(screen: Screen, target: str, title: str, seen: list | None = None) -> None:
    """Comme le joueur : l'objet, « Choisir un objet », le lien de l'addon, une ligne de la liste."""
    def pick(dialog: ImportDialog) -> bool:
        dialog.link.edit.setText("778")
        dialog.link.button.click()
        screen.settle()
        rows = [dialog.list.item(row) for row in range(dialog.list.count())]
        dialog.list.setCurrentItem(next(item for item in rows if item.text().startswith(title)))
        screen.settle()
        if seen is not None:
            assert pump(screen.qapp, lambda: all(item.icon().availableSizes()[0].width() > 60 for item in rows[:2]))  # dessinés dans la liste
            seen.append(([item.text() for item in rows], dialog.picture.picture, dialog.windowTitle()))
        dialog.ok.click()
        return dialog.result() == 1

    screen.tab.open(target)
    screen.settle()
    screen.answers.append(pick)
    screen.tab.details.pick_solid.click()
    screen.settle()


def test_objects_have_their_own_section(furnished):
    tab, details = furnished.tab, furnished.tab.details
    tab.show_kind("modeles")
    furnished.settle()
    assert [r.title for r in tab.view.resources.rows] == ["Tableau blanc", "Voiturette : carrosserie", "Talkie-walkie"] and tab.view.tiles
    images, paths = tab.view.resources.images, [r.path for r in tab.view.resources.rows]
    assert pump(furnished.qapp, lambda: all(path in images for path in paths))
    assert all(not images[path].isNull() for path in paths)  # dessinés par le logiciel
    tab.open(f"{BOARD}.mdl")
    furnished.settle()
    assert details.pick_solid.isVisible() and details.solid_note.isVisible() and details.pair.isVisible()
    assert not any(w.isVisible() for w in (details.pick, details.from_addon, details.picture_box, details.level, details.edit, details.share, details.size_box))
    tab.search.setText("jabberwock")
    furnished.settle()
    assert pump(furnished.qapp, lambda: [r.path for r in tab.view.resources.rows] == [f"{BOARD}.mdl"])


def test_object_from_choice_to_restoration(furnished):
    details, seen = furnished.tab.details, []
    choose(furnished, f"{BOARD}.mdl", "Canape", seen)
    texts, picture, title = seen[0]
    assert "Tableau blanc" in title and picture is not None
    assert [t.split("\n")[0] for t in texts][:2] == ["Canape", "Lampe"]  # les personnages de l'addon viennent après les objets
    assert details.badge.text() == "● Modification en attente" and "fois plus grand que l'original" in details.note.text()
    assert details.pick_solid.text() == "Changer d'objet" and not details.warning.isVisible() and not furnished.active
    furnished.apply()
    assert set(furnished.active) == {f"{BOARD}.mdl"} and details.badge.text() == "● Actif" and details.share.isVisible()
    assert (furnished.steam.addons / "!!ressource_objets" / f"{BOARD}.vvd").is_file()
    window = furnished.window
    window.tabs.setCurrentWidget(window.replacements_tab)
    furnished.settle()
    page = window.replacements_tab
    assert page.counts.text() == "1 modification active" and "Tableau blanc" in " ".join(label.text() for label in page.cards["modeles"].findChildren(QLabel))
    assert pump(furnished.qapp, lambda: page._thumbs[f"{BOARD}.mdl"].pixmap() is not None)
    page.findChild(QPushButton, f"restore:{BOARD}.mdl").click()
    furnished.settle()
    assert not furnished.active and not (furnished.steam.addons / "!!ressource_objets").exists()


def test_an_object_at_the_right_size(furnished):
    """Canapé de 200 pour un tableau de 60 : ramené tout seul à sa taille, puis au goût du joueur, même une fois en place."""
    tab, details, path = furnished.tab, furnished.tab.details, f"{BOARD}.mdl"
    choose(furnished, path, "Canape")
    assert details.size_box.isVisible() and details.same_size.isChecked() and details.percent.value() == 100
    assert "3,3 fois plus grand que l'original : il a été réduit" in details.note.text()
    small = details.pair._pictures  # l'original et le nouveau, à la même échelle
    details.same_size.click()  # « celle de son auteur » : un géant reste à la plus grande taille permise
    furnished.settle()
    assert tab.drafts[path].size == 0.0 and details.same_size.isChecked() and details.percent.value() == 150
    assert wide(details.pair._pictures[0]) < 0.8 * wide(small[0])  # à côté de lui, le tableau paraît plus petit
    for asked, kept in ((200, 150), (20, 75), (120, 120), (125, 125)):  # jamais au-delà de ce qui reste équitable
        details.percent.setValue(asked)
        assert details.percent.value() == kept
    assert pump(furnished.qapp, lambda: tab.drafts[path].size == 1.25)
    furnished.settle()
    assert details.percent.value() == 125 and details.same_size.isChecked()
    furnished.apply()
    assert furnished.active[path].size == 1.25 and not details.size_box.isVisible()

    assert details.edit.isVisible() and details.edit.text() == "Régler sa taille"  # sans choisir l'objet à nouveau
    details.edit.click()
    furnished.settle()
    assert tab.drafts[path].size == 1.25 and details.percent.value() == 125
    details.percent.setValue(80)
    assert pump(furnished.qapp, lambda: tab.drafts[path].size == 0.8)
    furnished.settle()
    furnished.apply()
    assert furnished.active[path].size == 0.8 and not furnished.window.replacements_tab.switches.saved  # le même objet : rien à garder de côté


def test_an_object_close_enough_keeps_its_own_size(furnished):
    tab, details, path = furnished.tab, furnished.tab.details, f"{BOARD}.mdl"
    choose(furnished, path, "Lampe")  # 90 pour un tableau de 60
    assert details.same_size.isEnabled() and not details.same_size.isChecked() and not details.percent.isVisible()
    for size in (1.0, 0.0):  # la case donne la taille de l'original, puis rend la sienne
        details.same_size.click()
        furnished.settle()
        assert tab.drafts[path].size == size and details.percent.isVisible() == bool(size) and details.percent.value() == 100
    furnished.apply()
    assert furnished.active[path].size == 0.0


def wide(picture) -> int:  # noqa: ANN001
    """Largeur de l'objet dessiné, en points."""
    image = picture.image
    return sum(any(image.pixelColor(x, y).alpha() > 100 for y in range(0, image.height(), 6)) for x in range(0, image.width(), 2)) * 2


def test_the_size_of_an_object_whose_addon_is_gone(furnished):
    path = f"{BOARD}.mdl"
    choose(furnished, path, "Canape")
    furnished.apply()
    before = kit.snapshot(furnished.steam.addons)
    shutil.rmtree(furnished.steam.workshop / "778")
    furnished.tab.details.edit.click()
    furnished.settle()
    assert "n'est plus sur votre PC" in furnished.tab.banner.label.text() and kit.snapshot(furnished.steam.addons) == before


def test_an_object_that_keeps_its_size(furnished):
    """Ses animations sont dans un autre fichier : la case le dit, au lieu de promettre. Trop grand, il est refusé."""
    found = {}
    for stem, size in ((SOFA, (4, 200, 130)), (LAMP, (4, 70, 40))):
        found |= crate(stem, size, checksum=503)
        mdl = bytearray(found[f"{stem}.mdl"])
        struct.pack_into("<i", mdl, 352, 1)
        found[f"{stem}.mdl"] = bytes(mdl)
    furnished.steam.add_gma("778", found, title="Déco")
    tab, details = furnished.tab, furnished.tab.details
    choose(furnished, f"{BOARD}.mdl", "Canape")
    assert "3,3 fois plus grand que l'original, et sa taille ne peut pas changer" in details.error.text() and "autre fichier" in details.error.text()
    assert details.size_box.isVisible() and not details.same_size.isEnabled() and not details.same_size.isChecked()
    furnished.apply()
    assert not furnished.active and "Rien n'a été changé" in tab.banner.label.text()
    choose(furnished, f"{BOARD}.mdl", "Lampe")
    assert details.size_box.isVisible() and not details.same_size.isEnabled() and "autre fichier" in details.same_size.toolTip()
    furnished.apply()
    assert set(furnished.active) == {f"{BOARD}.mdl"}


def test_missing_textures_stay_written_next_to_the_object(furnished):
    details = furnished.tab.details
    choose(furnished, f"{CART}.mdl", "Lampe")
    assert details.warning.isVisible() and "damier rose et noir" in details.warning.text() and "damier" not in details.note.text()
    furnished.apply()
    assert details.warning.isVisible() and "damier rose et noir" in details.warning.text()
    window = furnished.window
    window.tabs.setCurrentWidget(window.replacements_tab)
    furnished.settle()
    assert any("damier rose et noir" in label.text() for label in window.replacements_tab.cards["modeles"].findChildren(QLabel))


def test_object_switched_off_from_its_page(furnished):
    tab, details = furnished.tab, furnished.tab.details
    choose(furnished, f"{BOARD}.mdl", "Canape")
    furnished.apply()
    choose(furnished, f"{BOARD}.mdl", "Lampe")
    furnished.apply()
    rows = details.versions_card.rows
    assert [(row.title, row.on) for row in rows] == [("Déco", True), ("Déco", False)]
    first = furnished.active[f"{BOARD}.mdl"].origin.detail
    details.versions_card.findChildren(type(details.versions_card.findChild(Switch)))[1].click()
    furnished.settle()
    assert furnished.active[f"{BOARD}.mdl"].origin.detail != first  # on passe de l'un à l'autre d'un clic
    assert tab.state(f"{BOARD}.mdl") == "on"


def test_a_model_dropped_on_the_page(furnished, tmp_path):
    root = tmp_path / "Mes meubles"
    for name, data in crate(SOFA).items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    tab, details = furnished.tab, furnished.tab.details
    tab.open(f"{BOARD}.mdl")
    furnished.settle()
    details.dropped.emit([str(furnished.file("seul.mdl", b"IDST"))])
    furnished.settle()
    assert "sorti de son addon" in tab.banner.label.text() and not tab.drafts
    details.dropped.emit([str(root / f"{SOFA}.mdl")])
    furnished.settle()
    furnished.apply()
    assert f"{BOARD}.mdl" in furnished.active and not details.share.isVisible()  # un objet du PC ne se partage pas


def test_an_addon_that_replaces_game_objects(furnished):
    """Fait par son auteur pour cet objet précis : « Importer un addon » le trouve tout seul."""
    furnished.steam.add_gma("779", crate(BOARD, colour=(10, 200, 10), checksum=9), title="Tableau vert")

    def pick(dialog: ImportDialog) -> bool:
        dialog.link.edit.setText("779")
        dialog.link.button.click()
        furnished.settle()
        rows = [dialog.list.item(row).text() for row in range(dialog.list.count())]
        assert [row.split("\n")[1].split(" · ")[0] for row in rows] == ["Objets 3D", "Textures 3D"]  # le modèle, et la texture du même nom
        dialog.ok.click()
        return True

    furnished.answers.append(pick)
    furnished.tab.btn_import.click()
    furnished.settle()
    furnished.apply()
    assert set(furnished.active) == {f"{BOARD}.mdl", "materials/models/caisses/whiteboard/whiteboard.vtf"}


# --------------------------------------------------------------------------- « Enregistrer l'original »


def test_save_the_original_sound_and_picture(screen, tmp_path, monkeypatch):
    """Le son tel quel, l'image en PNG. Et toute une rubrique d'un coup, après confirmation si elle est longue."""
    from shinri_addon_manager.core.originals import plain_name
    from shinri_addon_manager.gui import resources_tab
    from shinri_addon_manager.gui.originals import OriginalSaver

    tab, asked = screen.tab, []
    monkeypatch.setattr(OriginalSaver, "_ask_file", lambda _saver, original: str(tmp_path / original.file))
    monkeypatch.setattr(OriginalSaver, "_ask_folder", lambda _saver: str(tmp_path))
    monkeypatch.setattr(ResourcesTab, "_confirm_copies", lambda _tab, count: asked.append(count) or len(asked) > 1)
    for path, suffix in ((kit.VOICE, ".mp3"), (kit.ITEM, ".png")):
        tab.open(path)
        screen.settle()
        assert tab.details.copy_original.isVisible() and tab.details.copy_original.toolTip()
        tab.details.copy_original.click()
        screen.settle()
        copy = tmp_path / f"{plain_name(tab.details.resource.title)}{suffix}"
        assert copy.is_file() and copy.name in tab.banner.label.text()
        if suffix == ".mp3":
            assert copy.read_bytes() == tab.index.game.read(path)
    tab.search.setText("weapon_bow")
    tab._fill()
    assert tab.btn_originals.isVisible() and tab.btn_originals.toolTip() and not asked
    tab.btn_originals.click()
    screen.settle()
    folders = [p for p in tmp_path.iterdir() if p.is_dir() and p.name.endswith("(originaux)")]
    assert len(folders) == 1 and len(list(folders[0].iterdir())) == len(tab._copyable) >= 1
    monkeypatch.setattr(resources_tab, "_MANY", 0)
    tab.btn_originals.click()  # le joueur renonce
    screen.settle()
    assert asked and len([p for p in tmp_path.iterdir() if p.is_dir() and p.name.endswith("(originaux)")]) == 1
    tab.search.setText("introuvable partout")
    tab._fill()
    assert tab.btn_originals.isHidden()
