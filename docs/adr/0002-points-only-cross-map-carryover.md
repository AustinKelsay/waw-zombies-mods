---
status: amended by ADR-0004, ADR-0006, Zombie Gauntlet ADR-0002, Zombie Gauntlet ADR-0003, and the v0.9.12 Points Floor change
---

> **Amended (v0.9.12, commit 7293564):** the Points Floor is now **100 x the Stage's starting round, clamped to 500–2,000** (`get_points_floor` in `mod/maps/_gauntlet_rules.gsc`), not `starting_round * 500`. It tops up a player who carries less; it never replaces carried points.

# Points-only cross-map carryover with Points Floor and Prep Phase

Between Stages, Zombie Gauntlet resets weapons, perks, and map doors to each stock map's fresh sandbox while carrying over each player's points balance, topped up to a round-scaled Points Floor (`500` on Round 1; `starting_round * 500` on Cycle 2+). Cycle 2+ Stages open with a 45-second Prep Phase before zombies spawn so players can spend their points to gear up before high-round enemies arrive.

## Considered Options

- **Full loadout carryover (weapons, Pack-a-Punch, perks)**: Stock maps have incompatible weapon and perk asset pools (Nacht der Untoten has no perks or Pack-a-Punch; Verrückt lacks Pack-a-Punch and Hellhounds/Wunderwaffe). Porting cross-map assets into one package risks exceeding WaW's hardcoded 400-FX and weapon limits and breaks each map's distinct identity.
- **Clean-slate stipend (no point carryover)**: Eliminates cross-map risk-reward economy and removes the incentive to manage points cleanly before Stage Clear.
- **Points carryover + Points Floor + Prep Phase**: Preserves run-wide economic momentum, prevents Cycle 2+ soft-locks or instant wipes, keeps each stock map's authentic sandbox intact, and stays strictly within stock asset budgets.

## Consequences

- Each Stage plays authentically to its stock map's native weapon box, perks, and progression layout.
- Economic skill compounds across a Run without requiring custom cross-map weapon or perk asset porting.
- Cycle 2+ balancing hinges on tuning the Points Floor multiplier and Prep Phase duration rather than reconciling missing map assets.

## Classic and Enhanced Zombie Gauntlet

Classic Zombie Gauntlet carries points and active stock perks across Stages as described in [ADR-0004](0004-perk-carryover-across-stages.md). Enhanced Zombie Gauntlet (`gauntlet_enabled=1` and `bz_enabled=1`) also carries Base Zombies progression through [the persistence bridge](../../mod/maps/_bz_gauntlet_bridge.gsc). The bridge stores permanent-per-Run gear in `gauntlet_bz_perm`, alive-only Base Zombies perks in `gauntlet_bz_perks`, and alive-only primaries (stock guns and Elemental Weapons) and their Pack-a-Punch tiers in `gauntlet_bz_weapons`, and alive-only equipment and grenades in `gauntlet_bz_gear` ([Gauntlet ADR-0003](../contexts/zombie-gauntlet/docs/adr/0003-weapon-carryover-by-gun-family.md)). Squad Companions (weapon tier and hire order per owner, not alive-only) are in `gauntlet_bz_companions`.
