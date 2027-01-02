"""Faux serveur du Workshop communautaire, en mémoire : mêmes adresses et mêmes règles que « serveur/src/index.js »."""

from __future__ import annotations

import json
import re
from hashlib import sha256
from urllib.parse import parse_qs, urlsplit

from shinri_addon_manager.constants import APP_VERSION
from shinri_addon_manager.core.errors import NetworkError

TOO_OLD = (
    "Votre version de Shinri Addon Manager est trop ancienne pour le Workshop communautaire. Mettez le logiciel à jour : "
    "dans Paramètres, ou sur github.com/Vildoxette/ShinriAddonManager/releases/latest"
)
TRANSLATES = (1, 8, 1)  # première version du logiciel qui traduit ce refus
TOO_OLD_FOR_ALL = (
    "Workshop communautaire : version trop ancienne, mettez le logiciel à jour dans Paramètres.\n"
    "Community Workshop: version too old, update the software in Settings.\n"
    "Мастерская сообщества: версия устарела, обновите программу в Настройках.\n"
    "github.com/Vildoxette/ShinriAddonManager/releases/latest"
)


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version)[:3])


class FakeCommunity:
    def __init__(self, address: str = "https://workshop.exemple") -> None:
        self.address = address
        self.packs: dict[str, dict] = {}
        self.drafts: dict[tuple[str, int], dict] = {}
        self.files: dict[tuple[str, str, int, int], bytes] = {}
        self.reports: list[tuple[str, str, str]] = []
        self.installs: list[str] = []
        self.calls: list[str] = []
        self.offline = False
        self.cut = 0  # nombre d'envois ou de téléchargements à interrompre
        self.approval = False
        self.before_versions = False  # serveur pas encore mis à jour : il ne connaît pas « versions »
        self.least = ""  # plus ancienne version du logiciel acceptée
        self.speaker = APP_VERSION  # version du logiciel qui fait les demandes
        self.admin_key = "cle-admin-de-test-123"
        self.date = "2026-12-27T10:00:00Z"  # de la prochaine publication

    def exchange(self, method, url, body=None, headers=None, cancel=None, progress=None, limit=0):  # noqa: ANN001, ANN201
        assert url.startswith(self.address + "/api/v1/")
        if self.offline:
            raise NetworkError("Connexion au Workshop communautaire impossible. Vérifiez votre accès à Internet.")
        parts = urlsplit(url)
        path, query = parts.path.removeprefix("/api/v1/"), {k: v[0] for k, v in parse_qs(parts.query).items()}
        self.calls.append(f"{method} {path}")
        if self.cut and ("parties" in path):
            self.cut -= 1
            raise NetworkError("Connexion coupée.")
        bearer = (headers or {}).get("authorization", "")
        if self.least and not bearer and _numbers(self.speaker) < _numbers(self.least):
            status, answer = 426, {"error": TOO_OLD_FOR_ALL if _numbers(self.speaker) < TRANSLATES else TOO_OLD}
        elif path.startswith("admin/"):
            status, answer = self._administer(method, path[6:]) if bearer == f"Bearer {self.admin_key}" else (401, {"error": "Clé d'administration incorrecte."})
        else:
            status, answer = self._route(method, path, query, body or b"", sha256((headers or {}).get("x-auteur", "").encode()).hexdigest(), bool(bearer))
        data = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
        if progress is not None:
            progress(len(body or data))
        return status, data

    def _card(self, pack: dict) -> dict:
        keys = ("id", "title", "author", "kinds", "characters", "version", "size", "previews", "downloads", "updated_at", "state")
        return {key: pack[key] for key in keys} | {"type": pack["type"], "count": len(pack["members"])}

    def _administer(self, method: str, path: str):  # noqa: ANN202
        if method == "GET" and path == "tableau":
            opened = [r for r in self.reports if r[0] in self.packs]
            packs = sorted(self.packs.values(), key=lambda p: (p["state"] == "visible", -sum(r[0] == p["id"] for r in opened)))
            return 200, {
                "packs": [self._card(p) | {
                    "author_id": p["who"], "reports": sum(r[0] == p["id"] for r in opened), "description": p["description"][:400],
                } for p in packs],
                "reports": [{"pack": pack, "reason": reason, "note": note, "created_at": self.date} for pack, reason, note in opened],
                "banned": [], "used": sum(map(len, self.files.values())), "most": 900 * 1024 * 1024,
            }
        match = re.fullmatch(r"packs/([0-9a-f]{32})/(masquer|afficher|supprimer)", path)
        if method != "POST" or match is None:
            return 404, {"error": "Adresse inconnue."}
        pack_id, action = match.groups()
        if action == "supprimer":
            self.packs.pop(pack_id, None)
        elif pack_id in self.packs:
            self.packs[pack_id]["state"] = "masque" if action == "masquer" else "visible"
        if action != "masquer":
            self.reports = [r for r in self.reports if r[0] != pack_id]
        return 200, {"ok": True}

    def _route(self, method: str, path: str, query: dict, body: bytes, who: str, admin: bool = False):  # noqa: ANN202
        if path == "versions" and not self.before_versions:
            asked = [self.packs[i] for i in query.get("ids", "").split(",") if i in self.packs]
            return 200, {"packs": [
                self._card(p) | {"members": p["members"], "created_at": p["created_at"]} for p in asked if p["state"] == "visible"
            ]}
        if path == "versions":
            return 404, {"error": "Adresse inconnue."}
        if path == "mes-packs":
            return 200, {"packs": [self._card(p) for p in self.packs.values() if p["who"] == who]}
        if path == "packs" and method == "GET":
            words = query.get("q", "").lower().split()
            found = [
                p for p in self.packs.values()
                if p["state"] == "visible" and all(w in json.dumps(p, ensure_ascii=False).lower() for w in words)
                and query.get("categorie", "") in ("", *p["kinds"]) and query.get("personnage", "") in ("", *p["characters"])
                and query.get("type", "") in ("", p["type"])
            ]
            return 200, {"packs": [self._card(p) for p in found], "more": False}
        if path == "packs":
            sheet = {"type": "pack", "members": []} | json.loads(body)
            if sheet["type"] == "collection":
                known = [self.packs[m] for m in sheet["members"] if m in self.packs]
                assert len(sheet["members"]) >= 2
                if len(known) != len(sheet["members"]):
                    return 409, {"error": "L'un des packs de cette collection n'est plus disponible : retirez-le de la liste."}
                union = lambda key: list(dict.fromkeys(v for p in known for v in p[key]))  # noqa: E731
                sheet |= {"kinds": union("kinds"), "characters": union("characters"), "size": 0, "parts": 0, "sha256": "", "items": [], "dependencies": []}
            old = self.packs.get(sheet["id"])
            if old is not None and old["who"] != who:
                return 403, {"error": "Cette fiche appartient à un autre auteur."}
            version = (old["version"] if old else 0) + 1
            self.drafts[sheet["id"], version] = sheet | {"who": who, "version": version}
            return 201, {"id": sheet["id"], "version": version}
        match = re.fullmatch(r"packs/([0-9a-f]{32})(?:/(parties|apercus)/(\d+)|/(\w+))?", path)
        assert match, path
        pack_id, folder, number, action = match.groups()
        version = int(query.get("v", 0))
        if folder:
            key = (pack_id, folder, version, int(number))
            if method == "PUT":
                assert self.drafts[pack_id, version]["who"] == who
                self.files[key] = body
                return 200, {"ok": True}
            return (200, self.files[key]) if key in self.files else (404, {"error": "Ce fichier est introuvable."})
        if action == "publier":
            draft = self.drafts.pop((pack_id, version))
            whole = b"".join(self.files[pack_id, "parties", version, n] for n in range(1, draft["parts"] + 1))
            assert len(whole) == draft["size"] and (not whole or sha256(whole).hexdigest() == draft["sha256"])
            state = "attente" if self.approval else "visible"
            old = self.packs.get(pack_id, {})
            self.packs[pack_id] = draft | {
                "state": old.get("state", state), "downloads": old.get("downloads", 0), "updated_at": self.date, "created_at": old.get("created_at", self.date),
            }
            return 200, {"id": pack_id, "version": version, "state": state}
        pack = self.packs.get(pack_id)
        if pack is None or (pack["state"] != "visible" and pack["who"] != who and not admin):
            return 404, {"error": "Ce pack n'est plus disponible."}
        if action == "signaler":
            self.reports.append((pack_id, json.loads(body)["reason"], json.loads(body)["note"]))
        elif action == "installe":
            self.installs.append(pack_id)
            pack["downloads"] += 1
        elif method == "DELETE":
            if pack["who"] != who:
                return 403, {"error": "Cette fiche ne vous appartient pas."}
            del self.packs[pack_id]
        elif pack["type"] == "collection":
            known = [self.packs[m] for m in pack["members"] if m in self.packs]
            return 200, self._card(pack) | {
                "description": pack["description"], "created_at": pack["created_at"], "mine": pack["who"] == who, "members": [self._card(p) for p in known],
                "lost": len(pack["members"]) - len(known),
            }
        else:
            return 200, self._card(pack) | {k: pack[k] for k in ("description", "sha256", "parts", "items", "dependencies", "created_at")} | {"mine": pack["who"] == who}
        return 200, {"ok": True}
