"""Packs du Workshop communautaire déjà installés : lesquels ont une nouvelle version, ou de nouveaux compagnons de collection."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping

from ..i18n import tr
from .community import Card
from .pack_store import InstalledPack
from .priority import join_names


@dataclass
class PackUpdate:
    card: Card  # ce que le Workshop propose aujourd'hui
    pack: InstalledPack | None = None  # ce qui est en place. None : ajouté depuis à une collection installée
    collection: tuple[str, str] = ("", "")  # (numéro, titre) de cette collection

    @property
    def mark(self) -> str:
        """Ce que l'on retient si le joueur n'en veut pas."""
        return f"pack:{self.card.id}:{self.card.version}"

    @property
    def what(self) -> str:
        if self.pack is None:
            return tr("Nouveau dans la collection « {0} »", self.collection[1])
        return tr("Version {0} → version {1}", self.pack.version, self.card.version)


@dataclass
class Latest:
    """Ce que le Workshop propose aujourd'hui, pour les packs de ce PC."""

    address: str = ""
    cards: dict[str, Card] = field(default_factory=dict)
    members: dict[str, tuple[str, ...]] = field(default_factory=dict)  # packs de chaque collection


def newcomers(installed: Iterable[InstalledPack], members: Mapping[str, Iterable[str]]) -> dict[str, tuple[str, str]]:
    """{pack ajouté à une collection depuis qu'elle a été installée: (numéro, titre) de la collection}."""
    installed = list(installed)
    here, found = {p.published for p in installed}, {}
    for number, title in dict.fromkeys((p.collection, p.collection_title) for p in installed if p.collection):
        known = {one for p in installed if p.collection == number for one in p.siblings}
        for one in members.get(number, ()) if known else ():
            if one not in known and one not in here:
                found.setdefault(one, (number, title))
    return found


def pending(installed: Iterable[InstalledPack], latest: Latest, skipped: Iterable[str] = ()) -> list[PackUpdate]:
    """Ce qu'il y a à mettre à jour. ``skipped`` : versions dont le joueur n'a pas voulu."""
    installed, skipped, cards = list(installed), set(skipped), latest.cards
    found = [PackUpdate(cards[p.published], p) for p in installed if p.published in cards and cards[p.published].version > p.version]
    found += [PackUpdate(cards[one], None, collection) for one, collection in newcomers(installed, latest.members).items() if one in cards]
    return [one for one in found if one.mark not in skipped]


def headline(updates: list[PackUpdate]) -> str:
    """« 2 packs installés ont une nouvelle version : « A » et « B ». »"""
    lines = []
    renewed, added = ([u.card.title for u in updates if (u.pack is None) is new] for new in (False, True))
    if renewed:
        lines.append(tr("{0} {0|pack installé a|packs installés ont} une nouvelle version : {1}.", len(renewed), join_names(renewed, limit=3)))
    if added:
        lines.append(tr("{0} {0|pack a été ajouté|packs ont été ajoutés} à une collection installée : {1}.", len(added), join_names(added, limit=3)))
    return " ".join(lines)
