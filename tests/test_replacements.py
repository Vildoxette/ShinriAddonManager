"""Remplacer un personnage puis revenir en arrière : le parcours complet, sans interface."""

from __future__ import annotations

import json
import os
import shutil

import pytest

pytest.importorskip("PySide6")

from shinri_addon_manager.constants import REPLACEMENT_PREFIX
from shinri_addon_manager.core import folder_swap
from shinri_addon_manager.core.accessories import Choice
from shinri_addon_manager.core.bodyparts import ModelFiles
from shinri_addon_manager.core.content import FolderContent
from shinri_addon_manager.core.errors import AddonNotFound, InstallError
from shinri_addon_manager.core.game_files import load_catalog
from shinri_addon_manager.core.images import opaque_box, read_image
from shinri_addon_manager.core.materials import parse_vmt
from shinri_addon_manager.core.mdl import parse_model
from shinri_addon_manager.core.pipeline import InstallStatus, recover_interrupted_installs
from shinri_addon_manager.core.priority import folders_in_mount_order
from shinri_addon_manager.core.replacements import (
    RECORD_FILE,
    Layer,
    Origin,
    Replacement,
    ReplacementEngine,
    active_replacements,
    stuck_accessories,
)
from shinri_addon_manager.core.reporter import CancelToken, ListReporter
from shinri_addon_manager.core.sprite_builder import SpriteBuilder, SpriteSource
from shinri_addon_manager.core.sprites import Slot, match_slots
from shinri_addon_manager.core.steam_pages import SteamPages
from shinri_addon_manager.core.vtf import read_info
from shinri_addon_manager.core.workshop_addon import IsCollection, open_addon

from .engine import Engine, groups, set_bodygroup
from .test_models import _Memory
from .gamekit import (
    KOTOKO,
    KOTOKO_MODEL,
    KOTOKO_SPRITES,
    NAGISA,
    ModelSpec,
    install_game,
    make_mdl,
    make_vtf,
    model_files,
    player_addon,
    png,
    snapshot,
    yuma_addon,
)

PACK, SPRITES = "3800000101", "3800000102"
MODEL_DIR = f"{REPLACEMENT_PREFIX}4_5_kotoko_utsugi_modele"
SPRITE_DIR = f"{REPLACEMENT_PREFIX}4_5_kotoko_utsugi_sprites"


class Game:
    """Faux Shinri Trial : ce que le jeu verrait, et de quoi agir dessus."""

    def __init__(self, steam, make_pipeline, tmp_path, web) -> None:
        self.steam, self.make_pipeline, self.tmp = steam, make_pipeline, tmp_path
        self.pages = SteamPages(None, web)
        self.reporter = ListReporter()
        self.catalog = load_catalog([steam.workshop], steam.addons.parent)[1]
        self.engine = ReplacementEngine(steam.addons, self.catalog, self.reporter, titles=self.pipeline.folder_titles)
        self.kotoko, self.nagisa = self.catalog.character(KOTOKO), self.catalog.character(NAGISA)

    @property
    def pipeline(self):
        return self.make_pipeline(self.reporter, pages=self.pages)

    def open(self, wid: str):
        return open_addon(self.pipeline, wid, self.catalog.characters, self.tmp / "apercus")

    def replace_model(self, name: str, character=None):
        character = character or self.kotoko
        addon = self.open(PACK)
        info = next(m for m in addon.models.usable if m.name == name)
        plan = self.engine.plan_model(addon, info, character, character.outfits)
        self.engine.apply_model(plan)
        return plan

    def replace_sprite(self, slots: dict[str, bytes], name: str = "dessin.png", character=None, **options):
        character = character or self.kotoko
        choices = {Slot.parse(key): SpriteSource(data, Origin(name)) for key, data in slots.items()}
        builder = SpriteBuilder(self.catalog.game, self.catalog.characters, character.base)
        plan = self.engine.plan_sprites(character, character.base, *builder.build(choices, **options))
        self.engine.apply_sprites(plan)
        return plan

    def seen(self, path: str) -> bytes:
        """Fichier que le jeu charge : le premier dossier d'« addons » qui le contient, sinon son contenu de base."""
        for name in folders_in_mount_order(self.steam.addons):
            candidate = self.steam.addons.joinpath(name, *path.split("/"))
            if candidate.is_file():
                return candidate.read_bytes()
        return self.catalog.game.read(path)

    @property
    def folders(self) -> list[str]:
        return sorted(p.name for p in self.steam.addons.iterdir())


@pytest.fixture
def game(steam, make_pipeline, tmp_path, web) -> Game:
    install_game(steam)
    steam.add_gma(PACK, player_addon("Miku", "Teto"), title="Pack Vocaloid")
    web.add(PACK, "Pack Vocaloid")
    return Game(steam, make_pipeline, tmp_path, web)


# --------------------------------------------------------------------------- modèle 3D


def test_model_from_an_addon_with_several(game):
    workshop = snapshot(game.steam.workshop)
    plan = game.replace_model("Teto")
    assert plan.headline == "Remplacer le modèle de Kotoko Utsugi par « Teto »"
    text = "\n".join(plan.details())
    assert "« Pack Vocaloid » (Workshop)" in text and "sprites de procès de Kotoko Utsugi ne changent pas" in text
    assert plan.issues == []

    stem = KOTOKO_MODEL.removesuffix(".mdl")
    assert b"Teto" in game.seen(f"{stem}.vvd") and b"Teto" in game.seen(f"{stem}.dx90.vtx")
    model = parse_model(game.seen(KOTOKO_MODEL))
    assert model.checksum == 1002 and model.name == KOTOKO_MODEL.removeprefix("models/")
    folder = model.material_dirs[0].replace("\\", "/")
    root = game.steam.addons / MODEL_DIR / "materials"
    textures = {v.value for v in parse_vmt((root / folder / "corps.vmt").read_text())[1]}
    assert folder.startswith("sam/") and len(textures) == 2 and all((root / f"{name}.vtf").is_file() for name in textures)
    arms = "models/dro/player/characters4/char5/c_arms/char5_arms"
    assert b"Teto" in game.seen(f"{arms}.vvd")  # les bras suivent
    assert game.seen(f"{KOTOKO_SPRITES}/ct_sprite_1.vtf") == game.catalog.game.read(f"{KOTOKO_SPRITES}/ct_sprite_1.vtf")
    assert b"origine" in game.seen(game.nagisa.base.model.replace(".mdl", ".vvd"))  # les autres personnages non plus
    assert snapshot(game.steam.workshop) == workshop  # les fichiers du Workshop sont intacts

    active = game.engine.active()
    assert {(r.character, r.model, r.origin.workshop_id) for r in active} == {("Kotoko Utsugi", "Teto", PACK)}
    game.engine.restore_model(KOTOKO)
    assert game.folders == [] and b"origine" in game.seen(f"{stem}.vvd")
    with pytest.raises(InstallError):
        game.engine.restore_model(KOTOKO)


def test_changing_the_model_says_what_will_change(game):
    game.replace_model("Miku")
    plan = game.replace_model("Teto")
    assert "Remplace votre réglage actuel : « Miku »." in plan.details()
    assert {r.model for r in game.engine.active()} == {"Teto"}
    assert all(name.startswith(REPLACEMENT_PREFIX) and "__sam" not in name for name in game.folders)


def test_other_addons_stay_but_come_second(game):
    stem = KOTOKO_MODEL.removesuffix(".mdl")
    game.steam.add_gma("55", model_files(stem, mark=b"autre addon"), title="Kotoko HD")
    assert game.pipeline.install("55").status is InstallStatus.INSTALLED
    manual = game.steam.addons / "a la main" / "models/dro/player/characters4/char5"
    manual.mkdir(parents=True)
    (manual / "char5.vvd").write_bytes(b"a la main")
    before = snapshot(game.steam.addons)
    plan = game.replace_model("Miku")
    assert any(line.startswith("« a la main » et « Kotoko HD » modifient aussi ce personnage") for line in plan.details())
    assert b"Miku" in game.seen(f"{stem}.vvd")
    after = snapshot(game.steam.addons)
    assert before.items() <= after.items()
    game.engine.restore_all(KOTOKO)
    assert snapshot(game.steam.addons) == before and game.seen(f"{stem}.vvd") == b"a la main"


def test_model_needing_another_addon(game, web):
    """Textures et animations rangées dans un addon requis : prises en compte s'il est là, signalées sinon."""
    files = player_addon("Rin", arms=False)
    textures = {n: files.pop(n) for n in list(files) if n.startswith("materials/")}
    files |= model_files("models/player/pack/rin", ModelSpec(includes=["models/m_anm.mdl", "models/pack/danse.mdl"]))
    game.steam.add_gma("61", files, title="Rin")
    web.add("61", "Rin", ["62"])
    web.add("62", "Rin — textures")
    addon = game.open("61")
    info = addon.models.usable[0]
    plan = game.engine.plan_model(addon, info, game.kotoko, [game.kotoko.base])
    texts = " ".join(i.text for i in plan.issues)
    assert "1 texture(s) introuvable(s)" in texts and "« Rin — textures », que Steam n'a pas encore téléchargé" in texts
    assert "ceux d'origine (l'addon n'en propose pas" in "\n".join(plan.details())

    game.steam.add_gma("62", textures | {"models/pack/danse.mdl": make_mdl(ModelSpec(includes=[]))}, title="Rin — textures")
    plan = game.engine.plan_model(game.open("61"), info, game.kotoko, [game.kotoko.base])
    assert plan.issues == []
    game.engine.apply_model(plan)
    assert (game.steam.addons / MODEL_DIR / "models/pack/danse.mdl").is_file()  # animation propre à ce modèle


def test_mesh_variants_of_the_original_are_covered(game):
    """Un maillage d'origine laissé à côté du nouveau modèle le rendrait invisible sur certaines cartes graphiques."""
    game.steam.add_gma("3648498163", {KOTOKO_MODEL.replace(".mdl", ".sw.vtx"): b"origine"}, title="PlayerModels DLC @ ST")
    game.catalog = load_catalog([game.steam.workshop], game.steam.addons.parent)[1]
    game.engine.catalog = game.catalog
    game.replace_model("Miku")
    assert b"Miku" in game.seen(KOTOKO_MODEL.replace(".mdl", ".sw.vtx"))


def in_game(game, folder: str, character) -> tuple[ModelFiles, bytes]:
    """(modèle que le jeu charge sur le PC du joueur, modèle d'origine : celui du serveur)."""
    stem, content = character.base.model.removesuffix(".mdl"), FolderContent(game.steam.addons / folder)
    meshes = {suffix: content.read(stem + suffix) for suffix in (".dx90.vtx", ".sw.vtx")}
    return ModelFiles(content.read(f"{stem}.mdl"), content.read(f"{stem}.vvd"), meshes), game.catalog.game.read(f"{stem}.mdl")


def looks(files: ModelFiles, body: int):
    return [Engine(files.mdl, files.vvd, vtx).draw(body) for vtx in files.vtx.values()]


def test_accessories_come_off_in_game_as_in_the_inventory(game):
    """Le personnage d'origine a un chapeau (3 versions) et un sac (2) : ceux de Yuma prennent leur place."""
    game.steam.add_gma(PACK, yuma_addon(), title="Rain Code")
    addon = game.open(PACK)
    info = addon.models.usable[0]
    plan = game.engine.plan_model(addon, info, game.kotoko, [game.kotoko.base])
    assert [a.name for a in plan.accessories] == ["hat", "raincoat", "tears"]
    assert "Dans l'inventaire du jeu, vous pourrez changer « hat » et « raincoat »." in plan.details()
    record = game.engine.apply_model(plan)[0]
    files, server = in_game(game, record.folder, game.kotoko)
    sliders = {g.name: (index, g.options) for index, g in enumerate(groups(files.mdl)) if g.options > 1}
    assert sliders == {"raincoat": (1, 3), "hat": (2, 2)}  # à la place du « chapeau » (3 versions) et du « sac » (2)
    seen = []
    for coat in range(3):
        for hat in range(2):
            preview = set_bodygroup(files.mdl, set_bodygroup(files.mdl, 0, 1, coat), 2, hat)
            sent = set_bodygroup(server, set_bodygroup(server, 0, 1, coat), 2, hat)
            assert looks(files, preview) == looks(files, sent)
            seen.append(str(looks(files, sent)))
    assert len(set(seen)) == 6
    # Le joueur préfère un autre départ, et ne veut pas que la cape bouge
    chosen = {2: Choice(1, True), 3: Choice(2, False), 4: Choice(1, False)}
    plan = game.engine.plan_model(addon, info, game.kotoko, [game.kotoko.base], chosen)
    assert "« hat »" in " ".join(plan.details()) and "raincoat" not in " ".join(plan.wearing())
    game.engine.apply_model(plan)
    record = active_replacements(game.steam.addons)[0]
    assert dict(record.choices) == chosen and [a.name for a in record.accessories] == ["hat", "raincoat", "tears"]
    assert [(s.index, s.options) for s in record.switches] == [(1, 3), (2, 2)]
    files, _server = in_game(game, record.folder, game.kotoko)
    assert [g.name for g in groups(files.mdl) if g.options > 1] == ["hat"]
    game.engine.restore_model(KOTOKO)
    assert not active_replacements(game.steam.addons)


def test_accessories_set_by_an_older_version_are_spotted(game):
    game.steam.add_gma(PACK, yuma_addon(), title="Rain Code")
    addon = game.open(PACK)
    game.engine.apply_model(game.engine.plan_model(addon, addon.models.usable[0], game.kotoko, [game.kotoko.base]))
    path = game.steam.addons / MODEL_DIR / RECORD_FILE
    assert not stuck_accessories(game.steam.addons, active_replacements(game.steam.addons)[0])
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in ("accessories", "switches", "choices"):
        del data[key]
    path.write_text(json.dumps(data), encoding="utf-8")
    old = active_replacements(game.steam.addons)[0]
    assert old.accessories is None and stuck_accessories(game.steam.addons, old)
    assert not stuck_accessories(None, old) and not stuck_accessories(game.steam.addons.parent, old)


def test_model_whose_accessories_cannot_be_prepared_still_works(game):
    """Fichiers que l'on ne sait pas réorganiser : le modèle est posé comme avant, tout figé, et on le dit."""
    files = yuma_addon()
    vvd = "models/raincode/yuma/yuma.vvd"
    files[vvd] = files[vvd][:64] + b"abime"
    game.steam.add_gma(PACK, files, title="Rain Code")
    addon = game.open(PACK)
    plan = game.engine.plan_model(addon, addon.models.usable[0], game.kotoko, [game.kotoko.base])
    assert not plan.accessories and any("n'ont pas pu être préparés" in i.text for i in plan.issues)
    game.engine.apply_model(plan)
    model = parse_model((game.steam.addons / MODEL_DIR).joinpath(*KOTOKO_MODEL.split("/")).read_bytes())
    assert all((value // g.base) % g.options == 0 for g in model.bodygroups for value in range(6))


def test_paths_stay_short_enough_for_the_game(game, monkeypatch):
    """Garry's Mod ne sait pas ouvrir un fichier dont le chemin dépasse 260 caractères."""
    deep = "models/player/un_auteur_qui_aime_les_noms_longs/personnage_tres_detaille/tenue_numero_un/textures_haute_definition"
    files = model_files("models/player/pack/rin", ModelSpec(folders=[deep.replace("/", "\\") + "\\"]))
    files[f"materials/{deep}/corps.vmt"] = f'"VertexLitGeneric" {{ "$basetexture" "{deep}/corps_haute_definition" }}'.encode()
    files[f"materials/{deep}/corps_haute_definition.vtf"] = make_vtf(4, 4, (1, 2, 3, 255))
    game.steam.add_gma("63", files, title="Rin")
    addon = game.open("63")
    plan = game.engine.plan_model(addon, addon.models.usable[0], game.kotoko, game.kotoko.outfits)
    assert max(len(rel) for files in plan.files.values() for rel in files) < 90
    assert plan.issues == [] and len(MODEL_DIR) < 60
    game.engine.addons_dir = game.steam.addons.joinpath(*["x" * 60] * 4)
    plan = game.engine.plan_model(addon, addon.models.usable[0], game.kotoko, game.kotoko.outfits)
    assert "260 caractères" in plan.issues[0].text


def test_unusable_model_is_refused(game):
    addon = game.open(PACK)
    prop = next(m for m in addon.models.models if not m.usable)
    with pytest.raises(InstallError):
        game.engine.plan_model(addon, prop, game.kotoko, game.kotoko.outfits)


# --------------------------------------------------------------------------- sprites


def test_a_single_png_replaces_a_single_expression(game):
    originals = {p: game.catalog.game.read(p) for p in game.catalog.game.under(KOTOKO_SPRITES)}
    plan = game.replace_sprite({"ct_sprite:3": png(300, 600, (250, 40, 40))}, "surprise.png")
    assert plan.headline == "Remplacer « Expression 3 » de Kotoko Utsugi par « surprise.png »"
    assert plan.details() == ["Expression 3 : « surprise.png » (votre PC)."]
    changed = {p for p, data in originals.items() if game.seen(p) != data}
    assert changed == {f"{KOTOKO_SPRITES}/ct_sprite_3.vtf", f"{KOTOKO_SPRITES}/ct_spriteico_3.vtf"}

    data = game.seen(f"{KOTOKO_SPRITES}/ct_sprite_3.vtf")
    image = read_image(data)
    assert (image.width(), image.height()) == (32, 64)  # dimensions de l'original
    top, bottom = opaque_box(image)[1::2]
    assert abs(top - 4) <= 1 and abs(bottom - 60) <= 1 and image.pixelColor(0, 0).alpha() == 0  # transparence conservée
    assert image.pixelColor(16, 32).red() > 230 and read_info(data[:512]).levels == 1

    game.engine.restore_sprites(KOTOKO, "", [Slot("ct_sprite", 3)])
    assert game.folders == [] and all(game.seen(p) == data for p, data in originals.items())  # l'icône est revenue aussi


def test_expressions_are_independent(game):
    game.replace_sprite({"ct_sprite:1": png(50, 90, (255, 0, 0))}, "a.png")
    first = game.seen(f"{KOTOKO_SPRITES}/ct_sprite_1.vtf")
    game.replace_sprite({"ct_sprite:2": png(50, 90, (0, 255, 0))}, "b.png")
    plan = game.replace_sprite({"ct_sprite:2": png(50, 90, (0, 0, 255))}, "c.png")
    assert "À la place de vos réglages actuels : Expression 2 (« b.png » (votre PC))." in plan.details()
    record = game.engine.current_sprites(KOTOKO, "")
    assert [(c.slot.key, c.origin.label, c.follows) for c in record.sprites] == [
        ("ct_sprite:1", "a.png", ""), ("ct_sprite:2", "c.png", ""),
        ("ct_spriteico:1", "a.png", "ct_sprite:1"), ("ct_spriteico:2", "c.png", "ct_sprite:2"),
    ]  # l'icône créée avec « b.png » a disparu avec elle
    assert game.seen(f"{KOTOKO_SPRITES}/ct_sprite_1.vtf") == first
    game.engine.restore_sprites(KOTOKO, "", [Slot("ct_sprite", 2)])
    assert game.seen(f"{KOTOKO_SPRITES}/ct_sprite_1.vtf") == first
    with pytest.raises(InstallError):
        game.engine.restore_sprites(KOTOKO, "", [Slot("ct_sprite", 2)])


def test_icons_supplied_with_the_expressions(game):
    """L'icône fournie par le pack est utilisée telle quelle, et suit son expression."""
    icon, face = make_vtf(16, 16, (1, 2, 3, 255)), png(50, 90, (255, 0, 0))
    builder = SpriteBuilder(game.catalog.game, game.catalog.characters, game.kotoko.base)
    sprite, small = Slot("ct_sprite", 2), Slot("ct_spriteico", 2)
    source = SpriteSource((_Memory({"i.vtf": icon}), "i.vtf"), Origin("Pack", "123", "i.vtf"), "ct_spriteico")
    changes, files = builder.build({sprite: SpriteSource(face, Origin("Pack", "123", "a.png"))}, icons={small: source})
    assert [(c.slot, c.follows, c.origin.detail) for c in changes] == [(sprite, "", "a.png"), (small, sprite.key, "i.vtf")]
    game.engine.apply_sprites(game.engine.plan_sprites(game.kotoko, game.kotoko.base, changes, files))
    assert game.seen(f"{KOTOKO_SPRITES}/ct_spriteico_2.vtf") == icon
    game.engine.restore_sprites(KOTOKO, "", [sprite])
    assert game.folders == []


def test_square_pictures_may_keep_their_scenery(game):
    """Visuel d'interruption avec décor : il remplit tout le cadre. Une expression, elle, garde ses proportions."""
    scene = png(300, 150, (0, 200, 0), transparent=False)
    game.replace_sprite({"ct_argue:1": scene, "ct_sprite:1": scene})
    argue = read_image(game.seen(f"{KOTOKO_SPRITES}/ct_argue.vtf"))
    assert opaque_box(argue) == (0, 0, argue.width(), argue.height())
    assert opaque_box(read_image(game.seen(f"{KOTOKO_SPRITES}/ct_sprite_1.vtf")))[1] > 10


def test_empty_image_is_refused_before_applying(game):
    from shinri_addon_manager.core.images import from_rgba, to_png

    nothing = SpriteSource(to_png(from_rgba(20, 40, bytes(3200))), Origin("vide.png"))
    builder = SpriteBuilder(game.catalog.game, game.catalog.characters, game.kotoko.base)
    with pytest.raises(InstallError, match="entièrement transparente"):
        builder.render(Slot("ct_sprite", 1), nothing, 200)


def test_model_and_sprites_from_two_addons(game):
    ready = make_vtf(64, 128, (9, 200, 9, 255), margin=6)
    folder = "materials/dro/sprites/characters/dr_ae/kotoko utsugi"
    game.steam.add_gma(SPRITES, {f"{folder}/ct_sprite_{n}.vtf": ready for n in (1, 2)} | {
        f"{folder}/ct_sprite_4.png": png(60, 120, (0, 0, 200)), f"{folder}/ct_objection.png": png(60, 60, (0, 0, 200)),
    }, title="Kotoko sprites")
    game.replace_model("Miku")
    models = {n for n in game.folders if "_modele" in n}
    addon = game.open(SPRITES)
    builder = SpriteBuilder(game.catalog.game, game.catalog.characters, game.kotoko.base)
    choices = {
        slot: SpriteSource((addon.content, image.path), Origin(addon.title, addon.workshop_id, image.path), image.slot.kind)
        for slot, image in match_slots(addon.images[0].images, builder.target).items()
    }
    assert {s.key for s in choices} == {"ct_sprite:1", "ct_sprite:2", "ct_sprite:4", "ct_objection:1"}
    game.engine.apply_sprites(game.engine.plan_sprites(game.kotoko, game.kotoko.base, *builder.build(choices)))
    assert game.seen(f"{folder}/ct_sprite_1.vtf") == ready  # déjà au format du jeu : copiée telle quelle
    assert game.seen(f"{folder}/ct_sprite_4.vtf")[:4] == b"VTF\0"  # PNG converti
    assert game.seen(f"{folder}/ct_objection.vtf")[:4] == b"VTF\0"  # image que Kotoko n'avait pas

    game.engine.restore_model(KOTOKO)
    assert [r.layer for r in game.engine.active()] == [Layer.SPRITES]
    game.replace_model("Teto")
    game.engine.restore_sprites(KOTOKO, "")
    assert {n for n in game.folders} == models
    game.engine.restore_all(KOTOKO)
    assert game.folders == []


def test_relief_of_the_original_is_flattened(steam, make_pipeline, tmp_path, web):
    install_game(steam, relief=True)
    game = Game(steam, make_pipeline, tmp_path, web)
    game.replace_sprite({"ct_sprite:1": png(50, 90, (255, 0, 0))})
    relief = f"{KOTOKO_SPRITES}/ct_sprite_1_n.vtf"
    assert game.seen(relief) != game.catalog.game.read(relief)
    game.engine.restore_sprites(KOTOKO, "", [Slot("ct_sprite", 1)])
    assert game.folders == []


def test_team_debate_needs_four_images(game):
    """Kotoko n'a pas d'images de débat d'équipe : le jeu ne les affiche que si les quatre existent."""
    game.replace_sprite({"scrum_sprite:1": png(50, 90, (255, 0, 0))})
    assert [c.slot.key for c in game.engine.active()[0].sprites] == [f"scrum_sprite:{n}" for n in range(1, 5)]
    game.engine.restore_sprites(KOTOKO, "", [Slot("scrum_sprite", 3)])
    assert game.folders == []


def test_warnings_about_images(game):
    builder = SpriteBuilder(game.catalog.game, game.catalog.characters, game.kotoko.base)
    choices = {
        Slot("ct_sprite", 1): SpriteSource(png(50, 90, (1, 2, 3), transparent=False), Origin("photo.png")),
        Slot("ct_sprite", 2): SpriteSource(png(8, 12, (1, 2, 3)), Origin("mini.png")),
        Slot("ct_sprite", 3): SpriteSource(png(200, 400, (1, 2, 3)), Origin("bien.png")),
    }
    issues = builder.check(choices, {slot: builder.render(slot, source, 100) for slot, source in choices.items()})
    assert [(i.level, i.text.split(" »")[0]) for i in issues] == [("warn", "« photo.png"), ("info", "« mini.png")]


# --------------------------------------------------------------------------- pannes


@pytest.mark.parametrize("failing", range(1, 7))
def test_failure_halfway_restores_the_previous_look(game, monkeypatch, failing):
    """Quel que soit le renommage qui échoue, le personnage garde exactement son apparence précédente."""
    game.replace_model("Miku")
    before = snapshot(game.steam.addons)
    calls = []
    real = folder_swap.rename_with_retry

    def flaky(source, target, **options):
        calls.append(target)
        if len(calls) == failing:
            raise PermissionError(13, "Accès refusé")
        real(source, target, **options)

    monkeypatch.setattr(folder_swap, "rename_with_retry", flaky)
    outfits = len(game.kotoko.outfits)
    if failing <= 2 * outfits:  # pendant l'échange lui-même
        with pytest.raises(InstallError) as caught:
            game.replace_model("Teto")
        assert "rien n'a été changé" in caught.value.message
        assert snapshot(game.steam.addons) == before
    else:  # pendant le rangement : le nouveau modèle est en place, il ne reste qu'à nettoyer
        game.replace_model("Teto")
        assert {r.model for r in game.engine.active()} == {"Teto"}
        monkeypatch.undo()
        recover_interrupted_installs(game.steam.addons, game.tmp / "quarantaine")
        assert not [n for n in game.folders if "__sam" in n]


def test_disk_error_while_writing(game, monkeypatch):
    game.replace_model("Miku")
    before = snapshot(game.steam.addons)
    monkeypatch.setattr(folder_swap.FolderSwap, "_write", lambda *a: (_ for _ in ()).throw(OSError(28, "Disque plein")))
    with pytest.raises(InstallError):
        game.replace_model("Teto")
    assert snapshot(game.steam.addons) == before


def test_cancel_changes_nothing(game):
    game.replace_model("Miku")
    before = snapshot(game.steam.addons)
    addon = game.open(PACK)
    plan = game.engine.plan_model(addon, addon.models.usable[1], game.kotoko, game.kotoko.outfits)
    game.engine.cancel = CancelToken()
    game.engine.cancel.cancel()
    with pytest.raises(Exception, match="annulée"):
        game.engine.apply_model(plan)
    assert snapshot(game.steam.addons) == before


def test_power_cut_between_two_renames(game):
    """Fichiers laissés tels quels par une coupure de courant : l'ancienne apparence revient au lancement suivant."""
    game.replace_model("Miku")
    before = snapshot(game.steam.addons)
    folder = game.steam.addons / MODEL_DIR
    os.rename(folder, folder.with_name(MODEL_DIR + ".__sam_old_0123abcd"))
    shutil.copytree(
        folder.with_name(MODEL_DIR + ".__sam_old_0123abcd"), folder.with_name(MODEL_DIR + ".__sam_new_0123abcd"),
        copy_function=shutil.copyfile,
    )
    recover_interrupted_installs(game.steam.addons)
    assert snapshot(game.steam.addons) == before


# --------------------------------------------------------------------------- respect de ce qui n'est pas à nous


def test_files_added_by_the_player_are_kept(game):
    game.replace_model("Miku")
    mine = game.steam.addons / MODEL_DIR / "materials/moi/perso.vmt"
    mine.parent.mkdir(parents=True)
    mine.write_text("à moi")
    game.replace_model("Teto")
    assert mine.read_text() == "à moi"
    result = game.engine.restore_all(KOTOKO)
    assert result.kept == [MODEL_DIR] and mine.read_text() == "à moi"
    assert list(snapshot(game.steam.addons)) == [f"{MODEL_DIR}/materials/moi/perso.vmt"]
    game.replace_model("Miku")  # ce reste n'empêche pas un nouveau remplacement, et n'est toujours pas écrasé
    assert mine.read_text() == "à moi" and [r.model for r in game.engine.active()][:1] == ["Miku"]


def test_unreadable_records_are_ignored(game):
    game.replace_model("Miku")
    record = game.steam.addons / MODEL_DIR / RECORD_FILE
    data = json.loads(record.read_text(encoding="utf-8"))
    assert Replacement.read(record.parent).character == "Kotoko Utsugi" and data["origin"]["workshop_id"] == PACK
    for text in ("", "[]", '{"layer": "modele"}', json.dumps(data | {"files": 3})):
        record.write_text(text, encoding="utf-8")
        assert MODEL_DIR not in {r.folder for r in active_replacements(game.steam.addons)}


def test_priority_and_conflicts_ignore_replacements(game):
    """Un addon installé n'est pas « masqué par erreur » par un personnage que le joueur a choisi de remplacer."""
    stem = KOTOKO_MODEL.removesuffix(".mdl")
    game.steam.add_gma("55", model_files(stem, mark=b"HD"), title="Kotoko HD")
    game.pipeline.install("55")
    game.replace_model("Miku")
    folder = next(n for n in game.folders if n.startswith("kotoko_hd"))
    report = game.pipeline.conflicts()
    assert report.masked_by(folder) and not report.unwanted(folder)
    assert report.label(report.masked_by(folder)[0].winner) == "Remplacement de Kotoko Utsugi (modèle)"
    result = game.pipeline.set_priority("55", True)
    assert result.ok and game.pipeline.set_priority("55", True).message.endswith("déjà l'addon le plus prioritaire.")
    assert b"Miku" in game.seen(f"{stem}.vvd")  # le choix du joueur reste devant
    assert "doublon" not in game.pipeline.install("55").notice


# --------------------------------------------------------------------------- ouvrir un addon


def test_opening_problems_are_explained(game, web):
    with pytest.raises(AddonNotFound, match="n'est pas encore téléchargé"):
        web.add("71", "Luka")
        game.open("https://steamcommunity.com/sharedfiles/filedetails/?id=71")
    web.add_collection("72", "Tous mes modèles", [PACK])
    with pytest.raises(IsCollection, match="Tous mes modèles"):
        game.open("72")


def test_legacy_addons_are_unpacked_aside_then_cleaned(game):
    game.steam.add_legacy("73", player_addon("Gumi"), title="Gumi")
    addon = game.open("73")
    assert [m.name for m in addon.models.usable] == ["Gumi"]
    assert len(list((game.tmp / "apercus").iterdir())) == 1
    del addon
    assert not any((game.tmp / "apercus").iterdir())


def test_installing_a_playermodel_does_not_replace_anyone(game):
    assert game.pipeline.install(PACK).ok
    assert game.engine.active() == [] and b"origine" in game.seen(KOTOKO_MODEL.replace(".mdl", ".vvd"))
