"""Lucky: Perk Station purchase, HUD icon, and +25% / +50% powerup drops over forced kills (#132).

Control: before buying, ``roll_drops`` runs forced kills through the live patched stock
``powerup_drop()``. Every kill with the score-threshold flag set drops, and the plain kill after it
drops at the stock 3%. Act: buy Lucky, then Lucky II, with real F and clicks, and repeat.
Assert: the extra drops land on the plain kills and stay near 25% / 50% of the flagged drops.

The drop point is open floor, over 200u from the player, so nothing is picked up. Each batch's
powerups time out by themselves (about 27 s) before the next one, to bound the entity count. Der Riese
runs slower than real time on the rig, so waits and the scenario limit are generous. Two of 160 drops
can be missing (158-160 seen live), so the floor is 95%.
"""

import time

import _common as common
import _lucky
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="lucky_drop_rate",
    title="Lucky: Station buys, icon, and +25% / +50% drop rate over forced kills",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=1800.0,
)

BATCH = 40
BATCHES = 4
DROP_AT = (120, -380, 1)  # open floor, away from the kiosks and the player
POWERUP_TIMEOUT_S = 40.0


def measure(ctx, label: str) -> float:
    """Extra drops per stock (flagged) drop."""
    common.stand_at(ctx, common.FACTORY_OPEN_FLOOR)
    flagged = plain = 0
    for _ in range(BATCHES):
        reply = ctx.send("roll_drops {} {} {} {}".format(BATCH, *DROP_AT))
        result = ctx.wait_trace(reply, timeout_s=BATCH * 3.0 + 30.0)
        flagged += int(result["flagged"])
        plain += int(result["plain"])
        time.sleep(POWERUP_TIMEOUT_S)
    ctx.require(f"{label}_every_flagged_kill_drops", flagged >= 0.95 * BATCH * BATCHES, str(flagged))
    common.record(ctx, f"{label}_drops", {"flagged": flagged, "plain": plain})
    return plain / flagged


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=_lucky.FUNDS)
        ctx.require("fresh_spawn_no_icons", ctx.probe("hud").get("icons") == "0", "icons on a fresh spawn")

    with ctx.step("control_stock_rate"):
        stock = measure(ctx, "stock")
        ctx.require("stock_extra_rate", stock <= 0.08, f"{stock:.3f} (3% roll expected)")

    with ctx.step("act_lucky"):
        ctx.send(f"points {_lucky.FUNDS}")
        score = _lucky.buy_tier_1(ctx)
        lucky = measure(ctx, "lucky")
        # 160 flagged drops at 25%, plus the 3% roll: about 45 extra, 3 sigma is 10 points.
        ctx.require("lucky_bonus_rate", 0.17 <= lucky <= 0.39, f"{lucky:.3f}")

    with ctx.step("act_lucky_two"):
        ctx.send(f"points {score}")
        _lucky.buy_tier_2(ctx, score)
        lucky_two = measure(ctx, "lucky_two")
        ctx.require("lucky_two_bonus_rate", 0.40 <= lucky_two <= 0.67, f"{lucky_two:.3f}")
        ctx.capture("lucky_two_full_frame")
