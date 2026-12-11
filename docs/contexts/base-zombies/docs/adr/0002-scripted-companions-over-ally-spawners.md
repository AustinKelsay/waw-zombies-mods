---
status: accepted
---

# Scripted Combat Companions Over Imported Ally AI Spawners

In Track A (Phase 3), hireable Companions are implemented as scripted combat units (`script_model` + `SetContents(0)` collision bypass + smooth follow pathing + `MagicBullet` weapon firing) rather than importing campaign `actor_ally_*` AI spawners into `mod.ff`.

## Considered Options

- **Import campaign `actor_ally_*` spawners and animtrees**: Stock Nazi Zombies `.ff` archives contain zero friendly AI spawners (only melee zombie actors). Pulling campaign soldier animtrees, weapons, and FX into `mod.ff` risks exceeding WaW's 400-FX pool cap on Der Riese (329/400 FX baseline).
- **Clone stock zombie spawners with `team = "allies"`**: Stock zombie actors only carry melee zombie animscripts and cannot fire player-purchased guns.
- **Scripted `script_model` Combat Companions**: Zero FX/animtree budget bloat, guaranteed `SetContents(0)` walk-through and shoot-through behavior, deterministic owner-following, permanent weapon upgrades, automatic round respawn, and 100% owner point attribution across all four Stock Maps.

## Consequences

- Companions work identically across all four Stock Maps without risking Der Riese's 400-FX ceiling.
- Follow movement, target acquisition, damageability, and round respawn are governed by pure, testable GSC logic rather than unpredictable campaign AI nodes.
- Companions ship in Enhanced Mode (#117) and Zombie Gauntlet, where they carry over to the next Stage, and stay off in Classic Mode, see [ADR-0006](../../../../adr/0006-three-mode-architecture-and-unified-gauntlet.md). They use the maps' stock character models and wear the ADR-0007 `bz_companion_rig` field-relay pack on `j_spine4`.

## Amendment — 2026-12-04: squad orders and weapon firing

Owners issue one order to their whole squad by looking at one of their Companions, holding Use for 0.6 seconds, and releasing: Fire at Will, Spare Crawlers, then Hold Fire. This uses the existing Companion interaction and leaves stock Use actions such as revive and station interactions their priority, without adding a keybind or menu. Orders return to Fire at Will when the owner is downed or has no Companions; each Zombie Gauntlet Stage is a fresh map load, so it starts on Fire at Will.

Each weapon tier has its own shot cadence, clip or burst length, and rest timing, with reaction delay and a preference for a still-visible target. The profiles preserve the v0.9.6 average damage per second by tier while making each weapon's firing rhythm recognizable. Scripted shots and tracers originate at the attached weapon's `tag_flash` barrel when the muzzle path is clear; a blocked barrel holds fire. This keeps firing aligned with the visible weapon and prevents shots passing through nearby cover.

## Amendment — 2026-12-11: the Wonder tier looks and sounds like a Ray Gun (#390)

`MagicBullet()` still refuses projectile-class weapons, so a Wonder-tier shot is still the map's LMG bullet, which credits the owner, plus scripted impact and splash damage. It no longer draws that bullet's tracer. Each shot plays the stock `ray_gun`'s world muzzle flash (`weapon/muzzleflashes/fx_raygun_world`) and fire sound (`weap_rgun_fire`) at the barrel, and its impact burst (`misc/fx_exp_raygun_impact`) and impact sound (`weap_rgun_exp`) where the scripted damage lands. The cadence is the Ray Gun's: 0.35 s between shots (its 0.33 s fire time on the 50 ms server frame), a 20-round clip, then a 3 s reload with `gr_raygun_reload`. The impact (420) and splash (240) are retuned so damage per second stays about where it was: about 1,140 direct, against 1,130 before.

This relaxes "zero `LoadFX()`" for Companions. A Companion may load an effect that a stock weapon file names when every Stock Map's own zone already loads it for that weapon: `LoadFX()` then finds the loaded effect and takes no FX slot. Each such path must be in every Stock Map's stock zone inventory (`tests/fixtures/stock_map_assets.json`, checked by the build's asset-closure audit), and it never goes into `mod.ff`, where any FX takes a slot on every map. The Companion module loads exactly two, once, at pre_init. The sounds are the stock ray_gun's own aliases, which every map already loads.
