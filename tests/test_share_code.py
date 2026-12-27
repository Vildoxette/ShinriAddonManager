"""Partager sans serveur : codes et collections en un seul fichier."""

from __future__ import annotations

import json
import os
import zipfile

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("soundfile")

from shinri_addon_manager.core.bundles import MAX_PACKS, Bundle, is_bundle, read_bundle, write_bundle  # noqa: E402
from shinri_addon_manager.core.errors import SamError  # noqa: E402
from shinri_addon_manager.core.packs import MODEL, RESOURCE, SPRITE, InvalidPackError, Pack, PackItem, PackSource, PackWriter, new_id, open_pack  # noqa: E402
from shinri_addon_manager.core.placement import Framing, Measure, Placement, Tweak  # noqa: E402
from shinri_addon_manager.core.replacements import Origin, active_replacements  # noqa: E402
from shinri_addon_manager.core.share_code import (  # noqa: E402
    ONE_MESSAGE, PREFIX, InvalidCodeError, Shared, decode, encode, find, fits,
)
from shinri_addon_manager.core.sound_edit import Cut, SoundEdit  # noqa: E402
from shinri_addon_manager.core.sprite_builder import SpriteSource  # noqa: E402
from shinri_addon_manager.core.sprites import Slot  # noqa: E402
from shinri_addon_manager.gui.pack_jobs import Export, apply_job, arrival_job, bundle_job, code_job, review_job  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .test_packs import FIRST, SOUND_ADDON, SPRITES_ADDON, Pc, creator, qapp_core  # noqa: E402,F401

pytestmark = pytest.mark.usefixtures("qapp_core")

YUMA = PackSource("Yuma Kokohead Sprites | ST", "3774551719", "materials/dro/sprites/taburetka/yumakokohead/yuma kokohead/ct_sprite_3.png")
MODEL_3D = PackSource("Rain Code - Mini Pack", "3262304138", "models/raincode/yuma/yuma.mdl")
VOICE = PackSource("Voix", "3800000103", "sound/x/bonjour.mp3")


def framing(number: int = 0) -> Framing:
    tweak = Tweak(1.25, -12.5, 8.0, True) if number % 2 else Tweak()
    return Framing(Placement(0.601234, 39.5 + number, -57.25, (1024, 2048), (516.3, 308.9)), tweak, Measure(310.5, 1420.0, hat=355.5))


def everything() -> list[PackItem]:
    return [
        PackItem(MODEL, MODEL_3D, "character1_5", "", ("", "skin1_5_1"), ("", ""), accessories=((2, 0, True), (3, 2, False))),
        PackItem(SPRITE, YUMA, "character1_5", "", ("",), ("",), "ct_sprite:3", framing=framing()),
        PackItem(SPRITE, YUMA, "character1_5", "", ("",), ("",), "ct_sprite:4", icon=YUMA, framing=framing(1)),
        PackItem(SPRITE, YUMA, "character1_5", "", ("",), ("",), "hud_ico"),
        PackItem(RESOURCE, VOICE, path="sound/dro/bgm/x.mp3", gain=-4.25, edit=SoundEdit((Cut(0.5, 1.25), Cut(3.0, 4.5)), 0.1, 0.5)),
        PackItem(RESOURCE, VOICE, path="materials/dro/sprites/hud2/x.png", fit="remplir", framing=framing(2)),
    ]


# --------------------------------------------------------------------------- le code


def test_everything_survives_the_trip():
    code = encode(Shared("Yuma à la place de Chihiro", "Vildox", "Avec son chapeau « été »", [Pack("Yuma", "Vildox", items=everything())]))
    assert code.startswith(PREFIX) and code.isalnum() and len(code) < 800
    got = decode(code)
    assert (got.title, got.author, got.description, got.collection) == ("Yuma à la place de Chihiro", "Vildox", "Avec son chapeau « été »", False)
    assert got.packs[0].items == everything() and got.packs[0].title == got.title
    assert decode(code).packs[0].id == got.packs[0].id  # recoller le même code : le même pack, pas un doublon


def test_a_whole_character_fits_in_one_message():
    items = everything()[:1] + [
        PackItem(SPRITE, PackSource(YUMA.label, YUMA.workshop_id, YUMA.detail.replace("_3", f"_{n}")), "character1_5", "", ("",), ("",), f"ct_sprite:{n}", framing=framing(n))
        for n in range(1, 25)
    ]
    assert len(encode(Shared("Yuma", "Vildox", "", [Pack("Yuma", items=items)]))) < ONE_MESSAGE


def test_code_lost_in_a_message():
    code = encode(Shared("Yuma", "Vildox", "", [Pack("Yuma", items=everything())]))
    third = len(code) // 3
    for text in (f"Tiens mon pack : {code} merci d'avance !", f"\n{code[:third]}\n{code[third:2 * third]}  {code[2 * third:]}\n", f"« {code} »"):
        assert decode(text).packs[0].items == everything()
    assert find("rien ici") == "" and find(f"x {code}") == code


def test_bad_codes_are_explained():
    code = encode(Shared("Yuma", "Vildox", "", [Pack("Yuma", items=everything())]))
    middle = len(code) // 2
    swapped = code[:middle] + ("a" if code[middle] != "a" else "b") + code[middle + 1 :]
    for text, words in (
        ("bonjour", "Aucun code"), ("", "Aucun code"), (code[:-5], "incomplet"), (swapped, "abîmé"), (PREFIX, "Aucun code"), (f"{PREFIX}0", "incomplet"),
        ("SHINRI2abcdef", "plus récente"), (PREFIX + "z" * 70_000, "anormalement long"),
    ):
        with pytest.raises(InvalidCodeError, match=words):
            decode(text)


@pytest.mark.parametrize("damage", [
    {"w": [["pas un numéro", "x"]]}, {"i": [["x"]]}, {"i": []}, {"i": [["m", "character1_5", [""], 7, "models/x.mdl"]]}, {"w": None},
    {"i": [["s", "character1_5", "", 0, [["ct_sprite:1", ""]]]]}, {"i": [["r", "", 0, "sound/x.mp3"]]}, {"p": []},
    {"i": [["s", "character1_5", "", 0, [["ct_sprite:1", "a.png", [0, 0]]]]]},
])
def test_hostile_codes_never_crash(damage, monkeypatch):
    """Code correctement fabriqué, mais dont le contenu est absurde."""
    real = json.dumps
    monkeypatch.setattr(json, "dumps", lambda data, **options: real(data | damage, **options))
    code = encode(Shared("Yuma", "Vildox", "", [Pack("Yuma", items=everything())]))
    monkeypatch.undo()
    with pytest.raises(InvalidCodeError):
        decode(code)


def test_files_of_the_player_do_not_fit():
    own = PackItem(RESOURCE, PackSource("moi.png", file="fichiers/abc.png"), path="materials/x.png")
    assert not fits(own) and all(fits(item) for item in everything())
    with pytest.raises(InvalidCodeError, match="votre PC"):
        encode(Shared("Moi", packs=[Pack("Moi", items=[own])]))


def test_code_for_a_collection():
    packs = [Pack(f"Pack {n}", items=everything()[n : n + 2]) for n in range(3)]
    got = decode(encode(Shared("Tout Yuma", "Vildox", "", packs, collection=True)))
    assert got.collection and [p.title for p in got.packs] == ["Pack 0", "Pack 1", "Pack 2"] and len({p.id for p in got.packs}) == 3
    assert [p.items for p in got.packs] == [p.items for p in packs]


# --------------------------------------------------------------------------- d'un PC à l'autre


def receive(pc: Pc, source) -> str:  # noqa: ANN001
    """Ce que fait l'ami : ouvrir, vérifier, tout appliquer."""
    found = pc.run(arrival_job(pc.pack_shop, source))
    received = pc.run(review_job(pc.pack_shop, found.received))
    chosen = [(one, [i.item for i in one.review.items if i.ready]) for one in received if one.review is not None]
    return pc.run(apply_job(pc.pack_shop, chosen, found.collection))


def test_same_look_with_a_code(tmp_path):
    """Modèle, sprite et voix, tous pris dans des addons : le code suffit, et l'ami voit exactement la même chose."""
    author, friend = Pc(tmp_path / "auteur"), Pc(tmp_path / "ami" / "ailleurs")
    author.model()
    author.sprites({FIRST: author.own(SPRITES_ADDON, "materials/perso/ct_sprite_1.vtf")})
    voice = author.engine()._opener(SOUND_ADDON).content
    author.resource(kit.VOICE, (voice, "sound/x/bonjour.mp3"), Origin("Voix", SOUND_ADDON, "sound/x/bonjour.mp3"))
    elements = author.engine().exportable()
    assert not any(e.own for e in elements)
    code = author.run(code_job(author.pack_shop, [Export(Pack("Yuma", "Vildox", id=new_id()), elements, tmp_path)], [], Shared("Yuma", "Vildox")))
    assert "appliqué : 3 éléments" in receive(friend, f"Voilà : {code}")
    assert friend.seen() == author.seen() and friend.packs.installed()[0].title == "Yuma"
    receive(friend, code)
    assert len(friend.packs.installed()) == 1


def test_what_comes_from_the_pc_is_known(creator):  # noqa: F811
    own = {e.title for e in creator.engine().exportable() if e.own}
    assert len(own) == 4 and "Expression 2" in own and "Expression 1" not in own  # deux images, une musique, une icône


def test_collection_in_one_file(creator, tmp_path):  # noqa: F811
    """Deux packs faits maintenant et un déjà enregistré, réunis dans un fichier."""
    saved = creator.export("voix.shinripack", only=lambda e: e.key[-1] == kit.VOICE, pack=Pack("Ma voix", "Vildox"))
    elements = creator.engine().exportable()
    exports = [
        Export(Pack("Kotoko", "Vildox", id=new_id()), [e for e in elements if e.key[0] in (MODEL, SPRITE)], tmp_path / "a.shinripack"),
        Export(Pack("Interface", "Vildox", id=new_id()), [e for e in elements if e.key[-1] == kit.HUD], tmp_path / "b.shinripack"),
    ]
    target = tmp_path / "Mon jeu.shinripack"
    creator.run(bundle_job(creator.pack_shop, exports, [saved], Bundle("Mon jeu", "Vildox", "Tout", new_id(), cover=b"\xff\xd8image"), target))
    assert is_bundle(target) and not is_bundle(saved)
    friend = Pc(tmp_path / "ami")
    found = friend.run(arrival_job(friend.pack_shop, target))
    assert (found.title, found.author, found.description, found.cover, len(found.received)) == ("Mon jeu", "Vildox", "Tout", b"\xff\xd8image", 3)
    assert receive(friend, target) == "Collection « Mon jeu » : 3 packs installés."
    assert [p.collection_title for p in friend.packs.installed()] == ["Mon jeu"] * 3
    assert {k: v for k, v in creator.seen().items() if kit.MUSIC not in k} == friend.seen()
    assert len(active_replacements(friend.steam.addons)) == 2
    with pytest.raises(InvalidPackError, match="plus récente"):  # ce que répondra une ancienne version, au lieu de « fichier abîmé »
        PackContentOf16(target)


def PackContentOf16(path):  # noqa: ANN001, ANN201, N802
    """La 1.6 lisait « pack.json » et refusait les versions qu'elle ne connaît pas."""
    with zipfile.ZipFile(path) as archive:
        data = json.loads(archive.read("pack.json"))
    assert data["format"] == "shinri-pack"
    if int(data["version"]) > 1:
        raise InvalidPackError("Ce pack a été créé par une version plus récente du logiciel.")


def test_bad_collections_are_refused(tmp_path):
    writer, pack = PackWriter(), tmp_path / "un.shinripack"
    writer.write(Pack("Un", items=everything()), pack)
    good = tmp_path / "bonne.shinripack"
    write_bundle(good, Bundle("Bonne", id=new_id(), members=[pack, pack]))
    assert len(read_bundle(good, tmp_path / "x").members) == 2 and open_pack(tmp_path / "x" / "1.shinripack").pack.title == "Un"

    def altered(**changes):  # noqa: ANN003, ANN202
        path = tmp_path / "autre.shinripack"
        with zipfile.ZipFile(good) as old, zipfile.ZipFile(path, "w") as new:
            data = json.loads(old.read("pack.json")) | changes
            new.writestr("pack.json", json.dumps(data))
            new.writestr("packs/1.shinripack", old.read("packs/1.shinripack"))
        return path

    for changes in ({"packs": ["../../fuite.shinripack"]}, {"packs": ["packs/9.shinripack"]}, {"packs": []}, {"id": "x"}, {"version": 9}, {"packs": 5}):
        with pytest.raises(InvalidPackError):
            read_bundle(altered(**changes), tmp_path / "y")
    assert not list(tmp_path.rglob("fuite*"))
    with pytest.raises(SamError):
        write_bundle(tmp_path / "z.shinripack", Bundle("Trop", id=new_id(), members=[pack] * (MAX_PACKS + 1)))
    assert not is_bundle(tmp_path / "absent.shinripack") and Slot.parse("ct_sprite:1") is not None and SpriteSource is not None
