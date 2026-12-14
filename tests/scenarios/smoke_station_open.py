"""Smoke: open the Der Riese Specialty Perk Station with a real held F, buy by real click.

Arrange (F11 bridge -> _bzt_agent): invulnerable host, 60000 points, standing 48 units
east of the Perk Station facing it. Act (XTest): hold F (+activate) until
``BZ_EVENT|STATION_OPEN|station=perks``, click the Juggernog button at its calibrated
``menu_rects.json`` rect, wait for the bottle to finish. Probe + Capture: ``probe hud`` / ``probe perks`` and
frames with real capture timestamps. Also proves the bridge's replay protection (a stale
seq under a fresh nonce answers ``BZT|DUP`` and runs nothing).
"""

import time

import _common as common
from waw_harness.capture import read_png, region_variance
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="smoke_station_open",
    title="Perk Station opens on held F; Juggernog bought by click",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=(
        ("gauntlet_enabled", "0"),
        ("bz_enabled", "1"),
        ("bz_perks_enabled", "1"),
        ("bz_classes_enabled", "1"),
        ("bz_pap_enabled", "1"),
        ("bz_elements_enabled", "0"),
        ("bz_companions_enabled", "0"),
    ),
    launch_cmd="+devmap",
)

# Der Riese Perk Station spawns at (-293, -140, 20) snapped to the floor; S1 opened it from here.
STAND_AT = (-245, -140, 1)
FACE_YAW = 180
POINTS = 60000
JUGGERNOG_COST = 2500


def follow_purchase(ctx, bought) -> None:
    # Escape after the automatic close would pause the game mid-drink.
    closed = common.wait_perk_drink_close(ctx, bought)
    common.await_drink(ctx, closed.offset, "juggernog")


def run(ctx) -> None:
    with ctx.step("arrange"):
        ctx.wait_build_parity()
        ctx.send("ping")
        ctx.send("invuln 1")
        ctx.send(f"points {POINTS}")
        ctx.send("teleport {} {} {} {} 0".format(*STAND_AT, FACE_YAW))
        player = ctx.probe("players")
        ctx.require("arranged_origin", player.get("origin", "").startswith(f"{STAND_AT[0]},{STAND_AT[1]},"), player.get("origin", ""))
        hud = ctx.probe("hud")
        ctx.require("arranged_points", hud.get("score") == str(POINTS), hud.get("score", ""))
        ctx.require("station_closed_before", hud.get("station_open") == "0", hud.get("station_open", ""))
        rect = ctx.input.menu_item_rect(ctx.menu_rects, ctx.window, "bz_station_perks", "btn_perk_juggernog")
        button_region = (round(rect.x0), round(rect.y0), round(rect.x1 - rect.x0), round(rect.y1 - rect.y0))
        ctx.evidence.steps[-1].data["juggernog_screen_rect"] = list(button_region)
        ctx.wait_region_stable(button_region)  # let the teleport reach the screen first
        button_before = read_png(ctx.capture("juggernog_region_before_open", region=button_region).path)

    with ctx.step("act_hold_use"):
        cursor = ctx.tail.cursor()
        ctx.refocus()
        opened = ctx.input.hold_until(
            "f",
            lambda: (ctx.tail.poll(), ctx.tail.first_since(cursor, "BZ_EVENT", "STATION_OPEN", station="perks"))[1],
            max_s=4.0,
        )
        if opened is None:
            opened = ctx.wait_event("BZ_EVENT", "STATION_OPEN", since=cursor, timeout_s=1.5, station="perks")
        ctx.require("station_open_perks", opened.fields.get("menu") == "bz_station_perks", opened.raw)
        opened_at = time.monotonic()

    with ctx.step("capture_open_menu"):
        # Prove the menu is on screen: its Juggernog button repaints the calibrated rect.
        drawn = ctx.wait_region_change(button_region, button_before, timeout_s=3.0, min_changed=0.5)
        ctx.evidence.steps[-1].data["juggernog_region_diff"] = {
            "changed_fraction": round(drawn.changed_fraction, 3), "mean_abs": round(drawn.mean_abs, 1)
        }
        button_open = read_png(ctx.capture("juggernog_region_open", region=button_region).path)
        frame = ctx.capture("station_open")
        variance = region_variance(button_open)
        ctx.check("open_menu_frame_not_blank", variance > 5.0, f"button luma variance {variance:.1f}")
        ctx.check("frame_timestamp_is_real", frame.t_mono_end >= frame.t_mono_start > opened_at, f"{frame.t_mono:.3f}")

    with ctx.step("act_click_juggernog"):
        cursor = ctx.tail.cursor()
        item = "btn_perk_juggernog"
        point = ctx.input.click_menu_item(ctx.menu_rects, ctx.window, "bz_station_perks", item)
        ctx.evidence.steps[-1].data["click"] = {"item": item, "screen": list(point)}
        bought = ctx.wait_event("BZ_EVENT", "STATION_PURCHASE", since=cursor, timeout_s=4.0, item="juggernog")
        ctx.require("juggernog_purchase_ok", bought.fields.get("status") == "ok", bought.raw)
        ctx.require("juggernog_purchase_ui", bought.fields.get("source") == "ui", bought.raw)
        ctx.require("juggernog_price", bought.fields.get("cost") == str(JUGGERNOG_COST), bought.raw)

    with ctx.step("automatic_close_and_drink"):
        follow_purchase(ctx, bought)

    with ctx.step("probe_and_capture"):
        hud = ctx.probe("hud")
        ctx.require("station_closed_after", hud.get("station_open") == "0", str(hud))
        ctx.require("points_charged", hud.get("score") == str(POINTS - JUGGERNOG_COST), hud.get("score", ""))
        perks = ctx.probe("perks")
        ctx.require("juggernog_owned", "juggernog" in perks.get("t1", "").split(","), perks.get("t1", ""))
        ctx.capture("after_close")

    with ctx.step("bridge_replay_protection"):
        cursor = ctx.tail.cursor()
        stale_seq = ctx.bridge.seq
        nonce = ctx.bridge.replay_stale(stale_seq)
        ctx.refocus()
        ctx.input.press("F11")
        dup = ctx.wait_event("BZT", "DUP", since=cursor, timeout_s=4.0, nonce=nonce)
        ctx.require("stale_seq_rejected", dup.fields.get("seq") == str(stale_seq), dup.raw)
        ctx.require("stale_seq_not_acked", not ctx.tail.events_since(cursor, "BZT", "ACK"), "unexpected ACK")
        ctx.send("ping")  # the bridge still works after the replay
