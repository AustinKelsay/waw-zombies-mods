# End-to-End Verification Runbook (`waw_gauntlet`)

This runbook documents how operators and agents run the automated verification quality gate for **Classic Mode**, **Enhanced Mode**, and **Zombie Gauntlet** across all four stock Call of Duty: World at War Nazi Zombies maps (`nazi_zombie_prototype`, `nazi_zombie_asylum`, `nazi_zombie_sumpf`, `nazi_zombie_factory`).

---

## Quick Commands

### Full hands-off quality gate (`plebdev-ultra`)

Runs offline contract tests, compiles `mod.ff` + `waw_gauntlet.iwd`, and executes every in-engine Steam/Proton scenario sequentially. Every stage deploys into and launches from the isolated playtest prefix; the Steam prefix you play from is only written with `--deploy-steam`, so a gate run never overwrites a playtest copy:

```sh
python3 scripts/verify_e2e.py
```

### Fast offline check (dev laptops without Steam/Proton/WaW)

Runs only the pure Python unit and GSC contract tests:

```sh
python3 scripts/verify_e2e.py --offline-only
```

### Build profiles, dist layout, and the manifest

`scripts/build_mod.py` builds one of two profiles (`--profile release|test|all`, default `release`):

| Profile | Output | Contents |
| --- | --- | --- |
| `release` | `dist/release/waw_gauntlet/{mod.ff,waw_gauntlet.iwd}` + `dist/release/manifest.json` | What players install. Drops `maps/_bz_selftest.gsc` and any `_bzt_*` file from `mod.ff` and the `.iwd`, and stages `mod/profiles/release/maps/_bz_test_seam.gsc`, whose functions return production defaults and read no dvars. |
| `test` | `dist/test/waw_gauntlet/...` + `dist/test/manifest.json` | What the live verifiers launch: live self-tests plus every `gauntlet_test_*` / `bz_test_*` knob, read only through `maps\_bz_test_seam`. |

- `dist/waw_gauntlet/` is a compatibility symlink to `dist/test/waw_gauntlet/`, so every verifier's `--skip-build` keeps reusing the test build. Only test builds move it.
- The gate's `build-deploy` stage runs `build_mod.py --profile test`. With `--deploy-steam` it runs `--profile all --deploy`. The Steam prefix only ever receives the **release** build: `build_mod.py --deploy` refuses `--profile test`, and each verifier's `--deploy-steam` builds (or, with `--skip-build`, reuses) `dist/release/` for Steam while the playtest prefix gets the test build.
- Before linking, each profile is audited on its staged tree and the build fails on any finding:
  - **Test symbols (release only):** no `_bz_selftest`, no `_bzt_`, and no quoted `gauntlet_test_*` / `bz_test_*` dvar (or any `*_test_*` dvar in mod-owned files) outside comments. After linking, the compiled `mod.ff` and the `.iwd` member list are checked again.
  - **Zero FX:** no `fx,` entries in the staged `mod.csv`, and no linked `bz_*` weapon file pulls an FX outside the verified stock set.
  - **Asset closure:** every `#using_animtree`, `%xanim`, weapon (`PrecacheItem`/`GiveWeapon`/...), material, xmodel, and `LoadFX` reference in the staged scripts and menus resolves to `mod.ff`/`.iwd` or to the stock zones of every map that loads the script. This catches the `#123` class (an animtree or dog xanim nobody ships). Builds probe the installed zones. Offline tests use the committed inventory `tests/fixtures/stock_map_assets.json`. Refresh it with `python3 scripts/build_audit.py --refresh-stock-inventory` after a test build.
- `dist/<profile>/manifest.json` is deterministic (no timestamps). It records `build_id` (SHA-256 over the profile and both artifact digests), `profile`, `version`, the SHA-256 and size of `mod.ff` and `waw_gauntlet.iwd`, every `.iwd` member's SHA-256, every staged fastfile input from `mod.csv` (with the staged file's SHA-256), and the audit results.

### Clean-prefix release smoke (`plebdev-ultra`)

Boots the shipping build with nothing else in the mod folder, so no loose file can mask a missing asset:

```sh
python3 scripts/build_mod.py --profile release
python3 scripts/smoke_verify.py --clean-prefix --skip-build --modes 0 1
```

It reflink-copies `~/Games/waw-zombies-dev/playtest` to a disposable `~/Games/waw-zombies-dev/clean-smoke-<pid>/` (`/tmp` is quota-limited). It then empties `mods/`, stages only `dist/release/waw_gauntlet/mod.ff` + `waw_gauntlet.iwd`, and boots all 4 stock maps in Classic (`0`) and Gauntlet (`1`). Each run fails on the usual fatal signatures, on any `missingasset.csv` entry naming a waw_gauntlet asset, or on loose files appearing in the mod folder. Per-run `missingasset.csv` copies land in `.smoke_logs/clean_<map>_gauntlet<mode>.missingasset.csv`. The disposable prefix is torn down (`wineserver -k`/`-w`, then deleted) unless `--keep-clean-prefix` is passed. Neither the playtest prefix nor the Steam prefix is written.

### Install fingerprints for co-op parity (`#131`)

Each player hashes their own install and the deployed mod, then the reports are diffed. Both scripts only read: nothing is uploaded, and the only file they write is the report you ask for with `--out` / `-Out`.

Linux / macOS (stdlib only):

```sh
python3 scripts/preflight_fingerprint.py --label host --include-main-iwds --paste > host.txt
```

Windows (paste the output to the host, who saves it as `client.txt`):

```bat
powershell -ExecutionPolicy Bypass -File scripts\preflight_fingerprint.ps1 -Label client -IncludeMainIwds -Paste
```

Compare, on either machine (exit 0 = match, 1 = differs or incomplete, 2 = unreadable, or the same report twice):

```sh
python3 scripts/preflight_fingerprint.py --diff host.txt client.txt
```

```bat
powershell -ExecutionPolicy Bypass -File scripts\preflight_fingerprint.ps1 -Diff host.txt,client.txt
```

- `--paste` (`-Paste`) prints full hashes, sizes, and no folder paths. The only text a player chose that it prints is `--label`. Stock file names are printed. Stray mod files appear as `<known folder>:<known extension> x<count> #<hash>` (`top` is the mod folder itself, `other` hides any other name), stray `.iwd` files as `other x<count> #<hash>`, loose folders as `<folder> x<count> #<hash>`, and a zone or `.iwd` without a stock name is printed as `other-<start of its hash>`. The JSON report (`--out` / `-Out`) contains local folder paths; prefer the paste block for sharing.
- `--diff` (`-Diff`) reads saved blocks (chat quoting is fine) or JSON reports. It rejects a truncated or edited report (a check covers every line of the block, and the same content in JSON, except the local `roots`), two blocks in one file (a `WAW-FINGERPRINT BEGIN` or `END` more than once anywhere in it, so save only the block), repeated lines, and reports from an older script. It also refuses two copies of the same report (equal `check`, exit 2): save the other machine's block, and give the two sides different `--label`s. The check is not a signature: it catches accidents, not someone who recomputes it.
- `MATCH` needs at least one hashed file, the same language, every required file on both sides (an empty file counts as missing), and equal stray files (`layout loose_game_dirs`, `main_iwds`, `mod_extra_files`). `MISSING` lines name what each side lacks; when nothing else differs, the result is `INCOMPLETE` (exit 1). With `--no-mod` the mod files count as missing, so the result is never `MATCH`.
- Hashed: `CoDWaW.exe`, `zone/<lang>/nazi_zombie_*.ff`, `localized_nazi_zombie_*.ff`, `*_patch.ff`, `patch.ff`, `common*.ff`, `code_post_gfx*.ff`, and `<AppData>/mods/waw_gauntlet/{mod.ff,waw_gauntlet.iwd}`. `--include-main-iwds` (`-IncludeMainIwds`) adds `main/iw_*.iwd` and `main/localized_*.iwd`. `<lang>` is `english` when installed, else the stock language folder found (`--lang` / `-Lang` overrides). Keys are lowercase and lookups ignore letter case.
- Listed (`layout`): zone language folders (advisory in a diff), `main/*.iwd` names, loose `raw`/`fx`/`xanim`/`animtrees`/`maps`/`weapons`/`mods` folders in the game folder, and unexpected files in the deployed mod folder. The `#<hash>` is the start of one hash over the group's file contents in path order, so different strays never look the same. It covers the file paths too for loose folders except `mods`; elsewhere names are left out, so a pure rename there is not seen. Large loose folders make the run slower.
- An unreadable file or a wrong folder stops the run with one `ERROR` line and exit 2. The message holds no path.
- The report shape, `digest`, and diff output are the same in both scripts; `tests/test_build_profiles.py` runs the two side by side when `pwsh` is installed. Compare the mod hashes against `dist/release/manifest.json`.

Reading the result for frozen Hellhounds (`#123`) and different elemental FX (`#131`). The client's player runs the Windows steps; the host runs the rest. Work down the table: fix the first row that applies and run the fingerprint again. "Observed on the host" marks facts read from the host's zones that this repo cannot reproduce.

| Evidence | Who | Meaning and next step |
| --- | --- | --- |
| `EMPTY`, or exit 2 | that side | Wrong game folder, an unreadable file (close the game), a damaged, edited, or old report, or the same report saved twice. Run it again (`--game-dir` / `-GameDir`). Nothing is compared yet. |
| `LANGUAGE` line | both | The zone folders have different languages, so no zone was compared and nothing here says a zone is missing. If both installs have one language (`layout zone_langs`), re-run both with it (`--lang` / `-Lang`). Otherwise set both games to one language in Steam and re-run. A language difference is itself a possible `#131` cause: retest after it is gone. |
| `mod/mod.ff` or `mod/waw_gauntlet.iwd` missing or different | both | Different mod builds. Install the same release on both sides (check `dist/release/manifest.json`) and retest before reading anything else into the symptom. |
| `nazi_zombie_factory_patch.ff` or `nazi_zombie_sumpf_patch.ff` missing or different (also when `MISSING` on both sides) | the side that lacks it, or both | The map's `dog.atr` resolves to this zone (`tests/fixtures/stock_map_assets.json`). Observed on the host: no other zone read has its `zombie_dog_*` nodes, and `common.ff`'s `dog.atr` has none. Repair the install (Steam: verify files), retest, then extend the parity check. |
| A base map zone, `common*.ff`, or `codwaw.exe` missing or different | both | Observed on the host: the dog xanim names and the Acid/Cryo FX are in the base map zone. Same install repair. |
| `patch.ff`, `code_post_gfx*.ff`, or `nazi_zombie_asylum_patch.ff` missing or different | both | Not a stock 1.7 match, so the games may differ in engine or shared assets. Same install repair and retest. |
| `localized_*` zones or `main/localized_*.iwd` differ, same language | both | Text and voice only, as far as known. Repair the install, but do not expect it to change dogs or FX. |
| Another `*_patch.ff` (`mp_*`, campaign) or an `other-<hash>` key differs or is on one side | that side | Not expected to load on a stock zombies map. A stock-named file points to a partial or older install: repair it. An `other-<hash>` file is a custom zone or `.iwd`: move it out of the game folder as in the stray-files row. |
| `main/iw_*.iwd` differ or are on one side | both | FX and model images are in these. If only one side hashed them (`NOTE` line), re-run both with `--include-main-iwds`. Otherwise same install repair. |
| `LAYOUT` line for `loose_game_dirs`, `mod_extra_files`, or `main_iwds` (`MISMATCH: stray files differ`), also when only the `#<hash>` differs | the side that lists strays, or both | `players:*` files are each player's own settings and saves, so they normally differ. Look inside first: the player opens the folder and sees what it is (`mods` in the game folder may hold other mods, and `players` may hold saves). Move the stray files to a backup folder outside the game and AppData folders, retest, and put them back if nothing changed. Delete nothing. |
| `MATCH` with `--include-main-iwds` on both sides (no `NOTE` line, and no `LAYOUT` line except `zone_langs`), and the paired client log (`--collect-bundle`) lists `zombie_dog_*` xanims or FX only the client misses | client, then host | The client fails to load stock assets. Only then is shipping the xanims and the map's own `dog.atr` a supported fix. |
| `MATCH` with `--include-main-iwds` on both sides (no `NOTE` line, and no `LAYOUT` line except `zone_langs`), and no client-only log lines | client | Co-op dog round on stock Der Riese without the mod, same two machines. Frozen there too: stock engine or driver. Animated there: the mod, and the next step is a build without the `bz_companion` animtree (playtest.2 and later) and without the `.iwd`'s `_callbacks.csc`. |
| FX differ, dogs aside | both | Compare the same shot with roles swapped, and the two players' graphics settings. The shooter draws the first-person Acid flame table and the observer the third-person one, so one Acid shot need not look the same on both screens. |

### Verification tiers and live scenarios (`#140`)

`verify_e2e.py --tier` picks a cumulative tier; with no `--tier` the full gate below runs unchanged:

| Tier | Stages |
| --- | --- |
| `offline` | `offline-tests` only (same as `--offline-only`; any machine). |
| `pr` | `offline-tests`, `build-deploy`, `classic-gauntlet-smoke`, and `scenarios` restricted to scenarios tagged `pr`. |
| `nightly` | Every gate stage plus every scenario: the 4-map x mode matrix, the visual-oracle calibration, and the co-op scenarios (add `--include-visual-tour` for the optional tour). Failed scenarios are retried once on a fresh boot (see [flake accounting](#report-schema-v2-and-flake-accounting)). |

```sh
python3 scripts/verify_e2e.py --tier pr
python3 scripts/verify_e2e.py --skip-build --scenario smoke_station_open    # one scenario, no rebuild
python3 scripts/verify_e2e.py --skip-build --scenario 'smoke_*'             # ids or globs
python3 scripts/verify_e2e.py --skip-build --scenario 'matrix_*'            # nightly 4-map x mode matrix only
python3 scripts/run_scenarios.py --list                                     # the registry
```

A scenario is one Python file in `tests/scenarios/<id>.py` that defines `SCENARIO = Scenario(...)` (map, dvars, tiers) and `run(ctx)`. Adding or editing a scenario never needs a `mod.ff` rebuild: it arranges state through the test-only agent, acts with real input, and probes/captures. `scripts/run_scenarios.py` groups scenarios that share a map and dvars onto one Proton boot, and reboots cleanly after a failed scenario. Each run writes an evidence bundle to `.smoke_logs/scenarios/<id>/<run>/`: `report.json` (steps, checks, bridge round trips, probes, frames, errors), `console.log`, `dvars.json` (last value of every `dvar set`), `steps/NN_<step>.log`, `frames/*.png`, and `contact_sheet.html`.

The scenario context (`ctx`) offers:

- `ctx.send("<verb> ...")` / `ctx.probe("<kind>")` for the F11 bridge.
- `ctx.input.press/hold/hold_until(...)` and `ctx.input.click_menu_item(ctx.menu_rects, ctx.window, menu, item)` for real XTest input.
- `ctx.wait_event(family, type, since=cursor, **fields)` to wait on fresh telemetry.
- `ctx.capture(label, region=None)`, `ctx.wait_region_stable(...)`, and `ctx.wait_region_change(...)` for frames and pixel checks.
- `ctx.step(name)` and `ctx.check(...)` / `ctx.require(...)` to record evidence.

**Shared live harness (`scripts/waw_harness/`).** Every verifier now launches through these modules:

- `session.py`: the Xvfb + `xfwm4` display, the sanitized Proton environment (Wayland and `__GLX_VENDOR_LIBRARY_NAME` stripped), the canonical `CoDWaW.exe` command line, startup-stall retry, `wineserver -k`/`-w` teardown, the "Set Optimal Settings?" responder, and `EngineSession`.
  - `EngineSession` is windowed (`r_fullscreen 0`, `r_mode 1280x720`) on a 1600x900 Xvfb, so the decorated window is never clipped. Its client area sits at (3, 58).
- `logtail.py`: incremental `console.log` reading, `BZ_EVENT`/`GAUNTLET_EVENT`/`BZT` parsing, map-load epochs (`Loading fastfile '<map>_load'` + `Server Initialization`), fresh-event cursors, and `dvar set` history.
- `bridge.py`, `input.py`, `menu_rects.py`, `capture.py`, `evidence.py`, `scenarios.py`.
- `lease.py` gives each Proton prefix an exclusive, reentrant `fcntl.flock` lease at `<prefix>/.waw_harness.lease`. Playtest deployments wait up to 30 minutes for it. Engine sessions use `WAW_PREFIX_LEASE_WAIT_S` (default 30 minutes, `0` to fail immediately). Worktrees using the ticket queue take the lease in arrival order, including when a runner starts its next boot group. The kernel releases locks on process exit, and the next waiter discards any unlocked tickets left by a crashed process.
- Solo scenarios, the co-op host, and legacy verifiers check the installed `mod.ff` and `waw_gauntlet.iwd` against their expected build before each launch attempt and repair drift while holding the prefix lease. The co-op parity scenario selects its mismatched guest build via `mismatch_command`. The runner removes F11 bridge files while it still holds the prefix lease.
- `build_mod.py` takes a fail-fast linker lease at `<tools_root>/.waw_harness_linker.lease` for the shared linker workspace. Verifiers snapshot fresh artifacts under that lease, then release it before waiting to deploy to the playtest prefix. The deploy takes the prefix lease before the mod-directory lock.
- Scratch directories go under `~/Games/waw-zombies-dev/harness-tmp/`, because `/tmp` is quota-limited on plebdev-ultra.

**F11 bridge and the test-only agent.** `mod/maps/_bzt_agent.gsc` ships only in the test profile, and `--profile release` drops every `_bzt_*` file. It starts from the test seam when `bzt_agent=1`, which the scenario runner sets. It polls every 0.05 s.

- **Transport:** the runner writes `<AppData>/CoDWaW/main/bzt_binds.cfg` (`bind F11 "exec bzt_next.cfg"`) and launches with `+exec bzt_binds.cfg`. Each command is one `bzt_next.cfg` (`set bzt_cmd "..."`, `set bzt_seq <n>`, `set bzt_nonce "<nonce>"`) followed by one F11 press.
- **Replies:** the agent answers `BZT|ACK|seq=<n>;nonce=<nonce>;ok=1|0;...` through `SetDvar("bzt_event", ...)`. A fresh nonce with a stale seq answers `BZT|DUP` and does nothing. Leftover dvars from a previous map are never replayed.
- **Arrange vocabulary (closed):** `ping`, `teleport x y z [yaw [pitch]]`, `face yaw [pitch]`, `points n`, `health n`, `invuln 0|1` (`EnableInvulnerability`), `give_weapon name` (precached weapons only), `spawn_zombie_at x y z`, `spawn_dog_at x y z [yaw [goal_x goal_y goal_z]]` (a live Hellhound that hunts the targeted player, or runs to the goal), `glide_dog_model x y z yaw goal_x goal_y goal_z ms` (the bind-pose negative control: the dog xmodel as an un-animated `script_model`; `ms 0` removes it), `freeze_ai 0|1`, `set_round n` (applies from the next round start), `damage_from_zombie n` (real `DoDamage` with a live zombie as attacker), `roll_drops n x y z` (`#132`: `n` pairs of kills credited to the player through the live patched `powerup_drop()`, 1-40; ends with one `BZT|TRACE|kind=drops;flagged=;plain=`), `zombie_health n` (`#115`: health of every live zombie).
- **Probe vocabulary (read-only):** `probe hud|perks|weapons|world|players|ai|companions` emit `BZT|PROBE|seq=<n>;kind=<kind>;...` before the ACK.
  - `hud` also lists the bottom-left perk icon slots: `icons=<n>;icon_list=<perk_hud key>:<shader>:<x>:<y>,...` (stock-created icons read `stock`).
  - `weapons` also lists `clips=<weapon>:<n>,...` and Grenadier's `grenade_reserve=<pool>:<n>,...` (`-` when empty).
  - `companions` (`#117`) lists `count=<n>;c<i>=<id>/<x,y,z>/<yaw>/<model>/<down>/<health>` in hire order.
  - `perks` also reports `solo_charges=<n>` (Quick Revive Solo charges).
  - `world` also reports stock blockers and power: `doors`, `doors_open`, `door_list=<x>/<y>/<door|elec>/<open>/<cost>,...`, `debris_left`, `debris_list=<x>/<y>/<cost>,...`, `power=0|1|-1` (the `electricity_on` flag; `-1` = no power on this map), `power_switch=<x,y,z>|-`, the Shi No Numa double doors still closed (`ddoors_left`, `ddoor_list=<x>/<y>/<cost>,...`), and `switch_used=0|1|-1` (the Verrückt `electric_switch_used` flag).
- **Trace (read-only sampler, #141):** `trace weapon|origin|spine <1-80 ticks>` ACKs at once and samples the host every 0.05 s on its own thread, then emits one `BZT|TRACE|seq=<n>;kind=...`. `weapon` gives a run-length timeline (`runs=<weapon>@<first tick>+<ticks>,...`, `swaps`, `swing_ticks`); `origin` gives `z0`, `zmax`, `zmax_tick`, `zmin`, `apex_xy`, `air_ticks`; `spine` (`#117`) is one sample of `j_spine4` on each Companion, `s<i>=<model>/<entity yaw>/<offset>/<pitch,yaw,roll>`, and never answers if a body has no such tag. Scenarios call `ctx.start_trace(kind, ticks)`, act with real input, then `ctx.wait_trace(reply)`.
- **Classic Mode:** the agent also starts from `_gauntlet_bootstrap` through the test seam (`bz_test_start_agent`, empty in release), so Classic Mode control scenarios can probe without `bz_init`.
- **Offline guarantees:** `tests/test_bzt_agent.py` proves the agent never calls production purchase, menu, down, or revive entry points, never fakes notifies, and never writes `level.zombie_total` or uses `Float()`. It also proves the vocabulary matches `bridge.py`.
- **Shrinking self-test:** `_bz_selftest.gsc` must match `tests/fixtures/bz_selftest_freeze.json` exactly (functions, check labels, call and line counts), and the fixture only ever shrinks. New live coverage belongs in `tests/scenarios/`. See [API self-tests](#api-self-tests-not-ui-coverage).
- **Pitfalls (S1):** script menus swallow F11 (ESC first), and `wait N` inside a `.cfg` is a no-op (send one command per press).
- **Test build side files:** `build_mod.py --profile test` writes `dist/test/menu_rects.json` (itemDef rects parsed from the staged `.menu` files) and `dist/test/bzt_binds.cfg`. A release build fails if any such file appears under `dist/release/`.
- **Menu clicks:** these map a 640x480 rect with the verified 4:3 pillarbox `screen = client_origin + (160 + 1.5*x, 1.5*y)` at 1280x720 (S2). The fallback is hover plus Return (`activate_menu_item`).
- **Menu click approach:** right after a menu opens, WaW can drop the first pointer motion and click the item under the stale centre cursor (a Quick Revive click bought Tier 2), so `XInput.click` moves to a point 4 px away first, then onto the target.
- **Frame timing:** frames record the real monotonic and wall time of each grab. The visual tour's `manifest.json` now also carries `captured_mono_s` / `captured_wall` next to the event's `game_t_ms`. The windowed frame pipeline trails input by roughly 0.4 s, so assert on pixels with `wait_region_change` rather than grabbing straight after an event.

### Map World State (`#128`, Gauntlet ADR-0002)

- **Ledger:** host dvar `gauntlet_world_state` = `<slug>:<power 0|1>:<x>/<y>,<x>/<y>;<slug>:...`. A key is the bought trigger's origin rounded to integers, in purchase order. All 49 stock triggers on four maps fit in under 512 of the 1024 characters a dvar holds; a write over 1000 is refused and logged.
- **Build:** `inject_world_state_hooks` patches `door_think`, `debris_think` and `double_door_think` in each map's retail blockers script. The result is staged as `_zombiemode_blockers_gauntlet_<slug>` and the map's other staged scripts are pointed at it, so the entry path runs only the hooked copy. Shi No Numa's `nazi_zombie_sumpf_blockers` keeps its name because the map scripts `#include` it. `WORLD_STATE_SCRIPTS` lists the scripts and think functions each map must have; the build fails if one is missing, extra or duplicated, or if any hooked line (including the Der Riese achievement and stat lines) does not match exactly once.
- **Script load:** on Nacht and Verrückt the hooked copy replaces the stock module. On Shi No Numa (through stock `_zombiemode_spawner`) and Der Riese (through stock `_zombiemode`) the stock blockers still load beside it, unused. Cross-file references reached per map, measured on the retail scripts for main and then #128: Nacht 954 to 956, Verrückt 1173 to 1175, Shi No Numa 1308 to 1313, Der Riese 1487 to 1492. Booting Der Riese and Shi No Numa without a precache overflow is the real gate.
- **Replay timing:** after the map is ready, replay settles 0.5 s (Shi No Numa 3.5 s, Der Riese 1.5 s because `bridge_init` raises the bridge for 1 s and power lowers it), then opens one door group every 0.25 s and the power last. A purchase in that window charges normally and cannot open a blocker twice; on Der Riese `opened` can then read one too high.
- **Der Riese free door:** stock `door_think` also opens a door, unpaid, when `is_player_valid( who )` is false. The capture sits at the opening loop, so that opening is recorded too.
- **Telemetry:** `WORLD_STATE_CAPTURE` (`map`, `kind`, `key`), `WORLD_STATE_REPLAY` (`map`, `saved`, `opened`, `missing`, `power`), `WORLD_STATE_SKIPPED` (`map`, `reason=map_not_ready|blockers_unhooked|ledger_full`).

### Real-input solo playthrough scenarios and oracles (`#141`)

Every playthrough boots with `+map` (never `+devmap`), arranges through the agent, acts only with real XTest input (held F, menu clicks, V melee, Space jump, W walk), and asserts on telemetry, probes, and pixels:

| Scenario | Covers | What it proves |
| --- | --- | --- |
| `perk_station_first_buy` | `#129` | Fresh spawn: refused buy at 500 pts, then Juggernog T1 and T2 by real click (`STATION_PURCHASE ... source=ui`, exact debit, `HasPerk`, `probe hud` slot/shader) and the slot-0 pixels against an empty-HUD control. |
| `perk_icons_tier1_row` | `#129` | Verruckt: the four Tier 1 stock perks bought by real click draw the stock icons in slots 0-3 with no duplicate, and the pixels change slot by slot. |
| `station_progression_prototype` | Nacht Station placement | Walk from spawn, buy the stairs for 1,000 points, then open the Class Altar and Pack-a-Punch with held F. The run checks that Pack-a-Punch opened during the 45-second Prep Phase and that each menu responds to Escape after the panel is drawn. |
| `station_progression_asylum` | Verrückt Station placement | Walk the north route from the stock spawn point, buy its five blockers for 4,250 points from the Round 9 Points Floor, and open the power-room Pack-a-Punch Station with held F. |
| `classic_mode_isolation` | Classic control | `bz_enabled 0`: a real held F at the Perk Station spot opens nothing, zero `BZ_EVENT`, stock 500 points, no custom HUD. |
| `solo_down_controls` | Solo controls | Real zombie claws: Quick Revive saves a lethal claw (charge 1 -> 0, no down), then an unprotected one counts a stock down (`player0downs`) and ends the game. `PLAYER_DOWNED` / `PERK_DOWN_RESET` never fire for the last standing player: stock `player_laststand()` parks on `waittill("forever")` before `notify("player_downed")`. |
| `war_club_swing` | `#122` | Arsenal buy, real V swing: smash registers, weapon-swap timeline, recovery ms, and centre obscuration over a frame burst. |
| `default_fov_enhanced`, `default_fov_gauntlet`, `default_fov_classic` | `#150` | `cg_fov` ends at 90 after spawn in Enhanced and Gauntlet and never changes from 65 in Classic. Reads stock script writes, not engine dvar dumps. Host override: `set bz_fov <65-120>` (default 90). |
| `war_club_landing_smash` | landing smash | Real Space then real V in the air: the swing lands as a 360 hit (`landing=1`) at 140u (PaP 210u) hitting zombies behind and beside out to that radius and sparing those past it; a grounded real V stays frontal (`landing=0`, 112u). |
| `boomerang_throw_fx` | playtest bug | Invulnerable host, a frozen zombie 70u ahead in the Nacht lane. Real F + click buys the Blade Boomerang, then a real left click throws it at each tier (base, Pack-a-Punch, Double Pack-a-Punch) while ffmpeg records the window at 30 fps. The throw, hit and catch events fire, no recorded frame grows a green-dominant patch over the pre-throw baseline, and the engine logs no missing sound alias. The fire sound itself is asserted offline (`tests/test_bz_phase2_foundation.py`). |
| `titan_health_gauntlet_carryover` | playtest bug | Nacht to Verruckt, one round per Stage. A Titan with Juggernog I + II (2 x 220 = 440) crosses the Stage Transition: 440 before it, 440 right after the Base Zombies restore, and still 440 after the stock `check_for_jugg_perk()` loop has run many times; Class and Juggernog still owned. Nightly tier only. The co-op revive path is proven offline (`tests/test_bz_classes.py`). |
| `lightweight_station_buy` | ADR-0009 | Lightweight (2,500) and Lightweight II (5,000) bought at the Perk Station by real click: exact debits, `t1` / `t2` in `probe perks`, and the icon slot with its Tier I then Tier II shader. |
| `lightweight_fall_sprint` | ADR-0009 | Vulnerable host. Control without the perk: a real fall from 220u costs health and a held real Shift + W sprint lasts the stock length. After buying Lightweight (Tier I): the same fall costs no health, and the same held sprint runs longer. Sprint is counted from the agent's origin trace `speed_prof` (mean flat speed per 0.5 s; slices at or above 215 u/s, over two back-to-back 80-tick traces, teleporting back every 1.7 s with the keys held). Measured on the rig: stock 7-10 slices, Lightweight 12-14 (it must reach 11 and beat the control by 2). |
| `lightweight_jump_height` | `#121`, ADR-0009 | Stock-jump control, then Tier I alone (still the stock height, no jump event), then Lightweight II: real Space jump apex vs the 156u target and a frozen zombie's head (vertical only, whole flight inside the trace). The engine cuts upward speed to about 300 u/s, so corrections (`fixes`) are normal and the bar is an apex of at least 152u. The height checks (`apex_reaches_target`, `apex_clears_zombie_head`, `jump_findings_empty`) are hard. |
| `assassin_class_altar` | ADR-0009 | Class Altar menu frame, real click on the Assassin button (7,000, `item=assassin`), `class=assassin` in `probe perks`, and a real jump that stays at stock height with no `LIGHTWEIGHT_JUMP` event. |
| `assassin_backstab` | ADR-0009 | Three frozen 1000 HP zombies: 50u ahead, 50u behind, 60u to the side. Control (no Class): a real V melee press hurts only the one ahead. As Assassin: the one ahead loses exactly the control amount (no double hit), the one behind loses the same, the side one is untouched, one `ASSASSIN_BACKSTAB` event with `hits=1`. |
| `assassin_legacy_daredevil_save` | ADR-0009 | Boots as Stage 1 of a Gauntlet Run with `gauntlet_bz_perm` saying `daredevil`; `GAUNTLET_BZ_RESTORED` reports `class=assassin` and `probe perks` says the host is an Assassin. |
| `lucky_drop_rate` | `#132` | Perk Station buys of Lucky (2,500) and Lucky II (5,000) by real click, icon slot, then forced kills through the live patched `powerup_drop()`: +25% / +50% drops against the pre-purchase baseline. |
| `lucky_station_{prototype,asylum,sumpf}` | `#132` | Both Lucky tiers bought by real click on the other three maps, with the icon slot. |
| `companion_tiers_{prototype,asylum,sumpf,factory}` | `#115` | All four Companion weapon tiers bought by real click: `COMPANION_FIRE` names the weapon called, `COMPANION_HIT` reports health a zombie really lost (bullet, plus the Wonder impact), the target's health drops, the owner is credited for bullet hits (impact credit is an offline test), a player inside the impact is unhurt, bullet damage over each tier's fire interval ranks Rifle < SMG < LMG, and Wonder deals over 1.5x the LMG. |
| `companion_visuals_{prototype,asylum,sumpf,factory}` (nightly) | `#117` | Enhanced Mode boots with `BZ_INIT companions=1`. Three Companions hired by real click (5,000 each, a fourth is refused) with the map's own bodies (Ultimis or Marines). Frames: Arsenal panel empty and full, the squad with its SQUAD line, each Companion up close (must be in view), and the squad after a warp. Records `trace spine` for the deferred rig model. The frames need a human: the checks do not judge how a body looks. |
| `stock_weapon_gauntlet_carryover` (nightly) | Weapon Carryover | Shi No Numa -> Nacht -> Der Riese -> Verruckt with Mule Kick, a Wunderwaffe, an M1 Garand with launcher and a PPSh Pack-a-Punched by real click. After each real Stage Transition the ledger is unchanged, all three guns are that map's own copies (Ray Gun and Thompson stand-ins on Nacht, `*_upgraded` on Der Riese), the issued pistol is gone and a carried gun is in hand. The Ray Gun stand-in is Pack-a-Punched on Nacht and the Wunderwaffe arrives upgraded. |
| `stock_weapon_gauntlet_arrival` (nightly) | Weapon Carryover | Nacht with Mule Kick and two carried guns, so the issued pistol is kept: the ledger is unchanged, a carried gun is in hand, and the frames show the stand-in notice (checked by eye). |
| `equipment_gauntlet_carryover` (nightly) | Weapon Carryover | Der Riese -> Nacht -> Shi No Numa -> Verruckt with a seeded ledger of frags, Monkey Bombs and Bouncing Betties. Each map gives what it has and parks the rest with its count unchanged. |
| `equipment_gauntlet_monkey`, `equipment_gauntlet_cluster`, `equipment_gauntlet_molotov` (nightly) | Weapon Carryover | A carried Monkey Bomb and Cluster Grenade (Der Riese) and Molotov (Nacht) is thrown with the real key (the harness binds F3 to `+smoke`) and must hurt the frozen zombie beside it. |
| `equipment_gauntlet_grenadier_{factory,prototype}` (nightly) | Weapon Carryover | With Grenadier, each carried grenade type arrives at its doubled cap. |
| `equipment_gauntlet_mine_{asylum,sumpf,factory}` (nightly) | Weapon Carryover | A carried Betty is planted with a real held attack key and must hurt the frozen zombie put on it. |
| `companion_gauntlet_carryover` (nightly) | Gauntlet Companions | One Run over all four Stock Maps with every `bz_*` gate unset. On Nacht three Companions are hired and upgraded by real click to Wonder, Rifle and SMG (exact bill). After each of three real Stage Transitions: `COMPANION_CARRYOVER` restores the same tiers, nobody is bought again, and the squad of three stands within 250u of its owner with that map's weapons, bodies and 400 health. Then a Team Wipe on Der Riese removes all three and empties `gauntlet_bz_companions`. About 9 minutes. |
| `grenadier_capacity` | `#133` | Apex buy by real click (10,000, icon), 8 frags (clip 4 + reserve 4), five real throws that empty the reserve first and leave 3 in the clip, then a real round end and the +4 refill (3 to 7). |
| `grenadier_blast_ring` | `#133` | A frozen zombie at 380u survives a real frag before the buy and takes ring damage from one after it, with `GRENADIER_BLAST`. |
| `world_state_door_power` | `#128` foundation | Real held F opens a door (exact debit, walk-through), clears both debris piles, flips power (zero debit, electric doors open); a control door stays closed and blocks a real walk. Records the per-map keys a `#128` revisit must restore. |
| `world_state_revisit_prototype` / `_asylum` / `_sumpf` / `_factory` (nightly) | `#128` | Boots the map as Cycle 1 Stage 4 of a Run in progress with `gauntlet_test_next_cycle_order` starting Cycle 2 on the same map (two loads, not a whole Cycle). Opens doors, debris and power by real held F, clears the Stage, then on the revisit: `WORLD_STATE_REPLAY` before `PREP_PHASE_START`, exactly the same blockers open, the control still closed, power restored, score equal to `POINTS_SAVED`, no zombie yet. Debris, double-door and Verrückt switch stands are searched around the trigger and need a first rig run. |
| `world_state_wipe_clears` (nightly) | `#128` | Seeds `gauntlet_world_state`, checks the replay on a Cycle 2 Der Riese, then a forced Team Wipe leaves the ledger empty. |

`perk_station_first_buy`, `classic_mode_isolation`, and `solo_down_controls` set `fresh_boot=True` (never share a boot; the engine stops afterwards). The others share one Enhanced Mode boot.

**Known issues (expected red).** A check that waits for an open fix is `ctx.known_issue(label, ok, "#NNN", detail)` and the issue is declared in `SCENARIO.known_issues`. A red result is recorded as `known_red` (the oracle caught the bug) and does not fail the run; a green one is `known_resolved` (time to make it a plain check). Once the fix is in the build, make them hard checks:

```sh
python3 scripts/run_scenarios.py --skip-build --scenario perk_station_first_buy --strict-known-issue 129
WAW_STRICT_KNOWN_ISSUES=129,122 python3 scripts/verify_e2e.py --skip-build --tier pr
```

`report.json` lists them under `known_issues`, and `contact_sheet.html` shows every check with its state.

**Oracles (`scripts/waw_harness/oracles.py`, offline-tested in `tests/test_waw_oracles.py`).**
- Perk icons: `perk_icon_slot_region` / `perk_icon_lane_region` map the stock layout (`x = slot*30`, `y = -70`, 24x24, bottom-left) at `client_h / 480` scale. At 1280x720, slot 0 is client (0, 579)-(36, 615). `hud_region_check` compares against an empty-HUD negative control frame.
- Obscuration: `burst_metrics` scores each burst frame by centre gradient-energy loss against a pre-swing baseline. It measures lost detail, not its cause: dust, a club viewmodel crossing the crop, and a changed view all count. Read the `swing_full_*` frames before attributing a number to FX.
- Traces: `weapon_swap_metrics` (swaps, recovery ms) and `jump_clearance` (apex feet height above a 72u zombie head). `diagnose_jump` grades the `LIGHTWEIGHT_JUMP` event each boosted jump emits on landing (`apex`, `target`, `rise0`/`vz0` when the boost was applied, `boost`, `vz1` one tick later, `fixes`, `air_tick`, `gravity`) and names the `#121` hypothesis it supports.
- Shared scenario helpers and the template for `#126` / `#132` / `#133` live in `tests/scenarios/_common.py` (`buy_from_station`, `hud_region_check`, `burst_metrics`, ...).

### Nightly 4-map x mode matrix (`#143`)

`tests/scenarios/matrix_<classic|enhanced|gauntlet>_<prototype|asylum|sumpf|factory>.py` (shared steps in `_matrix.py`): 12 boots with real held F and real clicks, all `nightly` only.

| Mode | Asserted on each of the four stock maps |
| --- | --- |
| Classic | Stock 500 points, no custom HUD; held F at every Station spot is inert (zero `BZ_EVENT`, no `ui_bz_*` dvars); a stock door still opens with its exact debit. Boots with a leaked `bz_companions_enabled=1` (`#117`). |
| Enhanced | `BUILD_PARITY_ACK match=1`; exact Station set (3 on Der Riese, 4 on each other map); every Station opens and closes on real input; Juggernog bought by click; stock world state, door debit; no Gauntlet stage; `BZ_INIT companions=1` (`#117`). |
| Gauntlet | `STAGE_INIT` for the map with the other `bz_*` left unset (ADR-0006 auto-coupling), then the same parity, Station, purchase, and door checks. Boots with `bz_companions_enabled=0` and must log `BZ_INIT companions=1`. |

A fresh Run always opens on Nacht, so the other three boot as Cycle 1 Stages 2–4 of a Run in progress. Verrückt buys both Juggernog tiers at the north wing's Specialty Perk Station and visits the Class Altar in the south wing. On the rig Shi No Numa's black intro fade starts anywhere from 12 s to over 2 minutes after spawn, in Classic and Enhanced alike (menus still draw over it), so its cells skip the non-blank wait (`Scenario.render_timeout_s=0`) and their frames may be black.

`parity_waits_for_station` (nightly) opens the Perk Station right after spawn, inside the 2 s parity timer: a click must still land on the Station, and `BUILD_PARITY_ACK` must come only after it closes (`parity_window_exercised` in the report says whether that boot was fast enough).

### Companions in Enhanced Mode and Zombie Gauntlet (`#117`)

`tests/test_bz_companions_enhanced.py` runs every menu action offline, `tests/test_bz_companion_carryover.py` the Gauntlet carryover. On the rig, in this order:

```sh
python3 scripts/build_mod.py --profile all
python3 scripts/verify_e2e.py --skip-build --include-visual-tour
python3 scripts/verify_base_zombies_p3.py --skip-build --capture-dir .smoke_logs/p3_captures
python3 scripts/verify_e2e.py --skip-build --scenario 'companion_visuals_*'
python3 scripts/verify_e2e.py --skip-build --scenario 'companion_tiers_*'
python3 scripts/verify_e2e.py --skip-build --scenario companion_gauntlet_carryover
python3 scripts/verify_e2e.py --skip-build --scenario 'matrix_*'
python3 scripts/smoke_verify.py --clean-prefix --skip-build --modes 0 1
```

Then by hand, on the release build, in one game session so dvars carry over. No scenario clicks the frontend mode entries:

1. Solo **ENHANCED MODE**, then each **ENHANCED:** map entry: the Arsenal shows the hire panel and a hire works. Quit to the menu each time.
2. Solo **ZOMBIE GAUNTLET**, then a Classic map from Mission Select: the hire panel in Gauntlet, no Stations at all in Classic.
3. Co-op Host Setup: GAME MODE Enhanced, Gauntlet, Classic, Enhanced, then OK and start: hire works for the host and for a guest who last played another mode. Repeat with Gauntlet as the final choice (hire works) and Classic (no Stations).
4. Look at the `companion_visuals_*` frames: no missing-model boxes, no floating or sunk bodies, weapon in the right hand, SQUAD line readable and clear of other text. Copy the recorded `j_spine4` values to ADR-0007 for the deferred rig model.

### Host-vs-client visuals (`#123`, `#131`)

Two pure oracles in `scripts/waw_harness/oracles.py`, with synthetic red/green fixtures in `tests/test_waw_oracles.py`:

- **`hellhound_gait_check`**: 3+ frames at least 200 ms apart from one static camera plus a background frame. It segments the dog, rigidly registers neighbouring silhouettes (translation plus one scale), and measures what is left. A bind-pose dog sliding or growing on screen fails; an idle dog is never graded as running.
- **`elemental_fx_check`**: the colour of the light a shot adds over the pre-shot frame. Acid is green dominant, Cryo white-blue. Both views must classify as the expected element and agree within `FX_SHARE_TOLERANCE`. Grade the peak frame of a burst (`fx_peak`): Acid decays through yellow to orange embers.

`client_visual_calibration` (nightly, no peer) proves both oracles against real engine frames on the host: a running dog is green and the same dog xmodel gliding without animation is red, from both camera spots; Acid and Cryo classify correctly and swapped or missing views fail. Measured on that lane: running dog 0.13-0.17, bind-pose glide 0.04-0.05, threshold 0.095. The threshold belongs to the lane: cluttered or same-coloured backgrounds raise the bind-pose score, so recalibrate with this scenario before moving the cameras.

`coop_client_visuals` (nightly, needs a peer) runs them on host and client frames of the same match, swaps Acid/Cryo shooter and observer, and pairs both `developer 1` logs. Shi No Numa contributes paired frames for review and the log scan; its dark spawn hut is not calibrated for an automatic gait verdict. Without a peer it reports `BLOCKED`.

`waw_harness/client_log.py` scrapes missing xanim / FX / material / model / script / weapon lines. Stock WaW prints hundreds of benign ones, so only what the **client** misses and the host loaded is graded; zone, menu, and raw-file differences are listed without failing.

### Native Windows client kit (`scripts/run_coop_peer_win.py`)

Python 3 standard library only (`ctypes`): `SendInput` scan-code keys and clicks, `BitBlt`/`GetDIBits` frames, and a `+set logfile 2 +set developer 1` launch.

```bat
:: One command for a human playtester. Hold still and tap F6 at a running Hellhound, F7 on an Acid
:: shot, F8 on a Cryo shot (4 frames each, 250 ms apart); F9 finishes and writes waw_bundle.zip.
py scripts\run_coop_peer_win.py --collect-bundle waw_bundle --launch
:: Afterwards, pair the client log with the host's console.log:
py scripts\run_coop_peer_win.py --collect-bundle waw_bundle --no-frames --host-log host.console.log
:: LAN peer for the co-op scenarios (same JSON-line protocol as run_coop_peer.py):
py scripts\run_coop_peer_win.py --game-dir "C:\...\Call of Duty World at War"
```

- The bundle holds `logs/`, `asset_errors.json`, `fingerprint.json` (`preflight_fingerprint.ps1`), `frames/`, and a hashed `manifest.json`. It contains the player's console log (profile name, file paths): share it only with the host.
- Run it on a normal interactive desktop. `SendInput` and `BitBlt` do not work from a service session, so a plain `sshd` login cannot drive the game: start the adapter inside the logged-in session (for example an interactive scheduled task that bridges stdin/stdout).
- The mod must already be installed in `%LOCALAPPDATA%\Activision\CoDWaW\mods\waw_gauntlet`, Steam running and signed in. Peer mode needs the test-profile build (menu beacons).
- Offline coverage on any OS: `python3 -m unittest tests.test_win_client`. The Win32 calls themselves have not been exercised on real Windows yet.

### Common operator flags

| Command | Purpose |
| --- | --- |
| `python3 scripts/verify_e2e.py --list-stages` | Print all configured gate stages, commands, and script presence, then exit `0`. |
| `python3 scripts/verify_e2e.py --skip-build` | Skip `build-deploy` and reuse already-built `dist/waw_gauntlet/` (test profile) artifacts. |
| `python3 scripts/verify_e2e.py --tier pr --playtest-prefix <path>` | Run the PR tier against an alternate playtest Proton prefix for every live stage. |
| `python3 scripts/verify_e2e.py --deploy-steam` | Also build the release profile and deploy it to the Steam CoDWaW AppData (`build_mod.py --profile all --deploy`). Each `verify_*.py` / `smoke_verify.py` runner takes the same opt-in flag and likewise sends only the release build to Steam. |
| `python3 scripts/verify_e2e.py --only solo-cycle1 solo-cycle2` | Run only the named stage IDs (always executed in canonical gate order). |
| `python3 scripts/verify_e2e.py --include-visual-tour` | Append the optional 15th stage (`bz-visual-tour`, 4-map screenshot capture; requires ImageMagick `import`). |
| `python3 scripts/verify_e2e.py --visual-out-dir /tmp/bz_visuals --include-visual-tour` | Redirect visual tour PNG captures and manifest output (default: `.smoke_logs/bz_coop_and_visuals`). |
| `python3 scripts/verify_e2e.py --continue-on-error` | Keep running remaining stages after a failure so every broken scenario surfaces in one pass (still exits `1`). |
| `python3 scripts/verify_e2e.py --allow-missing-scripts` | Mark not-yet-merged stage scripts as `SKIPPED` instead of failing strict gate mode. |
| `python3 scripts/verify_e2e.py --tier offline\|pr\|nightly` | Run one cumulative verification tier (see above). |
| `python3 scripts/verify_e2e.py --tier pr --playtest-prefix <path>` | Run the PR tier with every engine stage using the specified Proton playtest prefix. |
| `python3 scripts/verify_e2e.py --skip-build --scenario <id-or-glob>` | Run only the selected live scenarios from `tests/scenarios/` (plus `build-deploy` unless `--skip-build`). |
| `python3 scripts/run_scenarios.py --strict-known-issue 129` | Turn the `ctx.known_issue` checks of an issue into hard checks (`WAW_STRICT_KNOWN_ISSUES` for `verify_e2e.py`). |
| `python3 scripts/run_scenarios.py --retries N` | Re-run failed scenarios up to N times (default 1 for `--tier nightly`, else 0). |
| `python3 scripts/verify_e2e.py --scenario-retries N` | Pass an explicit retry budget to the scenarios stage. The report flags any scenario that passes on retry as flaky. |
| `python3 scripts/verify_e2e.py --json-report .smoke_logs/e2e_report.json` | Emit the schema v2 JSON report (see below). |

> **Fail-fast default:** Without `--continue-on-error`, `verify_e2e.py` stops immediately on the first failed stage (such as broken offline tests or a failed linker build) and marks remaining stages `NOT_RUN`.
> **Strict script presence default:** Without `--allow-missing-scripts`, any missing verification script fails the gate cleanly so incomplete branches cannot report a false green.

---

## Stage-by-Stage Gate Breakdown

| # | Stage ID | Command | What It Verifies | Issue #1 / #9 Coverage |
| --- | --- | --- | --- | --- |
| 1 | `offline-tests` | `python3 -m unittest discover -s tests -v` | Pure-logic Gauntlet Rules math (shuffled Cycle Orders with no-repeat boundaries, continuous `[4, 6]` Stage Spans, Points Floor, Prep Phase, stock zombie HP/speed/spawn decay), host dvar persistence round-trips, `build_mod.py` hook injection & no-`foreach` lint, and log analyzer contracts. | Issue #1 Seam 1; Issue #9 AC #1; #100; #105 |
| 2 | `build-deploy` | `python3 scripts/build_mod.py --profile test` (`--profile all --deploy` with `--deploy-steam`) | Extracts era-specific stock map + `_zombiemode.gsc` scripts, injects `gauntlet_enabled`-gated hooks, audits the staged tree (zero FX, asset closure), compiles `dist/test/waw_gauntlet/mod.ff` (linked as `dist/waw_gauntlet/`) via `linker_pc.exe`, packages `waw_gauntlet.iwd`, writes `dist/test/manifest.json`, and (only with `--deploy-steam`) also builds the release profile and deploys it to Steam AppData. | Issue #9 AC #1; #138 |
| 3 | `classic-gauntlet-smoke` | `python3 scripts/smoke_verify.py --skip-build --modes 0 1` | Boots all 4 stock maps in **Classic Mode** (`gauntlet_enabled 0`) and **Zombie Gauntlet** (`gauntlet_enabled 1`), asserting `mod.ff` loads with zero 400-FX or script errors and emits `GAUNTLET_EVENT\|MOD_LOADED` (and `GAUNTLET_READY` when enabled). | Issue #9 AC #5 (Classic Mode non-regression) |
| 4 | `solo-cycle1` | `python3 scripts/verify_cycle1.py --skip-build` | Continuous Solo Run across a shuffled 4-map Cycle 1 order + no-repeat Cycle 2 Stage 1 wrap verifying continuous round escalation (`R1 -> R2 -> R3 -> R4 -> R5`), `STAGE_INIT`, `STAGE_CLEAR`, Solo `ChangeLevel` `STAGE_TRANSITION`, and Points Floor carryover. | Issue #105 (GPO-T3) |
| 5 | `solo-cycle2` | `python3 scripts/verify_cycle2.py --skip-build` | Cycle 1→2 (`R9 -> R10`) and Cycle 2→3 (`R14 -> R15`) wraps, high-round zombie health (`950` at R9, `1045` at R10, `1527` at R14, `1679` at R15) and sprint speed without double-scaling, Hellhound round rescheduling on Der Riese, **Points Floor** top-up vs surplus preservation (`8500 > 5000`), and **Prep Phase** spawn hold ordering. | Issue #105 (GPO-T3) |
| 6 | `coop-transition` | `python3 scripts/verify_coop.py --skip-build` | Co-op lobby-assisted **Stage Transition** (`SetUINextLevel` + `exitLevel` + persisted host dvars including dynamic shuffled next map) and squad roster recovery rules (spectators, late joiners, reconnectors). | Issue #105 (GPO-T3) |
| 7 | `team-wipe` | `python3 scripts/verify_wipe.py --skip-build` | Team wipe detection, **Run Summary** telemetry/overlay emission, and complete Run dvar reset (including `gauntlet_cycle_order`, `gauntlet_start_round`, `gauntlet_target_round`) so the next Run begins cleanly at Cycle 1, Stage 1, Round 1. | Issue #9 AC #4; #105 |
| 8 | `hud-menus` | `python3 scripts/verify_hud_menus.py --skip-build` | Persistent Gauntlet corner HUD overlay (`GAUNTLET - C<cycle> S<stage>/4`, hidden Target Round per Gauntlet ADR-0001) and 3-mode Solo / Co-op menu contracts (Classic Mode, Enhanced Mode, unified Zombie Gauntlet per ADR-0006). | Issues #100, #105 |
| 9 | `perk-carryover` | `python3 scripts/verify_perks.py --skip-build` | Cross-map Perk Carryover (Der Riese R9 → Cycle 2 Nacht der Untoten R10 with Juggernog `160` HP and stock perk HUD icons) plus Classic Mode isolation. | ADR-0004, ADR-0006 |
| 10 | `base-zombies-p1` | `python3 scripts/verify_base_zombies_p1.py --skip-build` | **API selftest** (GSC calls, no player input or menus) on Der Riese: actor damage hook and live extra damage, Titan 440 HP, Assassin headshots and slip-through contents, Broker, native Pack-a-Punch / Double PaP, PaP Bowie and Cluster, HUD creation and cleanup, plus Classic Mode (`bz_enabled 0`) isolation. Stations, perks, Medic, and the down reset moved out (see [API self-tests](#api-self-tests-not-ui-coverage)). | Issue #18 (P1-T7); #143 |
| 11 | `base-zombies-p2` | `python3 scripts/verify_base_zombies_p2.py --skip-build` | **API selftest** (GSC calls, no player input or menus), Der Riese Enhanced Mode Phase 2 (4 zero-FX cloned primaries in Mystery Box + Arsenal + Mule Kick II 4-slot, Wunderwaffe DG-2 Juggernog/Titan 440 HP fix & 3.5s stun, Enhanced Flamethrower melt + % burn DOT, Acid Sprayer slow + 1.25x brittle, Cryo Cannon freeze + 2.5x shatter, War Club Bowie swap + PaP AOE smash, Multi-Crossbow 3 sticky bolts, Blade Boomerang flight/return, Portal Grenade spawn warp & zombie exclusion) plus Classic Mode (`bz_enabled 0`, `bz_elements_enabled 0`) isolation. | Issue #27 (P2-T5) |
| 12 | `base-zombies-p3` | `python3 scripts/verify_base_zombies_p3.py --skip-build` | **API selftest** (GSC calls, no player input or menus), Phase 3 Squad Companions on Der Riese (Ultimis Heroes) and Nacht der Untoten (US Marine bodies): Arsenal & Squad Station hire (5000 pts) and SMG tier upgrade (3000 pts, per-map weapon seen firing and a zombie seen losing health to it, `COMPANION_HIT`), squad HUD line, per-map stock character model with `SetContents(0)` + `NotSolid()`, `Players + Companions <= 4` cap, teleport catch-up warp, owner-credited `MagicBullet` points, forced down (health pinned again first, retried up to 3 times when a natural round start lands inside its 1s wait) and round-start respawn with the SMG tier intact, and release cleanup (zero Companions and HUD elements), plus Classic Mode isolation. | Issues #113 (P3C-T1), #115 (P3C-T3), #116 (P3C-T4) |
| 13 | `bz-coop` | `python3 scripts/verify_bz_coop_and_visuals.py --skip-build --mode coop` | **API selftest** (GSC calls on one client, no second player), Enhanced Mode Co-op rules on Der Riese (build parity telemetry, native Pack-a-Punch console Double PaP, Hellhound scaling/floor checks; requires `xdotool` or `python-xlib`). | Issues #45, #53 |
| 14 | `enhanced-gauntlet` | `python3 scripts/verify_bz_coop_and_visuals.py --skip-build --mode enhanced-gauntlet` | **API selftest** seed (GSC calls), then a unified Zombie Gauntlet run (launched with `gauntlet_enabled=1` alone to verify ADR-0006 auto-coupling) through all four Cycle 1 handoffs into Cycle 2 Nacht, verifying Class, War Club + PaP War Club, Perks, Elemental Weapons + PaP tiers, Der Riese stations, and Team Wipe cleanup. | Issues #51, #100, #105 |
| 15 | `bz-visual-tour` *(optional)* | `python3 scripts/verify_bz_coop_and_visuals.py --skip-build --mode visual-tour --capture-visuals <dir>` | Optional 4-map visual tour (36 PNGs: Stations across all four Stock Maps, Elemental Weapons, native PaP II, War Club smash, Portal Grenade, and all 4 open Station menus; enabled via `--include-visual-tour` or `--only bz-visual-tour`; requires ImageMagick `import`). | Issues #52, #53, #60 |
| 16 | `scenarios` *(tiers `pr`/`nightly` or `--scenario`)* | `python3 scripts/run_scenarios.py --skip-build [--tier T] [--scenario ...]` | Live harness scenarios from `tests/scenarios/`: F11-bridge Arrange via the test-only `_bzt_agent`, real XTest Act, Probe + frame capture, evidence bundles under `.smoke_logs/scenarios/`. Not part of the no-flag full gate. | Issue #140 (TH-T3) |

### API self-tests (not UI coverage)

Stages 10-14 call Base Zombies GSC functions directly and grade self-reported telemetry. A green one says the engine-side rules work; it says nothing about Station menus, clicks, HUD pixels, or another client. Phase 1 checks are retired as equivalents land:

| Retired Phase 1 check | Replacement |
| --- | --- |
| `stations_spawned` | `verify_base_zombies_p1.py` `STATION_SPAWN` analysis, `matrix_*` scenarios (real held F), `tests/test_bz_stations.py` |
| `perk_staminup`, `perk_mule_kick_3`, `perk_mule_kick_t2_4`, `perk_ap_t2`, `perk_jugg_t2_220` | `tests/test_bz_perks.py`, `perk_station_first_buy`, `matrix_enhanced_*` |
| `apex_double_ammo`, `apex_lightweight_heavy`, `apex_blast_shield`, `apex_second_chance_trigger`, `apex_second_chance_recharge` | `tests/test_bz_perks.py` |
| `class_medic`, `class_daredevil_slam_burst` | `tests/test_bz_classes.py`, `tests/test_bz_lightweight_jump.py`, `lightweight_jump_height` |
| `down_reset_boundary` | `tests/test_bz_perks.py`, `solo_down_controls`, `coop_down_revive_rebuy` |

---

## Logs and Reports

- **Per-scenario engine logs (gitignored):** saved automatically under `.smoke_logs/` at repo root:
  - `.smoke_logs/<map>_gauntlet0.console.log` and `.smoke_logs/<map>_gauntlet1.console.log` (smoke verification)
  - `.smoke_logs/cycle1_solo_4map.console.log` (Solo Cycle 1 4-map run)
  - `.smoke_logs/cycle2_s1_c1_to_c2_wrap.console.log`, `cycle2_s2_surplus_preservation.console.log`, `cycle2_s3_c2_to_c3_wrap.console.log` (Cycle 2+ scaling, surplus, and Prep Phase)
  - Additional per-scenario logs written by `verify_coop.py`, `verify_wipe.py`, and `verify_hud_menus.py`
- **Live WaW console log inside the playtest Proton prefix:**
  - `~/Games/waw-zombies-dev/playtest/pfx/drive_c/users/steamuser/AppData/Local/Activision/CoDWaW/mods/waw_gauntlet/console.log`
  - Fallback before mod mount: `.../CoDWaW/main/console.log`
- **Scenario run summaries:** `.smoke_logs/scenarios/_runs/<time>-<pid>.json`, one per `run_scenarios.py` call; the gate folds it into its report.

### Report schema v2 and flake accounting

`--json-report <path>` writes `schema_version: 2`. Every v1 field keeps its meaning (`status`, `exit_code`, `started_at`, `finished_at`, `total_duration_s`, `options`, `summary` with `total`/`passed`/`failed`/`skipped`/`not_run`, and `stages` with `stage_id`, `status`, `exit_code`, `duration_s`, `command`, `failure_reason`, `skip_reason`, `hints`, `output_tail`). v2 adds:

| Field | Content |
| --- | --- |
| `tier` | The `--tier` that ran, or `null`. |
| `scenario_summary` | `total`, `passed`, `flaky`, `failed`, `blocked` scenario counts (`null` when the `scenarios` stage did not run). |
| `scenarios[]` | Per scenario: `status` (`PASS`, `FLAKY`, `FAIL`, `BLOCKED`), `attempts`, `steps`, check totals, `known_issues`, `errors`, and `artifacts` (report, console log, HTML contact sheet, host/guest bundles). |
| `flake_quarantine` | `max_retries`, `retried`, `flaky` (failed, then passed on a fresh boot), `hard_failed`, `extra_attempts`, plus `startup_stall_retries` per engine stage (Wine boot stalls recovered before any mod script ran). |
| `blocked_count` | Scenarios that did not run because no LAN peer is configured. |
| `stages[].blocked_count` / `note` / `startup_stall_retries` | The same, per stage. |

A `FLAKY` scenario does not fail the nightly gate, but it is named in the stage note, the summary table, and the report with its earlier errors and bundles: treat it as a bug to fix, not as green. `PASSED` with blocked scenarios prints `(N BLOCKED (no LAN peer): <ids>)`; a stage whose every scenario is blocked stays `SKIPPED`.

---

## Troubleshooting Checklist (`plebdev-ultra`)

### 1. Stale Wine / Proton processes or `mod.ff` locked by open WaW
- **Symptom:** `PermissionError`, `Text file busy`, `sharing violation`, or WaW failing to pick up a rebuilt `mod.ff` / `waw_gauntlet.iwd`.
- **Fix:** Close any running Steam World at War window and terminate lingering playtest Wine servers before re-running:
  ```sh
  pkill -f CoDWaW.exe || true
  WINEPREFIX="$HOME/Games/waw-zombies-dev/playtest/pfx" \
    "$HOME/.local/share/Steam/steamapps/common/Proton - Experimental/files/bin/wineserver" -k || true
  ```

### 2. `Xvfb` or `xfwm4` missing / X11 display locks exhausted
- **Symptom:** `FileNotFoundError: 'Xvfb'`, `Timed out waiting for Xvfb socket`, or `No free X11 display found in :110-:159`.
- **Fix:** Confirm both binaries are on `PATH` (`command -v Xvfb xfwm4`). If a previous crash left stale locks in `/tmp`, clean orphaned display locks (`rm -f /tmp/.X1[1-5][0-9]-lock /tmp/.X11-unix/X1[1-5][0-9]` when no Xvfb is running).

### 3. Missing playtest Proton prefix or uninitialized WaW profile
- **Symptom:** `Playtest AppData folder missing` or `Proton launcher not found`.
- **Fix:** Verify `plebdev-ultra` paths or set environment overrides (`WAW_STEAM_ROOT`, `WAW_DEV_ROOT`, `WAW_PROTON`). Ensure `~/Games/waw-zombies-dev/playtest` has a valid initialized WaW profile so first-run profile modals never block automated launches. On machines without Steam/Proton, run `python3 scripts/verify_e2e.py --offline-only`.

### 4. Safe Mode modal hang (`__CoDWaW` sentinel)
- **Symptom:** Scenario times out waiting for `GAUNTLET_EVENT|MOD_LOADED` with an empty or truncated `console.log`.
- **Fix:** The harnesses automatically delete `__CoDWaW` before launch, but if an interactive crash left one behind in another prefix, remove `<AppData>/CoDWaW/__CoDWaW` and inspect `.smoke_logs/*.console.log`.

### 5. `Exceeded limit of 400 'fx' assets`
- **Symptom:** Engine aborts loading a stock map (especially Der Riese or Shi No Numa) with a 400-FX error.
- **Fix:** Check `mod/mod.csv` and the staged additions recorded in `dist/<profile>/manifest.json` (`audits.zero_fx`). `mod.ff` must add **zero FX assets**. It does ship scripts, menus, the `bz_companion` animtree with stock player-body xanims, and stock HUD materials, plus (appended at staging) zero-FX cloned `bz_*` weapons, custom and Der Riese compat xmodels, and their materials. Custom `.iwi` images and stock DLC weapon files go in `waw_gauntlet.iwd`. Never add an `fx,` entry, and never link a weapon file whose FX fields point outside the verified stock set. The build's zero-FX audit fails on either.

### 5a. Every headless boot stalls right after `dvar set sys_configSum 0`
- **Symptom:** `Transient Wine early startup stall detected` on every map, with `console.log` ending at `sys_gpu <your real GPU>` / `sys_configSum 0`.
- **Fix:** A host `__GLX_VENDOR_LIBRARY_NAME=nvidia` reaching Wine on Xvfb (only Mesa GLX works there). The harnesses strip it from the launch environment. If you launch by hand, `env -u __GLX_VENDOR_LIBRARY_NAME ...`.

### 5b. `CoDWaW.exe exited with code 5` after several map loads (address space, `#147`)

`CoDWaW.exe` is 32-bit. With wined3d on Xvfb, host-side GL memory grows over consecutive map loads, and the game dies with `GL_OUT_OF_MEMORY in glBufferStorage` when no ~9 MB block is left (`console.log` just stops, usually at `dvar set r_warm_dpvs 0`). `launch_env` sets `VK_LOADER_DRIVERS_DISABLE=*`, because the host NVIDIA Vulkan driver alone took ~500 MB without rendering anything. `run_engine` samples the largest free block; `verify_cycle1` prints the minimum on every run and puts it in the error when the game exits early. `PROTON_LOG=1` shows the `err:d3d` line.

### 6. WaW 1.7 `foreach` GSC syntax trap
- **Symptom:** `script compile error` / `bad syntax` on map load, or `test_no_foreach_in_tracked_gauntlet_gsc_files` fails during `offline-tests`.
- **Fix:** Vanilla CoD:WaW 1.7 GSC does **not** support `foreach`. Replace any `foreach ( item in arr )` with an indexed `for ( i = 0; i < arr.size; i++ )` loop.

### 7. Incremental integration before all tickets merge
- **Symptom:** Strict gate fails with `Required verification script not found: scripts/verify_<name>.py`.
- **Fix:** During branch integration before Tickets #6/#7/#8 are all present, run with `--allow-missing-scripts` to verify all currently available stages; remove the flag for the final pre-ship quality gate.

### 8. Scenario bridge times out (`No BZT|ACK for seq=...`)
- **Symptom:** a scenario fails with `No BZT|ACK for seq=<n> ... after 3 F11 presses (menu open?)`.
- **Fix:**
  - A script menu has keyboard focus and swallows F11; send ESC (or close the menu) before the next bridge command.
  - Confirm the run used the **test** build: `dist/waw_gauntlet` must point at `dist/test/waw_gauntlet`, and the agent never exists in release.
  - Inspect `.smoke_logs/scenarios/<id>/<run>/console.log` for `execing bzt_next.cfg` lines and for `BZT|READY`.
- **Symptom:** `Lease ... is held by pid=...`. Another harness process is using that prefix or the linker workspace. Wait for it to finish. `flock` leases are released automatically when the holder exits, so a leftover lock file is harmless.
- **Symptom:** `Another build is running`. `build_mod.py` refuses to start while a live build holds the linker workspace (it does not queue). Wait for the named pid, then rerun.
- **Symptom:** `Restored N raw/ui files left overlaid by a killed build`. Informational: the previous build was killed while its menus were overlaid on the Mod Tools' `raw/ui`, and this build put the stock files back from `<tools_root>/waw_gauntlet_raw_ui_backup.json`. If that file is reported corrupt or unsafe, nothing is changed: restore `raw/ui` from the Mod Tools install, then delete the file. If it reports `raw/ui files changed after the kill`, nothing is changed either: move the listed files out of `raw/ui` and rebuild.


## Nightly two-client System Link

TH-T5 uses a separately licensed LAN client. Both machines need working WaW online
profiles and the same test-profile Mod Package installed in their playtest prefixes.
Copy the host's built artifacts to the guest. The mismatch case needs a second guest
prefix with a **different** test build that also contains `bz_parity.menu` and menu
beacons. Use a changed staged input to produce that guest build.

Set `WAW_COOP_CONFIG` to the path of an operator-local JSON configuration on the
host. Calibrate the click paths against the signed-in game in 640×480 virtual
coordinates. Each step is either an `[x, y]` click or an X11 key name. The same map
settings path should work after each fresh frontend boot.

| Field | Value |
| --- | --- |
| `transport` | `ssh` (default), or `local` for two independent Proton prefixes/displays on the host |
| `ssh_host` | SSH alias for the second machine on the game's LAN (SSH transport only) |
| `peer_command` | Remote command, e.g. `python3 /path/to/repo/scripts/run_coop_peer.py --prefix /path/to/licensed-playtest` |
| `mismatch_command` | Same adapter command pointing to the separate mismatched guest prefix |
| `guest_prefix` | Local transport only: absolute path to a **private** Proton prefix copy, independent of the host's `--playtest-prefix` |
| `game_slot` | Optional local transport executable override (default `~/Games/waw-zombies-dev/menu-hc/gameslot.sh`); each client holds its own slot |
| `host_port`, `guest_port` | Distinct WaW ports, e.g. `28960` and `28961` |
| `host_name`, `guest_name` | Distinct in-game profile names as the server logs them |
| `host_create` | Actions from the frontend through Cooperative → System Link → Create Game |
| `guest_join` | Actions from the frontend through Cooperative → System Link → Join Game and selection of the host's lobby |
| `setup_before_join` | Optional boolean; configure the host's mode and map before the guest searches (default false) |
| `setup` | Nested map of action lists, keyed by `gauntlet` or `enhanced`, then stock map ID. Include `gauntlet/nazi_zombie_prototype` and `enhanced/nazi_zombie_factory` and `enhanced/nazi_zombie_asylum`; `enhanced/nazi_zombie_sumpf` is optional (Shi No Numa half of `coop_client_visuals`). Each path selects the mode and map in Game Setup and returns to the lobby |
| `start` | Single `[x, y]` click on the host's Start Match button |
| `seed` | Optional integer to replay a shuffle. The run records the generated seed when omitted |
| `perk_origin` | Optional `{"host": [x, y], "guest": [x, y]}` for the first perk icon's upper-left corner, measured relative to the framebuffer in 480-high virtual units |

An action can also be `{"wait_s": 10}` (0–60 seconds) for slowly opening menus
or the LAN discovery refresh. The stock PC UI may label the System Link route
**Cooperative → Host LAN / Find Game → Source: LAN**. The host LAN lobby then
uses `menu_xboxlive_lobby` with `systemlink=1;onlinegame=1`; the label is not
evidence of an internet game.

`run_coop_peer.py` is the Proton/XTest adapter for a Linux guest and
`run_coop_peer_win.py` the native Windows one; both serve the newline-delimited JSON
protocol in `waw_harness/peer_protocol.py`. Requests have an `action` plus arguments. They include
`open` with launch dvar pairs, `poll` with a log generation and character cursor,
`press` with key and duration in seconds, `click` with virtual coordinates, and
`frame`. Replies use `{"result": ...}` or `{"error": "..."}`. For `poll`, return
the new generation and log text from the cursor, or the complete log when the
generation changes. For `frame`, return a base64-encoded PNG of the game client
area. Close the game and release input when stdin closes.

```sh
python3 scripts/verify_e2e.py --tier nightly --scenario 'coop_*'
```

When the peer is unavailable, `python3 scripts/verify_e2e.py --tier nightly
--skip-build --scenario 'coop_*'` reports all four scenarios as blocked. For configured
runs, the scenario report links to the host and guest evidence directories with
per-match console logs, dvars, menu beacons, and screenshots.

### Experimental same-machine LAN transport (December 2026)

The local transport uses two `LocalEndpoint` objects (no SSH or shared
framebuffer), each with its own Proton prefix, Xvfb display, console tail and
game-slot wrapper. It installs the same test artifacts into both prefixes and
passes distinct configured names and UDP ports on the launch lines. A profile
may override its launch name; the in-match roster check requires both actual
names to match the config. Do not wrap the entire command in a third
`gameslot.sh`: the local transport acquires two slots itself.

Prepare private copies on the rig:

```sh
dev="$HOME/Games/waw-zombies-dev"
host="$dev/coop-host-$RANDOM"
guest="$dev/coop-guest-$RANDOM"
cp -a --reflink=always "$dev/playtest" "$host"
cp -a --reflink=always "$dev/playtest" "$guest"
mkdir -p .smoke_logs/coop-local
cp docs/coop.local.example.json .smoke_logs/coop-local/local.json
# Edit the local JSON: set guest_prefix to $guest and calibrate both profiles/menus.
export WAW_COOP_CONFIG="$PWD/.smoke_logs/coop-local/local.json"
python3 scripts/build_mod.py --profile test
python3 scripts/run_scenarios.py --skip-build --playtest-prefix "$host" \
    --scenario coop_gauntlet_stage_in_place coop_gauntlet_transitions coop_client_visuals
# After both endpoints have closed, remove only the two copies made for this run.
rm -rf -- "$host" "$guest"
```

The example contains the 640×480 click path for the PC LAN host and Gauntlet
Game Setup with no profile modal and the guest's browser initially set to Internet
(Source clicks at `[380, 10]` cycle Internet → Friends → LAN).
It is a calibration starting point, **not** a known-working join path. Confirm
the first server row belongs to the intended host. If the game prompts to select
an online profile, use the operator's available test profiles and calibrate
that screen first. Add an `enhanced/nazi_zombie_factory` setup path for
`coop_client_visuals`: choose Enhanced Mode, select Der Riese from the map list,
and Apply Settings. Optionally add the Shi No Numa path. Keep the actual
configuration in the ignored `.smoke_logs/` directory. Local mode exercises
matched artifacts only; use the SSH transport and a separate guest build for
the parity-mismatch part of `coop_down_revive_rebuy`.

**Observed limitation on plebdev-ultra, baseline v0.9.8 (dc3e281):** two private
Proton games booted concurrently, one bound to 28960 and the other to 28961.
The host could create a LAN lobby, select Gauntlet/Nacht, and remain there;
the guest's LAN refresh repeatedly displayed zero servers. A second attempt
with distinct visible/configured test names still failed discovery (another
game on the rig occupied 28960, so the endpoints bound 28961/28962). A private
virtual-Ethernet experiment with two unprivileged network namespaces established
IP reachability, but CoDWaW never reached its first console log/frontend after
120 seconds in the isolated namespace. The local scenario runner also
reproduced the empty LAN browser with distinct requested and actual ports
28963/28964 and distinct names, recording a host lobby frame and guest LAN
browser failure frame. The precise cause of discovery failure
is not established; same-account/profile limitations and same-host LAN
discovery remain possible. Starting the LAN lobby with only the host produces
the stock “You need at least two players in the lobby to start the match”
error. A direct `/connect` is acceptable **only** if it actually creates a
native party member and both peers reach the same lobby. The real v0.9.8
playtest host's LAN party accepted the Windows friend's console
`/connect <host public IP>:28960`, with the host port forwarded.

Consequently this transport is available for experimentation but not yet a
release acceptance rig. Use a separately licensed, signed-in second LAN
machine with the matching test mod and peer adapter until discovery on this
host is demonstrated. A native Windows guest remains necessary to establish
Windows-specific rendering parity; a local Proton guest alone cannot prove it.

### One-player real-party and direct-connect diagnostics

The stock lobby menu dispatches `xpartygo` only when `party_playerCount` is
2–4; at 1 it opens `startmatch_popup`, regardless of the
`party_minplayers` dvar. The **test build only** adds an explicit
`bzt_party_one=1` opt-in to the two patched lobby menus: it selects the
usual `xpartygo` command for the one-player case and sets the host's
`party_minplayers=1`. Without that opt-in the stock one-player popup
remains. The release build does not contain the test menu symbols.

Use the same local JSON/configuration and private prefix preparation above.
For a host-only diagnostic the guest prefix need not exist. Do not launch
with `gauntlet_test_force_coop`, `+map`, or manually force
`systemlink`/`onlinegame`: the host must enter the LAN lobby and click
Start Fresh Run through the actual UI. Each invocation acquires its own
game slot(s) and requires a previously built test profile.

```sh
python3 scripts/build_mod.py --profile test
export WAW_COOP_CONFIG="$PWD/.smoke_logs/coop-local/local.json"
python3 scripts/run_party_host.py --playtest-prefix "$host" --method map --handoffs 4
python3 scripts/run_party_host.py --playtest-prefix "$host" --method lobby --handoffs 4
# Optional extra private guest: set guest_prefix in local.json, enable the
# console in its private profile's Options, and calibrate guest_frontend
# (actions to dismiss profile popups and reach a frontend with console closed).
python3 scripts/run_party_host.py --playtest-prefix "$host" --method lobby --connect-probe
# Context matrix, neither host nor guest starts a match; requires both private
# prefixes and the guest_connect_contexts list in the local JSON.
python3 scripts/run_party_host.py --playtest-prefix "$host" --connect-contexts
```

The host-only runner checks actual session flags, continuous run ID, cycle and
stage, and carried host points for each requested handoff. For the lobby
method it requires the queued next map and intact one-player party before
clicking Continue Run. `--connect-probe` adds two **diagnostic** attempts
to enter `connect 127.0.0.1:<host_port>` on the guest's console (host in
LAN lobby, and host beginning server initialization). It records whether
the command was echoed and recognized, not a synthetic party join. A
successful connection would still need a real roster/rendering check, and
the one-player host assertions are not two-player acceptance.

**Observed result, v0.9.8 with the test-only lobby seam:** the host loaded
Nacht through `xpartygo` and logged
`SESSION_MODE|coop=1;systemlink=1;onlinegame=1;players=1`, followed by
`STAGE_INIT`. Before Round 1 or Stage Clear, the engine aborted with
`ERROR: There are not enough players to continue the game.`
This occurred on both transition settings; the stock lobby gate is not
the only minimum-player check. Setting Maximum Players to 1 in Game Setup
also produced `party_maxplayers=1` and `sv_maxclients=1` at map startup
but the same native error. No Stage handoff was reached.
The distinct second CoDWaW.exe instance echoed the loopback command both
in the lobby and during initial server startup, then printed
`Unknown command "connect"` each time. Its `cmdlist` did not list
`connect`. This is a client command availability failure, not evidence
that the server rejected a duplicate Steam identity. No guest joined and
no guest dog gait measurement was possible. Do not disable or spoof the
engine's party/session checks to treat this diagnostic as a real-party pass.

**Direct-connect context retry (Dec 5, 2026):** the host waited in a real
Gauntlet/Nacht LAN lobby on UDP 28963, and the guest bound UDP 28964.
After dismissing the unavailable online-profile prompts in the private
copies, the guest tried both `connect 127.0.0.1:28963` and
`/connect 127.0.0.1:28963` at the root frontend, Cooperative Campaign
menu, Find Game's Internet source, Find Game's actual LAN source, and
its own LAN lobby. Each `cmdlist` completed with 259 commands, including
`dwconnect` but **not** standalone `connect`. Every spelling was echoed
and rejected as `Unknown command "connect"`; the host remained at 1/4
with no incoming party request. The LAN-source browser also showed zero
servers. This is not a duplicate-XUID rejection. Both private copies
were offline (the engine prompted to create an online profile); differences
in the friend's executable, profile/session state, or Windows environment
remain possible. Collect the friend's `cmdlist` in their successful join
context and executable fingerprint before concluding why the command differs.

`--connect-contexts` captures the complete command list, exact echo/error,
host roster, logs and frames for each calibrated context, and reports
BLOCKED rather than PASS if there is no actual native join. A successful
probe requires host `Added player to party`, 2/4 roster, and a new guest
lobby beacon; only then can the paired gameplay scenarios prove a handoff.

## Reading a co-op Stage Transition playtest log (#130)

Collect `console.log` from the host **and** every client (`+set logfile 2`). Host telemetry works in
release builds; the client lines are `dvar set` changes pushed with `SetClientDvar`.

| Line in the host log | Meaning |
| --- | --- |
| `SESSION_MODE\|coop=1;systemlink=1;...` at Stage start | The Stage latched co-op. `coop=0` with `players=2` means the match was not started from a System Link / Online lobby, so stock `coopGame()` is false and there is no party to return to. |
| `TRANSITION_PATH\|...;branch=coop_changelevel;...` | The default co-op Stage Clear: the host changed the map in place (`ChangeLevel`), so connected players should follow (#130). `set gauntlet_coop_transition lobby` on the host switches back to the lobby hand-back below. |
| `TRANSITION_PATH\|...;branch=coop_lobby;latched=1;live=1` | The lobby handoff ran (`SetUINextLevel` + `exitLevel(false)`). A main menu after this line is an engine / party problem, not a wrong script branch. |
| `TRANSITION_PATH\|...;branch=coop_lobby;latched=1;live=0` | Hypothesis A happened: `systemlink` / `onlinegame` changed mid-Stage, and the latch overrode it. |
| `TRANSITION_PATH\|...;branch=solo_changelevel` | The session was solo at Stage start and at the transition. |
| `map_rotate...` then `No map specified in sv_mapRotation - forcing map_restart.` | `exitLevel(false)` took the engine's map-rotation path. The partyless rig prints it on every forced-co-op run. Compare it with a run that does reach the lobby. |
| `dvar set gauntlet_enabled 0` after the transition | A frontend menu ran `LOCAL_ZOMBIE_RESET` (`main_online` / `main_solo`) on the way back, so the next Stage would start in Classic Mode. |

On a client, `dvar set gauntlet_lobby_status NEXT STAGE: ...` before the disconnect proves it was still
connected and received the handoff. It is a readout only: no menu on a client navigates by it.

`verify_coop.py` forces co-op on one partyless client. It proves the branch, the host dvars and the map
teardown, but not that the lobby opens or that the map is pre-selected. Only
`coop_gauntlet_transitions` (two licensed peers) proves those.
`coop_gauntlet_stage_in_place` is the independent real-party test of the default
`map` method, fixed Nacht → Verruckt, with both clients' Stage Init, roster,
points carryover, parity and real input required before passing. A missing BSP
error after the transition is a fatal harness error, not a slow map load.

In the actual v0.9.8 two-player playtest, the host logged
`TRANSITION_PATH|path=stage_clear;branch=coop_changelevel;latched=1;live=1;systemlink=1;onlinegame=1;players=2;next_map=nazi_zombie_asylum`,
then `Server: nazi_zombie_asylum` and the missing BSP error. No Verruckt
fastfile load preceded the error. This identifies the failing engine path;
it does not establish why the next zone failed to load or whether lobby
hand-back is safe. The reported lobby-path crash has no retained log.

For the guest Hellhound issue (#123/#131), the absence of dog assets from
`mod.ff` alone does not establish a mismatch. On the rig, decompressing the
stock Der Riese fastfile finds null-terminated `zombie_dog_run`,
`zombie_dog_walk`, `zombie_dog_trot` and `zombie_dog_idle` names; the stock
Der Riese patch and `common.ff` contain `animtrees/dog.atr`. Verify the
actual guest's install with `preflight_fingerprint`, compare paired
`developer 1` logs and run `coop_client_visuals` before deciding whether
duplicate precaches in the Mod Package are necessary.
