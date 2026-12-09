---
status: accepted, amended in v0.9.13 and v0.12.0
---

# Per-Stage Next Map Rolls and Continuous Randomized Stage Spans

**Operator decision, 2026-12-09 (#313 / #303):** replaces the former shuffled
four-map Cycle order and fixed Nacht opening. The Stage Span amendment from
v0.9.13 (commit 237f25d) remains unchanged.

## Decision

1. **Start Map:** select any of the four Stock Maps in either Zombie Gauntlet
   or Gauntlet Roguelite. Solo buttons launch fixed maps; the Co-op host
   selects the Start Map in Host Setup. No extra redirect or map load.
2. **Next Map:** when a Stage loads, the host uniformly rolls one of the other
   three Stock Maps and persists the announcement. The HUD badge displays
   “Next: <Map>” throughout the Stage; Stage Clear and the subsequent handoff
   use exactly that destination. A map may return after a gap, even within
   the same Cycle. No back-to-back map repeat in normal play.
3. **Counting:** Stage numbers are consecutive for the whole Run. Cycle =
   floor((Stage − 1)/4) + 1, so Cycle-keyed scaling is preserved even though
   a Cycle no longer guarantees four distinct maps.
4. **Continuous Round Escalation:** each Stage rolls a uniform Stage Span of
   5–8 rounds (average 6.5). Every Stage after the first begins at
   previous_target_round + 1. The HUD continues to hide the exact Target Round.
   Roguelite machine locations and perks re-roll on every Stage load.

## Considered Options

- Fixed chronological or shuffled permutations: predictable route constraints;
  requiring all four distinct maps means players cannot revisit favorites
  before the next Cycle. Replaced by independent Next Map rolls.
- Shuffle the Start Map: WaW 1.7 menu scripts cannot run RNG before launching
  the first map. Four fixed launch actions give players control without a reload.
- Visible exact Target Round or wider Stage Spans: short stages can end before
  opening doors and overly long stages drag. Preserve the existing 5–8 range
  and hide the Target Round.

## Consequences

- Run state persists the absolute Stage, current/expected-arrival map,
  announced Next Map, starting round and Target Round on the host. Stage Clear
  queues the announced map; arrival verifies the expected map, consumes the
  pending transition, and rolls the new announcement. Wipe and Run Reset clear
  the route state. A stale run starts anew on the selected map instead of
  redirecting to Nacht.
- Prep Phase, Points Floor, high-round health and Hellhound rescheduling
  continue on every Stage with start_round > 1.
- The test-only seam retains deterministic route overrides for specific
  carryover checks (including the old same-map reload fixtures). In release these
  overrides are empty. Live Next Map
  scenarios leave the map RNG untouched and compare each announcement to the
  HUD, clear, transition and next Stage load.
