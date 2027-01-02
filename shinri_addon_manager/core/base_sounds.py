"""Sons de Garry's Mod et de Half-Life 2 que Shinri Trial utilise, alors que son contenu officiel ne les fournit pas.

Ils sont dans les archives du jeu, mêlés à des milliers d'autres que l'on n'y entend jamais. Cette liste a été relevée le
01/01/2027 dans les scripts de Shinri Trial : le feu et les explosions de vFire (la molotov), les douilles, les missions… Les outils de
construction de Garry's Mod n'y figurent pas, les bruits de pas non plus. Un autre son des archives se remplace par le mode avancé.

Les sons d'un même groupe sont tirés au hasard par le jeu : ils se remplacent ensemble, sinon l'original s'entendrait encore.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..i18n import phrase, tr

_FIRE, _WEAPONS, _QUESTS = phrase("Feu et explosions"), phrase("Armes"), phrase("Missions")
_ITEMS, _OTHER = phrase("Inventaire"), phrase("Divers")


@dataclass(frozen=True)
class _Group:
    place: str
    title: str
    files: tuple[str, ...]  # sous « sound/ », sans « .wav »


def _numbered(stem: str, first: int, last: int) -> tuple[str, ...]:
    return tuple(f"{stem}{number}" for number in range(first, last + 1))


_GROUPS = (
    # vFire : cocktail Molotov, lance-flammes, incendies
    _Group(_FIRE, phrase("Feu (molotov, incendie)"), (
        "ambient/fire/fire_big_loop1", "ambient/fire/fire_med_loop1", "ambient/fire/fire_small_loop2", "ambient/fire/fire_small1",
        "ambient/fire/firebig",
    )),
    _Group(_FIRE, phrase("Départ de feu (molotov)"), ("ambient/fire/mtov_flame2",)),
    _Group(_FIRE, phrase("Explosion"), _numbered("weapons/explode", 3, 5)),
    _Group(_FIRE, phrase("Explosion sous l'eau"), _numbered("weapons/underwater_explode", 3, 4)),
    # armes
    _Group(_WEAPONS, phrase("Douille qui tombe"), _numbered("player/pl_shell", 1, 3)),
    _Group(_WEAPONS, phrase("Cartouche qui tombe"), _numbered("weapons/fx/tink/shotgun_shell", 1, 3)),
    _Group(_WEAPONS, phrase("Arme de jet : dans un corps"), _numbered("physics/flesh/flesh_impact_bullet", 1, 3)),
    _Group(_WEAPONS, phrase("Arme de jet : contre un mur"), _numbered("physics/metal/metal_grenade_impact_hard", 1, 3)),
    _Group(_WEAPONS, phrase("Coup contre un mur"), _numbered("weapons/crowbar/crowbar_impact", 1, 2)),
    _Group(_WEAPONS, phrase("Coup dans une porte"), ("ambient/materials/door_hit1",)),
    _Group(_WEAPONS, phrase("Arme vide"), ("weapons/pistol/pistol_empty",)),
    _Group(_WEAPONS, phrase("Arc : plus de flèche"), ("weapons/ar2/ar2_empty",)),
    # missions, inventaire, équipement
    _Group(_QUESTS, phrase("Mission : début"), ("ui/freeze_cam",)),
    _Group(_QUESTS, phrase("Mission : fin"), ("ui/achievement_earned",)),
    _Group(_QUESTS, phrase("Missions : ouverture de la liste"), ("weapons/ak47/ak47_boltpull",)),
    _Group(_ITEMS, phrase("Menu d'un objet : ouverture"), ("items/gift_pickup",)),
    _Group(_ITEMS, phrase("Lampe torche : clic"), ("items/flashlight1",)),
    _Group(_ITEMS, phrase("Lampe UV : rechargée"), ("buttons/blip1",)),
    _Group(_ITEMS, phrase("Vision nocturne : mise en marche"), ("buttons/combine_button5",)),
    _Group(_ITEMS, phrase("Clé d'écho : activation"), ("buttons/button14",)),
    _Group(_ITEMS, phrase("Clé d'écho : fin"), ("buttons/button10",)),
    _Group(_ITEMS, phrase("Clé d'écho : découverte"), ("buttons/button9",)),
    # le reste
    _Group(phrase("Danses"), "Pandemonium", _numbered("phx/epicmetal_hard", 1, 7)),
    _Group(phrase("Véhicules"), phrase("Débris de véhicule : choc léger"), _numbered("vehicles/v8/vehicle_impact_medium", 1, 4)),
    _Group(phrase("Véhicules"), phrase("Débris de véhicule : choc violent"), _numbered("vehicles/v8/vehicle_impact_heavy", 1, 4)),
    _Group(_OTHER, phrase("Goutte de sang"), _numbered("ambient/water/drip", 1, 4)),
    _Group(_OTHER, phrase("Graffiti : bombe de peinture"), ("player/sprayer",)),
    _Group(_OTHER, phrase("Notification"), ("buttons/lightswitch2",)),
    _Group(_OTHER, phrase("Porte : ouverture"), ("doors/default_move",)),
    _Group(_OTHER, phrase("Porte : verrouillée"), ("doors/latchlocked2",)),
)

_SPOTS = {f"sound/{file}.wav": (group, number) for group in _GROUPS for number, file in enumerate(group.files, 1)}
PATHS = frozenset(_SPOTS)
TITLES, PLACES = frozenset(group.title for group in _GROUPS), frozenset(group.place for group in _GROUPS)

# Sons dont le jeu joue un canal de près et l'autre de loin (marqués « ^ » dans ses scripts) : les deux doivent contenir la même chose.
NEAR_AND_FAR = frozenset(path for path in PATHS if path.startswith(("sound/weapons/explode", "sound/weapons/underwater", "sound/phx/"))) | {
    f"sound/weapons/firearms/exp_frag/frag_{name}.wav" for name in ("explode1", "explode2", "explode3", "debris1", "debris2")
}


def described(path: str) -> tuple[str, str] | None:
    """(titre, rubrique) d'un de ces sons."""
    if path not in _SPOTS:
        return None
    group, number = _SPOTS[path]
    return f"{tr(group.title)} {number}" if len(group.files) > 1 else tr(group.title), tr(group.place)


def drawn_with(path: str) -> str:
    """Même clé pour les sons entre lesquels le jeu tire au hasard ; « » si celui-ci est seul, ou inconnu."""
    group, _number = _SPOTS.get(path, (None, 0))
    return f"sound/{group.files[0]}|hasard" if group is not None and len(group.files) > 1 else ""
