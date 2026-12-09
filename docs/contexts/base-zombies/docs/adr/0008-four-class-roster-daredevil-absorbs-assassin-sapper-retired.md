---
status: accepted, Daredevil parts superseded by ADR-0009
---

> **Superseded in part by [ADR-0009](0009-assassin-class-and-lightweight-perk.md):** the Class is renamed Assassin and loses the jump, pound, slam and burst (the jump moves to the Lightweight perk), and gains Backstab. The four-Class roster, the Sapper retirement and the 7,000-point price below still hold.
# Four-Class roster: Daredevil absorbs Assassin, Sapper retired

After the 2026-11-28 co-op playtest, the Class roster shrinks from six to four: **Field Medic, Titan, Daredevil, Broker**.

- **Assassin merges into Daredevil.** Daredevil keeps its own kit: the boosted jump, the landing slam, the speed burst, and immunity to its own fall and slam damage. It also gains Assassin's full kit: 5x headshot and critical damage, and slip-through of contact zombies. The Daredevil name and icon stay.
- **Sapper is retired.** Its deployable wall traps, Station entry, HUD badge, and art are removed from the shipped package.

The same playtest moved Classes from 5,000 to 7,000 points. That price is a tuning value that lives in `_bz_rules.gsc` and the glossary, not in this ADR.

## Considered Options

- **Keep six Classes and rebalance each.** Playtesters found Daredevil and Assassin too thin to stand alone. Sapper's traps saw little use and cost precache, model, and Station-menu budget (see ADR-0007, Sheet 09).
- **Merge with a weakened headshot multiplier (3x).** This was rejected. The higher 7,000-point Class price is meant to pay for a stronger merged Class.
- **Full merge under the Daredevil name (chosen).** One high-mobility, high-precision Class replaces two niche ones, and Daredevil's existing name and icon are reused.

## Consequences

- **Carried-over Class state must migrate.** `gauntlet_bz_perm` and the per-player Class ledger can still hold `assassin` or `sapper` from older builds or mid-Run saves:
  - `assassin` loads as `daredevil`.
  - `sapper` loads as no Class. The player keeps their points and no refund is paid, because a Run never spans two builds in normal play.
- **The merged Daredevil threads run side by side.** The Daredevil movement loop and the Assassin ghost tick both run while Daredevil is active. Class-swap teardown must clear both sets of state, including restoring player contents set by slip-through.
- **Retiring Sapper frees budget.** Removing the Sapper trap XMODELs, weapons, and the `bz_icon_class_sapper` material lowers precache and asset counts. The Sheet 09 trap contract in ADR-0007 no longer applies to shipped content.
- **Issues #120 and #121 build on the merged Class.** The Daredevil ground pound and jump tuning should land after the merge to avoid conflicting edits in `bz_daredevil_movement_tick`.
- **Classic Mode is unaffected.** Classes exist only when `bz_classes_enabled()` is on.

## Amendment (operator decision, 2026-12-09)

Titan now deals 2x weapon damage while crouched or prone, including while moving, on the first 0.05 s stance tick. Standing gives normal weapon damage; the stillness timer and its threshold are removed. The 2X DMG readout tracks the same multiplier, and scripted elemental damage continues to compose with it. The tuning value is returned by `bz_get_titan_dmg_mult()` (2.0); the applied value is `player.bz_titan_dmg_mult`. All other Titan abilities and the Class roster are unchanged.
