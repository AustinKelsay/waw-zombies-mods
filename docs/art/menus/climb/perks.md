# Specialty Perk Station climb

Scores apply to the Perk Station only. Each round uses the same fresh and mixed
fixtures on Der Riese at 1280×720. Categories follow the rubric order.
[Rubric](../RUBRIC.md) · [Perk North Star](../mockups/perks.png)

| Capture | Theme | Structure | Layout | State | Readability | Total | Decision |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Baseline | 2 | 4 | 6 | 4 | 4 | 20/50 | Starting point |
| Iteration 01 | 8 | 6 | 2 | 7 | 3 | 26/50 | Reject the first font sizes for overflow. Carry the plate and paired rows into the correction. |
| Iteration 02 | 8 | 9 | 8 | 8 | 8 | 41/50 | Keep the fitted type scales. |
| Iteration 03 | 9 | 9 | 9 | 9 | 8 | 44/50 | Keep the shorter labels and visible focus and feedback behavior. |
| Iteration 04 | 9 | 9 | 9 | 9 | 9 | 45/50 | Keep the larger title and status type. |

## Baseline

Fresh shows the cyan/navy shop with separated Standard and Tier II columns.
The three columns are individually aligned, but the Tier II name must repeat
the perk and there is no Standard effect to read. Mixed shows Juggernog and
Double Ammo owned, Speed Cola unaffordable, and several missing prerequisites
with almost identical gold status text. The compact effect and status text
takes extra effort at 720p.

## Iteration 01

The warm plate, enamel title and existing HUD marks fit the reference. Standard
and Tier II now share each horizontal row, and the new effect lines explain the
Standard perks. Mixed distinguishes owned olive, shortfall salmon and locked
gray. The WaW bitmap fonts rendered wider than the mockup fonts at the initial
scales. The title runs into the class readout, and Apex wraps into the price
lane. The next pass addresses the type fit before judging polish.

## Iteration 02

Fitted the title, readouts, item labels and Apex effects to the actual WaW font
metrics. Fresh shows clear purchase amounts and a dedicated line for each
Tier II prerequisite. Mixed shows the same lanes with live shortfall and
ownership text. Speed Cola II and Mule Kick II still reach past their column
edge. Lucky's short copy leaves the scope of the bonus cap implicit.

## Iteration 03

Fit the Speed Cola II and Mule Kick II descriptions inside the upgrade column.
Lucky now shows bonus drop chance and the cap per round. In the 6,200-point
supplemental fixture, Stamin-Up II is affordable and shows a warm focus fill and
gold status. Hovering locked Speed Cola II leaves its muted prerequisite in
place. Clicking it shows `Buy Speed Cola first`. Buying Stamin-Up II shows the
purchase message, changes the row to Owned and leaves 2,200 points.

## Iteration 04

Increased title and status type and moved the Apex status line down two virtual
units. Both fixture states retain the same grid. At 720p, representative effect
and status text occupy about 13–14 pixels of ink. Second Chance has a tight
two-line effect, with its action visible beneath it. No further visual changes
were needed for the Perk Station scope.

## Before and after

The unedited mixed-state captures use Der Riese, a 1,100-point balance and the
same ownership fixture. The full fresh and mixed capture sets are in
`~/Games/waw-zombies-dev/menu-hc/kit/`, under `baseline/` and `iter-01/`
through `iter-04/`. The first Iteration 04 captures opened during the map's
intro fade. The comparison uses the recapture in `iter-04/rendered-720p/`,
which waited for the world to render.

![Before: Der Riese Perk Station at 1,100 points](perks-before.png)

![After: Der Riese Perk Station at 1,100 points](perks-after.png)

## Round 2

Scores are Perk Station only. The comparison uses fresh and mixed Der Riese
captures at 1280×720. Categories follow the rubric order.

| Capture | Theme | Structure | Layout | State | Readability | Total | Decision |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Integration baseline | 9 | 7 | 7 | 9 | 8 | 40/50 | Armor Piercing crowds its shortfall, Tier II names require the icon, and Second Chance runs near the edge. |
| R2 iteration 01 | 9 | 7 | 8 | 9 | 8 | 41/50 | Keep the wider Standard name and price lanes. |
| R2 iteration 02 | 9 | 9 | 6 | 9 | 7 | 40/50 | Reject the three-line Tier II layout. |
| R2 iteration 03 | 9 | 9 | 7 | 9 | 7 | 41/50 | The Apex layout improves. Tier II still needs a revision. |
| R2 iteration 04 | 9 | 9 | 7 | 9 | 7 | 41/50 | The larger type helps Standard. Tier II glyphs still touch. |
| R2 iteration 05 | 9 | 9 | 7 | 9 | 8 | 42/50 | Keep two lines. The ready price needs a wider gap. |
| R2 iteration 06 | 9 | 9 | 7 | 9 | 9 | 43/50 | Keep the Apex spacing. Three ready Tier II fields touch. |
| R2 iteration 07 | 9 | 9 | 9 | 9 | 9 | 45/50 | Keep the fitted Tier II effect lane. |

R2 iteration 01 moves the Standard/Tier II seam four units to the right.
Armor Piercing retains its full name and now clears `NEED 3000` by roughly
13 pixels in mixed. The other eight names clear the same fixed price lane.
The Tier II effect and state still fit through Speed Cola and Lucky.

R2 iteration 02 adds the names at the Standard title baseline and moves the
Tier II action to a third line. Mixed reads `Juggernog II` and its effect without
using the icon. Operator review found touching glyphs in Juggernog II,
Double Tap II and Lightweight II. The revised score accounts for both the
placement and the loss of comfortable reading.

R2 iteration 03 centers the one-line Apex effects in the same vertical space
used for two lines on the longer cards. The five 61-unit cards keep their
65-unit pitch and share a price baseline. Second Chance now fits with a visible
inset on both lines, and Double Ammo's owned label has the same placement as
the shortfall labels.

R2 iteration 04 raises the perk effect scale from 0.32 to 0.34. The
Quick Revive Standard effect measures 15 pixels of ink at 720p. The longest
effects fit horizontally. Tier II still has touching glyphs across its
three lines after this pass.

R2 iteration 05 fits each Tier II row into two lines. Its small badge and name
share the first line. The effect starts at the left inset of the second line,
with the price or prerequisite right-aligned on the same baseline. All nine
locked or mixed rows clear both lanes in the 720p capture. Apex's Grenadier
descenders still crowd the following effect line.

R2 iteration 06 increases the leading between wrapped Apex effects and
shortens the lines nearest their card edges. Second Chance, Blast Shield and
Grenadier clear the price baseline. The mixed 720p capture shows separate
name and effect lines on every Tier II row, with a right-aligned state or
price beside the effect. Buying all nine Standard perks exposes a collision
with the longer `UPGRADE` label in Speed Cola II, Quick Revive II and Lucky II.

R2 iteration 07 fits the Tier II effect type and copy to the full upgrade
price. Every row clears the price in the all-ready 720p capture. Mixed and
fresh retain their state cues. Standard and Apex keep the larger effect type.

Round 2 captures are in `~/Games/waw-zombies-dev/menu-hc/perks-r2/`.
Each completed iteration has a contact sheet.

The expanded menu grows from 151 to 160 item definitions before the build
stamp. Each Tier II effect adds one decoration. This exceeds the North Star's
150-item design budget.
