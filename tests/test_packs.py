"""Packs : exporter sur un PC, importer sur un autre où Steam est installé ailleurs, puis tout retirer."""

from __future__ import annotations

import json
import os
import shutil
import zipfile
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("soundfile")

from shinri_addon_manager.core.accessories import Choice  # noqa: E402
from shinri_addon_manager.core.config import Settings  # noqa: E402
from shinri_addon_manager.core.errors import InstallError, SamError  # noqa: E402
from shinri_addon_manager.core.images import from_rgba, opaque_box, to_rgba  # noqa: E402
from shinri_addon_manager.core.overrides import resource_changes  # noqa: E402
from shinri_addon_manager.core.pack_store import PackStore  # noqa: E402
from shinri_addon_manager.core.packs import MANIFEST, MODEL, RESOURCE, SPRITE, InvalidPackError, Pack, open_pack  # noqa: E402
from shinri_addon_manager.core.placement import Tweak  # noqa: E402
from shinri_addon_manager.core.replacements import Origin, active_replacements  # noqa: E402
from shinri_addon_manager.core.reporter import CancelToken, Reporter  # noqa: E402
from shinri_addon_manager.core.resource_builder import ResourceSource  # noqa: E402
from shinri_addon_manager.core.resources import build_index  # noqa: E402
from shinri_addon_manager.core.sprite_builder import SpriteBuilder, SpriteSource  # noqa: E402
from shinri_addon_manager.core.sprites import Slot  # noqa: E402
from shinri_addon_manager.core.steam_pages import SteamPages  # noqa: E402
from shinri_addon_manager.core.store import InstallStore  # noqa: E402
from shinri_addon_manager.core.vtf import decode_file  # noqa: E402
from shinri_addon_manager.gui.pack_jobs import (  # noqa: E402
    Export, PackShop, Received, apply_job as apply_pack_job, cover, encoded, export_job, remove_pack_job, review_job,
)
from shinri_addon_manager.gui.replace_jobs import (  # noqa: E402
    SpriteOrder, Workshop, apply_model_job, apply_sprites_job, used_images,
)
from shinri_addon_manager.gui.resource_jobs import ResourceDraft, apply_job, restore_resources_job  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .helpers import FakeWeb, build_fake_steam  # noqa: E402

pytestmark = pytest.mark.usefixtures("qapp_core")
MODELS, SPRITES_ADDON, SOUND_ADDON = "3800000101", "3800000102", "3800000103"
FIRST, SECOND, THIRD = (Slot("ct_sprite", n) for n in (1, 2, 3))
ARGUE = Slot("ct_argue", 1)


@pytest.fixture
def qapp_core():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


class Pc:
    """PC d'un joueur : son Steam, son jeu, ses réglages."""

    def __init__(self, base: Path, addons: tuple[str, ...] = (MODELS, SPRITES_ADDON, SOUND_ADDON)) -> None:
        self.steam = build_fake_steam(base)
        self.base = base
        kit.install_game(self.steam, argues=1)
        kit.install_resources(self.steam)
        for wid in addons:
            self.subscribe(wid)
        self.store = InstallStore(base / "donnees")
        steam = self.steam
        self.settings = Settings(
            steam_path=str(steam.root), steam_libraries=[str(steam.root)], workshop_dir=str(steam.workshop), gmad_path=str(steam.gmad),
            shinri_addons_dir=str(steam.addons),
        )
        self.packs = PackStore(base / "donnees")

    def subscribe(self, wid: str) -> None:
        files = {
            MODELS: lambda: kit.player_addon("Yuma"),
            SPRITES_ADDON: lambda: {
                "materials/perso/ct_sprite_1.vtf": kit.make_vtf(64, 128, (20, 20, 200, 255), margin=6),
                "materials/perso/content.png": kit.png(200, 400, (20, 200, 20)),
            },
            SOUND_ADDON: lambda: {"sound/x/bonjour.mp3": kit.sound(0.7, pitch=700), kit.CLICK: kit.sound(0.3, kind="OGG", pitch=300)},
        }[wid]()
        self.steam.add_gma(wid, files, title={MODELS: "Yuma", SPRITES_ADDON: "Sprites de Yuma", SOUND_ADDON: "Voix"}[wid])

    @property
    def shop(self) -> Workshop:
        shop = Workshop(self.settings, self.store, SteamPages(None, FakeWeb()), None)
        shop.known = shop.catalog(Reporter(), CancelToken())
        return shop

    def run(self, job, cancel: CancelToken | None = None):  # noqa: ANN001, ANN201
        return job(Reporter(), cancel or CancelToken())

    def engine(self):  # noqa: ANN201
        return self.pack_shop.engine(Reporter(), CancelToken())

    @property
    def pack_shop(self) -> PackShop:
        return PackShop(self.shop, None, self.base / "travail")

    # ------------------------------------------------------------------ ce que fait le joueur

    def sprites(self, choices: dict[Slot, SpriteSource], tweak: Tweak | None = None) -> None:
        shop = self.shop
        catalog = shop.known[1]
        character = catalog.character(kit.KOTOKO)
        builder = SpriteBuilder(catalog.game, catalog.characters, character.base)
        framings = {}
        for slot, source in choices.items():
            if isinstance(source.data, bytes):
                framings[slot] = builder.frame(slot, source, tweak)
        self.run(apply_sprites_job(shop, SpriteOrder(character, character.base, choices, framings=framings)))

    def model(self) -> None:
        shop = self.shop
        engine = shop.engine(Reporter(), CancelToken())
        addon = self.engine()._opener(MODELS)
        info = addon.models.usable[0]
        character = engine.catalog.character(kit.KOTOKO)
        self.run(apply_model_job(shop, engine.plan_model(addon, info, character, [character.base])))

    def resource(self, path: str, data: bytes | tuple, origin: Origin) -> None:
        shop = self.shop
        index = build_index(shop.known[1], self.steam.addons.parent)
        self.run(apply_job(shop, index, [ResourceDraft(origin.label, ResourceSource(data, origin)).order(path)]))

    def own(self, wid: str, path: str) -> SpriteSource:
        """Image de l'addon « Sprites de Yuma »."""
        content = self.engine()._opener(wid).content
        return SpriteSource((content, path), Origin("Sprites de Yuma", wid, path), "ct_sprite")

    def export(self, name: str = "pack.shinripack", *, only=lambda e: True, pack: Pack | None = None) -> Path:  # noqa: ANN001
        path = self.base / name
        chosen = [e for e in self.engine().exportable() if only(e)]
        self.run(export_job(self.pack_shop, [Export(pack or Pack("Yuma complet", "Vildox", "Tout Yuma"), chosen, path)]))
        return path

    def review(self, path: Path):  # noqa: ANN201
        return self.run(review_job(self.pack_shop, [Received(path)]))[0].review

    def install(self, path: Path, only=lambda i: True) -> str:  # noqa: ANN001
        (one,) = self.run(review_job(self.pack_shop, [Received(path)]))
        return self.run(apply_pack_job(self.pack_shop, [(one, [i.item for i in one.review.items if i.ready and only(i)])]))

    def seen(self) -> dict[str, bytes]:
        """Ce que le jeu voit, sans les descriptions du logiciel."""
        return {k.split("/", 1)[1]: v for k, v in kit.snapshot(self.steam.addons).items() if not k.endswith(".json")}


@pytest.fixture
def creator(tmp_path) -> Pc:
    return furnished(Pc(tmp_path / "auteur"))


def furnished(pc: Pc) -> Pc:
    """PC de l'auteur : un modèle, quatre images et deux sons remplacés."""
    pc.model()
    pc.sprites({
        FIRST: pc.own(SPRITES_ADDON, "materials/perso/ct_sprite_1.vtf"),
        SECOND: SpriteSource(kit.png(300, 500, (200, 20, 20), margins=(400, 10, 90, 300)), Origin("rire.png", "", "C:/images/rire.png")),
        ARGUE: SpriteSource(kit.png(300, 500, (200, 200, 20)), Origin("stop.png", "", "C:/images/stop.png")),
    }, Tweak(1.1, 12, -8))
    voice = pc.engine()._opener(SOUND_ADDON).content
    pc.resource(kit.VOICE, (voice, "sound/x/bonjour.mp3"), Origin("Voix", SOUND_ADDON, "sound/x/bonjour.mp3"))
    pc.resource(kit.MUSIC, kit.sound(1.2, kind="WAV"), Origin("theme.wav", "", "C:/musique/theme.wav"))
    pc.resource(kit.HUD, kit.plate(300, 300, "#ff00ff"), Origin("rose.png", "", "C:/rose.png"))
    return pc


# --------------------------------------------------------------------------- aller-retour


def test_same_result_on_another_pc(creator, tmp_path):
    path = creator.export()
    friend = Pc(tmp_path / "ami" / "D" / "Jeux")
    review = friend.review(path)
    assert (review.pack.title, review.pack.author, review.installed) == ("Yuma complet", "Vildox", None) and not review.missing
    assert {(d.id, d.title) for d in review.pack.dependencies} == {(MODELS, "Yuma"), (SPRITES_ADDON, "Sprites de Yuma"), (SOUND_ADDON, "Voix")}
    kinds = [i.item.kind for i in review.items]
    assert (kinds.count(MODEL), kinds.count(SPRITE), kinds.count(RESOURCE)) == (1, 3, 3) and all(i.ready for i in review.items)
    friend.install(path)
    assert friend.seen() == creator.seen()  # exactement les mêmes fichiers pour le jeu
    changes = {c.slot: c for r in active_replacements(friend.steam.addons) for c in r.sprites}
    assert changes[SECOND].framing.tweak == Tweak(1.1, 12, -8) and "pack « Yuma complet »" in changes[SECOND].origin.describe()
    assert changes[FIRST].origin.workshop_id == SPRITES_ADDON


def test_accessories_travel_with_the_model(tmp_path):
    """Réglés à la main : l'ami a les mêmes. Automatiques : le pack n'en parle pas, ils sont refaits chez lui."""
    yuma = "3800000104"
    author, friend = Pc(tmp_path / "auteur", ()), Pc(tmp_path / "ami", ())
    for pc in (author, friend):
        pc.steam.add_gma(yuma, kit.yuma_addon(), title="Rain Code")
    for number, choices in enumerate((None, {2: Choice(1, True), 3: Choice(0, True), 4: Choice(1, False)})):
        engine, addon = author.shop.engine(Reporter(), CancelToken()), author.engine()._opener(yuma)
        kotoko = engine.catalog.character(kit.KOTOKO)
        engine.apply_model(engine.plan_model(addon, addon.models.usable[0], kotoko, [kotoko.base], choices))
        path = author.export(f"{number}.shinripack", pack=Pack(f"Pack {number}", "Vildox"))
        assert bool(open_pack(path).pack.items[0].accessories) == (choices is not None)
        friend.install(path)
        mine, theirs = (active_replacements(pc.steam.addons)[0] for pc in (author, friend))
        assert dict(mine.choices) == dict(theirs.choices) and author.seen() == friend.seen()


def test_pack_never_contains_workshop_files(creator):
    path = creator.export()
    opened = open_pack(path)
    names = [n for n in opened.content.names() if n != MANIFEST]
    assert len(names) == 4  # deux images, une musique et une icône : celles du joueur
    text = opened.content.read(MANIFEST).decode()
    assert "C:/" not in text and str(creator.base) not in text and "Steam" not in text  # aucun chemin du PC de l'auteur


def test_only_some_elements(creator, tmp_path):
    path = creator.export(only=lambda e: e.key[0] == SPRITE)
    friend = Pc(tmp_path / "ami")
    review = friend.review(path)
    assert {i.title for i in review.items} == {"Expression 1", "Expression 2", "Visuel d'interruption"}
    friend.install(path, only=lambda i: i.title == "Visuel d'interruption")
    changes = [c.slot for r in active_replacements(friend.steam.addons) for c in r.sprites]
    assert changes == [ARGUE] and not resource_changes(friend.steam.addons)


def test_missing_addons_are_listed(creator, tmp_path):
    path = creator.export()
    friend = Pc(tmp_path / "ami", addons=(SOUND_ADDON,))
    review = friend.review(path)
    assert {d.title for d in review.missing} == {"Yuma", "Sprites de Yuma"}
    assert sorted(i.title for i in review.items if not i.ready) == ["Expression 1", "Modèle 3D : Yuma"]
    friend.install(path)  # le reste s'applique
    assert len(friend.seen()) == len(creator.seen()) - sum(
        k.startswith(("models/", "materials/sam/")) or "ct_sprite_1." in k or "ct_spriteico_1." in k for k in creator.seen()
    )
    friend.subscribe(MODELS)
    friend.subscribe(SPRITES_ADDON)
    assert not friend.review(path).missing
    friend.install(path)
    assert friend.seen() == creator.seen()


# --------------------------------------------------------------------------- conflits et retrait


def test_removing_a_pack_brings_the_previous_setup_back(creator, tmp_path):
    path = creator.export()
    friend = Pc(tmp_path / "ami")
    mine = SpriteSource(kit.png(100, 200, (1, 2, 3)), Origin("perso.png", "", "C:/perso.png"))
    friend.sprites({SECOND: mine, THIRD: mine})
    friend.resource(kit.MUSIC, kit.sound(0.4), Origin("mienne.mp3", "", "C:/mienne.mp3"))
    before = friend.seen()
    review = friend.review(path)
    currents = {i.title: i.current for i in review.items if i.current}
    assert set(currents) == {"Expression 2", "Rebuttal Kaguya (Musiques › Danganronpa 1 › Débat croisé)"}
    assert "perso.png" in currents["Expression 2"]
    friend.install(path)
    assert friend.seen() != before and friend.review(path).installed.title == "Yuma complet"
    pack_id = friend.packs.installed()[0].id
    message = friend.run(remove_pack_job(friend.pack_shop, [pack_id]))
    assert "configuration précédente" in message and friend.seen() == before
    assert not friend.packs.installed() and not list((friend.base / "donnees" / "packs").iterdir())
    with pytest.raises(InstallError, match="pas installé"):
        friend.run(remove_pack_job(friend.pack_shop, [pack_id]))


def test_what_the_player_changed_since_stays(creator, tmp_path):
    path = creator.export()
    friend = Pc(tmp_path / "ami")
    friend.install(path)
    mine = SpriteSource(kit.png(100, 200, (1, 2, 3)), Origin("perso.png", "", "C:/perso.png"))
    friend.sprites({SECOND: mine})
    friend.run(restore_resources_job(friend.shop, [kit.HUD]))
    friend.run(remove_pack_job(friend.pack_shop, [friend.packs.installed()[0].id]))
    changes = [c for r in active_replacements(friend.steam.addons) for c in r.sprites if not c.follows]
    assert [(c.slot, c.origin.label) for c in changes] == [(SECOND, "perso.png")] and not resource_changes(friend.steam.addons)


def test_two_packs_removed_in_any_order(creator, tmp_path):
    first = creator.export("un.shinripack", only=lambda e: e.key[0] == SPRITE)
    creator.sprites({SECOND: SpriteSource(kit.png(100, 200, (9, 9, 9)), Origin("autre.png", "", "C:/autre.png"))})
    second = creator.export("deux.shinripack", only=lambda e: e.key[0] == SPRITE, pack=Pack("Autre"))
    for order in ((0, 1), (1, 0)):
        friend = Pc(tmp_path / f"ami{order[0]}")
        mine = SpriteSource(kit.png(100, 200, (1, 2, 3)), Origin("perso.png", "", "C:/perso.png"))
        friend.sprites({SECOND: mine})
        before = friend.seen()
        friend.install(first)
        one = friend.seen()
        friend.install(second)
        ids = [next(p.id for p in friend.packs.installed() if p.title == title) for title in ("Yuma complet", "Autre")]
        friend.run(remove_pack_job(friend.pack_shop, [ids[order[0]]]))
        if order == (1, 0):
            assert friend.seen() == one
        friend.run(remove_pack_job(friend.pack_shop, [ids[order[1]]]))
        assert friend.seen() == before, order
        assert not list((friend.base / "donnees" / "packs").iterdir())


def test_updated_pack_replaces_the_old_one(creator, tmp_path):
    pack = Pack("Yuma complet", "Vildox")
    path = creator.export(pack=pack)
    friend = Pc(tmp_path / "ami")
    friend.resource(kit.MUSIC, kit.sound(0.4), Origin("mienne.mp3", "", "C:/mienne.mp3"))
    before = friend.seen()
    friend.install(path)
    creator.run(restore_resources_job(creator.shop, [kit.MUSIC]))
    creator.sprites({THIRD: SpriteSource(kit.png(100, 200, (9, 9, 9)), Origin("neuf.png", "", "C:/neuf.png"))})
    newer = creator.export("v2.shinripack", pack=pack)
    friend.install(newer)
    assert len(friend.packs.installed()) == 1
    seen = friend.seen()
    assert seen[kit.MUSIC] == before[kit.MUSIC]  # retirée du pack : la musique du joueur revient
    assert any("ct_sprite_3." in name for name in seen)
    friend.run(remove_pack_job(friend.pack_shop, [pack.id]))
    assert friend.seen() == before


def test_failure_changes_nothing(creator, tmp_path, monkeypatch):
    path = creator.export()
    friend = Pc(tmp_path / "ami")
    friend.resource(kit.MUSIC, kit.sound(0.4), Origin("mienne.mp3", "", "C:/mienne.mp3"))
    before = kit.snapshot(friend.steam.addons)
    from shinri_addon_manager.core import folder_swap

    calls = []

    def refuse(source, target):
        calls.append(target)
        if len(calls) == 4:
            raise PermissionError(13, "occupé")
        os.rename(source, target)

    monkeypatch.setattr(folder_swap, "rename_with_retry", refuse)
    with pytest.raises(InstallError, match="rien n'a été changé"):
        friend.install(path)
    assert kit.snapshot(friend.steam.addons) == before and not friend.packs.installed()
    assert not (friend.base / "donnees" / "packs").exists() or not list((friend.base / "donnees" / "packs").iterdir())


def test_source_pictures_survive_until_nothing_needs_them(creator, tmp_path):
    """« Retirer le pack » doit pouvoir rendre une image recadrable : on garde aussi celles de l'état d'avant."""
    friend = Pc(tmp_path / "ami")
    mine = SpriteSource(kit.png(100, 200, (1, 2, 3)), Origin("perso.png", "", "C:/perso.png"))
    friend.sprites({SECOND: mine})
    kept = used_images(friend.steam.addons)
    friend.install(creator.export())
    assert kept and not kept & used_images(friend.steam.addons) and kept <= friend.packs.used_images()


def test_heavy_pictures_travel_light(creator, tmp_path):
    """Une image de 2048 points pèse plusieurs mégaoctets en PNG. Le pack la transporte allégée, sans rien décaler en jeu."""
    from .test_light_images import grainy

    heavy = grainy(1600)
    creator.sprites({THIRD: SpriteSource(heavy, Origin("grand.png", "", "C:/images/grand.png"))}, Tweak(1.2, -20, 15))
    path = creator.export(only=lambda e: e.key[0] == SPRITE)
    assert path.stat().st_size < len(heavy) / 3
    with zipfile.ZipFile(path) as archive:
        light = [n for n in archive.namelist() if n.endswith(".webp")]
    assert len(light) == 1
    friend = Pc(tmp_path / "ami")
    friend.install(path)
    name = f"{kit.KOTOKO_SPRITES}/ct_sprite_3.vtf"
    mine, theirs = (from_rgba(*decode_file(pc.seen()[name])) for pc in (creator, friend))
    assert opaque_box(mine) == opaque_box(theirs)
    a, b = (np.frombuffer(to_rgba(i), np.uint8).reshape(-1, 4).astype(int) for i in (mine, theirs))
    assert np.abs(a[:, 3] - b[:, 3]).mean() < 0.1 and np.abs(a[a[:, 3] > 200, :3] - b[a[:, 3] > 200, :3]).mean() < 4
    with zipfile.ZipFile(friend.export("encore.shinripack", only=lambda e: e.key[0] == SPRITE)) as archive:  # repartagée : la même
        assert light[0] in archive.namelist()


# --------------------------------------------------------------------------- anciens remplacements, jeu différent


def test_sprite_from_an_older_version(creator, tmp_path):
    """Sans image de départ conservée (versions 1.4 et 1.5), on exporte celle que le jeu affiche, telle quelle."""
    folder = next(p for p in creator.steam.addons.iterdir() if p.name.endswith("_sprites"))
    record = folder / "sam_remplacement.json"
    data = json.loads(record.read_text(encoding="utf-8"))
    for change in data["sprites"]:
        for key in ("framing", "kept", "raw", "pack"):
            change.pop(key, None)
        change["origin"].pop("pack", None)
    record.write_text(json.dumps(data), encoding="utf-8")
    shutil.rmtree(creator.base / "donnees" / "images")
    friend = Pc(tmp_path / "ami")
    friend.install(creator.export(only=lambda e: e.key[0] == SPRITE))
    name = f"{kit.KOTOKO_SPRITES}/ct_sprite_2.vtf"
    images = [from_rgba(*decode_file(pc.seen()[name])) for pc in (creator, friend)]
    assert opaque_box(images[0]) == opaque_box(images[1])


def test_unknown_character_or_outfit(creator, tmp_path):
    path = creator.export()
    edited = tmp_path / "edite.shinripack"
    with zipfile.ZipFile(path) as old, zipfile.ZipFile(edited, "w") as new:
        for name in old.namelist():
            data = old.read(name)
            if name == MANIFEST:
                data = data.replace(b"character4_5", b"character99_1")
            new.writestr(name, data)
    review = Pc(tmp_path / "ami").review(edited)
    assert all(i.ready for i in review.items)  # retrouvé à son nom
    with zipfile.ZipFile(path) as old, zipfile.ZipFile(edited, "w") as new:
        for name in old.namelist():
            new.writestr(name, old.read(name).replace(b"character4_5", b"character99_1").replace(b"Kotoko Utsugi", b"Inconnue") if name == MANIFEST else old.read(name))
    review = Pc(tmp_path / "ami2").review(edited)
    assert all("n'existe pas" in i.problem for i in review.items if i.item.kind != RESOURCE)


# --------------------------------------------------------------------------- packs abîmés ou piégés


def test_bad_packs_are_refused(creator, tmp_path):
    path = creator.export()
    bad = tmp_path / "x.shinripack"
    bad.write_bytes(b"pas une archive")
    with pytest.raises(InvalidPackError, match="pas un pack"):
        open_pack(bad)

    def rebuilt(change) -> Path:  # noqa: ANN001
        with zipfile.ZipFile(path) as old, zipfile.ZipFile(bad, "w") as new:
            files = {name: old.read(name) for name in old.namelist()}
            change(files)
            for name, data in files.items():
                new.writestr(name, data)
        return bad

    def edit(**values):  # noqa: ANN003, ANN202
        return lambda files: files.update({MANIFEST: json.dumps(json.loads(files[MANIFEST]) | values).encode()})

    for change, text in (
        (lambda f: f.update({"../evasion.png": b"x"}), "chemin dangereux"),
        (lambda f: f.pop(MANIFEST), "pas un pack"),
        (lambda f: f.update({MANIFEST: b"{"}), "illisible"),
        (edit(version=99), "plus récente"), (edit(items=[]), "vide"), (edit(id="../.."), "illisible"),
        (edit(items=[{"kind": "script", "source": {"file": "x"}}]), "illisible"),
        (lambda f: [f.pop(n) for n in list(f) if n.endswith(".wav") or n.endswith(".mp3")], "manque des fichiers"),
    ):
        with pytest.raises(SamError, match=text):
            open_pack(rebuilt(change))


def test_scripts_in_a_pack_are_never_read(creator, tmp_path):
    path = creator.export()
    with zipfile.ZipFile(path, "a") as archive:
        archive.writestr("fichiers/virus.lua", b"os.execute()")
        archive.writestr("fichiers/virus.exe", b"MZ")
    opened = open_pack(path)
    assert not [n for n in opened.content.names() if n.endswith((".lua", ".exe"))]


def test_previews(tmp_path):
    from shinri_addon_manager.core.images import read_image

    images = [read_image(kit.png(200, 400, (200, 20, 20))), read_image(kit.plate(300, 200, "#00ff00"))]
    picture = cover(images)
    assert (picture.width(), picture.height()) == (900, 506) and cover([]) is None
    data = encoded(picture)
    assert data[:2] == b"\xff\xd8" and len(data) < 1_500_000


def test_opened_content_is_read_on_demand(creator):
    opened = open_pack(creator.export())
    name = next(n for n in opened.content.names() if n != MANIFEST)
    whole = opened.content.read(name)
    assert opened.content.head(name, 10, 5) == whole[5:15] and opened.content.size(name) == len(whole)


# --------------------------------------------------------------------------- plusieurs packs d'un coup


def test_one_bad_pack_does_not_stop_the_others(creator, tmp_path):
    """Collection : chaque pack réussit ou échoue séparément, et le bilan le dit."""
    paths = [creator.export(f"{n}.shinripack", only=only, pack=Pack(f"Pack {n}")) for n, only in enumerate((
        lambda e: e.key[0] == SPRITE, lambda e: e.key[-1] == kit.MUSIC, lambda e: e.key[-1] == kit.HUD,
    ))]
    friend = Pc(tmp_path / "ami")
    before = friend.seen()
    broken = tmp_path / "abime.shinripack"
    broken.write_bytes(b"rien")
    received = friend.run(review_job(friend.pack_shop, [Received(p, p.stem) for p in (*paths, broken)] + [Received(None, "Perdu", error="retiré")]))
    assert [bool(one.error) for one in received] == [False, False, False, True, True]
    music = received[1].review.items[0].item
    from dataclasses import replace

    chosen = [(one, [i.item for i in one.review.items]) for one in received if one.review is not None]
    chosen[1] = (received[1], [replace(music, source=replace(music.source, file="", workshop_id=MODELS, detail="absent.mp3"))])
    text = friend.run(apply_pack_job(friend.pack_shop, chosen, ("c" * 32, "Mon jeu")))
    assert text.startswith("Collection « Mon jeu » : 2 packs installés. En échec : « Pack 1 » (") and "n'existe plus" in text
    assert {p.collection_title for p in friend.packs.installed()} == {"Mon jeu"} and set(resource_changes(friend.steam.addons)) == {kit.HUD}
    ids = [p.id for p in friend.packs.installed()]
    assert "Collection « Mon jeu » retirée" in friend.run(remove_pack_job(friend.pack_shop, ids, "Mon jeu"))
    assert friend.seen() == before and not friend.packs.installed()
