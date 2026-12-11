"""Companion weapon tiers: confirmed damage per tier on one stock map (#115).

A tier passes only when a zombie really loses health. ``COMPANION_FIRE`` alone is not proof: the engine
refuses some weapons and carries on. Each tier misses a share of its shots (#396): the measured miss rate is
checked against the tier's, and the fire profile's damage rate is compared on the shots that were not misses.
The owner's score never moves while the Companion fights (#397).
"""

from __future__ import annotations

import math
import time

import _common as common
import _matrix
from waw_harness import oracles
from waw_harness.scenarios import Scenario, ScenarioFailure

FUNDS = 50000
ZOMBIE_HEALTH = 5000000
PLAYER_HEALTH = 100000
# A zombie that spawned after ``zombie_health`` has stock health: it says nothing about damage dealt.
HEALTH_FLOOR = 4000000
# Inside the Wonder impact's 128u splash of the target, out of a zombie's 64u reach of the Companion.
TARGET_DISTANCE = 115
# Keep the live DPS fixtures on their calibrated flat lanes when the Squad Station moves.
FIRING_LANES = {
    "prototype": ((66, 514, 1), 90),
    "asylum": ((1118, 329, 65), 0),  # east-to-west across the north spawn floor
    "sumpf": ((10599, 650, -527), 0),
    "factory": ((172, -155, 1), 0),
}
# Short: on Nacht a placed zombie with no path to its goal is gone after about 3 s.
FIRE_WINDOW_S = 2.5
FIRE_WINDOWS = 3
PLACE_TRIES = 5
# v0.9.6 rates for close body hits, with the Wonder's direct impact and without splash. The Wonder's
# Ray Gun cadence (#390) keeps about its old rate: (130 + 420) * 20 / 9.65 = 1140/s.
BASELINE_DPS = {
    "prototype": (212.5, 300, 130 / 0.3, 1130),
    "asylum": (212.5, 300, 130 / 0.3, 1130),
    "sumpf": (131 / 0.6, 300, 130 / 0.3, 1130),
    "factory": (131 / 0.6, 300, 130 / 0.3, 1130),
}
# Engine close-range body and head/helmet damage. The stock actor can put its head
# in the nominal body lane during a flinch or crouch, especially on Shi No Numa.
BULLET_DAMAGE = {
    "prototype": ((85, 183), (120, 480), (130, 390), (130, 390)),
    "asylum": ((85, 183), (120, 480), (130, 390), (130, 390)),
    "sumpf": ((131, 315), (120, 480), (130, 390), (130, 390)),
    "factory": ((131, 315), (120, 480), (130, 390), (130, 390)),
}
# The SMG's short bursts make one hit reaction a large fraction of a short sample.
# A Wonder cycle is a whole 20-round Ray Gun clip and its reload (#390), about 9.65 s.
MIN_CYCLES = (3, 12, 6, 3)
# The headless server clock can run at a fraction of wall time under load.
# Cadence and DPS checks still use server timestamps.
CADENCE_TIMEOUT_S = 120
CADENCE_IDLE_S = 25
# Longest rest any profile schedules is the LMG's ~3.6s (the Wonder's reload: 3.1s at most).
STALL_GAP_MS = 5000
# Wall time without a shot before the sample checks that the arranged target is still there (#399).
# The target lane on Verruckt is off the stock zombie path grid: stock zombie_assure_node() finds no
# entrance node from it and kills the target with DoDamage( health + 10 ) about 42 s after it spawned,
# which can land in the middle of a Ray Gun clip.
TARGET_CHECK_IDLE_S = 6
TARGET_REPLACEMENTS = 2
# The Ray Gun's cadence (#390): .33s fire time on the 50ms frame, a 20-round clip and a 3s reload.
RAY_GUN_CLIP = 20
RAY_GUN_SHOT_MS = 350
RAY_GUN_RELOAD_MS = (2900, 3100)
# (label, price, weapon in hand, weapon fired); Nacht and Verruckt ship no zombie_* variants.
OLD_TIERS = (
    ("RIFLE", 5000, "m1garand", "m1garand"),
    ("SMG", 3000, "thompson", "thompson"),
    ("LMG", 5000, "mg42_bipod", "mg42_bipod"),
    ("WONDER", 10000, "ray_gun", "mg42_bipod"),
)
NEW_TIERS = (
    ("RIFLE", 5000, "zombie_m1garand", "zombie_m1garand"),
    ("SMG", 3000, "zombie_thompson", "zombie_thompson"),
    ("LMG", 5000, "zombie_mg42", "zombie_mg42"),
    ("WONDER", 10000, "ray_gun", "zombie_mg42"),
)
TIERS = {"prototype": OLD_TIERS, "asylum": OLD_TIERS, "sumpf": NEW_TIERS, "factory": NEW_TIERS}
# Each tier's miss chance (#396, _bz_rules bz_get_companion_tier miss_pct): Rifle, SMG, LMG, Wonder.
MISS_PCT = (20, 25, 30, 20)
# Binomial standard deviations allowed between the measured miss rate and the tier's.
MISS_SIGMAS = 3.5


def miss_rate_ok(misses: int, shots: int, pct: int) -> tuple[bool, float, float]:
    """(within tolerance, measured rate, tolerance) for ``misses`` of ``shots`` against ``pct``."""
    p = pct / 100
    rate = misses / shots if shots else 0.0
    tolerance = MISS_SIGMAS * math.sqrt(p * (1 - p) / shots) if shots else 0.0
    return shots > 0 and abs(rate - p) <= tolerance, rate, tolerance


def scenario(short: str) -> Scenario:
    plan = _matrix.PLANS[short]
    return Scenario(
        id=f"companion_tiers_{short}",
        title=f"Companion Rifle, SMG, LMG and Wonder tiers hurt zombies on {plan.map_name}",
        map_name=plan.map_name,
        tiers=("nightly",),
        dvars=common.ENHANCED_DVARS + (("bz_test_companion_fire_log", "1"),),
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=600.0,
        render_timeout_s=0.0,  # menus and combat telemetry are observable during the stock intro fade
    )


def _buy(ctx, item: str, price: int, spots) -> None:
    """Real F and click."""
    common.open_station(ctx, "arsenal", spots=spots)
    event = common.click_item(ctx, "arsenal", f"btn_companion_{item}", item, spots=spots)
    common.close_station(ctx)
    ctx.require(f"bought_{item}", (event.fields.get("status"), event.fields.get("cost")) == ("ok", str(price)), event.raw)


def _hit(ctx, cursor: int, src: str, held: str, weapon: str) -> int:
    event = ctx.wait_event("BZ_EVENT", "COMPANION_HIT", since=cursor, timeout_s=15.0, src=src, held=held)
    common.record(ctx, f"hit_{src}", event.fields)
    ctx.require(f"{src}_weapon", event.fields.get("weapon") == weapon, event.raw)
    dmg = int(event.fields.get("dmg", "0"))
    ctx.require(f"{src}_damage", dmg > 0, event.raw)
    return dmg


def lost_health(zombies) -> int:
    """Health the worst-hit arranged zombie lost; 0 when none is listed."""
    return max((ZOMBIE_HEALTH - z.health for z in zombies if z.health > HEALTH_FLOOR), default=0)


def _place(ctx, target, *, mode="") -> None:
    """Put a live zombie at ``target`` through the test agent."""
    for attempt in range(PLACE_TRIES):
        try:
            command = "spawn_zombie_at {} {} {}".format(*target)
            ctx.send(f"{command} {mode}" if mode else command)
            break
        except ScenarioFailure as exc:
            # A spawner can come up empty just after the last zombie died.
            if "no_zombie" not in str(exc) or attempt == PLACE_TRIES - 1:
                raise
            time.sleep(0.5)
    ctx.send(f"zombie_health {ZOMBIE_HEALTH}")


def measure(ctx, target) -> int:
    """The best of a few short windows of ``lost_health``: one may lose its target early."""
    best = 0
    for _ in range(FIRE_WINDOWS):
        _place(ctx, target, mode="move_walker")
        time.sleep(FIRE_WINDOW_S)
        best = max(best, lost_health(oracles.parse_ai(ctx.probe("ai"))))
    return best


def complete_cycles(shots):
    """Bracket each complete clip or burst by the first shots on either side."""
    starts = [i + 1 for i, shot in enumerate(shots[:-1]) if shot["burst_left"] == "0"]
    return [(shots[a:b], shots[b]) for a, b in zip(starts, starts[1:])
            if int(shots[b]["shot"]) - int(shots[a]["shot"]) == b - a]


def mid_cycle_stall(cycle) -> int:
    """The longest gap inside a clip or burst when it is longer than any the fire profile schedules, else 0.

    Such a gap is the harness, not the Companion: its target was lost and placed again mid-clip (#399).
    """
    gaps = [int(b["ms"]) - int(a["ms"]) for a, b in zip(cycle, cycle[1:])]
    longest = max(gaps, default=0)
    return longest if longest > STALL_GAP_MS else 0


def measured_cycles(shots):
    """Complete cycles with no target-replacement stall inside them: the ones that measure the fire profile."""
    return [(cycle, following) for cycle, following in complete_cycles(shots) if not mid_cycle_stall(cycle)]


def target_present(zombies, target) -> bool:
    """The arranged target (raised health) still stands at its spot."""
    return any(z.health > HEALTH_FLOOR and math.dist((z.x, z.y, z.z), target) <= 8 for z in zombies)


def _check_cadence(ctx, short, tier, ident, held, target, cursor):
    def read_shots(tail):
        return [e.fields for e in tail.events_since(cursor, "BZ_EVENT", "COMPANION_FIRE", id=ident, held=held)]

    count = 0
    last_shot = last_check = time.monotonic()
    deadline = last_shot + CADENCE_TIMEOUT_S
    replacements = 0

    def ready(tail):
        nonlocal count, last_shot
        shots = read_shots(tail)
        if len(shots) > count:
            count, last_shot = len(shots), time.monotonic()
        quiet = time.monotonic() - max(last_shot, last_check)
        return len(measured_cycles(shots)) >= MIN_CYCLES[tier] or quiet >= TARGET_CHECK_IDLE_S

    while True:
        ctx.tail.wait_until(ready, max(0.0, deadline - time.monotonic()), poll_s=0.2, alive=ctx.session.alive)
        shots = read_shots(ctx.tail)
        if len(measured_cycles(shots)) >= MIN_CYCLES[tier] or time.monotonic() >= deadline:
            break
        # Quiet: the stock failsafes can remove the frozen target during this longer sample (on Verruckt, stock
        # zombie_assure_node() about 42 s after it spawned). Place it again at once rather than after a long idle.
        last_check = time.monotonic()
        if not target_present(oracles.parse_ai(ctx.probe("ai")), target):
            if replacements == TARGET_REPLACEMENTS:
                break
            replacements += 1
            common.record(ctx, "arranged_target_replaced", f"{len(shots)} shots before it disappeared")
            _place(ctx, target, mode="walker")
            # Keep the shots from before the replacement: measured_cycles() drops the cycle the stall split.
            last_shot = time.monotonic()
        elif time.monotonic() - last_shot >= CADENCE_IDLE_S:
            break
    cycles = measured_cycles(shots)

    impacts = {e.fields["ms"]: int(e.fields["direct_dmg"])
               for e in ctx.tail.events_since(cursor, "BZ_EVENT", "COMPANION_IMPACT", id=ident)}
    common.record(ctx, "shot_timestamps_ms", [int(shot["ms"]) for shot in shots])
    common.record(ctx, "muzzle_sources", sorted({shot["muzzle"] for shot in shots}))
    common.record(ctx, "muzzle_distances", [int(shot["muzzle_dist"]) for shot in shots])
    ctx.require("attached_barrel_tag_resolved", any(shot["muzzle"] == "tag_flash"
                                                   and int(shot["muzzle_dist"]) > 8 for shot in shots), str(shots[:2]))
    ctx.require("complete_cycles", len(cycles) >= MIN_CYCLES[tier], f"{len(cycles)} complete cycles, {len(shots)} shots")
    lengths = [len(cycle) for cycle, _ in cycles]
    gaps = [[int(b["ms"]) - int(a["ms"]) for a, b in zip(cycle, cycle[1:] + [following])]
            for cycle, following in cycles]
    inside = [gap for cycle in gaps for gap in cycle[:-1]]
    pauses = [cycle[-1] for cycle in gaps]
    common.record(ctx, "within_cycles_ms", inside)
    common.record(ctx, "between_cycles_ms", pauses)
    if tier == 0:
        ctx.require("garand_clip_and_reload", set(lengths) == {8} and min(pauses) > max(inside), str(gaps))
        ctx.require("irregular_rifle_followups", len(set(inside)) >= 3, str(inside))
    elif tier in (1, 2):
        lo, hi, expected_ms = (3, 6, 100) if tier == 1 else (7, 11, 50)
        ctx.require("automatic_bursts_and_pauses",
                    all(lo <= count <= hi for count in lengths) and min(inside) == expected_ms
                    and min(pauses) > max(inside), str(gaps))
    else:
        # A late tick (a target re-scan) can stretch one gap by a frame or two; most are the Ray Gun's own.
        lo, hi = RAY_GUN_RELOAD_MS
        ctx.require("ray_gun_clip_and_reload",
                    set(lengths) == {RAY_GUN_CLIP} and min(inside) == RAY_GUN_SHOT_MS
                    and inside.count(RAY_GUN_SHOT_MS) >= 0.8 * len(inside) and max(inside) < lo
                    and all(lo <= pause <= hi or pause > STALL_GAP_MS for pause in pauses), str(gaps))

    # A cycle that ends in a target-replacement stall measures the harness, not the fire profile. One split by a
    # stall inside it was dropped by measured_cycles(); both count against the replacements allowed.
    split = [stall for stall in (mid_cycle_stall(cycle) for cycle, _ in complete_cycles(shots)) if stall]
    stalls = [cycle[-1] for cycle in gaps if cycle[-1] > STALL_GAP_MS] + split
    common.record(ctx, "target_replacement_stalls_ms", stalls)
    ctx.require("at_most_one_stall_per_replacement", len(stalls) <= 1 + replacements, f"{stalls}, {replacements} replaced")
    kept = [(cycle, gap) for (cycle, _), gap in zip(cycles, gaps) if gap[-1] <= STALL_GAP_MS]
    hit_shots = [shot for cycle, _ in kept for shot in cycle]
    body, head = BULLET_DAMAGE[short][tier]
    # A miss (#396) still spends the shot: the rate is compared on the shots that were not misses.
    aimed = [shot for shot in hit_shots if shot.get("miss") != "1"]
    common.record(ctx, "cycle_misses", {"shots": len(hit_shots), "misses": len(hit_shots) - len(aimed)})
    ctx.require("misses_deal_nothing", all(shot["dmg"] == "0" for shot in hit_shots if shot.get("miss") == "1"),
                str([shot for shot in hit_shots if shot.get("miss") == "1"][:2]))
    bullet_damage = [int(shot["dmg"]) for shot in aimed]
    head_hits = bullet_damage.count(head)
    impact_damage = sum(impacts.get(shot["ms"], 0) for shot in aimed)
    raw_dealt = sum(bullet_damage) + impact_damage
    # Compare with the v0.9.6 body-hit baseline. Only recognized headshot values
    # are converted, so misses and unrecognized damage still affect the check.
    ctx.require("body_hit_damage_observed", body in bullet_damage, str(sorted(set(bullet_damage))))
    dealt = raw_dealt - head_hits * (head - body)
    elapsed_ms = sum(sum(gap) for _, gap in kept)
    actual = 1000 * dealt / elapsed_ms
    baseline = BASELINE_DPS[short][tier]
    # The profile's rate on the aimed shots: what the observed rate would be with no misses.
    aimed_rate = actual * len(hit_shots) / len(aimed) if aimed else 0.0
    common.record(ctx, "sustained_direct_dps", {"observed": round(actual, 2), "aimed_shots_rate": round(aimed_rate, 2),
                                                "v0.9.6": round(baseline, 2), "shots": len(hit_shots),
                                                "aimed_shots": len(aimed), "damage": dealt, "raw_damage": raw_dealt,
                                                "head_hits": head_hits, "elapsed_ms": elapsed_ms})
    ctx.require("aimed_shot_dps_within_ten_percent", abs(aimed_rate / baseline - 1) <= 0.10,
                f"{dealt} damage from {len(aimed)} of {len(hit_shots)} shots in {elapsed_ms}ms = {actual:.1f}/s "
                f"({aimed_rate:.1f}/s per aimed shot), previous {baseline:.1f}/s")
    # Ranked on aimed shots: the miss rates are checked on their own.
    return aimed_rate


def run(ctx, short: str) -> None:
    plan = _matrix.PLANS[short]
    spots = plan.stations
    stand, facing = FIRING_LANES[short]
    yaw = math.radians(facing)
    x, y, z = stand
    target = (round(x - TARGET_DISTANCE * math.cos(yaw)), round(y - TARGET_DISTANCE * math.sin(yaw)), z)
    dealt: dict[str, int] = {}
    measured_rates = []
    miss_rates: dict[str, dict] = {}
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)

    for row, (label, price, held, fired) in enumerate(TIERS[short]):
        item = "upgrade_1" if row else "hire"
        with ctx.step(f"tier_{label.lower()}"):
            if row:
                # Give each tier a fresh walking actor, clear of the previous tier's hit reactions.
                # The Class Altar is behind stock blockers from each firing lane.
                _place(ctx, spots["class"].stand, mode="move_walker")
            cursor = ctx.tail.cursor()
            ctx.send(f"points {FUNDS}")
            _buy(ctx, item, price, spots)
            warp_cursor = ctx.tail.cursor()
            common.stand_at(ctx, stand, facing)
            ctx.wait_event("BZ_EVENT", "COMPANION_WARP", since=warp_cursor, reason="teleport")
            cadence_start = ctx.tail.cursor()
            # Keep the live target in place through the stock stuck-zombie cleanup on every map.
            _place(ctx, target, mode="walker")
            fire = ctx.wait_event("BZ_EVENT", "COMPANION_FIRE", since=cadence_start, timeout_s=30.0, held=held)
            ctx.require("fired_weapon", fire.fields.get("weapon") == fired, fire.raw)
            _hit(ctx, cadence_start, "bullet", held, fired)
            if label == "WONDER":
                _hit(ctx, cadence_start, "impact", held, fired)
            # Sample a continuous engagement before the damage windows reposition the target.
            measured_rates.append(_check_cadence(ctx, short, row, fire.fields["id"], held, target, cadence_start))
            ctx.send("invuln 0")
            ctx.send(f"health {PLAYER_HEALTH}")
            score_before = int(ctx.probe("hud")["score"])
            dealt[label] = measure(ctx, target)
            player = ctx.probe("players")
            score_after = int(ctx.probe("hud")["score"])
            ctx.send("invuln 1")
            common.record(ctx, "dealt", dealt[label])
            ctx.require("zombie_lost_health", dealt[label] > 0, str(dealt[label]))
            # Companions pay their owner no points (#397).
            ctx.require("owner_paid_nothing", score_after == score_before, f"{score_before} -> {score_after}")
            ctx.tail.poll()
            shots = [e.fields for e in ctx.tail.events_since(cadence_start, "BZ_EVENT", "COMPANION_FIRE",
                                                             id=fire.fields["id"], held=held)]
            misses = sum(1 for shot in shots if shot.get("miss") == "1")
            ok, rate, tolerance = miss_rate_ok(misses, len(shots), MISS_PCT[row])
            miss_rates[label] = {"shots": len(shots), "misses": misses, "rate": round(rate, 3),
                                 "tier_pct": MISS_PCT[row], "tolerance": round(tolerance, 3)}
            common.record(ctx, "miss_rate", miss_rates[label])
            ctx.require("miss_rate_near_tier", ok, str(miss_rates[label]))
            ctx.require("player_unhurt", player.get("health") == str(PLAYER_HEALTH), player.get("health", ""))
            ctx.capture(f"{short}_{label.lower()}")
            if row == 0:
                ctx.wait_event("BZ_EVENT", "COMPANION_ANIM", since=cursor, id=fire.fields["id"],
                               state="reload", anim="pb_stand_ads+pt_reload_stand_rifle")

    with ctx.step("assert_tiers_rank"):
        common.record(ctx, "dealt_by_tier", dealt)
        common.record(ctx, "measured_rates", measured_rates)
        common.record(ctx, "miss_rates_by_tier", miss_rates)
        rifle, smg, lmg, wonder = measured_rates
        ctx.require("rifle_smg_lmg_rank", rifle < smg < lmg, str(measured_rates))
        ctx.require("wonder_beats_lmg", wonder > 1.5 * lmg, str(measured_rates))
