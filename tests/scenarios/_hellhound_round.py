"""Stock dog-round check, without arranging/spawning dogs through the test agent."""

import time

import _common as common
import _world_state as ws
from waw_harness.scenarios import Scenario

ORDER = ("prototype", "asylum", "sumpf", "factory")


def scenario(short: str) -> Scenario:
    # A late-Stage Der Riese round exercises the high-round schedule. Numa's
    # slow swamp arrivals are cheaper to verify with a smaller seeded Round.
    start_round = 4 if short == "sumpf" else ws.START_ROUND
    # Keep one value per name: WaW's startup command buffer is bounded, and
    # duplicated +set arguments can swallow the trailing +exec/+map commands.
    dvars = dict(ws.run_dvars(
        1, ORDER.index(short) + 1, ORDER,
        ("gauntlet_test_target_round", str(start_round + 9)),
        ("gauntlet_test_prep_duration", "8"),
        ("gauntlet_test_autoclear", "1"),
    ))
    dvars.update(gauntlet_start_round=str(start_round), gauntlet_total_rounds=str(start_round - 1),
                 gauntlet_target_round=str(start_round))
    return Scenario(
        id=f"hellhound_round_{short}",
        title=f"Stock dog round on {short} spawns live Hellhounds with the packaged assets (#123)",
        map_name=f"nazi_zombie_{short}",
        tiers=("nightly",),
        dvars=tuple(dvars.items()),
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=420,
    )


def run(ctx) -> None:
    with ctx.step("arrange"):
        setup = ctx.wait_event("GAUNTLET_EVENT", "HIGH_ROUND_APPLIED", since=0, timeout_s=35)
        dog_round = int(setup.fields["next_dog_round"])
        start_round = int(setup.fields["start_round"])
        ctx.require("dog_round_scheduled", start_round < dog_round < start_round + 9, setup.raw)
        common.arrange_solo(ctx, points=ws.FUNDS, freeze=False)

    with ctx.step("stock_dog_round"):
        # Stock dog_round_start changes ai_meleeRange to 100. Unlike a test-spawned
        # dog, this is the actual stock round tracker and dog round spawn function.
        started = ctx.tail.wait_until(
            lambda t: t.dvar_snapshot().get("ai_meleeRange") == "100",
            240, alive=ctx.session.alive,
        )
        ctx.require("stock_dog_round_started", bool(started), f"scheduled round {dog_round}")
        # Autoclear allows the normal spawner to produce AI before killing it.
        # Sample frequently, including the shielded arrival animation.
        deadline = time.monotonic() + 35
        ai = {}
        while time.monotonic() < deadline:
            ai = ctx.probe("ai")
            if int(ai["dogs"]) > 0 and "dog" in ai:
                break
            time.sleep(0.10)
        ctx.require("live_stock_dog", int(ai.get("dogs", 0)) > 0 and "dog" in ai, str(ai))
        ctx.capture("stock_dog_round")
        hud = ctx.probe("hud")
        ctx.require("scheduled_round_matches", int(hud["round"]) == dog_round, str(hud))

    with ctx.step("dog_round_completed"):
        deadline = time.monotonic() + 100
        while time.monotonic() < deadline:
            hud = ctx.probe("hud")
            if int(hud["round"]) > dog_round:
                break
            time.sleep(0.5)
        ctx.require("advanced_past_dog_round", int(hud["round"]) > dog_round, str(hud))
        ctx.require("no_script_or_asset_errors", not ctx.tail.fatal_errors(), str(ctx.tail.fatal_errors()))
