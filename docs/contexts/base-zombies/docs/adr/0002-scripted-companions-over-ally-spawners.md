---
status: accepted
---

# Scripted Combat Companions Over Imported Ally AI Spawners

In Track A (Phase 3), hireable Companions are implemented as scripted combat units (`script_model` + `SetContents(0)` collision bypass + smooth follow pathing + `MagicBullet` weapon firing) rather than importing campaign `actor_ally_*` AI spawners into `mod.ff`.

## Considered Options

- **Import campaign `actor_ally_*` spawners and animtrees**: Stock Nazi Zombies `.ff` archives contain zero friendly AI spawners (only melee zombie actors). Pulling campaign soldier animtrees, weapons, and FX into `mod.ff` risks exceeding WaW's 400-FX pool cap on Der Riese (329/400 FX baseline).
- **Clone stock zombie spawners with `team = "allies"`**: Stock zombie actors only carry melee zombie animscripts and cannot fire player-purchased guns.
- **Scripted `script_model` Combat Companions**: Zero FX/animtree budget bloat, guaranteed `SetContents(0)` walk-through and shoot-through behavior, deterministic owner-following, permanent weapon upgrades, automatic round respawn, and owner kill attribution across all four Stock Maps (points: see the 2026-12-11 amendment on misses and points).

## Consequences

- Companions work identically across all four Stock Maps without risking Der Riese's 400-FX ceiling.
- Follow movement, target acquisition, damageability, and round respawn are governed by pure, testable GSC logic rather than unpredictable campaign AI nodes.
- Companions ship in Enhanced Mode (#117) and Zombie Gauntlet, where they carry over to the next Stage, and stay off in Classic Mode, see [ADR-0006](../../../../adr/0006-three-mode-architecture-and-unified-gauntlet.md). They use the maps' stock character models and wear the ADR-0007 `bz_companion_rig` field-relay pack on `j_spine4`.

## Amendment — 2026-12-04: squad orders and weapon firing

Owners issue one order to their whole squad by looking at one of their Companions, holding Use for 0.6 seconds, and releasing: Fire at Will, Spare Crawlers, then Hold Fire. This uses the existing Companion interaction and leaves stock Use actions such as revive and station interactions their priority, without adding a keybind or menu. Orders return to Fire at Will when the owner is downed or has no Companions; each Zombie Gauntlet Stage is a fresh map load, so it starts on Fire at Will. The owner's HUD shows the squad and its order on one top-right line, `SQUAD 2: RIFLE SMG - FIRE AT WILL` (#407: one client HUD element; it was two lines).

Each weapon tier has its own shot cadence, clip or burst length, and rest timing, with reaction delay and a preference for a still-visible target. The profiles preserve the v0.9.6 average damage per second by tier while making each weapon's firing rhythm recognizable. Scripted shots and tracers originate at the attached weapon's `tag_flash` barrel when the muzzle path is clear; a blocked barrel holds fire. This keeps firing aligned with the visible weapon and prevents shots passing through nearby cover.

## Amendment — 2026-12-11: the Wonder tier looks and sounds like a Ray Gun (#390)

`MagicBullet()` still refuses projectile-class weapons, so a Wonder-tier shot is still the map's LMG bullet, which credits the owner, plus scripted impact and splash damage. It no longer draws that bullet's tracer. Each shot plays the stock `ray_gun`'s world muzzle flash (`weapon/muzzleflashes/fx_raygun_world`) and fire sound (`weap_rgun_fire`) at the barrel, and its impact burst (`misc/fx_exp_raygun_impact`) and impact sound (`weap_rgun_exp`) where the scripted damage lands. The cadence is the Ray Gun's: 0.35 s between shots (its 0.33 s fire time on the 50 ms server frame), a 20-round clip, then a 3 s reload with `gr_raygun_reload`. The impact (420) and splash (240) are retuned so damage per second stays about where it was: about 1,140 direct, against 1,130 before.

This relaxes "zero `LoadFX()`" for Companions. A Companion may load an effect that a stock weapon file names when every Stock Map's own zone already loads it for that weapon: `LoadFX()` then finds the loaded effect and takes no FX slot. Each such path must be in every Stock Map's stock zone inventory (`tests/fixtures/stock_map_assets.json`, checked by the build's asset-closure audit), and it never goes into `mod.ff`, where any FX takes a slot on every map. The Companion module loads exactly two, once, at pre_init. The sounds are the stock ray_gun's own aliases, which every map already loads.

## Amendment — 2026-12-11: Companions miss sometimes and pay no points (#396, #397)

**Misses (#396).** Companions no longer hit with every shot. Each shot rolls its tier's miss chance once, and the roll is kept until the shot is fired. A miss is aimed beside the target (36 units to a random side, then the other) or over its head (36 units above 72), on the first lane that is clear of walls and passes at least 22 units from every live zombie and Hellhound, the target included, out to 128 units past the aim point. With no such lane the shot is held. A crowd can close every lane for as long as it stands there (#399: a Ray Gun Companion on Verruckt held one miss for 29 seconds mid-clip), so a miss held for 500 ms is spent as a dud: the shot's tracer, or the Ray Gun's flash, sound and burst on the world, with no round fired, on the first lane clear of walls. A miss therefore deals no damage, and a Wonder-tier miss has no scripted impact or splash; its Ray Gun flash and sound still play, and its impact burst plays where the line first strikes the world. A shot that hits lands up to the tier's spread above or below the aim point and a third of it across the shot, replacing the old ±2 units of vertical jitter. (A full spread across put Verruckt Rifle rounds into the zombie's raised arms for part damage, live.) On a standing zombie the aim point is its animated lower spine (`J_SpineLower`), and the spread follows the spine, at most half way up to `J_SpineUpper` or down to `J_MainRoot` (#399). The old aim point, 44 units above the zombie's origin, left the body of a zombie that swayed, flinched or lunged: in the v0.14.0 release gate a Rifle shot that was not a miss sometimes dealt nothing or hit an arm, so the Rifle lost about a third of its damage on top of its misses. Hellhounds and crawlers are still aimed 20 units up, with the spread straight up or down. A miss still spends the shot, so damage per second falls by the miss rate. Rolled misses do not count toward `COMPANION_NO_HIT`. `COMPANION_FIRE` logs `miss=0|1`, the running `misses` and `debt` (below).

| Tier | Miss chance | Spread (units, up or down) | Damage per second, direct |
|---|---|---|---|
| Rifle | 20% | 3 | about 170 (175 on Shi No Numa and Der Riese), from 212–218 |
| SMG | 25% | 5 | about 225, from 300 |
| LMG | 30% | 6 | about 303, from 433 |
| Wonder | 20% | 3 | about 912 direct and 398 splash, from 1,140 and 497 |

The order still ranks Rifle < SMG < LMG < Wonder. The numbers live in each tier's spec in `_bz_rules.gsc` (`miss_pct`, `spread`), which `_bz_companions` already reads, so tuning them adds no cross-file reference.

**No points (#397, operator decision 2026-12-11).** Companions pay their owner no points at all: no stock hit points, no kill points, and no Elite bounty (Base Zombies ADR-0015). This replaces "100% owner point attribution". The owner stays the attacker of every `MagicBullet` and impact `DoDamage`, so a Companion's kill is still the owner's for the things that are not points: stock Power-up drops, an Elite's Power-up, Insta-Kill, the Volatile's burst, stats and kill counts. Insta-Kill, Double Points and Bonus Points are unchanged; Double Points only doubles awards that are paid.

The points are muted instead of the credit. `_bz_companions` brackets each blow (a bullet, a Wonder impact with its splash) with a flag on the owner, `bz_companion_blow`. While it is set, `bz_points_modify` in `_bz_hooks` (which every stock hit and kill award already passes through) pays nothing for a `damage`, `damage_ads` or `death` award and counts what it muted. When the blow returns, the hits and kills it dealt that were not muted are left on the owner as a debt. A bullet's hits and kills are counted on every zombie that lost health, not only its target, because a round can stop in a zombie in front of the target or pass through into one behind it, and stock pays the owner for those too (#399). The owner's next award of that kind within 250 ms pays the debt off. Live on Der Riese (`companion_points_factory`, 2026-12-11) this is the usual path: stock's hit award arrives after `MagicBullet` returns (94 of 113 hitting shots left a debt), and the kill award comes from the zombie's own death animscript later still, yet the owner's score never moved. The owner's own shots are never inside a blow, so the owner's own hit or kill in the same frame still pays. Every other award (repairs, Power-ups, Bonus Points, Station refunds) is paid as before. A Volatile that a Companion killed bursts as that Companion's blow too, so its burst kills pay nothing. These are field reads and level function pointers only: no cross-file reference.
