from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import time
from pathlib import Path

import pytest

from shinri_addon_manager.constants import BACKUP_MARKER, STAGING_MARKER
from shinri_addon_manager.core.errors import ConfigError, UninstallError
from shinri_addon_manager.core.pipeline import (
    InstallMode,
    InstallStatus,
    LookupState,
    recover_interrupted_installs,
)
from shinri_addon_manager.core.reporter import CancelToken, ListReporter

from .helpers import SAMPLE_FILES, make_gma


def snapshot(path: Path) -> dict:
    """Empreinte complète d'une arborescence (contenu + dates) pour prouver qu'elle n'a pas bougé."""
    result = {}
    for p in sorted(Path(path).rglob("*")):
        if p.is_file():
            st = p.stat()
            result[str(p.relative_to(path))] = (st.st_size, st.st_mtime_ns, hashlib.sha1(p.read_bytes()).hexdigest())
    return result


def tree(path: Path) -> dict[str, bytes]:
    return {str(p.relative_to(path)).replace(os.sep, "/"): p.read_bytes() for p in sorted(path.rglob("*")) if p.is_file()}


def addon_dirs(steam) -> list[str]:
    return sorted(p.name for p in steam.addons.iterdir())


# --------------------------------------------------------------------------- installations réussies


def test_install_gma_end_to_end(steam, store, make_pipeline, tmp_path):
    gma = steam.add_gma("123456789", title="Mon Super Pack !")
    before = snapshot(steam.workshop)
    reporter = ListReporter()
    result = make_pipeline(reporter).install("123456789")

    assert result.status is InstallStatus.INSTALLED and result.ok, result.message
    assert result.message == "Installation terminée avec succès !"
    assert addon_dirs(steam) == ["mon_super_pack_123456789"]
    installed = steam.addons / "mon_super_pack_123456789"
    assert tree(installed) == SAMPLE_FILES
    assert snapshot(steam.workshop) == before and gma.exists()  # sources Workshop strictement intactes
    assert list((tmp_path / "work").iterdir()) == []  # dossier temporaire nettoyé

    record = store.get("123456789")
    assert record.title == "Mon Super Pack !" and record.format == "gma"
    assert record.file_count == len(SAMPLE_FILES) and record.install_dir == str(installed)
    assert dict(store.read_manifest("123456789")) == {k: len(v) for k, v in SAMPLE_FILES.items()}

    # journal et progression
    steps = [m for lv, m in reporter.logs if lv == "step"]
    assert steps[:3] == ["Recherche de l'addon...", "Analyse du fichier GMA...", "Extraction des fichiers GMA..."]
    assert "Installation dans Shinri Trial..." in steps
    assert "Addon trouvé dans les fichiers Steam." in reporter.messages("success")
    assert "Installation terminée avec succès !" in reporter.messages("success")
    assert any("compatibilité" in m for m in reporter.messages("info"))  # pas d'affirmation « ça marche »
    fractions = [f for f, _ in reporter.progresses]
    assert fractions == sorted(fractions) and fractions[-1] == 1.0
    assert reporter.stages[0] == "search" and "extract" in reporter.stages and reporter.stages[-1] == "done"
    assert reporter.items[-1][:2] == ("123456789", "installed")


def test_install_legacy_bin_with_trailing_data(steam, store, make_pipeline, tmp_path):
    steam.add_legacy("555", title="Ancien addon", trailing=b"\x00" * 9 + b"parasites")
    before = snapshot(steam.workshop)
    reporter = ListReporter()
    result = make_pipeline(reporter).install("555")
    assert result.ok, result.message
    assert result.format == "legacy_bin"
    assert tree(steam.addons / "ancien_addon_555") == SAMPLE_FILES
    assert "Décompression du fichier Legacy..." in reporter.messages("step")
    assert "decompress" in reporter.stages
    assert any("après la fin des données utiles" in w for w in result.warnings)  # avertissement, pas erreur
    assert snapshot(steam.workshop) == before
    assert store.get("555").format == "legacy_bin"
    assert list((tmp_path / "work").iterdir()) == []


def test_install_already_extracted_folder_copies_without_gmad(steam, store, make_pipeline, settings):
    item = steam.item_dir("777")
    (item / "lua" / "autorun").mkdir(parents=True)
    (item / "lua" / "autorun" / "x.lua").write_text("print(1)")
    (item / "addon.json").write_text(json.dumps({"title": "Déjà extrait", "type": "tool"}))
    before = snapshot(steam.workshop)
    settings.gmad_path = ""  # gmad.exe n'est pas nécessaire pour un dossier déjà extrait
    result = make_pipeline().install("777")
    assert result.ok, result.message
    assert (steam.addons / "deja_extrait_777" / "lua" / "autorun" / "x.lua").read_text() == "print(1)"
    assert snapshot(steam.workshop) == before  # copié, pas déplacé
    assert store.get("777").format == "folder"


def test_gmad_command_line_and_working_dir(steam, make_pipeline, monkeypatch, tmp_path):
    log = tmp_path / "gmad_calls.jsonl"
    monkeypatch.setenv("FAKE_GMAD_LOG", str(log))
    steam.add_gma("42")
    assert make_pipeline().install("42").ok
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(calls) == 1
    args = calls[0]  # arguments reçus par le faux gmad : exactement ceux que recevrait le vrai
    assert args[0] == "extract" and args[1] == "-file" and args[3] == "-out"
    assert args[2] == str(steam.workshop / "42" / "42.gma")
    assert Path(args[4]).name == "out" and str(tmp_path / "work") in args[4]


def test_two_addons_with_same_title_get_distinct_folders(steam, make_pipeline):
    steam.add_gma("1001", title="Pareil")
    steam.add_gma("1002", title="Pareil")
    pipeline = make_pipeline()
    assert pipeline.install("1001").ok and pipeline.install("1002").ok
    assert addon_dirs(steam) == ["pareil_1001", "pareil_1002"]


def test_foreign_folders_are_never_overwritten(steam, store, make_pipeline):
    steam.add_gma("2001", title="Collision")
    foreign = steam.addons / "collision_2001"  # exactement le nom que nous voudrions
    foreign.mkdir()
    (foreign / "perso.txt").write_text("à moi", encoding="utf-8")
    manual = steam.addons / "2001"  # installation manuelle du même addon (méthode de l'utilisateur)
    (manual / "lua").mkdir(parents=True)
    reporter = ListReporter()
    result = make_pipeline(reporter).install("2001")
    assert result.ok
    assert (foreign / "perso.txt").read_text(encoding="utf-8") == "à moi" and list(foreign.iterdir()) == [foreign / "perso.txt"]
    assert (steam.addons / "collision_2001_2" / "lua" / "autorun" / "hello.lua").exists()
    assert any("installation manuelle" in w for w in reporter.messages("warning"))
    assert manual.exists()


# --------------------------------------------------------------------------- introuvable / non reconnu / configuration


def test_not_found_addon(steam, make_pipeline):
    reporter = ListReporter()
    result = make_pipeline(reporter).install("999999")
    assert result.status is InstallStatus.NOT_FOUND and "introuvable" in result.message
    assert reporter.items[-1][:2] == ("999999", "not_found")
    assert addon_dirs(steam) == []


def test_empty_workshop_folder_is_reported(steam, make_pipeline):
    (steam.workshop / "321").mkdir()
    (steam.workshop / "321" / "notes.txt").write_text("rien d'utile")
    result = make_pipeline().install("321")
    assert result.status is InstallStatus.ERROR and "aucun fichier reconnu" in result.message


def test_leftover_empty_workshop_folder_means_not_downloaded(steam, make_pipeline):
    """Steam laisse un dossier vide après un désabonnement : ce n'est pas une erreur, il faut se réabonner."""
    (steam.workshop / "322" / "sous_dossier_vide").mkdir(parents=True)
    look = make_pipeline().lookup("322")
    assert look.state is LookupState.NOT_FOUND and "dossier vide" in look.message
    assert make_pipeline().install("322").status is InstallStatus.NOT_FOUND


def test_empty_folder_while_steam_is_downloading(steam, make_pipeline):
    (steam.workshop / "323").mkdir()
    pending = steam.workshop.parent.parent / "downloads" / "4000" / "323"
    pending.mkdir(parents=True)
    (pending / "x.patch").write_bytes(b"x")
    look = make_pipeline().lookup("323")
    assert look.state is LookupState.NOT_FOUND and look.steam_downloading and "en train de télécharger" in look.message


def test_empty_leftover_in_one_library_does_not_hide_the_addon_in_another(tmp_path):
    from shinri_addon_manager.core.config import Settings
    from shinri_addon_manager.core.pipeline import AddonPipeline
    from shinri_addon_manager.core.store import InstallStore

    from .helpers import build_fake_steam

    fake = build_fake_steam(tmp_path, second_library=True)
    (fake.workshop / "809").mkdir()  # vide dans la première bibliothèque
    other = fake.library2 / "steamapps" / "workshop" / "content" / "4000" / "809"
    other.mkdir(parents=True)
    (other / "gmpublisher.gma").write_bytes(make_gma(SAMPLE_FILES))
    settings = Settings(workshop_dir=str(fake.workshop), steam_libraries=[str(fake.root), str(fake.library2)])
    look = AddonPipeline(settings, InstallStore(tmp_path / "d")).lookup("809")
    assert look.state is LookupState.FOUND and look.item_dir == other


def test_big_addons_use_the_64bit_gmad(steam, make_pipeline, monkeypatch, tmp_path):
    from shinri_addon_manager.core import gmad as gmad_module

    size = gmad_module.GMAD_PREFER_64BIT_FROM
    assert gmad_module.select_gmad(steam.gmad, size) == steam.gmad  # pas de version 64 bits : on garde l'autre
    win64 = steam.gmad.parent / "win64" / "gmad.exe"
    win64.parent.mkdir()
    win64.write_bytes(b"MZ")
    assert gmad_module.select_gmad(steam.gmad, size - 1) == steam.gmad
    assert gmad_module.select_gmad(steam.gmad, size) == win64
    assert gmad_module.select_gmad(win64, 10) == win64

    used = []
    build = gmad_module.build_extract_command
    monkeypatch.setattr(gmad_module, "build_extract_command", lambda g, f, o: used.append(g) or build(g, f, o))
    monkeypatch.setattr(gmad_module, "GMAD_PREFER_64BIT_FROM", 1)
    steam.add_gma("110")
    reporter = ListReporter()
    assert make_pipeline(reporter).install("110").ok
    assert used == [win64] and any("64 bits" in m for m in reporter.messages("info"))


def test_manual_copy_is_detected_by_content(steam, store, make_pipeline):
    steam.add_gma("111", title="Deja la")
    manual = steam.addons / "gmpublisher"
    for rel, data in SAMPLE_FILES.items():
        (manual / rel).parent.mkdir(parents=True, exist_ok=True)
        (manual / rel).write_bytes(data)
    other = steam.addons / "autre_addon" / "lua" / "autorun"  # même arborescence, contenu différent
    other.mkdir(parents=True)
    (other / "hello.lua").write_text("rien a voir")
    before = snapshot(manual)
    result = make_pipeline().install("111")
    assert result.ok and "« gmpublisher »" in result.notice and "autre_addon" not in result.notice
    assert snapshot(manual) == before  # on prévient, on n'y touche pas
    # une réinstallation ne doit pas confondre notre propre dossier avec une copie manuelle
    steam.add_gma("112", title="Seul")
    shutil.rmtree(manual)
    assert make_pipeline().install("112").notice == ""


def test_default_work_dir_is_next_to_the_game_and_leaves_nothing(steam, settings, store, monkeypatch):
    from shinri_addon_manager.constants import WORK_DIR_NAME
    from shinri_addon_manager.core import pipeline as module

    seen = []
    real = module.run_gmad_extract
    monkeypatch.setattr(module, "run_gmad_extract", lambda g, f, out, **k: seen.append(out) or real(g, f, out, **k))
    steam.add_gma("113", title="Disque du jeu")
    result = module.AddonPipeline(settings, store).install("113")
    assert result.ok, result.message
    base = steam.addons.parent / WORK_DIR_NAME
    assert base in seen[0].parents  # même disque que le jeu : mise en place par simple renommage
    assert not base.exists()  # rien ne reste dans le dossier du jeu

    monkeypatch.setenv("FAKE_GMAD_MODE", "fail")
    settings.builtin_extractor_fallback = False
    steam.add_gma("114")
    assert module.AddonPipeline(settings, store).install("114").status is InstallStatus.ERROR
    assert not base.exists()


def test_stale_work_dirs_are_cleaned_but_nothing_else(steam):
    from shinri_addon_manager.constants import WORK_DIR_NAME
    from shinri_addon_manager.core.pipeline import clean_stale_work_dirs

    base = steam.addons.parent / WORK_DIR_NAME
    assert clean_stale_work_dirs(steam.addons) == 0
    (base / "sam_123_deadbeef" / "out").mkdir(parents=True)
    (base / "sam_123_deadbeef" / "out" / "f").write_text("x")
    (base / "a_moi").mkdir()
    assert clean_stale_work_dirs(steam.addons) == 1
    assert [p.name for p in base.iterdir()] == ["a_moi"]
    (base / "a_moi").rmdir()
    clean_stale_work_dirs(steam.addons)
    assert not base.exists()


def test_steam_still_downloading_warning(steam, make_pipeline):
    steam.add_gma("88")
    pending = steam.workshop.parent.parent / "downloads" / "4000" / "88"
    pending.mkdir(parents=True)
    (pending / "state.patch").write_bytes(b"x")
    result = make_pipeline().install("88")
    assert result.ok and any("télécharger" in w for w in result.warnings)


def test_missing_dependencies_are_explained(steam, settings, make_pipeline):
    steam.add_gma("5")
    settings.gmad_path = str(steam.root / "absent" / "gmad.exe")
    result = make_pipeline().install("5")
    assert result.status is InstallStatus.ERROR and "gmad.exe est introuvable" in result.message
    assert "Paramètres" in result.hint

    settings.gmad_path = str(steam.gmad)
    settings.shinri_addons_dir = str(steam.root / "pas_de_shinri" / "garrysmod" / "addons")
    result = make_pipeline().install("5")
    assert result.status is InstallStatus.ERROR and "addons de Shinri Trial est introuvable" in result.message

    settings.workshop_dir = ""
    settings.steam_libraries = []
    with pytest.raises(ConfigError):
        make_pipeline().lookup("5")


def test_addons_dir_is_created_when_garrysmod_exists(steam, settings, make_pipeline):
    steam.add_gma("6")
    shutil.rmtree(steam.addons)
    result = make_pipeline().install("6")
    assert result.ok and steam.addons.is_dir()


def test_shinri_path_given_as_game_root_is_normalized(steam, settings, make_pipeline):
    steam.add_gma("7")
    settings.shinri_addons_dir = str(steam.addons.parent.parent)  # …\Shinri Trial Host
    assert make_pipeline().install("7").ok
    assert len(addon_dirs(steam)) == 1


def test_lookup_uses_other_steam_libraries(tmp_path):
    from shinri_addon_manager.core.config import Settings
    from shinri_addon_manager.core.pipeline import AddonPipeline
    from shinri_addon_manager.core.store import InstallStore

    from .helpers import build_fake_steam

    fake = build_fake_steam(tmp_path, second_library=True)
    other = fake.library2 / "steamapps" / "workshop" / "content" / "4000" / "808"
    other.mkdir(parents=True)
    (other / "808.gma").write_bytes(make_gma(SAMPLE_FILES))
    settings = Settings(
        workshop_dir=str(fake.workshop),
        steam_libraries=[str(fake.root), str(fake.library2)],
        gmad_path=str(fake.gmad),
        shinri_addons_dir=str(fake.addons),
    )
    look = AddonPipeline(settings, InstallStore(tmp_path / "d")).lookup("808")
    assert look.state is LookupState.FOUND and look.item_dir == other


# --------------------------------------------------------------------------- erreurs gmad.exe & vérification


@pytest.mark.parametrize(
    "mode, expected",
    [
        ("fail", "gmad.exe a échoué"),
        ("noop", "incomplète"),
        ("partial", "incomplète"),
        ("shortfile", "incomplète"),
    ],
)
def test_gmad_failures_never_leave_partial_installs(
    steam, store, settings, make_pipeline, monkeypatch, tmp_path, mode, expected
):
    settings.builtin_extractor_fallback = False  # on teste ici la détection de panne, sans rattrapage
    monkeypatch.setenv("FAKE_GMAD_MODE", mode)
    steam.add_gma("11")
    result = make_pipeline().install("11")
    assert result.status is InstallStatus.ERROR and expected in result.message, result.message
    assert addon_dirs(steam) == []
    assert store.get("11") is None
    assert list((tmp_path / "work").iterdir()) == []


@pytest.mark.parametrize("mode", ["fail", "noop", "partial", "shortfile"])
def test_builtin_extractor_rescues_a_failing_gmad(steam, store, make_pipeline, monkeypatch, mode):
    monkeypatch.setenv("FAKE_GMAD_MODE", mode)
    steam.add_gma("101", title="Secours")
    reporter = ListReporter()
    result = make_pipeline(reporter).install("101")
    assert result.ok, result.message
    assert tree(steam.addons / "secours_101") == SAMPLE_FILES
    assert any("méthode de secours" in w for w in result.warnings)
    assert "Extraction de secours intégrée (gmad.exe a échoué)..." in reporter.messages("step")
    assert store.get("101") is not None


def test_builtin_extractor_when_gmad_cannot_even_start(steam, settings, make_pipeline, monkeypatch, tmp_path):
    from shinri_addon_manager.core import gmad as gmad_module

    monkeypatch.setattr(gmad_module, "build_extract_command", lambda *a: [str(tmp_path / "inexistant.exe"), "extract"])
    steam.add_gma("102")
    result = make_pipeline().install("102")
    assert result.ok and any("secours" in w for w in result.warnings)
    settings.builtin_extractor_fallback = False
    steam.add_gma("103")
    result = make_pipeline().install("103")
    assert result.status is InstallStatus.ERROR and "Impossible de lancer gmad.exe" in result.message


def test_builtin_extractor_never_overrides_security_refusals(steam, make_pipeline, monkeypatch):
    monkeypatch.setenv("FAKE_GMAD_MODE", "escape")  # le secours est activé par défaut
    steam.add_gma("104")
    result = make_pipeline().install("104")
    assert result.status is InstallStatus.ERROR and "en dehors du dossier d'extraction" in result.message
    assert addon_dirs(steam) == []


def test_nonzero_exit_code_with_complete_files_is_only_a_warning(steam, make_pipeline, monkeypatch):
    monkeypatch.setenv("FAKE_GMAD_MODE", "badcode")
    steam.add_gma("12")
    reporter = ListReporter()
    result = make_pipeline(reporter).install("12")
    assert result.ok
    assert any("code 3" in w and "tous les fichiers attendus sont présents" in w for w in reporter.messages("warning"))


def test_gmad_writing_outside_extraction_dir_is_refused(steam, make_pipeline, monkeypatch):
    monkeypatch.setenv("FAKE_GMAD_MODE", "escape")
    steam.add_gma("13")
    result = make_pipeline().install("13")
    assert result.status is InstallStatus.ERROR and "en dehors du dossier d'extraction" in result.message
    assert addon_dirs(steam) == []


def test_malicious_gma_is_refused_before_gmad_runs(steam, make_pipeline, monkeypatch, tmp_path):
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_GMAD_LOG", str(log))
    steam.add_gma("14", {"lua/ok.lua": b"1", "../../evil.lua": b"2"})
    result = make_pipeline().install("14")
    assert result.status is InstallStatus.ERROR and "invalides ou dangereux" in result.message
    assert not log.exists()  # gmad.exe n'a même pas été lancé
    assert addon_dirs(steam) == []
    assert not (steam.addons.parent / "evil.lua").exists()


def test_invalid_and_truncated_gma(steam, make_pipeline):
    path = steam.item_dir("15") / "15.gma"
    data = make_gma(SAMPLE_FILES)
    path.write_bytes(data[: len(data) - 2000])
    result = make_pipeline().install("15")
    assert result.status is InstallStatus.ERROR and "tronqué" in result.message


def test_empty_gma_is_refused(steam, make_pipeline):
    steam.add_gma("16", {})
    result = make_pipeline().install("16")
    assert result.status is InstallStatus.ERROR and "aucun fichier" in result.message


def test_insufficient_disk_space(steam, make_pipeline, monkeypatch):
    steam.add_gma("17")
    real = shutil.disk_usage
    monkeypatch.setattr(shutil, "disk_usage", lambda p: type(real(p))(1000, 900, 100))
    result = make_pipeline().install("17")
    assert result.status is InstallStatus.ERROR and "Espace disque insuffisant" in result.message
    assert addon_dirs(steam) == []


def test_gmad_output_pipe_cannot_deadlock(steam, make_pipeline, monkeypatch):
    monkeypatch.setenv("FAKE_GMAD_MODE", "verbose")  # ~6 Mo de sortie texte
    steam.add_gma("18")
    assert make_pipeline().install("18").ok


def test_ansi_unsafe_source_path_is_copied_for_gmad(steam, make_pipeline, monkeypatch, tmp_path):
    from shinri_addon_manager.core import pipeline as module

    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_GMAD_LOG", str(log))
    steam.add_gma("19")
    real = module.is_ansi_safe
    monkeypatch.setattr(module, "is_ansi_safe", lambda p, *a, **k: "workshop" not in str(p) and real(p, *a, **k))
    # le dossier temporaire reste « sûr » dans ce test ; seul le chemin source du Workshop est déclaré problématique
    assert make_pipeline().install("19").ok
    args = json.loads(log.read_text().splitlines()[0])
    assert Path(args[2]).parts[-2:] == ("input", "addon.gma")


# --------------------------------------------------------------------------- annulation


def test_cancel_while_gmad_is_running(steam, store, make_pipeline, monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_GMAD_MODE", "hang")
    steam.add_gma("20")
    token = CancelToken()
    holder = {}
    thread = threading.Thread(target=lambda: holder.update(result=make_pipeline(cancel=token).install("20")))
    start = time.monotonic()
    thread.start()
    time.sleep(1.0)
    token.cancel()
    thread.join(timeout=15)
    assert not thread.is_alive()
    assert time.monotonic() - start < 14  # bien avant les 60 s du faux gmad : le processus a été arrêté
    assert holder["result"].status is InstallStatus.CANCELLED
    assert addon_dirs(steam) == [] and store.get("20") is None
    assert list((tmp_path / "work").iterdir()) == []


def test_cancel_before_start_in_batch(steam, make_pipeline):
    steam.add_gma("21")
    steam.add_gma("22")
    token = CancelToken()
    token.cancel()
    results = make_pipeline(cancel=token).install_many(["21", "22"])
    assert [r.status for r in results] == [InstallStatus.CANCELLED] * 2
    assert addon_dirs(steam) == []


# --------------------------------------------------------------------------- installation groupée


def test_batch_install_is_independent_per_addon(steam, store, make_pipeline):
    steam.add_gma("31", title="Bon un")
    steam.add_gma("32", {"../mauvais.lua": b"x"})  # dangereux
    steam.add_legacy("33", title="Bon deux")
    reporter = ListReporter()
    results = make_pipeline(reporter).install_many(["31", "32", "404", "33"])
    assert [r.status for r in results] == [
        InstallStatus.INSTALLED,
        InstallStatus.ERROR,
        InstallStatus.NOT_FOUND,
        InstallStatus.INSTALLED,
    ]
    assert addon_dirs(steam) == ["bon_deux_33", "bon_un_31"]
    assert {r.workshop_id for r in store.all()} == {"31", "33"}
    final_states = {wid: state for wid, state, *_ in reporter.items if state not in ("working",)}
    assert final_states == {"31": "installed", "32": "error", "404": "not_found", "33": "installed"}
    fractions = [f for f, _ in reporter.progresses]
    assert fractions[-1] == 1.0 and all(0 <= f <= 1 for f in fractions)


def test_batch_skips_or_replaces_installed_addons(steam, make_pipeline):
    steam.add_gma("41", title="Un")
    pipeline = make_pipeline()
    assert pipeline.install_many(["41"])[0].ok
    results = pipeline.install_many(["41"])
    assert results[0].status is InstallStatus.ALREADY_INSTALLED
    results = pipeline.install_many(["41"], replace={"41"})
    assert results[0].status is InstallStatus.UPDATED


# --------------------------------------------------------------------------- réinstallation / retour arrière


def test_reinstall_replaces_files_and_keeps_user_additions(steam, store, make_pipeline):
    steam.add_gma("51", {"lua/a.lua": b"v1", "lua/old_only.lua": b"vieux"}, title="Evolutif")
    pipeline = make_pipeline()
    assert pipeline.install("51").ok
    installed = steam.addons / "evolutif_51"
    first_date = store.get("51").installed_at
    (installed / "lua" / "ma_config.cfg").write_text("réglages perso", encoding="utf-8")

    assert pipeline.install("51").status is InstallStatus.ALREADY_INSTALLED  # il faut demander le remplacement
    steam.add_gma("51", {"lua/a.lua": b"version 2", "lua/new.lua": b"nouveau"}, title="Evolutif")  # mise à jour Steam
    reporter = ListReporter()
    result = make_pipeline(reporter).install("51", InstallMode.REPLACE)

    assert result.status is InstallStatus.UPDATED and result.message == "Réinstallation terminée avec succès !"
    assert addon_dirs(steam) == ["evolutif_51"]  # même dossier, aucune sauvegarde qui traîne
    assert tree(installed) == {
        "lua/a.lua": b"version 2",
        "lua/new.lua": b"nouveau",
        "lua/ma_config.cfg": "réglages perso".encode(),
    }
    assert any("1 fichier que vous aviez ajouté dans le dossier de l'addon a été conservé" in m for m in reporter.messages("info"))
    record = store.get("51")
    assert record.installed_at == first_date and record.file_count == 2
    assert dict(store.read_manifest("51")) == {"lua/a.lua": 9, "lua/new.lua": 7}


def test_failed_replacement_restores_previous_version(steam, store, make_pipeline, monkeypatch):
    steam.add_gma("52", {"lua/a.lua": b"v1"}, title="Fragile")
    pipeline = make_pipeline()
    assert pipeline.install("52").ok
    before = tree(steam.addons / "fragile_52")
    manifest_before = store.read_manifest("52")
    steam.add_gma("52", {"lua/a.lua": b"v2"}, title="Fragile")

    real_rename = os.rename

    def failing_rename(src, dst, *args, **kwargs):
        if STAGING_MARKER in Path(src).name and STAGING_MARKER not in Path(dst).name:
            raise PermissionError(13, "Accès refusé", str(dst))
        return real_rename(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "rename", failing_rename)
    result = make_pipeline().install("52", InstallMode.REPLACE)
    monkeypatch.undo()

    assert result.status is InstallStatus.ERROR and "Accès refusé" in result.message
    assert tree(steam.addons / "fragile_52") == before  # ancienne version intacte
    assert addon_dirs(steam) == ["fragile_52"]  # ni brouillon ni sauvegarde
    assert store.read_manifest("52") == manifest_before


def test_history_write_failure_rolls_back_new_install(steam, store, make_pipeline, monkeypatch):
    steam.add_gma("53")

    def broken_put(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(store, "put", broken_put)
    result = make_pipeline().install("53")
    assert result.status is InstallStatus.ERROR and "annulée" in result.message
    assert addon_dirs(steam) == []


def test_history_write_failure_restores_old_version_on_replace(steam, store, make_pipeline, monkeypatch):
    steam.add_gma("54", {"lua/a.lua": b"v1"}, title="Hist")
    assert make_pipeline().install("54").ok
    steam.add_gma("54", {"lua/a.lua": b"v2"}, title="Hist")
    monkeypatch.setattr(store, "put", lambda *a, **k: (_ for _ in ()).throw(OSError(5, "boom")))
    result = make_pipeline().install("54", InstallMode.REPLACE)
    assert result.status is InstallStatus.ERROR
    assert tree(steam.addons / "hist_54") == {"lua/a.lua": b"v1"}
    assert addon_dirs(steam) == ["hist_54"]


def test_recover_interrupted_installs(steam, tmp_path):
    addons = steam.addons
    # 1) brouillon abandonné : supprimé
    (addons / f"a.{STAGING_MARKER}deadbeef").mkdir()
    (addons / f"a.{STAGING_MARKER}deadbeef" / "f").write_text("x")
    # 2) sauvegarde sans version installée : restaurée
    (addons / f"b.{BACKUP_MARKER}00112233").mkdir()
    (addons / f"b.{BACKUP_MARKER}00112233" / "ancien.lua").write_text("précieux", encoding="utf-8")
    # 3) sauvegarde alors que la nouvelle version existe : mise en quarantaine, jamais supprimée
    (addons / "c").mkdir()
    (addons / f"c.{BACKUP_MARKER}aabbccdd").mkdir()
    (addons / f"c.{BACKUP_MARKER}aabbccdd" / "perso.txt").write_text("à moi", encoding="utf-8")
    # 4) dossiers inconnus (ou nom presque identique) : jamais touchés
    (addons / "mon_addon").mkdir()
    (addons / "x.__sam_new_nothex!!").mkdir()
    (addons / f"y.{STAGING_MARKER}abc").mkdir()

    quarantine = tmp_path / "quarantaine"
    messages = recover_interrupted_installs(addons, quarantine)
    assert len(messages) == 3
    assert not (addons / f"a.{STAGING_MARKER}deadbeef").exists()
    assert (addons / "b" / "ancien.lua").read_text(encoding="utf-8") == "précieux"
    assert (quarantine / f"c.{BACKUP_MARKER}aabbccdd" / "perso.txt").read_text(encoding="utf-8") == "à moi"
    assert (addons / "c").is_dir()
    assert sorted(p.name for p in addons.iterdir()) == sorted(["b", "c", "mon_addon", "x.__sam_new_nothex!!", f"y.{STAGING_MARKER}abc"])


# --------------------------------------------------------------------------- désinstallation


def test_uninstall_removes_only_files_the_tool_installed(steam, store, make_pipeline):
    steam.add_gma("61", title="A retirer")
    pipeline = make_pipeline()
    assert pipeline.install("61").ok
    installed = steam.addons / "a_retirer_61"
    (installed / "lua" / "ajout.cfg").write_text("fichier de l'utilisateur")
    other = steam.addons / "installe_a_la_main"
    other.mkdir()
    (other / "x.lua").write_text("manuel")
    workshop_before = snapshot(steam.workshop)

    result = pipeline.uninstall("61")
    assert result.ok and result.kept_foreign and result.removed == len(SAMPLE_FILES)
    assert sorted(tree(installed)) == ["lua/ajout.cfg"]  # le fichier de l'utilisateur est conservé
    assert (other / "x.lua").read_text() == "manuel"  # dossier inconnu intact
    assert store.get("61") is None and store.read_manifest("61") is None
    assert snapshot(steam.workshop) == workshop_before


def test_uninstall_removes_empty_folder_completely(steam, store, make_pipeline):
    steam.add_gma("62", title="Propre")
    pipeline = make_pipeline()
    assert pipeline.install("62").ok
    result = pipeline.uninstall("62")
    assert result.ok and not result.kept_foreign
    assert addon_dirs(steam) == []


def test_uninstall_unknown_missing_manifest_and_vanished_folder(steam, store, make_pipeline):
    pipeline = make_pipeline()
    assert not pipeline.uninstall("123").ok  # jamais installé par nous

    steam.add_gma("63", title="Sans manifeste")
    assert pipeline.install("63").ok
    store.manifest_path("63").unlink()
    with pytest.raises(UninstallError, match="liste des fichiers"):
        pipeline.uninstall("63")
    assert (steam.addons / "sans_manifeste_63").is_dir()  # rien n'a été supprimé

    steam.add_gma("64", title="Disparu")
    assert pipeline.install("64").ok
    shutil.rmtree(steam.addons / "disparu_64")
    result = pipeline.uninstall("64")
    assert result.ok and store.get("64") is None


def test_uninstall_refuses_suspicious_install_dir(steam, store, make_pipeline, tmp_path):
    steam.add_gma("65", title="Cible")
    pipeline = make_pipeline()
    assert pipeline.install("65").ok
    record = store.get("65")
    precious = tmp_path / "Documents"
    precious.mkdir()
    (precious / "important.docx").write_text("ne pas supprimer")
    # historique falsifié ou corrompu : le chemin ne pointe plus vers …\garrysmod\addons\<addon>
    record.install_dir = str(precious)
    record.addons_dir = str(precious.parent)
    store.put(record, [("important.docx", 16)])
    with pytest.raises(UninstallError, match="suspect"):
        pipeline.uninstall("65")
    assert (precious / "important.docx").exists()


def test_uninstall_ignores_traversal_entries_in_tampered_manifest(steam, store, make_pipeline, tmp_path):
    steam.add_gma("66", title="Manifeste piégé")
    pipeline = make_pipeline()
    assert pipeline.install("66").ok
    victim = steam.addons.parent / "cfg_important.cfg"
    victim.write_text("garder")
    manifest = store.read_manifest("66")
    store.write_manifest("66", store.get("66").install_dir, manifest + [("../../cfg_important.cfg", 6)])
    with pytest.raises(UninstallError, match="1 fichier n'a pas pu être supprimé"):
        pipeline.uninstall("66")
    assert victim.read_text() == "garder"
    assert store.get("66") is not None  # l'enregistrement est conservé pour pouvoir réessayer


# --------------------------------------------------------------------------- recherche, statuts


def test_search_reports_states(steam, store, make_pipeline):
    steam.add_gma("71", title="Dispo")
    (steam.workshop / "72").mkdir()
    (steam.workshop / "72" / "x.txt").write_text("?")
    reporter = ListReporter()
    pipeline = make_pipeline(reporter)
    assert pipeline.search("71").state is LookupState.FOUND
    assert pipeline.search("72").state is LookupState.EMPTY
    assert pipeline.search("73").state is LookupState.NOT_FOUND
    states = {wid: (state, info) for wid, state, _t, info in reporter.items if state != "working"}
    assert states["71"][0] == "available" and states["71"][1]["title"] == "Dispo" and states["71"][1]["format"] == "gma"
    assert states["72"][0] == "error" and states["73"][0] == "not_found"
    assert pipeline.install("71").ok
    reporter.items.clear()
    pipeline.search("71")
    state, text, info = reporter.items[-1][1:]
    assert state == "installed" and info["update_available"] is False


def test_status_of_installed_addons(steam, store, make_pipeline):
    steam.add_gma("81", title="Statut")
    pipeline = make_pipeline()
    assert pipeline.install("81").ok
    record = store.get("81")
    assert pipeline.status_of(record)[0] == "ok"

    gma_path = steam.workshop / "81" / "81.gma"
    steam.add_gma("81", {"lua/nouveau.lua": b"plus gros" * 100}, title="Statut")  # Steam a mis l'addon à jour
    assert pipeline.status_of(record)[0] == "update"
    assert pipeline.search("81").installed is not None

    gma_path.unlink()
    shutil.rmtree(steam.workshop / "81")
    assert pipeline.status_of(record)[0] == "source_missing"

    shutil.rmtree(steam.addons / "statut_81")
    assert pipeline.status_of(record) == ("missing", "Fichiers manquants")
