"""Offline contracts for keeping points through a down, a revive and a bleed-out (#385).

Stock ``player_reduce_points()`` takes ``penalty_downed_percent`` (5%) from a downed player, and
``player_died_penalty()`` takes ``penalty_no_revive_percent`` (10%) from every other living player
when someone bleeds out. Der Riese pays the reviver the downed player's loss, capped at 300. In
Enhanced Mode and the Gauntlet ``bz_init()`` sets both percentages to 0; Classic Mode never runs
``bz_init()`` and keeps the stock rules. Playtest 6's host went 9,718 -> 9,228 on a down.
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

import build_mod  # noqa: E402

from tests.waw_sim import BzGscRuntime, FakeDvarStore, FakePlayer, GscArray  # noqa: E402

HOOKS = r"maps\_bz_hooks"
SCORE = r"maps\_zombiemode_score_385"
MODES = {
    "classic": {"bz_enabled": "0"},
    "enhanced": {"bz_enabled": "1", "bz_perks_enabled": "1", "bz_classes_enabled": "1"},
    "gauntlet": {"gauntlet_enabled": "1", "bz_enabled": "1"},
}
# set_zombie_var( "penalty_no_revive_percent", 10, 100 ) and ( "penalty_downed_percent", 5, 100 ).
STOCK_NO_REVIVE = 0.10
STOCK_DOWNED = 0.05

# The shipped _zombiemode_score.gsc is Der Riese's (stage_mod_files). These three functions are
# copied verbatim from it; round_up_to_ten() is stock _zombiemode_utility's. The two stubs stand in
# for the score HUD and _utility's get_players().
STOCK_PENALTIES = """player_reduce_points( event, mod, hit_location )
{
	if( level.intermission )
	{
		return;
	}

	points = 0;

	switch( event )
	{
		case "no_revive_penalty":
			percent = level.zombie_vars["penalty_no_revive_percent"];
			points = self.score * percent;
			break;

		case "died":
			percent = level.zombie_vars["penalty_died_percent"];
			points = self.score * percent;
			break;

		case "downed":
			percent = level.zombie_vars["penalty_downed_percent"];;
			self notify("I_am_down");
			points = self.score * percent;

			self.score_lost_when_downed = round_up_to_ten( int( points ) );
			break;

		default:
			assertex( 0, "Unknown point event" );
			break;
	}

	points = self.score - round_up_to_ten( int( points ) );

	if( points < 0 )
	{
		points = 0;
	}

	self.score = points;

	self set_player_score_hud();
}

player_died_penalty()
{
	// Penalize all of the other players
	players = get_players();
	for( i = 0; i < players.size; i++ )
	{
		if( players[i] != self && !players[i].is_zombie )
		{
			players[i] player_reduce_points( "no_revive_penalty" );
		}
	}
}

player_downed_penalty()
{
	self player_reduce_points( "downed" );


}
"""
STOCK_ROUND_UP_TO_TEN = """round_up_to_ten( score )
{
	new_score = score - score % 10;
	if( new_score < score )
	{
		new_score += 10;
	}
	return new_score;
}
"""
STUBS = """set_player_score_hud()
{
}

get_players()
{
	return GetPlayers();
}
"""


def _function(text: str, name: str) -> str:
    """One top-level GSC function, comments dropped and whitespace collapsed."""
    text = text.replace("\r", "")
    # A definition, not a call: unindented calls in Shi No Numa's and Der Riese's main() start lines too.
    match = re.search(rf"^{name}\s*\([^;{{}}]*\)\s*\{{", text, re.MULTILINE)
    if match is None:
        raise AssertionError(f"{name}() not found")
    i = match.end() - 1
    depth = 0
    for j in range(i, len(text)):
        depth += {"{": 1, "}": -1}.get(text[j], 0)
        if depth == 0:
            break
    body = re.sub(r"//[^\n]*", "", text[match.start() : j + 1])
    return re.sub(r"\s+", " ", body).strip()


def _without_switch(source: str) -> str:
    """The offline simulator has no switch statement: rewrite player_reduce_points()'s as if / else if.

    Each case in this function ends in its only break, so the rewrite keeps the stock behaviour.
    """
    match = re.search(r"switch\( event \)\s*\{(?P<body>.*?)\n\t\}\n", source, re.DOTALL)
    assert match is not None
    arms = re.split(r"\n\t\t(case \"\w+\"|default):", match["body"])[1:]
    chain = []
    for label, body in zip(arms[::2], arms[1::2]):
        body = body.replace("break;", "").replace(";;", ";")
        cond = "else" if label == "default" else f"if ( event == {label[5:]} )"
        chain.append(f"{'else ' if chain and label != 'default' else ''}{cond}\n\t{{{body}\t}}\n")
    return source[: match.start()] + "\t".join(chain) + source[match.end() :]


def _stock_installed() -> bool:
    try:
        build_mod.resolve_stock_ff("nazi_zombie_factory", build_mod.DEFAULT_STEAM_GAME, build_mod.DEFAULT_TOOLS_ROOT)
    except FileNotFoundError:
        return False
    return True


class KeepPointsCase(unittest.TestCase):
    def boot(self, mode: str, map_name: str = "nazi_zombie_factory", scores: tuple[int, ...] = (9718,)) -> BzGscRuntime:
        dvars = FakeDvarStore()
        for key, value in MODES[mode].items():
            dvars.set(key, value)
        rt = BzGscRuntime(MOD_ROOT, dvars)
        rt.level.set_field("script", map_name)
        rt.level.set_field("intermission", False)
        zvars = GscArray()
        zvars.set_item("penalty_no_revive_percent", STOCK_NO_REVIVE)
        zvars.set_item("penalty_died_percent", 0)
        zvars.set_item("penalty_downed_percent", STOCK_DOWNED)
        rt.level.set_field("zombie_vars", zvars)
        self.players = []
        for i, score in enumerate(scores):
            player = FakePlayer("Host" if i == 0 else f"Guest{i}", ent_num=i)
            player.set_field("score", score)
            player.set_field("is_zombie", False)
            rt.players.append(player)
            self.players.append(player)
        rt.load_source_module(SCORE, _without_switch(STOCK_PENALTIES) + STOCK_ROUND_UP_TO_TEN + STUBS)
        # Stock _zombiemode main() runs init_levelvars() first; round_start() then calls bz_init().
        rt.call(HOOKS, "bz_init")
        self.rt = rt
        return rt

    def zvar(self, key: str):
        return self.rt.level.get_field("zombie_vars").get_item(key)


class TestPenaltyVars(KeepPointsCase):
    def test_enhanced_and_gauntlet_zero_both_penalties_and_classic_keeps_stock_on_all_four_maps(self) -> None:
        for map_name in build_mod.STOCK_MAPS:
            for mode in MODES:
                with self.subTest(map=map_name, mode=mode):
                    self.boot(mode, map_name)
                    stock = mode == "classic"
                    self.assertEqual(self.zvar("penalty_downed_percent"), STOCK_DOWNED if stock else 0)
                    self.assertEqual(self.zvar("penalty_no_revive_percent"), STOCK_NO_REVIVE if stock else 0)
                    # Stock already sets the death penalty to 0; nothing touches it.
                    self.assertEqual(self.zvar("penalty_died_percent"), 0)

    def test_zeroing_adds_no_cross_file_reference_and_survives_missing_vars(self) -> None:
        source = (MOD_ROOT / "maps" / "_bz_hooks.gsc").read_text(encoding="latin1")
        body = _function(source, "bz_zero_stock_point_penalties")
        self.assertNotRegex(body, r"maps\\")
        self.assertIn("bz_zero_stock_point_penalties();", _function(source, "bz_init"))
        rt = BzGscRuntime(MOD_ROOT, FakeDvarStore())
        rt.dvars.set("bz_enabled", "1")
        rt.call(HOOKS, "bz_zero_stock_point_penalties")  # no level.zombie_vars: no error, nothing made


class TestPointsThroughDownsAndBleedOuts(KeepPointsCase):
    def test_down_keeps_points_in_enhanced_and_gauntlet_and_takes_five_percent_in_classic(self) -> None:
        # Playtest 6 host-console.log: 9,718 -> 9,228 and 228 -> 208 on a down.
        for mode in MODES:
            for before, classic_after in ((9718, 9228), (228, 208)):
                with self.subTest(mode=mode, before=before):
                    self.boot(mode, scores=(before,))
                    host = self.players[0]
                    self.rt.call_on(host, SCORE, "player_downed_penalty")
                    stock = mode == "classic"
                    self.assertEqual(host.get_field("score"), classic_after if stock else before)
                    # Der Riese's player_revive_monitor() pays the reviver this, capped at 300.
                    self.assertEqual(host.get_field("score_lost_when_downed"), before - classic_after if stock else 0)

    def test_bleed_out_keeps_every_teammate_points_in_enhanced_and_gauntlet(self) -> None:
        for mode in MODES:
            with self.subTest(mode=mode):
                self.boot(mode, scores=(9718, 4321, 1500))
                guest = self.players[1]
                # zombify_player() (level.player_becomes_zombie on Nacht) charges every other living player.
                self.rt.call_on(guest, SCORE, "player_died_penalty")
                if mode == "classic":
                    self.assertEqual([p.get_field("score") for p in self.players], [8738, 4321, 1350])  # 971.8 rounds up to 980; 150
                else:
                    self.assertEqual([p.get_field("score") for p in self.players], [9718, 4321, 1500])


@unittest.skipUnless(_stock_installed(), "stock WaW fastfiles not installed")
class TestStockPenaltyPaths(unittest.TestCase):
    """Against the installed stock scripts: the rules these tests rely on hold on all four maps."""

    def stock(self, map_name: str, rel: str) -> str:
        return build_mod.extract_stock_script(
            map_name, rel, build_mod.DEFAULT_STEAM_GAME, build_mod.DEFAULT_TOOLS_ROOT
        ).decode("latin1")

    def test_shipped_score_script_matches_the_simulated_penalties(self) -> None:
        shipped = self.stock("nazi_zombie_factory", "maps/_zombiemode_score.gsc")
        for name in ("player_reduce_points", "player_died_penalty", "player_downed_penalty"):
            with self.subTest(fn=name):
                self.assertEqual(_function(shipped, name), _function(STOCK_PENALTIES, name))
        utility = self.stock("nazi_zombie_factory", "maps/_zombiemode_utility.gsc")
        self.assertEqual(_function(utility, "round_up_to_ten"), _function(STOCK_ROUND_UP_TO_TEN, "round_up_to_ten"))
        # The patched module still reaches the penalties unchanged (no hook on player_reduce_points).
        patched = build_mod.inject_zombiemode_score_hooks(shipped.encode("latin1")).decode("latin1")
        self.assertEqual(_function(patched, "player_reduce_points"), _function(STOCK_PENALTIES, "player_reduce_points"))

    def test_every_map_sets_stock_penalties_before_round_start_runs_bz_init(self) -> None:
        for map_name in build_mod.STOCK_MAPS:
            with self.subTest(map=map_name):
                stock = self.stock(map_name, "maps/_zombiemode.gsc")
                levelvars = _function(stock, "init_levelvars")
                self.assertIn('set_zombie_var( "penalty_no_revive_percent", 10, 100 );', levelvars)
                self.assertIn('set_zombie_var( "penalty_downed_percent", 5, 100 );', levelvars)
                main = _function(stock, "main")
                self.assertLess(main.index("init_levelvars();"), main.index("level thread round_start();"))
                self.assertIn("maps\\_zombiemode_score::player_downed_penalty();", _function(stock, "player_laststand"))
                self.assertIn("maps\\_zombiemode_score::player_died_penalty();", _function(stock, "zombify_player"))
                patched = build_mod.inject_zombiemode_hooks(stock.encode("latin1"), map_name).decode("latin1")
                self.assertIn(
                    "if ( maps\\_bz_hooks::bz_enabled() ) { maps\\_bz_hooks::bz_init(); }",
                    _function(patched, "round_start"),
                )


if __name__ == "__main__":
    unittest.main()
