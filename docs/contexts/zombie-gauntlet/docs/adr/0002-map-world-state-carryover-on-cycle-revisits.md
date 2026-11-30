---
status: accepted
---

# Map World State carries over when a later Cycle revisits a map

_Amends system-wide [ADR-0002](../../../../adr/0002-points-only-cross-map-carryover.md) and [ADR-0004](../../../../adr/0004-perk-carryover-across-stages.md). Both say map doors reset to each Stock Map's fresh sandbox on every Stage._

Within a single Run, each Stock Map remembers its **Map World State**: which doors and debris the squad opened, and whether the power is on. When a later Cycle returns to that map, the Stage starts with those doors and debris already open and the power already on.

The first visit to a map in a Run still starts from the stock sandbox. A Team Wipe or Run Reset clears every map's World State.

## Considered Options

- **Keep the reset on every Stage (ADR-0002 as written).** On Cycle 2 and later, Stages start around round 20 and last 4–6 rounds. Players spend most of the 45-second Prep Phase re-buying doors and walking to the power switch instead of gearing up, so each revisit replays the same early-game chores.
- **Pre-open everything on revisits.** This is simpler, but it removes the squad's own routing choices and gives Nacht der Untoten's layout away on Cycle 2+.
- **Persist the doors, debris, and power the squad actually opened (chosen).** It rewards the earlier investment, keeps each map's identity, and makes the Prep Phase about gear rather than chores.

## Consequences

- **New persisted Run state.** A per-map ledger holds the opened door and debris keys plus a power flag. It is keyed by Stock Map, stored in host dvars like the other Gauntlet ledgers, and cleared by `clear_run_state()` and on Team Wipe.
  - Doors and debris are keyed by a stable per-map identifier, such as the trigger's index in a deterministic sort or its rounded origin, never by entity number.
- **Replay happens on Stage ready.** The saved state is applied in `on_stage_ready` (`_gauntlet_mode.gsc`), after stock init and before zombies spawn.
  - Opening reuses the stock door, debris, and power routines so zones, spawners, perk machines, and electric doors activate as in stock.
  - Replay never charges or awards points and never plays purchase audio.
- **Co-op parity.** The host owns the ledger. It must survive the lobby-assisted Co-op Stage Transition (ADR-0001) exactly as the points and perk ledgers do.
- **Balance impact.** Revisited Stages become easier to set up. The Points Floor and Prep Phase stay as they are for now. Re-tune them if revisits prove too easy in playtests.
- **Classic and single-map Enhanced Mode are unaffected.** The World State ledger exists only in Zombie Gauntlet.
