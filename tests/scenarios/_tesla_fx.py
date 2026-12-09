"""Imported Wunderwaffe: capture the projectile and native chain FX on the early maps (#310).

Pinned zombies make the chained hit deterministic. The trigger is real XTest input; frame
bursts span the travel and shock, and the chain event and target deaths prove a hit occurred.
The stock FX identities are independently checked by the offline link and GSC tests.
"""
from __future__ import annotations

import time

import _box_union as box
import _common as common
import _matrix
import _tesla_sounds as tesla
from waw_harness.scenarios import Scenario


def scenario(short: str, mode: str = "gauntlet") -> Scenario:
    return Scenario(
        id=f"tesla_fx_{mode}_{short}",
        title=f"{mode.capitalize()} {short}: imported Wunderwaffe bolt and shock FX (#310)",
        map_name=_matrix.PLANS[short].map_name,
        tiers=("nightly",),
        dvars=tesla.dvars("gauntlet", short) if mode == "gauntlet" else common.ENHANCED_DVARS + (("developer", "1"),),
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=600.0,
    )


def pin_target(ctx, name: str, position: tuple[int, int, int]) -> None:
    # An old-map spawner can move a newly arranged actor after the first ForceTeleport.
    # Re-place the already spawned named actor after its init and verify the actual position.
    for _ in range(6):
        box.place(ctx, name, position, None)
        raw = ctx.probe("ai").get(name, "-")
        if raw != "-":
            actual = tuple(map(int, raw.split("/")[0].split(",")))
            if sum((a - b) ** 2 for a, b in zip(actual, position)) <= 24 ** 2:
                return
    ctx.require(f"{name}_position", False, f"expected {position}, got {raw}")


def runner(short: str, mode: str = "gauntlet"):
    def run(ctx) -> None:
        lane = box.LANES[short]
        with ctx.step("arrange"):
            if mode == "enhanced":
                # On Verruckt the stock powerup counter is undefined in Gauntlet Prep;
                # killing test-spawned zombies before Round 1 produces an unrelated script error.
                common.arrange_solo(ctx, points=box.FUNDS)
                ctx.wait_event("BZ_EVENT", "ROUND_START", since=0, timeout_s=90.0)
            start = tesla.arrange(ctx, mode, short)
            # Spread targets further apart than the stock minimum bolt distance (128u).
            names = ("target1", "target2", "target3") if mode == "gauntlet" else ("target1", "target2")
            placements = [(name, box.ahead(lane, forward, side))
                          for name, forward, side in zip(names, (100, 250, 250), (0, -45, 45))]
            if mode == "enhanced":
                # Let the old-map spawner finish its traversal/entry animations before freezing.
                # Freezing a fresh actor mid-entry can pin it to its original spawn animation.
                ctx.send("freeze_ai 0")
                for name, pos in placements:
                    ctx.send("spawn_zombie_at {} {} {} {}".format(*pos, name))
                time.sleep(8.0)
                ctx.send("freeze_ai 1")
                for name, pos in placements:
                    pin_target(ctx, name, pos)
            else:
                for name, pos in placements:
                    box.place(ctx, name, pos, None)
            ctx.send(f"face {lane.yaw} 4")
            ctx.capture("before_fire")
        with ctx.step("fire_and_capture"):
            chain = None
            for shot in range(3):
                cursor = ctx.tail.cursor()
                ctx.refocus()
                with ctx.input.hold_button(1):
                    time.sleep(0.2)
                # At the slow shared rig's rate these cover the projectile and multiple chain arcs.
                ctx.capture_burst(f"shot_{shot + 1}", count=36, interval_s=0.2)
                ctx.tail.poll()
                events = ctx.tail.events_since(cursor, "BZ_EVENT", "BOX_TESLA_CHAIN")
                if events:
                    chain = events[-1]
                    break
            ctx.require("chain_event", chain is not None, "no BOX_TESLA_CHAIN after firing")
            common.record(ctx, "chain", chain.fields)
            ctx.require("chain_hit_two_or_more", int(chain.fields.get("hit", "0")) >= 2, chain.raw)
            time.sleep(6.0)
            alive = [name for name in names if box.target_health(ctx, name) is not None]
            ctx.require("chain_killed_arranged_targets", not alive, f"alive: {alive}")
        with ctx.step("console"):
            box.require_clean_console(ctx)
            bad = tesla.sound_errors(ctx, start)
            ctx.require("no_wunderwaffe_sound_errors", not bad, "; ".join(bad[:3]))

    return run
