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
