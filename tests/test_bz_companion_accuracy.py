"""Offline contracts for Companion accuracy (#396) and Companion points (#397).

#396: each tier misses a share of its shots, aimed clear of every zombie so a miss deals nothing (no bullet
damage, no Wonder impact or splash), and spreads the shots that hit. #397 (operator decision 2026-12-11):
Companions pay no points: no stock hit or kill points to the owner and no Elite bounty, while a Companion's Elite
kill still drops its Power-up. Base Zombies ADR-0002 and ADR-0015.
"""

from __future__ import annotations

import math
import unittest

from tests.gsc_runtime import UNDEFINED, GscArray
from tests.test_bz_companion_tiers import TIER_WEAPONS, WONDER_IMPACT, _perfect_aim, _upgrade
from tests.test_bz_companions import BZ_COMPANIONS_MOD, _companions, _hire, _setup, _zombie
from tests.test_bz_hooks_and_build import BZ_HOOKS_MOD
from tests.test_bz_variants import VARIANTS, entity
from tests.test_bz_variants_volatile import VolatileCase

BZ_RULES_MOD = "maps\\_bz_rules"
# (miss_pct, spread) per tier: Rifle, SMG, LMG, Wonder.
ACCURACY = ((20, 3), (25, 5), (30, 6), (20, 3))
MISS_OFFSET = 36
MISS_CLEARANCE = 22


def _armed(tier: int, map_name: str = "nazi_zombie_factory"):
    _, gsc, (player,) = _setup(map_name)
    _hire(gsc, player)
    (comp,) = _companions(gsc)
    for _ in range(tier):
        assert _upgrade(gsc, player) == "ok"
    comp.set_pos(0.0, 0.0, 0.0)
    player.set_pos(-2000.0, 0.0, 0.0)
    # The test profile's per-shot COMPANION_FIRE log (bz_test_companion_fire_log).
    gsc.level.set_field("bz_companion_fire_log", True)
    return gsc, player, comp


def _tick(gsc, comp, now: int):
    gsc.sim_time_ms = now
    return gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, now)


def _events(gsc, kind: str) -> list[dict[str, str]]:
    rows = [e.split("|", 2)[2] for e in gsc.emitted_events if f"|{kind}|" in e]
    return [dict(kv.split("=", 1) for kv in row.split(";")) for row in rows]


def _fire_shots(gsc, comp, count: int, start: int = 1000) -> None:
    _tick(gsc, comp, start - 300)
    now = start
    fired = 0
    while fired < count:
        before = len(getattr(gsc, "magic_bullets", []))
        _tick(gsc, comp, now)
        fired += len(getattr(gsc, "magic_bullets", [])) - before
        now = max(now + 50, comp.get_field("bz_next_fire_ms"))


def _vec(v) -> tuple[float, float, float]:
    return (float(v[0]), float(v[1]), float(v[2]))


def _seg_dist(p, a, b, overrun: float = 0.0) -> float:
    """Distance from p to the segment a->b extended `overrun` past b."""
    d = [b[i] - a[i] for i in range(3)]
    length = math.sqrt(sum(c * c for c in d))
    u = [c / length for c in d]
    along = min(max(sum((p[i] - a[i]) * u[i] for i in range(3)), 0.0), length + overrun)
    q = [a[i] + u[i] * along for i in range(3)]
    return math.dist(p, q)


class TestAccuracyRules(unittest.TestCase):
    def test_miss_rate_and_spread_per_tier_on_every_map(self) -> None:
        _, gsc, _ = _setup()
        for map_name in TIER_WEAPONS:
            for tier, (miss_pct, spread) in enumerate(ACCURACY):
                with self.subTest(map=map_name, tier=tier):
                    spec = gsc.call(BZ_RULES_MOD, "bz_get_companion_tier", tier, map_name)
                    self.assertEqual((spec.get_field("miss_pct"), spec.get_field("spread")), (miss_pct, spread))

    def test_hiring_and_upgrades_carry_the_tier_accuracy(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        for tier, want in enumerate(ACCURACY):
            if tier:
                self.assertEqual(_upgrade(gsc, player), "ok")
            self.assertEqual((comp.get_field("bz_miss_pct"), comp.get_field("bz_spread")), want)


class TestMisses(unittest.TestCase):
    def test_miss_rate_over_many_rolls_is_within_tolerance(self) -> None:
        for tier, (miss_pct, _) in enumerate(ACCURACY):
            with self.subTest(tier=tier):
                gsc, player, comp = _armed(tier)
                target = _zombie("Z", 600.0, 0.0, health=10**9)
                gsc.ai_enemies.append(target)
                hurt = []

                def hit(shot, target=target, hurt=hurt):
                    end = _vec(shot["end"])
                    centre = (600.0, 0.0, 44.0)
                    if math.dist(end, centre) <= 12:
                        target.set_field("health", int(target.get_field("health")) - 100)
                        hurt.append(shot)

                gsc.magic_bullet_fn = hit
                n = 1500
                _fire_shots(gsc, comp, n)
                shots = _events(gsc, "COMPANION_FIRE")
                self.assertGreaterEqual(len(shots), n)
                misses = sum(s["miss"] == "1" for s in shots)
                rate = misses / len(shots)
                # 4 standard deviations of a binomial at n = 1500 is under 5 points.
                self.assertAlmostEqual(rate, miss_pct / 100, delta=0.05)
                self.assertEqual(comp.get_field("bz_misses"), misses)
                # Every shot that was not a miss landed on the target, every miss dealt nothing.
                self.assertEqual(len(hurt), len(shots) - misses)
                self.assertTrue(all(s["dmg"] == "0" for s in shots if s["miss"] == "1"))
                self.assertTrue(all(s["dmg"] == "100" for s in shots if s["miss"] == "0"))
                # Rolled misses never trip the broken-weapon report.
                self.assertEqual(_events(gsc, "COMPANION_NO_HIT"), [])

    def test_a_miss_passes_clear_of_the_target_and_every_other_zombie(self) -> None:
        gsc, player, comp = _armed(2)
        comp.set_field("bz_miss_pct", 100)
        target = _zombie("Z", 400.0, 0.0)
        others = [_zombie("Behind", 520.0, 10.0), _zombie("Beside", 400.0, -70.0)]
        gsc.ai_enemies.extend([target, *others])
        _fire_shots(gsc, comp, 40)
        self.assertGreaterEqual(len(gsc.magic_bullets), 40)
        for shot in gsc.magic_bullets:
            start, end = _vec(shot["start"]), _vec(shot["end"])
            for z in (target, *others):
                x, y, zz = z.get_pos()
                for h in (12, 32, 52, 72):
                    self.assertGreaterEqual(_seg_dist((x, y, zz + h), start, end, 128), MISS_CLEARANCE - 1e-6)
            self.assertGreaterEqual(math.dist(end, (400.0, 0.0, 44.0)), MISS_OFFSET - 1e-6)
        self.assertTrue(all(s["miss"] == "1" for s in _events(gsc, "COMPANION_FIRE")))
        # Beside, on either side, or over the head.
        sides = {round(float(s["end"][1])) for s in gsc.magic_bullets}
        self.assertLessEqual(sides, {-MISS_OFFSET, MISS_OFFSET, 0})
        self.assertIn(MISS_OFFSET, sides)

    def test_a_miss_with_no_clear_lane_holds_the_shot_and_keeps_the_roll(self) -> None:
        gsc, player, comp = _armed(0)
        comp.set_field("bz_miss_pct", 100)
        target = _zombie("Z", 400.0, 0.0)
        # A wall of zombies beside and above every lane past the target.
        crowd = [_zombie(f"C{i}", 400.0, y) for i, y in enumerate((-36.0, 36.0))]
        tall = _zombie("Tall", 400.0, 0.0, z=100.0)
        gsc.ai_enemies.extend([target, *crowd, tall])
        _tick(gsc, comp, 700)
        for now in (1000, 1050, 1100):
            _tick(gsc, comp, now)
        self.assertEqual(getattr(gsc, "magic_bullets", []), [])
        self.assertIs(comp.get_field("bz_shot_miss"), True)
        # Once a lane opens the held miss is fired, still a miss.
        gsc.ai_enemies.remove(crowd[1])
        _tick(gsc, comp, 1150)
        (shot,) = gsc.magic_bullets
        self.assertEqual(round(float(shot["end"][1])), MISS_OFFSET)
        self.assertEqual(_events(gsc, "COMPANION_FIRE")[-1]["miss"], "1")
        self.assertIs(comp.get_field("bz_shot_miss"), UNDEFINED)

    def test_a_miss_held_past_its_hold_is_spent_as_a_dud(self) -> None:
        """#399: a crowd that closes every lane for good no longer silences the Companion."""
        gsc, player, comp = _armed(0)
        comp.set_field("bz_miss_pct", 100)
        target = _zombie("Z", 400.0, 0.0)
        crowd = [_zombie(f"C{i}", 400.0, y) for i, y in enumerate((-36.0, 36.0))]
        tall = _zombie("Tall", 400.0, 0.0, z=100.0)
        gsc.ai_enemies.extend([target, *crowd, tall])
        _tick(gsc, comp, 700)
        for now in range(1000, 1500, 50):
            _tick(gsc, comp, now)
        self.assertEqual(_events(gsc, "COMPANION_FIRE"), [])
        _tick(gsc, comp, 1500)
        (fire,) = _events(gsc, "COMPANION_FIRE")
        self.assertEqual((fire["miss"], fire["dmg"], fire["ms"]), ("1", "0", "1500"))
        # No round: nothing can be hurt or credited. The tracer still shows the shot.
        self.assertEqual(getattr(gsc, "magic_bullets", []), [])
        self.assertEqual(len(getattr(gsc, "bullet_tracers", [])), 1)
        self.assertEqual(comp.get_field("bz_misses"), 1)
        self.assertIs(comp.get_field("bz_miss_held_ms"), UNDEFINED)
        self.assertEqual(_events(gsc, "COMPANION_HIT"), [])

    def test_a_wonder_miss_has_no_impact_or_splash_but_bursts_on_the_world(self) -> None:
        gsc, player, comp = _armed(3)
        comp.set_field("bz_miss_pct", 100)
        target = _zombie("Z", 600.0, 0.0, health=100000)
        near = _zombie("Near", 600.0, 90.0, health=100000)
        gsc.ai_enemies.extend([target, near])
        gsc.bullet_trace_fn = lambda start, end: {"fraction": 0.5, "position": GscArray([900.0, 50.0, 60.0])}
        _fire_shots(gsc, comp, 3)
        for now in (2000, 2500, 3000):
            _tick(gsc, comp, now)
        self.assertFalse(getattr(target, "damage_events", []))
        self.assertFalse(getattr(near, "damage_events", []))
        self.assertIs(comp.get_field("bz_impact_ms"), UNDEFINED)
        self.assertEqual(_events(gsc, "COMPANION_IMPACT"), [])
        self.assertEqual(_events(gsc, "COMPANION_HIT"), [])
        self.assertTrue(all(s["miss"] == "1" for s in _events(gsc, "COMPANION_FIRE")))

    def test_a_wonder_hit_still_lands_its_impact(self) -> None:
        gsc, player, comp = _armed(3)
        _perfect_aim(comp)
        target = _zombie("Z", 600.0, 0.0, health=100000)
        gsc.ai_enemies.append(target)
        _fire_shots(gsc, comp, 1)
        _tick(gsc, comp, comp.get_field("bz_impact_ms") + 100)
        self.assertEqual([d["damage"] for d in target.damage_events], [WONDER_IMPACT])

    def test_hits_spread_within_the_tier_spread(self) -> None:
        for tier, (_, spread) in enumerate(ACCURACY):
            with self.subTest(tier=tier):
                gsc, player, comp = _armed(tier)
                comp.set_field("bz_miss_pct", 0)
                gsc.ai_enemies.append(_zombie("Z", 0.0, 600.0, health=10**9))
                _fire_shots(gsc, comp, 200)
                ends = [_vec(s["end"]) for s in gsc.magic_bullets]
                # Across the shot (x here) and up or down, never along it.
                # Up or down by the spread, across (x here) by a third of it, never along it.
                across = spread // 3
                self.assertTrue(all(abs(x) <= across and y == 600.0 and abs(z - 44) <= spread for x, y, z in ends))
                self.assertEqual({round(z) - 44 for _, _, z in ends}, set(range(-spread, spread + 1)))
                self.assertEqual({round(x) for x, _, _ in ends}, set(range(-across, across + 1)))


def _torso(zombie, lower, upper, root) -> None:
    """The zombie's animated spine joints, as GetTagOrigin reads them."""
    zombie.tag_origins = {
        "J_SpineLower": GscArray(list(lower)),
        "J_SpineUpper": GscArray(list(upper)),
        "J_MainRoot": GscArray(list(root)),
    }


class TestTorsoAim(unittest.TestCase):
    """#399: a shot that is not a miss lands on the torso, so the only misses are the tier's own."""

    # A zombie leaning to its left mid-stride: the spine is not straight above origin + 44.
    LOWER, UPPER, ROOT = (6.0, 600.0, 38.0), (10.0, 598.0, 50.0), (4.0, 601.0, 33.0)

    def test_hits_aim_at_the_animated_lower_spine(self) -> None:
        gsc, player, comp = _armed(0)
        _perfect_aim(comp)
        target = _zombie("Z", 0.0, 600.0, health=10**9)
        _torso(target, self.LOWER, self.UPPER, self.ROOT)
        gsc.ai_enemies.append(target)
        _fire_shots(gsc, comp, 5)
        self.assertTrue(all(_vec(s["end"]) == self.LOWER for s in gsc.magic_bullets))

    def test_spread_stays_on_the_spine_between_its_joints(self) -> None:
        for tier, (_, spread) in enumerate(ACCURACY):
            with self.subTest(tier=tier):
                gsc, player, comp = _armed(tier)
                comp.set_field("bz_miss_pct", 0)
                target = _zombie("Z", 0.0, 600.0, health=10**9)
                _torso(target, self.LOWER, self.UPPER, self.ROOT)
                gsc.ai_enemies.append(target)
                _fire_shots(gsc, comp, 300)
                # At most half way up to J_SpineUpper or down to J_MainRoot, and a third of the spread across.
                top = tuple((a + b) / 2 for a, b in zip(self.LOWER, self.UPPER))
                bottom = tuple((a + b) / 2 for a, b in zip(self.LOWER, self.ROOT))
                ends = [_vec(s["end"]) for s in gsc.magic_bullets]
                across = spread // 3
                for end in ends:
                    off_spine = min(_seg_dist(end, self.LOWER, top), _seg_dist(end, self.LOWER, bottom))
                    self.assertLessEqual(off_spine, across + 1e-6)
                # The tier's spread still shows: shots land both above and below the lower spine.
                self.assertTrue(any(z > self.LOWER[2] + 1 for _, _, z in ends))
                self.assertTrue(any(z < self.LOWER[2] - 1 for _, _, z in ends))
                self.assertTrue(all(bottom[2] - 1e-6 <= z <= top[2] + 1e-6 for _, _, z in ends))

    def test_hellhounds_and_crawlers_keep_their_low_aim(self) -> None:
        for kind in ("dog", "crawler"):
            with self.subTest(kind=kind):
                gsc, player, comp = _armed(0)
                _perfect_aim(comp)
                target = _zombie("Z", 0.0, 600.0, health=10**9)
                _torso(target, self.LOWER, self.UPPER, self.ROOT)
                if kind == "dog":
                    target.set_field("animname", "zombie_dog")
                else:
                    target.set_field("has_legs", False)
                gsc.ai_enemies.append(target)
                _fire_shots(gsc, comp, 3)
                self.assertTrue(all(_vec(s["end"]) == (0.0, 600.0, 20.0) for s in gsc.magic_bullets))


class TestCompanionPoints(unittest.TestCase):
    """The owner's score only moves through stock awards, which run bz_points_modify."""

    def setUp(self) -> None:
        _, self.gsc, (self.player,) = _setup()
        self.player.set_field("score", 1000)

    def award(self, source: str, amount: int = 10) -> int:
        paid = self.gsc.call(BZ_HOOKS_MOD, "bz_points_modify", self.player, amount, source)
        self.player.set_field("score", self.player.get_field("score") + paid)
        return paid

    def blow(self, hits: int, kills: int, *, inside=()) -> int:
        self.gsc.call(BZ_COMPANIONS_MOD, "bz_companions_blow_begin", self.player)
        for source in inside:
            self.assertEqual(self.award(source), 0)
        return self.gsc.call(BZ_COMPANIONS_MOD, "bz_companions_blow_end", self.player, hits, kills)

    def test_hit_and_kill_awards_inside_a_blow_pay_nothing(self) -> None:
        self.assertEqual(self.blow(1, 1, inside=("damage", "death")), 0)
        self.assertEqual(self.blow(1, 0, inside=("damage_ads",)), 0)
        self.assertEqual(self.player.get_field("score"), 1000)
        # The owner's own hit and kill straight after pay in full.
        self.assertEqual((self.award("damage"), self.award("death", 60)), (10, 60))

    def test_other_awards_inside_a_blow_still_pay(self) -> None:
        self.gsc.call(BZ_COMPANIONS_MOD, "bz_companions_blow_begin", self.player)
        self.assertEqual(self.award("score", 50), 50)
        self.gsc.call(BZ_COMPANIONS_MOD, "bz_companions_blow_end", self.player, 0, 0)

    def test_a_kill_reported_after_the_blow_is_a_debt_paid_by_the_next_kill_award(self) -> None:
        # A death animscript awards the kill on the zombie's own think, after MagicBullet returns.
        self.assertEqual(self.blow(1, 1, inside=("damage",)), 1)
        self.assertEqual(self.award("damage"), 10)  # the owner's own hit: no hit debt
        self.gsc.sim_time_ms += 50
        self.assertEqual(self.award("death", 60), 0)
        self.assertEqual(self.award("death", 60), 60)  # paid off: the next kill is the owner's

    def test_a_debt_lapses_after_250_ms(self) -> None:
        self.assertEqual(self.blow(1, 1), 2)
        self.gsc.sim_time_ms += 251
        self.assertEqual((self.award("damage"), self.award("death", 60)), (10, 60))

    def test_sustained_fire_does_not_renew_earlier_hits_or_kills(self) -> None:
        self.assertEqual(self.blow(1, 1), 2)
        self.gsc.sim_time_ms += 200
        self.assertEqual(self.blow(1, 0), 1)
        self.gsc.sim_time_ms += 100
        # Only the second shot can still suppress points.
        self.assertEqual(self.award("death", 60), 60)
        self.assertEqual(self.award("damage_ads"), 0)
        self.assertEqual(self.award("damage"), 10)

    def test_delayed_awards_pay_the_oldest_matching_blow_first(self) -> None:
        self.blow(1, 1)
        self.gsc.sim_time_ms += 150
        self.blow(1, 1)
        self.gsc.sim_time_ms += 100
        self.assertEqual(self.award("damage"), 0)  # first shot, exactly at its limit
        self.gsc.sim_time_ms += 50
        self.assertEqual(self.award("damage"), 0)  # second shot
        self.assertEqual(self.award("death", 60), 0)
        self.assertEqual(self.award("death", 60), 60)  # first kill expired

    def test_companion_shots_leave_the_owner_score_unchanged(self) -> None:
        """MagicBullet hits at once: stock's hit award runs inside it, its kill award a frame later."""
        gsc, player = self.gsc, self.player
        player.set_field("score", 50000)
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        comp.set_pos(0.0, 0.0, 0.0)
        player.set_pos(-2000.0, 0.0, 0.0)
        gsc.level.set_field("bz_companion_fire_log", True)
        player.set_field("score", 1000)
        target = _zombie("Z", 600.0, 0.0, health=250)
        gsc.ai_enemies.append(target)
        deaths = []

        def hit(shot):
            end = _vec(shot["end"])
            if math.dist(end, (600.0, 0.0, 44.0)) <= 12 and int(target.get_field("health")) > 0:
                target.set_field("health", int(target.get_field("health")) - 100)
                self.award("damage")
                if int(target.get_field("health")) <= 0:
                    deaths.append(gsc.sim_time_ms)

        gsc.magic_bullet_fn = hit
        _tick(gsc, comp, 700)
        now = 1000
        while not deaths and now < 60000:
            _tick(gsc, comp, now)
            now = max(now + 50, comp.get_field("bz_next_fire_ms"))
        self.assertTrue(deaths)
        gsc.sim_time_ms = deaths[0] + 50
        self.assertEqual(self.award("death", 60), 0)
        self.assertEqual(player.get_field("score"), 1000)
        self.assertEqual(target.get_field("bz_companion_kill_ms"), deaths[0])
        fires = _events(gsc, "COMPANION_FIRE")
        self.assertEqual(fires[-1]["debt"], "1")
        # The owner's own hit and kill in the same frame as a Companion blow still pay.
        gsc.sim_time_ms = deaths[0]
        self.assertEqual((self.award("damage"), self.award("death", 60)), (10, 60))

    def _armed_owner(self):
        gsc, player = self.gsc, self.player
        player.set_field("score", 50000)
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        _perfect_aim(comp)
        comp.set_pos(0.0, 0.0, 0.0)
        player.set_pos(-2000.0, 0.0, 0.0)
        gsc.level.set_field("bz_companion_fire_log", True)
        player.set_field("score", 1000)
        return comp

    def test_a_round_stopped_by_a_zombie_in_front_of_the_target_pays_nothing(self) -> None:
        """Stock pays the owner for whichever zombie the round hits, not only the Companion's target (#399)."""
        gsc, player = self.gsc, self.player
        comp = self._armed_owner()
        target = _zombie("Target", 600.0, 0.0, health=10**6)
        # Close enough to stop the round, not to take the Companion off its target.
        front = _zombie("Front", 450.0, 0.0, health=100)
        gsc.ai_enemies.extend([target, front])
        comp.set_field("bz_target", target)
        gsc.magic_bullet_fn = lambda shot: front.set_field("health", 0)
        _fire_shots(gsc, comp, 1)
        fire = _events(gsc, "COMPANION_FIRE")[-1]
        self.assertEqual((fire["dmg"], fire["debt"]), ("0", "2"))
        self.assertEqual(front.get_field("bz_companion_kill_ms"), gsc.sim_time_ms)
        self.assertEqual(comp.get_field("bz_kills"), 1)
        gsc.sim_time_ms += 50
        self.assertEqual((self.award("damage"), self.award("death", 60)), (0, 0))
        self.assertEqual(player.get_field("score"), 1000)

    def test_a_round_through_the_target_into_another_zombie_pays_nothing(self) -> None:
        gsc, player = self.gsc, self.player
        comp = self._armed_owner()
        target = _zombie("Target", 600.0, 0.0, health=10**6)
        behind = _zombie("Behind", 700.0, 0.0, health=10**6)
        gsc.ai_enemies.extend([target, behind])

        def through(shot):
            for z in (target, behind):
                z.set_field("health", int(z.get_field("health")) - 100)

        gsc.magic_bullet_fn = through
        _fire_shots(gsc, comp, 1)
        fire = _events(gsc, "COMPANION_FIRE")[-1]
        self.assertEqual((fire["dmg"], fire["debt"]), ("100", "2"))
        gsc.sim_time_ms += 50
        self.assertEqual((self.award("damage"), self.award("damage")), (0, 0))
        # Both paid off: the owner's own next hit pays.
        self.assertEqual(self.award("damage"), 10)
        self.assertEqual(comp.get_field("bz_kills"), 0)

    def test_wonder_impact_kills_pay_nothing(self) -> None:
        gsc, player = self.gsc, self.player
        player.set_field("score", 50000)
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        for _ in range(3):
            player.set_field("score", 50000)
            self.assertEqual(_upgrade(gsc, player), "ok")
        _perfect_aim(comp)
        comp.set_pos(0.0, 0.0, 0.0)
        player.set_pos(-2000.0, 0.0, 0.0)
        gsc.level.set_field("bz_companion_fire_log", True)
        z = _zombie("Z", 600.0, 0.0, health=300)
        gsc.ai_enemies.append(z)
        _fire_shots(gsc, comp, 1)
        _tick(gsc, comp, comp.get_field("bz_impact_ms") + 100)
        self.assertLessEqual(int(z.get_field("health")), 0)
        self.assertEqual(_events(gsc, "COMPANION_IMPACT")[-1]["killed"], "1")
        self.assertEqual(z.get_field("bz_companion_kill_ms"), gsc.sim_time_ms)
        player.set_field("score", 1000)
        self.assertEqual(self.award("death", 60), 0)


class TestCompanionEliteKill(VolatileCase):
    def setUp(self) -> None:
        super().setUp()
        self.drops = []

        def force_drop(receiver, origin, name):
            self.drops.append(name)
            return entity("powerup", (0, 0, 0))

        self.level.set_field("bz_powerup_force_drop_fn", self.gsc.register_py_callback("force_drop", force_drop))
        self.level.set_field("zombie_powerup_array", GscArray(["nuke", "carpenter"]))
        self.level.get_field("zombie_vars").set_item("zombie_powerup_drop_max_per_round", 4)
        self.level.set_field("powerup_drop_count", 0)

    def kill(self, *, blow: bool = False, stamp: bool = False, volatile: bool = False):
        z, rec = (self.promote_volatile if volatile else self.promote)(12, (400, 0, 0))
        z.set_field("health", 0)
        if stamp:
            z.set_field("bz_companion_kill_ms", self.gsc.sim_time_ms)
        if blow:
            self.p1.set_field("bz_companion_blow", True)
            self.p1.set_field("bz_companion_blow_kills", 0)
        self.call("bz_variants_on_death", rec, self.p1)
        self.p1.set_field("bz_companion_blow", False)
        return self.events("death")[-1], self.events("reward")[-1]

    def test_killer_kind(self) -> None:
        self.init()
        z = self.fresh_zombie()
        kind = lambda ai: self.call("bz_variants_elite_killer_kind", self.p1, ai)  # noqa: E731
        self.assertEqual(kind(z), "player")
        z.set_field("bz_companion_kill_ms", self.gsc.sim_time_ms - 50)
        self.assertEqual(kind(z), "player")
        z.set_field("bz_companion_kill_ms", self.gsc.sim_time_ms)
        self.assertEqual(kind(z), "companion")
        self.assertEqual(kind(UNDEFINED), "player")
        self.p1.set_field("bz_companion_blow", True)
        self.assertEqual(kind(UNDEFINED), "companion")

    def test_companion_kill_in_the_blow_drops_but_pays_no_bounty(self) -> None:
        death, reward = self.kill(blow=True)
        self.assertEqual((death["killer_kind"], death["points"]), ("companion", "0"))
        self.assertEqual((reward["points"], reward["drop"]), ("0", self.drops[0]))
        self.assertEqual(len(self.drops), 1)
        self.assertEqual(self.p1.get_field("score"), 500)

    def test_companion_kill_reported_later_in_the_frame_drops_but_pays_no_bounty(self) -> None:
        death, reward = self.kill(stamp=True)
        self.assertEqual((death["killer_kind"], death["points"]), ("companion", "0"))
        self.assertEqual(len(self.drops), 1)
        self.assertEqual(self.p1.get_field("score"), 500)

    def test_the_owners_own_kill_still_pays_the_bounty(self) -> None:
        death, _ = self.kill()
        self.assertEqual((death["killer_kind"], death["points"]), ("player", "200"))
        self.assertEqual(self.p1.get_field("score"), 700)

    def test_a_companion_killed_volatiles_burst_pays_its_owner_nothing(self) -> None:
        self.dvars.set("bz_companions_enabled", "1")
        near = self.fresh_zombie((450, 0, 0), health=1000)
        death, reward = self.kill(blow=True, volatile=True)
        self.assertEqual(death["killer_kind"], "companion")
        (receiver, args), = self.threads("bz_variants_elite_burst")
        self.gsc.async_driver = lambda r, name, a: None
        self.gsc.call_on(receiver, VARIANTS, "bz_variants_elite_burst", *args)
        # Still dealt by its owner, so the kill is credited and a burst Volatile bursts in turn.
        self.assertEqual([a for _, _, a in near.damage_events], [self.p1])
        self.assertLessEqual(int(near.get_field("health")), 0)
        self.assertEqual(self.events("burst")[-1]["killer_kind"], "companion")
        # The burst was dealt as the Companion's blow: its kills are a debt the owner's next kill award pays off.
        self.assertIs(self.p1.get_field("bz_companion_blow"), False)
        self.assertTrue(self.gsc.call(BZ_HOOKS_MOD, "bz_points_companion_muted", self.p1, "death"))
        self.assertFalse(self.gsc.call(BZ_HOOKS_MOD, "bz_points_companion_muted", self.p1, "death"))
        self.assertEqual(near.get_field("bz_companion_kill_ms"), self.gsc.sim_time_ms)

    def test_a_companion_killed_pack_leader_pays_no_kill_points(self) -> None:
        z, rec = self.spawn_pack_leader()
        z.set_field("health", 0)
        self.p1.set_field("bz_companion_blow", True)
        self.call("bz_variants_on_death", rec, self.p1)
        self.p1.set_field("bz_companion_blow", False)
        self.assertEqual(self.events("death")[-1]["points"], "0")
        self.assertEqual(self.p1.get_field("score"), 500)


if __name__ == "__main__":
    unittest.main()
