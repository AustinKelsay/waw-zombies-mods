"""Walk into the two Pack Leader rewards together and capture their overlapping display time."""

from dataclasses import replace

import _bonus_points as bonus
import _common as common
import _pack_leader as pack
from pap_perks_gauntlet_carryover import reserves
from waw_harness import capture, oracles

SCENARIO = replace(
    bonus.scenario("factory"),
    id="stacked_powerups_factory",
    title="Bonus Points and Max Ammo collected together on Der Riese",
    tiers=("nightly",),
)


def run(ctx):
    with ctx.step("place_both_drops"):
        common.arrange_solo(ctx, points=bonus.FUNDS)
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=0, timeout_s=90)
        ctx.send(f"set_round {bonus.ROUND}")
        (x, y, z), yaw = bonus.LANES["factory"]
        common.stand_at(ctx, (x, y, z), yaw=yaw, pitch=12)
        drained = ctx.send("drain_reserve").ack.fields
        ctx.require("empty_reserve", drained["stock"] == "0", str(drained))
        ctx.send(f"drop_powerup full_ammo {x} {y + 100} {z}")
        ctx.send("drop_bonus_points 100")
        for name in ("full_ammo", "bonus_points"):
            ctx.require(name + "_dropped", pack.wait_drops(ctx, name, True))
        ctx.capture("drops")
    with ctx.step("walk_into_both"):
        ctx.refocus()
        cursor = ctx.tail.cursor()
        with ctx.input.hold("w"):
            event = ctx.wait_event("BZ_EVENT", "POWERUP", since=cursor, id="bonus_points", timeout_s=10)
        frames = ctx.capture_burst("both_labels", 8, 0.18)
        ctx.require("bonus_paid", event.fields.get("amount") == str(bonus.PAYOUT), event.raw)
        ctx.require("max_ammo_grabbed", pack.wait_drops(ctx, "full_ammo", False))
        stock = reserves(ctx.probe("weapons"))
        common.record(ctx, "refilled", stock)
        ctx.require("max_ammo_refilled", stock[drained["weapon"]][0] > 0, str(stock))
        ctx.require("clean_console", not ctx.tail.fatal_errors(0))

    with ctx.step("separate_messages"):
        lines = {frame.label: oracles.powerup_text_lines(capture.read_png(frame.path)) for frame in frames}
        common.record(ctx, "text_rows", lines)
        ctx.require("two_lines_together", any(len(rows) == 2 for rows in lines.values()), str(lines))
