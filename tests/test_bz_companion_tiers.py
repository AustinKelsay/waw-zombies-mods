"""Offline contract suite for P3C-T3 (#115): Companion weapon tiers and squad HUD.

Executes the real `mod/maps/_bz_companions.gsc`, `_bz_rules.gsc` and Squad Station
dispatch through the shared runtime:
  1. Tier prices and order (Rifle -> SMG -> LMG -> Wonder), refusals, max tier.
  2. Per-map stock weapons, each listed in the committed stock zone inventory (names only: nothing
     here proves the weapon loads, has a world model or fires in the engine).
  3. Firing a bullet-class weapon at each tier's fire rate (the simulator refuses projectile-class
     weapons, as the engine does), confirmed-hit telemetry, and the Wonder tier's scripted impact
     damage on zombies.
  4. Persistence across rounds and the owner's down.
  5. Squad Station menu rows, station feedback.
  6. Squad and order HUDs: ASCII elements, zero leaks.
"""

from __future__ import annotations

from itertools import product
import json
import re
import unittest

from scripts.waw_harness.menu_rects import parse_menu_source
from tests.gsc_runtime import UNDEFINED, GscArray, GscRuntimeError
from tests.test_bz_companions import (
    ARSENAL,
    BZ_COMPANIONS_MOD,
    BZ_COMPANIONS_PATH,
    MOD_ROOT,
    REPO_ROOT,
    _companions,
    _hire,
    _purchase_status,
    _setup,
    _zombie,
)
from tests.test_bz_hooks_and_build import BZ_HOOKS_MOD
from tests.test_bz_special_weapons import SpecialFakeEntity
from tests.waw_sim.runtime import is_projectile_weapon

BZ_RULES_MOD = "maps\\_bz_rules"
ARSENAL_MENU = MOD_ROOT / "ui" / "bz_station_arsenal.menu"
STOCK_ASSETS = REPO_ROOT / "tests" / "fixtures" / "stock_map_assets.json"

# Worked examples: the Rifle is the hired tier; each later entry is one purchase.
TIER_WEAPONS = {
    "nazi_zombie_prototype": ("m1garand", "thompson", "mg42_bipod", "ray_gun"),
    "nazi_zombie_asylum": ("m1garand", "thompson", "mg42_bipod", "ray_gun"),
    "nazi_zombie_sumpf": ("zombie_m1garand", "zombie_thompson", "zombie_mg42", "ray_gun"),
    "nazi_zombie_factory": ("zombie_m1garand", "zombie_thompson", "zombie_mg42", "ray_gun"),
}
# Weapon each tier passes to MagicBullet(), which launches bullet-class weapons only: the Wonder tier
# holds the Ray Gun and fires the map's LMG.
FIRED_WEAPONS = {m: (*w[:3], w[2]) for m, w in TIER_WEAPONS.items()}
# The Wonder tier's scripted damage on top of each bullet, retuned for the Ray Gun's cadence (#390).
WONDER_IMPACT = 420
WONDER_SPLASH = 240
# The stock ray_gun weapon file's world flash, fire sound, impact and impact sound (#390).
RAY_GUN_FLASH = "weapon/muzzleflashes/fx_raygun_world"
RAY_GUN_IMPACT = "misc/fx_exp_raygun_impact"


def _buy(gsc, player, item: str) -> list[str]:
    before = len(gsc.emitted_events)
    gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", player, ARSENAL, f"buy_companion:{item}")
    return gsc.emitted_events[before:]


def _upgrade(gsc, player, row: int = 1) -> str:
    return _purchase_status(_buy(gsc, player, f"upgrade_{row}"))


def _feedback(gsc, player) -> str:
    return player.client_dvars.get("ui_bz_feedback", "")


def _perfect_aim(comp) -> None:
    """No miss roll and no spread (#396), for contracts about what a hit does."""
    comp.set_field("bz_miss_pct", 0)
    comp.set_field("bz_spread", 0)


def _squad_huds(gsc) -> list:
    return [h for h in gsc.live_hud_elems if h.current_text.startswith("SQUAD")]


class TestCompanionTierRules(unittest.TestCase):
    def test_tier_prices_labels_and_order(self) -> None:
        _, gsc, _ = _setup()
        tiers = [gsc.call(BZ_RULES_MOD, "bz_get_companion_tier", t, "nazi_zombie_factory") for t in range(4)]
        self.assertEqual([t.get_field("label") for t in tiers], ["RIFLE", "SMG", "LMG", "WONDER"])
        self.assertEqual([t.get_field("price") for t in tiers], [0, 3000, 5000, 10000])
        # Only the Wonder tier adds scripted impact damage.
        self.assertEqual([t.get_field("impact_damage") for t in tiers], [0, 0, 0, WONDER_IMPACT])
        self.assertEqual([t.get_field("splash_damage") for t in tiers], [0, 0, 0, WONDER_SPLASH])
        self.assertEqual([t.get_field("splash_radius") for t in tiers], [0, 0, 0, 128])
        for bad in (-1, 4):
            self.assertIs(gsc.call(BZ_RULES_MOD, "bz_get_companion_tier", bad, "nazi_zombie_factory"), UNDEFINED)

    def test_cycle_damage_matches_v096_on_every_stock_map(self) -> None:
        _, gsc, _ = _setup()
        for map_name, far in product(TIER_WEAPONS, (False, True)):
            variants = map_name in ("nazi_zombie_sumpf", "nazi_zombie_factory")
            # Stock weapon damage, without splash or player bonuses, close and at 1100u.
            mg42 = 128 if far else 130
            shot_damage = (131 if variants else 85, 108 if far else 120, mg42, mg42 + 1000)
            old_ms = (600 if variants else 400, 400, 300, 1000)
            rates = []
            for tier, (damage, previous_ms) in enumerate(zip(shot_damage, old_ms)):
                spec = gsc.call(BZ_RULES_MOD, "bz_get_companion_tier", tier, map_name)
                shots = (spec.get_field("burst_min") + spec.get_field("burst_max")) / 2
                # Seven rifle follow-ups plus the reload, or N-1 automatic gaps plus the pause.
                # Symmetric jitter averages out; every fourth LMG gap includes the extra pause.
                cycle_ms = ((shots - 1) * spec.get_field("shot_ms") + spec.get_field("pause_ms")
                            + (shots - spec.get_field("burst_min")) * spec.get_field("pause_per_round_ms")
                            + spec.get_field("long_pause_ms") / 4)
                # The Wonder tier's old 1000 impact is retuned for the Ray Gun's faster cadence (#390).
                new_damage = damage - 1000 + spec.get_field("impact_damage") if tier == 3 else damage
                dps = 1000 * new_damage * shots / cycle_ms
                previous_dps = 1000 * damage / previous_ms
                self.assertLessEqual(abs(dps / previous_dps - 1), 0.10, (map_name, far, tier, dps))
                rates.append(dps)
            self.assertTrue(all(low < high for low, high in zip(rates, rates[1:])), (map_name, far, rates))

    def test_wonder_tier_names_the_stock_ray_gun_sounds_and_fx(self) -> None:
        stock = json.loads(STOCK_ASSETS.read_text(encoding="utf-8"))["maps"]
        _, gsc, _ = _setup()
        fields = ("fire_sound", "flash_fx", "impact_fx", "impact_sound", "reload_sound")
        for map_name in TIER_WEAPONS:
            with self.subTest(map=map_name):
                tiers = [gsc.call(BZ_RULES_MOD, "bz_get_companion_tier", t, map_name) for t in range(4)]
                for spec in tiers[:3]:
                    self.assertEqual([spec.get_field(f) for f in fields], [UNDEFINED] * len(fields))
                self.assertEqual(
                    [tiers[3].get_field(f) for f in fields],
                    ["weap_rgun_fire", RAY_GUN_FLASH, RAY_GUN_IMPACT, "weap_rgun_exp", "gr_raygun_reload"],
                )
                # Both effects come with the map's own ray_gun: no FX slot is added (#390).
                self.assertLessEqual({RAY_GUN_FLASH, RAY_GUN_IMPACT}, set(stock[map_name]["fx"]))

    def test_wonder_fx_are_loaded_once_at_pre_init(self) -> None:
        # Other modules load their own effects at pre_init; the Companion gate adds exactly these two.
        _, gsc, _ = _setup()
        _, off, _ = _setup(companions_enabled="0")
        added = list(gsc.load_fx_calls)
        for path in off.load_fx_calls:
            added.remove(path)
        self.assertEqual(sorted(added), sorted([RAY_GUN_FLASH, RAY_GUN_IMPACT]))
        fx = gsc.level.get_field("bz_companion_fx")
        self.assertEqual((fx[RAY_GUN_FLASH], fx[RAY_GUN_IMPACT]), (f"fx:{RAY_GUN_FLASH}", f"fx:{RAY_GUN_IMPACT}"))
        self.assertIs(off.level.get_field("bz_companion_fx"), UNDEFINED)

    def test_per_map_weapons_are_listed_in_the_stock_zone_inventory(self) -> None:
        stock = json.loads(STOCK_ASSETS.read_text(encoding="utf-8"))["maps"]
        _, gsc, _ = _setup()
        for map_name, expected in TIER_WEAPONS.items():
            with self.subTest(map=map_name):
                got = tuple(
                    gsc.call(BZ_RULES_MOD, "bz_get_companion_tier", t, map_name).get_field("weapon") for t in range(4)
                )
                self.assertEqual(got, expected)
                self.assertEqual(set(got) - set(stock[map_name]["weapon"]), set())
                self.assertEqual(len(set(got)), 4)

    def test_every_fired_weapon_is_a_bullet_weapon_listed_for_its_map(self) -> None:
        stock = json.loads(STOCK_ASSETS.read_text(encoding="utf-8"))["maps"]
        _, gsc, _ = _setup()
        for map_name, expected in FIRED_WEAPONS.items():
            with self.subTest(map=map_name):
                got = tuple(
                    gsc.call(BZ_RULES_MOD, "bz_get_companion_tier", t, map_name).get_field("fire_weapon") for t in range(4)
                )
                self.assertEqual(got, expected)
                self.assertEqual(set(got) - set(stock[map_name]["weapon"]), set())
                self.assertFalse(any(is_projectile_weapon(w) for w in got))

    def test_unknown_map_falls_back_to_weapons_listed_for_every_stock_map(self) -> None:
        stock = json.loads(STOCK_ASSETS.read_text(encoding="utf-8"))["maps"]
        common = set.intersection(*(set(m["weapon"]) for m in stock.values()))
        _, gsc, _ = _setup()
        for t in range(4):
            tier = gsc.call(BZ_RULES_MOD, "bz_get_companion_tier", t, "custom")
            self.assertIn(tier.get_field("weapon"), common)
            self.assertIn(tier.get_field("fire_weapon"), common)


class TestCompanionUpgradePurchases(unittest.TestCase):
    def test_buys_every_tier_in_order_then_refuses_past_max(self) -> None:
        for map_name, weapons in TIER_WEAPONS.items():
            with self.subTest(map=map_name):
                _, gsc, (player,) = _setup(map_name)
                _hire(gsc, player)
                (comp,) = _companions(gsc)
                self.assertEqual(comp.get_field("bz_weapon"), weapons[0])
                self.assertEqual(player.get_field("score"), 45000)
                for tier, score in ((1, 42000), (2, 37000), (3, 27000)):
                    comp.contents, comp.not_solid = 1, False
                    self.assertEqual(_upgrade(gsc, player), "ok")
                    self.assertEqual(player.get_field("score"), score)
                    self.assertEqual(comp.get_field("bz_tier"), tier)
                    self.assertEqual(comp.get_field("bz_weapon"), weapons[tier])
                    # The right hand holds exactly the current weapon; contents stay cleared after Attach.
                    held = [m for m, tag in comp.attachments if tag == "tag_weapon_right"]
                    self.assertEqual(held, [f"weapon_{weapons[tier]}"])
                    self.assertEqual((comp.contents, comp.not_solid), (0, True))
                    self.assertGreater(comp.method_log[::-1].index("attach"), comp.method_log[::-1].index("setcontents"))
                self.assertEqual(_upgrade(gsc, player), "max_tier")
                self.assertEqual(player.get_field("score"), 27000)  # 23000 for a maxed Companion
                self.assertEqual(comp.get_field("bz_tier"), 3)
                self.assertIn("max tier", _feedback(gsc, player))

    def test_upgrade_emits_telemetry_and_reports_feedback(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        events = _buy(gsc, player, "upgrade_1")
        (ev,) = [e for e in events if e.startswith("BZ_EVENT|COMPANION_UPGRADE|")]
        for part in ("id=1", "tier=SMG", "weapon=zombie_thompson", "cost=3000"):
            self.assertIn(part, ev)
        self.assertEqual(_feedback(gsc, player), "Nikolai upgraded to SMG (-3000 pts)")

    def test_insufficient_points_refused_one_point_short_of_each_price(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        for tier, price in ((1, 3000), (2, 5000), (3, 10000)):
            player.set_field("score", price - 1)
            self.assertEqual(_upgrade(gsc, player), "insufficient_points")
            self.assertEqual(player.get_field("score"), price - 1)
            self.assertEqual(comp.get_field("bz_tier"), tier - 1)
            self.assertEqual(_feedback(gsc, player), "1 point short. The HUD rounds up.")
            player.set_field("score", price)
            self.assertEqual(_upgrade(gsc, player), "ok")
            self.assertEqual(player.get_field("score"), 0)

    def test_no_item_can_skip_a_tier(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        for item in ("upgrade", "upgrade_0", "upgrade_4", "upgrade_wonder", "wonder", "upgrade_1_3", "upgrade_01"):
            with self.subTest(item=item):
                self.assertEqual(_purchase_status(_buy(gsc, player, item)), "invalid_item")
        self.assertEqual(comp.get_field("bz_tier"), 0)
        self.assertEqual(player.get_field("score"), 45000)

    def test_upgrades_are_per_companion(self) -> None:
        _, gsc, (player,) = _setup()
        for _ in range(2):
            _hire(gsc, player)
        self.assertEqual(_upgrade(gsc, player, 2), "ok")
        self.assertEqual(_upgrade(gsc, player, 2), "ok")
        self.assertEqual([c.get_field("bz_tier") for c in _companions(gsc)], [0, 2])

    def test_empty_row_is_refused_without_charging(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        self.assertEqual(_upgrade(gsc, player, 2), "no_companion")
        self.assertEqual(player.get_field("score"), 45000)
        self.assertIn("No Companion", _feedback(gsc, player))

    def test_players_only_upgrade_their_own_companions(self) -> None:
        _, gsc, (p1, p2) = _setup(player_count=2)
        _hire(gsc, p1)
        self.assertEqual(_upgrade(gsc, p2), "no_companion")
        _hire(gsc, p2)
        self.assertEqual(_upgrade(gsc, p2), "ok")
        self.assertEqual([c.get_field("bz_tier") for c in _companions(gsc)], [0, 1])
        self.assertEqual(p1.get_field("score"), 45000)

    def test_closed_gate_refuses_upgrades(self) -> None:
        _, gsc, (player,) = _setup(companions_enabled="0")
        self.assertEqual(_upgrade(gsc, player), "gate_disabled")
        self.assertEqual(player.get_field("score"), 50000)
        self.assertEqual(_squad_huds(gsc), [])


class TestCompanionTierCombat(unittest.TestCase):
    def _armed(self, tier: int, map_name: str = "nazi_zombie_factory", player_count: int = 1, perfect_aim: bool = True):
        _, gsc, players = _setup(map_name, player_count=player_count)
        _hire(gsc, players[0])
        (comp,) = _companions(gsc)
        for _ in range(tier):
            self.assertEqual(_upgrade(gsc, players[0]), "ok")
        comp.set_pos(0.0, 0.0, 0.0)
        for p in players:
            p.set_pos(-2000.0, 0.0, 0.0)
        if perfect_aim:
            _perfect_aim(comp)
        return gsc, players, comp

    def _tick(self, gsc, comp, now: int):
        gsc.sim_time_ms = now
        return gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, now)

    def _fire(self, gsc, comp, *times: int) -> list[str]:
        # For hit/impact contracts at explicit times, give a new target time to be acquired.
        if comp.get_field("bz_target") is UNDEFINED:
            self._tick(gsc, comp, times[0] - 300)
        for now in times:
            self._tick(gsc, comp, now)
        return [b["weapon"] for b in getattr(gsc, "magic_bullets", [])]

    def _fire_rounds(self, gsc, comp, count: int, start: int) -> None:
        self._fire(gsc, comp, start)
        for _ in range(count - 1):
            self._tick(gsc, comp, comp.get_field("bz_next_fire_ms"))

    def _bullets_hit(self, gsc, damage: int = 130) -> None:
        """Engine bullet: hurts the live AI whose aim column the shot ends in, at once."""

        def hit(shot):
            for z in gsc.ai_enemies:
                x, y, _ = z.get_pos()
                if (x, y) == (float(shot["end"][0]), float(shot["end"][1])):
                    z.set_field("health", int(z.get_field("health")) - damage)

        gsc.magic_bullet_fn = hit

    def _events(self, gsc, kind: str) -> list[dict[str, str]]:
        rows = [e.split("|", 2)[2] for e in gsc.emitted_events if f"|{kind}|" in e]
        return [dict(kv.split("=", 1) for kv in row.split(";")) for row in rows]

    def test_fire_profiles_execute_clips_bursts_and_variable_pauses_on_every_map(self) -> None:
        for map_name, weapons in FIRED_WEAPONS.items():
            rifle = 500 if weapons[0] == "zombie_m1garand" else 300
            reload = 1300 if rifle == 500 else 1100
            for tier in range(4):
                with self.subTest(map=map_name, tier=tier):
                    gsc, (player,), comp = self._armed(tier, map_name)
                    gsc.ai_enemies.append(_zombie("Z", 600.0, 0.0, health=100000))
                    self._tick(gsc, comp, 700)
                    gaps = []
                    cycles = []
                    pauses = []
                    rounds = 0
                    now = 1000
                    for _ in range(80):
                        self.assertIsNot(self._tick(gsc, comp, now), UNDEFINED)
                        due = comp.get_field("bz_next_fire_ms")
                        self.assertEqual(due % 50, 0)
                        rounds += 1
                        gaps.append(due - now)
                        if comp.get_field("bz_burst_left") == 0:
                            cycles.append(rounds)
                            pauses.append(due - now)
                            rounds = 0
                        self.assertIs(self._tick(gsc, comp, due - 1), UNDEFINED)
                        now = due
                    self.assertEqual({b["weapon"] for b in gsc.magic_bullets}, {weapons[tier]})
                    self.assertTrue(all(b["owner"] is player for b in gsc.magic_bullets))
                    self.assertEqual(comp.get_field("bz_weapon"), TIER_WEAPONS[map_name][tier])
                    self.assertGreater(len(set(gaps)), 1)
                    if tier == 0:
                        self.assertEqual(set(cycles), {8})
                        self.assertEqual(sum(g >= reload - 100 for g in gaps), 10)
                        self.assertTrue(all(rifle - 100 <= g <= rifle + 100 or reload - 100 <= g <= reload + 100 for g in gaps))
                    elif tier == 1:
                        self.assertTrue(all(3 <= n <= 6 for n in cycles))
                        self.assertTrue(all(abs(gap - (300 * length + 100)) <= 200
                                            for gap, length in zip(pauses, cycles)))
                        self.assertEqual(gaps.count(100) + len(pauses), len(gaps))
                    elif tier == 2:
                        self.assertTrue(all(7 <= n <= 11 for n in cycles))
                        self.assertEqual(gaps.count(50) + len(pauses), len(gaps))
                        extras = [gap - (250 * length - 150) for gap, length in zip(pauses, cycles)]
                        self.assertTrue(all(abs(delta) <= 200 or abs(delta - 800) <= 200 for delta in extras))
                        rests = [i for i, delta in enumerate(extras) if delta >= 600]
                        self.assertTrue(rests and rests[0] < 4)
                        self.assertTrue(all(b - a == 4 for a, b in zip(rests, rests[1:])))
                    else:
                        # The Ray Gun: a 20-round clip at its .33s fire time (.35s on the 50ms frame), then a 3s reload.
                        self.assertEqual(set(cycles), {20})
                        self.assertEqual(gaps.count(350) + len(pauses), len(gaps))
                        self.assertTrue(all(2900 <= g <= 3100 for g in pauses))

    def test_sustained_damage_against_durable_and_one_shot_lanes(self) -> None:
        # One map per stock weapon family. Damage amounts and v0.9.6 intervals are
        # independent of the profiles, and Wonder damage includes its delayed impact.
        for map_name, rifle_damage, rifle_interval in (
            ("nazi_zombie_prototype", 85, 0.4), ("nazi_zombie_factory", 131, 0.6),
        ):
            # The Wonder tier keeps about its old 1130/s at the Ray Gun's cadence (#390).
            rates = (rifle_damage / rifle_interval, 300, 130 / 0.3, 1130)
            for tier, one_shot in product(range(4), (False, True)):
                with self.subTest(map=map_name, tier=tier, one_shot=one_shot):
                    gsc, _, comp = self._armed(tier, map_name)
                    bullet_damage = (rifle_damage, 120, 130, 130)[tier]
                    self._bullets_hit(gsc, bullet_damage)
                    health = bullet_damage + (WONDER_IMPACT if tier == 3 else 0) if one_shot else 100000
                    # Both enemies stay visible. The 140u gap isolates direct Wonder damage.
                    positions = ((115, -70), (115, 70)) if one_shot else ((115, 0),)
                    gsc.ai_enemies.extend(_zombie("Target", *pos, health=health) for pos in positions)
                    dealt, kills = 0, 0
                    duration = 60_000
                    for now in range(0, duration, 50):
                        before = [int(z.get_field("health")) for z in gsc.ai_enemies]
                        self._tick(gsc, comp, now)
                        for i, z in enumerate(gsc.ai_enemies):
                            remaining = max(0, int(z.get_field("health")))
                            dealt += before[i] - remaining
                            if remaining == 0:
                                kills += 1
                                gsc.ai_enemies[i] = _zombie("Replacement", *positions[i], health=health)
                    self.assertLessEqual(abs(dealt / (duration / 1000) / rates[tier] - 1), 0.10)
                    if one_shot:
                        self.assertGreater(kills, 40)

    def test_fire_event_names_the_weapon_called_and_the_weapon_held(self) -> None:
        gsc, (player,), comp = self._armed(0)
        gsc.ai_enemies.append(_zombie("Z", 600.0, 0.0, health=100000))
        for tier in range(4):
            if tier:
                _upgrade(gsc, player)
            # Two shots per tier, one line per tier: WONDER calls the LMG's weapon but is still logged.
            self._fire(gsc, comp, 10000 * (tier + 1), 10000 * (tier + 1) + 1000)
        fires = self._events(gsc, "COMPANION_FIRE")
        self.assertEqual([f["weapon"] for f in fires], ["zombie_m1garand", "zombie_thompson", "zombie_mg42", "zombie_mg42"])
        self.assertEqual([f["held"] for f in fires], ["zombie_m1garand", "zombie_thompson", "zombie_mg42", "ray_gun"])

    def test_refused_weapon_call_logs_no_fire_and_counts_no_shot(self) -> None:
        # What the old Wonder tier did: the engine refuses a projectile-class weapon.
        gsc, _, comp = self._armed(3)
        comp.set_field("bz_fire_weapon", "ray_gun")
        gsc.ai_enemies.append(_zombie("Z", 600.0, 0.0))
        with self.assertRaisesRegex(GscRuntimeError, "Unhandled projectile weapClass"):
            self._fire(gsc, comp, 1000)
        self.assertEqual(self._events(gsc, "COMPANION_FIRE"), [])
        self.assertEqual(comp.get_field("bz_shots"), 0)

    def test_confirmed_hit_is_logged_once_per_tier_with_its_damage(self) -> None:
        for tier in range(4):
            with self.subTest(tier=tier):
                gsc, (player,), comp = self._armed(tier)
                self._bullets_hit(gsc, 130)
                z = _zombie("Z", 600.0, 0.0, health=100000)
                gsc.ai_enemies.append(z)
                self._fire_rounds(gsc, comp, 2, 1000)
                bullet = [h for h in self._events(gsc, "COMPANION_HIT") if h["src"] == "bullet"]
                self.assertEqual(len(bullet), 1)
                self.assertEqual((bullet[0]["held"], bullet[0]["dmg"], bullet[0]["killed"]), (TIER_WEAPONS["nazi_zombie_factory"][tier], "130", "0"))
                self.assertEqual(bullet[0]["weapon"], FIRED_WEAPONS["nazi_zombie_factory"][tier])
                self.assertEqual(comp.get_field("bz_bullet_hits"), 2)

    def _block_line(self, gsc, blockers, axis: int = 0, see_through_world: bool = False) -> list:
        """Puts (near, far, entity) slabs across `axis`, with the engine's trace rules as measured live.

        BulletTracePassed() stops at any of them, SightTracePassed() at world slabs. BulletTrace() ignores one entity, stops where it starts inside
        another, and leaves a world slab (entity UNDEFINED) it starts inside unhindered.
        Returns (start, end, ignored entity) of every BulletTrace() made.
        """
        calls = []

        def first_hit(start, end, ignore, inside_world: bool, slabs=tuple(blockers)):
            a, b = float(start[axis]), float(end[axis])
            hits = []
            for near, far, ent in slabs:
                if ent is not UNDEFINED and ent is ignore:
                    continue
                if near <= a <= far:
                    if ent is not UNDEFINED or inside_world:
                        hits.append((0.0, ent))
                    continue
                face = near if b > a else far
                if a != b and 0 < (face - a) / (b - a) <= 1:
                    hits.append(((face - a) / (b - a), ent))
            return min(hits, key=lambda hit: hit[0]) if hits else None

        def trace(start, end, hit_chars, ignore):
            self.assertFalse(hit_chars)  # else the target's own body would stop the line
            calls.append((float(start[axis]), float(end[axis]), ignore))
            hit = first_hit(start, end, ignore, False)
            if hit is None:
                return {"fraction": 1.0, "position": end}
            at = GscArray([float(start[i]) + hit[0] * (float(end[i]) - float(start[i])) for i in range(3)])
            return {"fraction": min(hit[0], 0.999), "position": at, "entity": hit[1]}

        world = tuple(slab for slab in blockers if slab[2] is UNDEFINED)
        gsc.trace_passed_fn = lambda start, end: first_hit(start, end, None, True) is None
        gsc.sight_passed_fn = lambda start, end: see_through_world or first_hit(start, end, None, True, world) is None
        gsc.trace_handler = trace
        return calls

    def _power_up(self) -> SpecialFakeEntity:
        power_up = SpecialFakeEntity(name="power_up", ent_num=900, is_player=False)
        power_up.set_field("powerup_name", "nuke")
        return power_up

    def _corpse(self) -> SpecialFakeEntity:
        corpse = _zombie("Corpse", 500.0, 0.0, health=0)
        corpse.set_field("classname", "actor_zombie")
        return corpse

    def _shots_at_600(self, blockers, blocked_calls: list | None = None, see_through_world: bool = False) -> int:
        gsc, _, comp = self._armed(0)
        gsc.ai_enemies.append(_zombie("Z", 600.0, 0.0))
        calls = self._block_line(gsc, blockers, see_through_world=see_through_world)
        if blocked_calls is not None:
            blocked_calls.append((comp, calls))
        if blocked_calls is not None:
            return int(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_find_target", comp) is not UNDEFINED)
        return len(self._fire(gsc, comp, 1000))

    def test_power_ups_and_corpses_do_not_hide_a_zombie_behind_them(self) -> None:
        # Live: a Nuke at the target's chest makes BulletTracePassed() fail though BulletTrace() reaches it, and
        # a killed zombie stops the trace for about 1.5 s. Bullets pass both.
        rows = {
            "nuke on the target": ((590, 610, self._power_up()),),
            "corpse": ((400, 430, self._corpse()),),
            "corpse on the target": ((580, 610, self._corpse()),),
            "corpse and nuke": ((400, 430, self._corpse()), (500, 520, self._power_up())),
            "three corpses": tuple((x, x + 30, self._corpse()) for x in (300, 400, 500)),
            # Live, overlapping bodies stopped the trace in turn at one spot for as long as they lay there.
            "two overlapping corpses": ((400, 430, self._corpse()), (402, 432, self._corpse())),
            "three overlapping corpses": tuple((x, x + 30, self._corpse()) for x in (400, 410, 420)),
        }
        # 8u past this corpse is inside the living zombie behind the target, which is not on the line.
        behind = _zombie("Behind", 620.0, 0.0, health=100)
        behind.set_field("classname", "actor_zombie")
        rows["corpse at the target, a zombie behind it"] = ((598, 604, self._corpse()), (605, 640, behind))
        for name, blockers in rows.items():
            with self.subTest(name):
                self.assertEqual(self._shots_at_600(blockers), 1)

    def test_walls_and_living_things_still_hide_a_zombie(self) -> None:
        alive = _zombie("Alive", 500.0, 0.0, health=100)
        alive.set_field("classname", "actor_zombie")
        kiosk = SpecialFakeEntity(name="kiosk", ent_num=901, is_player=False)
        kiosk.set_field("health", 0)
        kiosk.set_field("classname", "script_model")
        rows = {
            "wall": ((400, 410, UNDEFINED),),
            "living zombie": ((400, 430, alive),),
            "kiosk": ((400, 430, kiosk),),
            "nuke before a wall": ((300, 320, self._power_up()), (400, 410, UNDEFINED)),
            "corpse before a living zombie": ((300, 330, self._corpse()), (400, 430, alive)),
            # Stepping 8u past the corpse jumps this wall; only the way back meets it.
            "corpse against a thin wall": ((300, 330, self._corpse()), (302, 304, UNDEFINED)),
        }
        for name, blockers in rows.items():
            # A few surfaces (metal stairs, live) do not stop sight: the walk alone must refuse these.
            for see_through_world in (False, True):
                with self.subTest(name, see_through_world=see_through_world):
                    self.assertEqual(self._shots_at_600(blockers, see_through_world=see_through_world), 0)

    def test_corpses_on_both_sides_of_a_board_do_not_open_it(self) -> None:
        # The 8u steps jump the board from both ends; sight does not.
        board = (301, 303, UNDEFINED)
        rows = {
            "one on each side": ((296, 300, self._corpse()), board, (304, 308, self._corpse())),
            "one through it": ((298, 306, self._corpse()), board),
            "two poking through it": ((297, 325, self._corpse()), (297, 325, self._corpse()), board),
            "target in a wall, corpse at its face": ((597, 620, UNDEFINED), (595, 599, self._corpse())),
            "muzzle in a wall, corpse through its face": ((-10, 3, UNDEFINED), (-10, 6, self._corpse())),
        }
        for name, blockers in rows.items():
            with self.subTest(name):
                self.assertEqual(self._shots_at_600(blockers), 0)

    def test_nothing_is_seen_from_inside_a_wall_or_into_one(self) -> None:
        # Live: BulletTrace() leaves a wall it starts in with fraction 1, so a Companion in one shot through it.
        # A few of the walls it was measured in let sight out too.
        far_corpse = (560, 575, self._corpse())
        for name, blockers in (
            ("muzzle inside", ((-10, 10, UNDEFINED),)),
            ("target inside", ((590, 610, UNDEFINED),)),
            ("target inside, corpse well before it", ((590, 610, UNDEFINED), far_corpse)),
        ):
            for see_through_world in (False, True):
                with self.subTest(name, see_through_world=see_through_world):
                    self.assertEqual(self._shots_at_600(blockers, see_through_world=see_through_world), 0)

    def test_each_step_starts_past_what_stopped_it_and_ignores_that(self) -> None:
        corpses = [self._corpse() for _ in range(2)]
        seen: list = []
        self.assertEqual(self._shots_at_600(((200, 230, corpses[0]), (400, 430, corpses[1])), seen), 1)
        ((comp, calls),) = seen
        self.assertEqual([c[2] for c in calls], [comp, *corpses, comp, *reversed(corpses)])
        for (start, end, _), expected in zip(calls, (0, 208, 408, 600, 422, 222)):
            self.assertAlmostEqual(start, expected, delta=0.1)

    def test_steps_follow_the_line_not_one_axis(self) -> None:
        gsc, _, comp = self._armed(0)
        gsc.ai_enemies.append(_zombie("Z", 300.0, 400.0))
        starts = []
        corpse = self._corpse()
        gsc.trace_passed_fn = lambda start, end: False

        def trace(start, end, _hit_chars, ignore):
            starts.append([float(start[i]) for i in range(3)])
            if ignore is corpse:
                return {"fraction": 1.0, "position": end}
            return {"fraction": 0.5, "position": GscArray([150.0, 200.0, 48.0]), "entity": corpse}

        gsc.trace_handler = trace
        self.assertEqual(len(self._fire(gsc, comp, 1000)), 1)
        length = (300.0**2 + 400.0**2 + 8.0**2) ** 0.5  # muzzle 52u up to chest 44u
        for got, want in zip(starts[1], (150.0 + 8 * 300 / length, 200.0 + 8 * 400 / length, 48.0 - 8 * 8 / length)):
            self.assertAlmostEqual(got, want, delta=0.01)

    def test_a_long_row_of_corpses_ends_the_search(self) -> None:
        seen: list = []
        self.assertEqual(self._shots_at_600(tuple((x, x + 30, self._corpse()) for x in range(100, 580, 40)), seen), 0)
        self.assertEqual(len(seen[0][1]), 8)

    def test_splash_reaches_a_zombie_past_a_corpse_and_not_past_a_wall(self) -> None:
        for name, blocker, damage in (("corpse", self._corpse(), [WONDER_SPLASH]), ("wall", UNDEFINED, [])):
            with self.subTest(name):
                near = _zombie("Near", 600.0, 100.0, health=100000)
                gsc, _, comp = self._wonder(_zombie("Z", 600.0, 0.0, health=100000), near)
                self._fire(gsc, comp, 1000)
                self._block_line(gsc, ((40, 60, blocker),), axis=1)
                self._fire(gsc, comp, 1100)
                self.assertEqual(self._damage(near), damage)

    def test_splash_does_not_leave_a_wall_it_starts_in(self) -> None:
        near = _zombie("Near", 600.0, 100.0, health=100000)
        gsc, _, comp = self._wonder(_zombie("Z", 600.0, 0.0, health=100000), near)
        self._fire(gsc, comp, 1000)
        self._block_line(gsc, ((-5, 5, UNDEFINED),), axis=1)
        self._fire(gsc, comp, 1100)
        self.assertEqual(self._damage(near), [])

    def test_hit_that_kills_reports_the_health_it_took(self) -> None:
        gsc, _, comp = self._armed(0)
        self._bullets_hit(gsc, 130)
        gsc.ai_enemies.append(_zombie("Z", 600.0, 0.0, health=50))
        self._fire(gsc, comp, 1000)
        (hit,) = self._events(gsc, "COMPANION_HIT")
        self.assertEqual((hit["dmg"], hit["killed"]), ("50", "1"))

    def test_shots_that_hurt_nothing_are_reported_not_claimed(self) -> None:
        gsc, _, comp = self._armed(0)
        gsc.ai_enemies.append(_zombie("Z", 600.0, 0.0))
        self._fire_rounds(gsc, comp, 9, 1000)
        self.assertEqual(self._events(gsc, "COMPANION_NO_HIT"), [])
        self._fire_rounds(gsc, comp, 21, 10000)
        self.assertEqual(self._events(gsc, "COMPANION_HIT"), [])
        self.assertEqual(comp.get_field("bz_bullet_hits"), 0)
        # 30 misses in a row: one line for the whole streak.
        self.assertEqual([(m["weapon"], m["held"], m["shots"]) for m in self._events(gsc, "COMPANION_NO_HIT")], [("zombie_m1garand", "zombie_m1garand", "10")])
        # A hit ends the streak; the next ten misses are a new one.
        self._bullets_hit(gsc, 1)
        self._fire(gsc, comp, 40000)
        gsc.magic_bullet_fn = None
        self._fire_rounds(gsc, comp, 10, 50000)
        self.assertEqual(len(self._events(gsc, "COMPANION_NO_HIT")), 2)

    def test_each_tier_starts_its_own_miss_streak(self) -> None:
        gsc, (player,), comp = self._armed(0)
        gsc.ai_enemies.append(_zombie("Z", 600.0, 0.0))
        self._fire_rounds(gsc, comp, 9, 1000)
        _upgrade(gsc, player)
        self._fire_rounds(gsc, comp, 9, 10000)
        self.assertEqual(self._events(gsc, "COMPANION_NO_HIT"), [])

    def test_crawlers_are_aimed_at_low(self) -> None:
        for crawler, z in ((False, 44), (True, 20)):
            with self.subTest(crawler=crawler):
                gsc, _, comp = self._armed(0)
                target = _zombie("Z", 300.0, 0.0)
                target.set_field("has_legs", not crawler)
                gsc.ai_enemies.append(target)
                self._fire(gsc, comp, 1000)
                end = gsc.magic_bullets[0]["end"]
                self.assertEqual([float(end[i]) for i in range(2)], [300.0, 0.0])
                self.assertLessEqual(abs(float(end[2]) - z), 2)

    def test_hellhounds_still_spawning_are_not_targeted(self) -> None:
        for field in ("ignoreall", "magic_bullet_shield", "bz_spawning_dog"):
            with self.subTest(field=field):
                gsc, _, comp = self._armed(0)
                dog = _zombie("Dog", 300.0, 0.0)
                dog.set_field("animname", "zombie_dog")
                dog.set_field("isdog", True)
                dog.set_field(field, True)
                gsc.ai_enemies.append(dog)
                self.assertEqual(self._fire(gsc, comp, 1000), [])
                far = _zombie("Far", 700.0, 0.0)
                gsc.ai_enemies.append(far)
                self._fire(gsc, comp, 2000)
                self.assertEqual(float(gsc.magic_bullets[0]["end"][0]), 700.0)
                dog.set_field(field, False)
                self._fire(gsc, comp, 4000, 4300)
                self.assertEqual(float(gsc.magic_bullets[1]["end"][0]), 300.0)

    # ----- Wonder impact -----

    def _wonder(self, *zombies, player_count: int = 1, map_name: str = "nazi_zombie_factory"):
        gsc, players, comp = self._armed(3, map_name, player_count)
        gsc.ai_enemies.extend(zombies)
        return gsc, players, comp

    def _damage(self, zombie) -> list[int]:
        return [d["damage"] for d in zombie.damage_events]

    def test_wonder_impact_lands_one_tick_after_the_bullet_on_every_map(self) -> None:
        for map_name in TIER_WEAPONS:
            with self.subTest(map=map_name):
                z = _zombie("Z", 600.0, 0.0, health=100000)
                gsc, (player,), comp = self._wonder(z, map_name=map_name)
                self._fire(gsc, comp, 1000)
                self.assertEqual(self._damage(z), [])
                self._fire(gsc, comp, 1100)
                self.assertEqual(self._damage(z), [WONDER_IMPACT])
                self.assertIs(z.damage_events[0]["attacker"], player)
                # One impact per shot.
                self._fire(gsc, comp, 1200, 1300)
                self.assertEqual(self._damage(z), [WONDER_IMPACT])
                due = comp.get_field("bz_next_fire_ms")
                self._fire(gsc, comp, due, due + 100)
                self.assertEqual(self._damage(z), [WONDER_IMPACT, WONDER_IMPACT])

    def test_wonder_beats_the_lmg_more_than_twice_over(self) -> None:
        dealt = {}
        for tier in (2, 3):
            z = _zombie("Z", 600.0, 0.0, health=1000000)
            gsc, _, comp = self._armed(tier)
            gsc.ai_enemies.append(z)
            self._bullets_hit(gsc, 140)  # live mg42 bullet, p3 rig run
            self._tick(gsc, comp, 700)
            self._fire(gsc, comp, *range(1000, 13000, 50))
            dealt[tier] = 1000000 - int(z.get_field("health"))
        self.assertGreater(dealt[3], 2 * dealt[2])

    def test_wonder_impact_is_logged_as_confirmed_damage(self) -> None:
        z = _zombie("Z", 600.0, 0.0, health=100000)
        gsc, _, comp = self._wonder(z)
        self._fire(gsc, comp, 1000, 1100, 2000, 2100)
        (hit,) = [h for h in self._events(gsc, "COMPANION_HIT") if h["src"] == "impact"]
        self.assertEqual((hit["held"], hit["dmg"], hit["zombies"], hit["killed"]), ("ray_gun", str(WONDER_IMPACT), "1", "0"))

    def test_one_companion_logs_a_hit_per_tier_and_source(self) -> None:
        z = _zombie("Z", 600.0, 0.0, health=100000)
        gsc, (player,), comp = self._armed(0)
        self._bullets_hit(gsc, 130)
        gsc.ai_enemies.append(z)
        for tier in range(4):
            if tier:
                _upgrade(gsc, player)
                _perfect_aim(comp)
            self._fire(gsc, comp, 10000 * (tier + 1), 10000 * (tier + 1) + 100)
        self.assertEqual(
            [(h["held"], h["src"]) for h in self._events(gsc, "COMPANION_HIT")],
            [("zombie_m1garand", "bullet"), ("zombie_thompson", "bullet"), ("zombie_mg42", "bullet"), ("ray_gun", "bullet"), ("ray_gun", "impact")],
        )

    def test_impact_kills_are_counted_with_the_health_they_took(self) -> None:
        gsc, _, comp = self._wonder(_zombie("Z", 600.0, 0.0, health=300), _zombie("Near", 600.0, 50.0, health=200), _zombie("Tough", 600.0, 60.0, health=9000))
        self._fire(gsc, comp, 1000, 1100)
        (hit,) = self._events(gsc, "COMPANION_HIT")
        # 300 + 200 to kill the first two, then one splash on the tough one.
        self.assertEqual((hit["dmg"], hit["zombies"], hit["killed"]), (str(300 + 200 + WONDER_SPLASH), "3", "2"))

    def test_impact_waits_for_a_later_tick(self) -> None:
        z = _zombie("Z", 600.0, 0.0, health=100000)
        gsc, _, comp = self._wonder(z)
        self._fire(gsc, comp, 1000, 1000)
        self.assertEqual(self._damage(z), [])

    def test_impact_the_engine_ignores_is_not_logged(self) -> None:
        z = _zombie("Z", 600.0, 0.0, health=100000)
        gsc, _, comp = self._wonder(z)
        real = gsc._exec_method
        calls = []

        def ignore(receiver, method, args, line):
            if method == "dodamage" and receiver is z:
                calls.append(args)
                return UNDEFINED
            return real(receiver, method, args, line)

        gsc._exec_method = ignore
        self._fire(gsc, comp, 1000, 1100)
        self.assertEqual(self._events(gsc, "COMPANION_HIT"), [])
        # The owner's held weapon can scale the plain call to zero: the stock bypass is tried once.
        self.assertEqual([len(c) for c in calls], [3, 5])
        self.assertEqual((calls[1][0], calls[1][4]), (WONDER_IMPACT, "riflebullet"))

    def test_bypass_is_not_used_when_the_plain_call_worked(self) -> None:
        z = _zombie("Z", 600.0, 0.0, health=100000)
        gsc, _, comp = self._wonder(z)
        self._fire(gsc, comp, 1000, 1100)
        self.assertEqual(self._damage(z), [WONDER_IMPACT])

    def test_impact_marks_its_damage_as_scripted_so_owner_bonuses_do_not_stack(self) -> None:
        z = _zombie("Z", 600.0, 0.0, health=100000)
        gsc, _, comp = self._wonder(z)
        self._fire(gsc, comp, 1000)
        self.assertIs(z.get_field("bz_in_damage_dispatch"), UNDEFINED)
        self._fire(gsc, comp, 1100)
        self.assertTrue(z.get_field("bz_in_damage_dispatch"))
        self.assertEqual(z.get_field("bz_damage_dispatch_time"), 1100)

    def test_splash_hurts_only_visible_living_zombies_in_reach(self) -> None:
        target = _zombie("Target", 600.0, 0.0, health=100000)
        near = _zombie("Near", 600.0, 127.0, health=100000)
        far = _zombie("Far", 600.0, 129.0, health=100000)
        walled = _zombie("Walled", 700.0, 0.0, health=100000)
        corpse = _zombie("Corpse", 600.0, -50.0, health=0)
        dog = _zombie("Dog", 600.0, -60.0, health=100000)
        dog.set_field("animname", "zombie_dog")
        dog.set_field("isdog", True)
        dog.set_field("ignoreall", True)
        gsc, (player,), comp = self._wonder(target, near, far, walled, corpse, dog)
        gsc.trace_passed_fn = lambda start, end: float(end[0]) != 700.0
        self._fire(gsc, comp, 1000, 1100)
        self.assertEqual([self._damage(z) for z in (target, near, far, walled, corpse, dog)], [[WONDER_IMPACT], [WONDER_SPLASH], [], [], [], []])
        self.assertIs(near.damage_events[0]["attacker"], player)
        (hit,) = self._events(gsc, "COMPANION_HIT")
        self.assertEqual((hit["dmg"], hit["zombies"]), (str(WONDER_IMPACT + WONDER_SPLASH), "2"))

    def test_splash_is_traced_from_the_impact_to_each_zombie(self) -> None:
        target = _zombie("Target", 600.0, 0.0, health=100000)
        near = _zombie("Near", 600.0, 100.0, health=100000)
        gsc, _, comp = self._wonder(target, near)
        self._fire(gsc, comp, 1000)
        traces = []
        gsc.trace_passed_fn = lambda start, end: traces.append([[round(float(v[i])) for i in range(3)] for v in (start, end)]) or True
        self._fire(gsc, comp, 1100)
        ((before, after),) = traces
        self.assertEqual(before[:2], [600, 0])
        self.assertLessEqual(abs(before[2] - 44), 2)
        self.assertEqual(after, [600, 100, 44])

    def test_splash_is_bounded(self) -> None:
        crowd = [_zombie(f"Z{i}", 600.0, float(i), health=100000) for i in range(12)]
        gsc, _, comp = self._wonder(*crowd)
        self._fire(gsc, comp, 1000, 1100)
        hurt = [self._damage(z) for z in crowd if self._damage(z)]
        self.assertEqual(sorted(hurt), [[WONDER_SPLASH]] * 6 + [[WONDER_IMPACT]])

    def test_target_is_hit_even_when_listed_after_a_full_splash(self) -> None:
        crowd = [_zombie(f"Z{i}", 610.0, float(i), health=100000) for i in range(8)]
        target = _zombie("Target", 600.0, 0.0, health=100000)
        gsc, _, comp = self._wonder(*crowd, target)
        self._fire(gsc, comp, 1000, 1100)
        self.assertEqual(self._damage(target), [WONDER_IMPACT])

    def test_impact_follows_a_target_that_moved_but_not_one_that_died(self) -> None:
        moved = _zombie("Moved", 600.0, 0.0, health=100000)
        gsc, _, comp = self._wonder(moved)
        self._fire(gsc, comp, 1000)
        moved.set_pos(600.0, 300.0, 0.0)
        self._fire(gsc, comp, 1100)
        self.assertEqual(self._damage(moved), [WONDER_IMPACT])
        dead = _zombie("Dead", 600.0, 0.0, health=100)
        near = _zombie("Near", 600.0, 50.0, health=100000)
        gsc, _, comp = self._wonder(dead, near)
        self._fire(gsc, comp, 1000)
        dead.set_field("health", 0)
        self._fire(gsc, comp, 1100)
        self.assertEqual((self._damage(dead), self._damage(near)), ([], [WONDER_SPLASH]))

    def test_wonder_never_hurts_players(self) -> None:
        z = _zombie("Z", 600.0, 0.0, health=100000)
        gsc, players, comp = self._wonder(z, player_count=3)
        players[0].set_pos(600.0, 10.0, 0.0)
        players[1].set_pos(300.0, 0.0, 0.0)
        players[2].set_pos(0.0, 0.0, 0.0)
        before = [p.get_field("health") for p in players]
        self.assertEqual(self._fire(gsc, comp, 1000, 1100), ["zombie_mg42"])
        self.assertEqual([p.get_field("health") for p in players], before)
        self.assertEqual([p.damage_events for p in players], [[], [], []])
        self.assertEqual(self._damage(z), [WONDER_IMPACT])

    def test_bullet_tiers_have_no_impact(self) -> None:
        for tier in (0, 1, 2):
            with self.subTest(tier=tier):
                z = _zombie("Z", 600.0, 0.0, health=100000)
                gsc, _, comp = self._armed(tier)
                gsc.ai_enemies.append(z)
                self._fire(gsc, comp, 1000, 1100, 1200)
                self.assertEqual(self._damage(z), [])

    def test_upgrade_to_wonder_mid_fight_starts_with_no_stray_impact(self) -> None:
        z = _zombie("Z", 600.0, 0.0, health=100000)
        gsc, (player,), comp = self._armed(2)
        gsc.ai_enemies.append(z)
        self._fire(gsc, comp, 1000)
        _upgrade(gsc, player)
        self._fire(gsc, comp, 1100)
        self.assertEqual(self._damage(z), [])

    def test_impact_is_dropped_when_it_was_not_resolved_in_time(self) -> None:
        for resolved_at, expected in ((1500, [WONDER_IMPACT]), (1501, [])):
            with self.subTest(resolved_at=resolved_at):
                z = _zombie("Z", 600.0, 0.0, health=100000)
                gsc, _, comp = self._wonder(z)
                self._fire(gsc, comp, 1000)
                gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_impact", comp, resolved_at)
                self.assertEqual(self._damage(z), expected)

    def _ray_gun_effects(self, gsc) -> tuple[list[str], list[str]]:
        fx = [str(f["fx"]) for f in gsc.played_fx]
        sounds = [s["alias"] for s in gsc.played_sounds_at_pos]
        return fx, sounds

    def test_wonder_shot_shows_the_ray_gun_flash_and_sound_instead_of_a_tracer(self) -> None:
        for map_name in TIER_WEAPONS:
            with self.subTest(map=map_name):
                z = _zombie("Z", 600.0, 0.0, health=100000)
                gsc, _, comp = self._wonder(z, map_name=map_name)
                gsc.played_fx.clear()
                gsc.played_sounds_at_pos.clear()
                self.assertEqual(self._fire(gsc, comp, 1000), [FIRED_WEAPONS[map_name][3]])
                self.assertEqual(getattr(gsc, "bullet_tracers", []), [])
                self.assertEqual(self._ray_gun_effects(gsc), ([f"fx:{RAY_GUN_FLASH}"], ["weap_rgun_fire"]))
                muzzle = gsc.magic_bullets[0]["start"]
                flash_pos = gsc.played_fx[0]["pos"]
                self.assertEqual(flash_pos, tuple(float(muzzle[i]) for i in range(3)))
                self.assertEqual(gsc.played_sounds_at_pos[0]["pos"], flash_pos)
                # The impact burst and its sound land with the scripted impact, at the aim point.
                self._fire(gsc, comp, 1100)
                self.assertEqual(
                    self._ray_gun_effects(gsc),
                    ([f"fx:{RAY_GUN_FLASH}", f"fx:{RAY_GUN_IMPACT}"], ["weap_rgun_fire", "weap_rgun_exp"]),
                )
                impact_pos = gsc.played_fx[1]["pos"]
                self.assertEqual(impact_pos[:2], (600.0, 0.0))
                self.assertEqual(gsc.played_sounds_at_pos[1]["pos"], impact_pos)

    def test_bullet_tiers_keep_the_tracer_and_play_no_ray_gun_effects(self) -> None:
        for tier in (0, 1, 2):
            with self.subTest(tier=tier):
                gsc, _, comp = self._armed(tier)
                gsc.ai_enemies.append(_zombie("Z", 600.0, 0.0, health=100000))
                gsc.played_fx.clear()
                gsc.played_sounds_at_pos.clear()
                self._fire(gsc, comp, 1000, 1100)
                self.assertEqual(len(gsc.bullet_tracers), len(gsc.magic_bullets))
                fx, sounds = self._ray_gun_effects(gsc)
                self.assertEqual(fx, [])
                self.assertEqual([a for a in sounds if "rgun" in a or "raygun" in a], [])

    def test_wonder_clip_ends_with_the_ray_gun_reload(self) -> None:
        z = _zombie("Z", 600.0, 0.0, health=1000000)
        gsc, _, comp = self._wonder(z)
        gsc.played_sounds_at_pos.clear()
        self._fire_rounds(gsc, comp, 19, 1000)
        self.assertNotIn("gr_raygun_reload", self._ray_gun_effects(gsc)[1])
        self.assertEqual(comp.get_field("bz_burst_left"), 1)
        self._tick(gsc, comp, comp.get_field("bz_next_fire_ms"))
        sounds = self._ray_gun_effects(gsc)[1]
        self.assertEqual((sounds.count("weap_rgun_fire"), sounds[-1]), (20, "gr_raygun_reload"))
        self.assertEqual(comp.get_field("bz_reload_until"), comp.get_field("bz_next_fire_ms"))

    def test_impact_is_dropped_when_the_owner_left(self) -> None:
        z = _zombie("Z", 600.0, 0.0, health=100000)
        gsc, _, comp = self._wonder(z)
        self._fire(gsc, comp, 1000)
        comp.set_field("bz_owner", UNDEFINED)
        self._fire(gsc, comp, 1100)
        self.assertEqual(self._damage(z), [])


class TestCompanionUpgradeRejectedModel(unittest.TestCase):
    def test_rejected_attach_never_leaves_a_free_tier(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        real = gsc._exec_method

        def reject_weapon(receiver, method, args, line):
            if method == "attach" and receiver is comp:
                raise GscRuntimeError("Attach rejected")
            return real(receiver, method, args, line)

        gsc._exec_method = reject_weapon
        before = len(gsc.emitted_events)
        with self.assertRaisesRegex(GscRuntimeError, "Attach rejected"):
            gsc.call(BZ_COMPANIONS_MOD, "bz_companions_try_upgrade", player, 1)
        # Paid, armed and shown: only the hand model is missing.
        self.assertEqual((player.get_field("score"), comp.get_field("bz_tier")), (42000, 1))
        self.assertEqual(comp.get_field("bz_weapon"), "zombie_thompson")
        self.assertEqual([h.current_text for h in _squad_huds(gsc)], ["SQUAD 1: SMG - FIRE AT WILL"])
        self.assertEqual(player.client_dvars["ui_bz_companion_up1"], "Nikolai: SMG to LMG (5000)")
        self.assertTrue(any("|COMPANION_UPGRADE|" in e for e in gsc.emitted_events[before:]))
        self.assertEqual(comp.attachments, [("bz_companion_rig", "j_spine4")])

        # The next upgrade has no model to detach and still works.
        gsc._exec_method = real
        self.assertEqual(_upgrade(gsc, player), "ok")
        self.assertEqual((player.get_field("score"), comp.get_field("bz_tier")), (37000, 2))
        self.assertEqual(comp.attachments, [("bz_companion_rig", "j_spine4"), ("weapon_zombie_mg42", "tag_weapon_right")])


class TestCompanionTierPersistence(unittest.TestCase):
    def test_tiers_survive_rounds_and_the_owners_down(self) -> None:
        _, gsc, (player,) = _setup()
        for _ in range(3):
            _hire(gsc, player)
        for row, buys in ((1, 3), (2, 1)):
            for _ in range(buys):
                _upgrade(gsc, player, row)
        for round_num in (2, 3, 4):
            gsc.level.set_field("round_number", round_num)
            gsc.call(BZ_HOOKS_MOD, "bz_on_round_start", round_num)
        gsc.call(BZ_HOOKS_MOD, "bz_on_player_downed", player)
        comps = _companions(gsc)
        self.assertEqual([c.get_field("bz_tier") for c in comps], [3, 1, 0])
        self.assertEqual([c.get_field("bz_weapon") for c in comps], ["ray_gun", "zombie_thompson", "zombie_m1garand"])
        self.assertEqual([h.current_text for h in _squad_huds(gsc)], ["SQUAD 3: WONDER SMG RIFLE - FIRE AT WILL"])

    def test_released_companions_take_their_tier_with_them(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        _upgrade(gsc, player)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_release_owner", player, "test")
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        self.assertEqual((comp.get_field("bz_tier"), comp.get_field("bz_weapon")), (0, "zombie_m1garand"))


class TestArsenalCompanionUpgradeMenu(unittest.TestCase):
    def test_rows_show_next_upgrade_and_price_per_companion(self) -> None:
        _, gsc, (player,) = _setup()
        rows = lambda: [player.client_dvars.get(f"ui_bz_companion_up{i}") for i in (1, 2, 3)]  # noqa: E731
        dvars = player.client_dvars
        _hire(gsc, player)
        self.assertEqual(rows(), ["Nikolai: RIFLE to SMG (3000)", "No Companion", "No Companion"])
        self.assertNotIn("ui_bz_companion_up1_title", dvars)
        self.assertNotIn("ui_bz_companion_capacity", dvars)
        self.assertTrue(gsc.call("maps\\_bz_stations", "bz_stations_open_for_player", player, "arsenal"))
        self.assertEqual(dvars["ui_bz_companion_up1_title"], "Nikolai: RIFLE")
        self.assertEqual(dvars["ui_bz_companion_up1_next"], "Next: SMG")
        self.assertEqual(dvars["ui_bz_companion_up1_action"], "UPGRADE 3000")
        self.assertEqual(dvars["ui_bz_companion_up2_next"], "Hire below")
        self.assertEqual(dvars["ui_bz_companion_up2_action"], "")
        _hire(gsc, player)
        _upgrade(gsc, player, 1)
        self.assertEqual(rows(), ["Nikolai: SMG to LMG (5000)", "Takeo: RIFLE to SMG (3000)", "No Companion"])
        _upgrade(gsc, player, 1)
        _upgrade(gsc, player, 1)
        self.assertEqual(rows()[0], "Nikolai: WONDER (MAX)")
        self.assertEqual(dvars["ui_bz_companion_up1_next"], "")
        self.assertEqual(dvars["ui_bz_companion_up1_action"], "MAXED")
        self.assertEqual(int(dvars["ui_bz_companion_up1_action_state"]), 5)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_release_owner", player, "test")
        self.assertEqual(rows(), ["No Companion"] * 3)
        self.assertEqual(dvars["ui_bz_companion_up1_title"], "Empty slot")
        self.assertEqual(dvars["ui_bz_companion_up1_next"], "Hire below")
        self.assertEqual(dvars["ui_bz_companion_up1_action"], "")

    def test_unchanged_rows_are_not_resent(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        player.client_dvars.clear()
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sync_status_all")
        self.assertEqual([k for k in player.client_dvars if k.startswith("ui_bz_companion_up")], [])

    def test_menu_has_one_gated_button_and_label_per_row(self) -> None:
        text = ARSENAL_MENU.read_text(encoding="ascii")
        items = re.findall(r"itemDef\s*\{(.*?)\n\t\t\}", text, re.DOTALL)
        for row in (1, 2, 3):
            button = [i for i in items if f'scriptMenuResponse "buy_companion:upgrade_{row}"' in i]
            self.assertEqual(len(button), 1)
            self.assertIn('when( dvarInt( "ui_bz_companions_enabled" ) == 1 )', button[0])
            for field in ("title", "next"):
                self.assertRegex(text, rf'ARSENAL_SQUAD_TEXT\([^\n]+"ui_bz_companion_up{row}_{field}"')
        self.assertIn('decoration visible when( ARSENAL_SQUAD_ENABLED );', text)

    def test_teammates_share_capacity_with_their_own_rows_and_prices(self) -> None:
        _, gsc, (host, guest) = _setup(player_count=2)
        for player in (host, guest):
            self.assertTrue(gsc.call("maps\\_bz_stations", "bz_stations_open_for_player", player, "arsenal"))
        _hire(gsc, host)
        self.assertIn("Squad 3/4", guest.client_dvars["ui_bz_companion_capacity"])
        self.assertEqual(guest.client_dvars["ui_bz_companion_up1_action"], "")
        _hire(gsc, guest)
        guest.set_field("score", 2999)
        gsc.call("maps\\_bz_stations", "bz_stations_sync_player_ui", guest)
        self.assertIn("Squad 4/4", guest.client_dvars["ui_bz_companion_capacity"])
        self.assertEqual(guest.client_dvars["ui_bz_companion_hire"], "SQUAD FULL")
        self.assertEqual(guest.client_dvars["ui_bz_companion_up1_action"], "NEED 3000")
        self.assertEqual(host.client_dvars["ui_bz_companion_up1_action"], "UPGRADE 3000")

    def test_hire_button_shows_the_price_the_script_charges(self) -> None:
        _, gsc, (player,) = _setup()
        price = gsc.call(BZ_COMPANIONS_MOD, "bz_companions_get_hire_price")
        self.assertEqual(price, 5000)
        self.assertTrue(gsc.call("maps\\_bz_stations", "bz_stations_open_for_player", player, "arsenal"))
        self.assertEqual(player.client_dvars["ui_bz_companion_hire"], "HIRE 5000")
        self.assertIn("Squad 1/4 (players + Companions)", player.client_dvars["ui_bz_companion_capacity"])
        player.set_field("score", 4999)
        _hire(gsc, player)
        self.assertEqual((_feedback(gsc, player), player.get_field("score")), ("1 point short. The HUD rounds up.", 4999))
        self.assertEqual(player.client_dvars["ui_bz_companion_hire"], "NEED 5000")
        self.assertEqual(int(player.client_dvars["ui_bz_companion_hire_state"]), 2)

    def test_squad_points_refresh_for_the_recipient_with_the_menu_open(self) -> None:
        _, gsc, (host, guest) = _setup(player_count=2)
        for p in (host, guest):
            p.set_field("score", 4999)
            self.assertTrue(gsc.call(r"maps\_bz_stations", "bz_stations_open_for_player", p, "arsenal"))
        guest.set_field("score", 5000)
        gsc.call(r"maps\_bz_stations", "bz_stations_refresh_open_balance", guest)
        self.assertEqual(host.client_dvars["ui_bz_companion_hire"], "NEED 5000")
        self.assertEqual(guest.client_dvars["ui_bz_companion_hire"], "HIRE 5000")
        self.assertEqual(int(guest.client_dvars["ui_bz_companion_hire_state"]), 1)

    def test_companion_shelf_items_follow_the_grid_without_overlap(self) -> None:
        text = ARSENAL_MENU.read_text(encoding="ascii")
        items = parse_menu_source(text)[ARSENAL]["items"]
        rects = {name: item["rect"] for name, item in items.items()
                 if name.startswith(("bz_arsenal_p3_", "btn_companion_"))}
        self.assertEqual(rects.pop("bz_arsenal_p3_panel"), rects["bz_arsenal_p3_title"])
        self.assertEqual(
            set(rects),
            {
                "bz_arsenal_p3_title",
                "bz_arsenal_p3_desc",
                "btn_companion_hire",
                "btn_companion_upgrade_1",
                "btn_companion_upgrade_2",
                "btn_companion_upgrade_3",
            },
        )
        px, py, pw, _ = rects["bz_arsenal_p3_title"]
        footer_top = items["bz_arsenal_feedback"]["rect"][1]
        slots = [rects[f"btn_companion_upgrade_{row}"] for row in (1, 2, 3)]
        self.assertEqual(len({tuple(slot[1:]) for slot in slots}), 1)
        count = rects["bz_arsenal_p3_desc"]
        hire = rects["btn_companion_hire"]
        self.assertLess(count[1], slots[0][1])
        self.assertLess(slots[0][1], hire[1])

        placed = sorted(rects.items())
        for i, (name, (x, y, w, h)) in enumerate(placed):
            self.assertTrue(px <= x and x + w <= px + pw and py <= y and y + h <= footer_top, name)
            for other, (ox, oy, ow, oh) in placed[i + 1 :]:
                overlap = x < ox + ow and ox < x + w and y < oy + oh and oy < y + h
                self.assertFalse(overlap, f"{name} overlaps {other}")


class TestSquadHud(unittest.TestCase):
    def test_no_hud_before_the_first_hire(self) -> None:
        _, gsc, _ = _setup()
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sync_status_all")
        self.assertEqual(_squad_huds(gsc), [])

    def test_squad_and_order_share_one_element_updated_in_place(self) -> None:
        # #407: the squad and its order are one client HUD element, not two.
        _, gsc, (p1, p2) = _setup(player_count=2)
        before = len(gsc.live_hud_elems)
        _hire(gsc, p1)
        (hud,) = _squad_huds(gsc)
        self.assertIs(hud.owner, p1)
        self.assertEqual(hud.current_text, "SQUAD 1: RIFLE - FIRE AT WILL")
        self.assertEqual((hud.get_field("x"), hud.get_field("y")), (-12, 100))
        self.assertTrue(hud.get_field("hidewheninmenu"))
        _hire(gsc, p1)
        _upgrade(gsc, p1, 2)
        self.assertEqual(hud.current_text, "SQUAD 2: RIFLE SMG - FIRE AT WILL")
        self.assertIs(p1.get_field("bz_companion_order_hud"), UNDEFINED)
        for value in ("spare_crawlers", "hold_fire", "fire_at_will"):
            gsc.call(BZ_COMPANIONS_MOD, "bz_companions_set_order", p1, value, "use")
        self.assertEqual(hud.set_text_calls, ["SQUAD 1: RIFLE - FIRE AT WILL", "SQUAD 2: RIFLE RIFLE - FIRE AT WILL",
                                              "SQUAD 2: RIFLE SMG - FIRE AT WILL", "SQUAD 2: RIFLE SMG - SPARE CRAWLERS",
                                              "SQUAD 2: RIFLE SMG - HOLD FIRE", "SQUAD 2: RIFLE SMG - FIRE AT WILL"])
        # The probe's squad and order fields stay apart.
        self.assertEqual((p1.get_field("bz_companion_hud_text"), p1.get_field("bz_companion_order_text")),
                         ("SQUAD 2: RIFLE SMG", "FIRE AT WILL"))
        self.assertEqual(len(gsc.live_hud_elems) - before, 1)
        self.assertTrue(all(t.isascii() for t in hud.set_text_calls))

    def test_unchanged_text_is_not_reset(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (hud,) = _squad_huds(gsc)
        writes = len(hud.set_text_calls)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sync_status_all")
        self.assertEqual(len(hud.set_text_calls), writes)

    def test_release_rehire_and_end_game_leak_nothing(self) -> None:
        _, gsc, (player,) = _setup()
        before = len(gsc.live_hud_elems)
        for _ in range(3):
            _hire(gsc, player)
            gsc.call(BZ_COMPANIONS_MOD, "bz_companions_release_owner", player, "test")
            self.assertEqual(_squad_huds(gsc), [])
        _hire(gsc, player)
        gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")
        self.assertEqual(_squad_huds(gsc), [])
        self.assertEqual(len(gsc.live_hud_elems), before)
        self.assertEqual(gsc.level.get_field("bz_companion_hud_elems").size, 0)
        self.assertEqual([h.destroy_count for h in gsc.hud_elems if h.current_text.startswith("SQUAD")], [1] * 4)

    def test_end_game_destroys_huds_of_players_already_gone(self) -> None:
        _, gsc, (p1, p2) = _setup(player_count=2)
        _hire(gsc, p1)
        gsc.players.remove(p1)
        gsc.call(BZ_HOOKS_MOD, "bz_on_end_game")
        self.assertEqual(_squad_huds(gsc), [])

    def test_disconnect_notify_destroys_only_that_players_hud(self) -> None:
        _, gsc, (p1, p2) = _setup(player_count=2)
        for p in (p1, p2):
            gsc.call(BZ_HOOKS_MOD, "bz_on_player_connect", p)
        _hire(gsc, p1)
        _hire(gsc, p2)
        watcher = "bz_companions_watch_owner_disconnect"
        self.assertEqual([r for r, fn, _ in gsc.thread_intents if fn == watcher], [p1, p2])
        waits = []

        def driver(receiver, name, args):
            waits.append((receiver, name, args))
            # Nothing is released until the engine notify arrives.
            self.assertEqual((len(_companions(gsc)), len(_squad_huds(gsc))), (2, 2))
            gsc.players.remove(p1)

        gsc.async_driver = driver
        gsc.call_on(p1, BZ_COMPANIONS_MOD, watcher)
        gsc.async_driver = None
        self.assertEqual(waits, [(p1, "waittill", ["disconnect"])])
        (hud,) = _squad_huds(gsc)
        self.assertIs(hud.owner, p2)
        self.assertEqual([c.get_field("bz_owner") for c in _companions(gsc)], [p2])
        self.assertEqual(gsc.level.get_field("bz_companion_hud_elems").size, 1)
        self.assertIn("Squad 2/4", p2.client_dvars["ui_bz_companion_status"])

    def test_line_sits_18_lower_under_the_gauntlet_badge(self) -> None:
        for gauntlet, y in (("0", 100), ("1", 118)):
            with self.subTest(gauntlet=gauntlet):
                _, gsc, (player,) = _setup(gauntlet_enabled=gauntlet)
                _hire(gsc, player)
                self.assertEqual(_squad_huds(gsc)[0].get_field("y"), y)

    def test_tracked_hud_count_is_zero_before_any_hud_existed(self) -> None:
        _, gsc, (player,) = _setup()
        self.assertIs(gsc.level.get_field("bz_companion_hud_elems"), UNDEFINED)
        self.assertEqual(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_count_huds"), 0)
        _hire(gsc, player)
        self.assertEqual(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_count_huds"), 1)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_release_owner", player, "test")
        self.assertEqual(gsc.call(BZ_COMPANIONS_MOD, "bz_companions_count_huds"), 0)

    def test_the_hud_list_is_only_read_behind_isdefined(self) -> None:
        source = BZ_COMPANIONS_PATH.read_text(encoding="latin1")
        reads = [line for line in source.splitlines() if "bz_companion_hud_elems.size" in line]
        unguarded = [
            line
            for line in reads
            if "IsDefined( level.bz_companion_hud_elems )" not in line and "[level.bz_companion_hud_elems.size] = hud" not in line
        ]
        self.assertEqual([u.strip() for u in unguarded], ["return level.bz_companion_hud_elems.size;"])


if __name__ == "__main__":
    unittest.main()
