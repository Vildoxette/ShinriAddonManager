"""Prépare une nouvelle version à publier : numéro, tests, installateur, puis la page GitHub déjà remplie.

Lancé par « preparer_version.bat » (un double-clic). Rien n'est envoyé sur Internet : les joueurs ne voient la version que
lorsque vous l'avez publiée sur GitHub. Si une étape échoue, l'ancien numéro est remis. Voir PUBLIER.md.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from shinri_addon_manager.core.errors import NetworkError, SamError  # noqa: E402
from shinri_addon_manager.core.updates import (  # noqa: E402
    RELEASES_URL, REQUIRED_MARK, SETUP_NAME, Release, Version, clean_repository, explain, parse_releases, parse_version, program_version,
    version_text,
)

CONSTANTS = ROOT / "shinri_addon_manager" / "constants.py"
WORK = ROOT / "build" / "publication"
LOG = WORK / "journal.txt"
SETUP = SETUP_NAME
PYTHONS = ((3, 10), (3, 13))  # versions pour lesquelles toutes les bibliothèques existent


class Stop(Exception):
    """Arrêt expliqué à l'utilisateur."""


# --------------------------------------------------------------------------- numéro et adresse


def read_constant(name: str) -> str:
    match = re.search(rf'^{name} = "(.*)"$', CONSTANTS.read_text("utf-8"), re.MULTILINE)
    if match is None:
        raise Stop(f"La ligne « {name} = … » est introuvable dans {CONSTANTS.name}.")
    return match[1]


def write_constant(name: str, value: str) -> None:
    text = CONSTANTS.read_text("utf-8")
    CONSTANTS.write_text(re.sub(rf'^{name} = ".*"$', f'{name} = "{value}"', text, flags=re.MULTILINE), "utf-8", newline="\n")


def published(repository: str) -> list[Release]:
    """Versions déjà publiées. Le dépôt doit exister et être public, sinon aucun joueur ne recevrait les mises à jour."""
    request = urllib.request.Request(RELEASES_URL.format(repository), headers={"User-Agent": "ShinriAddonManager"})
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:
            return parse_releases(answer.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise Stop(f"https://github.com/{repository} n'existe pas, ou n'est pas public.") from exc
        raise Stop(explain(NetworkError("", status=exc.code))) from exc
    except OSError as exc:
        raise Stop(explain(NetworkError(""))) from exc
    except SamError as exc:
        raise Stop(str(exc)) from exc


def next_version(current: str, releases: list[Release]) -> Version:
    """Numéro proposé : celui du code s'il n'a pas encore été publié, sinon le suivant."""
    mine = parse_version(current) or (0, 0, 0)
    last = max((r.version for r in releases), default=(0, 0, 0))
    return mine if mine > last else (last[0], last[1], last[2] + 1)


def check_version(text: str, releases: list[Release]) -> Version:
    if not re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", text):
        raise Stop("Le numéro doit avoir trois nombres, par exemple 1.5.1.")
    version = parse_version(text)
    last = max(releases, key=lambda r: r.version, default=None)
    if last is not None and version <= last.version:
        raise Stop(f"La version {last.label} est déjà publiée : choisissez un numéro plus grand.")
    return version


def release_page(repository: str, version: Version, news: list[str], *, mandatory: bool = False) -> str:
    """Page « Draft a new release » de GitHub, déjà remplie et réglée sur « version d'essai »."""
    label = version_text(version)
    body = "\n".join(f"- {line.lstrip('-•* ')}" for line in news) + (f"\n\n{REQUIRED_MARK}" if mandatory else "")
    return f"https://github.com/{repository}/releases/new?" + urlencode(
        {"tag": f"v{label}", "title": f"Version {label}", "body": body, "prerelease": 1}
    )


# --------------------------------------------------------------------------- compilation


def run(command: list, problem: str, **environment: str) -> None:
    """Lance une étape. Son détail va dans le journal ; en cas d'échec, la fin en est affichée."""
    with open(LOG, "a", encoding="utf-8", errors="replace") as log:
        log.write(f"\n===== {' '.join(map(str, command))}\n")
        log.flush()
        result = subprocess.run(
            list(map(str, command)), cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            env={**os.environ, "PYTHONIOENCODING": "utf-8", **environment},
        )
    if result.returncode:
        end = LOG.read_text("utf-8", "replace").splitlines()[-15:]
        raise Stop("\n".join([problem, "", *(f"    {line}" for line in end), "", f"Détail complet : {LOG}"]))


def find_makensis() -> Path | None:
    """NSIS, qui fabrique l'installateur."""
    folders = [Path(os.environ[name], "NSIS") for name in ("ProgramFiles(x86)", "ProgramFiles") if os.environ.get(name)]
    found = next((p for f in folders for p in (f / "Bin" / "makensis.exe", f / "makensis.exe") if p.is_file()), None)
    return found or (Path(which) if (which := shutil.which("makensis")) else None)


def prepare_environment() -> Path:
    """Bibliothèques dans « .venv », à part du reste de l'ordinateur."""
    folder = ROOT / ".venv"
    python = folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    test = f"import sys; sys.exit(not {PYTHONS[0]} <= sys.version_info[:2] <= {PYTHONS[1]})"
    if not python.is_file() or subprocess.run([str(python), "-c", test], capture_output=True).returncode:
        run([sys.executable, "-m", "venv", "--clear", folder], "Python n'a pas pu préparer le dossier « .venv ».")
    run(
        [python, "-m", "pip", "install", "--disable-pip-version-check", "-r", "requirements-dev.txt"],
        "Les bibliothèques n'ont pas pu être téléchargées. Vérifiez votre connexion, puis relancez.",
    )
    return python


def run_tests(python: Path) -> None:
    try:
        run([python, "-m", "pytest", "-q"], "")
    except Stop:  # un délai peut être dépassé sur un PC occupé : seul compte ce qui échoue deux fois
        run([python, "-m", "pytest", "-q", "--last-failed"], "Un test échoue : la version n'a pas été préparée.")


def build(python: Path, makensis: Path, version: Version) -> Path:
    """Fabrique l'installateur et le range dans « dist\\Version x.y.z »."""
    label = version_text(version)
    run(
        [python, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", WORK / "programme", "--workpath", WORK / "travail",
         "ShinriAddonManager.spec"],
        "La compilation a échoué.", SAM_ONEDIR="1",
    )
    run(
        [makensis, "-V2", "-INPUTCHARSET", "UTF8", f"-DVERSION={label}", f"-DSRC={WORK / 'programme' / 'ShinriAddonManager'}",
         f"-DOUTFILE={WORK / SETUP}", ROOT / "installer" / "ShinriAddonManager.nsi"],
        "L'installateur n'a pas pu être fabriqué.",
    )
    if program_version(WORK / SETUP) != (version, True):
        raise Stop(f"{SETUP} ne porte pas le numéro {label} : il ne faut pas le publier.")
    out = ROOT / "dist" / f"Version {label}"
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(WORK / SETUP, out / SETUP)
    return out


# --------------------------------------------------------------------------- déroulement


def ask(question: str, default: str = "") -> str:
    return input(f"{question} [{default}] : " if default else f"{question} : ").strip() or default


def ask_repository(given: str) -> tuple[str, list[Release]]:
    """Adresse du dépôt, demandée la première fois puis gardée dans le code."""
    known = clean_repository(read_constant("UPDATE_REPOSITORY"))
    if known and not given:
        return known, published(known)
    if not given:
        print("Les joueurs recevront les mises à jour depuis votre dépôt GitHub. Son adresse est inscrite dans le logiciel.")
    while True:
        repository = clean_repository(given or ask("Adresse du dépôt (ex. https://github.com/moi/ShinriAddonManager)"))
        try:
            if not repository:
                raise Stop("Ce n'est pas une adresse GitHub complète : il faut le compte et le nom du dépôt.")
            releases = published(repository)
        except Stop as exc:
            if given:
                raise
            print(f"  {exc}")
            continue
        write_constant("UPDATE_REPOSITORY", repository)
        return repository, releases


def ask_version(given: str, releases: list[Release]) -> Version:
    default = version_text(next_version(read_constant("APP_VERSION"), releases))
    while True:
        try:
            return check_version(given or ask("Numéro de la nouvelle version", default), releases)
        except Stop as exc:
            if given:
                raise
            print(f"  {exc}")


def ask_news() -> list[str]:
    print("Nouveautés, telles que les joueurs les liront. Une par ligne, puis une ligne vide pour finir :")
    lines = []
    while line := input("  - ").strip():
        lines.append(line)
    return lines


def ask_mandatory() -> bool:
    print("\nMise à jour obligatoire ? Le logiciel ne marche alors plus chez ceux qui ne l'ont pas. À garder pour les défauts graves.")
    return ask("Obligatoire (o/n)", "n").lower().startswith("o")


def check_tools() -> Path:
    """L'outil NSIS. Lève Stop si quelque chose manque pour fabriquer l'installateur."""
    if not PYTHONS[0] <= sys.version_info[:2] <= PYTHONS[1] or sys.maxsize < 2**32:
        raise Stop("Il faut Python 3.12 en 64 bits :  winget install -e --id Python.Python.3.12")
    makensis = find_makensis()
    if makensis is None:
        raise Stop(
            "NSIS est introuvable : c'est l'outil gratuit qui fabrique l'installateur. Pour l'installer, ouvrez l'Invite de\n"
            "commandes, tapez la ligne suivante, puis relancez ce fichier :\n\n    winget install -e --id NSIS.NSIS"
        )
    return makensis


def make_installer() -> Path:
    """Installateur du code tel qu'il est : ni question, ni changement de numéro. C'est ce que fait GitHub (.github/workflows)."""
    makensis, version = check_tools(), parse_version(read_constant("APP_VERSION"))
    if version is None:
        raise Stop("Le numéro inscrit dans constants.py est illisible.")
    WORK.mkdir(parents=True, exist_ok=True)
    LOG.write_text("", "utf-8")
    return build(Path(sys.executable), makensis, version)


def prepare(options: argparse.Namespace) -> None:
    makensis = check_tools()
    repository, releases = ask_repository(options.depot)
    version = ask_version(options.version, releases)
    news = options.nouveaute if options.version else ask_news()
    mandatory = options.obligatoire or (not options.version and ask_mandatory())
    label, before = version_text(version), read_constant("APP_VERSION")

    WORK.mkdir(parents=True, exist_ok=True)
    LOG.write_text("", "utf-8")
    print(f"\nPréparation de la version {label} (quelques minutes, davantage la première fois)")
    write_constant("APP_VERSION", label)
    try:
        print("  1/3  Bibliothèques…")
        python = prepare_environment()
        if options.sans_tests:
            print("  2/3  Tests : ignorés")
        else:
            print("  2/3  Tests…")
            run_tests(python)
        print("  3/3  Fabrication de l'installateur…")
        out = build(python, makensis, version)
    except BaseException:
        write_constant("APP_VERSION", before)
        raise

    page = release_page(repository, version, news, mandatory=mandatory)
    print(f"""
La version {label} est prête, mais pas encore publiée :
    {out}

Sur la page GitHub qui s'ouvre (connectez-vous si besoin) :
  1. vérifiez que le tag v{label} est choisi ; sinon : Choose a tag, tapez v{label}, puis Create new tag ;
  2. glissez {SETUP} dans le cadre du bas, et attendez la fin de l'envoi ;
  3. laissez « Release label » sur Pre-release, puis cliquez sur Publish release.

Elle n'est alors proposée qu'à ceux qui ont coché « Recevoir aussi les versions d'essai » : essayez-la.
Pour la proposer à tout le monde : le crayon, « Release label » sur Latest, puis Update release.""")
    if mandatory:
        print(f"Elle deviendra alors obligatoire. Pour y renoncer : retirez la ligne {REQUIRED_MARK} de sa description.")
    print(f"\nSi la page ne s'ouvre pas, copiez cette adresse dans votre navigateur :\n{page}")
    if options.sans_ouvrir:
        return
    if os.name == "nt":
        os.startfile(out)
    webbrowser.open(page)


def main() -> int:
    parser = argparse.ArgumentParser(description="Prépare une nouvelle version à publier. Sans option : pose les questions.")
    parser.add_argument("--version", default="", help="numéro de la nouvelle version, sans poser de question")
    parser.add_argument("--depot", default="", help="adresse du dépôt GitHub")
    parser.add_argument("--nouveaute", action="append", default=[], help="une nouveauté (option répétable, avec --version)")
    parser.add_argument("--obligatoire", action="store_true", help="bloquer le logiciel chez ceux qui n'auront pas cette version")
    parser.add_argument("--sans-tests", action="store_true", help="ne pas lancer les tests")
    parser.add_argument("--sans-ouvrir", action="store_true", help="ne pas ouvrir le dossier ni la page GitHub")
    parser.add_argument("--fabriquer", action="store_true", help="fabriquer seulement l'installateur du code actuel, avec ce Python")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    options = parser.parse_args()
    print("===== Shinri Addon Manager : préparer une nouvelle version =====\n")
    try:
        if options.fabriquer:
            print(make_installer() / SETUP)
        else:
            prepare(options)
    except Stop as exc:
        print(f"\n{exc}")
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nAnnulé.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
