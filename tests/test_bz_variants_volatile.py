"""Offline contracts for the Volatile Elite (Base Zombies ADR-0015, #106, #363).

Worked examples come from the approved spec (#106, operator decisions 2026-12-10), not from the module:
3x round health (at least 1,500), fire and acid at 25%, and a death burst 0.75 s later within 160 units (players a
flat 40, zombies 1x round health credited to the killer) that a Cryo-chilled kill or a Nuke kill defuses.
"""

from __future__ import annotations

import unittest

from tests.gsc_runtime import GscArray, GscStruct, UNDEFINED
from tests.test_bz_variants import HOOKS, VARIANTS, entity, vec
from tests.test_bz_variants_elites import BRUTE, EliteCase

VOLATILE = "elite_volatile"
ELEM_NEW = "maps\\_bz_elem_new"
ELEM_STOCK = "maps\\_bz_elem_stock"

# Solo Volatile health at rounds 12 / 18 / 24 / 30 from the spec's table (3x stock round health).
VOLATILE_SOLO_HEALTH = {12: 3789, 18: 6699, 24: 11859, 30: 21000}
ROUND_12_HEALTH = 1263  # stock round-12 zombie health: 1x RH, the burst's zombie damage


class VolatileCase(EliteCase):
    def volatile(self):
        return self.call("bz_variants_get", VOLATILE)

    def promote_volatile(self, round_num: int = 12, origin=(400, 0, 0)):
        self.init()
        self.ordinary_round(round_num, 10)
        z = self.fresh_zombie(origin)
        rec = self.call("bz_variants_promote", z, VOLATILE, round_num)
        return z, rec

    def threads(self, name: str) -> list:
        return [(receiver, args) for receiver, t, args in self.gsc.thread_intents if name in t]


class TestVolatileRow(VolatileCase):
    def test_volatile_row(self) -> None:
        v = self.volatile()
        want = {
            "id": VOLATILE, "tier": "elite", "kind": "volatile", "animname": "zombie", "move": "stock", "min_round": 12,
            "count_step": 6, "health_mult": 3, "extra_player_pct": 25, "min_health": 1500, "hit_mult": 1,
            "armour_body_pct": 100, "rate_mult": 1, "burst_radius": 160, "burst_player_dmg": 40, "burst_zombie_mult": 1,
            "burst_delay_ms": 750, "resist_fire_acid_pct": 25, "bounty": 200, "kill_points": 200, "stall_ms": 20000,
            "callout": "VOLATILE", "reward": "random_in_cap", "fx_name": "bz_elite_volatile",
            "fx_path": "misc/fx_exp_raygun_impact", "fx_tag": "J_SpineUpper", "fx_period_ms": 2500,
        }
        for field, value in want.items():
            with self.subTest(field=field):
                self.assertEqual(v.get_field(field), value)
        self.assertTrue(self.call("bz_variants_is_elite", v))
        # The Brute keeps its run cycle and has no burst or resistance.
        brute = self.brute()
        self.assertFalse(self.call("bz_variants_keeps_stock_move", brute))
        self.assertTrue(self.call("bz_variants_keeps_stock_move", v))
        self.assertEqual((brute.get_field("burst_radius"), brute.get_field("resist_fire_acid_pct")), (0, 100))

    def test_health_per_round_and_players(self) -> None:
        v = self.volatile()
        for round_num, hp in VOLATILE_SOLO_HEALTH.items():
            with self.subTest(round=round_num):
                self.assertEqual(self.call("bz_variants_calc_health", v, round_num, 1), hp)
        # +25% per player past the first: 3,789 x 1.25 / 1.5 / 1.75.
        self.assertEqual(self.call("bz_variants_calc_health", v, 12, 2), 4736)
        self.assertEqual(self.call("bz_variants_calc_health", v, 12, 3), 5683)
        self.assertEqual(self.call("bz_variants_calc_health", v, 12, 4), 6630)
        # At least 1,500 (3 x 250 = 750 at round 2), and never past 2^31.
        self.assertEqual(self.call("bz_variants_calc_health", v, 2, 1), 1500)
        self.assertLess(self.call("bz_variants_calc_health", v, 200, 4), 2 ** 31)


class TestVolatileResistance(VolatileCase):
    def pct(self, mod, weapon, loc="torso_upper", v=None):
        return self.call("bz_variants_elite_damage_mult", v or self.volatile(), mod, loc, weapon)

    def test_fire_and_acid_deal_25_percent(self) -> None:
        for mod, weapon in (("MOD_BURNED", "m2_flamethrower_zombie"), ("MOD_BURNED", "m2_flamethrower_zombie_upgraded"),
                            ("MOD_BURNED", "bz_acid_sprayer"), ("MOD_BURNED", "bz_acid_sprayer_pap2"),
                            ("MOD_BURNED", ""), ("MOD_BURNED", UNDEFINED), ("", "m2_flamethrower_zombie"),
                            ("MOD_UNKNOWN", "bz_acid_sprayer"), (UNDEFINED, "M2_FLAMETHROWER_ZOMBIE")):
            with self.subTest(mod=mod, weapon=weapon):
                self.assertEqual(self.pct(mod, weapon), 25)

    def test_everything_else_deals_full_damage(self) -> None:
        for mod, weapon, loc in (("MOD_PISTOL_BULLET", "zombie_colt", "torso_upper"), ("MOD_RIFLE_BULLET", "kar98k", "head"),
                                 ("MOD_HEAD_SHOT", "zombie_colt", "head"), ("MOD_EXPLOSIVE", "stielhandgranate", "none"),
                                 ("MOD_GRENADE_SPLASH", "stielhandgranate", "none"), ("MOD_PROJECTILE", "bz_multi_crossbow", "none"),
                                 ("MOD_UNKNOWN", "tesla_gun", "none"), ("MOD_UNKNOWN", "bz_cryo_cannon", "none"),
                                 # A melee with the Flamethrower or Acid Sprayer in hand is a melee.
                                 ("MOD_MELEE", "m2_flamethrower_zombie", "none"), ("MOD_MELEE", "bz_acid_sprayer", "none")):
            with self.subTest(mod=mod, weapon=weapon):
                self.assertEqual(self.pct(mod, weapon, loc), 100)
        # The Brute is not fire resistant, and the Volatile has no armour.
        self.assertEqual(self.pct("MOD_BURNED", "m2_flamethrower_zombie", v=self.brute()), 100)
        self.assertEqual(self.pct("MOD_BURNED", "m2_flamethrower_zombie", v=self.call("bz_variants_get", "elite_charger")), 100)
        self.assertEqual(self.pct("MOD_RIFLE_BULLET", "kar98k", "torso_lower"), 100)

    def hit(self, z, mod, weapon, base, bonus=0, loc="torso_upper"):
        """A hit the engine and stock have already dealt, through the real actor_damage dispatch."""
        z.set_field("health", z.get_field("health") - base)
        z.set_field("bz_stock_dealt", base)
        self.gsc.call(HOOKS, "bz_actor_damage_dispatch", z, self.p1, self.p1, base, 0, mod, weapon,
                      vec(0, 0, 0), vec(0, 0, 0), loc, 0)
        return z.get_field("health")

    def test_flamethrower_hit_gives_back_three_quarters(self) -> None:
        z, _ = self.promote_volatile(12)
        full = z.get_field("health")
        self.assertEqual(full, 3789)
        # A 100 Flamethrower hit (no Elemental gate bonus at this range): 25 stays, 75 comes back.
        self.dvars.set("bz_elements_enabled", "0")
        self.assertEqual(self.hit(z, "MOD_BURNED", "m2_flamethrower_zombie", 100), full - 25)
        resist = self.events("resist")[-1]
        self.assertEqual((resist["id"], resist["pct"], resist["dealt"], resist["taken"], resist["refund"], resist["weapon"]),
                         (VOLATILE, "25", "100", "25", "75", "m2_flamethrower_zombie"))
        self.assertEqual(self.events("armour"), [])

    def test_bullets_are_untouched_and_unlogged(self) -> None:
        z, _ = self.promote_volatile(12)
        self.dvars.set("bz_elements_enabled", "0")
        self.assertEqual(self.hit(z, "MOD_RIFLE_BULLET", "kar98k", 100), 3789 - 100)
        self.assertEqual(self.hit(z, "MOD_PISTOL_BULLET", "zombie_colt", 100, loc="head"), 3789 - 200)
        self.assertEqual(self.events("resist"), [])
        self.assertEqual(self.events("armour"), [])

    def test_promotion_marks_the_scripted_fire_and_acid_share(self) -> None:
        z, _ = self.promote_volatile(12)
        self.assertEqual(z.get_field("bz_fire_acid_pct"), 25)
        brute_z, _ = self.promote(12, (800, 0, 0))
        self.assertIs(brute_z.get_field("bz_fire_acid_pct"), UNDEFINED)

    def test_scripted_fire_and_acid_ticks_deal_25_percent(self) -> None:
        z, _ = self.promote_volatile(12)
        plain = self.fresh_zombie((900, 0, 0), health=5000)
        share = lambda ent, dmg: self.gsc.call(ELEM_NEW, "bz_elem_new_fire_acid_share", ent, dmg)  # noqa: E731
        self.assertEqual((share(z, 200), share(z, 3), share(z, 0), share(plain, 200)), (50, 1, 0, 200))
        # The Flame DoT tick (maps\_bz_elem_stock bz_flame_apply_dot_tick through the shared status helper).
        burn = lambda ent: self.gsc.call(ELEM_NEW, "bz_elem_new_apply_status_damage_mult", ent, 120, "MOD_BURNED",  # noqa: E731
                                         "m2_flamethrower_zombie", self.p1, vec(0, 0, 0))
        self.assertEqual((burn(z), burn(plain)), (30, 120))
        # Other scripted damage through the helper (War Club cleave, crossbow) is not fire.
        self.assertEqual(self.gsc.call(ELEM_NEW, "bz_elem_new_apply_status_damage_mult", z, 120, "MOD_MELEE", "war_club",
                                       self.p1, vec(0, 0, 0)), 120)
        hp = z.get_field("health")
        self.gsc.call(ELEM_STOCK, "bz_flame_apply_dot_tick", z, self.p1, 80, False, False, 1)
        self.assertEqual(z.get_field("health"), hp - 20)

    def test_acid_puddle_tick_deals_25_percent(self) -> None:
        z, _ = self.promote_volatile(12)
        plain = self.fresh_zombie((900, 0, 0), health=5000)
        puddle = GscStruct()
        for key, value in (("tick_damage", 200), ("origin", vec(400, 0, 0)), ("owner", self.p1), ("active", True)):
            puddle.set_field(key, value)
        for ent, want in ((z, 50), (plain, 200)):
            with self.subTest(ent=ent.get_field("bz_variant_id")):
                hp = ent.get_field("health")
                self.assertTrue(self.gsc.call(ELEM_NEW, "bz_elem_new_apply_acid_to_zombie", ent, puddle))
                self.assertEqual(hp - ent.get_field("health"), want)


class TestVolatilePromotion(VolatileCase):
    def test_keeps_stock_movement(self) -> None:
        z, rec = self.promote_volatile(12)
        # Whatever stock rolled (a round-12 sprint): no run cycle forced, and stock's last-zombie sprint still sees
        # its legs as has_legs == true.
        self.assertEqual(z.get_field("zombie_move_speed"), "sprint")
        self.assertIs(z.get_field("run_combatanim"), UNDEFINED)
        self.assertIs(z.get_field("has_legs"), True)
        self.assertEqual(self.events("promote")[-1]["move"], "sprint")
        self.assertEqual((z.get_field("health"), self.events("promote")[-1]["kind"]), (3789, "volatile"))
        self.assertFalse(rec.get_field("holds_round"))

    def test_hud_line_and_green_pulse(self) -> None:
        self.gsc.call(HOOKS, "bz_pre_init")
        self.gsc.call(HOOKS, "bz_init")
        self.assertEqual(self.level.get_field("_effect").get_item("bz_elite_volatile"), "fx:misc/fx_exp_raygun_impact")
        z, rec = self.promote_volatile(12)
        self.assertEqual(rec.get_field("hud").current_text, "VOLATILE")
        self.assertEqual(rec.get_field("hud").get_field("y"), 132)
        z.tag_origins = {"J_SpineUpper": vec(400, 0, 48)}
        waits = []

        def tick(receiver, name, args):
            if name == "wait":
                waits.append(args[0])
                if len(waits) == 2:
                    rec.set_field("released", True)

        self.gsc.async_driver = tick
        self.gsc.call_on(z, VARIANTS, "bz_variants_elite_pulse", rec)
        self.assertEqual(self.world.fx, [("playfx", "fx:misc/fx_exp_raygun_impact", (400, 0, 48))] * 2)
        self.assertEqual(waits, [2.5, 2.5])
        fx = self.events("fx")[-1]
        self.assertEqual((fx["id"], fx["tag"], fx["period_ms"], fx["loaded"]), (VOLATILE, "J_SpineUpper", "2500", "1"))

    def test_hits_like_a_regular_zombie(self) -> None:
        z, _ = self.promote_volatile(12)
        ctx = GscStruct()
        ctx.set_field("attacker", z)
        ctx.set_field("damage", 60)
        self.call("bz_variants_on_player_damage", self.p1, ctx)
        self.assertEqual(ctx.get_field("damage"), 60)

    def test_burst_hit_on_a_player_stays_a_flat_40(self) -> None:
        # The engine scales player damage by stock _gameskill's player_damageMultiplier before the callback (live,
        # 40 arrived as 12): the player_damage hook sets the burst's marked hit back to 40.
        self.init()
        ctx = GscStruct()
        ctx.set_field("damage", 12)
        self.p1.set_field("bz_variants_burst_dmg", 40)
        self.call("bz_variants_on_player_damage", self.p1, ctx)
        self.assertEqual(ctx.get_field("damage"), 40)
        self.assertEqual(self.events("hit"), [])
        # Unmarked, a hit with no variant attacker is untouched.
        self.p1.set_field("bz_variants_burst_dmg", UNDEFINED)
        ctx.set_field("damage", 12)
        self.call("bz_variants_on_player_damage", self.p1, ctx)
        self.assertEqual(ctx.get_field("damage"), 12)

    def test_plan_pin_and_force_elite(self) -> None:
        self.init()
        self.ordinary_round(12, 36)
        self.level.set_field("bz_variants_elite_pin", VOLATILE)
        self.gsc.async_driver = lambda receiver, name, args: (_ for _ in ()).throw(StopIteration) if name == "wait" else None
        with self.assertRaises(StopIteration):
            self.call("bz_variants_elite_round", 12, 3)
        self.assertEqual(self.events("plan")[-1]["kinds"], ",".join([VOLATILE] * 3))
        # An unknown pinned id is ignored.
        self.level.set_field("bz_variants_elite_pin", "elite_nothing")
        with self.assertRaises(StopIteration):
            self.call("bz_variants_elite_round", 12, 2)
        kinds = self.events("plan")[-1]["kinds"].split(",")
        self.assertEqual(len(set(kinds)), 2)
        self.assertTrue(set(kinds) <= {BRUTE, "elite_charger", VOLATILE})
        z = self.fresh_zombie((5, 0, 0))
        self.assertIs(self.call("bz_variants_force_elite", "volatile"), z)
        self.assertEqual(z.get_field("bz_variant_id"), VOLATILE)


class TestVolatileBurst(VolatileCase):
    def setUp(self) -> None:
        super().setUp()
        self.drops = []

        def force_drop(receiver, origin, name):
            self.drops.append(name)
            return entity("powerup", (0, 0, 0))

        self.level.set_field("bz_powerup_force_drop_fn", self.gsc.register_py_callback("force_drop", force_drop))
        self.level.set_field("zombie_powerup_array", GscArray(["nuke", "carpenter"]))
        self.level.get_field("zombie_vars").set_item("zombie_powerup_drop_max_per_round", 4)

    def die(self, attacker, *, frozen=False, chill_ms=None, origin=(400, 0, 0)):
        z, rec = self.promote_volatile(12, origin)
        if frozen:
            z.set_field("bz_is_frozen", True)
            z.set_field("bz_cryo_frozen_until", self.gsc.sim_time_ms + 2000)
        if chill_ms is not None:
            z.set_field("bz_cryo_chill_ms", chill_ms)
        z.set_field("health", 0)
        self.call("bz_variants_on_death", rec, attacker)
        return z, rec

    def run_burst(self) -> list:
        """Runs the burst thread the death started, recording its waits."""
        (receiver, args), = self.threads("bz_variants_elite_burst")
        waits = []
        self.gsc.async_driver = lambda r, name, a: waits.append(a[0]) if name == "wait" else None
        self.gsc.call_on(receiver, VARIANTS, "bz_variants_elite_burst", *args)
        return waits

    def test_burst_skip_rule(self) -> None:
        skips = lambda frozen, attacker: self.call("bz_variants_elite_burst_skips", frozen, attacker)  # noqa: E731
        self.assertEqual(skips(False, self.p1), "")
        self.assertEqual(skips(True, self.p1), "cryo")
        self.assertEqual(skips(True, UNDEFINED), "cryo")
        self.assertEqual(skips(False, UNDEFINED), "no_attacker")
        # Live (#363): the stock Nuke's death notify names a non-player attacker; only a player or Companion bursts it.
        self.assertEqual(skips(False, entity("world", (0, 0, 0))), "no_attacker")
        comp = entity("companion", (0, 0, 0))
        comp.set_field("bz_companion_id", "squad_1")
        self.assertEqual(skips(False, comp), "")

    def test_chilled_means_frozen_now_or_in_the_last_250_ms(self) -> None:
        now = self.gsc.sim_time_ms
        z = self.fresh_zombie()
        chilled = lambda: self.call("bz_variants_elite_chilled", z, now)  # noqa: E731
        self.assertFalse(chilled())
        z.set_field("bz_is_frozen", True)
        z.set_field("bz_cryo_frozen_until", now + 100)
        self.assertTrue(chilled())
        z.set_field("bz_cryo_frozen_until", now)
        self.assertFalse(chilled())
        z.set_field("bz_cryo_chill_ms", now - 250)
        self.assertTrue(chilled())
        z.set_field("bz_cryo_chill_ms", now - 251)
        self.assertFalse(chilled())

    def test_cryo_thaw_and_blast_stamp_the_chill(self) -> None:
        z = self.fresh_zombie()
        self.gsc.call(ELEM_NEW, "bz_elem_new_thaw_zombie", z)
        self.assertIs(z.get_field("bz_cryo_chill_ms"), UNDEFINED)  # never frozen: no stamp
        z.set_field("bz_is_frozen", True)
        z.set_field("bz_cryo_frozen_until", self.gsc.sim_time_ms + 1000)
        self.gsc.call(ELEM_NEW, "bz_elem_new_thaw_zombie", z)
        self.assertEqual(z.get_field("bz_cryo_chill_ms"), self.gsc.sim_time_ms)
        self.assertTrue(self.call("bz_variants_elite_chilled", z, self.gsc.sim_time_ms + 50))

    def test_zombified_player_without_a_revive_trigger_is_not_a_burst_target(self) -> None:
        self.p1.set_field("origin", vec(410, 0, 0))
        self.die(self.p1)
        # Stock zombify_player clears the trigger and marks the player as axis.
        guest = entity("Guest", (420, 0, 0), player=True)
        guest.set_field("sessionstate", "playing")
        guest.set_field("is_zombie", True)
        self.gsc.players.append(guest)
        self.run_burst()
        self.assertFalse(getattr(guest, "damage_events", []))
        self.assertEqual(self.events("burst")[-1]["hit_players"], "PlayerOne")

    def test_player_kill_bursts_on_players_and_zombies_after_0_75_s(self) -> None:
        near = self.fresh_zombie((480, 0, 0), health=ROUND_12_HEALTH)  # 80 units: killed by 1x RH
        tough = self.fresh_zombie((400, 150, 0), health=5000)  # 150 units: hurt, not killed
        far = self.fresh_zombie((400, 170, 0), health=ROUND_12_HEALTH)  # 170 units: outside
        p2 = entity("PlayerTwo", (400, 100, 0), player=True)
        p2.set_field("sessionstate", "playing")
        p3 = entity("PlayerThree", (400, -120, 0), player=True)  # downed: skipped
        p3.set_field("sessionstate", "playing")
        p3.set_field("revivetrigger", entity("trigger", (0, 0, 0)))
        self.gsc.players.extend([p2, p3])
        self.p1.set_field("origin", vec(0, 0, 0))  # the killer, 400 units away: outside
        z, rec = self.die(self.p1)
        # The reward comes first; the burst waits in its own thread.
        self.assertEqual(self.events("reward")[-1]["points"], "200")
        self.assertEqual(self.events("burst"), [])
        (_, args), = self.threads("bz_variants_elite_burst")
        self.assertIs(args[1], self.p1)
        self.assertEqual(self.run_burst(), [0.75])

        burst = self.events("burst")[-1]
        self.assertEqual({k: burst[k] for k in ("id", "state", "round", "radius", "delay_ms", "players", "player_dmg",
                                                 "hit_players", "zombies", "killed", "zombie_dmg", "killer_kind")},
                         {"id": VOLATILE, "state": "burst", "round": "12", "radius": "160", "delay_ms": "750", "players": "1",
                          "player_dmg": "40", "hit_players": "PlayerTwo", "zombies": "2", "killed": "1",
                          "zombie_dmg": str(ROUND_12_HEALTH), "killer_kind": "player"})
        self.assertEqual(burst["after_ms"], "0")  # the simulated clock stands still through the wait
        # Players: a flat 40 with no attacker (never scaled as a zombie hit); downed and far players untouched.
        self.assertEqual([e[0] for e in p2.damage_events], [40])
        self.assertIs(p2.damage_events[0][2], UNDEFINED)
        self.assertIs(p2.get_field("bz_variants_burst_dmg"), UNDEFINED)  # the mark lasts only the DoDamage
        self.assertFalse(getattr(p3, "damage_events", []))
        self.assertFalse(getattr(self.p1, "damage_events", []))
        # Zombies: 1x round health, dealt by the killer (stock credits it the kill), as the mod's scripted damage.
        for ent in (near, tough):
            self.assertEqual([(d, a) for d, _, a in ent.damage_events], [(ROUND_12_HEALTH, self.p1)])
            self.assertTrue(ent.get_field("bz_in_damage_dispatch"))
        self.assertEqual((near.get_field("health"), tough.get_field("health")), (0, 5000 - ROUND_12_HEALTH))
        self.assertFalse(getattr(far, "damage_events", []))
        self.assertFalse(getattr(z, "damage_events", []))
        # The pulse effect five times over at chest height, and the stock grenade explosion.
        self.assertEqual(self.world.fx, [("playfx", "fx:misc/fx_exp_raygun_impact", pos) for pos in
                                         ((400, 0, 36), (464, 0, 36), (336, 0, 36), (400, 64, 36), (400, -64, 36))])
        self.assertEqual(self.world.sounds, [("grenade_explode_default", (400, 0, 36))])

    def test_cryo_chilled_kill_defuses_it(self) -> None:
        for kw in ({"frozen": True}, {"chill_ms": 1000 - 100}):
            with self.subTest(**kw):
                self.gsc.thread_intents.clear()
                self.gsc.sim_time_ms = 1000
                self.die(self.p1, **kw)
                self.assertEqual(self.threads("bz_variants_elite_burst"), [])
                burst = self.events("burst")[-1]
                self.assertEqual((burst["state"], burst["reason"]), ("defused", "cryo"))
                # Still a player kill: the bounty and the drop.
                self.assertEqual(self.events("reward")[-1]["points"], "200")

    def test_nuke_kill_defuses_it_and_pays_nothing(self) -> None:
        z, rec = self.promote_volatile(12)
        z.set_field("attacker", self.p1)  # the last hit is not the Nuke's attacker
        z.set_field("health", 0)
        self.gsc.async_driver = lambda receiver, name, args: (UNDEFINED,) if name == "waittill" else None
        self.gsc.call_on(z, VARIANTS, "bz_variants_watch_death", rec)
        self.assertEqual(self.threads("bz_variants_elite_burst"), [])
        burst = self.events("burst")[-1]
        self.assertEqual((burst["state"], burst["reason"]), ("defused", "no_attacker"))
        reward = self.events("reward")[-1]
        self.assertEqual((reward["points"], reward["drop"]), ("0", "none"))

    def test_companion_kill_bursts_credited_to_the_companion(self) -> None:
        comp = entity("companion", (0, 0, 0))
        comp.set_field("bz_companion_id", "squad_1")
        near = self.fresh_zombie((450, 0, 0), health=ROUND_12_HEALTH)
        self.die(comp)
        self.run_burst()
        self.assertEqual([(d, a) for d, _, a in near.damage_events], [(ROUND_12_HEALTH, comp)])
        self.assertEqual(self.events("burst")[-1]["killer_kind"], "companion")

    def test_a_nuke_death_naming_a_non_player_attacker_defuses_it(self) -> None:
        # Live (#363): the stock Nuke DoDamages with no attacker, but the death notify names one that is neither a
        # player nor a Companion (killer_kind none). It must not burst.
        world = entity("world", (0, 0, 0))
        near = self.fresh_zombie((450, 0, 0), health=ROUND_12_HEALTH)
        self.die(world)
        self.assertEqual(self.threads("bz_variants_elite_burst"), [])
        burst = self.events("burst")[-1]
        self.assertEqual((burst["state"], burst["reason"]), ("defused", "no_attacker"))
        self.assertEqual((self.events("reward")[-1]["points"], self.events("reward")[-1]["drop"]), ("0", "none"))
        self.assertFalse(getattr(near, "damage_events", []))

    def test_stage_clear_cancels_a_burst_already_in_flight(self) -> None:
        self.p1.set_field("origin", vec(420, 0, 0))
        self.die(self.p1)
        self.call("bz_variants_remove_all", "gauntlet_stage_clear")
        self.assertEqual(self.run_burst(), [0.75])
        self.assertEqual(self.events("burst"), [])
        self.assertFalse(getattr(self.p1, "damage_events", []))
        self.assertEqual(self.world.fx, [])
        self.assertEqual(self.world.sounds, [])

    def test_no_burst_at_end_of_game(self) -> None:
        self.die(self.p1)
        self.level.set_field("intermission", True)
        self.assertEqual(self.run_burst(), [0.75])
        self.assertEqual(self.events("burst"), [])
        self.assertEqual(self.world.fx, [])

    def test_brute_never_bursts(self) -> None:
        z, rec = self.promote(12)
        z.set_field("health", 0)
        self.call("bz_variants_on_death", rec, self.p1)
        self.assertEqual(self.threads("bz_variants_elite_burst"), [])
        self.assertEqual(self.events("burst"), [])

    def test_removal_never_bursts(self) -> None:
        z, rec = self.promote_volatile(12)
        rec.set_field("ai", UNDEFINED)
        self.call("bz_variants_watch_removed", rec)
        self.assertEqual(self.threads("bz_variants_elite_burst"), [])
        self.assertEqual(self.events("burst"), [])


if __name__ == "__main__":
    unittest.main()
