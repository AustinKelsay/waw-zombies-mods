# Finding dropped effects (#282)

Collect the host console and the guest's evidence ZIP from the **same match**.
Keep a copy of both before launching the game again. Run the following from the repository root.

```sh
python3 scripts/fx_pressure.py host-console.log waw_coop_report.zip
```

You can also pass two plain logs. The Windows kit saves `logs/mod.console.log`
and, when available, `logs/main.console.log`. The report lists them separately.
Check which log covers the match before comparing it with the host. Older
bundles may contain `console.log`, `console_mod_#.log`, `console_mp.log`,
`console_sp.log` or a host or guest console log. A ZIP without a recognized
log returns an error.

The number in `log1` or `archive2` follows the input order. Each selected
log inside a ZIP also gets its own number, even if two installations saved
logs with the same name. The host and guest hints come from filenames.
Check the match on each machine before assigning a warning to a player.

## Reading the report

Each line containing the engine's `FX_ELEM_LIMIT` rejection counts once.
A burst groups warnings with at most ten intervening lines. The report
shows the pool limit, the first and last line numbers, and up to five
distinct event types nearest to the warnings, in log order. By default
it looks up to 200 lines before and after each warning. A map load,
including a reload of the same map, or a shutdown ends the burst and
clears earlier events.

The opening round comes from the latest round-start marker before the first
warning in that burst. If that marker is missing or unreadable the round
is unknown. Each log stands on its own, even when the host saved the round.

For newer builds, each log also reports how many puddles requested an
initial floor flash and how many requested a lasting glow. The fraction
shows how many recorded puddles supplied both counts. Older logs and
incomplete lines stay out of those totals. These are script requests.
Check the game footage and both console logs for what actually appeared.

In the current preview, puddles within 48 units of a floor flash share
that flash for 600 ms across players. Skipping a flash leaves the original
position and timer alone. The timer survives recycling of the first puddle.

Each player has one puddle timer. The first fire event or held-trigger
check can place a puddle immediately. Both then wait at least 450 ms
from the last puddle, even across taps and weapon switches. A stream
hit can place one under a zombie after 500 ms on that same timer.
Early requests leave the timer alone. Each accepted puddle gets its own
glow, initial splash and damage ticks. Contact damage runs separately.

The two Acid stream tables use the same visual settings, including 60
fuel segments and 0.35 maximum smoke opacity. They keep separate sounds
for the shooter and teammates. Matching tables cannot rule out an asset
mismatch or a full effects pool on one client.

Cryo allows four shatter bursts, four splash freeze effects and four
shimmers in any 450 ms, shared across the squad. A shatter can include
both a shockwave and spray. Where spray doubles as the shatter, it plays
once. Direct freeze tags and the arcs between targets have no such limit.
Freeze and shatter events count gameplay outcomes even if a burst was
skipped.

## Checking the solo baseline

Run `python3 scripts/verify_e2e.py --scenario 'acid_puddle_fx_budget_*'` on
the test rig. Each map gets a warmup followed by a full round at round 12.
The limit scan includes the warmup. The scenario counts flashes and glows
from the round 12 start marker up to the round 13 start marker. The
console report counts every recorded round in the log.
Neither count measures the number of free slots in the engine.

For the separate glow check the camera waits seven game seconds for the
floor to clear, records a baseline, then watches a four-second stream and
its aftermath. Compare `glow_baseline.png` with `glow_0.png` and `glow_1.png`.
The two stills target three and four game seconds after release. Check
`glow_capture_ms` for the offsets when the captures finished. A second
capture at 5.5 seconds or later is too late to score reliably. The camera
takes `glow_cleared.png` after seven seconds, past the six-second lifetime.
Review `puddle_glow.mp4` for flicker.

The `stable_glow_gain` check counts the same pixels in all four frames.
At least 0.4% of the sampled floor must brighten by 40 luma levels or
more in both lit frames compared with **both** clear frames. This rules
out changes that persist after the glow goes away. On Der Riese, those
same pixels must also be green in both lit frames. The other three maps
use a pale power-up glow. The original
`glow_gain` reading compares the second lit frame with the starting floor.
The brightness check is independent of the stream colour check in #288.

## Comparing clients

Run both checks on a [configured LAN pair](verification.md). Update both
copies of the test harness together. The peer must support holding the
primary mouse button without moving the camera. A missing peer produces
`BLOCKED`.

```sh
python3 scripts/verify_e2e.py --scenario coop_puddle_round coop_puddle_overlap
```

### Full round on Der Riese

In `coop_puddle_round` the guest fires in six-second bursts while the host
watches. The wave stays active. Both consoles must keep logging without
a reset, and neither may report an FX limit during warmup or round 12.
The host must record at least 60 puddles in round 12, all from the guest.
At least half must show eight active puddles. No count may exceed eight.
At the fastest cadence, eight puddles take 3.15 game seconds from the
first and 60 take 26.55 seconds. Refills and input delays can add time.
Check `puddle_round` in either player's evidence for the exact totals and
separate warning counts. Both clients also save frames during the wave.

### Two simultaneous streams

In `coop_puddle_overlap` the two players stand 72 units apart on Der
Riese. They first create two
separate patches, then turn toward the same spot. The first puddle from
each player should request its own flash on separate patches. At the
shared spot only the first player should request a flash. Their requests
must overlap in the host log, and every puddle must request its own glow.
The test repeats on Shi No Numa when that lobby path is configured.

Each camera must see the glow in both frames. Check `puddle_overlap`
in the evidence for each player's counts, capture times and engine warnings.
The two `glow_gains` entries track the change in floor brightness at three
and four game seconds after release. Each camera gets its own clear frame
after expiry and its own `stable_glow_gain` check. This test freezes
zombies so each camera has a clear view of the floor.
Both consoles must receive new lines during the comparison. A silent
console, a reset, a map reload or a fatal error fails the check. Each
player's console checks and warning counts appear in both evidence bundles.

Line numbers help locate a moment in one log. They do not measure time.
Compare the map, round and nearby events on both machines. A warning
shows which machine dropped an effect. The engine does not identify
the rejected effect or what filled the pool. A clean host log alone
cannot establish what the guest saw.

## Limits

Use `--burst-gap-lines` and `--context-lines` to adjust grouping and the
search radius. The maximum search radius is 10,000 lines. The tool reads
each selected log once, without extracting files. A line over 1 MiB stops
the scan with an error. The report omits paths, raw lines and event payloads.
ZIP limits are 1,000 entries, 512 MiB
per selected log, 1 GiB of selected logs in total and a compression ratio
of 200 to 1.
