"""Compare a visible MG42 tracer with its logged barrel in a fixed side-on view."""

import math
import time

import _common as common
import _companion_tiers as tiers
from waw_harness import capture, oracles
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="companion_tracers_factory",
    title="Companion tracer origin on Der Riese",
    map_name="nazi_zombie_factory",
    dvars=common.ENHANCED_DVARS + (("bz_test_companion_fire_log", "1"),),
    fresh_boot=True,
    timeout_s=180.0,
)


def _world_vec(value):
    return tuple(float(component) for component in value.strip("()").split(","))


def _project(point, eye, yaw, pitch, image):
    """The Enhanced cg_fov 90 projection uses the engine's 4:3 reference width."""
    y, p = math.radians(yaw), math.radians(pitch)
    forward = (math.cos(p) * math.cos(y), math.cos(p) * math.sin(y), -math.sin(p))
    right = (math.sin(y), -math.cos(y), 0)
    up = (math.sin(p) * math.cos(y), math.sin(p) * math.sin(y), math.cos(p))
    delta = tuple(v - origin for v, origin in zip(point, eye))
    depth = sum(a * b for a, b in zip(delta, forward))
    focal = image.height * 2 / 3
    return (image.width / 2 + focal * sum(a * b for a, b in zip(delta, right)) / depth,
            image.height / 2 - focal * sum(a * b for a, b in zip(delta, up)) / depth)


def _streak(image, control, paths):
    """Find a thin bright run near the muzzle, continuing down the projected line."""
    for (x0, y0), (x1, y1) in paths:
        if x1 - x0 < 90:
            continue
        slope = (y1 - y0) / (x1 - x0)
        # Allow for camera bob and pose interpolation. The tracer moves at stock
        # speed, so its visible tail can already be a short way past the barrel.
        for dy in range(-22, 23, 2):
            first, last, count = None, None, 0
            for x in range(max(0, round(x0) + 4), min(image.width, round(x1), round(x0) + 225)):
                y = round(y0 + slope * (x - x0)) + dy
                lit = False
                for sample_y in range(max(8, y - 2), min(image.height - 8, y + 3)):
                    red, green, blue = image.pixel(x, sample_y)[:3]
                    baseline = control.pixel(x, sample_y)[0]
                    flanks = max(image.pixel(x, sample_y - 8)[0], image.pixel(x, sample_y + 8)[0])
                    if red >= 105 and green >= 75 and red >= blue and red - max(baseline, flanks) >= 40:
                        lit = True
                        break
                if not lit:
                    continue
                if last is None or x - last > 7:
                    first, count = x, 0
                last, count = x, count + 1
                if first <= x0 + 72 and count >= 65 and x - first >= 80:
                    return {"start": [first, round(y0 + slope * (first - x0)) + dy],
                            "end": [last, y], "projected_barrel": [round(x0), round(y0)]}
    return None


def run(ctx) -> None:
    with ctx.step("hire_and_upgrade"):
        common.arrange_solo(ctx, points=tiers.FUNDS)
        for item, price in (("hire", 5000), ("upgrade_1", 3000), ("upgrade_1", 5000)):
            tiers._buy(ctx, item, price, common.FACTORY_STATIONS)

    with ctx.step("capture_barrel"):
        x, y, z = common.FACTORY_OPEN_FLOOR
        camera = x + 100, y - 12, z
        yaw = round(math.degrees(math.atan2(48, -100)))
        pitch = 6
        ctx.send(f"teleport {' '.join(map(str, camera))} {yaw} {pitch}")
        point = f"stage_companion 0 {x} {y} {z}"
        ctx.send(point)
        tiers._place(ctx, (x, y + 200, z), mode="firing_target")
        ctx.send("face_companions 90")
        time.sleep(0.3)
        player = ctx.probe("players")
        eye = oracles.parse_vec(player["eye"])
        yaw, pitch = int(player["yaw"]), int(player["pitch"])
        control = capture.read_png(ctx.capture("factory_barrel_control").path)
        negative = capture.read_png(ctx.capture("factory_barrel_no_shots").path)

        cursor = ctx.tail.cursor()
        ctx.send(f"{point} fire")
        ctx.wait_event("BZ_EVENT", "COMPANION_FIRE", since=cursor, timeout_s=12.0,
                       held="zombie_mg42", muzzle="tag_flash")
        frames = ctx.capture_burst("factory_barrel", 56, 0.055)
        ctx.tail.poll()
        shots = [event.fields for event in ctx.tail.events_since(
            cursor, "BZ_EVENT", "COMPANION_FIRE", held="zombie_mg42", muzzle="tag_flash"
        )]
        paths = []
        for shot in shots:
            path = tuple(_project(_world_vec(shot[key]), eye, yaw, pitch, control)
                         for key in ("muzzle_pos", "aim_pos"))
            # Barrel pose changes by less than a pixel between many rounds.
            path = tuple(tuple(round(v) for v in pos) for pos in path)
            if path not in paths:
                paths.append(path)

        ctx.require("unmodified_tracer_settings",
                    all(ctx.tail.dvar_history(name)[-1:] == [value] for name, value in (
                        ("cg_tracerchance", "0.2"), ("cg_tracerSpeed", "7500"), ("cg_tracerlength", "160"),
                    )), "stock tracer chance, speed and length")
        ctx.require("negative_control_has_no_streak", _streak(negative, control, paths) is None,
                    "same camera and walker with Companion combat paused")
        found = None
        for frame in frames:
            found = _streak(capture.read_png(frame.path), control, paths)
            if found:
                common.record(ctx, "visible_streak", {"frame": frame.label, **found})
                break
        ctx.require("streak_begins_near_barrel", found is not None,
                    f"checked {len(frames)} frames against {len(paths)} projected shot paths")
