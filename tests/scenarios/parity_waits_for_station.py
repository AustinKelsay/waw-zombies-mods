"""A Station opened in the first 2 s of spawn is never displaced by ``bz_parity.menu`` (#149 finding).

Right after spawn, with no wait for ``BUILD_PARITY_ACK``: real held F opens the Perk Station, a
real click still lands on it after the 2 s parity timer has passed, and the handshake runs only
once the Station is closed. Without the wait in ``bz_watch_build_parity`` the parity menu replaces
the Station and the click buys nothing (2/2 red live on plebdev-ultra).

A slow boot can finish the handshake before F lands; that run is recorded as not exercised.
"""

import time

import _common as common
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="parity_waits_for_station",
    title="Parity handshake waits for a Station opened right after spawn",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    render_timeout_s=0.0,  # every second before the F press counts
)

FUNDS = 20000
PARITY_DELAY_S = 2.0


def wait_past_handshake(ctx, opened, arrived_ms: int) -> None:
    # F11 cannot reach the bridge behind an open Station. Round 1 starts
    # later than the parity timer and supplies a passive game timestamp.
    started = ctx.wait_event("BZ_EVENT", "ROUND_START", since=opened.offset, timeout_s=75.0, round="1")
    elapsed = int(started.fields["t"]) - arrived_ms
    common.record(ctx, "arrival_to_round_ms", elapsed)
    ctx.require("past_parity_delay", elapsed >= int((PARITY_DELAY_S + 1.0) * 1000), started.raw)
    acks = ctx.tail.events_since(opened.offset, "BZ_EVENT", "BUILD_PARITY_ACK")
    ctx.require("no_handshake_while_station_open", not acks, acks[0].raw if acks else "")


def check_handshake(ctx, opened, purchase, exercised: bool) -> None:
    # A bottle closes the Station and starts the handshake while click_item is
    # still waiting for the drink. Inspect the first ACK, including one that
    # arrived too early, rather than starting a new search after the drink.
    ack = ctx.wait_event("BZ_EVENT", "BUILD_PARITY_ACK", since=opened.offset if exercised else 0, timeout_s=8.0)
    if exercised:
        closed = common.wait_perk_drink_close(ctx, purchase)
        ctx.require("handshake_after_close", closed.offset < ack.offset, ack.raw)
    ctx.require("parity_match", ack.fields.get("match") == "1", ack.raw)


def run(ctx) -> None:
    with ctx.step("open_station_immediately"):
        ctx.send("invuln 1")
        ctx.send(f"points {FUNDS}")
        spot = common.FACTORY_STATIONS["perks"]
        arrival = ctx.send("teleport {} {} {} {} 0".format(*spot.stand, spot.yaw))
        ctx.refocus()
        opened = ctx.input.hold_until(
            "f", lambda: (ctx.tail.poll(), ctx.tail.first_since(0, "BZ_EVENT", "STATION_OPEN", station="perks"))[1], max_s=4.0,
        ) or ctx.wait_event("BZ_EVENT", "STATION_OPEN", since=0, timeout_s=2.0, station="perks")
        early_ack = ctx.tail.first_since(0, "BZ_EVENT", "BUILD_PARITY_ACK")
        exercised = early_ack is None or early_ack.offset > opened.offset
        common.record(ctx, "exercised", exercised)
        ctx.evidence.meta["parity_window_exercised"] = exercised

    with ctx.step("click_after_the_parity_timer"):
        if exercised:
            wait_past_handshake(ctx, opened, int(arrival.ack.fields["t"]))
        else:
            time.sleep(0.6)  # The handshake already finished. Let the Station draw.
        ctx.capture("station_after_parity_timer")
        event = common.click_item(ctx, "perks", "btn_perk_juggernog", "juggernog")
        ctx.require("purchase_ok", event.fields.get("status") == "ok", event.raw)

    with ctx.step("handshake_after_close"):
        common.close_station(ctx)
        check_handshake(ctx, opened, event, exercised)
