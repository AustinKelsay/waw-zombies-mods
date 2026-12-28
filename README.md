# WaW Zombies Mods (`waw_gauntlet`)

Unified vanilla Steam 1.7 Call of Duty: World at War Nazi Zombies mod package and automated build/verification tooling offering **three clean modes** ([ADR-0006](docs/adr/0006-three-mode-architecture-and-unified-gauntlet.md)), plus the Gauntlet Roguelite variant of Zombie Gauntlet:
- **Classic Mode** (`gauntlet_enabled 0`, `bz_enabled 0`): Original rules on the four Stock Maps, with shared co-op pause support.
- **Enhanced Mode** (`gauntlet_enabled 0`, `bz_enabled 1`): Single-map Base Zombies enhancements (Perks Expansion, 4 Classes (Field Medic, Titan, Assassin, Broker), Pack-a-Punch Expansion, Elemental and Special Weapons with melee wall buys, Squad Companions) on any individual Stock Map.
- **Zombie Gauntlet** (`gauntlet_enabled 1`, implicitly enables Enhanced Mode): Enhanced Mode + choice of Start Map and endless per-Stage Next Map rolls with continuously escalating randomized 5–8 round Stages ([Gauntlet ADR-0001](docs/contexts/zombie-gauntlet/docs/adr/0001-shuffled-cycles-and-continuous-randomized-stage-bands.md)). Doors, debris, and power stay as the squad left them when a later Stage revisits a map ([Gauntlet ADR-0002](docs/contexts/zombie-gauntlet/docs/adr/0002-map-world-state-carryover-on-cycle-revisits.md)). Guns, their Pack-a-Punch, equipment and grenades carry over to the next Stage ([Gauntlet ADR-0003](docs/contexts/zombie-gauntlet/docs/adr/0003-weapon-carryover-by-gun-family.md)), and so do hired Companions with their weapon tiers.
- **Gauntlet Roguelite** (`gauntlet_enabled 1` + `gauntlet_roguelite 1`): Zombie Gauntlet with no Specialty Perk Station. Each map keeps its stock perk machines and rolls 3 random Perk Machines from the mod's perks (at most one Apex Perk, none from the previous Stage), each a reskinned perk machine at its own spot, so the squad walks the map to collect perks ([Gauntlet ADR-0004](docs/contexts/zombie-gauntlet/docs/adr/0004-gauntlet-roguelite-per-map-perk-machines.md)). Pick it from Solo (main menu or map list) or as mode 4 in Co-op setup.

**Co-op pause playtest (0.26.0)** — Press Esc in any mode. Play continues until everyone has opened the pause menu. Once everyone closes it, combat resumes after 1.5 seconds. Options and Quit close the pause menu. Solo uses WaW’s normal pause. The shared pause holds enemies and blocks player damage while the server keeps running. Projectiles, traps and some timers can continue. Two-player LAN verification is pending.

**Choose maps for a Run** — In Solo or Co-op Host Setup, click Included or Excluded beside each map before starting either Gauntlet mode. Choosing a Start Map includes it. If it’s the only map left, it repeats. To avoid Kino restarts, exclude Kino and start on an original map.

**[New in v0.30.0](https://github.com/AustinKelsay/waw-zombies-mods/releases/tag/v0.30.0)** — Zombie Gauntlet is straight survival with the full Perk Station. Both run modes keep Requisitions. After Apex Insurance pays out, you can renew it for 12,000 points. Overlapping Acid Sprayer pools from the same shooter share one damage tick per target every quarter second.

Stuck on scenery? Look straight up and hold Use for three seconds. You need a clear spot nearby where you stood recently. Recovery has a one-minute cooldown. Open **History** in the launcher for local scorecards.

**Launcher and updates** — Open **WaW-Zombies.cmd** in the Windows Friend Kit to choose a mode, host private co-op or check [Steam Online Friends](extras/kino/README.md#steam-online-friends). Install updates in one click with a SHA-256 check. Linux Steam sync is a separate, opt-in command with verified backups. On Kino, only Roguelite rolls Directives and Bounties from Stage 2.

**Optional Kino playtest** — [Set up A-Grand’s Kino](extras/kino/README.md) for Enhanced, Gauntlet and Roguelite on English Steam WaW 1.7. No T4M needed. The Windows Friend Kit includes the mod, launcher and Python. Each player installs the map separately. Solo runs switch seamlessly across all five maps with dedicated theater artwork, intact zombie models on Linux WineD3D, and no extra profile, vote, or briefing clicks. For the [private co-op playtest](extras/kino/README.md#host-and-join-with-one-invite), use Tailscale or a private LAN. Host sends one five-minute invite per friend. Keep Host and Join open for all five maps. WaW may miss LAN listings over Tailscale even after a successful invite. Guests reselect the host in WaW after each restart. Manual parties stay on Kino or the original four.

Gauntlet Roguelite rolls [Stage Directives](docs/playtest-guide.md#stage-directives) on every Stage after the first. Stage 1 has none, Stages 2–8 have one each, and Stage 9 onward combines two. The host can disable them with `gauntlet_directives 0` before loading a map.

From Stage 2, Roguelite gives the squad a [Bounty](docs/playtest-guide.md#bounties-and-requisitions) for points and Max Ammo. From Stage 5, spend points on Supply Drop, Adrenaline or Apex Insurance at the Squad Station.

In Roguelite, clearing a Stage earns each player a [Boon](docs/playtest-guide.md#boons). Choose during the next Prep. Your picks last until the Run ends.

Players: the **official player guide** (`WaW_Zombies_v<version>_Guide.pdf`, attached to every [release](https://github.com/AustinKelsay/waw-zombies-mods/releases)) explains every mode and feature in plain language; its source is [docs/guide/](docs/guide/README.md). The [playtest guide](docs/playtest-guide.md) covers what to test in the current batch and what is not verified live yet.

See [GLOSSARY.md](GLOSSARY.md) for canonical terminology, [docs/adr/](docs/adr/) for architectural decisions, and [docs/art/](docs/art/) for the Council-locked **North Star Art Direction** (Sheets 01–13 covering all custom 3D weapons, stations, PaP finishes, Phase 3 Companion rig, and 2D HUD icons).

## Prerequisites (`plebdev-ultra`)

- **Steam CoD:WaW (AppID `10090`, vanilla 1.7.1263)** installed at:
  `~/.local/share/Steam/steamapps/common/Call of Duty World at War`
- **Proton Experimental** installed at:
  `~/.local/share/Steam/steamapps/common/Proton - Experimental/proton`
- **Treyarch WaW Mod Tools build copy** + Wine/Proton build prefix + isolated playtest prefix at:
  - `~/Games/waw-zombies-dev/game` (Mod Tools + `bin/linker_pc.exe`)
  - `~/Games/waw-zombies-dev/compatdata` (linker/converter Proton prefix)
  - `~/Games/waw-zombies-dev/playtest` (isolated CoD:WaW playtest Proton prefix with an initialized profile)
- **Headless X11 tooling** for automated verification: `Xvfb`, `xfwm4`, and `xdotool` (or `python-xlib`) for the default 14-stage E2E gate (`bz-coop` / `enhanced-gauntlet`), plus ImageMagick's `import` when running the optional `--include-visual-tour` / `bz-visual-tour` screenshot stage (`python3` standard library otherwise; no extra pip packages required).

Environment overrides supported by `scripts/open_tool.sh`, `scripts/build_mod.py`, and `scripts/smoke_verify.py`:
`WAW_STEAM_ROOT`, `WAW_DEV_ROOT`, `WAW_PROTON`.

## Quick Start

### 1. Build and deploy `waw_gauntlet`

Compiles `dist/waw_gauntlet/mod.ff` via Treyarch's `linker_pc.exe` under Proton Experimental, packages `dist/waw_gauntlet/waw_gauntlet.iwd` (matching Treyarch Launcher's dual `mod.ff` + `<mod>.iwd` layout so stock map `.gsc` overrides take precedence over `<map>.ff`), and installs both into Steam's Proton prefix (`mods/waw_gauntlet/`):

```sh
python3 scripts/build_mod.py --deploy
```

Omit `--deploy` to build locally into `dist/waw_gauntlet/` without touching Steam's mods folder.

### 2. Automated in-engine smoke verification (all 4 stock maps)

Builds `mod.ff`, deploys it to the isolated playtest prefix (add `--deploy-steam` to also overwrite Steam's prefix, the copy you play from), launches real `CoDWaW.exe` under a headless `Xvfb` display for all four stock Nazi Zombies maps (`nazi_zombie_prototype`, `nazi_zombie_asylum`, `nazi_zombie_sumpf`, `nazi_zombie_factory`), and asserts each loads cleanly without 400-FX or script errors while emitting `GAUNTLET_EVENT|MOD_LOADED`:

```sh
python3 scripts/smoke_verify.py
```

Verify Classic Mode (`0`), Zombie Gauntlet (`1`) and Gauntlet Roguelite (`2`) boot cleanly:

```sh
python3 scripts/smoke_verify.py --modes 0 1 2
```

Per-map engine console logs are saved under `.smoke_logs/` (gitignored). The command exits `0` only if every assertion passes on every requested map.

### 3. Full end-to-end verification gate

Run the complete 14-stage default quality gate (offline contract tests, `mod.ff` + `waw_gauntlet.iwd` build/deploy, Classic & Gauntlet 4-map smoke, Solo Cycle 1/2+, Co-op transition, team wipe, HUD/menu checks, Perk Carryover, Base Zombies API self-tests, Base Zombies Co-op self-test, and unified Zombie Gauntlet carryover):

```sh
python3 scripts/verify_e2e.py
```

Add `--include-visual-tour` (requires ImageMagick `import`) to also run the optional 15th stage capturing the 4-map visual tour:

```sh
python3 scripts/verify_e2e.py --include-visual-tour
```

On dev laptops without Steam/Proton/WaW, run the offline suite only:

```sh
python3 scripts/verify_e2e.py --offline-only
```

See [docs/verification.md](docs/verification.md) for stage details, flags (`--skip-build`, `--only`, `--include-visual-tour`, `--visual-out-dir`, `--continue-on-error`, `--json-report`), log locations, and `plebdev-ultra` troubleshooting.

### 4. Manual Steam launch

Close World at War before rebuilding an active mod so the game reloads `mod.ff`. Then launch directly via Steam:

```sh
# Classic Mode (default: gauntlet_enabled 0, bz_enabled 0)
steam -applaunch 10090 +set fs_game mods/waw_gauntlet +map nazi_zombie_prototype

# Enhanced Mode on any single Stock Map
steam -applaunch 10090 +set fs_game mods/waw_gauntlet +set bz_enabled 1 +set bz_perks_enabled 1 +set bz_classes_enabled 1 +set bz_pap_enabled 1 +set bz_elements_enabled 1 +set bz_companions_enabled 1 +map nazi_zombie_factory

# Zombie Gauntlet (automatically enables Enhanced Mode + random Next Maps and continuous progression)
steam -applaunch 10090 +set fs_game mods/waw_gauntlet +set gauntlet_enabled 1 +map nazi_zombie_prototype
```

Or open **Mods** in the main menu, load `waw_gauntlet`, and start any stock Nazi Zombies map.

## Mod Layout & Architecture

- `mod/mod.csv`: Base fastfile manifest (scripts, menus, HUD materials, animations). `scripts/build_mod.py` adds the custom weapons and models at build time. Zero custom FX, to stay under WaW's 400-FX limit.
- `mod/maps/_gauntlet_log.gsc`: Structured engine telemetry logger emitting `GAUNTLET_EVENT|<TYPE>|<k1=v1;k2=v2;...>` lines into `console.log` (`+set logfile 2`).
- `mod/maps/_gauntlet_bootstrap.gsc`: Unified mode gate (`gauntlet_enabled`, defaulting to `0`) and pre/post `_zombiemode::main` hook seam.
- **Stock-safe 4-map hooking**: Each of the four stock Nazi Zombies maps ships its own era-specific `maps/_zombiemode.gsc` (Nacht der Untoten lacks perks/dogs/DLC3 scripts; Verrückt lacks DLC2/DLC3 scripts; Shi No Numa and Der Riese have distinct weapon/blocker scripts and local `waw_solo_fov()` patches). At build time, `scripts/build_mod.py` extracts each map's installed stock entry script (`maps/nazi_zombie_<map>.gsc`) from its `.ff` fastfile and injects minimal pre/post hooks around `maps\_zombiemode::main(...)`, leaving each map's stock/patched `_zombiemode.gsc` 100% intact in Classic Mode.

## Enhanced Mode economy

Prices live in `mod/maps/_bz_rules.gsc`. Station price readouts and wall-buy prompts use that catalog. The Class Altar also shows its fixed price in the header.

| Item | Where | Price |
|---|---|---|
| Class (any) | Class Altar | 7,000 |
| Apex Perk (any) | Specialty Perk Station | 10,000 |
| Perk Tier 2 | Specialty Perk Station | 2x that perk's Standard price |
| Pack-a-Punch, Double Pack-a-Punch | Pack-a-Punch Station (Der Riese: its machine) | 5,000 each |
| PaP Cluster Grenade | Pack-a-Punch Station (Der Riese: a wall buy, once Pack-a-Punch is linked) | 5,000 |
| Bowie Knife | Wall buy (Der Riese: its stock wall buy) | 3,000 |
| War Club, Blade Boomerang | Wall buy | 5,000 each |
| Portal Grenade | Wall buy | 5,000 |
| Acid Sprayer, Cryo Cannon, Multi-Crossbow | Mystery Box (no Station sells them) | box price |
| Companions | Squad Station | see below |

**Melee Slot.** You carry one melee weapon beside your guns, never in a primary weapon slot: the knife, the Bowie Knife, the War Club or the Blade Boomerang. Buying one from its wall replaces the one you had, and it stays with you through downs and Gauntlet Stages. The melee button swings the War Club, and throws the Blade Boomerang: it pierces up to six zombies, comes back, and never runs out; while it is in the air your melee is the knife. Every Stock Map has a wall buy for each melee weapon and the Portal Grenade, in separate areas along its doors ([ADR-0011](docs/contexts/base-zombies/docs/adr/0011-melee-wall-buys-brawler-perk-and-squad-station.md)).

**Brawler.** A Standard Perk for melee: every melee hit (knife, Bowie, War Club smash and cleave, the landing smash, Assassin Backstab, Blade Boomerang) does 1.5x damage; Brawler II does 2.5x and turns the War Club swing into the heavy smash (wider cone, 168u radius, harder knockback). It replaced the PaP Knife, PaP Bowie and PaP War Club.

**War Club landing smash.** Swing the War Club as you land a jump, or press it in the air and let it land, and the swing hits all the way around you (not just in front) at 1.25x the normal radius: 140 units, or 210 with Brawler II. Damage and knockback are the same as a normal swing. A swing pressed up to 250 ms after touching down counts. Standing on flat ground never triggers it, and a swing in the air that does not land within 2 s is a normal frontal swing.

Companions (Enhanced Mode and Zombie Gauntlet; off in Classic Mode) cost 5,000 to hire with a Rifle, 23,000 in all for a maxed one. Each weapon tier is bought per Companion, in order, and lasts while that Companion is in the squad:

| Companion weapon tier | Price | Nacht, Verrückt | Shi No Numa, Der Riese |
|---|---|---|---|
| Rifle | with hire | M1 Garand | M1 Garand |
| SMG | 3,000 | Thompson | Thompson |
| LMG | 5,000 | MG42 | MG42 |
| Wonder | 10,000 | Ray Gun in hand, fires the MG42 plus impact damage | Ray Gun in hand, fires the MG42 plus impact damage |

Look at your own Companion and hold Use for 0.6s, then release, to cycle the whole squad's order: Fire at Will, Spare Crawlers, Hold Fire. Keep your aim on the same Companion for the full hold; the prompt says `Hold USE to order: <next order>`. Stock Use actions take priority, including reviving a teammate and using a station, wall buy, or repair trigger. The HUD shows the current order beside the squad count. Orders return to Fire at Will when the owner is downed or has no Companions, and every Zombie Gauntlet Stage (a fresh map load) starts on Fire at Will.

Companion guns use per-tier shot and reload or burst timing calibrated to preserve v0.9.6 average damage per second for each tier. Rifles fire an eight-shot clip: every 300ms with a 1.1s reload on Nacht and Verrückt, or every 500ms with a 1.3s reload on Shi No Numa and Der Riese (about 213–218 damage per second). SMGs fire 3–6 shot bursts at 100ms intervals, then rest 1s plus 300ms for each shot above three (300 damage per second). LMGs fire 7–11 shot bursts at 50ms intervals, then rest 1.6s plus 250ms for each shot above seven; every fourth burst adds another 0.8s rest (about 427–433 damage per second). The Wonder fires once per second, for 1,130 damage per second before its 500-damage splash to nearby zombies. A new target adds 100–300ms of reaction delay, while a still-visible target is favored over nearby alternatives. Shots and tracers start at the attached weapon's `tag_flash` barrel when it is clear; a blocked barrel holds fire.

Zombies go for a Companion in sight within 512u when it is nearer than every player; a Titan counts at half distance, so it still draws zombies first but does not shield a Companion they stand next to. A zombie that gets no closer for 1s (a Companion on a balcony) returns to the players and ignores Companions for 4s, then 8s, then 16s until it reaches one. Hellhounds bite a Companion they pass. A Companion has 400 health and loses 45 per hit from a zombie or Hellhound within 64u. Hits land on a 0.25s tick: the first after 0.5s in reach, then every 1.25s per attacker, and at most one per 0.5s on the same Companion, so a lone zombie downs it in about 10.5s and a mob in about 4.5s. At zero it is down for the round and returns at the next round start with its weapon tier and full health. When a player joins a full squad, the newest Companion leaves without a refund. A joining player holds a squad slot from the moment they connect, so a hire that would not fit is refused, not charged.

In Zombie Gauntlet an owner's Companions redeploy beside them on the next Stage, at full health and with their tiers, downed ones and a bled-out owner's included (those wait until the owner spawns). A player who drops and rejoins gets them back too. The squad cap still holds: when players joined, the newest hires are left behind without a refund, whoever owns them. An owner who dropped or has not spawned yet holds no slots for them, but an older carried hire displaces a newer one. A Team Wipe or a Run Reset clears them.

| Perk | Standard | Tier 2 |
|---|---|---|
| Juggernog | 2,500 | 5,000 |
| Speed Cola | 3,000 | 6,000 |
| Double Tap | 2,000 | 4,000 |
| Quick Revive | 1,500 | 3,000 |
| Stamin-Up | 2,000 | 4,000 |
| Mule Kick | 4,000 | 8,000 |
| Armor Piercing | 3,000 | 6,000 |
| Lightweight | 2,500 | 5,000 |
| Brawler | 2,500 | 5,000 |

## Enhanced Mode gameplay

Apply in Enhanced Mode and Zombie Gauntlet. The [playtest guide](docs/playtest-guide.md) has the details.

- **Station placement** follows map progression on all four Stock Maps. Verrückt shares one set across both wings, and Der Riese uses its stock Pack-a-Punch machine. See the [Station locations and door costs](docs/playtest-guide.md#station-locations).
- **Classes:** Field Medic, Titan, Assassin, Broker. Sapper is retired and Daredevil became Assassin ([ADR-0008](docs/contexts/base-zombies/docs/adr/0008-four-class-roster-daredevil-absorbs-assassin-sapper-retired.md), [ADR-0009](docs/contexts/base-zombies/docs/adr/0009-assassin-class-and-lightweight-perk.md)). A Class and all of its abilities survive downs, revives, Solo Quick Revive saves, bleed-outs, Stage Transitions, and a drop and rejoin ([ADR-0010](docs/contexts/base-zombies/docs/adr/0010-class-abilities-persist-through-death-like-events.md)).
- **Broker:** 1.5x points for you, 1.25x for teammates within 384 units, and Mystery Box spins for 475 (half price).
- **Assassin:** 5x headshot damage, you walk through zombies, and Backstab: your melee swing also hits zombies right behind you.
- **Lightweight:** a Standard Perk for a longer sprint and no fall damage; Lightweight II adds the 3x jump (a 117 u apex, against the 39 u stock jump).
- **Brawler:** a Standard Perk for 1.5x melee damage (Brawler II: 2.5x and the heavy War Club smash).
- **Wall buys:** the Bowie Knife, War Club, Blade Boomerang and Portal Grenade hang on walls on every Stock Map (Der Riese keeps its stock Bowie wall). Hold Use at the wall to buy.
- **Squad Station:** hires and upgrades Companions. Both Gauntlet modes also sell Requisitions here from Cycle 2, even with Companions off.
- **Bonus Points:** a Power-up the mod adds to the stock drop pool on all four Stock Maps, at the same odds as the others. Every player, downed included, gets 50 x the round in points (500 to 2,500), and no multiplier (Double Points, Broker) changes it ([ADR-0014](docs/contexts/base-zombies/docs/adr/0014-bonus-points-power-up.md)).
- **Pack Leader:** on Shi No Numa and Der Riese, every Hellhound Round from round 10 brings one Boss zombie, in Enhanced Mode, Zombie Gauntlet and Roguelite. It has the Hellhound eye glow and fire trail, a `PACK LEADER` health bar, and 8x the round's zombie health (+50% per extra player, at least 4,000; 8,360 solo at round 10). It runs but never sprints and hits like a regular zombie. The Nuke and Insta-Kill don't kill it, the round stays open until it dies, and a Pack Leader stuck for 20 s is moved back into play. Its killer gets 500 points and it always drops Bonus Points ([ADR-0013](docs/contexts/base-zombies/docs/adr/0013-pack-leader-boss-in-hellhound-rounds.md)).
- **Lucky:** a 10,000-point Apex Perk. Every powerup dropped by your kills has a 33% chance to earn an extra drop on a later kill of yours, capped at one bonus drop per round for the squad. No Tier 2; lost on a down.
- **Grenadier:** an Apex Perk that doubles grenade capacity, damage, and blast radius, and refills half the doubled capacity each round.
- **Mystery Box:** on every Stock Map the box offers every gun from all four maps' boxes and walls, one copy of each, plus the Acid Sprayer, Cryo Cannon and Multi-Crossbow. The box weights guns by group: SMGs, assault rifles, LMGs, shotguns and pistols come up most often, carbines, bolt-actions and snipers less, and the Wonder Weapons (Ray Gun, Wunderwaffe DG-2, Cryo Cannon, Acid Sprayer and Multi-Crossbow) least, the Ray Gun, Wunderwaffe and Cryo Cannon rarest. These weights are a starting tuning. The squad holds at most one Wunderwaffe and one Flamethrower at a time. Classic Mode keeps each map's stock box ([ADR-0012](docs/contexts/base-zombies/docs/adr/0012-mystery-box-weapon-union.md); per-map lists and odds in the [playtest guide](docs/playtest-guide.md#mystery-box-enhanced-mode-and-zombie-gauntlet)).
- **Slide:** crouch while sprinting on the ground to slide about 5 metres, fast at first and slowing to a crouch. Every player and Class gets it. `set bz_slide_enabled 0` turns it off.
- **FOV:** 90 by default. The host can set `bz_fov` from 65 to 120.

## Authoring Tools Helper

Run Treyarch Mod Tools directly via `scripts/open_tool.sh`:

```sh
./scripts/open_tool.sh linker -language english -compress -cleanup -nopause -moddir waw_gauntlet mod </dev/null
./scripts/open_tool.sh converter -nopause
./scripts/open_tool.sh radiant
```
