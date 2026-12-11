#!/usr/bin/env python3
"""Mystery Box weapon union (Base Zombies ADR-0012): what each Stock Map imports and what ships.

Pure data plus pure helpers, stdlib only. ``scripts/build_mod.py`` stages these assets into
``mod.csv``; ``scripts/build_audit.py`` checks every box weapon's references per map;
``maps\\_bz_box`` carries the same import table (``bz_box_import_rows``), and
``tests/test_bz_box.py`` keeps the two in step.

CLI (``plebdev-ultra``): print each import's missing references against the installed zones, and the
stock FX a built mod.ff carries::

    python3 scripts/box_weapons.py --report
    python3 scripts/box_weapons.py --mod-ff-fx dist/release/waw_gauntlet/mod.ff
"""

from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path

STOCK_MAPS = (
    "nazi_zombie_prototype",
    "nazi_zombie_asylum",
    "nazi_zombie_sumpf",
    "nazi_zombie_factory",
)

# (weapon, Gauntlet family code, stock _upgraded weapon registered with it or "") per map.
# A map imports one copy of each gun family it lacks (ADR-0012 decision 1).
BOX_IMPORTS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "nazi_zombie_prototype": (
        ("zombie_type99_rifle", "t9", ""),
        ("zombie_type100_smg", "t1", ""),
        ("zombie_ppsh", "pp", ""),
        ("bar_bipod", "bb", ""),
        ("tesla_gun", "tg", ""),
    ),
    "nazi_zombie_asylum": (
        ("zombie_type99_rifle", "t9", ""),
        ("zombie_type100_smg", "t1", ""),
        ("kar98k_scoped_zombie", "ks", ""),
        ("tesla_gun", "tg", ""),
    ),
    "nazi_zombie_sumpf": (
        ("kar98k", "k9", ""),
        ("springfield", "sp", ""),
        ("kar98k_scoped_zombie", "ks", ""),
        ("bar_bipod", "bb", ""),
    ),
    "nazi_zombie_factory": (
        ("springfield", "sp", ""),
        ("kar98k_scoped_zombie", "ks", "kar98k_scoped_zombie_upgraded"),
        ("zombie_type99_rifle", "t9", "zombie_type99_rifle_upgraded"),
        ("zombie_doublebarrel_sawed", "ds", "zombie_doublebarrel_sawed_upgraded"),
        ("bar_bipod", "bb", ""),
    ),
}

# Weight groups (ADR-0012 decision 4, amended by #308; starting tuning). A gun weighs its group's weight.
# Every name a Stock Map gives a gun is listed under exactly one group. Mirrors maps\_bz_box
# (bz_box_group_automatic, _special and _wonder, and bz_box_weight; the marksman group is the fallback).
WEIGHT_GROUPS: dict[str, tuple[int, tuple[str, ...]]] = {
    # SMGs, assault rifles, LMGs, shotguns, pistols.
    "automatic": (6, (
        "sw_357", "zombie_sw_357",
        "thompson", "zombie_thompson",
        "mp40", "zombie_mp40",
        "ppsh", "zombie_ppsh", "zombie_type100_smg",
        "stg44", "zombie_stg44", "fg42_bipod", "zombie_fg42",
        "bar", "zombie_bar", "bar_bipod", "mg42_bipod", "zombie_mg42", "30cal_bipod", "zombie_30cal",
        "shotgun", "zombie_shotgun", "doublebarrel", "zombie_doublebarrel",
        "doublebarrel_sawed_grip", "zombie_doublebarrel_sawed",
    )),
    # Carbines, bolt-actions, snipers. Also the guns the issue does not name (M1 Garand and its launcher
    # variant, Gewehr 43, Panzerschreck, Flamethrower, Cymbal Monkey): they keep the old weight of 3.
    "marksman": (3, (
        "m1carbine", "zombie_m1carbine", "kar98k", "zombie_kar98k", "springfield", "zombie_type99_rifle",
        "kar98k_scoped_zombie", "ptrs41_zombie",
        "m1garand", "zombie_m1garand", "m1garand_gl", "m1garand_gl_zombie",
        "gewehr43", "zombie_gewehr43",
        "panzerschrek", "panzerschrek_zombie", "m2_flamethrower_zombie", "zombie_cymbal_monkey",
    )),
    # The Wonder Weapons that are also the special primaries.
    "special": (2, ("bz_acid_sprayer", "bz_multi_crossbow")),
    # Ray Gun, Wunderwaffe, Cryo Cannon.
    "wonder": (1, ("ray_gun", "tesla_gun", "bz_cryo_cannon")),
}
# A gun in no group weighs this, as the marksman group does (maps\_bz_box::bz_box_weight's fallback).
UNLISTED_WEIGHT = 3
# Squad-wide holders allowed at once (decision 5). 0 = never from the box.
BOX_LIMITS = {"tesla_gun": 1, "m2_flamethrower_zombie": 1, "zombie_colt": 0}
# The special primaries the box offers when the Elements gate is open. The Blade Boomerang is a
# melee wall buy (workstream A) and never a box gun.
BOX_SPECIAL_PRIMARIES = ("bz_acid_sprayer", "bz_cryo_cannon", "bz_multi_crossbow")
# Never box guns in Enhanced Mode, whatever the stock list says.
BOX_NEVER = ("zombie_colt", "mine_bouncing_betty", "bz_blade_boomerang")

# Maps whose own scripts run the Wunderwaffe chain; elsewhere maps\_bz_box runs the port.
NATIVE_TESLA_MAPS = ("nazi_zombie_sumpf", "nazi_zombie_factory")

# The assets the imports need that some map lacks, measured with --report against the stock 1.7
# zones (ADR-0012 "What each import needs"). Every one is a stock asset in the Mod Tools raw/.
BOX_XMODELS: tuple[str, ...] = (
    "mounted_usa_bar_bipod_lmg",
    "viewmodel_ger_kar98_scoped_rifle",
    "viewmodel_rus_ppsh_smg",
    "viewmodel_usa_bar_bipod_lmg",
    "viewmodel_usa_springfield_rifle",
    "viewmodel_usa_tesla_gun",
    "viewmodel_zombie_db_shotgun_sawed",
    "viewmodel_zombie_db_shotgun_sawed_up",
    "viewmodel_zombie_kar98_scoped_rifle_up",
    "viewmodel_zombie_type100_smg",
    "viewmodel_zombie_type99_rifle",
    "viewmodel_zombie_type99_rifle_up",
    "weapon_ger_kar98_scoped_rifle",
    "weapon_rus_ppsh_smg",
    "weapon_usa_bar_bipod_lmg",
    "weapon_usa_springfield_rifle",
    "weapon_usa_tesla",
    "weapon_zombie_db_shotgun_sawed",
    "weapon_zombie_db_shotgun_sawed_up",
    "weapon_zombie_kar98_scoped_rifle_up",
    "weapon_zombie_type100_smg",
    "weapon_zombie_type99_rifle",
    "weapon_zombie_type99_rifle_up",
)

BOX_XANIMS: tuple[str, ...] = (
    "viewmodel_bar_breakdown",
    "viewmodel_bar_deploy",
    "viewmodel_double_barrel_shotgun_pullout_fast",
    "viewmodel_double_barrel_shotgun_putaway_fast",
    *(
        f"viewmodel_kar98scoped_{a}"
        for a in (
            "ads_down", "ads_up", "fire", "first_raise", "idle", "pullout", "putaway", "rechamber",
            "reload_end", "reload_loop", "reload_start",
        )
    ),
    *(
        f"viewmodel_ppsh_{a}"
        for a in (
            "ads_down", "ads_up", "fire", "idle", "idle_empty", "lastshot", "pullout", "pullout_empty",
            "pullout_fast", "putaway", "putaway_empty", "putaway_fast", "reload", "reload_notempty", "switch",
        )
    ),
    *(
        f"viewmodel_springfield_{a}"
        for a in (
            "ads_down", "ads_up", "fire", "idle", "pullout", "pullout_fast", "putaway", "putaway_fast",
            "rechamber", "reload",
        )
    ),
    *(
        f"viewmodel_tesla_{a}"
        for a in (
            "ads_down", "ads_fire", "ads_up", "fire", "first_raise", "idle", "pullout", "pullout_fast",
            "putaway", "putaway_fast", "reload",
        )
    ),
    *(
        f"viewmodel_type100_smg_{a}"
        for a in (
            "ads_down", "ads_up", "fire", "idle", "idle_empty", "last_shot", "pullout", "pullout_empty",
            "pullout_fast", "putaway", "putaway_empty", "putaway_fast", "reload", "reload_empty",
        )
    ),
    *(
        f"viewmodel_type99_rifle_{a}"
        for a in (
            "ads_down", "ads_rechamber", "ads_up", "fire", "fire_ads", "idle", "lastshot", "pullout",
            "pullout_fast", "putaway", "putaway_fast", "rechamber", "reload",
        )
    ),
)

BOX_MATERIALS: tuple[str, ...] = (
    "ammo_counter_tesla",
    "hud_icon_ppsh",
    "hud_icon_springfield",
    "hud_icon_type_100_smg",
    "hud_icon_type_99_rifle",
)

# HUD materials CoDWaW.exe names itself for a weapon in hand. No weapon file names them, so linking a weapon never
# pulls one in (#286). The engine registers all six by name at map start, with its other HUD media (the strings
# sit together in the executable), and prints "Could not load material" for one no loaded zone carries. The ammo
# counter draws a clip-type counter (by the weapon's ammoCounterClip) and, for the Wunderwaffe, ammo_counter_tesla:
# the executable's ammo-counter code holds "tesla_gun" beside its ammoCounterClip errors. Stock Nacht and Verruckt
# carry no ammo_counter_tesla (their stock console prints that line in every mode), so mod.ff carries it for the
# imported Wunderwaffe (BOX_MATERIALS). Its one image streams from the retail main/iw_24.iwd.
ENGINE_CLIP_COUNTER_MATERIALS: tuple[str, ...] = (
    "ammo_counter_beltbullet",
    "ammo_counter_bullet",
    "ammo_counter_riflebullet",
    "ammo_counter_rocket",
    "ammo_counter_shotgunshell",
)
ENGINE_TESLA_COUNTER_WEAPON = "tesla_gun"
ENGINE_TESLA_COUNTER_MATERIAL = "ammo_counter_tesla"

# #310: only the native tesla effects are allowed in mod.ff. Each costs a slot on all
# four maps, even a duplicate on the native maps (ADR-0012). The shock's ground sub-effect
# is linked transitively; it is deliberately included in the post-link allowlist.
BOX_CHAIN_FX: tuple[str, ...] = (
    "maps/zombie/fx_zombie_tesla_bolt_secondary",
    "maps/zombie/fx_zombie_tesla_shock",
    "maps/zombie/fx_zombie_tesla_shock_secondary",
)
BOX_TESLA_WEAPON_FX: tuple[str, ...] = (
    "maps/zombie/fx_zombie_tesla_electric_bolt",
    "weapon/muzzleflashes/fx_tesla_view",
    "weapon/muzzleflashes/fx_tesla_world",
)
BOX_STOCK_FX: tuple[str, ...] = (
    *BOX_CHAIN_FX,
    *BOX_TESLA_WEAPON_FX,
    "maps/zombie/fx_zombie_tesla_shock_ground",
)
# The stock FX the imports' own weapon files name, cleared from the linked copies on every map. The
# map's own zone loads after mod.ff and keeps its own copy (with FX) of a gun it already has.
BOX_CLEARED_WEAPON_FX: tuple[str, ...] = (
    "weapon/muzzleflashes/fx_kar98k",
    "weapon/muzzleflashes/fx_kar98k_view",
    "weapon/muzzleflashes/fx_muz_ppsh_view",
    "weapon/muzzleflashes/fx_muz_ppsh_world",
    "weapon/muzzleflashes/fx_type99_rifle",
    "weapon/muzzleflashes/fx_type99_rifle_view",
    "weapon/muzzleflashes/rifle_flash_view",
    "weapon/muzzleflashes/rifleflash",
    "weapon/muzzleflashes/shotgunflash",
    "weapon/muzzleflashes/shotgunflash_ug",
    "weapon/muzzleflashes/standardflashview",
    "weapon/muzzleflashes/standardflashworld",
    "weapon/muzzleflashes/standardflashworld_ug",
    "weapon/shellejects/fx_ppsh",
    "weapon/shellejects/fx_ppsh_view",
    "weapon/shellejects/pistol",
    "weapon/shellejects/pistol_view",
    "weapon/shellejects/rifle",
    "weapon/shellejects/rifle_view",
    "weapon/shellejects/shotgun",
    "weapon/shellejects/shotgun_view",
)

# The Wunderwaffe's own aliases (fire and its secondary flux aliases, projectile and the impact's secondary
# flux aliases, reload notetracks) for Nacht and Verruckt, copied row for row from the stock alias files into
# soundaliases/bz_box_weapons.csv as STREAMED sounds (all but BOX_LOADED_SOUND_ALIASES): their wavs ship in
# waw_gauntlet.iwd under sound/, cut to their RIFF length (#281).
# build_sound_alias_csv() refuses a staged row whose secondary or chain alias is not staged too (#281: the
# impact's wpn_tesla_proj_flux_left was missing on Nacht and Verruckt: "unable to find secondary alias").
# A loaded sound would take a slot in the 1600 'loaded_sound' pool, and Verruckt and Der Riese have
# fewer than 16 left (the clean-prefix smoke overflowed with these 16 loaded).
BOX_SOUND_ALIASES: tuple[str, ...] = (
    "tesla_clip_in",
    "tesla_foley",
    "tesla_handle_pullback",
    "tesla_handle_release",
    "tesla_switch_flip_off",
    "tesla_switch_flip_on",
    "tesla_to_idle",
    "wpn_tesla_fire_npc",
    "wpn_tesla_fire_npc_last",
    "wpn_tesla_fire_plr",
    "wpn_tesla_fire_plr_last",
    "wpn_tesla_fire_rear",
    "wpn_tesla_flux_left",
    "wpn_tesla_flux_right",
    "wpn_tesla_proj_flux_left",
    "wpn_tesla_proj_flux_right",
    "wpn_tesla_proj_impact",
    "wpn_tesla_proj_loop",
)
# The three whose only stock wav is WMA (an XWMA file): the engine never streams one (the retail iwds stream
# 16,000+ MS-ADPCM and PCM wavs and no XWMA: all 90 XWMA files there are loaded or unreferenced), and the stock
# zones load these three. So they stay LOADED (the stock row's empty type), as in Shi No Numa's and Der Riese's
# zones, and the linker puts them in mod.ff: 3 'loaded_sound' slots on every map. Counted per map, the stock zones
# load 1,261 (Nacht), 1,587 (Verruckt), 1,469 (Shi No Numa) and 1,585 (Der Riese) of the 1600, which fits the
# smoke that overflowed Verruckt and Der Riese with 16 more; 3 more leave 10 and 12 (#281).
BOX_LOADED_SOUND_ALIASES: tuple[str, ...] = (
    "wpn_tesla_fire_npc_last",
    "wpn_tesla_proj_flux_left",
    "wpn_tesla_proj_flux_right",
)
# Alias columns that name another alias the engine plays with (or after) a row.
BOX_SOUND_LINK_COLUMNS = ("secondaryaliasname", "chainaliasname")
BOX_SOUND_SOURCES = ("dlc_share.csv", "dlc2_share.csv", "weapons.csv")
BOX_SOUND_ALIAS_FILE = "bz_box_weapons"
# The loadspec every staged row gets, so the linker keeps it for any zone (mod.csv: sound,<file>,,all_sp).
BOX_SOUND_LOADSPEC = "all_sp"
BOX_SOUND_TYPE = "streamed"


# --------------------------------------------------------------------------------------
# Monkey Bombs on every Stock Map (#398, Base Zombies ADR-0012 "Monkey Bombs on every map")
# --------------------------------------------------------------------------------------

# Der Riese's Cymbal Monkey, ported to the maps that lack it. Equipment, not a box gun: precached and
# registered (not in the box) in Enhanced Mode and Zombie Gauntlet, so Gauntlet carryover hands it out
# there instead of parking it. Der Riese keeps its own copy and its own stock scripts.
MONKEY_WEAPON = "zombie_cymbal_monkey"
MONKEY_PORT_MAPS: tuple[str, ...] = ("nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf")
# Measured against the stock 1.7 zones (the three maps lack every one; Der Riese loads them all).
MONKEY_XMODELS: tuple[str, ...] = ("viewmodel_zombie_cymbal_monkey", "weapon_zombie_monkey_bomb")
MONKEY_XANIMS: tuple[str, ...] = (
    "o_monkey_bomb",  # the cymbal clap, played on the landed model through the zombie_cymbal_monkey animtree
    "viewmodel_zombie_monkeybomb_idle",
    "viewmodel_zombie_monkeybomb_pullpin",
    "viewmodel_zombie_monkeybomb_throw",
)
MONKEY_MATERIALS: tuple[str, ...] = ("hud_icon_monkey",)
MONKEY_ANIMTREE = "animtrees/zombie_cymbal_monkey.atr"
# The tree exactly as Der Riese's nazi_zombie_factory_patch.ff carries it (a 13-byte rawfile).
MONKEY_ANIMTREE_TEXT = "o_monkey_bomb"
# The landed monkey's glow (stock level._effect["monkey_glow"], maps/zombie/fx_zombie_monkey_light) is NOT
# shipped: like every FX mod.ff carries, it would take a slot in all four maps' 400-FX pools, Der Riese's
# included, and Der Riese overflowed with it live ("Exceeded limit of 400 'fx' assets", 2026-12-11): its stock
# zones load exactly 393 and the seven tesla FX fill it to 400. No native FX on the three port maps looks like
# it, so the port runs without the glow there (ADR-0012 "December 11 amendment"). Zero FX added.
MONKEY_FX: tuple[str, ...] = ()
# The weapon file's projExplosionEffect (weapon/satchel/fx_explosion_satchel_generic) is on Der Riese only, so
# the linked copy is zero-FX like the box imports; with the field empty the grenade-type explosion draws
# from the impact table, the frag grenade's native grenadeexp_* effects, on every map.
MONKEY_SOUND_ALIAS_FILE = "bz_monkey"
# The aliases the three maps lack: the weapon file's sounds and notetracks, the bounce sound's surface
# variants (bounceSound "monkey_land" plays "monkey_land_<surface>"), the throw watcher's song, explosion
# vox and zombie groans, and the secondaries those rows name (monkey_raise_plr_vox, monkey_throw_vox).
MONKEY_SOUND_ALIASES: tuple[str, ...] = (
    "monk_cymb_1", "monk_cymb_2", "monk_cymb_3", "monk_cymb_4", "monk_cymb_5",
    "monk_push_fez", "monk_turn_key",
    "monkey_explo_vox",
    *(
        f"monkey_land_{surface}"
        for surface in (
            "asphalt", "bark", "brick", "carpet", "ceramic", "cloth", "concrete", "cushion", "default", "dirt",
            "foliage", "fruit", "glass", "grass", "gravel", "ice", "metal", "mud", "paintedmetal", "paper",
            "plaster", "plastic", "rock", "rubber", "sand", "snow", "water", "wood",
        )
    ),
    "monkey_land_vox",
    "monkey_raise", "monkey_raise_plr", "monkey_raise_plr_vox", "monkey_raise_vox_plr",
    "monkey_song",
    "monkey_throw", "monkey_throw_vox",
    "zombie_groan_monkey",
)
# The song's three wavs are WMA (XWMA), which the engine never streams (#281), so it stays LOADED: three
# 'loaded_sound' slots on every map, Der Riese's included. Everything else streams from waw_gauntlet.iwd.
MONKEY_LOADED_SOUND_ALIASES: tuple[str, ...] = ("monkey_song",)
# Variant rows dropped because their only wav is WMA: the alias keeps its other variants, and no loaded slot
# is spent on a variant. build_mod refuses a streamed row whose wav is still XWMA.
MONKEY_DROPPED_SOUND_FILES: tuple[str, ...] = (
    "sfx/levels/zombie/new_zombie_vox/ambient/ambient_03.wav",
    "sfx/levels/zombie/new_zombie_vox/ambient/ambient_04.wav",
    "voiceovers/zombie/monkey/groan/groan_02.wav",
    "voiceovers/zombie/monkey/groan/groan_05.wav",
    "voiceovers/zombie/monkey/raise_vox/raise_vox_10.wav",
)
# Secondaries the staged rows name that every Stock Map's own zones carry (character foley).
MONKEY_NATIVE_LINKED_ALIASES: tuple[str, ...] = ("gear_player",)
# Names the weapon file gives that the throw never plays, so no map needs them: the detonator sounds (the
# monkey has no detonator; the Mod Tools have no satchel_detonator.wav) and a notetrack no monkey xanim fires.
MONKEY_UNPLAYED_SOUNDS: tuple[str, ...] = ("satchel_click", "satchel_click_plr", "satchel_detonate_plr")


def equipment_imports(map_name: str) -> list[str]:
    """Equipment a map imports (#398): precached and registered there, never offered by the box."""
    return [MONKEY_WEAPON] if map_name in MONKEY_PORT_MAPS else []


def monkey_mod_csv_lines() -> list[str]:
    """mod.csv entries the Monkey Bomb port adds (#398)."""
    lines = [f"xmodel,{x}" for x in MONKEY_XMODELS]
    lines += [f"xanim,{x}" for x in MONKEY_XANIMS]
    lines += [f"material,{x}" for x in MONKEY_MATERIALS]
    lines += [f"fx,{x}" for x in MONKEY_FX]
    lines.append(f"rawfile,{MONKEY_ANIMTREE}")
    lines.append(f"sound,{MONKEY_SOUND_ALIAS_FILE},,{BOX_SOUND_LOADSPEC}")
    return lines


def build_monkey_sound_alias_csv(alias_files: dict[str, str]) -> str:
    """The staged bz_monkey alias file (#398), built like the box's from the same stock alias files."""
    return build_sound_alias_csv(
        alias_files,
        aliases=MONKEY_SOUND_ALIASES,
        loaded=MONKEY_LOADED_SOUND_ALIASES,
        dropped_files=MONKEY_DROPPED_SOUND_FILES,
        native_links=MONKEY_NATIVE_LINKED_ALIASES,
    )


def import_weapons(map_name: str) -> list[str]:
    """Every weapon a map precaches for the box union (imports and their registered PaP guns)."""
    out: list[str] = []
    for weapon, _code, upgraded in BOX_IMPORTS.get(map_name, ()):
        out.append(weapon)
        if upgraded:
            out.append(upgraded)
    return out


def all_import_weapons() -> list[str]:
    seen: list[str] = []
    for map_name in STOCK_MAPS:
        for weapon in import_weapons(map_name):
            if weapon not in seen:
                seen.append(weapon)
    return seen


# Imports whose weapon asset the importing map's own zones already carry: precached, never linked.
# (Shi No Numa precaches kar98k from its own zone; measured in the clean-prefix smoke.)
BOX_IN_ZONE = ("kar98k",)
# Imports the linker reads from the retail main/iw_*.iwd, where the raw/ overlay cannot reach them; their
# zero-FX copies go into a temporary override .iwd in the mod folder for the link (build_mod.run_linker).
# The BAR bipod's mounted weapdefs (standMountedWeapdef / crouch / prone): a map without them refuses to
# load the gun ("could not find standingWeapdef 'bar_bipod_stand'"), so they are linked with it.
BOX_MOUNT_VARIANTS = {"bar_bipod": ("bar_bipod_stand", "bar_bipod_crouch", "bar_bipod_prone")}
BOX_RETAIL_WEAPONS = (
    "springfield",
    "bar_bipod",
    "bar_bipod_stand",
    "bar_bipod_crouch",
    "bar_bipod_prone",
    "kar98k_scoped_zombie",
)


# Link-only staging (relative to the staged mod folder): the zero-FX copies the linker reads through the
# raw/ overlay and the main/ override .iwd. Never packed: waw_gauntlet.iwd keeps the ADR-0005 weapons/sp
# files (3x maxAmmo, stock FX) that the maps' own copies are loaded from.
BOX_LINK_DIR = ".bz_box_link"


def linked_weapons() -> list[str]:
    """The weapons linked into mod.ff as zero-FX copies: the imports, their mounted weapdefs, and the
    Monkey Bomb (#398)."""
    out: list[str] = []
    for weapon in (*all_import_weapons(), MONKEY_WEAPON):
        if weapon in BOX_IN_ZONE:
            continue
        for name in (weapon, *BOX_MOUNT_VARIANTS.get(weapon, ())):
            if name not in out:
                out.append(name)
    return out


def box_group(weapon: str) -> str | None:
    """The weight group a box gun belongs to, or None when it is in none (it weighs UNLISTED_WEIGHT)."""
    for name, (_weight, members) in WEIGHT_GROUPS.items():
        if weapon in members:
            return name
    return None


def box_weight(weapon: str) -> int:
    group = box_group(weapon)
    return WEIGHT_GROUPS[group][0] if group else UNLISTED_WEIGHT


def box_pick(candidates: list[str], roll: int, weights: list[int] | None = None) -> str:
    """maps\\_bz_box::bz_box_pick_weighted: walk the candidates by weight. roll is in [0, total weight).

    weights, when given, are box_weight() of each candidate in order (a simulation precomputes them)."""
    if weights is None:
        weights = [box_weight(w) for w in candidates]
    for weapon, weight in zip(candidates, weights):
        roll -= weight
        if roll < 0:
            return weapon
    return candidates[-1]


def box_odds(candidates: list[str]) -> dict[str, float]:
    """Chance of each candidate on one pull, by weight (no gun held, no limit reached)."""
    total = sum(box_weight(w) for w in candidates)
    return {w: box_weight(w) / total for w in candidates} if total else {}


def mod_csv_lines() -> list[str]:
    """mod.csv entries the union adds (weapon, xmodel, xanim, material, sound and approved tesla FX), and the
    Monkey Bomb port's (#398)."""
    lines = [f"weapon,sp/{w}" for w in linked_weapons()]
    lines += [f"xmodel,{x}" for x in BOX_XMODELS]
    lines += [f"xanim,{x}" for x in BOX_XANIMS]
    lines += [f"material,{x}" for x in BOX_MATERIALS]
    lines += [f"fx,{x}" for x in BOX_STOCK_FX]
    lines.append(f"sound,{BOX_SOUND_ALIAS_FILE},,{BOX_SOUND_LOADSPEC}")
    return lines + monkey_mod_csv_lines()


def build_sound_alias_csv(
    alias_files: dict[str, str],
    *,
    aliases: tuple[str, ...] = BOX_SOUND_ALIASES,
    loaded: tuple[str, ...] = BOX_LOADED_SOUND_ALIASES,
    dropped_files: tuple[str, ...] = (),
    native_links: tuple[str, ...] = (),
) -> str:
    """The staged alias file: the header and each wanted alias's stock rows, loadspec forced to all_sp.

    ``alias_files`` maps an alias file name (``dlc_share.csv``) to its text, in priority order. An alias's
    rows come from the first file that has it, so two files never both add it. A row whose file is in
    ``dropped_files`` (lower case, forward slashes) is left out; an alias must keep at least one row. A row
    may name a secondary or chain alias in ``native_links`` (every map's own zones carry it) without staging it.
    """
    dropped = {f.replace("\\", "/").lower() for f in dropped_files}
    header: list[str] | None = None
    rows: list[str] = []
    found: set[str] = set()
    for name in BOX_SOUND_SOURCES:
        text = alias_files.get(name)
        if text is None:
            continue
        lines = text.splitlines()
        if not lines:
            continue
        cols = [c.strip().lower() for c in lines[0].split(",")]
        if header is None:
            header = cols
        if "loadspec" not in cols or "name" not in cols:
            continue
        taken: set[str] = set()
        for line in lines[1:]:
            fields = line.split(",")
            alias = fields[0].strip().lower()
            if alias not in aliases or alias in found:
                continue
            fields += [""] * (len(cols) - len(fields))
            by_col = {col: fields[i] for i, col in enumerate(cols) if col}
            if by_col.get("file", "").strip().replace("\\", "/").lower() in dropped:
                continue
            by_col["loadspec"] = BOX_SOUND_LOADSPEC
            by_col["type"] = "" if alias in loaded else BOX_SOUND_TYPE
            # Stock files order their columns differently; write every row in the first file's order.
            rows.append(",".join(by_col.get(col, "") if col else "" for col in header))
            taken.add(alias)
        found |= taken
    missing = sorted(set(aliases) - found)
    if missing:
        raise ValueError(f"Box sound aliases missing from {', '.join(BOX_SOUND_SOURCES)}: {', '.join(missing)}")
    if header is None or "type" not in header:
        raise ValueError("Box sound alias header has no 'type' column for streamed rows")
    unstaged = sorted(
        f"{row.split(',')[0]} -> {link}"
        for row in rows
        for col in BOX_SOUND_LINK_COLUMNS
        if col in header
        for link in [(row.split(",") + [""] * len(header))[header.index(col)].strip().lower()]
        if link and link not in aliases and link not in native_links
    )
    if unstaged:
        raise ValueError(f"Box sound aliases name aliases that are not staged: {', '.join(unstaged)}")
    return "\r\n".join([",".join(header or []), *rows]) + "\r\n"


def sound_alias_files(alias_csv: str, *, streamed: bool = True) -> list[str]:
    """The wav paths (relative to sound/, forward slashes) the staged alias file streams (``streamed``, shipped in
    waw_gauntlet.iwd) or loads (``streamed=False``: the linker reads them from raw/ into mod.ff)."""
    lines = alias_csv.splitlines()
    cols = [c.strip().lower() for c in lines[0].split(",")]
    idx = cols.index("file")
    type_idx = cols.index("type") if "type" in cols else None
    out: list[str] = []
    for line in lines[1:]:
        fields = line.split(",")
        is_streamed = type_idx is not None and len(fields) > type_idx and fields[type_idx].strip().lower() == BOX_SOUND_TYPE
        if is_streamed != streamed:
            continue
        if len(fields) > idx and fields[idx].strip():
            path = fields[idx].strip().replace("\\", "/")
            if path not in out:
                out.append(path)
    return out


# --------------------------------------------------------------------------------------
# Weapon file references (shared with build_audit's per-map closure audit)
# --------------------------------------------------------------------------------------

ICON_FIELDS = {
    "hudicon", "killicon", "dpadicon", "ammocountericon", "reticlecenter", "reticleside",
    "overlaymaterial", "overlaymateriallowres", "adsoverlayshader", "adsoverlayshaderlowres", "modeicon",
}


def weapon_file_refs(text: str) -> dict[str, set[str]]:
    """xmodel, xanim, material and fx names a WaW weapon file references (sounds are separate)."""
    body = text.strip()
    if body.upper().startswith("WEAPONFILE"):
        body = body[len("WEAPONFILE"):]
    parts = body.strip("\\").split("\\")
    refs: dict[str, set[str]] = {"xmodel": set(), "xanim": set(), "material": set(), "fx": set()}
    for i in range(0, len(parts) - 1, 2):
        key, value = parts[i].lower(), parts[i + 1].strip()
        if not value:
            continue
        if key.endswith("model") or re.fullmatch(r"(gun|world)model\d+", key):
            refs["xmodel"].add(value.lower())
        elif key.endswith("anim"):
            refs["xanim"].add(value.lower())
        elif key.endswith("effect") or key.endswith("fx"):
            refs["fx"].add(value.replace("\\", "/").lower())
        elif key in ICON_FIELDS:
            refs["material"].add(value.lower())
    return refs


def _weapon_fields(text: str) -> list[tuple[str, str]]:
    body = text.strip()
    if body.upper().startswith("WEAPONFILE"):
        body = body[len("WEAPONFILE"):]
    parts = body.strip("\\").split("\\")
    return [(parts[i].lower(), parts[i + 1].strip()) for i in range(0, len(parts) - 1, 2)]


# The engine plays a bounce sound as "<alias>_<surface>"; "_default" stands for the set (#398: monkey_land).
BOUNCE_SOUND_FIELD = "bouncesound"


def weapon_file_sounds(text: str) -> set[str]:
    out: set[str] = set()
    for key, value in _weapon_fields(text):
        if value and "sound" in key and key != "notetracksoundmap":
            out.add(f"{value.lower()}_default" if key == BOUNCE_SOUND_FIELD else value.lower())
    return out


def weapon_runtime_sounds(text: str) -> set[str]:
    """Every alias a weapon plays by name at run time: its sound fields and its notetrackSoundMap aliases."""
    out = weapon_file_sounds(text)
    for key, value in _weapon_fields(text):
        if key == "notetracksoundmap":
            for line in value.splitlines():
                pair = line.split()
                if len(pair) == 2:
                    out.add(pair[1].lower())
    return out


def engine_materials(weapon: str, text: str) -> set[str]:
    """The HUD materials the engine names for ``weapon`` in hand, which its weapon file does not (#286)."""
    out: set[str] = set()
    clip = dict(_weapon_fields(text)).get("ammocounterclip", "").lower()
    if clip and clip != "none":
        out.update(ENGINE_CLIP_COUNTER_MATERIALS)
    if weapon.lower().startswith(ENGINE_TESLA_COUNTER_WEAPON):
        out.add(ENGINE_TESLA_COUNTER_MATERIAL)
    return out


def report(steam_game: Path, tools_root: Path, iwd: Path | None) -> dict:
    """Each import's references its map's stock zones lack (the ADR-0012 table)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import build_audit
    from zipfile import ZipFile

    texts: dict[str, str] = {}
    for p in sorted((steam_game / "main").glob("iw_*.iwd")):
        with ZipFile(p) as archive:
            for name in archive.namelist():
                norm = name.replace("\\", "/")
                if norm.startswith("weapons/sp/") and not norm.endswith("/"):
                    texts[norm[len("weapons/sp/"):].lower()] = archive.read(name).decode("latin1")
    raw = tools_root / "raw" / "weapons" / "sp"
    if raw.is_dir():
        for path in raw.iterdir():
            texts.setdefault(path.name.lower(), path.read_text(encoding="latin1"))
    if iwd is not None and iwd.is_file():
        with ZipFile(iwd) as archive:
            for name in archive.namelist():
                if name.startswith("weapons/sp/"):
                    texts[name[len("weapons/sp/"):].lower()] = archive.read(name).decode("latin1")
    zone_dir = steam_game / "zone" / "english"
    reader = build_audit.ZoneReader(zone_dir)
    out: dict = {}
    for map_name in STOCK_MAPS:
        tokens: set[bytes] = set()
        for zone in build_audit.stock_zone_names(map_name, zone_dir):
            tokens |= reader.tokens(zone)
        per: dict = {}
        for weapon in (*import_weapons(map_name), *equipment_imports(map_name)):
            refs = weapon_file_refs(texts[weapon])
            refs["engine_material"] = engine_materials(weapon, texts[weapon])
            refs["sound"] = weapon_runtime_sounds(texts[weapon])
            per[weapon] = {k: sorted(n for n in v if n.encode() not in tokens) for k, v in refs.items()}
        out[map_name] = per
    return out


FX_CAP = 400
LOADED_SOUND_CAP = 1600
FX_ASSET_TYPE = 26


def fastfile_fx_count(blob: bytes) -> int:
    """Count FX asset entries in a decompressed WaW 1.7 fastfile.

    The 36-byte zone header is followed by the script-string count/pointer and
    asset count/pointer, then the script-string pointer table and inline strings,
    then the asset type/pointer table. Fail closed on an unexpected layout.
    This counts every FX entry, not just names found in raw/fx (which could
    miss a custom sub-effect).
    """
    if len(blob) < 52 or struct.unpack_from("<I", blob)[0] != len(blob) - 36:
        raise ValueError("Unexpected WaW fastfile zone header")
    string_count, string_ptr, asset_count, asset_ptr = struct.unpack_from("<4I", blob, 36)
    if string_ptr != (0xffffffff if string_count else 0) or asset_ptr != (0xffffffff if asset_count else 0):
        raise ValueError("Unexpected WaW fastfile table pointers")
    cursor = 52 + 4 * string_count
    if cursor > len(blob):
        raise ValueError("Truncated WaW fastfile string table")
    for (pointer,) in struct.iter_unpack("<I", blob[52:cursor]):
        if pointer == 0xffffffff:
            cursor = blob.index(b"\x00", cursor) + 1
        elif pointer != 0:
            raise ValueError("Unexpected WaW fastfile script-string pointer")
    end = cursor + 8 * asset_count
    if end > len(blob):
        raise ValueError("Truncated WaW fastfile asset table")
    count = 0
    for kind, pointer in struct.iter_unpack("<II", blob[cursor:end]):
        if pointer != 0xffffffff:
            raise ValueError("Unexpected WaW fastfile asset pointer")
        count += kind == FX_ASSET_TYPE
    return count


def fastfile_loaded_sound_count(blob: bytes) -> int:
    """Inline loaded wav assets (not streamed alias rows or embedded music)."""
    return len(re.findall(rb"\.wav\x00RIFF....(?:WAVE|XWMA)", blob, re.S | re.I))


def stock_pool_counts(zone_dir: Path, raw_fx_root: Path) -> dict[str, dict]:
    """Reproducible stock zone counts; FX names union <= pool use <= sum of FX entries.

    Duplicate stock names do not always take a second slot. Both bounds are
    reported, rather than treating the union as exact runtime headroom.
    """
    import build_audit

    reader = build_audit.ZoneReader(zone_dir)
    stock_fx = {p.relative_to(raw_fx_root).with_suffix("").as_posix().lower().encode()
                for p in raw_fx_root.rglob("*.efx")}
    result = {}
    for map_name in STOCK_MAPS:
        zones = ["code_post_gfx.ff", "ui.ff", "localized_common.ff", "common.ff", "patch.ff",
                 f"{map_name}_load.ff", f"localized_{map_name}.ff", f"{map_name}_patch.ff", f"{map_name}.ff"]
        fx_names: set[bytes] = set()
        fx_entries = sounds = 0
        for zone in zones:
            if not (zone_dir / zone).is_file():
                continue
            blob = reader.blob(zone)
            fx_entries += fastfile_fx_count(blob)
            fx_names.update(reader.tokens(zone) & stock_fx)
            sounds += fastfile_loaded_sound_count(blob)
        result[map_name] = {"fx_unique_names": len(fx_names), "fx_entries": fx_entries,
                            "loaded_sound": sounds}
    return result


def fx_closure(names, fx_root: Path) -> list[str]:
    """names plus every FX their stock .efx files name, recursively (the linker links sub-effects too)."""
    seen: list[str] = []
    todo = [n.lower() for n in names]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.append(name)
        path = fx_root / f"{name}.efx"
        if path.is_file():
            for ref in re.findall(r'"([a-z0-9_]+/[a-z0-9_/]+)"', path.read_text(encoding="latin1").lower()):
                if (fx_root / f"{ref}.efx").is_file():
                    todo.append(ref)
    return sorted(seen)


def mod_ff_fx(mod_ff: Path, tools_root: Path) -> list[str]:
    """The stock FX names a built mod.ff carries (zone tokens that name a ``raw/fx/<name>.efx``).

    Any FX mod.ff carries takes a slot in each map's 400-FX pool, even one the map's own zones load
    (measured: Der Riese overflowed with 14 such FX). The build fails on any outside the explicit tesla allowlist.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import build_audit

    fx_root = tools_root / "raw" / "fx"
    stock_fx = {p.relative_to(fx_root).with_suffix("").as_posix().lower().encode() for p in fx_root.rglob("*.efx")}
    tokens = build_audit.ZoneReader(mod_ff.parent).tokens(mod_ff.name)
    return sorted(t.decode() for t in tokens & stock_fx)


def main(argv: list[str] | None = None) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import build_mod

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--report", action="store_true", help="Print each import's missing references per map.")
    parser.add_argument("--pool-counts", action="store_true", help="Count installed stock map FX and loaded sounds (FX bounds, not exact runtime counts).")
    parser.add_argument("--mod-ff-fx", type=Path, metavar="MOD_FF", help="Print the stock FX a built mod.ff carries.")
    parser.add_argument("--steam-game", type=Path, default=build_mod.DEFAULT_STEAM_GAME)
    parser.add_argument("--tools-root", type=Path, default=build_mod.DEFAULT_TOOLS_ROOT)
    parser.add_argument("--iwd", type=Path, default=build_mod.profile_dist_dir("test") / f"{build_mod.MOD_NAME}.iwd")
    args = parser.parse_args(argv)
    if not (args.report or args.mod_ff_fx or args.pool_counts):
        parser.error("nothing to do: pass --report, --pool-counts or --mod-ff-fx")
    if args.report:
        print(json.dumps(report(args.steam_game, args.tools_root, args.iwd), indent=1, sort_keys=True))
    if args.pool_counts:
        print(json.dumps(stock_pool_counts(args.tools_root / "zone/english", args.tools_root / "raw/fx"), indent=1))
    if args.mod_ff_fx:
        print(json.dumps(mod_ff_fx(args.mod_ff_fx, args.tools_root), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
