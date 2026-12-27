"""A single imported Wunderwaffe shot must finish every delayed arc, including kills past the frame limit."""

import time
from dataclasses import replace

import _box_union as box
import _common as common
import _tesla_fx as fx
import _tesla_sounds as tesla
from art_capture import game_ms, wait_until_ms

SCENARIO = replace(
    fx.scenario("prototype"),
    id="tesla_crowd_prototype",
    title="One Wunderwaffe bolt kills a full cluster on Nacht",
)

# Track all seven by name because stock spawns can be alive at the same time.
CLUSTER = [(100, 0), (180, -80), (180, -40), (180, 0), (180, 40), (180, 80), (240, 0)]
NAMES = ("target0", "target1", "target2", "target3", "target4", "walker", "crawler")


def run(ctx):
    with ctx.step("place_cluster"):
        tesla.arrange(ctx, "gauntlet", "prototype")
        lane = box.LANES["prototype"]
        for name, (distance, side) in zip(NAMES, CLUSTER):
            ctx.send("spawn_zombie_at {} {} {} {} 10000".format(*box.ahead(lane, distance, side), name))
        ctx.send("freeze_ai 1")
        ctx.send(f"face {lane.yaw} 4")
        before = ctx.probe("ai")
        ctx.require("cluster_ready", all(before.get(k, "-") != "-" for k in NAMES), str(before))
        ctx.capture("cluster")

    with ctx.step("check_delayed_kills"):
        ctx.refocus()
        cursor = ctx.tail.cursor()
        with ctx.input.hold_button(1):
            time.sleep(0.2)
        chain = ctx.wait_event("BZ_EVENT", "BOX_TESLA_CHAIN", since=cursor, timeout_s=12)
        common.record(ctx, "chain", chain.fields)
        ctx.require("all_targets_chained", int(chain.fields["hit"]) >= len(CLUSTER), chain.raw)
        wait_until_ms(ctx, game_ms(ctx) + 5000)
        ctx.require("single_bolt", box.held_clip(ctx) == tesla.CLIP - 1)
        after = ctx.probe("ai")
        ctx.capture("after_chain")
        ctx.require("no_survivors", all(after.get(k) == "-" for k in NAMES), str(after))
        box.require_clean_console(ctx)
