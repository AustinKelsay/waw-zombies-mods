"""Canonical Base Zombies & Gauntlet catalog for assisted live testing.

Pure data and pure helpers (stdlib only). Mirrors prices, IDs, UI buttons,
weapon families, and curated map coordinates from ``mod/maps/_bz_rules.gsc``,
``mod/maps/_bz_stations.gsc``, ``mod/maps/_bz_box.gsc``, and ``mod/ui/``.
"""
from __future__ import annotations

from dataclasses import dataclass

# ---------------------------------------------------------------------------
# Play Styles, Goals, and Tactical Capabilities
# ---------------------------------------------------------------------------

STYLES = ("careful", "aggressive", "melee", "crouch", "mobile", "grenadier")

GOALS = (
    # Existing Nacht/stage goals (100% backwards-compatible)
    "thompson", "carbine", "rifle", "center", "hold",
    # Expanded test-everything goals
    "box",          # Open HELP if needed, spin Mystery Box, take & fire box guns
    "perks",        # Shop any Standard, Tier 2, or Apex perk (or Roguelite machine)
    "class",        # Navigate to Class Altar and buy Medic/Titan/Assassin/Broker
    "pap",          # Navigate to Pack-a-Punch Station and buy PaP / Double PaP / Cluster
    "squad",        # Navigate to Squad Station: hire/upgrade Companions & Requisitions
    "melee_wall",   # Buy Bowie Knife, War Club, or Blade Boomerang from its wall buy
    "portal_wall",  # Buy Portal Grenade from its wall buy
    "shotgun",      # Buy Double-Barrel, Sawed-Off, or Trench Gun wall buy
    "bar",          # Buy upstairs BAR wall buy
    "frags",        # Buy upstairs Stielhandgranate wall buy
    "explore",      # Adaptive full-feature sweep across weapons, perks, box, stations & tactics
)

TACTICS = (
    "sprint",
    "slide",
    "crouch",
    "jump",
    "grenade",
    "tactical",
    "switch_weapon",
    "war_club_smash",
    "companion_order",
    "unstuck",
    "boon_pick",
)

# ---------------------------------------------------------------------------
# Weapon Family Classification (all stock + Box Union + Base Zombies + PaP)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WeaponProfile:
    family: str
    max_range: float
    burst_s: float = 0.0
    ads: bool = False
    ads_min_dist: float = 175.0
    fire_cd_ms: int = 160
    reload_at: int = 4
    headshot_z: int = 10
    splash_safe_dist: float = 0.0
    close_fire: bool = False


WEAPON_PROFILES: dict[str, WeaponProfile] = {
    "pistol": WeaponProfile("pistol", 500, 0.0, False, 999, 140, 2, 10, 0.0, False),
    "semi_rifle": WeaponProfile("semi_rifle", 850, 0.0, True, 175, 170, 4, 12, 0.0, True),
    "bolt_sniper": WeaponProfile("bolt_sniper", 950, 0.0, True, 120, 1200, 1, 10, 0.0, False),
    "automatic": WeaponProfile("automatic", 850, 0.24, False, 999, 120, 7, 12, 0.0, True),
    "shotgun": WeaponProfile("shotgun", 340, 0.0, False, 999, 380, 1, 8, 0.0, True),
    "flame_acid": WeaponProfile("flame_acid", 420, 0.38, False, 999, 160, 10, 4, 0.0, True),
    "wonder_beam": WeaponProfile("wonder_beam", 850, 0.0, False, 999, 280, 2, 6, 135.0, True),
    "launcher": WeaponProfile("launcher", 850, 0.0, False, 999, 650, 0, 4, 210.0, False),
}

_AUTOMATIC_BASES = frozenset({
    "thompson", "mp40", "ppsh", "type100_smg", "stg44", "fg42", "fg42_bipod",
    "bar", "bar_bipod", "mg42", "mg42_bipod", "30cal", "30cal_bipod",
})
_SEMI_RIFLE_BASES = frozenset({"m1carbine", "m1garand", "gewehr43"})
_BOLT_SNIPER_BASES = frozenset({
    "kar98k", "springfield", "type99_rifle", "kar98k_scoped", "ptrs41",
})
_SHOTGUN_BASES = frozenset({
    "shotgun", "doublebarrel", "doublebarrel_sawed", "doublebarrel_sawed_grip",
})
_PISTOL_BASES = frozenset({"colt", "sw_357", "357", "m1911"})
_FLAME_ACID_BASES = frozenset({"m2_flamethrower", "flamethrower", "bz_acid_sprayer"})
_WONDER_BEAM_BASES = frozenset({"ray_gun", "tesla_gun", "bz_cryo_cannon", "bz_multi_crossbow"})
_LAUNCHER_BASES = frozenset({"panzerschrek", "m1garand_gl"})
_SAFE_WONDER_NO_SPLASH = frozenset({"tesla_gun", "bz_cryo_cannon"})


def normalize_weapon_base(weapon: str) -> str:
    """Strip map/PaP suffixes and prefixes to obtain the canonical weapon base."""
    name = (weapon or "").strip().lower()
    if not name or name == "none":
        return "none"
    for suffix in ("_upgraded", "_pap2", "_pap1", "_zombie"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
    if name.startswith("zombie_"):
        name = name[len("zombie_"):]
    return name


def is_pap_weapon(weapon: str) -> bool:
    low = (weapon or "").strip().lower()
    return low.endswith(("_upgraded", "_pap1", "_pap2"))


def is_double_pap_weapon(weapon: str) -> bool:
    return (weapon or "").strip().lower().endswith("_pap2")


def classify_weapon(weapon: str) -> WeaponProfile:
    """Return the combat behavior profile for any stock, Box Union, mod, or PaP weapon."""
    base = normalize_weapon_base(weapon)
    if base in _AUTOMATIC_BASES:
        return WEAPON_PROFILES["automatic"]
    if base in _SEMI_RIFLE_BASES:
        return WEAPON_PROFILES["semi_rifle"]
    if base in _BOLT_SNIPER_BASES:
        if base == "ptrs41":
            return WeaponProfile("bolt_sniper", 950, 0.0, True, 140, 450, 1, 10, 0.0, False)
        return WEAPON_PROFILES["bolt_sniper"]
    if base in _SHOTGUN_BASES:
        return WEAPON_PROFILES["shotgun"]
    if base in _FLAME_ACID_BASES:
        return WEAPON_PROFILES["flame_acid"]
    if base in _WONDER_BEAM_BASES:
        if base in _SAFE_WONDER_NO_SPLASH:
            return WeaponProfile("wonder_beam", 780, 0.0, False, 999, 280, 1, 6, 0.0, True)
        return WEAPON_PROFILES["wonder_beam"]
    if base in _LAUNCHER_BASES:
        return WEAPON_PROFILES["launcher"]
    if base in _PISTOL_BASES:
        return WEAPON_PROFILES["pistol"]
    # Unknown custom or upgraded primary defaults to mid-range semi/auto safe profile.
    return WEAPON_PROFILES["semi_rifle"]


# ---------------------------------------------------------------------------
# Perks, Classes, Pack-a-Punch, Companions, Requisitions, and Wall Buys
# ---------------------------------------------------------------------------

STANDARD_PERK_COSTS: dict[str, int] = {
    "juggernog": 2500,
    "speed_cola": 3000,
    "double_tap": 2000,
    "quick_revive": 1500,
    "staminup": 2000,
    "mule_kick": 4000,
    "ap": 3000,
    "lightweight": 2500,
    "brawler": 2500,
}

PERK_T2_COSTS: dict[str, int] = {k: 2 * v for k, v in STANDARD_PERK_COSTS.items()}

APEX_PERK_COSTS: dict[str, int] = {
    "double_ammo": 10000,
    "lightweight_heavy": 10000,
    "second_chance": 10000,
    "blast_shield": 10000,
    "grenadier": 10000,
    "lucky": 10000,
}

# Engine specialty names emitted by GAUNTLET_EVENT|PERKS_RESTORED.
STOCK_SPECIALTY_TO_PERK: dict[str, str] = {
    "specialty_armorvest": "juggernog",
    "specialty_quickrevive": "quick_revive",
    "specialty_fastreload": "speed_cola",
    "specialty_rof": "double_tap",
}

CLASS_COSTS: dict[str, int] = {
    "medic": 7000,
    "titan": 7000,
    "assassin": 7000,
    "broker": 7000,
}

PAP_COSTS: dict[str, int] = {
    "single_pap": 5000,
    "double_pap": 5000,
    "pap_cluster": 5000,
}

PAP_BUTTONS: dict[str, str] = {
    "single_pap": "btn_pap_single",
    "double_pap": "btn_pap_double",
    "pap_cluster": "btn_pap_cluster",
}

COMPANION_COSTS: dict[str, int] = {
    "hire": 5000,
    "upgrade_1": 3000,
    "upgrade_2": 5000,
    "upgrade_3": 10000,
}

REQUISITION_COSTS: dict[str, int] = {
    "supply_drop": 4000,
    "adrenaline": 7500,
    "apex_insurance": 5000,
}
APEX_INSURANCE_RENEW_COST = 12000

SQUAD_ITEMS: tuple[str, ...] = (*COMPANION_COSTS, *REQUISITION_COSTS)

MELEE_WALL_COSTS: dict[str, int] = {
    "equip_bowie": 3000,
    "war_club": 5000,
    "blade_boomerang": 5000,
}

SPECIAL_WALL_COSTS: dict[str, int] = {
    **MELEE_WALL_COSTS,
    "portal_grenade": 5000,
    "pap_cluster": 5000,
}

STOCK_WALL_COSTS: dict[str, tuple[int, int]] = {
    # (gun_cost, ammo_cost)
    "kar98k": (200, 100),
    "m1carbine": (600, 300),
    "gewehr43": (600, 300),
    "thompson": (1500, 600),
    "doublebarrel": (1200, 600),
    "shotgun": (1500, 750),
    "doublebarrel_sawed_grip": (1200, 600),
    "bar": (1800, 900),
    "stielhandgranate": (250, 250),
}

MYSTERY_BOX_COST = 950
MYSTERY_BOX_DISCOUNT_COST = 475


@dataclass(frozen=True)
class StationItemSpec:
    station: str       # perks | class | arsenal | pap
    menu: str          # bz_station_<station>
    category: str      # perk | perk_t2 | apex | class | pap | companion | requisition
    item: str          # canonical GSC item_id
    button: str        # menu_rects.json button id
    cost: int
    prereq: str | None = None


def station_price(base: int, price_pct: int = 100) -> int:
    """Mirror ``maps\\_bz_rules::bz_station_price`` (supports Bargain Bin 75%)."""
    return int(base * price_pct // 100)


def parse_perk_token(token: str) -> tuple[str, str]:
    """Parse a perk token into ``(category, canonical_item)``.

    Accepts standard perk IDs (``"juggernog"``), Tier 2 forms (``"t2:juggernog"``
    or ``"juggernog_t2"``), and Apex perk IDs (``"second_chance"``).
    """
    low = (token or "").strip().lower()
    if low.startswith("t2:"):
        item = low[3:]
        if item in STANDARD_PERK_COSTS:
            return ("perk_t2", item)
    elif low.endswith("_t2"):
        item = low[:-3]
        if item in STANDARD_PERK_COSTS:
            return ("perk_t2", item)
    if low in STANDARD_PERK_COSTS:
        return ("perk", low)
    if low in APEX_PERK_COSTS:
        return ("apex", low)
    raise ValueError(f"unknown perk {token!r}")


def perk_item_spec(token: str, *, price_pct: int = 100) -> StationItemSpec:
    category, item = parse_perk_token(token)
    if category == "perk":
        return StationItemSpec(
            "perks", "bz_station_perks", "perk", item,
            f"btn_perk_{item}", station_price(STANDARD_PERK_COSTS[item], price_pct), None,
        )
    if category == "perk_t2":
        # Tier 2 doubles the already-quoted Tier 1 price (_bz_rules.gsc).
        t1 = station_price(STANDARD_PERK_COSTS[item], price_pct)
        return StationItemSpec(
            "perks", "bz_station_perks", "perk_t2", item,
            f"btn_t2_{item}", 2 * t1, item,
        )
    return StationItemSpec(
        "perks", "bz_station_perks", "apex", item,
        f"btn_apex_{item}", station_price(APEX_PERK_COSTS[item], price_pct), None,
    )


def class_item_spec(class_id: str, *, price_pct: int = 100) -> StationItemSpec:
    cid = (class_id or "").strip().lower()
    if cid not in CLASS_COSTS:
        raise ValueError(f"unknown class {class_id!r}")
    return StationItemSpec(
        "class", "bz_station_class", "class", cid,
        f"btn_class_{cid}", station_price(CLASS_COSTS[cid], price_pct), None,
    )


def pap_item_spec(pap_id: str, *, price_pct: int = 100) -> StationItemSpec:
    pid = (pap_id or "").strip().lower()
    if pid not in PAP_COSTS:
        raise ValueError(f"unknown pap item {pap_id!r}")
    return StationItemSpec(
        "pap", "bz_station_pap", "pap", pid,
        PAP_BUTTONS[pid], station_price(PAP_COSTS[pid], price_pct),
        "single_pap" if pid == "double_pap" else None,
    )


def squad_item_spec(item_id: str, *, price_pct: int = 100, insurance_renew: bool = False) -> StationItemSpec:
    sid = (item_id or "").strip().lower()
    if sid in COMPANION_COSTS:
        return StationItemSpec(
            "arsenal", "bz_station_arsenal", "companion", sid,
            f"btn_companion_{sid}", station_price(COMPANION_COSTS[sid], price_pct),
            None if sid == "hire" else "hire",
        )
    if sid in REQUISITION_COSTS:
        base = APEX_INSURANCE_RENEW_COST if (sid == "apex_insurance" and insurance_renew) else REQUISITION_COSTS[sid]
        return StationItemSpec(
            "arsenal", "bz_station_arsenal", "requisition", sid,
            f"btn_req_{sid}", station_price(base, price_pct), None,
        )
    raise ValueError(f"unknown squad item {item_id!r}")


ALL_PERK_TOKENS: tuple[str, ...] = (
    *STANDARD_PERK_COSTS,
    *(f"t2:{k}" for k in STANDARD_PERK_COSTS),
    *APEX_PERK_COSTS,
)

# ---------------------------------------------------------------------------
# Curated Map Coordinates (pinned to mod/maps/_bz_stations.gsc & stock entities)
# ---------------------------------------------------------------------------

MAP_STATIONS: dict[str, dict[str, tuple[float, float, float]]] = {
    "nazi_zombie_prototype": {
        "perks": (-188.0, 330.0, 24.0),
        "class": (148.0, 594.0, 153.0),
        "arsenal": (860.0, 993.0, 9.0),
        "pap": (478.0, 643.0, 152.0),
    },
    "nazi_zombie_asylum": {
        "perks": (1100.0, 466.0, 72.0),
        "class": (879.0, -142.0, 72.0),
        "arsenal": (681.0, 512.0, 72.0),
        "pap": (-353.0, -390.0, 234.0),
    },
    "nazi_zombie_sumpf": {
        "perks": (9924.0, 754.0, -520.0),
        "class": (10645.0, 884.0, -520.0),
        "arsenal": (10756.0, 407.0, -653.0),
        "pap": (7927.0, -1478.0, -672.0),
    },
    "nazi_zombie_factory": {
        "perks": (-293.0, -140.0, 20.0),
        "class": (365.0, 455.0, 70.0),
        "arsenal": (-1100.0, -625.0, 75.0),
    },
    "kinodertoten": {
        "perks": (110.0, 320.0, 4096.0),
        "class": (-110.0, 320.0, 4096.0),
        "arsenal": (160.0, 22.0, 4096.0),
        "pap": (-160.0, 22.0, 4096.0),
    },
}

MAP_WALLBUYS: dict[str, dict[str, tuple[float, float, float]]] = {
    "nazi_zombie_prototype": {
        "equip_bowie": (-171.0, -20.0, 8.0),
        "war_club": (300.0, 452.0, 9.0),
        "blade_boomerang": (-189.0, 828.0, 152.0),
        "portal_grenade": (520.0, 974.0, 9.0),
        # Stock Nacht wall buys + Mystery Box
        "kar98k": (-206.0, 242.0, 60.0),
        "m1carbine": (-94.0, -412.0, 59.0),
        "thompson": (943.0, 1008.0, 60.0),
        "doublebarrel": (1035.0, 771.0, 59.0),
        "shotgun": (736.0, 1008.0, 219.0),
        "doublebarrel_sawed_grip": (213.0, 463.0, 196.0),
        "bar": (-224.0, 1045.0, 196.0),
        "stielhandgranate": (-134.0, -119.0, 199.0),
        "mystery_box": (-118.0, 694.0, 38.0),
    },
    "nazi_zombie_asylum": {
        "equip_bowie": (813.0, -451.0, 72.0),
        "war_club": (798.0, 935.0, 76.0),
        "blade_boomerang": (-646.0, 1203.0, 234.0),
        "portal_grenade": (-439.0, -965.0, 234.0),
    },
    "nazi_zombie_sumpf": {
        "equip_bowie": (9981.0, 1080.0, -652.0),
        "war_club": (8887.0, 3228.0, -699.0),
        "blade_boomerang": (11048.0, 3302.0, -661.0),
        "portal_grenade": (12270.0, -1575.0, -638.0),
    },
    "nazi_zombie_factory": {
        "war_club": (1211.0, -424.0, 72.0),
        "blade_boomerang": (-1239.0, -59.0, 207.0),
        "portal_grenade": (597.0, -2032.0, 96.0),
        "pap_cluster": (-209.0, 504.0, 6.0),
        "gewehr43": (61.0, 521.0, 65.0),
        "kar98k": (-104.0, -531.0, 77.0),
    },
}

# Nacht doors/debris: key matches GAUNTLET_EVENT|WORLD_STATE_CAPTURE key="<x>/<y>".
NACHT_BARRIERS: dict[str, tuple[str, str, tuple[float, float, float], int]] = {
    "help_door": ("zombie_door", "178/574", (177.0, 607.0, 51.0), 1000),
    "spawn_stairs": ("zombie_debris", "167/42", (167.0, 42.0, 144.0), 1000),
    "help_stairs": ("zombie_debris", "5/1060", (5.0, 1060.0, 132.0), 1000),
}

# Solo menu click coordinates at 1280x720 (measured from live 1280x720 captures).
SOLO_MODE_ROWS: dict[str, tuple[int, int]] = {
    "gauntlet": (164, 274),
    "enhanced": (164, 310),
    "roguelite": (164, 346),
}

SOLO_MAP_ROWS: dict[str, tuple[int, int]] = {
    "nacht": (235, 232),
    "verruckt": (235, 294),
    "sumpf": (235, 354),
    "factory": (235, 414),
}

MAP_NAME_BY_KEY: dict[str, str] = {
    "nacht": "nazi_zombie_prototype",
    "verruckt": "nazi_zombie_asylum",
    "sumpf": "nazi_zombie_sumpf",
    "factory": "nazi_zombie_factory",
}
