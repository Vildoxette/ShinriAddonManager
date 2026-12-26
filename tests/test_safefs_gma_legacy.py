from __future__ import annotations

import errno
import lzma
import os
import shutil
import struct

import pytest

from shinri_addon_manager.core import safefs
from shinri_addon_manager.core.errors import (
    DecompressionError,
    InvalidGmaError,
    OperationCancelled,
    UnsafePathError,
    VerificationError,
)
from shinri_addon_manager.core.gma import (
    GmaEntry,
    extract_gma_builtin,
    parse_gma_header,
    read_gma,
    read_gma_bytes,
    validate_entries,
    verify_extraction,
)
from shinri_addon_manager.core.legacy import decompress_legacy, peek_legacy_header, sniff_kind
from shinri_addon_manager.core.reporter import CancelToken
from shinri_addon_manager.core.sources import SourceKind, identify_source

from .helpers import SAMPLE_FILES, make_gma, make_legacy_bin

# --------------------------------------------------------------------------- safefs


@pytest.mark.parametrize(
    "name",
    [
        "lua/autorun/ok.lua",
        "models/a b/c-d_e.mdl",
        "materials/x.1.vtf",
    ],
)
def test_validate_entry_path_accepts_normal_paths(name):
    assert safefs.validate_entry_path(name) == name


@pytest.mark.parametrize(
    "name",
    [
        "",
        "/etc/passwd",
        "../evil.lua",
        "lua/../../evil.lua",
        "lua/./x.lua",
        "lua//x.lua",
        "lua/x.lua/",
        "C:/Windows/x.dll",
        "lua\\..\\x.lua",
        "lua/fichier:flux",
        "lua/a?b.lua",
        "lua/trailing.",
        "lua/space ",
        "lua/nul.txt",
        "CON",
        "sound/Aux.wav",
        "lua/com1",
        "lua/x\x01y",
    ],
)
def test_validate_entry_path_rejects_dangerous_paths(name):
    with pytest.raises(UnsafePathError):
        safefs.validate_entry_path(name)


def make_dir_symlink(link, target):
    try:
        link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("création de liens symboliques non autorisée sur ce système")
    if not link.is_symlink():  # Wine prétend réussir sans rien créer
        pytest.skip("liens symboliques non pris en charge sur ce système")


def test_safe_join_and_is_within(tmp_path):
    base = tmp_path / "base"
    base.mkdir()
    assert safefs.safe_join(base, "a/b.txt") == base / "a" / "b.txt"
    with pytest.raises(UnsafePathError):
        safefs.safe_join(base, "../x")
    outside = tmp_path / "outside"
    outside.mkdir()
    make_dir_symlink(base / "lien", outside)
    with pytest.raises(UnsafePathError):  # un lien dans l'addon ne doit pas permettre de sortir
        safefs.safe_join(base, "lien/x.txt")
    assert safefs.is_within(base, base / "a")
    assert not safefs.is_within(base, tmp_path)


def test_long_path_logic_is_testable_from_any_os():
    short = "C:\\Steam\\steamapps\\x"
    assert safefs.long_path(short, windows=True) == short
    long_name = "C:\\" + "\\".join(["d" * 50] * 6)
    assert safefs.long_path(long_name, windows=True) == "\\\\?\\" + long_name
    unc = "\\\\serveur\\partage\\" + "\\".join(["d" * 50] * 6)
    assert safefs.long_path(unc, windows=True).startswith("\\\\?\\UNC\\serveur\\partage\\")
    assert safefs.long_path("\\\\?\\" + long_name, windows=True) == "\\\\?\\" + long_name
    assert safefs.long_path("relatif\\" + "d" * 300, windows=True).startswith("relatif")
    assert safefs.long_path(long_name, windows=False) == long_name


def test_is_ansi_safe():
    assert safefs.is_ansi_safe("C:\\Users\\Jerome\\Temp")
    assert safefs.is_ansi_safe("C:\\Users\\Jérôme\\Temp", encoding="cp1252")
    assert not safefs.is_ansi_safe("C:\\Users\\Дмитрий\\Temp", encoding="cp1252")
    assert not safefs.is_ansi_safe("C:\\Users\\山田\\Temp", encoding="cp1252")


def test_slugify_unique_names_human_size(tmp_path):
    assert safefs.slugify("Mon Super Addon ! v2.0 — Édition") == "mon_super_addon_v2_0_edition"
    assert safefs.slugify("日本語") == ""
    assert len(safefs.slugify("x" * 200)) == 40
    (tmp_path / "a").mkdir()
    (tmp_path / "a_2").mkdir()
    assert safefs.unique_dir_name(tmp_path, "a") == "a_3"
    assert safefs.unique_dir_name(tmp_path, "b") == "b"
    assert safefs.human_size(512) == "512 o"
    assert safefs.human_size(1536) == "1,5 Ko"
    assert safefs.human_size(5 * 1024**3) == "5,0 Go"


def test_scan_tree_does_not_follow_links_and_copy_refuses_them(tmp_path):
    src = tmp_path / "src"
    (src / "d").mkdir(parents=True)
    (src / "d" / "f.txt").write_text("x")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret")
    make_dir_symlink(src / "lien", outside)
    scan = safefs.scan_tree(src)
    assert scan.files == [("d/f.txt", 1)]
    assert scan.links == ["lien"]
    with pytest.raises(UnsafePathError):
        safefs.copy_tree(src, tmp_path / "dst")


def test_copy_tree_and_move_or_copy(tmp_path):
    src = tmp_path / "src"
    (src / "a" / "b").mkdir(parents=True)
    (src / "a" / "b" / "f.bin").write_bytes(b"1234")
    (src / "vide").mkdir()
    progress = []
    safefs.copy_tree(src, tmp_path / "copy", progress=lambda f, m: progress.append(f))
    assert (tmp_path / "copy" / "a" / "b" / "f.bin").read_bytes() == b"1234"
    assert (tmp_path / "copy" / "vide").is_dir()
    assert progress[-1] == 1.0 and src.exists()
    assert safefs.move_or_copy_tree(src, tmp_path / "moved", allow_move=True) == "moved"
    assert not src.exists()
    # sans autorisation de déplacer, la source n'est jamais touchée
    assert safefs.move_or_copy_tree(tmp_path / "moved", tmp_path / "copy2", allow_move=False) == "copied"
    assert (tmp_path / "moved" / "a" / "b" / "f.bin").exists()


def test_copy_tree_can_be_cancelled(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "f").write_bytes(b"x")
    token = CancelToken()
    token.cancel()
    with pytest.raises(OperationCancelled):
        safefs.copy_tree(src, tmp_path / "dst", cancel=token)


def test_remove_managed_files_only_touches_listed_files(tmp_path):
    base = tmp_path / "addon"
    (base / "lua" / "sub").mkdir(parents=True)
    (base / "lua" / "a.lua").write_text("a")
    (base / "lua" / "sub" / "b.lua").write_text("b")
    (base / "lua" / "ajout_utilisateur.cfg").write_text("garde-moi")
    report = safefs.remove_managed_files(base, ["lua/a.lua", "lua/sub/b.lua", "lua/deja_absent.lua"])
    assert (report.removed, report.missing, report.failed) == (2, 1, [])
    assert not (base / "lua" / "sub").exists()  # dossier devenu vide : supprimé
    assert (base / "lua" / "ajout_utilisateur.cfg").read_text() == "garde-moi"
    assert not report.base_removed and base.exists()


def test_remove_managed_files_removes_empty_base_and_rejects_traversal(tmp_path):
    base = tmp_path / "addon"
    base.mkdir()
    (base / "x.txt").write_text("x")
    victim = tmp_path / "victime.txt"
    victim.write_text("ne pas toucher")
    report = safefs.remove_managed_files(base, ["x.txt", "../victime.txt"])
    assert victim.exists()
    assert report.removed == 1 and len(report.failed) == 1
    assert base.exists()  # un échec empêche la suppression du dossier de base
    report2 = safefs.remove_managed_files(base, ["x.txt"])
    assert report2.base_removed and not base.exists()


def test_describe_oserror_messages():
    assert "Accès refusé" in safefs.describe_oserror(PermissionError(13, "denied"), "C:/x")
    assert "Espace disque" in safefs.describe_oserror(OSError(28, "No space"))
    assert "introuvable" in safefs.describe_oserror(FileNotFoundError(2, "nf"), "C:/x")
    assert "trop long" in safefs.describe_oserror(OSError(errno.ENAMETOOLONG, "name too long"))
    locked = OSError(13, "locked")
    locked.winerror = 32  # type: ignore[attr-defined]
    assert "utilisé par un autre programme" in safefs.describe_oserror(locked, "C:/x")


def test_atomic_write_json_leaves_no_temp_file(tmp_path):
    target = tmp_path / "sub" / "data.json"
    safefs.atomic_write_json(target, {"é": 1})
    assert target.read_text(encoding="utf-8").strip().startswith("{")
    assert [p.name for p in target.parent.iterdir()] == ["data.json"]


# --------------------------------------------------------------------------- GMA


def test_read_gma_valid(tmp_path):
    path = tmp_path / "a.gma"
    path.write_bytes(make_gma(SAMPLE_FILES, title="Mon addon", author="Moi"))
    info = read_gma(path)
    assert info.title == "Mon addon" and info.author == "Moi"
    assert [e.path for e in info.entries] == list(SAMPLE_FILES)
    assert info.total_bytes == sum(len(v) for v in SAMPLE_FILES.values())
    assert info.crc_matches is True and info.warnings == []
    assert info.header.addon_type == "tool" and info.header.tags == ["fun"]
    assert info.header.plain_description == "desc"


def test_read_gma_versions_and_plain_description():
    v1 = read_gma_bytes(make_gma({"a.txt": b"1"}, version=1, description="texte brut"))
    assert v1.header.version == 1 and v1.header.plain_description == "texte brut"
    assert v1.header.addon_type == ""


def test_read_gma_warnings_for_crc_and_trailer():
    bad = read_gma_bytes(make_gma({"a.txt": b"abc"}, wrong_crc=True))
    assert bad.crc_matches is False and any("CRC" in w for w in bad.warnings)
    no_crc = read_gma_bytes(make_gma({"a.txt": b"abc"}, crc=False))
    assert any("absente" in w for w in no_crc.warnings)
    extra = read_gma_bytes(make_gma({"a.txt": b"abc"}) + b"JUNK")
    assert any("supplémentaires" in w for w in extra.warnings)


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda b: b"XXXX" + b[4:], "signature"),
        (lambda b: b[:4] + bytes([9]) + b[5:], "Version"),
        (lambda b: b[:30], "tronqué"),
        (lambda b: b[:-300], "tronqué"),
        (lambda b: b"", "signature"),
    ],
)
def test_read_gma_rejects_corrupted(mutate, message):
    data = mutate(make_gma(SAMPLE_FILES))
    with pytest.raises(InvalidGmaError, match=message):
        read_gma_bytes(data)


def test_read_gma_rejects_garbage_sizes():
    data = bytearray(make_gma({"a.txt": b"abc"}))
    index = data.index(b"a.txt\x00") + len(b"a.txt\x00")
    data[index : index + 8] = struct.pack("<q", -5)
    with pytest.raises(InvalidGmaError, match="négative"):
        read_gma_bytes(bytes(data))


def test_read_gma_file_errors(tmp_path):
    with pytest.raises(InvalidGmaError):
        read_gma(tmp_path / "absent.gma")
    empty = tmp_path / "vide.gma"
    empty.write_bytes(b"")
    with pytest.raises(InvalidGmaError):
        read_gma(empty)
    assert parse_gma_header(make_gma({"a": b"1"}, title="T")).title == "T"


def test_read_gma_checksum_reports_progress_and_can_be_cancelled(tmp_path):
    path = tmp_path / "a.gma"
    path.write_bytes(make_gma({"gros.bin": os.urandom(9 * 1024 * 1024)}))
    seen = []
    assert read_gma(path, progress=lambda f, m: seen.append(f)).crc_matches is True
    assert len(seen) >= 3 and seen == sorted(seen) and seen[-1] == 1.0
    token = CancelToken()
    token.cancel()
    with pytest.raises(OperationCancelled):
        read_gma(path, cancel=token)


def test_validate_entries_rejects_traversal_and_warns_on_case_duplicates():
    good = [GmaEntry(1, "lua/A.lua", 1, 0, 0), GmaEntry(2, "lua/a.lua", 1, 0, 1)]
    assert "même nom" in validate_entries(good)[0]
    bad = [GmaEntry(1, "lua/ok.lua", 1, 0, 0), GmaEntry(2, "../../Windows/x.dll", 1, 0, 1)]
    with pytest.raises(UnsafePathError, match="dangereux"):
        validate_entries(bad)


def test_verify_extraction_detects_missing_wrong_size_and_extras(tmp_path):
    info = read_gma_bytes(make_gma({"lua/a.lua": b"abc", "vide.txt": b"", "x/é.txt": b"ok"}))
    out = tmp_path / "out"
    (out / "lua").mkdir(parents=True)
    (out / "lua" / "a.lua").write_bytes(b"abc")
    (out / "sup.txt").write_bytes(b"1")
    # « vide.txt » (vide) et « é.txt » (non ASCII) manquants : simples avertissements
    notes = verify_extraction(info, out)
    assert any("n'ont pas pu être vérifiés" in n for n in notes) and any("supplémentaire" in n for n in notes)
    (out / "lua" / "a.lua").write_bytes(b"ab")
    with pytest.raises(VerificationError, match="incomplète"):
        verify_extraction(info, out)
    (out / "lua" / "a.lua").unlink()
    with pytest.raises(VerificationError):
        verify_extraction(info, out)


def test_extract_gma_builtin_roundtrip_with_large_file(tmp_path):
    files = dict(SAMPLE_FILES)
    files["models/gros.bin"] = os.urandom(9 * 1024 * 1024 + 123)  # plus de 2 blocs de 4 Mio
    files["vide.txt"] = b""
    path = tmp_path / "a.gma"
    path.write_bytes(make_gma(files))
    info = read_gma(path)
    progress = []
    notes = extract_gma_builtin(path, info, tmp_path / "out", progress=lambda f, m: progress.append(f))
    assert notes == [] and progress[-1] == 1.0
    extracted = {p.relative_to(tmp_path / "out").as_posix(): p.read_bytes() for p in (tmp_path / "out").rglob("*") if p.is_file()}
    assert extracted == files
    assert verify_extraction(info, tmp_path / "out") == []


def test_extract_gma_builtin_refuses_dangerous_paths_and_writes_nothing(tmp_path):
    path = tmp_path / "a.gma"
    path.write_bytes(make_gma({"lua/ok.lua": b"1", "../../evil.lua": b"2"}))
    info = read_gma(path)
    with pytest.raises(UnsafePathError):
        extract_gma_builtin(path, info, tmp_path / "sub" / "out")
    assert not (tmp_path / "evil.lua").exists() and not (tmp_path / "sub" / "out" / "lua").exists()


def test_extract_gma_builtin_reports_bad_file_crc_and_can_be_cancelled(tmp_path):
    path = tmp_path / "a.gma"
    path.write_bytes(make_gma({"a.txt": b"abc", "b.txt": b"def"}, bad_file_crc=True))
    info = read_gma(path)
    notes = extract_gma_builtin(path, info, tmp_path / "out")
    assert len(notes) == 1 and "somme de contrôle" in notes[0] and "a.txt" in notes[0]
    token = CancelToken()
    token.cancel()
    with pytest.raises(OperationCancelled):
        extract_gma_builtin(path, info, tmp_path / "out2", cancel=token)


def test_verify_extraction_is_case_insensitive(tmp_path):
    info = read_gma_bytes(make_gma({"lua/autorun/Hello.lua": b"abc"}))
    out = tmp_path / "out"
    (out / "Lua" / "Autorun").mkdir(parents=True)
    (out / "Lua" / "Autorun" / "hello.LUA").write_bytes(b"abc")
    assert verify_extraction(info, out) == []


# --------------------------------------------------------------------------- Legacy BIN


def test_sniff_kind(tmp_path):
    gma = make_gma({"a": b"1"})
    cases = {
        "g.gma": (gma, "gma"),
        "l.bin": (make_legacy_bin(gma), "lzma"),
        "x.bin": (lzma.compress(gma, format=lzma.FORMAT_XZ), "xz"),
        "r.bin": (os.urandom(400), "unknown"),
        "vide.bin": (b"", "unknown"),
    }
    for name, (data, expected) in cases.items():
        (tmp_path / name).write_bytes(data)
        assert sniff_kind(tmp_path / name) == expected, name


def test_decompress_legacy_roundtrip_and_name(tmp_path):
    gma = make_gma(SAMPLE_FILES)
    src = tmp_path / "865113525176909441_legacy.bin"
    src.write_bytes(make_legacy_bin(gma))
    original = src.read_bytes()
    progress = []
    result = decompress_legacy(src, tmp_path / "work", progress=lambda f, m: progress.append(f))
    assert result.method == "python" and result.warnings == []
    assert result.gma_path.name == "865113525176909441_legacy.gma"
    assert result.gma_path.read_bytes() == gma
    assert src.read_bytes() == original  # la source n'est pas modifiée
    assert progress and progress[-1] == 1.0
    assert not list((tmp_path / "work").glob("*.part"))


def test_decompress_legacy_trailing_data_is_a_warning_not_an_error(tmp_path):
    gma = make_gma(SAMPLE_FILES)
    src = tmp_path / "x_legacy.bin"
    src.write_bytes(make_legacy_bin(gma, trailing=b"\x00" * 7 + b"DONNEES PARASITES"))
    result = decompress_legacy(src, tmp_path / "w")
    assert result.gma_path.read_bytes() == gma
    assert result.warnings and "après la fin des données utiles" in result.warnings[0]


def test_decompress_legacy_unknown_size_header(tmp_path):
    gma = make_gma(SAMPLE_FILES)
    src = tmp_path / "x_legacy.bin"
    # taille inconnue (0xFFFF…) : le flux doit alors se terminer par un marqueur de fin ; on le fabrique via l'encodeur
    filters = [{"id": lzma.FILTER_LZMA1, "preset": 6}]
    payload = lzma.compress(gma, format=lzma.FORMAT_ALONE, filters=filters)
    assert payload[5:13] == b"\xff" * 8  # liblzma écrit « taille inconnue » avec un marqueur de fin
    src.write_bytes(payload)
    assert decompress_legacy(src, tmp_path / "w").gma_path.read_bytes() == gma


def test_decompress_legacy_truncated_is_an_error(tmp_path):
    src = tmp_path / "x_legacy.bin"
    data = make_legacy_bin(make_gma({"f": os.urandom(30_000)}))
    src.write_bytes(data[: len(data) // 2])
    with pytest.raises(DecompressionError, match="Impossible de décompresser"):
        decompress_legacy(src, tmp_path / "w")


def test_decompress_legacy_valid_lzma_but_not_a_gma_is_rejected(tmp_path):
    src = tmp_path / "x_legacy.bin"
    src.write_bytes(lzma.compress(b"ceci n'est pas un GMA" * 50, format=lzma.FORMAT_ALONE))
    with pytest.raises(DecompressionError, match="pas un GMA valide"):
        decompress_legacy(src, tmp_path / "w")
    assert not list((tmp_path / "w").glob("*.gma*"))  # rien n'a été renommé en .gma


def test_decompress_legacy_unknown_format(tmp_path):
    src = tmp_path / "x_legacy.bin"
    src.write_bytes(os.urandom(2000))
    with pytest.raises(DecompressionError, match="pas reconnu"):
        decompress_legacy(src, tmp_path / "w")


def test_decompress_legacy_plain_gma_in_bin(tmp_path):
    gma = make_gma({"a.txt": b"abc"})
    src = tmp_path / "x_legacy.bin"
    src.write_bytes(gma)
    result = decompress_legacy(src, tmp_path / "w")
    assert result.method == "plain" and result.gma_path.read_bytes() == gma


def test_decompress_legacy_safety_cap(tmp_path):
    src = tmp_path / "x_legacy.bin"
    src.write_bytes(make_legacy_bin(make_gma({"f": b"\0" * 2_000_000})))
    with pytest.raises(DecompressionError, match="limite de sécurité"):
        decompress_legacy(src, tmp_path / "w", max_output=100_000)


def test_decompress_legacy_cancel_leaves_no_partial_file(tmp_path):
    src = tmp_path / "x_legacy.bin"
    src.write_bytes(make_legacy_bin(make_gma(SAMPLE_FILES)))
    token = CancelToken()
    token.cancel()
    with pytest.raises(OperationCancelled):
        decompress_legacy(src, tmp_path / "w", cancel=token)
    assert not list((tmp_path / "w").glob("*.part"))


@pytest.mark.skipif(shutil.which("7z") is None, reason="7-Zip non installé")
def test_decompress_legacy_with_7zip_fallback(tmp_path, monkeypatch):
    """Si Python ne sait pas décoder le flux, 7-Zip (code de retour 1 = avertissement) prend le relais."""
    from shinri_addon_manager.core import legacy

    gma = make_gma(SAMPLE_FILES)
    src = tmp_path / "865113525176909441_legacy.bin"
    src.write_bytes(make_legacy_bin(gma, trailing=b"\x00\x01\x02 parasites"))

    def broken(*args, **kwargs):
        raise DecompressionError("décodeur Python volontairement en panne")

    monkeypatch.setattr(legacy, "_python_decompress", broken)
    result = decompress_legacy(src, tmp_path / "w", sevenzip=__import__("pathlib").Path(shutil.which("7z")))
    assert result.method == "7zip"
    assert result.gma_path.read_bytes() == gma
    assert result.gma_path.name == "865113525176909441_legacy.gma"
    assert any("7-Zip" in w for w in result.warnings)


@pytest.mark.skipif(shutil.which("7z") is None, reason="7-Zip non installé")
def test_7zip_exit_code_2_with_trailing_data_is_accepted_when_gma_is_valid(tmp_path):
    """7-Zip retourne 2 (« données après la fin des données utiles ») mais extrait bien : seul le GMA compte."""
    from pathlib import Path

    from shinri_addon_manager.core.sevenzip import extract_legacy_with_7zip

    gma = make_gma(SAMPLE_FILES)
    src = tmp_path / "865113525176909441_legacy.bin"
    src.write_bytes(make_legacy_bin(gma, trailing=b"\x00" * 64))
    produced, warnings = extract_legacy_with_7zip(Path(shutil.which("7z")), src, tmp_path / "w")
    assert produced.name == "865113525176909441_legacy"  # sans extension, comme dans la méthode manuelle
    assert produced.read_bytes() == gma
    assert warnings and "code" in warnings[0]


@pytest.mark.skipif(shutil.which("7z") is None, reason="7-Zip non installé")
def test_7zip_truncated_legacy_is_still_an_error(tmp_path, monkeypatch):
    from pathlib import Path

    data = make_legacy_bin(make_gma({"f": os.urandom(40_000)}))
    src = tmp_path / "x_legacy.bin"
    src.write_bytes(data[: len(data) // 2])
    with pytest.raises(DecompressionError) as caught:
        decompress_legacy(src, tmp_path / "w", sevenzip=Path(shutil.which("7z")))
    assert "pas un GMA valide" in caught.value.message or "aucun fichier GMA" in caught.value.message
    assert not list((tmp_path / "w").glob("*.gma"))


def test_peek_headers_without_full_decompression(tmp_path):
    gma = make_gma(SAMPLE_FILES, title="Titre lisible", author="Auteur")
    (tmp_path / "a.gma").write_bytes(gma)
    (tmp_path / "b_legacy.bin").write_bytes(make_legacy_bin(gma))
    (tmp_path / "c.bin").write_bytes(os.urandom(500))
    assert peek_legacy_header(tmp_path / "a.gma").title == "Titre lisible"
    header = peek_legacy_header(tmp_path / "b_legacy.bin")
    assert header.title == "Titre lisible" and header.author == "Auteur"
    assert peek_legacy_header(tmp_path / "c.bin") is None


# --------------------------------------------------------------------------- reconnaissance du format


def test_identify_source_gma_legacy_folder_and_empty(tmp_path):
    gma = make_gma({"a.txt": b"1"})
    d = tmp_path / "1"
    d.mkdir()
    (d / "addon.gma").write_bytes(gma)
    assert identify_source(d).kind is SourceKind.GMA

    d = tmp_path / "2"
    d.mkdir()
    (d / "865113525176909441_legacy.bin").write_bytes(make_legacy_bin(gma))
    info = identify_source(d)
    assert info.kind is SourceKind.LEGACY_BIN and info.kind.label == "Legacy BIN"

    d = tmp_path / "3"
    (d / "lua" / "autorun").mkdir(parents=True)
    assert identify_source(d).kind is SourceKind.FOLDER

    d = tmp_path / "4"
    (d / "wrapper" / "models").mkdir(parents=True)
    folder = identify_source(d)
    assert folder.kind is SourceKind.FOLDER and folder.path.name == "wrapper"

    d = tmp_path / "5"
    d.mkdir()
    (d / "bidule.txt").write_text("rien")
    assert identify_source(d) is None


def test_identify_source_uses_content_not_extension(tmp_path):
    gma = make_gma({"a.txt": b"1"})
    d = tmp_path / "a"
    d.mkdir()
    (d / "faux.gma").write_bytes(make_legacy_bin(gma))  # .gma mais compressé
    assert identify_source(d).kind is SourceKind.LEGACY_BIN
    d = tmp_path / "b"
    d.mkdir()
    (d / "brut.bin").write_bytes(gma)  # .bin mais GMA brut
    assert identify_source(d).kind is SourceKind.LEGACY_BIN
    d = tmp_path / "c"
    d.mkdir()
    (d / "mensonge.gma").write_bytes(os.urandom(300))
    assert identify_source(d) is None
