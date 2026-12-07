"""Explicit spawn-room wall capture for #253 prompt labelling; outside the route cohort.

Calibrated named turns sweep the spawn room while every kept rendered frame is
saved as PNG with the rendered wall-outline reading. There is no combat, no
purchase, and no engine geometry: the bot never chooses a direction from
anything but the scenery and the fixed schedule below. The frames exist so a
human-reviewed prompt exemplar can be labelled from real rendered text.
"""
import json
import os
import time
from dataclasses import asdict
from pathlib import Path

import _common as common
from waw_harness.capture import Image, write_png
from waw_harness.playerbot import AttemptAudit, GameplayAction, ports
from waw_harness.playerbot_calibration import effective_settings, load_latest
from waw_harness.playerbot_capture import RenderedClip
from waw_harness.playerbot_motion import MotionEnvelope
from waw_harness.playerbot_wall import wall_scene
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="playerbot_wall_capture",
    title="Player Bot: spawn-room wall capture for prompt labels (#253)",
    map_name="nazi_zombie_prototype", dvars=common.ENHANCED_DVARS, launch_cmd="+map",
    fresh_boot=True, explicit_only=True, tiers=(), timeout_s=220,
)

# (named maneuver or forward walk, seconds): turns interleaved with short forward walks.
SCHEDULE = (
    ("reacquire_right", 8), ("forward", 6), ("reacquire", 8), ("forward", 6),
    ("reacquire", 8), ("forward", 6), ("reacquire_right", 10),
)
KEEP_EVERY_S = 0.5


def run(ctx):
    ctx.wait_build_parity()
    ctx.refocus()
    directory = ctx.evidence.ensure()
    settings = effective_settings(ctx)
    calibration_root = Path(os.environ["WAW_COMBAT_CALIBRATION_ROOT"])
    _, calibration = load_latest(calibration_root, settings)
    ctx.input.motion = MotionEnvelope.from_calibration(calibration)
    audit = AttemptAudit()
    clip = directory / "wall-capture.mp4"
    x, y, width, height = ctx.client_region()
    video = RenderedClip(ctx.display, (x, y, width, height), clip, directory / "capture.log")
    player, _, revoke = ports(ctx, audit, combat=None, frame_source=video.frame)
    kept = []
    error = None
    try:
        player.set_phase("navigation")
        last_kept = -1e9
        for name, seconds in SCHEDULE:
            until = time.monotonic() + seconds
            while time.monotonic() < until:
                if not ctx.session.alive() or not ctx.input.is_focused(ctx.window):
                    raise RuntimeError("lost focus or session during wall capture")
                visible = player.frame()
                if visible.t_mono - last_kept >= KEEP_EVERY_S:
                    last_kept = visible.t_mono
                    scene = asdict(wall_scene(visible))
                    kept.append((visible, name, scene))
                if name == "forward":
                    player.act(GameplayAction("forward", .18))
                else:
                    player.maneuver_tick(name)
                time.sleep(0.005)
    except Exception as exc:
        error = str(exc)
        raise
    finally:
        revoke()
        video.close()
        rows_index = []
        for index, (visible, name, scene) in enumerate(kept):
            stride = visible.width * visible.channels
            rows = [visible.pixels[i:i + stride] for i in range(0, len(visible.pixels), stride)]
            filename = f"wall-{index:03d}-{name}.png"
            write_png(Image(visible.width, visible.height, visible.channels, rows), directory / filename)
            rows_index.append({"index": index, "file": filename, "t": visible.t_mono, "maneuver": name,
                               "wall_recognized": scene["recognized"], "bounds": scene["bounds"],
                               "lit_pixels": scene["lit_pixels"], "aspect": scene["aspect"],
                               "fill": scene["fill"], "relative_height": scene["relative_height"]})
        (directory / "wall-capture.json").write_text(json.dumps(
            {"frames": rows_index, "error": error, "clip": str(clip), "capture": video.report(),
             "input_log": ctx.input.log}, indent=2, allow_nan=False))
        ctx.input.motion = None
    ctx.check("wall_frames_kept", len(kept) > 20)
    ctx.check("wall_capture_clip", video.process.returncode == 0 and clip.is_file() and clip.stat().st_size > 0)
