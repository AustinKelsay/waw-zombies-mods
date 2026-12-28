# End-to-End Verification Runbook (`waw_gauntlet`)

This runbook documents how operators and agents run the automated verification quality gate for **Classic Mode**, **Enhanced Mode**, and **Zombie Gauntlet** across all four stock Call of Duty: World at War Nazi Zombies maps (`nazi_zombie_prototype`, `nazi_zombie_asylum`, `nazi_zombie_sumpf`, `nazi_zombie_factory`).

---

## v0.30.0 checkpoint · 28 December 2026

The nine bug-fix sprints run from `7ad3405` through `56ca462` on main. The final offline suite passed 3,966 tests in 178 modules. PowerShell parity skipped because `pwsh` was unavailable. Both build profiles passed their audits.

To repeat the final seven solo checks, build the test profile in the isolated prefix and run

```sh
python3 scripts/run_scenarios.py --skip-build --retries 0 --scenario \
  portal_spawn_factory bonus_points_factory world_state_revisit_factory world_state_revisit_asylum \
  finite_approach_factory finite_platform_factory finite_refill_factory
```

All seven passed across targeted runs. The portal fired once until the player left and returned. Bonus Points updated both spendable points and the match score. Return visits restored routes and power before Prep. The bot bought Quick Revive, descended from the upper platform and reached wall ammo. The first platform test failed before the floor probe fix and passed twice afterward.

A separate Der Riese run reached round 4 with 36 kills. All 5,566 recorded combat decisions replayed identically using the recorded movement proposals. Movement still stalled 31 times. The ammo routing change came after that run and passed a targeted refill check. Its effect on full runs is unmeasured. The last sprint had no second PC for guest reconnect, bleed-out or map transition checks. Repeat those with a peer before treating them as live verified.

## v0.30.0 playtest

Run these in the isolated test profile after building with `python3 scripts/build_mod.py --profile test`.

- `python3 scripts/run_scenarios.py --skip-build --scenario gauntlet_survival_factory unstuck_factory acid_sprayer_damage_factory boons_roguelite boons_cycle_transition requisitions_factory classic_mode_isolation` exercises the mode split, recovery gesture, cooldown, damage, rewards and shops.
- `python3 scripts/run_scenarios.py --skip-build --scenario finite_perk_station --retries 0` opts in to sending two solo test menu screenshots to `finite/mistral-5-nano` via Pi. The model picks the next Juggernog tier. The harness clicks the menu and checks the actual score and perks. No model tools, project context, gameplay logs or fallback model are used. This tests one shopping sequence. It does not play a full match.
- For the guest regression, start a two-PC run, buy Juggernog, bleed out, spectate a teammate with Juggernog, and respawn. Check the guest can buy Tier I once for 2,500 before II becomes available. Repeat after a map change and check the host retains their own perks. The offline ownership test simulates the stale flags. A live guest is still required for confirmation.

### Let Mistral play a solo attempt

With the test build, ImageMagick, initialized WaveTest and offline profiles, and Pi configured for
`finite/mistral-5-nano`, run this from the repository root.

```sh
python3 scripts/run_finite_survival.py --max-decisions 60 --max-seconds 900
```

This sends isolated 1280×720 menu frames, 768×432 gameplay frames and up to two
prior actions to Finite. The original screenshots stay on disk. Each Pi call has
tools, extensions, project context and session persistence disabled. The model dismisses the online dialogs, picks Solo → Zombie Gauntlet →
Nacht and chooses movement, aim, melee, shooting, reload or use while the game runs.
The runner maps choices to ordinary keys and mouse actions. A knife choice repeats
for up to nine seconds while the next reply is pending. A shot command fires a
five-click burst. Replies older than 15 seconds are discarded. The model gets
no enemy coordinates or log data.

The runner leases the local test prefix, stages the recorder's offline controls and
graphics, then restores the profiles on exit. It uses log events to check the mode,
wait for stages and stop at a wipe. The call cap includes menus and retries.
Success requires a matching wipe and at least one non-idle gameplay decision. Gauntlet is endless, so a
wipe records a completed attempt, even if zero rounds were cleared. A timeout,
lost focus, three consecutive failed requests or a missing wipe leaves the attempt incomplete.

Look under `.smoke_logs/finite-survival/` for numbered frames, `decisions.jsonl`,
`inputs.json`, `events.log`, the end screen and `report.json`. Keep the recovery
directory private. It contains local profile backups. This is an opt-in experiment
outside the automated gate and the Player Bot reference recordings.

On 21 December 2026 two attempts on test build `0.30.0-2f0b86d-dirty`
reached a natural wipe on Nacht. Each had one offline player, a fresh Stage 1,
a Round 1 wipe, zero rounds cleared and 500 points on the end screen. The first
prompt produced 24 repeated stationary melee decisions. With the example removed,
Mistral made five decisions, including two left turns, reload and forward movement.
One request timed out and two replies arrived too late to use. The last frame
showed a hit from the right before the next reply. The game recorded a reset and
summary both times. These runs did not exercise a Stage transition. Earlier setup
failures and interrupted attempts are excluded. After a hard process stop, check
the active profile and both configs against the private recovery files before
launching again.

### Local survival benchmark

Use the test build and the same private profile, Tesseract and XTest setup as assisted
play. A valid `--fixed-order` implies `--reflex` and launches the requested map
directly. It makes no model requests and skips frontend coverage. The runner
checks mode, starting map and round. Stage length and spawns can still vary.

```sh
python3 scripts/run_finite_survival.py --mode gauntlet --start-map factory \
  --fixed-order '{"goal":"center","style":"aggressive"}' --max-seconds 900
```

On 27 December 2026 the baseline wiped on round 3 with 19 kills. Two
consecutive runs with the revised controller reached round 4 on Der Riese.
Both started with the Colt and 500 points, bought the Gewehr 43, finished
drinking Quick Revive before round 3 and had 31 kills when round 4 started.
The second run also waited for movement to settle before facing a wall buy
and deferred optional rifle reloads around close groups. These observations
cover two runs with different spawns and do not establish a success rate.

In `report.json`, `trace_metrics.final_engagement` summarizes up to three
game seconds of the last map and trace generation. It records the last
loadout and balance, weapon actions, closest visible target and peak number
of targets visible at once within 130 engine units. Proximity alone cannot
identify the killing hit. Check `outcome` before interpreting the window
since a timeout can also produce a partial trace.

`weapon_actions` counts dispatched inputs. `engine_shots` counts game
notifications in that same window. A burst can fire several rounds and
a click during a reload may fire none. Without a matching log the shot
count is unknown. Each fresh wall probe is saved in `context.wall_scan`
in `trace.jsonl` so you can inspect the 16 measured distances. Combat replay
uses the recorded movement proposals and does not re-run navigation.

`trace_metrics.stall_events` lists each stall the controller detected in game
time, with the eye position, current goal, closest threat and the keys held
before and after the stall. Older traces can lack `blocked_keys`. The separate
`stalled_ticks` estimate compares consecutive movement samples in wall time
and can differ when the game runs slowly.

The test build logs `COMBAT_VITALS` when a combat sample first sees a player or
their health, remaining solo charges or Quick Revive timestamp changes. The
final window reports the latest `health`, `solo_charges` and `last_qr_ms` from
the same map session. Missing values are unknown. A new timestamp confirms
a save in solo play even if health recovered between samples. Damage between
samples can go unseen.

To isolate shopping from combat, run
`python3 scripts/run_scenarios.py --skip-build --scenario finite_courtyard_perk --retries 0`.
This opt-in scenario recreates the Der Riese courtyard decision with a Gewehr 43,
1,580 points and pinned zombies. The bot must select Quick Revive, walk to the
Station and buy through the UI once, leaving 80 points. A side door near the
starting position used to make it wait for an extra 750 points.

Run `python3 scripts/run_scenarios.py --skip-build --scenario finite_courtyard_pressure --retries 0`
to check the same purchase with damage enabled and a live zombie on the route.
The bot starts on the open courtyard floor with a Gewehr 43 and 1,580 points.
It must kill before buying, pay once, and end with 80 points plus the combat
awards. Both scenarios require a real solo charge after the drink finishes.
The player can still lose a bottle and receive a refund between payment and
activation. Neither check measures survival from a fresh pistol start.

Three more opt-in scenarios exercise the approach to a purchase on Der Riese.
Use the same command with the following scenario IDs.

- `finite_approach_factory` starts 40 points short of Quick Revive. The bot
  must walk toward the kiosk before seeing an enemy, keep the menu closed,
  earn the difference in combat and finish the drink with one solo charge.
  Under a center or carbine order, a loaded Gewehr or M1 with ample reserve
  lets the bot close the distance during a lull when it is within 200 points
  of its first Quick Revive. An explicit perk list or first purchase takes
  precedence.
- `finite_platform_factory` starts on the spawn platform with a Colt, 650
  points and two attackers below. The bot must reach the lower floor with
  at most two upper-floor stalls, fight and spend 600 points on the Gewehr.
  Reported descent time uses the engine clock. Map probes completed before
  keydown no longer count toward the time spent walking into a wall.
  Each new wall scan also records floor drops 128 units out along the 16
  rays in `context.wall_scan.drops`. The controller looks for a landing near
  the goal height and avoids blocked rays, steep drops and nearby enemies.
  Older traces without this field still replay.
- `finite_refill_factory` starts above the same wall with a loaded Gewehr,
  no reserve and 1,510 points. The bot must use the measured descent and pay
  exactly 300 points for ammo, leaving 1,210. With 30 rounds or fewer, the
  controller can consider a lower wall beyond the usual floor tolerance
  when the floor probes show a way down.

Run `python3 scripts/run_scenarios.py --skip-build --scenario finite_crowd_factory --retries 0`
for a close fight with damage enabled. Four moving zombies start in front of
the Gewehr-equipped player on Der Riese. The trace must show four targets
within 150 units on the first sample. At least two attackers must move 20 units
and the player must move 50. The check requires three engine-confirmed shots,
four kills, positive health at the end and at least 30 matching combat plans.
This is a staged Enhanced encounter. Use a fresh Gauntlet run to measure
round survival.

Use the same command with `--scenario finite_reload_factory` to start with
one round in the magazine. The player must move at least 50 units between
running dry and refilling, then fire again. The check requires an engine
reload event and a transfer from reserve into the same weapon.
`trace_metrics.empty_clip_windows` records displacement, elapsed game time,
stalls and the peak number of visible enemies within 130 units. An interrupted
trace or weapon change can leave `refill_ms` unset even after a reload input.

### Assisted solo survival

Use the same setup plus Tesseract and the local XTest backend. From the repository root, run

```sh
python3 scripts/run_finite_survival.py --reflex
```

This opt-in mode uses the test build's line-of-sight and ammunition data for local combat.
The player starts with normal health, ammo and points. Mistral picks the offline menus, then
chooses a goal and engagement range from a screenshot. The local controller keeps the last order
while waiting for the next one. It requests a new plan 16 seconds after a successful reply.
Three consecutive failures, 60 model requests or 900 seconds end the attempt as incomplete.
Assisted play allows up to 90 seconds for a menu reply. After 15 seconds the entire
menu capture must still match byte for byte before acting. In assisted combat the
runner accepts strategic replies within a 75-second request timeout.

On Nacht, the Carbine order saves 600 points for the M1 instead of buying
the Kar98k first. On Der Riese it can use the Gewehr 43. Once armed, center and
Carbine orders favor the first affordable perk over a routine ammo trip.
At 30 rounds or less, the bot budgets for a refill. At 15 or less, an available
refill takes priority. Hold cancels the trip. The runner checks nearby threats
and looks for a change in ammo, weapon or points before counting a wall buy.
Close enemies pause the 28-second route timer. Detours around obstacles use
the remaining time. Careful and aggressive orders cap engagement at
450 and 850 game units respectively. Each gun also has its own range limit.

On Nacht the Thompson order accepts three purchase priorities.

- With `first=quick_revive`, buy the M1 and Quick Revive (1,500 points)
  before opening HELP. After buying the Thompson, return for Juggernog
  (2,500 points) during a lull.
- With `first=gun`, buy the Thompson before returning through HELP for
  perks. Buy Juggernog first when both perks are affordable. Otherwise
  take Quick Revive when possible and return later for Juggernog.
- With `first=juggernog`, buy the M1 and save for Juggernog before opening
  HELP. This order skips the return trip. Omitting the priority skips
  both perk purchases on the Thompson route.

A return trip requires more than 95 rounds in reserve, enough points, and
no visible threat within 325 units. Check `return_for_juggernog` and
`return_for_quick_revive` for departure and re-entry, then check the station
events for actual purchases. On a new map the controller reads
`PERKS_RESTORED` to avoid trying to buy carried Tier I perks again.
A restored Quick Revive icon alone cannot confirm a remaining solo save.

The controller can skip the M1 if it already has enough points for HELP
and the Thompson and is not saving for a perk. The controller waits for the 1,000-point
door prompt, walks through the doorway and fights in the next room until it can
afford the 1,500-point wall buy. The route approaches the wall from the side to
avoid the support pillar. The controller checks the visible item and price and
samples nearby enemies again before pressing Use. The M1 can start circling
when several enemies approach in the HELP room. The Thompson fires short
bursts and circles between the supports. At 135 reserve rounds or fewer
it can leave the circuit to buy ammunition. Three or more visible enemies
within 500 units delay the trip while more than 30 reserve rounds remain.
On Nacht the owned prompt reads “For Weapon [Cost: 1200], For Ammo [Cost: 600]”.
Only use that prompt for ammunition with the Thompson equipped. Check
`resupplied` for a reserve and total ammo increase during Use. Check the
score separately to establish the price charged.

Look for `help_crossing` and a `weapon` row with `thompson` in `reflex.jsonl`,
then check `COMBAT_SHOT` in `combat.log` to confirm actual fire. Each `corner`
records a waypoint reached. Count a circuit only when the bot returns to the same
corner after reaching the other three in order without a trip to the wall.

On Nacht the center order also authorizes Tier I Quick Revive (1,500 points) and
Juggernog (2,500). The model chooses which to buy first. Orders without a priority
default to Quick Revive. The controller waits for the selected price, walks to the
unified kiosk in a lull and holds Use. It clicks only after a fresh UI event names
the Perk Station and shows enough points. It checks the purchase event for the
item, tier, price, status, UI source and exact score deduction. The controller
closes the menu, returns to combat and skips perks it has already bought.
At 30 total Carbine rounds or fewer, the controller reserves 300 points for ammo
before buying a perk. At 15 total rounds or fewer the refill always takes priority,
even before the first perk.

Check `perk_purchases` in the run report, `STATION_OPEN`, `STATION_PURCHASE` and
`STATION_CLOSE` in the event log and the matching `perk-*.png` and
`receipt-*.png` captures. A Quick Revive receipt establishes a purchase only.
Verifying that a lethal hit consumed a charge requires separate evidence.

For a longer attempt with time for a normal 5–8 round first stage, run

```sh
python3 scripts/run_finite_survival.py --reflex --max-seconds 1800 --max-decisions 100
```

Pi uses `finite/mistral-5-nano` by default. On the test machine, add `--opencode`
to select the configured OpenCode `tailnet-spark/mistral-5-nano` provider explicitly.
The runner uses the CLI's own authentication and an empty temporary working directory,
denies tool permissions, disables configured MCP servers and disables session sharing.
OpenCode archives each call locally, including its attached frame. It does not use
Pi's no-session mode. The report identifies the selected provider. The runner does
not change providers or replay orders on failure.

The game rolls the stage length and destination. A handoff requires a stage clear, a new
map load matching the announced destination, a matching run ID and a live solo round at the
new stage's starting round. Check `stages` in the report and `arrival-2.png` for the
first handoff. A planned destination in `STAGE_INIT` alone does not establish arrival.

The controller uses read-only bridge probes for combat samples, wall distances,
interactable locations and wall purchase prompts. It can track up to
eight enemies with a clear sightline, including enemies outside the camera view. It steers with
mouse movements and uses normal keys and buttons for walking, dodging, aiming, firing, knifing,
reloading and purchases. This is engine-assisted play. Keep it separate from screenshot-only
and reference player results. No invulnerability, forced kills, free purchases, map skips or
speed changes are requested.

In the run directory, `decisions.jsonl` holds the model's choices. `reflex.jsonl` records
local actions and purchases attempted. `combat.log` records game notifications, including
fired shots and scoring events. Match `COMBAT_SHOT_TARGET` to `COMBAT_SHOT` by
shot number and game time to inspect the positions of recently observed targets
when the rifle fired. These positions are for analysis after the run. They do
not establish a hit. Each sighted burst in `trace.jsonl` records its trigger
presses in `dispatched.ads_clicks`. The report counts kills from death awards
and shots from weapon notifications. Trigger presses can outnumber shots
during a bolt cycle or reload. Look for
`RUN_WIPE` and `RUN_SUMMARY` in `events.log` and compare them with `end.png`.

On 21 December 2026 three assisted solo runs on test build `0.30.0-2f0b86d-dirty`
ended in natural wipes on Nacht. Each run logged a reset and summary with no
Directives or Bounties. The controller and stage targets varied across runs.

| Attempt | Controller changes | Round reached | Cleared | Kills | Shots | End score |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | Local combat and wall purchase | 2 | 1 | 8 | 25 | 1,030 |
| 2 | Aim down sights and recheck targets | 3 | 2 | 15 | 68 | 2,530 |
| 3 | Retry unreadable offers, resume routes and sidestep | 3 | 2 | 13 | 35 | 1,580 |

In the last attempt the controller recognized the wall offer on its second
read and bought the rifle in Round 1. It moved away from the rear wall in
Round 3 but died at close range with two rounds loaded and 18 in reserve.
None of the attempts reached a map transition or verified a wall ammo refill.

Four more attempts on the same build used the Carbine. The game selected the
target for each attempt. The table records rounds reached, including the round
in progress at the end.

| Attempt | Target | Round reached | Kills | Result |
| --- | ---: | ---: | ---: | --- |
| 4 | 5 | 4 | 38 | Wipe after the Carbine ran dry |
| 5 | 7 | 3 | 15 | Incomplete after three 25-second strategy timeouts |
| 6 | 7 | 4 | 32 | Wipe after two successful ammo refills |
| 7 | 8 | 5 | 53 | Wipe with four rounds cleared, 233 shots and 5,010 points |

Attempt 7 used continuous movement during close combat and bought three
refills. The last two strategy requests before the interrupted one timed out.
The controller continued under the last center-defense order. It died with an
empty magazine and 91 rounds in reserve after repeatedly initiating melee
during reload attempts. A subsequent offline check covers suppressing those
melee inputs while the Carbine reloads from Round 3 onward. The effect of
that change and the Stage 2 arrival check still need live verification.

### Perk shopping results

On 21 December 2026 six fresh OpenCode Mistral 5 Nano attempts on the same
test build ended in normal solo wipes on Nacht. In order, they reached rounds
2, 3, 4, 2, 4 and 4 with 5, 18, 33, 8, 33 and 30 kills. The reload protection was
active throughout. Changes to the route, movement, offer reader and perk priorities
between runs make these observations unsuitable for estimating perk effects.
Two Pi attempts that timed out during setup and a stopped local replay are excluded.

The last two runs each bought a Tier I perk in Round 3. The Quick Revive run
went from 1,540 points to 40. The Juggernog run went from 2,550 to 50.
Both UI receipts showed OWNED and matched the game events. Neither run bought
both perks. Neither the consumption of the solo save nor arrival on a second map
was verified. The Juggernog purchase left 29 Carbine rounds and too little money
for a refill. The subsequent low-ammo spending rule was tested offline against
that case and still needs a live run.

### Record a solo run

On the private playtest display, capture the 1280×720 game window from
the menus through the end of the attempt with

```sh
python3 scripts/run_finite_survival.py --opencode --reflex --record --max-seconds 2700 --max-decisions 135
```

FFmpeg records H.264 video at 30 fps. The runner creates a temporary audio sink
for Wine through PulseAudio or PipeWire and records only its monitor. If the sink
cannot be created, recording continues without audio. The player's microphone
and desktop are excluded. The runner removes the sink on exit. Check the output
level if Wine has a low per-application volume.

The run folder contains `gameplay.mp4` and `recording.log`. The temporary
`gameplay.mkv` is removed after a successful remux. Timestamps in
`reflex.jsonl` are in seconds from shortly after capture starts.
The strategic requests now include the last observed weapon and ammo counts
alongside the screenshot. Prep requests exclude the previous map's equipment.

### First assisted second-map arrival

On 21 December 2026, OpenCode `tailnet-spark/mistral-5-nano` chose the menus
and strategy on test build `0.30.0-2f0b86d-dirty`. The local controller handled
navigation, purchases, aiming and combat. An initial attempt stopped manually
in Round 3 with 26 kills because the wall showed 1,500 points for the Thompson
and the reader expected 1,200. It is recorded as incomplete.

After the price and route corrections, run folder `20261221T201803391922Z`
under `.smoke_logs/finite-survival/` recorded a normal solo Gauntlet run.
The player bought the M1 in Round 1, crossed HELP in Round 2 and bought the
Thompson in Round 3. It reached 52 consecutive circuit waypoints and finished
Round 5 with a melee kill after the Thompson ran dry. The totals were 58 kill
awards and 336 shots, including 219 with the Thompson. A wall refill remains
unverified.

The same run ID appeared on Nacht and Verrückt. The log shows a Stage 1 clear,
solo transition, Stage 2 initialization, 4,240 points restored, the 45-second
prep phase and a solo Round 6 start. The arrival sample shows 20 rounds loaded
and 200 in reserve. The player died before the first new strategy reply arrived.
No shots or kills occurred on Verrückt. See `arrival-2.png`, `events.log`,
`decisions.jsonl` and `report.json` in that folder.

Following that run, the assisted runner requests a fresh order on the new map
during prep. It withholds all gameplay input until the new stage, solo round
and rendered scene pass validation. A rejected handoff discards the reply.
A `phase` of `prep` in the decision log marks these requests. Their elapsed
time includes waiting for the round to start. This change still needs live
handoff verification.

### Recorded attempts to reach Stage 3

On 21 December 2026, four recorded assisted runs with OpenCode Mistral 5 Nano
ended in solo wipes on Nacht. The game rolled the targets and destinations.
Each session began in the menus and used normal purchases. The controller changed
between attempts, so the results do not measure the effect of a single change.

| Run folder | Nacht target | Reached | Kill awards | Shots |
| --- | ---: | ---: | ---: | ---: |
| `20261221T204039926685Z` | 5 | 3 | 23 | 124 |
| `20261221T205009973717Z` | 8 | 5 | 57 | 339 |
| `20261221T210433855783Z` | 5 | 4 | 29 | 159 |
| `20261221T211506932768Z` | 5 | 4 | 33 | 179 |

The first attempt missed the Thompson offer because the reader counted a
digit before the weapon name. The second equipped the Thompson, then a hold
order interrupted the trip for ammunition. The third repeatedly lost the door
prompt. The fourth approached the doorway facing through the frame, opened it
on the first try and later bought the Thompson. The player got stuck near the
stairs with an empty clip, completed a reload and died at close range. The
west side of the circuit was moved inward afterward and needs live verification.
Neither a Thompson wall refill nor the prep-phase order on the second map was
verified in these attempts.

### Recorded follow-up runs on Nacht

The next attempts used the same OpenCode model in regular solo Gauntlet.
Mistral chose the menus and strategy. The local controller handled combat,
movement and buying. Each run started from the menus on the private test build.

| Run folder | Nacht target | Reached | Kill awards | Shots |
| --- | ---: | ---: | ---: | ---: |
| `20261221T221158765898Z` | 5 | 4 | 41 | 266 |
| `20261221T222435951975Z` | 8 | 5 | 59 | 373 |
| `20261221T223908356200Z` | 5 | 4 | 32 | 190 |
| `20261221T224959909898Z` | 6 | 5 | 62 | 367 |

The first run equipped the Thompson but reversed into the group during a
reload against the south wall. The next controller allowed a clear pass
along the wall. It waited for `WORLD_STATE_CAPTURE` for the Nacht door at
`178/574` before budgeting the purchase. The second run confirmed that
event and the crossing. In Round 5 the controller rejected the 600-point
ammo prompt because it expected 750. See `thompson_wall-7101.png`.
After 218 Thompson shots the player switched to the Colt and died.

The next two runs allowed for coasting after key release. Both opened HELP
in Round 2 and equipped the Thompson in Round 3. The third run ended after
a turn back toward zombies occupying the southwest corner. The fourth run
skipped that corner at 564.867 seconds and reached the wall in Round 4.
At 619.055 seconds the reserve rose from 73 to 200 with 20 rounds still
loaded. Compare `thompson_wall-8035.png` and `032.jpg` for the score change
from 3,000 to 2,400. The last live sample showed 7 loaded, 85 in reserve and
five visible enemies. Movement along the x axis stopped at 274 while the
player tried several directions. All four runs ended in solo wipes on Nacht.
The changes between attempts preclude a controlled comparison.

### Juggernog before HELP

On 21 December 2026, OpenCode `tailnet-spark/mistral-5-nano` chose the menus
and strategy on the private test build. The local controller aimed, fired,
moved and made purchases. Each recorded run began from the offline menu
with normal points, health and ammo. The game chose the length of Stage 1.

| Run folder | Nacht target | Round reached | Kills | Shots | Juggernog |
| --- | ---: | ---: | ---: | ---: | --- |
| `20261221T231456704747Z` | 7 | 4 | 39 | 202 | Round 4, 2,570 to 70 |
| `20261221T233113422100Z` | 7 | 6 | 66 | 358 | Round 3, 2,540 to 40 |
| `20261221T235127184355Z` | 7 | 4 | 36 | 174 | No purchase |

The first run replenished the M1 before buying Juggernog. It ended at the
east wall of spawn. A separate launch between the two runs timed out before
the first gameplay order and is excluded. The runner now gives a first live
order 18 seconds and a prep order 30 seconds. While an accepted plan is
active the next request can still take up to 75 seconds.

The second run used the new route around spawn. The last nine kill awards of
Round 4 came from melee after the M1 ran dry. The bot refilled the M1,
opened HELP, equipped the Thompson and reached Round 6. Its last live sample
showed eight visible enemies near the door frame and 96 rounds left. The
next revision added clearance around the HELP frame and the stair obstruction.
The controller can also leave its loop for the M1 wall when the southbound
path is clear and it has at most 15 rounds left.

In the last run the player twice stalled near (-138, -291) on the way to
refill the M1 and died with no rounds left. It never reached the HELP room,
so the revised clearances there remain unverified. The subsequent detour
uses the successful opening approach from (-67, -269) as an offline
regression case. It still needs live confirmation. All three solo runs
ended on Nacht.

### M1 detour and return trips through HELP

The following runs used the same OpenCode Mistral 5 Nano route in regular
solo Gauntlet. The runner recorded the game window and game audio from
the menus through the end of each run. Folder names are UTC.

| Run folder | Nacht target | Round reached | Kills | Shots | Purchase order |
| --- | ---: | ---: | ---: | ---: | --- |
| `20261222T000522487988Z` | 6 | 4 | 29 | 149 | M1, refill |
| `20261222T001519300523Z` | 8 | 4 | 35 | 191 | M1, Juggernog, refill |
| `20261222T002956969625Z` | 6 | 6 | 85 | 527 | M1, Thompson, refill, Juggernog, refill |
| `20261222T004832648891Z` | 5 | 4 | 36 | 208 | M1, Thompson |

The first player moved around the obstruction from (-78, -278) to
(-54, -262) and bought the M1. The later refill increased reserve from 45
to 120 but left the player 80 points short of Juggernog. The runner now
budgets a confirmed M1 refill before deciding where to go next.

The second run opened the station at 2,550 points, earned 10 damage points,
then bought Juggernog for 2,500. The original report marked the purchase
unconfirmed. Replaying the events with the corrected check confirmed the
exact debit to 60. The check counts only score awards between opening the
station and the receipt, with a matching balance for every award.

The third run equipped the Thompson in Round 3 and refilled it twice. The
player went back to spawn, bought Juggernog for 2,500 in Round 5 and
returned to the Thompson room. The last live sample showed eight enemies,
seven rounds loaded and 86 in reserve. Round 6 started but did not clear.
The next revision added the separate Quick Revive trip. The fourth run
opened HELP in Round 2 and equipped the Thompson in Round 3. It ended
against the south wall at (675, 641) before either perk trip. Quick Revive
on this route still needs live verification. All four runs ended on Nacht.
The different targets and controller changes prevent a controlled comparison.

### Quick Revive and the HELP room

These recorded attempts used OpenCode `tailnet-spark/mistral-5-nano` in
regular solo Gauntlet. Mistral chose menus and strategy. The local
controller used the test build's combat samples and real game inputs.
Each attempt started at the menus. The game chose the target round and
next map. The controller changed between runs, so the results describe
individual attempts.

| Run folder (UTC) | Nacht target | Round reached | Kills | Shots |
| --- | ---: | ---: | ---: | ---: |
| `20261222T013428990423Z` | 5 | 5 | 41 | 319 |
| `20261222T014736257821Z` | 8 | 4 | 30 | 197 |
| `20261222T020127722653Z` | 7 | 3 | 14 | 86 |
| `20261222T020847327167Z` | 7 | 3 | 16 | 110 |
| `20261222T021818032728Z` | 8 | 4 | 33 | 161 |
| `20261222T023020745791Z` | 7 | 4 | 24 | 130 |

Both of the first two runs equipped the Thompson in Round 3 and ended
near the HELP doorway. In the first run the player refilled the Thompson
and reached the target round. The wipe reported four completed rounds.
The next two runs ended before the Thompson purchase. On the fourth run
the M1 controller started circling when flanked. It reached 20 consecutive
corners before six enemies trapped it against the south wall.

In the fifth run Mistral chose Quick Revive before HELP. At 423 seconds
the station charged 1,500 points, reducing the balance from 1,600 to 100.
`PERK_APPLIED` confirmed Tier I and `027.png` shows `QRx1`. The reserve
rose from 15 to 120 after the M1 refill. The direct route from the wall
to HELP climbed the blocked stairs at (144, 35, 142). At about 657 seconds
in the full video the HUD changed from `QRx1` to `INVULN`. The player
continued fighting and died at about 670 seconds. The revised route
passes between the spawn posts at (-24, 201) before turning toward HELP.

The sixth run bought Quick Revive at 461.53 seconds. The HUD again changed
from `QRx1` to `INVULN` at about 630 seconds. The player reached HELP from
spawn without refilling, so the stair detour still needs a live check.
Three reads at (166, 569) and one at (161, 552) yielded no usable door
offer. The controller now backs away after one missing prompt when still
against the frame and clear of enemies. This change has offline coverage
only. All six attempts ended on Nacht. Neither the next map's prep order
nor recognition of restored perks was exercised in these runs.

### Generic single-arbiter AI playtester · 22 December 2026

Replaced the Nacht-hardcoded reflex heuristics and competing camera writers
with a map-agnostic five-primitive controller (`finite_world.py`,
`finite_steering.py`, `finite_arbiter.py`, `finite_planner.py`,
`finite_replay.py`, and the hard-cut `finite_reflex.py`):

- **Engine & 3D navigation fixes:** `bzt_agent_combat_sample` now sorts and
  emits the nearest 8 sight-trace-visible zombies (instead of arbitrary array
  order); read-only `probe interactables` discovers stations, custom wall buys,
  stock wall buys, Mystery Box, and doors/debris on any map; `Navigator`
  validates 3D vertical arrival (`z_tol=88u`, `floor="any"`).
- **Dynamic spatial sensing & open-space steering:** Cached 16-ray `probe walls`
  scans, walkable cell breadcrumbs, decaying stall-edge memory, and barrier-open
  invalidation drive open-space steering and obstacle bypass without hardcoded
  map rectangles or waypoints.
- **Single action arbiter & offline replay:** `ActionArbiter` owns camera
  settle (`look_flight`) and enforces reload-safe forward-only sprint and
  single-camera-writer invariants. `buy_stock_wall()` verifies live weapon/ammo
  or score changes (with read-only `probe wall_use` glare fallback) before
  recording coverage. Every tick logs full samples, proposals, rejections, and
  dispatched inputs to `trace.jsonl` for deterministic offline replay.
- **Controlled benchmarks & feature runs:** `run_finite_survival.py` supports
  `--fixed-order` for zero-LLM-variance survival benchmarks alongside live
  Mistral `--test-everything` strategy using map-agnostic `feasible_summary()`.

Offline suite: `python3 scripts/build_mod.py --profile test` (`audits=pass`,
`missing=0`) and `python3 -m unittest discover -s tests -p 'test_*.py'` passed
3,775 tests (1 skipped); post-polish targeted suite passed 278/278 tests.

| Run folder (UTC) | Map & mode | Round / Kills | Verified live | Arbiter violations / Replay |
| --- | --- | ---: | --- | --- |
| `20261222T212632472499Z` | Nacht · fixed-order `thompson/save_gun` | R3 · 25 kills | 23 interactables, 39 wall scans, divider bypass → M1 Carbine, 57 ADS shots | 0 look / 0 sprint-reload · 0 final-3s yaw reversals · 5,825/5,825 replayed |
| `20261222T213747701807Z` | Der Riese · fixed-order `center` | R3 · 25 kills | 31 interactables, 27 wall scans, 900u courtyard walk → Gewehr 43, 47 ADS shots | 0 look / 0 sprint-reload · 0 final-3s yaw reversals · 5,163/5,163 replayed |
| `20261222T221037954002Z` | Nacht · fixed-order `thompson/save_gun` (`be3b661`) | R3 · 15 kills | 43 wall scans, 0 `turn_stalled`, Kar98k bought, 3D climb to `barrier_debris:167/42` (`z=116`) | 0 look / 0 sprint-reload · 0 final-3s yaw reversals |
| `20261222T221814949332Z` | Nacht · live Mistral `--test-everything` | R3 · 16 kills | 13 Mistral orders, 7 goals, 3 styles, Kar98k + refill + M1 Carbine, 8 swaps, 104 sprint ticks, 23 jumps | 0 look / 0 sprint-reload · 0 final-3s max-speed yaws & reversals · 4,824/4,824 replayed |

Stage 1 clears into Map 2 on this new generic controller remain open for future tuning.

### Check combat replay and native Quick Revive on Der Riese

With the test profile built, run either check by name or run both together.

```sh
python3 scripts/run_scenarios.py --skip-build --retries 0 --scenario finite_combat_replay stock_quick_revive_factory
```

`finite_combat_replay` uses an explicit hold order, a pinned target and the engine's
combat probes. It makes no model calls. It requires three confirmed shots and at
least 30 ticks, then recomputes the combat decisions from `trace.jsonl`. Every plan
must match and all arbiter checks must pass. On December 27 the game reported
eight shots and all 30 plans matched.

The December 22 table counts ticks processed. Comparing plans across eight archived
traces gave 35,720 exact matches out of 38,963 before the replay fix and 38,890
after it. The remaining 73 differences concern whether the camera had finished
turning. Those traces omit aim corrections made while looking down the sights.
New recordings include the pending camera movement even if the shot fails.

`stock_quick_revive_factory` powers the original machine and buys the bottle with
Use. It checks the 1,500-point debit, one solo charge, restored health after a
zombie claw and a spent charge on the next perk check. It then buys Tier II
for 3,000 points, checks for QRx1 and spends that last save on a second claw.
Each save must produce a new Quick Revive timestamp in the combat log.
The nightly tier includes this scenario.

### Check Der Riese reloads after changing the test agent

Run `python3 scripts/run_scenarios.py --skip-build --retries 0 --scenario class_persistence_gauntlet_titan`.
The first map can load even when the second hits WaW's script string limit.
Look for a second Stage Init, Titan restored with 200 maximum health, and
the damage check passing on both sides of the transition. The harness
recognizes `com_errorMessage exceeded maximum number of script strings` as
a fatal error even when the engine only logs it as a dvar update.

The test build groups agent field labels into shared strings and extracts
each label when emitting the probe. HUD allocation labels share a script
name and append the source line at runtime. The emitted labels and source
line numbers stay the same. Keep probe keys in the agent source readable
and run the field packing round-trip test when changing the formatter.

### Check wall recovery and elemental knife hits on Der Riese

```sh
python3 scripts/run_scenarios.py --skip-build --retries 0 --scenario finite_unstuck_factory elemental_melee_factory
```

`finite_unstuck_factory` walks into the courtyard wall. After eight game seconds
of pushing against it, the solo controller must look up, hold Use until the game
reports `UNSTUCK`, move back at least 50 units and restore its view within five
degrees. This test runs only when selected explicitly. To let the controller
recover during a survival run, include `unstuck` in the order's `tactics` list.

`elemental_melee_factory` swings the knife with the Wunderwaffe drawn and
checks that the zombie takes damage without a chain or stun. It then freezes
the same zombie and presses V with the Cryo Cannon drawn. The game must
report a melee shatter with a 2.5× multiplier. The nightly tier includes this check.

### Check ammo refills and Gauntlet damage

```sh
python3 scripts/run_scenarios.py --skip-build --retries 0 --scenario pap_refill_prototype bounty_volatile_factory stacked_powerups_factory
```

- On Nacht, fire the starting Colt, reload and fire once more. Spend 5,000 at
  Pack-a-Punch and check for eight rounds loaded and 80 in reserve.
- On Der Riese, shoot a Volatile within its blast radius. Check for a 40-health
  loss and the Untouchable retry message in both the bounty state and the HUD.
- Walk into Bonus Points and Max Ammo at the same spot. The test checks the
  score award, ammo refill and two distinct text lines in the same frame.
  Inspect the `both_labels` frames and `text_rows` if the messages overlap.

### Check delayed Wunderwaffe hits on Nacht

```sh
python3 scripts/run_scenarios.py --skip-build --retries 0 --scenario tesla_crowd_prototype
PYTHONPATH=tests python3 -m unittest test_bz_box.TestWunderwaffePort
```

The live check fires once into seven named targets. It verifies the clip debit
and checks that all seven are dead after five game seconds. The chain event
only counts selected targets. A round can start during setup, so unrelated
zombies are excluded from the result.

The offline test makes eight delayed hits arrive on the same frame after
target selection ends. Five land immediately and three on the next server
frame. The live test leaves the delays random.

### Check Companion attack timing

```sh
python3 scripts/run_scenarios.py --skip-build --retries 0 --scenario companion_recovery_factory
```

The test hires two Companions on Der Riese and places a Hellhound within
reach of both. It samples health on the game clock to bracket the time from
the first hire going down to the second taking damage. With a 1.2-second
recovery and a 250 ms tick, the next hit should land after 1.25 seconds.
The old behavior allowed a hit after 750 ms.

### Repeat the Kino handoff and perk checks

On Linux, point the route test at a prepared private launcher directory with the verified release and Kino installed. The test uses a separate Xvfb display and copies the game and Proton prefix into temporary storage. Run with WaW closed. Allow space for a copy of both directories if the filesystem cannot use reflinks.

```sh
kit="$HOME/Games/waw-zombies-dev/kino-compat/playtest-v0.30.0"
python3 -m tests.scenarios._kino_route --root "$kit" --mode gauntlet
python3 -m tests.scenarios._kino_route --root "$kit" --mode roguelite
```

The temporary copy uses an extra test script for a fixed route, one round per Stage, short Prep and automatic round clears. The launcher restarts WaW at both package boundaries. Logs and the local History card remain in `.smoke_logs/kino-route/`. The test checks the same run and build on Der Riese, Kino and Nacht, carried points, the Perk Station, random machine rolls, Directives, Bounties and Boon credits. Leave the Boon menu alone so the test can check whether the same three choices return on Nacht.

For a solo save, `python3 scripts/run_scenarios.py --skip-build --scenario finite_save_return_factory --retries 0` sends two isolated game menu frames to the same Finite model as the shop test above. A zombie claw consumes Tier I Quick Revive between purchases. The test checks health, points and ownership before the model picks the upgrade. The first attempt waited for the Tier II protection event and missed the Tier I save. The current check reads the spent charge directly.

For a guest death, configure the two licensed test clients with `WAW_COOP_CONFIG` and run `python3 scripts/run_scenarios.py --skip-build --scenario coop_guest_bleedout_rebuy --retries 0`. This uses a fresh regular Gauntlet and an accelerated bleed-out. Both players buy Juggernog. The guest spectates the host and returns at the round boundary. Check the guest menu captures, both debits, both drink results and the host's unchanged base perk. A missing peer is reported as blocked. The separate `coop_down_revive_rebuy` test exercises a teammate revive.

### Local results · 21 December 2026

Build `0.30.0-947865d` passed release audits. The Windows kit passed ZIP integrity checks and its mod files matched the Linux playtest byte for byte. In a separate private Proton profile, the packaged launcher reached Round 1 on Kino in each Gauntlet mode. Both started without a Directive. Only Roguelite had a pool for later rolls. These launches did not test a full Kino run or Windows installation.

The live test profile bought Juggernog and Apex Insurance in regular Stage 5 with stale Roguelite settings and no challenges. Roguelite carried a Boon from Der Riese into Nacht, where a mouse click selected it. A separate hitless round paid 1,500 once and dropped one Max Ammo. Recovery respected the short hold and cooldown. Two overlapping Acid Sprayer pools dealt 360 damage over 2.1 seconds at round 10. The Finite pilot picked the base perk, then Tier II, and both point debits and grants matched. Classic isolation passed.

In a follow-up, both modes completed the shortened Der Riese → Kino → Nacht route. The launcher carried 550 points into Kino and 600 into Nacht and recorded one History card per run. Roguelite kept an unclaimed three-card offer across the second restart with two pending credits. Gauntlet kept the Perk Station on all three maps. One headless restart stopped at the optimal settings dialog until it was dismissed. Two experimental runs with a window manager stalled at first spawn and were stopped. Both modes passed unattended reruns with a dedicated X server and the harness dialog responder. Each final History card showed two clears and round 3 on Nacht.

The Finite solo return test recorded a Tier I purchase for 2,500, a Quick Revive purchase for 1,500, a spent charge with 160 HP restored and a Tier II purchase for 5,000. The guest bleed-out test reported blocked because the host had no configured peer. No guest screenshots or two-PC success are claimed.

The browser layout check rendered a populated scorecard at 1280×800 and 460×820. A separate host log import showed one two-player Gauntlet run through round 35. Live two-PC guest respawn, Windows installation and extended Kino stability remain open.

## v0.29.0 release checks · 20 December 2026

- **Spike 1** — The [solo Kino runs](#kino-directives-and-bounties) exercised Directives, Bounties, payouts, power and traps. Some used forced rolls or accelerated rounds. Offline tests cover guest melee recovery and Acid effect limits. Engine world fire can still flare orange.
- **Spike 2** — Loopback tests cover private invites, restarts and launcher controls. A local release server exercises SHA-256 checks, Windows kit contents, interrupted installs and rollback. No public release was installed.
- **Spike 3** — Temporary synthetic Steam prefixes cover legacy detection, repeat installs, backup verification, failed swaps, game and lock conflicts, and protected paths. HTTP tests mock the Steam launch request. Chromium showed the Co-op tab on one screen at 1280×800 and 460×820. Both PDFs were rendered and inspected (45 guide pages and 13 art pages).

The seven targeted modules passed 117 tests. `python3 scripts/verify_e2e.py --offline-only` ran 3,664 tests with zero failures and one skip (PowerShell 7 unavailable). No real Steam prefix or live game was used for Spike 3. Still pending are native Windows setup and updates, Steam protocol launch and an online Kino match, plus two licensed PCs for LAN discovery, password enforcement and guest inventory across map changes. File readiness alone cannot confirm a playable lobby.

## Quick Commands

### Native Wayland solo playtest on plebdev-ultra

With WaW closed, run `python3 scripts/launch_solo.py` from the project root to open the audited build in `dist/release`. Add `--nacht` to start solo Roguelite directly. To compare with a saved release, pass its directory, for example `--package dist/v0.21.0`.

The launcher selects the fastest active output by default. Use `--monitor HDMI-A-1` for the secondary screen or `--monitor DP-2` for the primary. Add `--check` to read the selected mode and verify the package without taking focus. Hyprland, GE-Proton11-12 and an initialized `~/Games/waw-zombies-dev/solo-playtest` are required. Each output keeps its own profile under `~/Games/waw-zombies-dev/native-solo`. The launcher copies the stock game there once and leaves Steam's game directory and prefix alone.

Check the right and bottom edges during gameplay on each monitor after a cold start. The nightly `roguelite_sprint` scenario also compares walking with three two-second runs using real Shift and W input.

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
  - **Precache stack (`#426`, `audits.precache_entries`):** WaW 1.7's real script-reference limit is `MAX_PRECACHE_ENTRIES`, a per-root load stack of 1,024 (`ScriptCompile` in `t4sp.exe`). A file is charged its `#include`s plus every `path::func` occurrence (`/# #/` blocks too) on top of whatever loaded it; an already-loaded file costs 0, and the stack restarts at each root (`codescripts/*`, `maps/_callbacksetup`, the `animscripts/*` roots, then `maps/<mapname>`). `scripts/precache_stack.py` simulates that over the stock zone scripts overlaid by the staged ones, for all four maps, and fails the build when a peak passes 896 (a 128 margin) or when a staged script compiled under a stock root (today `_laststand`, `_callbackglobal`, `_gameskill`) references a `_bz_*` or `_gauntlet_*` module. The failure names the map, the root and the full chain. It reproduces the 2026-11-24 overflow (Der Riese `maps/_vehicle` = 1038). Measure any tree with `python3 scripts/precache_stack.py` (stages both profiles into `.test-scratch/precache`) or `--stage <dir>`. The old 499 `_bz_*` total in the tests only warns now.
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
- Before each Proton game launch, the shared session guard requires the leased playtest prefix's `players/profiles/active.txt` to select `WaveTest`, with an initialized `WaveTest/config.cfg`. It refuses drift rather than booting the potentially black-screen `$$$` profile. After Wine shutdown (including timeouts, game kills, Ctrl+C and SIGTERM), it restores the original bytes of both files if changed and logs each restoration. The separate LAN guest retains its own profile name; the Player Bot recorder intentionally stages its cleaned offline profile and owns its existing backup/restore instead. A SIGKILL of the Python runner itself cannot execute cleanup: recheck the profile before retrying.
- `build_mod.py` takes a fail-fast linker lease at `<tools_root>/.waw_harness_linker.lease` for the shared linker workspace. Verifiers snapshot fresh artifacts under that lease, then release it before waiting to deploy to the playtest prefix. The deploy takes the prefix lease before the mod-directory lock.
- Scratch directories go under `~/Games/waw-zombies-dev/harness-tmp/`, because `/tmp` is quota-limited on plebdev-ultra.

**Game-rig diagnostic record metadata (#222, partial).**

Run the explicit-only fresh Enhanced Nacht diagnostic through the ordinary
leased test-profile harness:

```sh
python3 scripts/verify_e2e.py --scenario playerbot_look_calibration --scenario-retries 0
```

Before the first landmark frame the diagnostic waits for contrast in the centre
window, outside the Station. The reader drops isolated green pixels and still
requires three lit bars. Key releases must reach the input backend within 100 ms
of the local deadline. Only the subsequent check that the player has stopped
uses the game clock, allowing 450 ms for braking before two readings at least
120 ms apart. A stalled clock fails the test.

This diagnostic measures fixed relative look steps with read-only
`probe players` poses. The additive `pose_t_ms`, `view_pitch_cdeg` and
`view_yaw_cdeg` fields are test-only; signed angles have 0.01 degree
quantization. Request/reply monotonic times bound each engine sample rather
than treating an ACK as a motion observation. No firing or pixel-based aiming
is performed. Static scenery recognition is a separate verdict on fixed
navigation turns. The diagnostic is not included in the PR/nightly cohorts.

The stdlib-only `waw_harness.playerbot_calibration` storage boundary writes
schema-v2 `calibration.json` alongside measured results, input logs and frames
in the diagnostic run directory. The caller supplies the test build ID,
capture and input backend names, client size and effective game dvars including
FOV, sensitivity, signed pitch, yaw and mouse filtering. Evidence paths must
be nonempty files relative to that directory. Failed diagnostics retain an
explicit reason and cannot be selected by the reader.

The recorder calls `load_latest(root, settings)` on the directory of run
subdirectories. Matching compares the entire settings object; schema-v1
metadata-only passes and incomplete or failed measured checks require a new
diagnostic. A newer failed matching run invalidates any older pass.

**Human Player Bot reference recording (#224 → #225).**

The normal EngineSession Xvfb is invisible on the Omarchy desktop. The recorder
opens a separate, explicitly labelled SDL2 game-only window on the local
Wayland/X11 desktop. It displays the exact 1280×720 game client, not the
desktop or another window; menu pixels are mapped from the live viewer size
to the client's origin/size. F8 switches between absolute menu motion and
native relative gameplay motion; the Wine/Xvfb game's pointer recentering
never moves the operator's desktop pointer. SDL-delivered relative counts
are passed unchanged to the same XTest backend measured by #222. They are
not reconstructed from cursor positions or screen content. Only events
delivered to that view while focused and within its active recording interval
are recorded. No device/global keyboard hooks or desktop screenshots. The
viewer is the sole gameplay input owner; read-only F11 world observations
are serialized when controls are released in LOOK mode and the Station
menu is not pending.

Run the following **on plebdev-ultra from a terminal on the logged-in desktop**,
from the repository checkout containing the recorder. SDL2, Xlib and the
ordinary rig capture backend must be installed (all are present on the rig).
This builds and calibrates the same exact test artifacts; do not rebuild
between calibration and recording because a rebuild can change the build ID.

```sh
cd ~/Work/waw-zombies-mods
ROOT="$HOME/Games/waw-zombies-dev/playerbot-recordings"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
CAL="$ROOT/calibration-$STAMP"
RUN="$ROOT/human-$STAMP"
mkdir -p "$ROOT"
python3 scripts/build_mod.py --profile test
python3 scripts/run_scenarios.py --skip-build --scenario playerbot_look_calibration --retries 0 --log-root "$CAL"
python3 scripts/record_playerbot.py record --calibration-root "$CAL/playerbot_look_calibration" --out "$RUN"
```

Only proceed past calibration when it passes. The recorder waits for the
exclusive playtest prefix lease; it never uses Steam deployment. WaW 1.7's
native command line truncates the original long list of restricted defaults,
so the frontend runner execs a canonical `main/bzt_frontend_defaults.cfg`
with the safe defaults and their logged repeated sets. The audit checks exact
contents before and after, exec witness, effective values and other
mutations. These harness files are removed with the F11 bridge under the lease. It
temporarily removes inherited arranged-test bindings from the **playtest**
profile and retains the active profile's calibrated input settings. It stages
that clean config in the existing native offline profile (`$$$`) and selects
it before boot: cancelling the online-profile prompt must not recreate the
client window or switch to an unsanitized profile during recording. If the
offline profile is missing, initialize it once through the native playtest
frontend before recording. The temporary config pins `r_aaSamples 1` because
WineD3D on the rig's Xvfb draws the frontend at 4 samples but leaves the
Nacht client black after map launch; the otherwise identical single-sample
launch renders the HUD and maintains read-only bridge ACKs. No gameplay
setting is changed by this rendering workaround.

Original config and active-profile bytes are restored after the engine shuts
down, while still holding the lease. If the recorder is killed without cleanup,
stop the leased engine through the harness before restoring
`$RUN.recovery/config.cfg.original` to the exact path in
`$RUN.recovery/restore-path.txt` and `active.txt.original` to the playtest
`players/profiles/active.txt`. If present, also restore
`source-config.cfg.original` using `source-restore-path.txt`.
Do not manually steal a live lease.

1. Click the **Player Bot recording – MENU** window to focus it (within 30
   seconds). If the compositor cannot grant relative capture after you have
   actually focused the window, stop and retry with
   `SDL_VIDEODRIVER=x11 python3 scripts/record_playerbot.py record ...`
   and a new output directory, using the same measured build. The live image
   is the fresh leased frontend; it is not a video
   stream from the Steam install. In the game, select **Solo → Mission
   Select → ENHANCED: NACHT** from the list. The generic ENHANCED MODE
   shortcut starts Der Riese. Use the mouse in MENU mode, or the arrows and
   Return.
2. When the match HUD appears and the terminal reports a matching measured
   calibration, press **F8** to switch to LOOK. Use WASD, the captured mouse,
   V (ordinary melee), hold/release F (repair/Use), Shift, Space, C and R.
   The viewer forwards only these gameplay/menu keys and the mouse
   buttons; console, privileged shortcuts, text entry and unrelated input
   are not forwarded. During the match do not press the firearm button.
   Follow #225's natural reference route, with static scenery/HUD as cues,
   no arranged state, no screen-pixel aiming or pixel-driven aim/fire
   calibration. Keep the game view focused. F8 returns to MENU for menu
   navigation, without sending F8 to the game.
3. At the final rendered Station panel, release all controls, leave it visible
   for at least two seconds of captures, then press
   **F10** (local stop; not an in-game key). Do not switch away from the view
   mid-recording. A close/focus loss, game death/exit, unpaired input edge,
   capture interruption, backed-up input queue or calibration mismatch
   cannot silently become a valid human reference. The view and leased
   game close and the terminal prints the archive path.

The raw archive contains full-client timestamped PNG samples (target 5 Hz),
the physical game-view `inputs.json`, the separately confirmed game owner
`dispatch.json`, measured calibration and evidence, and the #223 independent
observer journal at `observer/events.jsonl`. The input clock is a host
monotonic timestamp reconstructed from SDL queue age and confirmed at
dispatch; engine probe times remain separate. Key repeats are not new
physical edges. The focused SDL window's allowed-control state is cross-checked
against the dispatched holds (not global device state). A stale frame,
missing control edge, queue stall or focus loss stops the recorder and
releases the game controls before capture cleanup. Unexpected edge pairing,
dispatch disagreement or missing frame coverage invalidate the recording. OS-level
motion coalescing before SDL delivery is not measurable; retain the raw
delivered deltas rather than claiming hardware-event completeness.

After the game has closed, open the local review file and scrub to the
representative frames. Use the displayed frame number, not an assumed time,
for labels. Labels are tied to the exact SHA-256 and timestamp and never
send gameplay input. Menu, price, Station prompt and panel categories also
carry explicit #223 HumanLabel-compatible fields for later replay; unlabelled
frames remain unknown, never inferred positive/negative proof. Use the numeric visible HUD balance for score labels.

```sh
xdg-open "$RUN/review.html"
# Example: substitute the actual frame numbers and visible balance values.
python3 scripts/record_playerbot.py annotate "$RUN" --frame 12 --kind menu --text 'ENHANCED: NACHT selected'
python3 scripts/record_playerbot.py annotate "$RUN" --frame 93 --kind window --text 'Fixed wooden window frame A'
python3 scripts/record_playerbot.py annotate "$RUN" --frame 105 --kind repair_prompt --text 'Visible repair prompt'
python3 scripts/record_playerbot.py annotate "$RUN" --frame 81 --kind score --value 500 --text 'Spawn HUD balance'
# Repeat for spawn, later score(s), help_lettering, price_prompt, doorway,
# station, panel; label negative scenery/HUD exemplars as negative.
python3 scripts/record_playerbot.py validate "$RUN"
python3 scripts/record_playerbot.py export "$RUN" "$RUN-compact"
```

For #253 shopping, the pilot and Player use ordinary bounded `Use` (F),
`reload` (R), and `switch` (1, audited as `weapnext`) taps. The shared
frame-only `waw_harness.playerbot_shop.ShopPolicy` accepts `ShopView` labels
derived from fixed scenery, rendered HUD, and prior visible loadout history.
Its `seek` decisions are landmark goals, not private geometry. A consuming
route must neutralize combat, dispatch one indicated bounded action using the
sole owner, release it, then submit a fresh frame. Save its journal with the
attempt; unknown labels are not confirmed transactions. Default: prefer the
200-point Kar98k (100 ammo), alternative 600-point Carbine (300 ammo) in spawn;
reload normally with reserve, seek the matching wall when needed, and stop
discretionary buys at visible net +1000. The 950-point Mystery Box is in the
HELP room, never before crossing. Skip if usable loadout, unless the take was
predeclared a box example. Select the expendable slot first, spin once, wait
for the separate visible trade prompt, and take once only if suitable. A
generic offer uses accept-any only for a depleted slot; do not reroll.
Offhand offers are distinct from primary replacements. Melee and fire
remain the combat controller's responsibility.

The agent reference socket accepts these bounded requests through
`scripts/playerbot_pilot.py action TOKEN JSON` (use its existing socket and
session options; example label values must come from the actual image):

```json
{"kind":"shop_use","view":{"shop_prompt":"kar98k:gun","visible_score":500,"equipped":"colt","clip":0,"reserve":0}}
{"kind":"reload"}
{"kind":"switch"}
{"kind":"shop_note","view":{"shop_prompt":"box:spin","visible_score":600},"reason":"short funds; continue to Arsenal"}
```

A note dispatches no input. The raw sealed decision journal preserves the
frame token/digest, actual requested/sent inputs and the note. The route
author—not the private observer—must declare whether a box-only funded take
is intended and record opportunities, skips, preselected slot, visible
offers or unknowns, post-Use results and reasons for decline/timeout. Do not
use `buy_then_forward` for a shop purchase. Replay authors attach exact
captured image labels, including the spawn score and the fresh HELP balance
before commitment, and both shop frames around each Use:

```sh
python3 scripts/record_playerbot.py annotate "$RUN" --frame 100 --kind shop --text 'Kar98k price and empty starter' --view '{"shop_prompt":"kar98k:gun","visible_score":500,"equipped":"colt","clip":0,"reserve":0}'
python3 scripts/record_playerbot.py annotate "$RUN" --frame 111 --kind shop --text 'New equipped gun and HUD debit' --view '{"visible_score":300,"equipped":"kar98k","clip":5,"reserve":25}'
```

Substitute actual observed values. Prompt labels encode exact interaction and
price: `kar98k:gun`, `kar98k:ammo`, `carbine:gun`, `carbine:ammo`,
`box:spin` (950), `box:spinning`, `box:trade`, `none` (explicit absence);
null is unknown. Other optional labels: `ammo_full` (boolean), `primaries`
(observed identities), `offer` (visible identity, null generic, or
`unrecognized`), `offhands` (observed item/count map). The actual offer can
be unknown. For box review, bind the freshly rendered spin and trade prompts,
post-spin balance and post-trade equipped weapon/ammo or offhand HUD. Use
stable short labels (`colt`, `kar98k`, `carbine`, e.g. `thompson`); native
IDs are preserved only on the private Grader path. Source-backed purchase
serials, score, inventory and actual BOX_GIVE corroboration are described in
[the Grader contract](../tests/fixtures/playerbot_grader/README.md#shopping-and-economic-evidence-253).
No game state, box RNG, unrendered offer, or target observation is passed
to the shopping policy.

A human reference requires menu, spawn, fixed window, repair prompt, two
distinct visible HUD score values, HELP lettering and price prompt, doorway,
Station and panel labels. Use labels that actually appear in the image;
positive/negative exemplars are review data, not proof that a route completed
successfully. The compact schema-v1 fixture retains labelled PNGs (up to 32),
raw game-view inputs, the exact calibration fingerprint and a source archive
digest/retrieval path. It deliberately excludes the private Grader probe/log
stream. Keep the full archive under the stable rig directory above, not
`/tmp`; copy only the compact fixture to independent offline worktrees. The
digest detects accidental modification; it is not an authentication signature.

The explicit-only scripted check uses the same viewer, event decoder, dispatch
and evidence capture but on a second isolated X11 viewer display to avoid
taking the user's real desktop focus. It injects only its own synthetic SDL queue events and labels their provenance `scripted_diagnostic`. It measures #222 on
the freshly built artifacts first in a distinct boot, since #222's exact
calibration cannot be substituted across builds. The check never needs a
second human and never counts toward a human reference. To run:

```sh
python3 scripts/verify_e2e.py --scenario playerbot_recorder_check --scenario-retries 0
```

The archive is under `$ROOT/diagnostic-<run-id>`; inspect its digest and
labelled fixture with `python3 scripts/record_playerbot.py validate <archive> --diagnostic`.
Do not pass `--diagnostic` for #225. The unattended diagnostic exercises
the SDL/X11 view, while the native desktop compositor must grant a person's
Wayland window focus and pointer capture during the human recording.

**F11 bridge and the test-only agent.** `mod/maps/_bzt_agent.gsc` ships only in the test profile, and `--profile release` drops every `_bzt_*` file. It starts from the test seam when `bzt_agent=1`, which the scenario runner sets. It polls every 0.05 s.

- **Transport:** the runner writes `<AppData>/CoDWaW/main/bzt_binds.cfg` (`bind F11 "exec bzt_next.cfg"`) and launches with `+exec bzt_binds.cfg`. Each command is one `bzt_next.cfg` (`set bzt_cmd "..."`, `set bzt_seq <n>`, `set bzt_nonce "<nonce>"`) followed by one F11 press.
- **Replies:** the agent answers `BZT|ACK|seq=<n>;nonce=<nonce>;ok=1|0;...` through `SetDvar("bzt_event", ...)`. A fresh nonce with a stale seq answers `BZT|DUP` and does nothing. Leftover dvars from a previous map are never replayed.
- **Arrange vocabulary (closed):** `ping`, `teleport x y z [yaw [pitch]]`, `face yaw [pitch]`, `points n`, `health n`, `invuln 0|1|2` (`EnableInvulnerability`; `2` (`#267`) is the mod's own post-revive shield instead, so damage hooks still log each hit before the Perks hook cancels it), `give_weapon name` (precached weapons only), `spawn_zombie_at x y z` (on Der Riese, append `chaser [health]` to start a fresh zombie inside the map with normal pursuit and melee), `spawn_dog_at x y z [yaw [goal_x goal_y goal_z]]` (a live Hellhound that hunts the targeted player, or runs to the goal), `glide_dog_model x y z yaw goal_x goal_y goal_z ms` (the bind-pose negative control: the dog xmodel as an un-animated `script_model`; `ms 0` removes it), `freeze_ai 0|1`, `set_round n` (applies from the next round start), `damage_from_zombie n` (real `DoDamage` with a live zombie as attacker), `roll_drops n x y z` (`#132`: `n` pairs of kills credited to the player through the live patched `powerup_drop()`, 1-40; ends with one `BZT|TRACE|kind=drops;flagged=;plain=`), `zombie_health n` (`#115`: health of every live zombie and Hellhound; Zombie Variants keep theirs), `dog_round n` (`#267`: the round after this one is Hellhound Round `n`; the stock `level.next_dog_round`, which Shi No Numa's staged dogs script also keeps since `#268`; its hounds all take the ash trail, because knifing a fire-trail hound trips a stock delete-vs-audio-thread script error), `drop_powerup name x y z` (`#267`: one stock Power-up by name through the patched `powerup_drop()`, as the last hound drops its Max Ammo), `move_variant x y z [health [yaw]]` (`#267`: moves the live Pack Leader, optionally setting its health; `#269`: health `0` keeps it, and `yaw` turns it to face that heading), `fill_powerup_cap` (`#269`: fills the round's Power-up drop count to the stock cap), `play_sound alias` (`#281`: one Wunderwaffe alias, `tesla_*` or `wpn_tesla_*` only, played at the host's position, so a solo scenario streams the aliases a co-op guest's shots would), `refill_ammo` (`#282`: max reserve and a full clip for the held weapon, so a held trigger can fire for a whole round), `drain_reserve` (`#127`: the held weapon's reserve and overflow to 0, so the Field Medic regen's next tick has room to add a magazine), `set_class medic|titan|assassin|broker` (`#127`: grants a Class with no Station and no points; only a player with no Class yet, and it applies the Class's loops without the purchase hook).
- **Probe vocabulary (read-only):** `probe hud|perks|weapons|world|players|ai|companions` emit `BZT|PROBE|seq=<n>;kind=<kind>;...` before the ACK. `probe perks_owned` is `probe perks` without the icon slots (a full kit's slots run `probe perks` past the console line, which swallows the ACK). `probe weapons` reports each primary's `reserves` as `<weapon>:<stock>:<target>:<overflow>`. `probe melee_slot` (#386) reports the Melee Slot weapon, the Special Weapons HUD lane text (`hud`, spaces as `_`, `-` when hidden), the melee-input lock (`locked`), a Boomerang in flight (`out`), the Bowie's `specialty_altmelee`, and `downed`/`alive`.
  - `hud` also lists the bottom-left perk icon slots: `icons=<n>;icon_list=<perk_hud key>:<shader>:<x>:<y>,...` (stock-created icons read `stock`).
  - `weapons` also lists `clips=<weapon>:<n>,...` and Grenadier's `grenade_reserve=<pool>:<n>,...` (`-` when empty).
  - `players` also reports `ghost=0|1` (`#270`): the Assassin's Ghost Slip-Through is live.
  - `companions` (`#117`) lists `count=<n>;c<i>=<id>/<x,y,z>/<yaw>/<model>/<down>/<health>` in hire order.
  - `perks` also reports `solo_charges=<n>` (Quick Revive Solo charges).
  - `variant` (`#267`) reports the live Zombie Variants (`count`, then the first one's `id`, `animname`, `health`, `maxhealth`, `move`, `run`, `legs`, `hunting` (past the stock entrance), `origin`, and (`#270`) `rate` = `moveplaybackrate` and `cryo` (Cryo state live)) with the round it holds (`round`, `zombie_total`, `dog_round`, `dogs`, `dogs_ready` (past the stock spawn FX), `melee_range` = `ai_meleeRange`) the live Power-up drops (`drops=<name>,...|-`) and the game clock `t` (the rig's game clock can run well behind the wall clock, so Pack Leader timings are judged in game time).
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

### Stage Directives in both Gauntlet modes (#107)

Run `python3 scripts/run_scenarios.py --scenario 'directive_*' hud_census_three_elites_roguelite_factory`
with the test build. The test-only `gauntlet_test_directive` forces one Stage, then the next Stage rolls
normally. Set it to `none` to keep an entire baseline scenario at ordinary prices and spawn rates.
The release build has no force option. The host can disable the system with `gauntlet_directives 0`.

| Scenario | What to check |
|---|---|
| `directive_headhunter_factory` and `directive_headhunter_brute_factory` | Real shots measure 2× head and 0.7× body damage, 0.35× against Brute armour. The next map remembers and skips Headhunter. |
| `directive_bargain_prototype` and `directive_bargain_sumpf` | 30 seconds of Prep. On Nacht the Box charges 475 and Broker costs 5,250 at the Class Altar. On Shi No Numa a Roguelite machine charges three quarters of the ordinary price. |
| `directive_blitz_asylum` | On Verrückt in Roguelite, check round 13's initial spawn delay and a live zombie's base and effective speed. |
| `directive_marked_factory` and `hud_census_three_elites_roguelite_factory` | An extra Elite in round 8 pays 400 on a player kill. With Marked, a full squad of Companions, all perks and three Elites, Prep must fit in 31 HUD slots and the steady peak must stay at or below 29. |
| `directive_stack_factory` | The host rolls two different rules for Stage 9 in Roguelite, skipping both previous rules. |

For `directive_blackout_*`, inspect `blackout_fog.png` and `blackout_ammo.png` in each scenario bundle.
Check nearby cover and open paths as well as the badge. A frame with just the HUD or the loading
screen is insufficient. The log must show a successful forced Max Ammo on the second local round
and a shared drop cap of five. The drop is outside that cap.

The December 11, 2026 Blackout checks used the isolated playtest profile.

| Map | Mode | Fog review |
|---|---|---|
| Nacht der Untoten | Roguelite | Pass. The bars, machine and floor stay clear as the courtyard darkens. |
| Verrückt | Zombie Gauntlet | Pass. The doorway and barricade remain distinct from the far wall. |
| Der Riese | Roguelite | Pass. The raised platform edge and the two lit arches remain visible. |
| Shi No Numa | Zombie Gauntlet | Pass at 1280×720. The hut beams, floor openings and barrel stay visible. Earlier 800×600 runs never cleared the intro, so those frames were discarded. |

### Kino Directives and Bounties

Use a disposable, marked Kino profile with the verified map files. The full
test profile plus UGX exceeded WaW’s script string limit. On 2026-12-20 we
used the release profile with a small local test override for selected rolls,
a four-second Prep and accelerated rounds. A separate release run without
that override rolled Marked and Sharpshooter in Stage 2 of Roguelite.
The final release build rolled Bargain Bin and Sharpshooter unforced.

For a solo Stage 2 starting on round 6, force Blackout and Untouchable in
the local test seam. Clear round 6 without taking damage and capture the
start of round 7. Run `python3 tests/scenarios/_kino.py --blackout-bounty <log>`.
Expect one 1,500-point payout, the Bounty ammo and one Blackout Max Ammo
on round 7 with the cap still five. Check the view from (0, 240, 4100)
facing the lobby windows at yaw 270. Blackout darkened the far wall while
the sofas and open aisle stayed visible. From the same spot Blitz changed
the round 6 spawn delay from 1.54756 to 1.16067 seconds.

The Headhunter run recorded 0.7× arm damage. A Sharpshooter check called
UGX scoring with damage, aimed damage and a body kill for zero progress,
then 39 headshot kill events for 39/40. A real M9 headshot finished the
Bounty and paid once. Under Blitz, a real melee press completed Close
Quarters at 15/15 after 14 melee kill events through the same score path.

Separate real Use inputs under Bargain Bin powered
the theatre, bought a 475-point box roll and activated a 1,000-point trap.
Linking the pad and mainframe took the player to the projection room.
Pack-a-Punch deducted 5,000, the upgraded M9 returned to the lobby and
a wall-buy delivered the MP5 for 1,200.

For Marked and Elite Hunter, use Stage 2 starting at round 18. Accelerate
the spawn interval and clear spawned zombies with player-attributed
damage. Leave each spawn alive for at least 1.7 seconds. On the rebuilt
release the native wave had 53 zombies. The Charger, Volatile and Brute
were promoted at 14, 27 and 40 with `forced=0`. Each paid 400 points.
The third hit the normal drop cap of three and Elite Hunter still paid
1,500 plus ammo once. These are solo checks.

### Map World State (`#128`, Gauntlet ADR-0002)

- **Ledger:** host dvar `gauntlet_world_state` = `<slug>:<power 0|1>:<x>/<y>,<x>/<y>;<slug>:...`. A key is the bought trigger's origin rounded to integers, in purchase order. All 49 stock triggers on four maps fit in under 512 of the 1024 characters a dvar holds; a write over 1000 is refused and logged.
- **Build:** `inject_world_state_hooks` patches `door_think`, `debris_think` and `double_door_think` in each map's retail blockers script. The result is staged as `_zombiemode_blockers_gauntlet_<slug>` and the map's other staged scripts are pointed at it, so the entry path runs only the hooked copy. Shi No Numa's `nazi_zombie_sumpf_blockers` keeps its name because the map scripts `#include` it. `WORLD_STATE_SCRIPTS` lists the scripts and think functions each map must have; the build fails if one is missing, extra or duplicated, or if any hooked line (including the Der Riese achievement and stat lines) does not match exactly once.
- **Script load:** on Nacht and Verrückt the hooked copy replaces the stock module. On Shi No Numa (through stock `_zombiemode_spawner`) and Der Riese (through stock `_zombiemode`) the stock blockers still load beside it, unused. Cross-file references reached per map, measured on the retail scripts for main and then #128: Nacht 954 to 956, Verrückt 1173 to 1175, Shi No Numa 1308 to 1313, Der Riese 1487 to 1492. Those totals are not what the engine charges; the per-root precache stack audit above is the gate.
- **Replay timing:** after the map is ready, replay settles 0.5 s (Shi No Numa 3.5 s, Der Riese 1.5 s because `bridge_init` raises the bridge for 1 s and power lowers it), then opens one door group every 0.25 s and the power last. A purchase in that window charges normally and cannot open a blocker twice; on Der Riese `opened` can then read one too high.
- **Der Riese free door:** stock `door_think` also opens a door, unpaid, when `is_player_valid( who )` is false. The capture sits at the opening loop, so that opening is recorded too.
- **Telemetry:** `WORLD_STATE_CAPTURE` (`map`, `kind`, `key`), `WORLD_STATE_REPLAY` (`map`, `saved`, `opened`, `missing`, `power`), `WORLD_STATE_SKIPPED` (`map`, `reason=map_not_ready|blockers_unhooked|ledger_full`).

### Gauntlet Start Map and Next Map (#313)

`python3 scripts/verify_e2e.py --skip-build --scenario 'next_map_*'` runs four
independent fresh Runs (one from each Start Map) using real map loads and the
normal per-Stage map RNG. Each checks the announced destination against the
HUD text, Stage Clear, Stage Transition, and the next Stage load for three
handoffs. The expected badge includes the rolled Directive names and the
shorter destination format used when the badge would exceed 48 characters.
Only Stage Span and Prep Phase are accelerated. Each
Stage's evidence bundle attempts a rendered HUD frame and a Stage Clear
frame; a blank renderer is recorded as missing visual evidence separately
from the live HUD/arrival oracle. The Shi No Numa start uses Roguelite. The deterministic carryover
scenarios keep their test-only routes and check the badge as well.

For the actual frontend (Solo mode menu and Solo map list), open either
**ZOMBIE GAUNTLET** or **GAUNTLET ROGUELITE**, choose any of the four fixed
Start Map buttons, and confirm Stage 1 loads on that map. In Co-op Host
Setup, select either tiered Gauntlet mode, choose the Start Map, and Apply.
A pending Stage Transition must instead display and continue to the queued
map, not offer another Start Map. Guest HUD parity is the two-player HITL
check.

### Real-input solo playthrough scenarios and oracles (`#141`)

Every playthrough boots with `+map` (never `+devmap`), arranges through the agent, acts only with real XTest input (held F, menu clicks, V melee, Space jump, W walk), and asserts on telemetry, probes, and pixels:

| Scenario | Covers | What it proves |
| --- | --- | --- |
| `perk_station_first_buy` | `#129` | Fresh spawn: refused buy at 500 pts, then Juggernog T1 and T2 by real click (`STATION_PURCHASE ... source=ui`, exact debit, `HasPerk`, `probe hud` slot/shader) and the slot-0 pixels against an empty-HUD control. |
| `perk_icons_tier1_row` | `#129` | Verruckt: the four Tier 1 stock perks bought by real click draw the stock icons in slots 0-3 with no duplicate, and the pixels change slot by slot. |
| `station_progression_prototype` | Nacht Station placement | Check the Round 6 Points Floor (600), seed 3,000 points through the test seam, walk from spawn, buy the stairs for 1,000 points, then open the Class Altar and Pack-a-Punch with held F. The run checks that Pack-a-Punch opened during the 45-second Prep Phase and that each menu responds to Escape after the panel is drawn. |
| `station_progression_asylum` | Verrückt Station placement | Walk the north route from the stock spawn point, check the Round 9 Points Floor (900), seed 4,500 points through the test seam, buy its five blockers for 4,250 points, and open the power-room Pack-a-Punch Station with held F. |
| `classic_mode_isolation` | Classic control | `bz_enabled 0`: a real held F at the Perk Station spot opens nothing, zero `BZ_EVENT`, stock 500 points, no custom HUD. |
| `solo_down_controls` | Solo controls | Real zombie claws: Quick Revive saves a lethal claw (charge 1 -> 0, no down), then an unprotected one counts a stock down (`player0downs`) and ends the game. `PLAYER_DOWNED` / `PERK_DOWN_RESET` never fire for the last standing player: stock `player_laststand()` parks on `waittill("forever")` before `notify("player_downed")`. |
| `acid_stream_hue_prototype` / `_asylum` / `_sumpf` / `_factory` (nightly) | `#288` | AI frozen and no bodies in view. The Acid Sprayer sprays by real held fire at four headings, aimed 30 degrees down: first right after the weapon is raised, then after 7 s of idle at each new heading. Each frame is checked per pixel against a bare frame taken at the same heading just before the trigger pull. Known red: the engine's own world-fire FX flare stock orange where the stream lands, whatever the flametable says. |
| `war_club_swing` | `#122` | Buy with F and swing with V. Require a hit, five edge markers, a readable centre and a return to the primary within 200 ms without an empty slot. Record the remaining engine swaps. |
| `borrowed_war_club_grants`, `borrowed_blade_boomerang_grants` | `#237` | Nacht: buy Melee Slot gear by real F, arrange a full primary inventory (2 and 4 slots respectively; the latter buys both Mule Kick tiers by real click). Real V, then real F at the Kar98k wall and at the ready Mystery Box. A streaming read-only weapon trace and `SPECIAL_BORROWED_HANDOFF current=<item>` prove the buy is inside the loan window. Exact replaced gun, exact inventory, cap and new active gun must survive the delayed restore. Box draw is arranged through the test seam; accepting it is real input. |
| `borrowed_stock_bowie` | `#237` | Der Riese: real War Club swing then real F at the stock Bowie wall. The stock switch guard may refuse Use during the loan; if so, require zero debit and unchanged inventory and retry once settled. If a handoff occurs, require the saved gun to be the real primary. Require the stock flourish in the weapon trace, restoration of the prior gun, exact inventory and debit, and the Bowie in the Melee Slot. |
| `coop_borrowed_weapon_revive` (nightly, requires peer) | `#237` | Host and guest each take a real zombie claw at 1 HP while holding each Melee Slot loan, then their teammate revives by real held F. Require the handoff's `current=<item>` witness before accepting the attempt; assert full original weapon inventory, active primary and unchanged teammate inventory. Reports BLOCKED without a configured licensed peer. |
| `default_fov_enhanced`, `default_fov_gauntlet`, `default_fov_classic` | `#150` | `cg_fov` ends at 90 after spawn in Enhanced and Gauntlet and never changes from 65 in Classic. Reads stock script writes, not engine dvar dumps. Host override: `set bz_fov <65-120>` (default 90). |
| `war_club_landing_smash` | landing smash | Real Space then real V in the air: the swing lands as a 360 hit (`landing=1`) at 140u (210u with Brawler II, bought by real click) hitting zombies behind and beside out to that radius and sparing those past it; a grounded real V stays frontal (`landing=0`, 112u). |
| `boomerang_throw_fx` | playtest bug | Invulnerable host, a frozen zombie 70u ahead in the Nacht lane. Real F at its wall buy puts the Blade Boomerang in the Melee Slot (primary count unchanged), then a real V throws it, without Brawler and with Brawler II (`brawler=0` / `2`), while ffmpeg records the window at 30 fps. The throw, hit and catch events fire, no recorded frame grows a green-dominant patch over the pre-throw baseline, and the engine logs no missing sound alias. The fire sound itself is asserted offline (`tests/test_bz_phase2_foundation.py`). |
| `titan_health_gauntlet_carryover` | playtest bug | Nacht to Verruckt, one round per Stage. A Titan with Juggernog I + II (2 x 220 = 440) crosses the Stage Transition: 440 before it, 440 right after the Base Zombies restore, and still 440 after the stock `check_for_jugg_perk()` loop has run many times; Class and Juggernog still owned. Nightly tier only. The co-op revive path is proven offline (`tests/test_bz_classes.py`). |
| `lightweight_station_buy` | ADR-0009 | Lightweight (2,500) and Lightweight II (5,000) bought at the Perk Station by real click: exact debits, `t1` / `t2` in `probe perks`, and the icon slot with its Tier I then Tier II shader. |
| `lightweight_fall_sprint` | ADR-0009 | Vulnerable host. Control without the perk: a real fall from 220u costs health and a held real Shift + W sprint lasts the stock length. After buying Lightweight (Tier I): the same fall costs no health, and the same held sprint runs longer. Sprint is counted from the agent's origin trace `speed_prof` (mean flat speed per 0.5 s; slices at or above 215 u/s, over two back-to-back 80-tick traces, teleporting back every 1.7 s with the keys held). Measured on the rig: stock 7-10 slices, Lightweight 12-14 (it must reach 11 and beat the control by 2). |
| `lightweight_jump_height` | `#121`, ADR-0009 | Stock-jump control, then Tier I alone (still the stock height, no jump event), then Lightweight II: real Space jump apex vs the 117u target (3x, #387) and a frozen zombie's head (vertical only, whole flight inside the trace). The engine cuts upward speed to about 300 u/s, so corrections (`fixes`) are normal and the bar is an apex of at least 115u. The height checks (`apex_reaches_target`, `apex_clears_zombie_head`, `jump_findings_empty`) are hard. |
| `assassin_class_altar` | ADR-0009 | Class Altar menu frame, real click on the Assassin button (7,000, `item=assassin`), `class=assassin` in `probe perks`, and a real jump that stays at stock height with no `LIGHTWEIGHT_JUMP` event. |
| `assassin_backstab` | ADR-0009 | Three frozen 1000 HP zombies: 50u ahead, 50u behind, 60u to the side. Control (no Class): a real V melee press hurts only the one ahead. As Assassin: the one ahead loses exactly the control amount (no double hit), the one behind loses the same, the side one is untouched, one `ASSASSIN_BACKSTAB` event with `hits=1`. |
| `assassin_backstab_{bowie,war_club,brawler_knife,brawler_bowie,brawler_war_club}`, `assassin_backstab_brawler_taps` | ADR-0009, ADR-0011 | The same Backstab check per melee: the Bowie from Der Riese's stock wall buy by real F, the War Club from its wall buy, and Brawler II by real click (knife 375, Bowie 2,500, War Club 1,500 with the heavy smash). |
| `wallbuy_buy_{prototype,asylum,sumpf,factory}` | ADR-0011 | Every wall buy spawns against a wall (`WALLBUY_SPAWN wall=1`), is photographed, shows its name and price, sells by real held F at the exact price, fills the Melee Slot without using a primary slot, and refuses a second sale. The Blade Boomerang is thrown by a real V into the room and caught. Der Riese's PaP Cluster wall refuses the sale until Pack-a-Punch is linked. |
| `station_kar98k_spent_use` (nightly) | `#371` | Nacht: inside the Specialty Perk Station's prompt, nearest the spawn Kar98k first, one real F held for 1.5 s at each stop until a hold buys the Kar98k. That hold must charge 200 with no `STATION_OPEN` (the stock trigger sells from outside its brush, from (-154, 282) facing 185). After release, a new held F in front of the Station opens it. A press spent on any stock Use trigger opens no Station menu for 0.5 s or until Use is released (offline: `tests/test_bz_stations.py`). |
| `brawler_melee_damage` | ADR-0011 | Real V knife hits on a frozen 10,000 HP zombie: 150 without the perk, 225 with Brawler, 375 with Brawler II (both bought by real click, icons checked); zombies behind and beside untouched. |
| `broker_kill_points` | #265 | Real V knife kill of a frozen 1-health zombie on Der Riese: the Broker kill (Class bought by real click) pays exactly 1.5x the no-Class control. The 1.25x ally aura needs a second player and is covered offline. |
| `squad_station_menu` | ADR-0011 | The built Squad Station menu has only the Companion buttons and Close; real F opens it and a real click hires a Companion for 5,000. |
| `melee_gauntlet_carryover` (nightly) | ADR-0011 | Nacht to Verruckt: Brawler II and the Melee Slot Boomerang cross the Stage Transition (`GAUNTLET_BZ_RESTORED melee_slot=boomerang brawler=2`), Verruckt's four wall buys spawn fresh, the Boomerang still throws and returns, and a War Club bought from a rebuilt wall replaces it. |
| `assassin_legacy_daredevil_save` | ADR-0009 | Boots as Stage 1 of a Gauntlet Run with `gauntlet_bz_perm` saying `daredevil`; `GAUNTLET_BZ_RESTORED` reports `class=assassin` and `probe perks` says the host is an Assassin. |
| `lucky_drop_rate` | `#306` | Buy Apex Lucky (10,000) at the Perk Station by real click, verify the icon, then observe a bonus drop within 40 scripted kills through the live patched `powerup_drop()`. |
| `lucky_station_{prototype,asylum,sumpf}` | `#306` | Apex Lucky bought by real click on the other three maps, with the icon slot. |
| `companion_tiers_{prototype,asylum,sumpf,factory}` | `#115`, `#396`, `#397` | All four Companion weapon tiers bought by real click: `COMPANION_FIRE` names the weapon called, `COMPANION_HIT` reports health a zombie really lost (bullet, plus the Wonder impact), the target's health drops, the owner's score does not move while the Companion fights (#397), each tier's measured miss rate (`COMPANION_FIRE miss=1`) is within 3.5 standard deviations of its tier's (20/25/30/20%) and every miss deals 0, a player inside the impact is unhurt, the fire profile's damage rate on aimed shots is within 10% of the v0.9.6 rate and ranks Rifle < SMG < LMG, and Wonder deals over 1.5x the LMG. |
| `companion_points_factory` (nightly) | `#396`, `#397` | Der Riese: an LMG Companion, hired and upgraded by real click, kills a named zombie and then a forced Charger held on the firing lane while the host's score stays at a set value (no hit, kill or bounty points). The Charger's death logs `killer_kind=companion;points=0`, its reward `points=0` with a real Power-up drop. The LMG's measured miss rate is within 3.5 standard deviations of 30% and every miss deals 0; a 12-frame burst of the fight is captured. |
| `companion_visuals_{prototype,asylum,sumpf,factory}` (nightly) | `#117` | Enhanced Mode boots with `BZ_INIT companions=1`. Three Companions hired by real click (5,000 each, a fourth is refused) with the map's own bodies (Ultimis or Marines). Frames: Squad Station panel empty and full, the squad with its SQUAD line, each Companion up close (must be in view), and the squad after a warp. Records `trace spine` for the deferred rig model. The frames need a human: the checks do not judge how a body looks. |
| `stock_weapon_gauntlet_carryover` (nightly) | Weapon Carryover | Shi No Numa -> Nacht -> Der Riese -> Verruckt with Mule Kick, a Wunderwaffe, an M1 Garand with launcher and a PPSh Pack-a-Punched by real click. After each real Stage Transition the ledger is unchanged, all three guns are that map's own copies (Ray Gun and Thompson stand-ins on Nacht, `*_upgraded` on Der Riese), the issued pistol is gone and a carried gun is in hand. The Ray Gun stand-in is Pack-a-Punched on Nacht and the Wunderwaffe arrives upgraded. |
| `stock_weapon_gauntlet_arrival` (nightly) | Weapon Carryover | Nacht with Mule Kick and two carried guns, so the issued pistol is kept: the ledger is unchanged and a carried gun is in hand (the Wunderwaffe itself since the Mystery Box union, ADR-0012). |
| `pap_perks_gauntlet_carryover` (nightly) | Weapon Carryover, ADR-0004, `#294` | Verruckt -> Der Riese -> Nacht with every Standard Perk at Tier 1 and Tier 2 and all five Apex Perks (seeded), a Double PaP Acid Sprayer and a PaP Cryo Cannon (seeded), and a Ray Gun Pack-a-Punched and Double Pack-a-Punched by real click. On each arrival: the saved and restored ledgers are `rg:2,ac:2,cr:1` and the full perk set, the guns are that map's copies (native `ray_gun_upgraded` on Der Riese), every perk is owned again with Juggernog II health, and each carried gun's reserve (with its overflow past the engine cap) equals the Double PaP x Double Ammo reserve. The full kit used to overflow the client's reliable command queue on arrival (`#294`). |
| `equipment_gauntlet_carryover` (nightly) | Weapon Carryover | Der Riese -> Nacht -> Shi No Numa -> Verruckt with a seeded ledger of frags, Monkey Bombs and Bouncing Betties. Each map gives what it has (Monkey Bombs on every map since `#398`) and parks the rest (Nacht's Betties) with its count unchanged. |
| `equipment_gauntlet_monkey_count` (nightly) | Weapon Carryover, `#388`, `#398` | Der Riese -> Nacht -> Der Riese. Monkey Bombs given as the Mystery Box gives them must read 3; one real throw, and the Stage Clear save records `mk:2`. On Nacht the player holds 2 and `probe hud` `status` shows no Monkey Bomb line. Back on Der Riese the player holds 2. |
| `equipment_gauntlet_monkey_overlap` (nightly) | Weapon Carryover | Throw both carried Monkey Bombs on Nacht with the tactical key. Both must land before the first song ends. Check for zero bombs left, two separate `MONKEY_LURE` events and no script errors. |
| `equipment_gauntlet_monkey_lure_prototype`, `_asylum`, `_sumpf` (nightly) | Weapon Carryover, `#398` | Carried Monkey Bombs (`mk:3`) on the port maps, with the round's own zombies in play after a short Prep: one real throw lands (`MONKEY_LANDED`), a zombie is within 300 u of it during the song, and `MONKEY_LURE` reports `attracted` >= 1. No script error. |
| `equipment_gauntlet_monkey`, `equipment_gauntlet_cluster`, `equipment_gauntlet_molotov` (nightly) | Weapon Carryover | A carried Monkey Bomb and Cluster Grenade (Der Riese) and Molotov (Nacht) is thrown with the real key (the harness binds F3 to `+smoke`) and must hurt the frozen zombie beside it. |
| `equipment_gauntlet_grenadier_{factory,prototype}` (nightly) | Weapon Carryover | With Grenadier, each carried grenade type arrives at its doubled cap. |
| `equipment_gauntlet_mine_{asylum,sumpf,factory}` (nightly) | Weapon Carryover | A carried Betty is planted with a real held attack key and must hurt the frozen zombie put on it. |
| `companion_gauntlet_carryover` (nightly) | Gauntlet Companions | One Run over all four Stock Maps with every `bz_*` gate unset. On Nacht three Companions are hired and upgraded by real click to Wonder, Rifle and SMG (exact bill). After each of three real Stage Transitions: `COMPANION_CARRYOVER` restores the same tiers, nobody is bought again, and the squad of three stands within 250u of its owner with that map's weapons, bodies and 400 health. Then a Team Wipe on Der Riese removes all three and empties `gauntlet_bz_companions`. About 9 minutes. |
| `grenadier_capacity` | `#133` | Apex buy by real click (10,000, icon), 8 frags (clip 4 + reserve 4), five real throws that empty the reserve first and leave 3 in the clip, then a real round end and the +4 refill (3 to 7). |
| `grenadier_blast_ring` | `#133` | A frozen zombie at 380u survives a real frag before the buy and takes ring damage from one after it, with `GRENADIER_BLAST`. |
| `world_state_door_power` | `#128` foundation | Real held F opens a door (exact debit, walk-through), clears both debris piles, flips power (zero debit, electric doors open); a control door stays closed and blocks a real walk. Records the per-map keys a `#128` revisit must restore. |
| `world_state_revisit_prototype` / `_asylum` / `_sumpf` / `_factory` (nightly) | `#128` | Boots the map as Cycle 1 Stage 4 of a Run in progress with `gauntlet_test_next_cycle_order` starting Cycle 2 on the same map (two loads, not a whole Cycle). Opens doors, debris and power by real held F, clears the Stage, then on the revisit: `WORLD_STATE_REPLAY` before `PREP_PHASE_START`, exactly the same blockers open, the control still closed, power restored, score equal to `POINTS_SAVED`, no zombie yet. Debris, double-door and Verrückt switch stands are searched around the trigger and need a first rig run. |
| `world_state_wipe_clears` (nightly) | `#128` | Seeds `gauntlet_world_state`, checks the replay on a Cycle 2 Der Riese, then a forced Team Wipe leaves the ledger empty. |
| `roguelite_machines_prototype` / `_asylum` / `_sumpf` / `_factory` (nightly) | Gauntlet Roguelite | Boots the map as its Cycle 1 Stage with `gauntlet_roguelite 1`. No `STATION_SPAWN|station=perks`, the other Stations spawn; `ROGUELITE_PERKS` names 3 distinct perks (at most one Apex Perk) that match the 3 `ROGUELITE_MACHINE` spawns, each on a known spot, in its own zone, backed onto a wall. Photographs each machine, then real F at a Standard Perk's machine buys Tier 1 (2,500) and Perk Tier 2 (5,000) with exact debits and `probe perks`. On Verrückt, Shi No Numa and Der Riese each buy plays the perk-bottle drink (#394): the mapped bottle is in hand mid-drink (frame `tier1_drink` / `tier2_drink`), the tier is not owned until `PERK_DRINK|result=applied`, and the held gun comes back. On Nacht there is no `PERK_DRINK` and no bottle. |
| `perk_drink_asylum` / `_sumpf` / `_factory` (nightly) | `#394` | Enhanced Mode. Holding a Ray Gun, real F opens the Specialty Perk Station and a real click buys Stamin-Up: `STATION_CLOSE|reason=drink`, the Double Tap bottle in hand mid-drink (frame `staminup_station_drink`), `PERK_DRINK|bottle=zombie_perk_bottle_doubletap;result=applied`, then Stamin-Up owned, the exact debit, the Ray Gun back in hand and every gun kept. The same scenario starts with `_stock_tier2`. It turns on power, buys stock Juggernog and checks that the Tier 2 drink ends before Juggernog II is owned and the gun comes back. |
| `roguelite_spot_survey_prototype` / `_asylum` / `_sumpf` / `_factory` (nightly) | Gauntlet Roguelite | `gauntlet_test_roguelite_spots all` spawns a machine on every candidate spot; every spot must find a floor and a wall, and each is photographed for placement review. |
| `roguelite_stage_transition` (nightly) | Gauntlet Roguelite | Nacht to Verrückt, one round per Stage. A perk's Tier 1 and Tier 2 bought at a Nacht machine arrive on Verrückt; Verrückt has no Perk Station and rolls 3 new perks, none from Nacht's roll, with `previous=` naming Nacht's. |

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
- Traces: `weapon_swap_metrics` (swaps, recovery ms) and `jump_clearance` (apex feet height above a 72u zombie head). `diagnose_jump` grades the `LIGHTWEIGHT_JUMP` event each boosted jump emits on landing (`apex`, `target`, `rise0`/`vz0` when the boost was applied, `boost`, `vz1` one tick later, `fixes`, `air_tick`, `gravity`) and names the `#121` hypothesis it supports. A `vz1` read one tick late (one more 40 u/s of gravity) is not `setvelocity_lost_at_once` when the apex reached the target (`#195`); with a low apex it still is.
- Shared scenario helpers and the template for `#126` / `#132` / `#133` live in `tests/scenarios/_common.py` (`buy_from_station`, `hud_region_check`, `burst_metrics`, ...).

### Pack Leader (`#267`, Base Zombies ADR-0013)

`tests/test_bz_variants.py` covers the Zombie Variant rules offline (health formula, round-10, map and Classic gates, aliasing, regular-damage hits, round hold, anti-stall, kill points). On the rig, both `nightly`, Enhanced Mode on Der Riese:

- `pack_leader_factory`: `dog_round 10`, round 1 cleared with real knife kills, then in Hellhound Round 10: one `BZ_EVENT|VARIANT|...;event=spawn;health=8360`, a run cycle until it is past a window, the round still open 15 s after the last knifed hound, a landed `event=hit` at regular zombie damage (`damage` equals `base`) with its 2D reach (`dist`) under `ai_meleeRange 100` (host on `invuln 2`), `event=unstuck` within 25 s while pinned, a grabbed Nuke and Insta-Kill (plus a real body shot) leaving it alive, then a real shot kill (`event=death;points=500;last=1`), the stock Max Ammo and its Bonus Points (`event=reward;dropped=1`) at its death spot, and round 11.
- Run `--scenario portal_spawn_factory` explicitly to buy and throw a Portal Grenade beside the solo spawn. A player still inside the portal after the warp lock expires must have warped once. Leaving and entering again must cause a second warp.
- `bonus_points_factory` and `bonus_points_sumpf` check the pickup against both the spendable balance and the earned score used for match stats. The test HUD probe reports `earned` only when stock initializes it.
- `pack_leader_kit_factory` (`#270`): `dog_round 10`, the Assassin bought at the Class Altar, round 1 and the hounds cleared, the Pack Leader let in to hunt. Then: one real Cryo shot leaves it at half its `rate` with `cryo=1`, still moving and with `ignoreall` untouched; a real Portal Grenade throw opens the portal on it and warps only the host (`SPECIAL_PORTAL_TELEPORT`); a real War Club swing damages it and knocks back only a fresh regular zombie beside it (`SPECIAL_WAR_CLUB_SMASH;knockbacks=1`); a real run (held W) slips through a pinned regular zombie (`probe players` `ghost=1`) but never through the Pack Leader (`ghost=0`); then a real shot kill.
- `pack_leader_round6_factory`: `dog_round 6`; hounds spawn, `event=skip;reason=round`, and no Pack Leader.
- `pack_leader_readable_factory` (`#269`): Hellhound Round 10 as above. Asserts `event=fx;eye=1;trail=1;lightning=1` and `event=hud;state=show` (probe `hud=1;bar_w=120`). Set just over half health, the bar reads 60 of 120, and a real body shot shrinks it. Then, with hounds still to come and `fill_powerup_cap`, a real shot kill logs `event=hud;state=clear;reason=death`, `event=reward;dropped=1;moved=0` at the death spot, and `POWERUP_DROP;forced=1` at the cap. Stepping in pays 500. Frames: `pack_leader_spawn_lightning`, `pack_leader_fx_hud`, `pack_leader_hud_half`, `pack_leader_hud_damaged` and `pack_leader_bonus_points`.

Shi No Numa, Zombie Gauntlet and Gauntlet Roguelite (`#268`). Offline, `tests/test_bz_variants.py` covers the map gate (Shi No Numa in; Nacht and Verruckt never, Classic never), the Stage-end removal and the Shi No Numa anti-stall spots. `tests/test_bz_variants_sumpf.py` covers the build-time Shi No Numa backports of Der Riese's `boss_zombie` branches and `level.next_dog_round`, against the retail scripts when the game is installed. On the rig, all `nightly`:

- `hellhound_round_sumpf` (Enhanced, Shi No Numa): `dog_round 10`, round 1 knifed, then live stock hounds and one Pack Leader (`health=8360`, `boss_zombie`), which runs in from an open zone and past a window. Pinned, it gets `event=unstuck` within 25 game seconds and runs on from the new spot. The round stays open 15 s after the last shot hound. A grabbed Nuke and Insta-Kill (plus a real body shot) leave it alive. A real shot kill gives `points=500;last=1`, the stock Max Ammo and its Bonus Points (`event=reward;dropped=1`), then round 11. The kill spot (10500, 480), down the hound lane, is inside Shi No Numa's stock `playable_area`, where `powerup_drop()` keeps a drop.
- Run `--scenario pack_leader_window_sumpf` explicitly to kill the Pack Leader last outside the starting hut. The reward must move inside. The test checks a 500-point Bonus Points pickup, a Colt reserve restored to 80 and the start of round 11. Both rewards can land directly on the shooter.
- `pack_leader_readable_sumpf`: `pack_leader_readable_factory`'s checks (shared in `_pack_leader_readable.py`) in Shi No Numa's starting hut.
- `pack_leader_gauntlet_factory` (Gauntlet, Der Riese, start round 16) and `pack_leader_roguelite_sumpf` (Roguelite, Shi No Numa, start round 9): the target round is one above the start, so `compute_next_dog_round` puts the Hellhound Round on it (`HIGH_ROUND_APPLIED next_dog_round`). One Pack Leader spawns there with live hounds (`health=16240` and `8360`). The Stage clears on that round with no `event=removed` (a Stage Clear, team wipe or `end_game` would remove a live one with its HUD and FX), and after the Stage Transition, Nacht has no Pack Leader and no `id=pack_leader` event through its first round (its Stage starts past round 12, so Elites may be promoted there, `#361`).

Elites (`#360`, `#361`, ADR-0015). Offline, `tests/test_bz_variants_elites.py` covers the count table (rounds 1–40, 1–4 players), all four maps, Zombie Gauntlet and Roguelite keyed on the round number, Hellhound Round skips, the director's thresholds and HUD slots (lane y 132/146/160/174, +18 in the Gauntlet), co-op health, Stage Clear removal, Nacht der Untoten's three run cycles and the start-spot anti-stall on Nacht and Verruckt. On the rig, all `nightly` (shared steps in `_elite.py`, `_elite_director.py` and `_elite_director_rounds.py`):

- `elite_brute_factory` (tracer): one Brute in round 12 on Der Riese, its armour, run cycle, 1.5x hit, round hold, anti-stall, bounty and in-cap drop.
- The director checks pin the scheduled kind with `pin_elite brute`.
- `elite_director_prototype` (Enhanced, Nacht) and `elite_director_asylum` (Gauntlet, Verruckt, booted as Stage 2 from round 11): no `event=plan` in round 11; in round 12 `event=plan;count=1` (threshold half the round's total) and one `event=promote;health=5052` from the round's own zombies, its pulse `loaded=1` on a map with no Hellhound FX, its `BRUTE` line at lane y 132 (150 in the Gauntlet), a run cycle the map defines and no sprint; its knife kill pays 200; `set_round 17`, then round 18 plans two (`health=8932`) on two lines.
- `elite_gauntlet_stage3_factory` (Roguelite, Der Riese, Cycle 1 Stage 3 from round 13): round 13 plans and promotes one Brute (`health=5556`, `mode=gauntlet`), its line at lane y 150.
- `elite_hellhound_sumpf` (Enhanced, Shi No Numa): `dog_round 12`; the Hellhound Round has its Pack Leader, `id=elite;event=skip;reason=dog_round`, no plan or promotion, and no Elite line for 20 game seconds.
- `elite_captures_prototype`, `elite_captures_asylum`, `elite_captures_sumpf` and `elite_captures_factory` (Enhanced, `#364`, shared steps in `_elite_captures.py`): labelled frames of every Elite kind on every map for the release. Round 12's scheduled Elite (`pin_elite brute`) is the Brute; the Charger and the Volatile follow through `pin_elite <kind>` and `force_elite <kind>`, one Elite up at a time. Each is let in past its window, held 160 units ahead of the host (120 in Shi No Numa's hut lane) facing it, and captured as `<map>_<kind>.png` (for example `factory_brute.png`), plus a short `<map>_<kind>_pulse` burst. Per kind: the promote event's `kind` and `forced` (0 for the Brute, 1 for the others), the `event=hud;state=show` line's text (`BRUTE`, `CHARGER`, `VOLATILE`) at lane y 132, and the variant probe's `id=elite_<kind>` and `elite_hud=0:<CALLOUT>`. The Brute and the Charger are knifed before the next kind; the Volatile is captured last and left alive. Shi No Numa skips the non-blank wait (`render_timeout_s=0`), keeps the AI free and waits up to 5 minutes for a lit view before pinning it; every capture requires a lit view.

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

1. Solo **ENHANCED MODE**, then each **ENHANCED:** map entry: the Squad Station shows the hire panel and a hire works. Quit to the menu each time.
2. Solo **ZOMBIE GAUNTLET**, then a Classic map from Mission Select: the hire panel in Gauntlet, no Stations at all in Classic.
3. Co-op Host Setup: GAME MODE Enhanced, Gauntlet, Classic, Enhanced, then OK and start: hire works for the host and for a guest who last played another mode. Repeat with Gauntlet as the final choice (hire works) and Classic (no Stations).
4. Look at the `companion_visuals_*` frames: no missing-model boxes, no floating or sunk bodies, weapon in the right hand, SQUAD line readable and clear of other text. Copy the recorded `j_spine4` values to ADR-0007 for the deferred rig model.

### Living World III visual checks

Run targeted tests with `python3 scripts/verify_e2e.py --scenario living_stations press_cycle companion_reactions power_surge_asylum 'room_tone_*'`. All run against the test profile.

Run `roguelite_machines_*` for the three random Perk Machines and `roguelite_spot_survey_*` for every candidate spot. Both check that the wall fitting remains without the Perk Station or its moving parts. The surveys repeat the room camera and motion checks with all candidate spots occupied. Both start checking the picture during Prep, before enemies can fill the view on Shi No Numa. They freeze the AI only after the fade clears and the round starts.

In the machine runs, `trace vend` reads each carrier’s facing direction and distance from its home position every 50 ms. Each spot reports the starting and ending distance between unit facing vectors in hundredths (200 facing away, 0 facing forward), ticks partway through a turn, peak travel in tenths of a unit, ticks more than one unit from home and final travel. On Verrückt and Der Riese a refused purchase leaves all three plates facing out. The real power switch must turn all three carriers through intermediate angles. Buying either tier advances just the selected machine by one tray and returns the carrier to rest.

The trace reads the server position. To check the client’s view, record a close view of the labels at 60 fps. Watch the quarter second after the clink frame by frame. The labels should settle by a few pixels and stay there. A label sweeping back up the window or a frame with no bottles means the reset is visible. Repeat with a second purchase and check a refused purchase for movement or a clink.

- `living_stations` opens real menus on Nacht, checks the declined transaction and measures the moving parts and the Use prompt fading and returning on all three counters. Check that the stream appears only while the tap is open, the ring stays on the ruler and the middle drawer returns flush. When the Perk Station settles, both dust clouds must resume their original motion. `dust_roll_error_degrees` compares each cloud’s angle with its position along the drift, allowing less than two degrees of error.
- `press_cycle` holds the menu open through payment before checking the jaws and sight band. The two angles in each `roller_degrees` sample should cancel within two degrees after wrapping. Both rollers must stop at their starting angles. Check the lower wheel against the top roller throughout the stroke. Three turns of the white index should oppose two turns of the roller, with both settling at home.
- On the other three maps, `perk_drink_*` records `bottle_stroke.mp4`. Check that only the pilot responds while the bottle is up. The covers and brass slide must move after the drink and settle with the prompt back at full opacity.
- `room_tone_*` measures the mounting position, records a complete cue and samples the pilot lights and dust. The mover traces check two fast fan turns on Nacht, a sustained dim interval on Verrückt, three separate falls on Shi No Numa and the pressure drop and cap lift on Der Riese. Both the hand and cap must return to rest. Also check that the Nacht flap closes during the run down, the switch contact and red windows on Verrückt match the current power state, each splash follows a fall, and the Der Riese band returns to its lower stop.
- The four room scenarios decode `fixture.mp4` with FFmpeg. After scaling to 432 pixels high they check a 160-pixel square at the centre of the view. `fixture_pixels` counts pixels that change by more than 55 brightness levels inside each part. The surrounding wall must stay still. The lamp must brighten again. For the rain collector, `fall_px` and `rise_px` measure the largest downward and upward travel of the bead within one fall. A clear frame separates falls. The bead must fall at least five pixels and never rise five pixels. A slow capture can miss a short jump. Review the return to the spout at 60 fps after changing the mover. If you move a camera, check the windows in `tests/scenarios/_room_motion.py` against the new frames. Inspect the wide shot and close-up for floating brackets, blocked signage or clipping. Listen to the timing as well. A successful sound alias check only confirms that the engine accepted the stream.
- `power_surge_asylum` uses the real switch in the Gauntlet generator room. The build schedules the five wire runs on a child thread. The first starts 150 ms after the signal and the others start 750 ms apart. The switch and the other power listeners must respond immediately. Compare the separate counts before the switch and during the next eight seconds in `power_surge`. Inspect the clip as well. A warning gives no information about which effect was lost. Confirm the white windows on the lamp. Use the client's local console log for each peer.
- `companion_reactions` hires three soldiers. It sets initial headings, walks the owner with real movement keys, then gives a real Use order. Check the recorded angle traces, stationary feet, staggered nods and return to rest. A step of less than 48 units should leave the watch animation undisturbed. Only the pack close-ups use staged poses. Also run `companion_footwork` and `companion_pack_gates_*` for movement, distance, fog and collision coverage. On Nacht and Der Riese, `plate_poses` retains the frames taken while the pack moves back to the centre of the view. Check the final image against the matching empty view. A five-second timeout means the pose never came into view.
- For #282, run `acid_puddle_fx_budget_*` and `client_visual_calibration` for the solo baseline. Check the round 12 request counts, `puddle_glow.mp4` and both lit stills against the floor before and after the effect. The same patch must brighten and then clear again. On Der Riese it must stay green in both lit frames. With a configured peer, run `coop_client_visuals` for the two views, `coop_puddle_round` for a complete wave and `coop_puddle_overlap` for simultaneous streams. Run the [FX report](fx-pressure.md) on the host and guest logs from the same session. Retain the map and round, both sets of frames and counts per client. A clean solo log cannot clear a co-op issue.

### Held Use and Solo recovery

`station_hold_factory` visits each Der Riese Station twice. Each press stays down for
1.25 seconds after the panel opens. On the first visit Escape dismisses the panel while
Use is still down. The recording must show one open and one close per press, with no
purchase or change in points.

`perk_recovery_factory` buys Titan, Quick Revive II, Juggernog II and Second Chance.
Three lethal hits from natural zombies must spend Second Chance and then both Solo
charges. Check for 440 health after each hit, unchanged icons and points, and a
successful fourth perk purchase after the last save. The first approach can take
up to two game minutes on a slow renderer. The harness stops waiting for a hit
after five wall-clock minutes even if the game clock stalls.

After each hit the test moves clear without overriding the perk timer. It checks
the status at 0.5 seconds and again half a second after the two-second protection
ends. In the six saved frames, look at the top right. The `visible_expiry` step
checks that the remaining cyan text moves right into the space `INVULN` occupied.
A blank or unchanged HUD fails. The text probe separately checks the charge count.
The guest revive path needs `coop_down_revive_rebuy`. Bleeding out and spectating needs `coop_guest_bleedout_rebuy`.

### Player Bot Station calibration

Run `python3 scripts/verify_e2e.py --scenario station_readback_prototype` with a
1280×720 client and English Tesseract data. This explicit diagnostic arranges the
approaches and takes three frames per Station on Nacht. Look for the prompt, open
panel, and restored prompt after Escape. Each reading in the step measurements
includes the hash of its source frame.

The OCR worker checks both the tall and short menu layouts. Either a header or a
Close button blocks purchases. Identifying the panel requires one unambiguous
header and a Close button in the same frame. Squad Station retains the internal
id `bz_station_arsenal`. The Use event is checked separately. This diagnostic
gives no credit for reaching the HELP door or earning points in the Player Bot run.

Run `python3 scripts/verify_e2e.py --scenario station_receipt_prototype` to
exercise a purchase at the same resolution on Xlib. The harness arranges
position, facing and two balances. Client pixels drive the interactions. The
test checks the prompt, the exact score in the header, the Lightweight price
and the cursor on the row. It rechecks the panel and focus within half a second
of input. A delayed receipt can trigger another read only.

The first click must show a one-point shortfall with 2,499 in the Station and
2,500 on the HUD. The second must spend 2,500 out of 5,800. On the third visit
the row must say **Owned** with 3,300 left. The final step grades the log for
three opens, three closes and exactly those two attempts. The test requires
English Tesseract data and a fresh solo game.

The nightly `station_balance_prototype` scenario arms a Bonus Points drop
before opening the menu. The ordinary pickup must update the open offer from
2,499 to 2,999, including its button state. The test then buys Lightweight
once, closes the menu and checks for 499 points. This test uses the client
labels and purchase events, with screenshots for review.

The between-wave repair trip checks the full **Rebuild Barrier** instruction and
HUD score together on a single stopped frame. Both must be legible within half a
second of capture. Navigation and arrival use separate readings so a prompt seen
during the walk cannot trigger a hold. A score increase from a frame captured
before the hold gives no credit, even if OCR finishes late. The displayed delta
can differ from the underlying award because the stock HUD rounds up to tens.
The prompt and score strips in `tests/fixtures/playerbot_panel/nacht_repair_hud.png`
come from one 1280×720 Nacht repair. Outside the two strips the image is blank.

### Host-vs-client visuals (`#123`, `#131`)

Two pure oracles in `scripts/waw_harness/oracles.py`, with synthetic red/green fixtures in `tests/test_waw_oracles.py`:

- **`hellhound_gait_check`**: 3+ frames at least 200 ms apart from one static camera plus a background frame. It segments the dog, rigidly registers neighbouring silhouettes (translation plus one scale), and measures what is left. A bind-pose dog sliding or growing on screen fails; an idle dog is never graded as running.
- **`elemental_fx_check`**: the colour of the light a shot adds over the pre-shot frame. Acid is green dominant, Cryo white-blue. Both views must classify as the expected element and agree within `FX_SHARE_TOLERANCE`. Grade the peak frame of a burst (`fx_peak`): Acid decays through yellow to orange embers.

`client_visual_calibration` (nightly, no peer) proves both oracles against real engine frames on the host: a running dog is green and the same dog xmodel gliding without animation is red, from both camera spots; Acid and Cryo classify correctly and swapped or missing views fail. Measured on that lane: running dog 0.13-0.17, bind-pose glide 0.04-0.05, threshold 0.095. The threshold belongs to the lane: cluttered or same-coloured backgrounds raise the bind-pose score, so recalibrate with this scenario before moving the cameras.

`coop_client_visuals` (nightly, needs a peer) runs them on host and client frames of the same match, swaps Acid/Cryo shooter and observer, and pairs both `developer 1` logs. When the Shi No Numa setup is configured, review the paired `sumpf_gait_review` and `sumpf_review_{acid,cryo}_{host,guest}_shoots` frames manually. Check both shooting directions for matching green Acid and white-blue Cryo. The dark spawn hut has no calibrated gait or colour verdict. Inspect the `sumpf` skip reason if this evidence is absent. Without a peer it reports `BLOCKED`.

`waw_harness/client_log.py` scrapes missing xanim / FX / material / model / script / weapon lines. Stock WaW prints hundreds of benign ones, so only what the **client** misses and the host loaded is graded; zone, menu, and raw-file differences are listed without failing.

### Melee Slot recovery (`#386`)

`coop_melee_slot_revive` checks both players after a teammate revive on Enhanced Der Riese. Each bleed-out case starts a fresh Gauntlet on Nacht and clears two rounds to reach Der Riese's Prep Phase. The opening Stage skips prep even with a test override. Check `down_states` for the released melee lock and `out_at_down=1` for the Blade Boomerang. A claw that misses the flight window fails the case. The test waits for spectator state and a return to play before checking the slot and real melee input after respawn.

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
| 1 | `offline-tests` | `python3 -m unittest discover -s tests -v` | Pure-logic Gauntlet Rules math (shuffled Cycle Orders with no-repeat boundaries, continuous `[5, 8]` Stage Spans, Points Floor, Prep Phase, stock zombie HP/speed/spawn decay), host dvar persistence round-trips, `build_mod.py` hook injection & no-`foreach` lint, and log analyzer contracts. | Issue #1 Seam 1; Issue #9 AC #1; #100; #105 |
| 2 | `build-deploy` | `python3 scripts/build_mod.py --profile test` (`--profile all --deploy` with `--deploy-steam`) | Extracts era-specific stock map + `_zombiemode.gsc` scripts, injects `gauntlet_enabled`-gated hooks, audits the staged tree (zero FX, asset closure), compiles `dist/test/waw_gauntlet/mod.ff` (linked as `dist/waw_gauntlet/`) via `linker_pc.exe`, packages `waw_gauntlet.iwd`, writes `dist/test/manifest.json`, and (only with `--deploy-steam`) also builds the release profile and deploys it to Steam AppData. | Issue #9 AC #1; #138 |
| 3 | `classic-gauntlet-smoke` | `python3 scripts/smoke_verify.py --skip-build --modes 0 1` | Boots all 4 stock maps in **Classic Mode** (`gauntlet_enabled 0`) and **Zombie Gauntlet** (`gauntlet_enabled 1`), asserting `mod.ff` loads with zero 400-FX or script errors and emits `GAUNTLET_EVENT\|MOD_LOADED` (and `GAUNTLET_READY` when enabled). | Issue #9 AC #5 (Classic Mode non-regression) |
| 4 | `solo-cycle1` | `python3 scripts/verify_cycle1.py --skip-build` | Continuous Solo Run across a deterministic test route with Stage 5 beginning Cycle 2 verifying continuous round escalation (`R1 -> R2 -> R3 -> R4 -> R5`), `STAGE_INIT`, `STAGE_CLEAR`, Solo `ChangeLevel` `STAGE_TRANSITION`, and Points Floor carryover. | Issue #105 (GPO-T3) |
| 5 | `solo-cycle2` | `python3 scripts/verify_cycle2.py --skip-build` | Cycle 1→2 (`R9 -> R10`) and Cycle 2→3 (`R14 -> R15`) wraps, high-round zombie health (`950` at R9, `1045` at R10, `1527` at R14, `1679` at R15) and sprint speed without double-scaling, Hellhound round rescheduling on Der Riese, **Points Floor** top-up vs surplus preservation (`8500 > 5000`), and **Prep Phase** spawn hold ordering. | Issue #105 (GPO-T3) |
| 6 | `coop-transition` | `python3 scripts/verify_coop.py --skip-build` | Co-op lobby-assisted **Stage Transition** (`SetUINextLevel` + `exitLevel` + persisted host dvars including dynamic shuffled next map) and squad roster recovery rules (spectators, late joiners, reconnectors). | Issue #105 (GPO-T3) |
| 7 | `team-wipe` | `python3 scripts/verify_wipe.py --skip-build` | Team wipe detection, **Run Summary** telemetry/overlay emission, and complete Run dvar reset (including `gauntlet_current_map`, `gauntlet_announced_map`, `gauntlet_start_round`, `gauntlet_target_round`) so the next Run begins cleanly at Cycle 1, Stage 1, Round 1. | Issue #9 AC #4; #105 |
| 8 | `hud-menus` | `python3 scripts/verify_hud_menus.py --skip-build` | Persistent Gauntlet corner HUD overlay (`GAUNTLET - C<cycle> S<stage>/4`, hidden Target Round per Gauntlet ADR-0001) and 3-mode Solo / Co-op menu contracts (Classic Mode, Enhanced Mode, unified Zombie Gauntlet per ADR-0006). | Issues #100, #105 |
| 9 | `perk-carryover` | `python3 scripts/verify_perks.py --skip-build` | Cross-map Perk Carryover (Der Riese R9 → Cycle 2 Nacht der Untoten R10 with Juggernog `160` HP and stock perk HUD icons) plus Classic Mode isolation. | ADR-0004, ADR-0006 |
| 10 | `base-zombies-p1` | `python3 scripts/verify_base_zombies_p1.py --skip-build` | **API selftest** (GSC calls, no player input or menus) on Der Riese: actor damage hook and live extra damage, Titan 440 HP, Assassin headshots and slip-through contents, Broker, native Pack-a-Punch / Double PaP, PaP Bowie and Cluster, HUD creation and cleanup, plus Classic Mode (`bz_enabled 0`) isolation. Stations, perks, Medic, and the down reset moved out (see [API self-tests](#api-self-tests-not-ui-coverage)). | Issue #18 (P1-T7); #143 |
| 11 | `base-zombies-p2` | `python3 scripts/verify_base_zombies_p2.py --skip-build` | **API selftest** (GSC calls, no player input or menus), Der Riese Enhanced Mode Phase 2 (3 zero-FX cloned special primaries in the Mystery Box + Mule Kick II 4-slot, Wunderwaffe DG-2 Juggernog/Titan 440 HP fix & 3.5s stun, Enhanced Flamethrower melt + % burn DOT, Acid Sprayer slow + 1.25x brittle, Cryo Cannon freeze + 2.5x shatter, Multi-Crossbow 3 sticky bolts, Blade Boomerang flight/return, Portal Grenade spawn warp & zombie exclusion) plus Classic Mode (`bz_enabled 0`, `bz_elements_enabled 0`) isolation. | Issue #27 (P2-T5) |
| 12 | `base-zombies-p3` | `python3 scripts/verify_base_zombies_p3.py --skip-build` | **API selftest** (GSC calls, no player input or menus), Phase 3 Squad Companions on Der Riese (Ultimis Heroes) and Nacht der Untoten (US Marine bodies): Squad Station hire (5000 pts) and SMG tier upgrade (3000 pts, per-map weapon seen firing and a zombie seen losing health to it, `COMPANION_HIT`), squad HUD line, per-map stock character model with `SetContents(0)` + `NotSolid()`, `Players + Companions <= 4` cap, teleport catch-up warp, owner-credited `MagicBullet` hits and a Companion kill credited to its owner (stock's kill count) that pay the owner no points (`points=0`, `kills>=1`, #397), forced down (health pinned again first, retried up to 3 times when a natural round start lands inside its 1s wait) and round-start respawn with the SMG tier intact, and release cleanup (zero Companions and HUD elements), plus Classic Mode isolation. | Issues #113 (P3C-T1), #115 (P3C-T3), #116 (P3C-T4) |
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
| `down_reset_boundary` | `tests/test_bz_perks.py`, `solo_down_controls`, `coop_down_revive_rebuy`, `coop_guest_bleedout_rebuy` |

### Class Persistence (ADR-0010)

`class_persistence_solo_<class>` (Enhanced, Der Riese; `titan` is also in `pr`) and `class_persistence_gauntlet_<class>` (one Stage Transition, Der Riese to Der Riese) measure each Class before and after its event. The event is a Solo Quick Revive save from a real lethal claw, or a Stage Transition. Each run takes a no-Class knife swing at a 10,000-health target as the control, then `probe class` (applied Class, downed flag, Titan multiplier, threat bias, and every Class loop's heartbeat age). Titan: 2x damage while crouched, and a 60-damage zombie hit leaves the 200 max. Assassin: Backstab on a target behind. Field Medic: 1.5 s revive time (instant with Quick Revive), and a regen tick after four rounds fired with the attack key and a proven reload. Broker: 1.5x damage points. A teammate revive, a bleed-out and respawn, and a drop and rejoin need a second player. `tests/test_bz_class_persistence.py` covers them offline. Repairs show as `BZ_EVENT|CLASS_REASSERTED|...;reason=...`, and an Enhanced rejoin as `BZ_EVENT|CLASS_RESTORED|...;source=rejoin`.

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
- **Fix:** Check `mod/mod.csv` and the staged additions recorded in `dist/<profile>/manifest.json` (`audits.zero_fx`). `mod.ff` may carry **only the seven approved stock tesla FX** in `box_weapons.BOX_STOCK_FX` (#310). The `audits.mod_ff_fx` post-link gate compares both the FX names and asset table count; `audits.loaded_sound_budget` checks 1,600 loaded sounds per map. It does ship scripts, menus, the `bz_companion` animtree with stock player-body xanims, and stock HUD materials, plus (appended at staging) zero-FX cloned `bz_*` weapons, custom and Der Riese compat xmodels, and their materials. Custom `.iwi` images and stock DLC weapon files go in `waw_gauntlet.iwd`. Never add an unapproved `fx,` entry or link a weapon file with FX outside the verified stock set and tesla allowlist. For any proposed expansion, measure the stock pools and smoke all maps, especially Der Riese.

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
| `ssh_host` | SSH alias for the second machine on the game's LAN |
| `peer_command` | Remote command, e.g. `python3 /path/to/repo/scripts/run_coop_peer.py --prefix /path/to/licensed-playtest` |
| `mismatch_command` | Same adapter command pointing to the separate mismatched guest prefix |
| `host_port`, `guest_port` | Distinct WaW ports, e.g. `28960` and `28961` |
| `host_name`, `guest_name` | Distinct in-game profile names as the server logs them |
| `host_create` | Actions from the frontend through Cooperative → System Link → Create Game |
| `guest_join` | Actions from the frontend through Cooperative → System Link → Join Game and selection of the host's lobby |
| `setup` | Nested map of action lists, keyed by `gauntlet` or `enhanced`, then stock map ID. Include `gauntlet/nazi_zombie_prototype` and `enhanced/nazi_zombie_factory` and `enhanced/nazi_zombie_asylum`; `enhanced/nazi_zombie_sumpf` is optional (Shi No Numa half of `coop_client_visuals`). Each path selects the mode and map in Game Setup and returns to the lobby |
| `start` | Single `[x, y]` click on the host's Start Match button |
| `seed` | Optional integer to replay a shuffle. The run records the generated seed when omitted |
| `perk_origin` | Optional `{"host": [x, y], "guest": [x, y]}` for the first perk icon's upper-left corner, measured relative to the framebuffer in 480-high virtual units |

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
--skip-build --scenario 'coop_*'` reports all three scenarios as blocked. For configured
runs, the scenario report links to the host and guest evidence directories with
per-match console logs, dvars, menu beacons, and screenshots.

## Reading a co-op Stage Transition playtest log (#130)

Collect `console.log` from the host **and** every client (`+set logfile 2 +set developer 1`).
Host telemetry works in release builds; the client lines are `dvar set` changes pushed with
`SetClientDvar`. A real party defaults to the lobby hand-back. The host can explicitly
select `set gauntlet_coop_transition map` mid-Stage to diagnose the in-place path (which has a
known native failure); `set gauntlet_coop_transition lobby` restores the default. With no
native party (`systemlink=0;onlinegame=0`), the Stage advances in place regardless of the request.
The real v0.9.8 System Link host attempted
`Server: nazi_zombie_asylum` without `Loading fastfile nazi_zombie_asylum`, then failed to find
the BSP. Stock co-op queues the next map after exiting the current level.

| Line in the host log | Meaning |
| --- | --- |
| `SESSION_MODE\|coop=1;systemlink=1;...` at Stage start | The Stage latched co-op. `coop=0` means the match is not recognized as a native party unless live co-op subsequently changes. |
| `TRANSITION_PATH\|...;branch=coop_changelevel;...` | In-place map advance: either an explicit host override in a real party (known BSP-load risk), or no real party to return to. |
| `TRANSITION_PATH\|...;branch=coop_lobby;latched=1;live=1` | The candidate default for a real party. If the native flags both drop mid-Stage, the latched co-op Stage instead advances in place. |
| `TRANSITION_POLICY\|requested=unset;chosen=lobby;reason=real_party_default` | Real party uses the candidate lobby default. |
| `TRANSITION_POLICY\|requested=map;chosen=map;reason=explicit_override` | Host explicitly requested in-place map advance; known native BSP failure, use only for a diagnostic data point. |
| `TRANSITION_POLICY\|...;chosen=map;reason=partyless` | No real party at the transition; even a requested lobby cannot advance via native exit. |
| `LOBBY_HANDOFF\|path=stage_clear;step=closing_menus` → `players_frozen` → `settled` | Station and Gauntlet UI is closed, players are frozen, and the stock-style postgame intermission settles before exit. |
| `LOBBY_HANDOFF\|...;step=exit_level` → `exit_returned` → `next_level_queued` | Native `exitLevel(false)` returned and `SetUINextLevel(next_map)` was called once, in stock order. A missing breadcrumb pinpoints the last completed step. |
| `gauntlet_lobby_arrival ... menu_systemlink_lobby` / `menu_xboxlive_lobby` | The queued hand-back reached the corresponding lobby onOpen. The following dvar readout includes mode, active Run, pending flag, Run ID, cycle/stage, next map, status, UI map and roster size on open; stock settings restoration may update the UI map afterward, so compare the Continue readout. |
| `gauntlet_lobby_arrival ... continue_run` | The host pressed CONTINUE RUN; the following readout captures the Run ID, queued map, reasserted UI map and roster before stock Start Match. |
| `TRANSITION_PATH\|...;branch=solo_changelevel` | The session was solo at Stage start and transition. |
| `map_rotate...` then `No map specified in sv_mapRotation - forcing map_restart.` | The native exit took the map-rotation path. This is a failure to hand back if it occurs during a real party Stage exit; the partyless Stage path now avoids it. |
| `dvar set gauntlet_enabled 0` after the transition | A frontend reset ran. The mode must remain 1 across a queued party hand-back; check the arrival marker and subsequent menu/dvar lines. |

On a client, `dvar set gauntlet_lobby_status NEXT STAGE: ...` before disconnect proves it was still
connected and received the handoff. It is a readout only: no client menu navigates by it.

`verify_coop.py` and the legacy-ID scenario `gauntlet_coop_stage_in_place` force co-op on a
partyless client. They prove the actual next-map load and Run/points continuity, not that a
real party returns to its lobby. Offline tests exercise the stock-ordered lobby hand-back,
explicit map override, and reset of the stock postgame state and transient arrival marker. The actual two-player acceptance scenario
is `coop_gauntlet_transitions`. At Stages 2 and 3 it also checks the two-player Bounty target,
fresh progress, payout amount and exclusion of the previous Stage’s Bounty. Before leaving Stage 2,
a completed Bounty must have paid each slot once and spawned one Max Ammo. An expired Bounty must
have paid neither slot.

Each side of every co-op match saves a `*.fx_limits.json` beside the console log. The report counts all
engine FX limit warnings and records the eight preceding game events for each of the first twelve warnings.
These events help locate the burst in the original log. They cannot establish which effect caused it.
`coop_client_visuals`, `coop_puddle_round` and `coop_puddle_overlap` fail on a limit warning from
either player, even if both clients still draw the same colours. The [puddle checks](fx-pressure.md#comparing-clients)
use the existing peer `press` action with `mouse1`. Update both harnesses before running them.
The first exercises a full round of guest fire on Der Riese. The second compares simultaneous
streams on separate and shared patches, repeating on Shi No Numa if its lobby path is configured.

A same-account two-instance LAN browser did not discover the
host on the development rig; a real one-player party reached Stage Init but the native engine
rejected it before the first round ("There are not enough players to continue the game.").

### Animation compile order (`#123`)

A joining co-op player animates actors by the order in which the server's GSC compiler first
meets each `#using_animtree` and `%anim`. The host resolves animations locally, so a mod that
compiles stock animscripts earlier or later than stock does shows correct animations on the host
and broken ones on every guest. In v0.9.9 the patched `_laststand.gsc` (which stock `_collectibles`
compiles before `_load`) called `maps\_bz_hooks::...`. That pulled the Base Zombies graph, and
through it `_zombiemode_dogs` and `animscripts\dog_init`, about 50 positions early, so guests saw
bind-pose Hellhounds on Der Riese. The `bz_companion` animtree also registered in the middle of
the stock order.

Rules, enforced at build time by `scripts/animtree_order.py` (manifest key
`audits.animtree_order`; run it by hand with `python3 scripts/animtree_order.py -v`):

- Stock animtrees and `%anim`s keep stock's order on all four maps, with `developer_script` 0 and 1.
  Mod-only ones come after all of them.
- `_laststand.gsc` never names a `maps\_bz_*`/`maps\_gauntlet_*` script. Its hooks go through
  `level.bz_laststand_fn`, which `_bz_hooks::bz_pre_init()` sets.
- Mod animations live in `_bz_companion_anims.gsc`, which only `bz_late_compiled_init()` names.
  The build appends that function as the last function of each level script.
- A hook that replaces a stock cross-script call keeps the stock call as an unreachable fallback
  when that call is what compiles a stock script at its stock point (the Tesla powerup drop).

Rig evidence (2026-12-06, Plutonium r5369 host and guest on one machine, devgui dog round on
Der Riese). Guest dogs animated with stock, with an empty mod, and with every variant that kept
stock order. They stayed in bind pose with v0.9.9 (Classic and Enhanced) and with every variant
that moved the order. The model matched all 11 bisection runs. The fixed build animated in both
Classic and Enhanced.

### Five-map co-op launcher

Use Tailscale for remote coordinator checks or the same private LAN at home. Restrict TCP 28961 (launcher) and UDP 28960 (WaW) to the intended peers. Never forward either port on a public router. The coordinator binds one local address, preferring 100.64.0.0/10 over RFC1918. Use `--bind` to select another private address. Explicit loopback is available for isolated tests. WaW manages its own UDP socket.

Run the focused gate from the repository root.

```sh
python3 -m unittest tests/test_kino_coop.py tests/test_kino_switch.py tests/test_kino_addon.py tests/test_kino_menus.py tests/test_kino_windows_kit.py
```

The WAW1 invite contains the endpoint, session ID, expiry and a random 256-bit secret. Only the latest unused invite is valid, for five minutes. Enrollment proves possession using HMAC-SHA256 and a client nonce. Both sides derive an independent guest key from the secret, session, guest ID and both nonces. The authenticated reply masks the one session password with a separate HMAC output. Each poll authenticates the session, guest ID, nonce and timestamp. The host checks a 60-second clock window and remembers accepted nonces through expiry. Responses authenticate the exact request and state bytes. Map, mode or game port changes require a higher epoch. An outage backs off to eight seconds between attempts. There is no TLS dependency or confidentiality for state metadata. Use a private channel to share the invite and treat clipboard history as sensitive.

**Isolated check on 2026-12-20** used disposable copies of the private Kino Proton profile, the 0.27.0 packages, Xvfb and Steam WaW 1.7. The real host reached the requested socket, party flags and Kino lobby. A separate guest run enrolled against a loopback test coordinator and reached the LAN scan. Querying `g_password` in both games returned the generated value. The separate client `password` reset to empty during profile selection. WaW echoed `dvar set g_password` during the reload even with logging paused for the assignment. Leaving logging off prevents readiness detection. Both normal exits removed the temporary config and saved archives without the password. No tested profile config contained the value. The pinned Windows Python 3.11.9 embedded runtime also performed loopback enrollment and polling under Proton. This does not test native Windows dialogs or firewall behavior.

**0.28.0 follow-up on 2026-12-20.** Steam WaW 1.7 ran in the isolated `kino-compat/verify/test` prefix with a named offline player, headless Weston and private fullscreen Xwayland. At 1280×720 the launcher's Solo menu opened Roguelite on Kino. A separate accelerated run reached Der Riese → Kino → Nacht with a single Run ID and Stages 1, 2 and 3. A disposable script override fixed the route, shortened Stages and moved a zombie into view to check the attached head, torso and limbs. No changes to the distributed scripts were needed. Keep enough software rendering threads available on this rig. With six llvmpipe threads the stock level could render black at 720p even after spawn. With twenty it rendered normally.

With the isolated copy of `default.bik` present and the launcher backdrop lowered, the Solo briefing showed theatre art. `R_Cinematic_BinkOpen` still tried the fallback after looking for `kinodertoten_load` under `main/video` and `raw/video`. Setting `r_inGameVideo 0` did not prevent that lookup. No reliable mod-only switch to skip the movie was found. Leave Steam files alone. Check the visual result separately on native Windows.

A non-terminal host copied a private invite and opened the selected Zombies lobby. Using **Game Setup** to change Kino → Der Riese → Kino and Gauntlet → Roguelite kept the correct map and mode. Neither Apply nor lobby initialization wrote `ui_mapname mak`. Check both `ui_mapname` and the published `party_mapname`. WaW’s hidden stock map list can still point to Semper Fi when using the five-map picker.

Replaying two recorded script handoffs between real host processes restored the Kino and Nacht lobbies with **Continue Run**. Selecting **Cooperative → Host LAN** from the launcher menu opened Enhanced on Kino, both from stock and when rehosting on Kino. A one-player attempt to start a private match stopped at WaW’s two-player requirement. In separate runs a loopback coordinator moved a guest through the same three packages. Each opened the LAN browser without a click. After profile selection, the client `password` matched the generated password on both stock and Kino. The saved session logs were free of password lines and invites. These checks exercise the launcher, profiles and lobby UI on one PC.

To repeat, use a disposable copy of a marked Kino profile with a named player, a private display and the harness's guarded process teardown. Run `extras/kino/play.py --root <copy> --coop-host --bind 127.0.0.1`. In a separate run, use `--coop-join` with a test host advertising a ready lobby. With a named local profile and no online accounts, expect automatic offline selection. Check that the replacement game window accepts keyboard input. Compare the game dvars against the transient config in memory. Record only match flags. Quit normally and check the archives, profile configs and remaining temporary files for the credential. Never publish raw logs, config files, invites or screenshots of the console.

**Two licensed PCs still required.** Verify LAN discovery and Tailscale discovery separately. A routed connection may carry the coordinator without carrying WaW LAN discovery. Test an incorrect lobby password on a disposable guest, then a valid one, and record actual admission or rejection. Interrupt only the coordinator TCP path during play, confirm the guest stays in WaW, restore TCP and cross Kino → stock → Kino. Check the rejoin, roster and inventories on both PCs. Revocation stops future coordinator updates. It cannot evict an existing WaW player or undo knowledge of a lobby password.

### Next real two-player playtest checklist (#130, #123, #131)

1. Both players install the same candidate release artifacts; compare
   `scripts/preflight_fingerprint.py` / `scripts/preflight_fingerprint.ps1` results and stock-zone
   hashes. Keep raw logs private. Use the private network setup above. In the five-map kit,
   use Host and Join with a fresh invite. In stock LAN tests open Cooperative → Host LAN
   (System Link). Guests choose the host from Find Game → LAN. Confirm the host logs the
   incoming native party member and reports 2/4 before Start Match.
2. Select Gauntlet on Nacht, complete the Stage with both players in the match. Keep the host and
   guest logs and a screenshot after Stage Clear and after returning to the lobby (or at any error).
   Check all six hand-back breadcrumbs, both players in the lobby, NEXT STAGE text, CONTINUE RUN,
   queued map and preserved Run ID / points. Press CONTINUE RUN, then verify both enter the next
   map and start at the expected round with their carried points and upgrades.
3. Repeat the four Cycle 1 handoffs through Cycle 2, Stage 1; the map order is shuffled. If a
   transition fails, do not overwrite either console log by relaunching. Save the last breadcrumb,
   exact native error, and screenshot of each player's screen. If needed, switch the host to
   `set gauntlet_coop_transition map` for a separate diagnostic attempt; record the policy and
   any BSP error. Do not confuse an override attempt with a successful default handoff.
4. On Der Riese and Shi No Numa, observe a stock dog round on both screens. Save a few seconds of
   each view showing a moving Hellhound. The candidate explicitly packages all 96 stock
   `zombie_dog_*` xanims, `ai_zombie_dog_attack_v1` and `animtrees/dog.atr` in `mod.ff`.
   Those assets were **not** the #123 cause. The cause was the GSC compile order (see
   "Animation compile order" above), fixed after v0.9.9 and confirmed on the two-instance
   Plutonium rig. A real Steam guest should still confirm it. Report rigid glides, absent FX
   or any script/asset errors with matching host/guest evidence.

On the rig, the following test-profile scenarios check the partyless map advance, stock dog rounds
and host-camera running-vs-gliding gait. With a private prefix and shared gameslot wrapper:

```sh
prefix="$HOME/Games/waw-zombies-dev/coop-check-$RANDOM"
cp -a --reflink=always "$HOME/Games/waw-zombies-dev/playtest" "$prefix"
python3 scripts/build_mod.py --profile test
"$HOME/Games/waw-zombies-dev/menu-hc/gameslot.sh" python3 scripts/run_scenarios.py \
  --skip-build --playtest-prefix "$prefix" --scenario gauntlet_coop_stage_in_place \
  hellhound_round_factory hellhound_round_sumpf client_visual_calibration
```

Delete the **private copy** after the run. These scenarios do not draw from a remote client's
zones. The post-link manifest includes `audits.artifacts.hellhound_assets`, which checks the
explicitly linked dog asset names (not playback). The paired gait and puddle scenarios
`coop_client_visuals`, `coop_puddle_round` and `coop_puddle_overlap` still require a second licensed peer.

**Headless agent reference (#225).** The separate, local Unix socket adapter
uses the same leased XTest owner without an SDL window or host desktop focus.
Use the same test build and matching calibration as above, then:

```sh
python3 scripts/record_playerbot.py record --out "$RUN" \
  --calibration-root "$CAL/playerbot_look_calibration" \
  --max-seconds 1800 --agent-reference --pilot-model gpt-6.2-sol
```

Hand only the printed socket path, the written route, the attach command and
the ordinary control bounds to the model pilot. Run the connection from a
separate context without access to the observer journal, map files, engine
state or Grader feedback. The model parameter in the example is the actual
identity of the attached model, not a human-session alias. The recorder checks
the actual Codex turn model and session ID from local session metadata (only
identity fields, not conversation text); the attached session must also author
the frame annotations. A model-name command-line assertion alone is insufficient.

```sh
SOCKET=/tmp/waw-pilot-EXAMPLE/pilot.sock
python3 scripts/playerbot_pilot.py "$SOCKET" --model gpt-6.2-sol frame /tmp/pilot-frame.png
# Inspect only the returned client PNG, then substitute its single-use token.
python3 scripts/playerbot_pilot.py "$SOCKET" --model gpt-6.2-sol action TOKEN '{"kind":"hold","key":"Down","ms":80}'
```

Request a new frame between decisions, including after resume. Menu
navigation uses the arrows/Return or a frontend-only rendered menu click
(`{"kind":"click","x":300,"y":200}`, client-relative). The recorder re-reads
the actual client before and after positioning the pointer and refuses a click
if the rendered frame differs from the selected menu image, there is no
new frontend opening beacon since the last input edge, a map load has begun,
or focus is lost. Use arrows/Return if hover or animation changes the menu
image, or no new opening beacon is available. Navigation holds use W/A/S/D and Use F, for 60–1500 ms; relative look is bounded to ±64 counts on
each axis. The guided reference can request a bounded combat phase
(`{"kind":"combat","ms":10000}`, 500–15000 ms) and stop it with
`{"kind":"stop_combat"}`. It cannot request a target, fire, or melee directly.
The private local test-profile controller samples only the engine probe and
uses the matched #222 calibration; it does not inspect frame pixels. Any
navigation, purchase, pause or stop request revokes the phase. Use F only
for a visible repair or the route interactions. Pause and resume
are explicit actions (`{"kind":"pause"}`, `{"kind":"resume"}`); confirm each
visually. A fresh frame is required for every action. Requests expire after
20 seconds; another request while a bounded action is in flight is rejected.
If a serialized read-only probe is already running, the next action waits
for that bounded probe before dispatch; no second injector is used. Finish with `{"kind":"stop"}` while the rendered panel
is visible. The private observer samples throughout forward holds when the
next scheduled edge leaves sufficient time for a bounded probe. It never
informs the pilot's decisions.

After stopping, the pilot reviews the saved PNGs and annotates using the
same frame-number commands described above. Agent references retain their
model and separate annotation authorship, and are not accepted as human
references. Validate and export with the explicit selector:

```sh
python3 scripts/record_playerbot.py validate "$RUN" --agent-reference
python3 scripts/grade_playerbot.py "$RUN/graded/attempt.json" --expect pass
python3 scripts/record_playerbot.py export "$RUN" tests/fixtures/playerbot/nacht_v1 --agent-reference
```

The reviewed replay is separate from the sealed `observer/attempt.json`. Keep
failed takes, including their actual errors. A successful raw validation does
not itself establish a Grader pass.

**Explicit engine-guided combat diagnostic (#250).** Run with the exact test
artifact used for the calibration above, and outside route cohorts:
```sh
WAW_COMBAT_CALIBRATION_ROOT="$CAL/playerbot_look_calibration" \
  python3 scripts/run_scenarios.py --skip-build --scenario playerbot_combat_diagnostic \
  --retries 0 --log-root "$RUN"
```
The private diagnostic JSON records ordinary shots, stock award events and
clip/reserve observations, including misses and failed runs. The reference
route uses `--reaction-delay-ms`, `--aim-error-sd-deg` and `--aim-seed` to
configure the local controller. The launch journal records the chosen test
build's calibration digest before boot (including failed boots); the in-game
fingerprint must match it before combat can start. Notification angular error
reports include the numeric server tick period from the console's `sv_fps`
when available (unknown when missing or inconsistent). Combat samples and decisions are sealed in
`combat-private.json`, not exported in the visible route fixture. The
release profile audits staged files, IWD text and linked fastfile for these
test-only symbols.

### Player Bot cinematic movement diagnostic (#252)

Motion envelope version `movement-v2` is enabled at the leased XTest input
owner for calibrated agent recordings and the explicit movement diagnostic;
unfiltered human recording and the raw camera calibration remain unchanged.
Both the socket pilot (`{"kind":"maneuver","name":"strafe_left"}`) and the
local visible controller (`NavigationPolicy` + `ManeuverCursor`) use the same
named plans: `strafe_left`, `strafe_right`, `retreat`, `reposition`,
`reacquire`, `reload_walk`. These are walk-speed ordinary controls with
bounded duration. A prompt stops the policy; an absent landmark permits one
stationary search, then waits for a fresh recognized scene. Invalidate the
cue and cancel the active cursor on pause, lost focus, stale capture or
interaction; reacquire after the transition. The cue port accepts only
static scene labels (window, room, recovery, wall) and HUD labels, not raw
actor data or engine geometry. Full scene recognition/route integration is
separate from the scripted movement check.

```sh
python3 -m unittest discover -s tests -p test_playerbot_motion.py
python3 scripts/verify_e2e.py --offline-only
python3 scripts/verify_e2e.py --scenario playerbot_look_calibration --scenario-retries 0
python3 scripts/verify_e2e.py --skip-build --scenario playerbot_movement --scenario-retries 0
```

Use the matching test build and the same log root for both live commands;
the existing linker and prefix leases serialize them. The movement scenario
does not deploy Steam, inject game state or use engine geometry to choose
movement. It captures the uncut leased game client in `movement.mp4` and
writes `motion.json`, `input_log.json` and initial/final scenery images in the
scenario directory. The scripted sequence is not a human or integrated route
attempt, and is not a combat timing result.

The separate explicit static-landmark check uses the same calibrated input
owner and captures the fixed green-lit Station facade region while a bounded
departure moves. A fresh lost-landmark cue stops walking; the local
scene adapter runs up to three bounded stationary search arcs and stops when
the facade is recognized. It records full-client `landmark.mp4`, recognition crops and
`motion.json` with capture timestamps, moving/recognized labels, actual
dispatch and envelope measurements. This is a noncombat diagnostic, not a
reference route, full active-look continuity certification or cohort result.

```sh
python3 scripts/run_scenarios.py --skip-build --scenario playerbot_landmark_reacquire --retries 0 --log-root "$CAL"
```

The same log root must contain the passing matching `playerbot_look_calibration`
record. Restore the original playtest profile after each diagnostic before
releasing the prefix lease. The public PlayerPort route declares navigation,
recovery, price, crossing, station, paused or menu phases and never dispatches direct
fire/melee. For a menu click supply a fresh rendered HUD label
`menu_open=true`; each input consumes the observation. Recheck freshness and
focus immediately before the button edge. Without a calibrated menu reader,
use the keyboard-only frontend controls rather than treating unknown as menu.

The input owner uses the largest absolute measured signed yaw/pitch response
from #222 for each axis. It truncates relative counts toward zero. Each shared
camera slot is at least 100 ms apart. The top look speed is one constant,
`MAX_TURN_DEG_PER_S` (60 degrees/s, 6 degrees per packet). A look request is
the angle still to cover: the envelope ramps its speed toward the top speed and
brakes so it stops on that angle. It never moves more than 3 degrees between
adjacent packets (the 30 degrees/s change limit over one bin), and the speed
it leaves when the caller settles (inside 1.5 degrees) is within that limit
too. The named plans are unchanged and still pass as authored. There is no
accumulated turn credit. The 100 degrees/s rolling combined cap is measured
independently. Direction reversal down requests within 400 ms are suppressed,
never delaying a key-up or watchdog release.

Caveat (#289 take 7): a 100 ms bin that dispatch timing skips turns one
6-degree packet into a 60 degrees/s bin change. The offline jitter study
(90 degree slew, 200 trials, bin phase randomized) passes 81% at the paced
101 ms cadence, 67% at 2 ms extra dispatch jitter and 48% at 5 ms, against
100% for the old 1.5 degree packets and 100% at 30 degrees/s. Take 6's real
cadence is a median 101.2 ms with 8.6% of spacings above 105 ms. Do not trust
`MAX_TURN_DEG_PER_S` above 30 without a live motion certification; setting it to
30.0 is the aliasing-safe fallback.

Measurements use host monotonic dispatch timestamps, half-open 100 ms bins
anchored at the gameplay segment start, and signed count-to-angle calibration.
The rolling cap uses summed magnitudes (conservative even if commands cancel);
adjacent-bin angular velocity change uses the norm of the signed vector
difference. Report sample counts, p95, peaks, reversal intervals, moving
fraction and dwell per maneuver. A missing planned look sample or an active
look gap exceeding 150 ms fails the diagnostic; intentional no-look walking
or idle is distinct. Video PTS gaps are reported separately; the capture
launch timestamp provides a host-clock bracket and repeated rendered frames
are possible on this rig. These measurements are command-induced motion,
not recoil, shove or an estimate of engine motion from pixels. Agent archives
retain both requested and effective controls, including suppressed requests,
and seal motion metrics and exception records alongside the input stream.

**PlayerPort guided integration diagnostic (explicit only).** Use a fresh
passing calibration for the exact test artifact, then record the calibration
digest in a launch record before the game boot. The harness-side adapter
shares the existing motion envelope with named route maneuvers; the public
route receives no samples or decision results. A combat tick consumes a
fresh focused rendered navigation frame, and a declared recovery, price, crossing,
Station, menu or pause phase resets engagement. A route maneuver consumes
the same frame authority, so combat and route cannot dispatch on the same
frame. The v3 test probe also reports native switching, melee and firing
activity and the native `reload_start` notification. Retail SP exposes
`IsSwitchingWeapons`, `IsMeleeing`, and `IsFiring`; no supported
`IsReloading` or `IsWeaponReady` query was found. Clip restoration plus
reserve consumption remains an observed ammo transfer, **not** an exact
native reload-readiness signal.

```sh
python3 scripts/run_playerbot_guided.py --calibration-root "$CAL/playerbot_look_calibration" --log-root "$RUN"
```

**Aided movement diagnostic (#252 finish line, explicit only).**
`--aid invulnerability` declares the test-profile aid in the launch record before
boot (`invulnerability: true`, `aim_source: engine_guided`). The scenario then
sends one closed `invuln 1` command on the `aid` bridge owner, which the engine
answers with `ok=1;invuln=1`; the request, ACK and dispatch nonce are recorded in
`aid.json` and `audit.json`, and any other command or a refused ACK fails the take.
Death is removed as a confounder for this one take only: spawns, economy and every
other check stay as strict as the unaided run. `audit.json` is labelled
`eligibility: aided`, and `waw_harness.playerbot_grader` ranks an aided archive
as an aided movement diagnostic that never earns survival, combat-skill, reference
or cohort credit. A missing, mismatched, stale or pre-reconnect aid is ineligible.

```sh
python3 scripts/run_playerbot_guided.py --calibration-root "$CAL/playerbot_look_calibration" --log-root "$RUN" --aid invulnerability
```

The dedicated command records guidance before boot, acquires the existing
prefix lease and restores/verifies original playtest profile bytes before
releasing it. Restricted frontend attempts can explicitly opt in through
`RunnerConfig.player_guidance` with a `GuidedCombatConfig`; the calibration
is checked before boot and bound to the actual game on the first authorized
navigation tick. The uncut `integration.mp4`, `motion.json`, `combat-private.json`,
`combat-metrics.json`, `audit.json`, `input_log.json` and
`input_attempt_log.json` are diagnostic evidence outside the route cohort.
The same x11grab capture supplies the clip and the latest fresh rendered
route frames; its wall-clock microsecond PTS is converted to host monotonic
time at clip start, never restamped at pipe delivery. A consumed frame cannot
be reused. The capture reports PTS gaps and frame-delivery gaps independently
of the slower static-scene-label cadence. The existing 500 ms scene-label
gap check is retained as a separate failure condition rather than
mistakenly reporting it as a missing rendered frame. PNG evidence
compression runs after input and capture stop.

Actual engine shot and stock award events are counted independently of
requested inputs. The native shot notification can arrive after an
intervening probe or a route phase reset; its sequence, epoch, weapon, log
offset and bounded 150 ms engine-time window correlate it to the preceding
real fire decision. The notification records eye/view and recent entity poses
at the native `weapon_fired` server tick (centidegree and centi-unit
quantization). This is **not** sub-tick ballistic or pre-impact pose;
dead-target and unknown-liveness notification poses are counted separately.
Pre-shot-probe angular error stays a separate metric. Missing or ambiguous
notification measurements are not filled with preceding probe data.

Measured reaction is host monotonic time from acquisition to the first
actual look/fire/knife edge, once per acquisition. The per-shot
acquisition-to-fire decision age is a different sustained-engagement metric.
Receipt-to-decision age and request-start-to-decision age (conservative
observation age bound) have their own denominators; none are the configured
reaction delay. Report native reload starts and observed ammo transfers
separately from readiness, which is unresolved on retail WaW 1.7.

Allow a bounded initial natural combat interval before departing rather
than exhausting recovery attempts before fighting. Each loss gets at most
two retries in the ongoing route. An uncut clip is not by itself a single
match: native `END_GAME`, an engine clock regression (including
`map_restart` without a new log-tail epoch), or a sample identity transition
disqualifies the integrated take. The terminal evidence does not steer the
rendered route.

The bounded route can reverse a recent displacement when a wide or partly
occluded fixed facade is visible: a two-bar cue is not a successful
recovery. The original calibrated narrow three-bar recognizer must produce
a fresh frame after actual deliberate search input. Preserve the first
lost-frame timestamp across unsuccessful search retries and adjudicate
recent displacement only in the private post-run evidence. Interaction
arbitration correlates actual Use edges, native Station open log offset and
blocked combat requests within one interval; neither geometry nor station
events inform the route. Concurrent walk/reload chord dwell is measured from
confirmed dispatch.

A look request just before the next shared slot may wait for that one slot
with fresh authority rechecked; there is no accumulated turn credit or
catch-up burst. The active-look certification includes adjacent actual
packets across repeated named arcs, and missing/suppressed slots, capture
PTS gaps and stale frame-delivery gaps remain explicit failures. A phase
change or intentional no-look action is a deliberate boundary, not a
missing packet. Backend failures are retained in attempted edges, not
counted as confirmed motion.

### Player Bot integrated sequence phases (#319)

The integrated diagnostic takes one phase decision per fresh rendered reading
(`scripts/waw_harness/playerbot_sequence.py`). Engagement waits for the
HUD-confirmed spawn debit and a strict facade sighting; ordinary combat ticks run
until then. Named walk pieces start only after a dispatched fire input. A loss
freezes its timestamp at the first unrecognised reading and is eligible for
recovery only when a dispatched shot came first and the bot moved after it. A
shot during a loss never upgrades that loss. A pre-shot loss gets one bounded
retrace; an eligible loss gets at most two recovery attempts, each started only if
it can finish within 60 s of the loss. Only a strict recognition ends one, and only
a reacquisition by a recovery attempt counts as a recovery. Nothing starts that
cannot finish before the loop's 245 s end. The Station opens only after an eligible
recovery, walk coverage, a current strict sighting and the existing budgets. With
no shot, the 120 s deadline is logged as the unmet phase and the Station stays closed.

The offline replay drives the same decision on a fake clock, from recorded
rendered readings and the bot's own dispatched edges:

```sh
python3 -m unittest discover -s tests -p test_playerbot_sequence.py
```

`tests/fixtures/playerbot_sequence/` holds readings, dispatched edges and
decisions only, with no engine pose, engine event or host-witnessed shot. Host
shot brackets and pose stay in post-run grading. The phase log is written to the
integrated report as `sequence`. Only a live take can confirm the new inputs.
