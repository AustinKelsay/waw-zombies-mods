# WaW Gauntlet / Base Zombies — Canonical North Star Art Direction

Canonical visual target, material/shader rules, and Blender/Asset-Manager/HUD handoff package for **Call of Duty: World at War (vanilla Steam 1.7)** — **Base Zombies** and **Zombie Gauntlet**.

- **Decision Record:** [ADR-0007: North Star Art Direction & Visual Asset Contracts](../contexts/base-zombies/docs/adr/0007-northstar-art-direction-and-visual-asset-contracts.md)
- **Core Pack Spec (Sheets 01–08 — 10 Designs = 19 Shipped XMODELs):** [NORTHSTAR_SPEC.md](NORTHSTAR_SPEC.md) · [Council Ledger (Core)](COUNCIL_LEDGER.md)
- **Expansion Pack Spec (Sheets 09–11 — Arsenal Upgrades, Traps, PaP Finishes, Companion Rig, 21 HUD Icons):** [NORTHSTAR_EXPANSION_SPEC.md](NORTHSTAR_EXPANSION_SPEC.md) · [Council Ledger (Expansion)](COUNCIL_LEDGER_EXPANSION.md)

---

> **Retired by [ADR-0008](../contexts/base-zombies/docs/adr/0008-four-class-roster-daredevil-absorbs-assassin-sapper-retired.md):** the Sheet 09 Sapper traps and the Sheet 11 Sapper and Assassin Class Shields no longer ship. The sheets stay as design records. Shipped now: `7` Sheet 09 XMODELs and the HUD icons (`4` Class Shields; Daredevil's shield is now `bz_icon_class_assassin` and Lightweight adds a Tier I and Tier II icon, [ADR-0009](../contexts/base-zombies/docs/adr/0009-assassin-class-and-lightweight-perk.md)) plus Lucky II and, since v0.10.0, Brawler I and II, so `26` HUD icons (`HUD_ICON_MATERIALS`). The art-gap pass also ships the Sheet 10 `bz_companion_rig` and the War Club Pack-a-Punch pair (`viewmodel_bz_war_club_pap`, `world_bz_war_club_pap`). Its oxblood grip and brass shaft ring share one atlas material, `mtl_bz_club_pap_trim` (leather on the left half of U, brass on the right), so the club stays within the 4-slot cap.

> **Added by [Base Zombies ADR-0014](../contexts/base-zombies/docs/adr/0014-bonus-points-power-up.md):** the Bonus Points Power-up model `bz_powerup_bonus_points`, a banded stack of field scrip with no concept sheet of its own. Three fanned bundles of pale Olivgruen scrip (`mtl_bz_scrip_paper`, one atlas: the note face with a "935" medallion on the left half of U, stacked page edges on the right) bound by a stitched leather strap (`mtl_bz_blade_leather`) with a small brass buckle (`mtl_bz_kiosk_brass`, about 1.5% of the surface). Rigid `tag_origin` at the stack's centre, 3 opaque `model phong` slots, `0` FX: it spins and glows with the stock `powerup_wobble()` and `powerup_on`.

## Core Visual Pillar & Governing Rules

- **Era & Style:** **1945 Group 935 Field-Retrofitted Dieselpunk (Engine-Honest WaW 1.7)** — Panzergrau (`#363c42`), Parkerized Steel (`#2a2e33`), Olivgruen (`#424b3a`), Rotbraun (`#5c3528`), chipped Wintertarnung whitewash (`#9da4a8`, `≤25%` coverage), oiled walnut (`#583520`), charred ash (`#563824`), stitched leather (`#4a2e1e`), and weathered brass strictly `≤10%` (`≤15%` Pack-a-Punch exception).
- **Engine-Honest Rendering (WaW 1.7):**
  - **100% opaque shaders (`model phong` + opaque `model unlit`):** Zero transparent glass refraction, fluid simulation, or dynamic light spill onto hands/floors/walls (only Acid Sprayer's `FLAMETABLEFILE` casts real stream light).
  - **Zero Added FX Slots:** Preserves Der Riese's stock `329/400` FX baseline (all traps, cluster submunitions, PaP finishes, Companion rig, and HUD icons add `0` FX).
  - **Material & Emissive Cap:** Max `4` material slots per weapon/kiosk (`≤3` lit `model phong` + `1` opaque `model unlit`), `≤3` emissive groups, `≤30%` vessel/head surface area.
- **Governing Precedence Rule:** Where any illustrative 1P or 3P paintover differs in micro-placement or display scale from the Hero panel or written WaW-unit dimensions, the **Hero design and explicit WaW-unit dimensions in the specs govern** the Blender/XMODEL build.

---

## Complete Asset Index (Sheets 01–13)

| Sheet | Scope | Deliverables / XMODELs / Materials | Spec Section |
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

## Previewing Generated Models

`scripts/generate_bz_weapon_models.py` builds every custom XMODEL in code. To see a model without launching the game, render it with headless Blender:

```sh
python3 scripts/preview_bz_models.py --out /tmp/previews --views left_three_quarter,side world_bz_war_club bz_companion_rig
```

The previews show shape and proportion only, with flat material colours and studio lights, not WaW textures or lighting. For an in-game check, the test agent's `show_model` command places any mod model in the map, and `face_companions` turns idle Companions so a capture can see the pack on their backs.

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
