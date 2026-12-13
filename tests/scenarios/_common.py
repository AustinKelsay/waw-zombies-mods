"""Shared helpers for real-input solo playthrough scenarios (TH-T4, #141).

Import from a scenario with ``import _common as common`` (``scenarios.load_scenario_file``
puts ``tests/scenarios/`` on ``sys.path``; files starting with ``_`` are never registered).

Scenario pattern (copy it for #126 4-Class, #132 Lucky, #133 Grenadier)::

    SCENARIO = Scenario(
        id="<file stem>", title="...", map_name="nazi_zombie_factory",
        tiers=("pr", "nightly"), dvars=common.ENHANCED_DVARS, launch_cmd="+map",  # never +devmap
        fresh_boot=True,               # when earlier purchases or a game over would leak in
        known_issues=("#NNN",),        # ctx.known_issue(...) checks waiting for a fix
    )

    def run(ctx):
        with ctx.step("arrange"):      # F11 bridge -> _bzt_agent: invuln, points, teleport, freeze
            common.arrange_solo(ctx, points=20000)
        with ctx.step("act_buy"):      # real held F + real click through the Station menu
            bought = common.buy_from_station(ctx, "class", "btn_class_<id>", "<id>", cost=common.CLASS_COST)
        with ctx.step("assert"):       # probes + pixels; known-bad -> ctx.known_issue(..., "#NNN")
            ...

Template notes for the upcoming tickets:

- **#126 4-Class roster:** ``buy_from_station(ctx, "class", "btn_class_<id>", "<id>", cost=...)``
  per roster entry, then ``ctx.probe("perks")["class"]``; add each new button to
  ``menu_rects.json`` by rebuilding the test profile (no scenario change needed).
- **#132 Lucky kill-drop:** arrange a frozen zombie with ``spawn_zombie_at``, kill it with a real
  melee (``ctx.input.press("v")``, as ``war_club_swing`` does) or real fire (left click =
  ``+attack``), then wait on the drop event and ``probe world`` / ``probe ai``.
- **#133 Grenadier:** see ``grenadier_capacity`` (``probe weapons`` clips and reserve across a real
  round) and ``grenadier_blast_ring`` (``probe ai`` health deltas).
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

from waw_harness import oracles
from waw_harness.capture import Image, read_png
from waw_harness.scenarios import ScenarioFailure

# Enhanced Mode as the menus start it: every gate on, Companions included (#117).
ENHANCED_DVARS: tuple[tuple[str, str], ...] = (
    ("gauntlet_enabled", "0"),
    ("bz_enabled", "1"),
    ("bz_perks_enabled", "1"),
    ("bz_classes_enabled", "1"),
    ("bz_pap_enabled", "1"),
    ("bz_elements_enabled", "1"),
    ("bz_companions_enabled", "1"),
)
CLASSIC_DVARS: tuple[tuple[str, str], ...] = (
    ("gauntlet_enabled", "0"),
    ("bz_enabled", "0"),
)

# Worked-example prices (independent literals, from the shipped rules tables).
JUGGERNOG_COST = 2500
QUICK_REVIVE_COST = 1500
JUGGERNOG_T2_COST = 5000  # Perk Tier 2 is 2x the Standard Perk price (#125)
LIGHTWEIGHT_COST = 2500
LIGHTWEIGHT_T2_COST = 5000
CLASS_COST = 7000
WAR_CLUB_COST = 5000


@dataclass(frozen=True)
class StationSpot:
    station: str
    menu: str
    stand: tuple[int, int, int]
    yaw: int


# Der Riese kiosks (_bz_stations.gsc factory specs), standing 48u in front, facing them.
FACTORY_STATIONS = {
    "perks": StationSpot("perks", "bz_station_perks", (-245, -140, 1), 180),
    "class": StationSpot("class", "bz_station_class", (413, 455, 62), 180),
    "arsenal": StationSpot("arsenal", "bz_station_arsenal", (-1052, -625, 69), 180),
}
# Open courtyard floor away from every kiosk trigger (64u radius) for movement checks.
FACTORY_OPEN_FLOOR = (-40, -260, 1)


def arrange_solo(ctx, *, points: int, invuln: bool = True, freeze: bool = True) -> dict[str, str]:
    """Ping the agent, make the host invulnerable, set points, pin every zombie."""
    ctx.wait_build_parity()
    ctx.send("ping")
    ctx.send(f"invuln {1 if invuln else 0}")
    if freeze:
        ctx.send("freeze_ai 1")
    ctx.send(f"points {points}")
    hud = ctx.probe("hud")
    ctx.require("arranged_points", hud.get("score") == str(points), hud.get("score", ""))
    return hud


def stand_at(ctx, spot: StationSpot | tuple[int, int, int], yaw: int | None = None, pitch: int = 0,
             tolerance: int = 0) -> dict[str, str]:
    """Teleport and check the origin. ``tolerance`` allows a few units of drift (a nearby zombie's push)."""
    if isinstance(spot, StationSpot):
        (x, y, z), yaw = spot.stand, spot.yaw
    else:
        x, y, z = spot
    ctx.send(f"teleport {x} {y} {z} {yaw or 0} {pitch}")
    player = ctx.probe("players")
    origin = player.get("origin", "")
    if tolerance <= 0:
        ok = origin.startswith(f"{x},{y},")
    else:
        try:
            ox, oy = (float(v) for v in origin.split(",")[:2])
            ok = abs(ox - x) <= tolerance and abs(oy - y) <= tolerance
        except ValueError:
            ok = False
    ctx.require("arranged_origin", ok, origin)
    return player


def settle(ctx, region: tuple[int, int, int, int] | None = None, *, strict: bool | None = None) -> Image | None:
    """Wait for the frame pipeline (~0.4 s behind input) to settle; returns the settled region.

    HUD regions (``region`` given) must settle (``strict``). A full frame may never settle
    where the world animates (fire, flicker, a fall), so it falls back to a fixed wait.
    """
    strict = region is not None if strict is None else strict
    try:
        return ctx.wait_region_stable(region or ctx.client_region(), timeout_s=6.0, max_changed=0.03)
    except ScenarioFailure:
        if strict:
            raise
        time.sleep(0.6)
        return None


def open_station(ctx, station: str, *, max_hold_s: float = 4.0, spots: dict[str, StationSpot] | None = None,
                 pitch: int = 0, tolerance: int = 0):
    """Teleport in front of ``station`` and hold real F until ``STATION_OPEN|source=ui``."""
    _DRINK_CLOSED.discard(id(ctx))
    spot = (spots or FACTORY_STATIONS)[station]
    stand_at(ctx, spot, pitch=pitch, tolerance=tolerance)
    settle(ctx)
    cursor = ctx.tail.cursor()
    ctx.refocus()
    opened = ctx.input.hold_until(
        "f",
        lambda: (ctx.tail.poll(), ctx.tail.first_since(cursor, "BZ_EVENT", "STATION_OPEN", station=station))[1],
        max_s=max_hold_s,
    )
    if opened is None:
        opened = ctx.wait_event("BZ_EVENT", "STATION_OPEN", since=cursor, timeout_s=1.5, station=station)
    ctx.require(f"station_open_{station}", opened.fields.get("menu") == spot.menu, opened.raw)
    ctx.require(f"station_open_{station}_source_ui", opened.fields.get("source") == "ui", opened.raw)
    # Prove the menu is drawn before clicking: the score readout repaints once it is up.
    time.sleep(0.6)
    return opened


# #394: on Verruckt, Shi No Numa and Der Riese a perk, Perk Tier 2 or Apex buy by real click closes the
# Station (STATION_CLOSE|reason=drink) and plays the perk-bottle drink; the perk applies when it ends.
DRINK_CATEGORIES = ("perk", "perk_t2", "apex")
_DRINK_CLOSED: set[int] = set()


def wait_perk_drink_close(ctx, purchase):
    """A bottle purchase closes the Perk Station, sometimes in the same log read."""
    closed = ctx.wait_event("BZ_EVENT", "STATION_CLOSE", since=purchase.offset, timeout_s=4.0)
    ctx.require("station_closed_for_the_drink",
                (closed.fields.get("menu"), closed.fields.get("reason")) == (FACTORY_STATIONS["perks"].menu, "drink"),
                closed.raw)
    return closed


def await_drink(ctx, since: int, perk: str, *, label: str | None = None, timeout_s: float = 12.0):
    """The ``PERK_DRINK`` for ``perk`` after ``since`` (one mid-drink frame first); requires it applied."""
    if label:
        time.sleep(0.8)
        weapons = ctx.probe("weapons")
        ctx.require(f"{perk}_bottle_in_hand", "zombie_perk_bottle_" in weapons.get("weapons", ""), str(weapons))
        ctx.capture_burst(label, 4, 0.6)  # the gun's drop, then the bottle's raise: the drink
    drink = ctx.wait_event("GAUNTLET_EVENT", "PERK_DRINK", since=since, timeout_s=timeout_s, perk=perk)
    ctx.require(f"{perk}_drink_applied", drink.fields.get("result") == "applied", drink.raw)
    time.sleep(0.5)  # the switch back to the gun
    return drink


def click_item(
    ctx, station: str, button: str, item: str, *, timeout_s: float = 4.0, spots: dict[str, StationSpot] | None = None,
    follow_drink: bool = True,
):
    """Real click on a Station button; returns the ``STATION_PURCHASE`` event for ``item``.

    Follow a perk-bottle drink (#394) to its end unless the caller samples the drink itself.
    """
    spot = (spots or FACTORY_STATIONS)[station]
    cursor = ctx.tail.cursor()
    point = ctx.input.click_menu_item(ctx.menu_rects, ctx.window, spot.menu, button)
    if ctx.evidence.steps:
        ctx.evidence.steps[-1].data.setdefault("clicks", []).append({"button": button, "screen": list(point)})
    event = ctx.wait_event("BZ_EVENT", "STATION_PURCHASE", since=cursor, timeout_s=timeout_s, item=item)
    ctx.require(f"purchase_{item}_source_ui", event.fields.get("source") == "ui", event.raw)
    if follow_drink and event.fields.get("status") == "ok" and event.fields.get("category") in DRINK_CATEGORIES:
        closed = None
        deadline = time.monotonic() + 1.0
        while closed is None and time.monotonic() < deadline:
            ctx.tail.poll()
            closed = ctx.tail.first_since(cursor, "BZ_EVENT", "STATION_CLOSE", reason="drink")
            if closed is None:
                time.sleep(0.1)
        if closed is not None:
            _DRINK_CLOSED.add(id(ctx))
            await_drink(ctx, cursor, item, label=f"{item}_station_drink")
    return event


def close_station(ctx) -> None:
    if id(ctx) in _DRINK_CLOSED:
        _DRINK_CLOSED.discard(id(ctx))  # the drink already closed the menu
        return
    cursor = ctx.tail.cursor()
    ctx.input.press("Escape")
    ctx.wait_event("BZ_EVENT", "STATION_CLOSE", since=cursor, timeout_s=4.0)
    time.sleep(0.3)


def expect_purchase(ctx, event, *, status: str, cost: int, score_before: int) -> int:
    """Exact-debit check for one ``STATION_PURCHASE`` event; returns the score after."""
    item = event.fields.get("item", "?")
    ctx.require(f"purchase_{item}_status_{status}", event.fields.get("status") == status, event.raw)
    expected_after = score_before - cost if status == "ok" else score_before
    ctx.require(
        f"purchase_{item}_debit",
        event.fields.get("score") == str(expected_after) and (status != "ok" or event.fields.get("cost") == str(cost)),
        f"expected cost={cost} score={expected_after}; got {event.raw}",
    )
    hud = ctx.probe("hud")
    ctx.require(f"purchase_{item}_hud_score", hud.get("score") == str(expected_after), hud.get("score", ""))
    return expected_after


def buy_from_station(
    ctx, station: str, button: str, item: str, *, cost: int, status: str = "ok", score_before: int | None = None,
    close: bool = True, spots: dict[str, StationSpot] | None = None, tolerance: int = 0,
) -> int:
    """Open ``station`` with real F, click ``button``, check status + exact debit; returns score after."""
    if score_before is None:
        score_before = int(ctx.probe("hud")["score"])
    open_station(ctx, station, spots=spots, tolerance=tolerance)
    event = click_item(ctx, station, button, item, spots=spots)
    if close:
        close_station(ctx)
    return expect_purchase(ctx, event, status=status, cost=cost, score_before=score_before)


# --------------------------------------------------------------------------------------
# Visual oracles
# --------------------------------------------------------------------------------------


def perk_lane(ctx, slots: int = 4) -> tuple[int, int, int, int]:
    return oracles.perk_icon_lane_region(ctx.window.client_origin, ctx.window.client_size, slots)


def capture_region_image(ctx, label: str, region: tuple[int, int, int, int]) -> Image:
    return read_png(ctx.capture(label, region=region).path)


def hud_region_check(ctx, label: str, negative: Image, region: tuple[int, int, int, int], *, min_changed: float = 0.08):
    """Capture ``region`` now (after the pipeline settles) and compare with ``negative``."""
    settle(ctx, region)
    candidate = capture_region_image(ctx, label, region)
    result = oracles.hud_region_check(negative, candidate, min_changed=min_changed)
    if ctx.evidence.steps:
        ctx.evidence.steps[-1].data.setdefault("hud_regions", {})[label] = dict(result.as_dict(), region=list(region))
    return result


def burst_metrics(ctx, label: str, baseline: Image, frames, region, *, over: float = 0.5, interval_s: float = 0.1):
    """Obscuration metrics for a captured burst (crops full frames to ``region`` if needed)."""
    from waw_harness.capture import crop

    def _fit(img: Image) -> Image:
        if region is not None and (img.width != region[2] or img.height != region[3]):
            return crop(img, *region)
        return img

    fitted_baseline = _fit(baseline)
    images = [(f.t_mono, _fit(read_png(f.path))) for f in frames]
    metrics = oracles.burst_metrics(fitted_baseline, images, over=over, interval_s=interval_s)
    if ctx.evidence.steps:
        ctx.evidence.steps[-1].data.setdefault("bursts", {})[label] = dict(
            metrics.as_dict(), region=list(region) if region is not None else None
        )
    return metrics


def icons(ctx) -> list[oracles.PerkIcon]:
    return oracles.parse_icon_list(ctx.probe("hud").get("icon_list", "-"))


def record(ctx, key: str, value) -> None:
    """Attach a measurement to the current step's evidence."""
    if ctx.evidence.steps:
        ctx.evidence.steps[-1].data.setdefault("measurements", {})[key] = value


# ADR-0011 wall buys: prices (independent literals from the rules table) and the real-input buy.
WALLBUY_COSTS = {"equip_bowie": 3000, "war_club": 5000, "blade_boomerang": 5000, "portal_grenade": 5000,
                 "pap_cluster": 5000}
BRAWLER_COST = 2500
BRAWLER_T2_COST = 5000


def wallbuys(ctx) -> dict[str, dict]:
    """Every spawned wall buy from ``probe wallbuys``: item -> stand spot, wall point and model."""
    probe = ctx.probe("wallbuys")
    found = {}
    for rec in probe.get("list", "").split(","):
        if not rec or rec == "-":
            continue
        sid, stand, wall, model = rec.split("/")
        found[sid.removeprefix("wb_")] = {
            "stand": tuple(int(v) for v in stand.split()),
            "wall": tuple(int(v) for v in wall.split()),
            "model": model,
        }
    return found


def stand_at_wall(ctx, item: str, *, pitch: int = 8) -> dict:
    """Teleport onto a wall buy's floor spot, facing its model on the wall."""
    spot = wallbuys(ctx)[item]
    (sx, sy, sz), (wx, wy, _wz) = spot["stand"], spot["wall"]
    yaw = round(math.degrees(math.atan2(wy - sy, wx - sx))) % 360
    ctx.send(f"teleport {sx} {sy} {sz} {yaw} {pitch}")
    spot["yaw"] = yaw
    return spot


def buy_from_wall(ctx, item: str, *, expect: str = "ok", max_hold_s: float = 3.0):
    """Stand at the wall buy and hold real F until its ``WALLBUY_PURCHASE``; returns the event."""
    stand_at_wall(ctx, item)
    settle(ctx)
    cursor = ctx.tail.cursor()
    ctx.refocus()
    event = ctx.input.hold_until(
        "f",
        lambda: (ctx.tail.poll(), ctx.tail.first_since(cursor, "BZ_EVENT", "WALLBUY_PURCHASE", item=item))[1],
        max_s=max_hold_s,
    )
    if event is None:
        event = ctx.wait_event("BZ_EVENT", "WALLBUY_PURCHASE", since=cursor, timeout_s=1.5, item=item)
    ctx.require(f"wallbuy_{item}_{expect}", event.fields.get("status") == expect, event.raw)
    ctx.require(f"wallbuy_{item}_source_ui", event.fields.get("source") == "ui", event.raw)
    return event
