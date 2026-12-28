"""Offline contract suite for P3C-T4 (#116): Companion damage, down, respawn and squad cap reconciliation.

Executes the real `mod/maps/_bz_companions.gsc` through the shared runtime:
  1. Zombies target the nearest Companion through a short lease that always hands back to stock pathing.
  2. Zombies and Hellhounds damage a Companion in reach; at zero health it goes down (hidden, not firing).
  3. Round-start respawn beside the owner with the purchased weapon tier intact.
  4. Owner down, bleedout, disconnect and end_game.
  5. Newest-first squad cap reconciliation when players join.
"""

from __future__ import annotations

import unittest

from tests.gsc_runtime import UNDEFINED, GscArray
from tests.test_bz_companion_tiers import _squad_huds, _upgrade
from tests.test_bz_companions import (
    BZ_COMPANIONS_MOD,
    MOD_ROOT,
    _companions,
    _hire,
    _purchase_status,
    _script_models,
    _setup,
    _zombie,
)
from tests.test_bz_hooks_and_build import BZ_HOOKS_MOD
from tests.test_bz_special_weapons import SpecialFakeEntity

CLASSES_MOD = "maps\\_bz_classes"
MAX_HEALTH = 400
SWING_DAMAGE = 45


def _squad(companions: int = 1, player_count: int = 1):
    """Owner parked far from the origin, so a Companion at the origin is the nearest target."""
    _, gsc, players = _setup(player_count=player_count)
    for _ in range(companions):
        _hire(gsc, players[0])
    for i, p in enumerate(players):
        p.set_pos(0.0, 600.0 + 50.0 * i, 0.0)
    comps = _companions(gsc)
    for i, comp in enumerate(comps):
        comp.set_pos(2000.0 * i, 0.0, 0.0)
    return gsc, players, comps


def _hunter(gsc, x: float, y: float = 0.0, *, player=None, name: str = "Z") -> SpecialFakeEntity:
    """A zombie inside the playable area running the stock find_flesh() loop."""
    z = _zombie(name, x, y)
    z.set_field("animname", "zombie")
    z.set_field("ignoreall", False)
    z.set_field("favoriteenemy", player if player is not None else gsc.players[0])
    z.set_field("zombie_path_timer", gsc.sim_time_ms + 2000)
    gsc.ai_enemies.append(z)
    return z


def _hound(gsc, x: float, player) -> SpecialFakeEntity:
    dog = _zombie("Dog", x, 0.0)
    dog.set_field("animname", "zombie_dog")
    dog.set_field("ignoreall", False)
    dog.set_field("favoriteenemy", player)
    gsc.ai_enemies.append(dog)
    return dog


def _threat(gsc, now_ms: int | None = None) -> None:
    if now_ms is not None:
        gsc.sim_time_ms = now_ms
    gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_threat", gsc.sim_time_ms)


def _damage(gsc, comp, amount: int):
    return gsc.call(BZ_COMPANIONS_MOD, "bz_companions_damage", comp, amount, "test")


def _down(gsc, comp) -> None:
    _damage(gsc, comp, MAX_HEALTH)


def _think(gsc, comp) -> str:
    return gsc.call(BZ_COMPANIONS_MOD, "bz_companions_think_step", comp, 0.1)


def _round_start(gsc, n: int = 2) -> None:
    gsc.call(BZ_HOOKS_MOD, "bz_on_round_start", n)


def _join(gsc, name: str, ent_num: int, listed: bool = True) -> SpecialFakeEntity:
    p = SpecialFakeEntity(name, ent_num=ent_num, is_player=True)
    p.set_field("score", 50000)
    if listed:
        gsc.players.append(p)
    gsc.call(BZ_HOOKS_MOD, "bz_on_player_connect", p)
    return p


def _goals(z) -> list[tuple[float, float, float]]:
    return z.__dict__.get("goal_positions", [])


def _ids(gsc) -> list[int]:
    return [c.get_field("bz_companion_id") for c in _companions(gsc)]


def _loop_starts(gsc) -> int:
    return len([t for t in gsc.thread_intents if "bz_companions_threat_loop" in t[1]])


def _events(gsc, kind: str) -> list[str]:
    return [e for e in gsc.emitted_events if f"|{kind}|" in e]


class TestZombieTargeting(unittest.TestCase):
    def test_zombie_goes_for_the_companion_when_it_is_the_nearest_target(self) -> None:
        gsc, (player,), (comp,) = _squad()
        z = _hunter(gsc, 300.0)
        _threat(gsc, 5000)
        self.assertEqual(_goals(z), [(0.0, 0.0, 0.0)])
        self.assertIs(z.get_field("bz_companion_target"), comp)
        # Stock follow threads are cancelled and find_flesh() sleeps only for a short lease.
        self.assertIn((z, "zombie_acquire_enemy"), gsc.notifies)
        self.assertEqual(z.get_field("zombie_path_timer"), 5750)
        # A script_model can never be an engine enemy: favoriteenemy stays the stock player.
        self.assertIs(z.get_field("favoriteenemy"), player)

    def test_zombie_keeps_the_player_when_the_player_is_nearer(self) -> None:
        gsc, (player,), _ = _squad()
        player.set_pos(300.0, 100.0, 0.0)
        z = _hunter(gsc, 300.0)
        _threat(gsc, 5000)
        self.assertEqual(_goals(z), [])
        self.assertEqual(z.get_field("zombie_path_timer"), 3000)
        self.assertEqual(gsc.notifies, [n for n in gsc.notifies if n[1] != "zombie_acquire_enemy"])

    def test_invalid_players_do_not_hold_a_zombie_off(self) -> None:
        for field, value in (("revivetrigger", "t"), ("sessionstate", "spectator"), ("ignoreme", True), ("health", 0)):
            with self.subTest(field=field):
                gsc, (_, mate), _ = _squad(player_count=2)
                mate.set_pos(300.0, 50.0, 0.0)
                mate.set_field(field, value)
                z = _hunter(gsc, 300.0)
                _threat(gsc, 5000)
                self.assertEqual(len(_goals(z)), 1)

    def test_never_targets_out_of_range_or_behind_a_wall(self) -> None:
        gsc, _, (comp,) = _squad()
        far = _hunter(gsc, 520.0)
        _threat(gsc, 5000)
        self.assertEqual(_goals(far), [])
        far.set_pos(300.0, 0.0, 0.0)
        gsc.trace_passed_fn = lambda start, end: False
        _threat(gsc, 5250)
        self.assertEqual(_goals(far), [])

    def test_a_power_up_or_corpse_does_not_shield_a_companion_but_a_wall_does(self) -> None:
        power_up = SpecialFakeEntity(name="power_up", ent_num=900, is_player=False)
        power_up.set_field("powerup_name", "nuke")
        corpse = _zombie("Corpse", 150.0, 0.0, health=0)
        corpse.set_field("classname", "actor_zombie")

        def look(entity):
            hits = [entity]
            return lambda start, end: {"fraction": 0.5, "position": start, "entity": hits.pop()} if hits else {"fraction": 1.0, "position": end}

        for legs in (True, False):
            for entity, goals in ((power_up, 1), (corpse, 1), (UNDEFINED, 0)):
                with self.subTest(legs=legs, entity=str(entity)):
                    gsc, _, _ = _squad()
                    z = _hunter(gsc, 300.0)
                    z.set_field("has_legs", legs)
                    gsc.trace_passed_fn = lambda start, end: False
                    gsc.bullet_trace_fn = look(entity)
                    _threat(gsc, 5000)
                    self.assertEqual(len(_goals(z)), goals)
        for entity, hurt in ((power_up, True), (UNDEFINED, False)):
            with self.subTest(hound=True, entity=str(entity)):
                gsc, (player,), (comp,) = _squad()
                _hound(gsc, 40.0, player)
                gsc.trace_passed_fn = lambda start, end: False
                for now in (5000, 5500):
                    gsc.bullet_trace_fn = look(entity)
                    _threat(gsc, now)
                self.assertEqual(comp.get_field("bz_health") < MAX_HEALTH, hurt)

    def test_stock_controlled_zombies_are_left_alone(self) -> None:
        for field, value in (
            ("favoriteenemy", UNDEFINED),  # still breaking in
            ("ignoreall", True),  # pre-entry, frozen or stunned
            ("enemyoverride", GscArray([1, 2])),  # Monkey Bomb
            ("bz_stunned", True),
            ("bz_is_frozen", True),
            ("health", 0),
        ):
            with self.subTest(field=field):
                gsc, _, (comp,) = _squad()
                z = _hunter(gsc, 40.0)
                z.set_field(field, value)
                for now in (5000, 6000, 7000):
                    _threat(gsc, now)
                self.assertEqual(_goals(z), [])
                self.assertEqual(comp.get_field("bz_health"), MAX_HEALTH)

    def test_titan_taunt_outranks_a_companion_by_weighted_distance_and_ends_a_running_lure(self) -> None:
        gsc, (titan,), (comp,) = _squad()
        titan.set_field("bz_aggro_weight", 2.0)
        z = _hunter(gsc, 300.0)
        titan.set_pos(300.0, 620.0, 0.0)  # counts as 310u, further than the Companion at 300u
        z.set_field("bz_aggro_biased_by", titan)
        _threat(gsc, 5000)
        self.assertEqual(len(_goals(z)), 1)
        titan.set_pos(300.0, 580.0, 0.0)  # counts as 290u
        _threat(gsc, 5250)
        self.assertEqual(len(_goals(z)), 1)
        self.assertIs(z.get_field("bz_companion_target"), UNDEFINED)
        self.assertEqual(z.get_field("zombie_path_timer"), 5250)
        self.assertIs(z.get_field("bz_aggro_biased_by"), titan)  # Titan's own state is never touched

    def test_a_solo_titans_companion_can_be_hurt_by_a_zombie_on_top_of_it(self) -> None:
        gsc, (titan,), (comp,) = _squad()
        titan.set_field("bz_aggro_weight", 2.0)
        titan.set_pos(200.0, 0.0, 0.0)
        z = _hunter(gsc, 20.0)
        # The Titan's 0.5s loop re-biases every zombie within 512u for as long as it is a Titan.
        z.set_field("bz_aggro_biased_by", titan)
        for now in range(5000, 35001, 250):
            _threat(gsc, now)
        self.assertTrue(comp.get_field("bz_down"))

    def test_stale_titan_bias_does_not_shield_the_companion(self) -> None:
        for field, value in (("bz_aggro_weight", 1.0), ("revivetrigger", "t")):
            with self.subTest(field=field):
                gsc, (titan,), _ = _squad()
                titan.set_field("bz_aggro_weight", 2.0)
                titan.set_field(field, value)
                z = _hunter(gsc, 300.0)
                z.set_field("bz_aggro_biased_by", titan)
                _threat(gsc, 5000)
                self.assertEqual(len(_goals(z)), 1)

    def test_aggro_weight_scales_the_player_distance(self) -> None:
        gsc, (titan,), _ = _squad()
        titan.set_field("bz_aggro_weight", 2.0)
        titan.set_pos(300.0, 500.0, 0.0)  # 500u away counts as 250u, nearer than the Companion at 300u
        z = _hunter(gsc, 300.0)
        _threat(gsc, 5000)
        self.assertEqual(_goals(z), [])

    def test_lease_always_hands_back_to_stock_so_no_zombie_sticks(self) -> None:
        gsc, _, (comp,) = _squad()
        z = _hunter(gsc, 300.0)
        for now in (5000, 5250, 5500, 5750):
            _threat(gsc, now)
            self.assertEqual(z.get_field("zombie_path_timer"), now + 750)
        # One second without getting closer (a Companion on a balcony): find_flesh() re-picks.
        _threat(gsc, 6000)
        self.assertEqual(z.get_field("zombie_path_timer"), 6000)
        self.assertIs(z.get_field("bz_companion_target"), UNDEFINED)

    def _lured_ms(self, gsc, z, start: int, end: int) -> list[int]:
        out = []
        for now in range(start, end, 250):
            before = len(_goals(z))
            _threat(gsc, now)
            if len(_goals(z)) > before:
                out.append(now)
        return out

    def test_an_unreachable_companion_is_retried_after_4_then_8_then_16_seconds(self) -> None:
        gsc, _, _ = _squad()
        z = _hunter(gsc, 300.0)
        lured = self._lured_ms(gsc, z, 5000, 75000)
        starts = [t for i, t in enumerate(lured) if i == 0 or t - lured[i - 1] > 250]
        # Each try lasts 1s, then rests 4s, 8s, 16s and 16s from there on.
        self.assertEqual(starts, [5000, 10000, 19000, 36000, 53000, 70000])

    def test_reaching_the_companion_resets_the_back_off(self) -> None:
        gsc, _, _ = _squad()
        z = _hunter(gsc, 300.0)
        self._lured_ms(gsc, z, 5000, 19000)  # two failed tries, the next rest is 16s
        z.set_pos(60.0, 0.0, 0.0)
        self._lured_ms(gsc, z, 19000, 19500)
        z.set_pos(300.0, 0.0, 0.0)
        z.set_field("bz_companion_lure_ms", UNDEFINED)
        lured = self._lured_ms(gsc, z, 19500, 26000)
        self.assertEqual(lured, [19500, 19750, 20000, 20250, 24500, 24750, 25000, 25250])

    def test_a_slow_walker_that_keeps_closing_in_is_not_given_up_on(self) -> None:
        gsc, _, (comp,) = _squad()
        z = _hunter(gsc, 400.0)
        x = 400.0
        for now in range(5000, 7751, 250):
            z.set_pos(x, 0.0, 0.0)
            _threat(gsc, now)
            self.assertIs(z.get_field("bz_companion_target"), comp, now)
            x -= 6.0  # 24u per second

    def test_a_companion_on_the_move_is_chased_not_given_up_on(self) -> None:
        # The squad walks away at the zombie's own speed: the gap never closes, yet it is reachable.
        gsc, _, (comp,) = _squad()
        z = _hunter(gsc, 300.0)
        for i, now in enumerate(range(5000, 20001, 250)):
            comp.set_pos(-10.0 * i, 0.0, 0.0)
            z.set_pos(300.0 - 10.0 * i, 0.0, 0.0)
            gsc.players[0].set_pos(-10.0 * i, 600.0, 0.0)
            _threat(gsc, now)
            self.assertNotEqual(z.get_field("bz_companion_stalls"), 1, now)
        self.assertNotIn(z.get_field("bz_companion_stalls"), (1, 2, 3))

    def test_reaching_a_companion_while_resting_ends_the_rest(self) -> None:
        gsc, _, _ = _squad()
        z = _hunter(gsc, 300.0)
        self._lured_ms(gsc, z, 5000, 8000)  # resting
        z.set_pos(40.0, 0.0, 0.0)
        _threat(gsc, 8000)
        self.assertLessEqual(z.get_field("bz_companion_rest_until"), 8000)

    def test_flipping_between_two_unreachable_companions_still_gives_up(self) -> None:
        gsc, _, comps = _squad(companions=2)
        z = _hunter(gsc, 300.0)
        for i, now in enumerate((5000, 5250, 5500, 5750, 6000)):
            for j, comp in enumerate(comps):
                comp.set_pos(0.0 if i % 2 == j else -20.0, 0.0, 0.0)
            _threat(gsc, now)
        self.assertEqual(z.get_field("zombie_path_timer"), 6000)

    def test_a_progressing_zombie_gets_a_brief_stock_pass_then_returns(self) -> None:
        gsc, _, (comp,) = _squad()
        z = _hunter(gsc, 400.0)
        _threat(gsc, 5000)
        z.set_pos(200.0, 0.0, 0.0)
        _threat(gsc, 8000)
        self.assertEqual(z.get_field("zombie_path_timer"), 8000)  # find_flesh() can see a Monkey Bomb now
        goals = len(_goals(z))
        _threat(gsc, 8250)
        self.assertEqual(len(_goals(z)), goals)
        _threat(gsc, 8500)
        self.assertEqual(len(_goals(z)), goals + 1)

    def test_one_companion_going_down_leaves_the_others_zombies_alone(self) -> None:
        gsc, (player,), comps = _squad(companions=2)
        player.set_pos(0.0, 600.0, 0.0)
        lured = _hunter(gsc, 2300.0, name="Lured")  # 300u from the second Companion
        swinging = _hunter(gsc, 2040.0, name="Swinging")  # in reach of it
        near_first = _hunter(gsc, 300.0, name="First")
        _threat(gsc, 5000)
        _threat(gsc, 5250)
        self.assertIs(lured.get_field("bz_companion_target"), comps[1])
        self.assertIs(near_first.get_field("bz_companion_target"), comps[0])
        _down(gsc, comps[0])
        self.assertIs(lured.get_field("bz_companion_target"), comps[1])
        self.assertIs(swinging.get_field("bz_companion_swing_at"), comps[1])
        self.assertIsNot(swinging.get_field("bz_companion_swing_ms"), UNDEFINED)
        self.assertIs(near_first.get_field("bz_companion_target"), UNDEFINED)

    def test_hidden_or_removed_companions_free_their_zombies_at_once(self) -> None:
        for how in ("down", "release", "end_game"):
            with self.subTest(how=how):
                gsc, (player,), (comp,) = _squad()
                z = _hunter(gsc, 300.0)
                _threat(gsc, 5000)
                gsc.sim_time_ms = 5100
                if how == "down":
                    _down(gsc, comp)
                elif how == "release":
                    gsc.call(BZ_COMPANIONS_MOD, "bz_companions_release_owner", player, "test")
                else:
                    gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")
                self.assertEqual(z.get_field("zombie_path_timer"), 5100)
                self.assertIs(z.get_field("bz_companion_target"), UNDEFINED)
                goals = len(_goals(z))
                _threat(gsc, 5250)
                self.assertEqual(len(_goals(z)), goals)

    def test_maps_without_the_stock_path_timer_are_never_steered_but_still_attack(self) -> None:
        gsc, _, (comp,) = _squad()
        z = _hunter(gsc, 40.0)
        z.set_field("zombie_path_timer", UNDEFINED)
        _threat(gsc, 5000)
        _threat(gsc, 5500)
        self.assertEqual(_goals(z), [])
        self.assertEqual([n for n in gsc.notifies if n[1] == "zombie_acquire_enemy"], [])
        self.assertEqual(comp.get_field("bz_health"), MAX_HEALTH - SWING_DAMAGE)

    def test_threat_thread_starts_once_per_squad(self) -> None:
        gsc, _, _ = _squad(companions=3)
        self.assertEqual(_loop_starts(gsc), 1)


class _Ended(Exception):
    """A thread ended by endon()."""


class TestThreatLoop(unittest.TestCase):
    """Steps the real bz_companions_threat_loop() body, one wait() at a time."""

    def _drive(self, gsc, on_wait) -> list[int]:
        """Runs the loop until it returns or an endon() event fires; returns the GetTime() of each wait."""
        ends, fired, waits = [], [], []

        def driver(receiver, name, args):
            if name == "endon":
                ends.append((receiver, args[0]))
                return
            self.assertEqual((name, args), ("wait", [0.25]))
            waits.append(gsc.sim_time_ms)
            self.assertLess(len(waits), 50, "the loop never stops")
            gsc.sim_time_ms += 250
            on_wait(len(waits), fired)
            if any(e in ends for e in fired):
                raise _Ended()

        gsc.async_driver = driver
        try:
            gsc.call_on(gsc.level, BZ_COMPANIONS_MOD, "bz_companions_threat_loop")
        except _Ended:
            pass
        finally:
            gsc.async_driver = None
        return waits

    def test_loop_ticks_while_hired_exits_when_all_leave_and_starts_again_on_rehire(self) -> None:
        gsc, (player,), (comp,) = _squad()
        self.assertEqual(_loop_starts(gsc), 1)
        z = _hunter(gsc, 300.0)

        def release_on_third(n, fired):
            if n == 3:
                gsc.call(BZ_COMPANIONS_MOD, "bz_companions_release_owner", player, "test")

        self.assertEqual(len(self._drive(gsc, release_on_third)), 3)
        self.assertEqual(len(_goals(z)), 3)
        _hire(gsc, player)
        self.assertEqual(_loop_starts(gsc), 2)
        # The second loop is live too, and a squad that already has one never starts another.
        _companions(gsc)[0].set_pos(0.0, 0.0, 0.0)
        _hire(gsc, player)
        self.assertEqual(_loop_starts(gsc), 2)
        self.assertEqual(len(self._drive(gsc, release_on_third)), 3)

    def test_end_game_stops_the_loop_with_companions_still_listed(self) -> None:
        gsc, _, _ = _squad()

        def end_game_on_second(n, fired):
            if n == 2:
                fired.append((gsc.level, "end_game"))

        self.assertEqual(len(self._drive(gsc, end_game_on_second)), 2)
        self.assertEqual(len(_companions(gsc)), 1)

    def test_rehire_within_a_tick_of_release_keeps_the_one_loop(self) -> None:
        gsc, (player,), _ = _squad()

        def swap_on_first(n, fired):
            if n == 1:
                gsc.call(BZ_COMPANIONS_MOD, "bz_companions_release_owner", player, "test")
                _hire(gsc, player)
            elif n == 3:
                gsc.call(BZ_COMPANIONS_MOD, "bz_companions_release_owner", player, "test")

        self.assertEqual(len(self._drive(gsc, swap_on_first)), 3)
        self.assertEqual(_loop_starts(gsc), 1)


class TestCompanionDamage(unittest.TestCase):
    def test_swings_have_a_wind_up_and_a_cadence(self) -> None:
        gsc, _, (comp,) = _squad()
        _hunter(gsc, 40.0)
        health = []
        for now in (5000, 5250, 5500, 6000, 6699, 6700):
            _threat(gsc, now)
            health.append(comp.get_field("bz_health"))
        self.assertEqual(health, [400, 400, 355, 355, 355, 310])

    def test_stepping_out_of_reach_cancels_the_swing(self) -> None:
        gsc, _, (comp,) = _squad()
        z = _hunter(gsc, 40.0)
        _threat(gsc, 5000)
        z.set_pos(90.0, 0.0, 0.0)
        _threat(gsc, 5500)
        z.set_pos(40.0, 0.0, 0.0)
        _threat(gsc, 5750)
        self.assertEqual(comp.get_field("bz_health"), MAX_HEALTH)

    def test_a_mob_cannot_land_every_swing_in_the_same_instant(self) -> None:
        gsc, _, (comp,) = _squad()
        for i in range(8):
            _hunter(gsc, 30.0, float(i), name=f"Z{i}")
        for now in (5000, 5500, 5750, 6000):
            _threat(gsc, now)
        # One hit per 300ms: at 5500 and 6000 (5750 is inside the window).
        self.assertEqual(comp.get_field("bz_health"), MAX_HEALTH - 2 * SWING_DAMAGE)

    def test_documented_effective_cadences(self) -> None:
        """README and the PR quote these: timers land on the 0.25s tick (1.2s -> 1.25s, 300ms -> 0.5s)."""
        for zombies, down_after in ((1, 10500), (8, 4500)):
            with self.subTest(zombies=zombies):
                gsc, _, (comp,) = _squad()
                for i in range(zombies):
                    _hunter(gsc, 30.0, float(i), name=f"Z{i}")
                now = 5000
                while not comp.get_field("bz_down") and now < 60000:
                    _threat(gsc, now)
                    now += 250
                self.assertEqual(now - 250 - 5000, down_after)

    def test_reach_is_64u_between_origins_height_included(self) -> None:
        for pos, hurt in (((64.0, 0.0, 0.0), True), ((65.0, 0.0, 0.0), False), ((0.0, 50.0, 50.0), False)):
            with self.subTest(pos=pos):
                gsc, _, (comp,) = _squad()
                z = _hunter(gsc, 40.0)
                z.set_pos(*pos)
                _threat(gsc, 5000)
                _threat(gsc, 5500)
                self.assertEqual(comp.get_field("bz_health") < MAX_HEALTH, hurt)

    def test_hellhounds_bite_in_reach_but_are_never_steered(self) -> None:
        gsc, (player,), (comp,) = _squad()
        dog = _hound(gsc, 40.0, player)
        _threat(gsc, 5000)
        _threat(gsc, 5500)
        self.assertEqual(comp.get_field("bz_health"), MAX_HEALTH - SWING_DAMAGE)
        self.assertEqual(_goals(dog), [])
        self.assertIs(dog.get_field("favoriteenemy"), player)
        self.assertNotIn("animscripted", dog.__dict__.get("method_log", []))

    def test_spawning_hellhounds_never_bite(self) -> None:
        gsc, (player,), (comp,) = _squad()
        _hound(gsc, 40.0, player).set_field("bz_spawning_dog", True)
        for now in (5000, 5500, 6700):
            _threat(gsc, now)
        self.assertEqual(comp.get_field("bz_health"), MAX_HEALTH)

    def test_zombies_chasing_a_nearer_player_do_not_clip_the_companion(self) -> None:
        gsc, (player,), (comp,) = _squad()
        _hunter(gsc, 50.0)
        player.set_pos(60.0, 0.0, 0.0)
        for now in (5000, 5500, 6700):
            _threat(gsc, now)
        self.assertEqual(comp.get_field("bz_health"), MAX_HEALTH)

    def test_zero_health_downs_the_companion_hidden_and_not_firing(self) -> None:
        gsc, (player,), (comp,) = _squad()
        self.assertFalse(_damage(gsc, comp, MAX_HEALTH - 1))
        self.assertFalse(comp.get_field("bz_down"))
        self.assertTrue(_damage(gsc, comp, 1))
        self.assertTrue(comp.get_field("bz_down"))
        self.assertEqual(comp.get_field("bz_health"), 0)
        self.assertTrue(comp.hidden)
        _hunter(gsc, 200.0)
        self.assertIs(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, 9000), UNDEFINED)
        self.assertEqual(getattr(gsc, "magic_bullets", []), [])
        self.assertEqual(len(_events(gsc, "COMPANION_DOWN")), 1)
        self.assertFalse(_damage(gsc, comp, 50))  # already down
        self.assertEqual(len(_events(gsc, "COMPANION_DOWN")), 1)

    def test_down_companion_stays_put_even_when_the_owner_teleports(self) -> None:
        gsc, (player,), (comp,) = _squad()
        _down(gsc, comp)
        before = comp.get_pos()
        player.set_pos(5000.0, 0.0, 0.0)
        self.assertEqual(_think(gsc, comp), "down")
        self.assertEqual(comp.get_pos(), before)
        self.assertEqual(_events(gsc, "COMPANION_WARP"), [])

    def test_down_companion_keeps_its_slot_and_shows_on_the_squad_hud(self) -> None:
        gsc, (player,), comps = _squad(companions=3)
        _upgrade(gsc, player, 2)
        _down(gsc, comps[0])
        self.assertEqual([h.current_text for h in _squad_huds(gsc)], ["SQUAD 3: DOWN SMG RIFLE - FIRE AT WILL"])
        _hire(gsc, player)
        self.assertEqual(len(_companions(gsc)), 3)  # still 4/4
        self.assertEqual(player.client_dvars["ui_bz_companion_up1"], "Nikolai: RIFLE to SMG (3000)")


def _starts(z) -> int:
    return z.__dict__.get("method_log", []).count("animscripted")


def _stops(z) -> int:
    return z.__dict__.get("method_log", []).count("stopanimscripted")


class TestScriptedSwingAnim(unittest.TestCase):
    def _arm(self, *, legs=True, anims=True, player_near=False):
        gsc, (player,), (comp,) = _squad()
        if anims:
            table = GscArray()
            table.set_item("zombie", GscArray(["attack_anim"]))
            gsc.level.set_field("_zombie_melee", table)
        z = _hunter(gsc, 40.0)
        z.set_field("has_legs", legs)
        if player_near:
            player.set_pos(120.0, 0.0, 0.0)
        return gsc, player, comp, z

    def _played(self, melee) -> list:
        """Anims a standing zombie is given when level._zombie_melee is this table."""
        gsc, _, _, z = self._arm(anims=False)
        gsc.level.set_field("_zombie_melee", melee)
        played = []
        real = gsc._exec_method

        def spy(receiver, method, args, line):
            if method == "animscripted":
                played.append(args[3])
            return real(receiver, method, args, line)

        gsc._exec_method = spy
        for now in range(5000, 12001, 250):
            _threat(gsc, now)
        return played

    def test_flat_stock_table_plays_its_own_anims(self) -> None:
        # Nacht and Verruckt: level._zombie_melee[0..n], not keyed by animname.
        played = self._played(GscArray(["flat_0", "flat_1"]))
        self.assertGreater(len(played), 1)
        self.assertLessEqual(set(played), {"flat_0", "flat_1"})

    def test_keyed_table_wins_over_flat_entries(self) -> None:
        table = GscArray(["flat_0"])
        table.set_item("zombie", GscArray(["keyed"]))
        self.assertEqual(set(self._played(table)), {"keyed"})

    def test_empty_keyed_table_uses_the_flat_one(self) -> None:
        table = GscArray(["flat_0"])
        table.set_item("zombie", GscArray())
        self.assertEqual(set(self._played(table)), {"flat_0"})

    def test_gap_in_the_table_never_plays_undefined(self) -> None:
        table = GscArray(["flat_0"])
        table.set_item("other", GscArray(["x"]))
        table.set_item(7, "late")
        self.assertEqual(set(self._played(table)), {"flat_0"})

    def test_tables_without_a_usable_anim_play_nothing(self) -> None:
        other = GscArray()
        other.set_item("other", GscArray(["x"]))
        sparse = GscArray()
        sparse.set_item("zombie", GscArray())
        for table in (GscArray(), other, sparse):
            self.assertEqual(self._played(table), [])

    def test_every_anim_in_the_list_is_used_and_gaps_never_skip_a_swing(self) -> None:
        gappy = GscArray(["a", "b"])
        gappy.set_item("other", GscArray(["x"]))
        gsc, _, _, z = self._arm(anims=False)
        gsc.level.set_field("_zombie_melee", gappy)
        picks = [gsc.call(BZ_COMPANIONS_MOD, "bz_companions_get_swing_anim", z) for _ in range(60)]
        self.assertEqual(set(picks), {"a", "b"})

    def test_crawlers_never_play_a_flat_table(self) -> None:
        gsc, _, _, z = self._arm(anims=False, legs=False)
        gsc.level.set_field("_zombie_melee", GscArray(["flat_0"]))
        for now in (5000, 5250, 5500):
            _threat(gsc, now)
        self.assertEqual(_starts(z), 0)

    def _swing(self, **kw):
        gsc, _, _, z = self._arm(**kw)
        for now in (5000, 5250, 5500):
            _threat(gsc, now)
        return _starts(z)

    def test_standing_zombie_plays_the_maps_own_melee_anim(self) -> None:
        self.assertEqual(self._swing(), 1)

    def test_switching_companions_restarts_windup_without_shortening_recovery(self) -> None:
        gsc, player, first, z = self._arm()
        _hire(gsc, player)
        second = _companions(gsc)[1]
        second.set_pos(100.0, 0.0, 0.0)
        _threat(gsc, 5000)
        _threat(gsc, 5250)
        self.assertIs(z.get_field("bz_companion_swing_at"), first)
        self.assertEqual((_starts(z), _stops(z)), (1, 0))

        # The second soldier steps closer on the hit tick, on the opposite side.
        second.set_pos(70.0, 0.0, 0.0)
        _threat(gsc, 5500)
        self.assertIs(z.get_field("bz_companion_swing_at"), second)
        self.assertEqual(second.get_field("bz_health"), MAX_HEALTH)
        self.assertEqual((_starts(z), _stops(z)), (2, 1))
        _threat(gsc, 5750)
        self.assertEqual(second.get_field("bz_health"), MAX_HEALTH)
        _threat(gsc, 6000)
        self.assertEqual(second.get_field("bz_health"), MAX_HEALTH - SWING_DAMAGE)

        # A 1.2 s recovery takes five 250 ms ticks.
        second.set_pos(100.0, 0.0, 0.0)
        for now in (6250, 6500, 6750, 7000):
            _threat(gsc, now)
            self.assertEqual(first.get_field("bz_health"), MAX_HEALTH)
        _threat(gsc, 7250)
        self.assertEqual(first.get_field("bz_health"), MAX_HEALTH - SWING_DAMAGE)

    def test_downing_one_companion_does_not_reset_the_attackers_recovery(self) -> None:
        gsc, player, first, z = self._arm()
        first.set_field("bz_health", SWING_DAMAGE)
        _hire(gsc, player)
        second = _companions(gsc)[1]
        second.set_pos(100.0, 0.0, 0.0)
        for now in (5000, 5250, 5500):
            _threat(gsc, now)
        self.assertTrue(first.get_field("bz_down"))
        self.assertIs(z.get_field("bz_companion_swing_at"), UNDEFINED)
        second.set_pos(70.0, 0.0, 0.0)
        for now in (5750, 6000, 6250, 6500):
            _threat(gsc, now)
            self.assertEqual(second.get_field("bz_health"), MAX_HEALTH, now)
        _threat(gsc, 6750)
        self.assertEqual(second.get_field("bz_health"), MAX_HEALTH - SWING_DAMAGE)

    def test_one_start_per_swing_never_again_when_the_hit_lands(self) -> None:
        gsc, _, comp, z = self._arm()
        starts, hits = [], []
        for now in range(5000, 8001, 250):
            before, health = _starts(z), comp.get_field("bz_health")
            _threat(gsc, now)
            if _starts(z) > before:
                starts.append(now)
            if comp.get_field("bz_health") < health:
                hits.append(now)
        self.assertEqual(hits, [5500, 6750, 8000])
        self.assertEqual(starts, [5250, 6250, 7500])
        self.assertTrue(all(b - a >= 1000 for a, b in zip(starts, starts[1:])))

    def test_anim_is_stopped_on_every_hand_back(self) -> None:
        for how in ("down", "release", "end_game", "out_of_reach", "player_nearer", "lure_end"):
            with self.subTest(how=how):
                gsc, player, comp, z = self._arm()
                _threat(gsc, 5000)
                _threat(gsc, 5250)
                self.assertEqual((_starts(z), _stops(z)), (1, 0))
                gsc.sim_time_ms = 5300
                if how == "down":
                    _down(gsc, comp)
                elif how == "release":
                    gsc.call(BZ_COMPANIONS_MOD, "bz_companions_release_owner", player, "test")
                elif how == "end_game":
                    gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")
                elif how == "out_of_reach":
                    z.set_pos(90.0, 0.0, 0.0)
                    _threat(gsc, 5500)
                elif how == "player_nearer":
                    player.set_pos(50.0, 0.0, 0.0)
                    _threat(gsc, 5500)
                else:
                    z.set_field("bz_companion_lure_ms", 2250)
                    _threat(gsc, 5300)
                self.assertEqual((_starts(z), _stops(z)), (1, 1))
                if how != "out_of_reach":  # still lured, only the swing ended
                    self.assertIs(z.get_field("bz_companion_target"), UNDEFINED)

    def test_no_anim_covers_the_stock_pass_at_the_end_of_a_lure(self) -> None:
        gsc, _, comp, z = self._arm()
        for now in range(5000, 6001, 250):
            _threat(gsc, now)
        self.assertEqual(_starts(z), 1)
        z.set_field("bz_companion_lure_ms", 3250)  # the lure ends on the tick the next swing winds up
        _threat(gsc, 6250)
        _threat(gsc, 6500)
        self.assertEqual(_starts(z), 1)
        _threat(gsc, 6750)
        self.assertEqual(comp.get_field("bz_health"), MAX_HEALTH - 2 * SWING_DAMAGE)  # the hit still lands

    def test_a_removed_target_stops_the_anim_on_maps_without_the_path_timer(self) -> None:
        gsc, player, _, z = self._arm()
        z.set_field("zombie_path_timer", UNDEFINED)
        _threat(gsc, 5000)
        _threat(gsc, 5250)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_release_owner", player, "test")
        self.assertEqual((_starts(z), _stops(z)), (1, 1))
        self.assertIs(z.get_field("bz_companion_swing_ms"), UNDEFINED)

    def test_nothing_is_stopped_that_this_script_did_not_start(self) -> None:
        gsc, player, _, z = self._arm(anims=False)
        _threat(gsc, 5000)
        _threat(gsc, 5500)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_release_owner", player, "test")
        self.assertEqual(_stops(z), 0)

    def test_an_anim_that_has_long_ended_is_not_stopped(self) -> None:
        gsc, player, _, z = self._arm()
        _threat(gsc, 5000)
        _threat(gsc, 5250)
        gsc.sim_time_ms = 7300
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_release_owner", player, "test")
        self.assertEqual(_stops(z), 0)

    def test_a_zombie_shot_to_one_health_mid_swing_is_released_so_it_can_die(self) -> None:
        # The engine holds health at 1 during AnimScripted (stock zombie_rise_death does the same).
        gsc, _, _, z = self._arm()
        _threat(gsc, 5000)
        _threat(gsc, 5250)
        z.set_field("health", 1)
        _threat(gsc, 5500)
        self.assertEqual((_starts(z), _stops(z)), (1, 1))

    def test_a_corpse_is_never_told_to_stop_its_anim(self) -> None:
        gsc, _, comp, z = self._arm()
        _threat(gsc, 5000)
        _threat(gsc, 5250)
        z.set_field("health", 0)
        stops = _stops(z)
        _down(gsc, comp)
        self.assertEqual(_stops(z), stops)

    def test_a_zombie_held_at_one_health_starts_no_new_swing(self) -> None:
        gsc, _, _, z = self._arm()
        z.set_field("health", 1)
        for now in range(5000, 8001, 250):
            _threat(gsc, now)
        self.assertEqual(_starts(z), 0)

    def test_no_anim_for_a_zombie_stationary_mid_traverse(self) -> None:
        # Hanging in a window or on a ledge: not moving, but no floor under its feet.
        gsc, _, comp, z = self._arm()
        gsc.bullet_trace_fn = lambda start, end: {"fraction": 1.0, "position": end}
        for now in range(5000, 6501, 250):
            _threat(gsc, now)
        self.assertEqual(_starts(z), 0)
        self.assertLess(comp.get_field("bz_health"), MAX_HEALTH)
        gsc.bullet_trace_fn = lambda start, end: {"fraction": 0.5, "position": GscArray([start[0], start[1], z.get_pos()[2] - 30.0])}
        for now in range(6750, 8001, 250):
            _threat(gsc, now)
        self.assertEqual(_starts(z), 0)

    def test_a_power_up_under_a_standing_zombie_does_not_look_like_a_ledge(self) -> None:
        gsc, _, _, _ = self._arm()

        def nuke(start, end):  # hit 41u up from above it; the floor from below it
            high = float(start[2]) > 41.0
            hit = {"fraction": 0.5, "position": GscArray([start[0], start[1], 41.0 if high else 0.0])}
            if high:
                hit["entity"] = "power_up"
            return hit

        gsc.bullet_trace_fn = nuke
        for now in range(5000, 6501, 250):
            _threat(gsc, now)
        self.assertGreater(_starts(gsc.ai_enemies[0]), 0)

    def test_no_anim_for_a_zombie_with_a_sill_between_it_and_the_floor(self) -> None:
        gsc, _, _, _ = self._arm()
        gsc.bullet_trace_fn = lambda start, end: {"fraction": 0.5, "position": GscArray([start[0], start[1], 41.0 if float(start[2]) > 41.0 else 0.0])}
        for now in range(5000, 6501, 250):
            _threat(gsc, now)
        self.assertEqual(_starts(gsc.ai_enemies[0]), 0)

    def test_no_anim_when_the_floor_found_is_above_the_feet(self) -> None:
        gsc, _, _, _ = self._arm()
        gsc.bullet_trace_fn = lambda start, end: {"fraction": 0.5, "position": GscArray([start[0], start[1], 20.0])}
        for now in range(5000, 6501, 250):
            _threat(gsc, now)
        self.assertEqual(_starts(gsc.ai_enemies[0]), 0)

    def test_no_anim_for_a_zombie_creeping_through_a_traverse(self) -> None:
        gsc, _, _, z = self._arm()
        for i, now in enumerate(range(5000, 6501, 250)):
            z.set_pos(40.0 - 10.0 * (i % 2), 0.0, 0.0)
            _threat(gsc, now)
        self.assertEqual(_starts(z), 0)

    def test_no_anim_for_crawlers_unknown_tables_or_next_to_a_player(self) -> None:
        self.assertEqual(self._swing(legs=False), 0)
        self.assertEqual(self._swing(anims=False), 0)
        self.assertEqual(self._swing(player_near=True), 0)

    def test_no_anim_while_the_zombie_is_still_moving(self) -> None:
        gsc, _, (comp,) = _squad()
        table = GscArray()
        table.set_item("zombie", GscArray(["attack_anim"]))
        gsc.level.set_field("_zombie_melee", table)
        z = _hunter(gsc, -60.0)
        z.set_field("has_legs", True)
        for i, now in enumerate((5000, 5250, 5500)):
            z.set_pos(-60.0 + 30.0 * i, 0.0, 0.0)
            _threat(gsc, now)
        self.assertEqual(z.__dict__.get("method_log", []).count("animscripted"), 0)
        self.assertEqual(comp.get_field("bz_health"), MAX_HEALTH - SWING_DAMAGE)


class TestRoundStartRespawn(unittest.TestCase):
    def test_respawns_beside_owner_with_tier_intact_and_full_health(self) -> None:
        gsc, (player,), (comp,) = _squad()
        for _ in range(2):
            _upgrade(gsc, player)
        score = player.get_field("score")
        _down(gsc, comp)
        player.set_pos(4000.0, 300.0, 0.0)
        comp.contents, comp.not_solid = 1, False
        _round_start(gsc)
        self.assertFalse(comp.get_field("bz_down"))
        self.assertFalse(comp.hidden)
        self.assertEqual(comp.get_field("bz_health"), MAX_HEALTH)
        self.assertEqual((comp.get_field("bz_tier"), comp.get_field("bz_weapon")), (2, "zombie_mg42"))
        self.assertEqual([m for m, tag in comp.attachments if tag == "tag_weapon_right"], ["weapon_zombie_mg42"])
        cx, cy, _ = comp.get_pos()
        self.assertLess(((cx - 4000.0) ** 2 + (cy - 300.0) ** 2) ** 0.5, 120.0)
        self.assertEqual((comp.contents, comp.not_solid), (0, True))
        self.assertEqual(player.get_field("score"), score)
        self.assertEqual([h.current_text for h in _squad_huds(gsc)], ["SQUAD 1: LMG - FIRE AT WILL"])
        (ev,) = _events(gsc, "COMPANION_RESPAWN")
        for part in ("id=1", "tier=LMG", "weapon=zombie_mg42"):
            self.assertIn(part, ev)

    def test_no_entity_is_spawned_or_leaked_by_down_and_respawn(self) -> None:
        gsc, _, comps = _squad(companions=3)
        before = len(gsc.spawned_entities)
        for n in range(2, 6):
            for comp in comps:
                _down(gsc, comp)
            _round_start(gsc, n)
        self.assertEqual(len(gsc.spawned_entities), before)
        self.assertEqual(_companions(gsc), comps)
        self.assertEqual(len(_squad_huds(gsc)), 1)

    def test_fires_again_after_respawn(self) -> None:
        gsc, (player,), (comp,) = _squad()
        _upgrade(gsc, player)
        _down(gsc, comp)
        _round_start(gsc)
        cx, cy, _ = comp.get_pos()
        gsc.ai_enemies.append(_zombie("Z", cx + 200.0, cy))
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, gsc.sim_time_ms + 1700)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, gsc.sim_time_ms + 2000)
        self.assertEqual([b["weapon"] for b in gsc.magic_bullets], ["zombie_thompson"])

    def test_stays_down_for_the_rest_of_the_round(self) -> None:
        gsc, _, (comp,) = _squad()
        _down(gsc, comp)
        for _ in range(20):
            gsc.sim_time_ms += 5000
            self.assertEqual(_think(gsc, comp), "down")
        self.assertTrue(comp.hidden)

    def test_upgrade_bought_while_down_is_there_on_respawn(self) -> None:
        gsc, (player,), (comp,) = _squad()
        _down(gsc, comp)
        self.assertEqual(_upgrade(gsc, player), "ok")
        self.assertTrue(comp.hidden)
        _round_start(gsc)
        self.assertEqual(comp.get_field("bz_weapon"), "zombie_thompson")

    def test_standing_companions_heal_at_round_start(self) -> None:
        gsc, _, (comp,) = _squad()
        _damage(gsc, comp, 150)
        pos = comp.get_pos()
        _round_start(gsc)
        self.assertEqual(comp.get_field("bz_health"), MAX_HEALTH)
        self.assertEqual(comp.get_pos(), pos)
        self.assertEqual(_events(gsc, "COMPANION_RESPAWN"), [])

    def test_respawn_spot_is_floor_snapped_even_with_no_open_spot_and_an_airborne_owner(self) -> None:
        gsc, (player,), (comp,) = _squad()
        _down(gsc, comp)
        player.set_pos(4000.0, 0.0, 90.0)
        gsc.trace_passed_fn = lambda start, end: False
        _round_start(gsc)
        self.assertEqual(comp.get_pos(), (4000.0, 0.0, 0.0))

    def test_hook_is_gated(self) -> None:
        gsc, _, (comp,) = _squad()
        _down(gsc, comp)
        gsc.dvars.set("bz_companions_enabled", "0")
        _round_start(gsc)
        self.assertTrue(comp.hidden)


class TestOwnerDownAndLeaving(unittest.TestCase):
    def test_companion_keeps_fighting_while_its_owner_is_down(self) -> None:
        gsc, (owner, _mate), (comp,) = _squad(player_count=2)
        owner.set_field("revivetrigger", "t")
        gsc.call(BZ_HOOKS_MOD, "bz_on_player_downed", owner)
        gsc.ai_enemies.append(_zombie("Z", 200.0, 0.0))
        self.assertNotEqual(_think(gsc, comp), "down")
        self.assertFalse(comp.get_field("bz_down"))
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, 1000)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, 1300)
        self.assertEqual(len(gsc.magic_bullets), 1)

    def test_round_start_respawns_beside_an_owner_in_last_stand(self) -> None:
        gsc, (owner, _), (comp,) = _squad(player_count=2)
        _down(gsc, comp)
        owner.set_field("revivetrigger", "t")
        _round_start(gsc)
        self.assertFalse(comp.hidden)

    def test_bleedout_takes_the_companion_off_the_field_and_frees_zombies(self) -> None:
        gsc, (owner, _), (comp,) = _squad(player_count=2)
        _upgrade(gsc, owner)
        z = _hunter(gsc, 300.0)
        _threat(gsc, 5000)
        owner.set_field("sessionstate", "spectator")
        owner.set_pos(9000.0, 9000.0, 4000.0)  # spectator camera
        gsc.sim_time_ms = 5100
        self.assertEqual(_think(gsc, comp), "down")
        self.assertTrue(comp.hidden)
        self.assertEqual(z.get_field("zombie_path_timer"), 5100)
        self.assertEqual(comp.get_pos(), (0.0, 0.0, 0.0))  # never chases the camera
        (ev,) = _events(gsc, "COMPANION_DOWN")
        self.assertIn("reason=owner_out", ev)
        # Stock respawns the owner between rounds, then the round starts.
        owner.set_field("sessionstate", "playing")
        owner.set_pos(1000.0, 0.0, 0.0)
        _think(gsc, comp)
        self.assertTrue(comp.hidden)
        _round_start(gsc)
        self.assertFalse(comp.hidden)
        self.assertEqual(comp.get_field("bz_weapon"), "zombie_thompson")

    def test_nearby_owner_respawn_starts_a_fresh_follow_trail(self) -> None:
        # A nearby spawn can precede the round hook by less than a tick, or
        # be too close to add a new trail point even with time to sample it.
        for spawn_x, early_ticks in ((100, 0), (32, 5)):
            with self.subTest(spawn_x=spawn_x):
                gsc, (owner, _), (comp,) = _squad(player_count=2)

                def follow(ticks):
                    for _ in range(ticks):
                        gsc.sim_time_ms += 100
                        _think(gsc, comp)

                owner.set_pos(0, 0, 0)
                follow(1)
                owner.set_field("sessionstate", "spectator")
                follow(1)
                self.assertTrue(comp.hidden)

                owner.set_pos(spawn_x, 0, 0)
                owner.set_field("sessionstate", "playing")
                gsc.call(BZ_HOOKS_MOD, "bz_on_player_spawned", owner)
                follow(early_ticks)
                _round_start(gsc)
                self.assertFalse(comp.hidden)
                start = comp.get_pos()
                follow(1)
                owner.set_pos(spawn_x + 40, 0, 0)
                follow(5)
                self.assertEqual(comp.get_pos(), start)

                # Two steps behind the owner, the first stop is the new spawn.
                owner.set_pos(spawn_x + 80, 0, 0)
                follow(10)
                self.assertEqual(comp.get_pos(), (spawn_x, 0, 0))

    def test_round_start_waits_for_an_owner_who_is_still_out(self) -> None:
        gsc, (owner, _), (comp,) = _squad(player_count=2)
        _down(gsc, comp)
        owner.set_field("sessionstate", "spectator")
        _round_start(gsc)
        self.assertTrue(comp.hidden)
        owner.set_field("sessionstate", "playing")
        owner.set_pos(1000.0, 0.0, 0.0)
        _think(gsc, comp)
        self.assertFalse(comp.hidden)
        self.assertLess(abs(comp.get_pos()[0] - 1000.0), 120.0)

    def test_owner_disconnect_while_down_leaves_nothing_behind(self) -> None:
        gsc, (owner, mate), comps = _squad(companions=2, player_count=2)
        _down(gsc, comps[0])
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_on_owner_disconnect", owner)
        self.assertEqual(_companions(gsc), [])
        self.assertEqual(_script_models(gsc), [])
        self.assertEqual(_squad_huds(gsc), [])
        _round_start(gsc)
        self.assertEqual(_events(gsc, "COMPANION_RESPAWN"), [])

    def test_end_game_removes_down_companions(self) -> None:
        gsc, _, comps = _squad(companions=3)
        _down(gsc, comps[1])
        gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")
        self.assertEqual(_script_models(gsc), [])
        self.assertFalse(gsc.level.get_field("bz_companion_threat_running"))


class TestSquadCapReconciliation(unittest.TestCase):
    def test_newest_companions_leave_first_as_players_join(self) -> None:
        _, gsc, (p1,) = _setup()
        for _ in range(3):
            _hire(gsc, p1)
        self.assertEqual(_ids(gsc), [1, 2, 3])
        for n, left in ((2, [1, 2]), (3, [1]), (4, [])):
            _join(gsc, f"Player{n}", n - 1)
            self.assertEqual(_ids(gsc), left)
            self.assertLessEqual(len(gsc.players) + len(_companions(gsc)), 4)
            self.assertEqual(len(_script_models(gsc)), len(left))
        self.assertEqual([e.split("reason=")[1] for e in _events(gsc, "COMPANION_REMOVE")], ["squad_cap"] * 3)
        self.assertEqual(_squad_huds(gsc), [])

    def test_join_below_the_cap_releases_nobody(self) -> None:
        _, gsc, (p1,) = _setup()
        _hire(gsc, p1)
        _join(gsc, "Player2", 1)
        self.assertEqual(_ids(gsc), [1])

    def test_newest_is_by_hire_order_across_owners_and_ignores_tier_or_down(self) -> None:
        _, gsc, (p1, p2) = _setup(player_count=2)
        _hire(gsc, p2)
        _hire(gsc, p1)
        older, newer = _companions(gsc)
        _down(gsc, older)
        for _ in range(3):
            _upgrade(gsc, p1)
        _join(gsc, "Player3", 2)
        self.assertEqual(_companions(gsc), [older])
        self.assertIs(older.get_field("bz_owner"), p2)

    def test_connecting_player_counts_before_the_engine_lists_them(self) -> None:
        _, gsc, (p1,) = _setup()
        for _ in range(3):
            _hire(gsc, p1)
        _join(gsc, "Player2", 1, listed=False)
        self.assertEqual(_ids(gsc), [1, 2])

    def _join_unlisted(self, companions: int, name: str = "Joiner"):
        _, gsc, (p1,) = _setup()
        for _ in range(companions):
            _hire(gsc, p1)
        return gsc, p1, _join(gsc, name, 1, listed=False)

    def test_hire_is_refused_not_charged_while_a_joiner_is_not_listed_yet(self) -> None:
        gsc, p1, guest = self._join_unlisted(2)
        score = p1.get_field("score")
        events = _hire(gsc, p1)
        self.assertEqual(_purchase_status(events), "squad_full")
        self.assertEqual(p1.get_field("score"), score)
        self.assertEqual(_ids(gsc), [1, 2])
        self.assertIn("Squad 4/4", p1.client_dvars["ui_bz_companion_status"])
        # Listed now: counted once, nobody released.
        gsc.players.append(guest)
        _threat(gsc)
        _round_start(gsc)
        self.assertEqual(_ids(gsc), [1, 2])
        self.assertIn("Squad 4/4", p1.client_dvars["ui_bz_companion_status"])

    def test_threat_tick_and_round_start_count_an_unlisted_joiner(self) -> None:
        for trigger in ("round", "tick"):
            with self.subTest(trigger=trigger):
                gsc, p1, guest = self._join_unlisted(2)
                gsc.call(BZ_COMPANIONS_MOD, "bz_companions_spawn", p1, 0, 3)  # past the cap, behind the purchase check
                if trigger == "round":
                    _round_start(gsc)
                else:
                    _threat(gsc)
                self.assertEqual(_ids(gsc), [1, 2])

    def test_two_unlisted_joiners_both_count(self) -> None:
        gsc, p1, _ = self._join_unlisted(1)
        _join(gsc, "Joiner2", 2, listed=False)
        self.assertEqual(_purchase_status(_hire(gsc, p1)), "squad_full")

    def test_a_joiner_who_drops_before_being_listed_frees_the_slot(self) -> None:
        gsc, p1, guest = self._join_unlisted(2)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_on_owner_disconnect", guest)
        self.assertIn("Squad 3/4", p1.client_dvars["ui_bz_companion_status"])
        self.assertEqual(_purchase_status(_hire(gsc, p1)), "ok")

    def test_one_joiner_dropping_keeps_the_others_slot(self) -> None:
        gsc, p1, guest = self._join_unlisted(1)
        other = _join(gsc, "Other", 5, listed=False)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_on_owner_disconnect", guest)
        self.assertEqual(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_get_open_slots"), 1)
        self.assertIsNot(other, guest)

    def test_a_joiner_listed_and_then_gone_frees_the_slot(self) -> None:
        gsc, p1, guest = self._join_unlisted(2)
        gsc.players.append(guest)
        _threat(gsc)
        gsc.players.remove(guest)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_on_owner_disconnect", guest)
        self.assertEqual(_purchase_status(_hire(gsc, p1)), "ok")

    def test_reconcile_outside_a_join_updates_the_hud_and_menu_rows(self) -> None:
        # A join syncs every client anyway; round start and the threat tick rely on reconcile itself.
        for trigger in ("round", "tick"):
            with self.subTest(trigger=trigger):
                _, gsc, (p1,) = _setup()
                for _ in range(3):
                    _hire(gsc, p1)
                self.assertEqual([h.current_text for h in _squad_huds(gsc)], ["SQUAD 3: RIFLE RIFLE RIFLE - FIRE AT WILL"])
                gsc.players.append(SpecialFakeEntity("Late", ent_num=1, is_player=True))
                if trigger == "round":
                    _round_start(gsc)
                else:
                    _threat(gsc)
                self.assertEqual([h.current_text for h in _squad_huds(gsc)], ["SQUAD 2: RIFLE RIFLE - FIRE AT WILL"])
                self.assertEqual(p1.client_dvars["ui_bz_companion_up3"], "No Companion")
                status = p1.client_dvars["ui_bz_companion_status"]
                self.assertIn("Squad 4/4 - Your Companions: 2 - Squad full", status)

    def test_losing_owner_is_told_and_gets_hud_and_menu_updates(self) -> None:
        _, gsc, (p1,) = _setup()
        for _ in range(3):
            _hire(gsc, p1)
        _join(gsc, "Player2", 1)
        self.assertEqual([h.current_text for h in _squad_huds(gsc)], ["SQUAD 2: RIFLE RIFLE - FIRE AT WILL"])
        self.assertEqual(p1.client_dvars["ui_bz_companion_up3"], "No Companion")
        self.assertIn("Squad 4/4", p1.client_dvars["ui_bz_companion_status"])
        self.assertTrue(any(who is p1 and "Richtofen left the squad" in text for who, text in gsc.player_prints))

    def test_squad_over_the_cap_is_reconciled_at_round_start_and_by_the_threat_tick(self) -> None:
        for trigger in ("round", "tick"):
            with self.subTest(trigger=trigger):
                _, gsc, (p1,) = _setup()
                for _ in range(3):
                    _hire(gsc, p1)
                gsc.players.append(SpecialFakeEntity("Late", ent_num=1, is_player=True))
                if trigger == "round":
                    _round_start(gsc)
                else:
                    _threat(gsc)
                self.assertEqual(_ids(gsc), [1, 2])

    def test_released_companion_frees_its_zombies(self) -> None:
        gsc, _, comps = _squad(companions=3)
        z = _hunter(gsc, 4300.0)
        _threat(gsc, 5000)
        self.assertIs(z.get_field("bz_companion_target"), comps[2])
        _join(gsc, "Player2", 1)
        self.assertIs(z.get_field("bz_companion_target"), UNDEFINED)
        self.assertEqual(z.get_field("zombie_path_timer"), 5000)

    def test_hire_works_again_after_the_joiner_leaves(self) -> None:
        _, gsc, (p1,) = _setup()
        for _ in range(3):
            _hire(gsc, p1)
        guest = _join(gsc, "Player2", 1)
        gsc.players.remove(guest)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_on_owner_disconnect", guest)
        _hire(gsc, p1)
        self.assertEqual(_ids(gsc), [1, 2, 4])


class TestLiveSelftestDown(unittest.TestCase):
    """The forced-down step of the live self-test, with the real game still running around it."""

    def _run(self, gsc, player, comp, on_wait) -> bool:
        waits = []

        def driver(receiver, name, args):
            self.assertEqual(name, "wait")
            waits.append(args[0])
            for _ in range(int(args[0] / 0.25)):
                gsc.sim_time_ms += 250
                _threat(gsc)
            on_wait(len(waits))

        gsc.async_driver = driver
        try:
            return gsc.call(BZ_COMPANIONS_MOD, "bz_companions_selftest_force_down", player, comp)
        finally:
            gsc.async_driver = None

    def _smgs(self):
        gsc, (player,), comps = _squad(companions=3)
        for row in (1, 2, 3):
            _upgrade(gsc, player, row)
        return gsc, player, comps

    def test_quiet_round_passes_first_time(self) -> None:
        gsc, player, comps = self._smgs()
        self.assertTrue(self._run(gsc, player, comps[0], lambda n: None))
        self.assertEqual(len(_events(gsc, "COMPANION_DOWN")), 1)

    def test_natural_round_start_inside_the_wait_is_retried(self) -> None:
        gsc, player, comps = self._smgs()
        self.assertTrue(self._run(gsc, player, comps[0], lambda n: _round_start(gsc) if n == 1 else None))
        self.assertTrue(comps[0].get_field("bz_down"))
        downs = _events(gsc, "COMPANION_DOWN")
        self.assertEqual(len(downs), 2)
        self.assertTrue(all("reason=selftest" in e for e in downs))

    def test_a_companion_that_never_stays_down_still_fails(self) -> None:
        gsc, player, comps = self._smgs()
        self.assertFalse(self._run(gsc, player, comps[0], lambda n: _round_start(gsc)))

    def test_health_is_pinned_again_after_a_round_start_healed_the_squad(self) -> None:
        gsc, player, comps = self._smgs()
        _round_start(gsc)  # 400 health: live zombies could down the others during the check
        comps[1].set_field("bz_health", 10)
        _hunter(gsc, 2030.0)  # already swinging at the second Companion
        _threat(gsc, 5000)
        self.assertTrue(self._run(gsc, player, comps[0], lambda n: None))
        self.assertFalse(comps[1].get_field("bz_down"))

    def test_companions_the_fight_already_downed_are_brought_back_first(self) -> None:
        gsc, player, comps = self._smgs()
        _down(gsc, comps[0])
        _down(gsc, comps[2])
        self.assertTrue(self._run(gsc, player, comps[0], lambda n: None))
        self.assertIn("reason=selftest", _events(gsc, "COMPANION_DOWN")[-1])

    def test_the_selftest_uses_it(self) -> None:
        source = (MOD_ROOT / "maps" / "_bz_companions.gsc").read_text(encoding="latin1")
        self.assertIn("down_ok = bz_companions_selftest_force_down( p, comp );", source)


class TestOffByDefault(unittest.TestCase):
    def test_closed_gate_adds_no_threat_thread_or_hook_effect(self) -> None:
        for case in ({"bz_enabled": "0"}, {"companions_enabled": "0"}):
            with self.subTest(**case):
                _, gsc, (player,) = _setup(**case)
                _hire(gsc, player)
                _round_start(gsc)
                _join(gsc, "Player2", 1)
                self.assertEqual([t for t in gsc.thread_intents if "companions_threat" in t[1]], [])
                self.assertFalse(any("COMPANION_" in e for e in gsc.emitted_events))


if __name__ == "__main__":
    unittest.main()
