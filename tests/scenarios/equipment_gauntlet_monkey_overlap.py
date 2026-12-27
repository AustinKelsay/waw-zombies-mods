"""Throw both carried Monkey Bombs in quick succession and check that each finishes its song."""

import time

import _equipment as equipment

SCENARIO = equipment.throw_scenario(
    "monkey_overlap",
    "prototype",
    "Two overlapping Monkey Bombs land and finish independently on Nacht",
    ("gauntlet_bz_gear", f"{equipment.OWNER}=mk:2"),
)


def run(ctx) -> None:
    with ctx.step("arrive"):
        equipment.arrive(ctx, "mk:2")
        ctx.require("two_held", equipment.clips(ctx).get(equipment.MONKEY) == 2)
        ctx.send("invuln 1")
        x, y, z = equipment.THROW_SPOT["prototype"]
        ctx.send(f"teleport {x} {y} {z} 90 55")

    with ctx.step("throw_both"):
        ctx.refocus()
        cursor = ctx.tail.cursor()
        # Retry the tactical key through the weapon's recovery animation. Only two are equipped.
        for _ in range(12):
            ctx.input.press(equipment.THROW_KEYS[equipment.MONKEY], 0.3)
            time.sleep(0.2)
            if not equipment.clips(ctx).get(equipment.MONKEY, 0):
                break
        first = ctx.wait_event("BZ_EVENT", "MONKEY_LANDED", since=cursor, timeout_s=20)
        second = ctx.wait_event("BZ_EVENT", "MONKEY_LANDED", since=first.offset + 1, timeout_s=20)
        ctx.require("both_spent", equipment.clips(ctx).get(equipment.MONKEY, 0) == 0)
        ctx.capture("both_landed")

    with ctx.step("check_both_songs"):
        song = ctx.wait_event("BZ_EVENT", "MONKEY_LURE", since=cursor, timeout_s=30)
        ctx.require("overlap", second.offset < song.offset, second.raw)
        ctx.wait_event("BZ_EVENT", "MONKEY_LURE", since=song.offset + 1, timeout_s=30)
        errors = ctx.tail.fatal_errors(0)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
