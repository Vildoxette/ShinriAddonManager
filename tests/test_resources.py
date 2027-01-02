"""Musiques, voix, sons, textures et images du jeu : les trouver, les remplacer une par une, et revenir à l'original."""

from __future__ import annotations

import gc
import io
import os
import weakref
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("soundfile")

import numpy as np  # noqa: E402
import soundfile  # noqa: E402

from shinri_addon_manager.core.content import FolderContent, GmaContent  # noqa: E402
from shinri_addon_manager.core.errors import InstallError, OperationCancelled, SamError  # noqa: E402
from shinri_addon_manager.core.game_files import GameFiles, load_catalog  # noqa: E402
from shinri_addon_manager.core.images import from_rgba, opaque_box, read_image  # noqa: E402
from shinri_addon_manager.core.overrides import ResourceEngine, active_resources, resource_changes  # noqa: E402
from shinri_addon_manager.core.priority import is_replacement  # noqa: E402
from shinri_addon_manager.core.replacements import Origin  # noqa: E402
from shinri_addon_manager.core.reporter import CancelToken  # noqa: E402
from shinri_addon_manager.core.resource_builder import Fit, ResourceBuilder, ResourceOrder, ResourceSource  # noqa: E402
from shinri_addon_manager.core.resource_names import describe, reread  # noqa: E402
from shinri_addon_manager.core.resources import Kind, Resource, ResourceIndex, build_index, kind_of  # noqa: E402
from shinri_addon_manager.core.sounds import convert, duration, matching_gain, read_sound, resampled, without_tags  # noqa: E402
from shinri_addon_manager.core.vtf import decode_file, read_info  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .test_i18n import speaking  # noqa: E402

MINE = Origin("mon fichier")


def test_files_of_a_folder_without_its_neighbours():
    game = GameFiles()
    game._index = dict.fromkeys((  # type: ignore[assignment]
        "models/b/x.mdl", "models/a0/x.mdl", "models/a/c/d.mdl", "models/a-1/x.mdl", "models/a.mdl", "models/a/b.mdl", "sound/x.mp3",
    ))
    assert game.under("models/a") == game.under("models/a/") == ["models/a/b.mdl", "models/a/c/d.mdl"]
    assert game.under("models") == sorted(name for name in game._index if name.startswith("models/"))
    assert game.under("sound") == ["sound/x.mp3"] and game.under("model") == game.under("zzz") == game.under("") == []


@pytest.fixture
def game(steam):
    kit.install_game(steam)
    kit.install_resources(steam)
    garrysmod = steam.addons.parent
    menu = garrysmod / "materials" / "st" / "menu"
    menu.mkdir(parents=True)
    (menu / "Logo.png").write_bytes(kit.plate(80, 40, "#ffffff", (10, 10, 70, 30)))
    (menu.parent.parent / "spawnicons").mkdir()
    (menu.parent.parent / "spawnicons" / "a.png").write_bytes(b"x")
    catalog = load_catalog([steam.workshop], garrysmod)[1]
    index = build_index(catalog, garrysmod)
    return SimpleNamespace(steam=steam, index=index, addons=steam.addons, engine=ResourceEngine(steam.addons))


def apply(game, *orders: ResourceOrder, cancel: CancelToken | None = None):
    changes, files = ResourceBuilder(game.index, cancel=cancel).build(orders)
    return game.engine.apply(game.engine.plan(changes, files))


def mine(data: bytes, name: str) -> ResourceSource:
    return ResourceSource(data, Origin(name, "", name))


def placed(game, path: str) -> bytes:
    found = [p for p in sorted(game.addons.iterdir()) if p.joinpath(*path.split("/")).is_file()]
    assert len(found) == 1 and is_replacement(found[0].name)
    return found[0].joinpath(*path.split("/")).read_bytes()


# --------------------------------------------------------------------------- trouver


def test_index_lists_real_files_by_category(game):
    kinds = {r.path: r.kind for r in game.index.resources}
    assert kinds[kit.MUSIC] is Kind.MUSIC and kinds[kit.VOICE] is Kind.VOICE and kinds[kit.CLICK] is Kind.SOUND
    assert kinds[kit.HUD] is Kind.HUD and kinds[kit.PANEL] is Kind.TRIAL and kinds[kit.ITEM] is Kind.ITEMS
    assert kinds["materials/st/menu/logo.png"] is Kind.MENUS  # fichier posé dans le dossier du jeu
    assert kind_of("materials/models/danganronpa/monokuma/body.vtf") is Kind.TEXTURES  # une image n'est jamais une voix
    assert kind_of("sound/dro/st_monokuma_rire.mp3") is Kind.VOICE
    assert not any("spawnicons" in p or p.endswith("_n.vtf") or "sprites/characters" in p for p in kinds)


JABBERWOCK = {
    "sound/dro/voice/jabberwock/st_monokuma_jb_broadcast_new_island.mp3": (Kind.VOICE, "Annonce : nouvelle île", "Île Jabberwock"),
    "sound/dro/voice/en/jabberwock/st_monokuma_jb_happyend_win.mp3": (Kind.VOICE, "Fin heureuse : réussie", "Île Jabberwock (voix anglaise)"),
    "sound/dro/vehicles/tractor01_horn.wav": (Kind.SOUND, "Tracteur : klaxon", "Véhicules"),
    "sound/dro/vehicles/streams/scooter/throttle_1.wav": (Kind.SOUND, "Accélération 1", "Véhicules › Moteurs › Scooter"),
    "sound/glide/horns/car_horn_light_1.wav": (Kind.SOUND, "Klaxon léger 1", "Véhicules › Klaxons"),
    "materials/dro/dr2/models/entities/echokey_diffuse.vtf": (Kind.ITEMS, "Echokey diffuse", "Île Jabberwock › Objets"),
    "materials/dro/models/vehicles/golfcar/golfcar_paint.vtf": (Kind.TEXTURES, "Golfcar paint", "Véhicules › Voiturette"),
    "materials/dro/dr2/beach/sand_01.vtf": (Kind.TEXTURES, "Sand 01", "Île Jabberwock › Plage"),
    "materials/carte_inconnue/mur.vtf": (Kind.TEXTURES, "Mur", "carte inconnue"),  # dossier d'une carte à venir
    "materials/carte_inconnue/panneau.png": (Kind.OTHER, "Panneau", "carte inconnue"),
}


ITEMS = {
    "materials/dro/icons/semi_real/weapon_axe_2_bloody.vtf": ("Hache d'incendie 2 (sang)", "Icônes des objets"),
    "materials/dro/icons/semi_real/equip_gloves_3_broken_tar.png": ("Gants jetables déchirés (goudron)", "Icônes des objets"),
    "materials/dro/icons/semi_real/evidence_10.vtf": ("Preuve 10", "Icônes des objets"),
    "materials/dro/icons/semi_real/weapon_new_thing_4.vtf": ("Weapon new thing 4", "Icônes des objets"),  # objet à venir
    "models/weapons/tfa_nmrih/v_me_axe_fire.mdl": ("Hache d'incendie", "Dans vos mains"),
    "models/weapons/tfa_nmrih/w_fa_m16a4_carryhandle.mdl": ("M16A4 (poignée)", "Vu par les autres"),
    "models/dro/dr2/entities/echokey.mdl": ("Clé d'écho", "Île Jabberwock"),
    "models/dro/items/key_02/key_02.mdl": ("Clé 2", "Objets › key 02"),
    "models/dro/props/f4_cryopod.mdl": ("F4 cryopod", "Décor"),
    "sound/dro/other/axe_hit.wav": ("Axe hit", "Divers"),  # ces noms ne valent que pour les objets eux-mêmes
}


@pytest.mark.parametrize("path, expected", ITEMS.items())
def test_items_have_the_names_of_the_game(path, expected):
    assert describe(path) == expected
    with speaking("en"):
        wanted = describe(path)
        assert reread(f"{expected[0]} ({expected[1]})") == f"{wanted[0]} ({wanted[1]})"


def test_names_in_other_languages():
    with speaking("en"):
        assert describe("materials/dro/icons/semi_real/weapon_axe_2_bloody.vtf") == ("Fire Axe 2 (blood)", "Item icons")
    with speaking("ru"):
        assert describe("models/weapons/tfa_nmrih/w_me_fubar.mdl")[0] == "Монтировка-гвоздодёр"


def test_what_the_island_update_brought_is_sorted_and_named(game):
    plane = "sound/glide/helicopters/rotor.wav"  # « Glide » contient aussi des hélicoptères, que le jeu n'utilise pas
    game.steam.add_gma("3865021663", {path: b"x" for path in (*JABBERWOCK, plane)}, title="Islands Map Content @ ST")
    index = build_index(load_catalog([game.steam.workshop], game.addons.parent)[1], game.addons.parent)
    known = {r.path: r for r in (*index.resources, *index.withheld)}
    for path, expected in JABBERWOCK.items():
        found = known[path]
        assert (found.kind, found.title, found.place) == expected
        assert index.get(path) is found
    assert index.get(plane) is None and [r.path for r in index.find("jabberwock annonce")] == [next(iter(JABBERWOCK))]


def test_search(game):
    find = lambda *a: [r.path for r in game.index.find(*a)]  # noqa: E731
    assert find("temps libre") == [kit.VOICE, kit.VOICE_EN] and find("TEMPS   libre 1", Kind.VOICE) == [kit.VOICE, kit.VOICE_EN]
    assert find("breaktime") == [kit.VOICE, kit.VOICE_EN] and find("clic", Kind.SOUND) == [kit.CLICK]
    assert find("debat croise kaguya") == find("rebuttal kaguya") == [kit.MUSIC] and find("introuvable") == [] and find("temps", Kind.MUSIC) == []


def test_names_come_before_sections_in_a_search():
    rows = [Resource(f"sound/{n}.wav", Kind.SOUND, title, place) for n, (title, place) in enumerate([
        ("Coup de crosse", "Armes à feu"), ("Cocktail Molotov : feu", "Armes à feu"), ("Explosion", "Feu et explosions"), ("Feu : flammes", "Divers"),
    ])]
    index = ResourceIndex(rows)
    assert [r.title for r in index.find("feu")] == ["Cocktail Molotov : feu", "Feu : flammes", "Coup de crosse", "Explosion"]
    assert [r.title for r in index.find("feu explosion")] == ["Explosion"] and index.find("") == rows == index.find("", Kind.SOUND)


def test_versions_of_a_resource(game):
    versions = lambda path: [r.path for r in game.index.variants(game.index.get(path))]  # noqa: E731
    assert versions(kit.HUD) == [kit.HUD_UHD] and versions(kit.HUD_UHD) == [kit.HUD]  # UHD
    assert versions(kit.ITEM) == [kit.ITEM_PNG]  # même icône, autre format
    assert versions(kit.VOICE) == [kit.VOICE_EN] and versions(kit.MUSIC) == []


def test_advanced_mode(game):
    found, known = game.index.locate(r'"C:\Jeux\Shinri Trial Host\garrysmod\materials\st\menu\Logo.png"')
    assert known and found.path == "materials/st/menu/logo.png"
    assert game.index.locate("dro/bgm/nouvelle.mp3") == (game.index.locate("sound/dro/bgm/nouvelle.mp3")[0], False)
    with pytest.raises(InstallError, match="Kotoko Utsugi"):
        game.index.locate(f"{kit.KOTOKO_SPRITES}/ct_sprite_1.vtf")
    for wrong in ("../../x.png", "materials/../x.png", "lua/autorun/x.lua", "sound/x.png", "materials/x.mp3", "materials/a:b.png", ""):
        with pytest.raises(InstallError):
            game.index.locate(wrong)


# --------------------------------------------------------------------------- images


def test_icon_takes_the_place_of_the_original(game):
    """Un dessin entouré de vide, sur une image dix fois plus grande : même place et même taille que l'icône d'origine."""
    apply(game, ResourceOrder(kit.HUD, mine(kit.plate(900, 700, "#ff0000", (500, 60, 700, 360)), "pomme.png")))
    image = read_image(placed(game, kit.HUD))
    assert (image.width(), image.height()) == (40, 40)
    left, top, right, bottom = opaque_box(image)
    assert abs(top - 5) <= 1 and abs(bottom - 35) <= 1 and abs(left - 10) <= 1 and abs(right - 30) <= 1
    assert image.pixelColor(20, 20).red() > 240 and image.pixelColor(2, 2).alpha() == 0


def test_a_file_is_never_taken_for_a_forgotten_one(game):
    """Une image ou un son lu est retrouvé par son identité en mémoire : elle ne doit pas être redonnée à un autre fichier."""
    builder = ResourceBuilder(game.index)
    picture, sound = mine(kit.plate(8, 8, "#ff0000"), "a.png"), mine(kit.sound(0.1), "a.wav")
    builder.frame(kit.PANEL, picture, Fit.AUTO)
    builder.sound(sound)
    kept = weakref.ref(picture), weakref.ref(sound)
    del picture, sound
    gc.collect()
    assert all(one() is not None for one in kept)


def test_uhd_version_keeps_its_own_size(game):
    source = mine(kit.plate(300, 450, "#0000ff"), "photo.jpg")
    apply(game, ResourceOrder(kit.HUD, source), ResourceOrder(kit.HUD_UHD, source))
    assert read_image(placed(game, kit.HUD)).width() == 40 and read_image(placed(game, kit.HUD_UHD)).width() == 160


@pytest.mark.parametrize("fit, blue, transparent", [(Fit.AUTO, 1.0, 0.0), (Fit.FILL, 1.0, 0.0), (Fit.WHOLE, 0.25, 0.75), (Fit.STRETCH, 1.0, 0.0)])
def test_ways_to_fill_a_panel(game, fit, blue, transparent):
    apply(game, ResourceOrder(kit.PANEL, mine(kit.plate(100, 200, "#0000ff"), "p.png"), fit))
    image = read_image(placed(game, kit.PANEL))
    assert (image.width(), image.height()) == (120, 60)
    pixels = [image.pixelColor(x, y) for x in range(0, 120, 3) for y in range(0, 60, 3)]
    assert abs(sum(c.alpha() > 200 and c.blue() > 200 for c in pixels) / len(pixels) - blue) < 0.05
    assert abs(sum(c.alpha() < 20 for c in pixels) / len(pixels) - transparent) < 0.05


def test_texture_keeps_the_settings_of_the_original(game):
    apply(game, ResourceOrder(kit.ITEM, mine(kit.plate(50, 50, "#00ff00"), "arc.png")))
    data = placed(game, kit.ITEM)
    original = read_info(game.index.source(kit.ITEM).read(kit.ITEM))
    info = read_info(data)
    assert (info.width, info.height, info.compressed, info.levels) == (64, 64, original.compressed, original.levels)
    width, height, pixels = decode_file(data)
    image = from_rgba(width, height, pixels)
    assert image.pixelColor(32, 32).green() > 230 and image.pixelColor(1, 1).alpha() < 20


def test_file_made_for_this_resource_is_copied_as_is(game):
    icon = kit.plate(64, 64, "#123456")
    path = game.steam.add_gma("900", {kit.ITEM_PNG: icon, kit.CLICK: game.index.source(kit.CLICK).read(kit.CLICK)}, title="Icônes")
    addon, builder = GmaContent(path), ResourceBuilder(game.index)
    source = ResourceSource((addon, kit.ITEM_PNG), Origin("Icônes", "900", kit.ITEM_PNG))
    assert builder.usual_fit(kit.ITEM_PNG, source) is Fit.AS_IS and builder.usual_fit(kit.HUD, source) is Fit.AUTO
    apply(game, ResourceOrder(kit.ITEM_PNG, source, Fit.AS_IS))
    assert placed(game, kit.ITEM_PNG) == icon
    with pytest.raises(InstallError, match="converti"):
        builder.build([ResourceOrder(kit.ITEM, source, Fit.AS_IS)])


def test_wrong_files_are_refused(game):
    for path, source in (
        (kit.HUD, mine(kit.sound(), "voix.mp3")), (kit.VOICE, mine(kit.plate(9, 9, "#fff"), "a.png")),
        (kit.HUD, mine(b"n'importe quoi", "a.png")), (kit.VOICE, mine(b"n'importe quoi", "a.mp3")),
        (kit.HUD, mine(kit.plate(9, 9, "#fff", (0, 0, 0, 0)), "vide.png")),
    ):
        with pytest.raises(SamError):
            apply(game, ResourceOrder(path, source))
    assert active_resources(game.addons) == [] and not [p for p in game.addons.iterdir() if p.name.startswith("!!")]


# --------------------------------------------------------------------------- sons


def level(data: bytes) -> float:
    return read_sound(data).info.loudness


@pytest.mark.parametrize("path, kind, rate, channels", [
    (kit.VOICE, "MP3", 44100, 2), (kit.TICK, "WAV", 22050, 1), (kit.CLICK, "OGG", 44100, 2),
])
def test_sound_gets_the_format_and_volume_of_the_original(game, path, kind, rate, channels):
    apply(game, ResourceOrder(path, mine(kit.sound(0.7, rate=48000, kind="FLAC", level=0.05, pitch=600), "voix.flac")))
    data = placed(game, path)
    info = read_sound(data).info
    assert (info.kind, info.rate, info.channels) == (kind, rate, channels) and abs(info.seconds - 0.7) < 0.08
    assert abs(level(data) - level(game.index.source(path).read(path))) < 1.5
    samples = read_sound(data).samples[:, 0]
    peak = np.argmax(np.abs(np.fft.rfft(samples))) * rate / len(samples)
    assert abs(peak - 600) < 6  # ni accéléré, ni ralenti


def test_volume_can_be_left_alone(game):
    quiet = kit.sound(0.6, kind="FLAC", level=0.02)
    apply(game, ResourceOrder(kit.VOICE, mine(quiet, "doux.flac"), level=False))
    assert abs(level(placed(game, kit.VOICE)) - level(quiet)) < 1 and resource_changes(game.addons)[kit.VOICE].gain == 0


def test_suitable_sound_is_not_recompressed(game):
    ready = kit.sound(0.6, pitch=300)
    tagged = b"ID3\x03\x00\x00\x00\x00\x02\x00" + bytes(256) + ready + b"TAG" + bytes(125)
    apply(game, ResourceOrder(kit.VOICE, mine(tagged, "pret.mp3")))
    assert placed(game, kit.VOICE) == ready == without_tags(tagged)


def test_loud_sound_never_saturates():
    loud, soft = read_sound(kit.sound(level=0.98, kind="WAV")), read_sound(kit.sound(level=0.01, kind="WAV"))
    assert matching_gain(soft.info, loud.info) <= 20
    louder = convert(soft, loud.info, ".wav", 80.0)
    assert np.abs(read_sound(louder).samples).max() <= 0.98


def test_resampling_is_exact():
    for rate, wanted in ((48000, 44100), (22050, 44100), (44100, 22050), (8000, 44100)):
        time = np.arange(rate) / rate
        out = resampled(np.sin(2 * np.pi * 500 * time).astype(np.float32)[:, None], rate, wanted)
        assert len(out) == wanted
        expected = np.sin(2 * np.pi * 500 * np.arange(wanted) / wanted)
        assert np.abs(out[:, 0] - expected)[400:-400].max() < 1e-3


def test_durations():
    assert [duration(v) for v in (0.42, 1, 59.6, 125)] == ["0,4 s", "0:01", "1:00", "2:05"]


# --------------------------------------------------------------------------- mise en place et restauration


def test_each_resource_is_restored_separately(game):
    before = kit.snapshot(game.steam.workshop)
    apply(game, ResourceOrder(kit.VOICE, mine(kit.sound(), "a.mp3")), ResourceOrder(kit.HUD, mine(kit.plate(9, 9, "#f00"), "b.png")))
    apply(game, ResourceOrder(kit.MUSIC, mine(kit.sound(2), "c.mp3")))
    first = placed(game, kit.VOICE)
    assert set(resource_changes(game.addons)) == {kit.VOICE, kit.HUD, kit.MUSIC}
    result = game.engine.restore([kit.MUSIC])
    assert "Rebuttal Kaguya" in result.message
    assert placed(game, kit.VOICE) == first and set(resource_changes(game.addons)) == {kit.VOICE, kit.HUD}
    game.engine.restore([kit.HUD])
    assert [p.name for p in game.addons.iterdir() if p.name.startswith("!!")] == ["!!ressource_sons"]
    game.engine.restore([kit.VOICE])
    assert not [p for p in game.addons.iterdir() if p.name.startswith("!!")]
    with pytest.raises(InstallError, match="déjà celle d'origine"):
        game.engine.restore([kit.VOICE])
    assert kit.snapshot(game.steam.workshop) == before


def test_conflict_is_announced(game):
    apply(game, ResourceOrder(kit.HUD, mine(kit.plate(9, 9, "#f00"), "rouge.png")))
    other = game.addons / "mes_icones" / "materials" / "dro" / "sprites" / "hud2" / "stats"
    other.mkdir(parents=True)
    (other / "apple_icon.png").write_bytes(b"x")
    changes, files = ResourceBuilder(game.index).build([ResourceOrder(kit.HUD, mine(kit.plate(9, 9, "#0f0"), "vert.png"))])
    plan = game.engine.plan(changes, files)
    text = " ".join(plan.details())
    assert "rouge.png" in text and "mes_icones" in text and "passera devant" in text
    game.engine.apply(plan)
    assert read_image(FolderContent(game.addons / "!!ressource_images").read(kit.HUD)).pixelColor(20, 20).green() > 200


def test_failure_changes_nothing(game, monkeypatch):
    apply(game, ResourceOrder(kit.VOICE, mine(kit.sound(), "a.mp3")))
    before = kit.snapshot(game.addons)
    from shinri_addon_manager.core import folder_swap

    calls = []

    def refuse(source, target):
        calls.append(target)
        if len(calls) == 3:
            raise PermissionError(13, "occupé")
        os.rename(source, target)

    monkeypatch.setattr(folder_swap, "rename_with_retry", refuse)
    with pytest.raises(InstallError, match="rien n'a été changé"):
        apply(game, ResourceOrder(kit.VOICE, mine(kit.sound(1), "b.mp3")), ResourceOrder(kit.HUD, mine(kit.plate(9, 9, "#f00"), "b.png")))
    assert kit.snapshot(game.addons) == before
    token = CancelToken()
    token.cancel()
    with pytest.raises(OperationCancelled):
        apply(game, ResourceOrder(kit.VOICE, mine(kit.sound(1), "b.mp3")), cancel=token)
    assert kit.snapshot(game.addons) == before


def test_file_added_by_hand_survives(game):
    apply(game, ResourceOrder(kit.VOICE, mine(kit.sound(), "a.mp3")))
    note = game.addons / "!!ressource_sons" / "lisez-moi.txt"
    note.write_text("à moi", encoding="utf-8")
    result = game.engine.restore([kit.VOICE])
    assert note.read_text(encoding="utf-8") == "à moi" and result.kept == ["!!ressource_sons"]


def test_unknown_original(game):
    """Fichier que le jeu chargera peut-être : l'image garde ses dimensions, le son un format courant."""
    apply(
        game, ResourceOrder("materials/nouveau/fond.vtf", mine(kit.plate(201, 99, "#f00"), "a.png")),
        ResourceOrder("sound/lobby/nouveau.ogg", mine(kit.sound(rate=48000, kind="WAV"), "a.wav")),
    )
    info = read_info(placed(game, "materials/nouveau/fond.vtf"))
    assert (info.width, info.height) == (200, 100)
    with soundfile.SoundFile(io.BytesIO(placed(game, "sound/lobby/nouveau.ogg"))) as file:
        assert (file.format, file.samplerate, file.channels) == ("OGG", 44100, 2)
