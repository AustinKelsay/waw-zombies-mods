"""Explicit, labelled game-view recording diagnostic, not a human reference."""
import _common as common
from waw_harness.playerbot_record_session import run_recording
from waw_harness.playerbot_recorder import (ARTIFACT_ROOT, RecordingError, annotate, checked_manifest,
                                           export, read_json)
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="playerbot_recorder_check",
    title="Player Bot recorder: scripted local window input, frames and observations (#224)",
    map_name="nazi_zombie_prototype",
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    explicit_only=True,
    tiers=(),
    timeout_s=150,
)

# Fixed, bounded navigation counts; no frames, actors or engine coordinates
# select an action. Melee and Use occur only after the turns have stopped.
PLAN = (
    (.1, "toggle", None),
    (.8, "move_relative", [64, 0]),
    (2.2, "move_relative", [-64, 0]),
    (3.3, "key_down", "v"),
    (3.42, "key_up", "v"),
    (4.0, "key_down", "f"),
    (4.65, "key_up", "f"),
    (5.1, "button_down", 5),
    (5.22, "button_up", 5),
    (6.5, "stop", None),
)


def run(ctx):
    ctx.wait_build_parity()
    ctx.refocus()
    directory = ARTIFACT_ROOT / ("diagnostic-" + ctx.evidence.run_id)
    ctx.evidence.meta["recording_directory"] = str(directory)
    document, probes = run_recording(ctx, directory, ctx.evidence.root / "playerbot_look_calibration",
                                     scripted_plan=PLAN, max_seconds=15)
    ctx.require("recording_complete", not document["errors"], str(document["errors"]))
    records = read_json(directory / "inputs.json")
    expected = [(op, control) for _, op, control in PLAN if op not in {"stop", "toggle"}]
    actual = [(e["operation"], e["control"]) for e in records]
    ctx.require("passive_view_events_match_script", actual == expected, str(actual))
    # Compare with the independent game input owner, not the plan or journal.
    owned = read_json(directory / "dispatch.json")
    dispatched = [(e["operation"], e["control"]) for e in owned
                  if e["operation"] in {"key_down", "key_up", "move_relative", "button_down", "button_up"}
                  and e["control"] != "F11"]
    expected_dispatch = [(op, str(control) if op.startswith("key_") else
                          "9" if op.startswith("button_") else ",".join(map(str, control)))
                         for op, control in expected]
    ctx.require("game_dispatch_matches_view", dispatched == expected_dispatch, str(dispatched))
    yaw = [int(p["solo_yaw"]) for p in probes]
    ctx.require("independent_game_navigation", len(set(yaw)) >= 2, str(yaw))
    frames = read_json(directory / "frames.json")
    ctx.require("full_client_frame_sequence", len(frames) >= 8 and len({f["sha256"] for f in frames}) > 1)
    # These labels describe diagnostic *intervals*, not an assertion that a
    # particular prompt or score is visible. Human review labels those separately.
    annotate(directory, 0, "diagnostic", "Fresh Enhanced Nacht scripted diagnostic (not human play)")
    annotate(directory, min(range(len(frames)), key=lambda i: abs(frames[i]["t_ms"]-4000)),
             "window", "Fixed-facing scene at the start of the ordinary Use hold; diagnostic candidate")
    annotate(directory, len(frames)-1, "score", f"End-of-diagnostic independent score sample: {probes[-1]['solo_score']}",
             value=int(probes[-1]["solo_score"]))
    checked_manifest(directory, diagnostic=True)
    try:
        checked_manifest(directory)
    except RecordingError:
        ctx.check("scripted_not_human", True)
    else:
        ctx.fail("Scripted diagnostic incorrectly validated as human")
    export(directory, directory / "compact", diagnostic=True)
    ctx.evidence.meta["recording_digest"] = read_json(directory / "route.json")["digest"]
