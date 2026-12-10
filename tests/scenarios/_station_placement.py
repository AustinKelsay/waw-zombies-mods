"""Photograph the two player-facing Stations on each stock map (#311)."""

import math
import time

import _common as common
import _matrix
from waw_harness.scenarios import Scenario, wait_rendered

# Front and oblique evidence uses the spawn's actual snapped origin and facing.
STATIONS = ("perks", "class")
# Shi No Numa's intro fade usually lifts within 2 min of spawn. A boot that stays black past that
# can stay black for over 6 min (#356 re-run), so fail and let the nightly retry reboot instead.
SUMPF_RENDER_WAIT_S = 180.0


def scenario(short: str) -> Scenario:
    return Scenario(
        id=f"station_placement_{short}",
        title=f"Specialty Perk Station and Class Altar placement on {short}",
        map_name=_matrix.PLANS[short].map_name,
        tiers=("nightly",),
        dvars=common.ENHANCED_DVARS,
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=480.0 if short == "sumpf" else 300.0,
        render_timeout_s=0.0 if short == "sumpf" else 150.0,
    )


def photo_views(yaw, dists, preferred):
    """Choose reachable front and oblique camera positions from the same wall scan."""
    def ray(angle):
        return dists[round((angle % 360) / 22.5) % 16]
    yield "front", max(44, min(preferred, ray(yaw) - 10)), yaw
    offsets = (22.5, -22.5, 45, -45)
    offset = max(offsets, key=lambda off: ray(yaw + off))
    if ray(yaw + offset) > 65:
        yield "oblique", min(preferred, ray(yaw + offset) - 10), round(yaw + offset) % 360


def capture_placement(ctx, label):
    common.settle(ctx)
    # The initial HUD is not proof of a world frame, especially on Shi No Numa.
    wait_rendered(ctx.display, ctx.window, ctx.evidence.ensure() / ".placement_render.png",
                  timeout_s=60.0, min_variance=4.0)
    ctx.capture(label)


def run_survey(ctx, short: str) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=40000)
        spawns = {
            e.fields["station"]: dict(e.fields)
            for e in ctx.tail.events_since(0, "BZ_EVENT", "STATION_SPAWN")
        }
    with ctx.step("photograph_stations"):
        if short == "sumpf":
            # The Shi No Numa intro can stay black long after the HUD appears (#356: still black
            # 85 s in on both v0.12.0 soak attempts).
            lit = wait_rendered(ctx.display, ctx.window, ctx.evidence.ensure() / ".placement_render.png",
                                timeout_s=SUMPF_RENDER_WAIT_S, min_variance=4.0)
            common.record(ctx, "intro_render_variance", round(lit, 1))
        for sid in STATIONS:
            ctx.require(f"{sid}_spawned", sid in spawns, str(spawns.keys()))
            event = spawns[sid]
            x, y, z, yaw = (int(event[axis]) for axis in ("x", "y", "z", "yaw"))
            scan = ctx.send(f"wallscan {x} {y} {z}").probe_fields()
            common.record(ctx, f"{sid}_walls", scan)
            dists = [int(d) for d in scan["walls"].split(",")]
            back = dists[round((yaw + 180) % 360 / 22.5) % 16]
            depth = 11 if sid == "perks" else 13
            ctx.require(f"{sid}_wall", depth <= back <= depth + 4, str(scan))
            for label, distance, angle in photo_views(yaw, dists, 105):
                r = math.radians(angle)
                px = x + round(math.cos(r) * distance)
                py = y + round(math.sin(r) * distance)
                ctx.send(f"teleport {px} {py} {z + 2} {(angle + 180) % 360} 5")
                time.sleep(0.6)
                capture_placement(ctx, f"{sid}_{label}")
        ctx.require("no_script_errors", not ctx.tail.fatal_errors(0), str(ctx.tail.fatal_errors(0)))
