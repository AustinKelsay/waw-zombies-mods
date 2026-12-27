"""Offline contracts for equipment and grenade carryover between Gauntlet Stages."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

from tests import test_gauntlet_stock_weapon_carryover as stock
from tests.gsc_runtime import GscArray, GscStruct, UNDEFINED
from tests.test_bz_pap import PapGscRuntime
from tests.test_gauntlet_bz_integration import BRIDGE_MOD, BZ_HOOKS_MOD, MOD_ROOT, _make_enhanced_dvars

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_mod  # noqa: E402

LEDGER = "gauntlet_bz_gear"
PAP_MOD = r"maps\_bz_pap"
BETTY = "mine_bouncing_betty"
MONKEY = "zombie_cymbal_monkey"
BETTY_MAPS = (stock.VERRUCKT, stock.SHI_NO, stock.DER_RIESE)
# Stands in for the per-map stock scripts the build points these at.
STOCK_GEAR = """
install( betties, monkeys )
{
	if ( betties ) { level.gauntlet_betty_setup_fn = ::betty_setup; }
	if ( monkeys ) { level.gauntlet_give_monkeys_fn = ::give_monkeys; }
}
betty_setup() { self GiveWeapon( "mine_bouncing_betty" ); self SetActionSlot( 4, "weapon", "mine_bouncing_betty" ); }
give_monkeys() { self GiveWeapon( "zombie_cymbal_monkey" ); self.monkey_watch = true; }
"""


class TestEquipmentCarryover(unittest.TestCase):
    # #398: Monkey Bombs are on every map (Der Riese's own scripts, maps\_bz_monkey's port elsewhere). A test
    # sets this False for a level the port never set up, where they are still parked.
    monkey_port = True

    def make_stage(self, dvars, map_name):
        runtime = stock.TestStockWeaponCarryover.make_stage(self, dvars, map_name)
        items = ["stielhandgranate", "molotov"]
        if map_name in BETTY_MAPS:
            items.append(BETTY)
        monkeys = map_name == stock.DER_RIESE or self.monkey_port
        if monkeys:
            items.append(MONKEY)
        for item in items:
            runtime.level.get_field("zombie_weapons").set_item(item, GscStruct())
        runtime.load_source_module("maps/test_gear", STOCK_GEAR)
        runtime.call("maps/test_gear", "install", map_name in BETTY_MAPS, monkeys)
        return runtime

    def add_player(self, runtime, guid="1"):
        player = stock.TestStockWeaponCarryover.add_player(self, runtime, guid=guid)
        player.give_weapon("stielhandgranate")
        return player

    def arrive(self, dvars, map_name):
        runtime = self.make_stage(dvars, map_name)
        player = self.add_player(runtime)
        self.assertTrue(runtime.call(BRIDGE_MOD, "restore_player_bz_state", player, map_name))
        for target, name, args in list(runtime.thread_intents):
            if "betty_setup" in name:
                target.give_weapon(BETTY)
        return runtime, player

    def seeded(self, ledger, map_name, perks="", perm=""):
        dvars = _make_enhanced_dvars()
        dvars.set(LEDGER, f"g_1={ledger}")
        if perks:
            dvars.set("gauntlet_bz_perks", perks)
        if perm:
            dvars.set("gauntlet_bz_perm", perm)
        runtime, player = self.arrive(dvars, map_name)
        return dvars, runtime, player

    def record(self, runtime, player):
        raw = runtime.call(BRIDGE_MOD, "encode_gear_record", player)
        return set(raw.split(",")) if raw else set()

    def test_counts_held_are_the_counts_carried(self) -> None:
        dvars = _make_enhanced_dvars()
        source = self.make_stage(dvars, stock.DER_RIESE)
        player = self.add_player(source)
        for weapon, clip in (("stielhandgranate", 3), (MONKEY, 1), (BETTY, 2)):
            player.give_weapon(weapon)
            player.weapon_clips = {**player.__dict__.get("weapon_clips", {}), weapon: clip}
        player.set_field("has_betties", 1)
        source.call(BRIDGE_MOD, "save_all_players_bz_state", stock.DER_RIESE)
        self.assertEqual(set(dvars.get(LEDGER).partition("=")[2].split(",")), {"fr:3", "mk:1", "bt:2"})
        _runtime, arrived = self.arrive(dvars, stock.DER_RIESE)
        self.assertEqual({w: arrived.weapon_clips[w] for w in ("stielhandgranate", MONKEY, BETTY)},
                         {"stielhandgranate": 3, MONKEY: 1, BETTY: 2})

    def test_betties_come_back_through_the_maps_own_script(self) -> None:
        for map_name in BETTY_MAPS:
            with self.subTest(map_name):
                dvars = _make_enhanced_dvars()
                dvars.set(LEDGER, "g_1=bt:2")
                runtime = self.make_stage(dvars, map_name)
                player = self.add_player(runtime)
                runtime.call(BRIDGE_MOD, "restore_player_bz_state", player, map_name)
                self.assertEqual(player.get_field("has_betties"), 1)
                self.assertEqual(len([1 for who, name, _a in runtime.thread_intents if who is player and "betty_setup" in name]), 1)
                self.assertEqual(player.weapon_clips[BETTY], 2)

    def test_monkeys_come_back_with_their_throw_watcher_on_every_map(self) -> None:
        # #398: no longer parked off Der Riese.
        for map_name in (stock.NACHT, stock.VERRUCKT, stock.SHI_NO, stock.DER_RIESE):
            with self.subTest(map_name):
                _dvars, _runtime, player = self.seeded("mk:2", map_name)
                self.assertIn(MONKEY, player.weapons)
                self.assertEqual(player.weapon_clips[MONKEY], 2)
                self.assertTrue(player.get_field("monkey_watch"))
                self.assertIn(self.status_line(player), (UNDEFINED, ""))

    def test_what_a_map_lacks_is_parked_and_returned_unchanged(self) -> None:
        dvars, runtime, player = self.seeded("mk:2,bt:1,fr:2", stock.NACHT)
        self.assertIn(MONKEY, player.weapons)
        self.assertNotIn(BETTY, player.weapons)
        self.assertIs(player.get_field("has_betties"), UNDEFINED)
        self.assertLessEqual({"mk:2", "bt:1"}, self.record(runtime, player))
        runtime.call(BRIDGE_MOD, "save_all_players_bz_state", stock.NACHT)
        _runtime, player = self.arrive(dvars, stock.SHI_NO)
        self.assertIn(BETTY, player.weapons)
        self.assertEqual(player.weapon_clips[MONKEY], 2)

    def test_without_the_port_monkeys_are_parked_and_returned_unchanged(self) -> None:
        self.monkey_port = False
        dvars, runtime, player = self.seeded("mk:2,bt:1,fr:2", stock.NACHT)
        self.assertEqual(player.weapons & {MONKEY, BETTY}, set())
        self.assertIs(player.get_field("has_betties"), UNDEFINED)
        self.assertLessEqual({"mk:2", "bt:1"}, self.record(runtime, player))
        runtime.call(BRIDGE_MOD, "save_all_players_bz_state", stock.NACHT)
        runtime, player = self.arrive(dvars, stock.SHI_NO)
        self.assertIn(BETTY, player.weapons)
        self.assertNotIn(MONKEY, player.weapons)
        runtime.call(BRIDGE_MOD, "save_all_players_bz_state", stock.SHI_NO)
        _runtime, player = self.arrive(dvars, stock.DER_RIESE)
        self.assertIn(MONKEY, player.weapons)
        self.assertEqual(player.weapon_clips[MONKEY], 2)

    def test_the_player_is_told_what_is_parked(self) -> None:
        _dvars, runtime, player = self.seeded("mk:2,bt:1", stock.NACHT)
        told = [args[0] for who, name, args in runtime.thread_intents if who is player and "bz_tell_after_spawn_in" in name]
        self.assertEqual(told, ["Not on this map: 1 Bouncing Betty kept for the next map"])
        self.monkey_port = False
        _dvars, runtime, player = self.seeded("mk:2,bt:1", stock.NACHT)
        told = [args[0] for who, name, args in runtime.thread_intents if who is player and "bz_tell_after_spawn_in" in name]
        self.assertEqual(told, ["Not on this map: 2 Monkey Bombs kept for the next map",
                                "Not on this map: 1 Bouncing Betty kept for the next map"])

    def test_the_parked_label_carries_the_count_and_where_it_comes_back(self) -> None:
        runtime = self.make_stage(_make_enhanced_dvars(), stock.NACHT)
        for code, count, label in (
            ("mk", 3, "3 Monkey Bombs kept for the next map"),
            ("mk", 1, "1 Monkey Bomb kept for the next map"),
            ("mk", 0, "0 Monkey Bombs kept for the next map"),
            ("bt", 2, "2 Bouncing Betties kept for the next map"),
            ("fr", 3, ""),
        ):
            with self.subTest(code=code, count=count):
                self.assertEqual(runtime.call(BRIDGE_MOD, "bz_gauntlet_parked_label", code, count), label)

    def status_line(self, player) -> str:
        return player.get_field("bz_perks_hud_text")

    def test_the_status_line_shows_parked_equipment(self) -> None:
        # #388: the spawn-in line alone was easy to miss, so the STATUS line under the badge keeps it on screen.
        _dvars, _runtime, player = self.seeded("bt:1,mk:2,fr:2", stock.NACHT)
        self.assertEqual(self.status_line(player), "STATUS: 1 Bouncing Betty kept for the next map")
        self.monkey_port = False
        _dvars, _runtime, player = self.seeded("bt:1,mk:2,fr:2", stock.NACHT)
        self.assertEqual(self.status_line(player),
                         "STATUS: 2 Monkey Bombs kept for the next map | 1 Bouncing Betty kept for the next map")
        _dvars, _runtime, player = self.seeded("mk:3", stock.SHI_NO)
        self.assertEqual(self.status_line(player), "STATUS: 3 Monkey Bombs kept for the next map")

    def test_the_status_line_is_quiet_where_everything_came_back(self) -> None:
        _dvars, _runtime, player = self.seeded("mk:2,bt:1", stock.DER_RIESE)
        self.assertIn(self.status_line(player), (UNDEFINED, ""))

    def test_the_status_line_drops_what_is_gone(self) -> None:
        self.monkey_port = False
        _dvars, runtime, player = self.seeded("mk:2", stock.NACHT)
        player.give_weapon("molotov")
        self.assertEqual(runtime.call(BRIDGE_MOD, "bz_gauntlet_parked_labels", player).to_list(), [])
        player.weapons.discard("molotov")
        player.set_field("gauntlet_parked_time", -1)  # a bleed-out respawn, a later frame
        runtime.call(BZ_HOOKS_MOD, "bz_on_player_spawned", player)
        self.assertEqual(self.status_line(player), "")

    def test_one_monkey_thrown_of_three_carries_two_round_the_cycle(self) -> None:
        # #388, #398: Der Riese -> Nacht (handed out, no parked line) -> Der Riese, with the count read from the clip.
        dvars = _make_enhanced_dvars()
        source = self.make_stage(dvars, stock.DER_RIESE)
        player = self.add_player(source)
        player.give_weapon(MONKEY)
        player.weapon_clips = {**player.__dict__.get("weapon_clips", {}), MONKEY: 2}
        source.call(BRIDGE_MOD, "save_all_players_bz_state", stock.DER_RIESE)
        self.assertIn("mk:2", dvars.get(LEDGER).partition("=")[2].split(","))
        runtime, player = self.arrive(dvars, stock.NACHT)
        self.assertEqual(player.weapon_clips[MONKEY], 2)
        self.assertIn(self.status_line(player), (UNDEFINED, ""))
        runtime.call(BRIDGE_MOD, "save_all_players_bz_state", stock.NACHT)
        self.assertIn("mk:2", dvars.get(LEDGER).partition("=")[2].split(","))
        _runtime, player = self.arrive(dvars, stock.DER_RIESE)
        self.assertEqual(player.weapon_clips[MONKEY], 2)

    def test_molotovs_trade_parked_monkeys_away(self) -> None:
        self.monkey_port = False
        _dvars, runtime, player = self.seeded("mk:2", stock.NACHT)
        player.give_weapon("molotov")
        record = self.record(runtime, player)
        self.assertFalse(any(token.startswith("mk") for token in record), record)
        self.assertTrue(any(token.startswith("mo") for token in record), record)

    def test_spending_a_replacement_cannot_bring_parked_monkeys_back(self) -> None:
        self.monkey_port = False
        for replacement, code in (("molotov", "mo"), (MONKEY, "mk")):
            with self.subTest(replacement=replacement):
                dvars, runtime, player = self.seeded("mk:2,bt:1", stock.NACHT)
                player.give_weapon(replacement)
                player.weapon_clips = {replacement: 1}
                # The disconnect cache samples the actual inventory every half second.
                self.assertIn(f"{code}:1", self.record(runtime, player))
                player.weapons.discard(replacement)
                runtime.call(BRIDGE_MOD, "save_all_players_bz_state", stock.NACHT)
                self.assertNotIn("mk:2", dvars.get(LEDGER))
                self.assertEqual(runtime.call(BRIDGE_MOD, "bz_gauntlet_parked_labels", player).to_list(),
                                 ["1 Bouncing Betty kept for the next map"])
                _runtime, arrived = self.arrive(dvars, stock.DER_RIESE)
                self.assertNotIn(MONKEY, arrived.weapons)
                self.assertEqual(arrived.weapon_clips[BETTY], 1)

    def test_a_player_who_leaves_mid_stage_keeps_the_record(self) -> None:
        class DisconnectRuntime(PapGscRuntime):
            def _exec_method(self, receiver, method, args, line):
                if method == "waittill" and args == ["disconnect"]:
                    self._current_self = UNDEFINED
                    return UNDEFINED
                return super()._exec_method(receiver, method, args, line)

        dvars, runtime, player = self.seeded("mk:2,bt:1", stock.NACHT)
        leaver = DisconnectRuntime(MOD_ROOT, dvars)
        leaver.level.set_field("script", stock.NACHT)
        leaver.players.append(player)
        leaver.call_on(player, r"maps\_gauntlet_mode", "watch_player_disconnect")
        self.assertLessEqual({"mk:2", "bt:1"}, set(dvars.get(LEDGER).partition("=")[2].split(",")))

    def test_used_up_betties_stay_owned(self) -> None:
        runtime = self.make_stage(_make_enhanced_dvars(), stock.SHI_NO)
        player = self.add_player(runtime)
        player.set_field("has_betties", 1)
        self.assertIn("bt:0", self.record(runtime, player))

    def test_dead_players_lose_it_and_downed_players_keep_it(self) -> None:
        runtime = self.make_stage(_make_enhanced_dvars(), stock.DER_RIESE)
        player = self.add_player(runtime)
        held = GscArray(["stielhandgranate", MONKEY])
        ammo = GscArray()
        for weapon, clip in (("stielhandgranate", 4), (MONKEY, 3)):
            counts = GscArray()
            counts.set_item("clip", clip)
            counts.set_item("stock", 0)
            ammo.set_item(weapon, counts)
        player.set_field("revivetrigger", GscStruct())
        player.set_field("weaponInventory", held)
        player.set_field("weaponAmmo", ammo)
        player.weapons.clear()
        player.give_weapon("zombie_colt", make_current=True)
        self.assertEqual(self.record(runtime, player), {"fr:4", "mk:3"})
        player.set_field("health", 0)
        self.assertEqual(self.record(runtime, player), set())

    def test_parked_gear_is_lost_to_a_bleed_out_but_not_to_the_restore_frame(self) -> None:
        self.monkey_port = False
        _dvars, runtime, player = self.seeded("mk:2", stock.NACHT)
        runtime.call(BZ_HOOKS_MOD, "bz_on_player_spawned", player)  # same frame as the restore
        self.assertIn("mk:2", self.record(runtime, player))
        player.set_field("gauntlet_parked_time", -1)
        runtime.call(BZ_HOOKS_MOD, "bz_on_player_spawned", player)
        self.assertNotIn("mk:2", self.record(runtime, player))

    def test_cluster_grenades_need_the_upgrade_and_replace_the_issued_frags(self) -> None:
        _dvars, _runtime, player = self.seeded("cl:3", stock.NACHT, perm="g_1=-|pc|knife")
        self.assertIn("bz_pap_cluster_grenade", player.weapons)
        self.assertNotIn("stielhandgranate", player.weapons)
        self.assertEqual(player.weapon_clips["bz_pap_cluster_grenade"], 3)
        _dvars, _runtime, player = self.seeded("cl:3", stock.NACHT)
        self.assertNotIn("bz_pap_cluster_grenade", player.weapons)
        self.assertIn("stielhandgranate", player.weapons)

    def test_the_engines_capitalised_frag_name_is_recognised(self) -> None:
        runtime = self.make_stage(_make_enhanced_dvars(), stock.NACHT)
        player = self.add_player(runtime)
        player.weapons.discard("stielhandgranate")
        self.assertFalse(runtime.call(BRIDGE_MOD, "bz_gauntlet_holds_gear", player, "fr"))
        player.weapons.add("Stielhandgranate")
        self.assertTrue(runtime.call(BRIDGE_MOD, "bz_gauntlet_holds_gear", player, "fr"))
        self.assertEqual(self.record(runtime, player), {"fr:0"})

    def test_grenadier_keeps_its_full_pools(self) -> None:
        _dvars, _runtime, player = self.seeded("fr:1", stock.NACHT, perks="g_1=-|-|gr")
        self.assertEqual(player.get_field("bz_grenade_totals").get_item("frag"), 8)

    def test_junk_tokens_are_ignored(self) -> None:
        runtime = self.make_stage(_make_enhanced_dvars(), stock.NACHT)
        raw = "fr:2,fr:4,zz:1,mo:-1,mk,bt:a,mo:1:9,bt:01"
        records = runtime.call(BRIDGE_MOD, "parse_gear_record", raw).to_list()
        self.assertEqual([(r.get_field("code"), r.get_field("clip")) for r in records], [("fr", 2)])

    def test_nothing_carried_leaves_the_issued_grenades_alone(self) -> None:
        _runtime, player = self.arrive(_make_enhanced_dvars(), stock.NACHT)
        self.assertIn("stielhandgranate", player.weapons)
        self.assertNotIn("stielhandgranate", player.__dict__.get("weapon_clips", {}))

    def test_four_full_loadouts_fit_one_dvar(self) -> None:
        dvars = _make_enhanced_dvars()
        runtime = self.make_stage(dvars, stock.DER_RIESE)
        for index in range(4):
            player = self.add_player(runtime, guid=f"7656119826385510{index}")
            for weapon in (MONKEY, BETTY, "bz_pap_cluster_grenade"):
                player.give_weapon(weapon)
        runtime.call(BRIDGE_MOD, "save_all_players_bz_state", stock.DER_RIESE)
        self.assertEqual(len(dvars.get(LEDGER).split(";")), 4)
        self.assertLess(len(dvars.get(LEDGER)), 512)


class TestEquipmentBuildHooks(unittest.TestCase):
    def test_each_map_points_at_its_own_stock_scripts_behind_the_gate(self) -> None:
        for map_name, betty, monkey in (
            (stock.NACHT, None, False),
            (stock.VERRUCKT, "= ::bouncing_betty_setup;", False),
            (stock.SHI_NO, r"= maps\nazi_zombie_sumpf_bouncing_betties::bouncing_betty_setup;", False),
            (stock.DER_RIESE, r"= maps\_zombiemode_betty::bouncing_betty_setup;", True),
        ):
            with self.subTest(map_name):
                source = b"main()\n{\n\tmaps\\_zombiemode::main();\n}\n"
                lines = build_mod.inject_map_hooks(source, map_name).decode("latin1").splitlines()
                betty_lines = [line for line in lines if "gauntlet_betty_setup_fn" in line]
                monkey_lines = [line for line in lines if "gauntlet_give_monkeys_fn" in line]
                self.assertEqual(len(betty_lines), 1 if betty else 0)
                self.assertEqual(len(monkey_lines), 1 if monkey else 0)
                for line in (*betty_lines, *monkey_lines):
                    self.assertIn(r"if ( maps\_bz_hooks::bz_enabled() )", line)
                if betty:
                    self.assertIn(betty, betty_lines[0])
                # #398: the other three maps run maps\_bz_monkey's port, named only from the gated late init.
                text = "\n".join(lines)
                late = text[text.index("bz_late_compiled_init()\n{"):]
                self.assertEqual(text.count(r"maps\_bz_monkey::"), 0 if monkey else 1)
                if not monkey:
                    self.assertIn(r"maps\_bz_monkey::bz_monkey_init();", late)


if __name__ == "__main__":
    unittest.main()
