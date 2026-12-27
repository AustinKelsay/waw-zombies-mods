"""Offline TDD contract suite for P2-T3 (#25): New Elemental Primary Weapons
(Acid Sprayer & Cryo Cannon), part of Parent Spec #19.

Exercises real WaW 1.7 `.gsc` source (`mod/maps/_bz_elem_new.gsc`) through an
extended GSC runtime built on `tests/gsc_runtime.py` + `BzGscRuntime`
(without modifying `tests/gsc_runtime.py` or `tests/test_bz_hooks_and_build.py`).
"""

from __future__ import annotations

from pathlib import Path
import re
import sys
from typing import Any
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"

from tests.waw_sim import BuiltinRegistry
from tests.waw_sim.domains.new_elements import ElemNewGscRuntime, ElemNewFakeEntity
from tests.gsc_runtime import (  # noqa: E402
    FakeDvarStore,
    GscArray,
    GscStruct,
    UNDEFINED,
    tokenize,
)
from tests.test_bz_hooks_and_build import (  # noqa: E402
    BZ_HOOKS_MOD,
    _ast_contains_method_call,
)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from box_weapons import BOX_CHAIN_FX  # noqa: E402

BZ_ELEM_NEW_MOD = "maps\\_bz_elem_new"
BZ_ELEM_NEW_PATH = MOD_ROOT / "maps" / "_bz_elem_new.gsc"
BZ_PAP_MOD = "maps\\_bz_pap"
BZ_PERKS_MOD = "maps\\_bz_perks"
BZ_CLASSES_MOD = "maps\\_bz_classes"
BZ_STATE_MOD = "maps\\_bz_state"

VERIFIED_STOCK_FX_PATHS: frozenset[str] = frozenset(
    {
        "maps/zombie/fx_zombie_light_glow_green",
        "misc/fx_exp_raygun_impact",
        "misc/fx_zombie_powerup_on",
        "misc/fx_zombie_powerup_wave",
        "misc/fx_zombie_bloodsplat",
        "maps/zombie/fx_zombie_tesla_shock_secondary",
        "env/electrical/fx_elec_short_oneshot",
        "bio/player/fx_footstep_water",
        "system_elements/fx_smoke_trail_small_light_emit",
        "misc/fx_trail_raygun_geotrail",
        "weapon/grenade/fx_trail_rifle_grenade",
        # The Mystery Box union's approved stock FX (the Wunderwaffe chain port; Base Zombies ADR-0012).
        *BOX_CHAIN_FX,
    }
)


def _setup_elem_new_env(
    map_name: str = "nazi_zombie_factory",
    *,
    bz_enabled: bool = True,
    elements_enabled: bool = True,
    pap_enabled: bool = True,
    perks_enabled: bool = False,
    classes_enabled: bool = False,
    populate_stock_effects: bool = True,
) -> tuple[FakeDvarStore, ElemNewGscRuntime, ElemNewFakeEntity]:
    dvars = FakeDvarStore()
    dvars.set("bz_enabled", "1" if bz_enabled else "0")
    dvars.set("bz_elements_enabled", "1" if elements_enabled else "0")
    dvars.set("bz_pap_enabled", "1" if pap_enabled else "0")
    dvars.set("bz_perks_enabled", "1" if perks_enabled else "0")
    dvars.set("bz_classes_enabled", "1" if classes_enabled else "0")
    dvars.set("bz_companions_enabled", "0")

    gsc = ElemNewGscRuntime(MOD_ROOT, dvars)
    gsc.level.set_field("script", map_name)
    gsc.level.set_field("round_number", 5)

    effects = GscArray()
    if map_name == "nazi_zombie_factory" and populate_stock_effects:
        effects.set_item("zapper_light_ready", "dr_fx:zapper_light_ready")
        effects.set_item("powerup_on", "dr_fx:powerup_on")
        effects.set_item("powerup_grabbed_wave", "dr_fx:powerup_grabbed_wave")
        effects.set_item("zombie_mainframe_steam", "dr_fx:zombie_mainframe_steam")
        effects.set_item("tesla_shock_secondary", "dr_fx:tesla_shock_secondary")
    elif populate_stock_effects:
        # All four stock _zombiemode_powerups scripts load the wave. Only
        # Shi No Numa and Der Riese also have the stock Tesla freeze handle.
        prefix = map_name.removeprefix("nazi_zombie_")
        effects.set_item("powerup_on", f"{prefix}_fx:powerup_on")
        effects.set_item("powerup_grabbed_wave", f"{prefix}_fx:powerup_grabbed_wave")
        if map_name == "nazi_zombie_sumpf":
            effects.set_item("tesla_shock_secondary", "sumpf_fx:tesla_shock_secondary")
    gsc.level.set_field("_effect", effects)

    player = ElemNewFakeEntity(
        "PlayerOne",
        ent_num=0,
        is_player=True,
        origin=(0.0, 0.0, 0.0),
        angles=(0.0, 0.0, 0.0),
    )
    player.set_field("score", 50000)
    player.give_weapon("bz_acid_sprayer", make_current=True)
    gsc.players.append(player)

    gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_register")
    gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
    gsc.call(BZ_HOOKS_MOD, "bz_init")
    return dvars, gsc, player


class TestBzElemNewRegistrationAndZeroFxResolver(unittest.TestCase):
    """Seam 1: Idempotent registration, Feature Gate isolation, and Section 2 zero-FX resolver."""

    def test_register_is_idempotent_under_elements_gate_and_classic_mode_is_noop(self) -> None:
        dvars = FakeDvarStore()
        dvars.set("bz_enabled", "0")
        dvars.set("bz_elements_enabled", "1")
        gsc = ElemNewGscRuntime(MOD_ROOT, dvars)
        player = ElemNewFakeEntity("ClassicPlayer", ent_num=0)
        zombie = ElemNewFakeEntity("Z1", ent_num=10, is_player=False, origin=(200.0, 0.0, 0.0))
        zombie.set_field("health", 500)
        gsc.players.append(player)
        gsc.ai_enemies.append(zombie)

        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_register")
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_register")  # idempotent

        hooks = gsc.level.get_field("bz_hooks")
        for hook_name in ("pre_init", "init", "weapon_fired", "actor_damage", "end_game"):
            entries = hooks[hook_name]
            self.assertIsNot(entries, UNDEFINED, f"Missing hook registration for {hook_name}")
            elem_entries = [
                entries[i]
                for i in range(entries.size)
                if entries[i].get_field("gate") == "elements"
            ]
            self.assertEqual(
                len(elem_entries),
                1,
                f"Expected exactly 1 'elements' entry on {hook_name}, got {len(elem_entries)}",
            )

        # Classic Mode (bz_enabled=0): complete noop
        gsc.call(BZ_HOOKS_MOD, "bz_init")
        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_acid_sprayer")
        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_cryo_cannon")
        dmg = gsc.call(
            BZ_HOOKS_MOD,
            "bz_actor_damage_dispatch",
            zombie,
            player,
            player,
            100,
            0,
            "MOD_RIFLE_BULLET",
            "stg44",
            UNDEFINED,
            UNDEFINED,
            "torso_upper",
            0,
        )
        gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")

        self.assertEqual(dmg, 100)
        self.assertEqual(gsc.spawned_entities, [])
        self.assertEqual(gsc.loaded_fx, [])
        self.assertEqual(gsc.played_fx, [])
        self.assertEqual(gsc.emitted_events, [])

    def test_elements_gate_off_is_noop_even_when_bz_enabled(self) -> None:
        _, gsc, player = _setup_elem_new_env(bz_enabled=True, elements_enabled=False)
        zombie = ElemNewFakeEntity("Z1", ent_num=10, is_player=False, origin=(200.0, 0.0, 0.0))
        zombie.set_field("health", 500)
        gsc.ai_enemies.append(zombie)

        before_events = len(gsc.emitted_events)
        before_entities = len(gsc.spawned_entities)
        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_acid_sprayer")
        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_cryo_cannon")

        self.assertEqual(len(gsc.emitted_events), before_events)
        self.assertEqual(len(gsc.spawned_entities), before_entities)
        # Core Elite pulses and Station discharges use resident map effects.
        self.assertEqual(gsc.loaded_fx, [
            "env/electrical/fx_elec_short_oneshot", "misc/fx_zombie_bloodsplat", "misc/fx_exp_raygun_impact",
            "env/electrical/fx_elec_short_oneshot", "system_elements/fx_smoke_trail_small_light_emit",
            "bio/player/fx_footstep_water",
        ])
        self.assertEqual(gsc.played_fx, [])
        self.assertEqual(float(zombie.get_field("moveplaybackrate")), 1.0)

    def test_zero_fx_resolver_prefers_der_riese_level_effect_and_falls_back_to_all_4_map_stock_fx(
        self,
    ) -> None:
        # 1. Der Riese with stock level._effect populated
        _, gsc_dr, _ = _setup_elem_new_env(
            map_name="nazi_zombie_factory", populate_stock_effects=True
        )
        acid_dr = gsc_dr.call(BZ_ELEM_NEW_MOD, "bz_elem_new_resolve_acid_fx")
        cryo_dr = gsc_dr.call(BZ_ELEM_NEW_MOD, "bz_elem_new_resolve_cryo_fx")

        self.assertEqual(acid_dr.get_field("puddle_fx"), "dr_fx:zapper_light_ready")
        self.assertEqual(acid_dr.get_field("puddle_fx_source"), "level_effect:zapper_light_ready")
        self.assertEqual(cryo_dr.get_field("freeze_fx"), "dr_fx:tesla_shock_secondary")
        self.assertEqual(cryo_dr.get_field("spray_fx"), "fx_handle:bio/player/fx_footstep_water")
        self.assertEqual(cryo_dr.get_field("shatter_fx"), "dr_fx:powerup_grabbed_wave")
        self.assertNotEqual(cryo_dr.get_field("freeze_fx"), "dr_fx:zombie_mainframe_steam")
        self.assertNotEqual(cryo_dr.get_field("shatter_fx"), "dr_fx:zombie_mainframe_steam")
        self.assertEqual(
            gsc_dr.call(BZ_ELEM_NEW_MOD, "bz_elem_new_get_cached_fx", "misc/fx_zombie_bloodsplat"),
            "fx_handle:misc/fx_zombie_bloodsplat",
        )

        # 2. Der Riese when zapper_light_ready absent -> prefers powerup_on
        effects = gsc_dr.level.get_field("_effect")
        effects.set_item("zapper_light_ready", UNDEFINED)
        acid_dr_fallback = gsc_dr.call(BZ_ELEM_NEW_MOD, "bz_elem_new_resolve_acid_fx")
        self.assertEqual(acid_dr_fallback.get_field("puddle_fx"), "dr_fx:powerup_on")
        self.assertEqual(acid_dr_fallback.get_field("puddle_fx_source"), "level_effect:powerup_on")

        # 3. Nacht der Untoten (empty level._effect) -> strictly verified all-4-map fallbacks
        _, gsc_nacht, _ = _setup_elem_new_env(
            map_name="nazi_zombie_prototype", populate_stock_effects=False
        )
        acid_nacht = gsc_nacht.call(BZ_ELEM_NEW_MOD, "bz_elem_new_resolve_acid_fx")
        cryo_nacht = gsc_nacht.call(BZ_ELEM_NEW_MOD, "bz_elem_new_resolve_cryo_fx")

        self.assertEqual(acid_nacht.get_field("puddle_fx"), "fx_handle:misc/fx_zombie_powerup_on")
        self.assertEqual(acid_nacht.get_field("impact_fx"), "fx_handle:misc/fx_exp_raygun_impact")
        self.assertEqual(
            cryo_nacht.get_field("freeze_fx"), "fx_handle:env/electrical/fx_elec_short_oneshot"
        )
        self.assertEqual(
            cryo_nacht.get_field("shatter_fx"), "fx_handle:bio/player/fx_footstep_water"
        )

        # Every LoadFX path across both maps must be strictly inside verified stock FX set,
        # and firing/shatter post-init must trigger zero additional LoadFX calls (WaW 1.7 rule).
        for path in gsc_dr.loaded_fx + gsc_nacht.loaded_fx:
            self.assertIn(path, VERIFIED_STOCK_FX_PATHS, f"Unverified FX loaded: {path!r}")

        loaded_count_before_fire = len(gsc_nacht.loaded_fx)
        gsc_nacht.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", gsc_nacht.players[0], "bz_acid_sprayer")
        gsc_nacht.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", gsc_nacht.players[0], "bz_cryo_cannon")
        self.assertEqual(len(gsc_nacht.loaded_fx), loaded_count_before_fire)

    def test_post_init_fx_resolvers_never_call_loadfx_even_without_pre_init(self) -> None:
        # Fresh runtime with NO bz_pre_init() call: resolvers must ONLY read cached handles
        # and trigger 0 LoadFX calls (strict WaW 1.7 post-wait LoadFX ban).
        dvars = FakeDvarStore()
        dvars.set("bz_enabled", "1")
        dvars.set("bz_elements_enabled", "1")
        gsc = ElemNewGscRuntime(MOD_ROOT, dvars)
        gsc.level.set_field("script", "nazi_zombie_prototype")
        gsc.level.set_field("_effect", GscArray())

        acid = gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_resolve_acid_fx")
        cryo = gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_resolve_cryo_fx")
        self.assertEqual(gsc.loaded_fx, [])
        self.assertIs(acid.get_field("puddle_fx"), UNDEFINED)
        self.assertIs(acid.get_field("impact_fx"), UNDEFINED)
        self.assertIs(cryo.get_field("freeze_fx"), UNDEFINED)
        self.assertIs(cryo.get_field("shatter_fx"), UNDEFINED)

        # Static AST verification: LoadFX() appears ONLY inside bz_elem_new_on_pre_init()
        mod = gsc.load_module(BZ_ELEM_NEW_MOD)
        for fn_name, fn_def in mod.items():
            # Check source lines via re on AST-free or simple Call check
            has_loadfx = _ast_contains_method_call(fn_def.body, "loadfx")
            self.assertFalse(has_loadfx, f"Unexpected method LoadFX on {fn_name}")
        source = BZ_ELEM_NEW_PATH.read_text(encoding="latin1")
        code_only = "\n".join(line.split("//", 1)[0] for line in source.splitlines())
        # Every LoadFX( occurrence must lie strictly inside bz_elem_new_on_pre_init()
        pre_init_m = re.search(r"bz_elem_new_on_pre_init\(\)\s*\{.*?\n\}", code_only, re.DOTALL)
        self.assertIsNotNone(pre_init_m)
        outside_pre_init = code_only[: pre_init_m.start()] + code_only[pre_init_m.end() :]
        self.assertIsNone(
            re.search(r"\bLoadFX\s*\(", outside_pre_init, re.IGNORECASE),
            "LoadFX() must ONLY be called inside bz_elem_new_on_pre_init()",
        )


class TestAcidSprayerWeapon(unittest.TestCase):
    """Seam 2: Acid Sprayer floor-snapped puddle, 40% slow, 25% brittle, tick damage, PaP & cap."""

    def test_acid_sprayer_spawns_floor_snapped_puddle_applies_slow_brittle_tick_and_telemetry(
        self,
    ) -> None:
        _, gsc, player = _setup_elem_new_env(map_name="nazi_zombie_factory")
        gsc.sim_time_ms = 5000

        # First BulletTrace (forward aim ray) hits at (250, 0, 60); second (floor snap) hits floor z=12.
        trace_idx = {"n": 0}

        def fake_trace(start: GscArray, end: GscArray) -> dict[str, Any]:
            idx = trace_idx["n"]
            trace_idx["n"] += 1
            if idx == 0:
                return {"fraction": 0.25, "position": GscArray([250.0, 0.0, 60.0])}
            return {"fraction": 0.2, "position": GscArray([250.0, 0.0, 12.0])}

        gsc.bullet_trace_fn = fake_trace

        z_in = ElemNewFakeEntity("ZIn", ent_num=10, is_player=False, origin=(280.0, 40.0, 12.0))
        z_in.set_field("health", 500)
        z_in.set_field("moveplaybackrate", 1.0)
        z_out = ElemNewFakeEntity("ZOut", ent_num=11, is_player=False, origin=(420.0, 0.0, 12.0))
        z_out.set_field("health", 500)
        z_out.set_field("moveplaybackrate", 1.0)
        gsc.ai_enemies.extend([z_in, z_out])

        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_acid_sprayer")

        # 1. Tracked puddle spawned at floor-snapped position with 6.0s duration and 128 radius
        puddles = gsc.level.get_field("bz_acid_puddles")
        self.assertEqual(puddles.size, 1)
        puddle = puddles[0]
        p_org = puddle.get_field("origin")
        self.assertAlmostEqual(float(p_org[0]), 250.0)
        self.assertAlmostEqual(float(p_org[1]), 0.0)
        self.assertAlmostEqual(float(p_org[2]), 12.0)
        self.assertEqual(float(puddle.get_field("duration")), 6.0)
        self.assertEqual(int(puddle.get_field("radius")), 128)
        self.assertEqual(int(puddle.get_field("direct_damage")), 69)
        self.assertEqual(int(puddle.get_field("tick_damage")), 22)
        self.assertTrue(puddle.get_field("active"))
        self.assertTrue(any(alias == "smoke_hiss" for alias, _pos in gsc.played_sounds_at_pos))

        # Looping stock FX spawned & triggered, and tracked in level.bz_elem_new_entities
        self.assertEqual(len(gsc.spawned_fx_entities), 1)
        self.assertEqual(len(gsc.triggered_fx_entities), 1)
        self.assertGreaterEqual(len(gsc.played_fx), 1)
        tracked = gsc.level.get_field("bz_elem_new_entities")
        self.assertGreaterEqual(tracked.size, 2)  # script_origin anchor + fx_ent

        # 2. In-radius zombie got 40% slow (0.60), brittle timestamp, and 69 direct acid splash attributed to player
        self.assertAlmostEqual(float(z_in.get_field("bz_base_moveplaybackrate")), 1.0)
        self.assertAlmostEqual(float(z_in.get_field("moveplaybackrate")), 0.60)
        self.assertGreater(int(z_in.get_field("bz_acid_slow_until")), 5000)
        self.assertGreater(int(z_in.get_field("bz_acid_brittle_until")), 5000)
        self.assertEqual(len(z_in.damage_events), 1)
        self.assertEqual(z_in.damage_events[0]["damage"], 69)
        self.assertIs(z_in.damage_events[0]["attacker"], player)

        # Same-frame tick right after direct splash suppresses DoDamage and MUST NOT emit ELEM_ACID_TICK (A8/F17)
        before_ticks = len(gsc.emitted_events)
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_tick_acid_puddle", puddle)
        self.assertEqual(len(z_in.damage_events), 1)
        self.assertFalse(any("ELEM_ACID_TICK" in ev for ev in gsc.emitted_events[before_ticks:]))

        # Next puddle tick (250ms later) deals 22 melt tick damage, refreshes slow/brittle, and emits 1 throttled ELEM_ACID_TICK
        gsc.sim_time_ms = 5250
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_tick_acid_puddle", puddle)
        self.assertEqual(len(z_in.damage_events), 2)
        self.assertEqual(z_in.damage_events[1]["damage"], 22)
        tick_events_1 = [ev for ev in gsc.emitted_events[before_ticks:] if "ELEM_ACID_TICK" in ev]
        self.assertEqual(len(tick_events_1), 1)
        self.assertIn("hits=1", tick_events_1[0])

        # Rapid follow-up tick (<1.0s later) still deals tick damage but throttles ELEM_ACID_TICK telemetry (F14/F17)
        gsc.sim_time_ms = 5500
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_tick_acid_puddle", puddle)
        self.assertEqual(len(z_in.damage_events), 3)
        self.assertEqual(len([ev for ev in gsc.emitted_events[before_ticks:] if "ELEM_ACID_TICK" in ev]), 1)

        # Out-of-radius zombie untouched
        self.assertAlmostEqual(float(z_out.get_field("moveplaybackrate")), 1.0)
        self.assertEqual(z_out.damage_events, [])

        # 3. 25% brittle multiplies ANY subsequent damage in actor_damage by 1.25x
        bullet_dmg = gsc.call(
            BZ_HOOKS_MOD,
            "bz_actor_damage_dispatch",
            z_in,
            player,
            player,
            100,
            0,
            "MOD_RIFLE_BULLET",
            "stg44",
            UNDEFINED,
            UNDEFINED,
            "torso_upper",
            0,
        )
        melee_dmg = gsc.call(
            BZ_HOOKS_MOD,
            "bz_actor_damage_dispatch",
            z_in,
            player,
            player,
            150,
            0,
            "MOD_MELEE",
            "knife",
            UNDEFINED,
            UNDEFINED,
            "none",
            0,
        )
        out_dmg = gsc.call(
            BZ_HOOKS_MOD,
            "bz_actor_damage_dispatch",
            z_out,
            player,
            player,
            100,
            0,
            "MOD_RIFLE_BULLET",
            "stg44",
            UNDEFINED,
            UNDEFINED,
            "torso_upper",
            0,
        )
        self.assertEqual(bullet_dmg, 125)  # 100 * 1.25
        self.assertEqual(melee_dmg, 187)   # int(150 * 1.25)
        self.assertEqual(out_dmg, 100)

        # 4. Structured ASCII telemetry emitted
        acid_events = [e for e in gsc.emitted_events if e.startswith("BZ_EVENT|ELEM_ACID_PUDDLE|")]
        self.assertEqual(len(acid_events), 1)
        self.assertIn("radius=128", acid_events[0])
        self.assertIn("hits=1", acid_events[0])
        self.assertTrue(all(32 <= ord(ch) <= 126 for ch in acid_events[0]))

        # 5. Expiry of slow & brittle restores moveplaybackrate cleanly and removes 1.25x bonus
        gsc.sim_time_ms = int(z_in.get_field("bz_acid_brittle_until")) + 500
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_recompute_zombie_move_rate", z_in)
        self.assertAlmostEqual(float(z_in.get_field("moveplaybackrate")), 1.0)
        post_expiry_dmg = gsc.call(
            BZ_HOOKS_MOD,
            "bz_actor_damage_dispatch",
            z_in,
            player,
            player,
            100,
            0,
            "MOD_RIFLE_BULLET",
            "stg44",
            UNDEFINED,
            UNDEFINED,
            "torso_upper",
            0,
        )
        self.assertEqual(post_expiry_dmg, 100)

        # 6. Puddle cleanup deletes anchor & FX entities cleanly
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_cleanup_puddle", puddle)
        self.assertFalse(puddle.get_field("active"))
        self.assertTrue(gsc.spawned_fx_entities[0].deleted)

    def test_acid_sprayer_pap_and_double_pap_expand_radius_and_scale_tick_damage(self) -> None:
        _, gsc, player = _setup_elem_new_env(map_name="nazi_zombie_factory", pap_enabled=True)
        gsc.bullet_trace_fn = lambda s, e: {"fraction": 0.25, "position": GscArray([200.0, 0.0, 0.0])}

        # Zombie at 150 units from (200, 0, 0) -> outside base 128, inside PaP 168!
        z_ring = ElemNewFakeEntity("ZRing", ent_num=20, is_player=False, origin=(350.0, 0.0, 0.0))
        z_ring.set_field("health", 1000)
        gsc.ai_enemies.append(z_ring)

        # Base shot misses 150-unit zombie
        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_acid_sprayer")
        self.assertEqual(z_ring.damage_events, [])

        # Single PaP (scripted Tier 1 PaP) expands radius to 168 and scales tick damage to 42 (Round 5 zhp=550)
        gsc.call(BZ_PAP_MOD, "bz_pap_apply_single_pap", player, "bz_acid_sprayer")
        gsc.sim_time_ms += 450
        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_acid_sprayer")
        self.assertEqual(len(z_ring.damage_events), 1)
        self.assertEqual(z_ring.damage_events[0]["damage"], 42)
        self.assertAlmostEqual(float(z_ring.get_field("moveplaybackrate")), 0.60)

        # Double PaP keeps 168 radius and scales tick damage to 69, setting bz_in_damage_dispatch
        # so global actor_damage / _bz_pap NEVER double-multiplies acid puddle ticks!
        gsc.call(BZ_PAP_MOD, "bz_pap_apply_double_pap", player, "bz_acid_sprayer")
        gsc.sim_time_ms += 450
        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_acid_sprayer")
        self.assertEqual(len(z_ring.damage_events), 2)
        self.assertEqual(z_ring.damage_events[1]["damage"], 69)
        self.assertTrue(z_ring.get_field("bz_in_damage_dispatch"))

        # Even if MOD_UNKNOWN reached _bz_pap directly while holding Double-PaP bz_acid_sprayer,
        # _bz_pap MUST ignore MOD_UNKNOWN and never multiply it!
        z_clean = ElemNewFakeEntity("ZClean", ent_num=21, is_player=False, origin=(900.0, 0.0, 0.0))
        z_clean.set_field("health", 1000)
        unk_dmg = gsc.call(
            BZ_HOOKS_MOD,
            "bz_actor_damage_dispatch",
            z_clean,
            player,
            player,
            75,
            0,
            "MOD_UNKNOWN",
            "bz_acid_sprayer",
            UNDEFINED,
            UNDEFINED,
            "none",
            0,
        )
        self.assertEqual(unk_dmg, 75)

        # Shared helper bz_elem_new_apply_status_damage_mult composes Acid Brittle (1.25x) + Cryo Shatter (2.5x)
        # for scripted MOD_GRENADE_SPLASH (PaP Cluster) and MOD_EXPLOSIVE (Multi-Crossbow)!
        z_combo = ElemNewFakeEntity("ZCombo", ent_num=22, is_player=False, origin=(200.0, 0.0, 0.0))
        z_combo.set_field("health", 5000)
        gsc.sim_time_ms = 5000
        z_combo.set_field("bz_acid_brittle_until", 9000)
        z_combo.set_field("bz_is_frozen", True)
        z_combo.set_field("bz_cryo_frozen_until", 9000)
        scaled = gsc.call(
            BZ_ELEM_NEW_MOD,
            "bz_elem_new_apply_status_damage_mult",
            z_combo,
            1000,
            "MOD_EXPLOSIVE",
            "bz_multi_crossbow",
        )
        self.assertEqual(scaled, 3125)  # 1000 * 1.25 * 2.50
        self.assertFalse(bool(z_combo.get_field("bz_is_frozen")))

        # PaP Cluster Grenade blast triggers Cryo Shatter (2.5x) + Acid Brittle (1.25x) cleanly!
        gsc.call(BZ_PAP_MOD, "bz_pap_apply_cluster_upgrade", player)
        z_cluster = ElemNewFakeEntity("ZCluster", ent_num=23, is_player=False, origin=(200.0, 0.0, 0.0))
        z_cluster.set_field("health", 10000)
        z_cluster.set_field("bz_acid_brittle_until", 9000)
        z_cluster.set_field("bz_is_frozen", True)
        z_cluster.set_field("bz_cryo_frozen_until", 9000)
        gsc.ai_enemies.append(z_cluster)
        gsc.call(
            BZ_PAP_MOD,
            "bz_pap_apply_radial_blast",
            player,
            GscArray([200.0, 0.0, 0.0]),
            160,
            1000,
            0,
            True,
        )
        self.assertEqual(z_cluster.damage_events[0]["damage"], 3125)  # 1000 * 1.25 * 2.50
        self.assertFalse(bool(z_cluster.get_field("bz_is_frozen")))
        self.assertTrue(z_cluster.get_field("bz_in_damage_dispatch"))

    def test_acid_contact_budget_rolls_across_boundary_and_resets_on_cleanup(self):
        _, gsc, _ = _setup_elem_new_env()

        def burst(ms, n):
            for i in range(n):
                zombie = ElemNewFakeEntity(f"Z{i}", ent_num=30 + i, is_player=False, origin=(0.0, 0.0, 0.0))
                zombie.set_field("health", 4000)
                gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_acid_contact_fx", zombie, "splash", ms)
            return len(gsc.played_fx_on_tag)

        self.assertEqual(burst(5000, 1), 1)
        self.assertEqual(burst(5449, 3), 4)
        self.assertEqual(burst(5450, 4), 5)
        self.assertEqual(burst(5898, 4), 5)
        self.assertEqual(burst(5899, 4), 8)
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_on_end_game")
        self.assertEqual(burst(5900, 4), 12)

    def test_acid_contact_bursts_share_a_limit_without_skipping_damage(self):
        _, gsc, player = _setup_elem_new_env(map_name="nazi_zombie_factory", pap_enabled=True)
        gsc.sim_time_ms = 5000
        for i in range(12):
            zombie = ElemNewFakeEntity(f"Z{i}", ent_num=30+i, is_player=False, origin=(0., 0., 0.))
            zombie.set_field("health", 4000)
            zombie.set_field("moveplaybackrate", 1.)
            gsc.ai_enemies.append(zombie)
        first = gsc.ai_enemies[0]
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_acid_contact_fx", first, "splash", 5000)
        for ms, expected in ((5000, 4), (5449, 4), (5450, 8)):
            gsc.sim_time_ms = ms
            hits = gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_apply_acid_direct_splash", player,
                            GscArray([0., 0., 0.]), first, 100, "splash", GscStruct())
            self.assertEqual(hits, 12)
            self.assertEqual(len(gsc.played_fx_on_tag), expected)
        self.assertTrue(all(len(z.damage_events) == 3 for z in gsc.ai_enemies))

    def test_overlapping_floor_flashes_share_one_window_without_dimming_puddles(self) -> None:
        _, gsc, player = _setup_elem_new_env()
        guest = ElemNewFakeEntity("Guest", ent_num=1, is_player=True)
        gsc.players.append(guest)
        # A missing floor trace keeps the supplied position.
        gsc.bullet_trace_fn = lambda start, end: {"fraction": 1.0}
        cases = ((player, 0, 0, True), (guest, 0, 0, False), (guest, 0, 48, True),
                 (player, 599, 2, False), (guest, 600, 0, True))
        for index, (owner, ms, x, visible) in enumerate(cases):
            gsc.sim_time_ms = 5000 + ms
            p = gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_fire_acid_sprayer_at", owner, "bz_acid_sprayer",
                         GscArray([x, 0, 0]), UNDEFINED)
            self.assertEqual(p.get_field("impact_flash"), visible)
            events = [e for e in gsc.emitted_events if e.startswith("BZ_EVENT|ELEM_ACID_PUDDLE|")]
            self.assertEqual(len(events), index + 1)
            self.assertIn(f";floor_flash={int(visible)};glow=1", events[-1])
            self.assertTrue(p.get_field("active"))
            self.assertIs(p.get_field("owner"), owner)
            self.assertEqual(len(gsc.triggered_fx_entities), index + 1)
            self.assertEqual(gsc.level.get_field("bz_acid_puddles").size, index + 1)
        self.assertEqual(len(gsc.played_fx), 3)
        self.assertEqual(sum(alias == "smoke_hiss" for alias, _ in gsc.played_sounds_at_pos), 5)

    def test_acid_watcher_skips_live_spectators_and_resumes_play(self) -> None:
        _, gsc, player = _setup_elem_new_env()
        player.weapon_clips = {"bz_acid_sprayer": 10}
        gsc.bullet_trace_fn = lambda start, end: {"fraction": 1.0}
        states = iter([("spectator", False), ("playing", True), (UNDEFINED, False), ("playing", False)])

        def tick(receiver, name, args):
            if name == "wait":
                state, zombie = next(states)
                player.set_field("sessionstate", state)
                player.set_field("is_zombie", zombie)
                gsc.sim_time_ms += 450

        def held(runtime, receiver, method, args, line):
            return (True, True) if method == "attackbuttonpressed" else (False, None)

        gsc.registries = (BuiltinRegistry(methods=held), *gsc.registries)
        gsc.async_driver = tick
        with self.assertRaises(StopIteration):
            gsc.call_on(player, BZ_ELEM_NEW_MOD, "bz_elem_new_watch_acid_stream")
        self.assertEqual(len(gsc.triggered_fx_entities), 2)

    def test_late_fire_and_contact_cannot_plant_puddles_during_last_stand_or_spectating(self) -> None:
        _, gsc, player = _setup_elem_new_env()
        gsc.bullet_trace_fn = lambda start, end: {"fraction": 1.0}
        for field, value in (("sessionstate", "spectator"), ("is_zombie", True), ("revivetrigger", GscStruct()),
                             ("is_in_laststand", True), ("in_last_stand", True)):
            player.set_field(field, value)
            gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_acid_sprayer")
            gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_maybe_spawn_acid_stream_puddle",
                     player, "bz_acid_sprayer", GscArray([50, 0, 0]), UNDEFINED, 500)
            self.assertIs(player.get_field("bz_acid_last_puddle_ms"), UNDEFINED)
            player.set_field(field, UNDEFINED)
        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_acid_sprayer")
        self.assertEqual(len(gsc.triggered_fx_entities), 1)

    def test_acid_fire_events_share_the_watcher_cooldown_per_player(self) -> None:
        _, gsc, player = _setup_elem_new_env()
        guest = ElemNewFakeEntity("Guest", ent_num=1)
        gsc.players.append(guest)
        gsc.bullet_trace_fn = lambda start, end: {"fraction": 1.0}
        for ms, owner, count in ((0, player, 1), (0, player, 1), (100, guest, 2),
                                 (449, player, 2), (450, player, 3)):
            gsc.sim_time_ms = ms
            gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", owner, "bz_acid_sprayer")
            self.assertEqual(len(gsc.triggered_fx_entities), count)
        gsc.sim_time_ms = 900
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_maybe_spawn_acid_stream_puddle",
                 player, "bz_acid_sprayer", UNDEFINED, UNDEFINED, 450)
        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_acid_sprayer_pap1")
        self.assertEqual(len(gsc.triggered_fx_entities), 4)

        # A delayed gas contact uses the same clock, with a 500 ms threshold.
        for ms, count in ((1399, 4), (1400, 5)):
            gsc.sim_time_ms = ms
            gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_maybe_spawn_acid_stream_puddle",
                     player, "bz_acid_sprayer", GscArray([80, 0, 0]), UNDEFINED, 500)
            self.assertEqual(len(gsc.triggered_fx_entities), count)
        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_acid_sprayer")
        self.assertEqual(len(gsc.triggered_fx_entities), 5)

    def test_watcher_fallback_alternates_flashes_without_engine_fire_events(self) -> None:
        _, gsc, player = _setup_elem_new_env()
        gsc.bullet_trace_fn = lambda start, end: {"fraction": 1.0}
        flashes = []
        # Without a fire event the fallback emits once every three watcher ticks.
        # Continue through the cap so recycling a puddle cannot reset the gate.
        for tick in range(36):
            gsc.sim_time_ms = 5000 + tick * 150
            puddle = gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_maybe_spawn_acid_stream_puddle",
                              player, "bz_acid_sprayer", GscArray([10, 0, 0]), UNDEFINED, 450)
            if tick % 3:
                self.assertIs(puddle, UNDEFINED)
            else:
                flashes.append(puddle.get_field("impact_flash"))
                self.assertIsNot(puddle.get_field("fx_ent"), UNDEFINED)
        self.assertEqual(flashes, [True, False] * 6)
        self.assertEqual(len(gsc.played_fx), 6)
        self.assertEqual(gsc.level.get_field("bz_acid_puddles").size, 8)

    def test_fast_engine_events_cannot_reopen_a_flash_by_recycling_its_puddle(self) -> None:
        _, gsc, _ = _setup_elem_new_env()
        gsc.players.extend(ElemNewFakeEntity(f"Guest{i}", ent_num=i, is_player=True) for i in range(1, 4))
        gsc.bullet_trace_fn = lambda start, end: {"fraction": 1.0}
        # Stress the flash pool directly, bypassing the stream cooldown.
        # The fifth wave evicts the original sixteen-puddle pool's first entry.
        for ms in (0, 100, 250, 400, 550, 600):
            gsc.sim_time_ms = 5000 + ms
            for index, owner in enumerate(gsc.players):
                puddle = gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_fire_acid_sprayer_at", owner, "bz_acid_sprayer",
                                  GscArray([index, 0, 0]), UNDEFINED)
                self.assertEqual(puddle.get_field("impact_flash"), index == 0 and ms in (0, 600), (ms, index))
        self.assertEqual(len(gsc.played_fx), 2)
        self.assertEqual(len(gsc.triggered_fx_entities), 24)
        self.assertEqual(sum(not fx.deleted for fx in gsc.spawned_fx_entities), 16)

    def test_shared_flash_stays_at_its_original_spot_through_pool_churn(self) -> None:
        _, gsc, player = _setup_elem_new_env()
        gsc.bullet_trace_fn = lambda start, end: {"fraction": 1.0}

        def flash(x, ms):
            gsc.sim_time_ms = 5000 + ms
            puddle = gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_fire_acid_sprayer_at", player, "bz_acid_sprayer",
                              GscArray([x, 0, 0]), UNDEFINED)
            return puddle.get_field("impact_flash")

        self.assertTrue(flash(0, 0))
        self.assertFalse(flash(47, 50))
        for n in range(2, 11):
            self.assertEqual(flash(94 + (n - 2) * 48, n * 50), n <= 4)
        self.assertFalse(flash(0, 550))
        self.assertTrue(flash(0, 600))

    def test_flash_history_wraps_and_keeps_the_newest_and_oldest_unexpired_positions(self) -> None:
        _, gsc, _ = _setup_elem_new_env()
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_ensure_level_tables")

        def take(index, now):
            return gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_take_acid_flash", GscArray([index * 48, 0, 0]), now)

        # Four spread-out streams cannot each flash twice inside 600 ms.
        for i in range(4):
            self.assertTrue(take(i, 5000 + i * 50))
        self.assertFalse(take(4, 5450))
        self.assertTrue(take(4, 5600))
        self.assertFalse(take(1, 5649))
        self.assertTrue(take(1, 5650))
        self.assertFalse(take(4, 5700))
        self.assertEqual(gsc.level.get_field("bz_acid_flashes").size, 4)
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_on_end_game")
        self.assertEqual(gsc.level.get_field("bz_acid_flashes").size, 0)
        self.assertTrue(take(48, 5750))

    def test_four_streams_at_two_spots_share_flashes_and_clean_up_at_the_global_cap(self) -> None:
        _, gsc, host = _setup_elem_new_env()
        gsc.players.extend(ElemNewFakeEntity(f"Guest{i}", ent_num=i, is_player=True) for i in range(1, 4))
        gsc.bullet_trace_fn = lambda start, end: {"fraction": 1.0}
        # Two pairs hit different spots at the same time. Alternate the
        # first player each time so no one owns the shared effect.
        for wave in range(8):
            gsc.sim_time_ms = 5000 + wave * 450
            for index in (range(4) if wave % 4 < 2 else reversed(range(4))):
                pos = GscArray([index // 2 * 192, index % 2 * 12, 0])
                gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_maybe_spawn_acid_stream_puddle",
                         gsc.players[index], "bz_acid_sprayer", pos, UNDEFINED, 450)
            expected = min(16, (wave + 1) * 4)
            self.assertEqual(gsc.level.get_field("bz_acid_puddles").size, expected)
            self.assertEqual(sum(not fx.deleted for fx in gsc.spawned_fx_entities), expected)
        self.assertEqual(len(gsc.played_fx), 8)
        self.assertEqual(len(gsc.triggered_fx_entities), 32)
        self.assertIs(gsc.players[0], host)
        for owner in gsc.players:
            self.assertEqual(gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_count_player_puddles", owner), 4)
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_on_end_game")
        self.assertTrue(all(fx.deleted for fx in gsc.spawned_fx_entities))
        self.assertEqual(gsc.level.get_field("bz_acid_puddles").size, 0)

    def test_acid_puddle_cap_evicts_oldest_puddle_cleanly_to_prevent_entity_spam(self) -> None:
        _, gsc, player = _setup_elem_new_env(map_name="nazi_zombie_factory")
        gsc.bullet_trace_fn = lambda s, e: {"fraction": 0.25, "position": GscArray([200.0, 0.0, 0.0])}

        max_cap = int(gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_get_max_acid_puddles"))
        self.assertGreaterEqual(max_cap, 4)
        self.assertLessEqual(max_cap, 12)

        for _ in range(max_cap + 4):
            gsc.sim_time_ms += 450
            gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_acid_sprayer")

        puddles = gsc.level.get_field("bz_acid_puddles")
        self.assertEqual(puddles.size, max_cap)

        # Oldest 4 FX entities must have been deleted on eviction, newest max_cap alive
        deleted_fx = [ent for ent in gsc.spawned_fx_entities if ent.deleted]
        alive_fx = [ent for ent in gsc.spawned_fx_entities if not ent.deleted]
        self.assertEqual(len(deleted_fx), 4)
        self.assertEqual(len(alive_fx), max_cap)

    def test_acid_sprayer_direct_hit_scales_on_high_rounds_and_slows_elevated_zombies(self) -> None:
        _, gsc, player = _setup_elem_new_env(map_name="nazi_zombie_factory", pap_enabled=True)
        gsc.level.set_field("round_number", 16)
        gsc.level.set_field("zombie_health", 2000)
        gsc.sim_time_ms = 5000

        # Elevated zombie standing on a balcony (z=200) while floor snap lands far below at z=0
        z_balcony = ElemNewFakeEntity("ZBalcony", ent_num=29, is_player=False, origin=(260.0, 0.0, 200.0))
        z_balcony.set_field("health", 2000)
        z_balcony.set_field("moveplaybackrate", 1.0)
        gsc.ai_enemies.append(z_balcony)

        calls = {"n": 0}

        def elevated_trace(start: GscArray, end: GscArray) -> dict[str, Any]:
            idx = calls["n"]
            calls["n"] += 1
            if idx == 0:
                return {"fraction": 0.25, "position": GscArray([260.0, 0.0, 240.0]), "entity": z_balcony}
            return {"fraction": 0.80, "position": GscArray([260.0, 0.0, 0.0])}

        gsc.bullet_trace_fn = elevated_trace
        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_acid_sprayer")

        # Even though the floor puddle snapped to z=0 (200u below z_balcony), direct splash hit z_balcony
        # for 12.25% of 2000 = 245 damage, 40% slow (0.60x), and 1.25x brittle!
        self.assertEqual(len(z_balcony.damage_events), 1)
        self.assertEqual(z_balcony.damage_events[0]["damage"], 245)
        self.assertAlmostEqual(float(z_balcony.get_field("moveplaybackrate")), 0.60)
        self.assertGreater(int(z_balcony.get_field("bz_acid_brittle_until")), 5000)

        # An independent pre-existing puddle on the balcony STILL ticks on the same frame (no cross-puddle suppression)
        puddle_other = GscStruct()
        puddle_other.set_field("active", True)
        puddle_other.set_field("origin", GscArray([260.0, 0.0, 200.0]))
        puddle_other.set_field("radius", 128)
        puddle_other.set_field("tick_damage", 160)
        puddle_other.set_field("owner", player)
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_tick_acid_puddle", puddle_other)
        self.assertEqual(len(z_balcony.damage_events), 2)
        self.assertEqual(z_balcony.damage_events[1]["damage"], 160)

        # Overlap from this player shares one tick budget. A teammate still contributes.
        other = ElemNewFakeEntity("Guest", ent_num=1)
        for owner, elapsed, hits in [(player, 100, 2), (other, 100, 3), (player, 249, 3), (player, 250, 4)]:
            gsc.sim_time_ms = 5000 + elapsed
            puddle_other.set_field("owner", owner)
            gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_tick_acid_puddle", puddle_other)
            self.assertEqual(len(z_balcony.damage_events), hits)

    def test_acid_stream_melt_has_a_separate_cooldown_per_shooter(self) -> None:
        _, gsc, host = _setup_elem_new_env()
        guest = ElemNewFakeEntity("Guest", ent_num=1, is_player=True)
        guest.give_weapon("bz_acid_sprayer", make_current=True)
        gsc.players.append(guest)
        zombie = ElemNewFakeEntity("Target", ent_num=40, is_player=False, origin=(180.0, 0.0, 0.0))
        zombie.set_field("health", 2000)
        gsc.ai_enemies.append(zombie)

        # The stock 15-point hit is 18 after Brittle. Each shooter adds 69 every 200 ms.
        for shooter, ms, expected in (
            (host, 5000, 87), (guest, 5050, 87), (host, 5199, 18),
            (host, 5200, 87), (guest, 5249, 18), (guest, 5250, 87),
        ):
            gsc.sim_time_ms = ms
            damage = gsc.call(
                BZ_HOOKS_MOD, "bz_actor_damage_dispatch", zombie, shooter, shooter, 15, 0,
                "MOD_BURNED", "bz_acid_sprayer", zombie.get_field("origin"), UNDEFINED, "torso_upper", 0,
            )
            self.assertEqual(damage, expected, ms)
        self.assertEqual(gsc.level.get_field("bz_acid_puddles").size, 2)

    def test_acid_gas_stream_mod_burned_applies_melt_and_coop_puddles_do_not_evict_teammates(self) -> None:
        _, gsc, p1 = _setup_elem_new_env(map_name="nazi_zombie_factory", pap_enabled=True)
        gsc.call(r"maps\_bz_elem_stock", "bz_elem_stock_register")
        gsc.call(r"maps\_bz_elem_stock", "bz_elem_stock_on_init")
        gsc.sim_time_ms = 6000
        gsc.bullet_trace_fn = lambda s, e: {"fraction": 0.25, "position": GscArray([180.0, 0.0, 0.0])}

        z_stream = ElemNewFakeEntity("ZStream", ent_num=40, is_player=False, origin=(180.0, 0.0, 0.0))
        z_stream.set_field("health", 2000)
        z_stream.set_field("moveplaybackrate", 1.0)
        gsc.ai_enemies.append(z_stream)

        # Direct gas-stream MOD_BURNED hit from bz_acid_sprayer applies slow, brittle, melt bonus,
        # spawns a sizzling puddle under the zombie, and MUST NOT ignite Enhanced Flamethrower fire DOT!
        dmg = gsc.call(
            BZ_HOOKS_MOD,
            "bz_actor_damage_dispatch",
            z_stream,
            p1,
            p1,
            15,
            0,
            "MOD_BURNED",
            "bz_acid_sprayer",
            GscArray([180.0, 0.0, 0.0]),
            UNDEFINED,
            "torso_upper",
            0,
        )
        self.assertEqual(dmg, 87)  # 15 * 1.25 brittle + the 69 round-1 direct floor
        self.assertAlmostEqual(float(z_stream.get_field("moveplaybackrate")), 0.60)
        # The immediate splash and puddle must not shorten the 2.5 s stream debuff.
        self.assertEqual(z_stream.get_field("bz_acid_brittle_until"), 8500)
        self.assertEqual(z_stream.get_field("bz_acid_slow_until"), 8500)
        self.assertFalse(bool(z_stream.get_field("bz_flame_dot_active")))
        self.assertEqual(gsc.level.get_field("bz_acid_puddles").size, 1)

        # Co-op per-player puddle isolation: P2 spraying 4 puddles never evicts P1's 8 puddles!
        p2 = ElemNewFakeEntity("PlayerTwo", ent_num=1, is_player=True, origin=(50.0, 50.0, 0.0))
        p2.give_weapon("bz_acid_sprayer", make_current=True)
        gsc.players.append(p2)
        max_per = int(gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_get_max_acid_puddles"))
        for _ in range(max_per):
            gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_fire_acid_sprayer", p1, "bz_acid_sprayer")
        self.assertEqual(int(gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_count_player_puddles", p1)), max_per)
        for _ in range(4):
            gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_fire_acid_sprayer", p2, "bz_acid_sprayer")
        self.assertEqual(int(gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_count_player_puddles", p1)), max_per)
        self.assertEqual(int(gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_count_player_puddles", p2)), 4)


class TestAcidSprayerReach(unittest.TestCase):
    def test_acid_reaches_87_percent_of_the_flamethrower(self) -> None:
        """Playtest 3: puddles landed up to 1024u away; the M2 flamethrower reaches 340u."""
        _, gsc, player = _setup_elem_new_env(map_name="nazi_zombie_factory")
        gsc.sim_time_ms = 5000
        self.assertEqual(gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_get_flamethrower_reach"), 340)
        self.assertEqual(gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_get_acid_range"), 295)
        ends = []

        def trace(s, e):
            ends.append(([float(s[i]) for i in range(3)], [float(e[i]) for i in range(3)]))
            if len(ends) == 1:
                return {"fraction": 1.0, "position": e}
            return {"fraction": 0.2, "position": GscArray([float(e[0]), float(e[1]), 0.0])}

        gsc.bullet_trace_fn = trace
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_fire_acid_sprayer", player, "bz_acid_sprayer")
        start, end = ends[0]
        reach = sum((float(a) - float(b)) ** 2 for a, b in zip(start, end)) ** 0.5
        self.assertAlmostEqual(reach, 295.0, delta=1.0)

    def test_acid_stream_visual_is_87_percent_of_the_stock_flame(self) -> None:
        from scripts import build_mod

        o = build_mod.ACID_FLAMETABLE_OVERRIDES
        self.assertEqual(o["flameVar_streamChunkSpeed"], "870")  # 1000.71 * 0.87
        self.assertEqual(o["flameVar_streamFuelLength"], "261")  # 300 * 0.87
        self.assertEqual(o["flameVar_streamFlameLength"], "215")  # 246.744 * 0.87


class TestElementEmptyClipSafetyNet(unittest.TestCase):
    def test_force_reload_loads_the_clip_from_reserve_only_when_stuck_empty(self) -> None:
        """Playtest 3: an empty Cryo Cannon clip that never reloads gets loaded by script."""
        _, gsc, player = _setup_elem_new_env(map_name="nazi_zombie_factory")
        player.give_weapon("bz_cryo_cannon", make_current=True)
        player.weapon_clips = {"bz_cryo_cannon": 0}
        player.weapon_stocks = {"bz_cryo_cannon": 20}
        # Sim WeaponClipSize() is 30, so the whole 20-round reserve goes into the clip.
        self.assertEqual(gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_force_clip_reload", player, "bz_cryo_cannon"), 20)
        self.assertEqual((player.weapon_clips["bz_cryo_cannon"], player.weapon_stocks["bz_cryo_cannon"]), (20, 0))
        self.assertTrue(any("ELEM_FORCED_RELOAD" in e for e in gsc.emitted_events))

        # Clip not empty, or nothing in reserve: untouched.
        self.assertEqual(gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_force_clip_reload", player, "bz_cryo_cannon"), 0)
        player.weapon_clips["bz_cryo_cannon"] = 0
        self.assertEqual(gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_force_clip_reload", player, "bz_cryo_cannon"), 0)

    def test_grace_period_is_short(self) -> None:
        _, gsc, _player = _setup_elem_new_env(map_name="nazi_zombie_factory")
        self.assertEqual(gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_get_empty_clip_grace"), 1.5)


class TestCryoCannonWeapon(unittest.TestCase):
    """Seam 3: Cryo Cannon beam/cone freeze, 5.0s thaw, 2.50x shatter & PaP cone scaling."""

    def test_staggered_bursts_cannot_double_up_at_a_window_boundary(self) -> None:
        _, gsc, _ = _setup_elem_new_env()
        for ms, expected in ((0, True), (400, True), (400, True), (400, True), (450, True),
                             (450, False), (849, False), (850, True)):
            gsc.sim_time_ms = ms
            self.assertIs(gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_take_cryo_fx", "shatter"), expected)
        for kind in ("splash", "shimmer"):
            self.assertTrue(gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_take_cryo_fx", kind))

    def test_full_chain_keeps_direct_tags_on_all_maps_under_fx_pressure(self) -> None:
        fallback = "fx_handle:env/electrical/fx_elec_short_oneshot"
        for short, tag in (("prototype", fallback), ("asylum", fallback),
                           ("sumpf", "sumpf_fx:tesla_shock_secondary"), ("factory", "dr_fx:tesla_shock_secondary")):
            with self.subTest(map=short):
                _, gsc, player = _setup_elem_new_env(map_name="nazi_zombie_" + short)
                gsc.level.set_field("round_number", 10)
                gsc.level.set_field("zombie_health", 1045)
                fx = gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_resolve_cryo_fx")
                self.assertEqual(fx.shatter_fx_path, "misc/fx_zombie_powerup_wave")
                for kind in ("shatter", "splash", "shimmer"):
                    for _ in range(4):
                        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_take_cryo_fx", kind)
                for i in range(10):
                    z = ElemNewFakeEntity("Line", ent_num=i + 10, is_player=False, origin=(150 + 20 * i, 0, 0))
                    z.set_field("health", 10000)
                    gsc.ai_enemies.append(z)
                gsc.bullet_trace_fn = lambda s, e: {"position": GscArray([150, 0, 60]), "entity": gsc.ai_enemies[0]}
                gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_cryo_cannon")
                self.assertEqual([(fx, z) for fx, z, _ in gsc.played_fx_on_tag], [(tag, z) for z in gsc.ai_enemies[:9]])
                self.assertEqual([z.health for z in gsc.ai_enemies], [9342] * 9 + [10000])
                self.assertTrue(all(z.bz_cryo_frozen_until == gsc.sim_time_ms + 5000 for z in gsc.ai_enemies[:9]))
                self.assertTrue(any("ELEM_CRYO_FREEZE|" in e and "chains=9;" in e and "frozen=9;" in e
                                    for e in gsc.emitted_events))

    def test_chain_only_plays_intermediate_arcs_and_endpoint_sounds(self) -> None:
        _, gsc, _ = _setup_elem_new_env()
        fx = gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_resolve_cryo_fx")
        points = GscArray([GscArray([x, 0, 0]) for x in (0, 40, 140)])
        gsc.async_driver = lambda *args: None
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_cryo_chain_visuals", points, fx)
        self.assertEqual([pos[0] for _, pos in gsc.played_fx], [20, 75, 110])
        self.assertEqual([pos[0] for _, pos in gsc.played_sounds_at_pos], [40, 140])

    def test_shatter_window_is_shared_but_every_hit_thaws_multiplies_and_logs(self) -> None:
        _, gsc, player = _setup_elem_new_env()
        guest = ElemNewFakeEntity("Guest", ent_num=1)
        gsc.players.append(guest)
        for i, ms in enumerate([5000] * 16 + [5449] + [5450] * 4):
            gsc.sim_time_ms = ms
            owner = (player, guest)[i % 2]
            z = ElemNewFakeEntity("Frozen", ent_num=i + 10, is_player=False)
            gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_freeze_zombie", z, owner, 5, UNDEFINED)
            damage = gsc.call(BZ_HOOKS_MOD, "bz_actor_damage_dispatch", z, owner, owner, 100, 0,
                              "MOD_RIFLE_BULLET", "stg44", UNDEFINED, UNDEFINED, "torso_upper", 0)
            self.assertEqual(damage, 250)
            self.assertFalse(z.bz_is_frozen)
            if ms == 5449:
                self.assertEqual(len(gsc.played_fx), 8)
        self.assertEqual(len(gsc.played_fx), 16)
        self.assertEqual(sum("ELEM_CRYO_SHATTER|" in e for e in gsc.emitted_events), 21)
        self.assertEqual(len(gsc.played_sounds_at_pos), 21)
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_on_end_game")
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_execute_cryo_shatter", z, player, "stg44", "MOD_RIFLE_BULLET", UNDEFINED)
        self.assertEqual(len(gsc.played_fx), 18)

    def test_lethal_cryo_blast_caps_bursts_and_plays_the_fallback_spray_once(self) -> None:
        _, gsc, player = _setup_elem_new_env(map_name="nazi_zombie_prototype", populate_stock_effects=False)
        gsc.bullet_trace_fn = lambda s, e: {"fraction": 0.2, "position": GscArray([200, 0, 60])}
        for i in range(8):
            z = ElemNewFakeEntity("Weak", ent_num=i + 10, is_player=False, origin=(200, i, 0))
            z.set_field("health", 1)
            gsc.ai_enemies.append(z)
        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_cryo_cannon")
        self.assertTrue(all(z.get_field("health") == 0 for z in gsc.ai_enemies))
        sprays = [pos for fx, pos in gsc.played_fx if fx == "fx_handle:bio/player/fx_footstep_water"]
        self.assertEqual(len(sprays), 5)  # One beam impact and four glass bursts.

    def test_splash_and_shimmer_limit_only_fx_across_a_frozen_group(self) -> None:
        _, gsc, player = _setup_elem_new_env()
        fx = gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_resolve_cryo_fx")
        gsc.sim_time_ms = 5000
        for i in range(16):
            z = ElemNewFakeEntity("Nearby", ent_num=i + 10, is_player=False)
            z.set_field("health", 1000)
            gsc.ai_enemies.append(z)
        hits = gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_cryo_shatter_splash", player, UNDEFINED,
                        GscArray([0, 0, 0]), 100, fx, 5000, 96)
        self.assertEqual(hits, 16)
        self.assertEqual(len(gsc.played_fx_on_tag), 4)
        gsc.played_fx_on_tag.clear()

        def tick(receiver, name, args):
            if name == "wait":
                gsc.sim_time_ms += 200

        gsc.async_driver = tick
        for z in gsc.ai_enemies:
            self.assertEqual(z.get_field("health"), 900)
            self.assertEqual(z.bz_cryo_frozen_until, 7500)
            # Run each watcher through its first shimmer at the same game time.
            gsc.sim_time_ms = 5000
            z.set_field("bz_cryo_frozen_until", 6000)
            gsc.call_on(z, BZ_ELEM_NEW_MOD, "bz_elem_new_watch_cryo_thaw")
            self.assertFalse(z.bz_is_frozen)
            self.assertEqual(z.get_field("moveplaybackrate"), 1.0)
        self.assertEqual(len(gsc.played_fx_on_tag), 4)

    def test_cryo_glints_follow_each_body_and_use_distance_for_the_connecting_arc(self) -> None:
        _, gsc, player = _setup_elem_new_env()
        fx = gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_resolve_cryo_fx")
        for i in range(16):
            actor = ElemNewFakeEntity(f"Group{i}", ent_num=i + 10, is_player=False, origin=(30 * i, 0, 0))
            gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_freeze_zombie", actor, player, 5, fx.get_field("freeze_fx"))
            self.assertTrue(actor.get_field("bz_is_frozen"))
        self.assertEqual(len(gsc.played_fx_on_tag), 16)
        self.assertEqual(gsc.played_fx, [])
        for span, expected in ((40, [20]), (100, [35, 70])):
            gsc.played_fx.clear()
            gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_play_cryo_arc_segment",
                     GscArray([0, 0, 0]), GscArray([span, 0, 0]), fx)
            self.assertEqual([pos[0] for _fx, pos in gsc.played_fx], expected)

    def test_cryo_cannon_freezes_cone_and_beam_zombies_and_restores_on_thaw(self) -> None:
        _, gsc, player = _setup_elem_new_env(map_name="nazi_zombie_factory")
        gsc.sim_time_ms = 2000
        # Player at (0,0,0) eye (0,0,60), aiming along +X; trace hits at (360, 0, 60)
        gsc.bullet_trace_fn = lambda s, e: {"fraction": 0.35, "position": GscArray([360.0, 0.0, 60.0])}

        z_cone = ElemNewFakeEntity("ZCone", ent_num=10, is_player=False, origin=(390.0, 60.0, 0.0))
        z_beam = ElemNewFakeEntity("ZBeam", ent_num=11, is_player=False, origin=(180.0, 20.0, 0.0))
        z_behind = ElemNewFakeEntity("ZBehind", ent_num=12, is_player=False, origin=(-180.0, 0.0, 0.0))
        z_far = ElemNewFakeEntity("ZFar", ent_num=13, is_player=False, origin=(360.0, 420.0, 0.0))
        for z in (z_cone, z_beam, z_behind, z_far):
            z.set_field("health", 800)
            z.set_field("moveplaybackrate", 1.0)
        gsc.ai_enemies.extend([z_cone, z_beam, z_behind, z_far])

        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_cryo_cannon")

        # Cone & beam zombies frozen for 5.0s (2000 + 5000 = 7000)
        for z in (z_cone, z_beam):
            self.assertTrue(z.get_field("bz_is_frozen"))
            self.assertEqual(int(z.get_field("bz_cryo_frozen_until")), 7000)
            self.assertAlmostEqual(float(z.get_field("bz_base_moveplaybackrate")), 1.0)
            self.assertAlmostEqual(float(z.get_field("moveplaybackrate")), 0.01)

        # Behind & outside-110-cone zombies remain unfrozen
        for z in (z_behind, z_far):
            self.assertFalse(bool(z.get_field("bz_is_frozen")))
            self.assertAlmostEqual(float(z.get_field("moveplaybackrate")), 1.0)

        # Icy stock FX played (Der Riese uses finite tesla_shock_secondary + crisp water/ice spray, NEVER roaring steam)
        fx_handles = [fx for fx, _pos in gsc.played_fx]
        self.assertIn("dr_fx:tesla_shock_secondary", fx_handles)
        self.assertIn("fx_handle:bio/player/fx_footstep_water", fx_handles)
        self.assertNotIn("dr_fx:zombie_mainframe_steam", fx_handles)

        # Structured ASCII telemetry emitted
        cryo_events = [e for e in gsc.emitted_events if e.startswith("BZ_EVENT|ELEM_CRYO_FREEZE|")]
        self.assertEqual(len(cryo_events), 1)
        self.assertIn("radius=110", cryo_events[0])
        self.assertIn("frozen=2", cryo_events[0])
        self.assertTrue(all(32 <= ord(ch) <= 126 for ch in cryo_events[0]))

        # Thaw after 5.0s restores moveplaybackrate cleanly to 1.0
        gsc.sim_time_ms = 7000
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_thaw_zombie", z_cone)
        self.assertFalse(bool(z_cone.get_field("bz_is_frozen")))
        self.assertAlmostEqual(float(z_cone.get_field("moveplaybackrate")), 1.0)

    def test_melee_with_cryo_cannon_equipped_still_shatters_once(self) -> None:
        _, gsc, player = _setup_elem_new_env()
        for weapon in ("bz_cryo_cannon", "bz_cryo_cannon_pap1", "bz_cryo_cannon_pap2"):
            with self.subTest(weapon=weapon):
                player.give_weapon(weapon, make_current=True)
                z = ElemNewFakeEntity("Target", ent_num=10, is_player=False, origin=(50, 0, 0))
                z.set_field("health", 2000)
                z.set_field("damagetaken", 150)
                gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_freeze_zombie", z, player, 5.0, UNDEFINED)
                # Without damageweapon the stock wrapper reports the held gun even on a knife hit.
                for _ in range(2):
                    gsc.call_on(z, BZ_HOOKS_MOD, "bz_global_damage_wrapper", "MOD_MELEE", "none",
                                z.get_field("origin"), player, False)
                self.assertFalse(z.get_field("bz_is_frozen"))
                # The engine already dealt 150. Only the first hit gets the extra 225.
                self.assertEqual([event["damage"] for event in z.damage_events], [225])

    def test_cryo_shatter_applies_2_5x_on_bullet_melee_explosive_and_ignores_self_freeze(self) -> None:
        _, gsc, player = _setup_elem_new_env(map_name="nazi_zombie_factory")
        gsc.sim_time_ms = 3000
        gsc.bullet_trace_fn = lambda s, e: {"fraction": 0.25, "position": GscArray([200.0, 0.0, 60.0])}

        z_bullet = ElemNewFakeEntity("ZBullet", ent_num=10, is_player=False, origin=(200.0, 10.0, 0.0))
        z_melee = ElemNewFakeEntity("ZMelee", ent_num=11, is_player=False, origin=(210.0, -10.0, 0.0))
        z_expl = ElemNewFakeEntity("ZExpl", ent_num=12, is_player=False, origin=(190.0, 15.0, 0.0))
        for z in (z_bullet, z_melee, z_expl):
            z.set_field("health", 1000)
        gsc.ai_enemies.extend([z_bullet, z_melee, z_expl])

        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_cryo_cannon")

        # Self-freeze hit from bz_cryo_cannon MUST NOT shatter or multiply damage
        self_dmg = gsc.call(
            BZ_HOOKS_MOD,
            "bz_actor_damage_dispatch",
            z_bullet,
            player,
            player,
            100,
            0,
            "MOD_PROJECTILE",
            "bz_cryo_cannon",
            UNDEFINED,
            UNDEFINED,
            "torso_upper",
            0,
        )
        self.assertEqual(self_dmg, 100)
        self.assertTrue(z_bullet.get_field("bz_is_frozen"))

        # Burn DOT / unknown MOD does NOT shatter
        burn_dmg = gsc.call(
            BZ_HOOKS_MOD,
            "bz_actor_damage_dispatch",
            z_bullet,
            player,
            player,
            100,
            0,
            "MOD_BURNED",
            "m2_flamethrower_zombie",
            UNDEFINED,
            UNDEFINED,
            "torso_upper",
            0,
        )
        self.assertEqual(burn_dmg, 100)
        self.assertTrue(z_bullet.get_field("bz_is_frozen"))

        # Bullet, melee, and explosive hits each shatter for 2.50x and clear freeze!
        gsc.played_fx.clear()
        b_dmg = gsc.call(
            BZ_HOOKS_MOD,
            "bz_actor_damage_dispatch",
            z_bullet,
            player,
            player,
            100,
            0,
            "MOD_RIFLE_BULLET",
            "stg44",
            UNDEFINED,
            UNDEFINED,
            "torso_upper",
            0,
        )
        m_dmg = gsc.call(
            BZ_HOOKS_MOD,
            "bz_actor_damage_dispatch",
            z_melee,
            player,
            player,
            150,
            0,
            "MOD_MELEE",
            "knife",
            UNDEFINED,
            UNDEFINED,
            "none",
            0,
        )
        e_dmg = gsc.call(
            BZ_HOOKS_MOD,
            "bz_actor_damage_dispatch",
            z_expl,
            player,
            player,
            200,
            0,
            "MOD_GRENADE_SPLASH",
            "stielhandgranate",
            UNDEFINED,
            UNDEFINED,
            "none",
            0,
        )
        self.assertEqual(b_dmg, 250)  # 100 * 2.50
        self.assertEqual(m_dmg, 375)  # 150 * 2.50
        self.assertEqual(e_dmg, 500)  # 200 * 2.50

        for z in (z_bullet, z_melee, z_expl):
            self.assertFalse(bool(z.get_field("bz_is_frozen")))
            # Active Flamethrower burn DOT from the MOD_BURNED check keeps 0.80 until burn ends
            self.assertAlmostEqual(float(z.get_field("moveplaybackrate")), 0.8)
            z.set_field("bz_flame_dot_active", False)
            gsc.call(BZ_HOOKS_MOD, "bz_recompute_zombie_move_rate", z)
            self.assertAlmostEqual(float(z.get_field("moveplaybackrate")), 1.0)

        # Follow-up hit after shatter does NOT get shatter multiplier again
        follow_up = gsc.call(
            BZ_HOOKS_MOD,
            "bz_actor_damage_dispatch",
            z_bullet,
            player,
            player,
            100,
            0,
            "MOD_RIFLE_BULLET",
            "stg44",
            UNDEFINED,
            UNDEFINED,
            "torso_upper",
            0,
        )
        self.assertEqual(follow_up, 100)

        # Shatter burst FX (crisp 0.4s wave + 0.8s ice droplet burst, zero steam) and telemetry emitted
        shatter_fx = [fx for fx, _pos in gsc.played_fx]
        self.assertEqual(shatter_fx.count("dr_fx:powerup_grabbed_wave"), 3)
        self.assertEqual(shatter_fx.count("fx_handle:bio/player/fx_footstep_water"), 3)
        self.assertNotIn("dr_fx:zombie_mainframe_steam", shatter_fx)
        shatter_events = [
            e for e in gsc.emitted_events if e.startswith("BZ_EVENT|ELEM_CRYO_SHATTER|")
        ]
        self.assertEqual(len(shatter_events), 3)
        self.assertIn("mult=2.5", shatter_events[0])
        self.assertTrue(all(32 <= ord(ch) <= 126 for ch in shatter_events[0]))

    def test_cryo_cannon_pap_and_double_pap_expand_cone_radius_from_110_to_150(self) -> None:
        _, gsc, player = _setup_elem_new_env(map_name="nazi_zombie_prototype", pap_enabled=True)
        gsc.sim_time_ms = 4000
        gsc.bullet_trace_fn = lambda s, e: {"fraction": 0.25, "position": GscArray([300.0, 0.0, 0.0])}

        # Zombie torso ~164u from the impact -> outside the base 140u impact burst (and 110u cone),
        # inside the PaP 170u burst (Playtest 3 consistent AoE).
        z_outer = ElemNewFakeEntity("ZOuter", ent_num=30, is_player=False, origin=(300.0, 160.0, 0.0))
        z_outer.set_field("health", 1200)
        gsc.ai_enemies.append(z_outer)

        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_cryo_cannon")
        self.assertFalse(bool(z_outer.get_field("bz_is_frozen")))

        # Single PaP widens the burst to 170 and freezes the outer zombie while dealing real blast damage!
        gsc.call(BZ_PAP_MOD, "bz_pap_apply_single_pap", player, "bz_cryo_cannon")
        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_cryo_cannon")
        self.assertTrue(z_outer.get_field("bz_is_frozen"))
        self.assertAlmostEqual(float(z_outer.get_field("moveplaybackrate")), 0.01)
        self.assertEqual(z_outer.damage_events[0]["damage"], 980)

    def test_cryo_impact_burst_freezes_a_group_next_to_a_wall_hit(self) -> None:
        """Playtest 3: a shot landing beside a crowd froze nobody when no zombie sat in the beam."""
        _, gsc, player = _setup_elem_new_env(map_name="nazi_zombie_factory")
        gsc.sim_time_ms = 2000
        # Aim along +X; the trace stops on a wall at (400, 0, 60) with no zombie in the 110u cone.
        gsc.bullet_trace_fn = lambda s, e: {"fraction": 0.4, "position": GscArray([400.0, 0.0, 60.0])}
        near = []
        for k, (x, y) in enumerate(((380.0, 120.0), (420.0, -120.0), (400.0, 125.0))):
            z = ElemNewFakeEntity(f"ZGroup{k}", ent_num=40 + k, is_player=False, origin=(x, y, 0.0))
            z.set_field("health", 5000)
            z.set_field("moveplaybackrate", 1.0)
            near.append(z)
        far = ElemNewFakeEntity("ZFar", ent_num=49, is_player=False, origin=(400.0, 900.0, 0.0))
        far.set_field("health", 5000)
        far.set_field("moveplaybackrate", 1.0)
        gsc.ai_enemies.extend(near + [far])

        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_cryo_cannon")
        for z in near:
            self.assertTrue(z.get_field("bz_is_frozen"), z.name)
        self.assertFalse(bool(far.get_field("bz_is_frozen")))

        # No water spray between the shooter and the impact (the opaque cloud in front of the camera).
        spray = [pos for fx, pos in gsc.played_fx if fx == "fx_handle:bio/player/fx_footstep_water"]
        for pos in spray:
            self.assertGreater(float(pos[0]), 300.0, pos)

    def test_cryo_cannon_deals_real_blast_damage_and_follow_up_shot_shatters_with_ice_splash(self) -> None:
        _, gsc, player = _setup_elem_new_env(map_name="nazi_zombie_factory", pap_enabled=True)
        gsc.level.set_field("round_number", 16)
        gsc.level.set_field("zombie_health", 2000)
        gsc.sim_time_ms = 5000
        gsc.bullet_trace_fn = lambda s, e: {"fraction": 0.25, "position": GscArray([250.0, 0.0, 60.0])}

        # Target inside cone, plus adjacent zombie outside chain range? No, test shatter splash separately:
        # Place z_main in cone and z_splash 70u away AFTER shot 1 so shot 1 freezes z_main and shot 2 shatters + splashes!
        z_main = ElemNewFakeEntity("ZMain", ent_num=31, is_player=False, origin=(340.0, 0.0, 0.0))
        z_main.set_field("health", 6000)
        z_splash = ElemNewFakeEntity("ZSplash", ent_num=32, is_player=False, origin=(410.0, 0.0, 0.0))
        z_splash.set_field("health", 4000)
        gsc.ai_enemies.append(z_main)

        # Shot 1: deals 63% of 2000 = 1260 real Cryo Blast damage and freezes z_main (tag FX + glass audio)
        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_cryo_cannon")
        self.assertEqual(len(z_main.damage_events), 1)
        self.assertEqual(z_main.damage_events[0]["damage"], 1260)
        self.assertTrue(z_main.get_field("bz_is_frozen"))
        self.assertTrue(any(tag == "J_SpineUpper" for _fx, ent, tag in gsc.played_fx_on_tag if ent is z_main))
        self.assertTrue(any(alias == "bullet_small_glass" for alias, _pos in gsc.played_sounds_at_pos))
        self.assertFalse(bool(z_splash.get_field("bz_is_frozen")))

        # Shot 2 (next frame / 500ms later): z_splash walks within 70u right before shatter ->
        # shot 2 shatters already-frozen z_main for 2.5x (3150 dmg), plays impact_hard_glass,
        # splashes adjacent z_splash (65% of 1260 = 819 dmg + freeze), AND chains frost bolt across!
        gsc.ai_enemies.append(z_splash)
        gsc.sim_time_ms = 5500
        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_cryo_cannon")
        self.assertEqual(len(z_main.damage_events), 2)
        self.assertEqual(z_main.damage_events[1]["damage"], 3150)
        self.assertFalse(bool(z_main.get_field("bz_is_frozen")))
        self.assertGreaterEqual(len(z_splash.damage_events), 1)
        self.assertEqual(z_splash.damage_events[0]["damage"], 819)
        self.assertTrue(z_splash.get_field("bz_is_frozen"))
        self.assertTrue(any(alias == "impact_hard_glass" for alias, _pos in gsc.played_sounds_at_pos))

    def test_cryo_cannon_wunderwaffe_chaining_scales_across_base_pap_and_double_pap(self) -> None:
        _, gsc, player = _setup_elem_new_env(map_name="nazi_zombie_prototype", pap_enabled=True)
        gsc.level.set_field("round_number", 12)
        gsc.level.set_field("zombie_health", 1500)
        gsc.sim_time_ms = 4000

        # Line of 18 zombies spaced 120u apart starting at x=200 (seed hit directly by trace)
        line_zombies: list[ElemNewFakeEntity] = []
        for idx in range(18):
            z = ElemNewFakeEntity(f"ZChain{idx}", ent_num=70 + idx, is_player=False, origin=(200.0 + idx * 120.0, 0.0, 0.0))
            z.set_field("health", 5000)
            z.set_field("moveplaybackrate", 1.0)
            line_zombies.append(z)
        gsc.ai_enemies.extend(line_zombies)
        gsc.bullet_trace_fn = lambda s, e: {
            "fraction": 0.20,
            "position": GscArray([200.0, 0.0, 36.0]),
            "entity": line_zombies[0],
        }

        # 1. Base Cryo Cannon chains to 9 zombies (freezing all 9, leaving #9..#17 untouched)
        chained_base = int(gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_fire_cryo_cannon", player, "bz_cryo_cannon"))
        self.assertEqual(chained_base, 9)
        for idx in range(9):
            self.assertTrue(line_zombies[idx].get_field("bz_is_frozen"), f"Base hop {idx} should be frozen")
            self.assertAlmostEqual(float(line_zombies[idx].get_field("moveplaybackrate")), 0.01)
        for idx in range(9, 18):
            self.assertFalse(bool(line_zombies[idx].get_field("bz_is_frozen")), f"Zombie {idx} beyond base cap 9")

        # 2. Tier 1 PaP Cryo Cannon chains up to 12 zombies (thaw first to test clean freeze count)
        for z in line_zombies:
            gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_thaw_zombie", z)
        gsc.sim_time_ms = 10000
        gsc.call(BZ_PAP_MOD, "bz_pap_apply_single_pap", player, "bz_cryo_cannon")
        chained_pap = int(gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_fire_cryo_cannon", player, "bz_cryo_cannon"))
        self.assertEqual(chained_pap, 12)
        self.assertTrue(line_zombies[11].get_field("bz_is_frozen"))
        self.assertFalse(bool(line_zombies[12].get_field("bz_is_frozen")))

        # 3. Double PaP Cryo Cannon chains up to 16 zombies
        for z in line_zombies:
            gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_thaw_zombie", z)
        gsc.sim_time_ms = 16000
        gsc.call(BZ_PAP_MOD, "bz_pap_apply_double_pap", player, "bz_cryo_cannon")
        chained_dpap = int(gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_fire_cryo_cannon", player, "bz_cryo_cannon"))
        self.assertEqual(chained_dpap, 16)
        self.assertTrue(line_zombies[15].get_field("bz_is_frozen"))
        self.assertFalse(bool(line_zombies[16].get_field("bz_is_frozen")))
        cryo_events = [e for e in gsc.emitted_events if e.startswith("BZ_EVENT|ELEM_CRYO_FREEZE|")]
        self.assertIn("chains=16", cryo_events[-1])
        self.assertIn("max_chain=16", cryo_events[-1])


class TestElemNewCompositionCleanupAndCompliance(unittest.TestCase):
    """Seam 4 & 5: Acid+Cryo move rate composition, Phase 1/2 damage stacking, end_game & WaW 1.7."""

    def test_acid_slow_and_cryo_freeze_never_corrupt_saved_base_move_rate_in_any_order(
        self,
    ) -> None:
        _, gsc, player = _setup_elem_new_env(map_name="nazi_zombie_factory")
        gsc.bullet_trace_fn = lambda s, e: {"fraction": 0.25, "position": GscArray([200.0, 0.0, 0.0])}

        # Order A: Acid slow first -> Cryo freeze -> thaw while Acid still active -> Acid expires
        gsc.sim_time_ms = 1000
        z_a = ElemNewFakeEntity("ZA", ent_num=40, is_player=False, origin=(200.0, 0.0, 0.0))
        z_a.set_field("health", 2000)
        z_a.set_field("moveplaybackrate", 1.0)
        gsc.ai_enemies.append(z_a)

        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_acid_sprayer")
        self.assertAlmostEqual(float(z_a.get_field("bz_base_moveplaybackrate")), 1.0)
        self.assertAlmostEqual(float(z_a.get_field("moveplaybackrate")), 0.60)

        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_cryo_cannon")
        self.assertAlmostEqual(float(z_a.get_field("bz_base_moveplaybackrate")), 1.0)
        self.assertAlmostEqual(float(z_a.get_field("moveplaybackrate")), 0.01)

        # Refresh acid puddle at t=4500 so acid slow outlives cryo freeze (cryo ends at 6000)
        puddles = gsc.level.get_field("bz_acid_puddles")
        gsc.sim_time_ms = 4500
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_tick_acid_puddle", puddles[0])
        self.assertAlmostEqual(float(z_a.get_field("moveplaybackrate")), 0.01)

        # At t=6000 cryo thaws while acid slow is active (until 6500) -> MUST restore 0.60, not 1.0!
        gsc.sim_time_ms = 6000
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_thaw_zombie", z_a)
        self.assertFalse(bool(z_a.get_field("bz_is_frozen")))
        self.assertAlmostEqual(float(z_a.get_field("moveplaybackrate")), 0.60)

        # At t=6600 acid slow expires -> MUST restore original base 1.0
        gsc.sim_time_ms = 6600
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_recompute_zombie_move_rate", z_a)
        self.assertAlmostEqual(float(z_a.get_field("moveplaybackrate")), 1.0)

        # Order B: Cryo first on fast sprinter (base=1.25) -> Acid expires during Cryo -> Thaw restores 1.25
        gsc.ai_enemies.clear()
        gsc.sim_time_ms = 10000
        z_b = ElemNewFakeEntity("ZB", ent_num=41, is_player=False, origin=(200.0, 0.0, 0.0))
        z_b.set_field("health", 2000)
        z_b.set_field("moveplaybackrate", 1.25)
        gsc.ai_enemies.append(z_b)

        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_cryo_cannon")
        self.assertAlmostEqual(float(z_b.get_field("bz_base_moveplaybackrate")), 1.25)
        self.assertAlmostEqual(float(z_b.get_field("moveplaybackrate")), 0.01)

        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_acid_sprayer")
        self.assertAlmostEqual(float(z_b.get_field("bz_base_moveplaybackrate")), 1.25)
        self.assertAlmostEqual(float(z_b.get_field("moveplaybackrate")), 0.01)

        # Acid expires at t=12000 while Cryo still active (until 15000) -> stays 0.01
        gsc.sim_time_ms = 12000
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_recompute_zombie_move_rate", z_b)
        self.assertAlmostEqual(float(z_b.get_field("moveplaybackrate")), 0.01)

        # Cryo thaws at t=15000 -> cleanly restores custom base 1.25!
        gsc.sim_time_ms = 15000
        gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_thaw_zombie", z_b)
        self.assertAlmostEqual(float(z_b.get_field("moveplaybackrate")), 1.25)

    def test_acid_brittle_and_cryo_shatter_compose_with_perks_classes_double_pap_and_mule_kick(
        self,
    ) -> None:
        _, gsc, player = _setup_elem_new_env(
            map_name="nazi_zombie_factory",
            bz_enabled=True,
            elements_enabled=True,
            pap_enabled=True,
            perks_enabled=True,
            classes_enabled=True,
        )
        gsc.sim_time_ms = 5000
        gsc.bullet_trace_fn = lambda s, e: {"fraction": 0.25, "position": GscArray([200.0, 0.0, 0.0])}

        # Grant Mule Kick I + II (4 primary slots) carrying both elemental primaries + 2 stock guns
        gsc.call(BZ_STATE_MOD, "bz_try_buy_perk", player, "mule_kick")
        gsc.call(BZ_STATE_MOD, "bz_try_buy_perk_t2", player, "mule_kick")
        self.assertEqual(gsc.call(BZ_HOOKS_MOD, "bz_get_max_primary_weapons", player), 4)
        player.give_weapon("bz_acid_sprayer")
        player.give_weapon("bz_cryo_cannon")
        player.give_weapon("thompson")
        player.give_weapon("stg44_upgraded", make_current=True)

        # Grant AP II (1.60), Double Tap II (1.25), Titan crouch/prone (2.0), Double PaP (1.75)
        gsc.call(BZ_STATE_MOD, "bz_try_buy_perk", player, "ap")
        gsc.call(BZ_STATE_MOD, "bz_try_buy_perk_t2", player, "ap")
        gsc.call(BZ_STATE_MOD, "bz_try_buy_perk", player, "double_tap")
        gsc.call(BZ_STATE_MOD, "bz_try_buy_perk_t2", player, "double_tap")
        gsc.call(BZ_STATE_MOD, "bz_try_buy_class", player, "titan")
        player.set_field("bz_titan_dmg_mult", 2.0)
        gsc.call(BZ_PAP_MOD, "bz_pap_apply_double_pap", player, "stg44_upgraded")

        # Register a zombie and apply BOTH Acid Brittle (1.25x) and Cryo Freeze (2.50x shatter)
        z = ElemNewFakeEntity("ZBoss", ent_num=50, is_player=False, origin=(200.0, 0.0, 0.0))
        z.set_field("health", 10000)
        gsc.ai_enemies.append(z)

        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_acid_sprayer")
        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_cryo_cannon")

        # Full stack: 100 * 1.60 (AP II) * 1.25 (DT II) * 2.0 (Titan) * 1.75 (Double PaP) * 1.25 (Brittle) * 2.50 (Shatter)
        # = 100 * 2.0 * 2.0 * 1.75 * 1.25 * 2.50 = 2187.5 -> 2187
        composed_dmg = gsc.call(
            BZ_HOOKS_MOD,
            "bz_actor_damage_dispatch",
            z,
            player,
            player,
            100,
            0,
            "MOD_RIFLE_BULLET",
            "stg44_upgraded",
            UNDEFINED,
            UNDEFINED,
            "torso_upper",
            0,
        )
        self.assertEqual(composed_dmg, 2187)

        # Assassin 5.0x headshot + Acid Brittle 1.25x (after shatter cleared freeze) = 100 * 1.6 * 1.25 * 5.0 * 1.75 * 1.25 = 2187.5 -> 2187
        gsc.call(BZ_STATE_MOD, "bz_try_buy_class", player, "assassin")
        assassin_brittle_dmg = gsc.call(
            BZ_HOOKS_MOD,
            "bz_actor_damage_dispatch",
            z,
            player,
            player,
            100,
            0,
            "MOD_HEAD_SHOT",
            "stg44_upgraded",
            UNDEFINED,
            UNDEFINED,
            "head",
            0,
        )
        self.assertEqual(assassin_brittle_dmg, 2187)

    def test_end_game_deletes_all_tracked_puddle_and_fx_entities_with_zero_leaks(self) -> None:
        _, gsc, player = _setup_elem_new_env(map_name="nazi_zombie_factory")
        gsc.bullet_trace_fn = lambda s, e: {"fraction": 0.25, "position": GscArray([200.0, 0.0, 0.0])}

        for _ in range(3):
            gsc.sim_time_ms += 450
            gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_acid_sprayer")

        tracked_before = gsc.level.get_field("bz_elem_new_entities")
        self.assertEqual(tracked_before.size, 6)  # 3 script_origin anchors + 3 SpawnFx entities
        saved_entities = [tracked_before[i] for i in range(tracked_before.size)]

        gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")

        self.assertEqual(gsc.level.get_field("bz_acid_puddles").size, 0)
        self.assertEqual(gsc.level.get_field("bz_elem_new_entities").size, 0)
        for ent in saved_entities:
            self.assertTrue(ent.deleted, f"Leaked entity after end_game: {ent!r}")

    def test_bz_elem_new_gsc_is_strictly_waw17_compliant(self) -> None:
        source = BZ_ELEM_NEW_PATH.read_text(encoding="latin1")
        tokenize(source, filename=str(BZ_ELEM_NEW_PATH))
        code_only = "\n".join(line.split("//", 1)[0] for line in source.splitlines())

        # Zero foreach and zero VectorScale (neither exists in vanilla WaW 1.7)
        self.assertIsNone(re.search(r"\bforeach\b", code_only), "Forbidden foreach in _bz_elem_new.gsc")
        self.assertIsNone(
            re.search(r"\bvectorscale\b", code_only, re.IGNORECASE),
            "Forbidden VectorScale() in _bz_elem_new.gsc (not a WaW 1.7 builtin)",
        )

        # Strictly printable ASCII across the entire script
        non_ascii = [ch for ch in source if ord(ch) > 126 or (ord(ch) < 32 and ch not in "\t\r\n")]
        self.assertEqual(non_ascii, [], f"Non-ASCII characters in _bz_elem_new.gsc: {non_ascii!r}")

        # Zero endon() in any synchronous function; only dedicated child threads may call endon()
        gsc = ElemNewGscRuntime(MOD_ROOT, FakeDvarStore())
        mod = gsc.load_module(BZ_ELEM_NEW_MOD)
        allowed_threaded_funcs = {
            "bz_elem_new_acid_puddle_think",
            "bz_elem_new_cryo_chain_visuals",
            "bz_elem_new_watch_acid_slow_expiry",
            "bz_elem_new_watch_acid_stream",
            "bz_elem_new_watch_cryo_thaw",
            "bz_elem_new_watch_empty_clip",
            "bz_elem_new_note_reload_start",
        }
        for fn_name, fn_def in mod.items():
            if fn_name in allowed_threaded_funcs:
                self.assertTrue(
                    _ast_contains_method_call(fn_def.body, "endon"),
                    f"Child thread {fn_name}() should guard with endon()",
                )
            else:
                self.assertFalse(
                    _ast_contains_method_call(fn_def.body, "endon"),
                    f"Forbidden endon() inside synchronous function {fn_name}()",
                )

    def test_no_forbidden_looping_or_steam_fx_in_elem_new_and_hellhounds_guarded(self) -> None:
        # Static FX audit: zero forbidden looping/blinding FX keys in active _bz_elem_new.gsc code
        source = BZ_ELEM_NEW_PATH.read_text(encoding="latin1")
        code_only = "\n".join(line.split("//", 1)[0] for line in source.splitlines())
        for forbidden in (
            "wire_spark",
            "fx_zombie_wire_spark",
            "fx_elec_wire_spark_burst",
            "fx_zombie_elec_trail_oneshot",
            "zombie_mainframe_steam",
            "mini_nuke",
        ):
            self.assertIsNone(
                re.search(rf'"{re.escape(forbidden)}"', code_only),
                f"Forbidden FX token {forbidden!r} found in active _bz_elem_new.gsc code",
            )

        # Hellhound protection: hidden/spawning dogs skipped by Acid & Cryo; active dogs still affected
        _, gsc, player = _setup_elem_new_env(map_name="nazi_zombie_factory")
        gsc.sim_time_ms = 5000
        gsc.bullet_trace_fn = lambda s, e: {"fraction": 0.25, "position": GscArray([200.0, 0.0, 0.0])}

        dog_spawning = ElemNewFakeEntity("SpawningDog", ent_num=60, is_player=False, origin=(200.0, 0.0, 0.0))
        dog_spawning.set_field("health", 500)
        dog_spawning.set_field("animname", "zombie_dog")
        dog_spawning.set_field("ignoreall", True)

        dog_active = ElemNewFakeEntity("ActiveDog", ent_num=61, is_player=False, origin=(210.0, 0.0, 0.0))
        dog_active.set_field("health", 2000)
        dog_active.set_field("animname", "zombie_dog")
        dog_active.set_field("ignoreall", False)

        gsc.ai_enemies.extend([dog_spawning, dog_active])

        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_acid_sprayer")
        self.assertEqual(dog_spawning.damage_events, [])
        self.assertAlmostEqual(float(dog_spawning.get_field("moveplaybackrate")), 1.0)
        self.assertIs(dog_spawning.get_field("bz_acid_brittle_until"), UNDEFINED)
        self.assertEqual(len(dog_active.damage_events), 1)
        self.assertAlmostEqual(float(dog_active.get_field("moveplaybackrate")), 0.60)

        gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", player, "bz_cryo_cannon")
        self.assertFalse(bool(dog_spawning.get_field("bz_is_frozen")))
        self.assertAlmostEqual(float(dog_spawning.get_field("moveplaybackrate")), 1.0)
        self.assertTrue(bool(dog_active.get_field("bz_is_frozen")))
        self.assertAlmostEqual(float(dog_active.get_field("moveplaybackrate")), 0.55)
        self.assertFalse(bool(dog_active.get_field("ignoreall")))


if __name__ == "__main__":
    unittest.main()
