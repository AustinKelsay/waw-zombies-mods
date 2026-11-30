"""Offline contracts for Grenadier (PT2-T5, #133).

Worked examples come from #133 and the stock scripts and weapon files (read-only from the rig):
frags hold 4 (blast radius 256, 50 damage at the edge), Monkey Bombs 3 (100 / 450), molotovs 4
(200 / 40), and the stock round award sets a frag clip below a quarter to 2, below half to 3 and
anything else to 4. The weapon files clamp a grenade clip to its size, so the second half of the
doubled capacity is a script-held reserve.
"""

from __future__ import annotations

from pathlib import Path
import re
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import generate_bz_weapon_models as bz_models  # noqa: E402

from tests.waw_sim import FakeDvarStore, GscArray, UNDEFINED  # noqa: E402
from tests.waw_sim.domains.pap import PapFakeEntity, PapGscRuntime  # noqa: E402

HOOKS = r"maps\_bz_hooks"
PAP = r"maps\_bz_pap"
PERKS = r"maps\_bz_perks"
RULES = r"maps\_bz_rules"
STATE = r"maps\_bz_state"
SPECIAL = r"maps\_bz_special_weapons"
BRIDGE = r"maps\_bz_gauntlet_bridge"
MENU = MOD_ROOT / "ui" / "bz_station_perks.menu"
ENGINE_CLIP = {"stielhandgranate": 4, "bz_pap_cluster_grenade": 4, "zombie_cymbal_monkey": 3, "molotov": 4,
               "bz_portal_grenade": 2}


class EngineClips(dict):
    """SetWeaponAmmoClip() as the engine applies it: clamped to the weapon file's clip size."""

    def __setitem__(self, weapon, count):
        super().__setitem__(weapon, max(0, min(count, ENGINE_CLIP.get(weapon, count))))


class GrenadierCase(unittest.TestCase):
    def boot(self, *, bz: bool = True, map_name: str = "nazi_zombie_factory", elements: bool = False, players: int = 2) -> None:
        self.dvars = FakeDvarStore()
        self.dvars.set("bz_enabled", "1" if bz else "0")
        for name in ("perks", "classes", "pap"):
            self.dvars.set(f"bz_{name}_enabled", "1")
        self.dvars.set("bz_elements_enabled", "1" if elements else "0")
        self.dvars.set("bz_companions_enabled", "0")
        self.rt = PapGscRuntime(MOD_ROOT, self.dvars)
        self.rt.level.set_field("script", map_name)
        self.rt.level.set_field("round_number", 5)
        self.players = []
        for i in range(players):
            p = PapFakeEntity(f"P{i}", ent_num=i)
            p.set_field("score", 100000)
            p.set_field("health", 100)
            p.set_field("maxhealth", 100)
            p.weapon_clips = EngineClips()
            p.give_weapon("thompson", make_current=True, stock=100)
            self.give_grenades(p, "stielhandgranate", 2)
            self.rt.players.append(p)
            self.players.append(p)
        self.owner = self.players[0]
        self.rt.call(HOOKS, "bz_pre_init")
        self.rt.call(HOOKS, "bz_init")

    @staticmethod
    def give_grenades(player, weapon: str, clip: int) -> None:
        player.weapons.add(weapon)
        player.weapon_clips[weapon] = clip

    def buy(self, *tokens, player=None, menu: str = "bz_station_perks") -> None:
        for token in tokens:
            self.assertTrue(self.rt.call(HOOKS, "bz_on_menu_response", player or self.owner, menu, token))

    def zombie(self, dist: float, health: int = 5000):
        z = PapFakeEntity(f"Z{dist}", ent_num=30 + len(self.rt.ai_enemies), is_player=False)
        z.set_field("health", health)
        z.set_field("maxhealth", health)
        z.set_field("origin", GscArray([dist, 0, 0]))
        self.rt.ai_enemies.append(z)
        return z

    def total(self, player=None, weapon: str = "stielhandgranate", pool: str = "frag") -> int:
        player = player or self.owner
        reserve = player.get_field("bz_grenade_reserve")
        held = 0
        if reserve is not UNDEFINED:
            value = reserve.get_item(pool)
            held = 0 if value is UNDEFINED else int(value)
        return player.weapon_clips.get(weapon, 0) + held

    def tick(self, player=None) -> None:
        self.rt.call(PAP, "bz_grenadier_tick", player or self.owner, "tick")

    def throw(self, count: int, weapon: str = "stielhandgranate") -> None:
        """Real throws, with the 0.1 s monitor running between them."""
        for _ in range(count):
            self.assertGreater(self.owner.weapon_clips[weapon], 0)
            self.owner.weapon_clips[weapon] -= 1
            self.tick()

    def stock_award(self, player=None) -> None:
        p = player or self.owner
        frac = p.weapon_clips["stielhandgranate"] / 4
        p.weapon_clips["stielhandgranate"] = 2 if frac < 0.25 else 3 if frac < 0.5 else 4

    def round_start(self, round_num: int = 6) -> None:
        self.rt.level.set_field("round_number", round_num)
        self.rt.call(HOOKS, "bz_on_round_start", round_num)

    def events(self, kind: str) -> list[str]:
        return [e for e in self.rt.emitted_events if e.startswith(f"BZ_EVENT|{kind}|")]


class TestGrenadierRules(GrenadierCase):
    def test_catalog_price_name_and_portal_and_frag_caps(self) -> None:
        self.boot()
        call = self.rt.call
        self.assertEqual(call(RULES, "bz_get_apex_perk_price", "grenadier"), 10000)
        self.assertEqual(call(RULES, "bz_get_item_display_name", "apex", "grenadier"), "Grenadier")
        self.assertEqual([call(RULES, "bz_get_max_grenades", g) for g in (False, True)], [4, 8])
        self.assertEqual([call(RULES, "bz_get_portal_max_charges", g) for g in (False, True)], [2, 4])

    def test_thrown_grenade_table_matches_the_stock_weapon_files(self) -> None:
        self.boot()
        expected = {
            "stielhandgranate": ("frag", 4, 8, 256, 512, 50),
            "bz_pap_cluster_grenade": ("frag", 4, 8, 256, 512, 50),
            "zombie_cymbal_monkey": ("monkey", 3, 6, 100, 200, 450),
            "molotov": ("molotov", 4, 8, 200, 400, 40),
        }
        for weapon, row in expected.items():
            s = self.rt.call(RULES, "bz_get_grenade_spec", weapon)
            self.assertEqual((s.pool, s.clip, s.cap, s.radius, s.ring_radius, s.edge_damage), row, weapon)
        for weapon in ("mine_bouncing_betty", "thompson", "bz_portal_grenade", "ray_gun", "m7_launcher", "", UNDEFINED):
            self.assertIs(self.rt.call(RULES, "bz_get_grenade_spec", weapon), UNDEFINED, str(weapon))

    def test_round_refill_is_half_the_doubled_cap(self) -> None:
        self.boot()
        for total, cap, after in ((0, 8, 4), (3, 8, 7), (4, 8, 8), (7, 8, 8), (8, 8, 8), (0, 6, 3), (5, 6, 6)):
            self.assertEqual(self.rt.call(RULES, "bz_calc_grenade_refill", total, cap), after)

    def test_ring_damage_is_double_the_stock_edge_hit(self) -> None:
        self.boot()
        # 2 x (50 edge + round 5 + a stock bonus roll of 250)
        self.assertEqual(self.rt.call(RULES, "bz_calc_grenadier_ring_damage", 50, 5, 250), 610)

    def test_cluster_doubles_damage_and_enemy_radius_but_not_the_self_radius(self) -> None:
        self.boot()
        base = self.rt.call(RULES, "bz_calc_cluster_grenade_damage", 25, 5240)
        gren = self.rt.call(RULES, "bz_calc_cluster_grenade_damage", 25, 5240, True)
        fields = ("primary_damage", "mini_damage", "primary_radius", "mini_radius", "primary_self_radius", "mini_self_radius")
        self.assertEqual([getattr(base, f) for f in fields], [6550, 3406, 256, 160, 256, 160])
        self.assertEqual([getattr(gren, f) for f in fields], [13100, 6812, 512, 320, 256, 160])


class TestGrenadierCapacity(GrenadierCase):
    def test_purchase_fills_eight_frags_behind_the_engine_clip_of_four(self) -> None:
        self.boot()
        self.buy("buy_apex:grenadier")
        self.assertEqual(self.owner.get_field("score"), 90000)
        self.assertEqual((self.owner.weapon_clips["stielhandgranate"], self.total()), (4, 8))
        self.assertEqual(self.rt.call(STATE, "bz_state_get_max_grenades", self.owner), 8)
        # Teammate: unchanged
        mate = self.players[1]
        self.tick(mate)
        self.assertEqual((mate.weapon_clips["stielhandgranate"], self.total(mate)), (2, 2))
        self.assertEqual(self.rt.call(STATE, "bz_state_get_max_grenades", mate), 4)

    def test_all_eight_can_be_thrown_and_no_ninth(self) -> None:
        self.boot()
        self.buy("buy_apex:grenadier")
        self.throw(8)
        self.assertEqual(self.total(), 0)
        self.tick()
        self.assertEqual(self.total(), 0)

    def test_specials_double_per_map_weapon(self) -> None:
        self.boot()
        self.give_grenades(self.owner, "zombie_cymbal_monkey", 3)
        self.buy("buy_apex:grenadier")
        self.assertEqual(self.total(weapon="zombie_cymbal_monkey", pool="monkey"), 6)
        # Picked up later (Mystery Box): full doubled capacity on the next monitor tick
        self.give_grenades(self.owner, "molotov", 4)
        self.tick()
        self.assertEqual(self.total(weapon="molotov", pool="molotov"), 8)
        self.assertEqual(self.total(), 8)

    def test_cluster_owner_gets_eight_frags_total_even_with_the_stock_award_frag(self) -> None:
        self.boot()
        self.owner.weapons.discard("stielhandgranate")
        self.owner.weapon_clips.pop("stielhandgranate")
        self.give_grenades(self.owner, "bz_pap_cluster_grenade", 1)
        self.buy("buy_apex:grenadier")
        self.assertEqual(self.total(weapon="bz_pap_cluster_grenade"), 8)
        # Stock re-gives a stielhandgranate each round to a player without one.
        self.give_grenades(self.owner, "stielhandgranate", 2)
        self.round_start()
        clips = self.owner.weapon_clips
        self.assertEqual(clips["bz_pap_cluster_grenade"] + self.total(), 8)

    def test_round_refill_is_four_frags_and_ignores_the_stock_award(self) -> None:
        for before, after in ((0, 4), (1, 5), (3, 7), (5, 8), (8, 8)):
            with self.subTest(before=before):
                self.boot()
                self.buy("buy_apex:grenadier")
                self.throw(8 - before)
                self.stock_award()
                self.round_start()
                self.assertEqual(self.total(), after)
                self.tick()
                self.assertEqual(self.total(), after)
                self.assertTrue(any(f"pool=frag;total={after};cap=8;reason=round" in e for e in self.events("GRENADIER_REFILL")))

    def test_non_owner_keeps_exactly_the_stock_award(self) -> None:
        self.boot()
        mate = self.players[1]
        for clip, after in ((0, 2), (1, 3), (2, 4), (4, 4)):
            mate.weapon_clips["stielhandgranate"] = clip
            self.stock_award(mate)
            self.round_start()
            self.assertEqual(self.total(mate), after)
        self.assertEqual(self.events("GRENADIER_REFILL"), [])

    def test_max_ammo_and_wall_buy_refill_to_the_doubled_cap(self) -> None:
        self.boot()
        self.give_grenades(self.owner, "zombie_cymbal_monkey", 3)
        self.buy("buy_apex:grenadier")
        self.throw(5)
        self.owner.weapon_clips["zombie_cymbal_monkey"] -= 2
        self.tick()
        self.rt.call(HOOKS, "bz_on_wall_buy", self.owner, "stielhandgranate", GscArray([0, 0, 0]), True)
        self.assertEqual(self.total(), 8)
        self.assertEqual(self.total(weapon="zombie_cymbal_monkey", pool="monkey"), 4, "a frag wall-buy refills frags only")
        self.throw(3)
        self.rt.call(PAP, "bz_grenadier_fill", self.owner, "max_ammo")
        self.assertEqual(self.total(), 8)
        self.assertEqual(self.total(weapon="zombie_cymbal_monkey", pool="monkey"), 6)
        mate = self.players[1]
        self.rt.call(HOOKS, "bz_on_wall_buy", mate, "stielhandgranate", GscArray([0, 0, 0]), True)
        self.assertEqual(self.total(mate), 2)

    def test_watchers_are_threaded_once_and_listen_for_throws_and_max_ammo(self) -> None:
        src = (MOD_ROOT / "maps" / "_bz_pap.gsc").read_text(encoding="latin1")
        for fn, wait in (("bz_grenadier_watch_throws", '"grenade_fire", grenade, weapon_name'),
                         ("bz_grenadier_watch_max_ammo", '"zmb_max_ammo"'), ("bz_grenadier_monitor", None)):
            body = re.search(rf"^{fn}\(.*?^\}}", src, re.M | re.S).group(0)
            self.assertIn('self endon( "disconnect" );', body)
            self.assertEqual(src.count(f"player thread {fn}();"), 1)
            if wait:
                self.assertIn(f"self waittill( {wait} );", body)

    def test_down_drops_the_reserve_and_rebuy_restores_it(self) -> None:
        self.boot()
        self.buy("buy_apex:grenadier")
        self.rt.call(HOOKS, "bz_on_player_downed", self.owner)
        self.assertFalse(self.rt.call(STATE, "bz_state_has_apex", self.owner, "grenadier"))
        self.owner.weapon_clips["stielhandgranate"] = 1
        self.tick()
        self.assertEqual(self.total(), 1)
        self.buy("buy_apex:grenadier")
        self.assertEqual(self.total(), 8)

    def test_portal_grenade_charges_double_and_refill_half_once_per_round(self) -> None:
        self.boot(elements=True)
        o = self.owner
        o.set_field("bz_owns_portal_grenade", True)
        o.set_field("bz_portal_charges", 0)
        charges = lambda p=o: self.rt.call(STATE, "bz_state_get_portal_charges", p)  # noqa: E731
        self.buy("buy_apex:grenadier")
        self.assertEqual(charges(), 4)
        self.assertEqual(o.weapon_clips["bz_portal_grenade"], 2)  # engine clip of 2, charges are the count
        for _ in range(4):
            self.assertTrue(self.rt.call(STATE, "bz_state_try_consume_portal_charge", o))
        self.round_start(6)  # perks and special weapons both run the round-start state
        self.assertEqual(charges(), 2)
        self.round_start(7)
        self.assertEqual(charges(), 4)
        o.set_field("bz_portal_charges", 1)
        self.rt.call(SPECIAL, "bz_special_on_max_ammo", o)
        self.assertEqual(charges(), 4)
        # Losing Grenadier drops the extra charges; everyone else keeps 2 and the full round refill.
        self.rt.call(HOOKS, "bz_on_player_downed", o)
        self.assertEqual(charges(), 2)
        mate = self.players[1]
        mate.set_field("bz_owns_portal_grenade", True)
        mate.set_field("bz_portal_charges", 0)
        self.round_start(8)
        self.assertEqual(charges(mate), 2)


class TestGrenadierBlast(GrenadierCase):
    def stock_hit(self, zombie, attacker, weapon="stielhandgranate", mod="MOD_GRENADE_SPLASH", hit=120, bonus=300) -> int:
        """One engine grenade hit (already applied) plus stock zombie_damage()'s bonus DoDamage."""
        before = zombie.get_field("health")
        zombie.set_field("health", before - hit)
        zombie.set_field("damagetaken", hit)
        zombie.set_field("damageweapon", weapon)
        self.rt.load_source_module(r"maps\stock_test", f"""
stock_damage( mod, hit_location, hit_origin, player )
{{
	if ( mod == "MOD_GRENADE" || mod == "MOD_GRENADE_SPLASH" )
	{{
		self DoDamage( {bonus}, self.origin, player );
		self.damagetaken = {bonus};
	}}
}}
install()
{{
	level.bz_prev_global_damage_func = ::stock_damage;
}}
""")
        self.rt.call(r"maps\stock_test", "install")
        self.rt.call_on(zombie, HOOKS, "bz_global_damage_wrapper", mod, "none", GscArray([0, 0, 0]), attacker)
        return before - zombie.get_field("health")

    def test_owner_grenades_deal_exactly_double_the_stock_hit_and_bonus(self) -> None:
        self.boot()
        mate = self.players[1]
        self.assertEqual(self.stock_hit(self.zombie(100), self.owner), 420)
        self.buy("buy_apex:grenadier")
        for weapon in ("stielhandgranate", "bz_pap_cluster_grenade", "zombie_cymbal_monkey", "molotov"):
            self.assertEqual(self.stock_hit(self.zombie(100), self.owner, weapon), 840, weapon)
        self.assertEqual(self.stock_hit(self.zombie(100), mate), 420)

    def test_other_weapons_and_damage_types_are_untouched(self) -> None:
        self.boot()
        self.buy("buy_apex:grenadier")
        for weapon, mod, dealt in (("thompson", "MOD_RIFLE_BULLET", 120), ("mine_bouncing_betty", "MOD_GRENADE_SPLASH", 420),
                                   ("ray_gun", "MOD_PROJECTILE_SPLASH", 120), ("m7_launcher", "MOD_GRENADE_SPLASH", 420),
                                   ("stielhandgranate", "MOD_IMPACT", 120)):
            self.assertEqual(self.stock_hit(self.zombie(100), self.owner, weapon, mod), dealt, weapon)

    def ring(self, weapon="stielhandgranate", player=None, roll=250):
        self.rt._rng.randint = lambda a, b: roll
        self.rt._rng.randrange = lambda *a: roll
        spec = self.rt.call(RULES, "bz_get_grenade_spec", weapon)
        return self.rt.call(PAP, "bz_grenadier_detonate", player or self.owner, GscArray([0, 0, 0]), weapon, spec)

    def test_ring_hits_only_between_r_and_2r_and_credits_the_owner(self) -> None:
        self.boot()
        self.buy("buy_apex:grenadier")
        zombies = {d: self.zombie(d) for d in (100, 256, 257, 512, 513)}
        self.assertEqual(self.ring(), 2)
        dealt = {d: 5000 - z.get_field("health") for d, z in zombies.items()}
        self.assertEqual(dealt, {100: 0, 256: 0, 257: 610, 512: 610, 513: 0})
        self.assertIs(zombies[512].damage_events[0]["attacker"], self.owner)
        event = self.events("GRENADIER_BLAST")[-1]
        self.assertIn("weapon=stielhandgranate;radius=256;ring_radius=512;ring_hits=2;ring_damage=610", event)

    def test_monkey_ring_uses_its_own_radius_and_edge(self) -> None:
        self.boot()
        self.buy("buy_apex:grenadier")
        near, far, out = self.zombie(90), self.zombie(150), self.zombie(250)
        self.assertEqual(self.ring("zombie_cymbal_monkey"), 1)
        self.assertEqual([5000 - z.get_field("health") for z in (near, far, out)], [0, 1410, 0])

    def test_ring_never_stacks_on_a_zombie_the_stock_blast_just_hit(self) -> None:
        self.boot()
        self.buy("buy_apex:grenadier")
        edge = self.zombie(260)  # the engine measures to the body, so it can hit past 256
        self.rt.sim_time_ms = 10000
        self.assertEqual(self.stock_hit(edge, self.owner), 840)
        self.rt.sim_time_ms = 10100
        self.assertEqual(self.ring(), 0)
        self.assertEqual(edge.get_field("health"), 5000 - 840)
        self.rt.sim_time_ms = 12000
        self.assertEqual(self.ring(), 1)

    def test_ring_is_blocked_by_walls_and_skipped_without_grenadier(self) -> None:
        self.boot()
        z = self.zombie(300)
        self.assertEqual(self.ring(), 0)
        self.buy("buy_apex:grenadier")
        self.rt.bullet_trace_fn = lambda start, end: {"fraction": 0.4, "position": end}
        self.assertEqual(self.ring(), 0)
        self.assertEqual(z.get_field("health"), 5000)
        self.assertEqual(self.ring(player=self.players[1]), 0)

    def test_ring_roll_follows_the_maps_own_stock_grenade_bonus(self) -> None:
        """Der Riese adds 100-499; the other maps' randomint( 100, 500 ) reads only its first argument."""
        for map_name, low, high in (("nazi_zombie_factory", 100, 500), ("nazi_zombie_prototype", 0, 100),
                                    ("nazi_zombie_asylum", 0, 100), ("nazi_zombie_sumpf", 0, 100)):
            self.boot(map_name=map_name)
            self.buy("buy_apex:grenadier")
            for _ in range(40):
                z = self.zombie(300)
                spec = self.rt.call(RULES, "bz_get_grenade_spec", "stielhandgranate")
                self.rt.call(PAP, "bz_grenadier_detonate", self.owner, GscArray([0, 0, 0]), "stielhandgranate", spec)
                roll = (5000 - z.get_field("health")) // 2 - 55
                self.assertTrue(low <= roll < high, f"{map_name}: {roll}")
                self.rt.ai_enemies.clear()

    def test_self_damage_stays_stock_and_only_blast_shield_blocks_it(self) -> None:
        self.boot()
        self.buy("buy_apex:grenadier")
        zom = self.zombie(0)
        args = (self.owner, self.owner, 60, 0, "MOD_GRENADE_SPLASH", "stielhandgranate", GscArray([0, 0, 0]),
                GscArray([1, 0, 0]), "none", 0, 0)
        self.assertEqual(self.rt.call_on(self.owner, HOOKS, "bz_player_damage_override", *args), 60)
        self.owner.set_field("origin", GscArray([100, 0, 0]))
        self.ring()
        self.assertEqual(self.owner.damage_events, [])  # the ring pass never hurts its owner
        self.buy("buy_apex:blast_shield")
        self.assertEqual(self.rt.call_on(self.owner, HOOKS, "bz_player_damage_override", *args), 0)
        self.assertTrue(zom)

    def test_cluster_blast_reaches_twice_as_far_with_the_self_damage_unchanged(self) -> None:
        self.boot()
        self.owner.set_field("bz_pap_cluster", True)
        self.owner.set_field("origin", GscArray([0, 300, 0]))  # outside the base self radius
        z = self.zombie(340, health=50000)
        detonate = lambda: self.rt.call(PAP, "bz_pap_detonate_cluster", self.owner, GscArray([0, 0, 0]), "bz_pap_cluster_grenade")  # noqa: E731
        self.rt.level.set_field("zombie_health", 5240)
        detonate()
        self.assertEqual(z.damage_events, [])
        self.buy("buy_apex:grenadier")
        res = detonate()
        self.assertEqual((res.primary_damage, res.primary_radius, res.mini_radius), (13100, 512, 320))
        self.assertEqual(z.damage_events[0]["damage"], 13100)
        self.assertEqual(self.owner.damage_events, [])


class TestGrenadierIsolationHudMenuAndCarryover(GrenadierCase):
    def test_classic_mode_sells_and_changes_nothing(self) -> None:
        self.boot(bz=False)
        self.rt.call(HOOKS, "bz_on_menu_response", self.owner, "bz_station_perks", "buy_apex:grenadier")
        self.round_start()
        self.rt.call(HOOKS, "bz_on_wall_buy", self.owner, "stielhandgranate", GscArray([0, 0, 0]), True)
        self.assertEqual(self.owner.get_field("score"), 100000)
        self.assertEqual(self.total(), 2)
        self.assertEqual([e for e in self.rt.emitted_events if "GRENADIER" in e], [])

    def test_icon_material_is_the_only_new_one_and_shows_on_purchase(self) -> None:
        self.boot()
        self.buy("buy_apex:grenadier")
        icon = self.owner.get_field("perk_hud")["bz_apex_grenadier"]
        self.assertEqual(icon.shader_history[-1][0], "bz_icon_apex_grenadier")
        self.rt.call(HOOKS, "bz_on_player_downed", self.owner)
        self.assertIs(self.owner.get_field("perk_hud")["bz_apex_grenadier"], UNDEFINED)
        self.assertEqual([m for m in bz_models.ALL_CUSTOM_MATERIALS if "grenadier" in m], ["bz_icon_apex_grenadier"])
        self.assertIn("bz_icon_apex_grenadier", bz_models.HUD_ICON_MATERIALS)
        self.assertIn('PrecacheShader( "bz_icon_apex_grenadier" );', (MOD_ROOT / "maps" / "_bz_perks.gsc").read_text())

    def test_perk_station_apex_column_fits_five_rows(self) -> None:
        menu = MENU.read_text(encoding="ascii")
        self.assertIn('scriptMenuResponse "buy_apex:grenadier";', menu)
        self.assertIn('dvarString( "ui_bz_apex_grenadier" )', menu)
        rects = {}
        for m in re.finditer(r'name\s+"((?:btn|desc|stat)_apex_\w+|bz_perks_footer_bg)".*?rect\s+(\d+) (\d+) (\d+) (\d+)', menu, re.S):
            rects[m.group(1)] = tuple(map(int, m.groups()[1:]))
        rows = sorted((r for n, r in rects.items() if n.startswith("btn_apex_")), key=lambda r: r[1])
        self.assertEqual(len(rows), 5)
        for above, below in zip(rows, rows[1:]):
            self.assertLessEqual(above[1] + above[3], below[1])
        self.assertLessEqual(rows[-1][1] + rows[-1][3], rects["bz_perks_footer_bg"][1])
        for name, (_x, y, _w, h) in rects.items():
            if name.startswith(("desc_apex_", "stat_apex_")):
                _bx, by, _bw, bh = rects["btn_" + name.split("_", 1)[1]]
                self.assertTrue(by <= y and y + h <= by + bh, name)

    def test_grenadier_round_trips_and_reapplies_on_the_next_stage(self) -> None:
        self.boot()
        self.buy("buy_apex:grenadier")
        raw = self.rt.call(BRIDGE, "encode_perks_record", self.owner)
        self.assertEqual(raw, "-|-|gr")
        self.assertEqual(self.rt.call(BRIDGE, "parse_perks_record", raw).apex.to_list(), ["grenadier"])
        # The restore path: set the flag, then bz_perks_apply_apex_perk() on the fresh Stage loadout.
        mate = self.players[1]
        mate.set_field("bz_owns_portal_grenade", True)
        mate.set_field("bz_portal_charges", 2)
        mate.get_field("bz_apex_perks").set_item("grenadier", True)
        self.rt.call(PERKS, "bz_perks_apply_apex_perk", mate, "grenadier")
        self.assertEqual(self.total(mate), 8)
        self.assertEqual(self.rt.call(STATE, "bz_state_get_portal_charges", mate), 4)


if __name__ == "__main__":
    unittest.main()
