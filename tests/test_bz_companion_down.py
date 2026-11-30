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
    _companions,
    _hire,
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

    def test_titan_taunt_outranks_a_companion_and_ends_a_running_lure(self) -> None:
        gsc, (titan,), (comp,) = _squad()
        titan.set_field("bz_aggro_weight", 2.0)
        z = _hunter(gsc, 300.0)
        _threat(gsc, 5000)
        self.assertEqual(len(_goals(z)), 1)
        z.set_field("bz_aggro_biased_by", titan)
        _threat(gsc, 5250)
        self.assertEqual(len(_goals(z)), 1)
        self.assertIs(z.get_field("bz_companion_target"), UNDEFINED)
        self.assertEqual(z.get_field("zombie_path_timer"), 5250)
        self.assertIs(z.get_field("bz_aggro_biased_by"), titan)  # Titan's own state is never touched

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
        now = 5000
        while now < 8000:
            _threat(gsc, now)
            self.assertEqual(z.get_field("zombie_path_timer"), now + 750)
            now += 250
        # Three seconds without getting closer: give up on it and let find_flesh() re-pick.
        _threat(gsc, 8000)
        self.assertEqual(z.get_field("zombie_path_timer"), 8000)
        self.assertIs(z.get_field("bz_companion_target"), UNDEFINED)
        goals = len(_goals(z))
        _threat(gsc, 11750)
        self.assertEqual(len(_goals(z)), goals)
        _threat(gsc, 12000)
        self.assertEqual(len(_goals(z)), goals + 1)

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
        loops = [t for t in gsc.thread_intents if "bz_companions_threat_loop" in t[1]]
        self.assertEqual(len(loops), 1)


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
        self.assertEqual([h.current_text for h in _squad_huds(gsc)], ["SQUAD 3: DOWN RIFLE SMG"])
        _hire(gsc, player)
        self.assertEqual(len(_companions(gsc)), 3)  # still 4/4
        self.assertEqual(player.client_dvars["ui_bz_companion_up1"], "Nikolai: SMG to RIFLE (3000)")


class TestScriptedSwingAnim(unittest.TestCase):
    def _swing(self, *, legs=True, anims=True, player_near=False):
        gsc, (player,), (comp,) = _squad()
        if anims:
            table = GscArray()
            table.set_item("zombie", GscArray(["attack_anim"]))
            gsc.level.set_field("_zombie_melee", table)
        z = _hunter(gsc, 40.0)
        z.set_field("has_legs", legs)
        if player_near:
            player.set_pos(120.0, 0.0, 0.0)
        for now in (5000, 5250, 5500):
            _threat(gsc, now)
        return z.__dict__.get("method_log", []).count("animscripted")

    def test_standing_zombie_plays_the_maps_own_melee_anim(self) -> None:
        self.assertEqual(self._swing(), 1)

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
        self.assertEqual([h.current_text for h in _squad_huds(gsc)], ["SQUAD 1: LMG"])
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
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, gsc.sim_time_ms + 2000)
        self.assertEqual([b["weapon"] for b in gsc.magic_bullets], ["zombie_m1garand"])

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
        self.assertEqual(comp.get_field("bz_weapon"), "zombie_m1garand")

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
        self.assertEqual(comp.get_field("bz_weapon"), "zombie_m1garand")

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

    def test_losing_owner_is_told_and_gets_hud_and_menu_updates(self) -> None:
        _, gsc, (p1,) = _setup()
        for _ in range(3):
            _hire(gsc, p1)
        _join(gsc, "Player2", 1)
        self.assertEqual([h.current_text for h in _squad_huds(gsc)], ["SQUAD 2: SMG SMG"])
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


class TestOffByDefault(unittest.TestCase):
    def test_closed_gate_adds_no_threat_thread_or_hook_effect(self) -> None:
        for case in ({"bz_enabled": "0"}, {"companions_enabled": "0"}, {"gauntlet_enabled": "1"}):
            with self.subTest(**case):
                _, gsc, (player,) = _setup(**case)
                _hire(gsc, player)
                _round_start(gsc)
                _join(gsc, "Player2", 1)
                self.assertEqual([t for t in gsc.thread_intents if "companions_threat" in t[1]], [])
                self.assertFalse(any("COMPANION_" in e for e in gsc.emitted_events))


if __name__ == "__main__":
    unittest.main()
