---
status: accepted
date: 2026-12-06
---

# Melee wall buys, the Brawler perk, a Melee Slot Blade Boomerang and a Companion-only Squad Station

Successor to [ADR-0006](0006-melee-slot-viewmodel-swap-and-actionslot2-portal-weapon.md) for the Melee Slot and the Blade Boomerang, and amends [ADR-0001](0001-in-world-stations-with-popup-menus.md) and [ADR-0003](0003-zero-fx-weapon-wrappers-and-tactical-actionslot.md). It comes from the owner's 2026-12-06 co-op playtest: "boomerang takes knife slot instead of regular weapon slot", "no more pap bowie or club or knife, there is now a generic level 1 and level 2 melee damage increase perk", "wall slots for all melee weapons spread across the map", "arsenal and squad station is now just squad, there is no special place to buy weapons, just the wall and the box".

## Decision

1. **The Melee Slot holds one weapon, bought from a wall.** It is the knife (default), the Bowie Knife, the War Club or the Blade Boomerang (`player.bz_melee_slot` = `knife`, `bowie`, `war_club`, `boomerang`). Buying one replaces the one in the slot (`bz_state_set_melee_weapon`), at full price; buying the one you hold is refused at no charge. The slot never uses a primary weapon slot, survives downs, and crosses Gauntlet Stages in `gauntlet_bz_perm` (flags `bw`, `wc`, `bm` plus the slot name). Der Riese's stock Bowie wall buy still works and replaces whatever the slot held.
2. **The Blade Boomerang moves into the Melee Slot.** It is no longer a primary weapon, a Mystery Box weapon or a Pack-a-Punch target. Following ADR-0006's War Club pattern, the melee input is suppressed (`AllowMelee(false)`) while the Boomerang is in hand; a melee press borrows the `bz_blade_boomerang` item viewmodel (its raise animation is the throw), releases the scripted blade after 0.2 s, switches back and takes the viewmodel away. The blade flies exactly as before: up to 520u out, pierces up to six zombies, homes back and is caught. While it is in flight, melee is allowed again and is the plain knife; the HUD reads `MELEE: BOOMERANG (OUT)`. A 2.5 s failsafe hands it back if a flight never finishes. Its hit is three quarters of the round's zombie health (at least 800) before Brawler.
3. **Brawler replaces the PaP Knife, PaP Bowie and PaP War Club.** A Standard Perk in the catalog (`bz_get_standard_perk_ids`, Gauntlet code `br`), 2,500, with Brawler II at 5,000 by the Perk Tier 2 rule. Bought at the Specialty Perk Station, lost on a down, carried across Stages (ADR-0004). It multiplies every melee hit: 1.5x at Tier 1, 2.5x at Tier 2. The knife and Bowie are scaled in the perks damage hook (`MOD_MELEE`); the War Club smash, its cleave and landing smash, the Assassin Backstab and the Boomerang compute the multiplier into their own scripted damage, so nothing is counted twice. Brawler II also gives the War Club the heavy smash the PaP War Club had: 110-degree half cone, 168u radius (210u landing), 85% cleave and the harder knockback. HUD icons `bz_icon_perk_brawler` and `bz_icon_perk_brawler_t2` follow the Sheet 11 Standard Perk rule (beveled steel square, ember fist; gold bezel and "II" at Tier 2).
4. **Wall buys.** `_bz_stations.gsc` spawns each wall buy as a menu-less Station (`wb_<item>`): a 64u trigger on the floor spot, the item's world model hung at chest height on the wall the spot faces (found by a trace, logged as `WALLBUY_SPAWN wall=1 gap=<u>`), and the Stations' facing and line-of-sight prompt in stock wording: `Hold [Use] to buy <item> [Cost: <price>] - replaces <melee>`, or `<item> owned`. A held Use buys (`WALLBUY_PURCHASE`). Every Stock Map has the Bowie Knife (3,000), War Club (5,000), Blade Boomerang (5,000) and Portal Grenade (5,000) in separate areas along its doors; Der Riese keeps its stock Bowie and gets no duplicate. The spots were found by scanning stock path nodes in-engine for flat walls clear of stock triggers, windows and Stations, then chosen from in-engine photos. They are spawned at `bz_init`, so every Stage (a fresh map load) and every co-op host rebuilds them, and `end_game` tears them down with the Stations. Feature Gates: the Bowie sells with Pack-a-Punch or Special Weapons on (as the old Arsenal row did), the rest with Special Weapons; nothing spawns in Classic Mode.
5. **The Arsenal & Squad Station becomes the Squad Station.** It sells Companion hire and weapon tiers only, with the existing Companions gating. When Companions are off it is not spawned at all (an empty kiosk with a "Squad disabled" state would only be a dead stop on the map). The menu, kiosk and station id keep their `arsenal` names to keep the build, harness and Gauntlet records stable; the player-facing name, header, olive theme and prompt say Squad Station.
6. **Where the rest went.** The special primaries (Acid Sprayer, Cryo Cannon, Multi-Crossbow) are no longer sold at any Station; the Mystery Box carries them (workstream B). Their half-price Station ammo refill is removed rather than replaced: Max Ammo and Double Ammo already refill them, and a wall-buy-style refill would bring back a Station purchase the owner asked to remove. The PaP Cluster Grenade moves to the Pack-a-Punch Station; on Der Riese, which has no Pack-a-Punch Station, it is a wall buy in the spawn courtyard below the Pack-a-Punch room that sells only once Pack-a-Punch is linked.
7. **Old saves stay harmless.** `parse_perm_record` reads and ignores the retired `pk`, `pb` and `pwc` flags; only the weapon named by the saved slot comes back. A weapons ledger's `bm` token (the Boomerang as a primary) is skipped.

## Balance

| Melee hit | Before | Brawler | Brawler II |
|---|---|---|---|
| Knife | 150 (PaP Knife 450) | 225 | 375 |
| Bowie | 1,000 (PaP Bowie: kills any regular zombie) | 1,500 | 2,500 |
| War Club | max(600, half the zombie's health) (PaP: max(1,500, 8x, its health)) | 1.5x | 2.5x and the heavy smash |
| Blade Boomerang | 0.75x round health, min 800 (PaP 1.5x, Double PaP 2.6x) | 1.5x | 2.5x |

Brawler II costs 7,500 in all against 15,000 for the three PaP melee upgrades, and is lost on a down where they were not. The Bowie at Brawler II still one-hits a regular zombie through round 19 (2,459 health); the knife at 2.5x is a little under the PaP Knife's 3x; the War Club keeps its heavy smash. Live measurement: a knife hit of 150, then 225, then 375 (`brawler_melee_damage`).

## Consequences

- No primary weapon slot is spent on melee; the Mule Kick, Pack-a-Punch, Field Medic and last-stand exclusions now name `bz_blade_boomerang` as an item weapon alongside `bz_war_club` and `bz_portal_grenade`.
- The PaP Knife, PaP Bowie and PaP War Club models, weapons, rules, state, HUD flags (`KNIFE+`, `BOWIE+`, `WAR CLUB+`), telemetry (`PAP_MELEE_UPGRADE`) and tests are removed; so are the Blade Boomerang's Pack-a-Punch tiers.
- Wall-buy models are lit by the map, so in dark rooms (Verrückt's south spawn room) they read dimmer than a stock chalk outline.
- Workstream C's random perk pool picks Brawler up from the catalog with no extra entry.
