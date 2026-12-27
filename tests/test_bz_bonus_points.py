"""Offline contracts for the Bonus Points Power-up (Base Zombies ADR-0014, #266).

Worked examples come from ADR-0014 and #266: every player, downed included, gets 50 points per round,
never under 500 or over 2,500 (round 1 and 10 pay 500, round 20 pays 1,000, rounds 50 and 80 pay 2,500),
whatever Double Points or a Broker would do to kill points. The stand-in stock script below keeps the
shape of each map's ``_zombiemode_powerups.gsc`` (init_powerups(), add_zombie_powerup(), the
powerup_grab() switch and Der Riese's teleporter special_drop_setup()); the build patch must find the
same anchors in all four.
"""

from __future__ import annotations

from pathlib import Path
import math
import re
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_mod  # noqa: E402
import generate_bz_weapon_models as bz_models  # noqa: E402
from waw_harness import bridge, logtail  # noqa: E402

from tests.waw_sim import BuiltinRegistry, FakePlayer, GscArray, GscRuntime, UNDEFINED  # noqa: E402

HOOKS = r"maps\_bz_hooks"
POWERUPS = r"maps\_bz_powerups"
CLASSES = r"maps\_bz_classes"
STOCK = r"maps\_zombiemode_powerups_bz_test"
MODEL = "bz_powerup_bonus_points"

# Stand-in for a stock _zombiemode_powerups.gsc: the stock functions the patch touches, verbatim in
# shape (Der Riese's version; Nacht, Verruckt and Shi No Numa have no carpenter and no
# special_drop_setup()).
STOCK_POWERUPS = """init()
{
	init_powerups();
}

init_powerups()
{
	if( !IsDefined( level.zombie_powerup_array ) )
	{
		level.zombie_powerup_array = [];
	}

	// Random Drops
	add_zombie_powerup( "nuke", 		"zombie_bomb",		&"ZOMBIE_POWERUP_NUKE", 			"misc/fx_zombie_mini_nuke" );
	add_zombie_powerup( "insta_kill", 	"zombie_skull",		&"ZOMBIE_POWERUP_INSTA_KILL" );
	add_zombie_powerup( "double_points","zombie_x2_icon",	&"ZOMBIE_POWERUP_DOUBLE_POINTS" );
	add_zombie_powerup( "full_ammo",  	"zombie_ammocan",	&"ZOMBIE_POWERUP_MAX_AMMO");
{carpenter}
	// Randomize the order
	randomize_powerups();

	level.zombie_powerup_index = 0;
	randomize_powerups();
}

randomize_powerups()
{
}

add_zombie_powerup( powerup_name, model_name, hint, fx )
{
	if( IsDefined( level.zombie_include_powerups ) && !IsDefined( level.zombie_include_powerups[powerup_name] ) )
	{
		return;
	}

	PrecacheModel( model_name );
	PrecacheString( hint );

	struct = SpawnStruct();

	if( !IsDefined( level.zombie_powerups ) )
	{
		level.zombie_powerups = [];
	}

	struct.powerup_name = powerup_name;
	struct.model_name = model_name;
	struct.weapon_classname = "script_model";
	struct.hint = hint;

	level.zombie_powerups[powerup_name] = struct;
	level.zombie_powerup_array[level.zombie_powerup_array.size] = powerup_name;
}

include_zombie_powerup( powerup_name )
{
	if( !IsDefined( level.zombie_include_powerups ) )
	{
		level.zombie_include_powerups = [];
	}

	level.zombie_include_powerups[powerup_name] = true;
}

powerup_grab()
{
	self endon ("powerup_timedout");
	self endon ("powerup_grabbed");

	while (isdefined(self))
	{
		players = get_players();

		for (i = 0; i < players.size; i++)
		{
			if (distance (players[i].origin, self.origin) < 64)
			{
				switch (self.powerup_name)
				{
				case "nuke":
					level thread nuke_powerup( self );
					break;
				case "full_ammo":
					level thread full_ammo_powerup( self );
					break;
				default:
					println ("Unrecognized poweup.");
					break;
				}
			}
		}
		wait 0.1;
	}
}

powerup_wobble()
{
}

powerup_timeout()
{
}
{special}"""
CARPENTER = '\tadd_zombie_powerup( "carpenter",  	"zombie_carpenter",	&"ZOMBIE_POWERUP_MAX_AMMO");\n'
SPECIAL = """
special_drop_setup()
{
	switch ( powerup )
	{
	// Don't need to do anything special
	case "nuke":
	case "insta_kill":
	case "double_points":
	case "carpenter":
		break;
	default:	// "nothing"
		is_powerup = false;
	}
}
"""


def stock_source(*, factory: bool = True, newline: str = "\n") -> str:
    text = STOCK_POWERUPS.replace("{carpenter}", CARPENTER if factory else "").replace("{special}", SPECIAL if factory else "")
    return text.replace("\n", newline)


def patched_source(*, factory: bool = True) -> str:
    return build_mod.inject_extra_powerup_hooks(stock_source(factory=factory).encode("latin1"), "test").decode("latin1")


def runnable(text: str) -> str:
    """The offline simulator has no switch statement: stub out the two switch functions."""
    for name in ("powerup_grab", "special_drop_setup"):
        span = build_mod._function_span(text, re.compile(rf"^{name}\s*\(\s*\)\s*\{{", re.MULTILINE))
        if span is not None:
            text = text[: span[0]] + f"{name}()\n{{\n" + text[span[1]:]
    return text


def _engine_doubles(log: dict):
    def functions(rt, name, args, line):
        if name == "precachestring":
            log.setdefault("strings", []).append(args[0])
            return True, None
        return False, None

    def methods(rt, receiver, method, args, line):
        if method.endswith("set_player_score_hud"):
            log.setdefault("score_hud", []).append(receiver.name)
            return True, None
        if method in ("setmodel", "playloopsound"):
            log.setdefault(method, []).append(args[0])
            return True, None
        return False, None

    return BuiltinRegistry(functions=functions, methods=methods)


class BonusPointsCase(unittest.TestCase):
    def boot(self, *, mode: str = "enhanced", players: int = 1, factory: bool = True, include_list: bool = True) -> GscRuntime:
        self.log: dict = {}
        rt = GscRuntime(MOD_ROOT, registries=(_engine_doubles(self.log),))
        if mode == "enhanced":
            for key in ("bz_enabled", "bz_perks_enabled", "bz_classes_enabled"):
                rt.dvars.set(key, "1")
        elif mode == "gauntlet":
            rt.dvars.set("gauntlet_enabled", "1")
        self.players = [FakePlayer(f"P{i}", ent_num=i) for i in range(players)]
        for i, p in enumerate(self.players):
            p.set_field("score", 500)
            p.set_field("score_total", 500)
            p.set_field("guid", str(i + 1))
            p.set_field("sessionstate", "playing")
            rt.players.append(p)
        zvars = GscArray()
        zvars.set_item("zombie_powerup_drop_max_per_round", 4)
        zvars.set_item("zombie_point_scalar", 1)
        zvars.set_item("zombie_timer_offset", 350)
        zvars.set_item("zombie_timer_offset_interval", 30)
        rt.level.set_field("zombie_vars", zvars)
        rt.level.set_field("powerup_drop_count", 0)
        rt.load_source_module(STOCK, runnable(patched_source(factory=factory)))
        if include_list:
            for name in ("nuke", "insta_kill", "double_points", "full_ammo") + (("carpenter",) if factory else ()):
                rt.call(STOCK, "include_zombie_powerup", name)
        if mode != "classic":
            # The level script runs bz_pre_init() before maps\_zombiemode::main() (inject_map_hooks).
            rt.call(HOOKS, "bz_pre_init")
        rt.call(STOCK, "init")
        if mode != "classic":
            # Stand-in for the stock score popup the patched module points at.
            hud_log = self.log.setdefault("score_hud", [])
            ptr = rt.register_py_callback("score_hud", lambda player: hud_log.append(player.name))
            rt.level.set_field("bz_powerup_score_hud_fn", ptr)
        self.rt = rt
        return rt

    def pool(self) -> list[str]:
        return self.rt.level.get_field("zombie_powerup_array").to_list()

    def events(self, event_type: str) -> list[dict[str, str]]:
        found = []
        for line in self.rt.emitted_events:
            m = logtail.EVENT_RE.search(line)
            if m and m.group(1) == "BZ_EVENT" and m.group(2) == event_type:
                found.append(logtail.parse_fields(m.group(3)))
        return found

    def scores(self) -> list[int]:
        return [p.get_field("score") for p in self.players]


class TestBonusPointsPayoutRule(unittest.TestCase):
    def test_fifty_points_a_round_clamped_to_500_and_2500(self) -> None:
        rt = GscRuntime(MOD_ROOT)
        for round_number, amount in ((1, 500), (9, 500), (10, 500), (11, 550), (20, 1000), (49, 2450),
                                     (50, 2500), (80, 2500), (0, 500)):
            with self.subTest(round=round_number):
                self.assertEqual(rt.call(POWERUPS, "bz_calc_bonus_points", round_number), amount)


class TestBonusPointsRegistration(BonusPointsCase):
    def test_enhanced_registers_one_equal_weight_entry_after_the_stock_five(self) -> None:
        self.boot()
        pool = self.pool()
        self.assertEqual(sorted(pool), sorted(["nuke", "insta_kill", "double_points", "full_ammo", "carpenter", "bonus_points"]))
        powerups = self.rt.level.get_field("zombie_powerups")
        entry = powerups.get_item("bonus_points")
        self.assertEqual(entry.get_field("model_name"), MODEL)
        self.assertIn(MODEL, self.rt.precached_models)
        self.assertIs(self.rt.level.get_field("zombie_include_powerups").get_item("bonus_points"), True)

    def test_every_map_shape_and_gauntlet_register_it(self) -> None:
        for mode, factory in (("enhanced", False), ("gauntlet", True), ("gauntlet", False)):
            with self.subTest(mode=mode, factory=factory):
                self.boot(mode=mode, factory=factory)
                self.assertEqual(self.pool().count("bonus_points"), 1)
                self.assertEqual(len(self.pool()), 6 if factory else 5)

    def test_classic_never_registers_it(self) -> None:
        for factory in (True, False):
            with self.subTest(factory=factory):
                self.boot(mode="classic", factory=factory)
                self.assertNotIn("bonus_points", self.pool())
                self.assertIs(self.rt.level.get_field("bz_drop_bonus_points_fn"), UNDEFINED)
                self.assertIs(self.rt.level.get_field("bz_powerup_force_drop_fn"), UNDEFINED)
                self.assertNotIn(MODEL, self.log.get("setmodel", []))


class TestBonusPointsGrab(BonusPointsCase):
    def grab(self) -> int:
        fn = self.rt.level.get_field("bz_powerup_grab_fn")
        self.assertIsNot(fn, UNDEFINED)
        self.rt._invoke_ptr(self.rt.level, fn, ["bonus_points", GscArray([0, 0, 0]), self.players[0]], 0)
        events = self.events("POWERUP")
        self.assertEqual(len(events), 1)
        return int(events[0]["amount"])

    def test_payout_at_rounds_1_10_20_50_80_reaches_every_player(self) -> None:
        for round_number, amount in ((1, 500), (10, 500), (20, 1000), (50, 2500), (80, 2500)):
            with self.subTest(round=round_number):
                self.boot(players=4)
                self.rt.level.set_field("round_number", round_number)
                self.assertEqual(self.grab(), amount)
                self.assertEqual(self.scores(), [500 + amount] * 4)
                self.assertEqual([p.get_field("score_total") for p in self.players], [500 + amount] * 4)
                # The stock "+N" score popup runs for each player.
                self.assertEqual(self.log["score_hud"], ["P0", "P1", "P2", "P3"])
                event = self.events("POWERUP")[0]
                self.assertEqual(event, {"id": "bonus_points", "amount": str(amount), "round": str(round_number), "players": "4"})

    def test_downed_players_are_paid_too(self) -> None:
        self.boot(players=2)
        self.rt.level.set_field("round_number", 20)
        self.rt.call(HOOKS, "bz_on_player_downed", self.players[1])
        self.players[1].set_field("sessionstate", "playing")
        self.grab()
        self.assertEqual(self.scores(), [1500, 1500])

    def test_double_points_and_broker_do_not_change_it(self) -> None:
        self.boot(players=2)
        self.rt.level.set_field("round_number", 20)
        broker, ally = self.players
        for p in self.players:
            p.set_field("score", 50000)
            p.set_field("origin", GscArray([0, 0, 0]))
        self.rt.call(HOOKS, "bz_on_menu_response", broker, "bz_station_class", "buy_class:broker")
        self.rt.level.get_field("zombie_vars").set_item("zombie_point_scalar", 2)
        # Control: the same Broker's kill points are multiplied.
        self.assertGreater(self.rt.call(HOOKS, "bz_points_modify", broker, 100, "kill"), 100)
        before = self.scores()
        self.assertEqual(self.grab(), 1000)
        self.assertEqual([after - b for after, b in zip(self.scores(), before)], [1000, 1000])

    def test_text_in_the_stock_powerup_slot(self) -> None:
        self.boot()
        self.rt.level.set_field("round_number", 20)
        self.grab()
        # The text runs on its own thread; run it with waits as no-ops.
        self.rt.legacy_noop_async = True
        self.rt.call(POWERUPS, "bz_bonus_points_show_text", 1000)
        hud = self.rt.hud_elems[-1]
        self.assertEqual(hud.current_text, "BONUS POINTS +1000")
        self.assertEqual((hud.get_field("font"), hud.get_field("fontscale")), ("objective", 2))
        self.assertEqual((hud.get_field("alignx"), hud.get_field("horzalign"), hud.get_field("vertalign")), ("center", "center", "top"))
        self.assertEqual(hud.get_field("y"), 270)  # slid up from 290 (350 - 2 x 30), as stock Max Ammo
        self.assertTrue(hud.get_field("destroyed"))
        self.assertEqual(self.rt.live_hud_elems, [])
        self.assertTrue(hud.current_text.isascii())

    def test_stage_clear_freezes_both_balances_and_clears_the_popup(self) -> None:
        self.boot(mode="gauntlet", players=2)
        self.rt.call(HOOKS, "bz_init")
        self.assertEqual(self.grab(), 500)
        watchers = {args[0]: name for _, name, args in self.rt.thread_intents
                    if name.endswith("bz_powerups_watch_end")}
        self.assertEqual(set(watchers), {"gauntlet_stage_clear", "gauntlet_run_wipe", "end_game"})

        def stage_clear(receiver, name, args):
            if name == "wait" and args[0] == 0.5:
                self.rt.call(POWERUPS, watchers["gauntlet_stage_clear"], "gauntlet_stage_clear")
                self.assertEqual(self.rt.live_hud_elems, [])

        self.rt.async_driver = stage_clear
        self.rt.call(POWERUPS, "bz_bonus_points_show_text", 500)
        # A pickup during the banner cannot change a balance already saved for the next map.
        self.rt.call(POWERUPS, "bz_powerups_on_grab", "bonus_points", GscArray([0, 0, 0]), self.players[1])
        self.assertEqual(self.scores(), [1000, 1000])
        self.assertEqual([p.get_field("score_total") for p in self.players], [1000, 1000])
        self.assertEqual(len(self.events("POWERUP")), 1)

    def test_other_names_pay_nothing(self) -> None:
        self.boot()
        fn = self.rt.level.get_field("bz_powerup_grab_fn")
        self.rt._invoke_ptr(self.rt.level, fn, ["nuke", GscArray([0, 0, 0]), self.players[0]], 0)
        self.assertEqual(self.scores(), [500])
        self.assertEqual(self.events("POWERUP"), [])


class TestForcedDrop(BonusPointsCase):
    def test_drops_one_after_the_round_cap_without_using_it(self) -> None:
        self.boot()
        self.rt.level.set_field("round_number", 12)
        self.rt.level.set_field("powerup_drop_count", 4)
        drop = self.rt.call(POWERUPS, "bz_drop_bonus_points", GscArray([10, 20, 0]))
        self.assertIsNot(drop, UNDEFINED)
        self.assertEqual(drop.get_field("powerup_name"), "bonus_points")
        self.assertEqual(self.log["setmodel"], [MODEL])
        self.assertEqual(self.log["playloopsound"], ["spawn_powerup_loop"])
        self.assertEqual(list(drop.get_field("origin").to_list()), [10, 20, 40])
        self.assertEqual(self.rt.level.get_field("powerup_drop_count"), 4)
        threads = [name for receiver, name, _ in self.rt.thread_intents if receiver is drop]
        self.assertEqual(sorted(threads), ["powerup_grab", "powerup_timeout", "powerup_wobble"])
        self.assertEqual(self.events("POWERUP_DROP"), [{"id": "bonus_points", "forced": "1", "round": "12", "round_drops": "4", "cap": "4"}])

    def test_level_pointer_is_the_same_function_for_other_modules(self) -> None:
        self.boot()
        fn = self.rt.level.get_field("bz_drop_bonus_points_fn")
        drop = self.rt._invoke_ptr(self.rt.level, fn, [GscArray([0, 0, 0])], 0)
        self.assertEqual(drop.get_field("powerup_name"), "bonus_points")

    def test_classic_drops_nothing(self) -> None:
        self.boot(mode="classic")
        self.assertIs(self.rt.call(POWERUPS, "bz_drop_bonus_points", GscArray([0, 0, 0])), UNDEFINED)
        self.assertNotIn("setmodel", self.log)


class TestStockPatch(unittest.TestCase):
    def test_grab_case_sits_in_the_switch_before_default(self) -> None:
        patched = patched_source()
        grab = patched[patched.index("powerup_grab()") : patched.index("powerup_wobble()")]
        case = grab.index('case "bonus_points":')
        self.assertLess(grab.index('case "full_ammo":'), case)
        self.assertLess(case, grab.index("default:"))
        self.assertIn("level thread [[ level.bz_powerup_grab_fn ]]( self.powerup_name, self.origin, players[i] );", grab)

    def test_registration_runs_before_the_first_shuffle(self) -> None:
        init = patched_source().split("init_powerups()\n{")[1].split("randomize_powerups()\n{")[0]
        self.assertLess(init.index("bz_register_extra_powerups();"), init.index("randomize_powerups();"))
        self.assertLess(init.index('"full_ammo"'), init.index("bz_register_extra_powerups();"))
        self.assertEqual(init.count("bz_register_extra_powerups();"), 1)

    def test_der_riese_teleporter_drop_treats_it_as_a_plain_powerup(self) -> None:
        patched = patched_source()
        special = patched[patched.index("special_drop_setup()") :]
        group = special[special.index('case "nuke":') : special.index("break;")]
        self.assertIn('case "bonus_points":', group)
        self.assertNotIn("special_drop_setup", patched_source(factory=False))

    def test_keeps_line_endings_and_fails_on_unknown_stock_text(self) -> None:
        for newline in ("\n", "\r\n"):
            out = build_mod.inject_extra_powerup_hooks(stock_source(newline=newline).encode("latin1"), "test").decode("latin1")
            self.assertEqual(out.count("\r\n"), out.count("\n") if newline == "\r\n" else 0)
        for needle, repl in (("init_powerups()\n{", "x"), ("randomize_powerups();", ""), ("default:", "x"),
                             ('case "nuke":\n\tcase "insta_kill":', 'case "insta_kill":')):
            broken = stock_source()
            if needle == "randomize_powerups();":
                init = broken.split("randomize_powerups()\n{")[0]
                broken = init.replace(needle, repl) + broken[len(init):]
            else:
                broken = broken.replace(needle, repl, 1)
            broken = broken.encode("latin1")
            with self.subTest(needle=needle), self.assertRaises(ValueError):
                build_mod.inject_extra_powerup_hooks(broken, "test")

    def test_build_applies_it_to_every_map_after_the_drop_hooks(self) -> None:
        import inspect

        source = inspect.getsource(build_mod)
        drop = "            powerups_patched = inject_powerup_drop_hooks(powerups_patched, map_name)\n"
        extra = "            powerups_patched = inject_extra_powerup_hooks(powerups_patched, map_name)\n"
        self.assertEqual(source.count(drop + extra), 1)


class TestBonusPointsBudgets(unittest.TestCase):
    def test_module_adds_no_cross_file_references(self) -> None:
        code = (MOD_ROOT / "maps" / "_bz_powerups.gsc").read_text(encoding="latin1")
        code = "\n".join(line.split("//", 1)[0] for line in code.splitlines())
        self.assertIsNone(re.search(r"maps\\\w+::", code))
        self.assertTrue((MOD_ROOT / "maps" / "_bz_powerups.gsc").read_bytes().isascii())
        hooks = (MOD_ROOT / "maps" / "_bz_hooks.gsc").read_text(encoding="latin1")
        self.assertIn("maps\\_bz_powerups::bz_powerups_register( bz_box_api() );", hooks)
        self.assertIn("rawfile,maps/_bz_powerups.gsc", (MOD_ROOT / "mod.csv").read_text(encoding="latin1"))

    def test_telemetry_parses_in_the_harness(self) -> None:
        line = "BZ_EVENT|POWERUP|id=bonus_points;amount=1000;round=20;players=1"
        m = logtail.EVENT_RE.search(line)
        self.assertEqual((m.group(1), m.group(2)), ("BZ_EVENT", "POWERUP"))
        self.assertEqual(logtail.parse_fields(m.group(3))["amount"], "1000")

    def test_agent_verbs_are_in_the_bridge_vocabulary(self) -> None:
        self.assertIn("drop_bonus_points", bridge.ARRANGE_VERBS)
        self.assertIn("powerups", bridge.PROBE_KINDS)


class TestBonusPointsModel(unittest.TestCase):
    def setUp(self) -> None:
        self.mesh = next(m for m in bz_models.build_all_meshes() if m.name == MODEL)

    def test_listed_rigid_tag_origin_and_staged(self) -> None:
        self.assertEqual(bz_models.BONUS_POINTS_POWERUP_XMODEL, MODEL)
        self.assertEqual(bz_models.ALL_CUSTOM_XMODELS[-1], MODEL)
        self.assertEqual(self.mesh.model_type, "rigid")
        # The stock powerup_wobble() plays powerup_on on tag_origin.
        self.assertEqual([b.name for b in self.mesh.bones], ["tag_origin"])

    def test_adr_0007_contracts(self) -> None:
        specs = {s.name: s for s in bz_models.MATERIAL_SPECS}
        self.assertLessEqual(len(self.mesh.materials), 4)
        self.assertEqual({specs[m].material_type for m in self.mesh.materials}, {"model phong"})
        self.assertLessEqual(len(self.mesh.verts), 400)
        area: dict[str, float] = {}
        for f in self.mesh.faces:
            a, b, c = (self.mesh.verts[i][0] for i in (f.v0, f.v1, f.v2))
            n = bz_models.v_cross(bz_models.v_sub(b, a), bz_models.v_sub(c, a))
            area[self.mesh.materials[f.mat_idx]] = area.get(self.mesh.materials[f.mat_idx], 0.0) + 0.5 * math.sqrt(bz_models.v_dot(n, n))
        total = sum(area.values())
        self.assertLessEqual(area["mtl_bz_kiosk_brass"] / total, 0.10)
        self.assertGreaterEqual(area["mtl_bz_scrip_paper"] / total, 0.70)  # it reads as paper, not a strap

    def test_size_and_centre_suit_a_powerup(self) -> None:
        xs, ys, zs = (sorted(p[k] for p, _ in self.mesh.verts) for k in range(3))
        self.assertTrue(12.0 <= xs[-1] - xs[0] <= 16.0, xs[-1] - xs[0])
        self.assertTrue(5.0 <= zs[-1] - zs[0] <= 8.0, zs[-1] - zs[0])
        for axis in (xs, ys, zs):
            self.assertLess(abs((axis[-1] + axis[0]) / 2.0), 1.0)  # spins about its own centre

    def test_no_fx_and_one_new_material(self) -> None:
        self.assertIn("mtl_bz_scrip_paper", bz_models.ALL_CUSTOM_MATERIALS)
        self.assertNotIn("mtl_bz_scrip_paper", bz_models.EFFECT_MATERIALS)
        csv = (MOD_ROOT / "mod.csv").read_text(encoding="latin1")
        self.assertNotRegex(csv, r"(?m)^fx,")


if __name__ == "__main__":
    unittest.main()
