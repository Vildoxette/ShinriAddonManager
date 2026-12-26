"""Outils partagés par les tests : fabrication de GMA / Legacy BIN et d'un faux environnement Steam."""

from __future__ import annotations

import html
import json
import lzma
import os
import re
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

from shinri_addon_manager.constants import SHINRI_TEAM_ACCOUNT
from shinri_addon_manager.core.errors import NetworkError

GMAD_SCRIPT = Path(__file__).with_name("fake_gmad.py")


def make_gma(
    files: dict[str, bytes],
    *,
    title: str = "Addon de test",
    author: str = "Testeur",
    description: dict | str | None = None,
    version: int = 3,
    crc: bool = True,
    wrong_crc: bool = False,
    bad_file_crc: bool = False,
) -> bytes:
    """Construit un GMA valide (écrit indépendamment du parseur du logiciel)."""
    if description is None:
        description = {"description": "desc", "type": "tool", "tags": ["fun"]}
    desc_text = description if isinstance(description, str) else json.dumps(description)
    out = bytearray(b"GMAD")
    out.append(version)
    out += struct.pack("<QQ", 76561198000000000, 1_700_000_000)
    if version > 1:
        out += b"\x00"  # pas de contenu requis
    out += title.encode() + b"\x00" + desc_text.encode() + b"\x00" + author.encode() + b"\x00"
    out += struct.pack("<i", 1)
    for index, (name, data) in enumerate(files.items(), start=1):
        out += struct.pack("<I", index) + name.encode() + b"\x00"
        file_crc = zlib.crc32(data) & 0xFFFFFFFF
        if bad_file_crc and index == 1:
            file_crc ^= 1
        out += struct.pack("<qI", len(data), file_crc)
    out += struct.pack("<I", 0)
    for data in files.values():
        out += data
    if crc:
        value = zlib.crc32(bytes(out)) & 0xFFFFFFFF
        if wrong_crc:
            value ^= 0xDEADBEEF
        out += struct.pack("<I", value)
    return bytes(out)


def make_legacy_bin(gma: bytes, *, trailing: bytes = b"", unknown_size: bool = False) -> bytes:
    """GMA compressé en LZMA « alone » (comme un *_legacy.bin), éventuellement suivi de données parasites."""
    data = lzma.compress(gma, format=lzma.FORMAT_ALONE)
    if unknown_size:
        data = data[:5] + b"\xff" * 8 + data[13:]
    return data + trailing


SAMPLE_FILES = {
    "lua/autorun/hello.lua": b"print('hello')\n" * 20,
    "models/props/crate.mdl": bytes(range(256)) * 40,
    "materials/props/crate.vmt": b'"LightmappedGeneric" {}\n',
    "sound/fx/boom.wav": os.urandom(5000),
}


@dataclass
class FakeSteam:
    root: Path  # racine Steam (contient steamapps)
    workshop: Path  # …/steamapps/workshop/content/4000
    gmad: Path  # faux gmad.exe
    addons: Path  # …/Shinri Trial Host/garrysmod/addons
    library2: Path | None = None

    def item_dir(self, workshop_id: str) -> Path:
        path = self.workshop / workshop_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def add_gma(self, workshop_id: str, files: dict[str, bytes] | None = None, **kwargs) -> Path:
        path = self.item_dir(workshop_id) / f"{workshop_id}.gma"
        path.write_bytes(make_gma(SAMPLE_FILES if files is None else files, **kwargs))
        return path

    def add_legacy(self, workshop_id: str, files: dict[str, bytes] | None = None, *, trailing: bytes = b"", **kwargs) -> Path:
        path = self.item_dir(workshop_id) / "865113525176909441_legacy.bin"
        path.write_bytes(make_legacy_bin(make_gma(SAMPLE_FILES if files is None else files, **kwargs), trailing=trailing))
        return path


def install_fake_gmad(target: Path) -> Path:
    """Crée un faux « gmad.exe » (simple fichier). Les tests substituent la commande lancée par
    ``python fake_gmad.py extract …`` : aucun besoin de droits d'exécution, identique sous Windows."""
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"MZ faux gmad.exe pour les tests")
    return target


def build_fake_steam(base: Path, *, second_library: bool = False) -> FakeSteam:
    """Crée une arborescence Steam minimale : Garry's Mod (avec faux gmad.exe) et Shinri Trial Host."""
    root = base / "Steam"
    steamapps = root / "steamapps"
    workshop = steamapps / "workshop" / "content" / "4000"
    workshop.mkdir(parents=True)
    gmad = install_fake_gmad(steamapps / "common" / "GarrysMod" / "bin" / "gmad.exe")
    addons = steamapps / "common" / "Shinri Trial Host" / "garrysmod" / "addons"
    addons.mkdir(parents=True)
    (root / "steam.exe").write_bytes(b"MZ")
    library2 = None
    entries = f'\t"0"\n\t{{\n\t\t"path"\t\t"{root.as_posix()}"\n\t}}\n'
    if second_library:
        library2 = base / "SteamLibrary"
        (library2 / "steamapps" / "common").mkdir(parents=True)
        entries += f'\t"1"\n\t{{\n\t\t"path"\t\t"{library2.as_posix()}"\n\t}}\n'
    (steamapps / "libraryfolders.vdf").write_text(f'"libraryfolders"\n{{\n{entries}}}\n', encoding="utf-8")
    return FakeSteam(root, workshop, gmad, addons, library2)


# --------------------------------------------------------------------------- faux site Steam

# Même structure que les vraies pages (relevée le 26/12/2026 sur steamcommunity.com), sans leur contenu superflu.
_ITEM_PAGE = """<!DOCTYPE html>
<html class=" responsive" lang="fr">
<head><title>Workshop Steam::{title}</title></head>
<body class="flat_page">
<div class="workshopItemDetailsHeader">
\t<div class="workshopItemTitle">{title}</div>
</div>
<div id="sharedfiles_content_ctn" data-miniprofile-appid="4000">
\t<!-- right side contents -->
\t<div id="rightContents" class="responsive_local_menu">
\t\t<div class="sidebar">
{required}
\t\t<!-- created by -->
\t\t<div class="panel">
<div class="rightSectionTopTitle condensed">Créé par</div>
<div class="rightDetailsBlock">
\t<div class="creatorsBlock">
{creators}
\t</div>
</div></div></div></div>
<div class="commentthread_comments">
\t<div class="commentthread_comment">
\t\t<a class="commentthread_author_link" href="https://steamcommunity.com/id/quelquun" data-miniprofile="{team}">Un visiteur</a>
\t\t<div class="commentthread_comment_text">Voir aussi <a href="https://steamcommunity.com/sharedfiles/filedetails/?id=42">ici</a></div>
\t</div>
</div></div></body></html>"""

_REQUIRED_BLOCK = """\t\t\t\t<div class="panel">
\t\t\t\t\t<div class="rightSectionTopTitle condensed">Éléments requis</div>
\t\t\t\t\t<div class="rightSectionMinorText">Cet article nécessite tous les autres articles suivants</div>
\t\t\t\t\t<div class="requiredItemsContainer" id="RequiredItems">
{links}
\t\t\t\t\t</div>
\t\t\t\t</div>"""

_REQUIRED_LINK = """\t\t\t\t\t\t<a href="https://steamcommunity.com/workshop/filedetails/?id={id}" target="_blank" data-subscribed="0">
\t\t\t\t\t\t\t<div class="requiredItem">
\t\t\t\t\t\t\t\t{title}\t\t\t\t\t</div>
\t\t\t\t\t\t</a>"""

_CREATOR = """\t\t<div data-panel="{{&quot;flow-children&quot;:&quot;column&quot;}}" class="friendBlock persona offline" data-miniprofile="{id}" >
\t\t\t<a class="friendBlockLinkOverlay" href="https://steamcommunity.com/id/auteur"></a>
\t\t\t<div class="playerAvatar offline"><img src="https://avatars.example/a.jpg"></div>
\t\t\t<div class="friendBlockContent">auteur<br><span class="friendSmallText">Hors ligne</span></div>
\t\t</div>"""


_COLLECTION_PAGE = """<!DOCTYPE html>
<html class=" responsive" lang="fr"><head><title>Workshop Steam::{title}</title></head>
<body class="flat_page">
<div class="collectionHeader">
<div class="workshopItemDetailsHeader">
\t<div class="workshopItemTitle">{title}</div>
</div></div>
<div class="detailBox">
<div class="childrenTitle">Articles <span class="childCount">({count})</span></div>
\t<div class="collectionChildren">
\t\t<div class="subscribeCollection"><a class="general_btn subscribe"><span>S'abonner à tout</span></a></div>
{items}
\t</div>
</div>
{linked}
<div class="commentthread_comment_text">Voir <a href="https://steamcommunity.com/sharedfiles/filedetails/?id=42">ici</a></div>
</body></html>"""

_COLLECTION_ITEM = """\t\t<div data-panel="{{&quot;clickOnActivate&quot;:&quot;firstChild&quot;}}" id="sharedfile_{id}" class="collectionItem">
\t\t\t<div class="workshopItem"><a href="https://steamcommunity.com/sharedfiles/filedetails/?id={id}">
\t\t\t\t<div class="workshopItemPreviewHolder  not_yet_rated"><img class="workshopItemPreviewImage" src="https://images.example/{id}.jpg"></div></a></div>
\t\t\t<div class="collectionItemDetails">
\t\t\t\t<a href="https://steamcommunity.com/sharedfiles/filedetails/?id={id}"><div class="workshopItemTitle">{title}</div></a>
\t\t\t\t<div class="workshopItemAuthor"><span class="workshopItemAuthorName">Créé par <a href="https://steamcommunity.com/id/auteur/myworkshopfiles/?appid=4000">auteur</a></span></div>
\t\t\t\t<div class="workshopItemShortDesc">Une description &amp; un lien ?id=9999</div>
\t\t\t</div>
\t\t\t<div class="subscriptionControls"><a class="general_btn subscribe" onclick="SubscribeCollectionItem( '{id}', '4000' );"></a></div>
\t\t</div>
\t\t<script>SharedFileBindMouseHover( "sharedfile_{id}", false, {{"id":"{id}","title":"x"}} );</script>"""

_LINKED_COLLECTIONS = """<div class="childrenTitle">Collections liées <span class="childCount">({count})</span></div>
<div class="detailBox"><div class="collectionChildren"><div class="collections">
{cards}
<div style="clear:inline-start"></div></div></div></div>"""

_LINKED_CARD = """<div class="workshopItem">
<a href="https://steamcommunity.com/sharedfiles/filedetails/?id={id}"><div id="sharedfile_{id}" class="workshopItemPreviewHolder  "><img src="x"></div></a>
<a href="https://steamcommunity.com/sharedfiles/filedetails/?id={id}"><div class="workshopItemTitle ellipsis">{title}</div></a>
<div class="workshopCollectionNumChildren">Contient 5 objets</div>
</div>"""


def collection_page(title: str, items: list[tuple[str, str]], linked: list[tuple[str, str]] = ()) -> str:
    """Page Workshop d'une collection."""
    cards = "\n".join(_LINKED_CARD.format(id=i, title=html.escape(t)) for i, t in linked)
    return _COLLECTION_PAGE.format(
        title=html.escape(title),
        count=len(items),
        items="\n".join(_COLLECTION_ITEM.format(id=i, title=html.escape(t)) for i, t in items),
        linked=_LINKED_COLLECTIONS.format(count=len(linked), cards=cards) if linked else "",
    )


def item_page(title: str, required: list[tuple[str, str]] = (), creators: tuple[str, ...] = ("1118854900",)) -> str:
    """Page Workshop d'un addon."""
    links = "\n".join(_REQUIRED_LINK.format(id=i, title=html.escape(t)) for i, t in required)
    return _ITEM_PAGE.format(
        title=html.escape(title),
        required=_REQUIRED_BLOCK.format(links=links) if required else "",
        creators="\n".join(_CREATOR.format(id=c) for c in creators),
        team=SHINRI_TEAM_ACCOUNT,
    )


def browse_page(workshop_id: str, results: list[tuple[str, str]]) -> str:
    """Résultats de la recherche « addons qui ont besoin de celui-ci » (données JSON incluses dans un script)."""
    data = {"eresult": 1, "current_page": 1, "total_count": len(results), "results": [{"publishedfileid": i} for i, _t in results]}
    script = json.dumps(json.dumps(data, separators=(",", ":")))
    cards = "".join(f'<a href="https://steamcommunity.com/sharedfiles/filedetails/?id={i}" class="x">{html.escape(t)}</a>' for i, t in results)
    language = f"https://steamcommunity.com/workshop/browse/?appid=4000&childpublishedfileid={workshop_id}&l=french"
    return f'<a href="{html.escape(language)}">langue</a><script>window.SSR = {script};</script>{cards}'


class FakeWeb:
    """Remplace le réseau : ``fetch(urls, cancel)`` répond comme le site de Steam."""

    def __init__(self) -> None:
        self.items: dict[str, tuple[str, list[str], tuple[str, ...]]] = {}
        self.collections: dict[str, tuple[str, list[str], list[str]]] = {}
        self.calls: list[list[str]] = []  # adresses demandées, une liste par appel
        self.offline = False
        self.search_broken = False  # la page de recherche a changé de présentation
        self.search_results: list[str] | None = None  # réponse forcée de la recherche
        self.status: int | None = None  # code d'erreur renvoyé pour tout
        self.on_fetch = None

    def add(self, workshop_id: str, title: str, required: list[str] = (), creators: tuple[str, ...] = ("1118854900",)) -> None:
        self.items[workshop_id] = (title, list(required), creators)

    def add_base_game(self, workshop_id: str, title: str) -> None:
        self.add(workshop_id, title, creators=(SHINRI_TEAM_ACCOUNT, "150860522"))

    def add_collection(self, workshop_id: str, title: str, items: list[str], linked: list[str] = ()) -> None:
        self.collections[workshop_id] = (title, list(items), list(linked))

    def title(self, workshop_id: str) -> str:
        if workshop_id in self.collections:
            return self.collections[workshop_id][0]
        return self.items[workshop_id][0] if workshop_id in self.items else f"Objet {workshop_id}"

    @property
    def requested(self) -> list[str]:
        return [url for call in self.calls for url in call]

    def __call__(self, urls, cancel=None):
        self.calls.append(list(urls))
        if self.on_fetch is not None:
            self.on_fetch()
        if cancel is not None:
            cancel.raise_if_cancelled()
        return {url: self._answer(url) for url in urls}

    def _answer(self, url: str):
        if self.offline:
            return NetworkError("Connexion impossible.", detail="Host steamcommunity.com not found")
        if self.status is not None:
            return NetworkError(f"Le site a répondu par une erreur (code {self.status}).", status=self.status)
        if match := re.search(r"childpublishedfileid=(\d+)", url):
            if self.search_broken:
                return "<html><body>Nouvelle présentation <a href='/sharedfiles/filedetails/?id=1'>x</a></body></html>"
            found = [i for i, (_t, required, _c) in self.items.items() if match[1] in required]
            return browse_page(match[1], [(i, self.title(i)) for i in (found if self.search_results is None else self.search_results)])
        workshop_id = re.search(r"[?&]id=(\d+)", url)[1]
        if workshop_id in self.collections:
            title, items, linked = self.collections[workshop_id]
            return collection_page(title, [(i, self.title(i)) for i in items], [(i, self.title(i)) for i in linked])
        if workshop_id not in self.items:
            return NetworkError("Le site a répondu par une erreur (code 500).", status=500)
        title, required, creators = self.items[workshop_id]
        return item_page(title, [(i, self.title(i)) for i in required], creators)
