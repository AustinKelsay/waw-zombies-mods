"""Gauntlet ADR-0005: shared Bounties and Stage-local Requisitions."""
import unittest
from pathlib import Path

from tests.waw_sim import BzGscRuntime, FakeDvarStore, FakeEntity, GscStruct, UNDEFINED

MOD = Path(__file__).resolve().parents[1] / "mod"
BOUNTY = r"maps\_gauntlet_bounties"
STATION = r"maps\_bz_stations"
HOOKS = r"maps\_bz_hooks"
STATE = r"maps\_bz_state"


def fields(**kwargs):
    value = GscStruct()
    for name, item in kwargs.items():
        value.set_field(name, item)
    return value


class StageEconomy(unittest.TestCase):
    def setUp(self):
        self.dv = FakeDvarStore()
        for gate in ("gauntlet_enabled", "gauntlet_roguelite", "bz_enabled", "bz_perks_enabled"):
            self.dv.set(gate, "1")
        self.g = BzGscRuntime(MOD, self.dv)
        self.g.legacy_noop_async = True
        self.g.call(HOOKS, "bz_ensure_default_modules_registered")
        self.p = FakeEntity("Host", ent_num=0)
        self.p.set_field("score", 50000)
        self.p.set_field("origin", (1, 2, 3))
        self.g.players.append(self.p)

    def start(self, name, cycle=1, stage=2):
        self.g.level.set_field("gauntlet_test_bounty", name)
        self.g.level.set_field("gauntlet_state", fields(cycle=cycle, stage=stage))
        self.g.call(BOUNTY, "bounty_start", stage, cycle, 13)
        return self.g.level.get_field("gauntlet_bounty")

    def test_survival_has_requisitions_but_no_bounty(self):
        self.dv.set("gauntlet_roguelite", "0")
        self.assertIs(self.start("elite_hunter", 2, 5), UNDEFINED)
        self.assertEqual(self.buy("apex_insurance"), "ok")
        self.assertEqual(self.buy("apex_insurance"), "stage_limit")
        self.g.call(STATE, "bz_state_on_player_downed", self.p, 2)
        self.assertEqual(self.buy("apex_insurance"), "ok")
        self.assertEqual(self.p.get_field("score"), 33000)
        self.assertEqual(self.buy("apex_insurance"), "stage_limit")

    def test_scale(self):
        for cycle, size, shots, melee, elite in [(1, 1, 40, 15, 3), (1, 4, 100, 39, 3),
                                                 (2, 1, 60, 20, 6), (3, 3, 120, 40, 6)]:
            for name, expected in zip(("sharpshooter", "close_quarters", "elite_hunter", "untouchable"),
                                      (shots, melee, elite, 1)):
                self.assertEqual(self.g.call(BOUNTY, "bounty_target", name, cycle, size), expected)
        self.assertEqual([self.g.call(BOUNTY, "bounty_reward", c) for c in (1, 2, 3, 4, 20)],
                         [1500, 2500, 3500, 4500, 4500])

    def test_roll(self):
        self.assertIs(self.start("sharpshooter", stage=1), UNDEFINED)
        for start, marked, count in [(7, True, 2), (8, True, 3), (11, False, 2), (12, False, 3)]:
            pool = self.g.call(BOUNTY, "bounty_pool", start, marked, "sharpshooter").to_list()
            self.assertNotIn("sharpshooter", pool)
            self.assertEqual(len(set(pool)), count)
            self.assertEqual("elite_hunter" in pool, count == 3)

    def test_kills(self):
        def kill(name, mod, loc, source="death"):
            return self.g.call(BOUNTY, "bounty_kill", name, source, mod, loc)
        for loc in ("helmet", "neck", "head"):
            self.assertTrue(kill("sharpshooter", "MOD_RIFLE_BULLET", loc))
        self.assertFalse(kill("sharpshooter", "MOD_RIFLE_BULLET", "head", "damage"))
        self.assertFalse(kill("sharpshooter", UNDEFINED, "head"))
        self.assertFalse(kill("close_quarters", UNDEFINED, UNDEFINED))
        self.assertTrue(kill("close_quarters", "MOD_MELEE", "none"))

    def test_late_join_and_flat_payment_once(self):
        b = self.start("close_quarters")
        guest = FakeEntity("Guest", ent_num=1)
        guest.set_field("score", 30)
        guest.set_field("is_in_laststand", True)
        self.g.players.append(guest)
        tokens = set()
        for _ in range(16):
            tokens.add(self.g.level.get_field("gauntlet_bounty_token"))
            self.g.call(HOOKS, "bz_points_modify", self.p, 100, "death", "MOD_MELEE", "none")
        self.assertLessEqual(len(tokens), 11)
        self.assertEqual(b.get_field("target"), 15)
        self.assertEqual(self.p.get_field("score"), 51500)
        self.assertEqual(guest.get_field("score"), 1530)
        self.assertIn("BOUNTY 14/15 MELEE KILLS", tokens)
        self.assertIn("BOUNTY DONE +1500", tokens)
        self.assertEqual(self.g.player_bold_prints, [
            (p, "BOUNTY COMPLETE: +1500 EACH") for p in (self.p, guest)
        ])
        self.g.call(BOUNTY, "bounty_round_start", 14)
        self.assertEqual(self.g.level.get_field("gauntlet_bounty_token"), "")

    def test_rejoining_guest_keeps_bounty_and_bonus_points_during_stock_score_init(self):
        self.check_join_rewards("541")

    def test_bounty_during_rejoin_claims_lan_balance_before_spawn(self):
        self.check_join_rewards("0")

    def check_join_rewards(self, saved_guid):
        mode = r"maps\_gauntlet_mode"
        state = r"maps\_gauntlet_state"
        self.start("untouchable")
        self.g.call(BOUNTY, "bounty_round_start", 13)
        guest = FakeEntity("Guest", ent_num=1)
        guest.set_field("guid", "541")
        guest.set_field("initialized", False)
        guest.set_field("sessionstate", "spectator")
        guest.set_field("score", 0)
        self.g.players.append(guest)
        self.g.call(state, "record_player_points", saved_guid, "Guest", 8500)
        self.g.level.set_field("gauntlet_stage_info", fields(start_round=13))
        self.g.level.set_field("round_number", 13)

        def during_join(_self, name, args):
            if name != "wait" or guest.get_field("initialized"):
                return
            self.g.call(BOUNTY, "bounty_round_end", 13)
            self.assertEqual(self.g.call(state, "get_recorded_player_points", "541", "Guest"), 10000)
            self.assertIs(self.g.call(state, "get_recorded_player_points", "542", "Guest"), UNDEFINED)
            self.g.call(r"maps\_bz_powerups", "bz_bonus_points_pay")
            # Stock finishes spawn setup after both rewards and resets its temporary balance.
            guest.set_field("score", 500)
            guest.set_field("initialized", True)

        self.g.async_driver = during_join
        self.g.call(mode, "apply_player_starting_points", guest, 13, "nazi_zombie_factory", True)
        self.assertEqual(self.p.get_field("score"), 52150)
        self.assertEqual(guest.get_field("score"), 10650)
        self.assertEqual(guest.get_field("score_total"), 10650)
        self.assertEqual(self.g.call(state, "get_recorded_player_points", "541", "Guest"), 10650)

    def test_untouchable(self):
        self.start("untouchable")
        self.g.call(BOUNTY, "bounty_round_start", 13)
        for n, (name, expected) in enumerate([("zombie_dog", 50000), ("zombie", 50000), ("other", 51500)], 13):
            ctx = fields(attacker=fields(animname=name), damage=20)
            self.g.call(BOUNTY, "bounty_hurt", self.p, ctx)
            self.g.call(BOUNTY, "bounty_round_end", n)
            self.assertEqual(self.p.get_field("score"), expected)
            self.g.call(BOUNTY, "bounty_round_start", n + 1)

    def test_untouchable_counts_volatile_burst_on_guest_only_if_damage_lands(self):
        guest = FakeEntity("Guest", ent_num=1)
        guest.set_field("score", 0)
        self.g.players.append(guest)
        self.start("untouchable")

        # A Volatile marks the victim during DoDamage without an attacker.
        # Stock difficulty scales the hit to 12 before the variant hook restores 40.
        def damage():
            return self.g.call_on(guest, HOOKS, "bz_player_damage_override", UNDEFINED, UNDEFINED,
                                  12, 0, "MOD_UNKNOWN", "none", UNDEFINED, UNDEFINED, "none", 0, 0)

        self.g.call(BOUNTY, "bounty_round_start", 13)
        guest.set_field("bz_variants_burst_dmg", 40)
        self.assertEqual(damage(), 40)
        guest.set_field("bz_variants_burst_dmg", UNDEFINED)
        self.g.call(BOUNTY, "bounty_round_end", 13)
        self.assertEqual([p.get_field("score") for p in self.g.players], [50000, 0])
        self.assertEqual(self.g.level.get_field("gauntlet_bounty_token"), "BOUNTY HIT - RETRY NEXT ROUND")

        self.g.call(BOUNTY, "bounty_round_start", 14)
        self.assertEqual(damage(), 12)  # Unrelated world damage.
        guest.set_field("bz_invuln_until", self.g.sim_time_ms + 2000)
        guest.set_field("bz_variants_burst_dmg", 40)
        self.assertEqual(damage(), 0)
        guest.set_field("bz_variants_burst_dmg", UNDEFINED)
        self.g.call(BOUNTY, "bounty_round_end", 14)
        self.assertEqual([p.get_field("score") for p in self.g.players], [51500, 1500])

    def test_guest_hit_invalidates_team_round_and_both_get_one_retry_payout(self):
        guest = FakeEntity("Guest", ent_num=1)
        guest.set_field("score", 0)
        self.g.players.append(guest)
        refresh = []
        self.g.level.set_field("bz_status_refresh_fn", self.g.register_py_callback(
            "refresh", lambda _, player: refresh.append(player)))
        self.start("untouchable")
        self.g.call(BOUNTY, "bounty_round_start", 13)
        refresh.clear()
        for damage in (0, 10, 20):
            ctx = fields(attacker=fields(animname="zombie"), damage=damage)
            self.g.call(BOUNTY, "bounty_hurt", guest, ctx)
            if not damage:
                self.assertEqual(refresh, [])
        self.assertEqual(refresh, [self.p, guest])
        self.assertEqual(self.g.level.get_field("gauntlet_bounty_token"), "BOUNTY HIT - RETRY NEXT ROUND")
        self.g.call(BOUNTY, "bounty_round_end", 13)
        self.assertEqual(self.g.player_bold_prints, [])
        self.g.call(BOUNTY, "bounty_round_start", 14)
        self.assertEqual(self.g.level.get_field("gauntlet_bounty_token"), "BOUNTY 0/1 HITLESS ROUND")
        self.assertEqual(refresh, [self.p, guest] * 2)
        for _ in range(2):
            self.g.call(BOUNTY, "bounty_round_end", 14)
        self.assertEqual([p.get_field("score") for p in self.g.players], [51500, 1500])
        self.assertEqual(refresh, [self.p, guest] * 3)

    def test_untouchable_drops_ammo_at_a_living_player_even_if_the_host_is_spectating(self):
        guest = FakeEntity("Guest", ent_num=1)
        guest.set_field("score", 0)
        guest.set_field("origin", (120, 240, 10))
        self.g.players.append(guest)
        self.p.set_field("sessionstate", "spectator")
        drops = []

        def drop(_self, origin, name):
            drops.append((origin, name))
            return GscStruct()

        self.g.level.set_field("bz_powerup_force_drop_fn", self.g.register_py_callback("drop", drop))
        self.start("untouchable")
        self.g.call(BOUNTY, "bounty_round_start", 13)
        self.g.call(BOUNTY, "bounty_round_end", 13)
        self.assertEqual(drops, [((120, 240, 10), "full_ammo")])
        self.assertEqual([p.get_field("score") for p in self.g.players], [51500, 1500])

    def buy(self, item):
        return self.g.call(STATION, "bz_stations_buy_requisition", self.p, item).get_field("status")

    def test_requisitions(self):
        self.assertEqual(self.buy("adrenaline"), "unavailable")
        self.start("untouchable")
        self.assertEqual(self.buy("adrenaline"), "cycle_locked")
        self.g.level.set_field("gauntlet_state", fields(cycle=2, stage=5))
        self.assertEqual(self.buy("bogus"), "invalid_item")
        self.g.level.set_field("bz_price_pct", 75)
        self.assertEqual(self.buy("adrenaline"), "ok")
        self.assertEqual(self.buy("adrenaline"), "stage_limit")
        self.assertEqual(self.p.get_field("score"), 44375)
        self.assertEqual(self.buy("apex_insurance"), "ok")
        self.assertEqual(self.p.get_field("score"), 40625)
        self.assertEqual(self.buy("supply_drop"), "unavailable")
        self.p.set_field("score", 100)
        self.assertEqual(self.buy("supply_drop"), "insufficient_points")
        self.assertEqual(self.p.get_field("score"), 100)

    def test_insurance_is_consumed_only_by_a_down(self):
        self.start("untouchable", 2, 5)
        for item in ("second_chance", "lucky"):
            self.g.call(STATE, "bz_try_buy_apex", self.p, item)
        self.assertEqual(self.buy("apex_insurance"), "ok")
        self.p.set_field("bz_second_chance_ready", False)
        self.g.call(STATE, "bz_state_on_player_downed", self.p, 2)
        self.assertFalse(self.p.get_field("bz_second_chance_ready"))
        self.assertTrue(self.g.call(STATE, "bz_state_has_apex", self.p, "lucky"))
        self.p.set_field("score", 11999)
        self.assertEqual(self.buy("apex_insurance"), "insufficient_points")
        self.g.call(STATE, "bz_state_on_player_downed", self.p, 2)
        self.assertFalse(self.g.call(STATE, "bz_state_has_apex", self.p, "lucky"))

    def test_stacking_and_companion_exclusion(self):
        self.start("sharpshooter", 2, 5)
        self.buy("adrenaline")
        z = FakeEntity("Zombie", ent_num=11, is_player=False)
        z.set_field("animname", "zombie")
        self.p.set_field("bz_titan_dmg_mult", 2)
        for companion, expected in [(False, 125), (True, 100)]:
            self.p.set_field("bz_companion_blow", companion)
            self.assertEqual(self.g.call(HOOKS, "bz_actor_damage_dispatch", z, self.p, self.p, 100, 0,
                                         "MOD_MELEE", "knife", UNDEFINED, UNDEFINED, "none", 0), expected)
            self.assertEqual(self.g.call(r"maps\_bz_elem_new", "bz_elem_new_apply_status_damage_mult",
                                         z, 100, "MOD_MELEE", "war_club", self.p, UNDEFINED), expected * 2)

    def test_shared_drop_limit_and_bad_request(self):
        self.start("sharpshooter", 2, 5)
        self.g.level.set_field("round_number", 20)
        drops = []

        def drop(_self, origin, name):
            drops.append(name)
            return GscStruct()

        self.g.level.set_field("bz_powerup_force_drop_fn", self.g.register_py_callback("drop", drop))
        other = FakeEntity("Guest", ent_num=1)
        other.set_field("score", 10000)
        other.set_field("origin", (10, 12, 13))
        self.g.players.append(other)
        first = self.g.call(STATION, "bz_stations_buy_requisition", self.p, "supply_drop")
        self.assertTrue(first.get_field("ok"))
        self.assertEqual(self.p.get_field("score"), 46000)
        self.p = other
        self.assertEqual(self.buy("supply_drop"), "round_limit")
        self.assertEqual(other.get_field("score"), 10000)
        self.g.level.set_field("round_number", 21)
        self.assertEqual(self.buy("supply_drop"), "ok")
        self.assertEqual(other.get_field("score"), 6000)
        self.assertEqual(drops, ["full_ammo", "full_ammo"])
        self.assertFalse(self.g.call(STATION, "bz_stations_menu_sells_category", "bz_station_perks", "requisition"))

    def test_elite_hunter_ignores_normal_score_awards(self):
        b = self.start("elite_hunter")
        self.g.call(HOOKS, "bz_points_modify", self.p, 200, "death")
        self.g.call(HOOKS, "bz_points_modify", self.p, 100, "death", "MOD_MELEE", "head")
        self.assertEqual(b.get_field("progress"), 0)
        for _ in range(4):
            self.g.call(BOUNTY, "bounty_elite", self.p)
        self.assertEqual((b.get_field("progress"), self.p.get_field("score")), (3, 51500))

    def test_no_companion_credit_or_extra_elite_credit(self):
        b = self.start("sharpshooter")
        self.p.set_field("bz_companion_blow_kills", 0)
        for muted in (True, False):
            self.p.set_field("bz_companion_blow", muted)
            self.g.call(HOOKS, "bz_points_modify", self.p, 100, "death", "MOD_RIFLE_BULLET", "head")
        self.g.call(HOOKS, "bz_points_modify", self.p, 200, "death")
        self.assertEqual(b.get_field("progress"), 1)
        self.g.level.set_field("gauntlet_stage_cleared", True)
        self.g.call(HOOKS, "bz_points_modify", self.p, 100, "death", "MOD_RIFLE_BULLET", "neck")
        self.assertEqual(b.get_field("progress"), 1)

    def test_insured_down_through_perk_hooks(self):
        self.start("sharpshooter", 2, 5)
        self.g.call(STATE, "bz_try_buy_perk", self.p, "juggernog")
        self.g.call(STATE, "bz_try_buy_apex", self.p, "lucky")
        self.p.set_field("bz_lucky_bonus", 1)
        self.assertTrue(self.g.call(STATE, "bz_state_has_perk", self.p, "juggernog"))
        self.assertEqual(self.buy("adrenaline"), "ok")
        self.assertEqual(self.buy("apex_insurance"), "ok")
        self.g.call(HOOKS, "bz_on_player_downed", self.p)
        self.assertFalse(self.g.call(STATE, "bz_state_has_perk", self.p, "juggernog"))
        self.assertTrue(self.g.call(STATE, "bz_state_has_apex", self.p, "lucky"))
        self.assertEqual(self.p.get_field("bz_lucky_bonus"), 1)
        self.assertTrue(self.p.get_field("gauntlet_adrenaline"))
        self.assertFalse(self.p.get_field("gauntlet_insured"))
        self.g.call(HOOKS, "bz_on_player_downed", self.p)
        self.assertFalse(self.g.call(STATE, "bz_state_has_apex", self.p, "lucky"))
        self.assertEqual(self.p.get_field("bz_lucky_bonus"), 0)

    def test_expiry_remembers_id_without_paying(self):
        self.start("sharpshooter")
        self.g.call(BOUNTY, "bounty_close")
        self.assertEqual(self.dv.get("gauntlet_bounty_last"), "sharpshooter")
        self.assertEqual(self.p.get_field("score"), 50000)
        self.assertTrue(any("event=expired" in row for row in self.g.emitted_events))

    def test_four_player_sharpshooter_pays_once_at_finisher(self):
        drops = []

        def drop(_self, origin, name):
            drops.append((origin, name))
            return GscStruct()

        self.g.level.set_field("bz_powerup_force_drop_fn", self.g.register_py_callback("drop", drop))
        for slot in range(1, 4):
            guest = FakeEntity(f"Guest{slot}", ent_num=slot)
            guest.set_field("score", 0)
            guest.set_field("origin", (slot, 50, 10))
            self.g.players.append(guest)
        b = self.start("sharpshooter", cycle=4, stage=13)
        self.assertEqual(b.get_field("target"), 150)
        tokens = set()
        for i in range(151):
            tokens.add(self.g.level.get_field("gauntlet_bounty_token"))
            self.g.call(HOOKS, "bz_points_modify", self.g.players[i % 4], 100, "death", "MOD_PISTOL_BULLET", "head")
        self.assertEqual(len(tokens), 11)
        self.assertIn("BOUNTY 149/150 HEADSHOTS", tokens)
        self.assertIn("BOUNTY DONE +4500", tokens)
        self.assertEqual(self.g.player_bold_prints, [
            (p, "BOUNTY COMPLETE: +4500 EACH + MAX AMMO") for p in self.g.players
        ])
        self.assertEqual([p.get_field("score") for p in self.g.players], [54500, 4500, 4500, 4500])
        self.assertEqual(drops, [((1, 50, 10), "full_ammo")])
        self.assertEqual(sum("|BOUNTY_PAID|" in e for e in self.g.emitted_events), 4)
