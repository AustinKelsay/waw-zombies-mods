"""Sprint-to-crouch Slide in Enhanced Mode (#169): real Shift + W, real C.

Arrange: host on the open Der Riese courtyard floor, AI pinned.
Control: crouch from a standstill, and crouch out of a plain walk: ordinary crouches, no slide.
Act: sprint (real Shift + W), tap the bound crouch key (real C) with W held.
Assert: one SLIDE_START at sprint speed, one SLIDE_END that ran the full slide on open floor, a
crouched slice far faster than a stock crouch walk, then ordinary crouch speed; standing up and
walking afterwards runs at ordinary walking speed.
"""

import time

import _common as common
import _slide as slide
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="slide_sprint_crouch",
    title="Sprint-to-crouch Slide: a real Shift + W + C slides; standstill and walk crouches stay stock",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=240.0,
)


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=500)

    with ctx.step("control_standstill_crouch"):
        common.stand_at(ctx, slide.SPOT, slide.FACE_YAW)
        time.sleep(0.5)
        cursor = ctx.tail.cursor()
        ctx.refocus()
        ctx.input.press("c", 0.08)
        time.sleep(1.0)
        ctx.tail.poll()
        ctx.check("standstill_crouch_no_slide", not ctx.tail.events_since(cursor, "BZ_EVENT", "SLIDE_START"))
        slide.stand_up(ctx)

    with ctx.step("control_walk_crouch"):
        walk = slide.run_and_crouch(ctx, "walk_crouch", sprint=False)
        slide.check_no_slide(ctx, "walk", walk)
        slide.stand_up(ctx)

    with ctx.step("act_sprint_crouch"):
        result = slide.run_and_crouch(ctx, "sprint_crouch")
        ctx.require("one_slide_started", len(result["starts"]) == 1, str(result["starts"]))
        start = result["starts"][0]
        ctx.check("started_at_sprint_speed", int(start.get("speed", "0")) >= 210, str(start))
        ctx.require("one_slide_ended", len(result["ends"]) == 1, str(result["ends"]))
        end = result["ends"][0]
        ctx.check("ran_the_full_slide", end.get("reason") == "done", str(end))
        ctx.check("slid_far_enough", int(end.get("dist", "0")) >= slide.SLIDE_MIN_DIST, str(end))
        after = result["slices"]
        ctx.check("a_slide_slice_beats_a_crouch_walk", bool(after) and max(after) > slide.CROUCH_SLICE_MAX,
                  f"slices {result['slices']}")

    with ctx.step("act_slide_into_kiosk"):
        slide.stand_up(ctx)
        blocked = slide.run_and_crouch(ctx, "slide_into_kiosk", spot=slide.KIOSK_RUNUP, yaw=slide.KIOSK_YAW)
        ctx.require("kiosk_slide_started", len(blocked["starts"]) == 1, str(blocked["starts"]))
        ctx.require("kiosk_slide_ended", len(blocked["ends"]) == 1, str(blocked["ends"]))
        end = blocked["ends"][0]
        ctx.check("kiosk_stops_the_slide", end.get("reason") == "blocked", str(end))
        player = ctx.probe("players")
        common.record(ctx, "kiosk_stop_origin", player.get("origin", ""))

    with ctx.step("assert_ordinary_walk_after"):
        walk_after = slide.walk_after(ctx, "walk_after_slide")
        # Average the steady slices to absorb variation between consecutive origin samples.
        s = walk_after["slices"]
        steady = s[1:]
        ctx.check("walk_after_is_ordinary", len(steady) == 2
                  and slide.WALK_SLICE_MIN * 2 <= sum(steady) <= slide.WALK_SLICE_MAX * 2,
                  f"slices {s}")
