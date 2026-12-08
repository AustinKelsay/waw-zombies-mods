"""Which copy of a weapon file a map runs (Base Zombies ADR-0012 "Which copy of a weapon a map runs"). RUN ON THE RIG.

``box_copies_classic_<map>`` boots a Stock Map in **Classic Mode** and, for a gun the map has natively that
the Mystery Box union also links into ``mod.ff`` as a zero-FX copy:

- reads ``WeaponMaxAmmo`` of the gun in hand (``probe weapons`` ``max``): 3x the stock maxAmmo means the
  ``.iwd`` (ADR-0005) or ``mod.ff`` copy runs; 1x means the map's own zone copy;
- fires it and a control gun that is NOT linked into ``mod.ff`` while ffmpeg records the view, and
  compares the muzzle-flash brightness peaks: no flash on the linked gun while the control flashes
  means the zero-FX ``mod.ff`` copy wins on its native map (a Classic regression);
- optionally fires the Wunderwaffe (review S5) with ``developer 1`` and requires no sound error.

Every number is recorded in the report for the ADR, whatever the verdict.
"""

from __future__ import annotations

import re
import subprocess
import time
from dataclasses import dataclass

import _common as common
import _matrix
from build_mod import STOCK_3X_AMMO_WEAPONS as STOCK_MAX
from waw_harness.capture import Image, read_png
from waw_harness.scenarios import Scenario

CLIP_FPS = 30
CLIP_SECONDS = 2.0
CLIP_WIDTH = 640
# A flash lifts the mean luminance of the lower-centre view (where the muzzle sits) by a few units.
FLASH_MIN = 2.0
FLASH_RATIO_MIN = 0.4  # linked gun's peak vs the control's
SOUND_ERROR_RE = re.compile(r"(?i)invalid file|(unknown|missing|couldn't find|can't find|unable to find|not found|stream).*(sound|snd|alias|\.wav)")


@dataclass(frozen=True)
class CopyCheck:
    short: str
    linked: str  # native gun the union also links into mod.ff
    stock_max: int  # its stock maxAmmo (the zone copy)
    control: str  # native gun not linked into mod.ff
    stand: tuple[int, int, int]
    yaw: int
    tesla: bool = False


CHECKS = {
    "factory": CopyCheck("factory", "zombie_ppsh", STOCK_MAX["zombie_ppsh"], "zombie_thompson", (-40, -260, 1), 90, tesla=True),
    "prototype": CopyCheck("prototype", "springfield", STOCK_MAX["springfield"], "thompson", (-40, 205, 1), 90),
    "sumpf": CopyCheck("sumpf", "tesla_gun", STOCK_MAX["tesla_gun"], "zombie_thompson", (9924, 706, -527), 90, tesla=True),
}


def scenario(short: str) -> Scenario:
    return Scenario(
        id=f"box_copies_classic_{short}",
        title=f"Classic {_matrix.PLANS[short].map_name}: which copy of a box-linked weapon runs",
        map_name=_matrix.PLANS[short].map_name,
        tiers=("nightly",),
        dvars=common.CLASSIC_DVARS + (("developer", "1"),),
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=720.0 if short == "sumpf" else 420.0,
        render_timeout_s=0.0 if short == "sumpf" else None,  # Shi No Numa: wait_lit() below instead
    )


def lower_centre_luma(image: Image, step: int = 3) -> float:
    x0, y0 = int(image.width * 0.35), int(image.height * 0.45)
    x1, y1 = int(image.width * 0.85), int(image.height * 0.95)
    total = count = 0
    for y in range(y0, y1, step):
        for x in range(x0, x1, step):
            px = image.pixel(x, y)
            if len(px) >= 3:
                total += 0.299 * px[0] + 0.587 * px[1] + 0.114 * px[2]
            else:  # grey (some capture backends)
                total += px[0]
            count += 1
    return total / count if count else 0.0


def flash_peak(ctx, label: str) -> float:
    """Fire once while recording; the clip's luminance peak over its first-0.3 s baseline."""
    ox, oy, width, height = ctx.client_region()
    pattern = ctx.evidence.frames_dir / f"{label}_%03d.png"
    cmd = [
        "ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab", "-framerate", str(CLIP_FPS),
        "-video_size", f"{width}x{height}", "-i", f"{ctx.display}+{ox},{oy}",
        "-t", str(CLIP_SECONDS), "-vf", f"scale={CLIP_WIDTH}:-1", str(pattern),
    ]
    recorder = subprocess.Popen(cmd, stdin=subprocess.DEVNULL)
    time.sleep(0.6)
    ctx.refocus()
    with ctx.input.hold_button(1):
        time.sleep(0.15)
    recorder.wait(timeout=CLIP_SECONDS + 15.0)
    frames = sorted(ctx.evidence.frames_dir.glob(f"{label}_*.png"))
    ctx.require(f"{label}_clip_recorded", len(frames) >= CLIP_FPS, f"{len(frames)} frames")
    lumas = [lower_centre_luma(read_png(path)) for path in frames]
    baseline = max(lumas[: CLIP_FPS // 3])
    peak = max(lumas) - baseline
    common.record(ctx, f"{label}_flash", {"baseline": round(baseline, 2), "peak": round(peak, 2), "frames": len(frames)})
    return peak


def wait_lit(ctx, max_s: float = 300.0) -> float:
    """Shi No Numa's intro fade can keep the view black for minutes; flash peaks mean nothing until it lifts."""
    deadline = time.time() + max_s
    luma = 0.0
    while time.time() < deadline:
        frame = ctx.capture("lit_check")
        luma = lower_centre_luma(read_png(frame.path))
        if luma >= 8.0:
            break
        time.sleep(5.0)
    common.record(ctx, "view_luma_before_firing", round(luma, 2))
    ctx.require("view_rendered", luma >= 8.0, f"lower-centre luma {luma:.2f} after {max_s:.0f}s")
    return luma


def hold(ctx, weapon: str) -> dict[str, str]:
    ctx.send(f"give_weapon {weapon}")
    deadline = time.time() + 6.0
    probe: dict[str, str] = {}
    while time.time() < deadline:
        probe = ctx.probe("weapons")
        if probe.get("current") == weapon:
            break
        time.sleep(0.3)
    ctx.require(f"{weapon}_in_hand", probe.get("current") == weapon, str(probe))
    common.settle(ctx, strict=False)
    return probe


def runner(short: str):
    check = CHECKS[short]

    def run(ctx) -> None:
        with ctx.step("arrange"):
            ctx.send("ping")
            ctx.send("invuln 1")
            ctx.send("freeze_ai 1")
            common.stand_at(ctx, check.stand, check.yaw)
            ctx.send(f"face {check.yaw} -10")  # at the wall ahead, a little up: nothing in the way
            wait_lit(ctx)

        with ctx.step("linked_gun_copy"):
            probe = hold(ctx, check.linked)
            max_ammo = int(probe.get("max", "-1"))
            common.record(ctx, "linked_max_ammo", {"weapon": check.linked, "max": max_ammo, "stock": check.stock_max})
            ctx.require("max_ammo_known", max_ammo > 0, str(probe))
            linked_peak = flash_peak(ctx, f"{short}_{check.linked}")

        with ctx.step("control_gun"):
            hold(ctx, check.control)
            control_peak = flash_peak(ctx, f"{short}_{check.control}")

        with ctx.step("verdict"):
            copy = "zone" if max_ammo == check.stock_max else ("iwd_or_mod_ff" if max_ammo == 3 * check.stock_max else "other")
            common.record(ctx, "verdict", {"copy_by_max_ammo": copy, "linked_peak": linked_peak, "control_peak": control_peak})
            ctx.require("control_flashes", control_peak >= FLASH_MIN, f"control peak {control_peak:.2f}")
            ctx.require(
                "linked_gun_keeps_its_flash_in_classic",
                linked_peak >= FLASH_RATIO_MIN * control_peak,
                f"{check.linked} peak {linked_peak:.2f} vs control {control_peak:.2f} (copy by maxAmmo: {copy})",
            )

        if check.tesla:
            with ctx.step("wunderwaffe_sounds"):
                cursor = len(ctx.tail.text)
                hold(ctx, "tesla_gun")
                flash_peak(ctx, f"{short}_tesla_gun")
                time.sleep(1.0)
                ctx.tail.poll()
                bad = [line.strip() for line in ctx.tail.text[cursor:].splitlines() if SOUND_ERROR_RE.search(line)]
                common.record(ctx, "tesla_sound_lines", bad[:10])
                ctx.require("no_wunderwaffe_sound_errors", not bad, "; ".join(bad[:3]))

        with ctx.step("assert_clean_console"):
            ctx.tail.poll()
            errors = ctx.tail.fatal_errors(0)
            ctx.require("no_fatal_console_lines", not errors, "; ".join(errors[:3]))

    return run
