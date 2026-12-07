"""Diagnostic (explicit only, #252): does a held Use at the Nacht starting-room stock Kar98k wall buy charge?

Fresh solo Enhanced Nacht with 500 points. Walks the same wall line the passing companion scenario
uses (y=242, facing yaw 180, x approaching the Kar98k near (-206, 242)). At each stop it records the
closest wall, whether the engine's stock trigger fired (``wall_use`` ``last_stock_use`` changes: the
staged ``weapon_spawn_think`` stamps it right after ``waittill("trigger")``, before any gate), the HUD
score and the weapon inventory. Per stop it tries one 2.0 s hold of real F, then one 0.25 s tap of
real F, and stops at the first confirmed debit with Kar98k in hand. Read-only probes only; the
purchase itself is the stock path under test.
"""

import time

import _common as common
from waw_harness.scenarios import Scenario

LINE_Y, LINE_Z, LINE_YAW = 242, 1, 180
X_STOPS = (-116, -132, -148, -164, -180, -196)
HOLD_S, TAP_S = 2.0, 0.25

SCENARIO = Scenario(
    id="playerbot_kar98k_diag",
    title="Diagnostic: held Use vs tap at the Nacht starting-room stock Kar98k wall buy (#252)",
    map_name="nazi_zombie_prototype",
    dvars=common.ENHANCED_DVARS, launch_cmd="+map", fresh_boot=True,
    explicit_only=True, tiers=(), timeout_s=420,
)


def _score(ctx) -> int:
    return int(ctx.probe("hud")["score"])


def _weapons(ctx) -> list[str]:
    return ctx.probe("weapons")["weapons"].split(",")


def _trial(ctx, x: int, mode: str, seconds: float) -> dict:
    common.stand_at(ctx, (x, LINE_Y, LINE_Z), LINE_YAW)
    common.settle(ctx)
    before_wall = ctx.probe("wall_use")
    before_score, before_weapons = _score(ctx), _weapons(ctx)
    ctx.capture(f"x{abs(x)}_{mode}_before")
    ctx.refocus()
    ctx.input.press("f", seconds)
    time.sleep(1.0)
    after_wall = ctx.probe("wall_use")
    after_score, after_weapons = _score(ctx), _weapons(ctx)
    row = {
        "x": x, "mode": mode, "held_s": seconds,
        "wall": before_wall.get("wall"), "touching": before_wall.get("touching"),
        "trigger_fired": after_wall.get("last_stock_use") != before_wall.get("last_stock_use"),
        "score": f"{before_score}->{after_score}",
        "kar98k_in_hand": "kar98k" in after_weapons and "kar98k" not in before_weapons,
    }
    if row["kar98k_in_hand"] and after_score == before_score - 200:
        row["debit_200"] = True
    return row


def run(ctx):
    trials = []
    bought = False
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=500)
        ctx.require("starts_with_colt", "zombie_colt" in _weapons(ctx), str(_weapons(ctx)))
    for x in X_STOPS:
        with ctx.step(f"x{abs(x)}"):
            for mode, seconds in (("hold", HOLD_S), ("tap", TAP_S)):
                row = _trial(ctx, x, mode, seconds)
                trials.append(row)
                common.record(ctx, f"{mode}_x{abs(x)}", row)
                if row.get("debit_200"):
                    bought = True
                    break
        if bought:
            break
    common.record(ctx, "all_trials", trials)
    ctx.check("real_minus_200_debit_with_kar98k", bought, str(trials[-1] if trials else {}))
