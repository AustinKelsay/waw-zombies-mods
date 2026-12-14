"""Offline contract suite for P3C-T1 (#113): Scripted Squad Companions tracer bullet.

Executes the real WaW 1.7 `mod/maps/_bz_companions.gsc` (plus the Base Zombies hooks
and Squad Station menu dispatch) through the shared BzGscRuntime harness:
  1. Feature Gate isolation (Classic Mode, bz_companions_enabled=0); open in Zombie Gauntlet.
  2. Hiring through the Squad Station menu response: points charged, non-solid per-map
     stock character model, SetModel/Attach before SetContents(0) + NotSolid().
  3. Squad cap: active players + active Companions <= 4.
  4. Breadcrumb follow and teleport / stranded warp catch-up.
  5. Combat: nearest visible zombie, 4-argument MagicBullet credited to the owner,
     fire interval, range and line-of-sight limits.
  6. Teardown on owner release and end_game.
"""

from __future__ import annotations

from pathlib import Path
from itertools import product
import re
import unittest
from unittest.mock import patch

from tests.gsc_runtime import UNDEFINED, FakeDvarStore, GscArray, GscStruct
from tests.test_bz_hooks_and_build import BZ_HOOKS_MOD
from tests.test_bz_special_weapons import SpecialFakeEntity, SpecialWeaponsGscRuntime

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
BZ_COMPANIONS_MOD = "maps\\_bz_companions"
BZ_COMPANIONS_PATH = MOD_ROOT / "maps" / "_bz_companions.gsc"
BZ_COMPANION_ANIMS_MOD = "maps\\_bz_companion_anims"
BZ_COMPANION_ANIMS_PATH = MOD_ROOT / "maps" / "_bz_companion_anims.gsc"
ARSENAL = "bz_station_arsenal"
HIRE = "buy_companion:hire"
# World model of the Rifle every hired Companion starts with (#115).
RIFLE_MODEL = {
    "nazi_zombie_factory": "weapon_zombie_m1garand",
    "nazi_zombie_sumpf": "weapon_zombie_m1garand",
    "nazi_zombie_prototype": "weapon_m1garand",
    "nazi_zombie_asylum": "weapon_m1garand",
}


def _setup(
    map_name: str = "nazi_zombie_factory",
    *,
    bz_enabled: str = "1",
    companions_enabled: str = "1",
    gauntlet_enabled: str = "0",
    player_count: int = 1,
) -> tuple[FakeDvarStore, SpecialWeaponsGscRuntime, list[SpecialFakeEntity]]:
    dvars = FakeDvarStore()
    dvars.set("gauntlet_enabled", gauntlet_enabled)
    dvars.set("bz_enabled", bz_enabled)
    dvars.set("bz_perks_enabled", "0")
    dvars.set("bz_classes_enabled", "0")
    dvars.set("bz_pap_enabled", "0")
    dvars.set("bz_elements_enabled", "0")
    dvars.set("bz_companions_enabled", companions_enabled)

    gsc = SpecialWeaponsGscRuntime(MOD_ROOT, dvars)
    gsc.level.set_field("script", map_name)
    gsc.level.set_field("round_number", 1)
    players = []
    for i in range(player_count):
        p = SpecialFakeEntity(f"Player{i + 1}", ent_num=i, is_player=True)
        p.set_field("score", 50000)
        p.set_pos(100.0 * i, 0.0, 0.0)
        p.set_angles(0.0, 0.0, 0.0)
        gsc.players.append(p)
        players.append(p)

    gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
    # The level script's bz_late_compiled_init() (#123) registers the companion animtree file.
    if dvars.get("bz_enabled") == "1" or dvars.get("gauntlet_enabled") == "1":
        gsc.call(BZ_COMPANION_ANIMS_MOD, "bz_companion_anims_init")
    gsc.call(BZ_HOOKS_MOD, "bz_init")
    return dvars, gsc, players


def _hire(gsc: SpecialWeaponsGscRuntime, player: SpecialFakeEntity) -> list[str]:
    before = len(gsc.emitted_events)
    gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", player, ARSENAL, HIRE)
    return gsc.emitted_events[before:]


def _companions(gsc: SpecialWeaponsGscRuntime) -> list:
    comps = gsc.level.get_field("bz_companions")
    return [comps[i] for i in range(comps.size)]


def _script_models(gsc: SpecialWeaponsGscRuntime) -> list:
    # Station kiosks are script_models too; Companions are the stock character bodies.
    return [
        e
        for e in gsc.spawned_entities
        if e.classname == "script_model" and not e.deleted and str(e.get_field("model")).startswith("char_")
    ]


def _purchase_status(events: list[str]) -> str:
    for ev in events:
        if "STATION_PURCHASE" in ev and "category=companion" in ev:
            return ev.split("status=", 1)[1].split(";", 1)[0]
    return ""


def _zombie(name: str, x: float, y: float, z: float = 0.0, health: int = 500) -> SpecialFakeEntity:
    zomb = SpecialFakeEntity(name, ent_num=50, is_player=False)
    zomb.set_pos(x, y, z)
    zomb.set_field("health", health)
    return zomb


class TestCompanionGateAndHiring(unittest.TestCase):
    def test_gate_closed_refuses_hire_with_zero_side_effects(self) -> None:
        cases = (
            {"bz_enabled": "0", "companions_enabled": "1", "gauntlet_enabled": "0"},  # Classic Mode
            {"bz_enabled": "1", "companions_enabled": "0", "gauntlet_enabled": "0"},  # gate off
        )
        for case in cases:
            with self.subTest(**case):
                _, gsc, (player,) = _setup(**case)
                events = _hire(gsc, player)
                self.assertEqual(_script_models(gsc), [])
                self.assertEqual(player.get_field("score"), 50000)
                self.assertFalse(any("COMPANION_" in ev for ev in gsc.emitted_events))
                if case["bz_enabled"] == "1":
                    self.assertEqual(_purchase_status(events), "gate_disabled")

    def test_gauntlet_opens_the_gate_whatever_the_dvars_say(self) -> None:
        for bz, companions in product(("0", "1"), repeat=2):
            with self.subTest(bz_enabled=bz, companions_enabled=companions):
                dvars, gsc, (player,) = _setup(bz_enabled=bz, companions_enabled=companions, gauntlet_enabled="1")
                self.assertEqual(_purchase_status(_hire(gsc, player)), "ok")
                self.assertEqual(player.get_field("score"), 45000)
                self.assertEqual(player.client_dvars.get("ui_bz_companions_enabled"), "1")
                self.assertEqual(dvars.get("bz_companions_enabled"), "1")

    def test_station_ui_mirrors_host_gate_per_client_for_coop_guests(self) -> None:
        for enabled, expected in (("1", "1"), ("0", "0")):
            with self.subTest(companions_enabled=enabled):
                _, gsc, (player,) = _setup(companions_enabled=enabled)
                _hire(gsc, player)
                self.assertEqual(player.client_dvars.get("ui_bz_companions_enabled"), expected)

    def test_hire_via_arsenal_charges_points_and_spawns_non_solid_stock_model(self) -> None:
        _, gsc, (player,) = _setup("nazi_zombie_factory")
        events = _hire(gsc, player)

        self.assertEqual(_purchase_status(events), "ok")
        self.assertEqual(player.get_field("score"), 45000)
        (comp,) = _companions(gsc)
        self.assertEqual(_script_models(gsc), [comp])
        # Solo player is character 0, so the first Companion is the next Ultimis hero.
        self.assertEqual(comp.get_field("model"), "char_rus_guard_chernova_zomb")
        self.assertEqual(comp.contents, 0)
        self.assertTrue(comp.not_solid)
        log = comp.method_log
        self.assertLess(log.index("setmodel"), log.index("setcontents"))
        self.assertTrue(any(ev.startswith("BZ_EVENT|COMPANION_SPAWN|") and "character=Nikolai" in ev for ev in events))
        self.assertIn("Squad 2/4", player.client_dvars["ui_bz_companion_status"])
        self.assertIn("Hired Nikolai", gsc.dvars.get("ui_bz_feedback") or player.client_dvars.get("ui_bz_feedback", ""))

    def test_insufficient_points_refused_without_spawning(self) -> None:
        _, gsc, (player,) = _setup()
        player.set_field("score", 1999)
        events = _hire(gsc, player)
        self.assertEqual(_purchase_status(events), "insufficient_points")
        self.assertEqual(player.get_field("score"), 1999)
        self.assertEqual(_script_models(gsc), [])

    def test_per_map_character_models_attach_parts_before_clearing_contents(self) -> None:
        expected = {
            "nazi_zombie_factory": [
                ("char_rus_guard_chernova_zomb", []),
                ("char_jap_impinf_officer_body_zomb", ["char_jap_impinf_officer_head", "char_jap_impinf_officer_hat_zomb"]),
                ("char_ger_ansel_body_zomb", ["char_ger_ansel_head_zomb", "char_ger_waffen_officercap1_zomb"]),
            ],
            "nazi_zombie_sumpf": [
                ("char_rus_guard_chernova_zomb", []),
                ("char_jap_impinf_officer_body_zomb", ["char_jap_impinf_officer_head", "char_jap_impinf_officer_hat_zomb"]),
                ("char_ger_ansel_body_zomb", ["char_ger_ansel_head_zomb", "char_ger_waffen_officercap1_zomb"]),
            ],
            "nazi_zombie_prototype": [
                ("char_usa_marine_player_body2_1", ["char_usa_marine_head2_2", "char_usa_raider_helm2"]),
                ("char_usa_marine_player_body1_1", ["char_usa_marine_head3_3", "char_usa_raider_helm2"]),
                ("char_usa_marine_player_body2_1", ["char_usa_marine_head4_4", "char_usa_raider_helm1"]),
            ],
            "nazi_zombie_asylum": [
                ("char_usa_marine_player_body2_1", ["char_usa_marine_head2_2", "char_usa_raider_helm2"]),
                ("char_usa_marine_player_body1_1", ["char_usa_marine_head3_3", "char_usa_raider_helm2"]),
                ("char_usa_marine_player_body2_1", ["char_usa_marine_head4_4", "char_usa_raider_helm1"]),
            ],
        }
        for map_name, models in expected.items():
            with self.subTest(map=map_name):
                _, gsc, (player,) = _setup(map_name)
                for _ in range(3):
                    _hire(gsc, player)
                comps = _companions(gsc)
                self.assertEqual(len(comps), 3)
                for comp, (body, parts) in zip(comps, models):
                    self.assertEqual(comp.get_field("model"), body)
                    # Character parts, the Sheet 10 pack on the upper spine, then the hired Rifle's world model
                    # in the right hand (#114, #115). Marines leave their webbing gear off for the pack.
                    attachments = comp.__dict__.get("attachments", [])
                    slot = comps.index(comp)
                    rig = ("bz_companion_rig", "bz_companion_rig_cell", "bz_companion_rig_reel")[slot]
                    self.assertEqual([a[0] for a in attachments], parts + [rig, RIFLE_MODEL[map_name]])
                    self.assertEqual(attachments[-2][1], "j_spine4")
                    self.assertEqual(attachments[-1][1], "tag_weapon_right")
                    if parts:
                        last_attach = max(i for i, m in enumerate(comp.method_log) if m == "attach")
                        self.assertLess(last_attach, comp.method_log.index("setcontents"))
                    self.assertEqual(comp.contents, 0)
                    self.assertTrue(comp.not_solid)


class TestCompanionAnimation(unittest.TestCase):
    """#114: player poses and independent Companion gestures in the mod.ff bz_companion animtree."""

    def _comp(self):
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        return gsc, player, comp

    def _tick(self, gsc, comp, follow_result, now_ms):
        return gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_anim", comp, follow_result, now_ms)

    def test_spawns_with_animtree_and_idle_pose(self) -> None:
        gsc, _player, comp = self._comp()
        self.assertIn("useanimtree", comp.method_log)
        self.assertLess(comp.method_log.index("setmodel"), comp.method_log.index("useanimtree"))
        self.assertEqual(comp.anim_log, ["%bz_companion_legs", "%pb_stand_alert"])
        self.assertEqual(comp.get_field("bz_anim_state"), "idle")
        self.assertTrue(any("COMPANION_ANIM" in ev and "state=idle" in ev for ev in gsc.emitted_events))

    def test_idle_squad_scans_alternate_sides_without_restarting_the_pose(self) -> None:
        _, gsc, (player,) = _setup()
        for _ in range(3):
            _hire(gsc, player)
        squad = _companions(gsc)
        self.assertEqual([comp.anim_calls[-1][3] for comp in squad], [0.92, 1.05, 0.84])
        for slot, (comp, cue) in enumerate(zip(squad, ("radio", "cells", "reel"))):
            comp.set_angles(0, 20)
            start = 2400 + slot * 550
            period = 6300 + slot * 850
            first = "right" if slot == 1 else "left"
            second = "left" if slot == 1 else "right"
            home = comp.get_pos()
            for now in (0, start - 100, start, start + 300, start + 1600, start + 3200, start + period,
                        start + period + 750):
                self.assertEqual(self._tick(gsc, comp, "hold", now), "idle")
                self.assertAlmostEqual(comp.get_field("angles")[1], 20)
                self.assertEqual(comp.get_pos(), home)
            clips = [anim for anim in comp.anim_log if anim.startswith("%bz_watch_")]
            self.assertEqual(clips, [f"%bz_watch_{cue}_{first}", f"%bz_watch_{cue}_{second}"])
            self.assertEqual(comp.anim_log.count("%pb_stand_alert"), 1)
            comp.set_angles(0, 115)
            self._tick(gsc, comp, "hold", 15000)
            self.assertAlmostEqual(comp.get_field("angles")[1], 115)
            self.assertIs(comp.get_field("bz_look_kind"), UNDEFINED)
            self._tick(gsc, comp, "move", 15100)
            self.assertIs(comp.get_field("bz_watch_start"), UNDEFINED)

    def test_target_acquisition_interrupts_an_active_additive_look(self) -> None:
        gsc, _, comp = self._comp()
        for now in (0, 2400, 2770):
            self._tick(gsc, comp, "hold", now)
        self.assertEqual(comp.anim_log.count("%bz_watch_radio_left"), 1)
        comp.set_field("bz_target", _zombie("Walker", 50, 0))
        self._tick(gsc, comp, "hold", 2800)
        self.assertIs(comp.get_field("bz_look_kind"), UNDEFINED)
        self.assertIn("clearanim", comp.method_log)
        comp.set_field("bz_target", UNDEFINED)
        self._tick(gsc, comp, "hold", 2900)
        self.assertEqual(comp.anim_log.count("%bz_watch_radio_left"), 1)

    def test_owner_straight_ahead_gets_a_nod_without_a_sideways_turn(self) -> None:
        gsc, owner, comp = self._comp()
        comp.set_pos(0, 0, 0)
        comp.set_angles(0, 0)
        owner.set_pos(80, 0, 0)
        self._tick(gsc, comp, "hold", 0)
        owner.set_field("bz_order_at", 100)
        for now in (100, 200, 800, 1500):
            self._tick(gsc, comp, "hold", now)
        self.assertEqual([a for a in comp.anim_log if a.startswith("%bz_watch_")], ["%bz_watch_nod"])
        self.assertIs(comp.get_field("bz_look_kind"), UNDEFINED)
        self.assertEqual(comp.get_field("angles")[1], 0)

    def test_idle_order_acknowledgement_faces_the_owner_then_releases(self) -> None:
        gsc, player, comp = self._comp()
        comp.set_pos(0, 0, 0)
        comp.set_angles(0, 0)
        player.set_pos(0, -80, 0)
        self._tick(gsc, comp, "hold", 500)
        gsc.sim_time_ms = 1000
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_set_order", player, "spare_crawlers", "use")
        self._tick(gsc, comp, "hold", 1000)
        self._tick(gsc, comp, "hold", 1700)
        self.assertAlmostEqual(comp.get_field("bz_glance_yaw"), -30)
        self.assertEqual(comp.anim_log.count("%bz_watch_turn_right"), 1)
        self.assertEqual(comp.anim_log.count("%bz_watch_nod"), 1)
        self._tick(gsc, comp, "hold", 2400)
        self.assertAlmostEqual(comp.get_field("angles")[1], 0)
        self.assertEqual(comp.anim_log.count("%pb_stand_alert"), 1)
        player.set_pos(0, 500, 0)
        player.set_field("bz_order_at", 2500)
        self._tick(gsc, comp, "hold", 3200)
        self.assertAlmostEqual(comp.get_field("angles")[1], 0)

    def test_crossing_the_hearing_radius_neither_snaps_nor_replays_an_order(self) -> None:
        gsc, player, comp = self._comp()
        comp.set_pos(0, 0, 0)
        comp.set_angles(0, 0)
        player.set_pos(0, 239, 0)
        self._tick(gsc, comp, "hold", 0)
        player.set_field("bz_order_at", 100)
        for now, distance in ((100, 239), (800, 239), (1150, 241), (1500, 241)):
            player.set_pos(0, distance, 0)
            self._tick(gsc, comp, "hold", now)
            self.assertAlmostEqual(comp.get_field("angles")[1], 0, msg=f"tick {now}")
            self.assertEqual(comp.get_field("bz_look_kind") is UNDEFINED, now == 1500)
        self.assertEqual(comp.anim_log.count("%bz_watch_nod"), 1)
        # Stepping into earshot halfway through a distant call cannot start at the apex.
        player.set_field("bz_order_at", 1600)
        self._tick(gsc, comp, "hold", 1600)
        player.set_pos(0, 239, 0)
        self._tick(gsc, comp, "hold", 2300)
        self.assertAlmostEqual(comp.get_field("angles")[1], 0)
        self.assertEqual(comp.anim_log.count("%bz_watch_nod"), 1)

    def test_heading_wrap_preserves_scan_and_staging_cancels_it(self) -> None:
        gsc, _, comp = self._comp()
        comp.set_angles(0, 359)
        self._tick(gsc, comp, "hold", 0)
        self._tick(gsc, comp, "hold", 2400)
        comp.set_angles(0, -1)
        self._tick(gsc, comp, "hold", 4000)
        self.assertEqual(comp.get_field("bz_look_kind"), "scan")
        self.assertEqual(comp.get_field("angles")[1], -1)
        self._tick(gsc, comp, "staged", 6000)
        self.assertIs(comp.get_field("bz_watch_start"), UNDEFINED)

    def test_idle_notices_nearby_owner_movement_and_fall_without_replaying_pose(self) -> None:
        gsc, player, comp = self._comp()
        comp.set_pos(0, 0, 0)
        comp.set_angles(0, 0)
        player.set_pos(0, -50, 0)
        self._tick(gsc, comp, "hold", 0)
        self._tick(gsc, comp, "hold", 100)
        player.set_pos(0, -110, 0)
        self._tick(gsc, comp, "hold", 200)
        self._tick(gsc, comp, "hold", 1100)
        self.assertAlmostEqual(comp.get_field("bz_glance_yaw"), -20)
        self._tick(gsc, comp, "hold", 2000)
        self.assertAlmostEqual(comp.get_field("angles")[1], 0)
        player.set_field("is_in_laststand", True)
        self._tick(gsc, comp, "hold", 6000)
        self._tick(gsc, comp, "hold", 6900)
        self.assertAlmostEqual(comp.get_field("bz_glance_yaw"), -35)
        self.assertEqual(comp.anim_log.count("%pb_stand_alert"), 1)
        self.assertIn("%bz_watch_fall", comp.anim_log)
        self._tick(gsc, comp, "move", 7000)
        self.assertIs(comp.get_field("bz_watch_start"), UNDEFINED)

    def test_owner_notice_ignores_distant_movement_and_tracking_takes_priority(self) -> None:
        gsc, player, comp = self._comp()
        comp.set_pos(0, 0, 0)
        player.set_pos(0, 300, 0)
        self._tick(gsc, comp, "hold", 0)
        self._tick(gsc, comp, "hold", 100)
        player.set_pos(0, 400, 0)
        self._tick(gsc, comp, "hold", 200)
        self.assertIs(comp.get_field("bz_notice_at"), UNDEFINED)
        player.set_pos(0, 100, 0)
        self._tick(gsc, comp, "hold", 300)
        comp.set_field("bz_target", _zombie("Walker", 50, 0))
        comp.set_angles(0, 90)
        self._tick(gsc, comp, "hold", 1000)
        self.assertEqual(comp.get_field("angles")[1], 90)
        self.assertIs(comp.get_field("bz_watch_start"), UNDEFINED)

    def test_slot_notices_stagger_and_a_fall_interrupts_the_cooldown(self) -> None:
        _, gsc, (player,) = _setup()
        for _ in range(3):
            _hire(gsc, player)
        squad = _companions(gsc)
        player.set_pos(0, 50, 0)
        for comp in squad:
            comp.set_pos(0, 0, 0)
            comp.set_angles(0, 0)
            self._tick(gsc, comp, "hold", 0)
            self._tick(gsc, comp, "hold", 50)
        player.set_pos(0, 103, 0)
        for slot, comp in enumerate(squad):
            self._tick(gsc, comp, "hold", 100)
            start = 100 + slot * 150
            self.assertEqual(comp.get_field("bz_notice_at"), start)
            self._tick(gsc, comp, "hold", start)
            self._tick(gsc, comp, "hold", start + 900)
            self.assertEqual(comp.anim_log.count("%bz_watch_turn_left"), 1)
            self.assertAlmostEqual(comp.get_field("bz_glance_yaw"), 20 + slot * 5)
            self._tick(gsc, comp, "hold", start + 1800)
        player.set_pos(0, 170, 0)
        for comp in squad:
            self._tick(gsc, comp, "hold", 2250)
            self.assertIs(comp.get_field("bz_notice_at"), UNDEFINED)
        player.set_field("revivetrigger", True)
        for slot, comp in enumerate(squad):
            self._tick(gsc, comp, "hold", 2300)
            self._tick(gsc, comp, "hold", 2300 + slot * 150)
            self._tick(gsc, comp, "hold", 3200 + slot * 150)
            self.assertEqual(comp.anim_log.count("%bz_watch_fall"), 1)
            self.assertAlmostEqual(comp.get_field("bz_glance_yaw"), 35)

    def test_idle_soldier_notices_an_owner_downed_during_an_order(self) -> None:
        for flag in ("revivetrigger", "is_in_laststand", "in_last_stand"):
            with self.subTest(flag=flag):
                gsc, owner, comp = self._comp()
                comp.set_pos(0, 0, 0)
                comp.set_angles(0, 0)
                owner.set_pos(0, 90, 0)
                self._tick(gsc, comp, "hold", 0)
                owner.set_field("bz_order_at", 100)
                self._tick(gsc, comp, "hold", 100)
                owner.set_field(flag, True)
                self._tick(gsc, comp, "hold", 800)
                self.assertAlmostEqual(comp.get_field("bz_glance_yaw"), 30)
                self._tick(gsc, comp, "hold", 1500)
                self._tick(gsc, comp, "hold", 2400)
                self.assertAlmostEqual(comp.get_field("bz_glance_yaw"), 35)
                self._tick(gsc, comp, "hold", 3300)
                self._tick(gsc, comp, "hold", 3400)
                self.assertIs(comp.get_field("bz_notice_at"), UNDEFINED)
                owner.set_field(flag, UNDEFINED)
                self._tick(gsc, comp, "hold", 3500)
                self.assertFalse(comp.get_field("bz_notice_down"))
                # Going down again is a fresh signal, even inside the normal cooldown.
                owner.set_field(flag, True)
                self._tick(gsc, comp, "hold", 3600)
                self.assertEqual(comp.get_field("bz_notice_at"), 3600)

    def test_glances_follow_near_axis_across_north_and_yield_to_orders(self) -> None:
        gsc, player, comp = self._comp()
        comp.set_pos(0, 0, 0)
        comp.set_angles(0, 355)
        player.set_pos(50, 0, 0)
        for now in (0, 50):
            self._tick(gsc, comp, "hold", now)
        player.set_pos(190, 0, 0)
        self._tick(gsc, comp, "hold", 100)
        self._tick(gsc, comp, "hold", 1000)
        self.assertAlmostEqual(comp.get_field("angles")[1], 355)
        self.assertAlmostEqual(comp.get_field("bz_glance_yaw"), 5)
        player.set_field("bz_order_at", 1000)
        player.set_pos(0, -140, 0)
        self._tick(gsc, comp, "hold", 1000)
        self.assertAlmostEqual(comp.get_field("angles")[1], 355)
        self._tick(gsc, comp, "hold", 1700)
        self.assertAlmostEqual(comp.get_field("bz_glance_yaw"), -30)
        self.assertIn("%bz_watch_nod", comp.anim_log)
        self._tick(gsc, comp, "hold", 2400)
        self.assertAlmostEqual(comp.get_field("angles")[1], 355)
        self.assertIs(comp.get_field("bz_notice_at"), UNDEFINED)

    def test_no_idle_scan_while_tracking(self) -> None:
        gsc, _, comp = self._comp()
        comp.set_angles(0, 80)
        comp.set_field("bz_target", _zombie("Walker", 50, 0))
        self._tick(gsc, comp, "hold", 100)
        self._tick(gsc, comp, "hold", 4100)
        self.assertEqual(comp.get_field("angles")[1], 80)
        self.assertIs(comp.get_field("bz_watch_start"), UNDEFINED)

    def test_state_transitions_idle_run_fire_aim_idle(self) -> None:
        gsc, _player, comp = self._comp()
        self.assertEqual(self._tick(gsc, comp, "move", 1000), "run")
        self.assertEqual(self._tick(gsc, comp, "move", 1100), "run")  # no re-blend while unchanged
        comp.set_field("bz_fire_anim_until", 1800)
        comp.set_field("bz_aim_until", 3200)
        comp.set_field("bz_fire_restart", True)
        self.assertEqual(self._tick(gsc, comp, "hold", 1200), "fire")
        self.assertEqual(self._tick(gsc, comp, "hold", 1900), "aim")
        self.assertEqual(self._tick(gsc, comp, "warp", 3300), "idle")
        self.assertEqual(
            comp.anim_log,
            [
                "%bz_companion_legs",
                "%pb_stand_alert",
                "%pb_combatrun_forward_loop_rifles",
                "%pb_stand_ads",
                "%bz_companion_torso",
                "%pt_stand_shoot_ads",
                "%pb_stand_alert",
            ],
        )

    def test_each_shot_replays_the_fire_pose_and_running_wins_over_firing(self) -> None:
        gsc, player, comp = self._comp()
        comp.set_pos(0.0, 0.0, 0.0)
        gsc.ai_enemies.append(_zombie("Z", 200.0, 0.0))
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, 700)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, 1000)
        self.assertEqual(self._tick(gsc, comp, "hold", 1000), "fire")
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, 1900)
        self.assertEqual(self._tick(gsc, comp, "hold", 1900), "fire")
        self.assertEqual(comp.anim_log.count("%pt_stand_shoot_ads"), 2)  # second shot restarts the torso shot
        self.assertEqual(comp.method_log.count("setanimknobrestart"), 2)  # knob restart, not a blend
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, 2800)
        self.assertEqual(self._tick(gsc, comp, "move", 2800), "run")
        # A shot taken while following layers the torso shot over the run loop.
        self.assertEqual(comp.anim_log[-3:], ["%pb_combatrun_forward_loop_rifles", "%bz_companion_torso", "%pt_stand_shoot_ads"])
        self.assertEqual(comp.method_log.count("setanimknobrestart"), 3)

    def test_stride_switches_are_body_relative_and_leave_the_torso_running(self) -> None:
        gsc, _, comp = self._comp()
        comp.set_pos(0, 0, 0)
        comp.set_angles(0, 90)
        comp.set_field("bz_last_shot_ms", 1000)
        comp.set_field("bz_reload_until", 4000)
        for index, (dest, clip, rate) in enumerate((
            ((-20, 0, 0), "left_loop", 184),
            ((20, 0, 0), "right_loop", 188),
            ((0, -20, 0), "back_loop", 184),
            ((0, 20, 0), "forward_loop_rifles", 181),
        )):
            gsc.call(BZ_COMPANIONS_MOD, "bz_companions_stride", comp, GscArray(list(dest)), 200)
            self.assertEqual(self._tick(gsc, comp, "move", 1200 + index * 100), "run")
            expected = "pb_combatrun_" + clip
            self.assertEqual(comp.get_field("bz_leg_name"), expected)
            self.assertTrue(any("state=run;anim=" + expected in event for event in gsc.emitted_events))
            calls = [args for args in comp.anim_calls if str(args[0]) == "%" + expected]
            self.assertEqual(len(calls), 1)
            self.assertAlmostEqual(calls[0][2], 0.10)
            self.assertAlmostEqual(calls[0][3], 200 / rate)
        self.assertEqual(comp.anim_log.count("%pt_reload_stand_rifle"), 1)
        self._tick(gsc, comp, "hold", 5000)
        self.assertEqual(comp.anim_calls[-1][2], 0.30)

    def test_near_diagonal_motion_stays_on_previous_axis_until_clear(self) -> None:
        gsc, _, comp = self._comp()
        comp.set_pos(0, 0, 0)
        comp.set_angles(0, 0)
        for y, expected in ((8, "run"), (11, "run"), (14, "run_left"), (9, "run_left"), (7, "run")):
            gsc.call(BZ_COMPANIONS_MOD, "bz_companions_stride", comp, GscArray([10, y, 0]), 200)
            self.assertEqual(comp.get_field("bz_stride"), expected)
        comp.set_angles(0, 350)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_turn_follow", comp, GscArray([10, 0, 0]), 0.1)
        self.assertAlmostEqual(comp.get_field("angles")[1], 0)

    def test_run_stride_changes_with_catchup_without_restarting_the_torso(self) -> None:
        gsc, player, comp = self._comp()
        comp.set_pos(0, 0, 0)
        for x in range(40, 481, 40):
            player.set_pos(x, 0, 0)
            gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sample_owner", player)
        comp.set_field("bz_last_shot_ms", 1000)
        comp.set_field("bz_reload_until", 4000)
        for now in range(1200, 2800, 100):
            follow = gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_follow", comp, 0.1)
            self._tick(gsc, comp, follow, now)
        rates = [args[3] for args in comp.anim_calls if str(args[0]) == "%pb_combatrun_forward_loop_rifles"]
        self.assertEqual(len(rates), 2, rates)
        self.assertAlmostEqual(rates[0] / rates[1], 1.45, places=2)
        self.assertEqual(comp.anim_log.count("%pt_reload_stand_rifle"), 1)

    def test_reload_reaches_the_end_of_the_clip_before_the_next_shot(self) -> None:
        for until, seconds_left in ((2200, 1.0), (4200, 3.0)):
            gsc, _, comp = self._comp()
            comp.set_field("bz_last_shot_ms", 1000)
            comp.set_field("bz_reload_until", until)
            self.assertEqual(self._tick(gsc, comp, "hold", 1200), "reload")
            self.assertAlmostEqual(3.0 / comp.anim_calls[-1][3], seconds_left)
            self.assertEqual(self._tick(gsc, comp, "hold", until), "idle")

    def test_faces_movement_direction_then_target(self) -> None:
        gsc, player, comp = self._comp()
        comp.set_pos(0.0, 0.0, 0.0)
        for x in (40.0, 80.0, 120.0, 160.0, 200.0):
            player.set_pos(x, 0.0, 0.0)
            gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sample_owner", player)
            gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_follow", comp, 0.1)
        self.assertAlmostEqual(float(comp.get_field("angles")[1]) % 360.0, 0.0, delta=1.0)  # walking +x
        gsc.ai_enemies.append(_zombie("Side", float(comp.get_pos()[0]), 300.0))
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, 9000)
        self.assertAlmostEqual(float(comp.get_field("angles")[1]) % 360.0, 90.0, delta=1.0)  # turned to target


class TestCompanionSquadCap(unittest.TestCase):
    def test_solo_fields_three_companions_and_refuses_fourth_without_charging(self) -> None:
        _, gsc, (player,) = _setup()
        statuses = [_purchase_status(_hire(gsc, player)) for _ in range(4)]
        self.assertEqual(statuses, ["ok", "ok", "ok", "squad_full"])
        self.assertEqual(len(_companions(gsc)), 3)
        self.assertEqual(player.get_field("score"), 50000 - 3 * 5000)
        self.assertIn("Squad full", player.client_dvars["ui_bz_companion_status"])

    def test_cap_counts_every_human_player(self) -> None:
        for player_count, allowed in ((2, 2), (3, 1), (4, 0)):
            with self.subTest(players=player_count):
                _, gsc, players = _setup(player_count=player_count)
                statuses = [_purchase_status(_hire(gsc, players[0])) for _ in range(allowed + 1)]
                self.assertEqual(statuses, ["ok"] * allowed + ["squad_full"])
                self.assertEqual(len(_companions(gsc)), allowed)


class TestCompanionFollow(unittest.TestCase):
    def _walk(self, gsc, player, comp, xs: list[float]) -> list[str]:
        results = []
        for x in xs:
            player.set_pos(x, 0.0, 0.0)
            gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sample_owner", player)
            results.append(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_follow", comp, 0.1))
        return results

    def test_follows_owner_breadcrumb_trail_and_holds_spacing_behind(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)

        # Owner walks +x in 40u steps; the Companion trails along recorded crumbs.
        self._walk(gsc, player, comp, [40.0 * i for i in range(1, 16)])
        self.assertGreater(len(comp.move_calls), 0)
        for _ in range(40):
            gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_follow", comp, 0.1)
        cx, cy, _ = comp.get_pos()
        # Settles two crumbs (80u) behind the owner on the owner's own path.
        self.assertAlmostEqual(cx, 600.0 - 80.0, delta=1.0)
        self.assertAlmostEqual(cy, 0.0, delta=1.0)
        self.assertEqual(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_follow", comp, 0.1), "hold")

    def test_move_step_is_speed_limited(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        comp.set_pos(0.0, 0.0, 0.0)
        self._walk(gsc, player, comp, [40.0 * i for i in range(1, 6)])
        prev = (0.0, 0.0, 0.0)
        for dest, _dur in comp.move_calls:
            step = sum((a - b) ** 2 for a, b in zip(dest, prev)) ** 0.5
            self.assertLessEqual(step, 29.0 + 1e-6)  # catch-up speed 290 u/s * 0.1 s
            prev = dest

    def test_follow_moves_along_crumbs_while_aiming_across_the_path(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        comp.set_pos(0, 0, 0)
        comp.set_field("bz_target", _zombie("Walker", 0, 400))
        comp.set_field("bz_aim_until", gsc.sim_time_ms + 2000)
        results = self._walk(gsc, player, comp, [40, 80, 120, 160])
        self.assertEqual(results[-1], "move")
        self.assertGreater(comp.get_pos()[0], 0)
        self.assertGreater(comp.get_field("angles")[1], 90)
        self.assertEqual(comp.get_field("bz_stride"), "run_right")
        initial = comp.get_field("angles")[1]
        gsc.sim_time_ms += 3000
        self.assertEqual(self._walk(gsc, player, comp, [200])[-1], "move")
        self.assertAlmostEqual(comp.get_field("angles")[1], initial - 36)
        self._walk(gsc, player, comp, [240, 280])
        self.assertEqual(comp.get_field("bz_stride"), "run")
        self.assertEqual(comp.get_field("angles")[1], 0)

    def test_owner_teleport_warps_companion_behind_owner(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        player.set_pos(2000.0, 500.0, 0.0)
        before = len(gsc.emitted_events)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sample_owner", player)
        self.assertEqual(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_follow", comp, 0.1), "warp")
        cx, cy, _ = comp.get_pos()
        self.assertLess(((cx - 2000.0) ** 2 + (cy - 500.0) ** 2) ** 0.5, 120.0)
        self.assertTrue(any("COMPANION_WARP" in ev and "reason=teleport" in ev for ev in gsc.emitted_events[before:]))

    def test_short_portal_hop_counts_as_teleport_so_companion_never_waits_behind(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sample_owner", player)
        player.set_pos(250.0, 0.0, 0.0)  # Portal Grenade hop shorter than the strand distance
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sample_owner", player)
        self.assertEqual(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_follow", comp, 0.1), "warp")

    def test_successful_portal_warp_of_any_distance_counts_as_teleport(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sample_owner", player)
        self.assertFalse(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_consume_portal_hop", player))  # no lock yet
        # Point-blank throw guard (750ms lock) is not a warp.
        player.set_field("bz_portal_warp_lock_until", gsc.sim_time_ms + 750)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sample_owner", player)
        self.assertEqual(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_follow", comp, 0.1), "hold")
        # Successful portal warp (1500ms lock) of only 60u.
        player.set_pos(60.0, 0.0, 0.0)
        player.set_field("bz_portal_warp_lock_until", gsc.sim_time_ms + 1500)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sample_owner", player)
        self.assertEqual(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_follow", comp, 0.1), "warp")
        # Consumed once: the next tick does not warp again.
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sample_owner", player)
        self.assertNotEqual(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_follow", comp, 0.1), "warp")

    def test_long_portal_hop_resets_the_trail_only_once(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sample_owner", player)
        player.set_pos(250.0, 0.0, 0.0)
        player.set_field("bz_portal_warp_lock_until", gsc.sim_time_ms + 1500)
        results = []
        for _ in range(3):
            gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sample_owner", player)
            results.append(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_follow", comp, 0.1))
        self.assertEqual(results.count("warp"), 1, results)

    def test_stairs_reject_stray_hits_above_or_below_the_trail(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        comp.set_pos(0, 0, 0)

        def other_floor(start, end, _hit_chars, _ignore):
            height = -60 if start[0] < 50 else 36
            return {"fraction": 0.4, "position": GscArray([start[0], start[1], height])}

        gsc.trace_handler = other_floor
        self._walk(gsc, player, comp, [40 * i for i in range(1, 10)])
        self.assertGreater(comp.get_pos()[0], 50)
        self.assertTrue(all(pos[2] == 0 for pos, _ in comp.move_calls))

    def test_follow_steps_are_ground_snapped(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        comp.set_pos(0.0, 0.0, 0.0)

        def stepped_floor(start, end, _hit_chars, _ignore):
            if float(start[0]) == float(end[0]) and float(start[1]) == float(end[1]):
                return {"fraction": 0.5, "position": GscArray([float(end[0]), float(end[1]), 10.0])}
            return {"fraction": 1.0, "position": end}

        gsc.trace_handler = stepped_floor
        self._walk(gsc, player, comp, [40.0 * i for i in range(1, 8)])
        self.assertGreater(len(comp.move_calls), 0)
        for dest, _dur in comp.move_calls:
            self.assertAlmostEqual(dest[2], 10.0)

    def test_stranded_companion_warps_even_without_teleport(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        comp.set_pos(-1500.0, 0.0, 0.0)
        self.assertEqual(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_follow", comp, 0.1), "warp")
        self.assertTrue(any("reason=stranded" in ev for ev in gsc.emitted_events))

    def test_warp_falls_back_to_owner_position_when_offset_is_behind_a_wall(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        gsc.trace_passed_fn = lambda start, end: False
        player.set_pos(3000.0, 0.0, 0.0)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sample_owner", player)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_follow", comp, 0.1)
        cx, cy, _ = comp.get_pos()
        self.assertEqual((round(cx), round(cy)), (3000, 0))


    def test_long_fall_or_jump_is_not_mistaken_for_a_teleport(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        gen_before = player.get_field("bz_crumb_gen")
        player.on_ground = False
        for i in range(1, 16):  # 450u airborne, 30u per sample, no crumbs pushed
            player.set_pos(30.0 * i, 0.0, -10.0 * i)
            gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sample_owner", player)
        player.on_ground = True
        self.assertEqual(player.get_field("bz_crumb_gen"), gen_before)
        self.assertNotEqual(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_follow", comp, 0.1), "warp")

    def test_warp_steps_beside_owner_when_the_spot_behind_is_blocked(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        player.set_pos(3000.0, 0.0, 0.0)
        # Owner faces +x; everything behind (x < owner) is walled off.
        gsc.trace_passed_fn = lambda start, end: float(end[0]) >= 2999.0
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sample_owner", player)
        self.assertEqual(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_follow", comp, 0.1), "warp")
        cx, cy, _ = comp.get_pos()
        self.assertAlmostEqual(cx, 3000.0, delta=1.0)
        self.assertAlmostEqual(abs(cy), 72.0, delta=1.0)


class TestCompanionCombat(unittest.TestCase):
    def test_fires_magicbullet_at_nearest_visible_zombie_credited_to_owner(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        comp.set_pos(0.0, 0.0, 0.0)
        # No miss roll and no spread (#396): this is the hit contract.
        comp.set_field("bz_miss_pct", 0)
        comp.set_field("bz_spread", 0)
        far = _zombie("Far", 700.0, 0.0)
        near = _zombie("Near", 0.0, 300.0)
        gsc.ai_enemies.extend([far, near])

        self.assertIs(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, 4700), UNDEFINED)
        target = gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, 5000)
        self.assertIs(target, near)
        (shot,) = gsc.magic_bullets
        self.assertEqual(shot["weapon"], "zombie_m1garand")
        self.assertIs(shot["owner"], player)
        self.assertEqual([round(float(shot["end"][i])) for i in range(2)], [0, 300])
        self.assertLessEqual(abs(float(shot["end"][2]) - 44), 2)
        self.assertTrue(any("COMPANION_FIRE" in ev for ev in gsc.emitted_events))

    def test_muzzle_rejects_obstructed_or_misaligned_barrel_and_falls_back_for_missing_tag(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        chest = GscArray([0.0, 0.0, 52.0])
        aim = GscArray([200.0, 0.0, 52.0])
        flash = GscArray([38.0, 6.0, 52.0])
        comp.tag_origins = {"tag_flash": flash, "tag_weapon_right": GscArray([12.0, 0.0, 52.0])}
        gsc.model_parts[RIFLE_MODEL["nazi_zombie_factory"]] = ("tag_origin", "tag_flash")
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_swap_weapon_model", comp)

        def muzzle():
            return gsc.call(BZ_COMPANIONS_MOD, "bz_companions_get_muzzle", comp, chest, aim)

        self.assertEqual(muzzle().get_field("source"), "tag_flash")
        self.assertIs(muzzle().get_field("origin"), flash)
        # The primary muzzle's outgoing ray is clear, but the return line enters cover.
        gsc.trace_passed_fn = lambda start, end: start is not flash or end is not chest
        gsc.sight_passed_fn = gsc.trace_passed_fn
        self.assertIs(muzzle(), UNDEFINED)
        gsc.trace_passed_fn = None
        gsc.sight_passed_fn = None
        for bad in ((-4, 0, 52), (60, 0, 52)):
            comp.tag_origins["tag_flash"] = GscArray(list(bad))
            self.assertIs(muzzle(), UNDEFINED)
        del comp.tag_origins["tag_flash"]
        gsc.model_parts[RIFLE_MODEL["nazi_zombie_factory"]] = ("tag_origin",)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_swap_weapon_model", comp)
        fallback = muzzle()
        self.assertEqual(fallback.get_field("source"), "tag_weapon_right")
        self.assertEqual([float(fallback.get_field("origin")[i]) for i in range(3)], [30., 0., 52.])
        # Neither point is safe once the hand's outgoing ray is also obstructed.
        gsc.trace_passed_fn = lambda start, end: start is chest
        gsc.sight_passed_fn = gsc.trace_passed_fn
        self.assertEqual(muzzle().get_field("source"), "chest")
        self.assertIs(muzzle().get_field("origin"), chest)

    def test_shot_uses_the_traced_muzzle_to_aim_ray(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        comp.set_pos(0.0, 0.0, 0.0)
        comp.tag_origins = {"tag_flash": GscArray([6.0, 38.0, 51.0])}
        comp.set_field("bz_weapon_has_muzzle", True)
        gsc.ai_enemies.append(_zombie("Side", 0.0, 300.0))
        traced = []
        gsc.trace_passed_fn = lambda start, end: traced.append((start, end)) or True
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, 4700)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, 5000)
        (shot,) = gsc.magic_bullets
        self.assertIn((shot["start"], shot["end"]), traced)
        self.assertIs(shot["start"], comp.tag_origins["tag_flash"])
        self.assertEqual(gsc.bullet_tracers, [(shot["start"], shot["end"], True)])

    def test_reacts_to_new_targets_and_retains_one_until_threat_is_much_closer(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        comp.set_pos(0.0, 0.0, 0.0)
        first = _zombie("First", 300.0, 0.0)
        gsc.ai_enemies.append(first)

        def tick(now):
            return gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, now)

        self.assertIs(tick(1000), UNDEFINED)
        self.assertIs(tick(1099), UNDEFINED)
        self.assertIs(tick(1300), first)
        gsc.ai_enemies.append(_zombie("Closer", 245.0, 0.0))
        self.assertIs(tick(2000), first)
        urgent = _zombie("Urgent", 160.0, 0.0)
        gsc.ai_enemies.append(urgent)
        self.assertIs(tick(2700), urgent)
        urgent.set_field("health", 0)
        self.assertIs(tick(3050), UNDEFINED)
        self.assertIs(tick(3700), gsc.ai_enemies[1])
        gsc.ai_enemies[1].set_field("health", 0)
        gsc.ai_enemies.clear()
        self.assertIs(tick(4500), UNDEFINED)
        gsc.ai_enemies.append(first)
        self.assertIs(tick(4650), UNDEFINED)
        self.assertIs(tick(4950), first)

    def test_retained_target_is_faced_while_waiting_to_fire(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        comp.set_pos(0, 0, 0)
        walker = _zombie("Walker", 120, 0)
        gsc.ai_enemies.append(walker)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, 1000)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, 1300)
        walker.set_pos(0, 120, 0)
        self.assertIs(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, 1350), UNDEFINED)
        self.assertEqual(comp.get_field("angles")[1], 90)

    def test_ignores_dead_out_of_range_and_hidden_zombies(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        comp.set_pos(0.0, 0.0, 0.0)
        gsc.ai_enemies.extend([_zombie("Dead", 100.0, 0.0, health=0), _zombie("Far", 1200.0, 0.0)])
        self.assertIs(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, 1000), UNDEFINED)
        gsc.ai_enemies.append(_zombie("Hidden", 300.0, 0.0))
        gsc.trace_passed_fn = lambda start, end: False
        self.assertIs(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, 1000), UNDEFINED)
        self.assertEqual(getattr(gsc, "magic_bullets", []), [])


class TestCompanionOrders(unittest.TestCase):
    def setUp(self) -> None:
        _, self.gsc, (self.owner, self.teammate) = _setup(player_count=2)
        _hire(self.gsc, self.owner)
        _hire(self.gsc, self.teammate)
        self.comp, self.other = _companions(self.gsc)
        self.comp.set_pos(100, 0, 0)
        self.other.set_pos(80, 0, 0)

    def call(self, suffix, *args):
        return self.gsc.call(BZ_COMPANIONS_MOD, f"bz_companions_{suffix}", *args)

    def test_hold_cycles_once_and_stays_on_the_owner_across_rounds(self) -> None:
        hold = GscStruct()
        hold.set_field("down", False)
        self.assertIs(self.call("get_order_target", self.owner), self.comp)
        for held, now in ((True, 0), (True, 200), (False, 300), (True, 400), (True, 999)):
            self.call("tick_order", self.owner, hold, held, now)
        self.assertEqual(self.call("get_order", self.owner), "fire_at_will")

        self.call("tick_order", self.owner, hold, True, 1000)
        self.call("tick_order", self.owner, hold, True, 2100)
        self.assertEqual(self.call("get_order", self.owner), "fire_at_will")
        self.call("tick_order", self.owner, hold, False, 2150)
        self.call("tick_order", self.owner, hold, False, 2200)
        self.call("on_round_start", 2)
        self.assertEqual(self.call("get_hud_text", self.owner), "SQUAD 1: RIFLE")
        self.assertEqual(self.owner.get_field("bz_companion_hud").current_text, "SQUAD 1: RIFLE - SPARE CRAWLERS")
        self.assertEqual(self.call("get_hud_text", self.teammate), "SQUAD 1: RIFLE")

        for now, expected in ((2300, "hold_fire"), (3100, "fire_at_will")):
            self.call("tick_order", self.owner, hold, True, now)
            self.call("tick_order", self.owner, hold, False, now + 600)
            self.call("tick_order", self.owner, hold, False, now + 650)
            self.assertEqual(self.call("get_order", self.owner), expected)
        order_prints = [entry for entry in self.gsc.player_prints if entry[1].startswith("Squad order")]
        self.assertEqual(order_prints, [
            (self.owner, "Squad order: SPARE CRAWLERS"),
            (self.owner, "Squad order: HOLD FIRE"),
            (self.owner, "Squad order: FIRE AT WILL"),
        ])

    def test_full_hold_requires_owned_companion_in_sight_and_out_of_revive_reach(self) -> None:
        hold = GscStruct()
        hold.set_field("down", False)
        self.call("tick_order", self.owner, hold, True, 0)
        self.owner.set_angles(0, 90, 0)
        self.call("tick_order", self.owner, hold, True, 300)
        self.owner.set_angles(0, 0, 0)
        self.call("tick_order", self.owner, hold, True, 700)
        self.call("tick_order", self.owner, hold, False, 750)
        self.call("tick_order", self.owner, hold, False, 800)
        self.assertEqual(self.call("get_order", self.owner), "fire_at_will")

        self.comp.set_pos(151, 0, 0)
        self.assertIs(self.call("get_order_target", self.owner), UNDEFINED)
        self.comp.set_pos(100, 0, 0)
        self.gsc.trace_passed_fn = lambda start, end: False
        self.assertIs(self.call("get_order_target", self.owner), UNDEFINED)
        self.gsc.trace_passed_fn = None
        self.owner.set_field("is_in_laststand", True)
        self.assertIs(self.call("get_order_target", self.owner), UNDEFINED)
        self.owner.set_field("is_in_laststand", False)

        trigger = GscStruct()
        self.teammate.set_field("revivetrigger", trigger)
        original_method = self.gsc._exec_method

        def touching(receiver, method, args, line):
            if method == "istouching":
                self.assertIs(receiver, self.owner)
                self.assertEqual(args, [trigger])
                return True
            return original_method(receiver, method, args, line)

        with patch.object(self.gsc, "_exec_method", side_effect=touching):
            self.assertIs(self.call("get_order_target", self.owner), UNDEFINED)

    def test_owner_downed_on_release_frame_cancels_the_pending_order(self) -> None:
        hold = GscStruct()
        hold.set_field("down", False)
        self.call("tick_order", self.owner, hold, True, 0)
        self.call("tick_order", self.owner, hold, False, 650)
        self.owner.set_field("is_in_laststand", True)
        self.call("on_player_downed", self.owner)
        self.call("tick_order", self.owner, hold, False, 700)
        self.assertEqual(self.call("get_order", self.owner), "fire_at_will")

    def test_wall_buy_cancels_the_press_on_engine_use_even_outside_its_brush(self) -> None:
        wall_buy = GscStruct()
        wall_buy.set_field("targetname", "weapon_upgrade")
        touching = [False]
        self.gsc.world_entities["classname", "trigger_use"] = [wall_buy]
        original_method = self.gsc._exec_method

        def method(receiver, name, args, line):
            if name == "istouching" and args == [wall_buy]:
                return touching[0]
            return original_method(receiver, name, args, line)

        with patch.object(self.gsc, "_exec_method", side_effect=method):
            hold = GscStruct()
            hold.set_field("down", False)
            self.assertIs(self.call("get_order_target", self.owner), self.comp)
            self.call("tick_order", self.owner, hold, True, 0)
            self.call("tick_order", self.owner, hold, True, 700)
            self.call("tick_order", self.owner, hold, False, 900)
            # Engine trigger delivered after the order worker on the release frame.
            self.owner.set_field("bz_companion_stock_use_ms", 900)
            self.call("tick_order", self.owner, hold, False, 950)
            self.assertEqual(self.call("get_order", self.owner), "fire_at_will")

            touching[0] = True
            self.assertIs(self.call("get_order_target", self.owner), self.comp)
            for down, ms in ((True, 1000), (False, 1650), (False, 1700)):
                self.call("tick_order", self.owner, hold, down, ms)
            self.assertEqual(self.call("get_order", self.owner), "spare_crawlers")

    def test_repair_overlap_cancels_the_entire_press_even_after_last_board(self) -> None:
        window, repair, other = GscStruct(), GscStruct(), GscStruct()
        self.gsc.level.set_field("exterior_goals", GscArray([window]))
        self.gsc.world_entities["classname", "trigger_radius"] = [repair, other]
        original_method = self.gsc._exec_method

        def method(receiver, name, args, line):
            if name == "istouching":
                return args[0] in (repair, other)
            return original_method(receiver, name, args, line)

        with patch.object(self.gsc, "_exec_method", side_effect=method):
            hold = GscStruct()
            hold.set_field("down", False)
            self.assertIs(self.call("get_order_target", self.owner), self.comp)
            self.call("tick_order", self.owner, hold, True, 0)
            window.set_field("bz_companion_repair_trigger", repair)
            self.assertIs(self.call("get_order_target", self.owner), UNDEFINED)
            self.call("tick_order", self.owner, hold, True, 250)
            window.set_field("bz_companion_repair_trigger", UNDEFINED)
            for down, ms in ((True, 800), (False, 850), (False, 900)):
                self.call("tick_order", self.owner, hold, down, ms)
            self.assertEqual(self.call("get_order", self.owner), "fire_at_will")

    def test_spare_crawlers_skips_blocked_and_penetrating_paths(self) -> None:
        self.comp.set_pos(0, 0, 0)
        self.comp.tag_origins = {"tag_flash": GscArray([30, 0, 48])}
        self.comp.set_field("bz_weapon_has_muzzle", True)
        walker = _zombie("Walker", 160, 0)
        crawler = _zombie("Crawler", 90, 0, 22, health=1)
        crawler.set_field("has_legs", False)
        self.gsc.ai_enemies.extend((walker, crawler))
        self.call("set_order", self.owner, "spare_crawlers", "use")
        self.call("tick_combat", self.comp, 1000)
        self.assertIs(self.call("tick_combat", self.comp, 1300), UNDEFINED)
        crawler.set_pos(205, 0, 20)
        self.assertIs(self.call("tick_combat", self.comp, 1350), UNDEFINED)
        self.assertEqual(getattr(self.gsc, "magic_bullets", []), [])
        crawler.set_pos(90, 30, 22)
        self.assertIs(self.call("tick_combat", self.comp, 1400), walker)

    def test_spares_crawlers_in_target_selection_and_wonder_splash_but_keeps_dogs(self) -> None:
        self.comp.set_pos(0, 0, 0)
        crawler = _zombie("Crawler", 95, 30)
        crawler.set_field("has_legs", False)
        walker = _zombie("Walker", 120, 0)
        dog = _zombie("Hellhound", 155, 0, health=5000)
        dog.set_field("has_legs", False)
        dog.set_field("species", "dog")
        self.gsc.ai_enemies.extend((crawler, walker, dog))

        self.assertIs(self.call("find_target", self.comp), crawler)
        self.call("set_order", self.owner, "spare_crawlers", "use")
        self.call("set_tier", self.comp, 3)
        # The first tick acquires the target; the shot follows the reaction delay (at most 300ms).
        self.assertIs(self.call("tick_combat", self.comp, 700), UNDEFINED)
        self.assertIs(self.call("tick_combat", self.comp, 1000), walker)
        self.call("tick_impact", self.comp, 1100)
        self.assertEqual(crawler.get_field("health"), 500)
        self.assertLess(walker.get_field("health"), 500)
        self.assertLess(dog.get_field("health"), 5000)
        # The kept target loses its legs mid-fight: Spare Crawlers lets it go at once.
        self.assertIs(self.comp.get_field("bz_target"), walker)
        walker.set_field("has_legs", False)
        self.assertIs(self.call("find_target", self.comp), dog)
        walker.set_field("has_legs", True)
        walker.set_field("health", 0)
        self.assertIs(self.call("find_target", self.comp), dog)

    def test_hold_fire_drops_pending_impact_and_resets_on_the_owners_down(self) -> None:
        self.comp.set_pos(0, 0, 0)
        walker = _zombie("Walker", 120, 0)
        self.gsc.ai_enemies.append(walker)
        self.call("set_tier", self.comp, 3)
        self.call("tick_combat", self.comp, 700)
        self.assertIs(self.call("tick_combat", self.comp, 1000), walker)
        self.assertEqual(self.comp.get_field("bz_impact_ms"), 1000)
        self.call("set_order", self.owner, "hold_fire", "use")
        health = walker.get_field("health")
        self.assertIs(self.call("tick_combat", self.comp, 1100), UNDEFINED)
        self.assertEqual(walker.get_field("health"), health)
        self.assertIs(self.comp.get_field("bz_impact_ms"), UNDEFINED)
        self.assertEqual(len(self.gsc.magic_bullets), 1)
        self.call("set_order", self.teammate, "spare_crawlers", "use")
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_downed", self.owner)
        self.assertEqual(self.call("get_order", self.owner), "fire_at_will")
        self.assertEqual(self.call("get_order", self.teammate), "spare_crawlers")
        self.assertTrue(any("COMPANION_ORDER|owner=Player1;order=fire_at_will;source=safety;reason=owner_downed"
                            in event for event in self.gsc.emitted_events))
        # Hold Fire dropped the target, so Fire at Will reacquires before shooting again.
        self.assertIs(self.call("tick_combat", self.comp, 2100), UNDEFINED)
        self.assertIs(self.call("tick_combat", self.comp, 2400), walker)
        self.assertEqual(len(self.gsc.magic_bullets), 2)

    def test_prompt_hud_is_tracked_and_cleaned_up(self) -> None:
        self.call("update_order_prompt", self.owner, self.comp)
        hud = self.owner.get_field("bz_companion_prompt")
        self.assertEqual(hud.current_text, "Hold USE to order: SPARE CRAWLERS")
        squad_hud = self.owner.get_field("bz_companion_hud")
        # Each owner's squad line (squad and order on one element, #407) and the owner's prompt.
        self.assertEqual(self.call("count_huds"), 3)
        self.call("on_owner_disconnect", self.owner)
        self.assertEqual(self.call("count_huds"), 1)
        self.assertTrue(hud.destroyed)
        self.assertTrue(squad_hud.destroyed)

        self.call("update_order_prompt", self.teammate, self.other)
        hud = self.teammate.get_field("bz_companion_prompt")
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")
        self.assertEqual(self.call("count_huds"), 0)
        self.assertTrue(hud.destroyed)

    def test_last_release_resets_order_and_end_game_only_logs(self) -> None:
        self.call("set_order", self.owner, "hold_fire", "use")
        self.call("dismiss_at", 0)
        self.assertEqual(self.call("get_order", self.owner), "fire_at_will")
        _hire(self.gsc, self.owner)
        self.assertEqual(self.owner.get_field("bz_companion_hud").current_text, "SQUAD 1: RIFLE - FIRE AT WILL")
        self.call("set_order", self.owner, "hold_fire", "use")
        self.owner.set_field("intermission", True)
        prints = list(self.gsc.player_prints)
        hud = self.owner.get_field("bz_companion_hud")
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")
        self.assertEqual(self.gsc.player_prints, prints)
        self.assertEqual(hud.current_text, "SQUAD 1: RIFLE - HOLD FIRE")
        self.assertEqual(self.call("count_huds"), 0)
        self.assertTrue(any("order=fire_at_will;source=safety;reason=owner_downed" in e
                            for e in self.gsc.emitted_events))


class TestCompanionTeardown(unittest.TestCase):
    def test_owner_release_removes_only_that_owners_companions(self) -> None:
        _, gsc, (p1, p2) = _setup(player_count=2)
        _hire(gsc, p1)
        _hire(gsc, p2)
        removed = gsc.call(BZ_COMPANIONS_MOD, "bz_companions_release_owner", p1, "disconnect")
        self.assertEqual(removed, 1)
        (left,) = _companions(gsc)
        self.assertIs(left.get_field("bz_owner"), p2)
        self.assertEqual(_script_models(gsc), [left])

    def test_end_game_removes_every_companion(self) -> None:
        _, gsc, (player,) = _setup()
        for _ in range(3):
            _hire(gsc, player)
        gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")
        self.assertEqual(_companions(gsc), [])
        self.assertEqual(_script_models(gsc), [])
        self.assertTrue(any("COMPANION_CLEANUP|removed=3" in ev for ev in gsc.emitted_events))


class TestCompanionWaw17Compliance(unittest.TestCase):
    def test_module_is_ascii_without_foreach_and_loads_only_the_ray_gun_fx(self) -> None:
        raw = BZ_COMPANIONS_PATH.read_bytes()
        self.assertTrue(raw.isascii())
        code = "\n".join(line.split("//", 1)[0] for line in raw.decode("ascii").splitlines())
        self.assertNotIn("foreach", code)
        # The Wonder tier's two Ray Gun effects (#390), which every Stock Map's own zone loads for the stock ray_gun.
        self.assertEqual(
            sorted(re.findall(r'LoadFX\(\s*"([^"]+)"\s*\)', code)),
            ["misc/fx_exp_raygun_impact", "weapon/muzzleflashes/fx_raygun_world"],
        )
        self.assertEqual(code.count("LoadFX"), 2)
        # Only the three pack variants are precached here; the bodies are the maps' stock characters.
        self.assertEqual(code.count("PrecacheModel"), 1)
        self.assertIn("PrecacheModel( bz_companions_rig_model( i ) );", code)

    def test_animtree_and_xanims_are_packaged_in_mod_ff(self) -> None:
        import re

        # #123: every companion %anim lives in _bz_companion_anims.gsc, which only the level
        # script's last function names; _bz_companions reaches it through a level pointer.
        companions_code = BZ_COMPANIONS_PATH.read_text(encoding="ascii")
        self.assertNotIn("#using_animtree", companions_code)
        self.assertNotRegex(companions_code, r"(?<![\w/ ])%[A-Za-z_]")
        self.assertNotIn("_bz_companion_anims::", companions_code)
        code = BZ_COMPANION_ANIMS_PATH.read_text(encoding="ascii")
        self.assertIn('#using_animtree( "bz_companion" );', code)
        used = set(re.findall(r"%([A-Za-z_][A-Za-z0-9_]*)", code))
        nodes = {"bz_companion_legs", "bz_companion_torso", "bz_companion_watch", "bz_companion_react"}
        xanims = {"pb_stand_alert", "pb_combatrun_forward_loop_rifles", "pb_stand_ads", "pt_stand_shoot_ads",
                  "pt_reload_stand_rifle", "pb_combatrun_left_loop", "pb_combatrun_right_loop", "pb_combatrun_back_loop"}
        # The only non-player clips allowed on this skeleton are the ten additive gestures.
        self.assertTrue(all(name.startswith(("pb_", "pt_")) for name in xanims))
        xanims.update(f"bz_watch_{cue}_{side}" for cue in ("radio", "cells", "reel", "turn")
                      for side in ("left", "right"))
        xanims.update({"bz_watch_nod", "bz_watch_fall"})
        self.assertEqual(used, nodes | xanims)

        atr = (MOD_ROOT / "animtrees" / "bz_companion.atr").read_text(encoding="ascii")
        listed = {ln.split("//", 1)[0].strip().removesuffix(" : additive") for ln in atr.splitlines()} - {"", "{", "}"}
        self.assertEqual(listed, used)

        csv_lines = [ln.strip() for ln in (MOD_ROOT / "mod.csv").read_text(encoding="latin1").splitlines()]
        self.assertIn("rawfile,animtrees/bz_companion.atr", csv_lines)
        # #123 explicitly links the stock Hellhound set too; keep the exact
        # Companion animation contract scoped to the non-dog entries.
        linked = {ln.split(",", 1)[1] for ln in csv_lines if ln.startswith("xanim,")}
        companion_xanims = {name for name in linked if not name.startswith(("zombie_dog_", "ai_zombie_dog_"))}
        self.assertEqual(companion_xanims, xanims)
        # xanims cost no FX slots: the manifest still declares zero fx entries.
        self.assertFalse(any(ln.startswith("fx,") for ln in csv_lines))


if __name__ == "__main__":
    unittest.main()
