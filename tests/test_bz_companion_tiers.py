"""Offline contract suite for P3C-T3 (#115): Companion weapon tiers and squad HUD.

Executes the real `mod/maps/_bz_companions.gsc`, `_bz_rules.gsc` and Arsenal & Squad Station
dispatch through the shared runtime:
  1. Tier prices and order (SMG -> Rifle -> LMG -> Wonder), refusals, max tier.
  2. Per-map stock weapons, each listed in the committed stock zone inventory (names only: nothing
     here proves the weapon loads, has a world model or fires in the engine).
  3. Firing with the tier's weapon and fire rate; Wonder falls back to the LMG near players
     (geometry against a scripted trace, not the engine's projectile or blast).
  4. Persistence across rounds and the owner's down.
  5. Arsenal menu rows, station feedback.
  6. Squad HUD: one ASCII element per owner, zero leaks.
"""

from __future__ import annotations

import json
import re
import unittest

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

BZ_RULES_MOD = "maps\\_bz_rules"
ARSENAL_MENU = MOD_ROOT / "ui" / "bz_station_arsenal.menu"
STOCK_ASSETS = REPO_ROOT / "tests" / "fixtures" / "stock_map_assets.json"

# Worked examples: SMG is the hired tier; each later entry is one purchase.
TIER_WEAPONS = {
    "nazi_zombie_prototype": ("thompson", "m1garand", "mg42_bipod", "ray_gun"),
    "nazi_zombie_asylum": ("thompson", "m1garand", "mg42_bipod", "ray_gun"),
    "nazi_zombie_sumpf": ("zombie_thompson", "zombie_m1garand", "zombie_mg42", "ray_gun"),
    "nazi_zombie_factory": ("zombie_thompson", "zombie_m1garand", "zombie_mg42", "ray_gun"),
}


def _buy(gsc, player, item: str) -> list[str]:
    before = len(gsc.emitted_events)
    gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", player, ARSENAL, f"buy_companion:{item}")
    return gsc.emitted_events[before:]


def _upgrade(gsc, player, row: int = 1) -> str:
    return _purchase_status(_buy(gsc, player, f"upgrade_{row}"))


def _feedback(gsc, player) -> str:
    return player.client_dvars.get("ui_bz_feedback", "")


def _squad_huds(gsc) -> list:
    return [h for h in gsc.live_hud_elems if h.current_text.startswith("SQUAD")]


class TestCompanionTierRules(unittest.TestCase):
    def test_tier_prices_labels_and_order(self) -> None:
        _, gsc, _ = _setup()
        tiers = [gsc.call(BZ_RULES_MOD, "bz_get_companion_tier", t, "nazi_zombie_factory") for t in range(4)]
        self.assertEqual([t.get_field("label") for t in tiers], ["SMG", "RIFLE", "LMG", "WONDER"])
        self.assertEqual([t.get_field("price") for t in tiers], [0, 3000, 5000, 10000])
        self.assertEqual([t.get_field("fire_interval_ms") for t in tiers], [500, 600, 300, 1000])
        # Only the Ray Gun explodes, so only it carries a splash keep-clear radius.
        self.assertEqual([t.get_field("splash_radius") for t in tiers], [0, 0, 0, 192])
        for bad in (-1, 4):
            self.assertIs(gsc.call(BZ_RULES_MOD, "bz_get_companion_tier", bad, "nazi_zombie_factory"), UNDEFINED)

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

    def test_unknown_map_falls_back_to_weapons_listed_for_every_stock_map(self) -> None:
        stock = json.loads(STOCK_ASSETS.read_text(encoding="utf-8"))["maps"]
        common = set.intersection(*(set(m["weapon"]) for m in stock.values()))
        _, gsc, _ = _setup()
        for t in range(4):
            self.assertIn(gsc.call(BZ_RULES_MOD, "bz_get_companion_tier", t, "custom").get_field("weapon"), common)


class TestCompanionUpgradePurchases(unittest.TestCase):
    def test_buys_every_tier_in_order_then_refuses_past_max(self) -> None:
        for map_name, weapons in TIER_WEAPONS.items():
            with self.subTest(map=map_name):
                _, gsc, (player,) = _setup(map_name)
                _hire(gsc, player)
                (comp,) = _companions(gsc)
                self.assertEqual(comp.get_field("bz_weapon"), weapons[0])
                self.assertEqual(player.get_field("score"), 48000)
                for tier, score in ((1, 45000), (2, 40000), (3, 30000)):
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
                self.assertEqual(player.get_field("score"), 30000)
                self.assertEqual(comp.get_field("bz_tier"), 3)
                self.assertIn("max tier", _feedback(gsc, player))

    def test_upgrade_emits_telemetry_and_reports_feedback(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        events = _buy(gsc, player, "upgrade_1")
        (ev,) = [e for e in events if e.startswith("BZ_EVENT|COMPANION_UPGRADE|")]
        for part in ("id=1", "tier=RIFLE", "weapon=zombie_m1garand", "cost=3000"):
            self.assertIn(part, ev)
        self.assertEqual(_feedback(gsc, player), "Nikolai upgraded to RIFLE (-3000 pts)")

    def test_insufficient_points_refused_one_point_short_of_each_price(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        for tier, price in ((1, 3000), (2, 5000), (3, 10000)):
            player.set_field("score", price - 1)
            self.assertEqual(_upgrade(gsc, player), "insufficient_points")
            self.assertEqual(player.get_field("score"), price - 1)
            self.assertEqual(comp.get_field("bz_tier"), tier - 1)
            self.assertIn(f"Need {price} pts", _feedback(gsc, player))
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
        self.assertEqual(player.get_field("score"), 48000)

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
        self.assertEqual(player.get_field("score"), 48000)
        self.assertIn("No Companion", _feedback(gsc, player))

    def test_players_only_upgrade_their_own_companions(self) -> None:
        _, gsc, (p1, p2) = _setup(player_count=2)
        _hire(gsc, p1)
        self.assertEqual(_upgrade(gsc, p2), "no_companion")
        _hire(gsc, p2)
        self.assertEqual(_upgrade(gsc, p2), "ok")
        self.assertEqual([c.get_field("bz_tier") for c in _companions(gsc)], [0, 1])
        self.assertEqual(p1.get_field("score"), 48000)

    def test_closed_gate_refuses_upgrades(self) -> None:
        _, gsc, (player,) = _setup(companions_enabled="0")
        self.assertEqual(_upgrade(gsc, player), "gate_disabled")
        self.assertEqual(player.get_field("score"), 50000)
        self.assertEqual(_squad_huds(gsc), [])


class TestCompanionTierCombat(unittest.TestCase):
    def _armed(self, tier: int, map_name: str = "nazi_zombie_factory", player_count: int = 1):
        _, gsc, players = _setup(map_name, player_count=player_count)
        _hire(gsc, players[0])
        (comp,) = _companions(gsc)
        for _ in range(tier):
            self.assertEqual(_upgrade(gsc, players[0]), "ok")
        comp.set_pos(0.0, 0.0, 0.0)
        return gsc, players, comp

    def _fire(self, gsc, comp, *times: int) -> list[str]:
        for now in times:
            gsc.call(BZ_COMPANIONS_MOD, "bz_companions_tick_combat", comp, now)
        return [b["weapon"] for b in getattr(gsc, "magic_bullets", [])]

    def test_each_tier_fires_its_weapon_at_its_own_rate_credited_to_owner(self) -> None:
        for tier, interval in enumerate((500, 600, 300, 1000)):
            with self.subTest(tier=tier):
                gsc, (player,), comp = self._armed(tier)
                player.set_pos(-400.0, 0.0, 0.0)  # out of the line of flight
                gsc.ai_enemies.append(_zombie("Z", 600.0, 0.0))
                shots = self._fire(gsc, comp, 1000, 1000 + interval - 1, 1000 + interval, 1000 + 2 * interval)
                self.assertEqual(shots, [TIER_WEAPONS["nazi_zombie_factory"][tier]] * 3)
                self.assertTrue(all(b["owner"] is player for b in gsc.magic_bullets))

    def test_first_shot_of_each_weapon_is_logged(self) -> None:
        gsc, (player,), comp = self._armed(0)
        gsc.ai_enemies.append(_zombie("Z", 600.0, 0.0))
        self._fire(gsc, comp, 1000, 2000)
        _upgrade(gsc, player)
        self._fire(gsc, comp, 3000, 4000)
        fires = [e for e in gsc.emitted_events if "|COMPANION_FIRE|" in e]
        self.assertEqual([re.search(r"weapon=(\w+)", e).group(1) for e in fires], ["zombie_thompson", "zombie_m1garand"])

    def test_wonder_uses_lmg_when_the_blast_would_reach_a_player(self) -> None:
        gsc, (player,), comp = self._armed(3)
        player.set_pos(500.0, 0.0, 0.0)
        gsc.ai_enemies.append(_zombie("Near", 600.0, 0.0))  # 100u from the owner
        self.assertEqual(self._fire(gsc, comp, 1000, 1299, 1300), ["zombie_mg42", "zombie_mg42"])

    def _world_stop(self, gsc, x: float) -> list:
        """World wall at plane x; returns every world trace the shot check made."""
        traces = []

        def trace(start, end, hit_chars, ignore):
            traces.append((start, end, hit_chars, ignore))
            sx, ex = float(start[0]), float(end[0])
            if not (sx < x <= ex):
                return {"fraction": 1.0, "position": end}
            f = (x - sx) / (ex - sx)
            hit = GscArray([float(start[i]) + f * (float(end[i]) - float(start[i])) for i in range(3)])
            return {"fraction": f, "position": hit}

        gsc.trace_handler = trace
        return traces

    def _wonder_shot(self, mate_pos, *, wall: float = 8000.0, target=(600.0, 0.0), crawler: bool = False, health: int = 100):
        """Weapon fired at a zombie with the owner well clear and a teammate at mate_pos."""
        gsc, (owner, mate), comp = self._armed(3, player_count=2)
        owner.set_pos(-2000.0, 0.0, 0.0)
        mate.set_pos(*mate_pos)
        mate.set_field("health", health)
        z = _zombie("Z", *target)
        z.set_field("has_legs", not crawler)
        gsc.ai_enemies.append(z)
        self._world_stop(gsc, wall)
        (weapon,) = self._fire(gsc, comp, 1000)
        return weapon

    def test_wonder_keeps_a_teammate_clear_of_the_target(self) -> None:
        # Beside, behind and above the zombie, never in the line before it.
        for pos in ((600.0, 100.0, 0.0), (600.0, -100.0, 0.0), (700.0, 0.0, 0.0), (600.0, 0.0, 150.0)):
            with self.subTest(pos=pos):
                self.assertEqual(self._wonder_shot(pos, wall=620.0), "zombie_mg42")
        self.assertEqual(self._wonder_shot((600.0, 400.0, 0.0), wall=620.0), "ray_gun")

    def test_wonder_radius_edges(self) -> None:
        for y, weapon in ((191.0, "zombie_mg42"), (193.0, "ray_gun"), (-191.0, "zombie_mg42"), (-193.0, "ray_gun")):
            with self.subTest(y=y, at="target"):
                self.assertEqual(self._wonder_shot((600.0, y, 0.0), wall=600.0), weapon)
            with self.subTest(y=y, at="wall"):
                self.assertEqual(self._wonder_shot((1500.0, y, 0.0), wall=1500.0), weapon)

    def test_wonder_counts_the_wall_behind_the_target(self) -> None:
        self.assertEqual(self._wonder_shot((1400.0, 100.0, 0.0), wall=1500.0), "zombie_mg42")
        # The same player behind that wall's near side is clear once the shot stops well short of them.
        self.assertEqual(self._wonder_shot((1400.0, 100.0, 0.0), wall=900.0), "ray_gun")
        # Past the target but before the wall: the shot may carry on and hit something else there.
        self.assertEqual(self._wonder_shot((1000.0, 100.0, 0.0), wall=1500.0), "zombie_mg42")

    def test_wonder_counts_a_player_in_line_past_the_target(self) -> None:
        self.assertEqual(self._wonder_shot((2500.0, 0.0, 0.0)), "zombie_mg42")

    def test_wonder_counts_the_owner_in_the_line_of_flight(self) -> None:
        gsc, (owner,), comp = self._armed(3)
        gsc.ai_enemies.append(_zombie("Far", 900.0, 0.0))
        owner.set_pos(300.0, 10.0, 0.0)
        self.assertEqual(self._fire(gsc, comp, 1000), ["zombie_mg42"])
        owner.set_pos(300.0, 300.0, 0.0)
        self.assertEqual(self._fire(gsc, comp, 2000)[-1], "ray_gun")

    def test_wonder_counts_a_player_standing_at_the_muzzle(self) -> None:
        self.assertEqual(self._wonder_shot((-30.0, 0.0, 0.0)), "zombie_mg42")

    def test_line_of_flight_clearance_edges(self) -> None:
        for y, weapon in ((47.0, "zombie_mg42"), (49.0, "ray_gun"), (-47.0, "zombie_mg42"), (-49.0, "ray_gun")):
            with self.subTest(y=y):
                self.assertEqual(self._wonder_shot((200.0, y, 0.0), wall=620.0), weapon)

    def test_wonder_shot_is_traced_from_muzzle_through_aim_to_the_world(self) -> None:
        gsc, (player,), comp = self._armed(3)
        comp.set_pos(0.0, 0.0, 0.0)
        player.set_pos(-2000.0, 0.0, 0.0)
        gsc.ai_enemies.append(_zombie("Z", 600.0, 300.0))
        traces = self._world_stop(gsc, 9000.0)
        self.assertEqual(self._fire(gsc, comp, 1000), ["ray_gun"])
        ((start, end, hit_chars, ignore),) = traces
        (shot,) = gsc.magic_bullets
        muzzle = [float(v) for v in (start[0], start[1], start[2])]
        self.assertEqual(muzzle, [float(shot["start"][i]) for i in range(3)])
        along = [float(end[i]) - muzzle[i] for i in range(3)]
        aim = [float(shot["end"][i]) - muzzle[i] for i in range(3)]
        scale = along[0] / aim[0]
        self.assertGreater(scale, 1.0)
        for i in range(3):
            self.assertAlmostEqual(along[i], aim[i] * scale, places=3)
        # Longer than any stock sight line; characters are ignored so the trace ends on the world.
        self.assertAlmostEqual(sum(v * v for v in along) ** 0.5, 8192.0, delta=1.0)
        self.assertFalse(hit_chars)
        self.assertIs(ignore, comp)

    def test_bullet_tiers_skip_the_shot_trace(self) -> None:
        gsc, (player,), comp = self._armed(2)
        player.set_pos(600.0, 0.0, 0.0)
        gsc.ai_enemies.append(_zombie("Z", 600.0, 0.0))
        traces = self._world_stop(gsc, 9000.0)
        self.assertEqual(self._fire(gsc, comp, 1000), ["zombie_mg42"])
        self.assertEqual(traces, [])

    def test_dead_players_do_not_block_the_wonder_weapon(self) -> None:
        self.assertEqual(self._wonder_shot((600.0, 50.0, 0.0), health=0), "ray_gun")
        self.assertEqual(self._wonder_shot((300.0, 0.0, 0.0), health=0), "ray_gun")
        # Last stand is still alive.
        self.assertEqual(self._wonder_shot((600.0, 50.0, 0.0), health=1), "zombie_mg42")

    def test_any_player_in_the_list_blocks_the_wonder_weapon(self) -> None:
        for near in range(3):
            with self.subTest(near=near):
                gsc, players, comp = self._armed(3, player_count=3)
                for i, p in enumerate(players):
                    p.set_pos(600.0 if i == near else -2000.0, 60.0, 0.0)
                gsc.ai_enemies.append(_zombie("Z", 600.0, 0.0))
                self.assertEqual(self._fire(gsc, comp, 1000), ["zombie_mg42"])

    def test_crawlers_are_aimed_at_low(self) -> None:
        for crawler, z in ((False, 44), (True, 20)):
            with self.subTest(crawler=crawler):
                gsc, _, comp = self._armed(0)
                target = _zombie("Z", 300.0, 0.0)
                target.set_field("has_legs", not crawler)
                gsc.ai_enemies.append(target)
                self._fire(gsc, comp, 1000)
                self.assertEqual([float(gsc.magic_bullets[0]["end"][i]) for i in range(3)], [300.0, 0.0, float(z)])

    def test_wonder_shot_at_a_crawler_counts_the_floor_behind_it(self) -> None:
        # Muzzle 52, aim 20 at 200u: the shot dips and meets a floor plane near x=325, not a far wall.
        gsc, (owner, mate), comp = self._armed(3, player_count=2)
        owner.set_pos(-2000.0, 0.0, 0.0)
        crawler = _zombie("Crawler", 200.0, 0.0)
        crawler.set_field("has_legs", False)
        gsc.ai_enemies.append(crawler)

        def floor(start, end, _hit_chars, _ignore):
            f = float(start[2]) / (float(start[2]) - float(end[2]))
            return {"fraction": f, "position": GscArray([float(start[i]) + f * (float(end[i]) - float(start[i])) for i in range(3)])}

        gsc.trace_handler = floor
        mate.set_pos(325.0, 191.0, 0.0)
        self.assertEqual(self._fire(gsc, comp, 1000), ["zombie_mg42"])
        mate.set_pos(600.0, 0.0, 0.0)  # directly ahead, but beyond the floor impact
        self.assertEqual(self._fire(gsc, comp, 2000)[-1], "ray_gun")

    def test_wonder_uses_lmg_when_a_teammate_stands_in_the_shot(self) -> None:
        gsc, (owner, mate), comp = self._armed(3, player_count=2)
        owner.set_pos(0.0, -60.0, 0.0)
        gsc.ai_enemies.append(_zombie("Far", 900.0, 0.0))
        mate.set_pos(400.0, 10.0, 0.0)
        self.assertEqual(self._fire(gsc, comp, 1000), ["zombie_mg42"])
        mate.set_pos(400.0, 300.0, 0.0)
        self.assertEqual(self._fire(gsc, comp, 2000), ["zombie_mg42", "ray_gun"])
        mate.set_pos(-300.0, 0.0, 0.0)  # behind the muzzle is not in the shot
        self.assertEqual(self._fire(gsc, comp, 3000)[-1], "ray_gun")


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
        self.assertEqual((player.get_field("score"), comp.get_field("bz_tier")), (45000, 1))
        self.assertEqual(comp.get_field("bz_weapon"), "zombie_m1garand")
        self.assertEqual([h.current_text for h in _squad_huds(gsc)], ["SQUAD 1: RIFLE"])
        self.assertEqual(player.client_dvars["ui_bz_companion_up1"], "Nikolai: RIFLE to LMG (5000)")
        self.assertTrue(any("|COMPANION_UPGRADE|" in e for e in gsc.emitted_events[before:]))
        self.assertEqual(comp.attachments, [])

        # The next upgrade has no model to detach and still works.
        gsc._exec_method = real
        self.assertEqual(_upgrade(gsc, player), "ok")
        self.assertEqual((player.get_field("score"), comp.get_field("bz_tier")), (40000, 2))
        self.assertEqual(comp.attachments, [("weapon_zombie_mg42", "tag_weapon_right")])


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
        self.assertEqual([c.get_field("bz_weapon") for c in comps], ["ray_gun", "zombie_m1garand", "zombie_thompson"])
        self.assertEqual([h.current_text for h in _squad_huds(gsc)], ["SQUAD 3: WONDER RIFLE SMG"])

    def test_released_companions_take_their_tier_with_them(self) -> None:
        _, gsc, (player,) = _setup()
        _hire(gsc, player)
        _upgrade(gsc, player)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_release_owner", player, "test")
        _hire(gsc, player)
        (comp,) = _companions(gsc)
        self.assertEqual((comp.get_field("bz_tier"), comp.get_field("bz_weapon")), (0, "zombie_thompson"))


class TestArsenalCompanionUpgradeMenu(unittest.TestCase):
    def test_rows_show_next_upgrade_and_price_per_companion(self) -> None:
        _, gsc, (player,) = _setup()
        rows = lambda: [player.client_dvars.get(f"ui_bz_companion_up{i}") for i in (1, 2, 3)]  # noqa: E731
        _hire(gsc, player)
        self.assertEqual(rows(), ["Nikolai: SMG to RIFLE (3000)", "No Companion", "No Companion"])
        _hire(gsc, player)
        _upgrade(gsc, player, 1)
        self.assertEqual(rows(), ["Nikolai: RIFLE to LMG (5000)", "Takeo: SMG to RIFLE (3000)", "No Companion"])
        _upgrade(gsc, player, 1)
        _upgrade(gsc, player, 1)
        self.assertEqual(rows()[0], "Nikolai: WONDER (MAX)")
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_release_owner", player, "test")
        self.assertEqual(rows(), ["No Companion"] * 3)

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
            label = [i for i in items if f'dvarString( "ui_bz_companion_up{row}" )' in i]
            self.assertEqual((len(button), len(label)), (1, 1))
            for item in button + label:
                self.assertIn('when( dvarInt( "ui_bz_companions_enabled" ) == 1 )', item)
            self.assertIn("decoration", label[0])

    def test_companion_panel_items_fit_the_panel_without_overlap(self) -> None:
        text = ARSENAL_MENU.read_text(encoding="ascii")
        rects = {}
        for item in re.findall(r"itemDef\s*\{(.*?)\n\t\t\}", text, re.DOTALL):
            name = re.search(r'name\s+"([^"]+)"', item).group(1)
            if name.startswith(("bz_arsenal_p3_", "btn_companion_")):
                rects[name] = [int(v) for v in re.search(r"rect\s+(\d+) (\d+) (\d+) (\d+)", item).groups()]
        px, py, pw, ph = rects.pop("bz_arsenal_p3_panel")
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
        self.assertLessEqual(py + ph, 418)  # footer bar
        placed = sorted(rects.items())
        for i, (name, (x, y, w, h)) in enumerate(placed):
            self.assertTrue(px <= x and x + w <= px + pw and py <= y and y + h <= py + ph, name)
            for other, (ox, oy, ow, oh) in placed[i + 1 :]:
                overlap = x < ox + ow and ox < x + w and y < oy + oh and oy < y + h
                self.assertFalse(overlap, f"{name} overlaps {other}")


class TestSquadHud(unittest.TestCase):
    def test_no_hud_before_the_first_hire(self) -> None:
        _, gsc, _ = _setup()
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_sync_status_all")
        self.assertEqual(_squad_huds(gsc), [])

    def test_one_ascii_element_per_owner_updated_in_place(self) -> None:
        _, gsc, (p1, p2) = _setup(player_count=2)
        before = len(gsc.live_hud_elems)
        _hire(gsc, p1)
        (hud,) = _squad_huds(gsc)
        self.assertIs(hud.owner, p1)
        self.assertEqual(hud.current_text, "SQUAD 1: SMG")
        self.assertEqual((hud.get_field("x"), hud.get_field("y")), (-12, 100))
        self.assertTrue(hud.get_field("hidewheninmenu"))
        _hire(gsc, p1)
        _upgrade(gsc, p1, 2)
        self.assertEqual(hud.current_text, "SQUAD 2: SMG RIFLE")
        # A non-owner pays no HUD element; the owner pays exactly one for the whole squad.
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
        # The gate keeps Companions out of Gauntlet today; the lane still follows the shared HUD rule.
        dvars, gsc, (player,) = _setup()
        _hire(gsc, player)
        self.assertEqual(_squad_huds(gsc)[0].get_field("y"), 100)
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_destroy_hud", player)
        dvars.set("gauntlet_enabled", "1")
        gsc.call(BZ_COMPANIONS_MOD, "bz_companions_update_hud", player)
        self.assertEqual(_squad_huds(gsc)[0].get_field("y"), 118)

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
