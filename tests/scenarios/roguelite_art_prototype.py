"""Compare every playable Perk Machine at the same distance and light on Nacht."""

import time

import _common as common
import _roguelite as rl
import bz_vending_reskin as vending
from waw_harness import oracles
from waw_harness.capture import read_png

# Survey mode precaches the entire playable pool. The generic fallback is atlas-only in this review.
SCENARIO = rl.scenario("art", "prototype", ("gauntlet_test_roguelite_spots", "all"))


MIN_SIGN_LUMA = 70


def sign_patch(width, height):
    # The round lamp sits below the Roguelite HUD. Scale the patch with
    # the image height so the same check works at 4:3 and 16:9.
    size = height // 10
    return (width // 2 - size // 2, height * 15 // 100, size, size)


def capture_machine(ctx, name):
    # The first model can appear several frames after show_model reports success.
    # Check the actual photograph so an empty bay can't pass on the event alone.
    ox, oy, width, height = ctx.client_region()
    x, y, w, h = patch = sign_patch(width, height)
    for attempt in range(4):
        time.sleep(0.9)
        probe = common.capture_region_image(ctx, f"lamp_{name}_{attempt}", (ox + x, oy + y, w, h))
        if oracles.mean_luma(probe) >= MIN_SIGN_LUMA:
            break
    brightness = oracles.mean_luma(read_png(ctx.capture(name).path), patch)
    ctx.require(f"{name}_lit", brightness >= MIN_SIGN_LUMA, f"sign luma {brightness:.1f}")


def run(ctx) -> None:
    with ctx.step("arrange"):
        ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=30, map=SCENARIO.map_name)
        # Pinning AI during the stock fade can leave the entire set underexposed.
        common.arrange_solo(ctx, points=50000, freeze=False)
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=0, timeout_s=120)
        common.stand_at(ctx, (-40, 250, 1), 0, 5)
        common.settle(ctx)
        ctx.send("freeze_ai 1")
    for spec in vending.VENDING_MACHINE_SPECS:
        if spec.perk_id == vending.GENERIC_PERK_ID:
            continue
        name = vending.vending_xmodel_name(spec.perk_id)
        with ctx.step(name):
            # Front points down -Y in the stock model's local axes.
            ctx.send(f"show_model {name} 60 250 1 270")
            capture_machine(ctx, name)
            ctx.send("show_model clear")
