"""Offline integration tests for Base Zombies Enhancements inside Zombie Gauntlet Mode.

Exercises real GSC scripts via tests/gsc_interpreter.py:
  - mod/maps/_bz_gauntlet_bridge.gsc (cross-stage persistence, serialization, restore, menu close)
  - mod/maps/_gauntlet_state.gsc (clear_run_state wipes the Base Zombies ledgers)
  - mod/maps/_gauntlet_perks.gsc (Titan + Juggernog I/II maxhealth composition & loss)
  - mod/maps/_gauntlet_mode.gsc (Stage Clear / checkpoint / restore wiring)
  - mod/ui/gauntlet_menus.inc, mod/ui/bz_menus.inc, mod/ui/pc_gamesetup_coop.menu
  - scripts/build_mod.py (bz_init before on_stage_init, Solo & Co-op menu patches)
"""

from __future__ import annotations

import re
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
SCRIPTS_DIR = REPO_ROOT / "scripts"

for p in (str(REPO_ROOT), str(SCRIPTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import build_mod  # noqa: E402
import verify_hud_menus  # noqa: E402
from tests.waw_sim.domains.gauntlet import GauntletBzRuntime
from tests.gsc_runtime import FakeDvarStore, GscArray, UNDEFINED, _waw_to_str, tokenize  # noqa: E402
from tests.test_bz_hooks_and_build import _ast_contains_method_call  # noqa: E402
from tests.waw_sim import FakeHudElem
from tests.waw_sim.domains.perks import PerksFakeEntity
from tests.test_gauntlet_hud_menus import (  # noqa: E402
    SYNTHETIC_STOCK_LEVELS_MENU,
    SYNTHETIC_STOCK_MAIN_MENU,
    SYNTHETIC_STOCK_SYSTEMLINK_LOBBY_MENU,
    SYNTHETIC_STOCK_XBOXLIVE_LOBBY_MENU,
)

BRIDGE_MOD = "maps\\_bz_gauntlet_bridge"
BZ_HOOKS_MOD = "maps\\_bz_hooks"
BZ_STATE_MOD = "maps\\_bz_state"
BZ_PERKS_MOD = "maps\\_bz_perks"
BZ_CLASSES_MOD = "maps\\_bz_classes"
BZ_STATIONS_MOD = "maps\\_bz_stations"
GAUNTLET_STATE_MOD = "maps\\_gauntlet_state"
GAUNTLET_PERKS_MOD = "maps\\_gauntlet_perks"
GAUNTLET_MODE_MOD = "maps\\_gauntlet_mode"


def _make_enhanced_dvars() -> FakeDvarStore:
    dvars = FakeDvarStore()
    dvars.set("gauntlet_enabled", "1")
    dvars.set("bz_enabled", "1")
    dvars.set("bz_perks_enabled", "1")
    dvars.set("bz_classes_enabled", "1")
    dvars.set("bz_pap_enabled", "1")
    dvars.set("bz_elements_enabled", "1")
    dvars.set("bz_companions_enabled", "0")
    return dvars


def _make_player(gsc: GauntletBzRuntime, guid: str, name: str, score: int = 50000) -> PerksFakeEntity:
    p = PerksFakeEntity(name=name, ent_num=len(gsc.players), is_player=True)
    p.set_field("guid", guid)
    p.set_field("playername", name)
    p.set_field("name", name)
    p.set_field("score", score)
    p.set_field("maxhealth", 100)
    p.set_field("health", 100)
    p.set_field("sessionstate", "playing")
    p.set_field("initialized", True)
    p.alive = True
    p.give_weapon("colt", make_current=True, stock=32)
    p.give_weapon("stielhandgranate", make_current=False, stock=0)
    p.weapon_clip["colt"] = 8
    p.weapon_clip["stielhandgranate"] = 4
    gsc.players.append(p)
    return p


class TestGauntletBzIntegration(unittest.TestCase):
    def test_bridge_gsc_compliance_and_manifest_and_hook_ordering(self) -> None:
        bridge_path = MOD_ROOT / "maps" / "_bz_gauntlet_bridge.gsc"
        self.assertTrue(bridge_path.is_file())
        src = bridge_path.read_text(encoding="latin1")
        tokenize(src, filename=str(bridge_path))
        code_only = "\n".join(line.split("//", 1)[0] for line in src.splitlines())
        self.assertIsNone(re.search(r"\bforeach\b", code_only))

        gsc = GauntletBzRuntime(MOD_ROOT, _make_enhanced_dvars())
        mod = gsc.load_module(BRIDGE_MOD)
        for fn_name, fn_ast in mod.items():
            self.assertFalse(
                _ast_contains_method_call(fn_ast.body, "endon"),
                f"_bz_gauntlet_bridge::{fn_name} must not call endon() directly",
            )

        mod_csv = (MOD_ROOT / "mod.csv").read_text(encoding="latin1")
        self.assertIn("rawfile,maps/_bz_gauntlet_bridge.gsc", mod_csv)

        # Verify inject_zombiemode_hooks places bz_init() BEFORE on_stage_init()
        # so all 4 BZ shop stations exist during Cycle 2+ Prep Phase.
        synthetic_zm = (
            "round_start()\n{\n\tlevel thread round_think();\n}\n"
            "round_think()\n{\n\tround_wait();\n}\n"
            "end_game()\n{\n\tlevel.intermission = true;\n}\n"
        ).encode("latin1")
        patched = build_mod.inject_zombiemode_hooks(synthetic_zm, "nazi_zombie_prototype").decode("latin1")
        self.assertLess(
            patched.index("maps\\_bz_hooks::bz_init();"),
            patched.index("maps\\_gauntlet_mode::on_stage_init();"),
        )
        self.assertLess(
            patched.index("maps\\_gauntlet_mode::on_stage_init();"),
            patched.index("level thread round_think();"),
        )

    def test_roguelite_boon_is_earned_at_first_clear_and_restored_by_guid(self):
        dvars = _make_enhanced_dvars()
        dvars.set("gauntlet_roguelite", "1")
        mode = GAUNTLET_MODE_MOD
        boons = r"maps\_gauntlet_boons"
        factory = GauntletBzRuntime(MOD_ROOT, dvars)
        factory.level.set_field("script", "nazi_zombie_factory")
        factory.call(BZ_HOOKS_MOD, "bz_init")
        stage = factory.call(GAUNTLET_STATE_MOD, "init_fresh_run", "test", "nazi_zombie_factory")
        stage.set_field("stage", 1)
        factory.level.set_field("gauntlet_state", stage)
        for guid in ("1001", "1002"):
            player = _make_player(factory, guid, "Player" + guid)
            factory.call(mode, "apply_player_starting_points", player, 16, "nazi_zombie_factory", False)
        factory.call(mode, "checkpoint_all_players_points")
        self.assertEqual(dvars.get("gauntlet_boons"), "")
        factory.call(mode, "snapshot_all_players_points", "nazi_zombie_factory")
        self.assertEqual(dvars.get("gauntlet_boons"), "g_1001=1|1|0|0;g_1002=1|1|0|0")
        # Both picks are persisted before the next level loads. Reverse the join order.
        dvars.set("gauntlet_boons", "g_1001=1|0|0S|0;g_1002=1|0|0H|0")
        nacht = GauntletBzRuntime(MOD_ROOT, dvars)
        nacht.level.set_field("script", "nazi_zombie_prototype")
        nacht.call(BZ_HOOKS_MOD, "bz_init")
        for guid, card in (("1002", "0H"), ("1001", "0S"), ("1003", "0")):
            player = _make_player(nacht, guid, "Player" + guid)
            nacht.call(mode, "apply_player_starting_points", player, 17, "nazi_zombie_prototype", True)
            self.assertEqual(player.get_field("gauntlet_boons"), card)
            self.assertEqual(player.get_field("maxhealth"), 110 if card == "0H" else 100)
            if card == "0S":
                self.assertAlmostEqual(player.get_field("bz_move_speed_scale"), 1.1)
        nacht.call(GAUNTLET_STATE_MOD, "clear_run_state")
        self.assertEqual(nacht.call(boons, "boon_load", "g_1001").get_field("owned"), "0")

    def test_cross_stage_persistence_solo_full_loadout(self) -> None:
        # Stage 1 (Nacht der Untoten): player acquires full BZ loadout
        dvars = _make_enhanced_dvars()
        gsc1 = GauntletBzRuntime(MOD_ROOT, dvars)
        gsc1.level.set_field("script", "nazi_zombie_prototype")
        gsc1.call(BZ_HOOKS_MOD, "bz_init")
        p1 = _make_player(gsc1, "1001", "Austin", score=250000)
        gsc1.call(BZ_HOOKS_MOD, "bz_on_player_connect", p1)

        # Equip Titan class + Standard/T2/Apex perks (Brawler II included) + PaP Cluster + Melee Slot Boomerang/Portal
        gsc1.call(BZ_STATE_MOD, "bz_try_buy_class", p1, "titan")
        gsc1.call(BZ_CLASSES_MOD, "bz_class_apply", p1, "titan")
        for pid in ("juggernog", "speed_cola", "staminup", "mule_kick", "ap", "brawler"):
            gsc1.call(BZ_STATE_MOD, "bz_try_buy_perk", p1, pid)
            gsc1.call(BZ_PERKS_MOD, "bz_perks_apply_standard_perk", p1, pid)
        for pid in ("juggernog", "mule_kick", "staminup", "brawler"):
            gsc1.call(BZ_STATE_MOD, "bz_try_buy_perk_t2", p1, pid)
            gsc1.call(BZ_PERKS_MOD, "bz_perks_apply_perk_t2", p1, pid)
        for aid in ("double_ammo", "second_chance", "blast_shield"):
            gsc1.call(BZ_STATE_MOD, "bz_try_buy_apex", p1, aid)
            gsc1.call(BZ_PERKS_MOD, "bz_perks_apply_apex_perk", p1, aid)

        p1.set_field("bz_pap_cluster", True)
        gsc1.call(BZ_STATE_MOD, "bz_state_set_melee_weapon", p1, "boomerang")
        p1.set_field("bz_owns_portal_grenade", True)

        # Snapshot at Stage 1 Clear
        saved = gsc1.call(BRIDGE_MOD, "snapshot_player_bz_state", p1, "nazi_zombie_prototype")
        self.assertTrue(saved)
        perm_dvar = dvars.get("gauntlet_bz_perm")
        perks_dvar = dvars.get("gauntlet_bz_perks")
        self.assertIn("g_1001=titan|", perm_dvar)
        self.assertIn("|boomerang", perm_dvar)
        self.assertIn("g_1001=", perks_dvar)
        self.assertIn("br", perks_dvar.split("=", 1)[1].split("|")[0].split(","))  # Brawler (ADR-0011)

        # Stage 2 (Verruckt): fresh runtime sharing host dvars
        gsc2 = GauntletBzRuntime(MOD_ROOT, dvars)
        gsc2.level.set_field("script", "nazi_zombie_asylum")
        gsc2.call(BZ_HOOKS_MOD, "bz_init")
        p2 = _make_player(gsc2, "1001", "Austin", score=14500)

        restored = gsc2.call(BRIDGE_MOD, "restore_player_bz_state", p2, "nazi_zombie_asylum")
        self.assertTrue(restored)
        # Idempotent second call
        self.assertFalse(gsc2.call(BRIDGE_MOD, "restore_player_bz_state", p2, "nazi_zombie_asylum"))

        # Verify Class, PaP, Special Gear
        self.assertEqual(gsc2.call(BZ_STATE_MOD, "bz_state_get_class", p2), "titan")
        self.assertTrue(p2.get_field("bz_pap_cluster"))
        self.assertTrue(p2.get_field("bz_owns_boomerang"))
        self.assertFalse(p2.get_field("bz_owns_war_club"))
        self.assertFalse(p2.get_field("bz_owns_bowie"))
        self.assertTrue(p2.get_field("bz_owns_portal_grenade"))
        self.assertEqual(p2.get_field("bz_melee_slot"), "boomerang")
        self.assertEqual(gsc2.call(BZ_STATE_MOD, "bz_state_get_brawler_tier", p2), 2)
        self.assertEqual(p2.get_field("bz_portal_charges"), 2)

        # Verify Perks + T2 + Apex + composed runtime stats
        for pid in ("juggernog", "speed_cola", "staminup", "mule_kick", "ap", "brawler"):
            self.assertTrue(gsc2.call(BZ_STATE_MOD, "bz_state_has_perk", p2, pid), f"Missing T1 {pid}")
        for pid in ("juggernog", "mule_kick", "staminup", "brawler"):
            self.assertTrue(gsc2.call(BZ_STATE_MOD, "bz_state_has_perk_t2", p2, pid), f"Missing T2 {pid}")
        for aid in ("double_ammo", "second_chance", "blast_shield"):
            self.assertTrue(gsc2.call(BZ_STATE_MOD, "bz_state_has_apex", p2, aid), f"Missing Apex {aid}")

        # Titan (2x) + Juggernog II (220) = 440 HP!
        self.assertEqual(p2.get_field("maxhealth"), 440)
        self.assertEqual(p2.get_field("health"), 440)
        # Mule Kick II = 4 primary weapons!
        self.assertEqual(gsc2.call(BZ_HOOKS_MOD, "bz_get_max_primary_weapons", p2), 4)
        # Second Chance armed on Stage 2!
        self.assertTrue(p2.get_field("bz_second_chance_ready"))
        # Station UI synced with carried-over score!
        self.assertEqual(p2.client_dvars.get("ui_bz_score"), "POINTS: 14500")
        self.assertEqual(p2.client_dvars.get("ui_bz_class"), "CLASS: Titan")


    def test_legacy_pap_melee_flags_and_boomerang_primary_restore_harmlessly(self) -> None:
        """A save from before ADR-0011: pk / pb / pwc flags and a "bm" weapon token are ignored."""
        dvars = _make_enhanced_dvars()
        dvars.set("gauntlet_bz_perm", "g_1001=titan|pk,pb,pc,wc,pwc,bw|war_club")
        dvars.set("gauntlet_bz_weapons", "g_1001=bm:2,ac:0")
        gsc = GauntletBzRuntime(MOD_ROOT, dvars)
        gsc.level.set_field("script", "nazi_zombie_asylum")
        gsc.call(BZ_HOOKS_MOD, "bz_init")
        p = _make_player(gsc, "1001", "Austin", score=5000)
        self.assertTrue(gsc.call(BRIDGE_MOD, "restore_player_bz_state", p, "nazi_zombie_asylum"))

        # The slot named in the record comes back alone; the older Bowie flag no longer stacks with it.
        self.assertEqual(p.get_field("bz_melee_slot"), "war_club")
        self.assertTrue(p.get_field("bz_owns_war_club"))
        self.assertFalse(p.get_field("bz_owns_bowie"))
        self.assertTrue(p.get_field("bz_pap_cluster"))
        for retired in ("bz_pap_knife", "bz_pap_bowie", "bz_pap_war_club"):
            self.assertIn(p.get_field(retired), (UNDEFINED, False), retired)
        self.assertNotIn("bz_blade_boomerang", p.weapons)
        self.assertNotIn("bz_blade_boomerang_pap2", p.weapons)
        # The next save writes the current format only.
        self.assertEqual(gsc.call(BRIDGE_MOD, "encode_perm_record", p), "titan|pc,wc|war_club")
    def test_dead_spectator_loses_perks_but_keeps_permanent_class_and_gear(self) -> None:
        dvars = _make_enhanced_dvars()
        gsc1 = GauntletBzRuntime(MOD_ROOT, dvars)
        gsc1.level.set_field("script", "nazi_zombie_asylum")
        gsc1.call(BZ_HOOKS_MOD, "bz_init")

        alive_p = _make_player(gsc1, "2001", "Host", score=50000)
        dead_p = _make_player(gsc1, "2002", "Friend", score=50000)
        gsc1.call(BZ_HOOKS_MOD, "bz_on_player_connect", alive_p)
        gsc1.call(BZ_HOOKS_MOD, "bz_on_player_connect", dead_p)

        # Both pick Assassin + PaP Cluster + Portal Grenade + Stamin-Up + Blast Shield
        for p in (alive_p, dead_p):
            p.set_field("bz_class", "assassin")
            p.set_field("bz_pap_cluster", True)
            p.set_field("bz_owns_portal_grenade", True)
            r1 = gsc1.call(BZ_STATE_MOD, "bz_try_buy_perk", p, "staminup")
            r2 = gsc1.call(BZ_STATE_MOD, "bz_try_buy_apex", p, "blast_shield")
            self.assertTrue(r1.get_field("ok"))
            self.assertTrue(r2.get_field("ok"))

        # Friend died and is spectating at Stage Clear
        dead_p.alive = False
        dead_p.set_field("sessionstate", "spectator")

        gsc1.call(BRIDGE_MOD, "snapshot_player_bz_state", alive_p, "nazi_zombie_asylum")
        gsc1.call(BRIDGE_MOD, "snapshot_player_bz_state", dead_p, "nazi_zombie_asylum")

        # Next stage (Shi No Numa): both spawn alive
        gsc2 = GauntletBzRuntime(MOD_ROOT, dvars)
        gsc2.level.set_field("script", "nazi_zombie_sumpf")
        gsc2.call(BZ_HOOKS_MOD, "bz_init")
        alive_p2 = _make_player(gsc2, "2001", "Host", score=20000)
        dead_p2 = _make_player(gsc2, "2002", "Friend", score=15000)

        gsc2.call(BRIDGE_MOD, "restore_player_bz_state", alive_p2, "nazi_zombie_sumpf")
        gsc2.call(BRIDGE_MOD, "restore_player_bz_state", dead_p2, "nazi_zombie_sumpf")

        # Host kept everything including Stamin-Up & Blast Shield
        self.assertEqual(gsc2.call(BZ_STATE_MOD, "bz_state_get_class", alive_p2), "assassin")
        self.assertTrue(gsc2.call(BZ_STATE_MOD, "bz_state_has_perk", alive_p2, "staminup"))
        self.assertTrue(gsc2.call(BZ_STATE_MOD, "bz_state_has_apex", alive_p2, "blast_shield"))

        # Friend kept Assassin + PaP Cluster + Portal Grenade, lost Stamin-Up & Blast Shield
        self.assertEqual(gsc2.call(BZ_STATE_MOD, "bz_state_get_class", dead_p2), "assassin")
        self.assertTrue(dead_p2.get_field("bz_pap_cluster"))
        self.assertTrue(dead_p2.get_field("bz_owns_portal_grenade"))
        self.assertFalse(gsc2.call(BZ_STATE_MOD, "bz_state_has_perk", dead_p2, "staminup"))
        self.assertFalse(gsc2.call(BZ_STATE_MOD, "bz_state_has_apex", dead_p2, "blast_shield"))

    def test_temporary_bowie_does_not_replace_a_guests_carried_melee_slot(self) -> None:
        for slot, flag, value in (("war_club", "is_in_laststand", True),
                                  ("boomerang", "sessionstate", "spectator"),
                                  ("boomerang", "is_zombie", True)):
            with self.subTest(slot=slot, flag=flag):
                dvars = _make_enhanced_dvars()
                source = GauntletBzRuntime(MOD_ROOT, dvars)
                source.level.set_field("script", "nazi_zombie_factory")
                source.call(BZ_HOOKS_MOD, "bz_init")
                player = _make_player(source, "2002", "Guest")
                source.call(BZ_HOOKS_MOD, "bz_on_player_connect", player)
                source.call(BZ_STATE_MOD, "bz_state_set_melee_weapon", player, slot)
                player.set_field(flag, value)
                player.give_perk("specialty_altmelee")

                # The disconnect watcher samples twice a second, even in Last Stand.
                source.call(BRIDGE_MOD, "encode_perm_record", player)
                self.assertEqual(player.get_field("bz_melee_slot"), slot)
                source.call(BZ_STATIONS_MOD, "bz_stations_sync_player_ui", player, UNDEFINED, True)
                source.call(BRIDGE_MOD, "snapshot_player_bz_state", player, "nazi_zombie_factory")

                arrival = GauntletBzRuntime(MOD_ROOT, dvars)
                arrival.level.set_field("script", "nazi_zombie_sumpf")
                arrival.call(BZ_HOOKS_MOD, "bz_init")
                guest = _make_player(arrival, "2002", "Guest")
                arrival.call(BRIDGE_MOD, "restore_player_bz_state", guest, "nazi_zombie_sumpf")
                self.assertEqual(guest.get_field("bz_melee_slot"), slot)

    def test_four_player_coop_maxed_dvar_length_well_under_waw_limit(self) -> None:
        dvars = _make_enhanced_dvars()
        gsc = GauntletBzRuntime(MOD_ROOT, dvars)
        gsc.level.set_field("script", "nazi_zombie_factory")
        gsc.call(BZ_HOOKS_MOD, "bz_init")

        for idx in range(4):
            p = _make_player(gsc, f"9000000{idx}", f"Player{idx}", score=500000)
            gsc.call(BZ_HOOKS_MOD, "bz_on_player_connect", p)
            p.set_field("bz_class", "assassin")
            p.set_field("bz_pap_knife", True)
            p.set_field("bz_pap_bowie", True)
            p.set_field("bz_pap_cluster", True)
            p.set_field("bz_owns_war_club", True)
            p.set_field("bz_pap_war_club", True)
            p.set_field("bz_owns_bowie", True)
            p.set_field("bz_owns_portal_grenade", True)
            p.set_field("bz_melee_slot", "war_club")
            for pid in ("juggernog", "speed_cola", "double_tap", "quick_revive", "staminup", "mule_kick", "ap", "lightweight", "brawler"):
                self.assertTrue(gsc.call(BZ_STATE_MOD, "bz_try_buy_perk", p, pid).ok, pid)
                self.assertTrue(gsc.call(BZ_STATE_MOD, "bz_try_buy_perk_t2", p, pid).ok, pid)
            for aid in ("double_ammo", "lightweight_heavy", "second_chance", "blast_shield", "grenadier", "lucky"):
                self.assertTrue(gsc.call(BZ_STATE_MOD, "bz_try_buy_apex", p, aid).ok, aid)
            gsc.call(BRIDGE_MOD, "snapshot_player_bz_state", p, "nazi_zombie_factory")

        perm_dvar = dvars.get("gauntlet_bz_perm")
        perks_dvar = dvars.get("gauntlet_bz_perks")
        self.assertLess(len(perm_dvar), 350, f"gauntlet_bz_perm too long: {len(perm_dvar)}")
        self.assertLess(len(perks_dvar), 400, f"gauntlet_bz_perks too long: {len(perks_dvar)}")

    def test_gauntlet_perks_juggernog_restore_and_loss_preserve_titan_hp(self) -> None:
        dvars = _make_enhanced_dvars()
        gsc = GauntletBzRuntime(MOD_ROOT, dvars)
        gsc.level.set_field("script", "nazi_zombie_prototype")
        gsc.call(BZ_HOOKS_MOD, "bz_init")
        p = _make_player(gsc, "3001", "TitanPlayer", score=50000)
        gsc.call(BZ_HOOKS_MOD, "bz_on_player_connect", p)
        gsc.call(BZ_STATE_MOD, "bz_try_buy_class", p, "titan")
        gsc.call(BZ_CLASSES_MOD, "bz_class_apply", p, "titan")
        self.assertEqual(p.get_field("maxhealth"), 200)

        # Restoring carried Juggernog via _gauntlet_perks must compose to Titan 320 HP (not 160)
        gsc.call(GAUNTLET_PERKS_MOD, "apply_single_perk_to_player", p, "specialty_armorvest")
        self.assertEqual(p.get_field("maxhealth"), 320)
        self.assertEqual(p.get_field("health"), 320)

        # Losing carried Juggernog via _gauntlet_perks must drop Titan to 200 HP (not 100)
        gsc.call(GAUNTLET_PERKS_MOD, "handle_carried_perk_lost", p, "specialty_armorvest")
        self.assertEqual(p.get_field("maxhealth"), 200)

    def test_clear_run_state_and_stage_clear_menu_close_and_hud_lane_offset(self) -> None:
        dvars = _make_enhanced_dvars()
        dvars.set("gauntlet_bz_perm", "g_1=titan|pk|knife")
        dvars.set("gauntlet_bz_perks", "g_1=jg,su|jg|bs")
        dvars.set("gauntlet_bz_weapons", "g_1=ac:2,cr:0")
        dvars.set("gauntlet_bz_gear", "g_1=bt:2")
        dvars.set("gauntlet_bz_companions", "g_1=0,3")

        gsc = GauntletBzRuntime(MOD_ROOT, dvars)
        gsc.level.set_field("script", "nazi_zombie_prototype")
        gsc.call(BZ_HOOKS_MOD, "bz_init")

        # HUD lane offset shifts +18px when gauntlet_enabled == 1
        self.assertEqual(gsc.call(BZ_HOOKS_MOD, "bz_get_hud_lane_y", 14), 32)
        self.assertEqual(gsc.call(BZ_HOOKS_MOD, "bz_get_hud_lane_y", 68), 86)

        # Open station menu on a player, verify close_all_bz_station_menus closes it cleanly
        p = _make_player(gsc, "4001", "Shopper", score=10000)
        p.set_field("bz_station_open", True)
        p.set_field("bz_active_station_id", "perks")
        p.set_field("bz_active_station_menu", "bz_station_perks")
        closed = gsc.call(BRIDGE_MOD, "close_all_bz_station_menus")
        self.assertEqual(closed, 1)
        self.assertFalse(p.get_field("bz_station_open"))
        self.assertEqual(p.closed_menus, 1)

        # clear_run_state wipes all Base Zombies ledgers.
        gsc.call(GAUNTLET_STATE_MOD, "clear_run_state")
        self.assertEqual(dvars.get("gauntlet_bz_perm"), "")
        self.assertEqual(dvars.get("gauntlet_bz_perks"), "")
        self.assertEqual(dvars.get("gauntlet_bz_weapons"), "")
        self.assertEqual(dvars.get("gauntlet_bz_gear"), "")
        self.assertEqual(dvars.get("gauntlet_bz_companions"), "")

    def test_gauntlet_enabled_automatically_couples_enhanced_mode_gates(self) -> None:
        # ADR-0006: launching with gauntlet_enabled=1 alone (bz_* unset or 0) forces Enhanced Mode on.
        dvars = FakeDvarStore()
        dvars.set("gauntlet_enabled", "1")
        dvars.set("bz_enabled", "0")
        dvars.set("bz_perks_enabled", "0")
        dvars.set("bz_classes_enabled", "0")
        dvars.set("bz_pap_enabled", "0")
        dvars.set("bz_elements_enabled", "0")
        dvars.set("bz_companions_enabled", "0")
        gsc = GauntletBzRuntime(MOD_ROOT, dvars)
        # Pure gate predicates evaluate open immediately when gauntlet_enabled=1
        self.assertTrue(gsc.call(BZ_HOOKS_MOD, "bz_enabled"))
        self.assertTrue(gsc.call(BZ_HOOKS_MOD, "bz_perks_enabled"))
        self.assertTrue(gsc.call(BZ_HOOKS_MOD, "bz_classes_enabled"))
        self.assertTrue(gsc.call(BZ_HOOKS_MOD, "bz_pap_enabled"))
        self.assertTrue(gsc.call(BZ_HOOKS_MOD, "bz_elements_enabled"))
        self.assertTrue(gsc.call(BZ_HOOKS_MOD, "bz_companions_enabled"))
        # ensure_bz_dvars() (called on stage/map boot) persists the coupled dvars
        gsc.call(BZ_HOOKS_MOD, "ensure_bz_dvars")
        self.assertEqual(dvars.get("bz_enabled"), "1")
        self.assertEqual(dvars.get("bz_perks_enabled"), "1")
        self.assertEqual(dvars.get("bz_classes_enabled"), "1")
        self.assertEqual(dvars.get("bz_pap_enabled"), "1")
        self.assertEqual(dvars.get("bz_elements_enabled"), "1")
        self.assertEqual(dvars.get("bz_companions_enabled"), "1")
        self.assertTrue(gsc.call(BZ_HOOKS_MOD, "bz_companions_enabled"))

        # Classic Mode (gauntlet_enabled=0, bz_enabled=0) stays strictly disabled.
        classic_dvars = FakeDvarStore()
        classic_dvars.set("gauntlet_enabled", "0")
        classic_gsc = GauntletBzRuntime(MOD_ROOT, classic_dvars)
        classic_gsc.call(BZ_HOOKS_MOD, "ensure_bz_dvars")
        self.assertFalse(classic_gsc.call(BZ_HOOKS_MOD, "bz_enabled"))
        self.assertEqual(classic_dvars.get("bz_enabled"), "0")
        self.assertEqual(classic_dvars.get("bz_perks_enabled"), "0")
        self.assertEqual(classic_dvars.get("bz_companions_enabled"), "0")
        self.assertFalse(classic_gsc.call(BZ_HOOKS_MOD, "bz_companions_enabled"))

    def test_solo_and_coop_three_mode_gauntlet_menu_contracts(self) -> None:
        ui_dir = MOD_ROOT / "ui"
        self.assertEqual(verify_hud_menus.validate_ui_contracts(ui_dir), [])

        gauntlet_inc = (ui_dir / "gauntlet_menus.inc").read_text(encoding="latin1")
        bz_inc = (ui_dir / "bz_menus.inc").read_text(encoding="latin1")
        coop_menu = (ui_dir / "pc_gamesetup_coop.menu").read_text(encoding="latin1")

        # 1. Co-op Host Setup exposes the three direct choices with the original mode IDs.
        self.assertNotIn("BZ_COOP_SETUP_TOGGLE", bz_inc)
        self.assertNotIn("BZ_COOP_SETUP_TOGGLE", coop_menu)
        self.assertIn("GAUNTLET_COOP_SETUP_CHOICES", coop_menu)
        choices = re.findall(
            r'GAUNTLET_COOP_SETUP_CHOICE\(\s*(mode_\w+),\s*\d+,\s*(\d+),\s*"([^"]+)"',
            gauntlet_inc,
        )
        self.assertEqual(choices, [
            ("mode_classic", "0", "Classic Mode"),
            ("mode_enhanced", "1", "Enhanced Mode"),
            ("mode_gauntlet", "2", "Zombie Gauntlet"),
            ("mode_roguelite", "3", "Gauntlet Roguelite"),
        ])

        # 2. Retired Classic-vs-Enhanced Gauntlet split macros/labels are completely absent
        for forbidden in ("GAUNTLET_ENHANCED_SOLO_START_ACTION", "ENHANCED GAUNTLET", "Classic Gauntlet"):
            self.assertNotIn(forbidden, gauntlet_inc)

        # 3. Every Run reset / launch macro clears all 22 persisted Run dvars and keeps every
        #    quoted exec token safely below WaW 1.7's 1024-byte MAX_TOKEN_CHARS limit.
        all_persisted_run_dvars = (
            "gauntlet_active",
            "gauntlet_run_id",
            "gauntlet_pending_transition",
            "gauntlet_cycle",
            "gauntlet_stage",
            "gauntlet_cycle_order",
            "gauntlet_current_map",
            "gauntlet_announced_map",
            "gauntlet_start_round",
            "gauntlet_target_round",
            "gauntlet_total_rounds",
            "gauntlet_fresh_run",
            "gauntlet_player_points",
            "gauntlet_player_perks",
            "gauntlet_bz_perm",
            "gauntlet_bz_perks",
            "gauntlet_bz_weapons",
            "gauntlet_bz_gear",
            "gauntlet_bz_companions",
            "gauntlet_next_map",
            "gauntlet_next_display",
            "gauntlet_disconnected_players",
            "gauntlet_spectators",
            "gauntlet_lobby_status",
            "gauntlet_lobby_arrival",
            "gauntlet_world_state",
            "gauntlet_roguelite_last",
            "gauntlet_directive_last",
            "gauntlet_bounty_last",
            "gauntlet_boons",
        )
        clear_m = re.search(r"#define\s+GAUNTLET_CLEAR_RUN_STATE_EXEC\b.*?(?:\n\n|\Z)", gauntlet_inc, re.DOTALL)
        self.assertIsNotNone(clear_m)
        for dvar in all_persisted_run_dvars:
            self.assertRegex(clear_m.group(0), rf'setdvar {dvar} "[^"]*"')
        # The macro clears exactly what clear_run_state() clears, so a new Run dvar cannot miss it.
        state = (REPO_ROOT / "mod" / "maps" / "_gauntlet_state.gsc").read_text(encoding="ascii")
        cleared = set()
        for fn in ("clear_run_state", "clear_lobby_handoff_dvars"):
            body = re.search(rf"(?ms)^{fn}\(\)\n\{{\n(.*?)^\}}", state).group(1)
            cleared.update(re.findall(r'SetDvar\( "(\w+)"', body))
        self.assertEqual(cleared, set(all_persisted_run_dvars))
        self.assertEqual(set(re.findall(r"setdvar (\w+)", clear_m.group(0))), cleared)
        for macro in (
            "GAUNTLET_SOLO_START_ACTION",
            "GAUNTLET_CLASSIC_MODE_ACTION",
            "GAUNTLET_COOP_FRESH_LOCK_ACTION",
        ):
            with self.subTest(macro=macro):
                m = re.search(rf"#define\s+{macro}\b.*?(?:\n\n|\Z)", gauntlet_inc, re.DOTALL)
                self.assertIsNotNone(m, f"Missing {macro}")
                self.assertIn("GAUNTLET_CLEAR_RUN_STATE_EXEC", m.group(0))

        # Zero escaped quotes inside menu exec strings (linker_pc.exe strips backslashes, breaking UI_RunMenuScript).
        self.assertNotIn('\\"', gauntlet_inc, "Escaped quotes inside exec break WaW 1.7 linker_pc.exe menu actions")
        self.assertNotIn('\\"', bz_inc, "Escaped quotes inside exec break WaW 1.7 linker_pc.exe menu actions")

        coop_mode_m = re.search(r"#define\s+GAUNTLET_COOP_MODE_ACTION\b.*?(?:\n\n|\Z)", gauntlet_inc, re.DOTALL)
        self.assertIsNotNone(coop_mode_m)
        self.assertIn("GAUNTLET_CLEAR_RUN_STATE_EXEC", coop_mode_m.group(0))

        for quoted in re.findall(r'exec(?:OnDvarIntValue\s+\w+\s+\d+)?\s+"((?:\\.|[^"\\])*)"', gauntlet_inc):
            self.assertLess(len(quoted), 700, f"Menu exec token too close to 1024-byte WaW limit ({len(quoted)} chars)")

        # 4. Unified GAUNTLET_SOLO_START_ACTION and GAUNTLET_COOP_FRESH_LOCK_ACTION enable full Enhanced Mode
        for macro in ("GAUNTLET_SOLO_START_ACTION", "GAUNTLET_COOP_FRESH_LOCK_ACTION"):
            m = re.search(rf"#define\s+{macro}\b.*?(?:\n\n|\Z)", gauntlet_inc, re.DOTALL)
            self.assertIsNotNone(m)
            for token in (
                "set gauntlet_enabled 1",
                "set bz_enabled 1",
                "set bz_perks_enabled 1",
                "set bz_classes_enabled 1",
                "set bz_pap_enabled 1",
                "set bz_elements_enabled 1",
                "set bz_companions_enabled 1",
            ):
                self.assertIn(token, m.group(0))

        # 5. Staged stock menus expose single ZOMBIE GAUNTLET + single-map Enhanced Mode (zero ENHANCED GAUNTLET)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw_ui = root / "tools" / "raw" / "ui"
            raw_ui.mkdir(parents=True)
            (raw_ui / "main.menu").write_text(SYNTHETIC_STOCK_MAIN_MENU, encoding="latin1")
            (raw_ui / "levels.menu").write_text(SYNTHETIC_STOCK_LEVELS_MENU, encoding="latin1")
            (raw_ui / "xboxlive_lobby.menu").write_text(SYNTHETIC_STOCK_XBOXLIVE_LOBBY_MENU, encoding="latin1")
            (raw_ui / "systemlink_lobby.menu").write_text(SYNTHETIC_STOCK_SYSTEMLINK_LOBBY_MENU, encoding="latin1")

            stage_dir = root / "stage"
            stage_dir.mkdir(parents=True)
            verify_hud_menus.stage_patched_menus(root / "tools", stage_dir)
            build_mod.apply_bz_menu_patches(stage_dir)

            patched_main = (stage_dir / "ui" / "main.menu").read_text(encoding="latin1")
            patched_levels = (stage_dir / "ui" / "levels.menu").read_text(encoding="latin1")
            self.assertIn("ZOMBIE GAUNTLET", patched_main)
            self.assertIn("ENHANCED MODE", patched_main)
            self.assertNotIn("ENHANCED GAUNTLET", patched_main)
            self.assertIn("ZOMBIE GAUNTLET", patched_levels)
            self.assertIn("ENHANCED: DER RIESE", patched_levels)
            self.assertNotIn("ENHANCED GAUNTLET", patched_levels)

        # 6. Co-op Host Setup locks Game Type & Game Type Settings in Enhanced Mode and Gauntlet,
        #    and Enhanced Mode accept + queued Gauntlet accept enforce Nazi Zombies gametype.
        self.assertIn(
            'CHOICE_DVARLIST_VIS( \t\t1, "@MENU_GAME_TYPE"',
            coop_menu,
        )
        self.assertIn(
            "when( dvarInt( gauntlet_enabled ) == 0 && dvarInt( bz_enabled ) == 0 )",
            coop_menu,
        )
        self.assertIn(
            'CHOICE_DBUTTON_VIS( \t\t1, "@MENU_GAME_TYPE", when( dvarInt( gauntlet_enabled ) == 1 || dvarInt( bz_enabled ) == 1 ) )',
            coop_menu,
        )
        bz_accept_m = re.search(r"#define\s+BZ_COOP_ACCEPT_ACTION\b.*?(?:\n\n|\Z)", bz_inc, re.DOTALL)
        self.assertIsNotNone(bz_accept_m)
        for token in ("set ui_gametype zom", "set ui_netGametypeName zom", "set zombiemode 1", "set arcademode 0"):
            self.assertIn(token, bz_accept_m.group(0))

    def test_stale_run_restarts_on_any_selected_start_map_without_redirect(self) -> None:
        class RedirectRuntime(GauntletBzRuntime):
            def __init__(self, mod_root: Path, dvars: FakeDvarStore) -> None:
                super().__init__(mod_root, dvars)
                self.changelevel_calls: list[tuple[str, bool]] = []
                self.next_level_calls: list[str] = []
                self.exit_level_calls: list[bool] = []
                self.coop_game = False

            def _call_builtin(self, name_lower: str, args, line: int):
                if name_lower == "setdvar" and args and _waw_to_str(args[0]).lower() == "ui_mapname":
                    raise AssertionError("GSC must never call SetDvar('ui_mapname', ...) in WaW 1.7")
                if name_lower == "changelevel":
                    self.changelevel_calls.append((_waw_to_str(args[0]), bool(args[1]) if len(args) > 1 else False))
                    return True, UNDEFINED
                if name_lower == "setuinextlevel":
                    self.next_level_calls.append(_waw_to_str(args[0]))
                    return True, UNDEFINED
                if name_lower == "exitlevel":
                    self.exit_level_calls.append(bool(args[0]) if args else False)
                    return True, UNDEFINED
                return super()._call_builtin(name_lower, args, line)

            def call(self, module_path: str, func_name: str, *args):
                if self.normalize_module_key(module_path) == "maps/_utility" and func_name.lower() == "coopgame":
                    return self.coop_game
                return super().call(module_path, func_name, *args)

        # A stale Run restarts on the map actually selected, without redirecting.
        for coop in (False, True):
            for start in ("prototype", "asylum", "sumpf", "factory"):
                with self.subTest(coop=coop, start=start):
                    dvars = _make_enhanced_dvars()
                    dvars.set("gauntlet_active", "1")
                    dvars.set("gauntlet_run_id", "interrupted_run")
                    dvars.set("gauntlet_stage", "9")
                    dvars.set("gauntlet_pending_transition", "0")
                    dvars.set("gauntlet_current_map", "nazi_zombie_factory")
                    gsc = RedirectRuntime(MOD_ROOT, dvars)
                    gsc.coop_game = coop
                    current = "nazi_zombie_" + start
                    gsc.level.set_field("script", current)
                    gsc.call(GAUNTLET_MODE_MOD, "on_stage_init")
                    self.assertEqual(gsc.changelevel_calls, [])
                    self.assertEqual(gsc.exit_level_calls, [])
                    self.assertEqual(dvars.get("gauntlet_stage"), "1")
                    self.assertEqual(dvars.get("gauntlet_current_map"), current)
                    self.assertNotEqual(dvars.get("gauntlet_announced_map"), current)
                    self.assertEqual(dvars.get("gauntlet_active"), "1")

    def test_each_start_map_announces_stable_destination_across_real_state_handoffs(self) -> None:
        displays = {
            "nazi_zombie_prototype": "Nacht der Untoten",
            "nazi_zombie_asylum": "Verruckt",
            "nazi_zombie_sumpf": "Shi No Numa",
            "nazi_zombie_factory": "Der Riese",
        }
        class StageRuntime(GauntletBzRuntime):
            def call(self, module_path, func_name, *args):
                if self.normalize_module_key(module_path) == "maps/_utility" and func_name.lower() == "coopgame":
                    return False
                return super().call(module_path, func_name, *args)

        for start, rogue in ((m, flag) for m in displays for flag in (False, True)):
            with self.subTest(start=start, rogue=rogue):
                dvars = _make_enhanced_dvars()
                dvars.set("gauntlet_roguelite", str(int(rogue)))
                current = start
                run_id = None
                for number in range(1, 7):
                    # New runtime simulates a map load, retaining only host dvars.
                    rt = StageRuntime(MOD_ROOT, dvars)
                    rt.level.set_field("script", current)
                    rt.level.set_field("zombie_vars", GscArray())
                    rt.call(BZ_HOOKS_MOD, "bz_ensure_default_modules_registered")
                    rt.call(GAUNTLET_MODE_MOD, "on_stage_init")
                    state = rt.call(GAUNTLET_STATE_MOD, "load_run_state")
                    if run_id is None:
                        run_id = state.run_id
                    self.assertEqual(state.run_id, run_id)
                    self.assertEqual((state.stage, state.cycle), (number, (number - 1) // 4 + 1))
                    self.assertEqual(state.current_map, current)
                    announced = state.next_map
                    self.assertIn(announced, displays)
                    self.assertNotEqual(announced, current)
                    self.assertEqual(dvars.get("gauntlet_announced_map"), announced)
                    self.assertEqual(dvars.get("gauntlet_next_map"), "")
                    info = rt.level.get_field("gauntlet_stage_info")
                    self.assertEqual(info.next_display, displays[announced])
                    # The global HUD (visible to host and guest) uses the same stored roll.
                    badge = rt.level.get_field("gauntlet_hud_text")
                    directive = rt.level.get_field("gauntlet_directive_badge")
                    self.assertEqual(bool(directive), rogue and number >= 2)
                    bounty = rt.level.get_field("gauntlet_bounty")
                    self.assertEqual(bool(bounty), rogue and number >= 2)
                    if rogue and number >= 2:
                        self.assertNotEqual(bounty.id, dvars.get("gauntlet_bounty_last"))
                        rt.call(r"maps\_gauntlet_bounties", "bounty_close")
                        self.assertEqual(bounty.id, dvars.get("gauntlet_bounty_last"))
                    self.assertTrue(badge.endswith(f"C{state.cycle} S{number}{directive} | Next: {displays[announced]}"), badge)
                    self.assertLessEqual(len(badge), 48)
                    rt.call(GAUNTLET_MODE_MOD, "on_stage_init")  # accidental second init must not re-roll
                    self.assertEqual(dvars.get("gauntlet_announced_map"), announced)
                    next_state = rt.call(GAUNTLET_STATE_MOD, "advance_run_state", state,
                                         state.target_round - state.start_round + 1, state.target_round)
                    next_info = rt.call("maps\\_gauntlet_rules", "get_stage_info", next_state.stage,
                                        next_state.current_map, next_state.start_round, next_state.target_round)
                    rt.call(GAUNTLET_STATE_MOD, "set_lobby_handoff_dvars", next_info)
                    self.assertEqual(dvars.get("gauntlet_next_map"), announced)
                    self.assertEqual(dvars.get("gauntlet_next_display"), displays[announced])
                    self.assertEqual(dvars.get("gauntlet_pending_transition"), "1")
                    self.assertEqual(dvars.get("gauntlet_announced_map"), announced)
                    current = announced

    def test_init_high_round_chalk_hud_rounds_2_to_5_and_high_rounds(self) -> None:
        for start_round, exp_hud1_shader, exp_hud2_shader, exp_hud1_val, exp_hud2_destroyed in (
            (4, "hud_chalk_4", None, None, False),
            (5, "hud_chalk_5", None, None, False),
            (8, "hud_chalk_5", "hud_chalk_3", None, False),
            (10, "hud_chalk_5", "hud_chalk_5", None, False),
            (14, None, None, 14, True),
        ):
            with self.subTest(start_round=start_round):
                gsc = GauntletBzRuntime(MOD_ROOT, _make_enhanced_dvars())
                h1 = FakeHudElem(elem_id=1)
                h2 = FakeHudElem(elem_id=2)
                gsc.level.set_field("chalk_hud1", h1)
                gsc.level.set_field("chalk_hud2", h2)
                gsc.call(GAUNTLET_MODE_MOD, "init_high_round_chalk_hud", start_round)
                self.assertEqual(h1.shader, exp_hud1_shader or UNDEFINED)
                self.assertEqual(h2.shader, exp_hud2_shader or UNDEFINED)
                self.assertEqual(h1.value, UNDEFINED if exp_hud1_val is None else exp_hud1_val)
                self.assertEqual(h2.destroyed, exp_hud2_destroyed)


if __name__ == "__main__":
    unittest.main()
