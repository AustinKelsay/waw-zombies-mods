# Class Altar climb

Scores apply to the Class Altar. Each row uses the five [rubric](../RUBRIC.md)
categories in order and compares the WaW capture to the
[Class Altar reference](../mockups/classes.png). The primary comparison uses
the same Der Riese fixtures at 1280×720 and 40,000 points.

| Capture | Theme | Structure | Layout | State | Readability | Total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline, no class | 2 | 5 | 6 | 4 | 4 | 21/50 |
| Baseline, Titan active | 2 | 5 | 6 | 5 | 4 | 22/50 |
| Iteration 01 | 9 | 9 | 8 | 8 | 9 | 43/50 |
| Iteration 02 | 9 | 9 | 8 | 10 | 9 | 45/50 |
| Iteration 03 | 9 | 9 | 9 | 10 | 9 | 46/50 |
| Iteration 04 | 9 | 9 | 9 | 10 | 9 | 46/50 |

## Baseline

- **Theme**. The cyan-edged navy plate and four saturated class-colored panels
  dominate both captures. Neither capture shows the shipped class shields.
- **Structure**. Class, balance and actions have stable locations. The price is
  repeated in the title and help, and the effects have to be read as paragraphs.
- **Layout**. The grid aligns consistently, but each card leaves most of its
  height unused while the effects crowd into two lines near its title.
- **State**. The fresh capture shows a clear selection verb. The selected
  capture adds a swap verb and names Titan in the header. The Titan card's
  only state change is the word ACTIVE in the same gold as the prices.
- **Readability**. The titles and actions are legible at 720p. Thin effect
  text and shorthand such as “2x without” make the choice slower to read.
  Both captures use the same 720p view, with the pointer parked outside the plate.

## Iteration 01

- **Theme**. The shared steel plate, cobalt title strip and shipped shields
  establish the Station style and distinguish the four classes.
- **Structure**. Three lines per class make effects easy to compare. Select,
  Swap and Active use the same lower-right slot. The footer explains swapping.
- **Layout**. The dossiers follow the reference grid. The build identifier
  crosses the bottom plate rule, and the action text sits close to its divider.
- **State**. Titan gains an olive fill and Active label while the other dossiers
  show Swap. These captures park the pointer and show neither hover nor feedback
  after an attempt.
- **Readability**. All four shields, names, effect lines and actions read
  clearly at 720p. The longest lines fit within their dossiers.

## Iteration 02

Keep the explicit state accents. Assassin gets a gold title, action and left
rail when focused for a swap, and Titan keeps its olive rail and Active label.
At 8,450 points, clicking Assassin changes the header and active dossier and
confirms the 7,000-point debit in the footer. Hovering Titan at 1,450 points
leaves the salmon Need label in place. Clicking Titan keeps the balance and
active class and shows the actual denial. The persistence line now gives
surviving a down and carrying between Gauntlet Stages distinct verbs.

## Iteration 03

Keep the footer and action-lane spacing. The build stamp sits clear of the
plate, and Select, Swap, Active and Need have breathing room below the four
dividers. The grid stays centered at 720p and 1080p. The olive and gold rails
remain distinct against Nacht's brighter wall at 1080p. Representative
720p ink heights are about 23 px for the header, 15 px for a class name,
18 px for a long effect and 13 px for an uppercase action. The header and
class names are about a pixel short of the North Star's 720p targets.

The [class implementation](../../../../mod/maps/_bz_classes.gsc) and
[playtest guide](../../../playtest-guide.md) establish the effects and
numbers. The [down handler](../../../../mod/maps/_bz_state.gsc) preserves the
class, and the [Gauntlet bridge](../../../../mod/maps/_bz_gauntlet_bridge.gsc)
saves and restores it in the Run's permanent ledger. Shopping still uses the
7,000-point price documented in the [README](../../../../README.md).

## Iteration 04

The first Titan scenario bought the class in Nacht and logged the class and
both Juggernog tiers restored in Verrückt. On arrival, the engine reported
`ran out of reliable commands` before the build-parity acknowledgement.
Class row labels and presentation states now sync when the Altar is open.
The active-class header still comes from the shared player UI sync. On the
rerun, Verrückt acknowledged the build and Titan stayed at 440 health after
the stock Juggernog loop. The console logged a reliable-acknowledgement
warning at the transition, and the client recovered and completed the scenario.
The recaptures hold the layout and state scores, including the focus and
denial visuals.

All three live click scenarios passed on this build
(`titan_health_gauntlet_carryover`, `assassin_class_altar`, and
`assassin_backstab`). The test build passed its audits, and the offline gate
passed with 1,394 tests passing and one PowerShell-dependent test skipped.
The GSC cross-file reference count remains 497 of 499.

## Before and after

Both unedited images show Titan active at 40,000 points on Der Riese at
1280×720. The full sets are under `~/Games/waw-zombies-dev/menu-hc/baseline/factory/`
and `~/Games/waw-zombies-dev/menu-hc/class/iter-01/` through `iter-03/`. Iteration
04 repeats the focus, swap and denial captures at both resolutions in
`~/Games/waw-zombies-dev/menu-hc/class/iter-04/`. The 1080p Nacht captures are
under the `gauntlet-1080p/` subdirectory.

![Before with Titan active](class-before.png)

![After with Titan active](class-after.png)
