"""Offline contracts for Elites: the Brute tracer, the director and the Charger (Base Zombies ADR-0015, #106, #360,
#361, #362).

Worked examples come from the approved spec (#106, operator decisions 2026-12-10), not from the module.
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_mod  # noqa: E402
from waw_harness import bridge  # noqa: E402
from tests.gsc_runtime import FakeDvarStore, GscArray, GscStruct, UNDEFINED
from tests.test_bz_variants import (
    DER_RIESE,
    HOOKS,
    MOD_ROOT,
    NACHT,
    SHI_NO_NUMA,
    VARIANTS,
    VERRUCKT,
    VariantCase,
    entity,
    stock_zombie,
    vec,
)
from tests.waw_sim import BuiltinRegistry, BzGscRuntime, FakeEntity

REPO_ROOT = Path(__file__).resolve().parent.parent
BRUTE = "elite_brute"
CHARGER = "elite_charger"
VOLATILE = "elite_volatile"

# Solo Brute health at rounds 12 / 18 / 24 / 30 from the spec's table (4x stock round health).
BRUTE_SOLO_HEALTH = {12: 5052, 18: 8932, 24: 15812, 30: 28000}


class EliteCase(VariantCase):
    def brute(self):
        return self.gsc.call(VARIANTS, "bz_variants_get", BRUTE)

    def call(self, name, *args):
        return self.gsc.call(VARIANTS, name, *args)

    def fresh_zombie(self, origin=(0, 0, 0), health=165) -> FakeEntity:
        z = stock_zombie(origin)
        z.set_field("health", health)
        z.set_field("maxhealth", health)
        z.set_field("zombie_move_speed", "sprint")
        self.world.ai.append(z)
        return z

    def ordinary_round(self, round_num: int, zombie_total: int) -> None:
        flags = GscArray()
        flags.set_item("dog_round", False)
        self.level.set_field("flag", flags)
        self.level.set_field("round_number", round_num)
        self.level.set_field("zombie_total", zombie_total)

    def promote(self, round_num: int = 12, origin=(400, 0, 0)):
        self.init()
        self.ordinary_round(round_num, 10)
        z = self.fresh_zombie(origin)
        rec = self.call("bz_variants_promote", z, BRUTE, round_num)
        return z, rec


class TestEliteSchedule(EliteCase):
    def test_count_table(self) -> None:
        # min( cap, 1 + floor( ( round - 12 ) / 6 ) ); cap 3 for 1-2 players, 4 for 3-4.
        cases = {
            (1, 1): 0, (11, 1): 0, (11, 4): 0,
            (12, 1): 1, (17, 1): 1, (17, 4): 1,
            (18, 1): 2, (23, 2): 2,
            (24, 1): 3, (29, 4): 3,
            (30, 1): 3, (30, 2): 3, (30, 3): 4, (30, 4): 4,
            (40, 2): 3, (40, 4): 4,
        }
        for (round_num, players), want in cases.items():
            with self.subTest(round=round_num, players=players):
                self.assertEqual(self.call("bz_variants_elite_count", round_num, players, False, True), want)
        for round_num in range(1, 41):
            for players in range(1, 5):
                with self.subTest(round=round_num, players=players, dog_round=True):
                    self.assertEqual(self.call("bz_variants_elite_count", round_num, players, True, True), 0)
                    self.assertEqual(self.call("bz_variants_elite_count", round_num, players, False, False), 0)

    def test_skip_reasons(self) -> None:
        reason = lambda *a: self.call("bz_variants_elite_skip_reason", *a)  # noqa: E731
        # Gauntlet and Enhanced use the same map and round gates.
        for map_name in (NACHT, VERRUCKT, SHI_NO_NUMA, DER_RIESE, "kinodertoten"):
            with self.subTest(map=map_name):
                self.assertEqual(reason(True, 12, map_name, False), "")
                self.assertEqual(reason(True, 30, map_name, False), "")
                self.assertEqual(reason(False, 12, map_name, False), "classic")
                self.assertEqual(reason(True, 11, map_name, False), "round")
                self.assertEqual(reason(True, 12, map_name, True), "dog_round")
        self.assertEqual(reason(True, 12, "nazi_zombie_custom", False), "map")
        self.assertEqual(reason(True, 12, UNDEFINED, False), "map")

    def test_kinds_differ_while_they_last(self) -> None:
        ids = self.call("bz_variants_elite_ids").to_list()
        self.assertEqual(ids, [BRUTE, CHARGER, VOLATILE])
        for seed in (0, 1, 7, 65536, 123456):
            for n in range(1, 5):
                kinds = self.call("bz_variants_elite_kinds", n, seed).to_list()
                self.assertEqual(len(kinds), n)
                self.assertTrue(set(kinds) <= set(ids))
                first = kinds[: len(ids)]
                self.assertEqual(len(set(first)), len(first), (seed, n, kinds))
        # Three kinds: a round of three Elites has one of each; a fourth repeats one.
        for seed in range(40):
            self.assertEqual(sorted(self.call("bz_variants_elite_kinds", 3, seed).to_list()), [BRUTE, CHARGER, VOLATILE])
        # Seeds spread like RandomInt( 65537 )'s (below 873 the first draw of three is always the third kind).
        drawn = {self.call("bz_variants_elite_kinds", 1, seed).to_list()[0] for seed in range(1000, 65537, 997)}
        self.assertEqual(drawn, {BRUTE, CHARGER, VOLATILE})
        self.assertEqual(self.call("bz_variants_elite_kinds", 3, 5).to_list(), self.call("bz_variants_elite_kinds", 3, 5).to_list())

    def test_thresholds_spread_through_the_round(self) -> None:
        # ceil( i x total / ( n + 1 ) ): 36 solo zombies at round 12 -> mid-round at 18.
        self.assertEqual(self.call("bz_variants_elite_thresholds", 36, 1).to_list(), [18])
        self.assertEqual(self.call("bz_variants_elite_thresholds", 37, 1).to_list(), [19])
        self.assertEqual(self.call("bz_variants_elite_thresholds", 36, 3).to_list(), [9, 18, 27])
        self.assertEqual(self.call("bz_variants_elite_thresholds", 10, 3).to_list(), [3, 5, 8])
        self.assertEqual(self.call("bz_variants_elite_thresholds", 50, 4).to_list(), [10, 20, 30, 40])
        self.assertEqual(self.call("bz_variants_elite_thresholds", 0, 1).to_list(), [1])


class TestBruteRow(EliteCase):
    def test_brute_row(self) -> None:
        v = self.brute()
        want = {
            "id": BRUTE, "tier": "elite", "kind": "brute", "animname": "zombie", "min_round": 12, "count_step": 6,
            "health_mult": 4, "extra_player_pct": 25, "min_health": 2000, "hit_mult": 1.5, "armour_body_pct": 50,
            "rate_mult": 1, "bounty": 200, "kill_points": 200, "stall_ms": 20000, "callout": "BRUTE",
            "fx_name": "bz_elite_brute", "fx_path": "env/electrical/fx_elec_short_oneshot", "fx_tag": "J_SpineUpper",
            "fx_period_ms": 1500,
        }
        for field, value in want.items():
            with self.subTest(field=field):
                self.assertEqual(v.get_field(field), value)
        self.assertEqual(self.gsc.call(VARIANTS, "bz_variants_get", "pack_leader").get_field("tier"), "boss")
        self.assertIs(self.gsc.call(VARIANTS, "bz_variants_get", "elite_nothing"), UNDEFINED)

    def test_health_per_round_and_players(self) -> None:
        v = self.brute()
        for round_num, hp in BRUTE_SOLO_HEALTH.items():
            with self.subTest(round=round_num):
                self.assertEqual(self.call("bz_variants_calc_health", v, round_num, 1), hp)
        # +25% per player past the first: 5,052 x 1.25 / 1.5 / 1.75.
        self.assertEqual(self.call("bz_variants_calc_health", v, 12, 2), 6315)
        self.assertEqual(self.call("bz_variants_calc_health", v, 12, 3), 7578)
        self.assertEqual(self.call("bz_variants_calc_health", v, 12, 4), 8841)
        # At least 2,000, and never past 2^31.
        self.assertEqual(self.call("bz_variants_calc_health", v, 1, 1), 2000)
        self.assertLess(self.call("bz_variants_calc_health", v, 200, 4), 2 ** 31)


class TestBruteDamage(EliteCase):
    def pct(self, mod, loc, weapon="zombie_colt"):
        return self.call("bz_variants_elite_damage_mult", self.brute(), mod, loc, weapon)

    def test_armour_by_hit_location_and_means_of_death(self) -> None:
        for mod in ("MOD_PISTOL_BULLET", "MOD_RIFLE_BULLET"):
            for loc in ("torso_upper", "torso_lower", "left_arm_upper", "right_leg_lower", "none"):
                with self.subTest(mod=mod, loc=loc):
                    self.assertEqual(self.pct(mod, loc), 50)
            for loc in ("head", "helmet", "neck"):
                with self.subTest(mod=mod, loc=loc):
                    self.assertEqual(self.pct(mod, loc), 100)
        for mod in ("MOD_HEAD_SHOT", "MOD_MELEE", "MOD_GRENADE", "MOD_GRENADE_SPLASH", "MOD_EXPLOSIVE",
                    "MOD_PROJECTILE", "MOD_PROJECTILE_SPLASH", "MOD_BURNED", "MOD_UNKNOWN"):
            with self.subTest(mod=mod):
                self.assertEqual(self.pct(mod, "torso_upper"), 100)
        pack_leader = self.gsc.call(VARIANTS, "bz_variants_get", "pack_leader")
        self.assertEqual(self.call("bz_variants_elite_damage_mult", pack_leader, "MOD_RIFLE_BULLET", "torso_upper", "x"), 100)

    def test_armour_plan_on_a_hit_already_dealt(self) -> None:
        plan = lambda *a: self.call("bz_variants_elite_armour_plan", *a)  # noqa: E731
        # A plain 100 body shot: 50 stays dealt, 50 comes back.
        p = plan(50, 100, 100, 100)
        self.assertEqual((p.get_field("dealt"), p.get_field("taken"), p.get_field("bonus_delta"), p.get_field("refund")), (100, 50, 0, 50))
        # Another hook tripled it (top-up 200 on 100): armoured it deals 150, so the top-up shrinks to 50.
        p = plan(50, 100, 100, 300)
        self.assertEqual((p.get_field("dealt"), p.get_field("taken"), p.get_field("bonus_delta"), p.get_field("refund")), (300, 150, -150, 0))
        # Stock's own callback already added 20 on top of the engine's 100.
        p = plan(50, 100, 120, 100)
        self.assertEqual((p.get_field("taken"), p.get_field("refund")), (60, 60))
        # A full-damage hit is untouched.
        p = plan(100, 100, 100, 300)
        self.assertEqual((p.get_field("taken"), p.get_field("bonus_delta"), p.get_field("refund")), (300, 0, 0))

    def hit(self, z, mod, loc, base, final_mult=1.0):
        ctx = GscStruct()
        for k, v in (("zombie", z), ("attacker", self.p1), ("base_damage", base), ("damage", base),
                     ("damage_mult", final_mult), ("bonus_damage", 0), ("instant_kill", False),
                     ("mod", mod), ("weapon", "zombie_colt"), ("hit_loc", loc)):
            ctx.set_field(k, v)
        # The engine has already dealt the hit when the dispatch runs.
        z.set_field("health", z.get_field("health") - base)
        z.set_field("bz_stock_dealt", base)
        self.gsc.call(HOOKS, "bz_actor_damage_dispatch", z, self.p1, self.p1, base, 0, mod, "zombie_colt",
                      vec(0, 0, 0), vec(0, 0, 0), loc, 0)
        return z.get_field("health")

    def test_armour_hook_runs_last_and_gives_back_half_a_body_shot(self) -> None:
        z, _ = self.promote(12)
        entries = self.level.get_field("bz_hooks").get_item("actor_damage").to_list()
        self.assertEqual(entries[-1].get_field("fn").func_name, "bz_variants_on_actor_damage")
        self.assertEqual(self.hit(z, "MOD_PISTOL_BULLET", "torso_upper", 100), 5052 - 50)
        armour = self.events("armour")[-1]
        self.assertEqual((armour["pct"], armour["loc"], armour["dealt"], armour["taken"], armour["refund"]), ("50", "torso_upper", "100", "50", "50"))
        self.assertEqual(self.hit(z, "MOD_PISTOL_BULLET", "head", 100), 5052 - 150)
        self.assertEqual(self.events("armour")[-1]["pct"], "100")
        # A regular zombie is never armoured.
        plain = self.fresh_zombie(health=500)
        self.assertEqual(self.hit(plain, "MOD_PISTOL_BULLET", "torso_upper", 100), 400)

    def test_hits_one_and_a_half_times_a_zombie(self) -> None:
        z, _ = self.promote(12)
        ctx = GscStruct()
        ctx.set_field("attacker", z)
        ctx.set_field("damage", 60)
        self.call("bz_variants_on_player_damage", self.p1, ctx)
        # 1.5 x 60 = 90: a full-health 100 HP player is never downed by one hit.
        self.assertEqual(ctx.get_field("damage"), 90)
        self.assertEqual(self.events("hit")[-1]["id"], BRUTE)


class TestBrutePromotion(EliteCase):
    def test_promote_keeps_the_stock_zombie_and_the_round(self) -> None:
        z, rec = self.promote(12)
        self.assertEqual(z.get_field("bz_variant_id"), BRUTE)
        self.assertEqual(z.get_field("animname"), "zombie")
        self.assertEqual((z.get_field("health"), z.get_field("maxhealth")), (5052, 5052))
        self.assertEqual(z.get_field("zombie_move_speed"), "run")
        self.assertTrue(z.get_field("run_combatanim").startswith("%run"))
        # No spawn, no extra enemy: stock get_enemy_count() already counts it.
        self.assertEqual(self.world.spawned_from, [])
        self.assertEqual(self.level.get_field("zombie_total"), 10)
        self.assertFalse(rec.get_field("holds_round"))
        promote = self.events("promote")
        self.assertEqual([e["id"] for e in promote], [BRUTE])
        self.assertEqual((promote[0]["health"], promote[0]["round"], promote[0]["kind"], promote[0]["move"]), ("5052", "12", "brute", "run"))
        self.assertEqual(self.events("spawn"), [])
        # Threads: death watch, anti-stall (keeps the run cycle), removal watch, the pulse and the HUD line.
        threads = [name for _, name, _ in self.gsc.thread_intents]
        for name in ("bz_variants_watch_death", "bz_variants_think", "bz_variants_watch_removed", "bz_variants_elite_pulse",
                     "bz_variants_elite_hud_think"):
            self.assertTrue(any(name in t for t in threads), (name, threads))

    def test_stock_last_zombie_sprint_skips_it_but_it_keeps_its_legs(self) -> None:
        z, _ = self.promote(12)
        legs = z.get_field("has_legs")
        # Stock round_spawning(): "zombies.size == 1 && zombies[0].has_legs == true" picks the sprinter.
        self.assertNotEqual(legs, True)
        self.assertNotEqual(legs, 1)
        self.assertTrue(legs)
        # Still a legged zombie to the mod's own tests, and stock losing its legs still makes it crawl.
        self.assertFalse(self.call("bz_variants_keep_run", z))
        z.set_field("has_legs", False)
        z.set_field("run_combatanim", "%sprint1")
        self.assertFalse(self.call("bz_variants_keep_run", z))

    def test_hud_line_in_the_top_right_lane(self) -> None:
        z, rec = self.promote(12)
        hud = rec.get_field("hud")
        self.assertEqual(hud.current_text, "BRUTE")
        self.assertEqual((hud.get_field("horzalign"), hud.get_field("vertalign"), hud.get_field("y")), ("right", "top", 132))
        self.assertEqual(len(self.gsc.live_hud_elems), 1)
        self.assertEqual(self.events("hud")[-1]["state"], "show")
        # Its death clears it.
        z.set_field("health", 0)
        self.call("bz_variants_elite_hud_think", rec)
        self.assertEqual(self.gsc.live_hud_elems, [])
        self.assertEqual(self.events("hud")[-1]["reason"], "death")

    def test_every_elite_shares_one_line_that_moves_down_in_gauntlet(self) -> None:
        # #407: one HUD element for every live Elite (up to four listed), not one each.
        self.init()
        self.ordinary_round(12, 10)
        huds = []
        for i in range(5):
            rec = self.call("bz_variants_promote", self.fresh_zombie((i, 0, 0)), BRUTE, 12)
            huds.append(rec.get_field("hud") if rec.get_field("hud") is not UNDEFINED else None)
        self.assertIsNone(huds[4])
        self.assertTrue(all(h is huds[0] for h in huds[:4]))
        self.assertEqual(huds[0].get_field("y"), 132)
        self.assertEqual(huds[0].current_text, "BRUTE x4")
        self.assertEqual(len(self.gsc.live_hud_elems), 1)
        self.dvars.set("gauntlet_enabled", "1")
        self.assertEqual(self.call("bz_variants_elite_hud_y", 0), 150)

    def test_pulse_plays_the_sparks_at_the_spine_at_once(self) -> None:
        self.gsc.call(HOOKS, "bz_pre_init")
        self.gsc.call(HOOKS, "bz_init")
        self.assertEqual(self.level.get_field("_effect").get_item("bz_elite_brute"), "fx:env/electrical/fx_elec_short_oneshot")
        z, rec = self.promote(12)
        z.tag_origins = {"J_SpineUpper": vec(400, 0, 48)}
        waits = []

        def tick(receiver, name, args):
            if name == "wait":
                waits.append(args[0])
                if len(waits) == 2:
                    rec.set_field("released", True)

        self.gsc.async_driver = tick
        self.gsc.call_on(z, VARIANTS, "bz_variants_elite_pulse", rec)
        self.assertEqual(self.world.fx, [("playfx", "fx:env/electrical/fx_elec_short_oneshot", (400, 0, 48))] * 2)
        self.assertEqual(waits, [1.5, 1.5])
        fx = self.events("fx")[-1]
        self.assertEqual((fx["id"], fx["tag"], fx["period_ms"], fx["loaded"]), (BRUTE, "J_SpineUpper", "1500", "1"))


class TestEliteDirector(EliteCase):
    def setUp(self) -> None:
        super().setUp()
        self.init()

    def test_round_start_hook_is_registered(self) -> None:
        entries = self.level.get_field("bz_hooks").get_item("round_start").to_list()
        self.assertIn("bz_variants_on_round_start", [e.get_field("fn").func_name for e in entries])

    def planned(self) -> list:
        return [args for _, name, args in self.gsc.thread_intents if "bz_variants_elite_round" in name]

    def test_round_start_plans_the_count_table_from_round_12(self) -> None:
        self.ordinary_round(11, 30)
        self.assertFalse(self.call("bz_variants_on_round_start", 11))
        for round_num, n in ((12, 1), (17, 1), (18, 2), (24, 3), (30, 3), (40, 3)):
            self.ordinary_round(round_num, 35)
            self.assertTrue(self.call("bz_variants_on_round_start", round_num))
            self.assertEqual(self.planned()[-1], [round_num, n])
        self.assertEqual(self.events("skip"), [])

    def test_the_cap_is_four_with_three_or_four_players(self) -> None:
        for count, want in ((2, 3), (3, 4), (4, 4)):
            self.gsc.players[:] = [self.p1] + [entity(f"Player{i}", (i, 0, 0), player=True) for i in range(1, count)]
            self.ordinary_round(30, 60)
            self.assertTrue(self.call("bz_variants_on_round_start", 30))
            self.assertEqual(self.planned()[-1], [30, want], count)

    def test_no_elite_in_a_hellhound_round(self) -> None:
        for map_name in (SHI_NO_NUMA, DER_RIESE):
            for gauntlet in ("0", "1"):
                self.level.set_field("script", map_name)
                self.dvars.set("gauntlet_enabled", gauntlet)
                self.dog_round(12, 8)
                self.assertFalse(self.call("bz_variants_on_round_start", 12))
        self.assertEqual(self.events("skip"), [{"id": "elite", "event": "skip", "round": "12", "reason": "dog_round"}] * 4)
        self.assertEqual(self.planned(), [])

    def test_kino_marked_waits_for_the_native_quota_even_if_the_first_spawn_already_ran(self):
        self.level.set_field("script", "kinodertoten")
        self.level.set_field("kino_adapter", True)
        self.level.set_field("bz_elite_directive", "marked")
        self.ordinary_round(8, 1)
        self.assertTrue(self.call("bz_variants_on_round_start", 8))
        self.assertEqual(self.planned(), [[8, 1]])
        self.level.set_field("kino_wave_round", 7)
        self.level.set_field("kino_wave_total", 16)
        self.level.set_field("bz_variants_elite_pin", BRUTE)

        def tick(receiver, name, args):
            if name != "wait":
                return
            if self.level.kino_wave_round == 7:
                self.level.set_field("kino_wave_total", 24)
                self.level.set_field("kino_wave_round", 8)
                self.level.set_field("zombie_total", 23)
            else:
                self.level.set_field("zombie_total", 12)
                self.fresh_zombie()

        self.gsc.async_driver = tick
        self.call("bz_variants_elite_round", 8, 1)
        plan, = self.events("plan")
        self.assertEqual((plan["total"], plan["thresholds"]), ("24", "12"))
        self.assertEqual(self.events("promote")[0]["spawned"], "12")
        self.assertEqual(self.call("bz_variants_elite_bounty"), 400)

    def test_director_promotes_the_next_fresh_zombie_after_mid_round(self) -> None:
        # The test agent's pin_elite brute: the kind is drawn at random otherwise (#362).
        self.level.set_field("bz_variants_elite_pin", BRUTE)
        # Round 12, solo: 36 zombies. At the round_start hook stock's first zombie is up, but stock lowers
        # level.zombie_total only after spawn_failed() waits a frame, so it still reads 36 (live, #360).
        self.ordinary_round(12, 36)
        early = self.fresh_zombie((1, 0, 0))
        spawned = {"n": 0}
        late = {}

        def tick(receiver, name, args):
            if name != "wait":
                return
            if spawned["n"] < 18:
                spawned["n"] += 1
                self.level.set_field("zombie_total", 36 - spawned["n"])
                if spawned["n"] < 18:
                    return
                # The 18th zombie: up, but stock zombie_spawn_init() has not picked its move speed yet.
                z = self.fresh_zombie((18, 0, 0))
                z.set_field("zombie_move_speed", UNDEFINED)
                late["z"] = z
                return
            late["z"].set_field("zombie_move_speed", "sprint")

        self.gsc.async_driver = tick
        self.call("bz_variants_elite_round", 12, 1)
        plan = self.events("plan")
        self.assertEqual(plan, [{"id": "elite", "event": "plan", "round": "12", "count": "1", "kinds": BRUTE,
                                 "thresholds": "18", "total": "36", "zombie_total": "36", "alive": "1",
                                 "players": "1", "mode": "enhanced"}])
        self.assertIs(early.get_field("bz_variant_id"), UNDEFINED)
        self.assertEqual(late["z"].get_field("bz_variant_id"), BRUTE)
        promote = self.events("promote")[0]
        self.assertEqual((promote["spawned"], promote["forced"], promote["health"]), ("18", "0", "5052"))

    def test_candidates_skip_crawlers_hounds_variants_and_hurt_zombies(self) -> None:
        cand = lambda z: self.call("bz_variants_elite_candidate", z)  # noqa: E731
        self.assertTrue(cand(self.fresh_zombie()))
        crawler = self.fresh_zombie()
        crawler.set_field("has_legs", False)
        hurt = self.fresh_zombie()
        hurt.set_field("health", 100)
        dog = self.fresh_zombie()
        dog.set_field("animname", "zombie_dog")
        boss = self.fresh_zombie()
        boss.set_field("bz_variant_id", "pack_leader")
        rising = self.fresh_zombie()
        rising.set_field("zombie_move_speed", UNDEFINED)
        for z in (crawler, hurt, dog, boss, rising, UNDEFINED):
            self.assertFalse(cand(z))

    def test_a_round_that_ends_first_logs_the_skip(self) -> None:
        self.ordinary_round(12, 35)

        def tick(receiver, name, args):
            self.level.set_field("round_number", 13)

        self.gsc.async_driver = tick
        self.call("bz_variants_elite_round", 12, 1)
        self.assertEqual(self.events("skip")[-1]["reason"], "no_candidate")
        self.assertEqual(self.events("promote"), [])

    def test_force_elite_promotes_a_fresh_zombie_now(self) -> None:
        self.ordinary_round(13, 20)
        self.assertIs(self.call("bz_variants_force_elite", "brute"), UNDEFINED)
        z = self.fresh_zombie()
        self.assertIs(self.call("bz_variants_force_elite", "nothing"), UNDEFINED)
        self.assertIs(self.call("bz_variants_force_elite", "brute"), z)
        self.assertEqual(z.get_field("bz_variant_id"), BRUTE)
        self.assertEqual(self.events("promote")[0]["forced"], "1")
        self.assertEqual(self.level.get_field("bz_variants_force_elite_fn").func_name, "bz_variants_force_elite")


class TestEliteDirectorEveryMapAndMode(EliteCase):
    """#361: the full count table, every Stock Map, Zombie Gauntlet and Roguelite, the four-line HUD, Stage Clear."""

    def setUp(self) -> None:
        super().setUp()
        self.init()

    def run_round(self, round_num: int, total: int, n: int) -> list:
        """Drives bz_variants_elite_round: one fresh zombie spawns per wait, as stock round_spawning() does."""
        self.ordinary_round(round_num, total)
        spawned = {"n": 0}

        def tick(receiver, name, args):
            if name != "wait" or spawned["n"] >= total:
                return
            spawned["n"] += 1
            self.fresh_zombie((spawned["n"], 0, 0))
            self.level.set_field("zombie_total", total - spawned["n"])

        self.gsc.async_driver = tick
        self.call("bz_variants_elite_round", round_num, n)
        self.gsc.async_driver = None
        return self.events("promote")

    def test_every_stock_map_plans_and_promotes(self) -> None:
        for map_name in (NACHT, VERRUCKT, SHI_NO_NUMA, DER_RIESE):
            with self.subTest(map=map_name):
                self.level.set_field("script", map_name)
                self.ordinary_round(12, 24)
                self.assertTrue(self.call("bz_variants_on_round_start", 12))
        self.assertEqual([a for _, name, a in self.gsc.thread_intents if "bz_variants_elite_round" in name], [[12, 1]] * 4)

    def test_gauntlet_and_roguelite_key_on_the_round_number(self) -> None:
        self.dvars.set("gauntlet_enabled", "1")
        for roguelite in ("0", "1"):
            self.dvars.set("gauntlet_roguelite", roguelite)
            # Stage 1 (rounds 1-6) never has one; Stage 3 (from round 13) always does; Cycle 2 (25+) has 3 solo.
            for round_num, want in ((6, False), (11, False), (12, True), (13, True), (25, True)):
                self.ordinary_round(round_num, 24)
                self.assertEqual(bool(self.call("bz_variants_on_round_start", round_num)), want, (roguelite, round_num))
        planned = [a for _, name, a in self.gsc.thread_intents if "bz_variants_elite_round" in name]
        self.assertEqual(planned, [[12, 1], [13, 1], [25, 3]] * 2)
        promotes = self.run_round(13, 24, 1)
        self.assertEqual(len(promotes), 1)
        self.assertEqual(self.events("plan")[-1]["mode"], "gauntlet")

    def test_three_elites_spread_through_the_round_with_three_hud_lines(self) -> None:
        promotes = self.run_round(24, 36, 3)
        self.assertEqual(self.events("plan")[-1]["thresholds"], "9,18,27")
        self.assertEqual([int(e["spawned"]) for e in promotes], [9, 18, 27])
        # 4x (Brute), 2x (Charger) or 3x (Volatile) stock round-24 health 3,953; three Elites are the three kinds.
        want = {"elite_brute": "15812", "elite_charger": "7906", "elite_volatile": "11859"}
        self.assertEqual([e["health"] for e in promotes], [want[e["id"]] for e in promotes])
        self.assertEqual(len({e["id"] for e in promotes}), 3)
        shows = [e for e in self.events("hud") if e["state"] == "show"]
        self.assertEqual([(e["slot"], e["y"]) for e in shows], [("0", "132"), ("1", "132"), ("2", "132")])
        # #407: one line, the kinds in their shipped order, each name in its kind's colour code.
        (hud,) = self.gsc.live_hud_elems
        self.assertEqual(hud.current_text, "^5BRUTE^7 / ^1CHARGER^7 / ^2VOLATILE")
        self.assertEqual(self.level.get_field("bz_variants_elite_line_plain"), "BRUTE / CHARGER / VOLATILE")
        self.assertEqual(tuple(hud.get_field("color").to_list()), (1, 1, 1))

    def test_four_players_get_four_elites_four_lines_and_co_op_health(self) -> None:
        self.gsc.players[:] = [self.p1] + [entity(f"Player{i}", (i, 0, 0), player=True) for i in range(1, 4)]
        self.dvars.set("gauntlet_enabled", "1")
        promotes = self.run_round(30, 50, 4)
        self.assertEqual([int(e["spawned"]) for e in promotes], [10, 20, 30, 40])
        # +25% per player past the first: 28,000 x 1.75 (Brute), 14,000 x 1.75 (Charger), 21,000 x 1.75 (Volatile).
        want = {"elite_brute": "49000", "elite_charger": "24500", "elite_volatile": "36750"}
        self.assertEqual([e["health"] for e in promotes], [want[e["id"]] for e in promotes])
        self.assertEqual({e["players"] for e in promotes}, {"4"})
        shows = [e for e in self.events("hud") if e["state"] == "show"]
        # Zombie Gauntlet moves the lane down 18, under its badge; all four share the one line.
        self.assertEqual([e["y"] for e in shows], ["150"] * 4)
        self.assertEqual(len(self.gsc.live_hud_elems), 1)
        # Three kinds, then a fourth repeats one: "<KIND> x2".
        plain = self.level.get_field("bz_variants_elite_line_plain")
        self.assertEqual(plain.count(" / "), 2, plain)
        self.assertEqual(plain.count(" x2"), 1, plain)

    def test_a_freed_line_is_reused(self) -> None:
        self.ordinary_round(18, 10)
        recs = [self.call("bz_variants_promote", self.fresh_zombie((i, 0, 0)), BRUTE, 18) for i in range(2)]
        recs[0].get_field("ai").set_field("health", 0)
        self.call("bz_variants_elite_hud_think", recs[0])
        self.assertEqual(recs[1].get_field("hud").current_text, "BRUTE")
        rec = self.call("bz_variants_promote", self.fresh_zombie((9, 0, 0)), BRUTE, 18)
        self.assertEqual((rec.get_field("hud_slot"), rec.get_field("hud").get_field("y")), (0, 132))
        self.assertIs(rec.get_field("hud"), recs[1].get_field("hud"))
        self.assertEqual(rec.get_field("hud").current_text, "BRUTE x2")
        self.assertEqual(len(self.gsc.live_hud_elems), 1)

    def test_stage_clear_removes_every_live_elite_and_its_line(self) -> None:
        watched = [a for _, name, a in self.gsc.thread_intents if "bz_variants_watch_end" in name]
        self.assertIn(["gauntlet_stage_clear"], watched)
        self.assertIn(["gauntlet_run_wipe"], watched)
        self.dvars.set("gauntlet_enabled", "1")
        self.ordinary_round(24, 10)
        zombies = [self.fresh_zombie((i, 0, 0)) for i in range(3)]
        for z in zombies:
            self.call("bz_variants_promote", z, BRUTE, 24)
        self.assertEqual(len(self.gsc.live_hud_elems), 1)
        self.assertEqual(self.call("bz_variants_remove_all", "gauntlet_stage_clear"), 3)
        self.assertTrue(all(getattr(z, "deleted", False) for z in zombies))
        self.assertEqual(self.gsc.live_hud_elems, [])
        self.assertEqual([e["reason"] for e in self.events("removed")], ["gauntlet_stage_clear"] * 3)
        self.assertEqual(self.events("reward"), [])
        # Nothing is planned after it.
        self.ordinary_round(25, 24)
        self.assertFalse(self.call("bz_variants_on_round_start", 25))
        self.assertEqual(self.events("skip")[-1]["reason"], "closed")

    def test_nacht_has_three_run_cycles_and_verruckt_a_fourth_sprint(self) -> None:
        # Nacht der Untoten's stock table (_zombiemode.gsc init_animsets): run1-3, sprint1-2.
        zombie_set = GscArray()
        for name in ("walk1", "run1", "run2", "run3", "sprint1", "sprint2"):
            zombie_set.set_item(name, f"%{name}")
        self.level.get_field("scr_anim").set_item("zombie", zombie_set)
        self.assertEqual(self.call("bz_variants_anim_count", "zombie", "run", 5), 3)
        self.assertEqual(self.call("bz_variants_anim_count", "zombie", "sprint", 3), 2)
        self.level.set_field("script", NACHT)
        self.ordinary_round(12, 10)
        for i in range(40):
            z = self.fresh_zombie((i, 0, 0))
            self.call("bz_variants_promote", z, BRUTE, 12)
            self.assertIn(z.get_field("run_combatanim"), ("%run1", "%run2", "%run3"))
            # The Charger sprints, on one of Nacht's two sprint cycles.
            c = self.fresh_zombie((i, 1, 0))
            self.call("bz_variants_promote", c, "elite_charger", 12)
            self.assertIn(c.get_field("run_combatanim"), ("%sprint1", "%sprint2"))
        # Verruckt's has a sprint4; stock's last-zombie sprint can pick it.
        zombie_set.set_item("sprint4", "%sprint4")
        z = self.fresh_zombie()
        self.call("bz_variants_promote", z, BRUTE, 12)
        z.set_field("zombie_move_speed", "walk")
        z.set_field("run_combatanim", "%sprint4")
        self.assertTrue(self.call("bz_variants_keep_run", z))
        self.assertEqual(z.get_field("zombie_move_speed"), "run")
        self.assertTrue(z.get_field("run_combatanim").startswith("%run"))

    def test_run_anim_count_on_a_five_run_table_and_without_one(self) -> None:
        self.assertEqual(self.call("bz_variants_anim_count", "zombie", "run", 5), 5)
        self.assertEqual(self.call("bz_variants_anim_count", "nothing", "run", 5), 1)
        self.assertEqual(self.call("bz_variants_anim_count", UNDEFINED, "run", 5), 1)

    def start_spots(self, *origins) -> None:
        names = GscArray()
        names.set_item("initial_spawn_points", GscArray([entity("start", o) for o in origins]))
        classes = GscArray()
        classes.set_item("targetname", names)
        self.level.set_field("struct_class_names", classes)

    def test_a_hunting_elite_on_nacht_or_verruckt_goes_back_to_a_start_spot(self) -> None:
        # Neither map has hound or rise spots: a window spawner is outside the barriers.
        self.start_spots((0, 424, 17), (72, 240, 17))
        self.level.set_field("enemy_spawns", GscArray([entity("window", (900, 900, 0))]))
        for map_name in (NACHT, VERRUCKT):
            self.level.set_field("script", map_name)
            z = self.fresh_zombie()
            z.set_field("ignoreall", False)
            pts = self.call("bz_variants_spawn_points", z).to_list()
            self.assertEqual([tuple(p.get_field("origin").to_list()) for p in pts], [(0, 424, 17), (72, 240, 17)])
            # One still outside goes to a window spawner, as before.
            z.set_field("ignoreall", True)
            pts = self.call("bz_variants_spawn_points", z).to_list()
            self.assertEqual([tuple(p.get_field("origin").to_list()) for p in pts], [(900, 900, 0)])
        # Der Riese and Shi No Numa keep their hound and rise spots (the Pack Leader's).
        self.level.set_field("script", DER_RIESE)
        self.level.set_field("enemy_dog_locations", GscArray([entity("dog", (5, 5, 5))]))
        z = self.fresh_zombie()
        z.set_field("ignoreall", False)
        pts = self.call("bz_variants_spawn_points", z).to_list()
        self.assertEqual([tuple(p.get_field("origin").to_list()) for p in pts], [(5, 5, 5)])


class TestBruteReward(EliteCase):
    def setUp(self) -> None:
        super().setUp()
        zv = self.level.get_field("zombie_vars")
        zv.set_item("zombie_powerup_drop_max_per_round", 4)
        self.level.set_field("powerup_drop_count", 1)
        self.level.set_field("zombie_powerup_array", GscArray(["nuke", "insta_kill", "double_points", "full_ammo", "carpenter", "bonus_points"]))
        self.drops: list = []

        def force_drop(receiver, origin, name):
            drop = FakeEntity("powerup")
            drop.set_field("powerup_name", name)
            self.drops.append((tuple(origin.to_list()), name))
            return drop

        self.level.set_field("bz_powerup_force_drop_fn", self.gsc.register_py_callback("force_drop", force_drop))

    def kill(self, attacker):
        z, rec = self.promote(12, (400, 50, 8))
        z.set_field("health", 0)
        self.call("bz_variants_on_death", rec, attacker)
        return self.events("death")[-1], self.events("reward")[-1]

    def test_reward_plan(self) -> None:
        plan = lambda *a: self.call("bz_variants_elite_reward_plan", *a)  # noqa: E731
        for args, want in (((0, 4, "player"), (True, "drop")), ((3, 4, "player"), (True, "drop")),
                           ((4, 4, "player"), (True, "capped")), ((0, 4, "companion"), (False, "drop")),
                           ((4, 4, "companion"), (False, "capped")), ((0, 4, "none"), (False, "none")),
                           ((0, UNDEFINED, "player"), (True, "drop"))):
            with self.subTest(args=args):
                p = plan(*args)
                self.assertEqual((bool(p.get_field("bounty")), p.get_field("drop")), want)

    def test_player_kill_pays_200_and_drops_one_powerup_in_the_cap(self) -> None:
        death, reward = self.kill(self.p1)
        self.assertEqual((death["killer_kind"], death["points"]), ("player", "200"))
        self.assertEqual(self.p1.get_field("score"), 700)
        self.assertEqual(len(self.drops), 1)
        self.assertEqual(self.drops[0][0], (400, 50, 8))
        self.assertEqual(reward["drop"], self.drops[0][1])
        self.assertEqual((reward["points"], reward["drops"], reward["cap"]), ("200", "1", "4"))
        # It counts toward the stock per-round cap.
        self.assertEqual(self.level.get_field("powerup_drop_count"), 2)
        self.assertEqual(self.gsc.live_hud_elems, [])

    def test_capped_round_pays_the_bounty_but_drops_nothing(self) -> None:
        self.level.set_field("powerup_drop_count", 4)
        _, reward = self.kill(self.p1)
        self.assertEqual((reward["drop"], reward["points"]), ("capped", "200"))
        self.assertEqual(self.drops, [])
        self.assertEqual(self.level.get_field("powerup_drop_count"), 4)

    def test_nuke_kill_pays_nothing(self) -> None:
        # The stock Nuke DoDamages with no attacker; the last player hit is not its killer.
        z, rec = self.promote(12, (400, 50, 8))
        z.set_field("attacker", self.p1)
        z.set_field("health", 0)
        self.gsc.async_driver = lambda receiver, name, args: (UNDEFINED,) if name == "waittill" else None
        self.call("bz_variants_watch_death", rec)
        death, reward = self.events("death")[-1], self.events("reward")[-1]
        self.assertEqual((death["killer_kind"], death["points"], reward["drop"]), ("none", "0", "none"))
        self.assertEqual(self.drops, [])
        self.assertEqual(self.p1.get_field("score"), 500)

    def test_companion_actor_kill_drops_but_pays_no_bounty(self) -> None:
        comp = entity("companion", (0, 0, 0))
        comp.set_field("bz_companion_id", "squad_1")
        death, reward = self.kill(comp)
        self.assertEqual((death["killer_kind"], death["points"]), ("companion", "0"))
        self.assertNotEqual(reward["drop"], "none")
        self.assertEqual(len(self.drops), 1)

    def test_drop_is_drawn_from_the_whole_live_pool(self) -> None:
        names = set()
        for _ in range(120):
            self.level.set_field("powerup_drop_count", 0)
            res = self.call("bz_variants_elite_drop", vec(1, 2, 3))
            names.add(res.get_field("name"))
        self.assertEqual(names, {"nuke", "insta_kill", "double_points", "full_ammo", "carpenter", "bonus_points"})

    def test_removal_pays_nothing(self) -> None:
        z, rec = self.promote(12)
        rec.set_field("ai", UNDEFINED)
        self.call("bz_variants_watch_removed", rec)
        self.assertEqual(self.events("reward"), [])
        self.assertEqual(self.events("removed")[-1]["id"], BRUTE)
        self.assertEqual(self.gsc.live_hud_elems, [])


# Solo Charger health at rounds 12 / 18 / 24 / 30 from the spec's table (2x stock round health).
CHARGER_SOLO_HEALTH = {12: 2526, 18: 4466, 24: 7906, 30: 14000}


class ChargerCase(EliteCase):
    def charger(self):
        return self.call("bz_variants_get", CHARGER)

    def promote_charger(self, round_num: int = 12, origin=(400, 0, 0)):
        self.init()
        self.ordinary_round(round_num, 10)
        z = self.fresh_zombie(origin)
        rec = self.call("bz_variants_promote", z, CHARGER, round_num)
        return z, rec


class TestChargerRow(ChargerCase):
    def test_charger_row(self) -> None:
        v = self.charger()
        want = {
            "id": CHARGER, "tier": "elite", "kind": "charger", "animname": "zombie", "move": "sprint", "min_round": 12,
            "count_step": 6, "health_mult": 2, "extra_player_pct": 25, "min_health": 1000, "hit_mult": 1,
            "armour_body_pct": 100, "rate_mult": 1.25, "burst_radius": 0, "burst_player_dmg": 0,
            "resist_fire_acid_pct": 100, "bounty": 200, "kill_points": 200, "stall_ms": 20000, "callout": "CHARGER",
            "reward": "random_in_cap", "fx_name": "bz_elite_charger", "fx_path": "misc/fx_zombie_bloodsplat",
            "fx_tag": "J_Head", "fx_period_ms": 1000,
        }
        for field, value in want.items():
            with self.subTest(field=field):
                self.assertEqual(v.get_field(field), value)
        self.assertTrue(self.call("bz_variants_is_elite", v))
        self.assertTrue(self.call("bz_variants_sprints", v))
        self.assertFalse(self.call("bz_variants_sprints", self.brute()))
        self.assertFalse(self.call("bz_variants_sprints", self.pack_leader()))

    def test_health_per_round_and_players(self) -> None:
        v = self.charger()
        for round_num, hp in CHARGER_SOLO_HEALTH.items():
            with self.subTest(round=round_num):
                self.assertEqual(self.call("bz_variants_calc_health", v, round_num, 1), hp)
        # +25% per player past the first: 2,526 x 1.25 / 1.5 / 1.75.
        self.assertEqual(self.call("bz_variants_calc_health", v, 12, 2), 3157)
        self.assertEqual(self.call("bz_variants_calc_health", v, 12, 3), 3789)
        self.assertEqual(self.call("bz_variants_calc_health", v, 12, 4), 4420)
        # At least 1,000, and never past 2^31.
        self.assertEqual(self.call("bz_variants_calc_health", v, 1, 1), 1000)
        self.assertLess(self.call("bz_variants_calc_health", v, 200, 4), 2 ** 31)


class TestChargerRate(ChargerCase):
    """The Charger's 1.25x is its base rate, so the mod's slows (bz_recompute_zombie_move_rate) scale from it."""

    def recompute(self, z) -> float:
        return self.gsc.call(HOOKS, "bz_recompute_zombie_move_rate", z)

    def test_base_rate_rule(self) -> None:
        self.assertAlmostEqual(self.call("bz_variants_base_rate", self.charger()), 1.25)
        self.assertAlmostEqual(self.call("bz_variants_base_rate", self.brute()), 1.0)
        self.assertAlmostEqual(self.call("bz_variants_base_rate", self.pack_leader()), 1.0)

    def test_promote_sprints_at_one_and_a_quarter(self) -> None:
        z, rec = self.promote_charger(12)
        self.assertEqual(z.get_field("bz_variant_id"), CHARGER)
        self.assertEqual(z.get_field("animname"), "zombie")
        self.assertEqual((z.get_field("health"), z.get_field("maxhealth")), (2526, 2526))
        self.assertEqual(z.get_field("zombie_move_speed"), "sprint")
        self.assertIn(z.get_field("run_combatanim"), ("%sprint1", "%sprint2", "%sprint3"))
        self.assertEqual(z.get_field("a").get_field("combatrunanim"), z.get_field("run_combatanim"))
        self.assertAlmostEqual(z.get_field("moveplaybackrate"), 1.25)
        self.assertAlmostEqual(z.get_field("bz_base_moveplaybackrate"), 1.25)
        self.assertAlmostEqual(rec.get_field("base_rate"), 1.25)
        self.assertFalse(rec.get_field("holds_round"))
        self.assertEqual(self.level.get_field("zombie_total"), 10)
        promote = self.events("promote")[-1]
        self.assertEqual((promote["id"], promote["kind"], promote["move"], promote["health"], promote["rate"]),
                         (CHARGER, "charger", "sprint", "2526", "1.25"))
        # The Brute and the Pack Leader keep the stock rate and log none.
        b, brec = self.promote(12)
        self.assertIs(b.get_field("bz_base_moveplaybackrate"), UNDEFINED)
        self.assertIs(brec.get_field("base_rate"), UNDEFINED)
        self.assertNotIn("rate", self.events("promote")[-1])

    def test_base_is_1_25_whatever_the_zombie_moves_at_when_promoted(self) -> None:
        # Live, #362: freeze_ai held the promoted zombie at 0.01, and a base read from it came out 0.0125. A slow,
        # a stun or a base the composer saved earlier must not shrink the Charger's own base either.
        for live, saved in ((0.01, None), (0.6, 1.0), (0.8, 0.8), (1.0, None)):
            with self.subTest(live=live, saved=saved):
                self.init()
                self.ordinary_round(12, 10)
                z = self.fresh_zombie()
                z.set_field("moveplaybackrate", live)
                if saved is not None:
                    z.set_field("bz_base_moveplaybackrate", saved)
                rec = self.call("bz_variants_promote", z, CHARGER, 12)
                self.assertAlmostEqual(z.get_field("bz_base_moveplaybackrate"), 1.25)
                self.assertAlmostEqual(z.get_field("moveplaybackrate"), 1.25)
                self.assertAlmostEqual(rec.get_field("base_rate"), 1.25)
        self.assertEqual(self.events("promote")[0]["rate"], "1.25")

    def test_charger_promotion_preserves_a_nearby_tesla_stun_until_expiry(self) -> None:
        self.init()
        self.ordinary_round(12, 10)
        self.gsc.sim_time_ms = 1000
        struck = self.fresh_zombie()
        candidate = self.fresh_zombie((50, 0, 0))
        # The area stun reaches a nearby zombie without injuring it, so it can still be promoted.
        stock = r"maps\_bz_elem_stock"
        self.assertEqual(self.gsc.call(stock, "bz_tesla_on_chain_hit", struck, self.p1), 2)
        self.assertTrue(self.call("bz_variants_elite_candidate", candidate))
        self.assertAlmostEqual(candidate.get_field("moveplaybackrate"), 0.01)
        until = candidate.get_field("bz_tesla_stun_until")
        self.call("bz_variants_promote", candidate, CHARGER, 12)
        self.assertAlmostEqual(candidate.get_field("bz_base_moveplaybackrate"), 1.25)
        self.assertAlmostEqual(candidate.get_field("moveplaybackrate"), 0.01)
        self.gsc.sim_time_ms = until
        self.assertAlmostEqual(self.recompute(candidate), 1.25)
        self.assertFalse(candidate.get_field("ignoreall"))

    def test_it_keeps_the_sprint_where_the_brute_falls_back_to_a_run(self) -> None:
        z, rec = self.promote_charger(12)
        # The anti-stall tick reverts a run-cycle variant's sprint (bz_variants_keep_run); the Charger skips it.
        self.assertTrue(self.call("bz_variants_sprints", rec.get_field("v")))
        anim = z.get_field("run_combatanim")
        z.set_field("bz_base_moveplaybackrate", 1.0)  # something reset the base
        self.call("bz_variants_think_tick", z, rec)
        self.assertEqual(z.get_field("zombie_move_speed"), "sprint")
        self.assertEqual(z.get_field("run_combatanim"), anim)
        self.assertAlmostEqual(z.get_field("bz_base_moveplaybackrate"), 1.25)
        # The same tick takes a sprint off the Brute.
        b, brec = self.promote(12)
        b.set_field("zombie_move_speed", "sprint")
        self.call("bz_variants_think_tick", b, brec)
        self.assertEqual(b.get_field("zombie_move_speed"), "run")

    def test_keep_rate_restores_a_reset_base(self) -> None:
        z, rec = self.promote_charger(12)
        self.assertFalse(self.call("bz_variants_keep_rate", z, rec))
        z.set_field("bz_base_moveplaybackrate", 1.0)
        self.assertTrue(self.call("bz_variants_keep_rate", z, rec))
        self.assertAlmostEqual(z.get_field("bz_base_moveplaybackrate"), 1.25)
        # A slow in force keeps its own rate until the composer's next pass.
        z.set_field("moveplaybackrate", 0.75)
        z.set_field("bz_base_moveplaybackrate", UNDEFINED)
        self.assertTrue(self.call("bz_variants_keep_rate", z, rec))
        self.assertAlmostEqual(z.get_field("moveplaybackrate"), 0.75)
        b, brec = self.promote(12)
        self.assertFalse(self.call("bz_variants_keep_rate", b, brec))

    def test_mod_slows_scale_from_the_faster_base(self) -> None:
        z, _ = self.promote_charger(12)
        self.gsc.sim_time_ms = 1000
        self.assertAlmostEqual(self.recompute(z), 1.25)
        # Cryo Cannon: a Zombie Variant is slowed to half its base, never frozen (#270): 0.625 (#106).
        z.set_field("bz_is_frozen", True)
        z.set_field("bz_cryo_frozen_until", 5000)
        self.assertAlmostEqual(self.recompute(z), 0.625)
        self.assertAlmostEqual(z.get_field("moveplaybackrate"), 0.625)
        self.assertFalse(z.get_field("ignoreall") is True)
        # Crossbow pin outranks Cryo: 0.30 of the base.
        z.set_field("bz_crossbow_pin_until", 5000)
        self.assertAlmostEqual(self.recompute(z), 0.375)
        z.set_field("bz_crossbow_pin_until", 0)
        z.set_field("bz_is_frozen", False)
        # Acid Sprayer slow (0.60) and Flame DoT (0.80).
        z.set_field("bz_acid_slow_until", 5000)
        self.assertAlmostEqual(self.recompute(z), 0.75)
        z.set_field("bz_acid_slow_until", 0)
        z.set_field("bz_flame_dot_active", True)
        self.assertAlmostEqual(self.recompute(z), 1.0)
        z.set_field("bz_flame_dot_active", False)
        # Every slow ends: back to its own 1.25, not stock 1.0.
        self.gsc.sim_time_ms = 6000
        self.assertAlmostEqual(self.recompute(z), 1.25)
        # A regular zombie on the same Cryo hit freezes solid (0.01): the Charger only slows.
        plain = self.fresh_zombie()
        plain.set_field("bz_is_frozen", True)
        plain.set_field("bz_cryo_frozen_until", 9000)
        self.assertAlmostEqual(self.recompute(plain), 0.01)


class TestChargerHooks(ChargerCase):
    def test_no_armour_every_hit_deals_full_damage(self) -> None:
        z, _ = self.promote_charger(12)
        hit = TestBruteDamage.hit
        self.assertEqual(hit(self, z, "MOD_PISTOL_BULLET", "torso_upper", 100), 2526 - 100)
        self.assertEqual(hit(self, z, "MOD_RIFLE_BULLET", "left_leg_upper", 100), 2526 - 200)
        self.assertEqual(self.events("armour"), [])
        self.assertEqual(self.call("bz_variants_elite_damage_mult", self.charger(), "MOD_RIFLE_BULLET", "torso_upper", "x"), 100)

    def test_hits_like_a_regular_zombie(self) -> None:
        z, _ = self.promote_charger(12)
        ctx = GscStruct()
        ctx.set_field("attacker", z)
        ctx.set_field("damage", 60)
        self.call("bz_variants_on_player_damage", self.p1, ctx)
        self.assertEqual(ctx.get_field("damage"), 60)
        self.assertEqual(self.events("hit")[-1]["id"], CHARGER)

    def test_hud_line(self) -> None:
        z, rec = self.promote_charger(12)
        hud = rec.get_field("hud")
        self.assertEqual(hud.current_text, "CHARGER")
        self.assertEqual(hud.get_field("y"), 132)
        self.assertEqual(self.events("hud")[-1]["text"], "CHARGER")
        self.assertEqual(tuple(hud.get_field("color").to_list()), (1.0, 0.42, 0.32))
        # #407: a Brute up in the same round joins the same line, each name in its kind's colour code.
        bz, brec = self.promote(12)
        self.assertIs(brec.get_field("hud"), hud)
        self.assertEqual(brec.get_field("hud_slot"), 1)
        self.assertEqual(self.events("hud")[-1]["y"], "132")
        self.assertEqual(hud.current_text, "^5BRUTE^7 / ^1CHARGER")
        self.assertEqual(tuple(hud.get_field("color").to_list()), (1, 1, 1))
        self.assertEqual(len(self.gsc.live_hud_elems), 1)
        # The Charger's death leaves the Brute alone on the line, in its own colour.
        z.set_field("health", 0)
        self.call("bz_variants_elite_hud_think", rec)
        self.assertEqual(hud.current_text, "BRUTE")
        self.assertEqual(tuple(hud.get_field("color").to_list()), (0.55, 0.78, 1.0))
        self.assertEqual(self.level.get_field("bz_variants_elite_line_plain"), "BRUTE")
        # The Brute's takes the line down.
        bz.set_field("health", 0)
        self.call("bz_variants_elite_hud_think", brec)
        self.assertEqual(self.gsc.live_hud_elems, [])
        self.assertTrue(hud.destroyed)

    def test_pulse_plays_blood_mist_at_the_head_every_second(self) -> None:
        self.gsc.call(HOOKS, "bz_pre_init")
        self.gsc.call(HOOKS, "bz_init")
        self.assertEqual(self.level.get_field("_effect").get_item("bz_elite_charger"), "fx:misc/fx_zombie_bloodsplat")
        z, rec = self.promote_charger(12)
        z.tag_origins = {"J_Head": vec(400, 0, 64)}
        waits = []

        def tick(receiver, name, args):
            if name == "wait":
                waits.append(args[0])
                if len(waits) == 3:
                    rec.set_field("released", True)

        self.gsc.async_driver = tick
        self.gsc.call_on(z, VARIANTS, "bz_variants_elite_pulse", rec)
        self.assertEqual(self.world.fx, [("playfx", "fx:misc/fx_zombie_bloodsplat", (400, 0, 64))] * 3)
        self.assertEqual(waits, [1.0, 1.0, 1.0])
        fx = self.events("fx")[-1]
        self.assertEqual((fx["id"], fx["tag"], fx["period_ms"], fx["loaded"]), (CHARGER, "J_Head", "1000", "1"))

    def test_force_elite_charger(self) -> None:
        self.init()
        self.ordinary_round(13, 20)
        z = self.fresh_zombie()
        self.assertIs(self.call("bz_variants_force_elite", "charger"), z)
        promote = self.events("promote")[-1]
        self.assertEqual((promote["id"], promote["forced"], promote["move"], promote["rate"]), (CHARGER, "1", "sprint", "1.25"))

    def test_pin_kinds(self) -> None:
        kinds = GscArray([BRUTE, CHARGER, BRUTE])
        self.assertEqual(self.call("bz_variants_elite_pin_kinds", kinds, CHARGER).to_list(), [CHARGER] * 3)
        self.assertEqual(self.call("bz_variants_elite_pin_kinds", kinds, UNDEFINED).to_list(), [BRUTE, CHARGER, BRUTE])
        self.assertEqual(self.call("bz_variants_elite_pin_kinds", kinds, "pack_leader").to_list(), [BRUTE, CHARGER, BRUTE])
        self.assertEqual(self.call("bz_variants_elite_pin_kinds", kinds, "elite_nothing").to_list(), [BRUTE, CHARGER, BRUTE])


class TestChargerReward(TestBruteReward):
    """The Charger pays the Brute's bounty and in-cap drop: the same plan, its own id (#106)."""

    def promote(self, round_num: int = 12, origin=(400, 0, 0)):
        self.init()
        self.ordinary_round(round_num, 10)
        z = self.fresh_zombie(origin)
        return z, self.call("bz_variants_promote", z, CHARGER, round_num)

    def test_reward_events_name_the_charger(self) -> None:
        death, reward = self.kill(self.p1)
        self.assertEqual((death["id"], reward["id"]), (CHARGER, CHARGER))

    def test_removal_pays_nothing(self) -> None:
        z, rec = self.promote(12)
        rec.set_field("ai", UNDEFINED)
        self.call("bz_variants_watch_removed", rec)
        self.assertEqual(self.events("reward"), [])
        self.assertEqual(self.events("removed")[-1]["id"], CHARGER)
        self.assertEqual(self.gsc.live_hud_elems, [])


class TestEliteClassicAndBudgets(unittest.TestCase):
    def test_classic_mode_registers_nothing(self) -> None:
        dvars = FakeDvarStore()
        dvars.set("bz_enabled", "0")
        gsc = BzGscRuntime(MOD_ROOT, dvars, registries=(BuiltinRegistry(),))
        gsc.call(HOOKS, "bz_pre_init")
        gsc.call(HOOKS, "bz_init")
        self.assertIs(gsc.level.get_field("bz_variants_registered"), UNDEFINED)
        self.assertIs(gsc.level.get_field("bz_variants_force_elite_fn"), UNDEFINED)
        effects = gsc.level.get_field("_effect")
        for key in ("bz_elite_brute", "bz_elite_charger"):
            self.assertTrue(effects is UNDEFINED or effects.get_item(key) is UNDEFINED)
        self.assertFalse(any(e.startswith("BZ_EVENT|VARIANT|") for e in gsc.emitted_events))

    def test_loadfx_only_verified_all_4_map_paths_and_rows_match(self) -> None:
        source = (MOD_ROOT / "maps" / "_bz_variants.gsc").read_text(encoding="latin1")
        code = "\n".join(line.split("//", 1)[0] for line in source.splitlines())
        loads = dict(re.findall(r'_effect\["(\w+)"\]\s*=\s*LoadFX\(\s*"([^"]+)"\s*\)', code))
        self.assertEqual(loads, {"bz_elite_brute": "env/electrical/fx_elec_short_oneshot",
                                 "bz_elite_charger": "misc/fx_zombie_bloodsplat",
                                 "bz_elite_volatile": "misc/fx_exp_raygun_impact"})
        self.assertTrue(set(loads.values()) <= build_mod.VERIFIED_ALL_4_MAP_FX)
        # Every LoadFX sits in the pre_init hook (before the first wait).
        pre_init = re.search(r"(?ms)^bz_variants_on_pre_init\(\)\n\{\n(.*?)^\}", code).group(1)
        self.assertEqual(len(re.findall(r"LoadFX\(", code)), len(re.findall(r"LoadFX\(", pre_init)))
        self.assertNotRegex(code, r"(?i)\bPrecache\w*\s*\(")
        self.assertNotRegex(code, r"maps\\[A-Za-z0-9_]+::")
        # The rows name the same keys and paths.
        dvars = FakeDvarStore()
        gsc = BzGscRuntime(MOD_ROOT, dvars)
        for vid in gsc.call(VARIANTS, "bz_variants_elite_ids").to_list():
            v = gsc.call(VARIANTS, "bz_variants_get", vid)
            self.assertEqual(loads[v.get_field("fx_name")], v.get_field("fx_path"))
        # No sound alias or model of its own (the spawn cue is the first pulse). The Volatile's burst plays the stock
        # grenade explosion the mod already plays on all four maps (#363).
        elite = code[code.index("bz_variants_elite_map( map_name )"):]
        self.assertNotRegex(elite, r"(?i)\b(?:PlayLoopSound|SetModel|Spawn)\s*\(")
        self.assertEqual(re.findall(r'(?i)\bplaysound\w*\(\s*"?(\w+)', elite), ["grenade_explode_default"])

    def test_live_checks_pin_the_kind_they_check(self) -> None:
        # #362: the scheduled kind is drawn from every shipped Elite, so the Brute's check pins it.
        scenarios = REPO_ROOT / "tests" / "scenarios"
        brute = (scenarios / "elite_brute_factory.py").read_text()
        self.assertLess(brute.index('"pin_elite brute"'), brute.index("el.clear_round_one"))
        charger = (scenarios / "elite_charger_sumpf.py").read_text()
        for needle in ('"pin_elite charger"', '"force_elite charger"', '"elite_charger_sumpf"', "CRYO_RATE = RATE * 0.5",
                       "RATE = 1.25", 'SOLO_ROUND_12_HEALTH = "2526"'):
            self.assertIn(needle, charger)
        self.assertEqual(bridge.validate_command("pin_elite charger"), "pin_elite charger")
        self.assertIn("pin_elite", bridge.ARRANGE_VERBS)

    def test_force_elite_is_in_the_bridge_vocabulary(self) -> None:
        self.assertIn("force_elite", bridge.ARRANGE_VERBS)
        self.assertEqual(bridge.validate_command("force_elite brute"), "force_elite brute")
        self.assertEqual(bridge.validate_command("move_variant elite_brute 1 2 3 1"), "move_variant elite_brute 1 2 3 1")


if __name__ == "__main__":
    unittest.main()
