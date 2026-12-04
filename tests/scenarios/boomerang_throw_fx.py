"""Blade Boomerang real throw: no green effect and no missing sound alias (playtest bug).

Arrange: invulnerable host, AI pinned, a frozen zombie ahead in an open Nacht lane.
Act: buy the Blade Boomerang at the Arsenal Station with real F + click, then throw it with a real
left click, once per tier (base, Pack-a-Punch, Double Pack-a-Punch) while ffmpeg records the game window at 30 fps (the throw, hit and catch take about a
second, too fast for the one-frame-a-second ``import`` grabs).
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
    title="Blade Boomerang: a real throw shows no green effect and no missing sound alias",
    map_name="nazi_zombie_prototype",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=480.0,
)

FUNDS = 60000
BOOMERANG_COST = 5000
PLAN = _matrix.NACHT.wings["spawn"]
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
    """A live, pinned, full-health zombie standing on ZOMBIE_AT, checked before the throw.

    ``spawn_zombie_at`` moves the first live zombie, and the earlier tiers' throws killed theirs (800 and 1200
    damage against a round-1 zombie), so the next tier's target was whichever zombie the game had spawned
    since: moved once, with no check that it stood on the spot. The Double Pack-a-Punch throw once flew
    past with 0 hits. Now every attempt gives all zombies the big health (the target survives its throw),
    moves one onto the spot (then sets the health, so a freshly spawned one gets it too), re-pins the AI (``freeze_ai 1`` pins a new zombie where it now stands) and
    reads the spot back with ``probe ai``; the throw only starts once a zombie is seen on it.
    """
    seen = []
    for attempt in range(1, PLACE_ATTEMPTS + 1):
        ctx.send("spawn_zombie_at {} {} {}".format(*ZOMBIE_AT))
        ctx.send(f"zombie_health {TARGET_HEALTH}")  # after the move: an empty lane spawns a fresh zombie
        ctx.send("freeze_ai 1")
        time.sleep(1.0)
        seen = oracles.parse_ai(ctx.probe("ai"))
        placed = [z for z in seen if abs(z.x - ZOMBIE_AT[0]) <= PLACE_TOLERANCE and abs(z.y - ZOMBIE_AT[1]) <= PLACE_TOLERANCE]
        if placed and placed[0].health >= TARGET_HEALTH:
            common.record(ctx, f"{tier}_target", {"attempt": attempt, "zombie": placed[0].__dict__})
            return
    ctx.require(f"{tier}_target_placed", False, str([z.__dict__ for z in seen]))


def throw_and_check(ctx, tier: str, weapon: str, tier_flags: tuple[str, str] | None) -> None:
    """One real throw at a fresh frozen zombie: events, hit, and no green frame in the recorded clip."""
    ox, oy, width, height = ctx.client_region()
    with ctx.step(f"arrange_{tier}"):
        common.stand_at(ctx, STAND, FACE_YAW)
        place_target(ctx, tier)
        weapons = ctx.probe("weapons")
        ctx.require(f"{tier}_in_hand", weapons.get("current") == weapon, str(weapons))
        common.settle(ctx)
        ctx.capture(f"{tier}_before_throw_full")

    with ctx.step(f"act_throw_{tier}"):
        cursor = ctx.tail.cursor()
        ctx.refocus()
        recorder = start_clip(ctx, f"clip_{tier}")
        time.sleep(0.6)  # ffmpeg start-up: the first frames are the pre-throw baseline
        ctx.input.click(ox + width // 2, oy + height // 2)
        thrown = ctx.wait_event("BZ_EVENT", "SPECIAL_BOOMERANG_THROW", since=cursor, timeout_s=4.0)
        caught = ctx.wait_event("BZ_EVENT", "SPECIAL_BOOMERANG_RETURN", since=cursor, timeout_s=8.0)
        recorder.wait(timeout=CLIP_SECONDS + 15.0)
        common.record(ctx, f"{tier}_throw", thrown.fields)
        common.record(ctx, f"{tier}_return", caught.fields)
        hits = int(caught.fields.get("outbound_hits", "0")) + int(caught.fields.get("return_hits", "0"))
        if tier_flags is not None:
            ctx.require(f"{tier}_tier", (thrown.fields.get("pap"), thrown.fields.get("double_pap")) == tier_flags, thrown.raw)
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


def pack_a_punch(ctx, button: str, item: str, tier: str, double_status: str) -> None:
    common.open_station(ctx, "pap", spots=PLAN)
    cursor = ctx.tail.cursor()
    event = common.click_item(ctx, "pap", button, item, spots=PLAN)
    ctx.require(f"{item}_bought", event.fields.get("status") == "ok", event.raw)
    expected = {
        "ui_bz_pap_weapon": "Blade Boomerang",
        "ui_bz_pap_tier": tier,
        "ui_bz_pap_single_pap": "UPGRADED",
        "ui_bz_pap_double_pap": double_status,
        "ui_bz_score": f"POINTS: {event.fields['score']}",
    }

    def refreshed(tail):
        current = tail.dvar_snapshot()
        return all(current.get(name) == value for name, value in expected.items())

    updated = ctx.tail.wait_until(refreshed, 8.0, alive=ctx.session.alive)
    dvars = ctx.tail.dvar_snapshot()
    actual = {name: dvars.get(name) for name in expected}
    ctx.require(f"{item}_rows_refreshed_in_place", bool(updated), f"expected {expected}, got {actual}")
    # The server logs the row update before the client draws it.
    time.sleep(1.0)
    closed = ctx.tail.first_since(cursor, "BZ_EVENT", "STATION_CLOSE", menu="bz_station_pap")
    ctx.require(f"{item}_menu_still_open", closed is None)
    ctx.capture(f"{item}_station_updated")

    if item == "double_pap":
        repeated = common.click_item(ctx, "pap", button, item, spots=PLAN)
        ctx.require("maxed_pap_purchase_denied", repeated.fields["status"] == "already_owned", repeated.raw)
        ctx.require("maxed_pap_score_unchanged", repeated.fields["score"] == event.fields["score"], repeated.raw)
    common.close_station(ctx)


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)

    with ctx.step("act_buy_boomerang"):
        common.buy_from_station(ctx, "arsenal", "btn_elem_blade_boomerang", "blade_boomerang",
                                cost=BOOMERANG_COST, score_before=FUNDS, spots=PLAN)
        weapons = ctx.probe("weapons")
        common.record(ctx, "weapons_after_buy", weapons)
        ctx.require("boomerang_owned", "bz_blade_boomerang" in weapons.get("weapons", ""), str(weapons))

    throw_and_check(ctx, "base", "bz_blade_boomerang", ("0", "0"))

    with ctx.step("act_pack_a_punch"):
        pack_a_punch(ctx, "btn_pap_single", "single_pap", "PACK-A-PUNCH I", "UPGRADE 5000")
    throw_and_check(ctx, "pap", "bz_blade_boomerang_pap1", ("1", "0"))

    with ctx.step("act_double_pack_a_punch"):
        pack_a_punch(ctx, "btn_pap_double", "double_pap", "PACK-A-PUNCH II", "MAXED (II)")
    throw_and_check(ctx, "double_pap", "bz_blade_boomerang_pap2", ("1", "1"))

    with ctx.step("assert_no_sound_alias_error"):
        ctx.tail.poll()
        bad = [line.strip() for line in ctx.tail.text.splitlines() if SOUND_ALIAS_ERROR_RE.search(line)]
        ctx.require("no_missing_sound_alias", not bad, "; ".join(bad[:3]))
        errors = ctx.tail.fatal_errors(0)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
