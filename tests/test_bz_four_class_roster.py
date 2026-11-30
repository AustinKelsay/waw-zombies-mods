"""Four-Class roster contracts (#126, Base Zombies ADR-0008).

Daredevil absorbs the full Assassin kit, Sapper and Assassin are retired, and carried-over
Class state migrates. Executes the real GSC through the synchronous WaW simulator.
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
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import generate_bz_weapon_models as bz_models  # noqa: E402
from tests.gsc_runtime import FakeDvarStore, GscRuntime, GscStruct, UNDEFINED  # noqa: E402
from tests.test_gauntlet_bz_integration import _make_enhanced_dvars, _make_player  # noqa: E402
from tests.waw_sim.domains.classes import BzClassesRuntime, ClassFakeEntity  # noqa: E402
from tests.waw_sim.domains.gauntlet import GauntletBzRuntime  # noqa: E402

BRIDGE_MOD = "maps\\_bz_gauntlet_bridge"
CLASSES_MOD = "maps\\_bz_classes"
HOOKS_MOD = "maps\\_bz_hooks"
RULES_MOD = "maps\\_bz_rules"
STATE_MOD = "maps\\_bz_state"

ROSTER = ["medic", "titan", "daredevil", "broker"]
PLAYER_CONTENTS = 16777216  # ClassFakeEntity default


class TestRosterCatalogAndMigration(unittest.TestCase):
    def setUp(self) -> None:
        self.gsc = GscRuntime(MOD_ROOT)

    def test_catalog_is_exactly_four_classes_at_7000(self) -> None:
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_class_ids").to_list(), ROSTER)
        for class_id in ROSTER:
            self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_class_price", class_id), 7000)
        for retired in ("sapper", "assassin"):
            self.assertFalse(self.gsc.call(RULES_MOD, "bz_is_valid_class", retired))
            self.assertIs(self.gsc.call(RULES_MOD, "bz_get_class_price", retired), UNDEFINED)
            self.assertIs(self.gsc.call(RULES_MOD, "bz_get_item_display_name", "class", retired), UNDEFINED)

    def test_retired_classes_cannot_be_bought_and_cost_nothing(self) -> None:
        player = GscStruct()
        player.set_field("score", 50000)
        for retired in ("sapper", "assassin"):
            res = self.gsc.call(STATE_MOD, "bz_try_buy_class", player, retired)
            self.assertEqual(res.status, "invalid_item")
        self.assertEqual(player.score, 50000)
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_class", player), "")

    def test_class_id_migration_table(self) -> None:
        cases = {
            "assassin": "daredevil", "ASSASSIN": "daredevil", "sapper": "", "Sapper": "",
            "medic": "medic", "titan": "titan", "daredevil": "daredevil", "broker": "broker",
            "": "", "-": "", "necromancer": "",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(self.gsc.call(RULES_MOD, "bz_migrate_class_id", raw), expected)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_migrate_class_id", UNDEFINED), "")

    def test_state_reader_migrates_and_writes_back_without_refund(self) -> None:
        for raw, expected in (("assassin", "daredevil"), ("sapper", ""), ("titan", "titan")):
            with self.subTest(raw=raw):
                player = GscStruct()
                player.set_field("score", 1234)
                self.gsc.call(STATE_MOD, "bz_state_init_player", player)
                player.set_field("bz_class", raw)
                self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_class", player), expected)
                self.assertEqual(player.bz_class, expected)
                self.assertEqual(player.score, 1234)

    def test_migrated_sapper_buys_the_next_class_as_a_first_pick(self) -> None:
        player = GscStruct()
        player.set_field("score", 7000)
        self.gsc.call(STATE_MOD, "bz_state_init_player", player)
        player.set_field("bz_class", "sapper")
        res = self.gsc.call(STATE_MOD, "bz_try_buy_class", player, "broker")
        self.assertEqual((res.status, res.previous_class, player.score), ("ok", "", 0))
        self.assertFalse(res.swapped)

    def test_daredevil_headshot_rule_is_five_times_and_retired_classes_get_nothing(self) -> None:
        def mult(class_id: str, headshot: bool) -> float:
            return self.gsc.call(
                RULES_MOD, "bz_calc_bullet_damage_mult", False, False, False, False, class_id, False, headshot
            )

        self.assertAlmostEqual(mult("daredevil", True), 5.0)
        self.assertAlmostEqual(mult("daredevil", False), 1.0)
        for other in ("medic", "titan", "broker", "assassin"):
            self.assertAlmostEqual(mult(other, True), 1.0)


class TestLedgerMigration(unittest.TestCase):
    """gauntlet_bz_perm strings written by a six-Class build."""

    def _restore(self, perm: str) -> tuple[GauntletBzRuntime, object, FakeDvarStore]:
        dvars = _make_enhanced_dvars()
        dvars.set("gauntlet_bz_perm", f"g_77={perm}")
        gsc = GauntletBzRuntime(MOD_ROOT, dvars)
        gsc.level.set_field("script", "nazi_zombie_sumpf")
        gsc.call(HOOKS_MOD, "bz_init")
        player = _make_player(gsc, "77", "Carried", score=4321)
        gsc.call(BRIDGE_MOD, "restore_player_bz_state", player, "nazi_zombie_sumpf")
        return gsc, player, dvars

    def test_assassin_loads_as_daredevil_with_gear_kept(self) -> None:
        gsc, player, dvars = self._restore("assassin|pc,wc|war_club")
        self.assertEqual(gsc.call(STATE_MOD, "bz_state_get_class", player), "daredevil")
        self.assertEqual(player.get_field("bz_active_class_applied"), "daredevil")
        self.assertTrue(player.get_field("bz_pap_cluster"))
        self.assertTrue(player.get_field("bz_owns_war_club"))
        self.assertEqual(player.get_field("score"), 4321)
        # The next snapshot rewrites the ledger in the new vocabulary.
        gsc.call(BRIDGE_MOD, "snapshot_player_bz_state", player, "nazi_zombie_sumpf")
        self.assertIn("g_77=daredevil|", dvars.get("gauntlet_bz_perm"))
        self.assertNotIn("assassin", dvars.get("gauntlet_bz_perm"))

    def test_sapper_loads_as_no_class_with_gear_kept_and_no_refund(self) -> None:
        gsc, player, dvars = self._restore("sapper|pc|knife")
        self.assertEqual(gsc.call(STATE_MOD, "bz_state_get_class", player), "")
        self.assertIn(player.get_field("bz_active_class_applied"), ("", UNDEFINED))
        self.assertTrue(player.get_field("bz_pap_cluster"))
        self.assertEqual(player.get_field("score"), 4321)
        gsc.call(BRIDGE_MOD, "snapshot_player_bz_state", player, "nazi_zombie_sumpf")
        self.assertIn("g_77=-|pc|knife", dvars.get("gauntlet_bz_perm"))

    def test_current_classes_round_trip_unchanged(self) -> None:
        gsc = GauntletBzRuntime(MOD_ROOT, _make_enhanced_dvars())
        for class_id in ROSTER:
            rec = gsc.call(BRIDGE_MOD, "parse_perm_record", f"{class_id}|-|knife")
            self.assertEqual(rec.get_field("class_id"), class_id)


class TestMergedDaredevil(unittest.TestCase):
    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.gsc = BzClassesRuntime(MOD_ROOT, self.dvars)
        self.p1 = ClassFakeEntity("PlayerOne", ent_num=0, origin=(0, 0, 64))
        self.p1.set_field("score", 100000)
        self.p1.give_weapon("thompson", make_current=True)
        self.gsc.players.append(self.p1)
        for gate in ("bz_enabled", "bz_perks_enabled", "bz_classes_enabled"):
            self.dvars.set(gate, "1")
        self.gsc.call(CLASSES_MOD, "bz_classes_register")
        self.gsc.call(HOOKS_MOD, "bz_pre_init")
        self.gsc.call(HOOKS_MOD, "bz_init")
        self.zombie = ClassFakeEntity("ZClose", ent_num=50, is_player=False, origin=(36, 0, 64))
        self.zombie.set_field("health", 1000)
        self.gsc.zombies.append(self.zombie)

    def _buy(self, class_id: str) -> None:
        self.gsc.call(HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", f"buy_class:{class_id}")

    def _hit(self, hit_loc: str, mod: str = "MOD_RIFLE_BULLET") -> int:
        return self.gsc.call(
            HOOKS_MOD, "bz_actor_damage_dispatch", self.zombie, self.p1, self.p1, 100, 0, mod,
            "thompson", UNDEFINED, UNDEFINED, hit_loc, 0,
        )

    def _ghost(self) -> None:
        self.p1.set_velocity(200, 0, 0)
        self.assertEqual(self.gsc.call(CLASSES_MOD, "bz_daredevil_ghost_tick", self.p1), 1)
        self.assertEqual(self.p1.contents, 0)

    def _assert_clean(self) -> None:
        self.assertEqual(self.p1.contents, PLAYER_CONTENTS)
        self.assertFalse(bool(self.p1.get_field("bz_daredevil_ghosting")))
        self.assertIs(self.p1.get_field("bz_orig_player_contents"), UNDEFINED)
        self.assertEqual(self.p1.get_field("bz_ghost_zombies").size, 0)
        self.assertEqual(self.zombie.contents, PLAYER_CONTENTS, "zombies never lose their contents")

    def test_equipping_daredevil_runs_the_movement_and_ghost_loops_side_by_side(self) -> None:
        before = len(self.gsc._threads)
        self._buy("daredevil")
        started = [entry[1] for entry in self.gsc._threads[before:]]
        self.assertIn("bz_daredevil_movement_loop", started)
        self.assertIn("bz_daredevil_ghost_loop", started)

    def test_merged_kit_boosts_jumps_and_multiplies_headshots(self) -> None:
        self._buy("daredevil")
        for loc in ("head", "helmet", "neck"):
            self.assertEqual(self._hit(loc), 500)
        self.assertEqual(self._hit("torso_upper"), 100)
        self.assertEqual(self._hit("torso_upper", "MOD_HEAD_SHOT"), 500)
        self.p1.on_ground = False
        self.p1.set_velocity(120, 0, 250)
        self.gsc.call(CLASSES_MOD, "bz_daredevil_movement_tick", self.p1)
        self.assertAlmostEqual(self.p1.velocity_calls[0][2], 499.6, delta=2.0)

    def test_movement_tick_and_ghost_tick_do_not_disturb_each_other(self) -> None:
        self._buy("daredevil")
        self._ghost()
        self.p1.on_ground = False
        self.p1.set_velocity(200, 0, 250)
        self.gsc.call(CLASSES_MOD, "bz_daredevil_movement_tick", self.p1)
        self.assertEqual(self.p1.contents, 0)
        self.assertTrue(self.p1.get_field("bz_daredevil_in_air"))
        self.gsc.call(CLASSES_MOD, "bz_daredevil_ghost_tick", self.p1)
        self.assertTrue(self.p1.get_field("bz_daredevil_in_air"))
        self.p1.set_velocity(0, 0, 0)
        self.gsc.call(CLASSES_MOD, "bz_daredevil_ghost_tick", self.p1)
        self._assert_clean()

    def _origin(self) -> tuple[float, ...]:
        return tuple(float(v) for v in self.p1.get_field("origin").to_list())

    def _airborne_over_zombie(self) -> None:
        self._buy("daredevil")
        self._ghost()
        self.p1.on_ground = False
        self.p1.set_origin(19, 0, 103)
        self.p1.set_velocity(200, 0, 100)
        self.gsc.call(CLASSES_MOD, "bz_daredevil_ghost_tick", self.p1)

    def test_jumping_over_a_zombie_never_moves_the_player_and_lands_cleanly(self) -> None:
        self._airborne_over_zombie()
        self.assertEqual(self._origin(), (19, 0, 103))
        self.assertEqual(self.p1.contents, 0, "still inside the zombie's body: stay slip-through")
        # Landed while still overlapping: the ground tick nudges once (36u clear) and restores.
        self.p1.on_ground = True
        self.p1.set_origin(19, 0, 64)
        self.p1.set_velocity(0, 0, 0)
        self.gsc.call(CLASSES_MOD, "bz_daredevil_ghost_tick", self.p1)
        self.assertEqual(self._origin(), (0, 0, 64))
        self._assert_clean()

    def test_leaving_a_zombie_behind_in_mid_air_restores_without_a_nudge(self) -> None:
        self._airborne_over_zombie()
        self.p1.set_origin(80, 0, 103)
        self.gsc.call(CLASSES_MOD, "bz_daredevil_ghost_tick", self.p1)
        self.assertEqual(self._origin(), (80, 0, 103))
        self._assert_clean()

    def test_teardown_in_mid_air_restores_contents_without_moving_the_player(self) -> None:
        self._airborne_over_zombie()
        self._buy("medic")
        self.assertEqual(self._origin(), (19, 0, 103))
        self._assert_clean()

    def test_a_jump_into_the_upper_body_slips_through_but_clearing_the_head_does_not(self) -> None:
        self._buy("daredevil")
        self.p1.on_ground = False
        self.p1.set_velocity(200, 0, 100)
        # 16u away, 50u up: 52u in 3D, but inside the zombie's 72u body height.
        self.p1.set_origin(20, 0, 114)
        self.assertEqual(self.gsc.call(CLASSES_MOD, "bz_daredevil_ghost_tick", self.p1), 1)
        self.p1.set_origin(20, 0, 137)
        self.assertEqual(self.gsc.call(CLASSES_MOD, "bz_daredevil_ghost_tick", self.p1), 0)
        self._assert_clean()

    def test_zombie_on_another_floor_never_nudges_the_player(self) -> None:
        self._buy("daredevil")
        self._ghost()
        below = ClassFakeEntity("ZBelow", ent_num=51, is_player=False, origin=(5, 0, -136))
        below.set_field("health", 1000)
        self.gsc.zombies.append(below)
        self.p1.set_velocity(0, 0, 0)
        start = self._origin()
        self.gsc.call(CLASSES_MOD, "bz_daredevil_ghost_tick", self.p1)
        self.assertEqual(self._origin(), start)
        self._assert_clean()

    def test_class_swap_clears_movement_and_ghost_state_for_every_target(self) -> None:
        for target in ("medic", "titan", "broker"):
            with self.subTest(target=target):
                self._buy("daredevil")
                self._ghost()
                self.p1.on_ground = False
                self.p1.set_velocity(200, 0, 250)
                self.gsc.call(CLASSES_MOD, "bz_daredevil_movement_tick", self.p1)
                self.gsc.call(CLASSES_MOD, "bz_daredevil_start_burst", self.p1)
                self._buy(target)
                self._assert_clean()
                for field in ("bz_daredevil_in_air", "bz_daredevil_boosted",
                              "bz_daredevil_burst_active", "bz_daredevil_slamming"):
                    self.assertFalse(self.p1.get_field(field), field)
                self.assertAlmostEqual(self.p1.get_field("bz_move_speed_scale"), 1.0)
                self.assertEqual(self._hit("head"), 100)
                # A straggling tick from the old Class cannot re-acquire slip-through or boost.
                self.p1.set_velocity(200, 0, 250)
                calls = len(self.p1.velocity_calls)
                self.gsc.call(CLASSES_MOD, "bz_daredevil_ghost_tick", self.p1)
                self.gsc.call(CLASSES_MOD, "bz_daredevil_movement_tick", self.p1)
                self._assert_clean()
                self.assertEqual(len(self.p1.velocity_calls), calls)

    def test_teardown_restores_contents_before_stopping_the_loops(self) -> None:
        self._buy("daredevil")
        self._ghost()
        at_notify: list[int] = []
        notifies = self.p1.notifies

        class Spy(list):
            def append(_self, event: str) -> None:  # noqa: N805
                if event == "bz_class_changed":
                    at_notify.append(self.p1.contents)
                list.append(_self, event)

        self.p1.notifies = Spy(notifies)
        self.gsc.call(CLASSES_MOD, "bz_class_teardown", self.p1, "daredevil")
        self.assertEqual(at_notify[0], PLAYER_CONTENTS)

    def test_down_respawn_disconnect_and_end_game_restore_contents(self) -> None:
        exits = {
            "down": lambda: self.gsc.call(HOOKS_MOD, "bz_on_player_downed", self.p1),
            "respawn": lambda: self.gsc.call(HOOKS_MOD, "bz_on_player_spawned", self.p1),
            "disconnect": lambda: self.gsc.call(CLASSES_MOD, "bz_class_on_disconnect", self.p1),
            "end_game": lambda: self.gsc.call(HOOKS_MOD, "bz_on_end_game"),
        }
        self._buy("daredevil")
        for name, leave in exits.items():
            with self.subTest(exit=name):
                self.gsc.call(HOOKS_MOD, "bz_on_player_spawned", self.p1)
                self._ghost()
                leave()
                self._assert_clean()

    def test_legacy_applied_assassin_state_tears_down_as_daredevil(self) -> None:
        """A live player whose raw field still says assassin migrates on read and can swap away cleanly."""
        self.p1.set_field("bz_class", "assassin")
        self.gsc.call(HOOKS_MOD, "bz_on_player_spawned", self.p1)
        self.assertEqual(self.p1.get_field("bz_active_class_applied"), "daredevil")
        self._ghost()
        self._buy("titan")
        self._assert_clean()


class TestRetirementIsComplete(unittest.TestCase):
    def test_no_sapper_reference_remains_in_mod(self) -> None:
        hits = [
            str(path.relative_to(REPO_ROOT))
            for path in sorted(MOD_ROOT.rglob("*"))
            if path.is_file() and re.search(rb"(?i)sapper|bz_trap_|bz_class_traps", path.read_bytes())
        ]
        self.assertEqual(hits, [])

    def test_assassin_survives_only_as_the_migration_key(self) -> None:
        hits = []
        for path in sorted(MOD_ROOT.rglob("*")):
            if path.is_file():
                for line in path.read_text(encoding="latin1").splitlines():
                    if re.search(r"(?i)assassin", line.split("//", 1)[0]):
                        hits.append((path.name, line.strip()))
        self.assertEqual(hits, [("_bz_rules.gsc", 'if ( id == "assassin" )')])

    def test_class_station_menu_lists_exactly_the_four_classes_and_the_merged_kit(self) -> None:
        menu = (MOD_ROOT / "ui" / "bz_station_class.menu").read_text(encoding="ascii")
        self.assertEqual(re.findall(r'scriptMenuResponse "buy_class:(\w+)"', menu), ROSTER)
        for prefix in ("btn", "desc", "stat"):
            self.assertEqual(re.findall(rf'"{prefix}_class_(\w+)"', menu)[:4], ROSTER)
        desc = re.search(r'"desc_class_daredevil".*?text\s+"([^"]+)"', menu, re.S).group(1)
        for part in ("4x jump", "slam", "Fall", "Sprint Burst", "5x headshot", "Slip-Through"):
            self.assertIn(part, desc)

    def test_hud_text_and_icon_exist_only_for_the_roster(self) -> None:
        gsc = BzClassesRuntime(MOD_ROOT, FakeDvarStore())
        for class_id in ROSTER:
            self.assertEqual(gsc.call(CLASSES_MOD, "bz_class_get_icon_shader", class_id), f"bz_icon_class_{class_id}")
            self.assertTrue(gsc.call(CLASSES_MOD, "bz_class_format_hud_text", class_id).startswith("CLASS: "))
        for retired in ("sapper", "assassin"):
            self.assertEqual(gsc.call(CLASSES_MOD, "bz_class_get_icon_shader", retired), "")
            self.assertEqual(gsc.call(CLASSES_MOD, "bz_class_format_hud_text", retired), "")

    def test_custom_asset_counts_drop_by_the_retired_assets(self) -> None:
        """Before (six Classes): 44 xmodels, 76 materials, 21 HUD icons. Lucky (#132) and Grenadier (#133) add one icon material each."""
        self.assertEqual(len(bz_models.ALL_CUSTOM_XMODELS), 42)
        self.assertEqual(len(bz_models.ALL_CUSTOM_MATERIALS), 72)
        self.assertEqual(len(bz_models.HUD_ICON_MATERIALS), 21)
        self.assertEqual([m.name for m in bz_models.build_all_meshes()].count("bz_sapper_trap_fire"), 0)
        self.assertEqual({s.name for s in bz_models.MATERIAL_SPECS}, set(bz_models.ALL_CUSTOM_MATERIALS))
        names = (*bz_models.ALL_CUSTOM_XMODELS, *bz_models.ALL_CUSTOM_MATERIALS)
        self.assertEqual([n for n in names if re.search(r"sapper|assassin|_trap_", n)], [])
        with tempfile.TemporaryDirectory() as tmp:
            spec = next(s for s in bz_models.MATERIAL_SPECS if s.name == "bz_icon_class_daredevil")
            self.assertTrue(bz_models.generate_material_textures(spec, Path(tmp)))


if __name__ == "__main__":
    unittest.main()
