"""Labelled captures of every Elite kind on every Stock Map, Enhanced Mode (#364 close-out, ADR-0015, #106).

Builds on ``_elite_director`` and ``_pack_leader``. Arrange: invulnerable host on the map's open floor, AI pinned,
``pin_elite brute`` (round 12's scheduled Elite is a Brute), ``set_round 11`` during round 1, then round 1's own
zombies knifed until round 12 starts. Stock drops are held at the cap for round 12 (``fill_powerup_cap``): a Nuke
grabbed beside the host would kill an Elite with no attacker (#360).

One Elite at a time, so the variant probe's detail fields and the single HUD line are that Elite's:
  - Brute: the round's scheduled Elite, promoted by the director from round 12's own zombies (``forced=0``);
  - Charger, then Volatile: ``pin_elite <kind>`` and ``force_elite <kind>`` (``forced=1``) once the one before is
    knifed. Round 12 plans one Elite, so the director promotes nothing else.

Each is let in past its window (``freeze_ai 0`` until ``hunting=1``: on Nacht der Untoten, one moved while still
seeking its entrance is killed by stock zombie_assure_node()), then held SHOT_RANGE ahead facing the host
(``move_variant ... hold``) with the host looking at it, so the Elite and its HUD line (top-right lane, y 132) are in
one frame. Assert, per kind: the promote event's ``kind``, the HUD ``event=hud;state=show`` line's text and lane y,
the variant probe's ``id`` (its kind) and ``elite_hud`` (``0:<CALLOUT>``, the only line). Capture
``<map>_<kind>.png`` and a short ``<map>_<kind>_pulse`` burst for the kind's pulse. The Brute and the Charger are then
knifed (a real melee kill at 1 health); the Volatile is captured last and left alive (no death burst in the frames).

Shi No Numa's black intro fade can start minutes after spawn (see ``elite_hellhound_sumpf`` and the matrix notes):
its boot skips the non-blank wait (``render_timeout_s=0``) and waits for a lit view with a longer timeout, with the
AI free until then (the fade can stall while the AI is frozen). Every capture first requires a lit view.
"""

from __future__ import annotations

import dataclasses
import time
from dataclasses import dataclass

import _common as common
import _elite_director as ed
import _pack_leader as pl
from waw_harness import oracles
from waw_harness.scenarios import Scenario

KINDS = ("brute", "charger", "volatile")
CALLOUTS = {"brute": "BRUTE", "charger": "CHARGER", "volatile": "VOLATILE"}  # v.callout in maps\_bz_variants
HUD_Y = ed.HUD_Y[0]  # one line up: slot 0, lane y 132 in Enhanced Mode
ROUND = 12
MIN_LUMA = 12.0  # a lit view, past the stock intro fade
LIT_TIMEOUT_S = 60.0
DARK_INTRO_LIT_TIMEOUT_S = 300.0  # Shi No Numa's fade can start over 2 minutes after spawn on the rig
FORCE_TIMEOUT_S = 240.0


@dataclass(frozen=True)
class Stage:
    """Where a map's captures stand and park its Elites."""

    short: str
    floor: ed.Floor
    shot_range: int  # the Elite is held this far ahead of the host along floor.yaw
    dark_intro: bool = False

    @property
    def park(self) -> tuple[int, int, int]:
        return self.floor.ahead(self.shot_range)


# Shi No Numa: the starting hut's hound lane (``_pack_leader.SHI_NO_NUMA``, open floor y 430-600 at x 10500), the
# Elite 120 units down it, where elite_charger_sumpf captured its Charger. max_run_cycle is unused here.
SUMPF_FLOOR = ed.Floor(pl.SHI_NO_NUMA.map_name, pl.SHI_NO_NUMA.floor, pl.SHI_NO_NUMA.yaw, 4)

STAGES = {
    "prototype": Stage("prototype", ed.NACHT, 160),
    "asylum": Stage("asylum", ed.VERRUCKT, 160),
    "sumpf": Stage("sumpf", SUMPF_FLOOR, pl.SHI_NO_NUMA.shot_range, dark_intro=True),
    "factory": Stage("factory", ed.DER_RIESE, 160),
}


def scenario_id(short: str) -> str:
    return f"elite_captures_{short}"


def frame_label(short: str, kind: str) -> str:
    return f"{short}_{kind}"


def scenario(short: str) -> Scenario:
    stage = STAGES[short]
    spec = ed.enhanced_scenario(
        scenario_id(short),
        f"Elite captures on {stage.floor.map_name}, Enhanced Mode round 12: a labelled frame of the Brute, Charger "
        "and Volatile with its HUD line, each kind asserted on its promote event, HUD line and variant probe (#364)",
        stage.floor,
        timeout_s=2700.0 if stage.dark_intro else 2400.0,
    )
    if stage.dark_intro:
        spec = dataclasses.replace(spec, render_timeout_s=0.0)  # wait_lit() below instead
    return spec


def view_luma(ctx) -> float:
    w, h = ctx.window.client_size
    ox, oy = ctx.window.client_origin
    region = (ox + w // 4, oy + h // 4, w // 2, h // 2)
    return oracles.mean_luma(common.capture_region_image(ctx, "view_check", region))


def wait_lit(ctx, timeout_s: float) -> float:
    deadline = time.monotonic() + timeout_s
    lit = view_luma(ctx)
    while lit < MIN_LUMA and time.monotonic() < deadline:
        time.sleep(2.0)
        lit = view_luma(ctx)
    return lit


def arrange(ctx, stage: Stage) -> int:
    """Invulnerable host on the open floor, AI pinned, round 12's Elite a Brute; returns the cursor before round 12."""
    common.arrange_solo(ctx, points=ed.FUNDS, freeze=not stage.dark_intro)
    ctx.wait_event("BZ_EVENT", "ROUND_START", since=ctx.tail.map_cursor(), timeout_s=120.0)
    if stage.dark_intro:
        lit = wait_lit(ctx, DARK_INTRO_LIT_TIMEOUT_S)
        common.record(ctx, "intro_luma", round(lit, 2))
        ctx.require("view_lit_after_intro", lit >= MIN_LUMA, f"mean luma {lit:.1f}")
        ctx.send("freeze_ai 1")
    pin = ctx.send("pin_elite brute")
    ctx.require("elite_kind_pinned", "pin=elite_brute" in pin.ack.raw, pin.ack.raw)
    ctx.send(f"set_round {ROUND - 1}")
    pl.stand(ctx, stage.floor.spot, stage.floor.yaw)
    return ctx.tail.cursor()


def promote_scheduled_brute(ctx, stage: Stage, r12: int):
    """Round 12's scheduled Elite, promoted from the round's own zombies (other zombies knifed meanwhile)."""
    promotes = ed.wait_promotions(ctx, stage.floor, r12, ROUND, 1)
    return promotes[0]


def force(ctx, kind: str, cursor: int):
    """``force_elite <kind>``, retried while no fresh stock zombie is up (ok=0, no_fresh_zombie)."""
    pin = ctx.send(f"pin_elite {kind}")
    ctx.require(f"{kind}_pinned", f"pin=elite_{kind}" in pin.ack.raw, pin.ack.raw)
    forced = None
    deadline = time.monotonic() + FORCE_TIMEOUT_S
    while forced is None and time.monotonic() < deadline:
        reply = ctx.bridge.send(f"force_elite {kind}")
        if reply.ok:
            forced = reply.ack.raw
        else:
            time.sleep(2.0)
    common.record(ctx, f"force_elite_{kind}", str(forced))
    ctx.require(f"force_elite_{kind}", forced is not None, str(pl.variant(ctx)))
    return ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=15.0, event="promote", id=f"elite_{kind}")


def check_kind(ctx, kind: str, promote, cursor: int, *, forced: bool) -> dict[str, str]:
    """The promote event, the HUD line and the variant probe all name this kind, and it is the only Elite up."""
    vid = f"elite_{kind}"
    callout = CALLOUTS[kind]
    common.record(ctx, f"promote_{kind}", promote.raw)
    f = promote.fields
    ctx.require(f"{kind}_promote_kind", f.get("kind") == kind, promote.raw)
    ctx.require(f"{kind}_promote_round_{ROUND}", f.get("round") == str(ROUND), promote.raw)
    ctx.require(f"{kind}_promote_forced_{int(forced)}", f.get("forced") == str(int(forced)), promote.raw)
    hud = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=10.0, event="hud", state="show", id=vid)
    common.record(ctx, f"hud_{kind}", hud.raw)
    ctx.require(f"{kind}_hud_text", hud.fields.get("text") == callout, hud.raw)
    ctx.require(f"{kind}_hud_lane_y_{HUD_Y}", hud.fields.get("y") == str(HUD_Y), hud.raw)
    state = pl.variant(ctx)
    common.record(ctx, f"state_{kind}", state)
    # The probe's detail fields describe the first live variant; its id is the Elite's kind.
    ctx.require(f"{kind}_probe_kind", state.get("id") == vid, str(state))
    ctx.require(f"{kind}_only_elite", [v for v, _ in ed.live_elites(ctx)] == [vid], str(state))
    ctx.require(f"{kind}_probe_hud_line", state.get("elite_hud") == f"0:{callout}", str(state))
    return state


def let_in(ctx, kind: str, timeout_s: float = 150.0) -> dict[str, str]:
    """AI free until the Elite is past its window and hunting the invulnerable host, then pinned again."""
    vid = f"elite_{kind}"
    ctx.send("freeze_ai 0")
    state = pl.variant(ctx)
    deadline = time.monotonic() + timeout_s
    try:
        while time.monotonic() < deadline and state.get("hunting") != "1":
            time.sleep(1.0)
            state = pl.variant(ctx)
            ctx.require(f"{kind}_alive_while_let_in", vid in state.get("variants", ""), str(state))
    finally:
        ctx.send("freeze_ai 1")
    ctx.require(f"{kind}_past_its_window", state.get("hunting") == "1", str(state))
    common.record(ctx, f"let_in_{kind}", state)
    return state


def capture_kind(ctx, stage: Stage, kind: str) -> None:
    """The Elite held SHOT_RANGE ahead, facing the host, who looks at it: the Elite and its HUD line in one frame."""
    vid = f"elite_{kind}"
    yaw = stage.floor.yaw
    reply = ctx.send("move_variant {} {} {} {} 0 {} hold".format(vid, *stage.park, (yaw + 180) % 360))
    common.record(ctx, f"parked_{kind}", reply.ack.raw)
    ctx.send("freeze_ai 1")
    pl.stand(ctx, stage.floor.spot, yaw)
    ctx.send(f"face {yaw} 5")
    lit = wait_lit(ctx, LIT_TIMEOUT_S)
    common.record(ctx, f"luma_{kind}", round(lit, 2))
    ctx.require(f"{kind}_view_lit", lit >= MIN_LUMA, f"mean luma {lit:.1f}")
    state = pl.variant(ctx)
    ctx.require(f"{kind}_held_in_view", state.get("id") == vid and state.get("elite_hud") == f"0:{CALLOUTS[kind]}",
                str(state))
    ctx.refocus()
    ctx.capture(frame_label(stage.short, kind))
    ctx.capture_burst(f"{frame_label(stage.short, kind)}_pulse", 6, 0.2)


def knife_kind(ctx, stage: Stage, kind: str, cursor: int, attempts: int = 6) -> None:
    """A real knife kill of the Elite at 1 health; its HUD line clears with it."""
    vid = f"elite_{kind}"
    floor = stage.floor
    death = None
    for _ in range(attempts):
        ctx.send("move_variant {} {} {} {} 1 {} hold".format(vid, *floor.knife_target, (floor.yaw + 180) % 360))
        ctx.send("freeze_ai 1")
        pl.stand(ctx, floor.spot, floor.yaw)
        ctx.refocus()
        ctx.input.press("v", 0.15)
        found = ctx.tail.wait_until(
            lambda t: [e for e in pl.variant_events(ctx, cursor, "death") if e.fields.get("id") == vid], 8.0,
            alive=ctx.session.alive)
        if found:
            death = [e for e in pl.variant_events(ctx, cursor, "death") if e.fields.get("id") == vid][0]
            break
    ctx.require(f"{kind}_knifed", death is not None, str(pl.variant(ctx)))
    common.record(ctx, f"death_{kind}", death.raw)
    clear = ctx.wait_event("BZ_EVENT", "VARIANT", since=cursor, timeout_s=10.0, event="hud", state="clear", id=vid)
    ctx.require(f"{kind}_hud_line_cleared", clear.fields.get("reason") == "death", clear.raw)
    ctx.require(f"{kind}_no_elite_left", ed.live_elites(ctx) == [], str(pl.variant(ctx)))


def run(ctx, short: str) -> None:
    stage = STAGES[short]
    with ctx.step("arrange"):
        since = arrange(ctx, stage)

    with ctx.step("act_clear_round_one"):
        ed.clear_until(ctx, stage.floor, since, ROUND)
        r12 = ctx.tail.first_since(since, "BZ_EVENT", "ROUND_START", round=str(ROUND))
        ctx.send("fill_powerup_cap")

    for i, kind in enumerate(KINDS):
        with ctx.step(f"capture_{kind}"):
            cursor = ctx.tail.cursor()
            if kind == "brute":
                promote = promote_scheduled_brute(ctx, stage, r12.offset)
                check_kind(ctx, kind, promote, r12.offset, forced=False)
            else:
                promote = force(ctx, kind, cursor)
                check_kind(ctx, kind, promote, cursor, forced=True)
            let_in(ctx, kind)
            capture_kind(ctx, stage, kind)
        if i < len(KINDS) - 1:
            with ctx.step(f"knife_{kind}"):
                knife_kind(ctx, stage, kind, ctx.tail.cursor())

    with ctx.step("assert_clean"):
        ctx.send("pin_elite any")
        pl.no_missing_assets(ctx)
        errors = ctx.tail.fatal_errors(since)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
