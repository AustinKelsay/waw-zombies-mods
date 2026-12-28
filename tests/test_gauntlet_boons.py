"""Exercise the actual Boon ledger, menu responses, modifiers and stock trap injection."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_mod import TRAP_COOLDOWNS, patch_engineer_cooldown  # noqa: E402
from tests.waw_sim import BzGscRuntime, FakeDvarStore, FakeEntity, GscStruct, UNDEFINED

MOD = Path(__file__).resolve().parents[1] / "mod"
BOONS = r"maps\_gauntlet_boons"
HOOKS = r"maps\_bz_hooks"


class Boons(unittest.TestCase):
    def setUp(self):
        self.dv = FakeDvarStore()
        for name in ("gauntlet_enabled", "gauntlet_roguelite", "bz_enabled", "bz_perks_enabled"):
            self.dv.set(name, "1")
        self.g = BzGscRuntime(MOD, self.dv)
        self.g.legacy_noop_async = True
        self.host = FakeEntity("Host", ent_num=0)
        self.peer = FakeEntity("Guest", ent_num=1)
        self.g.players.extend([self.host, self.peer])
        self.stage(4)

    def stage(self, stage):
        state = GscStruct()
        state.set_field("stage", stage)
        state.set_field("cycle", (stage - 1) // 4 + 1)
        self.g.level.set_field("gauntlet_state", state)

    def call(self, fn, *args):
        return self.g.call(BOONS, "boon_" + fn, *args)

    def show(self, player, key):
        self.call("restore", player, key)
        self.call("prep", True)
        self.g.call_on(player, BOONS, "boon_show")
        return player.get_field("gauntlet_boon_open")

    def respond(self, player, response, menu="gauntlet_boons"):
        return self.g.call(HOOKS, "bz_on_menu_response_from_ui", player, menu, response)

    def test_regular_run_skips_boons(self):
        self.dv.set("gauntlet_roguelite", "0")
        self.call("earn", "host")
        self.assertEqual(self.dv.get("gauntlet_boons"), "")
        self.dv.set("gauntlet_boons", "host=1|0|0H|0")
        self.call("restore", self.host, "host")
        self.assertIs(self.host.get_field("gauntlet_boons"), UNDEFINED)

    def test_one_credit_per_stage_and_no_repeats(self):
        owned = "0"
        for stage in range(1, 7):
            self.stage(stage)
            self.call("earn", "host")
            self.call("earn", "host")
            self.assertEqual(self.call("load", "host").get_field("pending"), 1)
            offer = self.show(self.host, "host")
            cards = offer[1:]
            self.assertEqual(len(cards), min(3, 7 - stage))
            self.assertEqual(len(cards), len(set(cards)))
            self.assertFalse(set(cards) & set(owned))
            self.assertFalse(self.respond(self.host, "boon_" + str(len(cards) + 1)))
            self.assertTrue(self.respond(self.host, "boon_1"))
            owned += cards[0]
            self.assertEqual(self.host.get_field("gauntlet_boons"), owned)
            self.assertFalse(self.respond(self.host, "boon_1"))
            self.call("prep", False)
        self.stage(28)
        self.call("earn", "host")
        self.assertEqual(self.call("load", "host").get_field("pending"), 0)
        self.assertEqual(set(owned), set("0DSAHET"))

    def test_coop_credits_persist_independently_across_skip_timeout_and_reconnect(self):
        self.call("earn", "host")
        self.call("earn", "peer")
        host = self.show(self.host, "host")
        peer = self.show(self.peer, "peer")
        self.assertFalse(self.respond(self.peer, "boon_1", "bz_station_perks"))
        self.assertTrue(self.respond(self.peer, "boon_2", "-1"))
        self.assertTrue(self.respond(self.host, "boon_later"))
        self.assertFalse(self.respond(self.host, "boon_1"))
        self.call("prep", False)
        self.assertEqual(self.show(self.host, "host"), host)
        self.call("prep", False)
        self.assertFalse(self.respond(self.host, "boon_1"))
        self.stage(8)
        self.call("earn", "host")
        rejoined = FakeEntity("Host", ent_num=2)
        self.assertEqual(self.show(rejoined, "host"), host)
        self.assertTrue(self.respond(rejoined, "boon_3", "ui/scriptmenus/gauntlet_boons.menu"))
        self.assertEqual(self.call("load", "host").get_field("pending"), 1)
        self.assertEqual(self.call("load", "host").get_field("owned"), "0" + host[3])
        self.assertEqual(self.call("load", "peer").get_field("owned"), "0" + peer[2])
        self.assertEqual(self.call("load", "new").get_field("pending"), 0)

    def test_malformed_ledger_cannot_grant_duplicates(self):
        for raw in ("1|1|0DD|0", "1|1|0H|0HET", "1|1|0X|0", "1|7|0|0", "1|1|0|0TEHS"):
            self.dv.set("gauntlet_boons", "host=" + raw)
            self.call("restore", self.host, "host")
            self.assertEqual(self.host.get_field("gauntlet_boons"), "0")

    def test_station_racing_the_offer_delays_it_until_the_bottle_is_finished(self):
        self.dv.set("gauntlet_boons", "host=3|1|0|0DSA")
        waits = []

        def during_show(player, name, args):
            if name != "wait":
                return
            waits.append(args[0])
            self.assertFalse(player.opened_menus)
            if len(waits) == 2:  # labels sent, menu not yet opened
                player.set_field("bz_station_open", True)
            elif len(waits) == 3:
                player.set_field("bz_station_open", False)
                player.set_field("bz_drink", GscStruct())
            elif len(waits) == 4:
                player.set_field("bz_drink", UNDEFINED)
            self.assertLessEqual(len(waits), 4)

        self.g.async_driver = during_show
        self.assertEqual(self.show(self.host, "host"), "0DSA")
        self.assertEqual(len(waits), 4)
        self.assertEqual(self.host.opened_menus, ["gauntlet_boons"])
        self.assertTrue(self.respond(self.host, "boon_1"))
        self.assertEqual(self.call("load", "host").get_field("owned"), "0D")

    def test_rejoining_spectator_gets_the_offer_after_spawn_and_revive(self):
        self.dv.set("gauntlet_boons", "peer=3|1|0|0HET")
        self.peer.set_field("sessionstate", "spectator")  # still has positive health
        self.call("prep", True)
        self.call("restore", self.peer, "peer")
        self.assertTrue(self.peer.get_field("gauntlet_boon_queued"))
        waits = []

        def during_show(player, name, args):
            if name != "wait":
                return
            waits.append(args[0])
            self.assertFalse(player.opened_menus)
            self.assertLessEqual(len(waits), 4)
            if len(waits) == 2:
                self.assertNotIn("ui_gb_count", player.client_dvars)
                player.set_field("sessionstate", "playing")
            elif len(waits) == 3:  # starts reviving while the labels travel
                self.assertIn("ui_gb_count", player.client_dvars)
                player.set_field("reviveProgressBar", GscStruct())
            elif len(waits) == 4:
                player.set_field("reviveProgressBar", UNDEFINED)

        self.g.async_driver = during_show
        self.g.call_on(self.peer, BOONS, "boon_show")
        self.assertEqual(len(waits), 4)
        self.assertEqual(self.peer.opened_menus, ["gauntlet_boons"])
        self.assertEqual(self.peer.get_field("gauntlet_boon_open"), "0HET")

    def test_survivor_click_arriving_in_last_stand_waits_for_revival(self):
        ledger = "peer=3|1|0|0HET"
        self.dv.set("gauntlet_boons", ledger)
        self.assertEqual(self.show(self.peer, "peer"), "0HET")
        self.peer.set_field("health", 1)
        self.peer.set_field("revivetrigger", GscStruct())
        self.g.thread_intents.clear()
        self.assertFalse(self.respond(self.peer, "boon_1"))
        self.assertEqual(self.peer.get_field("health"), 1)
        self.assertEqual(self.dv.get("gauntlet_boons"), ledger)
        self.assertIs(self.peer.get_field("gauntlet_boon_open"), UNDEFINED)
        self.assertEqual(self.g.thread_intents, [(self.peer, "boon_show", [])])

        self.peer.set_field("revivetrigger", UNDEFINED)
        self.peer.set_field("health", 100)
        self.g.call_on(self.peer, BOONS, "boon_show")
        self.assertEqual(self.peer.get_field("gauntlet_boon_open"), "0HET")
        self.assertTrue(self.respond(self.peer, "boon_1"))
        self.assertEqual(self.peer.get_field("health"), 110)
        self.assertEqual(self.dv.get("gauntlet_boons"), "peer=3|0|0H|0")

    def test_reconnect_cannot_spend_two_saved_picks_in_one_prep(self):
        self.dv.set("gauntlet_boons", "peer=3|2|0|0DSA")
        self.assertEqual(self.show(self.peer, "peer"), "0DSA")
        self.assertTrue(self.respond(self.peer, "boon_2"))
        rejoined = FakeEntity("Guest", ent_num=2)
        self.g.players[1] = rejoined
        self.call("restore", rejoined, "peer")
        self.assertEqual(rejoined.get_field("gauntlet_boons"), "0S")
        self.assertIs(rejoined.get_field("gauntlet_boon_queued"), UNDEFINED)
        self.assertEqual(self.call("load", "peer").get_field("pending"), 1)

        self.call("prep", False)
        self.stage(5)
        self.call("prep", True)
        self.assertTrue(rejoined.get_field("gauntlet_boon_queued"))
        self.g.call_on(rejoined, BOONS, "boon_show")
        self.assertTrue(self.respond(rejoined, "boon_1"))
        self.assertEqual(self.call("load", "peer").get_field("pending"), 0)

    def test_modifiers_compose_and_remain_personal(self):
        self.dv.set("gauntlet_boons", "host=6|0|0DSAHET|0")
        self.call("restore", self.host, "host")
        self.assertEqual(self.host.get_field("maxhealth"), 110)
        self.assertAlmostEqual(self.host.get_field("bz_move_speed_scale"), 1.1)
        for player, scale in ((self.host, 1.1), (self.peer, 1.0)):
            self.assertEqual(self.g.call(HOOKS, "bz_points_modify", player, 100, "death", "", ""), int(100 * scale))
            self.assertEqual(self.g.call(HOOKS, "bz_points_modify", player, -50, "purchase", "", ""), -50)
            for loc in ("head", "helmet", "neck", "torso_upper"):
                damage = self.g.call(HOOKS, "bz_actor_damage_dispatch", FakeEntity("zombie"), player, player, 100,
                                     0, "MOD_RIFLE_BULLET", "test", (0, 0, 0), (0, 0, 0), loc, 0)
                self.assertEqual(damage, 100 if loc == "torso_upper" else int(100 * scale))
        for double, pap, base in ((False, False, 1), (True, False, 2), (False, True, 1.5), (True, True, 3)):
            for player, extra in ((self.host, 1.2), (self.peer, 1)):
                self.assertAlmostEqual(self.g.call(r"maps\_bz_rules", "bz_calc_reserve_ammo_mult", double, pap, player),
                                       base * extra)

    def test_engineer_shortens_only_the_post_shutdown_wait(self):
        for rel, seconds in TRAP_COOLDOWNS.items():
            stop = 'self waittill("leverUp");' if seconds == 45 else "self.zombie_dmg_trig trigger_off();"
            charge = r"who maps\_zombiemode_score::minus_to_player_score( self.zombie_cost );"
            raw = f"\t{charge}\r\n\twait(25);\r\n\t{stop}\r\n\twait({seconds});".encode()
            out = patch_engineer_cooldown(raw, rel).decode()
            self.assertIn(f"trap_cooldown = {seconds * .75};", out)
            self.assertIn(f"trap_cooldown = {seconds};", out)
            self.assertIn('IsSubStr( who.gauntlet_boons, "E" )', out)
            self.assertTrue(out.endswith(f"wait(25);\r\n\t{stop}\r\n\twait(trap_cooldown);"))
            with self.assertRaises(ValueError):
                patch_engineer_cooldown(raw + raw, rel)
