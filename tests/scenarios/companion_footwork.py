"""Turn a hired Companion away from the trail, then backpedal to watch the recovery."""

import math

import _common as common
import _companion_visuals as visuals
import _matrix
from art_capture import game_ms, motion, wait_until_ms
from waw_harness.scenarios import Scenario


SCENARIO = Scenario(
    id="companion_footwork",
    title="Companion turns through backward, lateral and forward strides on Nacht",
    map_name="nazi_zombie_prototype",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=240.0,
)


def run(ctx):
    spots = _matrix.NACHT.stations
    with ctx.step("hire"):
        common.arrange_solo(ctx, points=50000, freeze=False)
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=0, timeout_s=120)
        ctx.send("freeze_ai 1")
        common.open_station(ctx, "arsenal", spots=spots)
        event = common.click_item(ctx, "arsenal", "btn_companion_hire", "hire", spots=spots)
        ctx.require("hired", event.fields.get("status") == "ok", event.raw)
        common.close_station(ctx)
        common.stand_at(ctx, (-40, 250, 1), yaw=0)
        wait_until_ms(ctx, game_ms(ctx) + 900)

    with ctx.step("follow"):
        # A warp places the Companion on a free side of the player. Face
        # away from the first breadcrumb whichever side was available.
        initial = ctx.probe("companions")
        x, y, _ = map(int, initial["c0"].split("/")[1].split(","))
        yaw = round(math.degrees(math.atan2(y - 250, x + 40))) % 360
        ctx.send(f"face_companions {yaw}")
        ctx.send("face 190 12")
        ctx.refocus()
        with motion(ctx, "footwork", 45, stop_on_exit=True):
            with ctx.input.hold("s"):
                wait_until_ms(ctx, game_ms(ctx) + 1550)
            wait_until_ms(ctx, game_ms(ctx) + 1300)
        final = ctx.probe("companions")
        clips = [e.fields["anim"] for e in ctx.tail.events_since(0, "BZ_EVENT", "COMPANION_ANIM")
                 if e.fields["state"] == "run"]
        common.record(ctx, "follow", {"before": initial, "after": final, "clips": clips})
        ctx.check("backward", "pb_combatrun_back_loop" in clips, str(clips))
        ctx.check("lateral", any(f"pb_combatrun_{side}_loop" in clips for side in ("left", "right")), str(clips))
        ctx.check("forward", "pb_combatrun_forward_loop_rifles" in clips, str(clips))
        ctx.check("settled", final.get("legs0") == "pb_stand_alert", str(final))

    with ctx.step("idle_watch"):
        home = final["c0"].split("/")[:3]
        poses = []
        with motion(ctx, "idle_watch", 60, stop_on_exit=True):
            start = game_ms(ctx)
            for offset in range(0, 6500, 300):
                wait_until_ms(ctx, start + offset)
                current = ctx.probe("companions")
                row = current["c0"].split("/")
                poses.append((*visuals.head_direction(current, 0), current.get("look0")))
                ctx.require("feet_planted", row[:3] == home and current["legs0"] == "pb_stand_alert", str(current))
        common.record(ctx, "idle_look", poses)
        scanning = [yaw for yaw, pitch, cue in poses if cue == "scan"]
        ctx.require("watch_played", len(scanning) >= 4, str(poses))
        ctx.check("look_around", max(scanning) >= 6 and max(scanning) - min(scanning) >= 6, str(poses))
        ctx.check("released", poses[-1][2] is None and abs(poses[-1][0]) <= 36, str(poses))
