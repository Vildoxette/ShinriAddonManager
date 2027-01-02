"""Workshop communautaire : publier, chercher, installer, mettre à jour, signaler et retirer.

``SAM_COMMUNITY_TEST=http://127.0.0.1:8799`` fait passer les mêmes essais sur le vrai serveur, lancé par « npm run dev ».
"""

from __future__ import annotations

import os
from contextlib import contextmanager

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("soundfile")

from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

from shinri_addon_manager.core.community import (  # noqa: E402
    CATEGORIES, KEY_FILE, Card, author_key, clean_address, described, load_page, save_key,
)
from shinri_addon_manager.core.errors import NetworkError, SamError  # noqa: E402
from shinri_addon_manager.core.packs import MODEL, RESOURCE, SPRITE, Pack, PackItem, PackSource  # noqa: E402
from shinri_addon_manager.core.reporter import CancelToken, Reporter  # noqa: E402
from shinri_addon_manager.gui import community_api  # noqa: E402
from shinri_addon_manager.gui.community_api import NOT_OPEN, place_job  # noqa: E402
from shinri_addon_manager.gui.community_tab import CommunityTab, SheetDialog  # noqa: E402
from shinri_addon_manager.gui.pack_dialogs import CollectionDialog, ExportDialog, ReviewDialog  # noqa: E402
from shinri_addon_manager.gui.packs import PackActions  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .community_server import TOO_OLD, TOO_OLD_FOR_ALL, FakeCommunity  # noqa: E402
from .test_gui import dialogs, pump, qapp, ready_window  # noqa: E402,F401
from .test_gui_resources import Screen  # noqa: E402

pytestmark = [pytest.mark.gui, pytest.mark.usefixtures("qapp")]
REAL = os.environ.get("SAM_COMMUNITY_TEST", "")


@pytest.fixture
def server(monkeypatch) -> FakeCommunity:
    found = FakeCommunity(REAL or "https://workshop.exemple")
    if not REAL:
        monkeypatch.setattr(community_api, "exchange", found.exchange)
    monkeypatch.setenv("SAM_COMMUNITY_URL", found.address)
    return found


@pytest.fixture
def screen(qapp, ready_window, steam, monkeypatch, server) -> Screen:  # noqa: F811
    kit.install_game(steam)
    kit.install_resources(steam)
    found = Screen(qapp, ready_window, steam, monkeypatch)
    for kind in (PackActions, CommunityTab):
        monkeypatch.setattr(kind, "_run_dialog", lambda _self, dialog: found._dialog(dialog))
    monkeypatch.setattr(PackActions, "_confirm", lambda _self, _title: True)
    monkeypatch.setattr(CommunityTab, "_confirm_withdrawal", lambda _self, _title: True)
    return found


def fill(title: str, *, again: bool = False, collection: bool = False):  # noqa: ANN201
    def answer(dialog: ExportDialog) -> bool:
        if again:
            assert dialog.title.text() and dialog.author.text() == "Vildox" and dialog.way_box.isHidden()
        dialog.title.setText(title)
        dialog.author.setText("Vildox")
        dialog.description.setPlainText("Un vote tout rouge.")
        assert not dialog.publish.isEnabled()  # il faut d'abord certifier qu'on a le droit de partager
        dialog.promise.setChecked(True)
        if collection:
            dialog.way.select(1)
            assert dialog.way_note.text().startswith("2 packs")
        dialog.publish.click()
        assert pump(QApplication.instance(), lambda: bool(dialog.parcels), 30)
        return True

    return answer


def choose(name: str):  # noqa: ANN201
    return lambda dialog: dialog.buttons[name].click() or True


@contextmanager
def another_player(screen):  # noqa: ANN001, ANN201
    """Le même PC, mais sans la clé qui a servi à publier."""
    key = screen.window.ctx.data_dir / KEY_FILE
    aside = key.rename(key.with_name("cle-de-cote"))
    try:
        yield
    finally:
        aside.replace(key)


@pytest.fixture
def published(screen) -> str:
    """Un pack publié par l'interface. Retourne son numéro."""
    tab = screen.window.community_tab
    screen.replace(kit.PANEL, "vote.png", kit.plate(120, 60, "#ff0000"))
    screen.replace(kit.MUSIC, "theme.wav", kit.sound(1.1, kind="WAV"))
    screen.apply()
    screen.window.tabs.setCurrentWidget(tab)
    screen.settle()
    assert tab.views.currentIndex() == 1
    screen.answers = [fill("Procès rouge")]
    tab.btn_publish.click()
    screen.settle()
    assert "Tout le monde peut l'installer" in tab.banner.label.text() and tab.order.current == 2
    assert [c.card.title for c in tab.cards.values()] == ["Procès rouge"]
    return next(iter(tab.cards))


# --------------------------------------------------------------------------- parcours complet


def test_publish_find_install_update_withdraw(screen, server, published):
    tab, window = screen.window.community_tab, screen.window
    window.resources_tab.restore([kit.PANEL, kit.MUSIC])
    screen.settle()
    assert not screen.active
    tab.order.select(0)
    tab.search.setText("rouge")
    screen.settle()
    assert pump(screen.qapp, lambda: published in tab.cards)
    screen.settle()
    card = tab.cards[published]
    assert not card.cover.pixmap().isNull() and any("Par Vildox" in label.text() for label in card.findChildren(type(card.badge))) and card.badge.isHidden()

    sheets = []

    def look(dialog: SheetDialog) -> bool:
        sheets.append([label.text() for label in dialog.findChildren(type(card.badge))])
        assert set(dialog.buttons) == {"ajouter", "signaler", "installer"} and dialog.buttons["installer"].text() == "Installer"
        dialog.buttons["installer"].click()
        return True

    def accept(dialog: ReviewDialog) -> bool:
        assert dialog.title.text() == "Procès rouge" and len(dialog.chosen) == 2
        return True

    screen.answers = [look, accept]
    with another_player(screen):
        card.clicked.emit(published)
        screen.settle()
    assert set(screen.active) == {kit.PANEL, kit.MUSIC} and "Un vote tout rouge." in sheets[0]
    assert "appliqué" in tab.banner.label.text()
    screen.settle()
    assert tab.cards[published].badge.text() == "● Installé"
    if not REAL:
        assert server.installs == [published]

    # mise à jour par l'auteur : même fiche. Il est reconnu où qu'il l'ouvre, pas seulement dans « Mes publications »
    screen.answers = [lambda dialog: set(dialog.buttons) == {"ajouter", "modifier", "retirer", "installer"} and False]
    tab.open(published)
    screen.settle()
    assert not screen.answers
    window.resources_tab.restore([kit.MUSIC])
    screen.settle()
    tab.search.clear()
    tab.order.select(2)
    screen.settle()
    assert pump(screen.qapp, lambda: published in tab.cards)
    screen.answers = [choose("modifier"), fill("Procès très rouge", again=True)]
    tab.open(published)
    screen.settle()
    assert [(c.card.title, c.card.version) for c in tab.cards.values()] == [("Procès très rouge", 2)]
    assert tab.cards[published].badge.text() == "● Mise à jour disponible"
    screen.answers = [choose("installer"), lambda d: d.reviews[0].installed is not None and len(d.chosen) == 1]
    tab.open(published)
    screen.settle()
    assert tab.cards[published].badge.text() == "● Installé" and set(screen.active) == {kit.PANEL}

    screen.answers = [choose("retirer")]
    tab.open(published)
    screen.settle()
    assert not tab.cards and "retiré" in tab.banner.label.text() and "rien publié" in tab.empty.text()
    assert set(screen.active) == {kit.PANEL}  # déjà installé : il reste


def test_report(screen, server, published):
    tab = screen.window.community_tab
    tab.order.select(0)
    screen.settle()

    def explain(dialog) -> bool:  # noqa: ANN001
        dialog.reason.setCurrentIndex(2)
        dialog.note.setPlainText("Ce dessin est le mien.")
        return True

    screen.answers = [choose("signaler"), explain]
    with another_player(screen):
        tab.open(published)
        screen.settle()
    assert "signalement a été envoyé" in tab.banner.label.text()
    if not REAL:
        assert server.reports == [(published, "droits", "Ce dessin est le mien.")]


def test_filters(screen, published):
    tab = screen.window.community_tab
    tab.order.select(0)
    for text, kind, count in (("vote", "", 1), ("zzz", "", 0), ("", "musiques", 1), ("", "hud", 0)):
        tab.search.setText(text)
        tab.kind.setCurrentIndex(tab.kind.findData(kind))
        tab.refresh()
        screen.settle()
        assert (published in tab.cards) is bool(count), (text, kind)
    assert "ne correspond" in tab.empty.text() or tab.cards
    assert tab.person.findData("Kotoko Utsugi") > 0


@pytest.mark.skipif(bool(REAL), reason="pannes simulées")
def test_interruptions(screen, server, published):
    """Un morceau coupé est redemandé ; un pack abîmé n'est jamais ouvert ; hors connexion, on l'explique."""
    tab = screen.window.community_tab
    screen.window.resources_tab.restore([kit.PANEL, kit.MUSIC])
    screen.settle()
    server.cut = 1
    screen.answers = [choose("installer"), lambda d: True]
    tab.open(published)
    screen.settle()
    assert set(screen.active) == {kit.PANEL, kit.MUSIC}
    key = next(k for k in server.files if k[1] == "parties")
    server.files[key] = server.files[key][:-1] + b"?"
    (received,) = (screen.window.ctx.data_dir / "packs_travail").rglob("*.shinripack")
    received.write_bytes(server.files[key])  # déjà reçu, mais abîmé depuis : il n'est pas réutilisé
    screen.answers = [choose("installer")]
    tab.open(published)
    screen.settle()
    assert "abîmé" in tab.banner.label.text() and not list((screen.window.ctx.data_dir / "packs_travail").rglob("*.partiel"))
    server.offline = True
    tab.refresh()
    screen.settle()
    assert "Connexion" in tab.empty.text() and not tab.cards
    assert tab.again.isVisible() and not tab.previous.isVisible() and not tab.next.isVisible()
    server.offline = False
    tab.again.click()
    screen.settle()
    assert published in tab.cards and not tab.again.isVisible() and not tab.empty.isVisible()


@pytest.mark.skipif(bool(REAL), reason="réglage du serveur")
@pytest.mark.parametrize(("version", "shown"), [("1.8.0", TOO_OLD_FOR_ALL), ("1.8.2", TOO_OLD)])
def test_closed_to_old_versions(screen, server, published, version, shown):
    """Le serveur n'accepte plus cette version du logiciel : la page le dit en entier, et marche de nouveau ensuite."""
    tab = screen.window.community_tab
    server.speaker, server.least = version, "99.0.0"
    tab.refresh()
    screen.settle()
    assert tab.empty.text() == shown and tab.empty.isVisible() and not tab.cards
    assert tab.empty.height() >= tab.empty.heightForWidth(tab.empty.width())  # aucune ligne n'est cachée
    assert tab.again.isVisible() and not tab.previous.isVisible() and not tab.next.isVisible()
    tab.open(published)
    screen.settle()
    assert tab.banner.label.text() == shown
    server.least = version
    tab.again.click()
    screen.settle()
    assert published in tab.cards and not tab.again.isVisible() and not tab.empty.isVisible()


# --------------------------------------------------------------------------- partager un élément, ou une collection


def test_share_a_single_change(screen, server):
    """« Partager » à côté d'une ressource : la fenêtre s'ouvre avec elle seule, au choix dans un fichier ou dans le Workshop."""
    window, page = screen.window, screen.window.replacements_tab
    screen.replace(kit.PANEL, "vote.png", kit.plate(120, 60, "#ff0000"))
    screen.replace(kit.MUSIC, "theme.wav", kit.sound(1.1, kind="WAV"))
    screen.apply()
    window.tabs.setCurrentWidget(page)
    screen.settle()

    def only_music(dialog: ExportDialog) -> bool:
        assert [e.key[-1] for e in dialog.tree.chosen] == [kit.MUSIC] and dialog.ok.isVisible() and dialog.way.current == 0
        assert dialog.title.text() == dialog.tree.chosen[0].title  # titre proposé, à garder ou à changer
        return fill("Un thème de Kaguya")(dialog)

    screen.answers = [only_music]
    page.findChild(QPushButton, f"share:{kit.MUSIC}").click()
    assert pump(screen.qapp, lambda: not screen.answers)
    screen.settle()
    tab = window.community_tab
    assert window.tabs.currentWidget() is tab and [c.card.title for c in tab.cards.values()] == ["Un thème de Kaguya"]
    assert next(iter(tab.cards.values())).card.kinds == ("musiques",)


def test_sharing_never_waits_for_the_server(screen, monkeypatch):
    """La fenêtre s'ouvre tout de suite. Le bouton « Publier » y apparaît dès qu'on sait que le Workshop est ouvert."""
    window, seen = screen.window, []
    screen.replace(kit.MUSIC, "theme.wav", kit.sound(1.1, kind="WAV"))
    screen.apply()
    window.tabs.setCurrentWidget(window.replacements_tab)
    screen.settle()
    window.community_tab.place = None

    def dialog_opened(dialog: ExportDialog) -> bool:
        seen.append((dialog.publish.isHidden(), dialog.promise.isHidden(), dialog.ok.property("variant")))
        assert pump(screen.qapp, lambda: not dialog.publish.isHidden())
        seen.append((dialog.publish.isHidden(), dialog.promise.isHidden(), dialog.ok.property("variant")))
        return False

    monkeypatch.setattr(PackActions, "_run_dialog", lambda _actions, dialog: dialog_opened(dialog))
    window.replacements_tab.btn_export.click()
    assert seen == [(True, True, "primary"), (False, False, "")]


@pytest.fixture
def collected(screen) -> str:
    """Tout partagé d'un coup, sous forme de collection. Retourne son numéro."""
    tab = screen.window.community_tab
    screen.replace(kit.PANEL, "vote.png", kit.plate(120, 60, "#ff0000"))
    screen.replace(kit.MUSIC, "theme.wav", kit.sound(1.1, kind="WAV"))
    screen.apply()
    screen.window.tabs.setCurrentWidget(tab)
    screen.settle()
    screen.answers = [fill("Mon jeu", collection=True)]
    tab.btn_publish.click()
    screen.settle()
    assert "La collection « Mon jeu » est en ligne" in tab.banner.label.text()
    cards = {c.card.title: c.card for c in tab.cards.values()}
    assert set(cards) == {"Mon jeu", "Mon jeu : Musiques", "Mon jeu : Procès et événements"}
    assert cards["Mon jeu"].collection and cards["Mon jeu"].contents.startswith("Collection de 2 packs")
    screen.window.resources_tab.restore([kit.PANEL, kit.MUSIC])
    screen.settle()
    assert not screen.active
    return cards["Mon jeu"].id


def test_install_a_whole_collection_then_remove_it(screen, server, collected):
    tab, page = screen.window.community_tab, screen.window.replacements_tab
    tab.order.select(0)
    tab.kind.setCurrentIndex(tab.kind.findData("collection"))
    screen.settle()
    assert collected in tab.cards and all(c.card.collection for c in tab.cards.values())

    def look(dialog: SheetDialog) -> bool:
        assert dialog.buttons["installer"].text() == "Tout installer" and len(dialog.members) == 2 and "ajouter" not in dialog.buttons
        dialog.buttons["installer"].click()
        return True

    def accept(dialog: ReviewDialog) -> bool:
        assert dialog.title.text() == "Mon jeu" and "2 packs, 2 éléments" in dialog.author.text() and len(dialog.selection) == 2
        return True

    screen.answers = [look, accept]
    tab.open(collected)
    screen.settle()
    assert set(screen.active) == {kit.PANEL, kit.MUSIC} and "Collection « Mon jeu » : 2 packs installés." in tab.banner.label.text()
    screen.window.tabs.setCurrentWidget(page)
    screen.settle()
    assert len(page.installed) == 2 and page.findChild(QPushButton, f"remove:{collected}").text() == "Tout retirer"
    page.findChild(QPushButton, f"remove:{collected}").click()
    screen.settle()
    assert not screen.active and not page.installed and "Collection « Mon jeu » retirée" in page.banner.label.text()


def test_see_one_pack_of_a_collection(screen, collected):
    """Depuis la collection, on peut ouvrir la fiche d'un seul pack et n'installer que lui."""
    tab, seen = screen.window.community_tab, []

    def second(dialog: SheetDialog) -> bool:
        next(iter(dialog.members.values())).click()
        return True

    def alone(dialog: SheetDialog) -> bool:
        seen.append(dialog.windowTitle())
        dialog.buttons["installer"].click()
        return True

    screen.answers = [second, alone, lambda dialog: True]
    tab.open(collected)
    screen.settle()
    assert len(seen) == 1 and seen[0].startswith("Mon jeu : ") and len(screen.active) == 1


def test_compose_a_collection_from_published_packs(screen, server, collected):
    """Une collection peut réunir ses packs et ceux des autres, puis être modifiée."""
    tab = screen.window.community_tab
    tab.order.select(2)
    screen.settle()
    music = next(c.card.id for c in tab.cards.values() if c.card.title.endswith("Musiques"))
    screen.answers = [choose("ajouter")]
    tab.open(music)
    screen.settle()
    assert "mis de côté" in tab.banner.label.text() and set(tab.basket) == {music}

    def compose(dialog: CollectionDialog) -> bool:
        assert dialog.tree.chosen == [music] and not dialog.ok.isEnabled()
        dialog.tree.check(lambda _pack: True)
        dialog.title.setText("Mes préférés")
        dialog.ok.click()
        return True

    screen.answers = [compose]
    tab.btn_collect.click()
    screen.settle()
    made = next(c.card for c in tab.cards.values() if c.card.title == "Mes préférés")
    assert made.collection and made.count == 2 and made.previews == 1 and not tab.basket

    def rename(dialog: CollectionDialog) -> bool:
        assert dialog.title.text() == "Mes préférés" and len(dialog.tree.chosen) == 2
        dialog.title.setText("Mes grands préférés")
        dialog.ok.click()
        return True

    screen.answers = [choose("modifier"), rename]
    tab.open(made.id)
    screen.settle()
    assert (tab.cards[made.id].card.title, tab.cards[made.id].card.version) == ("Mes grands préférés", 2)

    screen.answers = [choose("retirer")]  # un pack retiré disparaît de la collection, sans la casser
    tab.open(music)
    screen.settle()
    sheets = []
    screen.answers = [lambda dialog: sheets.append((len(dialog.members), [x.text() for x in dialog.findChildren(QLabel)])) or False]
    tab.open(made.id)
    screen.settle()
    assert sheets[0][0] == 1 and any("1 pack de cette collection a été retiré" in text for text in sheets[0][1])


@pytest.mark.skipif(bool(REAL), reason="réglage du serveur")
def test_publication_waiting_for_approval(screen, server):
    server.approval = True
    tab = screen.window.community_tab
    screen.replace(kit.PANEL, "vote.png", kit.plate(120, 60, "#ff0000"))
    screen.apply()
    screen.window.tabs.setCurrentWidget(tab)
    screen.settle()
    screen.answers = [fill("Procès rouge")]
    tab.btn_publish.click()
    screen.settle()
    assert "validé par l'administrateur" in tab.banner.label.text() and "« Procès rouge » est en ligne" in tab.banner.label.text()
    assert next(iter(tab.cards.values())).badge.text() == "En attente de validation"


# --------------------------------------------------------------------------- adresse, clé, fiches


def test_not_open_yet(qapp, ready_window, monkeypatch, web):  # noqa: F811
    """Tant que l'adresse n'est pas publiée, l'onglet l'explique et l'échange de fichiers reste possible."""
    monkeypatch.setattr(community_api, "UPDATE_REPOSITORY", "compte/depot")
    answers = {"value": NetworkError("introuvable", status=404)}
    monkeypatch.setattr(community_api, "fetch_pages", lambda urls, _cancel=None: {u: answers["value"] for u in urls})
    run = lambda *a: place_job(*a)(Reporter(), CancelToken())  # noqa: E731
    assert run("", "").message == NOT_OPEN
    answers["value"] = '{"adresse": "", "message": "Ouverture en janvier."}'
    assert run("", "https://ancienne.exemple").message == "Ouverture en janvier."
    answers["value"] = '{"adresse": "https://workshop.exemple/"}'
    assert run("", "").address == "https://workshop.exemple"
    answers["value"] = '{"adresse": "http://pas-chiffre.exemple"}'
    assert not run("", "").address
    answers["value"] = NetworkError("hors connexion")
    assert run("", "https://connue.exemple").address == "https://connue.exemple" and "Internet" in run("", "").message
    assert run("https://essai.exemple", "").address == "https://essai.exemple"
    tab = ready_window.community_tab
    ready_window.tabs.setCurrentWidget(tab)
    assert pump(qapp, lambda: tab.place is not None)
    assert tab.views.currentIndex() == 0 and not tab.btn_publish.isEnabled() and tab.retry.isVisible()


def test_addresses():
    for good in ("https://a.workers.dev", "https://a.b/c", "http://127.0.0.1:8787", "http://localhost"):
        assert clean_address(good + "/") == good
    for bad in ("http://a.dev", "a.dev", "javascript:x", "https://a dev", "file:///c:/x", ""):
        assert clean_address(bad) == ""


def test_author_key(tmp_path):
    assert author_key(tmp_path) == ""
    key = author_key(tmp_path, create=True)
    assert len(key) == 64 and author_key(tmp_path) == key == author_key(tmp_path, create=True)
    save_key(tmp_path, "AB" * 32)
    assert author_key(tmp_path) == "ab" * 32
    with pytest.raises(SamError):
        save_key(tmp_path, "trop court")


def test_description_of_a_pack():
    source = PackSource("Yuma", "123", "x")
    pack = Pack("T", "A", "D", [
        PackItem(MODEL, source, "c", "Chihiro Fujisaki", ("",)), PackItem(SPRITE, source, "c", "Chihiro Fujisaki", ("",), slot="ct_sprite:3"),
        PackItem(SPRITE, source, "c", "Chihiro Fujisaki", ("",), slot="ct_argue:1"), PackItem(RESOURCE, source, path=kit.VOICE),
    ], id="0" * 32)
    data = described(pack, 20 * 1024 * 1024, "f" * 64, 1)
    assert data["kinds"] == ["modele", "sprites", "interruption", "voix"] and set(data["kinds"]) <= set(CATEGORIES)
    assert data["characters"] == ["Chihiro Fujisaki"] and data["parts"] == 3
    assert data["items"][3] == {"group": "Voix de Monokuma", "title": "Annonce : temps libre 1 (Partie)"}


def test_strange_answers_are_ignored():
    good = {"id": "a" * 32, "title": "Bien", "author": "x", "version": 1, "size": 10}
    page = load_page({"packs": [good, {"id": "../.."}, None, good | {"size": 10**12}, good | {"id": "b" * 32, "kinds": ["virus", "voix"]}], "more": 1})
    assert [c.id[0] for c in page.cards] == ["a", "b"] and page.cards[1].kinds == ("voix",) and page.more
    assert isinstance(Card.load(good).contents, str)
