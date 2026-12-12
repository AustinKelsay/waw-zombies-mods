"""Art capture for comparison with the North Star sheets: held weapons, world models and the companion pack.

Nacht. Capture the nine primary finishes, ADS and reload motion, a real portal throw,
the melee swing, deployed props, station fronts and a hired squad. The inventory and event
checks establish what was staged. The images still require visual review.
"""

from contextlib import contextmanager
import math
import subprocess
import time

import generate_bz_weapon_models as models
from _borrowed_weapons import wait_current
from _box_union import held_clip
import _common as common
import _matrix
from waw_harness.capture import read_png
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="art_capture",
    title="Art capture: held weapons, world models and the companion pack on Nacht",
    map_name="nazi_zombie_prototype",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=600.0,
)

WEAPON_SPOT = ((-40, 250, 1), 0)
SHOW_SPOT = (-40, 250, 1)
PRIMARIES = (*models.CUSTOM_WEAPON_VIEWMODELS, *models.CUSTOM_PAP_WEAPON_VIEWMODELS)
WORLD_MODELS = (
    *models.CUSTOM_WEAPON_WORLDMODELS.values(),
    *models.CUSTOM_PAP_WEAPON_WORLDMODELS.values(),
    *models.CUSTOM_SPECIAL_WEAPON_WORLDMODELS.values(),
    *models.CUSTOM_OFFHAND_WEAPON_WORLDMODELS.values(),
    *models.CUSTOM_WALLBUY_XMODELS,
    *models.CUSTOM_PROJECTILE_XMODELS,
    models.BONUS_POINTS_POWERUP_XMODEL,
)


@contextmanager
def motion(ctx, label, seconds=3, *, stop_on_exit=False):
    """The 300 ms flight and the club raise can fit between two ordinary PNG grabs."""
    x, y, width, height = ctx.client_region()
    path = ctx.evidence.frames_dir / f"{label}.mp4"
    with subprocess.Popen([
        "ffmpeg", "-stdin" if stop_on_exit else "-nostdin", "-loglevel", "error", "-y", "-f", "x11grab", "-framerate", "30",
        "-video_size", f"{width}x{height}", "-i", f"{ctx.display}+{x},{y}", "-t", str(seconds),
        "-vf", "scale=960:-2", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(path),
    ], stdin=subprocess.PIPE if stop_on_exit else subprocess.DEVNULL) as recorder:
        time.sleep(0.6)
        try:
            yield
        finally:
            if stop_on_exit:
                ended_early = recorder.poll() is not None
                recorder.communicate(input=b"q", timeout=10)
        if stop_on_exit:
            ctx.require(f"{label}_full_length", not ended_early, "recording stopped before the game clock")
        status = recorder.wait(timeout=seconds + 10)
    ctx.require(f"{label}_recorded", status == 0 and path.stat().st_size > 0, f"ffmpeg exit {status}")


def show_pose(mesh, angle):
    # Several world models pivot at the player's hand. Centre their actual bounds
    # in the frame, leaving room for the long Cryo Cannon at the oblique angle.
    axes = list(zip(*(p for p, _ in mesh.verts)))
    cx, cy, cz = [(max(a) + min(a)) / 2 for a in axes]
    span = max(max(a) - min(a) for a in axes)
    distance = max(16, span * 1.25)
    yaw = (180 if "boomerang" in mesh.name else 90) + angle
    rad = math.radians(yaw)
    x, y, z = SHOW_SPOT
    x += distance - cx * math.cos(rad) + cy * math.sin(rad)
    y -= cx * math.sin(rad) + cy * math.cos(rad)
    z += 60 - distance * math.tan(math.radians(18)) - cz
    return f"show_model {mesh.name} {round(x)} {round(y)} {round(z)} {yaw}"


def game_ms(ctx):
    return int(ctx.send("ping").ack.fields["t"])


def wait_until_ms(ctx, target):
    """A slow software renderer can spend several real seconds on a second of game time."""
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        remaining = target - game_ms(ctx)
        if remaining <= 0:
            return
        time.sleep(min(1.0, remaining / 1000))
    ctx.fail(f"Game clock did not reach {target} ms")


def equip(ctx, weapon):
    ctx.send(f"give_weapon {weapon}")
    wait_current(ctx, weapon)
    wait_until_ms(ctx, game_ms(ctx) + (2700 if weapon.startswith("bz_cryo_cannon") else 1500))
    ctx.refocus()


def capture_reload(ctx, weapon):
    """Record until the animation settles, including the motion after the ammo counter changes."""
    full = held_clip(ctx)
    with ctx.input.hold_button(1):
        time.sleep(0.3)
    wait_until_ms(ctx, game_ms(ctx) + 1000)
    spent = held_clip(ctx)
    ctx.require(f"{weapon}_spent", 0 < spent < full, f"clip {full} -> {spent}")
    # The Cryo counter refills at 2.65 s, well before the six-second animation ends.
    duration_ms = {"bz_cryo_cannon": 6000, "bz_multi_crossbow": 2000}[weapon]
    with motion(ctx, f"reload_{weapon}", 60, stop_on_exit=True):
        ctx.input.press("r", 0.18)
        wait_until_ms(ctx, game_ms(ctx) + duration_ms + 650)
        restored = held_clip(ctx)
        ctx.require(f"{weapon}_restored", restored == full, f"clip {spent} -> {restored}, expected {full}")


def capture_portal(ctx) -> None:
    with ctx.step("portal_throw"):
        common.buy_from_wall(ctx, "portal_grenade")
        common.stand_at(ctx, (-140, 330, 1), 270, 10)
        equip(ctx, "bz_portal_grenade")
        ctx.capture("vm_bz_portal_grenade")
        cursor = ctx.tail.cursor()
        # Record the full lifetime, including the accelerated closing cue.
        with motion(ctx, "portal_throw", 75, stop_on_exit=True):
            with ctx.input.hold_button(1):
                time.sleep(0.3)
            opened = ctx.wait_event("BZ_EVENT", "SPECIAL_PORTAL_OPEN", since=cursor, timeout_s=6)
            start = game_ms(ctx)
            wait_until_ms(ctx, start + 1600)
            ctx.capture("portal_settled")
            wait_until_ms(ctx, start + int(opened.fields["duration"]) * 1000 + 500)
            ctx.capture("portal_closed")


def station_light_pixels(image, station):
    """Measure the coloured glass in a centred, aspect-independent region of the saved frame."""
    # Keep the press sample above the moving rollers. Their marks can still
    # be visible if the 935 inlay has the wrong UVs or is completely dark.
    top, bottom, lit = {
        "perks": (0.16, 0.61, lambda r, g, b: g > 105 and g - r > 32 and g - b > 9),
        "class": (0.36, 0.58, lambda r, g, b: b > 99 and b - r > 40 and b - g > 12),
        "arsenal": (0.22, 0.53, lambda r, g, b: r > 85 and r - g > 30 and r - b > 42),
        "pap": (0.27, 0.44, lambda r, g, b: b > 95 and b - g > 22 and r - g > 8),
    }[station]
    h = image.height
    center, radius = image.width // 2, h // 8
    return sum(lit(*image.pixel(x, y)[:3])
               for y in range(int(h * top), int(h * bottom))
               for x in range(center - radius, center + radius))


def capture_stations(ctx):
    """Photograph both faces at the same distance, with the complete installed press upstairs."""
    x, y, z = SHOW_SPOT
    common.stand_at(ctx, SHOW_SPOT, 0, 18)
    for name in models.CUSTOM_STATION_XMODELS:
        station = name.removeprefix("bz_station_").removesuffix("_kiosk")
        for angled, suffix in ((False, ""), (True, "_angle")):
            if station == "pap":
                # The two separate rollers are missing from a bare cabinet.
                pos, yaw = ((527, 713, 145), 235) if angled else ((478, 729, 145), 270)
                common.stand_at(ctx, pos, yaw, 18)
            else:
                yaw = 215 if angled else 180
                ctx.send(f"show_model {name} {x + 86} {y} {z} {yaw}")
            wait_until_ms(ctx, game_ms(ctx) + 800)
            frame = ctx.capture(name + suffix)
            if station != "pap":
                ctx.send("show_model clear")
            image = read_png(frame.path)
            pixels = station_light_pixels(image, station)
            minimum = (image.height / 600) ** 2 * 160
            ctx.require(f"{name}{suffix}_lit", pixels >= minimum,
                        f"{pixels} lit pixels, expected at least {minimum:.0f}")
        if station == "pap":
            common.stand_at(ctx, SHOW_SPOT, 0, 18)


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=50000, freeze=False)
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=0, timeout_s=120)
        ctx.send("freeze_ai 1")

    for weapon in PRIMARIES:
        with ctx.step(f"held_{weapon}"):
            common.stand_at(ctx, *WEAPON_SPOT)
            equip(ctx, weapon)
            ctx.capture(f"vm_{weapon}")
            if weapon in ("bz_cryo_cannon", "bz_multi_crossbow"):
                with ctx.input.hold_button(3):
                    wait_until_ms(ctx, game_ms(ctx) + 1300)
                    ctx.capture(f"ads_{weapon}")
                capture_reload(ctx, weapon)

    capture_portal(ctx)

    with ctx.step("war_club_swing"):
        common.buy_from_wall(ctx, "war_club")
        common.stand_at(ctx, *WEAPON_SPOT)
        equip(ctx, "zombie_colt")
        cursor = ctx.tail.cursor()
        with motion(ctx, "swing_bz_war_club"):
            ctx.input.press("v", 0.15)
        ctx.wait_event("BZ_EVENT", "SPECIAL_WAR_CLUB_SMASH", since=cursor, timeout_s=6)
        wait_current(ctx, "zombie_colt")

    with ctx.step("world_models"):
        x, y, z = SHOW_SPOT
        ctx.send(f"teleport {x} {y} {z} 0 18")
        time.sleep(1.0)
        meshes = {m.name: m for m in models.build_all_meshes()}
        for name in WORLD_MODELS:
            for angle, suffix in ((0, ""), (35, "_angle")):
                ctx.send(show_pose(meshes[name], angle))
                time.sleep(0.6)
                ctx.capture(f"wm_{name}{suffix}")
                ctx.send("show_model clear")
        ctx.send(f"show_model bz_companion_rig {x + 40} {y} {z + 40} 180")
        time.sleep(0.6)
        ctx.capture("wm_bz_companion_rig_loose")
        ctx.send("show_model clear")

    with ctx.step("station_glass"):
        capture_stations(ctx)

    plan = _matrix.PLANS["prototype"]
    spots = plan.stations
    with ctx.step("hire"):
        common.open_station(ctx, "arsenal", spots=spots)
        for _ in range(3):
            common.click_item(ctx, "arsenal", "btn_companion_hire", "hire", spots=spots)
        common.close_station(ctx)
        time.sleep(2.0)

    with ctx.step("companion_backs"):
        # Companions turn toward whatever they move to or shoot, and they settle facing their owner. With the
        # AI frozen and the owner still, turn them away from the camera and look at their backs and sides.
        common.stand_at(ctx, spots["arsenal"])
        time.sleep(3.0)
        me = tuple(int(v) for v in ctx.probe("players")["origin"].split(","))
        rows = ctx.probe("companions")
        common.record(ctx, "companions", rows)
        ctx.require("three_companions", rows.get("count") == "3", str(rows))
        pts = []
        for i in range(int(rows.get("count", "0"))):
            _ident, origin, _yaw, _model, _down, _health = rows[f"c{i}"].split("/")
            pts.append(tuple(int(v) for v in origin.split(",")))
        cx = sum(p[0] for p in pts) / max(len(pts), 1)
        cy = sum(p[1] for p in pts) / max(len(pts), 1)
        away = int(math.degrees(math.atan2(cy - me[1], cx - me[0]))) % 360
        ctx.send(f"face {away} 6")
        for label, turn in (("back", 0), ("left_side", 90), ("right_side", -90), ("back_quarter", 35), ("front", 180)):
            ctx.send(f"face_companions {(away + turn) % 360}")
            time.sleep(0.6)
            ctx.capture(f"companions_{label}")
