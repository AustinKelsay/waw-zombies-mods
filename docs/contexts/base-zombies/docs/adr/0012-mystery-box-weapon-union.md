---
status: accepted
date: 2026-12-06
---

# Every Stock Map's guns in every Mystery Box (Enhanced Mode and Zombie Gauntlet)

_Amends [ADR-0003](0003-zero-fx-weapon-wrappers-and-tactical-actionslot.md) (the zero-FX rule still holds for custom weapon wrappers and non-tesla imports; #310 permits only the explicit stock Wunderwaffe FX closure in `mod.ff`), Zombie Gauntlet [ADR-0003](../../../zombie-gauntlet/docs/adr/0003-weapon-carryover-by-gun-family.md) (stand-ins are now only a fallback), and system-wide [ADR-0002](../../../../adr/0002-points-only-cross-map-carryover.md) and [ADR-0004](../../../../adr/0004-perk-carryover-across-stages.md), which refused cross-map weapon assets for FX and weapon-limit reasons. This ADR measures those limits._

From the operator's 2026-12-06 co-op playtest: "add all weapons to all levels (via mystery box)". In Enhanced Mode and Zombie Gauntlet, the Mystery Box on each Stock Map now offers every gun family from all four maps' boxes and walls, plus the mod's special primaries (Acid Sprayer, Cryo Cannon, Multi-Crossbow). The Arsenal & Squad Station no longer sells those (workstream A), so the box is the only place to get them. The Blade Boomerang becomes a melee wall buy and leaves the box. Classic Mode keeps each map's stock box list, limits and odds: its stock chooser runs unchanged. It is not byte-for-byte stock, because `mod.ff` now also carries the union's weapon definitions, models and streamed Wunderwaffe aliases on every map; see "Which copy of a weapon a map runs" for what that may change and the live checks that settle it.

## Research

All numbers come from the installed stock 1.7 zones (`zone/english/*.ff`), the Mod Tools `raw/`, the retail `main/iw_*.iwd`, and `CoDWaW.exe`. The tools are in the PR description; the asset counts are reproducible with `scripts/box_weapons.py --report`, and `--mod-ff-fx` lists the FX a built `mod.ff` carries (the build fails on any outside the all-maps set). The limits below were then measured live in the clean-prefix release smoke.

### How a weapon reaches a map

- `PrecacheItem` only finds a weapon that some **loaded zone** carries as a weapon asset. A weapon file that exists only on disk or in `waw_gauntlet.iwd` is refused with `unknown item` (measured: the first clean-prefix smoke died on `zombie_type99_rifle` on Nacht and on `springfield` on Shi No Numa, although both files were in the `.iwd`). So every import is linked into `mod.ff` as a weapon asset, as the mod's own `bz_*` weapons already are. A map's own zone loads after `mod.ff` and keeps its own copy of a weapon both carry.
- Linking a weapon makes the linker pull in everything it names: view and world xmodels (their materials; the images stream from `main/iw_*.iwd`, including the Pack-a-Punch camo in `iw_26.iwd`), view xanims, HUD icons, and its FX with their sub-effects. Sound aliases stay names, resolved at run time against the loaded zones; a missing one is a silent shot.
- The engine also names HUD materials itself, which no weapon file names, so linking a weapon never pulls them in. The ammo counter is one: see "Engine-named HUD materials" below (#286).
- A weapon is only registered when something precaches it. Classic never precaches an import, so Classic registers nothing new (the assets still load with `mod.ff`).

### Engine limits (read from `CoDWaW.exe`)

| Limit | Value | Source |
|---|---|---|
| Registered (precached) weapons | 127 (index 0 is "none") | the `playerState` netfield table sends `weapon` in 7 bits |
| FX assets loaded | 400 | the asset pool size table in `.data` (`fx` = 400; `Exceeded limit of %d '%s' assets.`) |
| xmodel / xanim / material / image / techset assets | 1000 / 4096 / 2048 / 2400 / 4096 | same pool table |
| sound alias lists / loaded sounds | 16000 / 1600 | same pool table. **Measured:** 16 more loaded sounds (the Wunderwaffe's) overflowed Verruckt and Der Riese (`Exceeded limit of 1600 'loaded_sound' assets`, Classic included), so both have fewer than 16 left |
| weapon assets in zones | 256 | same pool table. `mod.ff` now links 32 (18 `bz_*`, 14 for the union) |

**FX: measured, not modelled.** A first model counted each map's load as the union of FX names across its zones (Der Riese: `common.ff` 132 + `nazi_zombie_factory.ff` 329, 91 shared, "371"), on the theory that a name two zones share takes one slot. The clean-prefix smoke refuted it for `mod.ff`: with the imports' stock FX linked in, Der Riese failed with `Exceeded limit of 400 'fx' assets`, and its overflow dump lists `weapon/muzzleflashes/fx_muz_ppsh_view` twice. An FX that `mod.ff` carries takes a slot even when the map's own zones load the same name. The original union therefore added **no FX at all**. Before #310 the headroom was bounded by what each map survived in the smoke:

| Map | FX `mod.ff` adds | Measured headroom over `main` | `loaded_sound` headroom over `main` |
|---|---|---|---|
| Nacht der Untoten | 0 | at least 39 (booted with 39 stock FX added) | at least 16 |
| Verruckt | 0 | at least 39 | **under 16** (16 loaded Wunderwaffe sounds overflowed) |
| Shi No Numa | 0 | at least 39 | at least 16 |
| Der Riese | 0 | **under 14** (14 stock FX added overflowed) | **under 16** |

### December 9 amendment (#310): native Wunderwaffe effects within the pools

The 2026-12-08 co-op playtest found the imported Wunderwaffe's sparks misleading on Nacht and Verruckt.
The stock weapon needs its electric projectile trail and two muzzle flashes; the server-side chain needs
`fx_zombie_tesla_bolt_secondary`, `fx_zombie_tesla_shock`, and `fx_zombie_tesla_shock_secondary`.
The shock links `fx_zombie_tesla_shock_ground` transitively. The approved list is precisely these seven
assets (`BOX_STOCK_FX`). The other imports and the custom zero-FX wrappers retain the existing policy.

Measured from the installed development copy's fastfiles with `python3 scripts/box_weapons.py --pool-counts`:
the FX name union is a lower bound, while the serialized FX entry sum is an upper bound (stock zones can
share assets). The lower bound must not be treated as exact runtime allocation. The old release's
`mod.ff` contains 0 FX and 3 loaded sounds; the candidate release contains 7 FX and the same 3 loaded
sounds. Loaded sounds are counted by inline `.wav\0RIFF` WAVE/XWMA records, excluding streamed aliases
and embedded music, reproducing the #281 measurements.

| Map | Stock FX names / zone entries | Allocated FX bound before → after | Loaded sounds before → after (of 1,600) |
|---|---:|---:|---:|
| Nacht | 306 / 323 | 306–323 → 313–330 | 1,264 → 1,264 |
| Verruckt | 338 / 355 | 338–355 → 345–362 | 1,590 → 1,590 |
| Shi No Numa | 336 / 434 | 336–361 → 343–368 (prior ≥39 spare) | 1,472 → 1,472 |
| Der Riese | 371 / 462 | 387–393 → 394–400 (14 failed; 7 booted) | 1,588 → 1,588 |

Even counting **all** stock-zone entries on Nacht and Verruckt, the new closure leaves at least 70 and
38 FX slots respectively. One global fastfile loads on every map, including Classic, so native-map
boots matter as much as early-map visual checks. The post-link gate checks both the exact FX names and
the serialized FX count (an unrecognized/custom dependency cannot silently take a slot); the loaded-sound
budget audit counts the linked inline wavs and rejects a stock map total above 1,600. The pre-link
`zero_fx` audit continues to reject any explicit FX entry outside the seven names, and the linker still
clears other imported weapons' non-common FX.

**Live verification (2026-12-09).** The test build has the same seven FX and three loaded sounds
as the release profile. `tesla_fx_gauntlet_prototype` (Nacht) and `tesla_fx_enhanced_asylum` (Verruckt)
passed with real trigger input, `BOX_TESLA_CHAIN hit=3`, no missing imported FX or fatal console line,
and all arranged targets killed. Frames are in the local evidence bundles under
`.smoke_logs/scenarios/tesla_fx_gauntlet_prototype/20261209T162603Z-2425320-d6f2870fc335/frames/`
(`shot_1_02.png` firing, `shot_2_08.png` bolt, `shot_2_10.png` shock) and
`.smoke_logs/scenarios/tesla_fx_enhanced_asylum/20261209T165643Z-2453538-1e99351406b7/frames/`
(`shot_1_03.png` bolt, `shot_1_04.png` shock). The initial Verruckt test in Gauntlet Prep hit a stock
power-up counter initialization error on the artificially spawned victims before Round 1; the
Enhanced scenario waits for Round 1 and verifies arranged positions instead. Classic Der Riese
`tesla_sounds_classic_factory` and Shi No Numa `tesla_sounds_classic_sumpf` both passed, including reload
and all 18 sound aliases, with no pool overflow.
This brackets Der Riese's stock FX count at 387–393 from the earlier 14-FX overflow and the current
7-FX pass; exact runtime allocations remain unreported by this engine.

**Remaining surface-impact gap.** The stock `tesla_gun` uses `impactType=tank_shell`. Shi No Numa
and Der Riese override that type in their map impact tables (`sumpf_impacts.csv`, `factory_impacts.csv`) with
the tesla default/wood/water effects; Nacht and Verruckt have no such table and inherit
`iw_impacts.csv`'s tank effects. The live frames on both early maps show a blue firing flash and real travelling
chain/shock, but also an orange tank flash on impact with a missing `rocket_dirt` sound alias.
Adding the tesla surface FX alone would not change that table lookup. Changing the shared table or
weapon type globally risks changing native maps and Classic; a separate early-map weapon clone would
need new name/family, HUD counter, and carryover verification (see the rejected clone option below).
This amendment fixes the chain and projectile/muzzle FX, not the engine's map-specific surface impact.

**Other Wonder Weapons (source audit).** Ray Gun is native to all four maps; it uses its stock FX and has
no box import. The Acid Sprayer, Cryo Cannon and Multi-Crossbow are mod designs, not imports of another
map's weapon. Acid uses a green flametable, stock power-up/zapper light for the puddle and Ray Gun impact
for splash. Cryo uses native tesla secondary shock on Shi No Numa/Der Riese, stock electrical short on
the early maps, water spray and the power-up wave (or water spray) for shatter. Multi-Crossbow uses Betty
or Molotov explosions (then Ray Gun impact or rise burst as fallbacks), and stock electrical short for
the trail. These borrowed effects are deliberately left in place; there is no existing native alternate
asset set for the custom weapons, and making new ones would consume the remaining shared pool. The
early-map tesla port keeps its own keys so Cryo's resolver does not change.

**#288, not fixed:** the earlier investigation demonstrated orange world fire from the engine's flame
weapon type on certain surfaces/angles (`misc/fx_fire_fthrow_vert_short` and Fire Manager), not the
mod's flametable or splash FX. It persists with scripted Acid FX disabled and without zombies. Alternate
global fire settings either crash or change Classic's flamethrower. Switching out of the gas weapon
type would remove the stream itself; shortening reach changes gameplay and still leaves wall flares.
No cheap, safe fix exists in this amendment. Known-red hue checks remain, and the release's documented
limitation stays.

Registered weapons (the 127 cap): the union precaches 5 more on Nacht, 4 on Verruckt, 4 on Shi No Numa and 8 on Der Riese (the imports and Der Riese's three `_upgraded` guns), in Enhanced Mode and Gauntlet only; no map hit a weapon limit in the smoke or the scenarios. Weapon assets in `mod.ff`: 18 `bz_*` plus 14 linked (11 imports and the BAR bipod's three mounted weapdefs), of a 256 pool.

### December 11 amendment (#398): Monkey Bombs on every map

The operator decided (#383, Design Question 4) to port Monkey Bombs to Nacht, Verruckt and Shi No Numa,
so Gauntlet carryover hands them out there instead of parking them. They are **equipment, not box guns**:
Enhanced Mode and Zombie Gauntlet precache and register `zombie_cymbal_monkey` on the three maps with
`is_in_box` false (`maps\_bz_box`, `bz_box_equipment_rows`). Classic precaches and registers nothing; it still
loads the assets with `mod.ff`. Der Riese keeps its own weapon copy and its own stock scripts.

**What the port needs (measured against the stock 1.7 zones, `box_weapons.py --report`).** The three maps lack the same
set; Der Riese has all of it.

| Asset | Each port map lacks | How it ships | Pool cost |
|---|---|---|---|
| Weapon | `zombie_cymbal_monkey` | linked zero-FX copy (its `projExplosionEffect`, the satchel blast, is Der Riese-only, so it is cleared and the grenade-type explosion draws the frag grenade's native `grenadeexp_*` impact effects) | `mod.ff` weapon assets 27 -> 28 of 256; one more registered weapon on Nacht, Verruckt and Shi No Numa in Enhanced and Gauntlet (127 cap) |
| xmodels | `viewmodel_zombie_cymbal_monkey`, `weapon_zombie_monkey_bomb` | `mod.csv` | +2 in `mod.ff` (stock maps load 272-354 of 1,000) |
| xanims | the three viewmodel anims and `o_monkey_bomb` (the cymbal clap) | `mod.csv` | +4 of 4,096 |
| HUD material | `hud_icon_monkey` | `mod.csv` | +1 |
| Animtree | `zombie_cymbal_monkey` | `mod.csv` rawfile; the Mod Tools `raw/` copy is a bad extract (the 13-byte tree, a NUL, then 4.8 KB of zone), so the clean tree is staged and overlays `raw/` for the link | none |
| FX | `maps/zombie/fx_zombie_monkey_light` (`monkey_glow`; no sub-effects) | **not shipped**: it overflowed Der Riese live (below) | none: the landed monkey does not glow off Der Riese |
| Sound aliases | 46 (weapon sounds and notetracks, the 28 `monkey_land_<surface>` bounce variants, the song, explosion vox and zombie groans, and two secondaries) | `soundaliases/bz_monkey.csv` (built from the stock `dlc_share.csv`, `dlc2_share.csv`, `weapons.csv` rows) | 61 wavs **streamed** from `waw_gauntlet.iwd`, cut to their RIFF length; `monkey_song`'s 3 wavs are WMA, which the engine never streams, so it stays **loaded**: +3 `loaded_sound` on all four maps. Five WMA variant rows (two zombie ambients, two monkey groans, one raise vox) are dropped; each alias keeps its other variants |

Not shipped: `satchel_click`, `satchel_click_plr` and the `satchel_detonate_plr` notetrack, which the weapon names but
never plays (it has no detonator; the Mod Tools have no `satchel_detonator.wav`), and Der Riese's furnace Easter-egg
audio (`monkey_scream_vox`, `sam_furnace_*`).

**Der Riese's FX pool is full: measured 2026-12-11.** With the glow linked (8 FX in `mod.ff`), Der Riese refused to boot
in Gauntlet with `Exceeded limit of 400 'fx' assets` (`equipment_gauntlet_monkey`). Without it (7 FX) the same scenario
and Classic `matrix_classic_factory` boot. That closes the bracket above: Der Riese's stock zones take exactly **393**
slots, and the seven tesla FX fill it to **400 of 400**. `mod.ff` has no FX slot left for any map, since every FX it
carries also lands on Der Riese. The glow is therefore not shipped. The three port maps load no FX that looks like
it (the closest native ones all four maps share are the power-up glow and the Molotov's napalm light). Using one of
those, or freeing a slot, is an operator decision.

**Budgets before -> after (`python3 scripts/box_weapons.py --pool-counts`, the release build's audits).**

| Map | FX allocation | `loaded_sound` (of 1,600) |
|---|---:|---:|
| Nacht | 313-330 (unchanged) | 1,264 -> 1,267 |
| Verruckt | 345-362 (unchanged) | 1,590 -> 1,593 |
| Shi No Numa | 343-368 (unchanged) | 1,472 -> 1,475 |
| Der Riese | **400 of 400** (393 stock + 7; unchanged) | 1,588 -> 1,591 |

**Script.** `maps\_bz_monkey` ports Der Riese's throw watcher (model, clap, song, explosion vox, zombie groans; no glow)
and the point-of-interest code from Der Riese's `_zombiemode_utility`. `build_mod.inject_monkey_poi_spawner_hooks`
makes Der Riese's three spawner edits in each port map's staged `_zombiemode_spawner`: `find_flesh()` asks for a lure
before it picks a player and keeps it as `self.enemyoverride`, `zombie_pathing()` hands back a spot the zombie cannot
reach, and `zombie_follow_enemy()` walks to the spot facing the monkey with `ignoreall` set (and gives it back only to
a zombie the lure took it from). The spawner reaches the port only through `level.bz_monkey_poi_fn` and
`level.bz_monkey_invalidate_fn`; without them every branch is stock. The module has no cross-file reference, and only
the level script's gated `bz_late_compiled_init()` names it, so its mod-only animtree registers after every stock one
(#123). Script references in `_bz_*` stay 497 of 499. Gauntlet carryover gives it through
`level.gauntlet_give_monkeys_fn`, as on Der Riese. The stock copy's `monitor_zombie_groans` error (Playtest 6,
`_zombiemode_cymbal_monkey.gsc:217`) is guarded in the port; Der Riese's own copy is unchanged.

**Live verification (2026-12-11, test build).** `equipment_gauntlet_monkey_lure_prototype`, `_asylum` and `_sumpf`
pass. Each throws a carried Monkey Bomb at round 16 once a zombie has reached the player, and `MONKEY_LURE` reports
19, 1 and 13 zombies drawn, with no script error. `equipment_gauntlet_monkey` (Der Riese, Gauntlet) and
`matrix_classic_factory` (Der Riese, Classic) boot and pass.

Not in this amendment: Monkey Bombs in the box off Der Riese (the stock give on those maps would treat it as a
primary) and any other source there. They arrive by Gauntlet carryover only.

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
| `pp` PPSh-41 | imp `zombie_ppsh` | `ppsh` | `zombie_ppsh` | `zombie_ppsh` | `zombie_ppsh_upgraded` |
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
| Cymbal Monkey (equipment, #398) | imp, not in the box | imp, not in the box | imp, not in the box | `zombie_cymbal_monkey` | none |

Not in the union: the starting M1911 (`zombie_colt`, never a box gun in stock), grenades, Molotovs and Bouncing Betties (wall equipment; each map keeps its stock box and walls for these).

### What each import needs on its map

From each weapon file's fields against the map's stock zones (`scripts/box_weapons.py --report`). "Sounds" are the weapon's own aliases; notetrack aliases follow the weapon. Since every import is now linked into `mod.ff` (above), every map receives all of them; this table is what each map would otherwise lack.

| Map | Imports | Missing xmodels | xanims | HUD icons | FX | Sound aliases |
|---|---|---|---|---|---|---|
| Nacht | Type 99, Type 100, PPSh, BAR bipod, Wunderwaffe | 10 | 55 | 3 | PPSh, Type 99 and Wunderwaffe weapon FX, tesla chain FX | Wunderwaffe fire, projectile, reload |
| Verruckt | Type 99, Type 100, Scoped Kar98k, Wunderwaffe | 6 | 38 | 2 | Type 99 and Wunderwaffe weapon FX, tesla chain FX | as Nacht |
| Shi No Numa | Kar98k, Springfield, Scoped Kar98k, BAR bipod | 7 | 23 | 1 | Springfield / BAR bipod rifle flash | 0 |
| Der Riese | Springfield, Scoped Kar98k (+PaP), Type 99 (+PaP), Sawed-Off (+PaP), BAR bipod | 17 | 38 | 2 | Type 99 flash, rifle flash | 0 |

Original union shipped in `mod.ff`: 14 linked **zero-FX** weapon copies (every import but `kar98k`, which Shi No Numa's own zone carries, plus the BAR bipod's `_stand`, `_crouch` and `_prone` mounted weapdefs, without which a map refuses the gun), 23 xmodels, 78 xanims, 4 HUD icons, the Wunderwaffe's ammo-counter material (`ammo_counter_tesla`, #286), **no FX**, and the Wunderwaffe's 18 aliases: 15 as **streamed** sounds whose wavs ship in `waw_gauntlet.iwd` under `sound/` (16 loaded sounds overflowed the 1600 pool, above), and the 3 whose only wav is WMA as loaded sounds in `mod.ff`, every wav cut to its RIFF length (see "Streamed wavs" below). Every one is a stock asset already in the Mod Tools `raw/` (DLC assets included); nothing is custom. The FX table above is what each map lacked at the original decision. #310 adds only the seven tesla FX listed above.

### Per-map script dependencies

- **Wunderwaffe on Nacht and Verruckt.** The chain lives in `_zombiemode_tesla.gsc`, which only Shi No Numa and Der Riese load, and their spawner calls it from `zombie_damage()`. Nacht and Verruckt have neither the script, its FX keys, nor the `ai_zombie_tesla_death_*` animations in their `generic_human` tree. `maps\_bz_box` runs a port of the stock chain on those two maps from the shared actor-damage hook: the same constants (5 arcs, 20 kills, 300u radius decaying 20u per hop, 0.5 s arc travel, the 4-per-frame death choke), native stock bolt, primary and secondary shock FX (#310, `BOX_CHAIN_FX`, under the port's own `bz_box_tesla_*` keys; previously stock electrical stand-ins), and a lethal `DoDamage`. Zombies die with the ordinary death animation instead of the tesla one (the animations need the map's animtree). The view-model tube glow is client script (`_zombiemode_tesla.csc`) and does not run there. Self-shock (`tesla_pvp_thread`) does not exist on those maps, so firing at your feet does not hurt.
- **Flamethrower.** Precached by all four maps (`m2_flamethrower_zombie` is in every stock box), and each map's own spawner runs the burn (`zombie_flame_damage`). Nothing to ship.
- **Nacht** has no `_zombiemode_perks` and no Pack-a-Punch machine. Its guns are Pack-a-Punched at the mod's Pack-a-Punch Station, as before.
- **Cymbal Monkey.** Its whole effect is Der Riese's point-of-interest zombie AI (`create_zombie_point_of_interest` in Der Riese's `_zombiemode_utility` and the matching `find_flesh()`); the other maps' spawners have no such hook. This was a script dependency, not an engine limit. Ported to the other three maps by the December 11 amendment (#398) below.

### Streamed wavs (#281)

The Mod Tools `raw/sound` copies of the Wunderwaffe wavs are not shippable as they are. Every one of the 18 files its 18 aliases name (17 under `SFX/Weapon/tesla/`, and `belch_00.wav`, which `tesla_to_idle` plays) carries junk after a whole RIFF body: 7 bytes of `0xFF`, or a 223- or 244-byte tail (both `wpn_tesla_flux_l` files, `wpn_tesla_flux_r` at the folder root, `wpn_tesla_fire_st_Lst`, `wpn_tesla_fire_st_r`). The engine refuses a streamed wav whose size disagrees with its header and prints `Error: ### Invalid file (incorrect length) <path>` (with `developer 0` too); the sound does not play. This was found in the 2026-12-07 co-op playtest on Shi No Numa in Gauntlet (11 files, every one that played on the host), and reproduced live on Gauntlet Nacht and **Classic Der Riese** with the shipped build. So `mod.ff`'s streamed aliases shadow a native map's own loaded aliases of the same name, Classic included: S5's fallback ("rename the streamed aliases and point only the link copy at them") would not help, because every map runs the `.iwd` copy of `tesla_gun` (measured above), which names the stock aliases. The fix is to make the shipped aliases right, so the shadowing plays the same stock alias rows and audio.

- **The trim.** The retail `main/iw_*.iwd` show what the engine streams: every wav a streamed alias names is MS-ADPCM (16,800+, sample rates such as 44,166 Hz, a `PRIV` chunk before `data`) or PCM, in a `WAVE` form. Each ends exactly at its RIFF length (the 144 exceptions are padded to a 2,048-byte multiple), its chunks end at the RIFF end, and its `data` chunk is whole blocks. The Mod Tools wavs match that shape once the tail is cut, and the stock zones hold exactly that: Shi No Numa's localized zone stores `tesla_clip_in.wav` as 7,074 bytes, the trimmed size. The retail iwds carry no copy of these wavs. So the build ships each RIFF body byte for byte, with no re-encode (`streamed_wav.trim_to_riff_length`).
- **Three stay loaded.** `wpn_tesla_fire_npc_last` and `wpn_tesla_proj_flux_left` / `_right` name WMA files (`XWMA` form, tag 0x161). The engine refused them as streamed sounds on all four maps even when trimmed, and the retail iwds never stream XWMA: all 90 of their XWMA files are loaded or unreferenced, and the stock zones load these three. They keep the stock row's empty type (loaded), and the linker puts them in `mod.ff`. `linker_pc` embeds a loaded wav as `raw/` holds it, junk tail included, so the trimmed copies overlay `raw/sound` for the link (under the `raw/ui` backup that survives a killed build).
- **Loaded-sound headroom.** Counting the `.wav` assets each map's zones load (`code_post_gfx`, `common`, the map, its localized zone): Nacht 1,261, Verruckt 1,587, Shi No Numa 1,469, Der Riese 1,585 of 1,600. That count fits the clean-prefix smoke that overflowed Verruckt and Der Riese with 16 more (1,603 and 1,601). The 3 loaded aliases leave 10 on Verruckt and 12 on Der Riese; any later loaded sound in `mod.ff` has to fit in that.
- **A missing secondary alias.** `wpn_tesla_proj_impact` names a secondary alias, `wpn_tesla_proj_flux_left` (whose own secondary is `_right`), that was never staged: Nacht printed `unable to find secondary alias 'wpn_tesla_proj_flux_left'`. Both are staged now (18 aliases), and the build refuses a staged row whose secondary or chain alias is not staged too.
- **Build gates.** The pre-link audit fails the build on any staged `sound/*.wav` whose size is not its RIFF length, whose chunks overrun, or whose format is not a streamed one (`build_audit.audit_streamed_sounds`).

### Engine-named HUD materials (#286)

On Gauntlet Nacht the console printed `Could not load material "ammo_counter_tesla"`. The import did not cause it. `CoDWaW.exe` registers its own HUD media by name at map start, and the line prints in a group with `nightvision_overlay_goggles`, `decode_characters` and the `killicon*` materials. The same group, `ammo_counter_tesla` included, is in a Classic Nacht log from 2026-11-29, before the union. The executable holds the six ammo-counter material names together (`ammo_counter_bullet`, `_beltbullet`, `_riflebullet`, `_rocket`, `_shotgunshell`, `_tesla`), and its ammo-counter code holds the string `tesla_gun` beside its `ammoCounterClip` errors. `tesla_gun`'s weapon file names none of them (`ammoCounterClip` is `Shotgun`, `hudIcon` is `hud_icon_double_barrel`).

- Every map's stock zones carry the five clip-type counters. Only Shi No Numa and Der Riese carry `ammo_counter_tesla`, so the Wunderwaffe imported to Nacht and Verruckt had no counter material.
- `mod.ff` now carries `ammo_counter_tesla` (`box_weapons.BOX_MATERIALS`): one material, whose one image (`images/ammo_counter_tesla.iwi`, 156 bytes) streams from the retail `main/iw_24.iwd`. No FX, no script reference. Like every `mod.ff` asset, it takes a slot on all four maps, in every mode: 1 of the 2,048 materials and 1 of the 2,400 images. On Shi No Numa and Der Riese, the map's own zone carries the same stock material.
- The closure audit missed it because it trusted the linker for every linked import. `audit_box_weapon_closure` now also checks, for every import on every importing map, the names an import resolves only at run time: the HUD materials the engine names for it (`box_weapons.engine_materials`: the five clip-type counters for any `ammoCounterClip`, and `ammo_counter_tesla` for a `tesla_gun*` weapon) and every sound alias its weapon file plays, `notetrackSoundMap` aliases included. Each must be in `mod.csv`, in a staged alias file, or in that map's stock zones. Run against the installed zones before the fix, it failed on `tesla_gun` → `ammo_counter_tesla` on Nacht and Verruckt only. Every other import's counters and aliases resolve, 766 names in all. Its weapon-file parser now also reads `adsOverlayShader`, `adsOverlayShaderLowRes` and `modeIcon` (the Scoped Kar98k's scope overlays; the linker already carried them).
- **Measured (2026-12-08, `tesla_counter_<mode>_<map>`):** with the Wunderwaffe in hand, the counter draws three lit tesla pips at a full clip, none at an empty one, and three again after a real reload. This holds on Gauntlet Nacht and Verruckt and on Classic Shi No Numa and Der Riese (lit pixels in the pip band: 127/129/125/135 at a full clip, 0 empty). None of these runs printed `Could not load material "ammo_counter_tesla"`. A red control on Gauntlet Nacht, a build without the material, printed that line and drew three flat dark-teal placeholders with no lit pixel. The pre-link audit refuses that build: `box weapon tesla_gun on nazi_zombie_prototype: missing engine_material 'ammo_counter_tesla'`, and the same for Verruckt. `matrix_classic_prototype`, `box_union_prototype` and `box_union_asylum` printed no `Exceeded limit` line.

## Decision

1. **One gun per family per map.** Each map's box offers its own copy of every family it has, plus one import for each family it lacks (table above). Both names of one gun would put the same gun in the box twice and cost about 25 more registered weapons per map, close to the 127 cap; the import is the copy whose assets are cheapest on that map (for example Shi No Numa gets the base `kar98k`, whose assets it already loads).
2. **Shipping, allowlisted FX.** `scripts/build_mod.py` stages each linked import as an FX-filtered copy (`clone_zero_fx_weapon_file`: every FX field not loaded on all four maps is cleared, except the three approved tesla weapon fields in `tesla_gun`, #310) and links it into `mod.ff` with the union's xmodels, xanims, HUD icons and a `bz_box_weapons` streamed sound alias file (wavs in the `.iwd`). `linker_pc` reads a stock weapon name from `raw/` ahead of the mod folder, and the retail names (`springfield`, `bar_bipod` and its mounts, `kar98k_scoped_zombie`) from the retail `main/iw_*.iwd` ahead of both, so for the link only the copies overlay `raw/weapons/sp` (under the existing overlay backup that survives a killed build, and accepts any `weapons/sp/<name>` so another branch's killed build still restores) and the retail ones also go into a `main/iw_zz_bz_box_link.iwd` that sorts last; both are removed after the link, and the next build removes a stale override `.iwd`. The link copies are built from the same text the `.iwd` ships (the ADR-0005 3x-`maxAmmo` file where one exists), so the two copies differ only in FX, and they live in a link-only folder (`<stage>/.bz_box_link/`): `waw_gauntlet.iwd` keeps the ADR-0005 `weapons/sp` files untouched. Before `mod.ff` is published, the build fails if it carries any FX outside `MOD_FF_FX_ALLOWLIST` (the seven stock tesla FX above, including the shock sub-effect), because every FX in `mod.ff` costs a slot on every map. Nacht imports Der Riese's `zombie_ppsh` rather than the retail `ppsh` for the same reason. The audits check every import's references per map (`audit_box_weapon_closure`). A linked import's weapon-file references are trusted to the linker, but the names it resolves only at run time (engine-named HUD materials and sound aliases) are checked for every import (#286). The pre-link zero-FX audit allows exactly `BOX_STOCK_FX` as explicit imports; other stock and custom FX are refused by the post-link allowlist, including an unidentifiable extra FX entry.
3. **Runtime, gated.** `maps\_bz_box` precaches the imports from a `pre_init` hook and registers them in `level.zombie_weapons` (and in `level.zombie_include_weapons` / `level.weapon_weighting_funcs` only where the map's stock scripts built those tables) from an `init` hook; both hooks are gated by `bz_enabled()` (Enhanced or Gauntlet). The init hook also sets `level.bz_box_choose_fn` and `level.bz_box_on_give_fn`. The build patches each map's `treasure_chest_ChooseRandomWeapon()` and `treasure_chest_ChooseWeightedRandomWeapon()` to ask `[[ level.bz_box_choose_fn ]]` first, and `treasure_chest_give_weapon()` to report through `[[ level.bz_box_on_give_fn ]]`. Classic never sets the pointers, so the stock list, stock limits and stock Ray Gun and Wunderwaffe odds stay. The teddy bear, box moves, the box cost hook and element ammo normalization are untouched: the chooser only returns a name.
4. **Weights (amended 2026-12-09, #308; starting tuning, expect to change after playtests).** A gun weighs its weight group:
   - 6: SMGs, assault rifles, LMGs, shotguns and pistols (Thompson, MP40, PPSh-41, Type 100, STG-44, FG42, BAR with and without bipod, MG42, .30 cal, the three shotguns, .357 Magnum);
   - 3: carbines, bolt-actions and snipers (M1 Carbine, Kar98k, Scoped Kar98k, Springfield, Arisaka, PTRS-41). The issue names none of the M1 Garand (with and without launcher), Gewehr 43, Panzerschreck, Flamethrower or Cymbal Monkey, so they keep 3 in this group;
   - 2: Acid Sprayer, Multi-Crossbow;
   - 1: Ray Gun, Wunderwaffe DG-2, Cryo Cannon.

   Before #308 every regular gun weighed 3 and the five Wonder Weapons weighed 1. A gun in no group weighs 3. Every name a Stock Map gives a gun is in exactly one group, pinned by `tests/test_bz_box.py` against `bz_box_weight` (`maps\_bz_box`) and `WEIGHT_GROUPS` (`scripts/box_weapons.py`). Guns a player already holds (any PaP tier) are skipped.
5. **Limits, squad-wide.** One Wunderwaffe and one Flamethrower at a time, counting every player's hands, a downed player's stored guns, any PaP tier, and a gun inside Der Riese's Pack-a-Punch machine. Stock "wall-only" limits (Gewehr 43, M1 Garand, Type 99 at 0 on Shi No Numa and Der Riese) are lifted, because wall guns are part of the union. The starting M1911 never comes from the box.
6. **Pack-a-Punch.** On Der Riese the three imports with a stock `_upgraded` weapon (Scoped Kar98k, Type 99, Sawed-Off) are registered with it, so the stock machine and the Pack-a-Punch Station give the real upgraded gun. Everywhere else, and for the Springfield and BAR bipod, the Station's scripted Pack-a-Punch applies, as for every other gun on those maps.
7. **Gauntlet carryover stays by family.** Every family is now registered on every map in Gauntlet, so a carried gun always comes back as that map's copy of the same gun, never a stand-in (`TestCarryoverWithBoxUnion`, live `stock_weapon_gauntlet_carryover`). The exact weapon name is not carried, because the maps still name one gun differently and both names cannot be registered everywhere (decision 1). Pack-a-Punch tiers carry as before; on Der Riese they become the real `_upgraded` gun. Stand-ins remain the fallback for a family a map cannot register.
8. **No new cross-file references.** WaW 1.7's `MAX_PRECACHE_ENTRIES` table is shared by every script a map loads (`docs/verification.md` measures Der Riese near 1,490 references), and the `_bz_*` modules sit at their 499 budget (`test_bz_hooks_cross_file_ref_budget_prevents_max_precache_entries`). `maps\_bz_hooks` hands `maps\_bz_box::bz_box_register()` a struct of its own function pointers (`bz_box_api()`), the patched stock scripts call level pointers, and the test seam publishes `level.bz_test_box_force_fn`. The box adds one reference and removes one (`maps\_bz_rules` lookups replaced), so the total stays 499.

## Which copy of a weapon a map runs

Three copies of one name can exist (the original zero-FX experiment below predates #310): the map's own zone (native guns), `mod.ff` (the zero-FX link copy, 3x `maxAmmo`), and `waw_gauntlet.iwd` (the ADR-0005 file: 3x `maxAmmo`, stock FX). What the code and docs establish:

- A weapon must be an asset in some loaded zone, or `PrecacheItem` refuses it (`unknown item`, measured live). An `.iwd` file alone is not enough.
- ADR-0005's 3x ammo works on every map, Classic included (hence its Classic clamp), and `stage_dlc_iwd_weapon_files` exists because DLC weapons showed the default model without their `.iwd` file. So under `fs_game` the engine reads a precached weapon's definition from the `.iwd` / disk, not from the zone that made it precachable (ADR-0005 model).
- `build_iwd`'s docstring records that a map's own fastfile loads after `mod.ff` and wins for duplicate rawfiles. Whether that also holds for weapon assets, and whether the `.iwd` file beats both, is not measured.

If the ADR-0005 model holds, every map runs the `.iwd` copy: native guns keep their stock FX and 3x ammo in every mode (Classic unchanged), and an import on a map that lacks its FX names FX the map never loaded, so it shows no muzzle flash, as designed. If instead the `mod.ff` copy wins on a map that has the gun natively, that map loses the gun's muzzle flash and shell ejects in every mode, Classic included. Affected guns: `zombie_ppsh`, `zombie_type100_smg` and `tesla_gun` on Shi No Numa and Der Riese; `springfield` on Nacht and Verruckt; `bar_bipod` on Verruckt; `kar98k_scoped_zombie` on Nacht. One name has to serve all four maps, because there is one `mod.ff`. The trade-off then is a native gun's flash on its own map versus an import existing at all. The fallback is a per-map name (a clone) for the imports, which ADR decision 1 avoided to keep Gauntlet carryover and Pack-a-Punch tables simple.

**Measured (2026-12-07, `box_copies_classic_*`, Classic Mode): the `mod.ff` zero-FX copy does not win on a gun's native map.**

| Map (Classic) | Linked native gun | `WeaponMaxAmmo` | Its flash peak | Unlinked control's peak | Wunderwaffe sound errors |
|---|---|---|---|---|---|
| Der Riese | `zombie_ppsh` | 1065 (3x; zone copy would be 355) | 3.73 | 3.60 (`zombie_thompson`) | none |
| Nacht | `springfield` (retail, via the `main/` override `.iwd`) | 150 (3x) | 5.81 | 3.05 (`thompson`) | - |
| Shi No Numa | `tesla_gun` | 45 (3x) | 26.63 | 8.56 (`zombie_thompson`) | none |

3x ammo plus a stock-size flash rules out both the map's zone copy (1x) and the zero-FX `mod.ff` copy (no flash): native guns run the ADR-0005 `.iwd` copy, as the ADR-0005 model says. Classic keeps its guns' flash and ammo. The box scenarios also read 3x `maxAmmo` on every import with an ADR-0005 file. The S5 line of this check ("with `developer 1`, the streamed `mod.ff` tesla aliases raised no sound error on Shi No Numa or Der Riese") was blind: its pattern did not match `Invalid file (incorrect length)`, the error every shipped wav raised (#281, "Streamed wavs" above). The pattern now matches it, and the `tesla_sounds_*` scenarios settle S5 (below). Audibility is still unmeasured, because the harness cannot hear.

**Live checks as designed (kept for re-runs):**

1. Classic Der Riese, `zombie_ppsh`: `probe weapons` reports `max` (`WeaponMaxAmmo` of the gun in hand). 1065 means the `.iwd` or the `mod.ff` copy; 355 means the zone copy. Then fire it and a control gun not linked into `mod.ff` (`zombie_thompson`) with an ffmpeg clip of the view. A muzzle flash on both means the zero-FX copy does not win (Classic intact). No flash on the PPSh only means the `mod.ff` copy wins: Classic regression, so take the per-map-name fallback.
2. The same on Classic Nacht with `springfield`, a retail name linked through the `main/` override `.iwd`.
3. Enhanced Nacht, imported `zombie_ppsh`: `max` 1065 and a clean console. The flash is expected to be missing.
4. Classic Shi No Numa and Der Riese, the Wunderwaffe (review S5). `mod.ff`'s 18 `tesla_*` / `wpn_tesla_*` aliases share names with the maps' own loaded aliases. With `developer 1` and `snd_drawInfo 1`, fire it and capture the console and the on-screen sound list. Pass: the aliases play from the map (loaded) or from the shipped wavs with no "missing"/"stream" error. Record which one plays. If the `mod.ff` aliases shadow the map's and stream late, the fallback is to rename the streamed aliases and point only the link copy of `tesla_gun` at them.

   **Measured (2026-12-08, #281):** the `mod.ff` aliases do shadow the map's own, Classic included (the shipped build's Classic Der Riese printed `Invalid file (incorrect length)` for 8 Wunderwaffe wavs as the gun was raised and fired), and the rename fallback cannot work, because every map runs the `.iwd` copy of `tesla_gun`, which names the stock aliases. With the wavs fixed ("Streamed wavs" above), `tesla_sounds_classic_sumpf`, `tesla_sounds_classic_factory` and `tesla_sounds_gauntlet_<map>` on all four maps fire the clip, reload, and play all 18 aliases with `developer 1` and print no sound error. Audibility needs an operator.

## Considered Options

- **Every weapon name on every map**: rejected; it doubles families in the box and pushes Nacht and Verruckt past 100 registered weapons before carryover precaches.
- **Per-map clones with remapped FX** (zero FX): rejected; a clone is a new weapon name (breaks carryover and PaP tables) and the Wunderwaffe chain still needs its FX.
- **Ship imports as `.iwd` weapon files only**: tried first; `PrecacheItem` refused them on Nacht and Shi No Numa (`unknown item`). Linking them into `mod.ff` is the only way a weapon a map's zones lack can be registered.
- **Wunderwaffe sounds as loaded sounds**: tried first; Verruckt and Der Riese overflowed the 1600 `loaded_sound` pool, Classic included. Streamed aliases take no slot. Leaving the gun silent on Nacht and Verruckt was the fallback. Only the three WMA ones are loaded (#281), because the engine streams no WMA.
- **Re-encoding the WMA wavs to streamed PCM or ADPCM**: rejected; the Python standard library has no WMA decoder, and a substitute wav would change the sound on Shi No Numa and Der Riese too, where the shipped aliases shadow the map's (#281).
- **Runtime-only, no build patch**: rejected; Nacht's chooser has no weights and ignores `is_in_box`, so the stock list could not be reweighted without replacing the chooser.

## Consequences

- `mod.ff` grows by the union's models, animations, weapon definitions and streamed aliases on every map, Classic included (they load but Classic registers none of the imports). It adds 7 approved tesla FX (#310), 3 loaded sounds (#281), and 1 material and 1 image for the Wunderwaffe's ammo counter (#286). Which copy a native gun runs is settled by the live checks above. The clean-prefix release smoke passes 8/8 (Classic and Gauntlet on all four maps, no missing asset).
- Other imported guns still have no muzzle flash or shell ejects on maps that lack the effects natively. On Nacht and Verruckt the Wunderwaffe now uses its real muzzle flash, projectile and chain bolt/shock, but zombies still use their ordinary death animation. The world-surface impact table is map-owned (the native maps map `tank_shell` to tesla surface FX); it is unchanged, as are tube glow and self-shock.
- The release `.iwd` now carries 15 streamed wav files for 15 of the Wunderwaffe's 18 aliases (14 tesla wavs and `belch_00.wav` for `tesla_to_idle`), each cut to its RIFF length; `mod.ff` loads the other 3 (WMA). The build fails on a staged wav the engine would refuse (#281). Because the shipped aliases shadow Shi No Numa's and Der Riese's own, those maps play the Wunderwaffe from these copies in every mode.
- Workstream A owns removing the special primaries from the Arsenal & Squad Station; this change only owns the box.
- Gauntlet tests that expected stand-ins now expect the map's own copy; one test keeps the stand-in fallback alive.
