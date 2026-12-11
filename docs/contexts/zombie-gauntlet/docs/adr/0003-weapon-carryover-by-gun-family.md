---
status: accepted
---

# Weapons carry over by gun family

_Amends system-wide [ADR-0002](../../../../adr/0002-points-only-cross-map-carryover.md) and [ADR-0004](../../../../adr/0004-perk-carryover-across-stages.md). Both say stock weapons and their Pack-a-Punch reset on every Stage._

_Amended by Base Zombies [ADR-0012](../../../base-zombies/docs/adr/0012-mystery-box-weapon-union.md): every Stage now registers every gun family (its Mystery Box imports), so a carried gun arrives as that map's copy of itself. Stand-ins remain only the fallback for a family a map cannot register._

In the operator's playtest of 2026-11-30 the missing guns were the main complaint. Elemental Weapons, perks, Class and Companions already carried over, so a fresh pistol on every Stage read as a bug.

Every living player keeps their primaries and Pack-a-Punch tiers across a Stage Transition, with a full reserve. The rule is alive-only, like perks: a bled-out or spectating player starts with the pistol. A plain starting pistol is not recorded, a Pack-a-Punched one is.

## Considered Options

- **Link every map's weapons into the Mod Package**: the reason ADR-0002 and ADR-0004 refused. It risks the 400-FX ceiling and the weapon limit.
- **Translate each gun to the arriving map's own copy (chosen)**: the Stock Maps hold nearly the same guns under different names (`thompson`, `zombie_thompson`). Nothing is added to any map.
- **Park a gun the map does not have**: the player would lose the slot, or overflow it when the gun returns.

## Consequences

- `gauntlet_bz_weapons` stores `<family>:<PaP tier>` per gun (`th:1,tg:0`). The family table in [`_bz_gauntlet_bridge.gsc`](../../../../../mod/maps/_bz_gauntlet_bridge.gsc) lists each family's weapon names. Only a gun in `level.zombie_weapons`, which the map precached itself, is ever given.
- **Stand-in**: a family the map does not have is played with its first free stand-in, and the player is told. The Wunderwaffe is a Ray Gun on Nacht and Verruckt; the PPSh is a Thompson on Nacht. The ledger keeps the real family, so the gun returns on the next map that has it, with any Pack-a-Punch bought on the stand-in. Trading the stand-in away gives up the gun.
- Pack-a-Punch is the native `*_upgraded` gun on Der Riese and scripted elsewhere, as the Pack-a-Punch Station does it.
- The slot cap (Mule Kick) holds on arrival.
- **Equipment and grenades** carry the same way, alive-only, in `gauntlet_bz_gear` as `<item>:<count>` (`fr:3,bt:2`): frags, Cluster Grenades, Molotovs, Bouncing Betties and Monkey Bombs, with the counts held. Grenadier still fills its own pools on arrival.
- **Parked equipment**: Nacht has no Betties. Monkey Bombs are on every map since #398 (Der Riese's own scripts there, `maps\_bz_monkey`'s port on the other three, Base Zombies ADR-0012 "December 11 amendment"), so they park only on a level the port never set up. Where a map lacks an item, the ledger keeps it and the player is told, with the count ("2 Bouncing Betties kept for the next map"), at spawn-in and on the STATUS line under the Gauntlet badge for the whole Stage (#388; no new HUD element); it comes back on the next map that has it. A bleed-out loses it, and picking up Molotovs trades parked Monkey Bombs away, as on Der Riese. Giving one runs the map's own stock script (or the port), through a function pointer the build installs (`GAUNTLET_GEAR_HOOKS`, and `bz_monkey_init` for the port).
