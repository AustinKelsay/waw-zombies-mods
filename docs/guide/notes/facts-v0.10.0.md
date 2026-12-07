# FACTS: `waw_gauntlet` v0.10.0 (CoD: World at War 1.7 Nazi Zombies mod)

Source: repo `AustinKelsay/waw-zombies-mods` @ merge of PR #240 (v0.10.0 Playtest 3 batch, 2026-12-07). `mod/maps/_bz_version.gsc` = "0.10.0".
Rule used: CODE beats DOCS. Paths are relative to repo root. "BZ" = Base Zombies (the Enhanced Mode feature set).

## 0. DOC vs CODE CONFLICTS (read first; copywriter must use the CODE column)

| Topic | Docs say | Code says (USE THIS) | Where |
|---|---|---|---|
| Stage Span | 4-6 rounds, avg 5 (README, GLOSSARY, Gauntlet ADR-0001) | **5-8 rounds** per Stage, uniform; avg 6.5; fallback default 6 | `mod/maps/_gauntlet_rules.gsc` `get_min_stage_span`=5, `get_max_stage_span`=8, `roll_stage_span`; test `tests/test_gauntlet_rules.py::test_stage_span_rolls_in_five_to_eight`; commit 237f25d "5-8 round Stages" |
| Stage Points Floor | `start_round x 500` (README/ADR-0002; playtest guide "round 7: 3,500; round 13: 6,500; round 22: 11,000") | **100 x start round, clamped 500-2,000** (R1-5 = 500; R10 = 1,000; R13 = 1,300; R20+ = 2,000). Applies only if you carry fewer points than the floor | `_gauntlet_rules.gsc` `get_points_floor`; hotfix v0.9.12 commit 7293564 |
| Custom Pack-a-Punch finishes | 4 primaries, +8 weapons, +16 XMODELs (ADR-0007, art README) | **3 primaries** (Acid Sprayer, Cryo Cannon, Multi-Crossbow) x 2 tiers = 6 weapons / 12 XMODELs. Boomerang lost its PaP tiers (ADR-0011) | `scripts/generate_bz_weapon_models.py` `CUSTOM_PAP_WEAPON_*` (6 each); `tests/test_bz_custom_weapon_models.py` |
| HUD icon materials | 21 (ADR-0007, art README) | **26** custom 64x64 icons | `HUD_ICON_MATERIALS` len 26 (asserted in tests) |
| Roguelite pool | README lists Stamin-Up, Mule Kick, Armor Piercing, Lucky, Lightweight + 5 Apex | **11 perks**: those 5 + Brawler + 5 Apex | `_bz_rules.gsc` `bz_get_roguelite_perk_pool` |
| North Star sheets | README intro says Sheets 01-11 | Index runs **01-13** (12 = Playtest 2 perks/class; 13 = War Club PaP, a retired finish: `bz_war_club_pap` is NOT in the XMODEL list) | `docs/art/README.md` |
| Companion hit cadence | README: first hit after 0.5 s, then every 1.25 s | Code constants 500 / 1200 / 300 ms, evaluated on a 0.25 s tick, so effective 0.5 s / 1.25 s / 0.5 s. Docs are right in effect | `_bz_companions.gsc` L170-190 |
| Gate stage count | "14-stage default gate" | Correct: 14 default stages + optional 15th (`bz-visual-tour`) + separate `scenarios` stage 16 (tiered, not in the no-flag gate) | `docs/verification.md` stage table |
| Playtest-guide "2,500 Points Floor at earliest Stage 2 (Round 5)" | stale | Earliest Stage 2 starts R6 (min span 5) and floor is 500 | derived |

## 1. Modes

Single package `mod/` -> `waw_gauntlet` (`mods/waw_gauntlet`). Mode gate is two dvars (ADR-0006, ADR-0003 system). Four player-facing modes (three clean modes + Roguelite variant).

| Mode | One-line pitch | Enable | What changes |
|---|---|---|---|
| **Classic** | 100% untouched vanilla Nazi Zombies on any of the four Stock Maps. | `gauntlet_enabled 0`, `bz_enabled 0` (default). Main menu: Classic map list. | Nothing in play. Every feature gate is closed; Companions forced off. Classic keeps stock Mystery Box and 1x reserve ammo clamp (ADR-0005 note: `mod.ff` stages 3x `maxAmmo` stock weapons; script clamps back to 1x in Classic). Not literally byte-identical: `mod.ff` also carries box-union weapon assets. |
| **Enhanced** | Single-map "Base Zombies" upgrade: perks, Classes, PaP expansion, wonder weapons, Companions, Slide. | `gauntlet_enabled 0`, `bz_enabled 1` (+ `bz_perks_enabled`, `bz_classes_enabled`, `bz_pap_enabled`, `bz_elements_enabled`, `bz_companions_enabled` 1). Solo menu: Enhanced entry per map. | Adds 4 Stations (Specialty Perk, Class Altar, Pack-a-Punch, Squad), 10 Standard + 5 Apex perks w/ Tier II, 4 Classes, Double PaP + Cluster Grenade, elemental/special weapons, melee wall buys, Mystery Box union, Companions, Slide, FOV 90. |
| **Zombie Gauntlet** | Endless shuffled 4-map run with escalating rounds, carryover of guns/PaP/perks/Class/Companions/doors, until team wipe. | `gauntlet_enabled 1` (auto-forces `bz_enabled 1` + all gates). Solo: "ZOMBIE GAUNTLET". Co-op Setup: 3rd mode choice. | Enhanced Mode + Cycles of 4 shuffled maps, Stages of 5-8 rounds, continuous round climb, 45 s Prep Phase, Points Floor, Map World State, Weapon/Equipment/Companion carryover, Run Summary on wipe. |
| **Gauntlet Roguelite** | Gauntlet with no Perk Station: hunt 3 randomly rolled perk machines per map. | `gauntlet_enabled 1` + `gauntlet_roguelite 1`. Solo menu / Solo map list: "GAUNTLET ROGUELITE"; Co-op Setup: 4th mode (`waw_game_mode 3`). | Perk Station not spawned; each map rolls 3 Perk Machines (see s9). Everything else = Gauntlet. Every other mode entry writes `gauntlet_roguelite 0`. |

- Co-op: vanilla Steam 1.7 only, no DLLs. Stage Transition = lobby-assisted: host dvars persist, `SetUINextLevel` + `exitLevel(false)`, party returns to lobby with next map pre-selected (system ADR-0001). Solo = automatic `ChangeLevel` after Stage Clear banner.
- Install: every co-op player needs identical files (check `SHA256SUMS.txt`).
- Launch example: `steam -applaunch 10090 +set fs_game mods/waw_gauntlet +set gauntlet_enabled 1 +map nazi_zombie_prototype`.
- Maps (engine names): Nacht `nazi_zombie_prototype`, Verruckt `nazi_zombie_asylum`, Shi No Numa `nazi_zombie_sumpf`, Der Riese `nazi_zombie_factory`.

## 2. The four Stock Maps: what the mod adds

Every map gets all four Stations, 4 melee/portal wall buys, a unioned Mystery Box, and Companions. Door/debris costs assume a fresh map (`docs/playtest-guide.md#station-locations`).

| Map | Specialty Perk Station | Class Altar | Squad Station | Pack-a-Punch |
|---|---|---|---|---|
| **Nacht der Untoten** | West wall of spawn, north of the Kar98k (0) | Upstairs, east wall before the sawed-off (1,000 via spawn stairs) | Far wall of HELP room before the Thompson (1,000 via HELP door) | Upstairs over HELP, south wall (1,000 via spawn stairs, or 2,000 via HELP door/stairs) |
| **Verruckt** | North spawn wing near north door (0 from north) | South spawn wing, west wall north of the Kar98k (0 from south) | Ground-floor north corridor, courtyard side past first door (750 from north) | South wall in upstairs power room (2,500 from south or 4,250 via north wing) |
| **Shi No Numa** | Upstairs in starting hut, NW wall (0) | East wall past upstairs attic door (1,000) | Sheltered end of porch outside Storage route exit (2,000) | Inside the Comm Room, diagonal plank wall (2,750) |
| **Der Riese** | West wall of starting courtyard (0) | Parapet outside east courtyard gate (750) | Garage on Furnace side, west steel wall (1,500) | Uses the STOCK PaP machine for Tier 1 + Double PaP (link all 3 teleporters) |

Notes
- Nacht has no stock perks/PaP/dogs; Verruckt lacks PaP and DLC scripts; the mod supplies them as Stations. Verruckt: power switch opens the divider between the two starting wings. Verruckt Stations are one set shared by both wings.
- Der Riese: PaP Cluster Grenade is a wall buy (5,000) on the mainframe's west base wall, sells once PaP is linked. Elsewhere it is a row at the PaP Station.
- Wall buys (hold Use; prompt names item, price, melee it replaces):

| Map | Bowie Knife 3,000 | War Club 5,000 | Blade Boomerang 5,000 | Portal Grenade 5,000 |
|---|---|---|---|---|
| Nacht | Spawn room W wall, between Kar98k and M1 Carbine | SW nook of HELP room | Upstairs landing by the Mystery Box | HELP room N wall, west of timber bracing |
| Verruckt | South spawn room E wall above radiator | N ground-floor hallway by Mystery Box | N upstairs wing past sawed-off | S upstairs corridor by washroom |
| Shi No Numa | Starting hut ground floor | NW (Juggernog) hut | NE (Quick Revive) hut | SE (Speed Cola) hut |
| Der Riese | Stock wall buy (unchanged) | Animal-testing lab, E of Shotgun | Warehouse upper floor | Alley beside power room |

- Wall-buy spots found by scanning stock path nodes in-engine for flat walls; chosen from in-engine photos (ADR-0011). Models are map-lit, so dark rooms (Verruckt S spawn) read dimmer.
- Der Riese perk machines (stock) remain; Nacht has none.
- Hellhounds exist only on Shi No Numa and Der Riese (`map_has_hellhounds`); Gauntlet reschedules dog rounds for high start rounds.
- Mystery Box: see s6.

## 3. Classes (Class Altar)

All: 7,000 points (`bz_get_class_price`; was 5,000). One active per player; swap costs 7,000 again. Bought once per game (Enhanced) / once per Run (Gauntlet). A drop-and-rejoin returns it. Perks are still lost on a down; Class is never lost.

| Class | Abilities (code numbers) |
|---|---|
| **Field Medic** | Revive time 0 s with Quick Revive, half time without (`bz_calc_revive_time`). Every **23 s** (`bz_get_medic_ammo_regen_interval`) adds one reserve magazine to self; allies within **280 u** get a **0.25-magazine** top-up (`_bz_classes.gsc` `bz_medic_ammo_regen_tick`). Menu: "Nearby allies get a smaller ammo refill". |
| **Titan** | 2x max health (200 base, 320 Juggernog, **440 Juggernog II**; `bz_calc_max_health`). 2x bullet damage while standing still (needs **3 s** still; restarts after a down; `bz_get_titan_stationary_threshold`). Draws zombies: threatbias 500, aggro radius **512 u**. Companions: Titan counts at half distance for zombie targeting. |
| **Assassin** | **5x headshot/critical damage**. Ghost Slip-Through: walk through zombies you touch (contact radius **42 u**, skips Hellhounds). **Backstab**: knife/Bowie/War Club melee also hits zombies behind you (120 deg rear cone, reach 64 u knife+Bowie / 80 u War Club, +/-48 u height, same damage as forward swing incl. Brawler; 0.25 s after press; 0.5 s knife/Bowie cooldown; not Boomerang). Replaced Daredevil (renamed; jump moved to Lightweight II). |
| **Broker** | 2x points for you; 1.5x for allies within **384 u**; Mystery Box spin half price (**475** vs 950). |

Persistence (ADR-0010): every ability survives down, teammate revive, Solo Quick Revive save, bleed-out+respawn, Stage Transition, mid-Run join, disconnect+rejoin (host and client). Mechanism: re-applied at each engine reset hook; **0.5 s watchdog** repairs only what is missing; loop heartbeats (stale after 3 s, max 3 restarts per 60 s); logged as `CLASS_REASSERTED`. Titan multiplier is keyed (never 4x). Old saves: `daredevil` -> Assassin; `sapper` -> no Class, no refund.
- HUD class shields: 4 (`bz_icon_class_{medic,titan,assassin,broker}`), pointed steel shield shape.

## 4. Perks (Specialty Perk Station; 3-column menu: Standard / Tier II / Apex)

Perks are lost on a down (stock rule). Tier II needs the Standard perk, costs 2x its price. 10 Standard perks (`bz_get_standard_perk_ids`): 4 stock-native + 6 mod-added. Gauntlet carries perks across Stages if you are alive or merely downed-not-bled-out.

| Standard Perk | Price | Tier I effect | Tier II price | Tier II effect |
|---|---:|---|---:|---|
| Juggernog | 2,500 | 160 health (stock) | 5,000 | 220 health |
| Speed Cola | 3,000 | Faster reload (reload multiplier 0.5) | 6,000 | Reload 0.35 + weapon swap 0.5 (solo dvar path) |
| Double Tap | 2,000 | Faster fire rate (stock `specialty_rof`) | 4,000 | +25% bullet damage |
| Quick Revive | 1,500 | Fast revives (0.5x time), 1 Solo save | 3,000 | 0.3x revive time, 2 Solo saves, 2 s invuln after revive |
| Stamin-Up | 2,000 | +15% move speed; sprint longer/faster (Solo: 8 s, 1.65x sprint scale) | 4,000 | +25% move speed (Solo: 12 s, 1.75x), 1.25x ADS strafe |
| Mule Kick | 4,000 | 3 primary weapon slots | 8,000 | 4 primaries |
| Armor Piercing | 3,000 | +35% bullet damage | 6,000 | +60% bullet damage; +25% on limb/lower-torso hits |
| Lucky | 2,500 | 25% chance each powerup from your kills earns one bonus drop; max 1 bonus/round for the squad | 5,000 | 50%, max 2/round |
| Lightweight | 2,500 | No fall damage; longer sprint (Solo 6 s vs stock 4; Co-op: stock longer-sprint perk only) | 5,000 | 4x jump (156 u vs 39 u stock; old Daredevil jump, no pound/slam) |
| Brawler | 2,500 | 1.5x melee damage (knife, Bowie, War Club smash/cleave/landing, Backstab, Boomerang) | 5,000 | 2.5x + War Club becomes heavy smash |

Measured live: knife 150 -> 225 -> 375 with Brawler / Brawler II. Bowie at Brawler II = 2,500 (one-hits regular zombies through round 19).

| Apex Perk (all 10,000; one tier) | Effect |
|---|---|
| Double Ammo | 2x reserve ammo (composes with Double PaP to 3x) |
| Lightweight Heavy | No slowdown from heavy guns |
| Second Chance | Survives one lethal hit, 2 s invulnerability, stuns foes within 256 u for 3 s, recharges each round |
| Blast Shield | Immune to your own explosive, splash, fire and fall damage |
| Grenadier | Doubles grenade capacity (8 frags, 8 Clusters, 8 Molotovs, 6 Monkey Bombs, 4 Portal charges), refills half capacity each round, doubles grenade damage and blast radius (thrower's own blast does not grow) |

Previous prices (retired values): Class 5,000, Apex 8,000, Tier II flat 5,000.
Perk HUD icons (shared `player.perk_hud` slots, 24 u / 36 px @720p, 64x64 DXT5, zero FX):
- Stock 4 reuse stock icons: `specialty_juggernaut_zombies`, `specialty_fastreload_zombies`, `specialty_doubletap_zombies`, `specialty_quickrevive_zombies`.
- Mod-added Standard (beveled steel square): Armor Piercing, Brawler, Lightweight, Lucky, Mule Kick, Stamin-Up.
- Tier II = baked gold bezel + "II" pip, swapped in place via `SetShader`: Juggernog II, Speed Cola II, Double Tap II, Quick Revive II, + 6 above = 10 T2 icons.
- Apex = circular antique-bronze medallions (5): dblammo, lightheavy, secondchance, blastshield, grenadier.
- Class shields 4; Double PaP "II" diamond 1; total custom = **26** (4 class + 16 perk + 5 apex + 1 PaP II). Staying under WaW's 31 per-client HUD element cap.

## 5. Pack-a-Punch Expansion

| Item | Price | What |
|---|---:|---|
| Pack-a-Punch (Tier I) | 5,000 | Der Riese: native stock machine + `*_upgraded` guns. Elsewhere scripted: +100% bullet damage + full ammo, at the PaP Station |
| Double Pack-a-Punch | 5,000 | Second tier on a PaP'd gun: **+75% bullet damage**, **+50% reserve ammo**; HUD "II" diamond. Der Riese uses the stock machine for it too |
| PaP Cluster Grenade | 5,000 | Frag bursts into 4 extra blasts. Primary: 1.25x zombie health (min 1,500), radius 256 u; 4 minis at 0.65x (min 750), radius 160 u. Grenadier doubles damage and radius. Kept on a down |

- Custom finishes: Acid Sprayer, Cryo Cannon, Multi-Crossbow each have `_pap1` and `_pap2` models (own hue, within +/-8 deg of base: zero violet bleed). Stock guns keep stock/native finish. Not PaP-eligible: War Club, Portal Grenade, Blade Boomerang, Bowie.
- Reserve cap math: stock `maxAmmo` is staged 3x in `mod.ff`; script clamps to 1x (none), 1.5x (Double PaP), 2x (Double Ammo), 3x (both) (ADR-0005). Native HUD ammo counter shows the true number.
- Retired: PaP Knife, PaP Bowie, PaP War Club (replaced by Brawler).
- Gauntlet: PaP tier travels with each gun; take your gun out of Der Riese's machine before Stage Clear or it is lost.

## 6. Weapons

**Elemental Weapons (4 elements)**: Fire = Enhanced Flamethrower, Electricity = Wunderwaffe DG-2, Acid = Acid Sprayer, Frost = Cryo Cannon.

| Weapon | Source | Behaviour and numbers |
|---|---|---|
| Enhanced Flamethrower (`m2_flamethrower_zombie`) | stock + upgrade (`_bz_elem_stock.gsc`) | Close range (<=192 u): burn 40% of round zombie health (floor 250). Beyond: 22% (floor 120) DOT. Upgraded x1.5. 1-hop spread. Zero new FX. Squad limit 1 at a time (box). |
| Wunderwaffe DG-2 | stock (Shi No Numa, Der Riese) + ported chain on Nacht/Verruckt | Chain stun **3.5 s**. Self-shock no longer wipes Juggernog/Titan health (build-patched `_zombiemode_tesla.gsc`). Blast Shield blocks self-shock. On Nacht/Verruckt arcs use electrical sparks (no blue bolt), normal death anim, cannot shock you. 16 loaded sounds streamed from disk. Squad limit 1. |
| **Acid Sprayer** (`bz_acid_sprayer`) | new, `weaponType = gas`, custom toxic-green flametable (stream = 2D materials + dynamic light, 0 FX) | Hold to spray. Reach = **87%** of flamethrower's. Slows zombies to 60% speed (40% slow), acid puddles last **6 s**, brittle debuff **1.25x** damage taken (was 1.5x). Direct hit 17.5% of zombie health (floor 98); PaP 28% (196); Double PaP 42% (315). Puddle tick 5.6% (32) / 9.1% (60) / 14% (98). Base reserve 120. About 30% weaker than v0.9.x. |
| **Cryo Cannon** (`bz_cryo_cannon`) | new, `tesla_gun`-style 12-bone model | Chaining freeze bolt: hops zombie to zombie. Max chain **9 / 12 / 16** (base / PaP / Double PaP; was 7/10/14). Chain radius 260/300/340 u, shrinks 16 u per hop. Freeze **5 s** (was 4). Frozen targets take **2.5x** shatter damage + splash (96/128/160 u). Blast 63% zombie health (floor 490) / 91% (980) / 126% (1,680); +40% vs before. Base reserve 96. |
| **Multi-Crossbow** (`bz_multi_crossbow`) | new | Fires **3** sticky explosive bolts in a spread. Bolt = 80% zombie health (floor 900); PaP x1.5; Double PaP x1.75. Blast radius 112 / 144 / 176 u. Base reserve 36. |
| **Portal Grenade** (`bz_portal_grenade`) | wall buy 5,000, ActionSlot 2 | Throw a 3D portal orb; portal lasts **8 s**, radius 96 u, **25 s** cooldown, **2 charges** (4 with Grenadier). Standing in it warps PLAYERS (never zombies) back to a spawn point. Own button (ActionSlot 2), no Use/Melee collisions. Held with full charges from start of Prep Phase in Gauntlet. |
| **Blade Boomerang** | wall buy 5,000, Melee Slot | Melee button throws it: flies up to **520 u**, pierces up to **6** zombies, homes back, never runs out, no ammo. Hit = 0.75x round zombie health (min 800), x Brawler. While in flight melee is the knife; HUD `MELEE: BOOMERANG (OUT)`; 2.5 s failsafe returns it. Never from the box. |
| **War Club** (`bz_war_club`) | wall buy 5,000, Melee Slot | Swing = cone smash + knockback: hit max(600, 4x150, half zombie health); cleave 75% (min 300); radius 112 u; 750 ms swing limit. Brawler II = heavy smash (168 u radius, ~110 deg half-cone, 85% cleave, harder knockback). Landing smash: see s10. |
| Bowie Knife | wall buy 3,000 (stock wall on Der Riese) | 1,000 melee hit; replaces what the Melee Slot held. |

- **Melee Slot**: one melee weapon at a time (knife default / Bowie / War Club / Boomerang), never a primary slot. Buying another replaces it at full price (owned = refused, free). Survives downs and Gauntlet Stages.
- Special primaries (Acid, Cryo, Crossbow) are NOT sold at any Station any more: Mystery Box only; Max Ammo refills them; Station half-price refill removed. Internal cost const 5,000 remains in `_bz_rules.gsc` but is unreachable in shop.
- Cloned weapons are zero-FX primaries with 3x `maxAmmo` (Acid 360, Cryo 288, Crossbow 108).

**Mystery Box Union** (Enhanced + Gauntlet; ADR-0012). Every map's box offers one copy of every gun from all four maps' boxes and walls + Acid Sprayer, Cryo Cannon, Multi-Crossbow.
- On every map: .357 Magnum, Kar98k, Springfield, Arisaka, Scoped Kar98k, M1 Carbine, M1 Garand, M1 Garand+launcher, Gewehr 43, STG-44, Thompson, MP40, Type 100, PPSh-41, PTRS-41, Flamethrower, Double-Barrel, Sawed-Off, Trench Gun, FG42, MG42, .30 cal, BAR, Deployable BAR, Panzerschreck, plus Wonder Weapons: Ray Gun, Wunderwaffe DG-2, Acid Sprayer, Cryo Cannon, Multi-Crossbow. Molotovs per map's stock box; Monkey Bombs Der Riese only.
- Imports (guns each map's stock box/walls lacked): Nacht: Arisaka, Type 100, PPSh-41, Deployable BAR, Wunderwaffe DG-2. Verruckt: Arisaka, Type 100, Scoped Kar98k, Wunderwaffe DG-2. Shi No Numa: Kar98k, Springfield, Scoped Kar98k, Deployable BAR. Der Riese: Springfield, Scoped Kar98k, Arisaka, Sawed-Off, Deployable BAR.
- Odds: Wonder Weapon weight = 1/3 of a normal gun (`bz_box_weight`). Empty-handed: ~3.6% per regular gun, ~1.2% per Wonder Weapon, ~6% any Wonder Weapon (Der Riese w/ Monkey Bombs: 3.5%/1.2%/6%). Guns you hold (any PaP tier) are skipped.
- Limits: one Wunderwaffe + one Flamethrower per squad at a time (counts downed players' guns and a gun inside Der Riese's PaP machine). Starting pistol and Boomerang never come from the box. Stock rule keeping Gewehr 43/M1 Garand/Arisaka out of SNN/Der Riese box lifted. Box price 950 (475 Broker).
- Every imported gun can be PaP'd; Der Riese gives real upgraded Scoped Kar98k, Arisaka, Sawed-Off. A gun new to a map has no muzzle flash/shell ejects there (400-FX limit).
- Engine budget measured: 127 registered weapons cap (union adds 5 Nacht / 4 Verruckt / 4 SNN / 8 Der Riese); `mod.ff` links 32 weapon assets (18 `bz_*` + 14 for union) of 256 pool; FX headroom over `main`: >=39 Nacht/Verruckt/SNN, <14 Der Riese; Verruckt and Der Riese have <16 loaded-sound headroom.
- Gun families table (stock names, 22 families with Gauntlet family codes) in ADR-0012.

## 7. Squad Companions (Squad Station; Enhanced + Gauntlet; never Classic)

| Item | Value |
|---|---|
| Hire | **5,000** each, with a Rifle. Cap: players + Companions never exceed **4** (solo max 3 Companions). Newest leaves, no refund, if a joining player overfills. |
| Tiers (bought in order, per Companion, permanent while in squad) | Rifle (with hire) -> SMG **3,000** -> LMG **5,000** -> Wonder **10,000**. Max build **23,000** (5k+3k+5k+10k). |
| Weapons | Nacht/Verruckt: M1 Garand, Thompson, MG42; Shi No Numa/Der Riese: `zombie_` variants. Wonder tier holds a Ray Gun but fires the MG42 via MagicBullet + 1,000 scripted impact + 500 splash (128 u). |
| Damage per second (calibrated to preserve v0.9.6) | Rifle ~213-218 (8-shot clip; 300 ms shot/1.1 s reload on Nacht/Verruckt, 500 ms/1.3 s on SNN/Der Riese); SMG 300 (3-6 shot bursts, 100 ms); LMG ~427-433 (7-11 shot bursts, 50 ms, every 4th burst +0.8 s rest); Wonder 1,130 (one shot per second) + splash |
| Health | **400**; zombie/hound hit = **45** within 64 u; lone zombie downs it in ~10.5 s, a mob ~4.5 s. Down = hidden until next round start, returns beside owner with tier and full health. |
| Aggro | Zombies chase a Companion in sight within **512 u** when it is nearer than every player (Titan counts half distance). Zombie that makes no progress for 1 s ignores Companions 4 s -> 8 s -> 16 s. Hellhounds bite only ones they pass. |
| Orders | Look at your own Companion, hold Use **0.6 s**, release: cycles Fire at Will -> Spare Crawlers -> Hold Fire for whole squad. Reset to Fire at Will on owner down / no Companions / each new Stage. Stock Use (revive, stations, repair) has priority. HUD shows order beside squad count. |
| AI rules | Scripted `script_model` (ADR-0002: no ally spawners; zero FX/animtree bloat). Walk-through, shoot-through (`SetContents(0)`), never blocks players; shots start at weapon `tag_flash`, blocked barrel holds fire; 100-300 ms target reaction delay, prefers still-visible target. Their kills pay the owner. Wear `bz_companion_rig` amber field-relay pack (IFF, `#ffb020`). Stock maps' own characters. |
| Gauntlet carryover | Redeploy beside owner next Stage with tiers + full health (even if downed / owner bled out; waits for owner spawn). Rejoin restores. Over-cap: newest hires left behind (hire id orders them). Cleared by Team Wipe / Run Reset. Host dvar `gauntlet_bz_companions`. |

## 8. Zombie Gauntlet

| Rule | Value |
|---|---|
| Cycle | One pass of all 4 maps. **Cycle 1 always opens on Nacht** (Stage 1; menus cannot shuffle before first load), Stages 2-4 shuffled. Cycle 2+ shuffles all four, Stage 1 never repeats previous Stage 4's map. |
| Stage Span | **5-8 rounds** per Stage (code), hidden Target Round (HUD hides it for Hellhound-style suspense). Rounds climb continuously across Stages (`next start = previous target + 1`). |
| HUD | Corner badge `GAUNTLET - C<cycle> S<stage>/4` (Roguelite: `ROGUELITE - C1 S2/4`). |
| Prep Phase | **45 s** with no zombie spawns at the start of every Stage whose start round > 1 (Stages 2+). |
| Stage Points Floor | Start each Stage with at least **100 x start round**, clamped **500-2,000**; more is kept (code). Points always carry. |
| Zombie scaling | Stock-exact: health 150 at R1, +100/round to R9, then +10%/round (R9=950, R10=1,045, R14=1,527, R15=1,679); speed round x 8; spawn delay 2.0 x 0.95^(r-1), floor 0.08. No double-scaling at Stage seams. Hellhound rounds rescheduled for high start rounds. |
| Carries over (alive or downed-not-bled-out) | Guns (each becomes the new map's own copy, full reserve, with PaP / Double PaP; Mule Kick 3rd gun; gun order; plain pistol not carried, PaP'd pistol is), equipment and grenades (frags, Clusters, Molotovs, Bouncing Betties, Monkey Bombs with counts; Grenadier fills to doubled cap), perks (and tiers), Class, melee weapon (Melee Slot), Portal Grenade, Companions + tiers, points. |
| Bleed out | Next Stage starts with a pistol, guns/equipment/grenades lost (perks too). Mid-Stage drop keeps your record. |
| Parked Equipment | Nacht has no Betties; only Der Riese has Monkey Bombs; yours are kept, unusable, until a map that has them. |
| Stand-in | Fallback only (a map that cannot register a gun gives a similar one; real gun returns later). |
| Map World State | Doors, debris and power switch remembered per map for the rest of the Run; revisited map starts open/powered before Prep Phase; free, no audio. First visit stock. Nacht and SNN have no power switch. |
| Team wipe | Run Summary overlay (final cycle/stage/map/round + total rounds) for 6 s; all Run dvars cleared (`clear_run_state`), next Run starts C1 S1 R1. Run Reset also clears Companions/World State/ledgers. |
| Co-op | Lobby-assisted Stage Transition (host dvars hold Run; host leaving ends Run). Points/perks/weapons/gear/Companion ledgers keyed by GUID (fallbacks). `gauntlet_bz_perm`, `gauntlet_bz_perks`, `gauntlet_bz_weapons`, `gauntlet_bz_gear`, `gauntlet_bz_companions`, `gauntlet_player_points`, `gauntlet_player_perks`. |
| Retired ledger idea | ADR-0002/0004 once said "points-only carryover, guns reset each map"; superseded. |

## 9. Gauntlet Roguelite

- Perk Station not spawned (menus refuse perk/T2/Apex rows from other stations: `status=station_closed`). Class Altar, PaP and Squad Stations stay.
- Each map load the HOST rolls **3 Perk Machines** from an **11-perk pool**: Stamin-Up, Mule Kick, Armor Piercing, Lucky, Lightweight, Brawler + 5 Apex. **At most one Apex per map** (relaxed only if the pool cannot fill 3). **None of the previous Stage's 3** (saved in `gauntlet_roguelite_last`; can return 2 Stages later).
- Machine = a reskinned stock Speed Cola model (`bz_vending_<perk>`; 11 perk skins + 1 generic = 12 XMODELs), per-perk paint colour, name lettered on the front, HUD icon on top. Server `script_model`s, so co-op clients see the host's. Not solid. Zero FX, zero loaded sounds.
- Buy: face within **64 u**, fresh Use press (holding buys nothing more), >=0.75 s between attempts. First press Tier I (2,500 Standard / 10,000 Apex), second Tier II (2x); Apex has one tier. Prompt `Press [Use] to buy Lucky [2500]`. Feedback `cha_ching`/`no_cha_ching`. No buying while downed, last stand, reviving, in a Station menu or after Stage Clear. Same HUD icons, loss-on-down, carryover as the Perk Station.
- Stock machines still work; once you own the stock perk and the machine has power, it also sells that perk's Tier II. **Nacht has no stock machines**: only the 3 rolled ones.
- Placement: **23 surveyed spots**: Nacht 5 (3 zones: start room 2, HELP room 1, upstairs 2), Verruckt 5, Shi No Numa 6, Der Riese 7. 3 spots in 3 distinct zones. Each spot is an in-engine surveyed, photographed origin+yaw; offline test keeps each >=80 u from stock doors/debris/wall buys/machines/box/traps, 55 from spawns, 128 from Stations, 300 from other spots.
- Telemetry: `ROGUELITE_PERKS`, `ROGUELITE_MACHINE`, `ROGUELITE_BUY`, `ROGUELITE_SPOT_REJECTED`.
- Spots (door cost from fresh): Nacht - start room W wall N of Kar98k or SW sandbag window (0), HELP room W wall (1,000), upstairs S/N wall (1,000). Verruckt - N spawn (0), N corridor (750), upstairs N (1,750), upstairs S (1,000 from S), W corridor (3,500). SNN - starting hut upstairs (0), attic (1,000), Storage porch (2,000), Doctor's Quarters / Fishing Hut / Storage Hut (2,750 each). Der Riese - courtyard W wall (0), garage, Thompson room, upstairs W by Double Tap, E hall, N upstairs, E lab.
- Not live-verified: guest buying at host's machines in real co-op (by design host-spawned).

## 10. Movement and feel

| Feature | Facts |
|---|---|
| **Slide** | Enhanced + Gauntlet, every player/Class, free. Crouch while sprinting on the ground: ~**5 m** slide, 900 ms, starts at 3.0x crouch speed (about sprint speed), linear decay to normal crouch, first-tick velocity kick 1.1x; ends under 60 u/s (wall/kiosk); 200 ms grace; 400 ms cooldown; scale cap 3.6. Sprint detect >=210 u/s. `set bz_slide_enabled 0` disables; Classic never slides. |
| **FOV** | **90** default in Enhanced/Gauntlet (stock Co-op was 65). Host `set bz_fov <65-120>`; out-of-range falls to 90; applies at next spawn/revive. Classic keeps stock FOV. |
| **Lightweight** | See s4: no fall damage, Solo 6 s sprint, no sprint speed bonus; Tier II **4x jump** (156 u, launch vz cap 650). |
| **War Club landing smash** | Swing as you land a jump (or press in air and land): full 360-degree hit at **1.25x radius** = **140 u** (210 u with Brawler II); swing up to **250 ms** after touchdown counts; min 100 ms airtime filters stairs; air swing waits up to 2 s for touchdown. Flat-ground swing never triggers it. Damage/knockback same as normal swing. Assassin adds rear cone. Not yet playtested live. |
| Brawler / Backstab | s3, s4 |
| Stamin-Up | Faster/longer sprint (Solo dvar path); co-op uses per-player move scale (shared dvars are never touched in co-op, ADR-0005). |

## 11. Station menus / UI

Four in-world Stations (4 distinct kiosk XMODELs: `bz_station_{perks,class,arsenal,pap}_kiosk`, <=72 u tall, 1945 enamel/olive/etc themes). Hold Use facing; opens a native WaW `.menu` popup; every purchase validates server-side via `scriptMenuResponse`. Squad Station keeps `arsenal` internal ids (menu `bz_station_arsenal.menu`).

| Station | Sells | Notes |
|---|---|---|
| Specialty Perk Station | 10 Standard perks, 10 Tier II, 5 Apex | 3 columns; each row shows effect line + price + state (owned/short/locked "Buy Speed Cola first"). Not spawned in Roguelite. |
| Class Altar | 4 Classes at 7,000 | 4 cards with ability lines; ACTIVE/SELECT/SWAP/NEED states; footer: "Your class survives a down and carries between Gauntlet Stages." |
| Pack-a-Punch Station | Pack-a-Punch, Double Pack-a-Punch, PaP Cluster Grenade | Shows HELD WEAPON and its tier. Not spawned on Der Riese (stock machine). |
| Squad Station | Companion hire + 3 tier upgrades | Absent when Companions off. |
| Wall buys | Bowie, War Club, Blade Boomerang, Portal Grenade | Menu-less "stations": 64 u trigger, item hung on wall, prompt `Hold [Use] to buy <item> [Cost: <price>] - replaces <melee>`. |

Menu Hill Climb (`docs/art/MENU_HILL_CLIMB.md`, `docs/art/menus/RUBRIC.md`, `docs/art/menus/climb/*.md`): each screen scored on a **50-point rubric** (5 categories x 10: Theme fit with WaW, Structure/scanability, Layout/alignment, State clarity, Readability) from unedited 1280x720 (and 1080p) captures against five North Star reference mockups. Captures made by `scripts/capture_menus.py` (reflink-cloned prefix, headless).

| Screen | Baseline | Final | Iterations |
|---|---:|---:|---|
| Specialty Perk Station | 20/50 | **45/50** | 4 (26 -> 41 -> 44 -> 45) |
| Class Altar | 21-22/50 | **46/50** | 4 (43 -> 45 -> 46 -> 46) |
| Squad (Arsenal) Station | 18-19/50 | **45/50** | 5 (41 -> 45 ...) |
| Pack-a-Punch Station | 26/50 | **47/50** | 3 (44 -> 45 -> 47) |
| Front end (Solo / Co-op Setup / lobby) | 28/50 | **45/50** | 5 (35 -> 41 -> 42 -> 45 -> 45) |

Typical baseline problem: cyan/navy modern shop look (Theme 2-3). Fix: warm metal plate, enamel titles, paired Standard/Tier II rows, stock-like gold focus (`0.95 0.72 0.21`), at 720p text ink ~13-14 px. Fixture states: 40,000-point fresh and mixed (e.g. 1,100 points with Juggernog+Stamin-Up+Juggernog II+Double Ammo). 12 Station states captured per run. No Station/menu text uses retired Daredevil/Sapper (MENU_AUDIT). Note: MENU_AUDIT.md is an older snapshot (commit 7592c16), not current truth.

## 12. Engineering

**Build pipeline** (`scripts/build_mod.py`, ~5,400 lines Python, stdlib only): extracts each map's installed stock entry script and `_zombiemode.gsc` from its `.ff`, injects minimal pre/post hooks around `maps\_zombiemode::main`; stages `mod.csv` + generated custom assets; audits the staged tree; compiles `mod.ff` with Treyarch's `linker_pc.exe` under Proton Experimental; packages `waw_gauntlet.iwd`; writes deterministic `manifest.json` (SHA-256, `build_id`) and `SHA256SUMS.txt`. Profiles: `release` (drops `_bz_selftest.gsc` + every `_bzt_*`, stubs test seam) / `test` / `all`. Mod = **31 GSC files** in `mod/maps` (~46k lines GSC), 5 menu files + includes in `mod/ui`.
- **Stock-safe hooking**: each map has an era-specific stock `_zombiemode.gsc` (Nacht lacks perks/dogs/DLC3; Verruckt lacks DLC2/3; SNN/Der Riese distinct weapon/blocker scripts, local `waw_solo_fov()`); the mod never replaces them, only brackets `main()` with feature-gated hooks so Classic stays intact. A few build-time patches (e.g. `_laststand.gsc` revive seam, `_zombiemode_tesla.gsc`) are guarded by gates.
- **Zero custom FX / 400-FX limit**: engine limit 400 FX assets (read from `CoDWaW.exe` pool table; "Exceeded limit of 400 'fx' assets" is fatal). Der Riese baseline **329/400**. `mod.csv` has no `fx,` entries; weapons are zero-FX clones; Acid stream via FLAMETABLEFILE 2D materials; Companions/stations/icons/perk machines add 0 FX. A measured finding: any FX in `mod.ff` takes a slot even if the map already loads it (Der Riese overflowed with 14 stock FX). Build FAILS if linked `mod.ff` carries FX outside a recorded baseline set (`--mod-ff-fx`).
- Other hard limits respected: 127 registered weapons, 1,600 loaded sounds, 31 per-client HUD elements, cross-file reference table (MAX_PRECACHE-style; modules pass function-pointer APIs instead of cross-file calls), no `foreach` in WaW 1.7 GSC (enforced by lint).
- **Asset closure audit**: every animtree/xanim/weapon/material/xmodel/LoadFX reference in staged scripts and menus must resolve to mod assets or the stock zones of every map that loads the script.
- **Custom art assets** (generated in code by `scripts/generate_bz_weapon_models.py`, no hand-modelling needed): **36 custom XMODELs** (weapon/world models, projectiles, 4 kiosks, Cluster, Bowie wall model, 12 PaP finish models, Companion rig) **+ 12 Perk Machine XMODELs** (`bz_vending_*`) = **48**; **76** custom materials; **26** HUD icons. Plus 18 `bz_*` weapon files in `mod.ff`.
- **Verification gate** (`python3 scripts/verify_e2e.py`): **14 default stages**: offline-tests, build-deploy, classic-gauntlet-smoke, solo-cycle1, solo-cycle2, coop-transition, team-wipe, hud-menus, perk-carryover, base-zombies-p1, -p2, -p3, bz-coop, enhanced-gauntlet. Optional 15th `bz-visual-tour` (36 screenshots). Separate stage 16 `scenarios` (tiers `pr`/`nightly`). `--offline-only` for laptops without Steam/Proton. Flags: `--skip-build`, `--only`, `--scenario`, `--continue-on-error`, `--json-report`. Runs real `CoDWaW.exe` headless under Xvfb/xfwm4 with xdotool/XTest real input.
- **Live scenarios**: **122** registered (`python3 scripts/run_scenarios.py --list`): 30 tagged `pr`+`nightly`, 92 `nightly` only; 144 `.py` files in `tests/scenarios/` incl. helpers. Includes a 12-boot 4-map x 3-mode matrix with real held F and real clicks, class-persistence per Class, wallbuy-per-map, roguelite spot surveys, world-state revisit/wipe, box union, companion pack gates. Failed scenarios retry once on a fresh boot; passing on retry is reported as FLAKY. Evidence bundles per scenario (console log, frames, HTML contact sheet).
- **Offline tests**: **1,550** `def test_` functions across **69** files in `tests/` (unittest; `grep -rc "def test_" tests`). Backed by a GSC simulator (`tests/waw_sim`: parser, runtime, domains, lints) that executes the real `.gsc` offline. See Tests-run note at bottom for pass result.
- **Harness**: `scripts/waw_harness/` (bridge, input, capture, oracles, coop, frontend, lease, win_client...) + test-only agent `_bzt_agent.gsc` (F11 bridge: Arrange via script, Act via real XTest input, Probe + frame capture). Shrinking self-test: `_bz_selftest.gsc` frozen by `tests/fixtures/bz_selftest_freeze.json` and may only shrink. Native Windows peer kit (`run_coop_peer_win.py`) for two-machine LAN scenarios; install fingerprints check co-op build parity. Structured telemetry `GAUNTLET_EVENT|...` and `BZ_EVENT|...` in `console.log`.
- **Council-locked art direction** (`docs/art/`, ADR-0007): "1945 Group 935 Field-Retrofitted Dieselpunk (Engine-Honest WaW 1.7)": opaque `model phong` + opaque `model unlit` only, <=4 material slots, <=3 emissive groups, brass <=10% (<=15% PaP), zero added FX; 6 handheld weapons in distinct hue sectors (>=24.5 deg apart); PaP tiers within +/-8 deg of own hue. **13 sheets** (01 lineup, 02 Acid, 03 Cryo, 04 Crossbow, 05 Boomerang, 06 Portal, 07 War Club, 08 Station Kiosks, 09 Arsenal/Traps, 10 PaP finishes + Companion, 11 HUD icons, 12 Playtest 2 perks/class, 13 War Club PaP [retired finish]). Council: **blind multi-model review, 3 rounds** each for Core (Sheets 1-8: 4/4/4/4 -> 8, 7, 6, 6 /10 at R3, "ready to lock") and Expansion (Sheets 9-11: R3 all four blocking seats 7/10, then V3.1 errata lock); 4 blocking seats + 1 non-blocking. Six blind rounds total (ADR-0007). Core v2.1, Expansion v3.1. Precedence rule: Hero design + written WaW-unit specs govern over illustrative paintovers.
- "Blind-judged model hill climbs": the only HILL CLIMB in the repo is the **menu** climb (s11, rubric-scored). Model/art quality was gated by the blind Council ledger above (`docs/art/COUNCIL_LEDGER*.md`). Do not claim a separate model hill-climb.
- Version: 0.10.0; 580 commits; ADRs: 6 system-wide + 12 Base Zombies + 4 Zombie Gauntlet = 22.

## 13. Retired (only here)

Sapper Class (traps, Station entry, art; ADR-0008) . Daredevil (renamed Assassin; lost jump/ground pound/slam/speed burst; ADR-0009) . PaP Knife, PaP Bowie, PaP War Club (-> Brawler; ADR-0011) . Blade Boomerang as primary/box gun/PaP target . Arsenal & Squad Station (-> Companion-only Squad Station) . Station sale + half-price ammo refill of Acid/Cryo/Crossbow . Classic Gauntlet / Enhanced Gauntlet as separate modes (ADR-0006) . Fixed chronological map order and Round-1 resets per map . Points-only carryover (ADR-0002) . 4-6 round Stage Span, 500 x round Points Floor (older docs) . Old prices Class 5,000 / Apex 8,000 / flat 5,000 Tier II . `bz_war_club_pap` finish (Sheet 13) . Stand-in as normal behaviour (fallback only).

## 14. Best one-liners (all verified above)

1. Zero custom FX. Der Riese stays at 329 of 400, and the build fails if any slip in.
2. Every gun from all four maps in every Mystery Box.
3. Four Stock Maps, one mod, four ways to play: Classic, Enhanced, Gauntlet, Roguelite.
4. Classic Mode is the untouched original: every feature gate is closed.
5. An endless run that shuffles all four maps and never repeats the last one first.
6. Stages last 5 to 8 rounds, and the exact Target Round is hidden.
7. Doors you opened, power you turned on: remembered for the whole Run.
8. Your guns, Pack-a-Punch, grenades, perks, Class and hired squad ride along to the next map.
9. Hire up to three AI Companions; upgrade each Rifle > SMG > LMG > a Ray Gun that fires like an MG42. 23,000 points for the full build.
10. Companions walk through you, shoot through you, and their kills pay you.
11. Look at a Companion, hold Use, and the whole squad changes orders: Fire at Will, Spare Crawlers, Hold Fire.
12. Four Classes at 7,000 points: Field Medic, Titan, Assassin, Broker. They survive downs, revives, bleed-outs and map changes.
13. A 440-health Titan with 2x damage once he stands still for 3 seconds.
14. Assassin: 5x headshots, walk through zombies, stab the one behind you.
15. Ten Standard perks (six new) each with a Tier II, plus five Apex perks at 10,000: 25 perk effects in total.
16. Acid Sprayer, Cryo Cannon (chains up to 16 zombies), Multi-Crossbow (three sticky bolts), Portal Grenade, Blade Boomerang (pierces 6), War Club (landing smash).
17. Slide: sprint, crouch, glide about 5 metres. Free for everyone.
18. Land a War Club swing out of a jump and hit in a full circle.
19. Gauntlet Roguelite: no perk station. Three random machines per map, 23 hand-surveyed spots; walk the map to power up.
20. Every perk machine in Roguelite is a repainted Speed Cola with the perk's name lettered on the front.
21. 26 hand-designed HUD icons, 48 custom 3D models, all generated by code and held to a Council-locked 1945 dieselpunk art bible.
22. 1,550 offline tests, 122 live in-engine scenarios, and a 14-stage gate that boots the real game under Xvfb with real keyboard and mouse input.
23. Menus climbed from 18-28 out of 50 to 45-47 out of 50 on a published rubric, one screenshot at a time.
24. Built for vanilla Steam 1.7: no DLLs, no patches, co-op with friends who only need the mod folder.
25. No cross-map weapon pool required: a gun carried from Nacht to Der Riese arrives as that map's own copy, upgrades intact.

## Tests-run note
I ran `python3 -m unittest discover -s tests` once; it exceeded 280 s and was killed, so a pass/fail total was NOT obtained. The 1,550 figure is a static count of `def test_` (unittest may run slightly different numbers, e.g. subTests). Do not claim 'all tests pass' from this file. The repo clone was left unmodified (pycache created by my runs was deleted).
