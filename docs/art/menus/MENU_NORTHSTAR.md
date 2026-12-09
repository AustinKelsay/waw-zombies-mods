# WaW Zombies menu North Star

The stations should read like an extension of the equipment in the room. Use the hierarchy of WaW's pause menus and scoreboards on a Group 935 steel plate. Off-white labels carry most of the interface, stock gold marks focus, and a small band of enamel ties each header to its kiosk. The player should be able to find an item, read what it does, and check its current cost or prerequisite without moving the cursor.

| Reference view | Target | Source | Capture state |
| --- | --- | --- | --- |
| Specialty Perk Station | [PNG](mockups/perks.png) | [HTML](mockups/perks.html) | Owned Standard and Tier II perks, a ready upgrade, a prerequisite, and prices above the current balance |
| Class Altar | [PNG](mockups/classes.png) | [HTML](mockups/classes.html) | Titan active and Assassin focused for a paid swap |
| Squad Station (was Arsenal & Squad Station; Companion shelf only since ADR-0011) | [PNG](mockups/arsenal.png) | [HTML](mockups/arsenal.html) | Ammo refill, equipped melee, locked Bowie upgrade, full shared squad and two owned Companions with different tiers |
| Pack-a-Punch Station | [PNG](mockups/pap.png) | [HTML](mockups/pap.html) | Held Thompson eligible for Pack-a-Punch, second operation locked |
| Co-op Server Setup | [PNG](mockups/mode-select.png) | [HTML](mockups/mode-select.html) | Fresh Gauntlet selected, Nacht fixed, server settings visible |

## Stock references and palette

In the installed raw sources, `ui/menudef.h` defines `COLOR_FOCUSED` at approximately `#F3B836` and `COLOR_TEXT` at `#D7D7D7`. `ui/levels.menu` repeats the same gold as `MENU_GOLD` and puts a small map preview beside a vertical list. `ui/choices_setup_common.menu` uses `menu_button_backing` and `menu_button_backing_highlight` as strips, with `UI_FONT_OBJECTIVE` titles and `UI_FONT_NORMAL` choices. `ui_mp/scriptmenus/ingame.menu` uses a black wash and the existing `gradient_top` / `gradient_bottom` materials to keep the world visible. `ui_mp/scriptmenus/scoreboard.menu` uses `line_horizontal_scorebar` and horizontal row rhythm. The stock PC co-op lobby, LAN lobby and options use restrained translucent panels, familiar focus sounds, and edge-aligned navigation. Keep those patterns when changing the mod's parts of those screens.

| Use | Hex | Treatment |
| --- | --- | --- |
| Panzergrau outer plate, subdued background | `#201F1B` | Station fill at about 97% opacity over the world, one thin bevel perimeter |
| Parkerized steel rail, recessed bay, item row | `#302D25`, `#272620`, `#333128` | Header rail, inset tray, and shallow horizontal rows. Alternate the row fill with `#2D2B24` where continuity matters |
| Edge and divider | `#7B7058`, `#585243` | One virtual unit on a rim or rule. A second dark rail, `#10100E`, provides depth at the top and bottom |
| Whitewash and secondary text | `#F2EBDB`, `#C9C0AC` | Titles and names in whitewash. Effects, context and help in secondary text |
| Brass and stock gold | `#D9BD82`, `#F3B836` | Brass for points and a ready action. Stock gold reserved for focus and active navigation input |
| Olivgruen state | `#33382A` / `#BDC898` | Owned, upgraded, active, equipped and maxed, with a readable state word |
| Rotbraun | `#352B23` / `#856C55` | Close or Back backing and edge, away from the purchase lane |
| Shortfall and locked labels | `#ECAB90`, `#B9AF9C` | Warm shortage text. Muted legible lock reason on `#25241F` |
| Perks / Class / Arsenal / Press / Front end enamel | `#92B28A` / `#9EAFBC` / `#BF925D` / `#BA9CBD` / `#BF925D` | Desaturated emerald, cobalt, amber, violet and brass. Restrict to section labels, header edge and subtle header backing |

Build the plate from filled rectangles and 1-unit rules. Use the stock `white` shader for a tintable solid if required. The backing and highlight materials are suitable for wider navigation controls if loaded, and a filled strip gives a reliable material-free station highlight. Prefer flat color changes and a 3-unit left rail for the active choice. Keep hardware hues out of the copy, the prices and the rules between everyday rows. Walnut and brass inform the warm edges. The assets on [Sheet 11](../sheets/11_hud_icons_and_badges_northstar.png) and [Sheet 12](../sheets/12_playtest2_perks_and_class_northstar.png) supply the enamel marks and heraldry. The palette comes from their kiosk family in the [art North Star](../NORTHSTAR_SPEC.md) and the [expansion spec](../NORTHSTAR_EXPANSION_SPEC.md).

## Layout and type

Use default alignment on all station hit rectangles in a `fullscreen 0` `640x480` menu. Rectangles below use `x y w h`. Adjust coordinates by a few virtual units to fit the shipped fonts. Reserve at least 18 units left/right and 20 top/bottom for on-screen furniture. Use 12-unit inner margins on the common frame, 8–12 between groups and a minimum 6-unit text inset. Text decorations should never intercept a click.

| Screen | Stations and anchors |
| --- | --- |
| Shared wide station | Plate `18 20 604 440`, header y=24–66, content x=30–610 and y=70–414, footer y=417–453. Points at the right edge, context immediately left of points, feedback left and a roughly `100x27` Close control right |
| Perks | Standard and Tier II share one `396`-wide lane with a seam at x=228. Apex begins at x=438 and is 172 wide. First action y=91. Nine 34-unit paired rows use a 36-unit pitch. Five Apex rows each use 61 units at a 65-unit pitch |
| Class | The class rule occupies y=70–100. Four dossiers in a 2x2 grid at x=30/326, y=110/260, each `284x140`, with a shield slot, three fact lines and a bottom-right action slot |
| Arsenal | Stack four shallow trays. Melee upgrades start at x=30/226/422. Primaries and gear use x=30/324 with 286-unit widths. The first three section labels and rows begin at y=70, 129 and 227. Squad shelf starts at y=327 with a full-width count and hire line, then three 188-unit owner slots |
| Pack-a-Punch | Centered plate `64 68 512 344`. Held weapon at `76 127 488 38`. Two `488x78` steps begin at y=176 and y=262. Header, points and footer follow the shared pattern inside this smaller plate |
| Co-op Server Setup | Preserve stock `fullscreen 1` and the stock background. Keep the comparison and map pane inside the centered 604-unit width. Mode choices x=30, map/details x=328, each 282 wide, header about y=74. Group the eight host fields under the two panes. The four settings columns use x=30/177/324/471 with a 147-unit pitch. Back and Apply sit on the same y=417–453 footer rail. Keep the stock sign-in indicator in safe space outside the form |

The station transform verified by [the click harness](../../../scripts/waw_harness/menu_rects.py) is `s = min(w/640, h/480)` around the client center. At 1280x720 this is `1.5x` and a 160px horizontal offset. At 1920x1080 it is `2.25x` and a 240px offset. The world remains visible in those wings. Fullscreen front-end backgrounds may extend across the wings. Center foreground geometry using the stock front-end alignment conventions and measure it in game. The station transform is calibrated for default-aligned script menu items.

| Role | WaW face | Starting `textscale` | Target ink height at 640x480 | Target floor at 720p / 1080p |
| --- | --- | --- | --- | --- |
| Title | `UI_FONT_OBJECTIVE` | `0.7–0.85` | 16–19 units | 24px / 36px |
| Row title, points | `UI_FONT_BOLD` or `UI_FONT_NORMAL` | `0.45–0.6` | 11–13 units | 16px / 24px |
| Effects, prices, state, feedback | `UI_FONT_NORMAL` | `0.4–0.5` | At least 9 units | 13px / 20px |

Measure actual ink in a live capture. `textscale` multiplies native font metrics. HTML font sizes use CSS pixels. Tune with `textalignx` and `textaligny` and keep a short second line for long state or effect text. Use fixed right-aligned state/price lanes and short hand-wrapped copy where space is tight. Icons are 24 units in paired rows, 19 in Apex title strips, 46 in class dossiers and 38 on the press. Color is supplemental to every text label. Use ASCII in menu copy and stock localized strings for existing stock controls.

## Choices and feedback

Each action has a **name, one useful effect, and one live action or state field**. Reserve numbers in the title for product names or genuine tier labels. The station's balance is the only recurring points readout. Explain costs once as `BUY 5000`, `UPGRADE 5000`, `SELECT 7000`, `SWAP 7000`, or `AMMO 2500`. In the shop context those numbers are points. Use `NEED 5000` for the total price when short. Keep the action in the same place as funds and ownership change.

| State | Appearance and copy |
| --- | --- |
| Ready | Whitewash name and brass action. For an owned inactive melee item show `EQUIP FREE`. An owned finite-ammo primary with room in its reserve shows an ammo action |
| Focused | Gold title/action and a 3-unit gold left rail on a lighter warm backing `#473B26`. Preserve WaW's `mouse_over` and `mouse_click`. The focus change stays inside the existing hit rectangle |
| Owned / equipped / maxed | Olivgruen backing and a distinct label, e.g. `OWNED`, `EQUIPPED`, `ACTIVE`, `UPGRADED`, `MAXED (II)`, or `AMMO FULL`. Portal Grenade shows `READY (n)` including zero charges. An equip or refill action remains visibly available where applicable |
| Short on points | Normal title and muted warm status `NEED <cost>`, with no ready-action gold backing |
| Prerequisite / unavailable | Dark row, muted label, readable reason in the action lane. Use `GET TIER I`, `GET BOWIE`, `GET WAR CLUB`, `HOLD A PRIMARY`, `PACK-A-PUNCH FIRST`, `HIRE FIRST`, or `DISABLED`. For a full squad show `SQUAD FULL` and the shared count beside Hire |

For locked or short states, the original button can still route a click to GSC for the denial message. Keep those hit targets and avoid painting an active purchase highlight on denied or completed actions. Display the real `ui_bz_feedback` in the footer after attempts, including failed attempts. When the value is the station's generic opening prompt, substitute the short local help shown in the corresponding reference. Clear transient focus on close and refresh values on reopening. No confirmation screen is required.

### Specialty Perk Station

Pair Standard and Tier II on the same horizontal rule. Keep the existing order from Juggernog through Lightweight. The paired rows are Juggernog, Speed Cola, Double Tap, Quick Revive, Stamin-Up, Mule Kick, Armor Piercing, Lucky and Lightweight. Every Standard row gets a plain-language outcome. The facing Tier II cell names its effect and uses the baked II mark, which saves repeating the perk name. Both cells keep their own action lane and independent hit rectangle. Show the Quick Revive II protection as two seconds after a revive. Longer help can explain that this protects both players, and that Lucky II rolls a 50% bonus-drop chance with a two-per-round shared bonus cap. The shared horizontal rule connects the tiers. `GET TIER I` explains the prerequisite.

Use the four `specialty_*_zombies` stock materials for the classic perk row (Juggernog uses `specialty_juggernaut_zombies`, Speed Cola `specialty_fastreload_zombies`, Double Tap `specialty_doubletap_zombies`, Quick Revive `specialty_quickrevive_zombies`). Use the current `bz_icon_perk_*` base and baked `*_t2` assets for the remainder and the full Tier II column. See the [HUD material mapping](../../../mod/maps/_bz_perks.gsc). Place the Apex medals in the right column, ordered Double Ammo, Lightweight Heavy, Second Chance, Blast Shield and Grenadier. Show class and points in the header. Help tells the player to buy Tier I first and that downing loses perks. For Gauntlet copy, distinguish losing perks on a down from carrying held perks between Stages.

### Class Altar

Show Field Medic and Titan on top, Assassin and Broker below. Each gets the matching `bz_icon_class_*` shield and three decision-relevant facts. Field Medic reads as half revive time, instant with Quick Revive, with a reserve magazine every 23 seconds and a smaller nearby ally refill. Titan doubles maximum health and weapon damage while crouched or prone, and draws nearby zombies first. Assassin gives 5x headshot damage, lets the player walk through zombies they touch, and extends melee behind them. Broker gives 1.5x personal points, gives nearby allies 1.25x points, and reduces Mystery Box spins to 475. The [playtest guide](../../playtest-guide.md) settles edge cases.

Keep the current class in the header and emphasize the active dossier. Use only the action lane for the 7000-point Select/Swap price. Explain that the class survives being downed and carries into the next Gauntlet Stage. The footer says a new class replaces the current choice.

### Squad Station (was Arsenal & Squad Station)

> Since ADR-0011 the Squad Station keeps only the Companion shelf (olive `BZ_ST_SQUAD_*` enamel, compact 604x200 frame); the melee, primary and gear trays below are retired.

Use four visually distinct trays in a single view. Give each tray its own rule, repeat the same label/effect/action positions, and keep the shared squad count in the tray that consumes it. This keeps every live action directly reachable during a round.

1. **Melee & ordnance upgrades.** PaP Knife, PaP Bowie, PaP Cluster. If Bowie is missing, name it as the requirement. Use PaP only where the station's familiar short product names need it.
2. **Special primaries.** Acid Sprayer, Cryo Cannon, Multi-Crossbow, Blade Boomerang. Pair purchase/refill state with a short weapon effect. An owned Blade Boomerang stays `OWNED`. Finite-ammo weapons distinguish `AMMO <price>` from `AMMO FULL`. Keep the existing Mule Kick and Pack-a-Punch compatibility accurate if adding longer help.
3. **Melee slot & gear.** War Club next to PaP War Club, Bowie Knife next to Portal Grenade. Keep `MELEE` in the header. Indicate which melee is equipped, that previously purchased melee can be swapped free, and whether PaP War Club requires a War Club. Call out Portal charges in its state.
4. **Squad Companions.** Put `Squad n/4 (players + companions)` and `Yours n` next to Hire. A hire costs 5000 and starts with a Rifle. Keep three owner slots in hire order. Name the soldier and current weapon in the first line and put the next tier and its cost or blocking reason in the second. The tiers go Rifle → SMG (3000) → LMG (5000) → Wonder (10000). Empty slots say `HIRE FIRST`. Completed slots say `MAX`. Hide the existing gated shelf when Companions are switched off.

The default footer can describe ammo refill or the named Companion target. Use a short focused help variant where it fits. In Gauntlet, Companions carry tiers across Stages and the newest Companions can be displaced when players fill the squad. Use a focused capacity help line such as `New players take slots from the newest hires.` Stock Use, reviving and station interactions take priority over Companion orders. Keep this in Companion help if space permits. Keep persistence copy specific to the row or omit it from the row. In particular, purchased melee and equipment persist where the existing state restores them. Held primary ownership and ammo follow their existing rules. Use [the persistence rules](../../playtest-guide.md) for any longer help copy instead of one blanket permanence promise.

### Pack-a-Punch Station

The held-weapon readout spans both steps. Show `Pack-a-Punch` followed by `Double Pack-a-Punch`. Use a simple engraved `I` text tile and the existing `bz_icon_pap2_badge` for step II. Show 5000 in the action lane of each eligible step, `HOLD A PRIMARY` for an ineligible weapon, `PACK-A-PUNCH FIRST` for step II on an eligible unupgraded gun, `UPGRADED` for step I once complete, and `MAXED (II)` for completed step II. Include the second stage's +75% damage and +50% reserve ammo. Keep the footer focused on the currently held primary. The native Der Riese machine path stays intact.

### Mode select and lobbies

Use the co-op setup as the three-mode comparison. Put Classic, Enhanced and Gauntlet in that order. Classic is the original game with a single-map picker. Enhanced adds the station systems and Companions on any selected stock Zombies map. Gauntlet adds continuous Stages with a randomly announced Next Map, escalating rounds and carryover between Stages. Give selected mode a persistent `SELECTED` marker distinct from transient focus. Show the stock `UI_MAPPREVIEW` and `maplist` for Classic and Enhanced. In Gauntlet, use the same preview slot with the chosen Start Map and four map choices for a fresh Run, or the actual queued map and status for a continuation. Clearly mark the Start Map selection and keep all stock server controls reachable. Classic retains the stock game type options where applicable. Solo Gauntlet and Roguelite entries open a Start Map picker with four fixed launch actions, with mode descriptions in the relevant stock choice/preview area.

The host setup footer applies settings. Label its fresh and queued variants `APPLY FRESH RUN` and `APPLY NEXT STAGE`. The lobby starts or resumes play. Its action can say `START FRESH RUN` or `CONTINUE RUN` with the queued map and Cycle/Stage beside it. Keep the distinction between a reset and a queued launch in the banner even when the user never reopens setup. Condense both lobby banners to a single warm title strip with an optional continuation line, aligned to their current anchors. Enhanced can say `Single map | Perks, classes, arsenal and Companions`. Generate build text from release metadata if available, or suppress the literal version readout without removing its item name. Keep the stock player list and launch gating. Preserve the actions bound to Accept, Start and Back.

## Build and runtime limits

- Map the mockups to fixed `itemDef` rectangles, `WINDOW_STYLE_FILLED`, tintable `WINDOW_STYLE_SHADER`, 1-unit dividers and `ITEM_TEXTSTYLE_SHADOWED` where needed. The menu engine lays out explicit rectangles and draws flat fills or materials. CSS flow, filters and overflow clipping are unavailable. Gradients or shaped corners require a prebuilt material. The reference uses flat backing, rectangular edges and short manual copy. The photos represent the existing world, background and map preview.
- Keep one clickable `itemDef` per response and make stacked icons and text `decoration`. Use bounded expressions such as `exp text(dvarString(...))`, a short `visible when(...)`, or a stock focus item/group pattern. WaW's parser and fastfile have finite item, expression and asset storage. There is no verified numeric item/operand ceiling for this Steam build in the repo. The current station sources contain 62 Perks, 54 Arsenal, 21 Class and 15 PaP items. Use **at most 150 itemDefs per station as a design budget**, including macro expansion, and avoid copying the whole row for every visual state. Validate command and expression syntax against the stock sources and compiler.
- Reuse existing linked HUD and stock materials. The design needs **zero new materials, zero added GSC shader precaches and zero FX**. The browser icon atlas packs existing art for browser rendering. WaW uses one named material per icon. If an assumed stock shader is unavailable in any of the four map zones, use a filled rectangle, or wire up the already-shipped material and verify link/precache headroom. At most one optional small shared plate texture is warranted after measuring headroom. Adding a texture would require the material in the fastfile, its image in the archive, and a slot if newly precached. A texture is unnecessary for matching the target.
- The legacy `ui_bz_*` strings are already usable as dynamic text. Known exact states can receive fixed labels/colors using simple comparisons. Use GSC display data for any split that requires parsing a live name, price or status. Companion identity is currently embedded in one line, the hire price is embedded in the squad readout, and finite-ammo refill status can still say `AMMO` when the player cannot afford it. For a menu-only pass, reserve space for those full strings (wrap the tier line if needed), let `ui_bz_companion_status` own the hire price, and retain server denial feedback. The exact mockup split and pre-click refill/Companion affordability need additive per-player presentation values from the existing sync points, with legacy dvars and server authorization preserved. Derive prices and states from gameplay data and existing gates. Avoid per-frame dvar updates.
- Link the existing menu build, check all four maps for shader resolution, and use real client captures at 720p and 1080p. Check fresh and queued co-op views separately. A host-only screenshot cannot establish guest CVAR or purchase parity.

## Interface that survives the redesign

Keep the action names below as literal items with numeric, default-aligned rects in the staged station source. The harness extracts these before engine preprocessing. Renaming a clickable item, hiding it behind another page, or moving its name/rect into an unexpanded macro can break current live tests even when a human can click it. Decorative-only names can be reorganized if no references remain. Preserve one exact `scriptMenuResponse` per purchase and the paired status items where existing consumers expect them. Both the Close button and `onEsc` send `close` and close the menu.

| Menu | Existing action item names → exact response |
| --- | --- |
| `bz_station_perks` | `btn_perk_<id>` → `buy_perk:<id>` and `btn_t2_<id>` → `buy_t2:<id>`. Both use `juggernog, speed_cola, double_tap, quick_revive, staminup, mule_kick, ap, lucky, lightweight`. `btn_apex_<id>` → `buy_apex:<id>` for `double_ammo, lightweight_heavy, second_chance, blast_shield, grenadier`. `btn_perks_close` → `close` |
| `bz_station_class` | `btn_class_<id>` → `buy_class:<id>` for `medic, titan, assassin, broker`. `btn_class_close` → `close` |
| `bz_station_arsenal` | `btn_pap_knife`, `btn_pap_bowie`, `btn_pap_cluster` → `buy_pap:pap_knife`, `buy_pap:pap_bowie`, `buy_pap:pap_cluster`. `btn_elem_<id>` → `buy_element:<id>` for `acid_sprayer, cryo_cannon, multi_crossbow, blade_boomerang`. `btn_gear_<id>` → `buy_gear:<id>` for `war_club, pap_war_club, equip_bowie, portal_grenade`. `btn_companion_<id>` → `buy_companion:<id>` for `hire, upgrade_1, upgrade_2, upgrade_3`. `btn_arsenal_close` → `close` |
| `bz_station_pap` | `btn_pap_single` → `buy_pap:single_pap`, `btn_pap_double` → `buy_pap:double_pap`, `btn_pap_close` → `close` |

The live scenarios include geometrical tests on `btn_perk_juggernog`, rejection clicks on insufficient points and prerequisite states, and direct or generated names for all relevant perk, class, Arsenal, Companion and PaP rows. The response-set tests compare every station action including Close. Use the [scenarios](../../../tests/scenarios/), [menu harness](../../../scripts/waw_harness/menu_rects.py) and [station contract tests](../../../tests/test_bz_stations.py) as the selector sources.

| Scope | Dvars and front-end anchors |
| --- | --- |
| Shared station fields | `ui_bz_score`, `ui_bz_feedback`, `ui_bz_class`, `ui_bz_companions_enabled` |
| Perks and classes | `ui_bz_perk_*`, `ui_bz_t2_*`, `ui_bz_apex_*`, `ui_bz_class_*`. Keep the listed action IDs and preserve values including `OWNED`, `BUY`, `NEED`, `UPGRADE`, `REQ TIER 1`, `ACTIVE`, `SELECT` and `SWAP` |
| Press, arsenal and squad | `ui_bz_pap_weapon`, `ui_bz_pap_single_pap`, `ui_bz_pap_double_pap`, `ui_bz_pap_pap_knife`, `ui_bz_pap_pap_bowie`, `ui_bz_pap_pap_cluster`, `ui_bz_elem_*`, `ui_bz_melee_slot`, `ui_bz_gear_war_club`, `ui_bz_gear_pap_war_club`, `ui_bz_gear_equip_bowie`, **`ui_bz_portal`**, `ui_bz_companion_status`, `ui_bz_companion_up1` through `ui_bz_companion_up3`. Keep state semantics including `NO WEAPON`, `UPGRADED`, `REQ PAP`, `MAXED (II)`, `REQ BOWIE`, `REQ WAR CLUB`, `DISABLED`, `AMMO`, `FULL`, `EQUIP FREE`, `EQUIPPED` and `READY (n)` |
| Mode setup | `pc_gamesetup_coop`, `back`, `maplist`, `mappreview`, `accept_classic`, `accept_bz_enhancements`, `accept_gauntlet_fresh`, `accept_gauntlet_queued`. Preserve `waw_game_mode` values 0/1/2, `gauntlet_enabled`, `bz_enabled`, all its subsystem gates, stock server field dvars, map/gametype dvars, and the setup open/close and accept order. The three focused choice rows can be new `mode_classic`, `mode_enhanced`, `mode_gauntlet` items if replacing the single toggle. Bind them to the same selection effects and make reselection preserve the current Run |
| Lobby and Run routing | `gauntlet_pending_transition`, `gauntlet_lobby_status`, `gauntlet_next_map`, fresh lock, queued map handoff, and the full existing reset macro. Keep `bz_lobby_banner_bg`, `bz_lobby_status_text`, `bz_lobby_build_text`, `gauntlet_lobby_banner_bg`, `gauntlet_lobby_fresh_status`, `gauntlet_lobby_queued_status`, `gauntlet_maplock_*` and `gauntlet_lobby_queued_bz_*` as anchors |

The stock economy, grants, gates, persistence, sounds and server-side rejections are source contracts. Standard and Tier II prices come from the catalog (Tier II costs twice Standard), Apex costs 10000 each, classes cost 7000, both weapon PaP stages and the listed add-ons cost 5000 each, Bowie costs 3000, and the Companion ladder remains sequential. Keep client-local text and feature gates even when two players have the station open together. Consult [station sync and routing](../../../mod/maps/_bz_stations.gsc), [Companion sync](../../../mod/maps/_bz_companions.gsc), [the price catalog](../../../mod/maps/_bz_rules.gsc), [mode macros](../../../mod/ui/gauntlet_menus.inc), and [the build patcher](../../../scripts/verify_hud_menus.py).

## Audit coverage

| Audit finding | Target change |
| --- | --- |
| 1–2. Crowded Arsenal and unclear Companion target | Four ruled purchase trays, right-aligned actions, a shared capacity line, and a named current/next tier per owner slot. Split dynamic text needs the display bridge described above |
| 3–4. Abbreviated or absent perk effects and disconnected tiers | Short Standard effects, a shared Standard/Tier II line for each perk, a text prerequisite, and a dedicated Apex lane |
| 5–6. Class jargon and misleading permanence | Actionable class facts, one active class, explicit down/Stage behavior, and row-specific gear rules |
| 7–9. Unclear PaP target, repeated prices and ambiguous states | Held primary above both operations, one dedicated live state/price lane, legible explicit lock reasons, and distinguishable readiness and ownership |
| 10. Shallow mode comparison and fresh/queued ambiguity | Mode summaries, stock preview and clear locked route, distinct Apply vs lobby Start/Continue copy, and a version readout tied to real build metadata or hidden |

## Reproduce the references

The HTML and [shared CSS](mockups/plate.css) are static visual examples. The stock/linked HUD image previews were extracted from the local WaW images. The Nacht thumbnail represents stock `loadscreen_nazi_zombie_prototype`. The front-end backdrop uses a stock American menu image, and the station background is from the supplied Der Riese gameplay capture. These images are documentation inputs. Chromium uses Nimbus Sans Narrow and Arial/Liberation Sans as practical approximations to the WaW faces.

Run Chromium from the repository root.

```bash
mockup_dir="$PWD/docs/art/menus/mockups"
for screen in perks classes arsenal pap mode-select; do
  chromium --headless=new --hide-scrollbars --force-device-scale-factor=1 \
    --window-size=640,480 --screenshot="$mockup_dir/$screen.png" \
    "file://$mockup_dir/$screen.html"
done
```
