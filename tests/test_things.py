"""Objets 3D du jeu (décor, objets en main, véhicules) : les trouver, les dessiner, les remplacer par ceux d'un addon, et revenir."""

from __future__ import annotations

import os
import struct

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("soundfile")

from shinri_addon_manager.core.content import Content, FolderContent  # noqa: E402
from shinri_addon_manager.core.drawing import draw, picture_of, read_shape  # noqa: E402
from shinri_addon_manager.core.engine_check import refusal  # noqa: E402
from shinri_addon_manager.core.errors import InstallError, SamError  # noqa: E402
from shinri_addon_manager.core.fair_play import UnfairError  # noqa: E402
from shinri_addon_manager.core.game_files import GameFiles  # noqa: E402
from shinri_addon_manager.core.mdl import parse_model  # noqa: E402
from shinri_addon_manager.core.overrides import resource_changes  # noqa: E402
from shinri_addon_manager.core.packs import RESOURCE, open_pack  # noqa: E402
from shinri_addon_manager.core.replacements import Origin  # noqa: E402
from shinri_addon_manager.core.reporter import CancelToken, Reporter  # noqa: E402
from shinri_addon_manager.core.reserve import Target  # noqa: E402
from shinri_addon_manager.core.resize import Resize, resized  # noqa: E402
from shinri_addon_manager.core.resource_builder import ResourceBuilder, ResourceOrder, ResourceSource  # noqa: E402
from shinri_addon_manager.core.resources import Kind, build_index, is_thing  # noqa: E402
from shinri_addon_manager.core.share_code import Shared, decode, encode, fits  # noqa: E402
from shinri_addon_manager.core.things import build_thing, reader  # noqa: E402
from shinri_addon_manager.gui.resource_jobs import apply_job, file_source, restore_resources_job  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .effects import DOOR, TRAP, beside, drawing, effects  # noqa: E402
from .objects import BOARD, CART, ISLAND, RADIO, crate, island  # noqa: E402
from .test_packs import Pc, qapp_core  # noqa: E402,F401
from .test_reserve import Player  # noqa: E402

pytestmark = pytest.mark.usefixtures("qapp_core")
ADDON = "3800000201"
SOFA, LAMP = "models/deco/canape", "models/deco/lampe"
board, radio, cart, door = (f"{stem}.mdl" for stem in (BOARD, RADIO, CART, DOOR))


class Files(Content):
    """Addon en mémoire."""

    title = "Essai"

    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files

    def names(self) -> list[str]:
        return list(self.files)

    def __contains__(self, path: object) -> bool:
        return path in self.files

    def size(self, path: str) -> int:
        return len(self.files[path])

    def read(self, path: str) -> bytes:
        return self.files[path]

    def head(self, path: str, length: int, offset: int = 0) -> bytes:
        return self.files[path][offset : offset + length]


def deco() -> dict[str, bytes]:
    return crate(SOFA, (45, 60, 30), (200, 30, 30), checksum=501) | crate(LAMP, (40, 40, 90), (250, 230, 120), checksum=502, solid=False)


def make_pc(base, *, addons: tuple[str, ...] = ()) -> Pc:  # noqa: ANN001
    pc = Pc(base, addons)
    pc.steam.add_gma(ISLAND, island(), title="Content 4 @ ST")
    pc.steam.add_gma(ADDON, deco(), title="Déco")
    return pc


@pytest.fixture
def pc(tmp_path) -> Pc:
    return make_pc(tmp_path / "pc")


def put(pc: Pc, target: str, stem: str = SOFA) -> None:
    content = pc.engine()._opener(ADDON).content
    pc.resource(target, (content, f"{stem}.mdl"), Origin("Déco", ADDON, f"{stem}.mdl"))


def placed(pc: Pc) -> dict[str, bytes]:
    """Fichiers du dossier des objets."""
    folder = pc.steam.addons / "!!ressource_objets"
    return {name: data for name, data in kit.snapshot(folder).items() if not name.endswith(".json")} if folder.is_dir() else {}


# --------------------------------------------------------------------------- trouver


def test_the_game_s_objects_are_listed(pc):
    index = build_index(pc.shop.known[1], pc.steam.addons.parent)
    found = {r.path: (r.title, r.place) for r in index.resources if r.kind is Kind.PROPS}
    assert found == {
        board: ("Tableau blanc", "Île Jabberwock"), radio: ("Talkie-walkie", "Vu par les autres"),
        cart: ("Voiturette : carrosserie", "Véhicules"),
    }  # ni les personnages, ni leurs bras, ni les animations
    assert index.locate("dro/dr2/entities/whiteboard.mdl") == (index.get(board), True) and index.variants(index.get(board)) == []
    with pytest.raises(InstallError, match="Personnages"):
        index.locate(kit.KOTOKO_MODEL)
    for wrong in ("materials/x.mdl", "models/x.vtf"):
        with pytest.raises(InstallError):
            index.locate(wrong)


@pytest.mark.parametrize("path, expected", [
    ("models/dro/dr2/entities/whiteboard.mdl", True), ("models/props/security_camera.mdl", True), ("models/weapons/w_harmonica.mdl", True),
    ("models/dro/player/characters1/char1/char1.mdl", False), ("models/kaesar/danganronpa/theservant/theservant.mdl", False),
    ("models/pacagma/dangaronpa/chisa/chisa_arms.mdl", False), ("models/raincode/yuma/yuma_viewarms.mdl", False),
    ("models/drp_props/char_sprite_flip.mdl", False),  # panneau sur lequel le jeu peint les sprites du procès
    ("models/weapons/tfa_nmrih/v_fa_sv10_camera.mdl", False), ("models/weapons/c_arms_animations.mdl", False), ("sound/x.wav", False),
])
def test_what_counts_as_an_object(path, expected):
    assert is_thing(path) is expected


# --------------------------------------------------------------------------- dessiner


def colour_at(image, x: int, y: int) -> tuple[int, int, int, int]:  # noqa: ANN001
    return image.pixelColor(x, y).getRgb()


def test_drawing_shows_the_right_colour_and_shape():
    files = island()
    image, shape = picture_of(board, files.get, 200)
    assert (image.width(), image.height()) == (200, 200) and shape.size == (4, 60, 40) and len(shape.places) == 12
    red, green, blue, alpha = colour_at(image, 100, 100)
    assert alpha == 255 and red == green == blue > 120  # tableau blanc, un peu ombré
    assert colour_at(image, 3, 3)[3] == 0  # autour : transparent
    red, green, blue, _alpha = colour_at(picture_of(radio, files.get, 120)[0], 60, 60)
    assert blue > 90 and max(red, green) < 60


def test_same_scale_to_compare_two_objects():
    files = island()
    wide = lambda image: sum(colour_at(image, x, 100)[3] > 100 for x in range(200))  # noqa: E731
    alone, beside = picture_of(board, files.get, 200)[0], picture_of(board, files.get, 200, like=(180, 10, 10))[0]
    assert 2.6 < wide(alone) / wide(beside) < 3.4


def test_holes_in_a_texture_are_seen_through():
    files = crate(BOARD)
    name = next(n for n in files if n.endswith(".vmt"))
    clear = {n: kit.make_vtf(16, 16, (200, 40, 40, 0)) if n.endswith(".vtf") else data for n, data in files.items()}
    assert colour_at(picture_of(board, clear.get, 80)[0], 40, 40)[3] == 255  # transparence sans effet : le jeu ne s'en sert pas
    clear[name] = clear[name].replace(b"{\n", b'{\n\t"$alphatest" "1"\n')
    assert colour_at(picture_of(board, clear.get, 80)[0], 40, 40)[3] == 0


def test_an_object_without_texture_is_still_drawn():
    files = {name: data for name, data in crate(BOARD).items() if not name.startswith("materials/")}
    red, green, blue, alpha = colour_at(picture_of(board, files.get, 80)[0], 40, 40)
    assert alpha == 255 and max(red, green, blue) - min(red, green, blue) < 12


@pytest.mark.parametrize("suffix", [".mdl", ".vvd", ".dx90.vtx"])
def test_damaged_files_never_crash(suffix):
    files = crate(BOARD)
    whole = files[BOARD + suffix]
    for cut in range(0, len(whole), max(1, len(whole) // 40)):
        try:
            draw(read_shape(*(whole[:cut] if s == suffix else files[BOARD + s] for s in (".mdl", ".vvd", ".dx90.vtx"))), files.get, 40)
            assert cut > len(whole) // 2, "un fichier réduit à presque rien ne peut pas être lu"
        except SamError:
            pass


# --------------------------------------------------------------------------- remplacer


def test_an_object_takes_the_place_of_another(pc):
    before = kit.snapshot(pc.steam.workshop)
    put(pc, board)
    files = placed(pc)
    model = parse_model(files[board])
    assert model.name == "dro/dr2/entities/whiteboard.mdl" and model.checksum == 501 and refusal(files[board]) == ""
    assert files[f"{BOARD}.vvd"] == deco()[f"{SOFA}.vvd"] and files[f"{BOARD}.dx90.vtx"] == deco()[f"{SOFA}.dx90.vtx"]
    solid = files[f"{BOARD}.phy"]  # la forme du tableau, pour rester d'accord avec le serveur ; raccordée au canapé
    assert solid[16:] == island()[f"{BOARD}.phy"][16:] and struct.unpack_from("<i", solid, 12)[0] == 501
    own = [name for name in files if name.startswith("materials/")]
    assert len(own) == 2 and all(name.startswith("materials/sam/") for name in own)
    change = resource_changes(pc.steam.addons)[board]
    assert set(change.files) == set(files) and change.notes == ()
    red, green, _blue, alpha = colour_at(picture_of(board, reader([FolderContent(pc.steam.addons / "!!ressource_objets")], GameFiles()), 100)[0], 50, 50)
    assert alpha == 255 and red > 2 * green  # c'est bien le canapé rouge, avec sa texture
    assert kit.snapshot(pc.steam.workshop) == before


def test_what_players_walk_through_stays_that_way(pc):
    """La voiturette n'a pas de forme pour les collisions : on ne lui en donne pas une que le serveur ignore."""
    put(pc, cart, SOFA)
    assert not any(name.endswith(".phy") for name in placed(pc))


def test_objects_come_and_go_one_by_one(pc):
    put(pc, board)
    first = placed(pc)
    put(pc, radio, LAMP)
    both = placed(pc)
    assert first.items() <= both.items() and len(both) > len(first)
    pc.run(restore_resources_job(pc.shop, [radio]))
    assert placed(pc) == first
    put(pc, board, LAMP)  # un autre à la place : plus rien du premier
    assert not set(first) & {name for name in placed(pc) if name.startswith("materials/")} or placed(pc) != first
    assert parse_model(placed(pc)[board]).checksum == 502
    pc.run(restore_resources_job(pc.shop, [board]))
    assert not (pc.steam.addons / "!!ressource_objets").exists()


def test_switch_off_then_on(pc):
    put(pc, board)
    put(pc, radio, LAMP)
    player, before = Player(pc), kit.snapshot(pc.steam.addons)
    (saved,) = player.off(Target(paths=(board,))).off
    assert saved.name == "Tableau blanc, Île Jabberwock" and set(resource_changes(pc.steam.addons)) == {radio}
    assert not any("whiteboard" in name for name in placed(pc))
    player.on(saved.id)
    assert kit.snapshot(pc.steam.addons) == before and not player.saved
    put(pc, board, LAMP)  # un autre prend sa place : le premier est gardé
    (kept,) = player.reserve.all()
    player.on(kept.id)
    assert placed(pc).keys() == {n.split("/", 1)[1] for n in before if n.startswith("!!ressource_objets/") and not n.endswith(".json")}
    player.off()
    assert not placed(pc) and len(player.saved) == 3


# --------------------------------------------------------------------------- prévenir


def thing(files: dict[str, bytes], target: str = board, stem: str = SOFA, size: float | None = 0.0, game: dict | None = None):  # noqa: ANN201
    content = Files(island() | (game or {}))
    known = GameFiles()
    known._index = dict.fromkeys(content.names(), content)  # type: ignore[arg-type]
    return build_thing([Files(files)], f"{stem}.mdl", target, known, size)


def test_the_player_is_told_what_may_look_odd():
    texts = lambda built: " ".join(issue.text for issue in built.issues)  # noqa: E731
    assert texts(thing(crate(SOFA, (4, 62, 40)))) == ""
    assert "3 fois plus grand" in texts(thing(crate(SOFA, (10, 180, 80)))) and "2 fois plus petit" in texts(thing(crate(SOFA, (10, 30, 20))))
    bare = thing(crate(SOFA, (4, 60, 40), painted=False))
    assert [i.level for i in bare.issues] == ["warn"] and "damier rose et noir" in texts(bare)
    held = thing(crate(SOFA, (3, 6, 8)), radio)
    assert "mal placé dans la main" in texts(held) and "moins d'animations" in texts(held)
    fitted = thing(crate(SOFA, (3, 6, 8), bones=("racine", "ValveBiped.Bip01_R_Hand"), sequences=3), radio)
    assert texts(fitted) == ""


# --------------------------------------------------------------------------- à la bonne taille


def moved(stem: str, size: tuple[float, float, float], shift: tuple[float, float, float], **more) -> dict[str, bytes]:  # noqa: ANN003
    """Caisse dont l'origine n'est pas au milieu."""
    files = crate(stem, size, **more)
    mdl, vvd = resized(files[f"{stem}.mdl"], files[f"{stem}.vvd"], Resize(1.0, shift))
    return files | {f"{stem}.mdl": mdl, f"{stem}.vvd": vvd}


def box(built) -> list[tuple[float, float]]:  # noqa: ANN001
    """Encombrement de l'objet posé, relu dans les fichiers destinés au jeu : (début, fin) sur chaque axe."""
    whole = lambda payload: payload if isinstance(payload, bytes) else payload[0].read(payload[1])  # noqa: E731
    shape = read_shape(*(whole(built.files[BOARD + suffix]) for suffix in (".mdl", ".vvd", ".dx90.vtx")))
    corners = shape.places.reshape(-1, 3)
    assert corners.min() == pytest.approx(built.shape.places.min(), abs=1e-3) and refusal(whole(built.files[board])) == ""
    return [(round(float(a), 2), round(float(b), 2)) for a, b in zip(corners.min(0), corners.max(0))]


def test_a_giant_takes_the_size_of_what_it_replaces():
    """Tableau de 4 × 60 × 40, centré sur son origine ; la statue fait 300 de haut, posée sur la sienne."""
    statue = moved(SOFA, (30, 150, 300), (100, 0, 150))
    built = thing(statue, size=None)
    assert built.size == 1.0 and not built.stuck and "5 fois plus grand que l'original : il a été réduit" in built.issues[0].text
    assert box(built) == [(-3, 3), (-15, 15), (-20, 40)]  # même encombrement, sur le même sol, au même endroit
    assert box(thing(statue, size=1.5)) == [(-4.5, 4.5), (-22.5, 22.5), (-20, 70)]
    tiny = thing(crate(SOFA, (1, 6, 4)), size=None)
    assert tiny.size == 1.0 and box(tiny)[1:] == [(-30, 30), (-20, 20)] and "10 fois plus petit que l'original : il a été agrandi" in tiny.issues[0].text


@pytest.mark.parametrize("shift, expected", [
    ((0, 0, 20), [(-2, 2), (-15, 15), (0, 60)]),  # posé par terre
    ((0, 0, -20), [(-2, 2), (-15, 15), (-60, 0)]),  # accroché au plafond
    ((2, 0, 0), [(0, 4), (-15, 15), (-20, 40)]),  # contre un mur
    ((-2, 30, 0), [(-4, 0), (0, 30), (-20, 40)]),  # contre un mur, dans un coin
])
def test_it_stays_on_the_floor_the_ceiling_or_the_wall(shift, expected):
    game = moved(BOARD, (4, 60, 40), shift)
    assert box(thing(moved(SOFA, (20, 150, 300), (7, 8, 9)), size=1.0, game=game)) == expected


@pytest.mark.parametrize("width, asked, got", [
    (70, None, 0.0), (70, 0.0, 0.0), (80, 1.25, 1.25),  # presque la même taille : rien à imposer
    (300, None, 1.0), (300, 0.0, 1.5), (300, 3.0, 1.5), (20, None, 1.0), (20, 0.0, 0.75), (70, 0.2, 0.75),
])
def test_it_stays_close_to_the_size_of_the_original(width, asked, got):
    """De 75 à 150 % : un géant se verrait de partout, et un nain ne cacherait plus rien. Même si l'addon l'a fait pour cette place."""
    for stem in (SOFA, BOARD):
        built = thing(crate(stem, (width / 10, width, width)), stem=stem, size=asked)
        assert built.size == got and max(b - a for a, b in box(built)) == pytest.approx(60 * got or width, abs=0.05)


def fixed(files: dict[str, bytes], stem: str = SOFA) -> dict[str, bytes]:
    """Ses animations sont dans un autre fichier : on ne peut pas changer sa taille."""
    mdl = bytearray(files[f"{stem}.mdl"])
    struct.pack_into("<i", mdl, 352, 1)
    return files | {f"{stem}.mdl": bytes(mdl)}


def test_an_object_whose_size_cannot_change():
    kept = thing(fixed(crate(SOFA, (10, 70, 40))), size=1.25)
    assert kept.size == 0.0 and "autre fichier" in kept.stuck
    with pytest.raises(UnfairError, match="5 fois plus grand que l'original, et sa taille ne peut pas changer") as caught:
        thing(fixed(crate(SOFA, (10, 300, 200))), size=None)
    assert "autre fichier" in caught.value.hint
    with pytest.raises(UnfairError, match="2 fois plus petit que l'original, et sa taille ne peut pas changer"):
        thing(fixed(crate(SOFA, (10, 30, 30))), size=None)


# --------------------------------------------------------------------------- ne pas aider à tricher


def through(files: dict[str, bytes], stem: str = SOFA, *, hole: float = 2.0, setting: str = "$alphatest") -> dict[str, bytes]:
    """Le même objet, avec un trou dans sa texture. ``hole`` : sa largeur, par rapport à la face ; 2 : toute la face."""
    name = next(n for n in files if n.endswith(".vtf") and n.rsplit("/", 1)[-1] == f"{stem.rsplit('/', 1)[-1]}.vtf")
    image = drawing(lambda x, y: (0.5, 0.4, 0.3, ((abs(x) > hole) | (abs(y) > hole)).astype(float)), 128)
    return files | {name: kit.vtf_of(image), beside(name): files[beside(name)].replace(b"{\n", b'{\n\t"%s" "1"\n' % setting.encode(), 1)}


def test_an_object_that_hides_much_less_is_refused():
    wide = crate(SOFA, (4, 60, 40))
    assert thing(wide).issues == [] and thing(through(wide, hole=0.5)).issues == []  # un quart en moins : accepté
    for files in (crate(SOFA, (4, 60, 15)), through(wide), through(wide, hole=0.8), through(wide, setting="$translucent")):
        with pytest.raises(UnfairError, match="On verrait mieux derrière"):
            thing(files)
    assert thing(through(crate(SOFA, (3, 6, 8))), radio).issues  # une radio ne cachait personne : peu importe


def test_a_door_hides_all_that_the_original_hid():
    other = crate(SOFA, (4, 50, 100), (30, 90, 30))
    assert thing(other, door, game=effects(), size=1.5).size == 1.0  # exactement la taille de l'original, quoi que l'on demande
    assert thing(crate(SOFA, (8, 100, 200)), door, game=effects(), size=None).size == 1.0
    for files in (through(other, hole=0.1), through(other), crate(SOFA, (4, 44, 100)), crate(SOFA, (4, 40, 100))):
        with pytest.raises(UnfairError, match="On verrait mieux derrière") as caught:
            thing(files, door, game=effects())
        assert "sans trou ni vitre" in caught.value.hint
    with pytest.raises(UnfairError, match="sa taille ne peut pas changer"):
        thing(fixed(crate(SOFA, (4, 60, 120))), door, game=effects())
    with pytest.raises(UnfairError, match="illisible"):  # rien à quoi la comparer
        thing(other, door, game={name: data for name, data in effects().items() if name != f"{DOOR}.vvd"})


def test_traps_are_neither_listed_nor_replaced(pc):
    pc.steam.add_gma("3865021607", effects(), title="Effects @ ST")
    index = build_index(pc.shop.known[1], pc.steam.addons.parent)
    assert index.get(f"{TRAP}.mdl") is None and [r.path for r in index.withheld] == [f"{TRAP}.mdl"] and index.get(door) is not None
    assert index.refuses("piège") and index.refuses("piège", Kind.PROPS) and not index.refuses("porte") and not index.refuses("piège", Kind.SOUND)
    with pytest.raises(InstallError, match="un avantage"):
        index.locate(f"{TRAP}.mdl")


def test_what_is_held_stays_in_the_hand():
    """Agrandi autour de la main qui le porte : le déplacer n'aurait aucun effet en jeu."""
    files = moved(SOFA, (30, 60, 80), (5, 5, 5), bones=("racine", "ValveBiped.Bip01_R_Hand"))
    built = thing(files, radio, size=1.0)
    corners = built.shape.places.reshape(-1, 3)
    assert corners.min(0) == pytest.approx([-1, -2.5, -3.5]) and corners.max(0) == pytest.approx([2, 3.5, 4.5])


def test_the_chosen_size_is_remembered_and_shared(pc, tmp_path):
    put(pc, board, LAMP)  # 90 de haut, pour un tableau de 60
    assert resource_changes(pc.steam.addons)[board].size == 0.0  # 1,5 fois plus grande : elle garde sa taille
    content = pc.engine()._opener(ADDON).content
    source = ResourceSource((content, f"{LAMP}.mdl"), Origin("Déco", ADDON, f"{LAMP}.mdl"))
    pc.run(apply_job(pc.shop, build_index(pc.shop.known[1], None), [ResourceOrder(board, source, size=1.25)]))
    assert resource_changes(pc.steam.addons)[board].size == 1.25
    path = pc.export()
    assert open_pack(path).pack.items[0].size == 1.25
    friend = make_pc(tmp_path / "ami")
    friend.install(path)
    assert placed(friend) == placed(pc) and resource_changes(friend.steam.addons)[board].size == 1.25
    again = decode(encode(Shared("Déco", "Vildox", "", [open_pack(path).pack])))
    assert again.packs[0].items[0].size == 1.25


def test_warnings_are_kept_with_the_object(pc):
    pc.steam.add_gma("3800000202", crate(SOFA, (4, 60, 40), painted=False), title="Sans textures")
    content = pc.engine()._opener("3800000202").content
    pc.resource(board, (content, f"{SOFA}.mdl"), Origin("Sans textures", "3800000202", f"{SOFA}.mdl"))
    (note,) = resource_changes(pc.steam.addons)[board].notes
    assert "damier rose et noir" in note


def test_unusable_models_are_refused(pc):
    index = build_index(pc.shop.known[1], None)
    without = {name: data for name, data in crate(SOFA).items() if not name.endswith(".vvd")}
    broken = crate(SOFA) | {f"{SOFA}.mdl": b"IDST" + bytes(500)}
    for files, reason in ((without, "Il manque des fichiers"), (broken, "."),):
        with pytest.raises(SamError, match=reason):
            thing(files)
    for source, reason in (
        (ResourceSource(b"IDST", Origin("seul.mdl", "", "C:/seul.mdl")), "sommets et ses textures"),
        (ResourceSource((Files({"materials/x.png": b""}), "materials/x.png"), Origin("x.png")), "autre objet 3D"),
    ):
        with pytest.raises(InstallError, match=reason):
            ResourceBuilder(index).build([ResourceOrder(board, source)])
    assert not placed(pc)


def test_a_model_from_a_folder_on_the_pc(tmp_path):
    root = tmp_path / "Mes meubles"
    for name, data in deco().items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    source = file_source(root / f"{SOFA}.mdl")
    assert isinstance(source.data, tuple) and source.data[1] == f"{SOFA}.mdl" and source.origin.label == "canape.mdl"
    alone = tmp_path / "canape.mdl"
    alone.write_bytes(deco()[f"{SOFA}.mdl"])
    with pytest.raises(InstallError, match="sorti de son addon"):
        file_source(alone)


# --------------------------------------------------------------------------- partager


def test_an_object_travels_as_a_reference(pc, tmp_path):
    put(pc, board)
    path = pc.export()
    (item,) = open_pack(path).pack.items
    assert (item.kind, item.path, item.source.workshop_id, item.source.detail) == (RESOURCE, board, ADDON, f"{SOFA}.mdl") and fits(item)
    friend = make_pc(tmp_path / "ami")
    assert "déjà" not in friend.install(path) and placed(friend) == placed(pc)
    again = decode(encode(Shared("Déco", "Vildox", "", [open_pack(path).pack])))
    assert again.packs[0].items[0].path == board
    friend.run(restore_resources_job(friend.shop, [board]))
    assert not placed(friend)


def test_removing_the_pack_brings_the_previous_object_back(pc, tmp_path):
    put(pc, board)
    path = pc.export()
    friend = make_pc(tmp_path / "ami")
    put(friend, board, LAMP)
    put(friend, radio, LAMP)
    before = friend.seen()
    friend.install(path)
    assert parse_model(placed(friend)[board]).checksum == 501
    friend.engine().remove(open_pack(path).pack.id)
    assert friend.seen() == before


def test_an_object_from_the_pc_stays_there(pc, tmp_path):
    """Des dizaines de fichiers, peut-être d'un autre auteur : on ne les envoie pas."""
    root = tmp_path / "Mes meubles"
    for name, data in deco().items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    source = file_source(root / f"{SOFA}.mdl")
    pc.resource(board, source.data, source.origin)
    assert placed(pc) and pc.engine().exportable() == []


def test_a_failure_changes_nothing(pc, monkeypatch):
    put(pc, board)
    before = kit.snapshot(pc.steam.addons)
    from shinri_addon_manager.core import folder_swap

    monkeypatch.setattr(folder_swap, "write_payload", lambda *_a, **_k: (_ for _ in ()).throw(OSError(28, "disque plein")), raising=False)
    monkeypatch.setattr(folder_swap.FolderSwap, "commit", lambda _self: (_ for _ in ()).throw(OSError(28, "disque plein")))
    with pytest.raises((SamError, OSError)):
        put(pc, radio, LAMP)
    monkeypatch.undo()
    assert kit.snapshot(pc.steam.addons) == before


def test_cancelling_leaves_the_game_alone(pc):
    token = CancelToken()
    token.cancel()
    from shinri_addon_manager.core.errors import OperationCancelled
    from shinri_addon_manager.gui.resource_jobs import ResourceDraft, apply_job

    content = pc.engine()._opener(ADDON).content
    draft = ResourceDraft("Déco", ResourceSource((content, f"{SOFA}.mdl"), Origin("Déco", ADDON, f"{SOFA}.mdl")))
    index = build_index(pc.shop.known[1], None)
    with pytest.raises(OperationCancelled):
        apply_job(pc.shop, index, [draft.order(board)])(Reporter(), token)
    assert not placed(pc)


def test_a_model_that_shows_nothing():
    """Le jeu en contient un vrai (« c_crowbar_frame ») : rien d'affiché au départ. Il ne doit pas empêcher de dessiner les suivants."""
    files = kit.model_files(BOARD, kit.ModelSpec(wardrobe=[("manche", [[], ["corps"]])], includes=[]))
    assert read_shape(*(files[BOARD + s] for s in (".mdl", ".vvd", ".dx90.vtx"))).size == (0, 0, 0)
    with pytest.raises(SamError, match="vide"):
        picture_of(board, files.get, 60)
    built = thing(crate(SOFA, (10, 300, 40)), size=None, game=files)
    assert built.size == 0.0 and "inconnue" in built.stuck  # rien à quoi se comparer
