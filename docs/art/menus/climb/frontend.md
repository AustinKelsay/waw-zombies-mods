# Front-end menu climb

Scope covers Solo, co-op Game Setup and co-op lobby status. Scores follow the [menu rubric](../RUBRIC.md) in category order, with theme fit judged against the retail PC front end. The [mode-select mockup](../mockups/mode-select.png) informs the comparison, map context and action copy. The stock list layout, smoky background, light-grey text and stock focus win over the mockup's framed panels and brass treatment.

## Baseline · 28/50

| Theme | Structure | Layout | State | Readability | Total |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 6 | 5 | 6 | 5 | 6 | **28** |

- Theme 6. Classic Game Setup uses retail controls and preview. Fresh Gauntlet adds a gold frame and a blue footer, and Enhanced adds a cyan lobby box.
- Structure 5. The three Game Setup choices are behind one unlabeled comparison toggle. Solo's two mod entries give no description.
- Layout 6. The lobby banner starts on the same line as Challenges, and the build ID partly covers the map preview. The Game Setup form and picker remain aligned.
- State 5. Fresh setup names Nacht and shows Cycle 1, Stage 1, and the queued banner includes the next Stage. Both setup states still use OK, and both lobby states use Start Match.
- Readability 6. Stock labels are readable at 720p. The boxed Gauntlet copy and the Enhanced lobby summary use substantially smaller type.

Original 1280×720 captures are in `~/Games/waw-zombies-dev/menu-hc/baseline/prototype/` (`solo_menu.png`, `game_setup_{classic,enhanced,gauntlet}.png`, `lobby_{enhanced,gauntlet,gauntlet_queued}.png`). Retail references are in the sibling `stock/` directory. The Classic baseline shows the stock Campaign Co-op game type. The wording and comparison account for Classic Zombies alongside that unchanged stock selector.

## Iteration 01 · Co-op mode comparison · 35/50 · kept

| Theme | Structure | Layout | State | Readability | Total |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 7 | 7 | 7 | 7 | 7 | **35** |

- Theme 7. Fresh Gauntlet uses the retail preview slot and light-grey text without the colored map box.
- Structure 7. Enhanced setup shows the feature summary in the same list as the other choices, above the server settings.
- Layout 7. The preview and setting columns stay anchored. Selection shifts its title baseline by a few pixels, and the longer mode summaries need a tighter width for 4:3.
- State 7. The `SELECTED` marker stays visible with the pointer parked. Fresh setup shows the fixed map and `Apply Fresh Run`; the stock lobby still says `Start Match`.
- Readability 7. Mode explanations and fresh map details use stock small type. The lobby's baseline copy still limits the score.

Test-profile build audit passed. Captures are in `~/Games/waw-zombies-dev/menu-hc/frontend/iter-01/`.

## Iteration 02 · Lobby launch and status · 41/50 · kept

| Theme | Structure | Layout | State | Readability | Total |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 9 | 8 | 8 | 8 | 8 | **41** |

- Theme 9. Enhanced and Gauntlet use the retail typography and a faded rule in the same lane below Challenges.
- Structure 8. The queued lobby pairs `CONTINUE RUN` with the next Stage and map. The build ID sits in the footer beside the existing navigation.
- Layout 8. Neither lobby status overlaps Challenges or the map preview at 1280×720. The Game Setup title shift remains.
- State 8. The fresh and queued actions have separate labels at the same location. The engine's party status in the upper right still refers to the stock Start Match action.
- Readability 8. Enhanced and queued status lines are legible at 720p. Solo still has bare mode names.

Test-profile build audit and 81 targeted offline tests passed. Captures are in `~/Games/waw-zombies-dev/menu-hc/frontend/iter-02/`.

## Iteration 03 · Solo mode descriptions · 42/50 · kept for polish

| Theme | Structure | Layout | State | Readability | Total |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 9 | 9 | 7 | 9 | 8 | **42** |

- Theme 9. The descriptions use stock small text on the Solo background.
- Structure 9. The Gauntlet rules and the Enhanced destination sit beside the corresponding entries.
- Layout 7. The Gauntlet description begins against the end of the label in the 720p capture. Both descriptions need a wider gutter.
- State 9. The Solo Gauntlet description says the action starts a new Run on Nacht. Enhanced names Der Riese, the map this button already launches.
- Readability 8. Both descriptions are individually readable at 720p. The title-to-summary spacing makes their boundary hard to scan.

Test-profile build audit passed. Captures are in `~/Games/waw-zombies-dev/menu-hc/frontend/iter-03/`.

## Iteration 04 · Front-end alignment and queued context · 45/50 · kept

| Theme | Structure | Layout | State | Readability | Total |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 9 | 9 | 9 | 9 | 9 | **45** |

- Theme 9. The Gauntlet setup uses the same preview size, smoky background, font and shadow treatment as the stock setup. The new selection marker uses stock focus gold.
- Structure 9. Enhanced has a comparison row, a read-only Nazi Zombies game type, and the stock four-map picker. The lobby pairs its launch choice with the map information above the preview.
- Layout 9. The Solo descriptions have a shared gutter from the menu entries. The setup title baselines stay fixed across selected modes, and the settings and preview have separate lanes.
- State 9. Fresh setup shows the fixed starting map and Cycle 1 / Stage 1 of 4. The queued lobby explicitly marks the queued Run and offers `CONTINUE RUN`. The retail party prompt still uses Start Match.
- Readability 9. The fixed-map reason, mode summaries and lobby status use the stock small font with shadows, clear at 720p.

## Iteration 05 · Stock arena art on queued setup · 45/50 · kept

| Theme | Structure | Layout | State | Readability | Total |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 9 | 9 | 9 | 9 | 9 | **45** |

The queued Der Riese setup had shown the full loading-screen schematic while the lobby showed the arena thumbnail. Setup now uses the stock lobby's map-table image lookup, keyed to the locked starting map or the queued map. The queued setup and lobby show the same Der Riese preview. Fresh setup still shows Nacht. Layout, state copy and type treatment retain the previous iteration's scores.

### Before and after

[Before, front end at 1280×720](/home/plebdev/Games/waw-zombies-dev/menu-hc/frontend/before.png) · [After, front end at 1280×720](/home/plebdev/Games/waw-zombies-dev/menu-hc/frontend/after.png)

![Baseline Gauntlet Game Setup](/home/plebdev/Games/waw-zombies-dev/menu-hc/baseline/prototype/game_setup_gauntlet.png)

![Final Gauntlet Game Setup](/home/plebdev/Games/waw-zombies-dev/menu-hc/frontend/iter-05/game_setup_gauntlet.png)

[Queued Game Setup](/home/plebdev/Games/waw-zombies-dev/menu-hc/frontend/iter-05/game_setup_gauntlet_queued.png) · [Gauntlet selected while Enhanced has focus](/home/plebdev/Games/waw-zombies-dev/menu-hc/frontend/iter-05/game_setup_gauntlet_focus.png)

The 720p originals and manifest are in `~/Games/waw-zombies-dev/menu-hc/frontend/iter-05/`. The comparison sheets collect the front-end views. The scores use the full client frames.

### Verification

The release and test profile audits passed. Both reported zero missing asset references. The release fastfile had zero test symbols. The release and test manifest IDs start with `05756f75a5fe69e1` and `7a47f32f1c238f48`, respectively.

Real LAN-lobby input verified the stock game type control, all three mode choices, the fresh Nacht lock, and both Gauntlet Apply actions. Reselecting Gauntlet preserved the queued Der Riese Stage. Continue Run restored Der Riese after the host view was deliberately pointed at Nacht, and the stock two-player requirement still opened its dialog. These checks use a private copy of the playtest prefix and a queued-state fixture.

`python3 -m unittest discover -s tests` ran 1,395 tests successfully, with 1 skipped. The menu integration assertion covers the three direct choices and their existing `waw_game_mode` IDs.

The private-prefix co-op verifier passed all seven cases, including queued lobby handoff and fresh-Run reset. The PR-tier `gauntlet_coop_stage_in_place` scenario passed with Verruckt loaded as Cycle 1, Stage 2 and the host's points carried over. `coop_gauntlet_transitions` was blocked because there was no second licensed LAN peer configured.

The HUD verifier passed both the Gauntlet HUD lifecycle and the Classic no-HUD check on retry. The retry used the harness's dialog responder to dismiss the retail hardware-settings prompt on the verifier's private display.

Native 1920×1080 captures remain unverified. Windowed WaW raised an unhandled exception during the offline-profile transition. Fullscreen reached the retail profile dialog, which the input probe did not dismiss. The follow-up was still queued behind the shared game-slot and memory limits. The score is based on native 1280×720 captures.
