# Pack-a-Punch Station climb

[Rubric](../RUBRIC.md) · [Pack-a-Punch North Star](../mockups/pap.png)

The comparison uses the unedited 1280×720 Nacht captures of the Acid Sprayer
at 40,000 points. The three fixtures show the same weapon before upgrading,
after Pack-a-Punch, and after Double Pack-a-Punch. Scores use the rubric
categories in order.

| Capture | Theme | Structure | Layout | State | Readability | Total | Decision |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Baseline | 3 | 6 | 7 | 4 | 6 | 26/50 | Starting point |
| Iteration 01 | 9 | 9 | 9 | 8 | 9 | 44/50 | Keep the plate and state lanes. Correct the stale weapon name in the no-primary capture. |
| Iteration 02 | 9 | 10 | 9 | 8 | 9 | 45/50 | Keep the weapon strip, row spacing and no-primary readout. Fix the purchase refresh and Tier II state. |
| Iteration 03 | 9 | 10 | 9 | 10 | 9 | 47/50 | Keep the live tier refresh and preserve the paid Tier II state across the weapon switch. |

## Baseline

- Theme (3). Navy, cyan and purple fill most of the panel in the plain-gun
  capture. Both upgrade rows use bright enamel borders and have no step marks.
- Structure (6). The held Acid Sprayer and its two actions are grouped, but the
  weapon strip leaves the plain gun's upgrade level implicit. The Double
  Pack-a-Punch effect shares a sentence with its prerequisite and badge.
- Layout (7). Both action rows fit, and their prices share a right edge.
  The wrapped Double Pack-a-Punch description and the lower footer have uneven
  spacing against the compact reference.
- State (4). The tier I and maxed captures use the same gold text treatment
  for `UPGRADED`, `UPGRADE 5000`, and `MAXED (II)`. In the plain capture
  `REQ PAP` appears on the same purple purchase surface used when Double
  Pack-a-Punch is ready.
- Readability (6). The header and prices read at 720p. The long secondary
  description under Double Pack-a-Punch is materially smaller than the prices.

## Iteration 01

The shared warm plate, violet title and shipped II diamond match the Station
family (theme 9). The weapon name and current tier now sit above both steps,
with the Tier I refill and Tier II bonuses directly under their names
(structure 9). The action lane lines up across both rows and leaves clear
space for both descriptions (layout 9). The plain gun shows
`PACK-A-PUNCH FIRST`, tier I distinguishes `UPGRADED` from `UPGRADE 5000`,
and tier II shows `MAXED (II)`. A 4,999-point fixture shows `NEED 5000`.
After removing every weapon, the client still reported the previous weapon
name alongside `NO PRIMARY` (state 8). Effects, prices and lock reasons
are legible over Nacht's dark kiosk scene at 720p (readability 9).

## Iteration 02

The weapon strip takes the press's violet enamel and the two action rows give
their titles and step marks more top padding. The name and level read together
as the first decision on the plate. The no-primary capture now reads
`HELD WEAPON  NONE` and both rows say `HOLD A PRIMARY`.
The mixed Perk capture also shows the shortened Lightweight Heavy description
and fixed Second Chance, Blast Shield and Grenadier line breaks above their
prices. A follow-up purchase capture on the first build showed that changing
to a new weapon variant could leave the popup on `NO PRIMARY`. A second click
after the Tier II swap also charged another 5,000 points.

## Iteration 03

- Theme (9). The warm metal plate and violet weapon strip match the Station
  family. The shipped II diamond is brighter on the locked row than in the
  reference.
- Structure (10). The three Acid Sprayer fixtures show the weapon and its
  current tier together. Each step has its own effect and one status field.
- Layout (9). Both steps, prices, weapon strip and footer share fixed edges.
  The space above the footer is still wider than the gap between the steps.
- State (10). A ready row takes the gold focus treatment and a blocked row
  keeps its muted prerequisite. With the popup open, the first purchase
  updates the weapon to tier I at 35,000 points and the second updates it to
  tier II at 30,000 points. Clicking the maxed row reports it is already
  owned and leaves the balance at 30,000. The no-primary and short-funds
  fixtures retain their specific reasons.
- Readability (9). The prices, weapon tier and bonus line read at 720p.
  The build fingerprint uses smaller text than the rest of the plate.

## Before and after

Both sides use the same 40,000-point Nacht fixture. The full output is in
`~/Games/waw-zombies-dev/menu-hc/pap/` under `iter-01`, `iter-02`
and `iter-03`. Iteration 03 includes the real-click focus, denial and
purchase frames. The Der Riese fixture opens the compiled popup directly,
alongside the map's native Pack-a-Punch interaction used in play.

| Weapon state | Baseline | Iteration 03 |
| --- | --- | --- |
| Unupgraded | [Before](pap-before-plain.png) | [After](pap-after-plain.png) |
| Pack-a-Punch I | [Before](pap-before-tier-i.png) | [After](pap-after-tier-i.png) |
| Pack-a-Punch II | [Before](pap-before-tier-ii.png) | [After](pap-after-tier-ii.png) |

Use `scripts/capture_menus.py --map factory --station-resolution 1920x1080`
for the Station-only Der Riese and Apex checks. The Station-only run uses
the game's clock to wait through the map intro and keeps the client at
the requested resolution throughout the capture.

## Verification

The Apex descriptions and prices fit at 720p and 1080p. The 1080p Der Riese
fixture renders the Station popup over a black world viewport. The Nacht
captures include the world and the physical kiosk. Both builds passed their
asset audits, and the offline gate ran 1,397 tests with one PowerShell-dependent
skip. The cross-file GSC reference count is 497.

Twenty-three solo scenarios passed, including the Grenadier capacity retry.
The stock-weapon and Titan carryover scenarios timed out on build parity both
on this branch and on the starting commit `41ea9bc`. Co-op rebuy was blocked
because the host had no configured licensed LAN peer. The local scenario
reports are in `~/Games/waw-zombies-dev/menu-hc/pap/live/`.
