"""#427. Observe a fresh Verruckt zombie and the applied high-round delay in Roguelite."""

import time

import _common as common
import _directive as dv

SCENARIO = dv.stage_scenario("blitz", "asylum", "blitz", rogue=True, start=13)


def run(ctx):
    with ctx.step("spawn_delay"):
        prep = dv.check_stage(ctx, "blitz")
        setup = ctx.wait_event("GAUNTLET_EVENT", "HIGH_ROUND_APPLIED", since=0)
        # Verruckt starts with 3 seconds between spawns. The round 13 baseline is 1.62108.
        ctx.require("delay", abs(float(setup.fields["spawn_delay"]) - 1.21581) < 0.001, setup.raw)
        common.record(ctx, "high_round", setup.raw)
        ctx.send("invuln 1")
    with ctx.step("fresh_zombie"):
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=prep.offset, timeout_s=120)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            ai = ctx.probe("ai")
            if ai.get("base_rate", "-") != "-":
                break
            time.sleep(0.5)
        common.record(ctx, "first_zombie", ai)
        ctx.require("faster_zombie", ai.get("base_rate") == "1.15" and ai.get("rate") == "1.15", str(ai))
        ctx.capture("blitz")
