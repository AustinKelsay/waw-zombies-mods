"""One swing, one hit: Assassin Backstab against the forward melee and the War Club smash (ADR-0009).

Runs the real GSC through the special-weapons simulator. Each case is a timing or state a live swing
can produce: the club's landing smash arriving before or after the old Backstab delay, a teammate's bullet
during the delay, the Backstab's damage matching the forward hit, a held melee key through touchdown.
"""

from __future__ import annotations

import unittest

from tests.gsc_runtime import BuiltinRegistry
from tests.test_bz_special_weapons import (
    BZ_HOOKS_MOD,
    BZ_SPECIAL_MOD,
    SpecialFakeEntity,
    _setup_special_env,
)

CLASSES = "maps\\_bz_classes"


class StopWatcher(Exception):
    pass


class SwingHitCase(unittest.TestCase):
    def setUp(self) -> None:
        self.dvars, self.gsc, self.player = _setup_special_env()
        self.dvars.set("bz_classes_enabled", "1")
        self.gsc.sim_time_ms = 10000

    def buy(self, player, menu, action) -> None:
        self.assertTrue(self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", player, menu, action))

    def wall_buy(self, player, item) -> None:
        """Melee Slot weapons come from wall buys (ADR-0011)."""
        self.assertTrue(self.gsc.call("maps\\_bz_stations", "bz_wallbuy_purchase", player, item, ""))

    def brawler(self, player, tier) -> None:
        """Brawler, and Brawler II for tier 2: the melee perk that replaced the PaP melee upgrades."""
        self.buy(player, "bz_station_perks", "buy_perk:brawler")
        if tier >= 2:
            self.buy(player, "bz_station_perks", "buy_t2:brawler")

    def zombie(self, name, x, health, ent_num):
        z = SpecialFakeEntity(name, ent_num=ent_num, is_player=False)
        z.set_pos(x, 0, 0)
        z.set_field("health", health)
        self.gsc.ai_enemies.append(z)
        return z

    def run_thread(self, module, function, player) -> None:
        for index, (receiver, name, args) in enumerate(self.gsc.thread_intents):
            if receiver is player and name == function:
                self.gsc.thread_intents.pop(index)
                return self.gsc.call_on(player, module, function, *args)
        self.fail(f"No queued {function} thread for {player.name}")

    def queued(self, function) -> bool:
        return any(name == function for _, name, _ in self.gsc.thread_intents)

    def smashes(self) -> list[str]:
        return [e for e in self.gsc.emitted_events if "SPECIAL_WAR_CLUB_SMASH" in e]


class TestWarClubBackstabIsOneSwing(SwingHitCase):
    def setUp(self) -> None:
        super().setUp()
        self.buy(self.player, "bz_station_class", "buy_class:assassin")
        self.wall_buy(self.player, "war_club")
        self.gsc.level.set_field("zombie_health", 2500)

    def airborne_press(self, touchdown_after_ms: int) -> None:
        p = self.player
        p.on_ground = False
        p.set_pos(0, 0, 32)
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_track_player_air", p)
        self.gsc.sim_time_ms = 10150
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_trigger_war_club_swing", p)
        # The backstab loop sees the same press: for the club it starts nothing of its own.
        self.gsc.call_on(p, CLASSES, "bz_assassin_backstab_begin", p)
        self.assertFalse(self.queued("bz_assassin_backstab_resolve"))
        self.gsc.sim_time_ms = 10150 + touchdown_after_ms
        p.on_ground = True
        p.set_pos(0, 0, 0)
        self.run_thread(BZ_SPECIAL_MOD, "bz_special_war_club_landing_resolve", p)

    def test_the_landing_smash_arriving_before_or_after_250_ms_hits_the_rear_zombie_once(self) -> None:
        for touchdown in (200, 350):
            with self.subTest(touchdown_ms=touchdown):
                self.setUp()
                rear = self.zombie("rear", -55, 2500, 10)
                self.airborne_press(touchdown)
                self.assertEqual(len(rear.damage_events), 1, [e["damage"] for e in rear.damage_events])
                self.assertEqual(len(self.smashes()), 1)

    def test_a_grounded_swing_backstabs_the_rear_zombie_the_frontal_cone_misses_exactly_once(self) -> None:
        front = self.zombie("front", 60, 2200, 10)
        rear = self.zombie("rear", -60, 2200, 11)
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_trigger_war_club_swing", self.player)
        self.gsc.call_on(self.player, CLASSES, "bz_assassin_backstab_begin", self.player)
        self.assertFalse(self.queued("bz_assassin_backstab_resolve"))
        self.assertEqual(len(front.damage_events), 1)
        self.assertEqual(len(rear.damage_events), 1)

    def test_the_club_backstab_deals_the_forward_hit_damage_scaled_from_round_health(self) -> None:
        front = self.zombie("front", 60, 2200, 10)
        rear = self.zombie("rear", -60, 2200, 11)
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_trigger_war_club_swing", self.player)
        self.assertEqual([e["damage"] for e in rear.damage_events], [e["damage"] for e in front.damage_events])

    def test_rear_direct_and_cleave_share_smash_knockback_and_telemetry(self) -> None:
        for pap, reach, wide, direct, cleave in (
            (False, -100, (-40, 85), 1250, 937),
            # Brawler II: the heavy smash at 2.5x (1250 * 2.5 = 3125, cleave 85% = 2656), ADR-0011.
            (True, -140, (-70, 120), 3125, 2656),
        ):
            with self.subTest(pap=pap):
                self.setUp()
                if pap:
                    self.brawler(self.player, 2)
                front = self.zombie("front", 50, 10000, 10)
                rear = self.zombie("rear", -50, 10000, 11)
                far = self.zombie("far", reach, 10000, 12)
                oblique = self.zombie("wide", wide[0], 10000, 13)
                oblique.set_pos(*wide, 0)
                side = self.zombie("side", 0, 10000, 14)
                side.set_pos(0, 60, 0)
                front_cleave = self.zombie("front_cleave", -reach, 10000, 15)
                overlap = self.zombie("front_cone_overlap", -10, 10000, 16)
                overlap.set_pos(-10, 90, 0)
                self.gsc.call(BZ_SPECIAL_MOD, "bz_special_trigger_war_club_swing", self.player)
                for z, expected in ((front, direct), (rear, direct), (far, cleave), (oblique, cleave),
                                    (front_cleave, cleave)):
                    self.assertEqual([e["damage"] for e in z.damage_events], [expected], z.name)
                    self.assertEqual(z.get_field("bz_knockback_seq"), 1, z.name)
                    self.assertTrue(z.get_field("bz_war_club_staggered"), z.name)
                # PaP's ordinary cone already includes the perpendicular side;
                # only one cleave, never an additional Backstab.
                self.assertEqual([e["damage"] for e in side.damage_events], [cleave] if pap else [])
                # The near-rear overlap (-0.35 <= dot < 0) also belongs
                # to PaP's ordinary front cone, not Assassin telemetry.
                self.assertEqual([e["damage"] for e in overlap.damage_events], [cleave] if pap else [])
                events = [e for e in self.gsc.emitted_events if "ASSASSIN_BACKSTAB" in e]
                self.assertEqual(len(events), 1)
                self.assertIn(f"hits=3;damage={direct + 2 * cleave}", events[0])

    def test_the_guest_assassins_smash_uses_the_guests_position_and_class(self) -> None:
        host = self.player
        host.set_pos(500, 500, 0)
        host.set_field("bz_class", "")  # the host is not the Assassin
        guest = SpecialFakeEntity("Guest", ent_num=1, is_player=True)
        guest.set_pos(0, 0, 0)
        guest.set_angles(0, 90, 0)
        guest.set_field("score", 50000)
        guest.give_weapon("thompson", make_current=True)
        self.gsc.players.append(guest)
        self.buy(guest, "bz_station_class", "buy_class:assassin")
        self.wall_buy(guest, "war_club")
        front = self.zombie("front", 0, 10000, 10)
        front.set_pos(0, 50, 0)
        rear = self.zombie("rear", 0, 10000, 11)
        rear.set_pos(0, -100, 0)
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_trigger_war_club_swing", guest)
        self.assertEqual([e["damage"] for e in front.damage_events], [1250])
        self.assertEqual([e["damage"] for e in rear.damage_events], [937])
        self.assertIs(rear.damage_events[0]["attacker"], guest)
        events = [e for e in self.gsc.emitted_events if "ASSASSIN_BACKSTAB" in e]
        self.assertEqual(len(events), 1)
        self.assertIn("player=Guest", events[0])

    def test_the_backstab_is_the_players_own_swing_only(self) -> None:
        other = SpecialFakeEntity("Other", ent_num=1, is_player=True)
        other.set_pos(500, 500, 0)
        self.gsc.players.append(other)
        rear = self.zombie("rear", -60, 2200, 10)
        self.gsc.call(BZ_HOOKS_MOD, "bz_mark_swing_hit", rear, other)
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_trigger_war_club_swing", self.player)
        self.assertEqual(len(rear.damage_events), 1)


class TestBackstabKnifeAndBowie(SwingHitCase):
    def setUp(self) -> None:
        super().setUp()
        self.buy(self.player, "bz_station_class", "buy_class:assassin")

    def test_a_teammates_bullet_during_the_delay_does_not_cancel_the_backstab(self) -> None:
        p = self.player
        teammate = SpecialFakeEntity("teammate", ent_num=1, is_player=True)
        self.gsc.players.append(teammate)
        rear = self.zombie("rear", -60, 1000, 10)
        self.assertEqual(self.gsc.call_on(p, CLASSES, "bz_assassin_backstab_begin", p), 1)
        rear.set_field("health", 990)
        rear.set_field("damagetaken", 10)
        self.gsc.call_on(rear, BZ_HOOKS_MOD, "bz_global_damage_wrapper", "MOD_RIFLE_BULLET", "torso_upper", rear.get_field("origin"), teammate)
        self.gsc.sim_time_ms += 250
        self.run_thread(CLASSES, "bz_assassin_backstab_resolve", p)
        self.assertEqual(rear.get_field("health"), 840)

    def test_the_forward_knife_hit_still_stops_a_second_hit_on_the_same_zombie(self) -> None:
        p = self.player
        z = self.zombie("rear", -40, 1000, 10)
        self.assertEqual(self.gsc.call_on(p, CLASSES, "bz_assassin_backstab_begin", p), 1)
        z.set_field("health", 850)
        z.set_field("damagetaken", 150)
        self.gsc.call_on(z, BZ_HOOKS_MOD, "bz_global_damage_wrapper", "MOD_MELEE", "torso_upper", z.get_field("origin"), p)
        self.gsc.sim_time_ms += 250
        self.run_thread(CLASSES, "bz_assassin_backstab_resolve", p)
        self.assertEqual(z.get_field("health"), 850)

    def test_two_assassins_each_backstab_the_same_living_zombie(self) -> None:
        p1 = self.player
        p2 = SpecialFakeEntity("Teammate", ent_num=1, is_player=True)
        p2.set_pos(0, 10, 0)
        p2.set_field("score", 50000)
        p2.give_weapon("thompson", make_current=True)
        self.gsc.players.append(p2)
        self.buy(p2, "bz_station_class", "buy_class:assassin")
        zombie = self.zombie("rear", -55, 1000, 10)
        for p, time_ms in ((p1, 10000), (p2, 10050)):
            self.gsc.sim_time_ms = time_ms
            self.assertEqual(self.gsc.call_on(p, CLASSES, "bz_assassin_backstab_begin", p), 1)
        for p, time_ms in ((p1, 10250), (p2, 10300)):
            self.gsc.sim_time_ms = time_ms
            self.run_thread(CLASSES, "bz_assassin_backstab_resolve", p)
        self.assertEqual([e["attacker"].name for e in zombie.damage_events], [p1.name, p2.name])

    def test_a_teammates_melee_on_the_same_zombie_does_not_erase_my_forward_hit(self) -> None:
        p = self.player
        teammate = SpecialFakeEntity("teammate", ent_num=1, is_player=True)
        teammate.set_pos(-100, 0, 0)
        self.gsc.players.append(teammate)
        zombie = self.zombie("shared", -40, 1000, 10)
        self.assertEqual(self.gsc.call_on(p, CLASSES, "bz_assassin_backstab_begin", p), 1)
        p.set_angles(0, 180, 0)
        for attacker, hit_ms in ((p, 10100), (teammate, 10200)):
            self.gsc.sim_time_ms = hit_ms
            zombie.set_field("health", int(zombie.get_field("health")) - 150)  # native melee damage
            zombie.set_field("damagetaken", 150)
            self.gsc.call_on(zombie, BZ_HOOKS_MOD, "bz_global_damage_wrapper", "MOD_MELEE", "torso_upper", zombie.get_field("origin"), attacker)
        p.set_angles(0, 0, 0)
        self.gsc.sim_time_ms = 10250
        self.run_thread(CLASSES, "bz_assassin_backstab_resolve", p)
        self.assertEqual(zombie.get_field("health"), 700)

    def test_a_backstab_on_a_frozen_zombie_shatters_it_once(self) -> None:
        p = self.player
        z = self.zombie("rear", -60, 2000, 10)
        z.set_field("bz_is_frozen", True)
        z.set_field("bz_cryo_frozen_until", self.gsc.sim_time_ms + 3000)
        for _ in range(2):
            self.assertEqual(self.gsc.call_on(p, CLASSES, "bz_assassin_backstab_begin", p), 1)
            self.gsc.sim_time_ms += 250
            self.run_thread(CLASSES, "bz_assassin_backstab_resolve", p)
            self.gsc.sim_time_ms += 300
        self.assertEqual([e["damage"] for e in z.damage_events], [375, 150])
        self.assertFalse(z.get_field("bz_is_frozen"))

    def test_a_brawler_ii_bowie_backstab_kills_while_holding_a_weapon_that_zeroes_scripted_damage(self) -> None:
        # Brawler II Bowie: 1000 x 2.5 = 2500 a hit, forward and rear alike (ADR-0011).
        p = self.player
        self.wall_buy(p, "equip_bowie")
        self.brawler(p, 2)
        p.give_weapon("m2_flamethrower_zombie", make_current=True)
        rear = self.zombie("rear", -55, 2500, 10)
        forward = self.zombie("forward", 55, 1500, 11)
        forward.set_field("maxhealth", 2500)
        forward.set_field("damagetaken", 1000)

        def damage(runtime, receiver, method, args, line):
            if method == "dodamage" and args[2] is p and len(args) == 3:
                return True, None  # the held Flamethrower's locNone multiplier: no damage
            return False, None

        self.gsc.registries = (BuiltinRegistry(methods=damage), *self.gsc.registries)
        self.assertEqual(self.gsc.call_on(p, CLASSES, "bz_assassin_backstab_begin", p), 1)
        self.gsc.call_on(forward, BZ_HOOKS_MOD, "bz_global_damage_wrapper", "MOD_MELEE", "torso_upper", forward.get_field("origin"), p)
        self.gsc.sim_time_ms += 250
        self.run_thread(CLASSES, "bz_assassin_backstab_resolve", p)
        self.assertEqual((forward.get_field("health"), rear.get_field("health")), (0, 0))


    def test_a_nonlethal_knife_backstab_lands_while_holding_a_weapon_that_zeroes_scripted_damage(self) -> None:
        p = self.player
        p.give_weapon("m2_flamethrower_zombie", make_current=True)
        front = self.zombie("front", 55, 1000, 10)
        rear = self.zombie("rear", -55, 1000, 11)

        def damage(runtime, receiver, method, args, line):
            if method == "dodamage" and args[2] is p and len(args) == 3:
                return True, None  # the held Flamethrower's locNone multiplier: no damage
            return False, None

        self.gsc.registries = (BuiltinRegistry(methods=damage), *self.gsc.registries)
        self.assertEqual(self.gsc.call_on(p, CLASSES, "bz_assassin_backstab_begin", p), 1)
        front.set_field("health", 850)  # the stock knife hit
        front.set_field("damagetaken", 150)
        self.gsc.call_on(front, BZ_HOOKS_MOD, "bz_global_damage_wrapper", "MOD_MELEE", "torso_upper", front.get_field("origin"), p)
        self.gsc.sim_time_ms += 250
        self.run_thread(CLASSES, "bz_assassin_backstab_resolve", p)
        self.assertEqual((front.get_field("health"), rear.get_field("health")), (850, 850))

    def test_a_frozen_zombie_shatters_for_the_same_damage_in_front_and_behind_while_holding_a_flamethrower(self) -> None:
        p = self.player
        p.give_weapon("m2_flamethrower_zombie", make_current=True)
        front = self.zombie("front", 55, 1000, 10)
        rear = self.zombie("rear", -55, 1000, 11)
        for z in (front, rear):
            z.set_field("bz_is_frozen", True)
            z.set_field("bz_cryo_frozen_until", self.gsc.sim_time_ms + 3000)

        def damage(runtime, receiver, method, args, line):
            if method == "dodamage" and len(args) == 3 and args[2] is p:
                return True, None  # the held Flamethrower's locNone multiplier: no damage
            return False, None

        self.gsc.registries = (BuiltinRegistry(methods=damage), *self.gsc.registries)
        self.assertEqual(self.gsc.call_on(p, CLASSES, "bz_assassin_backstab_begin", p), 1)
        front.set_field("health", 850)  # the stock knife hit
        front.set_field("damagetaken", 150)
        front.set_field("damageweapon", "m2_flamethrower_zombie")
        self.gsc.call_on(front, BZ_HOOKS_MOD, "bz_global_damage_wrapper", "MOD_MELEE", "torso_upper", front.get_field("origin"), p)
        self.gsc.sim_time_ms += 250
        self.run_thread(CLASSES, "bz_assassin_backstab_resolve", p)
        self.assertEqual((1000 - front.get_field("health"), 1000 - rear.get_field("health")), (375, 375))

    def test_with_classes_off_the_forward_melee_bonus_keeps_mains_lethal_only_bypass(self) -> None:
        p = self.player
        self.dvars.set("bz_classes_enabled", "0")  # the Assassin class is still recorded on the player
        p.give_weapon("m2_flamethrower_zombie", make_current=True)
        front = self.zombie("front", 55, 1000, 10)
        front.set_field("bz_is_frozen", True)
        front.set_field("bz_cryo_frozen_until", self.gsc.sim_time_ms + 3000)

        def damage(runtime, receiver, method, args, line):
            if method == "dodamage" and len(args) == 3 and args[2] is p:
                return True, None  # the held Flamethrower's locNone multiplier: no damage
            return False, None

        self.gsc.registries = (BuiltinRegistry(methods=damage), *self.gsc.registries)
        front.set_field("health", 850)  # the stock knife hit
        front.set_field("damagetaken", 150)
        front.set_field("damageweapon", "m2_flamethrower_zombie")
        self.gsc.call_on(front, BZ_HOOKS_MOD, "bz_global_damage_wrapper", "MOD_MELEE", "torso_upper", front.get_field("origin"), p)
        self.assertEqual(1000 - front.get_field("health"), 150)

    def test_the_flamethrowers_own_burn_bonus_is_not_re_dealt_while_held(self) -> None:
        """Only melee (the Backstab, an Assassin's forward melee bonus) re-deals a zeroed blow; the Flamethrower's own burn bonus keeps main's lethal-only bypass."""
        p = self.player
        p.give_weapon("m2_flamethrower_zombie", make_current=True)
        self.gsc.level.set_field("round_number", 20)
        z = self.zombie("burning", 48, 4970, 10)  # 5000 less the stock burn tick
        z.set_field("maxhealth", 5000)
        z.set_field("damagetaken", 30)
        z.set_field("damageweapon", "m2_flamethrower_zombie")
        riflebullet = []

        def damage(runtime, receiver, method, args, line):
            if method == "dodamage" and receiver is z:
                if len(args) >= 5:
                    riflebullet.append(int(args[0]))
                elif args[2] is p:
                    return True, None  # the held Flamethrower's locNone multiplier: no damage
            return False, None

        self.gsc.registries = (BuiltinRegistry(methods=damage), *self.gsc.registries)
        self.gsc.call_on(z, BZ_HOOKS_MOD, "bz_global_damage_wrapper", "MOD_BURNED", "torso_upper", z.get_field("origin"), p)
        self.assertEqual((z.get_field("health"), riflebullet), (4970, []))

class TestV092FollowUps(SwingHitCase):
    """#183 to #187: a press with no swing, the landing air wait, the 40u rear zombie, the fallback flag."""

    def drive_backstab_loop(self, meleeing_from_ms, press_window=(10050, 10400)) -> None:
        p = self.player

        def melee(runtime, receiver, method, args, line):
            now = self.gsc.sim_time_ms
            if method == "meleebuttonpressed":
                return True, press_window is not None and press_window[0] <= now < press_window[1]
            if method == "ismeleeing":
                return True, meleeing_from_ms is not None and now >= meleeing_from_ms
            return False, None

        self.gsc.registries = (BuiltinRegistry(methods=melee), *self.gsc.registries)

        def drive(receiver, name, args):
            if name != "wait":
                return
            self.gsc.sim_time_ms += round(float(args[0]) * 1000)
            if self.gsc.sim_time_ms >= 10600:
                raise StopWatcher

        self.gsc.async_driver = drive
        with self.assertRaises(StopWatcher):
            self.gsc.call_on(p, CLASSES, "bz_assassin_backstab_loop")

    def test_a_melee_press_the_game_never_swings_starts_no_backstab(self) -> None:
        self.buy(self.player, "bz_station_class", "buy_class:assassin")
        self.zombie("rear", -60, 1000, 10)
        self.drive_backstab_loop(None)
        self.assertFalse(self.queued("bz_assassin_backstab_resolve"))

    def test_a_press_that_becomes_a_swing_backstabs_from_the_press_time(self) -> None:
        self.buy(self.player, "bz_station_class", "buy_class:assassin")
        self.zombie("rear", -60, 1000, 10)
        self.drive_backstab_loop(10150)
        self.assertTrue(self.queued("bz_assassin_backstab_resolve"))
        self.assertEqual(self.player.get_field("bz_assassin_last_backstab_ms"), 10050)

    def test_an_engine_confirmed_brawler_knife_swing_needs_no_sampled_button_edge(self) -> None:
        self.buy(self.player, "bz_station_class", "buy_class:assassin")
        self.brawler(self.player, 2)
        self.zombie("rear", -55, 1000, 10)
        # A real engine swing is authoritative even if a press was not sampled
        # by this thread (e.g. asynchronous input on a joining player).
        self.drive_backstab_loop(10100, press_window=None)
        self.assertTrue(self.queued("bz_assassin_backstab_resolve"))

    def test_delayed_engine_confirmed_brawler_bowie_swing_is_not_lost_with_expired_press(self) -> None:
        self.buy(self.player, "bz_station_class", "buy_class:assassin")
        self.wall_buy(self.player, "equip_bowie")
        self.brawler(self.player, 2)
        self.zombie("rear", -55, 10000, 10)
        self.drive_backstab_loop(10400, press_window=(10050, 10100))
        self.assertTrue(self.queued("bz_assassin_backstab_resolve"))

    def jump_swing_landing(self, touchdown_after_ms: int) -> str:
        p = self.player
        self.wall_buy(p, "war_club")
        p.on_ground = False
        p.set_pos(0, 0, 32)
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_track_player_air", p)
        self.gsc.sim_time_ms = 10150
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_trigger_war_club_swing", p)
        land_ms = 10150 + touchdown_after_ms

        def drive(receiver, name, args):
            if name != "wait":
                return
            self.gsc.sim_time_ms += round(float(args[0]) * 1000)
            if self.gsc.sim_time_ms >= land_ms:
                p.on_ground = True
                p.set_pos(0, 0, 0)

        self.gsc.async_driver = drive
        self.run_thread(BZ_SPECIAL_MOD, "bz_special_war_club_landing_resolve", p)
        return self.smashes()[-1].split("landing=")[1][:1]

    def test_a_swing_pressed_early_in_a_long_jump_still_smashes_on_landing(self) -> None:
        self.assertEqual(self.jump_swing_landing(1100), "1")

    def test_a_fall_longer_than_the_air_wait_falls_back_to_the_frontal_hit(self) -> None:
        self.assertEqual(self.jump_swing_landing(2600), "0")

    def test_an_assassins_club_hits_a_rear_zombie_at_40u_as_hard_as_one_at_60u(self) -> None:
        self.buy(self.player, "bz_station_class", "buy_class:assassin")
        self.wall_buy(self.player, "war_club")
        self.gsc.level.set_field("zombie_health", 2500)
        near = self.zombie("near", -40, 9000, 10)
        far = SpecialFakeEntity("far", ent_num=11, is_player=False)
        far.set_pos(-50, 35, 0)
        far.set_field("health", 9000)
        self.gsc.ai_enemies.append(far)
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_trigger_war_club_swing", self.player)
        self.assertEqual(len(near.damage_events), 1)
        self.assertEqual(len(far.damage_events), 1)
        self.assertEqual(near.damage_events[0]["damage"], far.damage_events[0]["damage"])

    def test_without_the_assassin_class_a_rear_zombie_at_40u_keeps_the_cleave_hit(self) -> None:
        self.wall_buy(self.player, "war_club")
        self.gsc.level.set_field("zombie_health", 2500)
        front = self.zombie("front", 60, 9000, 10)
        near = self.zombie("near", -40, 9000, 11)
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_trigger_war_club_swing", self.player)
        self.assertLess(near.damage_events[0]["damage"], front.damage_events[0]["damage"])

    def test_a_real_rifle_bullet_a_frame_after_a_fallback_is_not_swallowed_as_its_echo(self) -> None:
        p = self.player
        self.buy(p, "bz_station_class", "buy_class:assassin")
        results = {}
        for label, age_ms in (("echo", 0), ("later", 50)):
            z = self.zombie(label, 300, 1000, 20 + age_ms)
            z.set_field("bz_in_damage_dispatch", True)
            z.set_field("bz_in_damage_dispatch_fallback", True)
            z.set_field("bz_damage_dispatch_time", self.gsc.sim_time_ms - age_ms)
            z.set_field("bz_damage_dispatch_attacker", p)
            z.set_field("health", 900)
            z.set_field("damagetaken", 100)
            self.gsc.call_on(z, BZ_HOOKS_MOD, "bz_global_damage_wrapper", "MOD_RIFLE_BULLET", "head", z.get_field("origin"), p)
            results[label] = len(z.damage_events)
            self.assertFalse(z.get_field("bz_in_damage_dispatch_fallback"))
        self.assertEqual(results["echo"], 0)
        self.assertGreater(results["later"], 0)


class TestV092CouncilRound1(SwingHitCase):
    """Council round 1 on #188: early air press, one Backstab per swing, zeroed rear hit, one air swing, teammate echo."""

    def land_at(self, land_ms: int) -> None:
        p = self.player

        def drive(receiver, name, args):
            if name != "wait":
                return
            self.gsc.sim_time_ms += round(float(args[0]) * 1000)
            if self.gsc.sim_time_ms >= land_ms:
                p.on_ground = True
                p.set_pos(0, 0, 0)

        self.gsc.async_driver = drive
        self.run_thread(BZ_SPECIAL_MOD, "bz_special_war_club_landing_resolve", p)

    def test_a_press_50_ms_into_a_jump_waits_and_smashes_on_landing(self) -> None:
        p = self.player
        self.wall_buy(p, "war_club")
        p.on_ground = False
        p.set_pos(0, 0, 32)
        self.gsc.sim_time_ms = 10100
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_track_player_air", p)
        self.gsc.sim_time_ms = 10150
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_trigger_war_club_swing", p)
        self.assertEqual(self.smashes(), [])
        self.land_at(10600)
        self.assertEqual([e.split("landing=")[1][:1] for e in self.smashes()], ["1"])

    def test_a_ground_flicker_shorter_than_the_minimum_air_is_a_frontal_swing(self) -> None:
        p = self.player
        self.wall_buy(p, "war_club")
        p.on_ground = False
        self.gsc.sim_time_ms = 10100
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_track_player_air", p)
        self.gsc.sim_time_ms = 10120
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_trigger_war_club_swing", p)
        self.land_at(10150)
        self.assertEqual([e.split("landing=")[1][:1] for e in self.smashes()], ["0"])

    def test_a_second_air_press_joins_the_waiting_swing(self) -> None:
        p = self.player
        self.wall_buy(p, "war_club")
        z = self.zombie("rear", -55, 9000, 10)
        p.on_ground = False
        p.set_pos(0, 0, 32)
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_track_player_air", p)
        self.gsc.sim_time_ms = 10150
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_trigger_war_club_swing", p)
        self.gsc.sim_time_ms = 10950
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_trigger_war_club_swing", p)
        self.assertEqual(sum(1 for _, n, _ in self.gsc.thread_intents if n == "bz_special_war_club_landing_resolve"), 1)
        self.land_at(11200)
        self.assertEqual(len(self.smashes()), 1)
        self.assertEqual(len(z.damage_events), 1)

    def test_one_long_swing_with_two_presses_backstabs_once(self) -> None:
        p = self.player
        self.buy(p, "bz_station_class", "buy_class:assassin")
        self.zombie("rear", -60, 1000, 10)

        def melee(runtime, receiver, method, args, line):
            now = self.gsc.sim_time_ms
            if method == "meleebuttonpressed":
                return True, 10050 <= now < 10150 or 10600 <= now < 10700
            if method == "ismeleeing":
                return True, 10100 <= now < 11000
            return False, None

        self.gsc.registries = (BuiltinRegistry(methods=melee), *self.gsc.registries)

        def drive(receiver, name, args):
            if name != "wait":
                return
            self.gsc.sim_time_ms += round(float(args[0]) * 1000)
            if self.gsc.sim_time_ms >= 11100:
                raise StopWatcher

        self.gsc.async_driver = drive
        with self.assertRaises(StopWatcher):
            self.gsc.call_on(p, CLASSES, "bz_assassin_backstab_loop")
        self.assertEqual(sum(1 for _, n, _ in self.gsc.thread_intents if n == "bz_assassin_backstab_resolve"), 1)

    def test_a_near_rear_zombie_takes_the_smash_while_a_held_weapon_zeroes_scripted_damage(self) -> None:
        p = self.player
        self.buy(p, "bz_station_class", "buy_class:assassin")
        self.wall_buy(p, "war_club")
        self.gsc.level.set_field("zombie_health", 2500)
        near = self.zombie("near", -40, 9000, 10)

        def damage(runtime, receiver, method, args, line):
            if method == "dodamage" and len(args) < 5 and len(args) >= 3 and args[2] is p:
                return True, None  # the held Flamethrower's locNone multiplier: no damage
            return False, None

        self.gsc.registries = (BuiltinRegistry(methods=damage), *self.gsc.registries)
        self.gsc.call(BZ_SPECIAL_MOD, "bz_special_trigger_war_club_swing", p)
        self.assertLess(near.get_field("health"), 9000)

    def test_a_teammates_rifle_hit_in_the_fallback_frame_is_not_its_echo(self) -> None:
        p = self.player
        mate = SpecialFakeEntity("mate", ent_num=1, is_player=True)
        self.gsc.players.append(mate)
        self.buy(p, "bz_station_class", "buy_class:assassin")
        z = self.zombie("z", 300, 1000, 20)
        z.set_field("bz_in_damage_dispatch", True)
        z.set_field("bz_in_damage_dispatch_fallback", True)
        z.set_field("bz_damage_dispatch_time", self.gsc.sim_time_ms)
        z.set_field("bz_damage_dispatch_attacker", mate)  # the fallback was the teammate's
        z.set_field("health", 900)
        z.set_field("damagetaken", 100)
        self.gsc.call_on(z, BZ_HOOKS_MOD, "bz_global_damage_wrapper", "MOD_RIFLE_BULLET", "head", z.get_field("origin"), p)
        self.assertGreater(len(z.damage_events), 0)


class TestHeldMeleeLanding(SwingHitCase):
    def test_holding_melee_through_touchdown_gives_one_landing_swing(self) -> None:
        p = self.player
        self.wall_buy(p, "war_club")
        self.zombie("rear", -55, 4000, 10)
        p.on_ground = False

        def melee(runtime, receiver, method, args, line):
            if method == "meleebuttonpressed":
                now = self.gsc.sim_time_ms
                return True, 10150 <= now < 11000 or now >= 11050
            return False, None

        self.gsc.registries = (BuiltinRegistry(methods=melee), *self.gsc.registries)

        def drive(receiver, name, args):
            if name != "wait":
                return
            self.gsc.sim_time_ms += round(float(args[0]) * 1000)
            now = self.gsc.sim_time_ms
            if now == 10450:
                p.on_ground = True
                self.run_thread(BZ_SPECIAL_MOD, "bz_special_war_club_landing_resolve", p)
            # A live grounded press resolves on the club's impact frame (#122), a moment after the press.
            if self.queued("bz_special_war_club_deferred_smash"):
                self.run_thread(BZ_SPECIAL_MOD, "bz_special_war_club_deferred_smash", p)
            if now >= 11400:
                raise StopWatcher

        self.gsc.async_driver = drive
        with self.assertRaises(StopWatcher):
            self.gsc.call_on(p, BZ_SPECIAL_MOD, "bz_special_watch_war_club_melee")
        landings = [e.split("landing=", 1)[1].split(";", 1)[0] for e in self.smashes()]
        self.assertEqual(landings, ["1", "0"])

    def test_a_held_press_through_a_jump_does_not_invent_a_landing(self) -> None:
        p = self.player
        self.wall_buy(p, "war_club")
        p.on_ground = True

        def melee(runtime, receiver, method, args, line):
            if method == "meleebuttonpressed":
                return True, 10000 <= self.gsc.sim_time_ms < 12000
            return False, None

        self.gsc.registries = (BuiltinRegistry(methods=melee), *self.gsc.registries)

        def drive(receiver, name, args):
            if name != "wait":
                return
            self.gsc.sim_time_ms += round(float(args[0]) * 1000)
            now = self.gsc.sim_time_ms
            p.on_ground = not 10500 <= now < 11000  # a jump while the key stays down
            if now >= 12300:
                raise StopWatcher

        self.gsc.async_driver = drive
        with self.assertRaises(StopWatcher):
            self.gsc.call_on(p, BZ_SPECIAL_MOD, "bz_special_watch_war_club_melee")
        # The held jump is a landing for the next press, tracked live; the press at 12300 would be late.
        self.assertGreaterEqual(int(p.get_field("bz_landed_ms")), 11000)


if __name__ == "__main__":
    unittest.main()
