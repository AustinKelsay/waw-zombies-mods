"""#127: the Field Medic's reserve regen fires every 23 s of game time, on Der Riese.

Arrange: an invulnerable host, every zombie pinned, a zombie_thompson in hand, and the Medic Class granted
through the test-only ``set_class medic`` verb (no Station, no points). The verb runs the purchase path's own
Class hook, so the regen loop starts at that moment. Then ``drain_reserve`` empties the held gun's reserve.

Act: nothing but waiting. Each regen tick adds a magazine to an empty reserve, so every tick logs a
``MEDIC_AMMO_REGEN`` event. After each event the reserve is drained again, so the next tick has room.

Assert, from the ``t=`` game-time field (ms, ``GetTime()``) on each event and the ack time of ``set_class``:

- the first tick lands one interval after the Class was applied, and each later tick one interval after the
  last. The interval is ``bz_get_medic_ammo_regen_interval`` (23.0 s). The window is [22.5 s, 25.3 s]:
  the regen loop counts 46 half-second ``wait`` slices per tick and a wait never returns early, so the
  lower edge is 23.0 s less 0.5 s of frame and rounding slack; each slice can overshoot by one 50 ms
  server frame (the sampler's tick), so the upper edge is 23.0 s + 46 x 0.05 s = 25.3 s. The old 15 s
  interval falls outside it.
- every tick adds ammo (``added`` > 0) to the drained reserve.

Wall time is not used: the rig runs at about one third speed, so a 23 s game-time interval takes roughly
70 s of wall time. Each event is awaited with a wall-clock bound that covers that.

The expected interval is pinned to the GSC value in ``tests/test_bz_medic_regen_live_contract.py``.
"""

from __future__ import annotations

import time

import _common as common
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="medic_ammo_regen_factory",
    title="Field Medic: the reserve regen fires every 23 s of game time (#127)",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",  # never +devmap
    fresh_boot=True,
    timeout_s=900.0,
    render_timeout_s=0.0,
)

HELD_GUN = "zombie_thompson"  # a primary with a reserve, so the regen has a weapon to refill
INTERVAL_S = 23.0  # bz_get_medic_ammo_regen_interval
SLICE_S = 0.5  # the regen loop's wait() slice
SLICES_PER_TICK = round(INTERVAL_S / SLICE_S)  # 46
FRAME_S = 0.05  # one server frame (the sampler's tick), the most a single wait can overshoot by
LOW_S = INTERVAL_S - SLICE_S  # no early return; half a slice of frame and rounding slack
HIGH_S = INTERVAL_S + SLICES_PER_TICK * FRAME_S  # every slice overshoots by one frame: 25.3 s
TICKS = 3  # three events make two measured intervals
EVENT_WAIT_S = 150.0  # wall clock: ~70 s of wall time per game-time interval on the rig


def _ms(value: str) -> int:
    return int(float(value))


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=0)
        ctx.send(f"give_weapon {HELD_GUN}")
        time.sleep(2.5)  # raise animation
        held = ctx.probe("weapons").get("current", "")
        ctx.require("holding_primary", held == HELD_GUN, f"current={held!r}")

    with ctx.step("grant_medic_and_drain"):
        cursor = ctx.tail.cursor()
        applied = ctx.send("set_class medic")
        apply_ms = _ms(applied.ack.fields["t"])
        drained = ctx.send("drain_reserve")
        common.record(ctx, "medic_applied", {"ack_t": apply_ms, "drain": drained.ack.fields})
        state = ctx.probe("class")
        common.record(ctx, "medic_class_state", state)
        ctx.require("medic_applied", state.get("class") == "medic" and state.get("applied") == "medic", str(state))
        ctx.require("drained_empty", drained.ack.fields.get("stock") == "0", str(drained.ack.fields))

    with ctx.step("measure_regen_ticks"):
        ticks: list[dict[str, int]] = []
        previous = apply_ms
        for n in range(TICKS):
            event = ctx.wait_event("BZ_EVENT", "MEDIC_AMMO_REGEN", since=cursor, timeout_s=EVENT_WAIT_S)
            cursor = event.offset + 1
            t_ms = _ms(event.fields["t"])
            added = _ms(event.fields.get("added", "0"))
            ticks.append({"t_ms": t_ms, "added": added, "since_previous_ms": t_ms - previous})
            previous = t_ms
            ctx.require(f"tick{n}_adds_ammo", added > 0, event.raw)
            # Empty the reserve again so the next tick logs too. Its ack reports the stock it left behind.
            refilled = ctx.send("drain_reserve")
            ctx.require(f"tick{n}_redrained", refilled.ack.fields.get("stock") == "0", str(refilled.ack.fields))
        common.record(ctx, "medic_regen_ticks", ticks)

        intervals_s = [(b["t_ms"] - a["t_ms"]) / 1000.0 for a, b in zip(ticks, ticks[1:])]
        first_s = ticks[0]["since_previous_ms"] / 1000.0
        common.record(ctx, "medic_regen_intervals_s", {"apply_to_first": first_s, "between": intervals_s})
        for label, value in [("apply_to_first_tick", first_s)] + [
            (f"interval_{i}", v) for i, v in enumerate(intervals_s)
        ]:
            ctx.require(
                f"{label}_about_23s",
                LOW_S <= value <= HIGH_S,
                f"{label} = {value:.3f} s game time; window [{LOW_S}, {HIGH_S}] s",
            )

    with ctx.step("regen_loop_alive"):
        beats = dict(item.split(":") for item in ctx.probe("class").get("beats", "-").split(",") if ":" in item)
        ctx.require("medic_regen_loop_alive", "medic_regen" in beats and int(beats["medic_regen"]) < 1000, str(beats))
        errors = ctx.tail.fatal_errors(0)
        ctx.require("no_script_errors", not errors, "; ".join(errors[:3]))
        ctx.capture("medic_regen")
