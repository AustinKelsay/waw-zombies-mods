"""Time the gap between a Hellhound downing one Companion and biting the next on Der Riese."""

import time

import _common as common
import _companion_pack_gates as packs
import _matrix
import _pack_leader as dogs
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="companion_recovery_factory",
    title="A Hellhound must recover after downing a Companion before biting a second hire",
    map_name="nazi_zombie_factory",
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    tiers=("nightly",),
    fresh_boot=True,
    timeout_s=480,
)


def run(ctx):
    with ctx.step("start_hellhound_round"):
        # A dog spawned for a photo has a bullet shield and cannot target a hire.
        since = dogs.arrange_hellhound_round(ctx, 6)
        dogs.clear_round_one(ctx, 6, since)

    with ctx.step("hire_and_stage"):
        ctx.send("points 50000")
        spots = _matrix.PLANS["factory"].stations
        packs.open_squad(ctx, spots)
        for slot in range(2):
            hire = common.click_item(ctx, "arsenal", "btn_companion_hire", "hire", spots=spots)
            ctx.require(f"hired_{slot}", hire.fields.get("status") == "ok", hire.raw)
        common.close_station(ctx)
        common.stand_at(ctx, common.FACTORY_OPEN_FLOOR, 90)
        # Both are inside the dog's 64-unit bite range. No movement or gunfire from either hire.
        ctx.send("stage_companion 0 -72 -150 1")
        ctx.send("stage_companion 1 8 -150 1")
        deadline = time.monotonic() + 45
        while int(dogs.variant(ctx)["dogs_ready"]) == 0:
            if time.monotonic() > deadline:
                ctx.fail("No stock Hellhound finished spawning")
            time.sleep(0.25)
        cursor = ctx.tail.cursor()
        dog = ctx.send("spawn_dog_at -40 -150 1 180")
        ctx.require("stock_dog", dog.ack.fields.get("src") == "existing", dog.ack.raw)

    with ctx.step("time_retarget"):
        deadline = time.monotonic() + 70
        samples = []
        while time.monotonic() < deadline:
            reply = ctx.send("probe companions")
            fields = reply.probe_fields()
            t = int(reply.ack.fields["t"])
            a, b = (int(fields[key].split("/")[-1]) for key in ("c0", "c1"))
            samples.append((t, a, b))
            if b < 400:
                break
            time.sleep(0.05 if a <= 45 else 0.25)

        common.record(ctx, "health_by_game_ms", samples)
        ctx.require("first_downed", a == 0, str(samples[-5:]))
        ctx.wait_event("BZ_EVENT", "COMPANION_DOWN", since=cursor, reason="zombie", timeout_s=2)
        ctx.require("second_bit_once", b == 355, str(samples[-5:]))
        # Each hit is bracketed by the last sample before it and the first one after.
        # A 1.2 s cooldown on a 250 ms loop gives 1.25 s. The old reset took just 750 ms.
        down = next(i for i, row in enumerate(samples) if row[1] == 0)
        ctx.require("caught_both_hits", 0 < down < len(samples) - 1, str(samples[-5:]))
        lower = samples[-2][0] - samples[down][0]
        upper = samples[-1][0] - samples[down - 1][0]
        common.record(ctx, "gap_ms", [lower, upper])
        ctx.require("recovery_between_hits", 750 < lower <= 1250 <= upper, f"{lower}..{upper} ms")
