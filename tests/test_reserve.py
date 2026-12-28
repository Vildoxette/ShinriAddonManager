"""Interrupteurs : ce que le joueur désactive quitte le jeu, reste chez lui, et revient exactement comme avant."""

from __future__ import annotations

import json
import os
import shutil

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("soundfile")

from shinri_addon_manager.core import folder_swap, pack_store, reserve as module  # noqa: E402
from shinri_addon_manager.core.errors import InstallError  # noqa: E402
from shinri_addon_manager.core.kept_images import FOLDER as IMAGES, KeptImages  # noqa: E402
from shinri_addon_manager.core.overrides import resource_changes  # noqa: E402
from shinri_addon_manager.core.replacements import Layer, Origin, active_replacements  # noqa: E402
from shinri_addon_manager.core.reporter import CancelToken, Reporter  # noqa: E402
from shinri_addon_manager.core.reserve import Reserve, ReserveEngine, Target, Trash  # noqa: E402
from shinri_addon_manager.core.sprite_builder import SpriteSource  # noqa: E402
from shinri_addon_manager.gui.pack_jobs import remove_pack_job  # noqa: E402
from shinri_addon_manager.gui.replace_jobs import (  # noqa: E402
    disable_job, enable_job, restore_job, take_out_job, throw_away_job, undo_restore_job, used_images,
)
from shinri_addon_manager.gui.resource_jobs import restore_resources_job  # noqa: E402

from . import gamekit as kit  # noqa: E402
from .gamekit import snapshot  # noqa: E402
from .test_packs import ARGUE, FIRST, SECOND, THIRD, Pc, creator, qapp_core  # noqa: E402,F401

pytestmark = pytest.mark.usefixtures("qapp_core")


class Player:
    """Le joueur devant ses interrupteurs."""

    def __init__(self, pc: Pc) -> None:
        self.pc, self.addons, self.data = pc, pc.steam.addons, pc.store.data_dir

    @property
    def reserve(self) -> Reserve:
        return Reserve(self.data)

    @property
    def saved(self) -> list[str]:
        return [saved.name for saved in self.reserve.all()]

    def folder(self, layer: Layer) -> str:
        return next(r.folder for r in active_replacements(self.addons) if r.layer is layer)

    def off(self, *targets: Target):  # noqa: ANN201
        return self.pc.run(disable_job(self.pc.shop, list(targets) or None))

    def on(self, *ids: str):  # noqa: ANN201
        return self.pc.run(enable_job(self.pc.shop, list(ids) or None))

    def everything(self) -> dict[str, bytes]:
        """Jeu et réserve."""
        return snapshot(self.addons) | {f"réserve/{k}": v for k, v in snapshot(self.reserve.folder).items()} if self.reserve.folder.is_dir() else snapshot(self.addons)


@pytest.fixture
def player(creator) -> Player:  # noqa: F811
    return Player(creator)


def contents(root) -> dict:  # noqa: ANN001
    """Fichiers au bit près ; descriptions relues, car 12 et 12.0 s'écrivent différemment."""
    return {name: json.loads(data) if name.endswith(".json") else data for name, data in snapshot(root).items()}


def own(name: str, colour: tuple[int, int, int]) -> SpriteSource:
    return SpriteSource(kit.png(100, 200, colour), Origin(name, "", f"C:/{name}"))


# --------------------------------------------------------------------------- aller-retour


def test_each_kind_leaves_and_comes_back_untouched(player):
    before = contents(player.addons)
    targets = {
        "Yuma (Kotoko Utsugi)": Target((player.folder(Layer.MODEL),)), "Sprites de Kotoko Utsugi": Target((player.folder(Layer.SPRITES),)),
        "Contre-interrogatoire kaguya": Target(paths=(kit.MUSIC,)),
    }
    for name, target in targets.items():
        (saved,) = player.off(target).off
        assert saved.name.startswith(name) and player.saved == [saved.name]
        now = contents(player.addons)
        gone = {k for k in before if k not in now}
        assert gone and all(now[k] == before[k] for k in now if not k.endswith(".json"))  # le reste ne bouge pas
        assert (kit.MUSIC in resource_changes(player.addons)) is (target.paths != (kit.MUSIC,))
        result = player.on(saved.id)
        assert [s.name for s in result.on] == [saved.name] and not result.off
        assert contents(player.addons) == before and not player.saved


def test_everything_off_then_on(player):
    before = contents(player.addons)
    off = player.off().off
    assert len(off) == 5 and player.addons.is_dir() and snapshot(player.addons) == {}  # un modèle, des sprites, trois ressources
    assert len(player.saved) == 5
    with pytest.raises(InstallError, match="déjà plus"):
        player.off()
    player.on()
    assert contents(player.addons) == before and not player.saved
    with pytest.raises(InstallError, match="rien à réactiver"):
        player.on()


def test_files_added_by_hand_stay_where_they_are(player):
    folder = player.folder(Layer.SPRITES)
    mine = player.addons / folder / "materials" / "note.txt"
    mine.write_text("à moi", encoding="utf-8")
    (saved,) = player.off(Target((folder,))).off
    assert mine.read_text(encoding="utf-8") == "à moi" and not (saved.root / folder / "materials" / "note.txt").exists()
    player.on(saved.id)
    assert mine.read_text(encoding="utf-8") == "à moi" and player.folder(Layer.SPRITES) == folder


# --------------------------------------------------------------------------- plusieurs versions


def test_another_model_takes_the_place_and_gives_it_back(player):
    """Yuma et un autre pour le même personnage : réactiver l'un range l'autre."""
    target = Target((player.folder(Layer.MODEL),))
    yuma = player.pc.seen()
    (first,) = player.off(target).off
    player.pc.steam.add_gma("3800000101", kit.player_addon("Lina"), title="Lina")
    player.pc.model()
    lina = player.pc.seen()
    assert lina != yuma and player.saved == ["Yuma (Kotoko Utsugi)"]
    result = player.on(first.id)
    assert player.pc.seen() == yuma and [s.name for s in result.off] == ["Lina (Kotoko Utsugi)"] == player.saved
    result = player.on(result.off[0].id)
    assert player.pc.seen() == lina and player.saved == ["Yuma (Kotoko Utsugi)"]
    with pytest.raises(InstallError, match="rien à réactiver"):
        player.on()  # tout réactiver ne remplace jamais ce qui est en place
    # Tout désactiver puis tout réactiver : c'est bien le dernier modèle utilisé qui revient
    player.off()
    player.on()
    assert player.pc.seen() == lina and player.saved == ["Yuma (Kotoko Utsugi)"]


def test_sprites_placed_since_are_only_replaced_where_needed(player):
    folder = player.folder(Layer.SPRITES)
    (saved,) = player.off(Target((folder,))).off  # expressions 1 et 2, interruption
    player.pc.sprites({SECOND: own("autre.png", (1, 2, 3)), THIRD: own("trois.png", (4, 5, 6))})
    result = player.on(saved.id)
    (now,) = [r for r in active_replacements(player.addons) if r.layer is Layer.SPRITES]
    labels = {c.slot: c.origin.label for c in now.sprites if not c.follows}
    assert labels == {FIRST: "Sprites de Yuma", SECOND: "rire.png", THIRD: "trois.png", ARGUE: "stop.png"} and not now.missing(player.addons)
    (gone,) = result.off
    assert [c.origin.label for c in gone.sprites.sprites if not c.follows] == ["autre.png"]
    # Et retour : « autre.png » reprend sa place, « rire.png » est gardée
    result = player.on(gone.id)
    (now,) = [r for r in active_replacements(player.addons) if r.layer is Layer.SPRITES]
    assert {c.slot: c.origin.label for c in now.sprites if not c.follows}[SECOND] == "autre.png" and len(now.sprites) == len(labels) + sum(1 for c in now.sprites if c.follows)
    assert [c.origin.label for c in result.off[0].sprites.sprites if not c.follows] == ["rire.png"]


def test_a_resource_replaced_since_is_kept(player):
    (saved,) = player.off(Target(paths=(kit.MUSIC,))).off
    player.pc.resource(kit.MUSIC, kit.sound(0.4), Origin("autre.mp3", "", "C:/autre.mp3"))
    result = player.on(saved.id)
    assert resource_changes(player.addons)[kit.MUSIC].origin.label == "theme.wav"
    assert result.off[0].resource.origin.label == "autre.mp3" and len(resource_changes(player.addons)) == 3


def test_the_same_change_is_never_kept_twice(player):
    target = Target((player.folder(Layer.MODEL),))
    player.off(target)
    player.pc.model()  # le joueur l'a refait à la main
    player.off(target)
    assert player.saved == ["Yuma (Kotoko Utsugi)"]
    player.pc.model()
    player.reserve.tidy(player.addons)
    assert not player.saved


# --------------------------------------------------------------------------- corbeille


BASE = ""  # tenue de base du personnage


def trash(player) -> list[str]:  # noqa: ANN001
    return [saved.name for saved in Trash(player.data).all()]


def test_what_is_restored_waits_in_the_trash(player):
    before = contents(player.addons)
    jobs = {
        "Yuma (Kotoko Utsugi)": restore_job(player.pc.shop, kit.KOTOKO, model=[BASE]),
        "Sprites de Kotoko Utsugi": restore_job(player.pc.shop, kit.KOTOKO, sprites=(BASE, None)),
        "Contre-interrogatoire kaguya": restore_resources_job(player.pc.shop, [kit.MUSIC]),
    }
    for name, job in jobs.items():
        done = player.pc.run(job)
        assert len(done.ids) == 1 and trash(player)[0].startswith(name) and not player.saved
        assert "original" in done.message or "origine" in done.message
        result = player.pc.run(undo_restore_job(player.pc.shop, done.ids))
        assert [s.name for s in result.on][0].startswith(name) and not result.off
        assert contents(player.addons) == before and not trash(player)


def test_restoring_everything_can_be_undone_even_after_a_new_choice(player):
    done = player.pc.run(restore_job(player.pc.shop, kit.KOTOKO))
    assert len(done.ids) == 2 and not active_replacements(player.addons)
    player.pc.steam.add_gma("3800000101", kit.player_addon("Lina"), title="Lina")
    player.pc.model()
    result = player.pc.run(undo_restore_job(player.pc.shop, done.ids))
    assert sorted(s.name for s in result.on) == ["Sprites de Kotoko Utsugi", "Yuma (Kotoko Utsugi)"]
    assert [s.name for s in result.off] == ["Lina (Kotoko Utsugi)"] == player.saved and not trash(player)  # rien n'est perdu
    with pytest.raises(InstallError, match="plus enregistrée"):
        player.pc.run(undo_restore_job(player.pc.shop, done.ids))


def test_a_failed_restoration_leaves_the_trash_empty(player, monkeypatch):
    before = contents(player.addons)
    with monkeypatch.context() as now:
        now.setattr(folder_swap, "rename_with_retry", lambda *_a: (_ for _ in ()).throw(PermissionError(13, "Accès refusé")))
        with pytest.raises(InstallError, match="rien n'a été changé"):
            player.pc.run(restore_job(player.pc.shop, kit.KOTOKO))
    assert contents(player.addons) == before and not trash(player)


def test_restoring_works_without_a_trash(player, monkeypatch):
    """Disque plein, dossier protégé… : on doit toujours pouvoir retrouver le jeu d'origine."""
    monkeypatch.setattr(module, "write_state", lambda *_a: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    done = player.pc.run(restore_job(player.pc.shop, kit.KOTOKO))
    assert not done.ids and not active_replacements(player.addons) and not trash(player)


def test_the_trash_keeps_things_for_a_month(player):
    done = player.pc.run(restore_job(player.pc.shop, kit.KOTOKO, model=[BASE]))
    player.pc.run(restore_resources_job(player.pc.shop, [kit.MUSIC]))
    folder = Trash(player.data).folder
    old = folder / done.ids[0] / module.CARD
    old.write_text(json.dumps({"saved_at": "2026-01-01T10:00:00+01:00"}), encoding="utf-8")
    (folder / "abandon.nouveau").mkdir()
    Trash(player.data).tidy(player.addons)
    assert len(trash(player)) == 1 and trash(player)[0].startswith("Contre-interrogatoire") and len(list(folder.iterdir())) == 1
    # Une fiche abîmée ne condamne pas son contenu
    (left,) = folder.iterdir()
    (left / module.CARD).write_text("{", encoding="utf-8")
    Trash(player.data).tidy(player.addons)
    assert len(trash(player)) == 1
    Trash(player.data).empty()
    assert not trash(player)


def test_deleted_then_taken_out(player):
    (saved,) = player.off(Target((player.folder(Layer.MODEL),))).off
    before = contents(player.reserve.folder)
    assert player.pc.run(throw_away_job(player.pc.shop, [saved.id])) == [saved.id]
    assert not player.saved and trash(player) == [saved.name]
    assert Trash(player.data).all()[0].saved_at > saved.saved_at  # date de suppression
    assert player.pc.run(take_out_job(player.pc.shop, [saved.id])) == [saved.id]
    assert contents(player.reserve.folder) == before and not trash(player)


def test_first_images_of_trashed_sprites_are_kept(player):
    """Reprendre des sprites jetés permet encore de changer leur cadrage."""
    player.pc.sprites({FIRST: own("un.png", (9, 9, 9))})
    done = player.pc.run(restore_job(player.pc.shop, kit.KOTOKO, sprites=(BASE, [FIRST])))
    names = Trash(player.data).used_images()
    player.pc.sprites({SECOND: own("deux.png", (7, 7, 7))})  # un nouveau remplacement range les images inutiles
    kept = KeptImages(player.data / IMAGES)
    assert names and all(kept.read(name) for name in names)
    player.pc.run(undo_restore_job(player.pc.shop, done.ids))
    (now,) = [r for r in active_replacements(player.addons) if r.layer is Layer.SPRITES]
    assert {c.slot: c.origin.label for c in now.sprites if not c.follows}[FIRST] == "un.png"


# --------------------------------------------------------------------------- remplacer sans perdre


def test_choosing_another_model_keeps_the_previous_one(player, monkeypatch):
    yuma, before = player.pc.seen(), player.everything()
    player.pc.steam.add_gma("3800000101", kit.player_addon("Lina"), title="Lina")
    with monkeypatch.context() as now:  # l'échec d'un remplacement n'ajoute rien à la réserve
        now.setattr(folder_swap, "rename_with_retry", lambda *_a: (_ for _ in ()).throw(PermissionError(13, "Accès refusé")))
        with pytest.raises(InstallError, match="rien n'a été changé"):
            player.pc.model()
    assert player.everything() == before and not player.saved
    player.pc.model()
    (kept,) = player.reserve.all()
    assert kept.name == "Yuma (Kotoko Utsugi)" and kept.size > 100
    result = player.on(kept.id)
    assert player.pc.seen() == yuma and [s.name for s in result.off] == ["Lina (Kotoko Utsugi)"]
    # Le même modèle, refait : rien à garder en plus
    player.pc.model()
    player.pc.model()
    assert player.saved == ["Yuma (Kotoko Utsugi)"]


def test_the_recap_says_what_will_be_kept(player):
    shop = player.pc.shop
    engine = shop.engine(Reporter(), CancelToken())
    kotoko = engine.catalog.character(kit.KOTOKO)
    same = player.pc.engine()._opener("3800000101")
    plan = engine.plan_model(same, same.models.usable[0], kotoko, [kotoko.base])
    assert "Remplace votre réglage actuel : « Yuma »." in plan.details() and not plan.kept and "désactivé" not in " ".join(plan.details())
    player.pc.steam.add_gma("3800000109", kit.player_addon("Lina"), title="Lina")
    other = player.pc.engine()._opener("3800000109")
    plan = engine.plan_model(other, other.models.usable[0], kotoko, [kotoko.base])
    assert "Ce réglage restera dans « Mes modifications », désactivé : vous pourrez y revenir." in plan.details()


def test_a_set_of_sprites_is_kept_but_not_a_single_picture(player):
    def shown() -> dict:
        (now,) = [r for r in active_replacements(player.addons) if r.layer is Layer.SPRITES]
        assert not now.missing(player.addons)
        return {c.slot: c.origin.label for c in now.sprites if not c.follows}

    first = shown()
    player.pc.sprites({FIRST: own("a.png", (9, 9, 9))})  # une image à la fois : on cherche la bonne
    assert not player.saved
    player.pc.sprites({FIRST: own("b.png", (1, 2, 3)), SECOND: own("c.png", (4, 5, 6))})
    (kept,) = player.reserve.all()
    assert {c.slot: c.origin.label for c in kept.sprites.sprites if not c.follows} == {FIRST: "a.png", SECOND: first[SECOND]}
    assert not kept.sprites.missing(kept.root) and shown() == {FIRST: "b.png", SECOND: "c.png", ARGUE: "stop.png"}
    player.on(kept.id)
    assert shown() == {FIRST: "a.png", SECOND: first[SECOND], ARGUE: "stop.png"}


def test_another_sound_keeps_the_previous_one(player):
    original = contents(player.addons)
    player.pc.resource(kit.MUSIC, kit.sound(0.8, kind="WAV"), Origin("theme.wav", "", "C:/musique/theme.wav"))  # le même fichier, retouché
    assert not player.saved
    player.pc.resource(kit.MUSIC, kit.sound(1.2, kind="WAV"), Origin("theme.wav", "", "C:/musique/theme.wav"))
    player.pc.resource(kit.MUSIC, kit.sound(0.4), Origin("autre.mp3", "", "C:/autre.mp3"))
    (kept,) = player.reserve.all()
    assert kept.resource.origin.label == "theme.wav" and resource_changes(player.addons)[kit.MUSIC].origin.label == "autre.mp3"
    player.on(kept.id)
    after = contents(player.addons)
    assert {k: v for k, v in after.items() if not k.endswith(".json")} == {k: v for k, v in original.items() if not k.endswith(".json")}


# --------------------------------------------------------------------------- pannes


def test_nothing_changes_when_the_game_folder_is_locked(player, monkeypatch):
    before = player.everything()
    with monkeypatch.context() as now:
        now.setattr(folder_swap, "rename_with_retry", lambda *_a: (_ for _ in ()).throw(PermissionError(13, "Accès refusé")))
        with pytest.raises(InstallError, match="rien n'a été changé"):
            player.off()
        assert player.everything() == before and not player.saved
    player.off()
    before = player.everything()
    with monkeypatch.context() as now:
        now.setattr(folder_swap, "rename_with_retry", lambda *_a: (_ for _ in ()).throw(PermissionError(13, "Accès refusé")))
        with pytest.raises(InstallError):
            player.on()
    assert player.everything() == before


def test_nothing_changes_when_it_cannot_be_kept(player, monkeypatch):
    before = player.everything()

    def full(*_args):
        raise OSError(28, "Disque plein")

    monkeypatch.setattr(pack_store, "_link_or_copy", full)
    with pytest.raises(InstallError, match="Rien n'a été changé"):
        player.off()
    assert player.everything() == before and not list(player.reserve.folder.iterdir())


def test_sudden_stop_leaves_no_double(player):
    """Arrêt entre la copie et le retrait du jeu : au démarrage suivant, un seul exemplaire."""
    engine = ReserveEngine(player.addons, player.reserve, reporter=Reporter(), cancel=CancelToken())
    now = module.Snapshot.of(player.addons)
    name = player.folder(Layer.MODEL)
    player.reserve.add({name: now.folder(name)})
    draft = player.reserve.folder / "abcdef.nouveau"
    shutil.copytree(player.reserve.folders()[0], draft)
    assert player.saved == ["Yuma (Kotoko Utsugi)"]  # le brouillon ne compte pas
    before = snapshot(player.addons)
    player.reserve.tidy(player.addons)
    assert not list(player.reserve.folder.iterdir()) and snapshot(player.addons) == before
    with pytest.raises(InstallError, match="plus enregistrée"):
        engine.enable(["inconnu"])


# --------------------------------------------------------------------------- avec le reste du logiciel


def test_images_of_disabled_sprites_are_never_forgotten(player):
    kept = KeptImages(player.data / IMAGES)
    names = used_images(player.addons)
    assert names
    player.off()
    assert not used_images(player.addons) and player.reserve.used_images() == names
    for name in names:
        os.utime(kept.folder / name, (1, 1))  # il y a très longtemps
    player.pc.sprites({THIRD: own("trois.png", (4, 5, 6))})  # toute mise en place nettoie les images inutiles
    assert all(kept.read(name) for name in names)


def test_a_removed_pack_takes_away_what_was_disabled(creator, tmp_path):  # noqa: F811
    path = creator.export()
    friend = Pc(tmp_path / "ami")
    friend.install(path)
    player = Player(friend)
    before = friend.seen()
    player.off(Target((player.folder(Layer.MODEL),)))
    pack_id = friend.packs.installed()[0].id
    player.on(player.reserve.all()[0].id)
    assert friend.seen() == before and active_replacements(player.addons)[0].pack == pack_id  # toujours dans le pack
    player.off(Target((player.folder(Layer.MODEL),)))
    friend.run(remove_pack_job(friend.pack_shop, [pack_id]))
    assert not player.saved and friend.seen() == {}


def test_a_change_from_a_forgotten_pack_becomes_the_players(player):
    engine = ReserveEngine(player.addons, player.reserve, reporter=Reporter(), cancel=CancelToken())
    now = module.Snapshot.of(player.addons)
    folder = now.folder(player.folder(Layer.MODEL))
    folder.record.pack = "un-pack-disparu"
    saved = player.reserve.add({folder.record.folder: folder})
    engine.enable([saved.id])
    assert active_replacements(player.addons)[0].pack == ""
