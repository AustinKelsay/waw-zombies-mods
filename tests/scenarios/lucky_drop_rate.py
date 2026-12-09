"""Buy Apex Lucky at the Station and observe a bonus drop through the live patched drop path (#306).

The F11 test seam invokes the stock drop function for pairs of kills credited to the host:
one forced score-threshold drop and one plain kill. The log must contain an actual
LUCKY_BONUS_DROP, not just a stock random drop or a queued bonus. Twenty pairs give a
roughly 1 in 3,000 chance of no bonus roll even before the harness retry.
"""

import _common as common
import _lucky
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="lucky_drop_rate",
    title="Lucky: buy the 10,000-point Apex Perk at the Station and see a bonus drop",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=300.0,
)

PAIRS = 20
DROP_AT = (120, -380, 1)  # open floor, away from the kiosks and the player


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=_lucky.FUNDS)
        ctx.require("fresh_spawn_no_icons", ctx.probe("hud").get("icons") == "0", "icons on a fresh spawn")

    with ctx.step("buy_apex_lucky"):
        _lucky.buy_lucky(ctx)
        ctx.capture("lucky_owned")

    with ctx.step("scripted_kill_window"):
        common.stand_at(ctx, common.FACTORY_OPEN_FLOOR)
        cursor = ctx.tail.cursor()
        reply = ctx.send("roll_drops {} {} {} {}".format(PAIRS, *DROP_AT))
        result = ctx.wait_trace(reply, timeout_s=PAIRS * 3.0 + 30.0)
        ctx.tail.poll()
        bonus_drops = ctx.tail.events_since(cursor, "BZ_EVENT", "LUCKY_BONUS_DROP")
        common.record(ctx, "drops", dict(result))
        ctx.require("scripted_kill_count", int(result["kills"]) == PAIRS * 2, str(result))
        ctx.require("forced_drops", int(result["flagged"]) >= PAIRS - 1, str(result))
        ctx.require("lucky_bonus_drop", len(bonus_drops) > 0, f"{len(bonus_drops)} bonus drops in {PAIRS * 2} kills")
