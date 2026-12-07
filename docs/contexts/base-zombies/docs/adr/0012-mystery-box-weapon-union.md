---
status: accepted
date: 2026-12-06
---

# Every Stock Map's guns in every Mystery Box (Enhanced Mode and Zombie Gauntlet)

_Amends [ADR-0003](0003-zero-fx-weapon-wrappers-and-tactical-actionslot.md) (zero added FX: twelve stock FX now ship in `mod.ff`), Zombie Gauntlet [ADR-0003](../../../zombie-gauntlet/docs/adr/0003-weapon-carryover-by-gun-family.md) (stand-ins are now only a fallback), and system-wide [ADR-0002](../../../../adr/0002-points-only-cross-map-carryover.md) and [ADR-0004](../../../../adr/0004-perk-carryover-across-stages.md), which refused cross-map weapon assets for FX and weapon-limit reasons. This ADR measures those limits._

From the operator's 2026-12-06 co-op playtest: "add all weapons to all levels (via mystery box)". In Enhanced Mode and Zombie Gauntlet, the Mystery Box on each Stock Map now offers every gun family from all four maps' boxes and walls, plus the mod's special primaries (Acid Sprayer, Cryo Cannon, Multi-Crossbow). The Arsenal & Squad Station no longer sells those (workstream A), so the box is the only place to get them. The Blade Boomerang becomes a melee wall buy and leaves the box. Classic Mode keeps each map's stock box, byte for byte.

## Research

All numbers come from the installed stock 1.7 zones (`zone/english/*.ff`), the Mod Tools `raw/`, the retail `main/iw_*.iwd`, and `CoDWaW.exe`. The tools are in the PR description; the asset counts are reproducible with `scripts/box_weapons.py`.

### How a weapon reaches a map

- With `fs_game` set, the engine reads every weapon **definition** from disk: `main/iw_*.iwd` for base-game guns and `waw_gauntlet.iwd` for the DLC guns we already ship (`stage_dlc_iwd_weapon_files`, ADR-0005). So every stock weapon file, `_upgraded` included, is already loadable on every map.
- What a definition **references** must be loaded by some zone: view and world xmodels (their materials and images; the images stream from `main/iw_*.iwd`, including the Pack-a-Punch camo in `iw_26.iwd`), view xanims, HUD icon materials, FX, and sound aliases. A missing one is a default model, a frozen viewmodel, an invisible effect or a silent shot.
- A weapon is only loaded when something precaches it. Classic never precaches an import, so Classic loads nothing new.

### Engine limits (read from `CoDWaW.exe`)

| Limit | Value | Source |
|---|---|---|
| Registered (precached) weapons | 127 (index 0 is "none") | the `playerState` netfield table sends `weapon` in 7 bits |
| FX assets loaded | 400 | the asset pool size table in `.data` (`fx` = 400; `Exceeded limit of %d '%s' assets.`) |
| xmodel / xanim / material / image / techset assets | 1000 / 4096 / 2048 / 2400 / 4096 | same pool table |
| sound alias lists / loaded sounds | 16000 / 1600 | same pool table |
| weapon assets in zones | 256 | same pool table (our definitions load from the `.iwd`, not zones) |

**FX count model.** Each zone's FX are listed top-level in its asset list (the token count of FX paths equals the asset-list `fx` count in every stock zone). Stock Der Riese loads `common.ff` (132 FX) and `nazi_zombie_factory.ff` (329 FX); 91 are in both. 132 + 329 = 461 would exceed 400, yet stock Der Riese loads, so a duplicate name across zones does not take a second pool slot. The real per-map load is the union of FX names across the zones it loads.

| Map | Stock FX (union of zones) | Added by this ADR | Total | Headroom | Worst case if duplicates did count |
|---|---|---|---|---|---|
| Nacht der Untoten | 306 | 12 | 318 | 82 | 318 |
| Verruckt | 338 | 7 | 345 | 55 | 350 |
| Shi No Numa | 336 | 0 | 336 | 64 | 348 |
| Der Riese | 371 | 0 | 371 | 29 | 383 |

The old "329/400 on Der Riese" figure is the map zone alone; the true stock load is 371. Even the worst case stays under 400 on every map.

### Inventory: every gun family on every Stock Map

Box and wall guns from each map's `include_weapons()`, its wall-buy entities, and its `_zombiemode_weapons` registration. One row is one gun; Nacht and Verruckt name it one way, Shi No Numa and Der Riese another (Gauntlet family codes, Zombie Gauntlet ADR-0003). "imp" marks a gun this ADR adds to that map's box. PaP = the stock `_upgraded` weapon (all are Der Riese guns).

| Family | Nacht | Verruckt | Shi No Numa | Der Riese | PaP variant |
|---|---|---|---|---|---|
| `sw` .357 Magnum | `sw_357` | `sw_357` | `sw_357` | `zombie_sw_357` | `zombie_sw_357_upgraded` |
| `k9` Kar98k | `kar98k` (wall) | `kar98k` (wall) | imp `kar98k` | `zombie_kar98k` (wall) | `zombie_kar98k_upgraded` |
| `sp` Springfield | `springfield` | `springfield` (wall) | imp `springfield` | imp `springfield` | none |
| `t9` Arisaka (Type 99) | imp `zombie_type99_rifle` | imp | `zombie_type99_rifle` (wall) | imp | `zombie_type99_rifle_upgraded` |
| `ks` Scoped Kar98k | `kar98k_scoped_zombie` (wall) | imp | imp | imp | `kar98k_scoped_zombie_upgraded` |
| `mc` M1 Carbine | `m1carbine` (wall) | `m1carbine` | `zombie_m1carbine` (wall) | `zombie_m1carbine` (wall) | `zombie_m1carbine_upgraded` |
| `mg` M1 Garand | `m1garand` | `m1garand` (wall) | `zombie_m1garand` (wall) | `zombie_m1garand` | `zombie_m1garand_upgraded` |
| `gl` M1 Garand + launcher | `m1garand_gl` | `m1garand_gl_zombie` | `m1garand_gl_zombie` | `m1garand_gl_zombie` | `m1garand_gl_zombie_upgraded` |
| `gw` Gewehr 43 | `gewehr43` | `gewehr43` (wall) | `zombie_gewehr43` (wall) | `zombie_gewehr43` (wall) | `zombie_gewehr43_upgraded` |
| `st` STG-44 | `stg44` | `stg44` (wall) | `zombie_stg44` (wall) | `zombie_stg44` (wall) | `zombie_stg44_upgraded` |
| `th` Thompson | `thompson` (wall) | `thompson` (wall) | `zombie_thompson` (wall) | `zombie_thompson` (wall) | `zombie_thompson_upgraded` |
| `mp` MP40 | `mp40` | `mp40` (wall) | `zombie_mp40` (wall) | `zombie_mp40` (wall) | `zombie_mp40_upgraded` |
| `t1` Type 100 | imp `zombie_type100_smg` | imp | `zombie_type100_smg` (wall) | `zombie_type100_smg` (wall) | `zombie_type100_smg_upgraded` |
| `pp` PPSh-41 | imp `ppsh` | `ppsh` | `zombie_ppsh` | `zombie_ppsh` | `zombie_ppsh_upgraded` |
| `pt` PTRS-41 | `ptrs41_zombie` | `ptrs41_zombie` | `ptrs41_zombie` | `ptrs41_zombie` | `ptrs41_zombie_upgraded` |
| `fl` Flamethrower | `m2_flamethrower_zombie` | same | same | same | `m2_flamethrower_zombie_upgraded` |
| `db` Double-Barrel | `doublebarrel` (wall) | `doublebarrel` (wall) | `zombie_doublebarrel` | `zombie_doublebarrel` (wall) | `zombie_doublebarrel_upgraded` |
| `ds` Sawed-Off | `doublebarrel_sawed_grip` (wall) | same (wall) | `zombie_doublebarrel_sawed` | imp `zombie_doublebarrel_sawed` | `zombie_doublebarrel_sawed_upgraded` |
| `sh` Trench Gun | `shotgun` (wall) | `shotgun` (wall) | `zombie_shotgun` (wall) | `zombie_shotgun` (wall) | `zombie_shotgun_upgraded` |
| `fg` FG42 | `fg42_bipod` | `fg42_bipod` | `zombie_fg42` | `zombie_fg42` (wall) | `zombie_fg42_upgraded` |
| `m4` MG42 | `mg42_bipod` | `mg42_bipod` | `zombie_mg42` | `zombie_mg42` | `zombie_mg42_upgraded` |
| `3c` Browning .30 cal | `30cal_bipod` | `30cal_bipod` | `zombie_30cal` | `zombie_30cal` | `zombie_30cal_upgraded` |
| `br` BAR | `bar` (wall) | `bar` | `zombie_bar` (wall) | `zombie_bar` | `zombie_bar_upgraded` |
| `bb` BAR with bipod | imp `bar_bipod` | `bar_bipod` (wall) | imp | imp | none |
| `pz` Panzerschreck | `panzerschrek` | `panzerschrek_zombie` | `panzerschrek_zombie` | `panzerschrek_zombie` | `panzerschrek_zombie_upgraded` |
| `rg` Ray Gun | `ray_gun` | `ray_gun` | `ray_gun` | `ray_gun` | `ray_gun_upgraded` |
| `tg` Wunderwaffe DG-2 | imp `tesla_gun` | imp | `tesla_gun` | `tesla_gun` | `tesla_gun_upgraded` |
| Cymbal Monkey (equipment) | not shipped | not shipped | not shipped | `zombie_cymbal_monkey` | none |

Not in the union: the starting M1911 (`zombie_colt`, never a box gun in stock), grenades, Molotovs and Bouncing Betties (wall equipment; each map keeps its stock box and walls for these).

### What each import needs on its map

From each weapon file's fields against the map's stock zones. "Sounds" are the weapon's own aliases; notetrack aliases follow the weapon.

| Map | Imports | Missing xmodels | xanims | HUD icons | FX | Sound aliases |
|---|---|---|---|---|---|---|
| Nacht | Type 99, Type 100, PPSh, BAR bipod, Wunderwaffe | 10 | 55 | 3 | 7 weapon + 5 chain (12 with one sub-effect) | Wunderwaffe fire, projectile, reload |
| Verruckt | Type 99, Type 100, Scoped Kar98k, Wunderwaffe | 6 | 38 | 2 | 3 weapon + 5 chain (7 new) | as Nacht |
| Shi No Numa | Kar98k, Springfield, Scoped Kar98k, BAR bipod | 7 | 23 | 1 | 0 | 0 |
| Der Riese | Springfield, Scoped Kar98k (+PaP), Type 99 (+PaP), Sawed-Off (+PaP), BAR bipod | 17 | 38 | 2 | 0 | 0 |

Union shipped in `mod.ff`: 23 xmodels, 78 xanims, 4 HUD icons, 12 stock FX, and the Wunderwaffe sound aliases. Every one is a stock asset already in the Mod Tools `raw/` (DLC assets included); nothing is custom.

### Per-map script dependencies

- **Wunderwaffe on Nacht and Verruckt.** The chain lives in `_zombiemode_tesla.gsc`, which only Shi No Numa and Der Riese load, and their spawner calls it from `zombie_damage()`. Nacht and Verruckt have neither the script, its FX keys, nor the `ai_zombie_tesla_death_*` animations in their `generic_human` tree. `maps\_bz_box` runs a port of the stock chain on those two maps from the shared actor-damage hook: the same constants (5 arcs, 20 kills, 300u radius decaying 20u per hop, 0.5 s arc travel, the 4-per-frame death choke), the same FX (`tesla_bolt`, `tesla_shock`, `tesla_shock_secondary`, `tesla_shock_eyes`, loaded from `mod.ff`), and a lethal `DoDamage`. Zombies die with the ordinary death animation instead of the tesla one (the animations need the map's animtree). The view-model tube glow is client script (`_zombiemode_tesla.csc`) and does not run there. Self-shock (`tesla_pvp_thread`) does not exist on those maps, so firing at your feet does not hurt.
- **Flamethrower.** Precached by all four maps (`m2_flamethrower_zombie` is in every stock box), and each map's own spawner runs the burn (`zombie_flame_damage`). Nothing to ship.
- **Nacht** has no `_zombiemode_perks` and no Pack-a-Punch machine. Its guns are Pack-a-Punched at the mod's Pack-a-Punch Station, as before.
- **Cymbal Monkey.** Not shipped off Der Riese. It is equipment, not a gun, and its whole effect is Der Riese's point-of-interest zombie AI (`create_zombie_point_of_interest` in Der Riese's `_zombiemode_utility` and the matching `find_flesh()`); the other maps' spawners have no such hook. This is a script dependency, not an engine limit, so it is listed as a known gap for the operator, not an exclusion. Gauntlet keeps parking it (Zombie Gauntlet ADR-0003).

## Decision

1. **One gun per family per map.** Each map's box offers its own copy of every family it has, plus one import for each family it lacks (table above). Both names of one gun would put the same gun in the box twice and cost about 25 more registered weapons per map, close to the 127 cap; the import is the copy whose assets are cheapest on that map (for example Shi No Numa gets the base `kar98k`, whose assets it already loads).
2. **Shipping.** `scripts/build_mod.py` adds the union assets (xmodel, xanim, material, the twelve FX, and a `bz_box_weapons` sound alias file) to the staged `mod.csv`. The build's asset audits now also check every box weapon's references per map (`audit_box_weapon_closure`), and the zero-FX audit accepts exactly the twelve FX listed in `scripts/box_weapons.py` (`BOX_STOCK_FX`), each a stock FX some Stock Map already loads.
3. **Runtime, gated.** `maps\_bz_box` precaches the imports in `bz_pre_init` and registers them in `level.zombie_weapons` and `level.zombie_include_weapons` in `bz_init`, only when `bz_enabled()` (Enhanced or Gauntlet). The build patches each map's `treasure_chest_ChooseRandomWeapon()` and `treasure_chest_ChooseWeightedRandomWeapon()` to ask `maps\_bz_box::bz_box_choose_weapon()` first when the gate is open. Classic never reaches it, so the stock list, stock limits and stock Ray Gun and Wunderwaffe odds stay.
4. **Weights.** Every regular gun weighs 3. Wonder Weapons weigh 1: Ray Gun, Wunderwaffe DG-2, Acid Sprayer, Cryo Cannon, Multi-Crossbow. Guns a player already holds (any PaP tier) are skipped.
5. **Limits, squad-wide.** One Wunderwaffe and one Flamethrower at a time, counting every player's hands, a downed player's stored guns, any PaP tier, and a gun inside Der Riese's Pack-a-Punch machine. Stock "wall-only" limits (Gewehr 43, M1 Garand, Type 99 at 0 on Shi No Numa and Der Riese) are lifted, because wall guns are part of the union. The starting M1911 never comes from the box.
6. **Pack-a-Punch.** On Der Riese the three imports with a stock `_upgraded` weapon (Scoped Kar98k, Type 99, Sawed-Off) are registered with it, so the stock machine and the Pack-a-Punch Station give the real upgraded gun. Everywhere else, and for the Springfield and BAR bipod, the Station's scripted Pack-a-Punch applies, as for every other gun on those maps.
7. **Gauntlet carryover stays by family.** Every family is now registered on every map in Gauntlet, so a carried gun always comes back as that map's copy of the same gun, never a stand-in. The exact weapon name is not carried, because the maps still name one gun differently and both names cannot be registered everywhere (decision 1). Pack-a-Punch tiers carry as before; on Der Riese they become the real `_upgraded` gun. Stand-ins remain the fallback for a family a map cannot register.

## Considered Options

- **Every weapon name on every map**: rejected; it doubles families in the box and pushes Nacht and Verruckt past 100 registered weapons before carryover precaches.
- **Per-map clones with remapped FX** (zero FX): rejected; a clone is a new weapon name (breaks carryover and PaP tables) and the Wunderwaffe chain still needs its FX.
- **Runtime-only, no build patch**: rejected; Nacht's chooser has no weights and ignores `is_in_box`, so the stock list could not be reweighted without replacing the chooser.

## Consequences

- `mod.ff` grows by the union assets on every map, Classic included (they load but nothing uses them). FX headroom per map is in the table above; live smoke measured zero FX-cap, missing-asset and script errors on all four maps (see the PR).
- Workstream A owns removing the special primaries from the Arsenal & Squad Station; this change only owns the box.
- Gauntlet tests that expected stand-ins now expect the map's own copy; one test keeps the stand-in fallback alive.
