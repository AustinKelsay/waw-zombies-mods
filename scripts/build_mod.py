#!/usr/bin/env python3
"""Build and deploy the unified waw_gauntlet fastfile (mod.ff) via Treyarch's linker."""

from __future__ import annotations

import argparse
import base64
from contextlib import ExitStack, contextmanager, nullcontext
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

import box_weapons
import build_audit
import bz_vending_reskin
import companion_motion
import generate_bz_weapon_models as bz_models
import station_audio
import streamed_wav
from waw_harness import bridge as harness_bridge
from waw_harness import lease as harness_lease
from waw_harness import menu_rects as harness_menu_rects

MOD_NAME = "waw_gauntlet"
BZ_BUILD_VERSION = "0.30.0"
BZ_BUILD_COMMIT_RE = re.compile(r"[0-9a-zA-Z_-]+")
STOCK_MAPS = (
    "nazi_zombie_prototype",
    "nazi_zombie_asylum",
    "nazi_zombie_sumpf",
    "nazi_zombie_factory",
)
STOCK_MAP_SLUGS = {
    "nazi_zombie_prototype": "prototype",
    "nazi_zombie_asylum": "asylum",
    "nazi_zombie_sumpf": "sumpf",
    "nazi_zombie_factory": "factory",
}

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_SRC_DIR = REPO_ROOT / "mod"
# Per-profile file overlays (mod/profiles/<profile>/...) replace same-path mod/ files at staging time.
PROFILE_OVERLAY_DIR = MOD_SRC_DIR / "profiles"

# Build profiles. "release" is what players install: no live self-tests and a test seam that
# reads no test dvars. "test" is what the live verifiers launch (selftests + test knobs).
PROFILE_RELEASE = "release"
PROFILE_TEST = "test"
PROFILES = (PROFILE_RELEASE, PROFILE_TEST)
# Compatibility path: dist/waw_gauntlet always holds the test profile (a symlink to
# dist/test/waw_gauntlet) because every live verifier's --skip-build reuses it. Profile
# outputs live beside it under dist/<profile>/ (see profile_dist_dir()).
DIST_DIR = REPO_ROOT / "dist" / MOD_NAME
OPEN_TOOL_SH = REPO_ROOT / "scripts" / "open_tool.sh"

DEFAULT_STEAM_ROOT = Path(os.environ.get("WAW_STEAM_ROOT", Path.home() / ".local/share/Steam"))
DEFAULT_DEV_ROOT = Path(os.environ.get("WAW_DEV_ROOT", Path.home() / "Games/waw-zombies-dev"))
DEFAULT_TOOLS_ROOT = DEFAULT_DEV_ROOT / "game"
DEFAULT_STEAM_GAME = DEFAULT_STEAM_ROOT / "steamapps/common/Call of Duty World at War"
DEFAULT_STEAM_APPDATA = (
    DEFAULT_STEAM_ROOT
    / "steamapps/compatdata/10090/pfx/drive_c/users/steamuser/AppData/Local/Activision/CoDWaW"
)

ZOMBIEMODE_MAIN_RE = re.compile(
    r"^(?P<indent>[ \t]*)maps\\_zombiemode::main\((?P<args>[^)]*)\);(?P<trailing>[ \t]*)\r?$",
    re.MULTILINE,
)
ROUND_THINK_CALL_RE = re.compile(
    r"^(?P<indent>[ \t]*)level[ \t]+thread[ \t]+round_think\(\);(?P<trailing>[ \t]*)\r?$",
    re.MULTILINE,
)
ROUND_WAIT_CALL_RE = re.compile(
    r"^(?P<indent>[ \t]*)round_wait\(\);(?P<trailing>[ \t]*)\r?$",
    re.MULTILINE,
)
END_GAME_DEF_RE = re.compile(
    r"^end_game\(\)[ \t]*\r?\n\{",
    re.MULTILINE,
)
INTERMISSION_TRUE_RE = re.compile(
    r"^(?P<indent>[ \t]*)level\.intermission[ \t]*=[ \t]*true;(?P<trailing>[ \t]*)\r?$",
    re.MULTILINE,
)

PRE_HOOK_CALL = "maps\\_gauntlet_bootstrap::pre_zombiemode_init();"
POST_HOOK_CALL = "level thread maps\\_gauntlet_bootstrap::post_zombiemode_init();"
BZ_PRE_HOOK_CALL = "if ( maps\\_bz_hooks::bz_enabled() ) { maps\\_bz_hooks::bz_pre_init(); }"
BZ_POST_HOOK_CALL = "if ( maps\\_bz_hooks::bz_enabled() ) { level thread maps\\_bz_hooks::bz_init(); }"
# #123: the level script defines this function last, so the scripts it names compile after every
# stock script. Joining co-op players animate actors by the order the compiler first meets each
# %anim; mod-only animtrees (bz_companion) must register after all the stock ones.
BZ_LATE_INIT_FUNC = "bz_late_compiled_init"
BZ_LATE_INIT_CALL = f"if ( maps\\_bz_hooks::bz_enabled() ) {{ {BZ_LATE_INIT_FUNC}(); }}"
BZ_LATE_INIT_REFS = ("maps\\_bz_companion_anims::bz_companion_anims_init();",)
# #398: the Monkey Bomb port, on the maps without Der Riese's stock _zombiemode_cymbal_monkey. Late for the
# same reason: its zombie_cymbal_monkey animtree is mod-only on these maps and must register after the stock ones.
BZ_MONKEY_LATE_INIT_REF = "maps\\_bz_monkey::bz_monkey_init();"
BZ_LATE_INIT_MAP_REFS: dict[str, tuple[str, ...]] = {
    map_name: (BZ_MONKEY_LATE_INIT_REF,) for map_name in box_weapons.MONKEY_PORT_MAPS
}

WEAPON_ARRAY_CAP_RE = re.compile(
    r"(?P<lhs>\b(?:primaries|primaryweapons|primary_weapons|weapons|weaponslist|weapon_list|current_weapons)\.size)[ \t]*>=[ \t]*2\b",
    re.IGNORECASE,
)
WEAPON_LIMIT_ASSIGN_RE = re.compile(
    r"(?P<lhs>\bweapon_limit[ \t]*=[ \t]*)2(?P<semi>[ \t]*;)",
    re.IGNORECASE,
)
GET_PRIMARIES_ENT_RE = re.compile(
    r"\b(?P<ent>[A-Za-z_][A-Za-z0-9_]*)[ \t]+GetWeaponsListPrimaries[ \t]*\([ \t]*\)",
    re.IGNORECASE,
)
CHEST_THINK_DEF_RE = re.compile(
    r"^treasure_chest_think\([ \t]*\)[ \t]*\r?\n\{",
    re.MULTILINE,
)
TOP_LEVEL_FUNC_DEF_RE = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*\([^)]*\)[ \t]*\r?\n\{",
    re.MULTILINE,
)
CHEST_SCORE_CHECK_RE = re.compile(
    r"(?P<ent>\b[A-Za-z_][A-Za-z0-9_]*)\.score[ \t]*(?P<op>>=|<)[ \t]*(?P<cost>self\.zombie_cost|cost)\b"
)
CHEST_SCORE_DEDUCT_RE = re.compile(
    r"(?P<ent>\b[A-Za-z_][A-Za-z0-9_]*)[ \t]+maps\\_zombiemode_score::minus_to_player_score\([ \t]*(?P<cost>self\.zombie_cost|cost)[ \t]*\)"
)
JUGG_HEALTH_BLOCK_RE = re.compile(
    r'^(?P<indent>[ \t]*)(?P<ent>[A-Za-z_][A-Za-z0-9_]*)\.maxhealth[ \t]*=[ \t]*(?:level\.zombie_vars\[[ \t]*"zombie_perk_juggernaut_health"[ \t]*\]|160);(?P<trailing>[ \t]*)\r?'
    r'(?:\r?\n[ \t]*(?P=ent)\.health[ \t]*=[^\n;]*;[ \t]*\r?)?',
    re.MULTILINE,
)
JUGG_HEAL_CLAMP_RE = re.compile(
    r"^(?P<indent>[ \t]*)if[ \t]*\([ \t]*(?P<ent>players\[[ \t]*i[ \t]*\])\.health[ \t]*>[ \t]*160[ \t]*\)[ \t]*\r?\n"
    r"[ \t]*\{[ \t]*\r?\n"
    r"[ \t\r\n]*(?P=ent)\.health[ \t]*=[ \t]*160;[ \t]*\r?\n"
    r"[ \t\r\n]*\}",
    re.MULTILINE,
)
JUGG_HEAL_LOOP_DEF_RE = re.compile(r"^check_for_jugg_perk\([ \t]*\)[ \t]*\r?\n\{", re.MULTILINE)
ROUND_SPAWNING_DEF_RE = re.compile(r"^round_spawning\([ \t]*\)[ \t]*\r?\n\{", re.MULTILINE)
ROUND_SPAWN_PICK_RE = re.compile(
    r"^(?P<indent>[ \t]*)spawn_point[ \t]*=[ \t]*level\.enemy_spawns\[[ \t]*RandomInt\([ \t]*level\.enemy_spawns\.size[ \t]*\)[ \t]*\];",
    re.MULTILINE,
)
WEAPONS_FALLBACK_STRIP_RE = re.compile(
    r"if\([ \t]*IsDefined\([ \t]*primaryWeapons[ \t]*\)[ \t]*&&[ \t]*!isDefined\([ \t]*current_weapon[ \t]*\)[ \t]*\)",
    re.IGNORECASE,
)
WEAPONS_FALLBACK_TAKE_RE = re.compile(
    r"^(?P<indent>[ \t]*)self[ \t]+TakeWeapon\([ \t]*primaryWeapons\[i\][ \t]*\);(?P<trailing>[ \t]*)\r?$",
    re.MULTILINE,
)
PERK_RESET_HEALTH_RE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<ent>[A-Za-z_][A-Za-z0-9_]*)\.maxhealth[ \t]*=[ \t]*100;(?P<trailing>[ \t]*)\r?$",
    re.MULTILINE,
)
# #384: stock perk_hud_create()/perk_hud_destroy() place an icon by a running count; after each one,
# Base Zombies re-packs the shared row through a level pointer (no cross-file reference).
PERK_HUD_CREATE_DEF_RE = re.compile(r"^perk_hud_create\([ \t]*perk[ \t]*\)[ \t]*\r?\n\{", re.MULTILINE)
PERK_HUD_DESTROY_DEF_RE = re.compile(r"^perk_hud_destroy\([ \t]*perk[ \t]*\)[ \t]*\r?\n\{", re.MULTILINE)
PERK_HUD_SET_RE = re.compile(
    r"^(?P<indent>[ \t]*)self\.perk_hud\[[ \t]*perk[ \t]*\][ \t]*=[ \t]*(?:hud|undefined)[ \t]*;[ \t]*\r?$",
    re.MULTILINE,
)
PERK_ROW_LAYOUT_CALL = "if ( IsDefined( level.bz_perk_row_layout_fn ) ) { [[ level.bz_perk_row_layout_fn ]]( self ); }"
VENDING_UPGRADE_DEF_RE = re.compile(
    r"^vending_upgrade\([ \t]*\)[ \t]*\r?\n\{",
    re.MULTILINE,
)
PAP_FLAG_WAIT_RE = re.compile(
    r'^(?P<indent>[ \t]*)(?:flag_wait|level[ \t]+waittill)[ \t]*\([ \t]*"Pack_A_Punch_on"[ \t]*\);(?P<trailing>[ \t]*)\r?$',
    re.MULTILINE | re.IGNORECASE,
)
PAP_UPGRADE_GUARD_RE = re.compile(
    r'^(?P<indent>[ \t]*)if[ \t]*\([ \t]*!IsDefined[ \t]*\([ \t]*level\.zombie_include_weapons\[[ \t]*current_weapon[ \t]*\][ \t]*\)[ \t]*\|\|[ \t]*!IsDefined[ \t]*\([ \t]*level\.zombie_include_weapons\[[ \t]*current_weapon[ \t]*\+[ \t]*"_upgraded"[ \t]*\][ \t]*\)[ \t]*\)(?P<trailing>[ \t]*)\r?$',
    re.MULTILINE | re.IGNORECASE,
)
PAP_STOCK_BUSY_START_RE = re.compile(
    r"^(?P<indent>[ \t]*)self[ \t]+(?:disable_trigger\([ \t]*\)|SetHintString[ \t]*\([ \t]*&\"ZOMBIE_GET_UPGRADED\"[ \t]*\));(?P<trailing>[ \t]*)\r?$",
    re.MULTILINE | re.IGNORECASE,
)
PAP_STOCK_BUSY_END_RE = re.compile(
    r"^(?P<indent>[ \t]*)self[ \t]+(?:setvisibletoall\([ \t]*\)|enable_trigger\([ \t]*\));(?P<trailing>[ \t]*)\r?$",
    re.MULTILINE | re.IGNORECASE,
)
WAIT_FOR_PLAYER_TAKE_DEF_RE = re.compile(
    r"^wait_for_player_to_take\([^)]*\)[ \t]*\r?\n\{",
    re.MULTILINE,
)
PAP_TAKE_GIVE_MAX_AMMO_RE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<ent>[A-Za-z_][A-Za-z0-9_]*)[ \t]+GiveMaxAmmo[ \t]*\([ \t]*(?P<weap>[^,)]+?)[ \t]*\);(?P<trailing>[ \t]*)\r?$",
    re.MULTILINE | re.IGNORECASE,
)
PAP_TAKE_GIVE_WEAPON_RE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<ent>[A-Za-z_][A-Za-z0-9_]*)[ \t]+GiveWeapon[ \t]*\([ \t]*(?P<weap>[^,)]+?)(?:[ \t]*,[^)]*)?\);(?P<trailing>[ \t]*)\r?$",
    re.MULTILINE | re.IGNORECASE,
)
PAP_TAKE_WEAPON_GIVE_RE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<ent>[A-Za-z_][A-Za-z0-9_]*)[ \t]+maps\\_zombiemode_weapons::weapon_give[ \t]*\([ \t]*(?P<weap>[^,)]+?)(?:[ \t]*,[^)]*)?\);(?P<trailing>[ \t]*)\r?$",
    re.MULTILINE | re.IGNORECASE,
)
DOG_HIDE_RE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<ent>[A-Za-z_][A-Za-z0-9_]*)[ \t]+hide\([ \t]*\);(?P<trailing>[ \t]*)\r?$",
    re.MULTILINE | re.IGNORECASE,
)
DOG_STOP_SHIELD_RE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<ent>[A-Za-z_][A-Za-z0-9_]*)[ \t]+(?:thread[ \t]+)?stop_magic_bullet_shield\([ \t]*\);(?P<trailing>[ \t]*)\r?$",
    re.MULTILINE | re.IGNORECASE,
)
DOG_SHOW_RE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<ent>[A-Za-z_][A-Za-z0-9_]*)[ \t]+show\([ \t]*\);(?P<trailing>[ \t]*)\r?$",
    re.MULTILINE | re.IGNORECASE,
)
ADD_PLAYER_SCORE_DEF_RE = re.compile(
    r"^add_to_player_score\([ \t]*(?P<param>[A-Za-z_][A-Za-z0-9_]*)[ \t]*\)[ \t]*\r?\n\{",
    re.MULTILINE,
)
PLAYER_ADD_POINTS_SCORE_RE = re.compile(
    r"^(?P<indent>[ \t]*)self\.score[ \t]*\+=[ \t]*points;(?P<trailing>[ \t]*)\r?$",
    re.MULTILINE,
)
SCORE_INSTA_KILL_RE = re.compile(
    r'if\([ \t]*level\.zombie_vars\["zombie_powerup_insta_kill_on"\][ \t]*==[ \t]*1[ \t]*&&[ \t]*mod[ \t]*==[ \t]*"MOD_UNKNOWN"[ \t]*\)'
)
SCORE_DLC3_ACHIEVEMENT_RE = re.compile(
    r'^[ \t]*self[ \t]+achievement_notify\([^\n]*\);[ \t]*\r?$',
    re.MULTILINE,
)
WALL_WEAPON_GIVE_RE = re.compile(
    r"^(?P<indent>[ \t]*)player[ \t]+weapon_give\([ \t]*self\.zombie_weapon_upgrade[ \t]*\);(?P<trailing>[ \t]*)\r?$",
    re.MULTILINE,
)
WALL_AMMO_GIVEN_RE = re.compile(
    r"^(?P<indent>[ \t]*)if\([ \t]*ammo_given[ \t]*\)[ \t]*\r?\n(?P=indent)\{",
    re.MULTILINE,
)
LASTSTAND_REVIVE_TIME_RE = re.compile(
    r"^(?P<indent>[ \t]*)reviveTime[ \t]*=[ \t]*3;[ \t]*\r?"
    r'(?:(?:\r?\n[ \t]*)*if[ \t]*\([ \t]*self[ \t]+HasPerk\([ \t]*"specialty_quickrevive"[ \t]*\)[ \t]*\)[ \t]*\r?\n[ \t]*\{[ \t]*\r?\n[ \t]*reviveTime[ \t]*=[ \t]*reviveTime[ \t]*/[ \t]*2;[ \t]*\r?\n[ \t]*\}[ \t]*\r?)?',
    re.MULTILINE,
)
LASTSTAND_REVIVE_SUCCESS_RE = re.compile(
    r"^(?P<indent>[ \t]*)self[ \t]+reviveplayer\([ \t]*\);(?P<trailing>[ \t]*)\r?$",
    re.MULTILINE,
)
LASTSTAND_ALL_DOWN_RE = re.compile(
    r"^(?P<indent>[ \t]*)if[ \t]*\([ \t]*player_all_players_in_laststand\([ \t]*\)[ \t]*\)",
    re.MULTILINE,
)
TESLA_PVP_THREAD_DEF_RE = re.compile(
    r"^tesla_pvp_thread\([ \t]*\)[ \t]*\r?\n\{",
    re.MULTILINE,
)
TESLA_SELF_DAMAGE_BLOCK_RE = re.compile(
    r"^(?P<indent>[ \t]*)if[ \t]*\([ \t]*self\.health[ \t]*-[ \t]*damage[ \t]*<[ \t]*1[ \t]*\)[ \t]*\r?\n"
    r"[ \t]*\{[ \t]*\r?\n"
    r"[ \t]*self\.health[ \t]*=[ \t]*1;[ \t]*\r?\n"
    r"[ \t]*\}[ \t]*\r?\n"
    r"[ \t]*else[ \t]*\r?\n"
    r"[ \t]*\{[ \t]*\r?\n"
    r"[ \t]*self\.health[ \t]*-=[ \t]*damage;[ \t]*\r?\n"
    r"[ \t]*\}(?P<trailing>[ \t]*)\r?$",
    re.MULTILINE,
)
TESLA_CHAIN_FN_CANDIDATES: tuple[re.Pattern[str], ...] = (
    re.compile(r"^tesla_arc_damage\((?P<params>[^)]*)\)[ \t]*\r?\n\{", re.MULTILINE),
    re.compile(r"^tesla_do_damage\((?P<params>[^)]*)\)[ \t]*\r?\n\{", re.MULTILINE),
    re.compile(r"^tesla_damage_init\((?P<params>[^)]*)\)[ \t]*\r?\n\{", re.MULTILINE),
)

# Verified subset of the 89 FX paths present in ALL FOUR stock Nazi Zombies map fastfiles
# (nazi_zombie_prototype, nazi_zombie_asylum, nazi_zombie_sumpf, nazi_zombie_factory)
# per docs/research/phase2-phase3-engine-feasibility.md — guaranteed 0 added FX slots.
VERIFIED_ALL_4_MAP_FX: frozenset[str] = frozenset(
    {
        "misc/fx_exp_raygun_impact",
        "misc/fx_trail_raygun_geotrail",
        "misc/fx_zombie_powerup_on",
        "misc/fx_zombie_powerup_wave",
        "misc/fx_zombie_powerup_grab",
        "misc/fx_zombie_mini_nuke",
        "misc/fx_zombie_bloodsplat",
        "misc/fx_zombie_bloodspurt",
        "env/smoke/fx_fog_zombie_amb",
        "env/electrical/fx_elec_short_oneshot",
        "env/electrical/fx_elec_wire_spark_burst",
        "env/dirt/fx_dust_ceiling_impact_lg_mdbrown",
        "bio/player/fx_footstep_water",
        "bio/player/fx_footstep_sand",
        "weapon/grenade/fx_trail_rifle_grenade",
        "weapon/rocket/fx_trail_panzerfaust_geotrail",
        "weapon/molotov/fx_molotov_exp",
    }
)

# Explicit WaW 1.7 hitloc multipliers required when cloning non-bullet stock templates
# (gas / projectile) to weaponType=bullet. Stock non-bullet templates omit loc* keys,
# which WaW defaults to 0.0 for bullet weapons — silently zeroing both bullet hits and
# scripted DoDamage(..., player) calls (which use hitloc="none") while the weapon is held.
BZ_ELEMENT_LOC_MULTIPLIERS: dict[str, str] = {
    "locNone": "1",
    "locHelmet": "1",
    "locHead": "1",
    "locNeck": "1",
    "locTorsoUpper": "1",
    "locTorsoLower": "1",
    "locRightArmUpper": "1",
    "locRightArmLower": "1",
    "locRightHand": "1",
    "locLeftArmUpper": "1",
    "locLeftArmLower": "1",
    "locLeftHand": "1",
    "locRightLegUpper": "1",
    "locRightLegLower": "1",
    "locRightFoot": "1",
    "locLeftLegUpper": "1",
    "locLeftLegLower": "1",
    "locLeftFoot": "1",
    "locGun": "0",
}

# Canonical Phase 2 zero-FX cloned primary weapon definitions (ADR-0003).
# Each weapon clones a verified stock template at build time, enforces inventoryType=primary
# and a distinct ammoName/clipName pool, and clears any FX outside VERIFIED_ALL_4_MAP_FX.
BZ_ELEMENT_WEAPON_SPECS: tuple[tuple[str, tuple[str, ...], dict[str, str]], ...] = (
    (
        "bz_acid_sprayer",
        ("m2_flamethrower_zombie",),
        {
            **BZ_ELEMENT_LOC_MULTIPLIERS,
            "displayName": "Acid Sprayer",
            "gunModel": bz_models.CUSTOM_WEAPON_VIEWMODELS["bz_acid_sprayer"],
            "worldModel": bz_models.CUSTOM_WEAPON_WORLDMODELS["bz_acid_sprayer"],
            "inventoryType": "primary",
            "weaponType": "gas",
            "weaponClass": "gas",
            "fireType": "Full Auto",
            "flameTableFirstPerson": "bz_acid_flame_firstperson",
            "flameTableThirdPerson": "bz_acid_flame_thirdperson",
            "ammoName": "bz_acid",
            "clipName": "bz_acid",
            "clipSize": "100",
            "maxAmmo": "360",
            "startAmmo": "120",
            "dropAmmoMin": "20",
            "dropAmmoMax": "60",
            "fireTime": "0.10",
            "reloadTime": "1.2",
            "reloadEmptyTime": "1.2",
            "emptyIdleAnim": "viewmodel_flamethrower_idle",
            "reloadAnim": "viewmodel_flamethrower_reload",
            "reloadEmptyAnim": "viewmodel_flamethrower_reload",
            "damage": "15",
            "minDamage": "15",
            "explosionInnerDamage": "0",
            "explosionOuterDamage": "0",
            "explosionRadius": "0",
            "altWeapon": "",
            "aimDownSight": "0",
            "adsFire": "0",
            "adsUpAnim": "",
            "adsDownAnim": "",
            "adsFireAnim": "",
            "adsLastShotAnim": "",
            "adsRechamberAnim": "",
            "fireSound": "",
            "fireSoundPlayer": "",
        },
    ),
    (
        "bz_cryo_cannon",
        ("tesla_gun",),
        {
            **BZ_ELEMENT_LOC_MULTIPLIERS,
            "displayName": "Cryo Cannon",
            "gunModel": bz_models.CUSTOM_WEAPON_VIEWMODELS["bz_cryo_cannon"],
            "worldModel": bz_models.CUSTOM_WEAPON_WORLDMODELS["bz_cryo_cannon"],
            "inventoryType": "primary",
            "weaponType": "bullet",
            "ammoName": "bz_cryo",
            "clipName": "bz_cryo",
            "clipSize": "8",
            "maxAmmo": "288",
            "startAmmo": "96",
            "dropAmmoMin": "8",
            "dropAmmoMax": "32",
            "fireTime": "0.55",
            "damage": "1",
            "minDamage": "1",
            "explosionInnerDamage": "0",
            "explosionOuterDamage": "0",
            "explosionRadius": "0",
            "altWeapon": "",
            "fireSound": "",
            "fireSoundPlayer": "",
        },
    ),
    (
        "bz_multi_crossbow",
        ("fg42_scoped",),
        {
            **BZ_ELEMENT_LOC_MULTIPLIERS,
            "displayName": "Multi-Crossbow",
            "gunModel": bz_models.CUSTOM_WEAPON_VIEWMODELS["bz_multi_crossbow"],
            "worldModel": bz_models.CUSTOM_WEAPON_WORLDMODELS["bz_multi_crossbow"],
            "inventoryType": "primary",
            "weaponType": "bullet",
            "weaponClass": "rifle",
            "fireType": "Single Shot",
            "ammoName": "bz_xbow",
            "clipName": "bz_xbow",
            "clipSize": "6",
            "maxAmmo": "108",
            "startAmmo": "36",
            "dropAmmoMin": "6",
            "dropAmmoMax": "18",
            "fireTime": "0.52",
            "reloadTime": "2.0",
            "reloadEmptyTime": "2.4",
            "adsZoomFov": "32",
            "damage": "1",
            "minDamage": "1",
            "explosionInnerDamage": "0",
            "explosionOuterDamage": "0",
            "explosionRadius": "0",
            "altWeapon": "",
            "fireSound": "gr_kar98_bolt_front_plr",
            "fireSoundPlayer": "gr_kar98_bolt_front_plr",
        },
    ),
)

# Wave 3 (NSV-W3, Sheet 10): +6 zero-FX Pack-a-Punch Stage 1 (_pap1) & Stage 2 (_pap2) weapon
# variants strictly for the 3 PaP-eligible special primaries (ADR-0006/ADR-0007; the Blade Boomerang
# lives in the Melee Slot and has no PaP tiers, ADR-0011).
BZ_PAP_VARIANT_WEAPON_SPECS: tuple[tuple[str, tuple[str, ...], dict[str, str]], ...] = tuple(
    (
        f"{base_name}_pap{tier}",
        templates,
        {
            **base_overrides,
            "displayName": f"{base_overrides['displayName']} ({'PaP' if tier == 1 else 'PaP II'})",
            "gunModel": bz_models.CUSTOM_PAP_WEAPON_VIEWMODELS[f"{base_name}_pap{tier}"],
            "worldModel": bz_models.CUSTOM_PAP_WEAPON_WORLDMODELS[f"{base_name}_pap{tier}"],
        },
    )
    for base_name, templates, base_overrides in BZ_ELEMENT_WEAPON_SPECS
    for tier in (1, 2)
)

# Special item-slot weapons (inventoryType = "item", excluded from primary weapon slots & PaP — ADR-0006).
BZ_SPECIAL_ITEM_WEAPON_SPECS: tuple[tuple[str, tuple[str, ...], dict[str, str]], ...] = (
    (
        "bz_portal_grenade",
        ("zombie_colt", "colt"),
        {
            **BZ_ELEMENT_LOC_MULTIPLIERS,
            "displayName": "Portal Grenade",
            "gunModel": bz_models.CUSTOM_SPECIAL_WEAPON_VIEWMODELS["bz_portal_grenade"],
            "worldModel": bz_models.CUSTOM_SPECIAL_WEAPON_WORLDMODELS["bz_portal_grenade"],
            "inventoryType": "item",
            "weaponType": "bullet",
            "weaponClass": "rifle",
            "shotCount": "1",
            "fireType": "Single Shot",
            "ammoName": "bz_portal",
            "clipName": "bz_portal",
            "clipSize": "2",
            "maxAmmo": "0",
            "startAmmo": "0",
            "dropAmmoMin": "0",
            "dropAmmoMax": "0",
            "moveSpeedScale": "1",
            "fireTime": "0.85",
            "reloadTime": "0.25",
            "reloadEmptyTime": "0.25",
            "cancelAutoHolsterWhenEmpty": "1",
            "idleAnim": "viewmodel_ray_gun_idle",
            "fireAnim": "viewmodel_germangrenade_throw",
            "lastShotAnim": "viewmodel_germangrenade_throw",
            "emptyIdleAnim": "viewmodel_ray_gun_drop",
            "raiseAnim": "viewmodel_ray_gun_raise",
            "firstRaiseAnim": "viewmodel_ray_gun_raise",
            "dropAnim": "viewmodel_ray_gun_drop",
            "reloadAnim": "viewmodel_ray_gun_raise",
            "reloadEmptyAnim": "viewmodel_ray_gun_raise",
            "damage": "1",
            "minDamage": "1",
            "explosionInnerDamage": "0",
            "explosionOuterDamage": "0",
            "explosionRadius": "0",
            "altWeapon": "",
            "aimDownSight": "0",
            "adsFire": "0",
            "adsUpAnim": "",
            "adsDownAnim": "",
            "adsFireAnim": "",
            "adsLastShotAnim": "",
            "adsRechamberAnim": "",
            "fireSound": "foley_throw",
            "fireSoundPlayer": "foley_throw",
        },
    ),
    (
        "bz_war_club",
        ("zombie_colt", "colt"),
        {
            **BZ_ELEMENT_LOC_MULTIPLIERS,
            "displayName": "War Club",
            "gunModel": bz_models.CUSTOM_SPECIAL_WEAPON_VIEWMODELS["bz_war_club"],
            "worldModel": bz_models.CUSTOM_SPECIAL_WEAPON_WORLDMODELS["bz_war_club"],
            "knifeModel": bz_models.CUSTOM_SPECIAL_WEAPON_VIEWMODELS["bz_war_club"],
            "worldKnifeModel": bz_models.CUSTOM_SPECIAL_WEAPON_WORLDMODELS["bz_war_club"],
            "inventoryType": "item",
            "weaponType": "bullet",
            "weaponClass": "rifle",
            "shotCount": "1",
            "fireType": "Single Shot",
            "ammoName": "bz_war_club",
            "clipName": "bz_war_club",
            "clipSize": "1",
            "maxAmmo": "0",
            "startAmmo": "0",
            "dropAmmoMin": "0",
            "dropAmmoMax": "0",
            "moveSpeedScale": "1",
            "fireTime": "0.45",
            "firstRaiseTime": "0.10",
            "raiseTime": "0.10",
            "quickRaiseTime": "0.10",
            "dropTime": "0.05",
            "quickDropTime": "0.05",
            "meleeTime": "0.40",
            "meleeChargeTime": "0.45",
            "reloadTime": "0.25",
            "reloadEmptyTime": "0.25",
            "cancelAutoHolsterWhenEmpty": "1",
            "idleAnim": "viewmodel_ray_gun_idle",
            "fireAnim": "viewmodel_colt45_melee2",
            "lastShotAnim": "viewmodel_colt45_melee2",
            "emptyIdleAnim": "viewmodel_ray_gun_idle",
            "raiseAnim": "viewmodel_colt45_melee1",
            "firstRaiseAnim": "viewmodel_colt45_melee1",
            "quickRaiseAnim": "viewmodel_colt45_melee1",
            "dropAnim": "viewmodel_ray_gun_drop",
            "quickDropAnim": "viewmodel_ray_gun_drop",
            "meleeAnim": "viewmodel_colt45_melee1",
            "meleeChargeAnim": "viewmodel_colt45_melee2",
            "reloadAnim": "viewmodel_ray_gun_raise",
            "reloadEmptyAnim": "viewmodel_ray_gun_raise",
            "damage": "1",
            "minDamage": "1",
            "explosionInnerDamage": "0",
            "explosionOuterDamage": "0",
            "explosionRadius": "0",
            "altWeapon": "",
            "aimDownSight": "0",
            "adsFire": "0",
            "adsUpAnim": "",
            "adsDownAnim": "",
            "adsFireAnim": "",
            "adsLastShotAnim": "",
            "adsRechamberAnim": "",
            "fireSound": "attack_whoosh",
            "fireSoundPlayer": "attack_whoosh",
        },
    ),
    (
        "bz_blade_boomerang",
        ("zombie_colt", "colt"),
        {
            **BZ_ELEMENT_LOC_MULTIPLIERS,
            "displayName": "Blade Boomerang",
            "gunModel": bz_models.CUSTOM_SPECIAL_WEAPON_VIEWMODELS["bz_blade_boomerang"],
            "worldModel": bz_models.CUSTOM_SPECIAL_WEAPON_WORLDMODELS["bz_blade_boomerang"],
            # ADR-0011: a Melee Slot item, never a primary. Its viewmodel is borrowed for the throw,
            # so the raise animation IS the throw (the ADR-0006 War Club pattern) and the clip stays 0.
            "inventoryType": "item",
            "weaponType": "bullet",
            "weaponClass": "rifle",
            "shotCount": "1",
            "fireType": "Single Shot",
            "ammoName": "bz_blade",
            "clipName": "bz_blade",
            "clipSize": "1",
            "maxAmmo": "0",
            "startAmmo": "0",
            "dropAmmoMin": "0",
            "dropAmmoMax": "0",
            "moveSpeedScale": "1",
            "fireTime": "1.15",
            "reloadTime": "0.25",
            "reloadEmptyTime": "0.25",
            "cancelAutoHolsterWhenEmpty": "1",
            "idleAnim": "viewmodel_ray_gun_idle",
            "fireAnim": "viewmodel_germangrenade_throw",
            "lastShotAnim": "viewmodel_germangrenade_throw",
            "emptyIdleAnim": "viewmodel_ray_gun_idle",
            "raiseAnim": "viewmodel_germangrenade_throw",
            "firstRaiseAnim": "viewmodel_germangrenade_throw",
            "quickRaiseAnim": "viewmodel_germangrenade_throw",
            "firstRaiseTime": "0.30",
            "raiseTime": "0.30",
            "quickRaiseTime": "0.30",
            "dropAnim": "viewmodel_ray_gun_drop",
            "reloadAnim": "viewmodel_ray_gun_raise",
            "reloadEmptyAnim": "viewmodel_ray_gun_raise",
            "damage": "1",
            "minDamage": "1",
            "explosionInnerDamage": "0",
            "explosionOuterDamage": "0",
            "explosionRadius": "0",
            "altWeapon": "",
            "aimDownSight": "0",
            "adsFire": "0",
            "adsUpAnim": "",
            "adsDownAnim": "",
            "adsFireAnim": "",
            "adsLastShotAnim": "",
            "adsRechamberAnim": "",
            # clipSize 1 makes every throw the "last shot", so the zombie_colt lastShot alias would
            # play the pistol crack; the reload and dry-fire aliases are pistol mag/click sounds too.
            "fireSound": "attack_whoosh",
            "fireSoundPlayer": "attack_whoosh",
            "lastShotSound": "attack_whoosh",
            "lastShotSoundPlayer": "attack_whoosh",
            "emptyFireSound": "",
            "emptyFireSoundPlayer": "",
            "reloadSound": "",
            "reloadSoundPlayer": "",
            "reloadEmptySound": "",
            "reloadEmptySoundPlayer": "",
        },
    ),
)

# Offhand Pack-a-Punch upgrade weapons (zero added FX — ADR-0007 / NSV-W2).
BZ_OFFHAND_WEAPON_SPECS: tuple[tuple[str, tuple[str, ...], dict[str, str]], ...] = (
    (
        "bz_pap_cluster_grenade",
        ("stielhandgranate", "fraggrenade"),
        {
            "displayName": "PaP Cluster Grenade",
            "gunModel": bz_models.CUSTOM_OFFHAND_WEAPON_VIEWMODELS["bz_pap_cluster_grenade"],
            "worldModel": bz_models.CUSTOM_OFFHAND_WEAPON_WORLDMODELS["bz_pap_cluster_grenade"],
            "projectileModel": bz_models.CUSTOM_OFFHAND_WEAPON_WORLDMODELS["bz_pap_cluster_grenade"],
            "inventoryType": "offhand",
        },
    ),
)


def extract_rawfile_from_ff(ff_path: Path, rawfile_name: str) -> bytes:
    """Extract a null-terminated rawfile asset payload from a WaW .ff fastfile."""
    data = ff_path.read_bytes()
    if len(data) < 12 or not data.startswith(b"IWff"):
        raise ValueError(f"Not a valid WaW fastfile: {ff_path}")

    decompressed = zlib.decompress(data[12:])
    needle = rawfile_name.encode("ascii") + b"\x00"
    idx = decompressed.find(needle)
    if idx == -1:
        raise ValueError(f"Rawfile {rawfile_name!r} not found in {ff_path}")

    start = idx + len(needle)
    end = decompressed.find(b"\x00", start)
    if end == -1:
        raise ValueError(f"Unterminated rawfile {rawfile_name!r} in {ff_path}")
    return decompressed[start:end]


def resolve_stock_ff(map_name: str, steam_game: Path, tools_root: Path, prefer_patch: bool = False) -> Path:
    """Find the installed stock fastfile for a Nazi Zombies map."""
    candidates = []
    if prefer_patch:
        candidates.extend(
            [
                steam_game / "zone/english" / f"{map_name}_patch.ff",
                tools_root / "zone/english" / f"{map_name}_patch.ff",
            ]
        )
    candidates.extend(
        [
            steam_game / "zone/english" / f"{map_name}.ff",
            tools_root / "zone/english" / f"{map_name}.ff",
        ]
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        f"Could not locate stock fastfile for {map_name} in {steam_game} or {tools_root}"
    )


def zombiemode_module_for_map(map_name: str) -> str:
    """Return the per-map hooked _zombiemode script stem (without .gsc)."""
    slug = STOCK_MAP_SLUGS.get(map_name)
    if slug is None:
        raise ValueError(f"Unsupported stock Nazi Zombies map: {map_name!r}")
    return f"_zombiemode_gauntlet_{slug}"


def zombiemode_weapons_module_for_map(map_name: str) -> str:
    """Return the per-map hooked _zombiemode_weapons script stem (without .gsc)."""
    slug = STOCK_MAP_SLUGS.get(map_name)
    if slug is None:
        raise ValueError(f"Unsupported stock Nazi Zombies map: {map_name!r}")
    return f"_zombiemode_weapons_bz_{slug}"


def zombiemode_perks_module_for_map(map_name: str) -> str:
    """Return the per-map hooked _zombiemode_perks script stem (without .gsc)."""
    slug = STOCK_MAP_SLUGS.get(map_name)
    if slug is None:
        raise ValueError(f"Unsupported stock Nazi Zombies map: {map_name!r}")
    return f"_zombiemode_perks_bz_{slug}"


def zombiemode_dogs_module_for_map(map_name: str) -> str:
    """Return the per-map hooked _zombiemode_dogs script stem (without .gsc)."""
    slug = STOCK_MAP_SLUGS.get(map_name)
    if slug is None:
        raise ValueError(f"Unsupported stock Nazi Zombies map: {map_name!r}")
    return f"_zombiemode_dogs_bz_{slug}"


def zombiemode_powerups_module_for_map(map_name: str) -> str:
    """Return the per-map hooked _zombiemode_powerups script stem (without .gsc)."""
    slug = STOCK_MAP_SLUGS.get(map_name)
    if slug is None:
        raise ValueError(f"Unsupported stock Nazi Zombies map: {map_name!r}")
    return f"_zombiemode_powerups_bz_{slug}"


def zombiemode_spawner_module_for_map(map_name: str) -> str:
    """Return the per-map hooked _zombiemode_spawner script stem (without .gsc)."""
    slug = STOCK_MAP_SLUGS.get(map_name)
    if slug is None:
        raise ValueError(f"Unsupported stock Nazi Zombies map: {map_name!r}")
    return f"_zombiemode_spawner_bz_{slug}"


def extract_stock_script(
    map_name: str, rawfile_rel: str, steam_game: Path, tools_root: Path
) -> bytes:
    """Extract an era-specific stock rawfile script, preferring <map>_patch.ff."""
    ff_patch = resolve_stock_ff(map_name, steam_game, tools_root, prefer_patch=True)
    try:
        return extract_rawfile_from_ff(ff_patch, rawfile_rel)
    except ValueError:
        ff_base = resolve_stock_ff(map_name, steam_game, tools_root, prefer_patch=False)
        if ff_base == ff_patch:
            raise
        return extract_rawfile_from_ff(ff_base, rawfile_rel)


def try_extract_stock_script(
    map_name: str, rawfile_rel: str, steam_game: Path, tools_root: Path
) -> bytes | None:
    """Extract an era-specific stock script or return None if absent on that map."""
    try:
        return extract_stock_script(map_name, rawfile_rel, steam_game, tools_root)
    except ValueError:
        return None


def extract_stock_zombiemode(map_name: str, steam_game: Path, tools_root: Path) -> bytes:
    """Extract era-specific stock maps/_zombiemode.gsc, preferring <map>_patch.ff."""
    return extract_stock_script(map_name, "maps/_zombiemode.gsc", steam_game, tools_root)


def _rewire_stock_module_refs(
    text: str,
    rewire_weapons_module: str | None = None,
    rewire_perks_module: str | None = None,
    rewire_dogs_module: str | None = None,
    rewire_powerups_module: str | None = None,
    rewire_spawner_module: str | None = None,
) -> str:
    if rewire_weapons_module:
        text = text.replace("maps\\_zombiemode_weapons_sumpf::", f"maps\\{rewire_weapons_module}::")
        text = text.replace("maps\\_zombiemode_weapons::", f"maps\\{rewire_weapons_module}::")
    if rewire_perks_module:
        text = text.replace("maps\\_zombiemode_perks::", f"maps\\{rewire_perks_module}::")
    if rewire_dogs_module:
        text = text.replace("maps\\_zombiemode_dogs::", f"maps\\{rewire_dogs_module}::")
    if rewire_powerups_module:
        text = text.replace("maps\\_zombiemode_powerups::", f"maps\\{rewire_powerups_module}::")
    if rewire_spawner_module:
        text = text.replace("maps\\_zombiemode_spawner::", f"maps\\{rewire_spawner_module}::")
    return text


BLOCKERS_REF_RE = re.compile(r"\bmaps\\_zombiemode_blockers(?:_new)?::")


def blockers_module_for_map(map_name: str) -> str:
    """Per-map hooked stock blockers module (doors and debris), e.g. _zombiemode_blockers_gauntlet_sumpf."""
    return f"_zombiemode_blockers_gauntlet_{map_name.removeprefix('nazi_zombie_')}"


def blockers_stock_rel_for_map(map_name: str) -> str:
    """Stock blockers script a map runs: Der Riese uses the DLC3 rewrite, the others the original."""
    stem = "_zombiemode_blockers_new" if map_name == "nazi_zombie_factory" else "_zombiemode_blockers"
    return f"maps/{stem}.gsc"


def rewire_blockers_refs(text: str, blockers_module: str) -> str:
    """Point stock blockers callers at the hooked module, so the stock one is not loaded beside it."""
    return BLOCKERS_REF_RE.sub(lambda _: f"maps\\{blockers_module}::", text)


WORLD_STATE_THINK_FUNCTIONS = ("door_think", "debris_think", "double_door_think")
# Retail scripts each Stock Map must hook, and the think functions each one must define.
WORLD_STATE_SCRIPTS: dict[str, dict[str, tuple[str, ...]]] = {
    "nazi_zombie_prototype": {"maps/_zombiemode_blockers.gsc": ("door_think", "debris_think")},
    "nazi_zombie_asylum": {"maps/_zombiemode_blockers.gsc": ("door_think", "debris_think")},
    "nazi_zombie_sumpf": {
        "maps/_zombiemode_blockers.gsc": ("door_think", "debris_think"),
        "maps/nazi_zombie_sumpf_blockers.gsc": ("double_door_think",),
    },
    "nazi_zombie_factory": {"maps/_zombiemode_blockers_new.gsc": ("door_think", "debris_think")},
}
# Scripts whose think functions also hold the DLC3 achievement check and stat line.
WORLD_STATE_DLC3_SCRIPTS = frozenset({"maps/_zombiemode_blockers_new.gsc"})


def inject_world_state_hooks(script_bytes: bytes, map_name: str, rel: str) -> bytes:
    """Hook stock door/debris purchase threads for Gauntlet Map World State (#128).

    ``WORLD_STATE_SCRIPTS`` lists the think functions this retail script must define. In each one:
      - mark the trigger as hooked, so replay never notifies an unpatched thread;
      - a trigger flagged ``gauntlet_world_replay`` skips the use-button, revive, player and cost
        checks, the charge, the purchase sound, and the DLC3 achievement and stat lines;
      - an opening by a player reports its trigger through ``level.gauntlet_world_open_func``.
    Without those fields (Classic, single-map Enhanced) every branch evaluates as stock. The opening
    code itself is not touched. Adds no cross-file reference. Raises ValueError on stock drift: a
    think function or a hooked line missing, duplicated, or present where it is not expected.
    """
    required = WORLD_STATE_SCRIPTS.get(map_name, {}).get(rel)
    if required is None:
        raise ValueError(f"No Map World State hooks defined for {rel} on {map_name}")
    dlc3 = rel in WORLD_STATE_DLC3_SCRIPTS
    text = script_bytes.decode("latin1")
    newline = "\r\n" if "\r\n" in text else "\n"
    text = text.replace("\r\n", "\n")
    replay = "IsDefined( self.gauntlet_world_replay )"
    capture = (
        "if ( IsDefined( level.gauntlet_world_open_func ) )\n{\n"
        "level [[ level.gauntlet_world_open_func ]]( self );\n}\n"
    )

    for name in WORLD_STATE_THINK_FUNCTIONS:
        heads = list(re.finditer(rf"(?m)^{name}\(\s*\)\s*\{{", text))
        expected_heads = 1 if name in required else 0
        if len(heads) != expected_heads:
            raise ValueError(f"Expected {expected_heads} {name}() in {rel} on {map_name}, found {len(heads)}")
        if not heads:
            continue
        start = heads[0].end()
        end_match = re.compile(r"(?m)^\}").search(text, start)
        if end_match is None:
            raise ValueError(f"Unterminated {name}() in {rel} on {map_name}")
        body = text[start : end_match.start()]

        # Der Riese door_think() also opens for an invalid player (a downed one, say): stock falls
        # through to the opening loop without a charge. Capture there, so every opening is recorded.
        falls_through = dlc3 and name == "door_think"

        def sub(pattern: str, repl, label: str, expected: int = 1) -> None:
            nonlocal body
            body, count = re.subn(pattern, repl, body)
            if count != expected:
                raise ValueError(f"Expected {expected} {label} in {name}() of {rel} on {map_name}, found {count}")

        sub(r"!\s*who\s+UseButtonPressed\(\)", f"!{replay} && !who UseButtonPressed()", "use-button check")
        sub(r"(?<=if\( )who\s+in_revive_trigger\(\)", f"!{replay} && who in_revive_trigger()", "revive check")
        sub(r"is_player_valid\( who \)", f"{replay} || is_player_valid( who )", "player check")
        sub(
            r"who\.score\s*>=\s*self\.zombie_cost",
            f"{replay} || ( who.score >= self.zombie_cost )",
            "cost check",
        )
        sub(
            r"who maps\\_zombiemode_score::minus_to_player_score\( self\.zombie_cost \);",
            lambda m: (
                f"if ( !{replay} )\n{{\n{m.group(0)}\n{'' if falls_through else capture}}}"
            ),
            "charge",
        )
        if falls_through:
            sub(
                r"for\(\s*i\s*=\s*0;\s*i\s*<\s*self\.doors\.size;",
                lambda m: (
                    f"if ( !{replay} && !( IsDefined( self.script_noteworthy ) && "
                    f'self.script_noteworthy == "electric_door" ) )\n{{\n{capture}}}\n{m.group(0)}'
                ),
                "opening loop",
            )
        sub(
            r'play_sound_at_pos\( "purchase", [^;]*\);',
            lambda m: f"if ( !{replay} )\n{{\n{m.group(0)}\n}}",
            "purchase sound",
        )
        # DLC3 only: achievement check and stat line, both about a player buying.
        sub(
            r"isDefined\( level\.achievement_notify_func \)",
            f"!{replay} && isDefined( level.achievement_notify_func )",
            "achievement check",
            expected=1 if dlc3 else 0,
        )
        sub(
            r'bbPrint\( "zombie_uses:[^;]*;',
            lambda m: f"if ( !{replay} )\n{{\n{m.group(0)}\n}}",
            "stat line",
            expected=1 if dlc3 else 0,
        )
        text = text[:start] + "\n\tself.gauntlet_world_hooked = true;" + body + text[end_match.start() :]

    return text.replace("\n", newline).encode("latin1")


def inject_companion_repair_use(script_bytes: bytes) -> bytes:
    """Expose the live repair radius and record each stock repair action for Companion Use."""
    text = script_bytes.decode("latin1")
    newline = "\r\n" if "\r\n" in text else "\n"
    active = "if ( IsDefined( level.bz_companion_use_enabled ) )"
    text, radii = re.subn(
        r'^(\t+)trigger\s*=\s*Spawn\(\s*"trigger_radius",\s*trigger_pos,\s*0,\s*radius,\s*height\s*\);[^\r\n]*',
        lambda m: f"{m[0]}{newline}{m[1]}{active} {{ self.bz_companion_repair_trigger = trigger; }}",
        text, flags=re.MULTILINE | re.IGNORECASE,
    )
    text, repairs = re.subn(
        r'^(\t+)chunk\s*=\s*get_random_destroyed_chunk\(\s*self\.barrier_chunks\s*\);',
        lambda m: f"{m[1]}{active} {{ player.bz_companion_stock_use_ms = GetTime(); }}{newline}{m[0]}",
        text, flags=re.MULTILINE | re.IGNORECASE,
    )
    if radii != 1 or repairs != 1:
        raise ValueError(f"Expected one stock repair radius and one repair action, found {radii} and {repairs}")
    return text.encode("latin1")


def stage_world_state_scripts(map_name: str, stage_dir: Path, steam_game: Path, tools_root: Path) -> None:
    """Stage the map's hooked blockers scripts and rewire its staged stock callers (#128)."""
    maps_dir = stage_dir / "maps"
    maps_dir.mkdir(parents=True, exist_ok=True)
    if map_name not in WORLD_STATE_SCRIPTS:
        raise ValueError(f"No Map World State hooks defined for {map_name}")
    module = blockers_module_for_map(map_name)
    for rel in WORLD_STATE_SCRIPTS[map_name]:
        stock = extract_stock_script(map_name, rel, steam_game, tools_root)
        patched = inject_world_state_hooks(stock, map_name, rel)
        if rel == blockers_stock_rel_for_map(map_name):
            patched = inject_companion_repair_use(patched)
        patched = rewire_blockers_refs(patched.decode("latin1"), module)
        # nazi_zombie_sumpf_blockers (Shi No Numa hut and outer doors) keeps its name: the stock map
        # scripts #include it, and the iwd copy wins like the other patched stock scripts.
        dst = f"maps/{module}.gsc" if rel == blockers_stock_rel_for_map(map_name) else rel
        (stage_dir / dst).write_bytes(patched.encode("latin1"))

    slug = map_name.removeprefix("nazi_zombie_")
    callers = {zombiemode_module_for_map(map_name), map_name, f"{map_name}_teleporter"}
    for path in sorted(maps_dir.glob("*.gsc")):
        if path.stem not in callers and not (
            path.stem.startswith("_zombiemode_") and path.stem.endswith(f"_bz_{slug}")
        ):
            continue
        text = path.read_bytes().decode("latin1")
        rewired = rewire_blockers_refs(text, module)
        if rewired != text:
            path.write_bytes(rewired.encode("latin1"))


GAUNTLET_GEAR_HOOKS = {
    "nazi_zombie_asylum": ("level.gauntlet_betty_setup_fn = ::bouncing_betty_setup;",),
    "nazi_zombie_sumpf": (
        "level.gauntlet_betty_setup_fn = maps\\nazi_zombie_sumpf_bouncing_betties::bouncing_betty_setup;",
    ),
    "nazi_zombie_factory": (
        "level.gauntlet_betty_setup_fn = maps\\_zombiemode_betty::bouncing_betty_setup;",
        "level.gauntlet_give_monkeys_fn = maps\\_zombiemode_cymbal_monkey::player_give_cymbal_monkey;",
    ),
}


# Verrückt's client script walks five separate chains of wire sparks. At Stage 2
# they can exhaust FX_ELEM_LIMIT together. The switch, electric doors and perk
# machines use separate server notifications and stay on the original clock.
_ASYLUM_WIRES = ("revive_on", "middle_door_open", "fast_reload_on", "doubletap_on", "jugger_on")


def _sequence_asylum_wires(script: str, newline: str) -> str:
    calls = [f'clientnotify("{wire}");' for wire in _ASYLUM_WIRES]
    if not any(call in script for call in calls):
        return script  # small maps used by the hook and order tests have no switch
    block = newline.join("\t" + call for call in calls)
    if script.count(block) != 1 or any(script.count(call) != 1 for call in calls):
        raise ValueError("Unexpected wire calls at the Verrückt power switch")
    replacement = newline.join((
        '\tif ( GetDvarInt( "gauntlet_enabled" ) == 1 )',
        "\t{",
        "\t\tlevel thread bz_asylum_wire_surge();",
        "\t}",
        "\telse",
        "\t{",
        *("\t\t" + call for call in calls),
        "\t}",
    ))
    # Show the central door line first, then each branch. Start after the
    # switch's own sparks and finish all calls within the stock six-second rise.
    surge = ["", "bz_asylum_wire_surge()", "{", '\tlevel endon( "end_game" );']
    for i, branch in enumerate((1, 0, 2, 3, 4)):
        surge.extend(("\twait 0.15;" if i == 0 else "\twait 0.75;", "\t" + calls[branch]))
    return script.replace(block, replacement) + newline.join(["", *surge, "}", ""])


def inject_map_hooks(
    script_bytes: bytes,
    map_name: str,
    *,
    rewire_weapons_module: str | None = None,
    rewire_perks_module: str | None = None,
    rewire_dogs_module: str | None = None,
    rewire_powerups_module: str | None = None,
    rewire_spawner_module: str | None = None,
) -> bytes:
    """Inject Gauntlet + guarded Base Zombies bootstrap hooks and rewire maps\\_zombiemode::main(...)."""
    text = script_bytes.decode("latin1")
    newline = "\r\n" if "\r\n" in text else "\n"
    matches = list(ZOMBIEMODE_MAIN_RE.finditer(text))
    if len(matches) != 1:
        raise ValueError(
            f"Expected exactly 1 maps\\_zombiemode::main(...) call in maps/{map_name}.gsc, "
            f"found {len(matches)}"
        )

    match = matches[0]
    indent = match.group("indent")
    args = match.group("args")
    trailing = match.group("trailing")
    line_ending = "\r" if match.group(0).endswith("\r") else ""
    zm_mod = zombiemode_module_for_map(map_name)
    rewired_line = f"{indent}maps\\{zm_mod}::main({args});{trailing}"
    coop_dog_hook = ""
    if map_name == "nazi_zombie_factory" and rewire_dogs_module:
        # Keep the factory-only stock script dependency out of the shared BZ hooks.
        coop_dog_hook = (
            f'{indent}if ( maps\\_bz_hooks::bz_enabled() && maps\\_bz_test_seam::bz_test_coop_selftest() ) '
            f"{{ level.bz_test_coop_spawn_dog = maps\\{rewire_dogs_module}::special_dog_spawn; }}{newline}"
        )
    powerups_flag_hook = ""
    if rewire_powerups_module:
        powerups_flag_hook = (
            f"{indent}level.bz_powerup_drop_fn = maps\\{rewire_powerups_module}::powerup_drop;{newline}"
            f"{indent}if ( maps\\_bz_hooks::bz_enabled() ) {{ level.bz_powerups_hooked = true; }}{newline}"
        )
    # Gauntlet equipment carryover: the only maps with these items, and each map's own stock script for them.
    gear_hook = "".join(
        f"{indent}if ( maps\\_bz_hooks::bz_enabled() ) {{ {assignment} }}{newline}"
        for assignment in GAUNTLET_GEAR_HOOKS.get(map_name, ())
    )
    p2_powerup_hook = ""
    if map_name == "nazi_zombie_factory" and rewire_powerups_module:
        p2_powerup_hook = (
            f'{indent}if ( maps\\_bz_hooks::bz_enabled() && maps\\_bz_test_seam::bz_test_p2_selftest() ) '
            f"{{ level.bz_test_full_ammo_powerup = maps\\{rewire_powerups_module}::full_ammo_powerup; }}{newline}"
        )
    replacement = (
        f"{indent}{PRE_HOOK_CALL}{newline}"
        f"{indent}{BZ_PRE_HOOK_CALL}{newline}"
        f"{indent}{BZ_LATE_INIT_CALL}{newline}"
        f"{coop_dog_hook}"
        f"{powerups_flag_hook}"
        f"{p2_powerup_hook}"
        f"{gear_hook}"
        f"{rewired_line}{newline}"
        f"{indent}{POST_HOOK_CALL}{newline}"
        f"{indent}{BZ_POST_HOOK_CALL}{line_ending}"
    )
    patched = text[: match.start()] + replacement + text[match.end() :]
    patched = _rewire_stock_module_refs(
        patched,
        rewire_weapons_module=rewire_weapons_module,
        rewire_perks_module=rewire_perks_module,
        rewire_dogs_module=rewire_dogs_module,
        rewire_powerups_module=rewire_powerups_module,
        rewire_spawner_module=rewire_spawner_module,
    )
    # Later Gauntlet maps already have a Stage banner. The stock intro uses
    # three HUD slots even where two of the location strings are blank.
    if map_name in ("nazi_zombie_factory", "nazi_zombie_asylum"):
        intro = "level thread intro_screen();"
        patched = patched.replace(
            f"\t{intro}",
            f'\tif ( GetDvarInt( "gauntlet_enabled" ) != 1 || GetDvarInt( "gauntlet_stage" ) < 2 ){newline}'
            f"\t{{{newline}\t\t{intro}{newline}\t}}",
            1,
        )
    if map_name == "nazi_zombie_asylum":
        patched = _sequence_asylum_wires(patched, newline)
    late_body = "".join(f"\t{ref}{newline}" for ref in (*BZ_LATE_INIT_REFS, *BZ_LATE_INIT_MAP_REFS.get(map_name, ())))
    patched = (
        patched.rstrip("\r\n")
        + f"{newline}{newline}// #123: defined last on purpose. The scripts named here compile after every stock{newline}"
        + f"// script, so their animtrees and %anims cannot shift the stock ones for co-op guests.{newline}"
        + f"{BZ_LATE_INIT_FUNC}(){newline}{{{newline}{late_body}}}{newline}"
    )
    return patched.encode("latin1")


def patch_round_pause(text: str) -> str:
    """Hold spawns, round completion and the next round after their stock waits."""
    newline = "\r\n" if "\r\n" in text else "\n"
    guard = "while ( IsDefined( level.coop_held ) ) { wait( 0.05 ); }"
    text = re.sub(
        r"(?im)^([ \t]*)(?=ai\s*=\s*spawn_zombie\s*\(|level\.round_number\+\+)",
        lambda m: m[1] + guard + newline + m[1],
        text,
    )
    return re.sub(
        r"(?im)^([ \t]*)round_wait\(\s*\)\s*;",
        lambda m: m[0] + newline + m[1] + guard,
        text,
    )


def inject_zombiemode_hooks(
    script_bytes: bytes,
    map_name: str,
    *,
    rewire_weapons_module: str | None = None,
    rewire_perks_module: str | None = None,
    rewire_dogs_module: str | None = None,
    rewire_powerups_module: str | None = None,
    rewire_spawner_module: str | None = None,
) -> bytes:
    """Inject strictly gated Gauntlet & Base Zombies hooks into a stock map's maps/_zombiemode.gsc.

    Hooks injected:
      1. round_start(): before `level thread round_think();`
         - Gauntlet: on_stage_init() (guarded by is_gauntlet_enabled())
         - Base Zombies: bz_init() (guarded by bz_enabled())
      2. round_think(): around `round_wait();`
         - Gauntlet: on_round_started / on_round_completed
         - Base Zombies: bz_on_round_start(level.round_number) (guarded by bz_enabled())
      3. end_game(): after `level.intermission = true;`
         - Base Zombies: bz_on_end_game() (guarded by bz_enabled())
         - Gauntlet: if (on_end_game()) return; (guarded by is_gauntlet_enabled())

    Leaves all stock/DLC3 features and local waw_solo_fov() definitions 100% intact.
    """
    text = script_bytes.decode("latin1")
    newline = "\r\n" if "\r\n" in text else "\n"

    # 1. Hook round_start() before `level thread round_think();`
    rt_matches = list(ROUND_THINK_CALL_RE.finditer(text))
    if len(rt_matches) != 1:
        raise ValueError(
            f"Expected exactly 1 'level thread round_think();' in {map_name} _zombiemode.gsc, "
            f"found {len(rt_matches)}"
        )
    rt_match = rt_matches[0]
    rt_indent = rt_match.group("indent")
    rt_orig = rt_match.group(0)
    rt_hook = (
        f"{rt_indent}if ( maps\\_bz_hooks::bz_enabled() ){newline}"
        f"{rt_indent}{{{newline}"
        f"{rt_indent}\tmaps\\_bz_hooks::bz_init();{newline}"
        f"{rt_indent}}}{newline}"
        f"{rt_indent}if ( maps\\_gauntlet_mode::is_gauntlet_enabled() ){newline}"
        f"{rt_indent}{{{newline}"
        f"{rt_indent}\tmaps\\_gauntlet_mode::on_stage_init();{newline}"
        f"{rt_indent}}}{newline}"
        f"{rt_orig}"
    )
    text = text[: rt_match.start()] + rt_hook + text[rt_match.end() :]

    # 2. Hook round_think() around `round_wait();`
    rw_matches = list(ROUND_WAIT_CALL_RE.finditer(text))
    if len(rw_matches) != 1:
        raise ValueError(
            f"Expected exactly 1 'round_wait();' call in {map_name} _zombiemode.gsc, "
            f"found {len(rw_matches)}"
        )
    rw_match = rw_matches[0]
    rw_indent = rw_match.group("indent")
    rw_orig = rw_match.group(0).rstrip("\r")
    rw_ending = "\r" if rw_match.group(0).endswith("\r") else ""
    rw_hook = (
        f"{rw_indent}if ( maps\\_gauntlet_mode::is_gauntlet_enabled() ){newline}"
        f"{rw_indent}{{{newline}"
        f"{rw_indent}\tlevel thread maps\\_gauntlet_mode::on_round_started( level.round_number );{newline}"
        f"{rw_indent}}}{newline}"
        f"{rw_indent}if ( maps\\_bz_hooks::bz_enabled() ){newline}"
        f"{rw_indent}{{{newline}"
        f"{rw_indent}\tlevel thread maps\\_bz_hooks::bz_on_round_start( level.round_number );{newline}"
        f"{rw_indent}}}{newline}"
        f"{rw_orig}{newline}"
        f"{rw_indent}if ( maps\\_gauntlet_mode::is_gauntlet_enabled() ){newline}"
        f"{rw_indent}{{{newline}"
        f"{rw_indent}\tif ( maps\\_gauntlet_mode::on_round_completed( level.round_number ) ){newline}"
        f"{rw_indent}\t{{{newline}"
        f"{rw_indent}\t\treturn;{newline}"
        f"{rw_indent}\t}}{newline}"
        f"{rw_indent}}}{rw_ending}"
    )
    text = text[: rw_match.start()] + rw_hook + text[rw_match.end() :]

    # 3. Hook end_game() right after `level.intermission = true;`
    eg_matches = list(END_GAME_DEF_RE.finditer(text))
    if len(eg_matches) != 1:
        raise ValueError(
            f"Expected exactly 1 end_game() definition in {map_name} _zombiemode.gsc, "
            f"found {len(eg_matches)}"
        )
    eg_start = eg_matches[0].end()
    inter_match = INTERMISSION_TRUE_RE.search(text, pos=eg_start, endpos=eg_start + 300)
    if inter_match is None:
        raise ValueError(
            f"Could not locate 'level.intermission = true;' inside end_game() for {map_name}"
        )
    eg_indent = inter_match.group("indent")
    eg_orig = inter_match.group(0).rstrip("\r")
    eg_ending = "\r" if inter_match.group(0).endswith("\r") else ""
    eg_hook = (
        f"{eg_orig}{newline}"
        f"{eg_indent}if ( maps\\_bz_hooks::bz_enabled() ){newline}"
        f"{eg_indent}{{{newline}"
        f"{eg_indent}\tmaps\\_bz_hooks::bz_on_end_game();{newline}"
        f"{eg_indent}}}{newline}"
        f"{eg_indent}if ( maps\\_gauntlet_mode::is_gauntlet_enabled() ){newline}"
        f"{eg_indent}{{{newline}"
        f"{eg_indent}\tif ( maps\\_gauntlet_mode::on_end_game() ){newline}"
        f"{eg_indent}\t{{{newline}"
        f"{eg_indent}\t\treturn;{newline}"
        f"{eg_indent}\t}}{newline}"
        f"{eg_indent}}}{eg_ending}"
    )
    text = text[: inter_match.start()] + eg_hook + text[inter_match.end() :]

    text = _patch_stock_jugg_heal_clamp(text, map_name)
    text = patch_player_damage_override_applies_damage(text, map_name)
    text = _guard_round_spawning_empty_spawns(text, map_name)
    text = patch_round_pause(text)
    # Stock low-ammo VO ignores bottle and syrette models. Ignore the two loan items too.
    text = re.sub(
        r'(?i)(\bweap\s*==\s*"zombie_perk_bottle_doubletap")',
        r'weap == "bz_war_club" || weap == "bz_blade_boomerang" || \1',
        text,
    )

    text = _rewire_stock_module_refs(
        text,
        rewire_weapons_module=rewire_weapons_module,
        rewire_perks_module=rewire_perks_module,
        rewire_dogs_module=rewire_dogs_module,
        rewire_powerups_module=rewire_powerups_module,
        rewire_spawner_module=rewire_spawner_module,
    )
    return text.encode("latin1")


def _patch_stock_jugg_heal_clamp(text: str, map_name: str) -> str:
    """Keep Base Zombies max health through stock Verruckt / Shi No Numa check_for_jugg_perk().

    That stock loop heals every Juggernog owner and clamps `players[i].health` to a hard 160. Under
    Base Zombies the clamp (and the health write itself) wiped Titan 2x and Juggernog II, so the clamp
    branches to `bz_jugg_heal_clamp()` when Base Zombies is on and the stock clamp stays as the else
    branch (Classic Mode runs the exact stock text). Maps without the loop are returned untouched.
    """
    if JUGG_HEAL_LOOP_DEF_RE.search(text) is None:
        return text
    newline = "\r\n" if "\r\n" in text else "\n"
    count = 0

    def _branch(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        indent = match.group("indent")
        ent = match.group("ent")
        return (
            f"{indent}if ( maps\\_bz_hooks::bz_enabled() ){newline}"
            f"{indent}{{{newline}"
            f"{indent}\tmaps\\_bz_hooks::bz_jugg_heal_clamp( {ent} );{newline}"
            f"{indent}}}{newline}"
            f"{indent}else{newline}"
            f"{match.group(0)}"
        )

    text = JUGG_HEAL_CLAMP_RE.sub(_branch, text)
    if count != 1:
        raise ValueError(
            f"Expected exactly 1 hard 160 health clamp in check_for_jugg_perk() for {map_name}, found {count}"
        )
    return text


def _guard_round_spawning_empty_spawns(text: str, map_name: str) -> str:
    """Wait in stock round_spawning() while no zombie spawner is active, instead of crashing.

    Each round picks ``level.enemy_spawns[RandomInt( level.enemy_spawns.size )]``. On Shi No Numa the
    zone manager drops every spawner whose zone holds no player, so with every player outside the
    active zones the list is empty, RandomInt(0) is a script runtime error, and the round's spawn
    thread dies (no more zombies; the round never ends). The guard waits until a zone is active again,
    then picks as stock does. With spawners present the stock text runs unchanged. It adds no
    cross-file reference, so Classic Mode gets it too (stock would crash there as well).
    """
    newline = "\r\n" if "\r\n" in text else "\n"
    defn = ROUND_SPAWNING_DEF_RE.search(text)
    if defn is None:
        return text  # a test fragment; staging checks every real map with require_round_spawning_guard()
    pick = ROUND_SPAWN_PICK_RE.search(text, defn.end())
    following = re.search(r"^[A-Za-z_][A-Za-z0-9_]*\([^)\n]*\)[ \t]*\r?\n\{", text[defn.end():], re.MULTILINE)
    end = defn.end() + following.start() if following else len(text)
    if pick is None or pick.start() >= end:
        raise ValueError(f"Expected a level.enemy_spawns RandomInt pick inside round_spawning() for {map_name}")
    indent = pick.group("indent")
    guard = (
        f"{indent}while( level.enemy_spawns.size < 1 ){newline}"
        f"{indent}{{{newline}"
        f"{indent}\twait( 0.5 );{newline}"
        f"{indent}}}{newline}"
    )
    return text[: pick.start()] + guard + text[pick.start() :]


ROUND_SPAWNING_GUARD_RE = re.compile(
    r"while\( level\.enemy_spawns\.size < 1 \)\r?\n[ \t]*\{\r?\n[ \t]*wait\( 0\.5 \);\r?\n[ \t]*\}\r?\n"
    r"[ \t]*spawn_point[ \t]*=[ \t]*level\.enemy_spawns\["
)


def require_round_spawning_guard(script_bytes: bytes, map_name: str) -> None:
    """A real map's patched _zombiemode.gsc must wait out an empty level.enemy_spawns before its pick."""
    text = script_bytes.decode("latin1")
    defn = ROUND_SPAWNING_DEF_RE.search(text)
    if defn is None or not ROUND_SPAWNING_GUARD_RE.search(text, defn.end()):
        raise ValueError(f"{map_name} round_spawning() is missing the empty enemy_spawns guard")


def _infer_player_entity_before(text: str, pos: int) -> str:
    """Find the player variable calling GetWeaponsListPrimaries() nearest before pos."""
    window_start = max(0, pos - 600)
    window = text[window_start:pos]
    # Stop at the nearest function opening brace if any top-level function boundary exists
    last_fn = window.rfind("\n{")
    if last_fn != -1:
        window = window[last_fn:]
    matches = list(GET_PRIMARIES_ENT_RE.finditer(window))
    if matches:
        return matches[-1].group("ent")
    return "self"


def _replace_weapon_cap_checks(text: str) -> tuple[str, int]:
    """Replace hardcoded 2-weapon primary slot caps with bz_get_max_primary_weapons(<ent>)."""
    total = 0

    def _sub_limit(match: re.Match[str]) -> str:
        nonlocal total
        total += 1
        ent = _infer_player_entity_before(text, match.start())
        return f"{match.group('lhs')}maps\\_bz_hooks::bz_get_max_primary_weapons( {ent} ){match.group('semi')}"

    text = WEAPON_LIMIT_ASSIGN_RE.sub(_sub_limit, text)

    def _sub_arr(match: re.Match[str]) -> str:
        nonlocal total
        total += 1
        ent = _infer_player_entity_before(text, match.start())
        return f"{match.group('lhs')} >= maps\\_bz_hooks::bz_get_max_primary_weapons( {ent} )"

    text = WEAPON_ARRAY_CAP_RE.sub(_sub_arr, text)
    return text, total


BOX_CHOOSER_DEF_RE = re.compile(
    r"^(?P<name>treasure_chest_Choose(?:Weighted)?RandomWeapon)\([ \t]*(?P<param>[A-Za-z_][A-Za-z0-9_]*)[ \t]*\)[ \t]*\r?\n\{",
    re.MULTILINE,
)
BOX_GIVE_DEF_RE = re.compile(
    r"^treasure_chest_give_weapon\([ \t]*(?P<param>[A-Za-z_][A-Za-z0-9_]*)[ \t]*\)[ \t]*\r?\n\{",
    re.MULTILINE,
)


def inject_box_union_hooks(text: str, newline: str) -> str:
    """Route the stock Mystery Box choosers through maps\\_bz_box when bz_enabled() (Base Zombies ADR-0012).

    Each map's treasure_chest_ChooseRandomWeapon() (and Der Riese's ChooseWeightedRandomWeapon()) first
    asks ``level.bz_box_choose_fn`` (maps\\_bz_box::bz_box_choose_weapon); an undefined pointer (Classic
    never sets it) or an undefined answer (nothing left to draw) runs the stock body. Level pointers, not
    calls, so the patch adds no cross-file references (MAX_PRECACHE_ENTRIES).
    Der Riese draws its last cycle from the weighted chooser, so its plain chooser only animates the box
    and draws uniformly. Every other map draws each cycle from the plain chooser, so that one weighs.
    treasure_chest_give_weapon() reports the gun given (BZ_EVENT BOX_GIVE).

    A text without a chooser or a give function (a test fragment) is returned without that hook;
    staging checks every real map's patched script with require_box_union_hooks().
    """
    has_weighted = "treasure_chest_ChooseWeightedRandomWeapon(" in text
    matches = list(BOX_CHOOSER_DEF_RE.finditer(text))
    for match in reversed(matches):
        weighted = "true" if (match["name"] == "treasure_chest_ChooseWeightedRandomWeapon" or not has_weighted) else "false"
        param = match["param"]
        snippet = (
            f"{newline}\tbz_pick = undefined;"
            f"{newline}\tif ( IsDefined( level.bz_box_choose_fn ) ) {{ bz_pick = [[ level.bz_box_choose_fn ]]( {param}, {weighted} ); }}"
            f"{newline}\tif ( IsDefined( bz_pick ) ) {{ return bz_pick; }}"
        )
        text = text[: match.end()] + snippet + text[match.end():]
    give = BOX_GIVE_DEF_RE.search(text)
    if give is None:
        return text
    give_snippet = (
        f"{newline}\tif ( IsDefined( level.bz_box_on_give_fn ) ) {{ [[ level.bz_box_on_give_fn ]]( self, {give['param']} ); }}"
    )
    return text[: give.end()] + give_snippet + text[give.end():]


def require_box_union_hooks(map_name: str, patched: bytes) -> None:
    """A real map's patched _zombiemode_weapons must route its box through maps\\_bz_box (ADR-0012)."""
    for needle in (b"[[ level.bz_box_choose_fn ]]", b"[[ level.bz_box_on_give_fn ]]"):
        if needle not in patched:
            raise ValueError(f"Mystery Box union hook {needle.decode()} missing from {map_name} _zombiemode_weapons")


def _patch_borrowed_weapon_grant(body: str, newline: str) -> str:
    """End a Melee Slot viewmodel loan before stock counts/replaces primaries (#237).

    Use the returned logical gun at the cap: the engine's current weapon may lag a switch.
    Do this at the beginning, even below the cap, so the delayed restore cannot undo a buy.
    """
    current = re.compile(
        r"^(?P<indent>[ \t]*)current_weapon\s*=\s*self\s+GetCurrentWeapon\(\s*\);",
        re.MULTILINE | re.IGNORECASE,
    )
    if current.search(body) is None:
        return body  # minimal synthetic patcher fixtures may omit the replacement path
    inventory = re.compile(
        r"^(?P<indent>[ \t]*)primaryWeapons\s*=\s*self\s+GetWeaponsListPrimaries\(\s*\);",
        re.MULTILINE | re.IGNORECASE,
    )
    body, hits = inventory.subn(
        lambda m: (
            f"{m['indent']}bz_grant_current = maps\\_bz_special_weapons::bz_special_weapon_handoff( "
            f"self, self GetCurrentWeapon() );{newline}{m[0]}"
        ),
        body, count=1,
    )
    if hits != 1:
        raise ValueError("Could not locate primary inventory in stock weapon grant")
    return current.sub(lambda m: f"{m['indent']}current_weapon = bz_grant_current;", body, count=1)


def inject_zombiemode_weapons_hooks(script_bytes: bytes) -> bytes:
    """Patch stock _zombiemode_weapons.gsc with dynamic weapon caps, Mystery Box cost, and wall-buy hooks."""
    text = script_bytes.decode("latin1")
    newline = "\r\n" if "\r\n" in text else "\n"
    wall_think = re.search(r"^weapon_spawn_think\(\s*\)[ \t]*\r?\n\{", text, re.MULTILINE | re.IGNORECASE)
    if wall_think is not None:
        # Let the engine choose the usable wall-buy. The stock handler accepts this event
        # directly, including an activation that a brush overlap test could miss.
        wall_end = text.index(newline + "}", wall_think.end())
        match = re.compile(r'^(?P<indent>\t+)self\s+waittill\(\s*"trigger",\s*player\s*\);[^\r\n]*', re.MULTILINE).search(
            text, wall_think.end(), wall_end
        )
        if match is None:
            raise ValueError("Expected stock wall-buy trigger wait in weapon_spawn_think()")
        stamp = (f"{newline}{match['indent']}if ( IsDefined( level.bz_companion_use_enabled ) && IsDefined( player ) ) "
                 "{ player.bz_companion_stock_use_ms = GetTime(); }")
        text = text[:match.end()] + stamp + text[match.end():]
    text, cap_count = _replace_weapon_cap_checks(text)
    if cap_count == 0:
        raise ValueError(
            "Expected at least 1 primary weapon cap check (>= 2 or weapon_limit = 2) "
            "in _zombiemode_weapons.gsc"
        )

    # Stock WaW 1.7 treasure_chest_give_weapon() (all 4 maps) and weapon_give()
    # (Nacht/Verruckt/Shi No Numa) have a fallback loop:
    #   if( IsDefined( primaryWeapons ) && !isDefined( current_weapon ) )
    #       for(...) if( primaryWeapons[i] != "zombie_colt" ) self TakeWeapon( primaryWeapons[i] );
    # When Mule Kick raises the weapon cap to 3 or 4 and the player holds 2+ non-Colt guns,
    # primaryWeapons.size >= max_weapons is false, leaving current_weapon == undefined and
    # causing that fallback loop to WIPE every non-Colt gun in the player's inventory!
    # Gate the fallback on actually being at/over the dynamic weapon cap, and break after
    # taking one weapon when bz_enabled() so holding a Bouncing Betty at full slots never
    # wipes the entire loadout either.
    text = WEAPONS_FALLBACK_STRIP_RE.sub(
        "if( IsDefined( primaryWeapons ) && !isDefined( current_weapon ) && ( !maps\\_bz_hooks::bz_enabled() || primaryWeapons.size >= maps\\_bz_hooks::bz_get_max_primary_weapons( self ) ) )",
        text,
    )

    def _inject_fallback_take_break(match: re.Match[str]) -> str:
        indent = match.group("indent")
        orig = match.group(0).rstrip("\r")
        ending = "\r" if match.group(0).endswith("\r") else ""
        return (
            f"{orig}{newline}"
            f"{indent}if ( maps\\_bz_hooks::bz_enabled() ) {{ break; }}{ending}"
        )

    text = WEAPONS_FALLBACK_TAKE_RE.sub(_inject_fallback_take_break, text)

    # Route Mystery Box cost checks and deductions strictly inside treasure_chest_think()
    # through bz_box_cost_modify (noop when bz_enabled=0). Supports both Nacht's direct
    # `self.zombie_cost` and Verruckt/Shi No Numa/Der Riese's local `cost` variable without
    # accidentally discounting wall buys / weapon cabinets in weapon_spawn_think().
    chest_match = CHEST_THINK_DEF_RE.search(text)
    if chest_match is not None:
        next_fn = TOP_LEVEL_FUNC_DEF_RE.search(text, pos=chest_match.end())
        chest_end = next_fn.start() if next_fn is not None else len(text)
        chest_body = text[chest_match.start() : chest_end]
        chest_body = CHEST_SCORE_CHECK_RE.sub(
            lambda m: (
                f"{m.group('ent')}.score {m.group('op')} "
                f"maps\\_bz_hooks::bz_box_cost_modify( {m.group('ent')}, {m.group('cost')} )"
            ),
            chest_body,
        )
        chest_body = CHEST_SCORE_DEDUCT_RE.sub(
            lambda m: (
                f"{m.group('ent')}.bz_last_box_cost = maps\\_bz_hooks::bz_box_cost_modify( {m.group('ent')}, {m.group('cost')} ); "
                f"{m.group('ent')} maps\\_zombiemode_score::minus_to_player_score( {m.group('ent')}.bz_last_box_cost ); "
                f"maps\\_bz_test_seam::bz_test_observe_shop( {m.group('ent')}, \"box:spin\", {m.group('ent')}.bz_last_box_cost )"
            ),
            chest_body,
        )
        text = text[: chest_match.start()] + chest_body + text[chest_end:]

    # Reverse the box debit exactly once. Stock minus_to_player_score only
    # debits score. Adding to score_total would advance the Power-up threshold.
    bear_refund_re = re.compile(
        r"^(?P<indent>[ \t]*)(?P<ent>[A-Za-z_][A-Za-z0-9_]*)[ \t]+maps\\_zombiemode_score::add_to_player_score\([ \t]*950[ \t]*\);(?P<trailing>[ \t]*)\r?$",
        re.MULTILINE | re.IGNORECASE,
    )

    def _patch_bear_refund(m: re.Match[str]) -> str:
        indent = m.group("indent")
        ent = m.group("ent")
        orig = m.group(0).rstrip("\r")
        ending = "\r" if m.group(0).endswith("\r") else ""
        return (
            f"{indent}if ( maps\\_bz_hooks::bz_enabled() ){newline}"
            f"{indent}{{{newline}"
            f"{indent}\tif ( IsDefined( {ent} ) && IsDefined( {ent}.bz_last_box_cost ) && ( !IsDefined( level.intermission ) || !level.intermission ) ){newline}"
            f"{indent}\t{{{newline}"
            f"{indent}\t\tbz_refund = Int( {ent}.bz_last_box_cost );{newline}"
            f"{indent}\t\t{ent}.bz_last_box_cost = undefined;{newline}"
            f"{indent}\t\t{ent}.score += bz_refund;{newline}"
            f"{indent}\t\t{ent} maps\\_zombiemode_score::set_player_score_hud();{newline}"
            f"{indent}\t}}{newline}"
            f"{indent}}}{newline}"
            f"{indent}else{newline}"
            f"{indent}{{{newline}"
            f"{indent}\t{orig.lstrip()}{newline}"
            f"{indent}}}{ending}"
        )

    text = bear_refund_re.sub(_patch_bear_refund, text)

    # Inject guarded wall-buy weapon purchase hook
    def _inject_wall_weapon(match: re.Match[str]) -> str:
        indent = match.group("indent")
        orig = match.group(0).rstrip("\r")
        ending = "\r" if match.group(0).endswith("\r") else ""
        return (
            f"{orig}{newline}"
            f"{indent}if ( maps\\_bz_hooks::bz_enabled() ) "
            f"{{ maps\\_bz_hooks::bz_on_wall_buy( player, self.zombie_weapon_upgrade, self.origin, false ); }}{ending}"
        )

    text = WALL_WEAPON_GIVE_RE.sub(_inject_wall_weapon, text)

    # Inject guarded wall-buy ammo purchase hook (Double Ammo 2x refill)
    def _inject_wall_ammo(match: re.Match[str]) -> str:
        indent = match.group("indent")
        orig = match.group(0)
        return (
            f"{orig}{newline}"
            f"{indent}\tif ( maps\\_bz_hooks::bz_enabled() ) "
            f"{{ maps\\_bz_hooks::bz_on_wall_buy( player, self.zombie_weapon_upgrade, self.origin, true ); }}"
        )

    text = WALL_AMMO_GIVEN_RE.sub(_inject_wall_ammo, text)

    # Normalize weapon reserves in ammo_give(), weapon_give(), and treasure_chest_give_weapon()
    # so build-staged 3x maxAmmo stock weapons clamp strictly to 1x in Classic Mode and
    # use true 1x/1.5x/2x/3x caps in Base Zombies (ADR-0005, fixes wall-buy ammo lockout).
    ammo_give_match = re.search(r"^ammo_give\([^)]*\)[ \t]*\r?\n\{", text, re.MULTILINE | re.IGNORECASE)
    if ammo_give_match is not None:
        next_fn = TOP_LEVEL_FUNC_DEF_RE.search(text, pos=ammo_give_match.end())
        ag_end = next_fn.start() if next_fn is not None else len(text)
        ag_body = text[ammo_give_match.start() : ag_end]
        ag_body = re.sub(
            r"stockMax\s*=\s*WeaponMaxAmmo\s*\(\s*weapon\s*\)\s*;",
            "stockMax = maps\\_bz_hooks::bz_get_effective_max_stock( self, weapon );",
            ag_body,
            flags=re.IGNORECASE,
        )
        ag_body = re.sub(
            r'stockMax\s*\+=\s*WeaponMaxAmmo\s*\(\s*weapon\s*\+\s*"_upgraded"\s*\)\s*;',
            'stockMax += maps\\_bz_hooks::bz_get_effective_max_stock( self, weapon+"_upgraded" );',
            ag_body,
            flags=re.IGNORECASE,
        )

        def _inject_after_give_max(match: re.Match[str]) -> str:
            indent = match.group("indent")
            ent = match.group("ent")
            weap = match.group("weap").strip()
            orig = match.group(0).rstrip("\r")
            ending = "\r" if match.group(0).endswith("\r") else ""
            return (
                f"{orig}{newline}"
                f"{indent}maps\\_bz_hooks::bz_normalize_weapon_stock( {ent}, {weap} );{ending}"
            )

        ag_body = PAP_TAKE_GIVE_MAX_AMMO_RE.sub(_inject_after_give_max, ag_body)
        text = text[: ammo_give_match.start()] + ag_body + text[ag_end:]

    weap_give_match = re.search(r"^weapon_give\([^)]*\)[ \t]*\r?\n\{", text, re.MULTILINE | re.IGNORECASE)
    if weap_give_match is not None:
        next_fn = TOP_LEVEL_FUNC_DEF_RE.search(text, pos=weap_give_match.end())
        wg_end = next_fn.start() if next_fn is not None else len(text)
        wg_body = _patch_borrowed_weapon_grant(text[weap_give_match.start() : wg_end], newline)

        def _inject_wg_norm(match: re.Match[str]) -> str:
            indent = match.group("indent")
            ent = match.group("ent")
            weap = match.group("weap").strip()
            orig = match.group(0).rstrip("\r")
            ending = "\r" if match.group(0).endswith("\r") else ""
            return (
                f"{orig}{newline}"
                f"{indent}maps\\_bz_hooks::bz_normalize_weapon_stock( {ent}, {weap} );{ending}"
            )

        wg_body = PAP_TAKE_GIVE_MAX_AMMO_RE.sub(_inject_wg_norm, wg_body)
        text = text[: weap_give_match.start()] + wg_body + text[wg_end:]

    box_give_match = re.search(r"^treasure_chest_give_weapon\([^)]*\)[ \t]*\r?\n\{", text, re.MULTILINE)
    if box_give_match is not None:
        next_fn = TOP_LEVEL_FUNC_DEF_RE.search(text, pos=box_give_match.end())
        box_give_end = next_fn.start() if next_fn is not None else len(text)
        box_give_body = _patch_borrowed_weapon_grant(text[box_give_match.start() : box_give_end], newline)

        def _inject_box_element_ammo(match: re.Match[str]) -> str:
            indent = match.group("indent")
            ent = match.group("ent")
            weap = match.group("weap").strip()
            orig = match.group(0).rstrip("\r")
            ending = "\r" if match.group(0).endswith("\r") else ""
            return (
                f"{orig}{newline}"
                f"{indent}maps\\_bz_hooks::bz_normalize_weapon_stock( {ent}, {weap} );{newline}"
                f"{indent}if ( maps\\_bz_hooks::bz_elements_enabled() ) "
                f"{{ maps\\_bz_stations::bz_stations_normalize_box_element_ammo( {ent}, {weap} ); }}{ending}"
            )

        box_give_body = PAP_TAKE_GIVE_MAX_AMMO_RE.sub(_inject_box_element_ammo, box_give_body)
        text = text[: box_give_match.start()] + box_give_body + text[box_give_end:]

    text = inject_box_union_hooks(text, newline)
    return text.encode("latin1")


def _patch_stock_animation_gun_capture(text: str) -> str:
    # Perk bottles, knuckle crack and Bowie flourish remember a gun to switch
    # back to. Never save a temporary melee item, or leave its restore running.
    return re.sub(
        r"^(?P<indent>[ \t]*)gun\s*=\s*self\s+GetCurrentWeapon\(\s*\);",
        lambda m: (
            f"{m['indent']}gun = maps\\_bz_special_weapons::bz_special_weapon_handoff( "
            "self, self GetCurrentWeapon() );"
        ),
        text, flags=re.MULTILINE | re.IGNORECASE,
    )

def inject_zombiemode_bowie_hooks(script_bytes: bytes) -> bytes:
    text = script_bytes.decode("latin1")
    patched = _patch_stock_animation_gun_capture(text)
    if text == patched:
        raise ValueError("Could not locate gun capture in stock Bowie flourish")
    return patched.encode("latin1")


def inject_perk_row_layout_hooks(text: str, newline: str) -> str:
    """#384: re-pack the shared perk row after stock perk_hud_create() and perk_hud_destroy()."""
    for def_re in (PERK_HUD_CREATE_DEF_RE, PERK_HUD_DESTROY_DEF_RE):
        match = def_re.search(text)
        if match is None:
            continue
        next_fn = TOP_LEVEL_FUNC_DEF_RE.search(text, pos=match.end())
        end = next_fn.start() if next_fn is not None else len(text)
        body = text[match.start() : end]

        def _inject(m: re.Match[str]) -> str:
            orig = m.group(0).rstrip("\r")
            ending = "\r" if m.group(0).endswith("\r") else ""
            return f"{orig}{newline}{m['indent']}{PERK_ROW_LAYOUT_CALL}{ending}"

        body, hits = PERK_HUD_SET_RE.subn(_inject, body)
        if hits != 1:
            raise ValueError(f"Expected one self.perk_hud[ perk ] assignment in {match.group(0).split('(')[0]}(), got {hits}")
        text = text[: match.start()] + body + text[end:]
    return text


# #384 (test profile only): every staged script line that makes a HUD element also records it in a level-wide
# census, so maps\_bzt_agent can count the live elements each client is sent against WaW's 31-element cap.
# The census is inline (no function, no cross-file reference) so it also catches elements made before the
# agent starts. Owner: the client for a client element, ``level`` for an element every client gets.
HUD_CENSUS_REPORT_NAME = "bzt_hud_census.json"
# Census sites of the last test-profile staging; dist/test/bzt_hud_census.json maps probe site labels to lines.
LAST_HUD_CENSUS_REPORT: dict[str, dict[str, object]] = {}
HUD_CENSUS_SITE_RE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<lhs>[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*|\[[^\]\n;]*\])*)[ \t]*=[ \t]*"
    r"(?:(?P<caller>[A-Za-z_][A-Za-z0-9_.]*)[ \t]+)?(?:maps\\_hud_util::)?"
    r"(?P<fn>NewClientHudElem|NewHudElem|NewScoreHudElem|NewTeamHudElem|create_simple_hud|createFontString|createIcon"
    r"|createBar|createPrimaryProgressBar|createPrimaryProgressBarText|createTimer)"
    r"[ \t]*\((?P<args>[^;\n]*)\)[ \t]*;[^\r\n]*?(?P<cr>\r?)$",
    re.MULTILINE | re.IGNORECASE,
)
HUD_CENSUS_BRACELESS_RE = re.compile(r"^\s*(?:if|else|for|while)\b")
HUD_UTIL_BAR_FNS = frozenset({"createbar", "createprimaryprogressbar"})


def _hud_census_args(args: str) -> list[str]:
    out, depth, cur = [], 0, ""
    for ch in args:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def _hud_census_owner(fn: str, caller: str | None, args: list[str]) -> str:
    fn = fn.lower()
    if fn in ("newclienthudelem", "newscorehudelem"):
        return args[0] if args else "level"
    if fn == "create_simple_hud":
        return args[0] if args else "level"
    if fn in ("newhudelem", "newteamhudelem"):
        return "level"
    # _hud_util helpers: an explicit player (3rd argument of createFontString), else the calling client,
    # else every client (an upper bound).
    if fn == "createfontstring" and len(args) >= 3:
        return args[2]
    if caller and caller.lower() != "level":
        return caller
    return "level"


def _hud_census_record(elem: str, owner: str, site_expr: str) -> str:
    return (
        f"level.bzt_hud_elem[level.bzt_hud_n] = {elem}; level.bzt_hud_owner[level.bzt_hud_n] = {owner}; "
        f'level.bzt_hud_site[level.bzt_hud_n] = {site_expr}; level.bzt_hud_n++;'
    )


def inject_hud_census(text: str, site_stem: str) -> tuple[str, int, list[int]]:
    """Return (text, census sites, braced line numbers). A site that is the body of a brace-less
    if/else/for/while becomes one braced block with its census, so the control flow is unchanged."""
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.split("\n")
    hits = 0
    braced: list[int] = []

    def _inject(m: re.Match[str]) -> str:
        nonlocal hits
        line_no = m.string.count("\n", 0, m.start()) + 1
        prev = ""
        for back in range(line_no - 2, -1, -1):
            code = lines[back].split("//", 1)[0].strip()
            if code:
                prev = code
                break
        hits += 1
        lhs = m["lhs"]
        args = _hud_census_args(m["args"])
        owner = _hud_census_owner(m["fn"], m["caller"], args)
        # Share one literal per file. Unique labels for every constructor
        # consume scarce script strings even on maps that never use them.
        site = f'"{site_stem}@" + {line_no}'
        record = _hud_census_record(lhs, owner, site)
        if m["fn"].lower() in HUD_UTIL_BAR_FNS:
            bar = _hud_census_record(lhs + ".bar", owner, site + ' + "b"')
            record += f" if ( IsDefined( {lhs}.bar ) ) {{ {bar} }}"
        census = (
            'if ( GetDvarInt( "bzt_agent" ) == 1 ) { if ( !IsDefined( level.bzt_hud_n ) ) { level.bzt_hud_n = 0; '
            "level.bzt_hud_elem = []; level.bzt_hud_owner = []; level.bzt_hud_site = []; } "
            f"if ( IsDefined( {lhs} ) ) {{ {record} }} }}"
        )
        orig = m.group(0)[: len(m.group(0)) - len(m["cr"])]
        if HUD_CENSUS_BRACELESS_RE.match(prev) and not prev.endswith(("{", "}", ";")):
            braced.append(line_no)
            return f"{m['indent']}{{ {orig[len(m['indent']):]} {census} }}{m['cr']}"
        return f"{orig}{newline}{m['indent']}{census}{m['cr']}"

    return HUD_CENSUS_SITE_RE.sub(_inject, text), hits, braced


HUD_CENSUS_PREFIX = 'if ( GetDvarInt( "bzt_agent" ) == 1 ) { if ( !IsDefined( level.bzt_hud_n ) )'
HUD_CENSUS_LINE_RE = re.compile(r"\r?\n[ \t]*" + re.escape(HUD_CENSUS_PREFIX) + r"[^\r\n]*")
HUD_CENSUS_BRACED_RE = re.compile(r"\{ (?P<stmt>[^{}\r\n]*;[ \t]*) " + re.escape(HUD_CENSUS_PREFIX) + r"[^\r\n]*\} \}(?=\r?$)",
                                  re.MULTILINE)


def strip_hud_census(text: str) -> str:
    """The script as staged before inject_hud_census (profile comparisons ignore the test-only census)."""
    text = HUD_CENSUS_BRACED_RE.sub(lambda m: m["stmt"], text)
    return HUD_CENSUS_LINE_RE.sub("", text)


def instrument_staged_hud_census(stage_dir: Path) -> dict[str, dict[str, object]]:
    """Test profile only: add the HUD census to every staged maps/*.gsc. Returns per-file site counts."""
    report: dict[str, dict[str, object]] = {}
    for path in sorted((stage_dir / "maps").rglob("*.gsc")):
        if path.name.startswith("_bzt_"):
            continue
        text = path.read_bytes().decode("latin1")
        stem = path.stem.lstrip("_")
        patched, hits, braced = inject_hud_census(text, stem)
        if hits:
            report[path.relative_to(stage_dir).as_posix()] = {"sites": hits, "braced": braced}
        if patched != text:
            path.write_bytes(patched.encode("latin1"))
    return report


def inject_zombiemode_perks_hooks(
    script_bytes: bytes,
    *,
    rewire_weapons_module: str | None = None,
) -> bytes:
    """Patch stock _zombiemode_perks.gsc with dynamic weapon cap and unified maxhealth recompute."""
    text = script_bytes.decode("latin1")
    newline = "\r\n" if "\r\n" in text else "\n"

    text, cap_count = _replace_weapon_cap_checks(text)
    health_hooks = 0

    # Inject guarded bz_recompute_player_max_health right after stock Juggernog health assignment
    def _inject_after_jugg(match: re.Match[str]) -> str:
        nonlocal health_hooks
        health_hooks += 1
        indent = match.group("indent")
        ent = match.group("ent")
        orig = match.group(0).rstrip("\r")
        ending = "\r" if match.group(0).endswith("\r") else ""
        return (
            f"{orig}{newline}"
            f"{indent}if ( maps\\_bz_hooks::bz_enabled() ){newline}"
            f"{indent}{{{newline}"
            f"{indent}\tmaps\\_bz_hooks::bz_recompute_player_max_health( {ent} );{newline}"
            f"{indent}}}{ending}"
        )

    text = JUGG_HEALTH_BLOCK_RE.sub(_inject_after_jugg, text)

    # Inject guarded bz_recompute_player_max_health right after stock perk loss reset (maxhealth = 100)
    def _inject_after_reset(match: re.Match[str]) -> str:
        nonlocal health_hooks
        health_hooks += 1
        indent = match.group("indent")
        ent = match.group("ent")
        orig = match.group(0).rstrip("\r")
        ending = "\r" if match.group(0).endswith("\r") else ""
        return (
            f"{orig}{newline}"
            f"{indent}if ( maps\\_bz_hooks::bz_enabled() ){newline}"
            f"{indent}{{{newline}"
            f"{indent}\tmaps\\_bz_hooks::bz_recompute_player_max_health( {ent} );{newline}"
            f"{indent}}}{ending}"
        )

    text = PERK_RESET_HEALTH_RE.sub(_inject_after_reset, text)

    if cap_count == 0 and health_hooks == 0:
        raise ValueError(
            "Expected at least 1 weapon-cap or maxhealth hook site in _zombiemode_perks.gsc"
        )

    text = _patch_stock_animation_gun_capture(text)
    text = inject_perk_row_layout_hooks(text, newline)

    # Der Riese native Pack-a-Punch console hooks (only when vending_upgrade() exists,
    # so Verruckt & Shi No Numa _zombiemode_perks.gsc patch cleanly without error).
    vu_match = VENDING_UPGRADE_DEF_RE.search(text)
    if vu_match is not None:
        next_fn = TOP_LEVEL_FUNC_DEF_RE.search(text, pos=vu_match.end())
        vu_end = next_fn.start() if next_fn is not None else len(text)
        vu_body = text[vu_match.start() : vu_end]

        def _inject_after_pap_flag(match: re.Match[str]) -> str:
            indent = match.group("indent")
            orig = match.group(0).rstrip("\r")
            ending = "\r" if match.group(0).endswith("\r") else ""
            return (
                f"{orig}{newline}"
                f"{indent}if ( maps\\_bz_hooks::bz_pap_enabled() ) "
                f"{{ level.bz_native_pap_unlocked = true; level.bz_native_pap_unlock_hook_fired = true; }}{ending}"
            )

        vu_body = PAP_FLAG_WAIT_RE.sub(_inject_after_pap_flag, vu_body, count=1)

        def _inject_before_pap_guard(match: re.Match[str]) -> str:
            indent = match.group("indent")
            orig = match.group(0)
            return (
                f"{indent}if ( maps\\_bz_special_weapons::bz_special_has_borrowed_weapon( player ) ){newline}"
                f"{indent}{{{newline}{indent}\tcontinue;{newline}{indent}}}{newline}"
                f"{indent}if ( maps\\_bz_hooks::bz_pap_enabled() && "
                f"maps\\_bz_pap::bz_pap_try_native_console_upgrade( self, player, current_weapon, perk_machine, packa_rollers ) ){newline}"
                f"{indent}{{{newline}"
                f"{indent}\tcontinue;{newline}"
                f"{indent}}}{newline}"
                f"{orig}"
            )

        vu_body, guard_hits = PAP_UPGRADE_GUARD_RE.subn(_inject_before_pap_guard, vu_body, count=1)
        if guard_hits != 1:
            raise ValueError(
                "Could not locate zombie_include_weapons upgrade guard inside vending_upgrade() "
                "in _zombiemode_perks.gsc"
            )

        def _inject_busy_start(match: re.Match[str]) -> str:
            indent = match.group("indent")
            orig = match.group(0).rstrip("\r")
            ending = "\r" if match.group(0).endswith("\r") else ""
            return (
                f"{orig}{newline}"
                f"{indent}if ( maps\\_bz_hooks::bz_pap_enabled() ) "
                f"{{ self.bz_pap_stock_busy = true; }}{ending}"
            )

        def _inject_busy_end(match: re.Match[str]) -> str:
            indent = match.group("indent")
            orig = match.group(0).rstrip("\r")
            ending = "\r" if match.group(0).endswith("\r") else ""
            return (
                f"{orig}{newline}"
                f"{indent}if ( maps\\_bz_hooks::bz_pap_enabled() ) "
                f"{{ self.bz_pap_stock_busy = false; }}{ending}"
            )

        vu_body = PAP_STOCK_BUSY_START_RE.sub(_inject_busy_start, vu_body)
        vu_body = PAP_STOCK_BUSY_END_RE.sub(_inject_busy_end, vu_body)
        text = text[: vu_match.start()] + vu_body + text[vu_end:]

        # Hook wait_for_player_to_take() across ALL pickup branches (weapon_give at cap AND
        # GiveMaxAmmo/GiveWeapon below cap) so picking up a native *_upgraded weapon refreshes
        # reserve ammo & HUD regardless of current primary weapon count.
        take_match = WAIT_FOR_PLAYER_TAKE_DEF_RE.search(text)
        if take_match is not None:
            next_take_fn = TOP_LEVEL_FUNC_DEF_RE.search(text, pos=take_match.end())
            take_end = next_take_fn.start() if next_take_fn is not None else len(text)
            take_body = text[take_match.start() : take_end]

            def _inject_after_take(match: re.Match[str]) -> str:
                indent = match.group("indent")
                ent = match.group("ent")
                weap = match.group("weap").strip()
                orig = match.group(0).rstrip("\r")
                ending = "\r" if match.group(0).endswith("\r") else ""
                return (
                    f"{orig}{newline}"
                    f"{indent}maps\\_bz_hooks::bz_normalize_weapon_stock( {ent}, {weap} );{newline}"
                    f"{indent}if ( maps\\_bz_hooks::bz_pap_enabled() ) "
                    f"{{ maps\\_bz_pap::bz_pap_on_native_weapon_taken( {ent}, {weap} ); }}{ending}"
                )

            take_body = PAP_TAKE_GIVE_WEAPON_RE.sub(
                lambda m: (
                    f"{m['indent']}maps\\_bz_special_weapons::bz_special_weapon_handoff( "
                    f"{m['ent']}, {m['ent']} GetCurrentWeapon() );{newline}{m[0]}"
                ), take_body,
            )
            take_body, wg_hits = PAP_TAKE_WEAPON_GIVE_RE.subn(_inject_after_take, take_body)
            take_body, gma_hits = PAP_TAKE_GIVE_MAX_AMMO_RE.subn(_inject_after_take, take_body)
            gw_hits = 0
            if gma_hits == 0:
                take_body, gw_hits = PAP_TAKE_GIVE_WEAPON_RE.subn(_inject_after_take, take_body)
            take_hits = wg_hits + gma_hits + gw_hits
            if take_hits == 0:
                raise ValueError(
                    "Could not locate GiveMaxAmmo/GiveWeapon/weapon_give inside "
                    "wait_for_player_to_take() in _zombiemode_perks.gsc"
                )
            text = text[: take_match.start()] + take_body + text[take_end:]

    text = _rewire_stock_module_refs(
        text,
        rewire_weapons_module=rewire_weapons_module,
    )
    return text.encode("latin1")


def inject_zombiemode_dogs_hooks(
    script_bytes: bytes,
    *,
    rewire_weapons_module: str | None = None,
    rewire_powerups_module: str | None = None,
) -> bytes:
    """Patch stock maps/_zombiemode_dogs.gsc to keep bz_spawning_dog set through Show().

    Stock dog_spawn_fx() clears ignoreall and calls stop_magic_bullet_shield(), then waits
    100 ms before calling show(). Setting bz_spawning_dog=true on hide() and right before
    stop_magic_bullet_shield() and clearing it right after show() guarantees Base Zombies
    combat/CC effects never hit a still-hidden Hellhound during that 100 ms window.
    """
    text = script_bytes.decode("latin1")
    newline = "\r\n" if "\r\n" in text else "\n"

    def _inject_after_hide(match: re.Match[str]) -> str:
        indent = match.group("indent")
        ent = match.group("ent")
        orig = match.group(0).rstrip("\r")
        ending = "\r" if match.group(0).endswith("\r") else ""
        return (
            f"{orig}{newline}"
            f"{indent}if ( maps\\_bz_hooks::bz_enabled() ) {{ {ent}.bz_spawning_dog = true; }}{ending}"
        )

    def _inject_before_stop_shield(match: re.Match[str]) -> str:
        indent = match.group("indent")
        ent = match.group("ent")
        orig = match.group(0)
        return (
            f"{indent}if ( maps\\_bz_hooks::bz_enabled() ) {{ {ent}.bz_spawning_dog = true; }}{newline}"
            f"{orig}"
        )

    def _inject_after_show(match: re.Match[str]) -> str:
        indent = match.group("indent")
        ent = match.group("ent")
        orig = match.group(0).rstrip("\r")
        ending = "\r" if match.group(0).endswith("\r") else ""
        return (
            f"{orig}{newline}"
            f"{indent}if ( maps\\_bz_hooks::bz_enabled() ) {{ {ent}.bz_spawning_dog = false; }}{ending}"
        )

    text, _hide_hits = DOG_HIDE_RE.subn(_inject_after_hide, text)
    text, stop_hits = DOG_STOP_SHIELD_RE.subn(_inject_before_stop_shield, text)
    text, show_hits = DOG_SHOW_RE.subn(_inject_after_show, text)
    if stop_hits == 0 or show_hits == 0:
        raise ValueError(
            f"Could not locate stop_magic_bullet_shield()/show() spawn markers in _zombiemode_dogs.gsc "
            f"(stop_hits={stop_hits}, show_hits={show_hits})"
        )
    text = _rewire_stock_module_refs(
        text,
        rewire_weapons_module=rewire_weapons_module,
        rewire_powerups_module=rewire_powerups_module,
    )
    return text.encode("latin1")


FULL_AMMO_POWERUP_DEF_RE = re.compile(
    r"^[ \t]*full_ammo_powerup\s*\([^)]*\)\s*\{",
    re.MULTILINE,
)


def _find_matching_close_brace(text: str, open_brace_idx: int) -> int:
    """Return index of the matching '}' for text[open_brace_idx] == '{', skipping comments/strings."""
    depth = 0
    i = open_brace_idx
    n = len(text)
    in_string = False
    while i < n:
        ch = text[i]
        if in_string:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_string = False
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            nl = text.find("\n", i + 2)
            i = n if nl == -1 else nl + 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            end = text.find("*/", i + 2)
            if end == -1:
                break
            i = end + 2
            continue
        if ch == '"':
            in_string = True
            i += 1
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def patch_powerup_pause(script: bytes) -> bytes:
    """Stop blinking and expiry during the hold, including the long initial wait."""
    def patch(match: re.Match[bytes]) -> bytes:
        body = re.sub(
            rb"(?im)^([ \t]*)wait\s+15\s*;",
            rb"\1for ( coop_tick = 0; coop_tick < 15; coop_tick++ ) { wait 1; "
            rb"while ( IsDefined( level.coop_held ) ) { wait( 0.05 ); } }",
            match[0],
        )
        return re.sub(rb"(?im)^([ \t]*)(wait\s+0\.\d+\s*;)",
                      rb"\1\2 while ( IsDefined( level.coop_held ) ) { wait( 0.05 ); }", body)
    return re.sub(rb"(?ims)^powerup_timeout\(\s*\)\s*\{.*?^\}", patch, script)


def inject_zombiemode_powerups_hooks(
    script_bytes: bytes,
    *,
    rewire_weapons_module: str | None = None,
    rewire_dogs_module: str | None = None,
    rewire_powerups_module: str | None = None,
) -> bytes:
    """Patch stock maps/_zombiemode_powerups.gsc so full_ammo_powerup notifies Base Zombies directly."""
    text = script_bytes.decode("latin1")
    newline = "\r\n" if "\r\n" in text else "\n"
    match = FULL_AMMO_POWERUP_DEF_RE.search(text)
    if match is None:
        raise ValueError("Could not locate full_ammo_powerup() in _zombiemode_powerups.gsc")
    close_idx = _find_matching_close_brace(text, match.end() - 1)
    if close_idx == -1:
        raise ValueError("Could not locate closing brace of full_ammo_powerup() in _zombiemode_powerups.gsc")

    hook = (
        f"{newline}"
        f"\tmaps\\_bz_hooks::bz_normalize_all_player_stocks();{newline}"
        f"\tif ( maps\\_bz_hooks::bz_enabled() ){newline}"
        f"\t{{{newline}"
        f"\t\tmaps\\_bz_hooks::bz_notify_all_players_max_ammo();{newline}"
        f"\t}}{newline}"
    )
    text = text[:close_idx] + hook + text[close_idx:]
    text = _rewire_stock_module_refs(
        text,
        rewire_weapons_module=rewire_weapons_module,
        rewire_dogs_module=rewire_dogs_module,
        rewire_powerups_module=rewire_powerups_module,
    )
    return text.encode("latin1")


POWERUP_DROP_DEF_RE = re.compile(r"^powerup_drop\s*\(\s*drop_point\s*\)\s*\{", re.MULTILINE)
POWERUP_ROLL_RE = re.compile(r"^(?P<indent>[ \t]*)rand_drop\s*=\s*randomint\(\s*100\s*\);", re.MULTILINE | re.IGNORECASE)
POWERUP_CAP_RE = re.compile(
    r"^(?P<indent>[ \t]*)if\s*\(\s*(?P<cond>level\.powerup_drop_count\s*(?:==|>=)\s*"
    r"level\.zombie_vars\[\"zombie_powerup_drop_max_per_round\"\])\s*\)",
    re.MULTILINE,
)
POWERUP_COUNT_RE = re.compile(r"^(?P<indent>[ \t]*)level\.powerup_drop_count\+\+;", re.MULTILINE)
SPAWNER_DROP_RE = re.compile(r"(?P<call>maps\\_zombiemode_powerups(?:_bz_\w+)?::powerup_drop\(\s*origin)\s*\)\s*;")


def inject_powerup_drop_hooks(script_bytes: bytes, map_name: str) -> bytes:
    """Let Base Zombies plan each stock powerup_drop(): per-killer cap and bonus drops (Lucky, #132).

    Classic Mode never sets the level function pointers, so it evaluates stock's own roll and cap
    condition. Enhanced Mode must use >=: three maps test the cap with ==, which a raised cap skips past.
    """
    text = script_bytes.decode("latin1")
    newline = "\r\n" if "\r\n" in text else "\n"
    definition = POWERUP_DROP_DEF_RE.search(text)
    close_idx = _find_matching_close_brace(text, definition.end() - 1) if definition else -1
    if definition is None or close_idx == -1:
        raise ValueError(f"Could not locate powerup_drop( drop_point ) in {map_name} _zombiemode_powerups.gsc")
    body = text[definition.start() : close_idx]

    def _after_roll(match: re.Match[str]) -> str:
        indent = match.group("indent")
        return newline.join(
            (
                match.group(0),
                f"{indent}bz_plan = undefined;",
                f"{indent}if ( IsDefined( level.bz_powerup_drop_plan_fn ) )",
                f"{indent}{{",
                f"{indent}\tbz_plan = [[ level.bz_powerup_drop_plan_fn ]]( rand_drop, bz_killer );",
                f"{indent}\trand_drop = bz_plan.rand_drop;",
                f"{indent}}}",
            )
        )

    def _cap(match: re.Match[str]) -> str:
        return (
            f"{match.group('indent')}if( ( !IsDefined( bz_plan ) && {match.group('cond')} ) || "
            f"( IsDefined( bz_plan ) && level.powerup_drop_count >= bz_plan.cap ) )"
        )

    def _after_count(match: re.Match[str]) -> str:
        indent = match.group("indent")
        return (
            f"{match.group(0)}{newline}{indent}if ( IsDefined( bz_plan ) ) "
            f"{{ [[ level.bz_powerup_dropped_fn ]]( bz_plan ); }}"
        )

    for label, pattern, repl in (
        ("signature", re.compile(r"\(\s*drop_point\s*\)"), "(drop_point, bz_killer)"),
        ("roll", POWERUP_ROLL_RE, _after_roll),
        ("round cap", POWERUP_CAP_RE, _cap),
        ("drop count", POWERUP_COUNT_RE, _after_count),
    ):
        hits = len(pattern.findall(body))
        if hits != 1:
            raise ValueError(f"Expected exactly 1 powerup_drop() {label} in {map_name}, found {hits}")
        body = pattern.sub(repl, body)
    return (text[: definition.start()] + body + text[close_idx:]).encode("latin1")


EXTRA_POWERUPS_INIT_RE = re.compile(r"^init_powerups\s*\(\s*\)\s*\{", re.MULTILINE)
EXTRA_POWERUPS_RANDOMIZE_RE = re.compile(r"^(?P<indent>[ \t]*)randomize_powerups\s*\(\s*\)\s*;", re.MULTILINE)
EXTRA_POWERUPS_GRAB_RE = re.compile(r"^powerup_grab\s*\(\s*\)\s*\{", re.MULTILINE)
EXTRA_POWERUPS_DEFAULT_RE = re.compile(r"^(?P<indent>[ \t]*)default\s*:", re.MULTILINE)
EXTRA_POWERUPS_SPECIAL_RE = re.compile(r"^special_drop_setup\s*\(\s*\)\s*\{", re.MULTILINE)
EXTRA_POWERUPS_SPECIAL_NUKE_RE = re.compile(r"^(?P<indent>[ \t]*)case\s+\"nuke\"\s*:", re.MULTILINE)
EXTRA_POWERUPS_FUNCS = (
    "// Base Zombies ADR-0014 (#266): extra Power-ups listed by maps\\_bz_powerups' pre_init hook in",
    "// Enhanced Mode, Zombie Gauntlet and Roguelite. Classic Mode never sets level.bz_extra_powerups, so",
    "// the stock pool is untouched. Each joins through stock add_zombie_powerup(): equal weight, the stock",
    "// per-round cap and the stock powerup_on glow. The hint is a placeholder (stock Carpenter reuses the",
    "// same string); maps\\_bz_powerups draws its own text.",
    "bz_register_extra_powerups()",
    "{",
    "\tif ( !IsDefined( level.bz_extra_powerups ) )",
    "\t{",
    "\t\treturn;",
    "\t}",
    "\tfor ( bz_i = 0; bz_i < level.bz_extra_powerups.size; bz_i++ )",
    "\t{",
    "\t\tbz_spec = level.bz_extra_powerups[bz_i];",
    "\t\tif ( IsDefined( level.zombie_include_powerups ) )",
    "\t\t{",
    "\t\t\tlevel.zombie_include_powerups[bz_spec.name] = true;",
    "\t\t}",
    "\t\tadd_zombie_powerup( bz_spec.name, bz_spec.model, &\"ZOMBIE_POWERUP_MAX_AMMO\" );",
    "\t}",
    "\tlevel.bz_powerup_force_drop_fn = ::bz_force_powerup_drop;",
    "\tlevel.bz_powerup_score_hud_fn = maps\\_zombiemode_score::set_player_score_hud;",
    "}",
    "",
    "// One drop of a registered Power-up outside the per-round cap (maps\\_bz_powerups::bz_drop_bonus_points).",
    "bz_force_powerup_drop( drop_point, powerup_name )",
    "{",
    "\tif ( !IsDefined( level.zombie_powerups ) || !IsDefined( level.zombie_powerups[powerup_name] ) )",
    "\t{",
    "\t\treturn undefined;",
    "\t}",
    "\tstruct = level.zombie_powerups[powerup_name];",
    "\tpowerup = Spawn( \"script_model\", drop_point + ( 0, 0, 40 ) );",
    "\tpowerup SetModel( struct.model_name );",
    "\tplaysoundatposition( \"spawn_powerup\", powerup.origin );",
    "\tpowerup.powerup_name = struct.powerup_name;",
    "\tpowerup.hint = struct.hint;",
    "\tif ( IsDefined( struct.fx ) )",
    "\t{",
    "\t\tpowerup.fx = struct.fx;",
    "\t}",
    "\tpowerup PlayLoopSound( \"spawn_powerup_loop\" );",
    "\tpowerup thread powerup_timeout();",
    "\tpowerup thread powerup_wobble();",
    "\tpowerup thread powerup_grab();",
    "\treturn powerup;",
    "}",
)


def _function_span(text: str, definition_re: re.Pattern[str]) -> tuple[int, int] | None:
    """(start, index of the closing brace) of the one top-level function the pattern names."""
    found = list(definition_re.finditer(text))
    if len(found) != 1:
        return None
    close_idx = _find_matching_close_brace(text, found[0].end() - 1)
    if close_idx == -1:
        return None
    return found[0].start(), close_idx


def inject_extra_powerup_hooks(script_bytes: bytes, map_name: str) -> bytes:
    """Let Base Zombies add Power-ups to a map's stock pool (Bonus Points, ADR-0014, #266).

    init_powerups() registers level.bz_extra_powerups through the stock add_zombie_powerup() before the
    pool is first shuffled; powerup_grab() hands those names to level.bz_powerup_grab_fn; Der Riese's
    teleporter special_drop_setup() treats them like a plain Power-up instead of its "nothing" default.
    """
    text = script_bytes.decode("latin1")
    newline = "\r\n" if "\r\n" in text else "\n"

    span = _function_span(text, EXTRA_POWERUPS_INIT_RE)
    if span is None:
        raise ValueError(f"Could not locate init_powerups() in {map_name} _zombiemode_powerups.gsc")
    body = text[span[0] : span[1]]
    first = EXTRA_POWERUPS_RANDOMIZE_RE.search(body)
    if first is None:
        raise ValueError(f"Could not locate randomize_powerups() in {map_name} init_powerups()")
    body = body[: first.start()] + f"{first.group('indent')}bz_register_extra_powerups();{newline}" + body[first.start() :]
    text = text[: span[0]] + body + text[span[1] :]

    span = _function_span(text, EXTRA_POWERUPS_GRAB_RE)
    if span is None:
        raise ValueError(f"Could not locate powerup_grab() in {map_name} _zombiemode_powerups.gsc")
    body = text[span[0] : span[1]]
    defaults = list(EXTRA_POWERUPS_DEFAULT_RE.finditer(body))
    if len(defaults) != 1:
        raise ValueError(f"Expected exactly 1 default: in {map_name} powerup_grab(), found {len(defaults)}")
    indent = defaults[0].group("indent")
    case = newline.join(
        (
            f'{indent}case "bonus_points":',
            f"{indent}\tif ( IsDefined( level.bz_powerup_grab_fn ) )",
            f"{indent}\t{{",
            f"{indent}\t\tlevel thread [[ level.bz_powerup_grab_fn ]]( self.powerup_name, self.origin, players[i] );",
            f"{indent}\t}}",
            f"{indent}\tbreak;",
            "",
        )
    )
    body = body[: defaults[0].start()] + case + body[defaults[0].start() :]
    text = text[: span[0]] + body + text[span[1] :]

    span = _function_span(text, EXTRA_POWERUPS_SPECIAL_RE)
    if span is not None:
        body = text[span[0] : span[1]]
        nukes = list(EXTRA_POWERUPS_SPECIAL_NUKE_RE.finditer(body))
        if len(nukes) != 1:
            raise ValueError(f'Expected exactly 1 case "nuke": in {map_name} special_drop_setup(), found {len(nukes)}')
        insert = f'{nukes[0].group(0)}{newline}{nukes[0].group("indent")}case "bonus_points":'
        body = body[: nukes[0].start()] + insert + body[nukes[0].end() :]
        text = text[: span[0]] + body + text[span[1] :]

    text = text.rstrip("\r\n") + newline + newline + newline.join(EXTRA_POWERUPS_FUNCS) + newline
    return text.encode("latin1")


# Base Zombies ADR-0013 (#268): the Pack Leader is a "boss_zombie". Der Riese's 1.7 scripts already treat
# that animname as a boss; Shi No Numa's 2008 scripts have no such branch, so its staged copies get Der
# Riese's: the Nuke and the Insta-Kill skip a boss, the Hellhound Round's enemy count leaves it out, and the
# Hellhound Round schedule lives in level.next_dog_round, where Zombie Gauntlet's compute_next_dog_round
# writes it. Stock spawns no "boss_zombie" and nothing writes level.next_dog_round in Classic Mode, so
# Classic play is unchanged. (The Wunderwaffe already runs Der Riese's _zombiemode_tesla.gsc on both maps.)
PACK_LEADER_BACKPORT_MAPS = ("nazi_zombie_sumpf",)

BOSS_NUKE_DEF_RE = re.compile(r"^nuke_powerup\s*\(\s*drop_item\s*\)\s*\{", re.MULTILINE)
BOSS_NUKE_SHIELD_RE = re.compile(
    r"^(?P<indent>[ \t]*)if\s*\(\s*is_magic_bullet_shield_enabled\(\s*zombies\[i\]\s*\)\s*\)", re.MULTILINE
)
BOSS_INSTAKILL_DEF_RE = re.compile(r"^check_for_instakill\s*\(\s*player\s*\)\s*\{", re.MULTILINE)
BOSS_INSTAKILL_SHIELD_RE = re.compile(
    r"^(?P<indent>[ \t]*)if\s*\(\s*is_magic_bullet_shield_enabled\(\s*self\s*\)\s*\)", re.MULTILINE
)
HOUND_ROUND_TRACKER_DEF_RE = re.compile(r"^dog_round_tracker\s*\(\s*\)\s*\{", re.MULTILINE)
HOUND_ROUND_LOCAL_NEXT_RE = re.compile(r"(?<![\w.])next_dog_round\b")
HOUND_ROUND_FIRST_RE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<stmt>level\.next_dog_round\s*=\s*randomintrange\(\s*5\s*,\s*8\s*\)\s*;)",
    re.MULTILINE | re.IGNORECASE,
)
HOUND_ROUND_ENEMY_COUNT_RE = re.compile(r"\bget_enemy_count\(\s*\)")
HOUND_ROUND_ENEMY_COUNT_FUNC = (
    "// Base Zombies ADR-0013 (#268): Der Riese's enemy count, which leaves a \"boss_zombie\" out, so",
    "// the Pack Leader neither takes a Hellhound's spawn slot nor counts as a hound still alive.",
    "bz_hound_round_enemy_count()",
    "{",
    "\tcount = 0;",
    "\tenemies = GetAiSpeciesArray( \"axis\", \"all\" );",
    "\tfor( i = 0; i < enemies.size; i++ )",
    "\t{",
    "\t\tif( !IsDefined( enemies[i].animname ) || enemies[i].animname != \"boss_zombie\" )",
    "\t\t{",
    "\t\t\tcount++;",
    "\t\t}",
    "\t}",
    "\treturn count;",
    "}",
)


def _insert_boss_skip(
    text: str, def_re: re.Pattern[str], shield_re: re.Pattern[str], ent: str, exit_stmt: str, label: str
) -> str:
    newline = "\r\n" if "\r\n" in text else "\n"
    span = _function_span(text, def_re)
    if span is None:
        raise ValueError(f"Could not locate {label}() in _zombiemode_powerups.gsc")
    body = text[span[0] : span[1]]
    shields = list(shield_re.finditer(body))
    if len(shields) != 1:
        raise ValueError(f"Expected exactly 1 magic bullet shield check in {label}(), found {len(shields)}")
    indent = shields[0].group("indent")
    skip = newline.join(
        (
            f'{indent}if( IsDefined( {ent}.animname ) && {ent}.animname == "boss_zombie" )',
            f"{indent}{{",
            f"{indent}\t{exit_stmt}",
            f"{indent}}}",
            "",
            "",
        )
    )
    body = body[: shields[0].start()] + skip + body[shields[0].start() :]
    return text[: span[0]] + body + text[span[1] :]


def inject_boss_powerup_exemptions(script_bytes: bytes, map_name: str) -> bytes:
    """Der Riese's "boss_zombie" skips in nuke_powerup() and check_for_instakill() (#268, Shi No Numa)."""
    text = script_bytes.decode("latin1")
    if "boss_zombie" in text:
        raise ValueError(f"{map_name} _zombiemode_powerups.gsc already has a boss_zombie branch")
    text = _insert_boss_skip(text, BOSS_NUKE_DEF_RE, BOSS_NUKE_SHIELD_RE, "zombies[i]", "continue;", "nuke_powerup")
    text = _insert_boss_skip(
        text, BOSS_INSTAKILL_DEF_RE, BOSS_INSTAKILL_SHIELD_RE, "self", "return;", "check_for_instakill"
    )
    return text.encode("latin1")


def inject_hound_round_boss_parity(script_bytes: bytes, map_name: str) -> bytes:
    """Der Riese's Hellhound Round rules in a 2008 _zombiemode_dogs.gsc (#268, Shi No Numa).

    dog_round_tracker() keeps its schedule in level.next_dog_round (first round 5-7 unless already set),
    and the dog-round enemy count leaves a "boss_zombie" out.
    """
    text = script_bytes.decode("latin1")
    newline = "\r\n" if "\r\n" in text else "\n"
    if "boss_zombie" in text or "level.next_dog_round" in text:
        raise ValueError(f"{map_name} _zombiemode_dogs.gsc already has Der Riese's Hellhound Round rules")

    span = _function_span(text, HOUND_ROUND_TRACKER_DEF_RE)
    if span is None:
        raise ValueError(f"Could not locate dog_round_tracker() in {map_name} _zombiemode_dogs.gsc")
    body = text[span[0] : span[1]]
    body, hits = HOUND_ROUND_LOCAL_NEXT_RE.subn("level.next_dog_round", body)
    if hits < 3:
        raise ValueError(f"Expected the local next_dog_round in {map_name} dog_round_tracker(), found {hits}")
    firsts = list(HOUND_ROUND_FIRST_RE.finditer(body))
    if len(firsts) != 1:
        raise ValueError(f"Expected exactly 1 first Hellhound Round roll in {map_name}, found {len(firsts)}")
    first = firsts[0]
    guarded = f"{first.group('indent')}if ( !IsDefined( level.next_dog_round ) ) {{ {first.group('stmt')} }}"
    body = body[: first.start()] + guarded + body[first.end() :]
    text = text[: span[0]] + body + text[span[1] :]

    text, hits = HOUND_ROUND_ENEMY_COUNT_RE.subn("bz_hound_round_enemy_count()", text)
    if hits != 2:
        raise ValueError(f"Expected 2 get_enemy_count() calls in {map_name} _zombiemode_dogs.gsc, found {hits}")
    text = text.rstrip("\r\n") + newline + newline + newline.join(HOUND_ROUND_ENEMY_COUNT_FUNC) + newline
    return text.encode("latin1")


SPAWNER_PLAYER_PATH_LOG = 'debug_print( "Zombie couldn\'t path to player at origin: " + self.favoriteenemy.origin'

SPAWNER_STOCK_GUARDS = (
    # Shi No Numa / Der Riese: the target can disappear during the bad_path
    # wait (seen after Second Chance). Take the stock no-target exit before
    # reading its location for the diagnostic or fetching its breadcrumbs.
    (
        SPAWNER_PLAYER_PATH_LOG,
        "if ( !IsDefined( self.favoriteenemy ) ) { self.zombie_path_timer = 0; return; } " + SPAWNER_PLAYER_PATH_LOG,
    ),
    # Nacht / Verrückt instead read the target in the loop condition. Recheck
    # after each wait and use their existing invalid-enemy path to retry.
    (
        "for( i = 0; i < self.favoriteenemy.zombie_breadcrumbs.size; i++ )",
        "for( i = 0; IsDefined( self.favoriteenemy ) && i < self.favoriteenemy.zombie_breadcrumbs.size; i++ )",
    ),
    (
        "self jitter_enemies_bad_breadcrumbs( i );",
        "if ( IsDefined( self.favoriteenemy ) ) self jitter_enemies_bad_breadcrumbs( i );",
    ),
    (
        "if( enemy_is_not_valid )",
        "if( enemy_is_not_valid || !IsDefined( self.favoriteenemy ) )",
    ),
    # Shi No Numa / Der Riese: zombie_follow_enemy() reads self.favoriteenemy.on_zipline while the
    # zombie has no enemy yet (145 runtime errors in the Playtest 3 host log).
    (
        "isDefined(self.favoriteenemy.on_zipline)",
        "isDefined(self.favoriteenemy) && isDefined(self.favoriteenemy.on_zipline)",
    ),
    # zombie_death_event(): a zombie deleted on death has no origin (Verruckt, 11 errors).
    (
        'playsoundatposition ("death_vocals", zombie.origin);',
        'if ( IsDefined( zombie ) && IsDefined( zombie.origin ) ) playsoundatposition ("death_vocals", zombie.origin);',
    ),
)


def guard_spawner_stock_bugs(text: str) -> str:
    """Guard stock _zombiemode_spawner.gsc lines that raise script runtime errors."""
    for old, new in SPAWNER_STOCK_GUARDS:
        if text.count(old) > 1:
            raise ValueError(f"Expected at most 1 {old!r} in _zombiemode_spawner.gsc")
        text = text.replace(old, new)
    return text


def pack_agent_fields(source: bytes) -> bytes:
    """Share script strings for the test agent's wire labels on map reload."""
    # Keep source line numbers and the protocol intact. GetSubStr's end is
    # exclusive. Only field labels are eligible, never commands or assets.
    token = re.compile(rb'//[^\n]*|/\*[\s\S]*?\*/|"(?:[^"\\\n]|\\.)*"')
    fields = sorted({m[0][1:-1] for m in token.finditer(source)
                     if re.fullmatch(rb'";?[A-Za-z0-9_]+="', m[0])})
    replacements = {}
    while fields:
        block = bytearray()
        offsets = {}
        while fields and len(block) + len(fields[-1]) <= 128:
            field = fields.pop()
            offsets[field] = len(block)
            block.extend(field)
        if not offsets:
            raise ValueError("Oversized test agent field label")
        for field, start in offsets.items():
            replacements[b'"' + field + b'"'] = b'GetSubStr( "%s", %d, %d )' % (
                block, start, start + len(field))
    return token.sub(lambda m: replacements.get(m[0], m[0]), source)


def inject_factory_test_chase(text: str) -> str:
    """Let an explicitly arranged indoor zombie skip its exterior window route."""
    # Spawn callbacks can start before StalingradSpawn returns the new entity.
    # After one frame only that entity has the marker. Use the map's normal
    # targeting and attack logic once the test agent has teleported it.
    hook = r'''
    if ( IsDefined( level.bzt_combat_spawning ) )
    {
        wait( 0.05 );
    }
    if ( IsDefined( self.bzt_combat_chaser ) )
    {
        self notify( "no_rise" );
        self.bzt_combat_chaser = "ready";
        while ( self.bzt_combat_chaser == "ready" )
        {
            wait( 0.05 );
        }
        self zombie_setup_attack_properties();
        self thread find_flesh();
        return;
    }
'''
    start = r'(?m)^zombie_think\(\s*\)\s*\{\s*self endon\(\s*"death"\s*\);'
    result, hits = re.subn(start, lambda m: m[0] + hook, text)
    if hits != 1 or "bzt_combat_chaser" in text:
        raise ValueError("Expected one unpatched Der Riese zombie_think entry")
    return result


def inject_spawner_drop_killer(text: str, map_name: str) -> str:
    """Pass zombie_death_points()'s player to powerup_drop() so drops know whose kill it was (#132)."""
    text, hits = SPAWNER_DROP_RE.subn(r"\g<call>, player );", text)
    if hits != 1:
        raise ValueError(f"Expected exactly 1 powerup_drop( origin ) in {map_name} _zombiemode_spawner.gsc, found {hits}")
    return text


MONKEY_POI_FIND_FLESH_DEF_RE = re.compile(r"^find_flesh\(\s*\)[ \t]*\n\{", re.MULTILINE)
MONKEY_POI_PATHING_DEF_RE = re.compile(r"^zombie_pathing\(\s*\)[ \t]*\n\{", re.MULTILINE)
MONKEY_POI_FOLLOW_DEF_RE = re.compile(r"^zombie_follow_enemy\(\s*\)[ \t]*\n\{", re.MULTILINE)
MONKEY_POI_MARK = "// #398: Monkey Bomb point of interest"


def inject_monkey_poi_spawner_hooks(text: str, map_name: str) -> str:
    """Port Der Riese's Monkey Bomb lure into a map's staged _zombiemode_spawner (#398).

    Der Riese's find_flesh() asks get_zombie_point_of_interest() for a lure each pass and stores it in
    ``self.enemyoverride`` ([ goal, poi ]); zombie_follow_enemy() then walks to the goal, facing the monkey,
    with ignoreall set; and zombie_pathing() hands a goal it cannot reach back with invalidate_attractor_pos().
    The same three edits go into Nacht's, Verruckt's and Shi No Numa's own spawners, calling maps\\_bz_monkey's
    port of the point-of-interest code through level pointers (no cross-file reference). Without the pointers
    (Classic, or a level the port never initialised) ``zombie_poi`` stays undefined and every branch is stock:
    ``enemyoverride`` is never set, so the lured branches never run. Raises ValueError on stock drift.
    """
    newline = "\r\n" if "\r\n" in text else "\n"
    text = text.replace("\r\n", "\n")
    if MONKEY_POI_MARK in text:
        raise ValueError(f"{map_name} _zombiemode_spawner.gsc already carries the Monkey Bomb hooks")

    def edit(definition: re.Pattern[str], name: str, edits) -> None:
        nonlocal text
        heads = list(definition.finditer(text))
        if len(heads) != 1:
            raise ValueError(f"Expected one {name}() in {map_name} _zombiemode_spawner.gsc, found {len(heads)}")
        start = heads[0].end()
        end = _find_matching_close_brace(text, start - 1)
        body = text[start:end]
        for pattern, repl, label in edits:
            body, count = re.subn(pattern, repl, body, count=1, flags=re.MULTILINE)
            if count != 1:
                raise ValueError(f"No {label} in {name}() of {map_name} _zombiemode_spawner.gsc")
        text = text[:start] + body + text[end:]

    edit(MONKEY_POI_FIND_FLESH_DEF_RE, "find_flesh", (
        (
            r"^(?P<i>[ \t]+)players = get_players\(\);",
            lambda m: (
                f"{m['i']}{MONKEY_POI_MARK}: the lure Der Riese's find_flesh() reads before it picks a player.\n"
                f"{m['i']}zombie_poi = undefined;\n"
                f"{m['i']}if ( IsDefined( level.bz_monkey_poi_fn ) )\n{m['i']}{{\n"
                f"{m['i']}\tzombie_poi = self [[ level.bz_monkey_poi_fn ]]( self.origin );\n{m['i']}}}\n"
                f"{m[0]}"
            ),
            "players = get_players()",
        ),
        (r"if\(\s*!IsDefined\(\s*player\s*\)\s*\)", "if( !IsDefined( player ) && !IsDefined( zombie_poi ) )", "no-player check"),
        (
            r"^(?P<i>[ \t]+)self\.favoriteenemy = player;",
            lambda m: f"{m['i']}self.enemyoverride = zombie_poi;\n{m[0]}",
            "favoriteenemy assignment",
        ),
    ))
    edit(MONKEY_POI_PATHING_DEF_RE, "zombie_pathing", (
        (
            r"\A(?P<lead>(?:[ \t]*\n|[ \t]*(?:self|level)[ \t]+(?:endon|notify)\([^\n]*\);[ \t]*\n)+)",
            lambda m: (
                f"{m['lead']}"
                f"\t{MONKEY_POI_MARK}: Der Riese hands a goal it cannot reach back and picks again.\n"
                "\tif ( IsDefined( self.enemyoverride ) && IsDefined( self.enemyoverride[1] ) )\n\t{\n"
                "\t\tself thread zombie_follow_enemy();\n"
                "\t\tself waittill( \"bad_path\" );\n"
                "\t\tif ( IsDefined( self.enemyoverride ) && IsDefined( self.enemyoverride[1] ) && "
                "IsDefined( level.bz_monkey_invalidate_fn ) )\n\t\t{\n"
                "\t\t\tpoi = self.enemyoverride[1];\n"
                "\t\t\tself.enemyoverride = poi [[ level.bz_monkey_invalidate_fn ]]( self.enemyoverride, self );\n"
                "\t\t}\n"
                "\t\tself.zombie_path_timer = 0;\n"
                "\t\treturn;\n"
                "\t}\n"
            ),
            "leading endon block",
        ),
    ))
    edit(MONKEY_POI_FOLLOW_DEF_RE, "zombie_follow_enemy", (
        (
            r"^(?P<i>[ \t]+)if\(\s*IsDefined\(\s*self\.favoriteenemy\s*\)\s*\)\n(?P=i)\{\n"
            r"(?P=i)\tself SetGoalPos\(\s*self\.favoriteenemy\.origin\s*\);\n(?P=i)\}",
            lambda m: (
                f"{m['i']}{MONKEY_POI_MARK}: walk to the lure facing the monkey, ignoring players, as Der Riese does.\n"
                f"{m['i']}bz_lured = IsDefined( self.enemyoverride ) && IsDefined( self.enemyoverride[1] );\n"
                f"{m['i']}if ( !bz_lured && IsDefined( self.bz_monkey_lured ) )\n{m['i']}{{\n"
                f"{m['i']}\tself.bz_monkey_lured = undefined;\n"
                f"{m['i']}\tself.ignoreall = false;\n"
                f"{m['i']}\tself OrientMode( \"face default\" );\n{m['i']}}}\n"
                f"{m['i']}if ( bz_lured )\n{m['i']}{{\n"
                f"{m['i']}\tif ( DistanceSquared( self.origin, self.enemyoverride[0] ) > 1 )\n{m['i']}\t{{\n"
                f"{m['i']}\t\tself OrientMode( \"face motion\" );\n{m['i']}\t}}\n"
                f"{m['i']}\telse\n{m['i']}\t{{\n"
                f"{m['i']}\t\tself OrientMode( \"face point\", self.enemyoverride[1].origin );\n{m['i']}\t}}\n"
                f"{m['i']}\tself.ignoreall = true;\n"
                f"{m['i']}\tself.bz_monkey_lured = true;\n"
                f"{m['i']}\tself SetGoalPos( self.enemyoverride[0] );\n{m['i']}}}\n"
                f"{m['i']}else if( IsDefined( self.favoriteenemy ) )\n{m['i']}{{\n"
                f"{m['i']}\tself SetGoalPos( self.favoriteenemy.origin );\n{m['i']}}}"
            ),
            "favoriteenemy goal",
        ),
    ))
    return text.replace("\n", newline)


def inject_zombiemode_score_hooks(script_bytes: bytes, *, observe_combat: bool = False) -> bytes:
    """Patch stock _zombiemode_score.gsc with guarded bz_points_modify on all point awards."""
    text = script_bytes.decode("latin1")
    newline = "\r\n" if "\r\n" in text else "\n"

    # Guard DLC3-only zombie_powerup_insta_kill_on and omit DLC3-only achievement_notify
    # so the unified _zombiemode_score.gsc compiles and runs cleanly across all 4 stock maps.
    text = SCORE_INSTA_KILL_RE.sub(
        'if( IsDefined( level.zombie_vars["zombie_powerup_insta_kill_on"] ) && level.zombie_vars["zombie_powerup_insta_kill_on"] == 1 && mod == "MOD_UNKNOWN" )',
        text,
    )
    text = SCORE_DLC3_ACHIEVEMENT_RE.sub(
        "\t\t\t\t// DLC3 achievement_notify omitted for 4-map stock parity",
        text,
    )

    # 1. Hook add_to_player_score( cost ) for repair/carpenter/revive/scripted point awards
    match = ADD_PLAYER_SCORE_DEF_RE.search(text)
    if match is None:
        raise ValueError("Could not locate add_to_player_score( points ) in _zombiemode_score.gsc")
    param = match.group("param")
    hook = (
        f"{newline}"
        f"\tif ( maps\\_bz_hooks::bz_enabled() ){newline}"
        f"\t{{{newline}"
        f'\t\t{param} = maps\\_bz_hooks::bz_points_modify( self, {param}, "score" );{newline}'
        f"\t}}"
    )
    text = text[: match.end()] + hook + text[match.end() :]

    # 2. Hook player_add_points() right before `self.score += points;` for hit & kill awards
    def _inject_player_add_points(m: re.Match[str]) -> str:
        indent = m.group("indent")
        orig = m.group(0)
        return (
            f"{indent}if ( maps\\_bz_hooks::bz_enabled() ){newline}"
            f"{indent}{{{newline}"
            f"{indent}\tpoints = maps\\_bz_hooks::bz_points_modify( self, points, event, mod, hit_location );{newline}"
            f"{indent}}}{newline}"
            f"{orig}"
        )

    text, count = PLAYER_ADD_POINTS_SCORE_RE.subn(_inject_player_add_points, text, count=1)
    if observe_combat:
        if count != 1:
            raise ValueError("Missing stock score observation hook point")
        text = PLAYER_ADD_POINTS_SCORE_RE.sub(
            lambda m: m.group(0).rstrip("\r") + newline + m.group("indent") +
            r"maps\_bzt_agent::bzt_agent_combat_score( self, event, mod, points );",
            text, count=1,
        )
    return text.encode("latin1")


CALLBACK_OVERRIDE_RETURNS_RE = re.compile(
    r"if\s*\(\s*IsDefined\(\s*level\.overridePlayerDamage\s*\)\s*\)\s*\{\s*"
    r"self\s*\[\[\s*level\.overridePlayerDamage\s*\]\]\([^;]*\);\s*return;\s*\}"
)
PLAYER_DAMAGE_OVERRIDE_DEF_RE = re.compile(r"^player_damage_override\([^)\n]*\)[ \t]*\r?\n\{", re.MULTILINE)
BARE_RETURN_RE = re.compile(r"^(?P<indent>[ \t]*)return;(?P<trailing>[ \t]*)(?=\r?$)", re.MULTILINE)
FINISH_PLAYER_DAMAGE_CALL = (
    "self maps\\_callbackglobal::finishPlayerDamageWrapper( eInflictor, eAttacker, iDamage, iDFlags, "
    "sMeansOfDeath, sWeapon, vPoint, vDir, sHitLoc, modelIndex, psOffsetTime );"
)
SUMPF_SOLO_HIT_RE = re.compile(
    r"self thread maps\\_zombiemode::player_damage_override\(\s*undefined,\s*undefined,\s*100,[^;]*\);"
)
SUMPF_SOLO_HIT = (
    'self thread [[ level.overridePlayerDamage ]]( undefined, undefined, 100, 0, "MOD_MELEE", "none", '
    'self.origin, self.origin, "none", 0, 0 );'
)


def check_callbackglobal_override_applies_damage(script_bytes: bytes) -> bytes:
    """Callback_PlayerDamage must return after level.overridePlayerDamage (Der Riese's contract).

    Nacht (common.ff), Verruckt and Shi No Numa call the override, ignore what it decided, and then
    apply the full hit, so the mod's damage cancels (Second Chance, Quick Revive II and Second Chance
    invulnerability, Blast Shield, Lightweight) did nothing there. Der Riese's callback returns after
    the override, which must apply the damage itself. The build ships it on every map and makes the
    older maps' player_damage_override apply the damage (patch_player_damage_override_applies_damage).
    """
    text = script_bytes.decode("latin1")
    cb = text.find("Callback_PlayerDamage(")
    if cb < 0 or not CALLBACK_OVERRIDE_RETURNS_RE.search(text, cb):
        raise ValueError("_callbackglobal.gsc Callback_PlayerDamage does not return after the damage override (expected Der Riese's)")
    if re.search(r"maps\\_(bz|gauntlet)_", text, re.IGNORECASE):
        raise ValueError("_callbackglobal.gsc must not reference Base Zombies or Gauntlet scripts directly (#123)")
    return script_bytes


def _function_body_span(text: str, open_brace: int) -> tuple[int, int]:
    depth = 0
    for i in range(open_brace, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return open_brace, i + 1
    raise ValueError("unbalanced braces")


def patch_player_damage_override_applies_damage(text: str, map_name: str) -> str:
    """Make an older map's player_damage_override apply its own damage, as Der Riese's does.

    Under Der Riese's Callback_PlayerDamage the override must call finishPlayerDamageWrapper. Nacht,
    Verruckt and Shi No Numa return bare where their own callback used to apply the hit afterwards:
    a non-lethal hit, and a lethal hit while a teammate is still up. Each of those two returns now
    applies the hit first, exactly as Der Riese does. The last-player-down path stays as it is
    (Der Riese does not apply that hit either). Der Riese's own override is left untouched.
    """
    defn = PLAYER_DAMAGE_OVERRIDE_DEF_RE.search(text)
    if defn is None:
        return text  # a test fragment; staging checks every real map with require_override_applies_damage()
    start, end = _function_body_span(text, defn.end() - 1)
    body = text[start:end]
    if "finishPlayerDamageWrapper" in body:
        return text
    newline = "\r\n" if "\r\n" in text else "\n"
    count = 0

    def _apply(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        indent = match.group("indent")
        return f"{indent}{FINISH_PLAYER_DAMAGE_CALL}{newline}{indent}return;{match.group('trailing')}"

    patched = BARE_RETURN_RE.sub(_apply, body)
    if count != 2:
        raise ValueError(f"Expected 2 bare returns in {map_name} player_damage_override(), found {count}")
    return text[:start] + patched + text[end:]


def require_override_applies_damage(script_bytes: bytes, map_name: str) -> None:
    """A real map's patched player_damage_override must call finishPlayerDamageWrapper."""
    text = script_bytes.decode("latin1")
    defn = PLAYER_DAMAGE_OVERRIDE_DEF_RE.search(text)
    if defn is None:
        raise ValueError(f"{map_name} _zombiemode.gsc has no player_damage_override()")
    start, end = _function_body_span(text, defn.end() - 1)
    if text[start:end].count("finishPlayerDamageWrapper") < 2:
        raise ValueError(f"{map_name} player_damage_override() does not apply its damage")


SUMPF_ELECTRIC_TRAP = "maps/nazi_zombie_sumpf_trap_perk_electric.gsc"
TRAP_COOLDOWNS = {
    "maps/nazi_zombie_factory.gsc": 25,
    "maps/nazi_zombie_asylum.gsc": 25,
    SUMPF_ELECTRIC_TRAP: 90,
    "maps/nazi_zombie_sumpf_trap_pendulum.gsc": 45,
}


def patch_engineer_cooldown(stock: bytes, rel: str) -> bytes:
    """Snapshot the payer at purchase. Only shorten the wait after the trap shuts off."""
    if rel not in TRAP_COOLDOWNS:
        return stock
    seconds = TRAP_COOLDOWNS[rel]
    text = stock.decode("latin1")
    stop = r'self\s+waittill\("leverUp"\);' if seconds == 45 else r"self\.zombie_dmg_trig\s+trigger_off\(\);"
    cooldowns = list(re.finditer(rf"{stop}\s+wait\s*\((?P<time>{seconds}(?:\.0)?)\);", text))
    if len(cooldowns) != 1:
        raise ValueError(f"{rel}: expected one stock trap cooldown after shutdown")
    cooldown = cooldowns[0]
    charge = r"(?m)^([ \t]*)who maps\\_zombiemode_score::minus_to_player_score\( self\.zombie_cost \);"
    buyers = list(re.finditer(charge, text[:cooldown.start()]))
    if not buyers:
        raise ValueError(f"{rel}: missing trap purchase before cooldown")
    buyer = buyers[-1]
    newline = "\r\n" if "\r\n" in text else "\n"
    indent = newline + buyer[1]
    snapshot = (
        f"{indent}trap_cooldown = {seconds};"
        f'{indent}if ( GetDvarInt( "gauntlet_enabled" ) == 1 && IsDefined( who.gauntlet_boons ) && '
        'IsSubStr( who.gauntlet_boons, "E" ) )'
        f"{indent}{{{indent}\ttrap_cooldown = {seconds * 0.75};{indent}}}"
    )
    return (text[:buyer.end()] + snapshot + text[buyer.end():cooldown.start("time")]
            + "trap_cooldown" + text[cooldown.end("time"):]).encode("latin1")


SUMPF_SOLO_HIT_SCRIPTS = ("maps/nazi_zombie_sumpf_trap_pendulum.gsc",)  # the zipline's twin call is commented out in stock


def patch_sumpf_solo_hit(script_bytes: bytes, rel: str) -> bytes:
    """Send Shi No Numa's solo pendulum trap hit through the live damage override.

    In solo, stock calls maps\\_zombiemode::player_damage_override directly with 100 damage. In the mod
    that is the unpatched stock module: it skipped the mod's damage hooks, never applied a non-lethal
    hit (a Titan or Juggernog player took nothing), and a lethal one ran the stock end_game without
    the Gauntlet or Base Zombies game-over hooks. The level pointer reaches the same chain as any hit.
    """
    text = script_bytes.decode("latin1")
    text, count = SUMPF_SOLO_HIT_RE.subn(lambda _m: SUMPF_SOLO_HIT, text)
    if count != 1:
        raise ValueError(f"Expected 1 solo player_damage_override call in {rel}, found {count}")
    if "maps\\_zombiemode::" in text:
        raise ValueError(f"{rel} still calls the unpatched maps\\_zombiemode module")
    return text.encode("latin1")


# Der Riese's patched playerHealthRegen() writes health against the live max health. The other three
# maps call setnormalhealth(), which the engine scales by 100, not by maxhealth.
GAMESKILL_REGEN_FILL_RE = re.compile(
    r'if\s*\(\s*GetDvar\(\s*"zombiemode"\s*\)\s*==\s*"1"\s*\)\s*\{\s*'
    r"sav\s*=\s*self\.maxHealth;\s*"
    r"self\.health\s*=\s*int\(\s*newHealth\s*\*\s*self\.maxHealth\s*\);\s*"
    r"self\.maxHealth\s*=\s*sav;\s*\}"
)


def check_gameskill_regen_fills_max_health(script_bytes: bytes) -> bytes:
    """Return Der Riese's stock _gameskill.gsc unchanged after checking its regen fills the real max health.

    Nacht (common.ff), Verruckt and Shi No Numa regenerate with ``self setnormalhealth( newHealth )``.
    WaW scales that by 100, not by ``maxhealth``, so a Titan (200) or a Juggernog owner (160/220) who
    takes a hit regenerates to 100 and stays there (2 claws to go down). Der Riese's patch fixed the
    same loop by writing ``self.health = int( newHealth * self.maxHealth )`` and putting maxhealth back.
    The mod ships Der Riese's file on every map. At a max health of 100 the two branches give the same
    health, so this changes nothing for a player without a raised max.
    """
    text = script_bytes.decode("latin1")
    regen = text.find("playerHealthRegen()")
    if regen < 0 or not GAMESKILL_REGEN_FILL_RE.search(text, regen):
        raise ValueError("_gameskill.gsc playerHealthRegen() does not fill against self.maxHealth (expected Der Riese's patch)")
    if re.search(r"maps\\_(bz|gauntlet)_", text, re.IGNORECASE):
        raise ValueError("_gameskill.gsc must not reference Base Zombies or Gauntlet scripts directly (#123)")
    return script_bytes


def inject_laststand_hooks(script_bytes: bytes) -> bytes:
    """Patch stock _laststand.gsc with unified revive speed, QR II invuln, and Solo extra revive.

    Stock _collectibles compiles _laststand.gsc before _load and most of the animscripts, so
    the hooks must never name a ``maps\\_bz_*`` script here: that would compile the Base
    Zombies graph (and the stock scripts it reaches, the dog animscripts among them) out of
    stock order and shift every %anim after it for joining players (#123, animtree_order.py).
    Every hook goes through ``level.bz_laststand_fn``, which _bz_hooks.bz_pre_init() sets only
    when Base Zombies is on.
    """
    text = script_bytes.decode("latin1")
    newline = "\r\n" if "\r\n" in text else "\n"

    # 1. Unified revive timing in revive_do_revive() (Quick Revive I/II + Field Medic)
    rev_match = LASTSTAND_REVIVE_TIME_RE.search(text)
    if rev_match is None:
        raise ValueError("Could not locate reviveTime = 3; in _laststand.gsc")
    rev_indent = rev_match.group("indent")
    rev_orig = rev_match.group(0).rstrip("\r")
    rev_ending = "\r" if rev_match.group(0).endswith("\r") else ""
    rev_hook = (
        f"{rev_orig}{newline}"
        f"{rev_indent}if ( IsDefined( level.bz_laststand_fn ) ){newline}"
        f"{rev_indent}{{{newline}"
        f"{rev_indent}\treviveTime = [[ level.bz_laststand_fn ]]( \"revive_time\", self, 3.0 );{newline}"
        f"{rev_indent}}}{rev_ending}"
    )
    text = text[: rev_match.start()] + rev_hook + text[rev_match.end() :]

    # 2. Post-revive hook in revive_success( reviver ). Stock notifies player_revived BEFORE reviveplayer(),
    #    and reviveplayer() (like any health write) drops player.maxhealth, so the composed max health
    #    (Titan 2x, Juggernog) is put back here, after it, and the revived player starts at full health.
    #    The health write below drops maxhealth again, so maxhealth is written last.
    succ_match = LASTSTAND_REVIVE_SUCCESS_RE.search(text)
    if succ_match is None:
        raise ValueError("Could not locate self reviveplayer(); in _laststand.gsc")
    succ_indent = succ_match.group("indent")
    succ_orig = succ_match.group(0).rstrip("\r")
    succ_ending = "\r" if succ_match.group(0).endswith("\r") else ""
    succ_hook = (
        f"{succ_orig}{newline}"
        f"{succ_indent}if ( IsDefined( level.bz_laststand_fn ) ){newline}"
        f"{succ_indent}{{{newline}"
        f"{succ_indent}\tbz_max_hp = [[ level.bz_laststand_fn ]]( \"max_health\", self );{newline}"
        f"{succ_indent}\tself.health = bz_max_hp;{newline}"
        f"{succ_indent}\tself.maxhealth = bz_max_hp;{newline}"
        f"{succ_indent}\t[[ level.bz_laststand_fn ]]( \"revive_completed\", reviver, self );{newline}"
        f"{succ_indent}}}{succ_ending}"
    )
    text = text[: succ_match.start()] + succ_hook + text[succ_match.end() :]

    # 3. Solo extra revive hook in PlayerLastStand() before mission fail check
    all_match = LASTSTAND_ALL_DOWN_RE.search(text)
    if all_match is None:
        raise ValueError("Could not locate player_all_players_in_laststand() check in _laststand.gsc")
    all_indent = all_match.group("indent")
    solo_hook = (
        f"{all_indent}if ( IsDefined( level.bz_laststand_fn ) && GetPlayers().size == 1 && [[ level.bz_laststand_fn ]]( \"try_solo_revive\", self ) ){newline}"
        f"{all_indent}{{{newline}"
        f"{all_indent}\tself reviveplayer();{newline}"
        f"{all_indent}\tbz_max_hp = [[ level.bz_laststand_fn ]]( \"max_health\", self );{newline}"
        f"{all_indent}\tself.health = bz_max_hp;{newline}"
        f"{all_indent}\tself.maxhealth = bz_max_hp;{newline}"
        f"{all_indent}\t[[ level.bz_laststand_fn ]]( \"revive_completed\", self, self );{newline}"
        f"{all_indent}\treturn;{newline}"
        f"{all_indent}}}{newline}"
        f"{all_match.group(0)}"
    )
    text = text[: all_match.start()] + solo_hook + text[all_match.end() :]

    # 4. Exit revive_trigger_think() cleanly once Gauntlet Stage Clear deletes revivetrigger
    #    without aborting an active reviver mid-revive (so revive_do_revive unwinds cleanly
    #    and revive_give_back_weapons() still removes the syrette and restores weapon cycling).
    rt_def_re = re.compile(r"^revive_trigger_think[ \t]*\([ \t]*\)[ \t]*\r?\n\{", re.MULTILINE | re.IGNORECASE)
    rt_match = rt_def_re.search(text)
    if rt_match is None:
        raise ValueError("Could not locate revive_trigger_think() in _laststand.gsc")
    rt_next = TOP_LEVEL_FUNC_DEF_RE.search(text, pos=rt_match.end())
    rt_end = rt_next.start() if rt_next is not None else len(text)
    rt_body = text[rt_match.start() : rt_end]
    hint_clear_re = re.compile(
        r'^(?P<indent>[ \t]*)self\.revivetrigger[ \t]+setHintString[ \t]*\([ \t]*""[ \t]*\);(?P<trailing>[ \t]*)\r?$',
        re.MULTILINE | re.IGNORECASE,
    )
    h_match = hint_clear_re.search(rt_body)
    if h_match is None:
        raise ValueError("Could not locate self.revivetrigger setHintString(\"\") in revive_trigger_think()")
    h_indent = h_match.group("indent")
    h_orig = h_match.group(0).rstrip("\r")
    h_ending = "\r" if h_match.group(0).endswith("\r") else ""
    h_hook = f"{h_indent}if ( !IsDefined( self.revivetrigger ) ) {{ return; }}{newline}{h_orig}{h_ending}"
    rt_body = rt_body[: h_match.start()] + h_hook + rt_body[h_match.end() :]
    text = text[: rt_match.start()] + rt_body + text[rt_end:]

    # 5. Guard revive_do_revive() post-loop cleanup so deleting revivetrigger during an active
    #    revive (e.g. Gauntlet Stage Clear) never dereferences a deleted trigger before returning
    #    false to the caller's revive_give_back_weapons() cleanup.
    do_rev_re = re.compile(r"^revive_do_revive[ \t]*\([^)]*\)[ \t]*\r?\n\{", re.MULTILINE | re.IGNORECASE)
    do_match = do_rev_re.search(text)
    if do_match is None:
        raise ValueError("Could not locate revive_do_revive() in _laststand.gsc")
    do_next = TOP_LEVEL_FUNC_DEF_RE.search(text, pos=do_match.end())
    do_end = do_next.start() if do_next is not None else len(text)
    do_body = text[do_match.start() : do_end]
    not_revived_re = re.compile(
        r"^(?P<indent>[ \t]*)if[ \t]*\([ \t]*!revived[ \t]*\)(?P<trailing>[ \t]*)\r?$",
        re.MULTILINE | re.IGNORECASE,
    )
    nr_match = not_revived_re.search(do_body)
    if nr_match is None:
        raise ValueError("Could not locate if ( !revived ) cleanup in revive_do_revive()")
    nr_indent = nr_match.group("indent")
    nr_orig = nr_match.group(0).rstrip("\r")
    nr_ending = "\r" if nr_match.group(0).endswith("\r") else ""
    nr_hook = (
        f"{nr_indent}if ( !IsDefined( playerBeingRevived ) || !IsDefined( playerBeingRevived.revivetrigger ) ){newline}"
        f"{nr_indent}{{{newline}"
        f"{nr_indent}\treturn false;{newline}"
        f"{nr_indent}}}{newline}"
        f"{nr_orig}{nr_ending}"
    )
    do_body = do_body[: nr_match.start()] + nr_hook + do_body[nr_match.end() :]
    text = text[: do_match.start()] + do_body + text[do_end:]

    # #237: Take the temporary melee loan out of the real inventory BEFORE saving it.
    # The logical active gun must be captured explicitly because switching is asynchronous.
    snapshot_re = re.compile(
        r"^(?P<indent>[ \t]*)self\.weaponInventory\s*=\s*self\s+GetWeaponsList\(\s*\);[ \t]*\r?\n"
        r"(?P=indent)self\.lastActiveWeapon\s*=\s*self\s+GetCurrentWeapon\(\s*\);",
        re.MULTILINE | re.IGNORECASE,
    )
    text, snapshot_hits = snapshot_re.subn(
        lambda m: (
            f"{m['indent']}self.lastActiveWeapon = self GetCurrentWeapon();{newline}"
            f"{m['indent']}if ( IsDefined( level.bz_laststand_fn ) ){newline}"
            f"{m['indent']}{{{newline}"
            f"{m['indent']}\tself.lastActiveWeapon = [[ level.bz_laststand_fn ]]( "
            f"\"weapon_handoff\", self, self.lastActiveWeapon );{newline}"
            f"{m['indent']}}}{newline}"
            f"{m['indent']}self.weaponInventory = self GetWeaponsList();"
        ), text,
    )
    # Synthetic test fixtures may omit the function; real stock must match exactly once.
    if re.search(r"(?im)^laststand_take_player_weapons\(\s*\)\s*$", text) and snapshot_hits != 1:
        raise ValueError(f"#237 laststand weapon snapshot hook: expected 1 site, found {snapshot_hits}")
    # The reviver can also be mid-swing when stock hands them the syrette.
    text, reviver_hits = re.subn(
        r"^(?P<indent>[ \t]*)gun\s*=\s*reviver\s+GetCurrentWeapon\(\s*\);",
        lambda m: (
            f"{m[0]}{newline}"
            f"{m['indent']}if ( IsDefined( level.bz_laststand_fn ) ){newline}"
            f"{m['indent']}{{{newline}"
            f"{m['indent']}\tgun = [[ level.bz_laststand_fn ]]( \"weapon_handoff\", reviver, gun );{newline}"
            f"{m['indent']}}}"
        ), text, flags=re.MULTILINE | re.IGNORECASE,
    )
    if re.search(r'(?i)reviver\s+GiveWeapon\(\s*"syrette"\s*\)', text) and reviver_hits != 1:
        raise ValueError(f"#237 reviver syrette hook: expected 1 site, found {reviver_hits}")

    # 6. Strip excess Mule Kick weapons AFTER stock revive_success() gives back saved weapons.
    giveback_re = re.compile(
        r"^(?P<indent>[ \t]*)self[ \t]+laststand_giveback_player_weapons\([ \t]*\);(?P<trailing>[ \t]*)\r?$",
        re.MULTILINE | re.IGNORECASE,
    )
    gb_match = giveback_re.search(text)
    if gb_match is None:
        raise ValueError("Could not locate self laststand_giveback_player_weapons(); in _laststand.gsc")
    gb_indent = gb_match.group("indent")
    gb_orig = gb_match.group(0).rstrip("\r")
    gb_ending = "\r" if gb_match.group(0).endswith("\r") else ""
    gb_hook = (
        f"{gb_orig}{newline}"
        f"{gb_indent}if ( IsDefined( level.bz_laststand_fn ) ){newline}"
        f"{gb_indent}{{{newline}"
        f"{gb_indent}\t[[ level.bz_laststand_fn ]]( \"revived\", self, reviver );{newline}"
        f"{gb_indent}}}{gb_ending}"
    )
    text = text[: gb_match.start()] + gb_hook + text[gb_match.end() :]
    # Both halves of the stock bleed-out loop, including the final second.
    text = re.sub(
        r"(?i)(self\.bleedout_time\s*-=\s*1;[ \t\r\n]*wait\(\s*1\s*\);)",
        r"\1" + newline + "\t\twhile ( IsDefined( level.coop_held ) ) { wait( 0.05 ); }",
        text,
    )

    if re.search(r"maps\\_(?:bz|gauntlet)_\w+::", text, re.IGNORECASE):
        raise ValueError("_laststand.gsc must not reference Base Zombies or Gauntlet scripts directly (#123)")
    return text.encode("latin1")


def _pick_tesla_player_param(params_raw: str) -> str:
    """Resolve the player parameter identifier from a stock _zombiemode_tesla.gsc signature."""
    params = [p.strip() for p in params_raw.split(",") if p.strip()]
    for param in params:
        if param.lower() in ("player", "attacker", "eattacker"):
            return param
    if params:
        return params[-1]
    return "player"


def inject_zombiemode_tesla_hooks(source_text: str | bytes) -> str | bytes:
    """Patch stock maps/_zombiemode_tesla.gsc for Wunderwaffe DG-2 Juggernog fix & chain-stun.

    Fixes WaW 1.7's infamous `tesla_pvp_thread()` self-shock bug where assigning directly to
    `self.health` resets `self.maxhealth` back to 100 (wiping Juggernog I 160, Juggernog II
    220, and Titan 320/440 HP):
      1. Strictly gated under `maps\\_bz_hooks::bz_elements_enabled()` so Classic Mode and
         `bz_elements_enabled 0` execute the exact stock self-shock code untouched.
      2. When enabled, skips self-shock completely when Blast Shield grants self-damage
         immunity (`bz_tesla_is_self_shock_immune`), otherwise brackets `self.health` writes
         with `sav = self.maxhealth; ... self.maxhealth = sav;` and calls
         `maps\\_bz_hooks::bz_recompute_player_max_health( self )` immediately after.
      3. Hooks `tesla_arc_damage` / `tesla_do_damage` / `tesla_damage_init` with a guarded
         `maps\\_bz_elem_stock::bz_tesla_on_chain_hit( self, <player> )` call for the 3.5s
         chain-stun buff on chained/nearby zombies.
    """
    is_bytes = isinstance(source_text, (bytes, bytearray))
    text = source_text.decode("latin1") if is_bytes else str(source_text)
    newline = "\r\n" if "\r\n" in text else "\n"

    # 1. Patch tesla_pvp_thread() self-shock health assignment (Sumpf & Der Riese shapes)
    pvp_match = TESLA_PVP_THREAD_DEF_RE.search(text)
    if pvp_match is None:
        raise ValueError("Could not locate tesla_pvp_thread() in _zombiemode_tesla.gsc")

    dmg_match = TESLA_SELF_DAMAGE_BLOCK_RE.search(text, pos=pvp_match.end())
    if dmg_match is None:
        raise ValueError(
            "Could not locate self.health self-shock block inside tesla_pvp_thread() in _zombiemode_tesla.gsc"
        )

    indent = dmg_match.group("indent")
    trailing = dmg_match.group("trailing")
    line_ending = "\r" if dmg_match.group(0).endswith("\r") else ""
    t = "\t"
    patched_pvp_block = (
        f"{indent}if ( maps\\_bz_hooks::bz_elements_enabled() ){newline}"
        f"{indent}{{{newline}"
        f"{indent}{t}if ( maps\\_bz_elem_stock::bz_tesla_is_self_shock_immune( self ) ){newline}"
        f"{indent}{t}{{{newline}"
        f"{indent}{t}{t}maps\\_bz_elem_stock::bz_tesla_on_self_shock( self, damage, true );{newline}"
        f"{indent}{t}{t}continue;{newline}"
        f"{indent}{t}}}{newline}"
        f"{indent}{t}sav = self.maxhealth;{newline}"
        f"{indent}{t}if ( self.health - damage < 1 ){newline}"
        f"{indent}{t}{{{newline}"
        f"{indent}{t}{t}self.health = 1;{newline}"
        f"{indent}{t}}}{newline}"
        f"{indent}{t}else{newline}"
        f"{indent}{t}{{{newline}"
        f"{indent}{t}{t}self.health -= damage;{newline}"
        f"{indent}{t}}}{newline}"
        f"{indent}{t}self.maxhealth = sav;{newline}"
        f"{indent}{t}maps\\_bz_hooks::bz_recompute_player_max_health( self );{newline}"
        f"{indent}{t}maps\\_bz_elem_stock::bz_tesla_on_self_shock( self, damage, false );{newline}"
        f"{indent}}}{newline}"
        f"{indent}else{newline}"
        f"{indent}{{{newline}"
        f"{indent}{t}if ( self.health - damage < 1 ){newline}"
        f"{indent}{t}{{{newline}"
        f"{indent}{t}{t}self.health = 1;{newline}"
        f"{indent}{t}}}{newline}"
        f"{indent}{t}else{newline}"
        f"{indent}{t}{{{newline}"
        f"{indent}{t}{t}self.health -= damage;{newline}"
        f"{indent}{t}}}{newline}"
        f"{indent}}}{trailing}{line_ending}"
    )
    text = text[: dmg_match.start()] + patched_pvp_block + text[dmg_match.end() :]

    # 2. Hook chain-hit seam for buffed Wunderwaffe stun
    chain_match: re.Match[str] | None = None
    for pattern in TESLA_CHAIN_FN_CANDIDATES:
        chain_match = pattern.search(text)
        if chain_match is not None:
            break
    if chain_match is None:
        raise ValueError(
            "Could not locate tesla_arc_damage(), tesla_do_damage(), or tesla_damage_init() "
            "in _zombiemode_tesla.gsc"
        )
    player_param = _pick_tesla_player_param(chain_match.group("params"))
    chain_hook = (
        f"{newline}"
        f"\tif ( maps\\_bz_hooks::bz_elements_enabled() ){newline}"
        f"\t{{{newline}"
        f"\t\tmaps\\_bz_elem_stock::bz_tesla_on_chain_hit( self, {player_param} );{newline}"
        f"\t}}"
    )
    text = text[: chain_match.end()] + chain_hook + text[chain_match.end() :]

    # 3. Cross-map DLC2/DLC3 era parity (Shi No Numa + Der Riese):
    #    - Shi No Numa's maps/_zombiemode_net.gsc defines init(), which collides with
    #      maps/_zombiemode_tesla.gsc's init() if `#include maps\_zombiemode_net;` is kept.
    #    - Replace network_safe_play_fx_on_tag(...) with PlayFxOnTag(...) (stock Sumpf path).
    #    - Guard DLC3-only upgraded viewmodel FX loadfx() calls to nazi_zombie_factory.
    #    - Support both Sumpf's flat level._zombie_tesla_death arrays and Factory's
    #      animname-indexed dictionaries.
    text = re.sub(
        r"^[ \t]*#include[ \t]+maps\\_zombiemode_net;[ \t]*\r?\n?",
        "",
        text,
        flags=re.MULTILINE,
    )
    text = re.sub(
        r'network_safe_play_fx_on_tag\(\s*"[^"]*"\s*,\s*\d+\s*,\s*([^,]+?)\s*,\s*([^,]+?)\s*,\s*([^)]+?)\s*\)',
        r"PlayFxOnTag( \1, \2, \3 )",
        text,
    )
    text = re.sub(
        r'^(?P<indent>[ \t]*)(?P<stmt>level\._effect\["tesla_viewmodel_[^"]+_upgraded"\][^\r\n]+)',
        rf'\g<indent>if ( IsDefined( level.script ) && tolower( level.script ) == "nazi_zombie_factory" ) {{ \g<stmt> }}',
        text,
        flags=re.MULTILINE,
    )
    text = re.sub(
        r'^(?P<indent>[ \t]*)self\.deathanim\s*=\s*random\(\s*level\._zombie_tesla_death\[self\.animname\]\s*\);',
        (
            rf"\g<indent>if ( IsDefined( self.animname ) && IsDefined( level._zombie_tesla_death[self.animname] ) ){newline}"
            rf"\g<indent>{{{newline}"
            rf"\g<indent>\tself.deathanim = random( level._zombie_tesla_death[self.animname] );{newline}"
            rf"\g<indent>}}{newline}"
            rf"\g<indent>else{newline}"
            rf"\g<indent>{{{newline}"
            rf"\g<indent>\tself.deathanim = random( level._zombie_tesla_death );{newline}"
            rf"\g<indent>}}"
        ),
        text,
        flags=re.MULTILINE,
    )
    text = re.sub(
        r'^(?P<indent>[ \t]*)self\.deathanim\s*=\s*random\(\s*level\._zombie_tesla_crawl_death\[self\.animname\]\s*\);',
        (
            rf"\g<indent>if ( IsDefined( self.animname ) && IsDefined( level._zombie_tesla_crawl_death[self.animname] ) ){newline}"
            rf"\g<indent>{{{newline}"
            rf"\g<indent>\tself.deathanim = random( level._zombie_tesla_crawl_death[self.animname] );{newline}"
            rf"\g<indent>}}{newline}"
            rf"\g<indent>else{newline}"
            rf"\g<indent>{{{newline}"
            rf"\g<indent>\tself.deathanim = random( level._zombie_tesla_crawl_death );{newline}"
            rf"\g<indent>}}"
        ),
        text,
        flags=re.MULTILINE,
    )

    # Stock head gibs remove J_Eyeball_LE before a subsequent Tesla hit can play the
    # eye shock FX. Keep the body shock and damage path; skip only the missing-tag FX.
    text = re.sub(
        r'^(?P<indent>[ \t]*)(?P<stmt>PlayFxOnTag\(\s*level\._effect\["tesla_shock_eyes"\]\s*,\s*self\s*,\s*"J_Eyeball_LE"\s*\)\s*;)',
        (
            rf"\g<indent>if ( !IsDefined( self.head_gibbed ) || !self.head_gibbed ){newline}"
            rf"\g<indent>{{{newline}"
            rf"\g<indent>\t\g<stmt>{newline}"
            rf"\g<indent>}}"
        ),
        text,
        flags=re.MULTILINE | re.IGNORECASE,
    )

    # 4. Route Wunderwaffe chain-kill powerup drops through the active map's
    #    patched powerups module (bound to level.bz_powerup_drop_fn by inject_map_hooks)
    #    so Max Ammo drops on Shi No Numa and Der Riese never bypass the Portal
    #    Grenade refill hook while staying stock-identical in Classic Mode.
    #    The stock call stays as the else branch: it is what makes Der Riese compile
    #    _zombiemode_powerups (and the dog animscripts) at the stock point (#123).
    text = re.sub(
        r"^(?P<indent>[ \t]*)level\s+thread\s+maps\\_zombiemode_powerups::powerup_drop\(\s*(?P<args>[^)]+?)\s*\)\s*;",
        (
            rf"\g<indent>if ( IsDefined( level.bz_powerup_drop_fn ) ){newline}"
            rf"\g<indent>{{{newline}"
            rf"\g<indent>\tlevel thread [[ level.bz_powerup_drop_fn ]]( \g<args>, player );{newline}"
            rf"\g<indent>}}{newline}"
            rf"\g<indent>else{newline}"
            rf"\g<indent>{{{newline}"
            rf"\g<indent>\tlevel thread maps\\_zombiemode_powerups::powerup_drop( \g<args> );{newline}"
            rf"\g<indent>}}"
        ),
        text,
        flags=re.MULTILINE,
    )

    return text.encode("latin1") if is_bytes else text


def stage_bz_tesla_script(
    tools_root: Path,
    stage_dir: Path,
    steam_game: Path | None = None,
) -> Path | None:
    """Patch and stage maps/_zombiemode_tesla.gsc when stock Tesla script is available.

    Prefers installed stock fastfile archives (`nazi_zombie_factory_patch.ff`,
    `nazi_zombie_factory.ff`, `nazi_zombie_sumpf_patch.ff`, `nazi_zombie_sumpf.ff`)
    before falling back to `tools_root/raw/maps/_zombiemode_tesla.gsc`.
    Returns the staged Path, or None if no stock `_zombiemode_tesla.gsc` exists on this host.
    """
    stock_bytes: bytes | None = None
    search_steam = steam_game if steam_game is not None else tools_root
    for map_name in ("nazi_zombie_factory", "nazi_zombie_sumpf"):
        try:
            extracted = try_extract_stock_script(
                map_name, "maps/_zombiemode_tesla.gsc", search_steam, tools_root
            )
        except FileNotFoundError:
            extracted = None
        if extracted is not None:
            stock_bytes = extracted
            break

    if stock_bytes is None:
        raw_tesla = tools_root / "raw" / "maps" / "_zombiemode_tesla.gsc"
        if raw_tesla.is_file():
            stock_bytes = raw_tesla.read_bytes()

    if stock_bytes is None:
        return None

    patched_bytes = inject_zombiemode_tesla_hooks(stock_bytes)
    assert isinstance(patched_bytes, bytes)
    out_path = stage_dir / "maps" / "_zombiemode_tesla.gsc"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(patched_bytes)
    return out_path


_CSC_LEVEL_NOTIFY_1ARG_RE = re.compile(
    r"(?P<sig>level_notify\s*\(\s*notify_name\s*\)\s*\{)"
    r"(?P<body>[^}]*?\blevel\s+notify\s*\(\s*notify_name\s*\)\s*;[^}]*?\})",
    re.DOTALL,
)


def inject_clientscript_callbacks_patch(source: bytes | str) -> bytes | str:
    """Ensure clientscripts/_callbacks.csc::level_notify accepts DLC 3-arg notetrack callbacks.

    Pre-DLC2 stock maps (Nacht der Untoten, Verruckt) load common.ff's 1-arg
    `level_notify(notify_name)`, which throws a client script runtime error when
    `bz_cryo_cannon` (cloned from `tesla_gun`) dispatches viewmodel animation
    notetracks via `level_notify("notetrack", localClientNum, note)`.
    """
    is_bytes = isinstance(source, bytes)
    text = source.decode("latin1") if is_bytes else source
    if re.search(r"level_notify\s*\(\s*notify_name\s*,\s*\w+\s*,\s*\w+\s*\)", text):
        return source

    newline = "\r\n" if "\r\n" in text else "\n"
    patched, count = _CSC_LEVEL_NOTIFY_1ARG_RE.subn(
        f"level_notify(notify_name, param1, param2){newline}"
        f"{{{newline}"
        f"\tlevel notify(notify_name, param1, param2);{newline}"
        f"}}",
        text,
        count=1,
    )
    if count != 1:
        raise ValueError("Could not locate level_notify() in clientscripts/_callbacks.csc")
    return patched.encode("latin1") if is_bytes else patched


def inject_pap_viewmodel_mark(source: bytes) -> bytes:
    """Use the stock client system callback and an all-map, already-loaded spark.

    The server sends the exact held upgraded ID. No custom client dvar or
    weapon assets are needed, and Classic never registers the client system.
    """
    text = source.decode("latin1")
    if "bz_pap_mark_think(" in text:
        return source
    signature = r"(statechange\s*\(\s*clientNum\s*,\s*system\s*,\s*newState\s*\)\s*\{)"
    handler = r'''
    if ( system == "bzPapVisual" )
    {
        if ( !IsDefined( level.bz_pap_visual ) )
        {
            level.bz_pap_visual = [];
        }
        level.bz_pap_visual[clientNum] = newState;
        if ( !IsDefined( level.bz_pap_mark_running ) )
        {
            level.bz_pap_mark_running = [];
        }
        if ( !IsDefined( level.bz_pap_mark_running[clientNum] ) )
        {
            level.bz_pap_mark_running[clientNum] = true;
            level thread bz_pap_mark_think( clientNum );
        }
        return;
    }
'''
    text, count = re.subn(signature, lambda m: m[0] + handler, text, count=1, flags=re.I)
    if count != 1:
        raise ValueError("Could not locate client statechange() for PaP viewmodel mark")
    text += r'''

// #309: same stock FX on each map; no linked FX or sounds.
bz_pap_mark_think( clientNum )
{
    waitforclient( clientNum );
    fx = LoadFX( "env/electrical/fx_elec_short_oneshot" );
    for ( ;; )
    {
        wait( 0.25 );
        if ( !IsDefined( level.bz_pap_visual[clientNum] ) ||
            level.bz_pap_visual[clientNum] == "none" ||
            GetCurrentWeapon( clientNum ) != level.bz_pap_visual[clientNum] )
        {
            continue;
        }
        if ( IsADS( clientNum ) || IsThrowingGrenade( clientNum ) )
        {
            continue;
        }
        PlayViewmodelFX( clientNum, fx, "tag_flash" );
        // A brief spark about every 1.5 s, not a stream that reads as gunfire (#309).
        wait( 1.25 );
    }
}
'''
    return text.encode("latin1")


def stage_bz_clientscript_callbacks(
    tools_root: Path,
    stage_dir: Path,
    steam_game: Path | None = None,
) -> Path | None:
    """Stage DLC-compatible clientscripts/_callbacks.csc so Cryo Cannon notetracks work on all 4 maps."""
    stock_bytes: bytes | None = None
    search_steam = steam_game if steam_game is not None else tools_root
    for map_name in ("nazi_zombie_factory", "nazi_zombie_sumpf"):
        try:
            extracted = try_extract_stock_script(
                map_name, "clientscripts/_callbacks.csc", search_steam, tools_root
            )
        except FileNotFoundError:
            extracted = None
        if extracted is not None:
            stock_bytes = extracted
            break

    if stock_bytes is None:
        raw_csc = tools_root / "raw" / "clientscripts" / "_callbacks.csc"
        if raw_csc.is_file():
            stock_bytes = raw_csc.read_bytes()

    if stock_bytes is None:
        for base in (search_steam, tools_root):
            common_ff = base / "zone" / "english" / "common.ff"
            if common_ff.is_file():
                try:
                    stock_bytes = extract_rawfile_from_ff(common_ff, "clientscripts/_callbacks.csc")
                    break
                except ValueError:
                    continue

    if stock_bytes is None:
        return None

    patched_bytes = inject_clientscript_callbacks_patch(stock_bytes)
    assert isinstance(patched_bytes, bytes)
    patched_bytes = inject_pap_viewmodel_mark(patched_bytes)
    out_path = stage_dir / "clientscripts" / "_callbacks.csc"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(patched_bytes)
    return out_path


def stamp_bz_station_menu_build_parity(menu_text: str, build_id: str) -> str:
    """Stamp an independent retail-visible client-package build fingerprint & mismatch alert into a station menu."""
    if not re.fullmatch(r"[0-9a-zA-Z_.-]+", build_id):
        raise ValueError("Invalid Base Zombies client build ID")
    if '"bz_parity_mismatch"' in menu_text:
        return menu_text

    newline = "\r\n" if "\r\n" in menu_text else "\n"
    # Insert just before the final closing braces of `menuDef { ... }` inside outer `{ ... }`.
    closing_re = re.compile(r"(?P<tail>\r?\n\t\}\r?\n\}\s*)$")
    match = closing_re.search(menu_text)
    if match is None:
        raise ValueError("Could not locate closing menuDef brace in Base Zombies station menu")

    # Align build parity footer directly beneath each station menu's panel border
    footer_rect = "28 456 584 14"
    if '"bz_station_perks"' in menu_text:
        footer_rect = "30 465 580 14"
    elif '"bz_station_pap"' in menu_text:
        footer_rect = "76 462 488 14"
    elif '"bz_station_class"' in menu_text:
        footer_rect = "38 452 564 14"
    elif '"bz_station_arsenal"' in menu_text:
        # Squad Station (ADR-0011): the compact Companion-only panel ends at y=300.
        footer_rect = "34 302 572 14"

    snippet = (
        f"{newline}"
        f"\t\t// Build-stamped local mod.ff fingerprint & retail-visible host parity alert{newline}"
        f"\t\titemDef{newline}"
        f"\t\t{{{newline}"
        f'\t\t\tname\t\t\t"bz_parity_ok"{newline}'
        f"\t\t\ttype\t\t\tITEM_TYPE_TEXT{newline}"
        f"\t\t\trect\t\t\t{footer_rect}{newline}"
        f'\t\t\ttext\t\t\t"BUILD: {build_id}"{newline}'
        f"\t\t\ttextfont\t\tUI_FONT_NORMAL{newline}"
        f"\t\t\ttextscale\t\t0.22{newline}"
        f"\t\t\ttextstyle\t\tITEM_TEXTSTYLE_SHADOWED{newline}"
        f"\t\t\ttextalign\t\tITEM_ALIGN_RIGHT{newline}"
        f"\t\t\ttextaligny\t\t11{newline}"
        f"\t\t\tforecolor\t\t0.70 0.78 0.85 0.90{newline}"
        f'\t\t\tvisible\t\t\twhen( dvarString( "bz_host_build_id" ) == "" || dvarString( "bz_host_build_id" ) == "{build_id}" );{newline}'
        f"\t\t\tdecoration{newline}"
        f"\t\t}}{newline}"
        f"\t\titemDef{newline}"
        f"\t\t{{{newline}"
        f'\t\t\tname\t\t\t"bz_parity_mismatch"{newline}'
        f"\t\t\ttype\t\t\tITEM_TYPE_TEXT{newline}"
        f"\t\t\trect\t\t\t{footer_rect}{newline}"
        f'\t\t\texp\t\t\t\ttext( "BUILD MISMATCH! LOCAL {build_id} != HOST " + dvarString( "bz_host_build_id" ) );{newline}'
        f"\t\t\ttextfont\t\tUI_FONT_NORMAL{newline}"
        f"\t\t\ttextscale\t\t0.22{newline}"
        f"\t\t\ttextstyle\t\tITEM_TEXTSTYLE_SHADOWED{newline}"
        f"\t\t\ttextalign\t\tITEM_ALIGN_CENTER{newline}"
        f"\t\t\ttextaligny\t\t11{newline}"
        f"\t\t\tforecolor\t\t1.0 0.25 0.25 1.0{newline}"
        f'\t\t\tvisible\t\t\twhen( dvarString( "bz_host_build_id" ) != "" && dvarString( "bz_host_build_id" ) != "{build_id}" );{newline}'
        f"\t\t\tdecoration{newline}"
        f"\t\t}}"
    )
    return menu_text[: match.start()] + snippet + match.group("tail")


def parse_weapon_file(text: str) -> list[tuple[str, str]]:
    """Parse a WaW 1.7 backslash-delimited WEAPONFILE\\key\\val\\... string."""
    cleaned = text.rstrip("\r\n")
    tokens = cleaned.split("\\")
    if not tokens or tokens[0] != "WEAPONFILE":
        raise ValueError("Invalid WaW weapon file: missing leading 'WEAPONFILE\\\\' header")
    body = tokens[1:]
    if len(body) % 2 != 0:
        raise ValueError(
            f"Malformed WaW weapon file: expected even key/value token count, got {len(body)}"
        )
    return [(body[i], body[i + 1]) for i in range(0, len(body), 2)]


def serialize_weapon_file(pairs: list[tuple[str, str]]) -> str:
    """Serialize ordered (key, value) pairs back into WaW 1.7 WEAPONFILE format."""
    parts = ["WEAPONFILE"]
    for key, val in pairs:
        parts.append(str(key))
        parts.append(str(val))
    return "\\".join(parts)


def build_xanim_case_map(xanim_dir: Path) -> dict[str, str]:
    """Build a lowercase -> exact on-disk filename map from raw/xanim/ for Linux case-safe linking."""
    if not xanim_dir.is_dir():
        return {}
    case_map: dict[str, str] = {}
    for entry in sorted(xanim_dir.iterdir()):
        if entry.is_file():
            case_map[entry.name.lower()] = entry.name
    return case_map


def clone_zero_fx_weapon_file(
    stock_text: str,
    overrides: dict[str, str],
    allowed_fx_set: set[str] | frozenset[str] | None = None,
    xanim_case_map: dict[str, str] | None = None,
) -> str:
    """Deterministically clone a WaW stock weapon definition with 0 added FX slots.

    Any `*Effect` or `*Fx` field (case-insensitive) whose value is non-empty and not
    present in `allowed_fx_set` (defaults to VERIFIED_ALL_4_MAP_FX) is cleared to `""`.
    When `xanim_case_map` (lowercase -> exact on-disk filename from `raw/xanim/`) is
    provided, every non-empty `*Anim` value is resolved case-insensitively to its exact
    on-disk casing, overridden `*Anim` values missing from disk fall back to the
    template's existing anim, and missing optional `ads*Anim` fields are cleared to `""`.
    """
    pairs = parse_weapon_file(stock_text)
    allowed = {
        fx.strip().replace("\\", "/").lower()
        for fx in (VERIFIED_ALL_4_MAP_FX if allowed_fx_set is None else allowed_fx_set)
        if fx and fx.strip()
    }
    anim_map: dict[str, str] | None = None
    if xanim_case_map is not None:
        anim_map = {
            k.strip().lower(): v.strip()
            for k, v in xanim_case_map.items()
            if k and k.strip() and v and v.strip()
        }

    original_values: dict[str, str] = {key: val for key, val in pairs}
    applied_keys: set[str] = set()
    updated: list[tuple[str, str]] = []
    for key, val in pairs:
        if key in overrides:
            val = str(overrides[key])
            applied_keys.add(key)
        updated.append((key, val))

    for key, val in overrides.items():
        if key not in applied_keys:
            updated.append((key, str(val)))

    sanitized: list[tuple[str, str]] = []
    for key, val in updated:
        key_lower = key.lower()
        if key_lower == "altweapon":
            val = ""
        elif key_lower.endswith("effect") or key_lower.endswith("fx"):
            norm_val = val.strip().replace("\\", "/").lower()
            if norm_val and norm_val not in allowed:
                val = ""
        elif anim_map is not None and key_lower.endswith("anim"):
            stripped = val.strip()
            if stripped:
                resolved = anim_map.get(stripped.lower())
                if resolved is not None:
                    val = resolved
                elif key in overrides:
                    orig_val = original_values.get(key, "").strip()
                    if orig_val:
                        orig_resolved = anim_map.get(orig_val.lower())
                        if orig_resolved is not None:
                            val = orig_resolved
                        elif key_lower.startswith("ads"):
                            val = ""
                        else:
                            val = orig_val
                    else:
                        val = ""
                elif key_lower.startswith("ads"):
                    val = ""
        sanitized.append((key, val))

    return serialize_weapon_file(sanitized)


ACID_FLAMETABLE_DEFAULT_FIELDS: tuple[tuple[str, str], ...] = (
    ("fire", "mtl_bz_acid_billow"),
    ("smoke", "mtl_bz_acid_mist"),
    ("heat", ""),
    ("drips", "mtl_bz_acid_drips"),
    ("streamFuel", "mtl_bz_acid_stream"),
    ("streamFlames", "mtl_bz_acid_billow"),
    ("streamFuel2", "mtl_bz_acid_stream"),
    ("streamFlames2", "mtl_bz_acid_billow"),
    ("flameOffLoopSound", ""),
    ("flameIgniteSound", "weap_flamethrower_start"),
    ("flameOnLoopSound", "weap_flamethrower_fireloop"),
    ("flameCooldownSound", "weap_flamethrower_cooldown"),
    ("flameVar_streamChunkGravityStart", "250"),
    ("flameVar_streamChunkGravityEnd", "200"),
    ("flameVar_streamChunkMaxSize", "96"),
    ("flameVar_streamChunkStartSize", "10"),
    ("flameVar_streamChunkEndSize", "96"),
    ("flameVar_streamChunkSpeed", "1050"),
    ("flameVar_streamChunkDuration", "1.45"),
    ("flameVar_streamFuelSizeStart", "3"),
    ("flameVar_streamFuelSizeEnd", "16"),
    ("flameVar_streamFuelLength", "320"),
    ("flameVar_streamFuelNumSegments", "60"),
    ("flameVar_streamFlameSizeStart", "3"),
    ("flameVar_streamFlameSizeEnd", "15"),
    ("flameVar_streamFlameLength", "280"),
    ("flameVar_streamFlameNumSegments", "60"),
    ("flameVar_streamPrimaryLightRadius", "320"),
    ("flameVar_streamPrimaryLightRadiusFlutter", "80"),
    ("flameVar_streamPrimaryLightR", "0.10"),
    ("flameVar_streamPrimaryLightG", "0.95"),
    ("flameVar_streamPrimaryLightB", "0.15"),
    ("flameVar_dripsGravity", "360"),
    ("flameVar_dripsGravityEnd", "440"),
)

ACID_FLAMETABLE_OVERRIDES: dict[str, str] = {
    "fire": "mtl_bz_acid_billow",
    "smoke": "mtl_bz_acid_mist",
    "heat": "",
    "drips": "mtl_bz_acid_drips",
    "streamFuel": "mtl_bz_acid_stream",
    "streamFlames": "mtl_bz_acid_billow",
    "streamFuel2": "mtl_bz_acid_stream",
    "streamFlames2": "mtl_bz_acid_billow",
    # Playtest 3: 87% of the stock quinn_flame stream (1000.71 / 300 / 246.744) so the visible
    # spray matches the scripted 87% reach in _bz_elem_new.gsc.
    "flameVar_streamChunkSpeed": "870",
    "flameVar_streamFuelLength": "261",
    # Match every visual difference between the two stock quinn_flame
    # tables to the first-person view. Keep their distinct sound aliases.
    "flameVar_streamFuelNumSegments": "60",
    "flameVar_smokeMaxAlpha": "0.35",
    "flameVar_streamChunkDistScalar": "0.62",
    "flameVar_streamChunkSpawnFireMaxLifeFrac": "0.42",
    "flameVar_dripsLife": "0.7",
    "flameVar_dripsStartSizeScale": "1",
    "flameVar_fireFriction": "4.7713",
    "flameVar_fireLifeRand": "0.3",
    "flameVar_fireVelocityAddSideways": "0.11",
    "flameVar_streamFlameLength": "215",
    "flameVar_streamPrimaryLightR": "0.10",
    "flameVar_streamPrimaryLightG": "0.95",
    "flameVar_streamPrimaryLightB": "0.15",
    "flameVar_dripsGravity": "360",
    "flameVar_dripsGravityEnd": "440",
}


def build_acid_flametable_text(stock_text: str | None, table_name: str, is_third_person: bool = False) -> str:
    """Build a WaW FLAMETABLEFILE with toxic-green 2D effect materials & green dynamic light (0 FX)."""
    pairs: list[tuple[str, str]] = []
    stock_text = stock_text or ""
    has_stock = stock_text.startswith("FLAMETABLEFILE\\")
    if has_stock:
        tokens = stock_text.strip().split("\\")[1:]
        for i in range(0, len(tokens) - 1, 2):
            pairs.append((tokens[i], tokens[i + 1]))
    else:
        pairs.append(("name", table_name))
        pairs.extend(ACID_FLAMETABLE_DEFAULT_FIELDS)

    overrides = dict(ACID_FLAMETABLE_OVERRIDES)
    overrides["name"] = table_name
    if is_third_person and not has_stock:
        overrides["flameIgniteSound"] = "weap_flamethrower_start_3p"
        overrides["flameOnLoopSound"] = "weap_flamethrower_fireloop_3p"
        overrides["flameCooldownSound"] = "weap_flamethrower_cooldown_3p"

    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for k, v in pairs:
        if k in overrides:
            out.append((k, overrides[k]))
        else:
            out.append((k, v))
        seen.add(k)
    for k, v in overrides.items():
        if k not in seen:
            out.append((k, v))
    flat = ["FLAMETABLEFILE"]
    for k, v in out:
        flat.extend((k, v))
    return "\\".join(flat)


def stage_bz_element_weapons(
    tools_root: Path,
    stage_dir: Path,
    allowed_fx_set: set[str] | frozenset[str] | None = None,
) -> list[str]:
    """Generate and stage the 4 zero-FX cloned Phase 2 primary weapons (plus Acid flametables) under stage_dir/weapons/sp/.

    Returns the relative paths (e.g. `weapons/sp/bz_acid_sprayer`) staged. Returns an empty list
    if stock weapon templates are not present under `tools_root/raw/weapons/sp/`.
    """
    raw_weapons_dir = tools_root / "raw" / "weapons" / "sp"
    if not raw_weapons_dir.is_dir():
        return []

    raw_xanim_dir = tools_root / "raw" / "xanim"
    xanim_case_map = build_xanim_case_map(raw_xanim_dir) if raw_xanim_dir.is_dir() else None

    out_dir = stage_dir / "weapons" / "sp"
    out_dir.mkdir(parents=True, exist_ok=True)

    # Stage custom toxic-green FLAMETABLEFILEs for bz_acid_sprayer (0 added FX slots — ADR-0004).
    for ft_name, stock_ft, is_3p in (
        ("bz_acid_flame_firstperson", "quinn_flame_firstperson", False),
        ("bz_acid_flame_thirdperson", "quinn_flame_thirdperson", True),
    ):
        stock_ft_path = raw_weapons_dir / stock_ft
        stock_ft_text = stock_ft_path.read_text(encoding="latin1") if stock_ft_path.is_file() else None
        ft_text = build_acid_flametable_text(stock_ft_text, ft_name, is_third_person=is_3p)
        (out_dir / ft_name).write_text(ft_text, encoding="latin1")

    staged_relpaths: list[str] = []
    for weap_name, template_candidates, overrides in BZ_ELEMENT_WEAPON_SPECS:
        template_path: Path | None = None
        for candidate in template_candidates:
            path = raw_weapons_dir / candidate
            if path.is_file():
                template_path = path
                break
        if template_path is None:
            raise FileNotFoundError(
                f"No stock weapon template found for {weap_name} in {raw_weapons_dir} "
                f"(tried: {', '.join(template_candidates)})"
            )
        stock_text = template_path.read_text(encoding="latin1")
        cloned_text = clone_zero_fx_weapon_file(
            stock_text,
            overrides=overrides,
            allowed_fx_set=allowed_fx_set,
            xanim_case_map=xanim_case_map,
        )
        out_path = out_dir / weap_name
        out_path.write_text(cloned_text, encoding="latin1")
        staged_relpaths.append(f"weapons/sp/{weap_name}")

    return staged_relpaths


def stage_bz_special_item_weapons(
    tools_root: Path,
    stage_dir: Path,
    allowed_fx_set: set[str] | frozenset[str] | None = None,
) -> list[str]:
    """Generate and stage zero-FX item-slot Special Weapons (Portal Grenade, War Club, Blade Boomerang) under stage_dir/weapons/sp/."""
    raw_weapons_dir = tools_root / "raw" / "weapons" / "sp"
    if not raw_weapons_dir.is_dir():
        return []

    raw_xanim_dir = tools_root / "raw" / "xanim"
    xanim_case_map = build_xanim_case_map(raw_xanim_dir) if raw_xanim_dir.is_dir() else None

    out_dir = stage_dir / "weapons" / "sp"
    out_dir.mkdir(parents=True, exist_ok=True)

    staged_items: list[str] = []
    for weap_name, template_candidates, overrides in BZ_SPECIAL_ITEM_WEAPON_SPECS:
        template_path: Path | None = None
        for candidate in template_candidates:
            path = raw_weapons_dir / candidate
            if path.is_file():
                template_path = path
                break
        if template_path is None:
            raise FileNotFoundError(
                f"No stock weapon template found for {weap_name} in {raw_weapons_dir} "
                f"(tried: {', '.join(template_candidates)})"
            )
        stock_text = template_path.read_text(encoding="latin1")
        cloned_text = clone_zero_fx_weapon_file(
            stock_text,
            overrides=overrides,
            allowed_fx_set=allowed_fx_set,
            xanim_case_map=xanim_case_map,
        )
        (out_dir / weap_name).write_text(cloned_text, encoding="latin1")
        staged_items.append(f"weapons/sp/{weap_name}")
    return staged_items


def stage_bz_offhand_weapons(
    tools_root: Path,
    stage_dir: Path,
    allowed_fx_set: set[str] | frozenset[str] | None = None,
) -> list[str]:
    """Generate and stage zero-FX offhand Pack-a-Punch upgrade weapons (PaP Cluster Grenade) under stage_dir/weapons/sp/."""
    raw_weapons_dir = tools_root / "raw" / "weapons" / "sp"
    if not raw_weapons_dir.is_dir():
        return []

    raw_xanim_dir = tools_root / "raw" / "xanim"
    xanim_case_map = build_xanim_case_map(raw_xanim_dir) if raw_xanim_dir.is_dir() else None

    out_dir = stage_dir / "weapons" / "sp"
    out_dir.mkdir(parents=True, exist_ok=True)

    staged_offhand: list[str] = []
    for weap_name, template_candidates, overrides in BZ_OFFHAND_WEAPON_SPECS:
        template_path: Path | None = None
        for candidate in template_candidates:
            path = raw_weapons_dir / candidate
            if path.is_file():
                template_path = path
                break
        if template_path is None:
            raise FileNotFoundError(
                f"No stock weapon template found for {weap_name} in {raw_weapons_dir} "
                f"(tried: {', '.join(template_candidates)})"
            )
        stock_text = template_path.read_text(encoding="latin1")
        cloned_text = clone_zero_fx_weapon_file(
            stock_text,
            overrides=overrides,
            allowed_fx_set=allowed_fx_set,
            xanim_case_map=xanim_case_map,
        )
        (out_dir / weap_name).write_text(cloned_text, encoding="latin1")
        staged_offhand.append(f"weapons/sp/{weap_name}")
    return staged_offhand


def stage_bz_pap_variant_weapons(
    tools_root: Path,
    stage_dir: Path,
    allowed_fx_set: set[str] | frozenset[str] | None = None,
) -> list[str]:
    """Generate and stage the 6 zero-FX Stage-1/Stage-2 PaP variant primaries under stage_dir/weapons/sp/."""
    raw_weapons_dir = tools_root / "raw" / "weapons" / "sp"
    if not raw_weapons_dir.is_dir():
        return []

    raw_xanim_dir = tools_root / "raw" / "xanim"
    xanim_case_map = build_xanim_case_map(raw_xanim_dir) if raw_xanim_dir.is_dir() else None

    out_dir = stage_dir / "weapons" / "sp"
    out_dir.mkdir(parents=True, exist_ok=True)

    staged_variants: list[str] = []
    for weap_name, template_candidates, overrides in BZ_PAP_VARIANT_WEAPON_SPECS:
        template_path: Path | None = None
        for candidate in template_candidates:
            path = raw_weapons_dir / candidate
            if path.is_file():
                template_path = path
                break
        if template_path is None:
            raise FileNotFoundError(
                f"No stock weapon template found for {weap_name} in {raw_weapons_dir} "
                f"(tried: {', '.join(template_candidates)})"
            )
        stock_text = template_path.read_text(encoding="latin1")
        cloned_text = clone_zero_fx_weapon_file(
            stock_text,
            overrides=overrides,
            allowed_fx_set=allowed_fx_set,
            xanim_case_map=xanim_case_map,
        )
        (out_dir / weap_name).write_text(cloned_text, encoding="latin1")
        staged_variants.append(f"weapons/sp/{weap_name}")
    return staged_variants


# Canonical 1x base reserve stock for all 72 playable stock zombie primary weapons across
# Nacht, Verruckt, Shi No Numa, and Der Riese (ADR-0005). Staged into mod.ff with maxAmmo = 3x
# so Double Ammo (2x) and Double PaP (1.5x -> 3x) display true native WaW HUD counts while
# Classic Mode (bz_enabled=0) strictly clamps back to 1x.
STOCK_3X_AMMO_WEAPONS: dict[str, int] = {
    "30cal_bipod": 500,
    "bar": 140,
    "bar_bipod": 140,
    "colt": 80,
    "doublebarrel": 60,
    "doublebarrel_sawed_grip": 60,
    "fg42_bipod": 192,
    "gewehr43": 120,
    "kar98k": 50,
    "kar98k_scoped_zombie": 50,
    "m1carbine": 120,
    "m1garand": 128,
    "m1garand_gl": 128,
    "m1garand_gl_zombie": 128,
    "m1garand_gl_zombie_upgraded": 150,
    "m2_flamethrower_zombie": 300,
    "m2_flamethrower_zombie_upgraded": 300,
    "mg42_bipod": 500,
    "mp40": 192,
    "panzerschrek": 4,
    "panzerschrek_zombie": 20,
    "panzerschrek_zombie_upgraded": 30,
    "ppsh": 355,
    "ptrs41_zombie": 60,
    "ptrs41_zombie_upgraded": 60,
    "ray_gun": 160,
    "ray_gun_upgraded": 200,
    "shotgun": 60,
    "springfield": 50,
    "stg44": 180,
    "sw_357": 80,
    "tesla_gun": 15,
    "tesla_gun_upgraded": 30,
    "thompson": 200,
    "type99_rifle_scoped_zombie": 50,
    "walther": 80,
    "zombie_30cal": 500,
    "zombie_30cal_upgraded": 750,
    "zombie_bar": 140,
    "zombie_bar_upgraded": 180,
    "zombie_colt": 80,
    "zombie_colt_upgraded": 40,
    "zombie_doublebarrel": 60,
    "zombie_doublebarrel_sawed": 60,
    "zombie_doublebarrel_upgraded": 60,
    "zombie_fg42": 192,
    "zombie_fg42_upgraded": 400,
    "zombie_gewehr43": 120,
    "zombie_gewehr43_upgraded": 170,
    "zombie_kar98k": 50,
    "zombie_kar98k_upgraded": 60,
    "zombie_m1carbine": 120,
    "zombie_m1carbine_upgraded": 150,
    "zombie_m1garand": 128,
    "zombie_m1garand_upgraded": 150,
    "zombie_mg42": 500,
    "zombie_mg42_upgraded": 750,
    "zombie_mp40": 192,
    "zombie_mp40_upgraded": 192,
    "zombie_ppsh": 355,
    "zombie_ppsh_upgraded": 700,
    "zombie_shotgun": 60,
    "zombie_shotgun_upgraded": 60,
    "zombie_stg44": 180,
    "zombie_stg44_upgraded": 300,
    "zombie_sw_357": 80,
    "zombie_sw_357_upgraded": 80,
    "zombie_thompson": 200,
    "zombie_thompson_upgraded": 250,
    "zombie_type100_smg": 160,
    "zombie_type100_smg_upgraded": 220,
    "zombie_type99_rifle": 50,
    "zombie_type99_rifle_upgraded": 60,
}

# Remap the 6 non-Der-Riese muzzleflash FX strings used by Nacht/Verruckt/Sumpf stock rifles
# to exact Der Riese equivalents so staging all 72 stock weapons adds 0 FX slots (329/400).
STOCK_WEAPON_FX_REMAP: dict[str, str] = {
    "weapon/muzzleflashes/heavy_view": "weapon/muzzleflashes/fx_30cal_bulletweap_view",
    "weapon/muzzleflashes/heavy": "weapon/muzzleflashes/fx_30cal_bulletweap",
    "weapon/muzzleflashes/rifle_flash_view": "weapon/muzzleflashes/fx_kar98k_view",
    "weapon/muzzleflashes/rifleflash": "weapon/muzzleflashes/fx_kar98k",
    "weapon/muzzleflashes/fx_type99_rifle_view": "weapon/muzzleflashes/fx_kar98k_view",
    "weapon/muzzleflashes/fx_type99_rifle": "weapon/muzzleflashes/fx_kar98k",
}


def build_stock_3x_ammo_weapon_file(
    stock_text: str,
    base_max_ammo: int,
    *,
    xanim_case_map: dict[str, str] | None = None,
) -> str:
    """Return a stock WEAPONFILE with maxAmmo raised to 3x and zero added Der Riese FX slots."""
    pairs = parse_weapon_file(stock_text)
    updated: list[tuple[str, str]] = []
    seen_max = False
    for k, v in pairs:
        if k == "maxAmmo":
            updated.append((k, str(int(base_max_ammo) * 3)))
            seen_max = True
        elif "effect" in k.lower() and v in STOCK_WEAPON_FX_REMAP:
            updated.append((k, STOCK_WEAPON_FX_REMAP[v]))
        elif xanim_case_map and k.lower().endswith("anim") and v and v.lower() in xanim_case_map:
            updated.append((k, xanim_case_map[v.lower()]))
        else:
            updated.append((k, v))
    if not seen_max:
        updated.append(("maxAmmo", str(int(base_max_ammo) * 3)))
    return serialize_weapon_file(updated)


def stage_bz_stock_3x_ammo_weapons(
    tools_root: Path,
    stage_dir: Path,
    steam_game: Path | None = None,
) -> list[str]:
    """Stage 3x maxAmmo overrides for present stock zombie primary weapons under stage_dir/weapons/sp/.

    When `steam_game` is provided, reads matching base weapon files from retail `main/iw_*.iwd`
    first (falling back to Mod Tools `raw/weapons/sp/`) so retail base-game weapon definitions
    are preserved byte-for-byte apart from the 3x `maxAmmo` ceiling.
    """
    raw_weapons_dir = tools_root / "raw" / "weapons" / "sp"
    if not raw_weapons_dir.is_dir():
        return []

    retail_iwd_texts: dict[str, str] = {}
    if steam_game is not None:
        main_dir = steam_game / "main"
        if main_dir.is_dir():
            for iwd_path in sorted(main_dir.glob("iw_*.iwd")):
                try:
                    with ZipFile(iwd_path, "r") as archive:
                        for name in archive.namelist():
                            norm = name.replace("\\", "/")
                            if norm.startswith("weapons/sp/") and not norm.endswith("/"):
                                wname = norm[len("weapons/sp/") :]
                                if wname in STOCK_3X_AMMO_WEAPONS:
                                    retail_iwd_texts[wname] = archive.read(name).decode("latin1")
                except Exception:
                    continue

    raw_xanim_dir = tools_root / "raw" / "xanim"
    xanim_case_map = build_xanim_case_map(raw_xanim_dir) if raw_xanim_dir.is_dir() else None

    out_dir = stage_dir / "weapons" / "sp"
    out_dir.mkdir(parents=True, exist_ok=True)

    staged: list[str] = []
    for weap_name, base_max in sorted(STOCK_3X_AMMO_WEAPONS.items()):
        stock_text = retail_iwd_texts.get(weap_name)
        if stock_text is None:
            src = raw_weapons_dir / weap_name
            if not src.is_file():
                continue
            stock_text = src.read_text(encoding="latin1")
        if not stock_text.startswith("WEAPONFILE"):
            continue
        out_text = build_stock_3x_ammo_weapon_file(
            stock_text,
            base_max,
            xanim_case_map=xanim_case_map,
        )
        (out_dir / weap_name).write_text(out_text, encoding="latin1")
        staged.append(f"weapons/sp/{weap_name}")
    return staged


# Stock iw_14.iwd ptrs41_zombie & m2_flamethrower_zombie reference these xmodels, which exist
# in Nacht/Verruckt/Shi No Numa but were renamed in Der Riese (nazi_zombie_factory.ff).
# Including these 4 xmodels in staged mod.csv (0 added FX) fixes missing PTRS-41 & Flamethrower
# models on Der Riese under fs_game without breaking the other 3 stock maps.
DER_RIESE_COMPAT_XMODELS: tuple[str, ...] = (
    "viewmodel_mp_ptrs41",
    "weapon_mp_ptrs41",
    "viewmodel_usa_flamethrower",
    "weapon_usa_flamethrower",
)

def stage_box_union_assets(tools_root: Path, stage_dir: Path) -> list[str]:
    """Stage the Mystery Box union's stock assets and return their mod.csv lines (Base Zombies ADR-0012).

    Every import's weapon file as an FX-filtered copy (linked into mod.ff: PrecacheItem only finds a weapon
    a loaded zone carries, never one that exists only as an .iwd file), its missing xmodels, xanims,
    HUD icons and the Wunderwaffe's ammo-counter material (the engine names it, no weapon file does: #286),
    and the Wunderwaffe sound aliases as streamed sounds
    (``soundaliases/bz_box_weapons.csv``, built from the stock alias files) with their wavs staged
    under ``sound/`` for waw_gauntlet.iwd, each cut to its RIFF length (#281). Raises when the Mod Tools ``raw/`` lacks one, so a build
    never ships a box gun with a hole in it.
    """
    raw = tools_root / "raw"
    xanim_case = build_xanim_case_map(raw / "xanim")
    missing: list[str] = []
    missing += [f"xmodel {x}" for x in box_weapons.BOX_XMODELS if not _is_nonempty_file(raw / "xmodel" / x)]
    missing += [f"xanim {x}" for x in box_weapons.BOX_XANIMS if x.lower() not in xanim_case]
    missing += [f"material {x}" for x in box_weapons.BOX_MATERIALS if not (raw / "materials" / x).is_file()]
    missing += [f"fx {x}" for x in box_weapons.BOX_STOCK_FX if not (raw / "fx" / f"{x}.efx").is_file()]
    # #398: the Monkey Bomb port's assets (its weapon is in linked_weapons()).
    missing += [f"xmodel {x}" for x in box_weapons.MONKEY_XMODELS if not _is_nonempty_file(raw / "xmodel" / x)]
    missing += [f"xanim {x}" for x in box_weapons.MONKEY_XANIMS if x.lower() not in xanim_case]
    missing += [f"material {x}" for x in box_weapons.MONKEY_MATERIALS if not (raw / "materials" / x).is_file()]
    missing += [f"fx {x}" for x in box_weapons.MONKEY_FX if not (raw / "fx" / f"{x}.efx").is_file()]
    alias_dir = raw / "soundaliases"
    alias_texts = {
        name: (alias_dir / name).read_text(encoding="latin1")
        for name in box_weapons.BOX_SOUND_SOURCES
        if (alias_dir / name).is_file()
    }
    missing += [f"weapon {w}" for w in box_weapons.linked_weapons() if not (raw / "weapons" / "sp" / w).is_file()]
    alias_csvs = {
        box_weapons.BOX_SOUND_ALIAS_FILE: box_weapons.build_sound_alias_csv(alias_texts),
        box_weapons.MONKEY_SOUND_ALIAS_FILE: box_weapons.build_monkey_sound_alias_csv(alias_texts),
    }
    wavs: dict[str, Path | None] = {}
    loaded_wavs: dict[str, Path | None] = {}
    for alias_csv in alias_csvs.values():
        for rel in box_weapons.sound_alias_files(alias_csv):
            wavs.setdefault(rel, _find_case_insensitive(raw / "sound", rel))
        # Loaded aliases (#281: their only wavs are XWMA, which the engine never streams): the linker reads them from raw/.
        for rel in box_weapons.sound_alias_files(alias_csv, streamed=False):
            loaded_wavs.setdefault(rel, _find_case_insensitive(raw / "sound", rel))
    missing += [f"sound {rel}" for rel, src in wavs.items() if src is None]
    missing += [f"sound {rel}" for rel, src in loaded_wavs.items() if src is None]
    if missing:
        raise FileNotFoundError(f"Mystery Box union assets missing from {raw}: {', '.join(missing)}")
    out_dir = stage_dir / "soundaliases"
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, alias_csv in alias_csvs.items():
        (out_dir / f"{name}.csv").write_text(alias_csv, encoding="latin1")
    # The link copies go to a link-only folder; stage_dir/weapons/sp (packed into waw_gauntlet.iwd)
    # keeps the ADR-0005 files stage_bz_stock_3x_ammo_weapons() staged there (3x maxAmmo, stock FX).
    link_dir = stage_dir / box_weapons.BOX_LINK_DIR / "weapons" / "sp"
    link_dir.mkdir(parents=True, exist_ok=True)
    for weapon in box_weapons.linked_weapons():
        (link_dir / weapon).write_text(box_link_weapon_text(raw, stage_dir, weapon, xanim_case), encoding="latin1")
    # The Mod Tools copies carry junk after their RIFF body, and the engine refuses a streamed wav whose
    # size disagrees with its header ("Invalid file (incorrect length)", #281): ship the RIFF body alone.
    # The pre-link audit (build_audit.audit_streamed_sounds) fails the build on any staged wav still off.
    for rel, src in wavs.items():
        dst = stage_dir / "sound" / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(streamed_wav.trim_to_riff_length(src.read_bytes()))
    # The linker embeds a loaded wav's file as it finds it in raw/ (junk tail included; the stock zones hold the
    # RIFF body alone), so the trimmed copies overlay raw/sound for the link, under their raw/ spelling.
    for src in loaded_wavs.values():
        dst = stage_dir / box_weapons.BOX_LINK_DIR / src.relative_to(raw)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(streamed_wav.trim_to_riff_length(src.read_bytes()))
    # #398: the Mod Tools raw/animtrees/zombie_cymbal_monkey.atr is a bad extract (the 13-byte tree, a NUL, then
    # 4.8 KB of the zone that followed it). The clean tree Der Riese's own zone carries is staged, and, as the
    # linker reads raw/ ahead of the mod folder, overlays raw/ for the link (_overlay_staged_ui_into_raw).
    atr = stage_dir / box_weapons.MONKEY_ANIMTREE
    atr.parent.mkdir(parents=True, exist_ok=True)
    atr.write_bytes(box_weapons.MONKEY_ANIMTREE_TEXT.encode("ascii"))
    lines = []
    for line in box_weapons.mod_csv_lines():
        kind, _, name = line.partition(",")
        if kind == "xanim":
            line = f"xanim,{xanim_case.get(name.lower(), name)}"
        lines.append(line)
    return lines


def box_link_weapon_text(raw: Path, stage_dir: Path, weapon: str, xanim_case: dict[str, str]) -> str:
    """The FX-filtered copy of ``weapon`` linked into mod.ff (Base Zombies ADR-0012).

    Built from the same text the .iwd ships (the ADR-0005 3x-maxAmmo file when one is staged, else the
    Mod Tools raw/ file), with FX fields cleared unless all maps load them or they are the approved
    tesla weapon FX. The two copies differ only in FX.
    """
    staged = stage_dir / "weapons" / "sp" / weapon
    if staged.is_file() and weapon in STOCK_3X_AMMO_WEAPONS:
        text = staged.read_text(encoding="latin1")
    else:
        text = (raw / "weapons" / "sp" / weapon).read_text(encoding="latin1")
        if weapon in STOCK_3X_AMMO_WEAPONS:
            text = build_stock_3x_ammo_weapon_file(text, STOCK_3X_AMMO_WEAPONS[weapon], xanim_case_map=xanim_case)
    # Only the Wunderwaffe may keep additional weapon-file effects. The other imports
    # still use the original zero-added-FX policy.
    allowed_fx = VERIFIED_ALL_4_MAP_FX
    if weapon == "tesla_gun":
        allowed_fx = allowed_fx.union(box_weapons.BOX_TESLA_WEAPON_FX)
    return clone_zero_fx_weapon_file(text, {}, allowed_fx_set=allowed_fx, xanim_case_map=xanim_case)


def _find_case_insensitive(root: Path, rel: str) -> Path | None:
    """root/rel matched one path segment at a time without case (the Mod Tools raw/ mixes cases)."""
    current = root
    for part in rel.replace("\\", "/").split("/"):
        if not current.is_dir():
            return None
        match = next((child for child in current.iterdir() if child.name.lower() == part.lower()), None)
        if match is None:
            return None
        current = match
    return current if current.is_file() else None


CUSTOM_WEAPON_MANIFEST_NAME = ".bz_weapons_manifest.json"
CUSTOM_WEAPON_MANIFEST_VERSION = 1


def _custom_weapon_manifest_path(tools_root: Path) -> Path:
    return tools_root / "model_export" / bz_models.ASSET_SUBDIR / CUSTOM_WEAPON_MANIFEST_NAME


def _custom_weapon_source_digest() -> str:
    hasher = hashlib.sha256()
    hasher.update(Path(bz_models.__file__).read_bytes())
    return hasher.hexdigest()


def _expected_custom_image_stems() -> tuple[list[str], list[str]]:
    direct_images: list[str] = []
    spec_stems: list[str] = []
    for spec in bz_models.MATERIAL_SPECS:
        stem = spec.name.removeprefix("mtl_")
        if spec.material_type in ("model unlit", "effect", "2d"):
            direct_images.append(f"{stem}_c")
        else:
            direct_images.append(f"{stem}_c")
            direct_images.append(f"{stem}_n")
            spec_stems.append(f"{stem}_s")
    return direct_images, spec_stems


def _find_xmodel_payloads(subdir: Path, xm: str) -> list[Path]:
    """Return exact compiled xmodelparts/xmodelsurfs payload files for single-LOD xm (`xm`, `xm0`, or `xm1`)."""
    if not subdir.is_dir():
        return []
    pat = re.compile(rf"^{re.escape(xm)}[01]?$")
    return sorted(p for p in subdir.iterdir() if p.is_file() and pat.match(p.name))


def _is_owned_spec_iwi_name(filename: str, spec_stem: str) -> bool:
    """Return True iff filename is a WaW-hashed packed spec map for our exact material's gloss map."""
    gloss_stem = spec_stem.removesuffix("_s") + "_g"
    m = re.fullmatch(rf"~{re.escape(spec_stem)}-rgb&([^~]+)~[0-9a-fA-F]{{8}}\.iwi", filename)
    if m is None:
        return False
    gloss_frag = m.group(1)
    # WaW 1.7 converter.exe truncates `~<spec_stem>-rgb&<gloss_stem>` at 29 chars before `~<8-hex>`.
    # Long stems (e.g. bz_pap_cluster_steel_s, 22 chars) leave 1-2 chars for gloss_frag.
    max_frag = max(1, 29 - (len(spec_stem) + 6))
    min_frag = min(3, max_frag)
    return len(gloss_frag) >= min_frag and gloss_stem.startswith(gloss_frag)


def _find_spec_iwis(img_dir: Path, spec_stem: str) -> list[Path]:
    if not img_dir.is_dir():
        return []
    return [
        p
        for p in sorted(img_dir.glob(f"~{spec_stem}-rgb&*.iwi"))
        if p.is_file() and _is_owned_spec_iwi_name(p.name, spec_stem)
    ]


def _extract_material_packed_spec_name(mtl_path: Path, spec_stem: str) -> str | None:
    """Extract the exact packed spec .iwi filename referenced inside a compiled WaW material binary (A14/A15/A17/S18/S20).

    Returns None when the material binary has no embedded packed-spec token (e.g., minimal test fixtures).
    Raises ValueError if an embedded token for spec_stem is malformed (e.g. non-8-hex hash) or references
    an unowned gloss map, preventing fallback to unreferenced files.
    """
    if not _is_nonempty_file(mtl_path):
        return None
    raw_bytes = mtl_path.read_bytes()
    pat = re.compile(rb"~" + re.escape(spec_stem.encode("ascii")) + rb"-rgb&[^\x00\s]*")
    matches = list(pat.finditer(raw_bytes))
    if not matches:
        return None
    owned_candidates: set[str] = set()
    bad_tokens: list[str] = []
    for m in matches:
        token = m.group(0).decode("ascii", errors="replace")
        candidate = token + ".iwi"
        if _is_owned_spec_iwi_name(candidate, spec_stem):
            owned_candidates.add(candidate)
        else:
            bad_tokens.append(token)
    if bad_tokens or len(owned_candidates) != 1:
        raise ValueError(
            f"Compiled material {mtl_path.name} references unowned, malformed, or conflicting packed spec image(s): "
            f"{bad_tokens or sorted(owned_candidates)}"
        )
    return next(iter(owned_candidates))


def _is_owned_manifest_output(group: str, rel: str) -> bool:
    """Validate that a manifest output path stays strictly inside our managed directories and custom asset names."""
    if not isinstance(rel, str) or "\\" in rel or rel.startswith("/") or ".." in Path(rel).parts:
        return False
    parts = Path(rel).parts
    if len(parts) != 2 or parts[0] != group:
        return False
    name = parts[1]
    if group == "materials":
        return name in bz_models.ALL_CUSTOM_MATERIALS
    if group == "xmodel":
        return name in bz_models.ALL_CUSTOM_XMODELS
    if group in ("xmodelparts", "xmodelsurfs"):
        return any(re.fullmatch(rf"{re.escape(xm)}[01]?", name) for xm in bz_models.ALL_CUSTOM_XMODELS)
    if group == "images":
        direct_images, spec_stems = _expected_custom_image_stems()
        if name in {f"{img}.iwi" for img in direct_images}:
            return True
        return any(_is_owned_spec_iwi_name(name, stem) for stem in spec_stems)
    return False


def _read_custom_weapon_manifest(manifest_path: Path) -> dict | None:
    if not manifest_path.is_file():
        return None
    try:
        data = json.loads(manifest_path.read_text(encoding="ascii"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("version") != CUSTOM_WEAPON_MANIFEST_VERSION:
        return None
    return data


def _is_nonempty_file(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def _manifest_cache_valid(manifest: dict, raw_dir: Path, expected_digest: str) -> bool:
    if manifest.get("digest") != expected_digest:
        return False
    summary = manifest.get("summary")
    outputs = manifest.get("outputs")
    if not isinstance(summary, dict) or not isinstance(outputs, dict):
        return False
    if summary.get("materials") != list(bz_models.ALL_CUSTOM_MATERIALS):
        return False
    if summary.get("xmodels") != list(bz_models.ALL_CUSTOM_XMODELS):
        return False

    group_to_dir = {
        "materials": "materials",
        "xmodels": "xmodel",
        "xmodelparts": "xmodelparts",
        "xmodelsurfs": "xmodelsurfs",
        "images": "images",
    }
    for group, subdir in group_to_dir.items():
        entries = outputs.get(group)
        if not isinstance(entries, list) or not entries:
            return False
        for rel in entries:
            if not _is_owned_manifest_output(subdir, rel) or not _is_nonempty_file(raw_dir / rel):
                return False

    parts_names = {Path(rel).name for rel in outputs["xmodelparts"]}
    surfs_names = {Path(rel).name for rel in outputs["xmodelsurfs"]}
    for xm in bz_models.ALL_CUSTOM_XMODELS:
        pat = re.compile(rf"^{re.escape(xm)}[01]?$")
        if f"xmodel/{xm}" not in outputs["xmodels"]:
            return False
        if not any(pat.match(n) for n in parts_names):
            return False
        if not any(pat.match(n) for n in surfs_names):
            return False

    img_names = {Path(rel).name for rel in outputs["images"]}
    direct_images, spec_stems = _expected_custom_image_stems()
    for img in direct_images:
        if f"{img}.iwi" not in img_names:
            return False
    for stem in spec_stems:
        if not any(_is_owned_spec_iwi_name(n, stem) for n in img_names):
            return False
    return True


def _convert_single(asset_type: str, asset_name: str, steam_root: Path, dev_root: Path) -> None:
    env = os.environ.copy()
    env["WAW_STEAM_ROOT"] = str(steam_root)
    env["WAW_DEV_ROOT"] = str(dev_root)

    cmd = [str(OPEN_TOOL_SH), "converter", "-single", asset_type, asset_name, "-n"]
    res = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
        check=False,
    )
    if res.returncode != 0 or "Conversion failed" in (res.stdout or ""):
        raise RuntimeError(
            f"converter.exe failed for {asset_type} {asset_name!r} (rc={res.returncode}):\n"
            f"{(res.stdout or '').strip()}"
        )


def compile_custom_weapon_assets(
    tools_root: Path,
    steam_root: Path,
    dev_root: Path,
    force: bool = False,
) -> dict[str, list[str]]:
    """Leased wrapper: converter.exe outputs land in the shared ``tools_root/raw`` workspace."""
    with exclusive_build(tools_root, label="compile_custom_weapon_assets"):
        summary = _compile_custom_weapon_assets_locked(tools_root, steam_root, dev_root, force)
        _compile_vending_assets_locked(tools_root, steam_root, dev_root, force)
        return summary


def _vending_manifest_path(tools_root: Path) -> Path:
    return tools_root / "raw" / "bz_vending_manifest.json"


def _vending_source_digest(stock: bytes, tools_root: Path) -> str:
    """Every input of the Perk Machine assets: the reskin module, the generator it borrows (badge
    icons, TGA and GDT writers), the stock xmodel and the stock Speed Cola .iwi images."""
    hasher = hashlib.sha256()
    hasher.update(Path(bz_vending_reskin.__file__).read_bytes())
    hasher.update(Path(bz_models.__file__).read_bytes())
    hasher.update(stock)
    for image in (bz_vending_reskin.STOCK_BODY_IMAGE, bz_vending_reskin.STOCK_LOGO_IMAGE):
        hasher.update(image.encode("ascii"))
        hasher.update(bz_vending_reskin.find_stock_image([tools_root / "main"], image) or b"<missing>")
    return hasher.hexdigest()


def _vending_outputs(raw_dir: Path) -> list[Path]:
    return [
        *(raw_dir / "materials" / m for m in bz_vending_reskin.VENDING_MATERIALS),
        *(raw_dir / "images" / f"{img}.iwi" for img in bz_vending_reskin.VENDING_IMAGES),
        *(raw_dir / "xmodel" / xm for xm in bz_vending_reskin.VENDING_XMODELS),
    ]


def _compile_vending_assets_locked(tools_root: Path, steam_root: Path, dev_root: Path, force: bool = False) -> list[str]:
    """Gauntlet Roguelite Perk Machines: reskinned copies of the stock Speed Cola machine.

    Skipped (returns []) when the Mod Tools have no stock ``raw/xmodel/zombie_vending_sleight_on``;
    ``stage_mod_files`` then refuses to stage a build without the machines. Refuses a synthetic
    texture base: the stock Speed Cola textures must come from ``main/iw_*.iwd``.
    """
    raw_dir = tools_root / "raw"
    stock = raw_dir / "xmodel" / bz_vending_reskin.STOCK_BASE_XMODEL
    if not _is_nonempty_file(stock):
        return []
    digest = _vending_source_digest(stock.read_bytes(), tools_root)
    manifest_path = _vending_manifest_path(tools_root)
    outputs = _vending_outputs(raw_dir)
    if not force and manifest_path.is_file():
        try:
            cached = json.loads(manifest_path.read_text(encoding="ascii"))
        except (OSError, ValueError):
            cached = None
        if isinstance(cached, dict) and cached.get("digest") == digest and all(_is_nonempty_file(p) for p in outputs):
            return list(bz_vending_reskin.VENDING_XMODELS)
    manifest_path.unlink(missing_ok=True)

    summary = bz_vending_reskin.generate_vending_assets(tools_root)
    if not summary["from_stock"]:
        raise FileNotFoundError(
            f"Perk Machine reskins need the stock Speed Cola textures from {tools_root / 'main'}/iw_*.iwd"
        )
    for out in outputs:
        out.unlink(missing_ok=True)
    env = os.environ.copy()
    env["WAW_STEAM_ROOT"] = str(steam_root)
    env["WAW_DEV_ROOT"] = str(dev_root)
    for mtl in summary["materials"]:
        cmd = [str(OPEN_TOOL_SH), "converter", "-single", "material", mtl, "-n"]
        res = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, env=env, check=False)
        if res.returncode != 0 or "Conversion failed" in (res.stdout or ""):
            raise RuntimeError(f"converter.exe failed for material {mtl!r} (rc={res.returncode}):\n{(res.stdout or '').strip()}")
    bz_vending_reskin.build_vending_xmodels(stock, raw_dir / "xmodel")
    missing = [str(p) for p in outputs if not _is_nonempty_file(p)]
    if missing:
        raise FileNotFoundError(f"Perk Machine assets missing after conversion: {', '.join(missing)}")
    manifest_path.write_text(json.dumps({"digest": digest, "outputs": [p.relative_to(raw_dir).as_posix() for p in outputs]},
                                        indent=2) + "\n", encoding="ascii")
    return list(bz_vending_reskin.VENDING_XMODELS)


def stage_vending_images(tools_root: Path, stage_dir: Path) -> list[str]:
    """Copy the Perk Machine .iwi images into stage_dir/images/ for the mod .iwd (when the machines are built)."""
    raw_dir = tools_root / "raw"
    if not any((raw_dir / "xmodel" / xm).is_file() for xm in bz_vending_reskin.VENDING_XMODELS):
        return []
    out_dir = stage_dir / "images"
    out_dir.mkdir(parents=True, exist_ok=True)
    staged: list[str] = []
    for img in bz_vending_reskin.VENDING_IMAGES:
        src = raw_dir / "images" / f"{img}.iwi"
        if not _is_nonempty_file(src):
            raise FileNotFoundError(f"Perk Machine image missing: {src}")
        shutil.copyfile(src, out_dir / src.name)
        staged.append(f"images/{src.name}")
    return staged


def _compile_custom_weapon_assets_locked(
    tools_root: Path,
    steam_root: Path,
    dev_root: Path,
    force: bool = False,
) -> dict[str, list[str]]:
    """Generate and compile custom Phase 2 weapon XMODELs and materials via Treyarch's converter.exe.

    Checks the JSON build manifest before invoking generate_all_assets() or converter.exe,
    invalidates any prior manifest before replacing outputs so failed conversions never leave
    a stale cache hit, verifies every compiled material, xmodel, xmodelparts, xmodelsurfs,
    and non-empty .iwi output, and cleans strictly owned paths without touching unrelated files.
    """
    raw_dir = tools_root / "raw"
    manifest_path = _custom_weapon_manifest_path(tools_root)
    digest = _custom_weapon_source_digest()

    prior_manifest = _read_custom_weapon_manifest(manifest_path)
    if not force and prior_manifest is not None and _manifest_cache_valid(prior_manifest, raw_dir, digest):
        return prior_manifest["summary"]

    # Invalidate any prior success manifest BEFORE modifying or converting outputs (S11)
    # so a partial/failed converter run can never be accepted by a subsequent build.
    manifest_path.unlink(missing_ok=True)

    summary = bz_models.generate_all_assets(tools_root)

    direct_images = [img for img in summary["images"] if not img.endswith(("_s", "_g"))]
    spec_stems = [img for img in summary["images"] if img.endswith("_s")]
    expected_materials = [raw_dir / "materials" / mtl for mtl in summary["materials"]]
    expected_xmodels = [raw_dir / "xmodel" / xm for xm in summary["xmodels"]]
    expected_direct_imgs = [raw_dir / "images" / f"{img}.iwi" for img in direct_images]

    # Remove ONLY validated owned prior-manifest paths and exact single-LOD / direct custom outputs (A5/A10/S13).
    # Never glob-delete arbitrary packed spec .iwi files not recorded in our prior manifest, so foreign packed
    # images sharing a truncated gloss prefix with a different hash survive untouched.
    group_to_dir = {
        "materials": "materials",
        "xmodels": "xmodel",
        "xmodelparts": "xmodelparts",
        "xmodelsurfs": "xmodelsurfs",
        "images": "images",
    }
    if prior_manifest is not None and isinstance(prior_manifest.get("outputs"), dict):
        for group, entries in prior_manifest["outputs"].items():
            subdir = group_to_dir.get(group)
            if subdir and isinstance(entries, list):
                for rel in entries:
                    if _is_owned_manifest_output(subdir, rel):
                        (raw_dir / rel).unlink(missing_ok=True)
    # Before unlinking our compiled materials, remove any exact owned packed spec .iwi referenced by them
    # so manifestless retries after an aborted conversion self-heal without touching foreign peers (F26).
    for stem in spec_stems:
        mtl_path = raw_dir / "materials" / f"mtl_{stem.removesuffix('_s')}"
        try:
            prev_ref = _extract_material_packed_spec_name(mtl_path, stem)
        except ValueError:
            prev_ref = None
        if prev_ref is not None:
            (raw_dir / "images" / prev_ref).unlink(missing_ok=True)
    for out_path in (*expected_materials, *expected_xmodels, *expected_direct_imgs):
        out_path.unlink(missing_ok=True)
    for xm in summary["xmodels"]:
        for sub in ("xmodelparts", "xmodelsurfs"):
            for stale in _find_xmodel_payloads(raw_dir / sub, xm):
                stale.unlink(missing_ok=True)

    pre_spec_meta: dict[str, dict[str, tuple[int, int]]] = {
        stem: {p.name: (p.stat().st_mtime_ns, p.stat().st_size) for p in _find_spec_iwis(raw_dir / "images", stem)}
        for stem in spec_stems
    }
    for mtl in summary["materials"]:
        _convert_single("material", mtl, steam_root, dev_root)
    for xm in summary["xmodels"]:
        _convert_single("xmodel", xm, steam_root, dev_root)

    missing: list[str] = []
    recorded_materials: list[str] = []
    recorded_xmodels: list[str] = []
    recorded_parts: list[str] = []
    recorded_surfs: list[str] = []
    recorded_images: list[str] = []

    for p in expected_materials:
        if _is_nonempty_file(p):
            recorded_materials.append(p.relative_to(raw_dir).as_posix())
        else:
            missing.append(str(p))

    for xm, p in zip(summary["xmodels"], expected_xmodels):
        if _is_nonempty_file(p):
            recorded_xmodels.append(p.relative_to(raw_dir).as_posix())
        else:
            missing.append(str(p))
        parts = [f for f in _find_xmodel_payloads(raw_dir / "xmodelparts", xm) if _is_nonempty_file(f)]
        if parts:
            recorded_parts.extend(f.relative_to(raw_dir).as_posix() for f in parts)
        else:
            missing.append(str(raw_dir / "xmodelparts" / xm))
        surfs = [f for f in _find_xmodel_payloads(raw_dir / "xmodelsurfs", xm) if _is_nonempty_file(f)]
        if surfs:
            recorded_surfs.extend(f.relative_to(raw_dir).as_posix() for f in surfs)
        else:
            missing.append(str(raw_dir / "xmodelsurfs" / xm))

    for p in expected_direct_imgs:
        if _is_nonempty_file(p):
            recorded_images.append(p.relative_to(raw_dir).as_posix())
        else:
            missing.append(str(p))

    # Identify exact converter-owned packed specular maps using the same strict ownership predicate as
    # cache validation and staging (A10/A11/A14/S16/S18):
    # - When the compiled material binary embeds an exact packed image name, require THAT exact file
    #   to exist, be non-empty, AND have been freshly written/updated during this conversion run.
    # - Otherwise (synthetic mock material binary without embedded image strings), require newly
    #   created/updated valid owned packed images from this conversion run.
    for stem in spec_stems:
        mtl_path = raw_dir / "materials" / f"mtl_{stem.removesuffix('_s')}"
        try:
            ref_name = _extract_material_packed_spec_name(mtl_path, stem)
        except ValueError as exc:
            missing.append(str(exc))
            continue
        if ref_name is not None:
            ref_path = raw_dir / "images" / ref_name
            if (
                _is_nonempty_file(ref_path)
                and pre_spec_meta[stem].get(ref_name) != (ref_path.stat().st_mtime_ns, ref_path.stat().st_size)
            ):
                owned_spec = [ref_path]
            else:
                owned_spec = []
        else:
            candidates = [f for f in _find_spec_iwis(raw_dir / "images", stem) if _is_nonempty_file(f)]
            owned_spec = [
                f
                for f in candidates
                if pre_spec_meta[stem].get(f.name) != (f.stat().st_mtime_ns, f.stat().st_size)
            ]
        if owned_spec:
            recorded_images.extend(f.relative_to(raw_dir).as_posix() for f in owned_spec)
        else:
            expected_label = ref_name if ref_name is not None else f"~{stem}-rgb&*.iwi"
            missing.append(str(raw_dir / "images" / expected_label))

    if missing:
        raise RuntimeError(f"Custom weapon conversion succeeded but outputs are missing or empty: {missing}")

    manifest_data = {
        "version": CUSTOM_WEAPON_MANIFEST_VERSION,
        "digest": digest,
        "summary": summary,
        "outputs": {
            "materials": sorted(set(recorded_materials)),
            "xmodels": sorted(set(recorded_xmodels)),
            "xmodelparts": sorted(set(recorded_parts)),
            "xmodelsurfs": sorted(set(recorded_surfs)),
            "images": sorted(set(recorded_images)),
        },
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=manifest_path.parent) as tmp:
        staged_manifest = Path(tmp) / manifest_path.name
        staged_manifest.write_text(json.dumps(manifest_data, indent=2, sort_keys=True) + "\n", encoding="ascii")
        staged_manifest.replace(manifest_path)
    return summary


def stage_custom_weapon_images(tools_root: Path, stage_dir: Path) -> list[str]:
    """Copy ONLY the exact owned compiled custom weapon .iwi images into stage_dir/images/ for IWD packing."""
    raw_dir = tools_root / "raw"
    raw_images_dir = raw_dir / "images"
    if not raw_images_dir.is_dir():
        return []

    out_dir = stage_dir / "images"
    staged_relpaths: list[str] = []

    manifest = _read_custom_weapon_manifest(_custom_weapon_manifest_path(tools_root))
    if manifest is not None and isinstance(manifest.get("outputs", {}).get("images"), list):
        candidates: list[Path] = []
        missing: list[str] = []
        for rel in sorted(manifest["outputs"]["images"]):
            if not _is_owned_manifest_output("images", rel):
                continue
            src = raw_dir / rel
            if not _is_nonempty_file(src):
                missing.append(str(src))
            else:
                candidates.append(src)
        if missing:
            raise FileNotFoundError(
                f"Manifest-recorded custom weapon images are missing or empty: {', '.join(missing)}"
            )
    else:
        direct_images, spec_stems = _expected_custom_image_stems()
        candidates = []
        for img in direct_images:
            p = raw_images_dir / f"{img}.iwi"
            if _is_nonempty_file(p):
                candidates.append(p)
        for stem in spec_stems:
            mtl_path = raw_dir / "materials" / f"mtl_{stem.removesuffix('_s')}"
            ref_name = _extract_material_packed_spec_name(mtl_path, stem)
            if ref_name is not None:
                p = raw_images_dir / ref_name
                if not _is_nonempty_file(p):
                    raise FileNotFoundError(f"Compiled material {mtl_path.name} references missing packed image: {p}")
                candidates.append(p)
            else:
                matches = [p for p in _find_spec_iwis(raw_images_dir, stem) if _is_nonempty_file(p)]
                if len(matches) == 1:
                    candidates.append(matches[0])
                elif len(matches) > 1:
                    raise FileNotFoundError(
                        f"Manifest missing and multiple packed images match {stem} without a compiled material reference: "
                        f"{[m.name for m in matches]}"
                    )
        candidates = sorted(set(candidates))

    for src_path in candidates:
        out_dir.mkdir(parents=True, exist_ok=True)
        dst_path = out_dir / src_path.name
        shutil.copy2(src_path, dst_path)
        staged_relpaths.append(f"images/{src_path.name}")
    return staged_relpaths


ROGUELITE_GSC = "maps/_gauntlet_roguelite.gsc"


def missing_roguelite_machine_models(mod_csv_text: str, staged_gsc_relpaths: list[str]) -> list[str]:
    """Perk Machine xmodels a staged ``_gauntlet_roguelite.gsc`` needs but ``mod.csv`` does not link.

    The script builds model names at run time (``"bz_vending_" + perk``), so the asset-closure
    audit cannot see them; without this check a build could ship machines that never precache.
    """
    staged = {rel.replace("\\", "/").lstrip("/").lower() for rel in staged_gsc_relpaths}
    if ROGUELITE_GSC not in staged:
        return []
    linked = {line.strip().lower() for line in mod_csv_text.splitlines()}
    return [xm for xm in bz_vending_reskin.VENDING_XMODELS if f"xmodel,{xm}".lower() not in linked]


def generate_staged_mod_csv(
    base_csv_text: str,
    staged_gsc_relpaths: list[str],
    staged_weapon_relpaths: list[str] | None = None,
    extra_xmodels: list[str] | None = None,
    extra_materials: list[str] | None = None,
    extra_entries: list[str] | None = None,
) -> str:
    """Ensure mod.csv includes all staged _bz_*.gsc, BZ-patched stock scripts, cloned bz_* weapons, and compat xmodels.

    ``extra_entries`` are whole ``<type>,<name>[,...]`` lines appended in order (the Mystery Box union's
    stock assets, Base Zombies ADR-0012).
    """
    newline = "\r\n" if "\r\n" in base_csv_text else "\n"
    existing_lines = {line.strip().lower() for line in base_csv_text.splitlines()}
    additions: list[str] = []
    for rel in sorted(staged_gsc_relpaths):
        norm = rel.replace("\\", "/").lstrip("/")
        stem = Path(norm).name.lower()
        is_bz_script = (
            stem.startswith("_bz_")
            or stem.startswith("_zombiemode_weapons_bz_")
            or stem.startswith("_zombiemode_perks_bz_")
            or stem.startswith("_zombiemode_dogs_bz_")
            or stem.startswith("_zombiemode_powerups_bz_")
            or stem.startswith("_zombiemode_spawner_bz_")
            or stem.startswith("_zombiemode_blockers_gauntlet_")
            or stem
            in (
                "_zombiemode_score.gsc",
                "_zombiemode_bowie.gsc",
                "_laststand.gsc",
                "_callbackglobal.gsc",
                "nazi_zombie_sumpf_trap_pendulum.gsc",
                "nazi_zombie_sumpf_trap_perk_electric.gsc",
                "_gameskill.gsc",
                "_zombiemode_tesla.gsc",
                "_callbacks.csc",
                "nazi_zombie_factory_teleporter.gsc",
                "nazi_zombie_sumpf_blockers.gsc",
            )
        )
        if not is_bz_script:
            continue
        entry = f"rawfile,{norm}"
        if entry.lower() not in existing_lines:
            existing_lines.add(entry.lower())
            additions.append(entry)

    for rel in sorted(staged_weapon_relpaths or []):
        norm = rel.replace("\\", "/").lstrip("/")
        if norm.lower().startswith("weapons/"):
            weap_ref = norm[len("weapons/") :]
        else:
            weap_ref = norm
        entry = f"weapon,{weap_ref}"
        if entry.lower() not in existing_lines:
            existing_lines.add(entry.lower())
            additions.append(entry)

    for xmodel in sorted(extra_xmodels or []):
        entry = f"xmodel,{xmodel}"
        if entry.lower() not in existing_lines:
            existing_lines.add(entry.lower())
            additions.append(entry)

    for mat in sorted(extra_materials or []):
        entry = f"material,{mat}"
        if entry.lower() not in existing_lines:
            existing_lines.add(entry.lower())
            additions.append(entry)

    for entry in extra_entries or []:
        if entry.lower() not in existing_lines:
            existing_lines.add(entry.lower())
            additions.append(entry)

    if not additions:
        return base_csv_text

    suffix = "" if base_csv_text.endswith(("\n", "\r")) else newline
    return base_csv_text + suffix + newline.join(additions) + newline


# ---------------------------------------------------------------------------
# Base Zombies Stock Menu Patchers (layered cleanly on Gauntlet-patched menus)
# ---------------------------------------------------------------------------


def patch_main_menu_bz(source: str) -> str:
    """Add Solo 'ENHANCED MODE' launch entry and Classic bz_enabled=0 reset to ui/main.menu."""
    newline = "\r\n" if "\r\n" in source else "\n"
    text = source

    # The offline profile switch reloads command-line dvars. Never take the
    # automatic branch when the player explicitly opens Select Online Profile.
    manual = "setdvar ui_playerProfileAlreadyChosen 0; open player_profile"
    if "setdvar bz_kino_offline" not in text:
        text = text.replace(manual, 'setdvar bz_kino_offline "0"; ' + manual)

    # Stock Host LAN appends SET_DEFAULT_MAP_AND_MODE even after opening
    # the lobby. Only the five-map launcher can switch to the Kino package.
    if "@MENU_HOST_LAN_CAP" in text and "BZ_KINO_MANUAL_HOST" not in text:
        button = re.search(r'(?m)^[ \t]*CHOICE_BUTTON_FOCUS_VIS_NOHI_EX\( 3, "@MENU_HOST_LAN_CAP", [^\r\n]+', text)
        visible = "!localVarBool( ui_hideBack )"
        if not button or visible not in button[0] or "SETUP_ACTION_HOSTLAN" not in button[0]:
            raise ValueError("Unexpected Host LAN button in ui/main.menu")
        stock = button[0].replace(visible, visible + " && dvarInt( bz_kino_installed ) != 1")
        kino = button[0].replace(visible, visible + " && dvarInt( bz_kino_installed ) == 1")
        kino = kino.replace("SETUP_ACTION_HOSTLAN", "BZ_KINO_MANUAL_HOST").replace("name hostlan", "name bz_hostlan")
        text = text[:button.start()] + stock + newline + kino + text[button.end():]

    # 1. Ensure LOCAL_ZOMBIE_RESET resets all 6 bz_*_enabled gates to 0 alongside gauntlet_enabled 0
    if "set bz_enabled 0" not in text:
        reset_re = re.compile(r'(set gauntlet_enabled 0)";')
        new_text, count = reset_re.subn(
            r'\1; set gauntlet_roguelite 0; set bz_enabled 0; set bz_perks_enabled 0; set bz_classes_enabled 0; set bz_pap_enabled 0; set bz_elements_enabled 0; set bz_companions_enabled 0; set gauntlet_lobby_arrival idle";',
            text,
            count=1,
        )
        if count != 1:
            raise ValueError("Could not locate LOCAL_ZOMBIE_RESET gauntlet_enabled reset in ui/main.menu")
        text = new_text

    # 2. Add Enhanced Mode (slot 5) and Roguelite (slot 6) after Zombie Gauntlet.
    if "BZ_SOLO_START_ACTION" not in text:
        gauntlet_btn_re = re.compile(
            r'^(?P<indent>[ \t]*)CHOICE_BUTTON_VIS\(\s*4,\s*"ZOMBIE GAUNTLET"[^\n]*$',
            re.MULTILINE,
        )
        match = gauntlet_btn_re.search(text)
        if match is None:
            raise ValueError("Could not locate Solo ZOMBIE GAUNTLET button in ui/main.menu")
        indent = match.group("indent")
        buttons = (
            f'{indent}CHOICE_BUTTON_VIS( 5, "ENHANCED MODE", '
            f'BZ_SOLO_START_ACTION, when( !localvarBool( ui_hideBack ) && dvarInt( bz_kino_installed ) != 1 ); ){newline}'
            f'{indent}WAW_SOLO_SUMMARY_VIS( 5, "Der Riese with new perks, classes, gear and Companions.", dvarInt( bz_kino_installed ) != 1 ){newline}'
            f'{indent}CHOICE_BUTTON_VIS( 5, "ENHANCED MODE", '
            f'BZ_SOLO_START_PICKER, when( !localvarBool( ui_hideBack ) && dvarInt( bz_kino_installed ) == 1 ); ){newline}'
            f'{indent}WAW_SOLO_SUMMARY_VIS( 5, "Choose a map with new perks, classes, gear and Companions.", dvarInt( bz_kino_installed ) == 1 ){newline}'
            f'{indent}CHOICE_BUTTON_VIS( 6, "GAUNTLET ROGUELITE", '
            f'GAUNTLET_ROGUELITE_SOLO_START_PICKER, when( !localvarBool( ui_hideBack ) ); ){newline}'
            f'{indent}WAW_SOLO_SUMMARY( 6, "Zombie Gauntlet with 3 random Perk Machines on every map." )'
        )
        text = text[: match.end()] + f"{newline}{buttons}" + text[match.end() :]

    return text


def patch_levels_menu_bz(source: str) -> str:
    """Add Solo Enhanced Mode buttons for stock maps and optional Kino, plus Classic bz_enabled=0 guard to ui/levels.menu."""
    newline = "\r\n" if "\r\n" in source else "\n"
    text = source

    # 1. Ensure Classic Solo Nazi Zombies map entries explicitly zero all 6 bz_*_enabled gates
    if 'setdvar bz_enabled "0"' not in text:
        gauntlet_zero_re = re.compile(
            r'(setdvar gauntlet_enabled "0";[ \t]*\\\r?\n)',
            re.MULTILINE,
        )
        new_text, count = gauntlet_zero_re.subn(
            rf'\1\tsetdvar gauntlet_roguelite "0"; \\{newline}'
            rf'\tsetdvar bz_enabled "0"; \\{newline}'
            rf'\tsetdvar bz_perks_enabled "0"; \\{newline}'
            rf'\tsetdvar bz_classes_enabled "0"; \\{newline}'
            rf'\tsetdvar bz_pap_enabled "0"; \\{newline}'
            rf'\tsetdvar bz_elements_enabled "0"; \\{newline}'
            rf'\tsetdvar bz_companions_enabled "0"; \\{newline}',
            text,
            count=1,
        )
        if count != 1:
            raise ValueError("Could not locate gauntlet_enabled reset in ui/levels.menu")
        text = new_text

    # Route stock Classic choices through the same fixed launch actions as Enhanced.
    if "bz_classic_map" not in text:
        launches = [f'execOnDvarStringValue "bz_classic_map" nazi_zombie_{suffix} '
                    f'"set bz_kino_request solo:nazi_zombie_{suffix}; quit";'
                    for suffix in ("prototype", "asylum", "sumpf", "factory")]
        classic = (" \\" + newline + "\t").join([
            'setdvar bz_classic_map "idle";',
            'setdvar bz_classic_choice p_mapname;',
            'execNowOnDvarIntValue bz_kino_mounted 1 "setfromdvar bz_classic_map bz_classic_choice";',
            *launches,
            'execOnDvarIntValue bz_kino_mounted 0 "devmap "p_mapname;',
        ])
        original = 'exec "devmap "p_mapname;'
        if original not in text:
            raise ValueError("Could not locate Classic launch in ui/levels.menu")
        text = text.replace(original, classic, 1)

    # 2. Inject Solo Enhanced Mode buttons for all 4 Stock Maps at slots 6..9 alongside unified ZOMBIE GAUNTLET
    if "BZ_SOLO_START_ACTION" not in text:
        gauntlet_lvl_re = re.compile(
            r'^(?P<indent>[ \t]*)(?:BZ_)?ZOMBIE_CHOICE_BUTTON\(\s*1,\s*"ZOMBIE GAUNTLET"[^\n]*$',
            re.MULTILINE,
        )
        match = gauntlet_lvl_re.search(text)
        if match is None:
            raise ValueError("Could not locate levels_unlock ZOMBIE GAUNTLET entry in ui/levels.menu")
        indent = match.group("indent")
        bz_entries = (
            f'{indent}BZ_ZOMBIE_CHOICE_BUTTON( 6, "ENHANCED: DER RIESE", BZ_SOLO_START_ACTION, '
            f'"bz_factory", "nazi_zombie_factory", "Single-map Zombies with expanded perks, classes, wall buys and Companions.", '
            f'18, exec "set ui_load_index 18" ){newline}'
            f'{indent}BZ_ZOMBIE_CHOICE_BUTTON( 7, "ENHANCED: NACHT", BZ_SOLO_START_PROTOTYPE_ACTION, '
            f'"bz_prototype", "nazi_zombie_prototype", "Single-map Zombies with expanded perks, classes, wall buys and Companions.", '
            f'15, exec "set ui_load_index 15" ){newline}'
            f'{indent}BZ_ZOMBIE_CHOICE_BUTTON( 8, "ENHANCED: VERRUCKT", BZ_SOLO_START_ASYLUM_ACTION, '
            f'"bz_asylum", "nazi_zombie_asylum", "Single-map Zombies with expanded perks, classes, wall buys and Companions.", '
            f'16, exec "set ui_load_index 16" ){newline}'
            f'{indent}BZ_ZOMBIE_CHOICE_BUTTON( 9, "ENHANCED: SHI NO NUMA", BZ_SOLO_START_SUMPF_ACTION, '
            f'"bz_sumpf", "nazi_zombie_sumpf", "Single-map Zombies with expanded perks, classes, wall buys and Companions.", '
            f'17, exec "set ui_load_index 17" ){newline}'
            f'{indent}BZ_ZOMBIE_CHOICE_BUTTON( 10, "GAUNTLET ROGUELITE", GAUNTLET_ROGUELITE_SOLO_START_PICKER, '
            f'"roguelite_prototype", "nazi_zombie_prototype", "Choose a Start Map for your Roguelite Run. No Perk Station: each map rolls 3 Perk Machines.", '
            f'15, exec "set ui_load_index 15" ){newline}'
            f'{indent}CHOICE_BUTTON_FOCUS_VIS( 11, "ENHANCED: KINO", BZ_SOLO_START_KINO_ACTION, '
            f'hide "map_image_group"; show "image_bz_kino";, ;, BZ_KINO_LEVEL_VISIBLE ){newline}'
            f'{indent}BZ_KINO_LEVEL_PREVIEW'
        )
        text = text[: match.end()] + f"{newline}{bz_entries}" + text[match.end() :]

    return text


def _patch_coop_lobby_menu_bz(source: str, filename: str) -> str:
    """Inject BZ_COOP_LOBBY_STATUS_PANEL into a Co-op lobby menu."""
    newline = "\r\n" if "\r\n" in source else "\n"
    text = source
    if "BZ_COOP_LOBBY_STATUS_PANEL" not in text:
        anchor_re = re.compile(
            r"^(?P<indent>[ \t]*)GAUNTLET_COOP_LOBBY_STATUS_PANEL(?P<args>\([^\r\n]*\))",
            re.MULTILINE,
        )
        match = anchor_re.search(text)
        if match is None:
            raise ValueError(f"Could not locate GAUNTLET_COOP_LOBBY_STATUS_PANEL in {filename}")
        indent = match.group("indent")
        panel = f"{indent}BZ_COOP_LOBBY_STATUS_PANEL{match.group('args')}"
        text = text[: match.end()] + f"{newline}{panel}" + text[match.end() :]
    # The two stock lobby macros resolve a missing mapsTable image for external maps.
    # Draw the thumbnail directly in the same rect, keeping their ownerdraw and veto UI.
    if "#define MAPIMAGE" in text and "BZ_KINO_LOBBY_PREVIEW" not in text:
        def gate_image(match):
            return match[1] + "( " + match[2] + ' ) && dvarString( ui_mapname ) != "kinodertoten" )'

        text, count = re.subn(
            r'(?m)^([ \t]*GAME_INFO(?:_VETO_COOP)?\( MAPIMAGE,[^\r\n]+?,[^\r\n]+?, )([^\r\n]+) \)',
            gate_image, text,
        )
        if count != 2:
            raise ValueError(f"Unexpected lobby previews in {filename}")
        text = text.replace("#define MAPIMAGE", "BZ_KINO_LOBBY_PREVIEW" + newline + "\t\t#define MAPIMAGE", 1)
    return text


def patch_xboxlive_lobby_menu_bz(source: str) -> str:
    text = _patch_coop_lobby_menu_bz(source, "ui/xboxlive_lobby.menu")
    # resetServerSettings selects campaign / mak. Keep stock behavior except on
    # a launcher boot or a queued Run whose destination is already known.
    if "bz_reset_server" in text or "uiScript resetServerSettings;" not in text:
        return text
    text = text.replace("uiScript resetServerSettings;", """
            setdvar bz_reset_server "1";
            execNowOnDvarIntValue bz_kino_host_boot 1 "set bz_reset_server 0";
            execNowOnDvarIntValue gauntlet_pending_transition 1 "set bz_reset_server 0";
            setdvar bz_kino_host_boot "0";
            uiScript openMenuOnDvar bz_reset_server 1 bz_stock_server_settings;
    """, 1)
    end = text.rindex("}")
    return text[:end] + """
    menuDef
    {
        name bz_stock_server_settings
        rect 0 0 1 1 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP
        onOpen { close self; uiScript resetServerSettings; }
    }
""" + text[end:]


def patch_systemlink_lobby_menu_bz(source: str) -> str:
    return _patch_coop_lobby_menu_bz(source, "ui/systemlink_lobby.menu")


FRONTEND_BEACON_MENUS = {
    "main.menu": ("main", "main_text", "main_solo", "main_online"),
    "systemlink_lobby.menu": ("menu_systemlink_lobby",),
    "xboxlive_lobby.menu": ("menu_xboxlive_lobby",),
    "pc_gamesetup_coop.menu": ("pc_gamesetup_coop",),
}
MENU_LAB_FRONTEND_MENUS = {"menu_systemlink_lobby", "menu_xboxlive_lobby", "pc_gamesetup_coop"}
MENU_LAB_FRONTEND_CFG = "bzt_menu_lab.cfg"


def patch_frontend_beacons(source: str, names: tuple[str, ...], *, lobby_handoff: bool = False) -> str:
    """Insert test beacons, or the release-safe queued-party arrival readout."""
    tokens = list(re.finditer(r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|[{}]|[\w]+', source))
    tokens = [m for m in tokens if not m.group().startswith(("//", "/*"))]
    seen = set()
    insertions = []
    for i, token in enumerate(tokens[:-3]):
        if [m.group().lower() for m in tokens[i:i + 3]] != ["menudef", "{", "name"]:
            continue
        name = tokens[i + 3].group().strip('"')
        if name not in names:
            continue
        if not lobby_handoff and name in MENU_LAB_FRONTEND_MENUS:
            end = tokens[i + 3].end()
            handler = f'\n\t\texecKey "m" {{ execOnDvarIntValue bzt_menu_lab 1 "exec {MENU_LAB_FRONTEND_CFG}"; }}\n'
            if not source.startswith(handler, end):
                insertions.append((end, handler))
        depth = 1
        for j in range(i + 4, len(tokens) - 1):
            word = tokens[j].group()
            if depth == 1 and word.lower() == "onopen" and tokens[j + 1].group() == "{":
                end = tokens[j + 1].end()
                # If the lobby restores queued map / mode dvars in onOpen, insert the
                # arrival & test beacons right after GAUNTLET_COOP_LOBBY_RESTORE_ACTION
                # so the logged ui_mapname reflects the restored map (#130).
                on_open_close = source.find("}", end)
                restore_marker = "GAUNTLET_COOP_LOBBY_RESTORE_ACTION"
                restore_pos = source.find(restore_marker, end, on_open_close if on_open_close != -1 else None)
                if restore_pos != -1:
                    end = restore_pos + len(restore_marker)
                if lobby_handoff:
                    # Only the host arms this breadcrumb immediately before the
                    # Stage exit. No Run or map-selection mutation on lobby open.
                    beacon = (
                        f'\n\t\t\texecOnDvarStringValue "gauntlet_lobby_arrival" awaiting '
                        f'"set gauntlet_lobby_arrival {name}; gauntlet_enabled; gauntlet_active; '
                        'gauntlet_pending_transition; gauntlet_run_id; gauntlet_cycle; gauntlet_stage; '
                        'gauntlet_next_map; gauntlet_lobby_status; ui_mapname; party_playerCount";\n'
                    )
                else:
                    beacon = (
                        f'\n\t\t\tsetdvar bzt_menu "opening"; setdvar bzt_menu "{name}";'
                        '\n\t\t\texec "gauntlet_next_map"; exec "gauntlet_lobby_status";'
                        '\n\t\t\texec "ui_mapname"; exec "party_playerCount";\n'
                    )
                if not source.startswith(beacon, end):
                    insertions.append((end, beacon))
                seen.add(name)
                break
            depth += (word == "{") - (word == "}")
            if not depth:
                break
    if missing := set(names) - seen:
        raise ValueError(f"Frontend menus missing onOpen: {', '.join(sorted(missing))}")
    for end, beacon in reversed(insertions):
        source = source[:end] + beacon + source[end:]
    return source


def stage_frontend_beacons(stage_dir: Path, profile: str) -> None:
    from verify_hud_menus import validate_menu_braces

    for filename, names in FRONTEND_BEACON_MENUS.items():
        lobby = filename in ("systemlink_lobby.menu", "xboxlive_lobby.menu")
        if not lobby and profile != PROFILE_TEST:
            continue
        path = stage_dir / "ui" / filename
        patched = path.read_text(encoding="latin1")
        if lobby:
            patched = patch_frontend_beacons(patched, names, lobby_handoff=True)
        if profile == PROFILE_TEST:
            patched = patch_frontend_beacons(patched, names)
        if errors := validate_menu_braces(patched, filename=filename):
            raise ValueError(f"Frontend beacon patch failed: {errors}")
        path.write_text(patched, encoding="latin1")


def stage_parity_menu(stage_dir: Path, profile: str) -> str:
    """Fingerprint the staged inputs before inserting the fingerprint into them."""
    from verify_hud_menus import validate_menu_braces

    inputs = [
        (path.relative_to(stage_dir).as_posix(), build_audit.sha256_file(path))
        for path in sorted(stage_dir.rglob("*")) if path.is_file()
    ]
    build_id = build_audit.sha256_bytes(json.dumps([profile, inputs], ensure_ascii=True).encode("ascii"))
    source = (stage_dir / "ui" / "bz_parity.menu").read_text(encoding="ascii")
    if source.count('"build:__BUILD_ID__"') != 1:
        raise ValueError("Expected one parity build response in bz_parity.menu")
    stamped = source.replace('"build:__BUILD_ID__"', f'"build:{build_id}"')
    if errors := validate_menu_braces(stamped, filename="bz_parity.menu"):
        raise ValueError(f"Parity menu failed brace validation: {errors}")
    target = stage_dir / "ui" / "scriptmenus" / "bz_parity.menu"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(stamped, encoding="ascii")
    (stage_dir / "ui" / "bz_parity.menu").unlink()
    version = stage_dir / "maps" / "_bz_version.gsc"
    text = version.read_text(encoding="ascii")
    version.write_text(text + f'\nbz_get_parity_build_id()\n{{\n\treturn "{build_id}";\n}}\n', encoding="ascii")
    return build_id


def patch_pause_menu(source: str) -> str:
    """Report the stock PC pause menu lifecycle, including exits into submenus."""
    from verify_hud_menus import validate_menu_braces

    tokens = [m for m in re.finditer(r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|[{}]|\w+', source)
              if not m.group().startswith(("//", "/*"))]
    words = [m.group().lower() for m in tokens]
    starts = [i for i in range(len(words)) if words[i:i+4] == ["menudef", "{", "name", '"pausedmenu"']]
    if len(starts) != 1:
        raise ValueError("Expected one pausedmenu in objective_info.menu")
    handlers = {"onopen": "on", "onclose": "off"}
    depth = 1
    insertions = []
    for i in range(starts[0] + 4, len(words) - 1):
        word = words[i]
        if depth == 1 and word in handlers and words[i + 1] == "{":
            action = handlers.pop(word)
            end = tokens[i + 1].end()
            command = f'\n\t\t\tscriptMenuResponse "bz_pause_{action}";'
            if not source.startswith(command, end):
                insertions.append((end, command))
        depth += (word == "{") - (word == "}")
        if not depth:
            break
    if handlers:
        raise ValueError(f"Missing pausedmenu handlers: {sorted(handlers)}")
    for end, command in reversed(insertions):
        source = source[:end] + command + source[end:]
    if errors := validate_menu_braces(source, filename="objective_info.menu"):
        raise ValueError(f"Invalid pausedmenu: {errors}")
    return source


def patch_player_profile(source: str) -> str:
    """Take the stock No branch once when a private launch finds no online accounts."""
    if "bz_offline_once" in source:
        return source
    anchor = "uiScript openPopupmenuProfileCreateCallback;"
    if source.count(anchor) != 1:
        raise ValueError("Unexpected stock Create Online Profile callback")
    source = source.replace(anchor, anchor + """
            setdvar bz_offline_once "0";
            execNowOnDvarIntValue dw_numaccounts 0 "setfromdvar bz_offline_once bz_kino_offline";
            setdvar bz_kino_offline "0";
            uiScript openMenuOnDvar bz_offline_once 1 bz_use_offline;
        """)
    end = source.rindex("}")
    return source[:end] + """
    menuDef
    {
        name bz_use_offline
        rect 0 0 1 1 HORIZONTAL_ALIGN_LEFT VERTICAL_ALIGN_TOP
        onOpen
        {
            close self;
            uiScript loadDefaultOfflinePlayerProfile;
            close profile_create_popmenu;
        }
    }
""" + source[end:]


def patch_kino_briefing(source: str) -> str:
    """Solo renders a cinematic instead of $levelBriefing. Kino has no Bink movie."""
    if "loadscreen_kinodertoten" in source:
        return source
    matches = list(re.finditer(r"\bownerdraw\s+UI_CINEMATIC\b[^{}]*}", source))
    if len(matches) != 1:
        raise ValueError("Unexpected stock briefing cinematic")
    end = matches[0].end()
    return source[:end] + """
        itemDef
        {
            style WINDOW_STYLE_SHADER
            rect FULLSCREEN_WIDE
            background "loadscreen_kinodertoten"
            visible when( dvarString( mapname ) == "kinodertoten" );
            decoration
        }
""" + source[end:]


def apply_bz_menu_patches(stage_dir: Path, tools_root: Path | None = None) -> list[Path]:
    """Apply Base Zombies Solo/Co-op menu patches to staged stock menus and validate braces."""
    import verify_hud_menus

    out_ui = stage_dir / "ui"
    if tools_root is not None:
        profiles = tools_root / "raw/ui/playerprofile.menu"
        patched = patch_player_profile(profiles.read_text(encoding="latin1"))
        if errors := verify_hud_menus.validate_menu_braces(patched, filename=profiles.name):
            raise ValueError(f"Invalid profile menu: {errors}")
        (out_ui / profiles.name).write_text(patched, encoding="latin1")
        briefing = tools_root / "raw/ui/briefing.menu"
        source = patch_kino_briefing(briefing.read_text(encoding="latin1"))
        if errors := verify_hud_menus.validate_menu_braces(source, filename=briefing.name):
            raise ValueError(f"Invalid Kino briefing: {errors}")
        (out_ui / briefing.name).write_text(source, encoding="latin1")
        stock_pause = tools_root / "raw/ui/objective_info.menu"
        (out_ui / stock_pause.name).write_text(
            patch_pause_menu(stock_pause.read_text(encoding="latin1")), encoding="latin1"
        )
    patchers = (
        ("main.menu", patch_main_menu_bz),
        ("levels.menu", patch_levels_menu_bz),
        ("xboxlive_lobby.menu", patch_xboxlive_lobby_menu_bz),
        ("systemlink_lobby.menu", patch_systemlink_lobby_menu_bz),
    )
    updated: list[Path] = []
    for filename, patch_fn in patchers:
        path = out_ui / filename
        if not path.is_file():
            raise FileNotFoundError(f"Staged menu missing before BZ patch: {path}")
        patched = patch_fn(path.read_text(encoding="latin1"))
        brace_errors = verify_hud_menus.validate_menu_braces(patched, filename=filename)
        if brace_errors:
            raise ValueError(f"BZ-patched menu {filename} failed brace validation: {brace_errors}")
        path.write_text(patched, encoding="latin1")
        updated.append(path)
    return updated


def render_bz_version_gsc(version: str, commit_sha: str) -> str:
    """Render ASCII GSC getters for the build fingerprint."""
    if not re.fullmatch(r"[0-9a-zA-Z_.-]+", version):
        raise ValueError("Invalid Base Zombies build version")
    if not BZ_BUILD_COMMIT_RE.fullmatch(commit_sha):
        raise ValueError("Invalid Base Zombies build commit")

    return f'''\
// The build stamps the commit in the staged copy of this module.
bz_get_build_version()
{{
\treturn "{version}";
}}

bz_get_build_commit()
{{
\treturn "{commit_sha}";
}}

bz_get_build_id()
{{
\treturn bz_get_build_version() + "-" + bz_get_build_commit();
}}
'''


def resolve_git_short_sha(repo_root: Path) -> str:
    """Read the short HEAD commit (with -dirty when working tree is dirty) or dev fallback."""
    try:
        output = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=repo_root,
            stderr=subprocess.DEVNULL,
        )
        commit_sha = output.decode("ascii").strip()
    except (OSError, subprocess.CalledProcessError, UnicodeDecodeError):
        return "dev"
    if not BZ_BUILD_COMMIT_RE.fullmatch(commit_sha):
        return "dev"
    try:
        status_out = subprocess.check_output(
            ["git", "status", "--porcelain"],
            cwd=repo_root,
            stderr=subprocess.DEVNULL,
        )
        if status_out.strip() and not commit_sha.endswith("-dirty"):
            commit_sha = f"{commit_sha}-dirty"
    except (OSError, subprocess.CalledProcessError):
        pass
    return commit_sha if BZ_BUILD_COMMIT_RE.fullmatch(commit_sha) else "dev"


def profile_dist_dir(profile: str) -> Path:
    """dist/<profile>/waw_gauntlet: where a profile's mod.ff and waw_gauntlet.iwd land."""
    return DIST_DIR.parent / profile / MOD_NAME


def profile_manifest_path(profile: str) -> Path:
    return DIST_DIR.parent / profile / "manifest.json"


def owned_mod_relpaths(profile: str) -> set[str]:
    """Staged relpaths that come from mod/ (or its profile overlay) rather than stock fastfiles."""
    owned: set[str] = set()
    for root in (MOD_SRC_DIR, PROFILE_OVERLAY_DIR / profile):
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            rel = path.relative_to(root)
            if path.is_file() and not (root == MOD_SRC_DIR and rel.parts[0] == PROFILE_OVERLAY_DIR.name):
                owned.add(rel.as_posix())
    if profile == PROFILE_RELEASE:
        owned = {rel for rel in owned if not build_audit.is_release_excluded(rel)}
    # scriptmenus/ copies of the station menus are generated from owned menus.
    owned |= {f"ui/scriptmenus/{Path(rel).name}" for rel in owned if re.match(r"ui/bz_(?:station_.*|parity)\.menu$", rel)}
    return owned


def _copy_mod_sources(stage_dir: Path, profile: str) -> None:
    """Copy tracked mod/ files, then the profile overlay; release drops selftest/_bzt_ files."""
    if profile not in PROFILES:
        raise ValueError(f"Unknown build profile {profile!r}; expected one of {', '.join(PROFILES)}")
    for src_path in sorted(MOD_SRC_DIR.rglob("*")):
        if src_path.is_dir():
            continue
        rel = src_path.relative_to(MOD_SRC_DIR)
        if rel.parts[0] == PROFILE_OVERLAY_DIR.name:
            continue
        if profile == PROFILE_RELEASE and build_audit.is_release_excluded(rel.as_posix()):
            continue
        dst = stage_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_path, dst)

    overlay_root = PROFILE_OVERLAY_DIR / profile
    if overlay_root.is_dir():
        for src_path in sorted(overlay_root.rglob("*")):
            if src_path.is_file():
                dst = stage_dir / src_path.relative_to(overlay_root)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_path, dst)

    if profile == PROFILE_RELEASE:
        staged_csv = stage_dir / "mod.csv"
        if staged_csv.is_file():
            staged_csv.write_text(
                build_audit.filter_release_mod_csv(staged_csv.read_text(encoding="latin1")),
                encoding="latin1",
            )


def render_key_alphabet(source: bytes) -> bytes:
    """WaW GSC has byte strings and no ord(). Keep the checked-in script ASCII."""
    return source.replace(b"__HIGH_BYTES__", bytes(range(127, 256)))


def stage_mod_files(tools_root: Path, steam_game: Path, profile: str = PROFILE_TEST) -> Path:
    """Stage mod sources, hooked stock map entry scripts, and per-map _zombiemode wrappers.

    ``profile`` picks the build profile: ``test`` (default; what live verifiers run) stages
    every tracked file, ``release`` drops maps/_bz_selftest.gsc and any _bzt_* file and swaps
    in mod/profiles/release/maps/_bz_test_seam.gsc.
    """
    stage_dir = tools_root / "mods" / MOD_NAME
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True, exist_ok=True)

    # Copy all tracked mod files (mod.csv, maps/_gauntlet_*.gsc, etc.) for this profile.
    _copy_mod_sources(stage_dir, profile)
    if profile == PROFILE_TEST:
        agent = stage_dir / "maps/_bzt_agent.gsc"
        agent.write_bytes(pack_agent_fields(agent.read_bytes()))
    state = stage_dir / "maps/_gauntlet_state.gsc"
    state.write_bytes(render_key_alphabet(state.read_bytes()))
    station_audio.stage(stage_dir)

    # Both the linker and IWD packager use this staged script.
    build_commit = resolve_git_short_sha(REPO_ROOT)
    build_id = f"{BZ_BUILD_VERSION}-{build_commit}"
    (stage_dir / "maps" / "_bz_version.gsc").write_text(
        render_bz_version_gsc(BZ_BUILD_VERSION, build_commit),
        encoding="ascii",
    )

    # Extract each stock map entry script and era-specific _zombiemode, _zombiemode_weapons,
    # and _zombiemode_perks scripts (preferring <map>_patch.ff so DLC3 features and local
    # waw_solo_fov() stay intact while preserving era parity across all 4 stock maps).
    for map_name in STOCK_MAPS:
        weapons_mod: str | None = None
        weapons_stock: bytes | None = None
        if map_name == "nazi_zombie_sumpf":
            weapons_stock = try_extract_stock_script(
                map_name, "maps/_zombiemode_weapons_sumpf.gsc", steam_game, tools_root
            )
        if weapons_stock is None:
            weapons_stock = try_extract_stock_script(
                map_name, "maps/_zombiemode_weapons.gsc", steam_game, tools_root
            )
        if weapons_stock is not None:
            weapons_mod = zombiemode_weapons_module_for_map(map_name)
            weapons_patched = inject_zombiemode_weapons_hooks(weapons_stock)
            require_box_union_hooks(map_name, weapons_patched)
            weapons_dst = stage_dir / "maps" / f"{weapons_mod}.gsc"
            weapons_dst.parent.mkdir(parents=True, exist_ok=True)
            weapons_dst.write_bytes(weapons_patched)

        perks_mod: str | None = None
        perks_stock = try_extract_stock_script(
            map_name, "maps/_zombiemode_perks.gsc", steam_game, tools_root
        )
        if perks_stock is not None:
            perks_mod = zombiemode_perks_module_for_map(map_name)
            perks_patched = inject_zombiemode_perks_hooks(
                perks_stock,
                rewire_weapons_module=weapons_mod,
            )
            perks_dst = stage_dir / "maps" / f"{perks_mod}.gsc"
            perks_dst.parent.mkdir(parents=True, exist_ok=True)
            perks_dst.write_bytes(perks_patched)

        dogs_mod: str | None = None
        powerups_mod: str | None = None
        spawner_mod: str | None = None
        dogs_stock = try_extract_stock_script(
            map_name, "maps/_zombiemode_dogs.gsc", steam_game, tools_root
        )
        if dogs_stock is not None:
            dogs_mod = zombiemode_dogs_module_for_map(map_name)

        powerups_stock = try_extract_stock_script(
            map_name, "maps/_zombiemode_powerups.gsc", steam_game, tools_root
        )
        if powerups_stock is not None:
            powerups_mod = zombiemode_powerups_module_for_map(map_name)

        spawner_stock = try_extract_stock_script(
            map_name, "maps/_zombiemode_spawner.gsc", steam_game, tools_root
        )
        if spawner_stock is not None and powerups_mod is not None and b"maps\\_zombiemode_powerups::" in spawner_stock:
            spawner_mod = zombiemode_spawner_module_for_map(map_name)
            spawner_text = _rewire_stock_module_refs(
                spawner_stock.decode("latin1"),
                rewire_weapons_module=weapons_mod,
                rewire_perks_module=perks_mod,
                rewire_dogs_module=dogs_mod,
                rewire_powerups_module=powerups_mod,
                rewire_spawner_module=spawner_mod,
            )
            spawner_text = inject_spawner_drop_killer(spawner_text, map_name)
            spawner_text = guard_spawner_stock_bugs(spawner_text)
            if profile == PROFILE_TEST and map_name == "nazi_zombie_factory":
                spawner_text = inject_factory_test_chase(spawner_text)
            if map_name in box_weapons.MONKEY_PORT_MAPS:
                spawner_text = inject_monkey_poi_spawner_hooks(spawner_text, map_name)
            # Prevent stock orange flame ignition when sprayed by bz_acid_sprayer (or _pap1/_pap2) (ADR-0004/ADR-0007).
            spawner_text = re.sub(
                r"(zombie_flame_damage\s*\(\s*mod\s*,\s*player\s*\)\s*\{)",
                r'\1\n\tif ( maps\\_bz_hooks::bz_elements_enabled() && IsDefined( player ) && IsPlayer( player ) && maps\\_bz_rules::bz_strip_pap_suffix( player GetCurrentWeapon() ) == "bz_acid_sprayer" )\n\t{\n\t\treturn false;\n\t}',
                spawner_text,
                count=1,
            )
            spawner_patched = spawner_text.encode("latin1")
            spawner_dst = stage_dir / "maps" / f"{spawner_mod}.gsc"
            spawner_dst.parent.mkdir(parents=True, exist_ok=True)
            spawner_dst.write_bytes(spawner_patched)

        if powerups_stock is not None:
            powerups_patched = inject_zombiemode_powerups_hooks(
                powerups_stock,
                rewire_weapons_module=weapons_mod,
                rewire_dogs_module=dogs_mod,
                rewire_powerups_module=powerups_mod,
            )
            powerups_patched = inject_powerup_drop_hooks(powerups_patched, map_name)
            powerups_patched = inject_extra_powerup_hooks(powerups_patched, map_name)
            if map_name in PACK_LEADER_BACKPORT_MAPS:
                powerups_patched = inject_boss_powerup_exemptions(powerups_patched, map_name)
            powerups_patched = patch_powerup_pause(powerups_patched)
            if spawner_mod is not None:
                powerups_patched = _rewire_stock_module_refs(
                    powerups_patched.decode("latin1"),
                    rewire_spawner_module=spawner_mod,
                ).encode("latin1")
            powerups_dst = stage_dir / "maps" / f"{powerups_mod}.gsc"
            powerups_dst.parent.mkdir(parents=True, exist_ok=True)
            powerups_dst.write_bytes(powerups_patched)

        if dogs_stock is not None:
            dogs_patched = inject_zombiemode_dogs_hooks(
                dogs_stock,
                rewire_weapons_module=weapons_mod,
                rewire_powerups_module=powerups_mod,
            )
            if map_name in PACK_LEADER_BACKPORT_MAPS:
                dogs_patched = inject_hound_round_boss_parity(dogs_patched, map_name)
            dogs_patched = patch_round_pause(dogs_patched.decode("latin1")).encode("latin1")
            dogs_dst = stage_dir / "maps" / f"{dogs_mod}.gsc"
            dogs_dst.parent.mkdir(parents=True, exist_ok=True)
            dogs_dst.write_bytes(dogs_patched)

            teleporter_rel = f"maps/{map_name}_teleporter.gsc"
            teleporter_stock = try_extract_stock_script(
                map_name, teleporter_rel, steam_game, tools_root
            )
            if teleporter_stock is not None and (
                b"maps\\_zombiemode_dogs::" in teleporter_stock
                or b"maps\\_zombiemode_powerups::" in teleporter_stock
                or b"maps\\_zombiemode_spawner::" in teleporter_stock
            ):
                teleporter_patched = _rewire_stock_module_refs(
                    teleporter_stock.decode("latin1"),
                    rewire_weapons_module=weapons_mod,
                    rewire_dogs_module=dogs_mod,
                    rewire_powerups_module=powerups_mod,
                    rewire_spawner_module=spawner_mod,
                ).encode("latin1")
                teleporter_dst = stage_dir / teleporter_rel
                teleporter_dst.parent.mkdir(parents=True, exist_ok=True)
                teleporter_dst.write_bytes(teleporter_patched)

        rawfile_rel = f"maps/{map_name}.gsc"
        ff_path = resolve_stock_ff(map_name, steam_game, tools_root, prefer_patch=False)
        stock_bytes = extract_rawfile_from_ff(ff_path, rawfile_rel)
        patched_map_bytes = inject_map_hooks(
            stock_bytes,
            map_name,
            rewire_weapons_module=weapons_mod,
            rewire_perks_module=perks_mod,
            rewire_dogs_module=dogs_mod,
            rewire_powerups_module=powerups_mod,
            rewire_spawner_module=spawner_mod,
        )
        dst = stage_dir / rawfile_rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(patch_engineer_cooldown(patched_map_bytes, rawfile_rel))

        zm_stock_bytes = extract_stock_zombiemode(map_name, steam_game, tools_root)
        zm_patched_bytes = inject_zombiemode_hooks(
            zm_stock_bytes,
            map_name,
            rewire_weapons_module=weapons_mod,
            rewire_perks_module=perks_mod,
            rewire_dogs_module=dogs_mod,
            rewire_powerups_module=powerups_mod,
            rewire_spawner_module=spawner_mod,
        )
        require_override_applies_damage(zm_patched_bytes, map_name)
        require_round_spawning_guard(zm_patched_bytes, map_name)
        zm_dst = stage_dir / "maps" / f"{zombiemode_module_for_map(map_name)}.gsc"
        zm_dst.parent.mkdir(parents=True, exist_ok=True)
        zm_dst.write_bytes(zm_patched_bytes)
        if map_name == "nazi_zombie_sumpf":
            for rel in SUMPF_SOLO_HIT_SCRIPTS:
                stock = extract_stock_script(map_name, rel, steam_game, tools_root)
                patched = patch_sumpf_solo_hit(stock, rel)
                (stage_dir / rel).write_bytes(patch_engineer_cooldown(patched, rel))
            rel = SUMPF_ELECTRIC_TRAP
            stock = extract_stock_script(map_name, rel, steam_game, tools_root)
            (stage_dir / rel).write_bytes(patch_engineer_cooldown(stock, rel))

        stage_world_state_scripts(map_name, stage_dir, steam_game, tools_root)

    # Stage unified, era-safe patched maps/_zombiemode_score.gsc and maps/_laststand.gsc
    # from Der Riese (which is a clean superset across all 4 stock maps) so every stock
    # caller (spawner, powerups, blockers, weapons, perks, dogs) routes through our guarded
    # Broker score multiplier, unified revive speed, QR II invuln, and Solo extra revive hooks.
    score_stock = extract_stock_script(
        "nazi_zombie_factory", "maps/_zombiemode_score.gsc", steam_game, tools_root
    )
    score_patched = inject_zombiemode_score_hooks(score_stock, observe_combat=profile == PROFILE_TEST)
    score_dst = stage_dir / "maps" / "_zombiemode_score.gsc"
    score_dst.parent.mkdir(parents=True, exist_ok=True)
    score_dst.write_bytes(score_patched)

    laststand_stock = extract_stock_script(
        "nazi_zombie_factory", "maps/_laststand.gsc", steam_game, tools_root
    )
    laststand_patched = inject_laststand_hooks(laststand_stock)
    laststand_dst = stage_dir / "maps" / "_laststand.gsc"
    laststand_dst.parent.mkdir(parents=True, exist_ok=True)
    laststand_dst.write_bytes(laststand_patched)

    # Der Riese's Callback_PlayerDamage returns after the damage override, so the mod's damage cancels
    # hold on every map (the older maps' overrides apply their own damage, see inject_zombiemode_hooks).
    callback_stock = extract_stock_script("nazi_zombie_factory", "maps/_callbackglobal.gsc", steam_game, tools_root)
    (stage_dir / "maps" / "_callbackglobal.gsc").write_bytes(check_callbackglobal_override_applies_damage(callback_stock))
    gameskill_stock = extract_stock_script(
        "nazi_zombie_factory", "maps/_gameskill.gsc", steam_game, tools_root
    )
    (stage_dir / "maps" / "_gameskill.gsc").write_bytes(check_gameskill_regen_fills_max_health(gameskill_stock))

    # The stock Bowie wall on Der Riese also borrows a flourish viewmodel. It
    # must not remember an empty Melee Slot loan as the weapon to restore.
    bowie_stock = try_extract_stock_script(
        "nazi_zombie_factory", "maps/_zombiemode_bowie.gsc", steam_game, tools_root
    )
    if bowie_stock is not None:
        (stage_dir / "maps" / "_zombiemode_bowie.gsc").write_bytes(inject_zombiemode_bowie_hooks(bowie_stock))

    # Patch and stage stock maps/_zombiemode_tesla.gsc (Wunderwaffe Juggernog fix & chain-stun)
    stage_bz_tesla_script(tools_root=tools_root, stage_dir=stage_dir, steam_game=steam_game)

    # Stage DLC-compatible clientscripts/_callbacks.csc (3-arg level_notify for Cryo Cannon on Nacht/Verruckt)
    stage_bz_clientscript_callbacks(
        tools_root=tools_root,
        stage_dir=stage_dir,
        steam_game=steam_game,
    )

    # Generate and stage zero-FX cloned Phase 2 primary weapons + item-slot special weapons + PaP variants for mod.csv.
    staged_weapons = stage_bz_element_weapons(tools_root=tools_root, stage_dir=stage_dir)
    staged_weapons.extend(stage_bz_pap_variant_weapons(tools_root=tools_root, stage_dir=stage_dir))
    staged_weapons.extend(stage_bz_special_item_weapons(tools_root=tools_root, stage_dir=stage_dir))
    staged_weapons.extend(stage_bz_offhand_weapons(tools_root=tools_root, stage_dir=stage_dir))
    # Stage 3x maxAmmo stock weapon overrides into stage_dir/weapons/sp/ for waw_gauntlet.iwd ONLY
    # (NOT mod.csv): under fs_game, WaW 1.7 BG_LoadWeaponDef reads weapons/sp/* from .iwd without
    # duplicating stock weapon FxEffectDef assets inside mod.ff (keeping Der Riese strictly at 329/400 FX).
    stage_bz_stock_3x_ammo_weapons(tools_root=tools_root, stage_dir=stage_dir, steam_game=steam_game)

    if profile == PROFILE_TEST:
        LAST_HUD_CENSUS_REPORT.clear()
        LAST_HUD_CENSUS_REPORT.update(instrument_staged_hud_census(stage_dir))

    # Auto-register any tracked _bz_*.gsc, staged per-map BZ wrapper scripts, cloned bz_* weapons,
    # and Der Riese PTRS-41/Flamethrower compat xmodels (when raw xmodels exist).
    staged_mod_csv = stage_dir / "mod.csv"
    if staged_mod_csv.is_file():
        staged_gscs = [
            p.relative_to(stage_dir).as_posix()
            for p in sorted((stage_dir / "maps").rglob("*.gsc"))
        ]
        clientscripts_dir = stage_dir / "clientscripts"
        if clientscripts_dir.is_dir():
            staged_gscs.extend(
                p.relative_to(stage_dir).as_posix()
                for p in sorted(clientscripts_dir.rglob("*.csc"))
            )
        raw_xmodel_dir = tools_root / "raw" / "xmodel"
        if staged_weapons and raw_xmodel_dir.is_dir():
            missing_custom = [
                xm for xm in bz_models.ALL_CUSTOM_XMODELS if not _is_nonempty_file(raw_xmodel_dir / xm)
            ]
            if missing_custom:
                raise FileNotFoundError(
                    f"Missing compiled custom weapon xmodels in {raw_xmodel_dir}: {', '.join(missing_custom)}"
                )
        if staged_weapons and _is_nonempty_file(raw_xmodel_dir / bz_vending_reskin.STOCK_BASE_XMODEL):
            missing_vending = [
                xm for xm in bz_vending_reskin.VENDING_XMODELS if not _is_nonempty_file(raw_xmodel_dir / xm)
            ]
            if missing_vending:
                raise FileNotFoundError(
                    f"Missing Gauntlet Roguelite Perk Machine xmodels in {raw_xmodel_dir}: {', '.join(missing_vending)}"
                )
        compat_xmodels = [
            xm
            for xm in (*DER_RIESE_COMPAT_XMODELS, *bz_models.ALL_CUSTOM_XMODELS, *bz_vending_reskin.VENDING_XMODELS)
            if (raw_xmodel_dir / xm).is_file()
        ]
        raw_mat_dir = tools_root / "raw" / "materials"
        linked_materials = [
            mat
            for mat in (*bz_models.EFFECT_MATERIALS, *bz_models.HUD_ICON_MATERIALS, *bz_models.KINO_MATERIALS)
            if (raw_mat_dir / mat).is_file()
        ]
        if staged_weapons:
            box_entries = stage_box_union_assets(tools_root, stage_dir)
        elif (tools_root / "raw" / "weapons" / "sp").is_dir():
            # maps\_bz_box precaches the Mystery Box imports in Enhanced Mode and Gauntlet; without them in
            # mod.ff every such boot dies on "unknown item" (Base Zombies ADR-0012).
            raise RuntimeError(
                "No bz_* weapons were staged from the Mod Tools raw/, so the Mystery Box imports would not be "
                "linked into mod.ff while maps\\_bz_box still precaches them"
            )
        else:
            box_entries = []  # no Mod Tools raw/ (offline staging fixtures): nothing is linked
        updated_csv = generate_staged_mod_csv(
            staged_mod_csv.read_text(encoding="latin1"),
            staged_gscs,
            staged_weapon_relpaths=staged_weapons,
            extra_xmodels=compat_xmodels,
            extra_materials=linked_materials,
            extra_entries=box_entries,
        )
        missing_machines = missing_roguelite_machine_models(updated_csv, staged_gscs)
        if missing_machines:
            raise FileNotFoundError(
                "Gauntlet Roguelite is staged but mod.csv lacks its Perk Machine xmodels "
                f"(build them with compile_custom_weapon_assets): {', '.join(missing_machines)}"
            )
        staged_mod_csv.write_text(updated_csv, encoding="latin1")

    # Stage compiled custom weapon .iwi images so build_iwd() packs them into waw_gauntlet.iwd.
    stage_custom_weapon_images(tools_root=tools_root, stage_dir=stage_dir)
    stage_vending_images(tools_root=tools_root, stage_dir=stage_dir)

    # Stage stock DLC weapon definition files missing from base iw_*.iwd into stage_dir/weapons/sp/
    # so build_iwd() packs them into waw_gauntlet.iwd. Under fs_game, WaW 1.7 resolves weapons/sp/*
    # via IWD/disk search paths; without these in waw_gauntlet.iwd, DLC weapons (Gewehr 43, Kar98k,
    # MP40, Wunderwaffe, PaP guns, perk bottles, etc.) fall back to the pink Default Weapon box.
    # Kept out of mod.csv so zero fastfile FX assets are added.
    stage_dlc_iwd_weapon_files(tools_root=tools_root, steam_game=steam_game, stage_dir=stage_dir)

    import verify_hud_menus

    verify_hud_menus.stage_patched_menus(tools_root=tools_root, stage_dir=stage_dir)
    apply_bz_menu_patches(stage_dir=stage_dir, tools_root=tools_root)

    lobby_include = stage_dir / "ui" / "bz_menus.inc"
    stamped_lobby, count = re.subn(
        r'"BUILD: [0-9a-zA-Z_.-]+"',
        f'"BUILD: {build_id}"',
        lobby_include.read_text(encoding="ascii"),
    )
    if count != 1:
        raise ValueError(f"Expected one build label in {lobby_include}")
    brace_errors = verify_hud_menus.validate_menu_braces(stamped_lobby, filename=lobby_include.name)
    if brace_errors:
        raise ValueError(f"Parity-stamped include {lobby_include.name} failed brace validation: {brace_errors}")
    lobby_include.write_text(stamped_lobby, encoding="ascii")

    # Mirror Base Zombies station popups under ui/scriptmenus/ with build-stamped local
    # mod.ff parity indicators so WaW 1.7 PrecacheMenu()/openMenu() resolve them cleanly
    # and show retail-visible host/client mismatch alerts without modifying tracked menus.
    scriptmenus_dir = stage_dir / "ui" / "scriptmenus"
    scriptmenus_dir.mkdir(parents=True, exist_ok=True)
    for menu_src in sorted((stage_dir / "ui").glob("bz_station_*.menu")):
        stamped = stamp_bz_station_menu_build_parity(menu_src.read_text(encoding="latin1"), build_id)
        brace_errors = verify_hud_menus.validate_menu_braces(stamped, filename=menu_src.name)
        if brace_errors:
            raise ValueError(f"Parity-stamped menu {menu_src.name} failed brace validation: {brace_errors}")
        (scriptmenus_dir / menu_src.name).write_text(stamped, encoding="latin1")

    stage_frontend_beacons(stage_dir, profile)
    stage_parity_menu(stage_dir, profile)
    return stage_dir


# Stock and overlay bytes of every raw/ui and raw/weapons/sp file a running build overlays; left behind
# only by a killed build.
RAW_UI_BACKUP_NAME = f"{MOD_NAME}_raw_ui_backup.json"


def _raw_ui_backup_digest(files: dict[str, dict[str, str | None]]) -> str:
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode("ascii")).hexdigest()


# Staged files the linker must read instead of a raw/ file of the same name: the Mystery Box union's
# zero-FX import weapon copies (Base Zombies ADR-0012). Overlaid and restored like raw/ui.
def _raw_overlay_weapon_rels() -> frozenset[str]:
    return frozenset(f"weapons/sp/{w}" for w in box_weapons.linked_weapons())


def _raw_ui_target(tools_root: Path, rel: str) -> Path:
    """``tools_root/raw/<rel>``, refusing any path that is not a file inside raw/ui, a single-segment
    weapon file in raw/weapons/sp, or a .wav inside raw/sound (symlinks resolved).

    Any ``weapons/sp/<name>`` is accepted, not only today's box imports, so a backup left by a killed
    build from another branch (another import list) still restores.
    """
    parts = rel.split("/")
    target = tools_root / "raw" / rel
    if "\0" in rel or any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"path outside raw/ui and raw/weapons/sp: {rel!r}")
    if len(parts) == 3 and parts[:2] == ["weapons", "sp"]:
        root = tools_root / "raw" / "weapons" / "sp"
    elif parts[0] == "ui" and len(parts) >= 2:
        root = tools_root / "raw" / "ui"
    elif parts[0] == "sound" and len(parts) >= 2 and parts[-1].lower().endswith(".wav"):
        root = tools_root / "raw" / "sound"
    elif len(parts) == 2 and parts[0] == "animtrees" and parts[1].lower().endswith(".atr"):
        root = tools_root / "raw" / "animtrees"
    else:
        raise ValueError(f"path outside raw/ui and raw/weapons/sp: {rel!r}")
    if not target.parent.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"path outside raw/ui and raw/weapons/sp: {rel!r} (symlinked directory)")
    if target.is_symlink():
        raise ValueError(f"path outside raw/ui and raw/weapons/sp: {rel!r} (symlinked file)")
    return target


def _raw_ui_file_is_ours(path: Path, prior: bytes | None, overlay: bytes) -> bool:
    """True when ``path`` is missing, stock, or overlaid, whole or cut short by a kill (not a later edit)."""
    if not path.exists() and not path.is_symlink():
        return True
    if not path.is_file():
        return False
    current = path.read_bytes()
    return overlay.startswith(current) or (prior is not None and prior.startswith(current))


def _recover_raw_ui_overlay(tools_root: Path) -> None:
    """Undo the raw/ui and raw/weapons/sp overlay of a killed build from its on-disk backup, if there is one.

    Call only while holding the linker lease, so the backup cannot belong to a live build.
    """
    backup_path = tools_root / RAW_UI_BACKUP_NAME
    if not backup_path.exists():
        return
    try:
        data = json.loads(backup_path.read_bytes())
        files = data["files"]
        if data["sha256"] != _raw_ui_backup_digest(files):
            raise ValueError("checksum mismatch")
        backups: list[tuple[Path, bytes | None]] = []
        overlays: list[bytes] = []
        for rel, entry in files.items():
            prior = None if entry["stock"] is None else base64.b64decode(entry["stock"], validate=True)
            backups.append((_raw_ui_target(tools_root, rel), prior))
            overlays.append(base64.b64decode(entry["overlay"], validate=True))
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise RuntimeError(
            f"raw/ui backup {backup_path} from a killed build is corrupt or unsafe ({exc}); nothing was changed. "
            f"Restore {tools_root / 'raw' / 'ui'} and {tools_root / 'raw' / 'weapons' / 'sp'} from the Mod Tools "
            f"install, then delete the backup."
        ) from exc
    changed = [
        str(path) for (path, prior), overlay in zip(backups, overlays) if not _raw_ui_file_is_ours(path, prior, overlay)
    ]
    if changed:
        raise RuntimeError(
            f"raw/ui or raw/weapons/sp files changed after the kill: {', '.join(changed)}; nothing was changed. "
            f"Restore those files from the Mod Tools install and rebuild to restore the rest from {backup_path}."
        )
    errors = _restore_raw_ui_overlay(backups)
    if errors:
        raise RuntimeError(f"Failed to restore raw/ui and raw/weapons/sp from {backup_path} (kept): " + "; ".join(errors))
    backup_path.unlink()
    print(f"Restored {len(backups)} raw/ui and raw/weapons/sp files left overlaid by a killed build (from {backup_path})")


@contextmanager
def _sigterm_as_exit():
    """Turn SIGTERM into SystemExit so ``finally`` cleanup runs (main thread, default handler only)."""
    if (
        threading.current_thread() is not threading.main_thread()
        or signal.getsignal(signal.SIGTERM) != signal.SIG_DFL
    ):
        yield
        return

    def _handle_sigterm(signum: int, frame: object) -> None:
        signal.signal(signum, signal.SIG_IGN)  # A repeat must not interrupt the cleanup.
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, _handle_sigterm)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)


@contextmanager
def exclusive_build(tools_root: Path, label: str):
    """Own the shared linker workspace: refuse a second live build, then clean up after a killed one.

    The kernel drops the lease's ``flock`` when its holder dies, so a busy lease always means a
    live build, and a lock file left by a dead pid is simply taken over. Reentrant, so a caller can
    hold it over a whole build sequence. Building from two threads of one process is not supported:
    the lease is per process.
    """
    with ExitStack() as stack:
        stack.enter_context(_sigterm_as_exit())
        try:
            stack.enter_context(harness_lease.linker_lease(tools_root, label=label, timeout_s=0.0))
        except harness_lease.LeaseBusy as exc:
            raise harness_lease.LeaseBusy(f"Another build is running; wait for it to finish. {exc}") from None
        _recover_raw_ui_overlay(tools_root)
        _remove_stale_link_override_iwd(tools_root)
        yield


def _overlay_staged_ui_into_raw(
    stage_dir: Path,
    tools_root: Path,
    backups: list[tuple[Path, bytes | None]] | None = None,
) -> list[tuple[Path, bytes | None]]:
    """Temporarily overlay staged ui/ files onto tools_root/raw/ui/, and the Mystery Box imports' link-only
    zero-FX weapon copies onto tools_root/raw/weapons/sp/ and trimmed loaded wavs onto tools_root/raw/sound/,
    for linker_pc.exe.

    In CoD:WaW 1.7, linker_pc.exe resolves menufile assets (and #include'd .inc files)
    from raw/ ahead of mods/<moddir>/ whenever a stock file of the same name exists in
    raw/. Overlaying staged ui/ files before linking and restoring them immediately
    afterward guarantees mod.ff compiles our patched menus while leaving raw/ untouched.
    The backups also go to disk first, so the next build can restore raw/ui if this one is killed.
    """
    staged_ui_dir = stage_dir / "ui"
    if backups is None:
        backups = []
    # (source, path relative to raw/): staged ui/ files, plus the Mystery Box imports' link-only zero-FX
    # copies, which replace the stock raw/weapons/sp files for the link (Base Zombies ADR-0012).
    sources: list[tuple[Path, str]] = []
    if staged_ui_dir.is_dir():
        sources += [(p, p.relative_to(stage_dir).as_posix()) for p in sorted(staged_ui_dir.rglob("*")) if p.is_file()]
    link_root = stage_dir / box_weapons.BOX_LINK_DIR
    sources += [(link_root / rel, rel) for rel in sorted(_raw_overlay_weapon_rels()) if (link_root / rel).is_file()]
    # The box's loaded wavs cut to their RIFF length (#281), under the raw/sound spelling they replace.
    link_sound = link_root / "sound"
    if link_sound.is_dir():
        sources += [(p, p.relative_to(link_root).as_posix()) for p in sorted(link_sound.rglob("*")) if p.is_file()]
    # #398: the clean Monkey Bomb animtree over the Mod Tools' bad extract.
    if (stage_dir / box_weapons.MONKEY_ANIMTREE).is_file():
        sources.append((stage_dir / box_weapons.MONKEY_ANIMTREE, box_weapons.MONKEY_ANIMTREE))
    if not sources:
        return backups

    backup_path = tools_root / RAW_UI_BACKUP_NAME
    if backup_path.exists():
        raise RuntimeError(f"Refusing to overlay raw/ui and raw/weapons/sp: unrestored raw/ui backup {backup_path}")
    files: dict[str, dict[str, str | None]] = {}
    planned: list[tuple[Path, bytes | None]] = []
    for src_path, rel in sources:
        dst_path = _raw_ui_target(tools_root, rel)
        prior = dst_path.read_bytes() if dst_path.is_file() else None
        files[rel] = {
            "stock": None if prior is None else base64.b64encode(prior).decode("ascii"),
            "overlay": base64.b64encode(src_path.read_bytes()).decode("ascii"),
        }
        planned.append((dst_path, prior))
    build_audit.write_json(backup_path, {"files": files, "sha256": _raw_ui_backup_digest(files)})
    backups.extend(planned)

    for (src_path, _rel), (dst_path, _) in zip(sources, planned):
        dst_path.parent.mkdir(parents=True, exist_ok=True)
        # Preserve destination permissions instead of copying staged file modes
        # (a read-only staged file must not make a writable stock menu unwritable).
        shutil.copyfile(src_path, dst_path)
    return backups


def _restore_raw_ui_overlay(backups: list[tuple[Path, bytes | None]]) -> list[str]:
    """Restore tools_root/raw/ui/ and raw/weapons/sp/ files backed up by _overlay_staged_ui_into_raw().

    Attempts every file even if one destination fails and returns any error strings.
    """
    errors: list[str] = []
    for dst_path, prior in reversed(backups):
        try:
            if prior is not None:
                if dst_path.is_file():
                    try:
                        if dst_path.read_bytes() == prior:
                            continue
                    except OSError:
                        pass
                dst_path.parent.mkdir(parents=True, exist_ok=True)
                dst_path.write_bytes(prior)
            elif dst_path.parent.is_dir():
                dst_path.unlink(missing_ok=True)
        except OSError as exc:
            errors.append(f"{dst_path}: {exc}")
    return errors


# Every FX in mod.ff consumes a slot on each map, including duplicate native FX.
# ADR-0012 (#310) approves only this measured closure; never expand it implicitly.
# #398 adds no FX (box_weapons.MONKEY_FX is empty: the glow overflowed Der Riese's pool live).
MOD_FF_FX_ALLOWLIST: frozenset[str] = frozenset((*box_weapons.BOX_STOCK_FX, *box_weapons.MONKEY_FX))


def audit_mod_ff_fx(mod_ff: Path, tools_root: Path) -> dict:
    """The stock FX a linked mod.ff carries against the explicit allowlist."""
    if not (tools_root / "raw" / "fx").is_dir():
        return {"status": "not_applicable", "fx": [], "over_allowlist": []}
    fx = box_weapons.mod_ff_fx(mod_ff, tools_root)
    count = box_weapons.fastfile_fx_count(build_audit.ZoneReader(mod_ff.parent).blob(mod_ff.name))
    over = [name for name in fx if name not in MOD_FF_FX_ALLOWLIST]
    # A custom sub-effect may not be in the raw/fx inventory. Count the actual
    # fastfile FX entries too, so an unidentified (or duplicate) entry fails closed.
    if count != len(fx):
        over.append(f"FX table has {count} entries but identified {len(fx)} names")
    return {"status": "pass" if not over else "fail", "fx": fx, "count": count, "over_allowlist": over}


def require_allowlisted_mod_ff_fx(mod_ff: Path, tools_root: Path) -> dict:
    """Refuse to publish mod.ff if it links any FX outside the approved list."""
    result = audit_mod_ff_fx(mod_ff, tools_root)
    if result["status"] == "fail":
        raise RuntimeError(
            f"{mod_ff} carries FX outside the allowlist (each takes a slot in every map's 400-FX pool): "
            + ", ".join(result["over_allowlist"])
        )
    return result


def audit_loaded_sound_budget(mod_ff: Path, tools_root: Path) -> dict:
    """Count linked inline loaded sounds against each installed stock map's 1600 pool."""
    zone_dir = tools_root / "zone" / "english"
    if not all((zone_dir / f"{map_name}.ff").is_file() for map_name in STOCK_MAPS):
        return {"status": "not_applicable"}
    added = box_weapons.fastfile_loaded_sound_count(build_audit.ZoneReader(mod_ff.parent).blob(mod_ff.name))
    stock = box_weapons.stock_pool_counts(zone_dir, tools_root / "raw/fx")
    totals = {map_name: counts["loaded_sound"] + added for map_name, counts in stock.items()}
    over = {map_name: count for map_name, count in totals.items() if count > box_weapons.LOADED_SOUND_CAP}
    return {"status": "fail" if over else "pass", "added": added,
            "per_map": totals, "over_cap": over}


BOX_LINK_OVERRIDE_IWD = "iw_zz_bz_box_link.iwd"


def _link_override_iwd_path(tools_root: Path) -> Path:
    return tools_root / "main" / BOX_LINK_OVERRIDE_IWD


def _remove_stale_link_override_iwd(tools_root: Path) -> None:
    """Delete a main/ override .iwd a killed link left behind (under the lease, so never a live one).

    A leftover one would make every later link read its zero-FX copies, so a failure to delete it stops
    the build with the path to remove by hand.
    """
    path = _link_override_iwd_path(tools_root)
    if not path.exists() and not path.is_symlink():
        return
    try:
        path.unlink()
    except OSError as exc:
        raise RuntimeError(f"Remove the stale link-only {path} left by a killed build, then rebuild: {exc}") from exc
    print(f"Removed {path} left by a killed build")


def _write_link_override_iwd(stage_dir: Path, path: Path) -> Path | None:
    """For the link only: the zero-FX copies of the retail-named box imports in an .iwd that sorts after
    the Mod Tools' main/iw_*.iwd.

    linker_pc reads springfield, bar_bipod and kar98k_scoped_zombie from the retail main/iw_*.iwd ahead
    of raw/ and the mod folder, so neither the raw/ overlay nor a mod-folder .iwd replaces them (Base
    Zombies ADR-0012). Removed in run_linker's ``finally`` and, after a killed build, by
    exclusive_build(); never shipped.
    """
    files = [stage_dir / box_weapons.BOX_LINK_DIR / "weapons" / "sp" / w for w in box_weapons.BOX_RETAIL_WEAPONS]
    files = [f for f in files if f.is_file()]
    if not files:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(path, "w") as archive:
        for f in files:
            archive.writestr(ZipInfo(f"weapons/sp/{f.name}"), f.read_bytes(), compress_type=ZIP_DEFLATED)
    return path


def run_linker(tools_root: Path, steam_root: Path, dev_root: Path, out_dir: Path | None = None) -> Path:
    """Compile mod.ff using Treyarch's linker_pc.exe under Proton Experimental into ``out_dir`` (default DIST_DIR)."""
    out_dir = DIST_DIR if out_dir is None else out_dir
    stage_dir = tools_root / "mods" / MOD_NAME
    mod_csv_src = stage_dir / "mod.csv"
    zone_source_dir = tools_root / "zone_source"
    zone_csv = zone_source_dir / "mod.csv"
    assetlist_dir = zone_source_dir / "english" / "assetlist"
    assetlist_csv = assetlist_dir / "mod.csv"
    zone_out = tools_root / "zone" / "english" / "mod.ff"

    if not mod_csv_src.is_file():
        raise FileNotFoundError(f"Missing mod manifest: {mod_csv_src}")

    assetlist_dir.mkdir(parents=True, exist_ok=True)

    prior_zone_csv = zone_csv.read_bytes() if zone_csv.exists() else None
    prior_assetlist_csv = assetlist_csv.read_bytes() if assetlist_csv.exists() else None
    raw_ui_backups: list[tuple[Path, bytes | None]] = []
    if zone_out.exists():
        zone_out.unlink()

    primary_exc: BaseException | None = None
    try:
        shutil.copyfile(mod_csv_src, zone_csv)
        if not assetlist_csv.exists():
            assetlist_csv.write_bytes(b"")
        _write_link_override_iwd(stage_dir, _link_override_iwd_path(tools_root))
        _overlay_staged_ui_into_raw(
            stage_dir=stage_dir,
            tools_root=tools_root,
            backups=raw_ui_backups,
        )

        env = os.environ.copy()
        env["WAW_STEAM_ROOT"] = str(steam_root)
        env["WAW_DEV_ROOT"] = str(dev_root)

        cmd = [
            str(OPEN_TOOL_SH),
            "linker",
            "-language",
            "english",
            "-compress",
            "-cleanup",
            "-nopause",
            "-moddir",
            MOD_NAME,
            "mod",
        ]
        result = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=env,
            check=False,
        )
        if result.stdout:
            print(result.stdout.rstrip())
        if result.returncode != 0:
            raise RuntimeError(f"linker_pc.exe failed with exit code {result.returncode}")
        if not zone_out.is_file() or zone_out.stat().st_size == 0:
            raise RuntimeError(f"Expected compiled fastfile missing or empty: {zone_out}")

        out_dir.mkdir(parents=True, exist_ok=True)
        dist_ff = out_dir / "mod.ff"
        # Before publishing: a mod.ff outside the FX allowlist never reaches dist/ (nor does a stale one).
        try:
            require_allowlisted_mod_ff_fx(zone_out, tools_root)
        except (RuntimeError, ValueError):
            dist_ff.unlink(missing_ok=True)
            raise
        with TemporaryDirectory(dir=out_dir) as tmp:
            staged_ff = Path(tmp) / "mod.ff"
            shutil.copy2(zone_out, staged_ff)
            staged_ff.replace(dist_ff)

        zone_out.unlink(missing_ok=True)
        return dist_ff
    except BaseException as exc:
        primary_exc = exc
        raise
    finally:
        restore_errors = _restore_raw_ui_overlay(raw_ui_backups)
        if raw_ui_backups and not restore_errors:
            try:
                (tools_root / RAW_UI_BACKUP_NAME).unlink(missing_ok=True)
            except OSError as exc:
                restore_errors.append(f"{tools_root / RAW_UI_BACKUP_NAME}: {exc}")
        try:
            _link_override_iwd_path(tools_root).unlink(missing_ok=True)
        except OSError as exc:
            restore_errors.append(f"{_link_override_iwd_path(tools_root)}: {exc}")
        for target_path, prior_bytes in (
            (zone_csv, prior_zone_csv),
            (assetlist_csv, prior_assetlist_csv),
        ):
            try:
                if prior_bytes is not None:
                    target_path.write_bytes(prior_bytes)
                else:
                    target_path.unlink(missing_ok=True)
            except OSError as exc:
                restore_errors.append(f"{target_path}: {exc}")
        if restore_errors:
            err_msg = (
                "Failed to restore raw UI overlay / manifests after linking: "
                + "; ".join(restore_errors)
            )
            if primary_exc is None:
                raise RuntimeError(err_msg)
            print(f"WARNING: {err_msg}", file=sys.stderr)


def stage_dlc_iwd_weapon_files(
    tools_root: Path,
    steam_game: Path,
    stage_dir: Path,
) -> list[str]:
    """Copy stock DLC weapon defs missing from base main/iw_*.iwd into stage_dir/weapons/sp/.

    In CoD:WaW 1.7 with fs_game active, BG_LoadWeaponDef loads weapon files from .iwd / disk
    for DLC maps (Verruckt, Shi No Numa, Der Riese). Packing the missing stock weapons/sp/*
    text definitions into waw_gauntlet.iwd (without adding them to mod.csv) restores all DLC
    wall/box/PaP weapons while adding zero fastfile FX assets.
    """
    raw_weapons_dir = tools_root / "raw" / "weapons" / "sp"
    if not raw_weapons_dir.is_dir():
        return []

    stock_iwd_weapons: set[str] = set()
    main_dir = steam_game / "main"
    if main_dir.is_dir():
        for iwd_path in sorted(main_dir.glob("iw_*.iwd")):
            try:
                with ZipFile(iwd_path, "r") as archive:
                    for name in archive.namelist():
                        norm = name.replace("\\", "/")
                        if norm.startswith("weapons/sp/") and not norm.endswith("/"):
                            stock_iwd_weapons.add(norm[len("weapons/sp/") :].lower())
            except Exception:
                continue

    out_dir = stage_dir / "weapons" / "sp"
    out_dir.mkdir(parents=True, exist_ok=True)
    staged_relpaths: list[str] = []
    for src_path in sorted(raw_weapons_dir.iterdir()):
        if not src_path.is_file():
            continue
        if src_path.name.lower() in stock_iwd_weapons:
            continue
        dst_path = out_dir / src_path.name
        if dst_path.exists():
            continue
        shutil.copy2(src_path, dst_path)
        staged_relpaths.append(f"weapons/sp/{src_path.name}")
    return staged_relpaths


def build_iwd(stage_dir: Path, out_dir: Path | None = None) -> Path:
    """Package staged maps/*.gsc and weapons/sp/* into dist/waw_gauntlet/waw_gauntlet.iwd.

    In CoD:WaW 1.7, <map>.ff loads after mod.ff and takes precedence over mod.ff
    for rawfile (.gsc) assets that already exist inside the stock map fastfile, and
    fs_game loads DLC/mod weapon definitions from weapons/sp/* inside .iwd archives.
    Shipping waw_gauntlet.iwd alongside mod.ff (matching Treyarch's Launcher)
    ensures both stock map script overrides and all DLC/Base Zombies weapons load
    cleanly without adding fastfile FX assets.
    """
    out_dir = DIST_DIR if out_dir is None else out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    dist_iwd = out_dir / f"{MOD_NAME}.iwd"
    gsc_files = sorted((stage_dir / "maps").rglob("*.gsc"))
    if not gsc_files:
        raise RuntimeError(f"No staged GSC files found under {stage_dir / 'maps'}")
    clientscripts_dir = stage_dir / "clientscripts"
    csc_files = sorted(clientscripts_dir.rglob("*.csc")) if clientscripts_dir.is_dir() else []
    weapons_sp_dir = stage_dir / "weapons" / "sp"
    weapon_files = (
        sorted(p for p in weapons_sp_dir.iterdir() if p.is_file())
        if weapons_sp_dir.is_dir()
        else []
    )
    images_dir = stage_dir / "images"
    image_files = (
        sorted(p for p in images_dir.iterdir() if p.is_file() and p.suffix.lower() == ".iwi")
        if images_dir.is_dir()
        else []
    )
    # Streamed sounds (the Mystery Box union's Wunderwaffe, Base Zombies ADR-0012), stored uncompressed.
    sound_dir = stage_dir / "sound"
    sound_files = sorted(p for p in sound_dir.rglob("*") if p.is_file() and p.suffix.lower() == ".wav") if sound_dir.is_dir() else []

    with TemporaryDirectory(dir=out_dir) as tmp:
        staged_iwd = Path(tmp) / dist_iwd.name
        with ZipFile(staged_iwd, "w") as archive:
            for file_path in (*gsc_files, *csc_files, *weapon_files, *image_files):
                rel = file_path.relative_to(stage_dir).as_posix()
                archive.writestr(ZipInfo(rel), file_path.read_bytes(), compress_type=ZIP_DEFLATED)
            for file_path in sound_files:
                rel = file_path.relative_to(stage_dir).as_posix()
                archive.writestr(ZipInfo(rel), file_path.read_bytes(), compress_type=ZIP_STORED)
        staged_iwd.replace(dist_iwd)
    return dist_iwd


@contextmanager
def _deploy_mod_lock(mod_dir: Path):
    """Serialize concurrent deploy_mod() runs targeting the same mod directory (A9/S9)."""
    lock_path = mod_dir / ".deploy.lock"
    with lock_path.open("a+b") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def add_deploy_steam_argument(parser: argparse.ArgumentParser) -> None:
    """Register the verifiers' opt-in for writing the Steam CoDWaW AppData."""
    parser.add_argument(
        "--deploy-steam",
        action="store_true",
        help=(
            "Also copy the build into --steam-appdata (the Steam prefix used for real playtests). "
            "Off by default: verifiers launch from the isolated playtest prefix."
        ),
    )


def verifier_deploy_targets(playtest_appdata: Path, steam_appdata: Path, deploy_steam: bool) -> list[Path]:
    """Where a verifier copies dist/: the playtest prefix it launches from, plus Steam only on --deploy-steam."""
    # Compare the resolved mod folders deploy_mod writes, so an AppData or mods/ symlink can't alias Steam.
    playtest_mod_dir = (playtest_appdata / "mods" / MOD_NAME).resolve()
    if not deploy_steam and playtest_mod_dir == (steam_appdata / "mods" / MOD_NAME).resolve():
        raise ValueError(f"Playtest mod folder {playtest_mod_dir} resolves to the Steam one; pass --deploy-steam to write it.")
    return [steam_appdata, playtest_appdata] if deploy_steam else [playtest_appdata]


PLAYTEST_DEPLOY_LEASE_TIMEOUT_S = 30 * 60


def deploy_mod(
    dist_dir: Path, appdata: Path, *, playtest_prefix: Path | None = None,
    lease_timeout_s: float = PLAYTEST_DEPLOY_LEASE_TIMEOUT_S,
) -> list[Path]:
    """Atomically deploy mod.ff and waw_gauntlet.iwd to <appdata>/mods/waw_gauntlet/.

    Serializes overlapping deployments targeting the same mod directory, stages both
    artifacts before replacing either destination, and rolls back any completed
    replacement if a subsequent replace fails so mod.ff and waw_gauntlet.iwd never mismatch.
    """
    if not appdata.is_dir():
        raise FileNotFoundError(f"World at War AppData folder is missing: {appdata}")

    artifact_names = ("mod.ff", f"{MOD_NAME}.iwd")
    sources: list[tuple[str, Path]] = []
    for artifact_name in artifact_names:
        src = dist_dir / artifact_name
        if not src.is_file():
            raise FileNotFoundError(f"Missing built mod artifact: {src}")
        sources.append((artifact_name, src))

    mod_dir = appdata / "mods" / MOD_NAME

    prefix_cm = nullcontext()
    if playtest_prefix is not None:
        prefix = Path(playtest_prefix)
        prefix_cm = harness_lease.prefix_lease(
            prefix,
            label=f"deploy_mod:{REPO_ROOT}",
            timeout_s=lease_timeout_s,
            wait_message=f"Waiting for playtest prefix lease at {prefix} before deploying {MOD_NAME}...",
        )
    with prefix_cm:
        mod_dir.mkdir(parents=True, exist_ok=True)
        return _deploy_artifacts(mod_dir, sources)


def _deploy_artifacts(mod_dir: Path, sources: list[tuple[str, Path]]) -> list[Path]:
    installed: list[Path] = []
    replaced: list[tuple[Path, Path | None]] = []
    with _deploy_mod_lock(mod_dir):
        with TemporaryDirectory(dir=mod_dir) as tmp:
            tmp_dir = Path(tmp)
            staged_pairs: list[tuple[Path, Path, Path | None]] = []
            for artifact_name, src in sources:
                dest = mod_dir / artifact_name
                staged = tmp_dir / artifact_name
                shutil.copyfile(src, staged)
                backup: Path | None = None
                if dest.is_file():
                    backup = tmp_dir / f"{artifact_name}.bak"
                    shutil.copyfile(dest, backup)
                staged_pairs.append((staged, dest, backup))

            try:
                for staged, dest, backup in staged_pairs:
                    staged.replace(dest)
                    replaced.append((dest, backup))
                    installed.append(dest)
            except BaseException:
                restore_errors: list[str] = []
                for dest, backup in reversed(replaced):
                    try:
                        if backup is not None and backup.is_file():
                            backup.replace(dest)
                        else:
                            dest.unlink(missing_ok=True)
                    except OSError as exc:
                        restore_errors.append(f"{dest}: {exc}")
                if restore_errors:
                    print(
                        "WARNING: Failed to roll back partial mod deployment: " + "; ".join(restore_errors),
                        file=sys.stderr,
                    )
                raise
    return installed


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_stock_inventory_for_build(steam_game: Path, stage_dir: Path) -> dict:
    """Stock-zone inventory for the closure audit: the installed zones when present, else the fixture."""
    zone_dir = steam_game / "zone" / "english"
    if zone_dir.is_dir() and all((zone_dir / f"{m}.ff").is_file() for m in STOCK_MAPS):
        refs = build_audit.collect_refs(build_audit.read_staged_text_files(stage_dir))
        candidates = build_audit.union_candidates(refs)
        build_audit.add_box_candidates(candidates, build_audit.box_weapon_refs(build_audit.staged_weapon_texts(stage_dir)))
        inventory = build_audit.build_stock_inventory(zone_dir, candidates)
        inventory["source"] = "installed_zones"
        return inventory
    inventory = build_audit.load_stock_inventory()
    inventory["source"] = "fixture"
    return inventory


def read_fastfile_payload(mod_ff: Path) -> bytes:
    data = mod_ff.read_bytes()
    if len(data) < 12 or not data.startswith(b"IWff"):
        raise ValueError(f"Not a valid WaW fastfile: {mod_ff}")
    return zlib.decompress(data[12:])


def fastfile_test_symbol_hits(mod_ff: Path) -> list[str]:
    """Release test symbols found anywhere in the compiled (decompressed) mod.ff."""
    blob = read_fastfile_payload(mod_ff)
    hits = {m.group(0).decode("latin1") for m in re.finditer(
        build_audit.FORBIDDEN_RELEASE_SYMBOL_PATTERN.encode("ascii"), blob, re.IGNORECASE
    )}
    hits |= {
        m.group(1).decode("latin1")
        for m in re.finditer(rb'"((?:gauntlet|bz)_test_[A-Za-z0-9_]*)"', blob, re.IGNORECASE)
    }
    return sorted(hits)


def audit_hellhound_fastfile(mod_ff: Path, mod_csv: str) -> dict:
    """Check linked names for the explicit #123 dog animtree and xanim set.

    This is a packaging guard, not proof that a network client plays an anim.
    The linker must also succeed with all entries present in mod.csv.
    """
    entries = build_audit.parse_mod_csv(mod_csv)
    names = sorted({
        name for kind, name in entries
        if (kind == "xanim" and name.startswith(("zombie_dog_", "ai_zombie_dog_")))
        or (kind == "rawfile" and name == "animtrees/dog.atr")
    })
    blob = read_fastfile_payload(mod_ff).lower()
    missing = [name for name in names if name.lower().encode("ascii") + b"\x00" not in blob]
    return {
        "declared": len(names),
        "missing": missing,
        "status": "pass" if not missing and "animtrees/dog.atr" in names and len(names) > 1 else "fail",
    }


def _refresh_compat_dist(test_out_dir: Path) -> None:
    """Point dist/waw_gauntlet at dist/test/waw_gauntlet (verifiers' --skip-build path)."""
    link = DIST_DIR
    target = os.path.relpath(test_out_dir, link.parent)
    if link.is_symlink():
        if os.readlink(link) == target:
            return
    elif link.exists():
        shutil.rmtree(link)
    link.parent.mkdir(parents=True, exist_ok=True)
    tmp_link = link.with_name(f".{link.name}.link-tmp")
    tmp_link.unlink(missing_ok=True)
    tmp_link.symlink_to(target, target_is_directory=True)
    os.replace(tmp_link, link)


# Harness side files a test build writes next to dist/test/manifest.json (never into the mod
# folder and never for release): calibrated menu rects and the F11 bridge bind (TH-T3, #140).
TEST_SIDE_FILES = ("menu_rects.json", harness_bridge.BINDS_CFG_NAME, HUD_CENSUS_REPORT_NAME)


def write_test_side_files(stage_dir: Path, profile_root: Path, owned: set[str]) -> list[Path]:
    """dist/test/menu_rects.json (from the staged owned menus) and dist/test/bzt_binds.cfg."""
    rects = harness_menu_rects.write_menu_rects(
        harness_menu_rects.build_from_stage(stage_dir, owned), profile_root / "menu_rects.json"
    )
    binds = profile_root / harness_bridge.BINDS_CFG_NAME
    binds.write_bytes(harness_bridge.binds_cfg_text().encode("ascii"))
    census = profile_root / HUD_CENSUS_REPORT_NAME
    census.write_text(json.dumps(LAST_HUD_CENSUS_REPORT, indent=2, sort_keys=True) + "\n", encoding="ascii")
    return [rects, binds, census]


def release_side_file_leaks(profile_root: Path) -> list[str]:
    """Any harness/test file under dist/release/ (release must carry zero bzt_* artifacts)."""
    if not profile_root.is_dir():
        return []
    return sorted(
        p.relative_to(profile_root).as_posix()
        for p in profile_root.rglob("*")
        if p.is_file() and (p.name in TEST_SIDE_FILES or build_audit.is_release_excluded(p.relative_to(profile_root).as_posix())
                            or re.search(r"bzt_", p.name, re.IGNORECASE))
    )


def build_profile(
    profile: str,
    tools_root: Path = DEFAULT_TOOLS_ROOT,
    steam_root: Path = DEFAULT_STEAM_ROOT,
    dev_root: Path = DEFAULT_DEV_ROOT,
    steam_game: Path = DEFAULT_STEAM_GAME,
) -> tuple[list[Path], Path]:
    """Stage, audit, link, and package one profile into dist/<profile>/; returns (artifacts, manifest).

    Audits (test symbols for release, zero FX, asset closure) run on the staged tree before
    linking and fail the build; the compiled release mod.ff and .iwd are re-checked afterwards.
    The shared linker workspace (``tools_root``) is held under an exclusive lease throughout;
    a second live build is refused.
    """
    with exclusive_build(tools_root, label=f"build_profile:{profile}"):
        return _build_profile_locked(profile, tools_root, steam_root, dev_root, steam_game)


def _build_profile_locked(
    profile: str,
    tools_root: Path,
    steam_root: Path,
    dev_root: Path,
    steam_game: Path,
) -> tuple[list[Path], Path]:
    stage_dir = stage_mod_files(tools_root=tools_root, steam_game=steam_game, profile=profile)
    audits = build_audit.run_staged_audits(
        stage_dir,
        profile,
        VERIFIED_ALL_4_MAP_FX,
        load_stock_inventory_for_build(steam_game, stage_dir),
        owned=owned_mod_relpaths(profile),
    )
    # #123: co-op guests animate by the server's %anim compile order; the mod must keep stock's.
    import animtree_order

    audits["animtree_order"] = animtree_order.audit_stage(stage_dir, steam_game, tools_root)
    if audits["animtree_order"]["status"] == "fail":
        audits["status"] = "fail"
    # #426: the engine's real script-reference limit is a per-root load stack of 1,024 (MAX_PRECACHE_ENTRIES).
    audits["precache_entries"] = build_audit.audit_precache_entries(stage_dir, steam_game, tools_root)
    if audits["precache_entries"]["status"] == "fail":
        audits["status"] = "fail"
    if audits["status"] != "pass":
        raise RuntimeError(
            f"{profile} build audit failed before linking:\n{build_audit.audit_failure_summary(audits)}"
            + "".join(f"\nanimtree order: {f}" for f in audits["animtree_order"].get("findings", []))
        )
    clips = companion_motion.compile_clips(
        tools_root, lambda name: _convert_single("xanim", name, steam_root, dev_root)
    )
    out_dir = profile_dist_dir(profile)
    dist_ff = run_linker(tools_root=tools_root, steam_root=steam_root, dev_root=dev_root, out_dir=out_dir)
    payload = read_fastfile_payload(dist_ff)
    missing_clips = [name for name in clips if name.encode() + b"\0" not in payload]
    if missing_clips:
        dist_ff.unlink(missing_ok=True)
        raise RuntimeError(f"Companion XANIMs missing from mod.ff: {missing_clips}")
    audits["companion_motion"] = {"status": "pass", "clips": clips}
    # run_linker() already refused a mod.ff outside the FX allowlist before publishing; record it.
    audits["mod_ff_fx"] = audit_mod_ff_fx(dist_ff, tools_root)
    audits["loaded_sound_budget"] = audit_loaded_sound_budget(dist_ff, tools_root)
    if audits["loaded_sound_budget"]["status"] == "fail":
        dist_ff.unlink(missing_ok=True)
        raise RuntimeError(f"Loaded sound budget exceeded: {audits['loaded_sound_budget']['over_cap']}")
    dist_iwd = build_iwd(stage_dir=stage_dir, out_dir=out_dir)

    with ZipFile(dist_iwd, "r") as archive:
        members = sorted(archive.namelist())
        iwd_hits = build_audit.audit_forbidden_symbols({
            name: archive.read(name).decode("latin1")
            for name in members if Path(name).suffix.lower() in build_audit.AUDITED_TEXT_SUFFIXES
        }, owned=owned_mod_relpaths(profile)) if profile == PROFILE_RELEASE else []
    excluded_members = [m for m in members if build_audit.is_release_excluded(m)]
    ff_hits = fastfile_test_symbol_hits(dist_ff)
    dog_assets = audit_hellhound_fastfile(dist_ff, (stage_dir / "mod.csv").read_text(encoding="latin1"))
    audits["artifacts"] = {
        "iwd_members": len(members),
        "iwd_excluded_members": excluded_members,
        "iwd_test_symbol_findings": iwd_hits,
        "mod_ff_test_symbols": ff_hits,
        "hellhound_assets": dog_assets,
        "status": "pass" if dog_assets["status"] == "pass" and (
            profile != PROFILE_RELEASE or not (excluded_members or ff_hits or iwd_hits)
        ) else "fail",
    }
    if audits["artifacts"]["status"] != "pass":
        audits["status"] = "fail"

    version_text = (stage_dir / "maps" / "_bz_version.gsc").read_text(encoding="ascii")
    version_parts = re.findall(r'return "([0-9a-zA-Z_.-]+)";', version_text)
    version_id = "-".join(version_parts[:2]) if len(version_parts) >= 2 else "unknown"
    manifest = build_audit.build_manifest(profile, MOD_NAME, version_id, stage_dir, dist_ff, dist_iwd, audits)
    manifest_path = build_audit.write_json(profile_manifest_path(profile), manifest)
    if audits["status"] != "pass":
        dist_ff.unlink(missing_ok=True)
        dist_iwd.unlink(missing_ok=True)
        raise RuntimeError(
            f"{profile} artifacts failed the post-link audit (see {manifest_path}): "
            f"iwd excluded={excluded_members} mod.ff test symbols={ff_hits} hellhound assets={dog_assets}"
        )
    profile_root = profile_manifest_path(profile).parent
    if profile == PROFILE_TEST:
        write_test_side_files(stage_dir, profile_root, owned_mod_relpaths(profile))
        _refresh_compat_dist(out_dir)
    else:
        for name in TEST_SIDE_FILES:
            (profile_root / name).unlink(missing_ok=True)
        leaks = release_side_file_leaks(profile_root)
        if leaks:
            raise RuntimeError(f"Release dist holds test/harness files: {leaks}")
    return [dist_ff, dist_iwd], manifest_path


def _snapshot_deploy_dist(stack: ExitStack, dist_dir: Path) -> Path:
    """Keep the artifact pair from this build while waiting outside the linker lease."""
    snapshot = Path(stack.enter_context(TemporaryDirectory(prefix=".deploy-", dir=dist_dir.parent)))
    for name in ("mod.ff", f"{MOD_NAME}.iwd"):
        shutil.copyfile(dist_dir / name, snapshot / name)
    return snapshot


def build_and_optionally_deploy(
    tools_root: Path = DEFAULT_TOOLS_ROOT,
    steam_root: Path = DEFAULT_STEAM_ROOT,
    dev_root: Path = DEFAULT_DEV_ROOT,
    steam_game: Path = DEFAULT_STEAM_GAME,
    deploy_targets: list[Path] | None = None,
    profile: str = PROFILE_TEST,
    playtest_prefix: Path | None = None,
) -> tuple[list[Path], list[Path]]:
    """Build one profile (default ``test``, what the live verifiers run) and deploy it to ``deploy_targets``."""
    installed: list[Path] = []
    with ExitStack() as snapshots:
        with exclusive_build(tools_root, label=f"build_and_optionally_deploy:{profile}"):
            compile_custom_weapon_assets(tools_root=tools_root, steam_root=steam_root, dev_root=dev_root)
            artifacts, manifest_path = build_profile(
                profile, tools_root=tools_root, steam_root=steam_root, dev_root=dev_root, steam_game=steam_game
            )
            if deploy_targets:
                dist = _snapshot_deploy_dist(snapshots, profile_dist_dir(profile))
        for target in deploy_targets or []:
            installed.extend(deploy_mod(dist, target, playtest_prefix=playtest_prefix))
    return [*artifacts, manifest_path], installed


def verifier_build_and_deploy(args: argparse.Namespace, playtest_appdata: Path) -> None:
    """A live verifier's build/deploy step.

    The playtest prefix always gets the ``test`` profile (live self-tests and test knobs).
    With ``--deploy-steam`` the Steam prefix gets the ``release`` profile, never the test one.
    ``--skip-build`` reuses dist/waw_gauntlet (test) and, for Steam, dist/release/waw_gauntlet.
    """
    if getattr(args, "playtest_prefix", None) is None:
        raise ValueError("verifier_build_and_deploy requires the Proton playtest prefix")
    deploy_verifier_targets = verifier_deploy_targets(playtest_appdata, args.steam_appdata, args.deploy_steam)
    steam_targets = [t for t in deploy_verifier_targets if t is not playtest_appdata]
    if steam_targets and (playtest_appdata / "mods" / MOD_NAME).resolve() == (
        args.steam_appdata / "mods" / MOD_NAME
    ).resolve():
        raise ValueError(
            "Playtest and Steam mod folders are the same; --deploy-steam installs the release build there, "
            "which would replace the test build this verifier needs."
        )
    plan = [(DIST_DIR, playtest_appdata, Path(args.playtest_prefix))] + [
        (profile_dist_dir(PROFILE_RELEASE), t, None) for t in steam_targets
    ]
    with ExitStack() as snapshots:
        if args.skip_build:
            for dist_dir, _, _ in plan:
                for artifact_name in ("mod.ff", f"{MOD_NAME}.iwd"):
                    if not (dist_dir / artifact_name).is_file():
                        raise FileNotFoundError(f"--skip-build specified but {dist_dir / artifact_name} does not exist")
        else:
            with exclusive_build(args.tools_root, label="verifier_build_and_deploy"):
                print("=== Building waw_gauntlet (mod.ff + waw_gauntlet.iwd) ===")
                compile_custom_weapon_assets(tools_root=args.tools_root, steam_root=args.steam_root, dev_root=args.dev_root)
                for profile in ((PROFILE_RELEASE, PROFILE_TEST) if steam_targets else (PROFILE_TEST,)):
                    artifacts, manifest_path = build_profile(
                        profile,
                        tools_root=args.tools_root,
                        steam_root=args.steam_root,
                        dev_root=args.dev_root,
                        steam_game=args.steam_game,
                    )
                    for artifact in artifacts:
                        print(f"Built {artifact} ({artifact.stat().st_size} bytes)")
                    print(f"Wrote {manifest_path}")
                plan = [(_snapshot_deploy_dist(snapshots, dist), target, prefix) for dist, target, prefix in plan]
        for dist_dir, target, prefix in plan:
            for dest in deploy_mod(dist_dir, target, playtest_prefix=prefix):
                print(f"Deployed {dest}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tools-root", type=Path, default=DEFAULT_TOOLS_ROOT)
    parser.add_argument("--steam-root", type=Path, default=DEFAULT_STEAM_ROOT)
    parser.add_argument("--dev-root", type=Path, default=DEFAULT_DEV_ROOT)
    parser.add_argument("--steam-game", type=Path, default=DEFAULT_STEAM_GAME)
    parser.add_argument(
        "--profile",
        choices=(*PROFILES, "all"),
        default=PROFILE_RELEASE,
        help=(
            "Build profile: release (default; what players install, no self-tests or test dvars) -> "
            "dist/release/; test (live verifiers) -> dist/test/ and the dist/waw_gauntlet link; all = both."
        ),
    )
    parser.add_argument(
        "--deploy",
        action="store_true",
        help="Deploy the release mod.ff and waw_gauntlet.iwd into --appdata (the Steam/Proton WaW mods directory).",
    )
    parser.add_argument(
        "--appdata",
        type=Path,
        default=DEFAULT_STEAM_APPDATA,
        help="Target CoDWaW AppData directory for --deploy.",
    )
    args = parser.parse_args(argv)

    profiles = PROFILES if args.profile == "all" else (args.profile,)
    if args.deploy and PROFILE_RELEASE not in profiles:
        parser.error("--deploy installs the release build; a test build never goes to the Steam prefix")

    built: list[Path] = []
    manifests: list[Path] = []
    installed: list[Path] = []
    try:
        with exclusive_build(args.tools_root, label=f"build_mod:{args.profile}"):
            compile_custom_weapon_assets(tools_root=args.tools_root, steam_root=args.steam_root, dev_root=args.dev_root)
            for profile in profiles:
                artifacts, manifest_path = build_profile(
                    profile,
                    tools_root=args.tools_root,
                    steam_root=args.steam_root,
                    dev_root=args.dev_root,
                    steam_game=args.steam_game,
                )
                built.extend(artifacts)
                manifests.append(manifest_path)
            if args.deploy:
                installed = deploy_mod(profile_dist_dir(PROFILE_RELEASE), args.appdata)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    for artifact in built:
        size = artifact.stat().st_size
        digest = sha256_file(artifact)
        print(f"Built {artifact} ({size} bytes, sha256={digest[:16]})")
    for manifest_path in manifests:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        closure = manifest["audits"]["asset_closure"]["counts"]
        print(
            f"Manifest {manifest_path}: profile={manifest['profile']} build_id={manifest['build_id'][:16]} "
            f"audits={manifest['audits']['status']} closure={closure}"
        )
    for dest in installed:
        print(f"Deployed {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
