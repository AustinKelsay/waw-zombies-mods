"""#313: normal RNG, one Start Map and three real Stage handoffs per run.

Only Stage Span, Prep Phase and autoclear are accelerated. Neither a route nor a pending
Run is seeded; the game chooses all Next Maps. The HUD text is checked against
the host's announcement and each later map load; frames accompany the checks.
"""

import time

import _roguelite as rl

from waw_harness import capture, oracles
from waw_harness.scenarios import Scenario, ScenarioFailure

DISPLAYS = {
    "nazi_zombie_prototype": "Nacht der Untoten",
    "nazi_zombie_asylum": "Verruckt",
    "nazi_zombie_sumpf": "Shi No Numa",
    "nazi_zombie_factory": "Der Riese",
}


def scenario(short: str, roguelite: bool = False) -> Scenario:
    return Scenario(
        id=f"next_map_{short}",
        title=f"Start on {DISPLAYS['nazi_zombie_' + short]}: announced Next Map matches three Stage handoffs",
        map_name=f"nazi_zombie_{short}",
        tiers=("nightly",),
        dvars=(
            ("gauntlet_enabled", "1"),
            ("gauntlet_roguelite", str(int(roguelite))),
            ("gauntlet_fresh_run", "1"),
            ("gauntlet_test_stage_span", "1"),
            ("gauntlet_test_prep_duration", "8"),
            ("gauntlet_test_autoclear", "1"),
            ("gauntlet_test_banner_delay", "5"),
            ("cg_drawFPS", "0"),
        ),
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=1200.0,
        boot_timeout_s=240.0,
        render_timeout_s=0.0,
    )


def require_hud_announcement(ctx, stage, *, label: str, expected: str | None = None):
    fields = stage.fields
    destination = fields.get("next_map")
    ctx.require("next_map_is_different", destination in DISPLAYS and destination != fields.get("map"), stage.raw)
    if expected is not None:
        ctx.require("next_map_matches_test_route", destination == expected, stage.raw)
    roll = ctx.wait_event("GAUNTLET_EVENT", "DIRECTIVE", since=stage.offset, timeout_s=60.0,
                          cycle=fields["cycle"], stage=fields["stage"])
    text = oracles.gauntlet_badge(label, int(fields["cycle"]), int(fields["stage"]),
                                  roll.fields["ids"], DISPLAYS[destination])
    hud = ctx.wait_event("GAUNTLET_EVENT", "HUD_INIT", since=stage.offset, timeout_s=60.0,
                         cycle=fields["cycle"], stage=fields["stage"])
    ctx.require("hud_matches_announcement", hud.fields.get("text") == text, hud.raw)
    return hud


def wait_stage_init(ctx, current: str, cursor: int):
    """Follow a native ChangeLevel, including the stock Click to Start Mission prompt."""
    clicked: set[int] = set()

    def arrived(tail):
        event = tail.first_since(cursor, "GAUNTLET_EVENT", "STAGE_INIT")
        if event is not None:
            return event
        epoch = tail.map_cursor()
        if (tail.current_map == current and epoch >= cursor and epoch not in clicked
                and tail.dvar_history("sv_paused", epoch)[-1:] == ["1"]
                and "1" not in tail.dvar_history("cl_ingame", epoch)):
            # Same stock prompt and coordinates as capture_menus.stock_spawn.
            x, y, w, h = ctx.client_region()
            ctx.refocus()
            ctx.input.click(x + w // 2, y + round(h * 570 / 720))
            clicked.add(epoch)
        return None

    stage = ctx.tail.wait_until(arrived, 240.0, alive=ctx.session.alive)
    if stage is None:
        raise ScenarioFailure(f"No STAGE_INIT for {current} within 240s")
    return stage


def capture_stage_hud(ctx, hud, number: int) -> None:
    """Capture live evidence without mistaking the *next* map's loading screen for this HUD.

    The renderer can remain black even while the real server runs a Stage. Poll
    the stage lifecycle as well as the frame; report a missed frame independently
    of the map-chain assertion so one bad intro cannot prevent later handoffs
    from being checked.
    """
    x, y, w, h = ctx.client_region()
    region = (x + w // 2 - 160, y + h // 2 - 90, 320, 180)
    probe = ctx.evidence.ensure() / ".next_map_render_probe.png"
    deadline = time.monotonic() + 120.0
    attempts = 0
    while time.monotonic() < deadline:
        ctx.tail.poll()
        if ctx.tail.first_since(hud.offset, "GAUNTLET_EVENT", "STAGE_CLEAR"):
            break
        # A BUILD_PARITY_ACK is emitted once the map's host client has opened the
        # read-back menu. Before then, a valid 3D image can still lack the HUD.
        if ctx.tail.first_since(ctx.tail.map_cursor(), "BZ_EVENT", "BUILD_PARITY_ACK"):
            try:
                capture.capture_frame(ctx.display, probe, label="render_probe", region=region)
                pixels = capture.read_png(probe)
                # A mouse cursor on a black frame can exceed the variance gate.
                if capture.region_variance(pixels) >= 20.0 and oracles.mean_luma(pixels) >= 12.0:
                    attempts += 1
                    frame = ctx.capture(f"stage_{number}_hud_{attempts}")
                    ctx.tail.poll()
                    if ctx.tail.first_since(hud.offset, "GAUNTLET_EVENT", "STAGE_CLEAR"):
                        break
                    actual = capture.read_png(frame.path)
                    center = (w // 2 - 160, h // 2 - 90, 320, 180)
                    if oracles.mean_luma(actual, center) >= 12.0:
                        ctx.evidence.steps[-1].data["hud_frame"] = {
                            "captured": True, "path": str(frame.path),
                        }
                        probe.unlink(missing_ok=True)
                        return
            except capture.CaptureError:
                pass
        time.sleep(0.75)
    probe.unlink(missing_ok=True)
    ctx.evidence.steps[-1].data["hud_frame"] = {
        "captured": False, "reason": f"Stage {number}: renderer never showed a settled frame before clear",
    }
    # The live route oracle is the actual SetText telemetry plus map arrival.
    # Keep the distinct visual limitation in the evidence, but don't confuse it
    # with a wrong destination or prevent subsequent route checks.


def run(ctx) -> None:
    current, cursor, run_id = ctx.spec.map_name, 0, None
    label = "ROGUELITE" if dict(ctx.spec.dvars)["gauntlet_roguelite"] == "1" else "GAUNTLET"
    previous_perks: set[str] = set()
    for number in range(1, 5):
        with ctx.step(f"stage_{number}_announcement"):
            stage = wait_stage_init(ctx, current, cursor)
            fields = stage.fields
            if run_id is None:
                run_id = fields.get("run_id")
            ctx.require("same_run", bool(run_id) and fields.get("run_id") == run_id, stage.raw)
            ctx.require("map_matches_announced", fields.get("map") == current, stage.raw)
            ctx.require("stage_counts_up", fields.get("stage") == str(number), stage.raw)
            ctx.require("cycle_formula", fields.get("cycle") == str((number - 1) // 4 + 1), stage.raw)
            destination = fields.get("next_map")
            ctx.require("new_destination", destination in DISPLAYS and destination != current, stage.raw)
            hud = require_hud_announcement(ctx, stage, label=label)
            if label == "ROGUELITE":
                roll, spawned = rl.machines(ctx, current, cursor)
                perks = set(roll["perks"].split(","))
                ctx.require("three_rolled_perks", len(perks) == 3 and len(spawned) == 3, str(roll))
                if previous_perks:
                    ctx.require("previous_roll_persisted",
                                set(roll.get("previous", "").split(",")) == previous_perks, str(roll))
                    ctx.require("perks_rerolled_on_load", not perks & previous_perks, str(roll))
                previous_perks = perks
            if number == 4:
                # Stage 4 proves the third announced arrival; no fourth handoff
                # or extra renderer wait is needed for this route check.
                break
            capture_stage_hud(ctx, hud, number)
        with ctx.step(f"stage_{number}_handoff"):
            clear = ctx.wait_event("GAUNTLET_EVENT", "STAGE_CLEAR", since=hud.offset, timeout_s=360.0)
            ctx.require("clear_matches_hud", clear.fields.get("next_map") == destination, clear.raw)
            ctx.require("next_stage", clear.fields.get("next_stage") == str(number + 1), clear.raw)
            time.sleep(2.0)
            ctx.capture(f"stage_{number}_clear")
            transition = ctx.wait_event("GAUNTLET_EVENT", "STAGE_TRANSITION", since=clear.offset, timeout_s=90.0)
            ctx.require("transition_matches_hud", transition.fields.get("next_map") == destination, transition.raw)
            current, cursor = destination, transition.offset + 1
    ctx.require("no_script_errors", not ctx.tail.fatal_errors(0), str(ctx.tail.fatal_errors(0)))
