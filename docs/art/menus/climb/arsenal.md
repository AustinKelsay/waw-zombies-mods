# Arsenal & Squad Station climb

Der Riese, 1280×720. Categories are in [rubric](../RUBRIC.md) order and use the
[Arsenal North Star](../mockups/arsenal.png) as the visual reference.

| Capture | Theme | Structure | Layout | State | Readability | Total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline fresh | 2 | 4 | 6 | 4 | 3 | 19/50 |
| Baseline mixed | 2 | 4 | 6 | 3 | 3 | 18/50 |
| Iteration 01 fresh | 9 | 9 | 7 | 8 | 8 | 41/50 |
| Iteration 01 mixed | 9 | 9 | 6 | 8 | 8 | 40/50 |
| Iteration 02 fresh | 9 | 9 | 9 | 9 | 9 | 45/50 |
| Iteration 02 mixed | 9 | 9 | 9 | 9 | 9 | 45/50 |
| Iteration 03 fresh | 9 | 9 | 9 | 9 | 9 | 45/50 |
| Iteration 03 mixed | 9 | 9 | 9 | 9 | 9 | 45/50 |
| Iteration 04 at 1080p | 9 | 9 | 9 | 9 | 9 | 45/50 |
| Iteration 05 fresh | 9 | 9 | 9 | 9 | 9 | 45/50 |
| Iteration 05 mixed | 9 | 9 | 9 | 9 | 9 | 45/50 |

## Baseline

- **Theme** — cyan outlines and navy framing dominate both shots. The four
  primaries each use a different card treatment.
- **Structure** — the four groups have headings. Titles repeat their prices,
  and Hire repeats its price in the squad count.
- **Layout** — the two-column primary and gear grids align. Squad actions are
  compressed into a shallow strip with three single-line owner buttons.
- **State** — fresh shows the Bowie and War Club prerequisites in the same
  yellow as purchase prices. Mixed shows a free equip, an owned Boomerang,
  two Portal charges and a hire that exceeds the balance. The affordable and
  unaffordable Companion upgrades use identical styling.
- **Readability** — effects, squad context and both tier transitions require
  close reading at 720p. Both shots expose the count as a ratio without naming
  which slots share the limit.

## Iteration 01

One Station plate holds four trays with aligned names, effects and live action
lanes. The three shorter melee and ordnance rows leave space for the wider special
primary and gear grids. Keeping all actions on one screen also keeps every
existing button directly accessible.

Fresh shows purchasable actions in brass and prerequisite reasons on muted
rows. Mixed distinguishes the free War Club swap, held Boomerang, two Portal
charges, and the difference between Nikolai's affordable SMG and Takeo's
unaffordable Wonder upgrade. The squad count names the shared player and
Companion limit and gives the owner count next to Hire.

The first live capture showed the title crossing its enamel edge and Takeo's
`Next: WONDER` touching its price. The next pass needs dedicated vertical space
for the longest tier and action pair.

## Iteration 02

Keep this pass. The title fits its enlarged enamel strip, and the melee readout
has its own header space. Each owner slot has a line for the named Companion and
current tier, a next-tier line, and a right-aligned upgrade action on the bottom.
The mixed capture shows `Next: WONDER` and `NEED 10000` with room for both.
The slot dimensions stay fixed when a slot is empty or a tier is maxed. At 720p
the smallest copy is the compact melee readout. All other effects and action
labels keep the Station kit's type sizes.

The shared kit gains a row helper that accepts a visibility predicate for the
Companions gate. The existing state helpers still use their original
predicates, colors, and geometry. Arsenal uses the kit's panel, enamel, and
focus styling and needs no new material. All 16 action button names and
responses match the baseline.

## Iteration 03

The Gauntlet carryover scenario found a reliable server-command overflow during
the first spawn and point restore. The added Arsenal state and Companion display
fields had been sent during spawn alongside the existing dvars. This pass keeps
those new fields scoped to the active Arsenal popup. Opening the Station sets
its active ID before syncing the client, and squad changes refresh open popups.
In the GSC simulator, connect and the first Gauntlet point refresh issue 102
client dvar writes, compared with 103 at the base commit `41ea9bc`. Opening
Arsenal then sends the new presentation fields. The 720p recapture keeps the
same layout and state labels as iteration 02 at the same scores.

## Iteration 04

The Nacht carryover run showed the `Hire Companion` label overlapping
`SQUAD FULL` at capacity. Shortening it to `Hire` gives the action and status
separate space. The fresh, mixed, and full Nacht captures at 1920×1080 are in
`~/Games/waw-zombies-dev/menu-hc/arsenal/iter-04/prototype-1080p/`.

## Iteration 05

Iteration 03 cleared the initial spawn overflow and accepted all seven
Companion hire and upgrade clicks on Nacht. The next map still overflowed
during restore. Connect, spawn, and Gauntlet restore now also defer the
existing Arsenal labels if the popup is closed. The matched 720p recapture
preserves the visual score and shows the shorter Hire label. On the same
simulated connect and point-refresh path, the write count drops from the
baseline's 103 to 81.

## Before and after

Both unedited captures use the mixed Der Riese fixture with 3,200 points and
two Companions. Fresh and mixed originals are in
`~/Games/waw-zombies-dev/menu-hc/baseline/factory/` and
`~/Games/waw-zombies-dev/menu-hc/arsenal/iter-05/`.

![Before the climb, mixed Der Riese Arsenal](arsenal-before.png)

![After the climb, same Der Riese fixture](arsenal-after.png)

## Verification

Both test and release builds passed the asset and symbol audits. The script
reference budget stayed at 497 of 499. The offline gate ran 1,396 tests, with
one PowerShell fingerprint test skipped because `pwsh` was unavailable. The
Companion menu tests verify that two clients share the capacity and see their
own upgrade rows and affordability.

The live `arsenal_station_buy` scenario verifies the real click path for the
Bowie prerequisite, melee and ordnance upgrades, a free melee swap, two
initial Portal Grenade charges, three special primary buys, and both denial
and purchase of a Cryo Cannon refill. Its supplemental frames show the
equipped PaP War Club, the focused `AMMO 2500` action and the `AMMO FULL`
state after purchase. Evidence is in `iter-05/live/` alongside the 720p set.

All 17 existing Arsenal-click scenarios passed. The Gauntlet carryover
scenario kept the squad and tiers through all three map transitions and
cleared them on a team wipe. The landing-smash and Der Riese Companion tier
scenarios passed on rerun after a missing combat target and a low SMG damage
sample, respectively. The regular War Club scenario still records both
known-red animation checks under #122. The run summaries are
`iter-05/live/regression.json` and `iter-05/live/arsenal-station-buy.json`.
