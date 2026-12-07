"""Blade Boomerang real throw: no green effect and no missing sound alias (playtest bug).

Arrange: invulnerable host, AI pinned, a frozen zombie ahead in an open Nacht lane.
Act: buy the Blade Boomerang from its Nacht wall buy with real F (it fills the Melee Slot, ADR-0011),
then throw it with the real melee key (V), without Brawler and again with Brawler II, while ffmpeg
records the game window at 30 fps (the throw, hit and catch take about a second, too fast for the
one-frame-a-second ``import`` grabs). The clip also shows the borrowed throw viewmodel.
Assert (hard): the throw and the catch events fire, the blade hits the zombie, no recorded frame grows
a green-dominant patch over the pre-throw baseline (the Raygun impact and the powerup grab were the
green fallbacks of the blade's hit and trail, the latter on every map without ``wire_sparks_oneshot``,
Nacht among them), and the engine logged no missing sound alias.
The fire sound itself is not audible to the harness; the weapon file's sound aliases are asserted
offline (``tests/test_bz_phase2_foundation.py``).
"""

import re
import subprocess
import time

import _common as common
import _matrix
from waw_harness import oracles
from waw_harness.capture import Image, read_png
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="boomerang_throw_fx",
    title="Blade Boomerang (Melee Slot): a real melee throw shows no green effect and no missing sound alias",
    map_name="nazi_zombie_prototype",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=480.0,
)

FUNDS = 60000
BOOMERANG_COST = 5000
PLAN = _matrix.NACHT.stations
STAND = (-140, 330, 1)
FACE_YAW = 270  # -y: 520u of open lane, a full-range throw (probed on the rig)
# Keep the target on the player's side of the support column. The faster
# Double Pack-a-Punch throw samples different points on the outbound arc.
ZOMBIE_AT = (-140, 260, 1)
TARGET_HEALTH = 100000  # survives every throw, so the next tier never finds the lane empty
PLACE_TOLERANCE = 8  # units from ZOMBIE_AT
PLACE_ATTEMPTS = 3
CLIP_FPS = 30
CLIP_SECONDS = 3.0
CLIP_WIDTH = 640
# A pixel is green-dominant when green clearly beats red and blue. The raygun impact and the
# powerup grab both light the view with such pixels; blood, steel and the bunker do not.
GREEN_MIN = 110
GREEN_RATIO = 1.35
GREEN_EXTRA_FRACTION = 0.004  # of the centre crop, over the pre-throw baseline
SOUND_ALIAS_ERROR_RE = re.compile(r"(?i)(unknown|missing|couldn't find|can't find|unable to find|not found).*sound")


def centre_crop(image: Image) -> tuple[int, int, int, int]:
    """Centre of the view, above the viewmodel: x 25-75%, y 15-65%."""
    return int(image.width * 0.25), int(image.height * 0.15), int(image.width * 0.5), int(image.height * 0.5)


def green_fraction(image: Image, step: int = 2) -> float:
    x0, y0, w, h = centre_crop(image)
    hits = total = 0
    for y in range(y0, min(y0 + h, image.height), step):
        for x in range(x0, min(x0 + w, image.width), step):
            r, g, b = image.pixel(x, y)[:3]
            total += 1
            if g >= GREEN_MIN and g > r * GREEN_RATIO and g > b * GREEN_RATIO:
                hits += 1
    return hits / total if total else 0.0


def start_clip(ctx, label: str) -> subprocess.Popen:
    ox, oy, width, height = ctx.client_region()
    pattern = ctx.evidence.frames_dir / f"{label}_%03d.png"
    cmd = [
        "ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab", "-framerate", str(CLIP_FPS),
        "-video_size", f"{width}x{height}", "-i", f"{ctx.display}+{ox},{oy}",
        "-t", str(CLIP_SECONDS), "-vf", f"scale={CLIP_WIDTH}:-1", str(pattern),
    ]
    return subprocess.Popen(cmd, stdin=subprocess.DEVNULL)


def place_target(ctx, tier: str) -> None:
    """Pin a live target and protect it from the stock stuck-zombie cull."""
    seen = []
    for attempt in range(1, PLACE_ATTEMPTS + 1):
        ctx.send("spawn_zombie_at {} {} {} firing_target {}".format(*ZOMBIE_AT, TARGET_HEALTH))
        ctx.send("freeze_ai 1")
        time.sleep(1.0)
        seen = oracles.parse_ai(ctx.probe("ai"))
        placed = [z for z in seen if abs(z.x - ZOMBIE_AT[0]) <= PLACE_TOLERANCE and abs(z.y - ZOMBIE_AT[1]) <= PLACE_TOLERANCE]
        if placed and placed[0].health >= TARGET_HEALTH:
            common.record(ctx, f"{tier}_target", {"attempt": attempt, "zombie": placed[0].__dict__})
            return
    ctx.require(f"{tier}_target_placed", False, str([z.__dict__ for z in seen]))


def throw_and_check(ctx, tier: str, brawler: str, primaries: str) -> None:
    """One real throw at a fresh frozen zombie: events, hit, and no green frame in the recorded clip."""
    with ctx.step(f"arrange_{tier}"):
        common.stand_at(ctx, STAND, FACE_YAW)
        weapons = ctx.probe("weapons")
        ctx.require(f"{tier}_in_melee_slot", weapons.get("melee") == "boomerang"
                    and weapons.get("boomerang_out") == "0", str(weapons))
        common.settle(ctx)
        place_target(ctx, tier)
        ctx.capture(f"{tier}_before_throw_full")

    with ctx.step(f"act_throw_{tier}"):
        ctx.refocus()
        # click(x, y) is for menus: its pointer approach also moves the in-game aim.
        # Reassert the view after station input, then fire without a mouse movement.
        ctx.send(f"face {FACE_YAW} 0")
        view = ctx.probe("players")
        yaw = int(view["yaw"]) % 360
        ctx.require(f"{tier}_aim_on_lane", abs(yaw - FACE_YAW) <= 1 and abs(int(view["pitch"])) <= 1, str(view))
        cursor = ctx.tail.cursor()
        recorder = start_clip(ctx, f"clip_{tier}")
        time.sleep(0.6)  # ffmpeg start-up: the first frames are the pre-throw baseline
        ctx.input.press("v", 0.1)
        thrown = ctx.wait_event("BZ_EVENT", "SPECIAL_BOOMERANG_THROW", since=cursor, timeout_s=4.0)
        caught = ctx.wait_event("BZ_EVENT", "SPECIAL_BOOMERANG_RETURN", since=cursor, timeout_s=8.0)
        recorder.wait(timeout=CLIP_SECONDS + 15.0)
        common.record(ctx, f"{tier}_throw", thrown.fields)
        common.record(ctx, f"{tier}_return", caught.fields)
        hits = int(caught.fields.get("outbound_hits", "0")) + int(caught.fields.get("return_hits", "0"))
        ctx.require(f"{tier}_brawler_tier", thrown.fields.get("brawler") == brawler, thrown.raw)
        weapons = ctx.probe("weapons")
        ctx.require(f"{tier}_primaries_unchanged", weapons.get("primaries") == primaries, str(weapons))
        ctx.require(f"{tier}_recorder_finished", recorder.returncode == 0, f"ffmpeg exit {recorder.returncode}")
        ctx.require(f"{tier}_blade_hit_the_zombie", hits >= 1, caught.raw)

    with ctx.step(f"assert_no_green_{tier}"):
        clip = sorted(ctx.evidence.frames_dir.glob(f"clip_{tier}_*.png"))
        ctx.require(f"{tier}_clip_recorded", len(clip) >= CLIP_FPS, f"{len(clip)} frames")
        fractions = [green_fraction(read_png(path)) for path in clip]
        baseline = max(fractions[: CLIP_FPS // 3])  # the first 0.3 s, before the click
        peak = max(fractions)
        worst = clip[fractions.index(peak)].name
        common.record(ctx, f"{tier}_green", {"frames": len(clip), "baseline": round(baseline, 5), "peak": round(peak, 5),
                                             "worst_frame": worst})
        ctx.require(f"{tier}_no_green_effect", peak - baseline <= GREEN_EXTRA_FRACTION,
                    f"peak green {peak:.4f} vs baseline {baseline:.4f} (allowed +{GREEN_EXTRA_FRACTION}) in {worst}")


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)

        primaries = ctx.probe("weapons").get("primaries", "")

    with ctx.step("act_buy_boomerang"):
        event = common.buy_from_wall(ctx, "blade_boomerang")
        ctx.require("boomerang_cost", int(event.fields["cost"]) == BOOMERANG_COST, event.raw)
        weapons = ctx.probe("weapons")
        common.record(ctx, "weapons_after_buy", weapons)
        ctx.require("boomerang_in_melee_slot", weapons.get("melee") == "boomerang", str(weapons))
        ctx.require("boomerang_uses_no_primary_slot", weapons.get("primaries") == primaries, str(weapons))

    throw_and_check(ctx, "base", "0", primaries)

    with ctx.step("act_buy_brawler_ii"):
        common.buy_from_station(ctx, "perks", "btn_perk_brawler", "brawler", cost=common.BRAWLER_COST, spots=PLAN)
        common.buy_from_station(ctx, "perks", "btn_t2_brawler", "brawler", cost=common.BRAWLER_T2_COST, spots=PLAN)
    throw_and_check(ctx, "brawler_ii", "2", primaries)

    with ctx.step("assert_no_sound_alias_error"):
        ctx.tail.poll()
        bad = [line.strip() for line in ctx.tail.text.splitlines() if SOUND_ALIAS_ERROR_RE.search(line)]
        ctx.require("no_missing_sound_alias", not bad, "; ".join(bad[:3]))
        errors = ctx.tail.fatal_errors(0)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
