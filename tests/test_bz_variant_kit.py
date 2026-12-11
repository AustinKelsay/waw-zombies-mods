"""Offline contracts for how the mod's own kit treats the Pack Leader (Base Zombies ADR-0013 decision 6, #270).

One test class per row of the #270 rule table. Every rule is keyed on the Zombie Variant flag
(``bz_variant_id``) the Zombie Variant module stamps on the actor, never on the map, so each check that
can run on both Hellhound maps runs on Der Riese and Shi No Numa. Each row is checked against a regular
zombie in the same call, so a rule that silently stops applying to regular zombies fails here too.

| Kit                                        | Against the Pack Leader                                   |
|--------------------------------------------|-----------------------------------------------------------|
| Cryo Cannon                                | Slows it (half speed, keeps hunting); chains pass through |
| Acid Sprayer, Enhanced Flamethrower        | Normal damage, DOT and slow                               |
| Portal Grenade                             | Never teleports it                                        |
| War Club (incl. landing smash), Boomerang  | Damage with Brawler; no knockback, no stagger             |
| Assassin                                   | 5x headshots; Ghost Slip-Through never passes through it  |
| Titan                                      | Aggro bias as on any zombie                               |
| Companions                                 | Target and damage it                                      |
| Second Chance                              | Neither pushes nor stuns it                               |
"""

from __future__ import annotations

import unittest

import tests.test_bz_elem_new as elem_new_tests
import tests.test_bz_elem_stock as elem_stock_tests
import tests.test_bz_special_weapons as special_tests
import tests.test_bz_companions as companion_tests
from tests.gsc_runtime import FakeDvarStore, GscArray, UNDEFINED
from tests.test_bz_hooks_and_build import BZ_HOOKS_MOD
from tests.waw_sim.domains.classes import BzClassesRuntime, ClassFakeEntity
from tests.waw_sim.domains.new_elements import ElemNewFakeEntity
from tests.waw_sim.domains.perks import BzPerksRuntime, PerksFakeEntity
from tests.waw_sim.domains.special_weapons import SpecialFakeEntity
from tests.waw_sim.domains.stock_elements import ElemStockFakeEntity

MOD_ROOT = special_tests.MOD_ROOT
CLASSES = "maps\\_bz_classes"
ELEM_NEW = "maps\\_bz_elem_new"
PERKS = "maps\\_bz_perks"
SPECIAL = "maps\\_bz_special_weapons"
COMPANIONS = "maps\\_bz_companions"
HELLHOUND_MAPS = ("nazi_zombie_factory", "nazi_zombie_sumpf")
# Solo round-10 Pack Leader health: 8 x the stock round-10 zombie health 1,045 (ADR-0013).
PACK_LEADER_HP = 8360
ROUND_10_HP = 1045


def pack_leader(ent):
    """What the Zombie Variant module leaves on a Pack Leader (maps\\_bz_variants::bz_variants_apply)."""
    ent.set_field("bz_variant_id", "pack_leader")
    ent.set_field("animname", "boss_zombie")
    ent.set_field("health", PACK_LEADER_HP)
    ent.set_field("maxhealth", PACK_LEADER_HP)
    ent.set_field("moveplaybackrate", 1.0)
    ent.set_field("ignoreall", False)
    return ent


def regular(ent, health: int = ROUND_10_HP):
    ent.set_field("animname", "zombie")
    ent.set_field("health", health)
    ent.set_field("maxhealth", health)
    ent.set_field("moveplaybackrate", 1.0)
    ent.set_field("ignoreall", False)
    return ent


def rate(ent) -> float:
    return float(ent.get_field("moveplaybackrate"))


def dealt(ent) -> int:
    return sum(int(e["damage"]) for e in ent.damage_events)


class TestCryoCannonSlowsWithoutFreezing(unittest.TestCase):
    def fire_along_line(self, map_name: str):
        _, gsc, player = elem_new_tests._setup_elem_new_env(map_name=map_name)
        gsc.level.set_field("round_number", 10)
        gsc.level.set_field("zombie_health", ROUND_10_HP)
        gsc.sim_time_ms = 4000
        # Five bodies 120u apart from x=200; the Pack Leader is the middle hop of the chain.
        line = []
        for idx in range(5):
            z = ElemNewFakeEntity(f"Z{idx}", ent_num=70 + idx, is_player=False, origin=(200.0 + idx * 120.0, 0.0, 0.0))
            regular(z, health=5000)
            line.append(z)
        pack_leader(line[2])
        gsc.ai_enemies.extend(line)
        gsc.bullet_trace_fn = lambda s, e: {"fraction": 0.2, "position": GscArray([200.0, 0.0, 36.0]), "entity": line[0]}
        chained = int(gsc.call(ELEM_NEW, "bz_elem_new_fire_cryo_cannon", player, "bz_cryo_cannon"))
        return gsc, line, chained

    def test_one_shot_slows_the_pack_leader_to_half_speed_and_it_keeps_hunting(self) -> None:
        for map_name in HELLHOUND_MAPS:
            with self.subTest(map=map_name):
                gsc, line, chained = self.fire_along_line(map_name)
                leader = line[2]
                self.assertEqual(len(leader.damage_events), 1)
                self.assertGreater(dealt(leader), 0)
                # Cryo state holds (Shatter and the thaw watcher work as on any zombie), but it is a slow.
                self.assertTrue(leader.get_field("bz_is_frozen"))
                self.assertAlmostEqual(rate(leader), 0.5)
                self.assertFalse(leader.get_field("ignoreall"))
                self.assertFalse(bool(leader.get_field("bz_cc_forced_ignoreall")))
                # A regular zombie on the same shot is frozen solid.
                self.assertAlmostEqual(rate(line[1]), 0.01)
                self.assertTrue(line[1].get_field("ignoreall"))

    def test_chains_pass_through_the_pack_leader(self) -> None:
        for map_name in HELLHOUND_MAPS:
            with self.subTest(map=map_name):
                gsc, line, chained = self.fire_along_line(map_name)
                self.assertEqual(chained, 5)
                for idx in (3, 4):  # the hops past it
                    self.assertTrue(line[idx].get_field("bz_is_frozen"), idx)
                    self.assertAlmostEqual(rate(line[idx]), 0.01)
                event = [e for e in gsc.emitted_events if e.startswith("BZ_EVENT|ELEM_CRYO_FREEZE|")][-1]
                self.assertIn("chains=5", event)
                self.assertIn("frozen=5", event)

    def test_the_slow_ends_with_the_thaw(self) -> None:
        gsc, line, _ = self.fire_along_line("nazi_zombie_factory")
        leader = line[2]
        gsc.sim_time_ms = 4000 + 5000 + 1  # the 5 s Cryo duration
        self.assertAlmostEqual(float(gsc.call(BZ_HOOKS_MOD, "bz_recompute_zombie_move_rate", leader)), 1.0)
        self.assertFalse(leader.get_field("bz_is_frozen"))
        self.assertFalse(leader.get_field("ignoreall"))

    def test_a_stronger_slow_still_wins_and_a_weaker_one_does_not(self) -> None:
        gsc, line, _ = self.fire_along_line("nazi_zombie_factory")
        leader = line[2]
        leader.set_field("bz_crossbow_pin_until", 9000)
        self.assertAlmostEqual(float(gsc.call(BZ_HOOKS_MOD, "bz_recompute_zombie_move_rate", leader)), 0.30)
        leader.set_field("bz_crossbow_pin_until", 0)
        leader.set_field("bz_acid_slow_until", 9000)
        self.assertAlmostEqual(float(gsc.call(BZ_HOOKS_MOD, "bz_recompute_zombie_move_rate", leader)), 0.5)


class TestAcidAndFlamethrowerAreNormal(unittest.TestCase):
    def test_acid_sprayer_stream_damages_slows_and_makes_brittle_as_on_a_regular_zombie(self) -> None:
        _, gsc, player = elem_new_tests._setup_elem_new_env(map_name="nazi_zombie_factory")
        gsc.level.set_field("round_number", 10)
        gsc.level.set_field("zombie_health", ROUND_10_HP)
        gsc.sim_time_ms = 5000
        leader = pack_leader(ElemNewFakeEntity("Leader", ent_num=10, is_player=False, origin=(120.0, 0.0, 0.0)))
        zombie = regular(ElemNewFakeEntity("Zombie", ent_num=11, is_player=False, origin=(120.0, 60.0, 0.0)), 5000)
        gsc.ai_enemies.extend([leader, zombie])
        out = []
        for z in (leader, zombie):
            out.append(gsc.call(BZ_HOOKS_MOD, "bz_actor_damage_dispatch", z, player, player, 10, 0, "MOD_BURNED",
                                "bz_acid_sprayer", z.get_field("origin"), GscArray([1, 0, 0]), "torso_upper", 0))
        self.assertEqual(out[0], out[1])
        self.assertGreater(out[0], 10)
        self.assertAlmostEqual(rate(leader), rate(zombie))
        self.assertAlmostEqual(rate(leader), 0.6)
        self.assertTrue(gsc.call(ELEM_NEW, "bz_elem_new_is_acid_brittle_active", leader))

    def test_enhanced_flamethrower_melts_and_burns_on_round_health_not_the_boss_health(self) -> None:
        _, gsc, player = elem_stock_tests._setup_elem_stock_env(map_name="nazi_zombie_factory")
        gsc.level.set_field("round_number", 10)
        gsc.level.set_field("zombie_health", ROUND_10_HP)
        player.set_field("origin", GscArray([0, 0, 0]))
        leader = pack_leader(ElemStockFakeEntity("Leader", ent_num=30, is_player=False))
        leader.set_field("origin", GscArray([192, 0, 0]))
        zombie = regular(ElemStockFakeEntity("Zombie", ent_num=31, is_player=False))
        zombie.set_field("origin", GscArray([0, 192, 0]))
        out = []
        for z in (leader, zombie):
            out.append(gsc.call(BZ_HOOKS_MOD, "bz_actor_damage_dispatch", z, player, player, 30, 0, "MOD_BURNED",
                                "m2_flamethrower_zombie", z.get_field("origin"), GscArray([1, 0, 0]), "torso_upper", 0))
        # Close range, base flamethrower at round 10: base 30 + close melt 292 = 322 on both.
        self.assertEqual(out, [322, 322])
        self.assertTrue(leader.get_field("bz_flame_dot_active"))
        self.assertEqual(leader.get_field("bz_flame_dot_damage"), zombie.get_field("bz_flame_dot_damage"))
        self.assertAlmostEqual(rate(leader), 0.8)


class TestPortalGrenadeNeverTeleportsIt(unittest.TestCase):
    def test_portal_warps_the_squad_and_leaves_the_pack_leader_in_place(self) -> None:
        for map_name in HELLHOUND_MAPS:
            with self.subTest(map=map_name):
                _, gsc, p1 = special_tests._setup_special_env(map_name=map_name)
                p1.set_pos(500.0, 500.0, 0.0)
                p1.set_angles(0.0, 0.0, 0.0)
                spawn = SpecialFakeEntity("spawn_0", ent_num=90, is_player=False)
                spawn.set_pos(-100.0, -200.0, 64.0)
                gsc.world_entities[("targetname", "initial_spawn_points")] = [spawn]
                self.assertTrue(special_tests._wall_buy(gsc, p1, "portal_grenade"))
                gsc.sim_time_ms = 5000
                p1.current_weapon = "bz_portal_grenade"
                gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", p1, "bz_portal_grenade")
                portal = gsc.level.get_field("bz_special_portals")[0]
                at = portal.get_pos()
                # The Pack Leader stands on the portal with the thrower.
                leader = pack_leader(SpecialFakeEntity("Leader", ent_num=81, is_player=False))
                leader.set_pos(at[0], at[1], at[2])
                gsc.ai_enemies.append(leader)
                p1.set_pos(at[0] + 10.0, at[1], at[2])

                warped = gsc.call(SPECIAL, "bz_special_portal_tick", portal, p1)

                self.assertEqual(warped, 1)  # the thrower only
                self.assertLess(abs(p1.get_pos()[0] - (-100.0)), 64.0)
                self.assertEqual(leader.origin_history, [])
                self.assertEqual(leader.get_pos(), at)
                teleports = [e for e in gsc.emitted_events if e.startswith("BZ_EVENT|SPECIAL_PORTAL_TELEPORT|")]
                self.assertEqual(len(teleports), 1)
                self.assertIn("target=", teleports[0])


class TestWarClubAndBoomerangDamageWithoutKnockback(unittest.TestCase):
    def setUp(self) -> None:
        self.maps = HELLHOUND_MAPS

    def arm(self, map_name: str, brawler: int):
        _, gsc, p1 = special_tests._setup_special_env(map_name=map_name)
        gsc.level.set_field("round_number", 10)
        gsc.level.set_field("zombie_health", ROUND_10_HP)
        self.assertTrue(special_tests._wall_buy(gsc, p1, "war_club"))
        if brawler:
            self.assertTrue(special_tests._buy_brawler(gsc, p1, brawler))
        p1.set_pos(0.0, 0.0, 0.0)
        p1.set_angles(0.0, 0.0, 0.0)
        leader = pack_leader(SpecialFakeEntity("Leader", ent_num=90, is_player=False))
        leader.set_pos(50.0, 0.0, 0.0)
        zombie = regular(SpecialFakeEntity("Zombie", ent_num=91, is_player=False), health=5000)
        zombie.set_pos(60.0, 20.0, 0.0)
        gsc.ai_enemies.extend([leader, zombie])
        return gsc, p1, leader, zombie

    def assert_unmoved(self, leader, zombie) -> None:
        self.assertEqual(leader.origin_history, [])
        self.assertIs(leader.get_field("bz_war_club_staggered"), UNDEFINED)
        self.assertIs(leader.get_field("bz_war_club_stagger_until"), UNDEFINED)
        self.assertAlmostEqual(rate(leader), 1.0)
        self.assertFalse(leader.get_field("ignoreall"))
        # The regular zombie beside it is knocked back and staggered by the same swing.
        self.assertNotEqual(zombie.origin_history, [])
        self.assertTrue(zombie.get_field("bz_war_club_staggered"))
        self.assertAlmostEqual(rate(zombie), 0.01)

    def test_swing_and_landing_smash_damage_it_without_knockback_or_stagger(self) -> None:
        for map_name in self.maps:
            for full_circle in (False, True):
                with self.subTest(map=map_name, landing=full_circle):
                    gsc, p1, leader, zombie = self.arm(map_name, brawler=2)
                    res = gsc.call(SPECIAL, "bz_special_war_club_smash", p1, UNDEFINED, GscArray([56.0, 0.0, 36.0]),
                                   True, 1500, full_circle)
                    self.assertEqual(int(res.get_field("landing")), int(full_circle))
                    self.assertEqual(int(res.get_field("knockbacks")), 1)  # the regular zombie only
                    self.assertGreater(dealt(leader), 0)
                    self.assert_unmoved(leader, zombie)

    def test_stock_melee_hit_scales_on_round_health_with_brawler_not_on_the_boss_health(self) -> None:
        # The War Club's direct hit is 4x stock, at least 600, or half the zombie's health. Half the Pack
        # Leader's own 8,360 is 4,180, x2.5 with Brawler II = 10,450: a one-shot kill. It uses a regular
        # zombie's round health instead, as the swing smash does: max(600, 1,045 / 2) x tier.
        for tier, expected in ((0, 600), (1, 900), (2, 1500)):
            with self.subTest(brawler=tier):
                gsc, p1, leader, zombie = self.arm("nazi_zombie_factory", brawler=tier)
                dmg = gsc.call(BZ_HOOKS_MOD, "bz_actor_damage_dispatch", leader, p1, p1, 150, 0, "MOD_MELEE",
                               "knife", GscArray([50.0, 0.0, 36.0]), GscArray([1, 0, 0]), "torso_upper", 0)
                self.assertEqual(dmg, expected)
                self.assertGreater(int(leader.get_field("health")), 0)
                self.assert_unmoved(leader, zombie)

    def test_push_helper_refuses_a_zombie_variant(self) -> None:
        gsc, p1, leader, _ = self.arm("nazi_zombie_sumpf", brawler=0)
        pushed = gsc.call(SPECIAL, "bz_special_push_zombie_safely", leader, GscArray([0.0, 0.0, 0.0]),
                          GscArray([1.0, 0.0, 0.0]), 118)
        self.assertFalse(pushed)
        self.assertEqual(leader.origin_history, [])

    def test_blade_boomerang_damages_it_with_brawler_and_never_moves_it(self) -> None:
        for map_name in self.maps:
            with self.subTest(map=map_name):
                gsc, p1, leader, zombie = self.arm(map_name, brawler=1)
                pierced = GscArray()
                hits = gsc.call(SPECIAL, "bz_special_boomerang_pierce_at", p1, GscArray([50.0, 0.0, 20.0]), 1200, 6,
                                pierced)
                self.assertEqual(hits, 2)
                self.assertEqual(dealt(leader), dealt(zombie))
                self.assertEqual(dealt(leader), 1200)
                self.assertEqual(leader.origin_history, [])


class TestAssassinAgainstThePackLeader(unittest.TestCase):
    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.gsc = BzClassesRuntime(MOD_ROOT, self.dvars)
        self.p1 = ClassFakeEntity("PlayerOne", ent_num=0, origin=(0, 0, 64))
        self.p1.set_field("score", 50000)
        self.p1.give_weapon("thompson", make_current=True)
        self.gsc.players.append(self.p1)
        for gate in ("bz_enabled", "bz_perks_enabled", "bz_classes_enabled", "bz_pap_enabled"):
            self.dvars.set(gate, "1")
        self.gsc.call(CLASSES, "bz_classes_register")
        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:assassin")
        self.open_contents = self.p1.contents

    def leader_at(self, x: float):
        return pack_leader(ClassFakeEntity("Leader", ent_num=60, is_player=False, origin=(x, 0, 64)))

    def test_headshots_deal_5x(self) -> None:
        leader = self.leader_at(36)
        self.gsc.zombies.append(leader)
        for loc, expected in (("head", 500), ("neck", 500), ("torso_upper", 100)):
            dmg = self.gsc.call(BZ_HOOKS_MOD, "bz_actor_damage_dispatch", leader, self.p1, self.p1, 100, 0,
                                "MOD_RIFLE_BULLET", "thompson", UNDEFINED, UNDEFINED, loc, 0)
            self.assertEqual(dmg, expected, loc)

    def test_ghost_slip_through_never_starts_on_the_pack_leader(self) -> None:
        leader = self.leader_at(36)
        self.gsc.zombies.append(leader)
        self.p1.set_velocity(200, 0, 0)
        self.assertEqual(self.gsc.call(CLASSES, "bz_assassin_ghost_tick", self.p1), 0)
        self.assertEqual(self.p1.contents, self.open_contents)
        # A regular zombie in the same spot is slipped through.
        regular(leader).set_field("bz_variant_id", UNDEFINED)
        self.assertEqual(self.gsc.call(CLASSES, "bz_assassin_ghost_tick", self.p1), 1)
        self.assertEqual(self.p1.contents, 0)

    def test_reaching_the_pack_leader_ends_a_slip_through_already_under_way(self) -> None:
        zombie = regular(ClassFakeEntity("Zombie", ent_num=61, is_player=False, origin=(30, 0, 64)))
        self.gsc.zombies.append(zombie)
        self.p1.set_velocity(200, 0, 0)
        self.assertEqual(self.gsc.call(CLASSES, "bz_assassin_ghost_tick", self.p1), 1)
        self.assertEqual(self.p1.contents, 0)
        # The Pack Leader right behind the zombie: the player-side contents would pass it too.
        self.gsc.zombies.append(self.leader_at(40))
        self.assertEqual(self.gsc.call(CLASSES, "bz_assassin_ghost_tick", self.p1), 0)
        self.assertEqual(self.p1.contents, self.open_contents)
        self.assertFalse(self.p1.get_field("bz_assassin_ghosting"))

    def test_moving_away_from_the_pack_leader_keeps_a_slip_through(self) -> None:
        zombie = regular(ClassFakeEntity("Zombie", ent_num=61, is_player=False, origin=(30, 0, 64)))
        self.gsc.zombies.extend([zombie, self.leader_at(-30)])
        self.p1.set_velocity(200, 0, 0)
        self.assertEqual(self.gsc.call(CLASSES, "bz_assassin_ghost_tick", self.p1), 1)
        self.assertEqual(self.p1.contents, 0)


class TestTitanAggroIsNormal(unittest.TestCase):
    def test_titan_aggro_bias_pulls_the_pack_leader(self) -> None:
        dvars = FakeDvarStore()
        gsc = BzClassesRuntime(MOD_ROOT, dvars)
        titan = ClassFakeEntity("Titan", ent_num=0, origin=(0, 0, 64))
        ally = ClassFakeEntity("Ally", ent_num=1, origin=(400, 0, 64))
        for p in (titan, ally):
            p.set_field("score", 50000)
            p.give_weapon("thompson", make_current=True)
        gsc.players.extend([titan, ally])
        for gate in ("bz_enabled", "bz_perks_enabled", "bz_classes_enabled", "bz_pap_enabled"):
            dvars.set(gate, "1")
        gsc.call(CLASSES, "bz_classes_register")
        gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        gsc.call(BZ_HOOKS_MOD, "bz_init")
        gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", titan, "bz_station_class", "buy_class:titan")
        # 260u from the Titan (weighted 130) and 140u from the ally: the Titan wins, as on any zombie.
        leader = pack_leader(ClassFakeEntity("Leader", ent_num=10, is_player=False, origin=(260, 0, 64)))
        gsc.zombies.append(leader)
        self.assertEqual(gsc.call(CLASSES, "bz_titan_apply_aggro_bias", titan), 1)
        self.assertIs(leader.get_field("favoriteenemy"), titan)


class TestCompanionsTargetAndDamageIt(unittest.TestCase):
    def test_companion_picks_the_pack_leader_and_its_bullets_hurt_it(self) -> None:
        for map_name in HELLHOUND_MAPS:
            with self.subTest(map=map_name):
                _, gsc, players = companion_tests._setup(map_name)
                companion_tests._hire(gsc, players[0])
                (comp,) = companion_tests._companions(gsc)
                comp.set_pos(0.0, 0.0, 0.0)
                # No miss roll and no spread (#396): this is the hit contract.
                comp.set_field("bz_miss_pct", 0)
                comp.set_field("bz_spread", 0)
                players[0].set_pos(-2000.0, 0.0, 0.0)
                leader = pack_leader(companion_tests._zombie("Leader", 600.0, 0.0, health=PACK_LEADER_HP))

                def hit(shot):
                    x, y, _ = leader.get_pos()
                    if (x, y) == (float(shot["end"][0]), float(shot["end"][1])):
                        leader.set_field("health", int(leader.get_field("health")) - 130)

                gsc.magic_bullet_fn = hit
                gsc.ai_enemies.append(leader)
                self.assertIs(gsc.call(COMPANIONS, "bz_companions_find_target", comp), leader)
                for now in (700, 1000):
                    gsc.sim_time_ms = now
                    gsc.call(COMPANIONS, "bz_companions_tick_combat", comp, now)
                self.assertIs(comp.get_field("bz_target"), leader)
                self.assertTrue(gsc.magic_bullets)
                self.assertLess(int(leader.get_field("health")), PACK_LEADER_HP)


class TestSecondChanceDoesNotStunIt(unittest.TestCase):
    def test_second_chance_pushes_and_stuns_the_zombies_around_but_not_the_pack_leader(self) -> None:
        dvars = FakeDvarStore()
        gsc = BzPerksRuntime(MOD_ROOT, dvars)
        player = PerksFakeEntity("ApexPlayer", ent_num=0)
        player.set_field("score", 300000)
        player.set_field("health", 100)
        player.set_field("maxhealth", 100)
        player.set_field("origin", GscArray([100, 100, 0]))
        player.give_weapon("thompson", make_current=True, stock=200)
        gsc.players.append(player)
        for gate in ("bz_enabled", "bz_perks_enabled", "bz_classes_enabled", "bz_pap_enabled"):
            dvars.set(gate, "1")
        gsc.call(PERKS, "bz_perks_register")
        gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        gsc.call(BZ_HOOKS_MOD, "bz_init")
        self.assertTrue(gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", player, "bz_station_perks", "buy_apex:second_chance"))

        leader = pack_leader(PerksFakeEntity("Leader", ent_num=40, is_player=False))
        leader.set_field("origin", GscArray([140, 100, 0]))
        zombie = regular(PerksFakeEntity("Zombie", ent_num=41, is_player=False), health=250)
        zombie.set_field("origin", GscArray([150, 100, 0]))
        gsc.zombies.extend([leader, zombie])
        gsc.sim_time_ms = 25000

        # The Pack Leader's own lethal swing is the one Second Chance saves.
        dmg = gsc.call_on(player, BZ_HOOKS_MOD, "bz_player_damage_override", leader, leader, 300, 0, "MOD_MELEE",
                          "none", GscArray([100, 100, 0]), GscArray([-1, 0, 0]), "none", 0, 0)
        self.assertEqual(dmg, 0)

        self.assertEqual(float(leader.get_field("origin")[0]), 140.0)
        self.assertIs(leader.get_field("bz_second_chance_stun_until"), UNDEFINED)
        self.assertAlmostEqual(rate(leader), 1.0)
        self.assertFalse(leader.get_field("ignoreall"))
        self.assertGreater(float(zombie.get_field("origin")[0]), 150.0)
        self.assertAlmostEqual(rate(zombie), 0.01)
        self.assertTrue(zombie.get_field("ignoreall"))


if __name__ == "__main__":
    unittest.main()
