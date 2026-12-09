# Placement audit — #311

Live survey on December 9, 2026, using the isolated development game copy. The final test-profile build has ID `77428edcacf2b721` (mod.ff SHA-256 prefix `724e3c42f840fe2f`, IWD `ed8ecc1122356045`). Frames are labelled by spawned spot ID and viewpoint. Station and Roguelite modes are surveyed separately; their spawn points do not coexist.

The table records the actual floor-snapped origin, facing and measured rear-wall distance from the live test seam/telemetry (integer game units). The estimated wall contact is the XY intersection along the rear ray, rounded to the nearest unit; it is not the full BSP plane. Two viewpoints per retained bay show surrounding geometry. Narrow spaces can crop the front view; the oblique view or supplemental porch frame provides context.

## Nacht der Untoten

![Labelled in-game station and Roguelite frames](prototype.jpg)

- Station capture run: `20261209T181723Z-2519335-8498df887447` (PASS).
- Roguelite capture run: `20261209T181104Z-2512460-5224e42f402c` (PASS).

| Station / machine spot | Spawn origin (x, y, z) | Facing | Wall distance | Approx. XY wall contact |
|---|---|---:|---:|---|
| Specialty Perk Station | (-188, 330, 1) | 0° | 13 | (-201, 330) |
| Class Altar | (148, 594, 145) | 270° | 15 | (148, 609) |
| `n_spawn_west` | (-187, 330, 1) | 0° | 14 | (-201, 330) |
| `n_spawn_south` | (-192, -360, 1) | 0° | 15 | (-207, -360) |
| `n_help_west` | (500, 642, 1) | 90° | 15 | (500, 627) |
| `n_upstairs_south` | (843, 641, 144) | 90° | 14 | (843, 627) |
| `n_upstairs_north` | (343, 987, 144) | 270° | 14 | (343, 1001) |

## Verrückt

![Labelled in-game station and Roguelite frames](asylum.jpg)

- Station capture run: `20261209T181823Z-2520565-c7cc852d658e` (PASS).
- Roguelite capture run: `20261209T180850Z-2512460-6e44135dfe2a` (PASS).

| Station / machine spot | Spawn origin (x, y, z) | Facing | Wall distance | Approx. XY wall contact |
|---|---|---:|---:|---|
| Specialty Perk Station | (1100, 466, 64) | 270° | 13 | (1100, 479) |
| Class Altar | (879, -142, 64) | 0° | 14 | (865, -142) |
| `a_north_spawn` | (1098, 465, 64) | 270° | 14 | (1098, 479) |
| `a_upstairs_north` | (-247, 760, 226) | 0° | 14 | (-261, 760) |
| `a_upstairs_south` | (1190, -642, 226) | 270° | 15 | (1190, -627) |
| `a_west_hall` | (-608, 430, 226) | 0° | 15 | (-623, 430) |

## Shi No Numa

![Labelled in-game station and Roguelite frames](sumpf.jpg)

- Station capture run: `20261209T182107Z-2524941-2889e3332a12` (PASS).
- Roguelite capture run: `20261209T181303Z-2516678-5018a0482b4d` (PASS).

| Station / machine spot | Spawn origin (x, y, z) | Facing | Wall distance | Approx. XY wall contact |
|---|---|---:|---:|---|
| Specialty Perk Station | (9924, 754, -528) | 270° | 12 | (9924, 766) |
| Class Altar | (10645, 884, -528) | 180° | 15 | (10660, 884) |
| `s_hut_ground` | (10135, 807, -660) | 183° | 14 | (10149, 808) |
| `s_porch` | (10760, 600, -664) | 0° | 13 | (10747, 600) |
| `s_doctor_hut` | (12866, -1210, -646) | 35° | 15 | (12854, -1219) |
| `s_fishing_hut` | (11464, 3170, -655) | 43° | 15 | (11453, 3160) |
| `s_storage_hut` | (8393, 2925, -664) | 226° | 15 | (8403, 2936) |

## Der Riese

![Labelled in-game station and Roguelite frames](factory.jpg)

- Station capture run: `20261209T181901Z-2520565-520ca96ddc5c` (PASS).
- Roguelite capture run: `20261209T180947Z-2512460-59dc3728b900` (PASS).

| Station / machine spot | Spawn origin (x, y, z) | Facing | Wall distance | Approx. XY wall contact |
|---|---|---:|---:|---|
| Specialty Perk Station | (-293, -140, -2) | 0° | 13 | (-306, -140) |
| Class Altar | (365, 455, 61) | 0° | 14 | (351, 455) |
| `f_courtyard` | (-292, -140, -2) | 0° | 14 | (-306, -140) |
| `f_garage` | (-1101, -470, 67) | 0° | 14 | (-1115, -470) |
| `f_thompson_room` | (-855, -1048, 67) | 270° | 15 | (-855, -1033) |
| `f_upstairs_west` | (-520, -1081, 199) | 270° | 13 | (-520, -1068) |
| `f_east_hall` | (1504, -1250, 134) | 0° | 15 | (1489, -1250) |
| `f_east_lab` | (908, -266, 64) | 0° | 15 | (893, -266) |

### Supplemental porch view

![Earlier wide view of the unchanged s_porch bay](sumpf-porch.jpg)

The final survey shows the purchase prompt at the porch, but the narrow camera approach crops the cabinet. The earlier wide view shows the same bay with the full model and surrounding vegetation.

## Retired bays

Three problematic candidate bays are removed instead of shipping replacements that have unverified accessibility or collision. Every map still has at least four candidates and at least three distinct zones. The initial survey contained 23 Roguelite candidates; the final pool contains 20.

| Retired ID | Reason |
|---|---|
| `a_north_corridor` | Repair-trigger footprint overlap; alternatives obstructed or inaccessible. |
| `s_attic` | Crates/shelf interfere with the cabinet and access. |
| `f_north_upstairs` | Wall projection/rail obstructs the cabinet; other candidates crowd a wall-buy or have limited access. |

![Retired slots, including rejected exploratory replacements](retired.jpg)

## Verification

- Offline: `python3 -m unittest discover -s tests` — 2,313 tests run, OK (one skipped).
- The stock fixture adds 80 actual repair-trigger footprints (12 Nacht, 20 Verrückt, 19 Shi No Numa, 29 Der Riese) and 39 missing stock interaction-trigger points. Refresh check passes against the read-only isolated stock zone directory.
- Cross-file script-reference guard: 497 → 497 (all top-level map scripts: 865 → 865).
- Live: all four final station surveys passed (eight stations, 16 labelled frames). All four final Roguelite surveys passed; all 20 retained machines spawned with a rear wall trace of 13–15u, zero rejections and no script or fatal engine errors.
- Live: `roguelite_bad_spot_fallback_factory` passed, run `20261209T181703Z-2518723-af957d278354`. The injected original mid-room Thompson placement was rejected with `reason=no_wall`; the same three-perk roll spawned at `f_courtyard,f_garage,f_thompson_room`, three distinct zones.
- Additional Nacht route check: the unmodified points-floor setup returned the late-joiner floor of 600 instead of the expected 3,000, so the standard progression scenario failed before walking. An isolated diagnostic replay of the updated route arranged 3,000 points through the test bridge, then passed: bought the stair debris for 1,000, walked to the new Class Altar and opened it with real Use input, continued to Pack-a-Punch and opened it in prep, with 2,000 points left. Run `20261209T182218Z-2525960-c167ef429148`. The points-floor behavior is outside this placement change.
- Visual survey cameras are placed through the test seam. This is evidence of cabinet placement and surrounding clearance, not a claim that every possible approach path was played end-to-end.
