# Menu capture

Run on the playtest host from the worktree containing the menu changes. The
first command builds the test profile. Subsequent captures can reuse that build
until the menu or script changes. ImageMagick provides the labelled contact sheet.

```sh
python3 scripts/build_mod.py --profile test
python3 scripts/capture_menus.py --map factory --out "$HOME/Games/waw-zombies-dev/menu-hc/trials/factory" --skip-build
python3 scripts/capture_menus.py --map prototype --out "$HOME/Games/waw-zombies-dev/menu-hc/trials/prototype" --skip-build
python3 scripts/capture_menus.py --stock --map prototype --out "$HOME/Games/waw-zombies-dev/menu-hc/trials/stock"
```

The script reflink-copies the playtest prefix into a temporary `menulab-*`
directory and removes it after Wine exits. Pass `--playtest-prefix` to reuse a
private copy you already created for this run. The tool leaves caller-supplied
copies in place. Use the mod and stock commands sequentially.

Each output directory contains named PNGs, a `contact_sheet.png`, a
`manifest.json` with elapsed time and frame hashes, and `console.log`.
The mod run starts directly on the map, captures twelve Station states, then
disconnects to the frontend in the same game process. It visits Solo and Host
LAN, renders all three Game Mode choices and the queued Gauntlet state in Game
Setup, and captures the Enhanced, fresh Gauntlet and queued Gauntlet banners in
the LAN lobby. The
queued Stage display uses fixture dvars. This path uses the PC Host LAN lobby
and a local profile. Host Online requires an online sign-in. The Linux harness
follows the retail PC navigation and reaches `menu_xboxlive_lobby` through
Host LAN. `menu_systemlink_lobby` shares the banner macros.

The stock run captures the main menu, options, Solo Zombies pause and Mission
Objectives screens, and the Zombies Game Setup and LAN lobby. Retail Start
Match requires two players for the Zombies scoreboard. When the lobby has one
player, the script records that restriction in the manifest and captures the
game's error dialog. The baseline also includes an engine-drawn stock
Multiplayer scoreboard from local Free-for-All on Castle, captured with Tab
in `CoDWaWmp.exe`.

## Station fixtures

| PNG name | State |
| --- | --- |
| `perks_fresh` | 40,000 points, empty Tier 1, Tier 2 and Apex ownership |
| `perks_mixed` | 1,100 points, Juggernog and Stamin-Up, Juggernog II, Double Ammo |
| `class_none`, `class_selected` | 40,000 points, empty class or active Titan |
| `class_short` | 6,999 points, active Titan with insufficient points to swap |
| `arsenal_fresh` | 40,000 points, empty Arsenal and squad |
| `arsenal_mixed` | 3,200 points, Blade Boomerang, owned War Club, Portal Grenade with two charges, Rifle and LMG Companions |
| `pap_plain_gun`, `pap_tier1_gun`, `pap_double` | 40,000 points, Acid Sprayer at each of its three tiers |
| `pap_short`, `pap_no_primary` | 4,999 points with a tier I Acid Sprayer, or 40,000 points with no weapon held |

The test-only bridge arranges player state and calls the same Station opener
and dvar sync used in play. The fixture validates representative status strings
through the bridge and closes the menu with Escape. Der Riese uses native
Pack-a-Punch interaction in play. The visual fixture explicitly opens the
compiled PaP popup there, with the courtyard as a backdrop. Nacht has a physical
PaP Station and provides its own kiosk backdrop. Use the existing
[`smoke_station_open`](../../tests/scenarios/smoke_station_open.py)
scenario to check held-use and purchase behavior.

## Editing the menus

- The four Station `.menu` files use literal `itemDef` blocks. `bz_menus.inc`
  holds `BZ_COLOR_ACCENT`, `BZ_COLOR_SUBTEXT`, the Classic and Enhanced start
  actions, `BZ_ZOMBIE_CHOICE_BUTTON` for the Solo level selector and
  `BZ_COOP_LOBBY_STATUS_PANEL`. `gauntlet_menus.inc` includes it and adds
  `GAUNTLET_COOP_SETUP_TOGGLE`, `GAUNTLET_COOP_SETUP_LOCKED_MAP_BOX` and
  `GAUNTLET_COOP_LOBBY_STATUS_PANEL`. The build patches the stock Solo and
  lobby sources and stamps the build ID on the staged files.
- At the harness's 1280×720 client size, each default-aligned Station rect
  occupies a centred 960×720 region. The virtual space is 640×480 at 1.5×
  scale. Convert `(x, y)` to PNG pixels with `(160 + 1.5*x, 1.5*y)`, then add
  the client origin for X11 input. Aligned items and fullscreen frontend menus
  have their own placement rules. The capture parks the pointer in the top-left
  corner of the client.
- The test build regenerates `dist/test/menu_rects.json` from the literal
  `name` and `rect` fields. Keep the button names and their
  `scriptMenuResponse` actions stable as you move them. Preserve literal
  numeric rects with default alignment for the existing click tests.
- `_bz_stations.gsc` formats `ui_bz_score`, `ui_bz_class`, `ui_bz_feedback`
  and the `ui_bz_perk_*`, `ui_bz_t2_*`, `ui_bz_apex_*`, `ui_bz_class_*`,
  `ui_bz_pap_*`, `ui_bz_elem_*` and `ui_bz_gear_*` status families through
  cached per-player `SetClientDvar`. `_bz_companions.gsc` supplies
  `ui_bz_companion_status` and `ui_bz_companion_up1`–`3`.
  The frontend reads `waw_game_mode`, `bz_enabled`, `gauntlet_enabled`,
  `gauntlet_pending_transition` and `gauntlet_lobby_status`. Escape must keep
  sending `scriptMenuResponse "close"` so the server clears the open Station.
- Validated Station expressions include `exp text( dvarString( "ui_bz_score" ) );`
  and `visible when( dvarInt( "ui_bz_companions_enabled" ) == 1 );`.
  Game Setup and the lobby use boolean combinations of integer dvar checks.
  Format computed labels in GSC and pass strings to the menu. The linker strips
  escape backslashes in menu `exec` strings. Use native `setdvar name ""`
  to clear a string. GSC supplies the next map with `SetUINextLevel()`.
- WaW uses the bitmap font selectors from `ui/menudefinition.h`.
  `UI_FONT_NORMAL` is the Station default. The stock selectors are
  `DEFAULT`, `NORMAL`, `BIG`, `SMALL`, `BOLD`, `CONSOLE` and
  `OBJECTIVE` under the `UI_FONT_` prefix. `DEFAULT` selects a font by
  scale. Tune `textscale` and check the retail render at the target size.
- `PrecacheMenu` resolves the staged Station copies under `ui/scriptmenus/`.
  A shader used by a Station needs to resolve from a fastfile loaded on every
  tested map. Check the build's asset-closure audit when adding a material.
  The reference captures exercise the existing Station materials and fonts.
  A frontend background can be available in the UI zone while absent in an
  in-map context. Build and capture any proposed new shader on each target map.

| Station | Item names used by live scenarios |
| --- | --- |
| Specialty Perk Station | `btn_perk_juggernog`, `btn_perk_quick_revive`, `btn_perk_speed_cola`, `btn_perk_double_tap`, `btn_perk_staminup`, `btn_perk_lightweight`, `btn_perk_lucky`, `btn_t2_juggernog`, `btn_t2_staminup`, `btn_t2_lightweight`, `btn_t2_lucky`, `btn_apex_grenadier` |
| Class Altar | `btn_class_assassin`, `btn_class_titan` |
| Arsenal & Squad Station | `btn_elem_blade_boomerang`, `btn_gear_war_club`, `btn_gear_pap_war_club`, `btn_companion_hire`, `btn_companion_upgrade_1` through `_3` |
| Pack-a-Punch Station | `btn_pap_single`, `btn_pap_double` |

## Stock WaW reference palette

Sources are under `~/Games/waw-zombies-dev/game/raw/`. The stock run launches
with an empty `fs_game`, so the captures use the retail menus. Follow the
`PC` branches when reading the raw files.

| Screen and source | Materials and backgrounds | Text |
| --- | --- | --- |
| Main, `ui/main.menu` | `front_end_sp` cinematic, `logo_cod2`, `menu_button_backing`, `menu_button_backing_highlight`, `menu_white_line_faded` | `UI_FONT_NORMAL`, `COLOR_TITLE`, `CHOICE_TEXTCOLOR`, `COLOR_FOCUSED` |
| Zombies pause, `ui/objective_info.menu` and `ui_mp/overlaybg.inc` | `white` dark fade, `menu_black_line`, `menu_white_line_faded`, `menu_button_backing_right`, `menu_button_backing_highlight_right` | `UI_FONT_DEFAULT` heading, `CHOICE_TEXTFONT` buttons, `COLOR_TITLE`, `CHOICE_TEXTCOLOR`, `COLOR_FOCUSED` |
| Scoreboard source, `ui/scriptmenus/scoreboard.menu` | `line_horizontal_scorebar`, `menu_white_line_faded` | `UI_FONT_NORMAL` with literal gold `0.95 0.72 0.21 1` for the mission-success ribbon. The match table is engine-drawn. |
| Multiplayer scoreboard, `ui_mp/scriptmenus/scoreboard.menu` | `line_horizontal_scorebar` and translucent black backing | `UI_FONT_NORMAL`, `UI_FONT_OBJECTIVE`, white rules and literal gold/orange ribbon accents |
| Host LAN and Game Setup, `ui/xboxlive_lobby.menu` and `ui/pc_gamesetup_coop.menu` | `menu_background_coop`, `menu_black_line`, `menu_white_line_faded`, map preview from the selected arena, lobby player strip `menu_lobby_title_strip` | `UI_FONT_NORMAL` choices and map list, `UI_FONT_DEFAULT` on some lobby text, `CHOICE_TEXTCOLOR`, `COLOR_FOCUSED`, `COLOR_TITLE` |
| Options & Controls, `ui/options_new_pc.menu`, `ui/overlaybg.inc`, `ui_mp/leftside_options.inc` | `menu_background_coop_blurred`, `white` fade, `menu_white_line_faded`, stock button backings | `UI_FONT_NORMAL` through `CHOICE_TEXTFONT`, `CHOICE_TEXTCOLOR`, `COLOR_TITLE`, `COLOR_FOCUSED` |

In `ui/menudef.h`, `COLOR_TITLE` is opaque white, `COLOR_TEXT` is
`0.84313 0.84313 0.84313 1`, and `COLOR_FOCUSED` is warm gold
`0.95294 0.72156 0.21176 1`. `ui/choices_setup_common.menu` aliases
`CHOICE_TEXTCOLOR` to `COLOR_TEXT`, uses `BUTTON_BG_COLOR`
`0.1 0.1 0.1 0.5` and `HIGHLIGHT_COLOR` `0.9 0.95 1 0.5` for the
shader backings, and derives choice size from `TEXTSIZE_DEFAULT`.
