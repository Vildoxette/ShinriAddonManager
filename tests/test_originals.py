"""« Enregistrer l'original » : la copie est fidèle, rien n'est écrit chez Steam, et une image seulement recoloriée garde sa place."""

from __future__ import annotations

import gc
import os
import weakref

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage  # noqa: E402

from shinri_addon_manager.core.errors import OperationCancelled, SamError  # noqa: E402
from shinri_addon_manager.core.game_files import load_catalog  # noqa: E402
from shinri_addon_manager.core.images import opaque_box, read_image, to_png, to_rgba  # noqa: E402
from shinri_addon_manager.core.originals import (  # noqa: E402
    Original, original_data, plain_name, refuse_game_folders, save_original, save_originals,
)
from shinri_addon_manager.core.placement import Tweak  # noqa: E402
from shinri_addon_manager.core.replacements import Origin  # noqa: E402
from shinri_addon_manager.core.reporter import CancelToken, Reporter  # noqa: E402
from shinri_addon_manager.core.sprite_builder import SpriteBuilder, SpriteSource, load_preview  # noqa: E402
from shinri_addon_manager.core.sprites import Slot, name_slots  # noqa: E402

from . import gamekit as kit  # noqa: E402


@pytest.fixture
def catalog(steam):
    kit.install_game(steam, argues=2)
    kit.install_resources(steam)
    return load_catalog([steam.workshop], steam.addons.parent)[1]


def recoloured(data: bytes) -> bytes:
    """Le même dessin dans une autre couleur, comme le ferait le joueur : la transparence ne bouge pas."""
    image = read_image(data).convertToFormat(QImage.Format.Format_ARGB32)
    for y in range(image.height()):
        for x in range(image.width()):
            colour = image.pixelColor(x, y)
            image.setPixelColor(x, y, QColor(colour.blue(), 255 - colour.red(), colour.green(), colour.alpha()))
    return to_png(image)


def test_the_copy_is_faithful(catalog, steam, tmp_path):
    """L'image à sa vraie taille et avec sa transparence, au point près. Le son tel quel. Et rien ne change chez Steam."""
    before = kit.snapshot(steam.workshop)
    path = f"{kit.KOTOKO_SPRITES}/ct_sprite_1.vtf"
    source = catalog.game.source(path)
    expected = load_preview(source, path, 1 << 16)
    copy = save_original(catalog.game, Original(path, "Kotoko - Expression 1"), tmp_path / "Kotoko.png")
    image = read_image(copy.read_bytes())
    assert (image.width(), image.height()) == (expected.width(), expected.height()) and to_rgba(image) == to_rgba(expected)
    assert image.hasAlphaChannel() and opaque_box(image) == opaque_box(expected)
    voice = Original(kit.VOICE, "Annonce")
    assert voice.file == "Annonce.mp3" and original_data(catalog.game, kit.VOICE) == catalog.game.read(kit.VOICE)
    assert original_data(catalog.game, kit.PANEL) == catalog.game.read(kit.PANEL)  # déjà en PNG : le fichier lui-même
    assert kit.snapshot(steam.workshop) == before and not list(tmp_path.glob("*.sam_tmp"))
    with pytest.raises(SamError, match="introuvable"):
        original_data(catalog.game, "materials/absent.vtf")


def test_nothing_is_written_in_the_game(steam, tmp_path):
    for place in (steam.workshop / "copie.png", steam.addons / "sous" / "copie.png"):
        with pytest.raises(SamError, match="autre dossier"):
            refuse_game_folders(place, [steam.workshop, steam.addons.parent])
    refuse_game_folders(tmp_path / "copie.png", [steam.workshop, steam.addons.parent])


def test_all_at_once(catalog, tmp_path):
    """Un nouveau dossier à chaque fois, jamais deux fichiers du même nom, et un fichier illisible n'arrête pas les autres."""
    paths = [f"{kit.KOTOKO_SPRITES}/ct_sprite_{n}.vtf" for n in (1, 2, 3)]
    wanted = [Original(paths[0], "Image"), Original(paths[1], "image"), Original(paths[2], "Autre : 3 ?"), Original("absent.vtf", "Perdue")]
    first = save_originals(catalog.game, wanted, tmp_path, "Kotoko / Utsugi", Reporter(), CancelToken())
    assert first.folder.name == "Kotoko Utsugi" and first.failed == ["Perdue"]
    assert sorted(p.name for p in first.folder.iterdir()) == ["Autre 3.png", "Image.png", "image (2).png"]
    second = save_originals(catalog.game, wanted[:1], tmp_path, "Kotoko / Utsugi", Reporter(), CancelToken())
    assert second.folder != first.folder and len(list(first.folder.iterdir())) == 3
    with pytest.raises(SamError, match="Aucun"):
        save_originals(catalog.game, wanted[3:], tmp_path, "Vide", Reporter(), CancelToken())
    assert not (tmp_path / "Vide").exists()


def test_cancelling_leaves_nothing(catalog, tmp_path):
    cancel = CancelToken()

    class Impatient(Reporter):
        def progress(self, fraction: float, message: str = "") -> None:
            if fraction >= 0.25:
                cancel.cancel()

    wanted = [Original(f"{kit.KOTOKO_SPRITES}/ct_sprite_{n}.vtf", f"Image {n}") for n in (1, 2, 3, 4)]
    with pytest.raises(OperationCancelled):
        save_originals(catalog.game, wanted, tmp_path, "Kotoko", Impatient(), cancel)
    assert not (tmp_path / "Kotoko").exists()


def test_names():
    assert plain_name('  a/b:c*?"<>|  .') == "a b c" and plain_name("...") == "Original"
    names = ["Expression 9 - ct_sprite_9.png", "Visuel d'interruption 2 - ct_argue_2.png", "kotoko 3.png"]
    assert name_slots(names) == [(Slot("ct_sprite", 9), True), (Slot("ct_argue", 2), True), (Slot("ct_sprite", 3), False)]


def test_an_image_is_never_taken_for_a_forgotten_one(catalog):
    """Une image lue est retrouvée par son identité en mémoire : tant qu'elle peut resservir, cette identité ne doit pas être
    redonnée à une autre image."""
    character = next(c for c in catalog.characters if c.id == kit.KOTOKO)
    builder = SpriteBuilder(catalog.game, catalog.characters, character.base)
    slot = Slot("ct_sprite", 1)
    source = SpriteSource(original_data(catalog.game, builder.target.images[slot]), Origin("a.png"))
    builder.frame(slot, source)
    kept = weakref.ref(source)
    del source
    gc.collect()
    assert kept() is not None


def test_a_recoloured_original_keeps_its_place(catalog):
    """Enregistrée, recoloriée, remise : même place et même taille au point près, quelle que soit l'image."""
    character = next(c for c in catalog.characters if c.id == kit.KOTOKO)
    builder = SpriteBuilder(catalog.game, catalog.characters, character.base)
    target = builder.target
    slots = [slot for slot in target.images if slot.kind in ("ct_sprite", "ct_argue")]
    assert len({slot.kind for slot in slots}) == 2
    for slot in slots:
        assert name_slots([target.copy_name(slot) + ".png"]) == [(slot, True)]
        data = original_data(catalog.game, target.images[slot])
        source = SpriteSource(recoloured(data), Origin("recolorié.png"))
        framing, original = builder.frame(slot, source), read_image(data)
        placement = framing.placement
        assert framing.tweak == Tweak() and placement.size == (original.width(), original.height()), slot
        assert abs(placement.zoom - 1) < 1e-6 and abs(placement.x) < 0.01 and abs(placement.y) < 0.01, slot
        seen = builder.render(slot, source, 1 << 16).image
        assert (seen.width(), seen.height()) == (original.width(), original.height())
        assert all(abs(a - b) <= 1 for a, b in zip(opaque_box(seen), opaque_box(original)))
