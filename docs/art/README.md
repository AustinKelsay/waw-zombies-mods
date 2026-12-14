# WaW Gauntlet / Base Zombies — Canonical North Star Art Direction

Canonical visual target, material/shader rules, and Blender/Asset-Manager/HUD handoff package for **Call of Duty: World at War (vanilla Steam 1.7)** — **Base Zombies** and **Zombie Gauntlet**.

- **Decision Record:** [ADR-0007: North Star Art Direction & Visual Asset Contracts](../contexts/base-zombies/docs/adr/0007-northstar-art-direction-and-visual-asset-contracts.md)
- **Core Pack Spec (Sheets 01–08 — 10 Designs = 19 Shipped XMODELs):** [NORTHSTAR_SPEC.md](NORTHSTAR_SPEC.md) · [Council Ledger (Core)](COUNCIL_LEDGER.md)
- **Expansion Pack Spec (Sheets 09–11 — Arsenal Upgrades, Traps, PaP Finishes, Companion Rig, 21 HUD Icons):** [NORTHSTAR_EXPANSION_SPEC.md](NORTHSTAR_EXPANSION_SPEC.md) · [Council Ledger (Expansion)](COUNCIL_LEDGER_EXPANSION.md)

---

## Field paintings and model studies

[The companion art book](field.html) pairs six paintings with seven model studies. Build it with `python3 scripts/build_guide.py --art`. The [player guide](../guide/guide.html) shares the same paintings and pairs them with captures from WaW. The paintings interpret lighting and atmosphere. Use the specifications for dimensions and materials, and the live captures for what appears in play.

| Plate | Subject | Visual cue |
|---|---|---|
| [14 · Night watch](field/14-watch.jpg) | Companion | Two amber chevrons with a gap between them |
| [15 · Four Stations](field/15-stations.jpg) | The four shops | Green tubes, blue map, amber workbench and violet press |
| [16 · A share for everyone](field/16-scrip.jpg) | Bonus Points and a Perk Machine | Leather strap, brass buckle and illuminated sign |
| [17 · The anchor](field/17-portal.jpg) | Portal Grenade | Violet crystal and a pool of light |
| [18 · The crossing](field/18-crossing.jpg) | Gauntlet | Factory yard and teleporter |
| [19 · Swamp patrol](field/19-patrol.jpg) | Companions | Pack markings seen at a distance in fog |

Studies I–III show the six silhouettes, the three finishes on each eligible primary, and the field kit. To regenerate all 17 cutouts with Blender, run these commands from the repository root in Bash. The pack uses a rear view because its attachment has its own orientation.

```bash
python3 scripts/preview_bz_models.py --transparent --out docs/art/field/studies --size 960 --views three_quarter \
  world_bz_{acid_sprayer,cryo_cannon,multi_crossbow}{,_pap1,_pap2} bz_boomerang_blade_air bz_portal_orb_air \
  world_bz_war_club world_bz_pap_cluster world_bz_bowie_knife bz_powerup_bonus_points bz_station_arsenal_kiosk
python3 scripts/preview_bz_models.py --transparent --out docs/art/field/studies --size 960 --views back_three_quarter bz_companion_rig
```

Studies IV–VI and the guide’s detail views use the [Living World III assemblies](field/studies/living-world-iii/). Study VII keeps the [Living World II bottle rack](field/studies/living-world-ii/bottles-wide.jpg). These use the generated meshes, UVs and colour, normal and gloss maps in Blender Cycles. For the cabinets, assemble the moving parts at the local pivots in `bz_stations_fit_parts`. For the wall fittings, use the offsets from each housing in `bz_stations_fit_room`. For the three packs, undo the spine attachment transform before posing them upright. For the bottle rack, align the case and carrier origins. Turn the carrier half a revolution to show the unpowered state. The floor, lighting, shadows and reflections belong to the studio. Label these views **Concept art**.

The cabinet study shows each mechanism near its widest travel. The wall study places the four map fittings side by side, with the lamp lit, a droplet in flight and the pressure hand dropping as the cap lifts. The pack study shows the markings in slot order. The third view of the rack separates the carrier from the case to show all four trays. Use the live scenarios below to check timing, contrast in fog and fit against the wall.

## Current build inventory

The sheets include earlier designs. For the current roster, see [the mesh generator](../../scripts/generate_bz_weapon_models.py) and [the Perk Machine generator](../../scripts/bz_vending_reskin.py). The build links **75 original meshes and 12 Perk Machine reskins**. The 26 HUD icons are separate.

| Group | Count | What ships |
|---|---:|---|
| Core | 19 | Six first-person and six world models, three airborne forms, four Station cabinets |
| Station fittings | 21 | Includes the pour valve and stream, chart reader, sliding drawer and flywheel |
| Room fittings | 13 | Four housings, eight moving parts and a spring cap. Der Riese also reuses the Station gauge hand. |
| Arsenal | 4 | Cluster Grenade first-person, world and detached models, plus the Bowie Knife wall display |
| Pack-a-Punch | 12 | Acid Sprayer, Cryo Cannon and Multi-Crossbow, two upgrades each in both perspectives |
| Other | 4 | Three Companion packs and Bonus Points |
| Bottle rack | 2 | One case and one carrier shared by every Roguelite Perk Machine |
| Roguelite | 12 | Eleven named Perk Machines with their perk icons, plus the generic fallback |

[ADR-0008](../contexts/base-zombies/docs/adr/0008-four-class-roster-daredevil-absorbs-assassin-sapper-retired.md) retired the Sapper traps. [ADR-0011](../contexts/base-zombies/docs/adr/0011-melee-wall-buys-brawler-perk-and-squad-station.md) retired the melee finishes, including the Blade Boomerang tiers and the War Club finish on Sheet 13.

> **Added by [Base Zombies ADR-0014](../contexts/base-zombies/docs/adr/0014-bonus-points-power-up.md):** the Bonus Points Power-up model `bz_powerup_bonus_points`, a banded stack of field scrip shown in [Painting 16](field/16-scrip.jpg). Three fanned bundles of pale Olivgruen scrip (`mtl_bz_scrip_paper`, one atlas: the note face with a "935" medallion on the left half of U, stacked page edges on the right) bound by a stitched leather strap (`mtl_bz_blade_leather`) with a small brass buckle (`mtl_bz_kiosk_brass`, about 1.5% of the surface). Rigid `tag_origin` at the stack's centre, 3 opaque `model phong` slots, `0` FX: it spins and glows with the stock `powerup_wobble()` and `powerup_on`.

## Core Visual Pillar & Governing Rules

- **Era & Style:** **1945 Group 935 Field-Retrofitted Dieselpunk (Engine-Honest WaW 1.7)** — Panzergrau (`#363c42`), Parkerized Steel (`#2a2e33`), Olivgruen (`#424b3a`), Rotbraun (`#5c3528`), chipped Wintertarnung whitewash (`#9da4a8`, `≤25%` coverage), oiled walnut (`#583520`), charred ash (`#563824`), stitched leather (`#4a2e1e`), and weathered brass strictly `≤10%` (`≤15%` Pack-a-Punch exception).
- **Engine-Honest Rendering (WaW 1.7):**
  - **100% opaque shaders (`model phong` + opaque `model unlit`):** Zero transparent glass refraction, fluid simulation, or dynamic light spill onto hands/floors/walls (only Acid Sprayer's `FLAMETABLEFILE` casts real stream light).
  - **Zero Added FX Slots:** Preserves Der Riese's stock `329/400` FX baseline (all traps, cluster submunitions, PaP finishes, Companion rig, and HUD icons add `0` FX).
  - **Material & Emissive Cap:** Max `4` material slots per weapon/kiosk (`≤3` lit `model phong` + `1` opaque `model unlit`), `≤3` emissive groups, `≤30%` vessel/head surface area.
- **Governing Precedence Rule:** Where any illustrative 1P or 3P paintover differs in micro-placement or display scale from the Hero panel or written WaW-unit dimensions, the **Hero design and explicit WaW-unit dimensions in the specs govern** the Blender/XMODEL build.

---

## Design history (Sheets 01–13)

| Sheet | Scope | Original design scope | Spec Section |
|---|---|---|---|
| **01** | [Core Lineup & Silhouettes](sheets/01_lineup_northstar.png) | Master 10-design silhouette & unified palette check (`19` core XMODELs) | [Core §1](NORTHSTAR_SPEC.md) |
| **02** | [Acid Sprayer](sheets/02_acid_sprayer_northstar.png) | `viewmodel_bz_acid_sprayer`, `world_bz_acid_sprayer` (`#68f030`) | [Core §3.1](NORTHSTAR_SPEC.md#31-acid-sprayer-viewmodel_bz_acid_sprayer--world_bz_acid_sprayer) |
| **03** | [Cryo Cannon](sheets/03_cryo_cannon_northstar.png) | `viewmodel_bz_cryo_cannon`, `world_bz_cryo_cannon` (`#10a5f6`, 12-bone `tesla_gun`) | [Core §3.2](NORTHSTAR_SPEC.md#32-cryo-cannon-viewmodel_bz_cryo_cannon--world_bz_cryo_cannon) |
| **04** | [Multi-Crossbow & Bolt](sheets/04_multi_crossbow_northstar.png) | `viewmodel_bz_multi_crossbow`, `world_bz_multi_crossbow`, `bz_crossbow_bolt` (`#ffb020`) | [Core §3.3](NORTHSTAR_SPEC.md#33-multi-crossbow--bolt-viewmodel_bz_multi_crossbow--world_bz_multi_crossbow--bz_crossbow_bolt) |
| **05** | [Blade Boomerang](sheets/05_blade_boomerang_northstar.png) | `viewmodel_bz_blade_boomerang`, `world_bz_blade_boomerang`, `bz_boomerang_blade_air` (`#e81e50`) | [Core §3.4](NORTHSTAR_SPEC.md#34-blade-boomerang--airborne-rotor-viewmodel_bz_blade_boomerang--world_bz_blade_boomerang--bz_boomerang_blade_air) |
| **06** | [Portal Grenade & Anchor](sheets/06_portal_grenade_northstar.png) | `viewmodel_bz_portal_grenade`, `world_bz_portal_grenade`, `bz_portal_orb_air` (`#8e22da`) | [Core §3.5](NORTHSTAR_SPEC.md#35-portal-grenade--deployed-anchor-viewmodel_bz_portal_grenade--world_bz_portal_grenade--bz_portal_orb_air) |
| **07** | [War Club](sheets/07_war_club_northstar.png) | `viewmodel_bz_war_club`, `world_bz_war_club` (`#ff4a12`, ADR-0006 melee swap) | [Core §3.6](NORTHSTAR_SPEC.md#36-war-club-viewmodel_bz_war_club--world_bz_war_club) |
| **08** | [Station Kiosks (4)](sheets/08_station_kiosks_northstar.png) | `bz_station_{perks,class,arsenal,pap}_kiosk` (`+X` front, `z=-4..0` skirt, `≤72u` H) | [Core §3.7](NORTHSTAR_SPEC.md#37-station-kiosks--4-distinct-silhouettes-footprints--geo-vs-normal-f16f20-f31-o22o24-a9a10-s10s13) |
| **09** | [Arsenal Upgrades & Sapper Traps](sheets/09_arsenal_upgrades_and_traps_northstar.png) | `bz_pap_cluster_grenade` (`3` XMODELs), `bz_pap_knife` & `bz_pap_bowie` (`4` XMODELs, retired by Base Zombies ADR-0011; the Bowie blade lives on as the `world_bz_bowie_knife` wall-buy model), `bz_sapper_trap_{fire,betty}` (`2` XMODELs) = `9` XMODELs / `+3` weapons | [Expansion §2.1–2.3](NORTHSTAR_EXPANSION_SPEC.md) |
| **10** | [Custom PaP Finishes & Phase 3 Companion](sheets/10_pap_tiers_and_companion_northstar.png) | `4` eligible primaries × `2` tiers = `+8` weapons / `+16` XMODELs (+`1` optional `bz_war_club_pap`) + `bz_companion_rig` (`1` Phase 3 XMODEL) | [Expansion §2.4–2.5](NORTHSTAR_EXPANSION_SPEC.md) |
| **11** | [1945 HUD Icons & Emblems](sheets/11_hud_icons_and_badges_northstar.png) | `21` linked `mod.ff` 2D materials (`64×64` DXT5 `.iwi` in `.iwd`): `6` Class Shields + `3` Std Perks + `7` Baked Tier-2 + `4` Circular Apex + `1` PaP `II` Diamond | [Expansion §2.6](NORTHSTAR_EXPANSION_SPEC.md) |
| **12** | [Playtest 2 Perks & Class Update](sheets/12_playtest2_perks_and_class_northstar.png) | Concept for icons that shipped without one: `bz_icon_perk_lucky`, `bz_icon_perk_lightweight`, `bz_icon_perk_lightweight_t2`, `bz_icon_apex_grenadier`, the reworked crimson `bz_icon_class_assassin` (ADR-0009), and Lucky II (`bz_icon_perk_lucky_t2`) | ADR-0009 |
| **13** | [War Club Pack-a-Punch](sheets/13_war_club_pap_northstar.png) | `viewmodel_bz_war_club_pap`, `world_bz_war_club_pap` (`bz_war_club_pap`): same mesh as the War Club with a PaP finish (blued steel, brass etch, oxblood grip, `#ff3008` coil). Fills the `+1` optional slot named on Sheet 10 | [Expansion §2.4](NORTHSTAR_EXPANSION_SPEC.md) |

---

## Surface and motion checks

The Station frames and the Companion pack each have one metal sheet. The upper half holds a service door and a porcelain dial. The lower half holds a bolted panel, warning paint and plain steel. Use a complete panel on broad faces. Keep the fittings inside the unmarked area so screw heads and numbers cannot repeat along a rail. The Pack-a-Punch sheets also reserve the top-left corner for plain steel.

Check each Station from the front and at an angle. The Perk Station has three fixed fill levels and one continuous arch lamp. The Class Altar has a blue survey chart with three ringed pins and two brass pivots holding the shield. The press uses the left half of the violet sheet for the slit, sight tube and roller marks, and the right half for the 935 insert. The `station_glass` step of `art_capture` checks the colour in each photo. It samples the press above the rollers so their glow cannot hide a missing nameplate.

The Companion pack has dark backing behind both side bars and the two rear chevrons. Check the markers as the torso turns in the Verrückt courtyard at 500 units. The side bars share the rear markings’ material and fog settings.

The eleven Roguelite signs must keep separate lines on the longer names and leave the coin slot clear. Their fluted rims surround the same icons players see on the HUD.

The Acid Sprayer, Cryo Cannon and Multi-Crossbow share a layout for their unlit textures. The left half carries the original lamps. On the right, the upper tile holds a dial or a painted reflection and the lower tile holds the 935, I or II mark. The needles are fixed. The marks on the Crossbow must move with its cassette during the reload.

The Pack-a-Punch press uses two copies of one roller mesh. Each has four traction rings with violet marks. The rings rotate around the fixed axles for three seconds when the buyer closes the menu. Purchases in one visit share a cycle, as do overlapping visits in co-op. The sight-glass band rises as the rollers start and drops as they brake. Run the `press_cycle` scenario on Nacht to inspect the assembled press.

The Perk Station and Class Altar share a counterweighted gauge hand. Each has a small idle tick and a longer sweep on payment. The brass slides ride the three ampoule rails. The Class Altar’s straightedge runs between two fixed scales on the 20-degree glass. Each scale has a red centre mark. The Squad Station’s vise turns about its screw above nine numbered drawers. Run `living_stations` on Nacht to measure travel and return angles and record all three transactions.

The scales and drawer plates share a 145 × 45 texel patch on the existing 512 × 512 frame sheet. The two amber stops on the vise sample the space between holes on the pegboard sheet. The Perk Station uses 1,096 triangles, the Class Altar 993, the Squad Station 1,099 and the press 1,136. Each assembled cabinet uses four materials. Count both roller instances and all the fittings against Sheet 08.

Inspect the linkages at normal speed and one frame at a time. Follow the white index mark on the flywheel. It turns three times against two turns of the upper roller and stops at its starting angle. Watch the green stream reach the grate while the tap is open. The ring on the Class Altar should stay on the ruler along the entire diagonal, even on its return. The middle drawer on the Squad Station travels 3.8 units. Check for gaps behind the drawer and between the folded guard and the drafting square. The latch should sound as the last part comes to rest.

The two sleeve guards rise 12 units to uncover the Perk Station’s return tubes. On maps with bottles, light the pilot as the drink starts and wait for the drink to apply before moving the sleeves and slides. A refund or Stage transition cancels the stroke. On Nacht, start on menu close. The Class Altar’s crest flips on a transverse axle, catches at 192 degrees and settles back 12 degrees to reveal its compass rose. The Squad Station’s slatted guard rises 22.5 units behind the vise. The press slides two halves of one guard along its own axis, including on Shi No Numa’s diagonal wall. The half-rings on the guard form one violet locking ring with a 0.4-unit seam and separate as the rollers brake.

Each pilot lamp rolls a quarter of a drum of colored glass into view. It reuses the cabinet’s unlit material and draws no dynamic light. The four lamps cycle independently and silently. A declined purchase turns the shutter away briefly. A paid stroke takes priority and holds the glass open after one dip. The Perk Station count includes two instances of the four-flake dust mesh. Their depth, roll and drift periods differ. A valve stroke lifts the flakes, then they settle back to their original pivots. Each map has a different draft and room tone. One spatial sound can play every 17.5 seconds near an idle Station. Keep the motion durations in `_bz_stations.gsc` and the sound envelopes in `scripts/station_audio.py` together. Play the final latch on the return or brake completion event. Run `companion_footwork` to check a hired Companion turning into the trail and settling after movement.

### Room fittings and squad equipment

The fitting stays at its original wall in Gauntlet Roguelite. Register the mount for sound and motion only. The random Perk Machines use their own list. Leave the Perk Station’s dust, pilot, sleeves, trigger and menu out of this mode. Test the view with every candidate machine position occupied.

All eleven Roguelite machine designs share a bottle rack. Align its axis with the machine’s facing direction before applying the body’s yaw correction. Its pivot sits 15.45 units forward, 12.6 across and 48.1 above the base. The fixed case uses 216 triangles. The 504-triangle carrier turns inside it to show either the yellow power plates or three returnable bottles. A fourth tray waits under the upper hood. Keep all four trays identical. WaW blends a direct change of origin between frames. A second instance of the carrier holds the same pose while the first returns 7.6 units to the top. Show only one carrier at a time. Register both with the case for cleanup. The single opaque `mtl_bz_vend_glass` sheet holds the glass, labels, stamped caps and enamel signs. Reuse the kiosk metals for the case and trays. Neither part takes collision, a HUD slot or an effect. Play one spatial glass clink at the bottom of each sale, before the spring returns. A power change alone should stay quiet at the rack.

The nearby wall carries a separate housing and moving parts. They share the Perk Station’s cleanup list and have no collision or Use trigger. Fit their mounting plane at the bracket height. Keep the moving model inside its cage, pipe or guard and align the sound with the moving part. The shared `mtl_bz_room_glass` sheet has punched bronze, opal glass, enamel and water regions. All are opaque. The water and spray are opaque meshes. The factory outlet adds a short puff of existing vapour in solo. The relay windows and the exposed band on the valve use unlit surfaces. They cast no light on the wall.

| Map | Moving parts | Triangles with housing | Vertices |
|---|---|---:|---:|
| Nacht der Untoten | Four fan blades behind a fixed grille and a hinged lower flap | 626 | 448 |
| Verrückt | A rotating half-lit tube behind steel bars and a moving contact | 684 | 488 |
| Shi No Numa | Falling water and a separate splash at the lip of the funnel | 692 | 477 |
| Der Riese | Indexed red handwheel, gauge hand, rising band and spring cap | 698 | 487 |

Each wall assembly uses four materials. Check that the Nacht flap closes before the blades stop. The Verrückt windows show the power state through a flicker. A splash should appear only at the bottom of each fall on Shi No Numa. On Der Riese, the band and the cap must move independently.

The three packs share one attachment point and two materials. The loop aerial, reserve cells and cable spool use 638, 644 and 634 triangles respectively. The bottom strip of the pack steel sheet holds cable windings, ribbed sockets and screw heads. Keep the normal and gloss maps aligned with those details. Each has one to three small amber pips below the chevrons. The trim lives on the last fifth of the identification sheet, away from the bright marks and their dark backing. Keep those marks visible at 500 units. Check the shoulder fittings in `companion_reactions` and the rear and side markings in `companion_pack_gates_*`.

Watch the three packs during an uninterrupted idle. The loop aerial tips to one side, the twin cells turn back for a second look and the cable reel dips before it rises. An owner moving at least 48 units within earshot can draw a glance. A nearby order takes priority, with a 100 ms delay between slots. Let movement and combat interrupt the gesture. The stock breathing animation should continue under the turn.

The Portal crystal hovers about 44 units above the fixed trigger. In the final 1.5 seconds its cage spins faster and sinks. The Boomerang eases into the catch. The three wings repeat every 120 degrees, so the roll stays below 60 degrees per 50 ms step. Both animations reuse the existing models and effects.

## Previewing Generated Models

`scripts/generate_bz_weapon_models.py` builds the original meshes. To see a model without launching the game, render it with headless Blender:

```sh
python3 scripts/preview_bz_models.py --out /tmp/previews --views left_three_quarter,side world_bz_war_club bz_companion_rig
```

Use `--all` in place of names to review all generated meshes. The previews use the generated colour maps under studio lights. Use `--flat` for silhouettes. Check fog, viewmodel framing and motion in WaW.

Run `python3 scripts/verify_e2e.py --scenario art_capture roguelite_art_prototype` for first-person finishes, aimed views, world models, Stations, the pack on a hired squad and every playable Perk Machine under the same lighting. Inspect each run's `frames/` folder under `.smoke_logs/scenarios/`. The reloads, full portal lifetime and War Club swing use 30 fps MP4 clips (ffmpeg with x11grab and libx264) to catch movement between stills. The automated checks verify staging and events. A passing scenario alone cannot establish that the art looks right.

For placement on each map use `roguelite_spot_survey_*`. For motion and distance checks use `boomerang_throw_fx`, `war_club_swing`, `equipment_gauntlet_cluster`, `client_visual_calibration` and `companion_pack_gates_*`.

## Visual Reference Gallery

### Core Pack (Sheets 01–08 — v2.1 Council-Locked)

![Sheet 01 — Core Lineup & Silhouettes](sheets/01_lineup_northstar.png)
![Sheet 02 — Acid Sprayer](sheets/02_acid_sprayer_northstar.png)
![Sheet 03 — Cryo Cannon](sheets/03_cryo_cannon_northstar.png)
![Sheet 04 — Multi-Crossbow & Bolt](sheets/04_multi_crossbow_northstar.png)
![Sheet 05 — Blade Boomerang](sheets/05_blade_boomerang_northstar.png)
![Sheet 06 — Portal Grenade & Deployed Anchor](sheets/06_portal_grenade_northstar.png)
![Sheet 07 — War Club](sheets/07_war_club_northstar.png)
![Sheet 08 — Station Kiosks](sheets/08_station_kiosks_northstar.png)

### Expansion Pack (Sheets 09–11 — v3.1 Council-Locked)

![Sheet 09 — Arsenal Upgrades & Sapper Traps](sheets/09_arsenal_upgrades_and_traps_northstar.png)
![Sheet 10 — Custom PaP Finishes & Phase 3 Companion Rig](sheets/10_pap_tiers_and_companion_northstar.png)
![Sheet 11 — 1945 Stamped-Enamel 2D HUD Icons & Emblems](sheets/11_hud_icons_and_badges_northstar.png)

### Playtest 2 Pack (Sheet 12)

![Sheet 12 — Playtest 2 Perks & Class Update](sheets/12_playtest2_perks_and_class_northstar.png)

### Arsenal Pack (Sheet 13)

![Sheet 13 — War Club Pack-a-Punch](sheets/13_war_club_pap_northstar.png)
