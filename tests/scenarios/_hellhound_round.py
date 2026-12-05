"""Stock dog-round check, without arranging/spawning dogs through the test agent."""

import re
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
        timeout_s=480,
    )


def run(ctx) -> None:
    with ctx.step("arrange"):
        setup = ctx.wait_event("GAUNTLET_EVENT", "HIGH_ROUND_APPLIED", since=0, timeout_s=35)
        scheduled_round = int(setup.fields["next_dog_round"])
        start_round = int(setup.fields["start_round"])
        factory = setup.fields["map"] == "nazi_zombie_factory"
        ctx.require("dog_round_scheduled", start_round < scheduled_round < start_round + 9, setup.raw)
        common.arrange_solo(ctx, points=ws.FUNDS, freeze=False)

    with ctx.step("stock_dog_round"):
        if factory:
            # Der Riese's stock tracker uses level.next_dog_round and changes
            # ai_meleeRange to 100 at dog_round_start().
            started = ctx.tail.wait_until(
                lambda t: t.dvar_snapshot().get("ai_meleeRange") == "100",
                300, alive=ctx.session.alive,
            )
            ctx.require("stock_dog_round_started", bool(started), f"scheduled round {scheduled_round}")
            sample_timeout = 35
        else:
            # The older retail Numa variant keeps its first dog round in a
            # local variable (R5..7), and does not change ai_meleeRange.
            # Observe actual dog AI from the first eligible round instead of
            # trusting the later-map-only dvar or Gauntlet schedule readout.
            ctx.wait_event("BZ_EVENT", "ROUND_START", since=setup.offset, timeout_s=120, round=5)
            sample_timeout = 180
        # Autoclear allows the normal spawner to produce AI before killing it.
        # Sample frequently, including the shielded arrival animation. No arranged dogs.
        deadline = time.monotonic() + sample_timeout
        ai = {}
        while time.monotonic() < deadline:
            ai = ctx.probe("ai")
            if int(ai["dogs"]) > 0 and "dog" in ai:
                break
            time.sleep(0.10 if factory else 0.25)
        ctx.require("live_stock_dog", int(ai.get("dogs", 0)) > 0 and "dog" in ai, str(ai))
        ctx.capture("stock_dog_round")
        hud = ctx.probe("hud")
        dog_round = int(hud["round"])
        ctx.require("scheduled_round_matches", dog_round == scheduled_round if factory else 5 <= dog_round <= 7,
                    str(hud))

    with ctx.step("dog_round_completed"):
        deadline = time.monotonic() + 100
        while time.monotonic() < deadline:
            hud = ctx.probe("hud")
            if int(hud["round"]) > dog_round:
                break
            time.sleep(0.5)
        ctx.require("advanced_past_dog_round", int(hud["round"]) > dog_round, str(hud))
        ctx.require("no_script_or_asset_errors", not ctx.tail.fatal_errors(), str(ctx.tail.fatal_errors()))
        missing = re.findall(r'Could not load xanim "((?:ai_)?zombie_dog_[^"]+)"', ctx.tail.text, re.IGNORECASE)
        ctx.require("no_missing_hellhound_xanims", not missing, str(missing))
