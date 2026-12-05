"""Host-only gait control with explicit native animation culling disabled.

No real party or remote bandwidth claim. The native dvar is set at launch in
this disposable prefix only, never changed by production scripts.
"""
import time

import _common as common
import _visuals as visuals
from client_visual_calibration import burst
from waw_harness.capture import read_png
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="hellhound_anim_gait_culling_off",
    title="Host Hellhound gait and bind-pose controls with sv_useAnimCulling=0",
    map_name="nazi_zombie_factory",
    tiers=(),
    dvars=(*common.ENHANCED_DVARS, ("sv_useAnimCulling", "0"), ("sv_showAverageBPS", "1"), ("developer", "1")),
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=130,
)


def run(ctx):
    lane = visuals.FACTORY_LANE
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=500, freeze=False)
        ctx.require("native_culling_disabled", ctx.tail.dvar_snapshot().get("sv_useAnimCulling") == "0", "launch dvar")
        time.sleep(visuals.INTRO_S)
    with ctx.step("host_gait"):
        for camera, spot in (("host", lane.camera), ("observer", lane.observer_camera)):
            ctx.send("teleport {} {} {} {} {}".format(*spot))
            time.sleep(1.5)
            background = read_png(ctx.capture(f"background_{camera}").path)
            check = burst(ctx, f"running_{camera}", lane.spawn_command(), background)
            ctx.require(f"gait_{camera}", check.ok, f"{check.score}: {check.reason}")
    with ctx.step("bind_pose"):
        ctx.send("freeze_ai 1")
        ctx.send("spawn_dog_at -200 -900 1 0")
        ctx.send("teleport {} {} {} {} {}".format(*lane.camera))
        time.sleep(1.5)
        background = read_png(ctx.capture("glide_background").path)
        check = burst(ctx, "glide", lane.glide_command(), background)
        ctx.send("glide_dog_model 0 0 0 0 0 0 0 0")
        ctx.require("glide_is_negative_control", check.moved and check.changes and not check.ok, f"{check.score}: {check.reason}")
        ctx.tail.poll()
        ctx.require("solo_has_no_network_policy", not ctx.tail.events_since(0, "BZ_EVENT", "NET_ANIM_POLICY"), "host-only")
        ctx.require("manual_culling_value_unchanged", ctx.tail.dvar_snapshot().get("sv_useAnimCulling") == "0", "read-only policy")
