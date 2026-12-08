---
status: accepted
date: 2026-12-07
---

# Bonus Points: a flat, round-scaled Power-up added to the stock drop table

From a Playtest 4 player: "And maybe new drops?" The operator picked one new Power-up, **Bonus Points**. Free Perk, Fire Sale and Class Surge were offered and not chosen.

## Decision

1. **Payout:** every player receives **50 x the current round** points, clamped to **500 to 2,500**. Round 10 pays 500, round 20 pays 1,000 and round 50 or later pays 2,500. Downed players are paid too, as with the stock Nuke.
2. **A flat payout.** Double Points, Broker's personal and ally multipliers and every other points multiplier ignore it. The number on screen is the number players get. This keeps Bonus Points from stacking into the 3x to 4x combinations that made Broker strong.
3. **It joins the stock random pool.** It is registered through the stock `add_zombie_powerup` with the stock `powerup_on` glow, so it adds no FX. Its pick weight equals any stock Power-up's. It uses the stock per-round drop cap, and Lucky's bonus drops can roll it.
   - It drops on all four Stock Maps in Enhanced Mode, Zombie Gauntlet and Gauntlet Roguelite. Classic Mode never registers it.
4. **A guaranteed Bonus Points drop comes from each Pack Leader kill** (ADR-0013). It falls outside the per-round cap.
5. **New model, no new FX.**
   - A small new static xmodel (a banded stack of field scrip) gives it a silhouette no stock Power-up uses. It follows the ADR-0007 contracts: opaque `model phong`, 4 or fewer material slots, brass at 10% or less.
   - Its glow, grab sound and pickup flow are the stock ones.
   - On grab, a `BONUS POINTS +<amount>` line shows in the stock Power-up text slot.
6. **Telemetry:** `BZ_EVENT|POWERUP|id=bonus_points;amount=<n>;round=<r>;players=<p>` on grab, and `POWERUP_DROP` for a forced drop. The harness parser accepts only an upper-case event type with `;`-separated fields.

## Considered and rejected

- **Reusing a stock Power-up model**, such as the Max Ammo can or the x2 icon. It costs nothing, but players would read it as that Power-up, which defeats a new drop.
- **A multiplied payout.** With Double Points and Broker it would swing from 1x to 3x on the same drop, and Bonus Points would become another reason Broker is required.
- **Rarer than stock drops.** A rare flat payout is easy to miss. Equal weight keeps it visible, and the round scaling and the 2,500 cap keep it from replacing kill income.

## Consequences

- One more entry in the stock pool makes each stock Power-up a little rarer: 1 in 6 instead of 1 in 5 where all five stock drops exist.
- Late Gauntlet economy gains an income source capped at 2,500. Watch it alongside the Stage Points Floor in playtests.
- The model is one new xmodel in `mod.ff`. That is within the 1,000-xmodel pool, and xmodels are not an FX slot.
- A forced drop (`bz_drop_bonus_points`, used by the Pack Leader) skips the stock playable-area check, so a guaranteed drop is never lost.
  - _Settled by #269:_ the caller places it. The Pack Leader drops it where it dies when that spot passes the stock test (a drop there would touch a `playable_area` trigger).
  - If it dies outside a window, the drop moves to the nearest spot inside the map, choosing from the open zones' Hellhound and rise spots and the live players. All of those stand on the map's floor.
  - A map with no `playable_area` triggers, or with no spot inside, keeps the death spot. The drop is still guaranteed.
  - When the Pack Leader is the round's last enemy, the stock Max Ammo drops at the same death spot. One step grabs both.
