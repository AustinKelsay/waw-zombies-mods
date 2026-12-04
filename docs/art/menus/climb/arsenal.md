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

## Round 2

Arsenal-only scores use the matched fresh and mixed Der Riese captures at
1280×720. Categories follow rubric order. Evidence lives under
`~/Games/waw-zombies-dev/menu-hc/arsenal-r2/`.

| Capture set | Theme | Structure | Layout | State | Readability | Total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Integration baseline | 9 | 7 | 6 | 7 | 8 | 37/50 |
| Iteration 01 | 9 | 7 | 8 | 7 | 8 | 39/50 |
| Iteration 02 | 9 | 9 | 7 | 8 | 8 | 41/50 |
| Iteration 03 | 9 | 9 | 9 | 8 | 9 | 44/50 |
| Iteration 04 | 9 | 9 | 9 | 9 | 9 | 45/50 |
| Iteration 05 | 9 | 10 | 9 | 9 | 9 | 46/50 |
| Iteration 06 | 9 | 10 | 10 | 9 | 9 | 47/50 |
| Iteration 07 | 9 | 10 | 10 | 10 | 9 | 48/50 |

The integration baseline preserves the amber steel plate, but section rails
sit against the purchase rows. The mixed squad shelf makes Hire look like a
fourth slot, and the footer leaves the method for refilling a weapon unclear.
The fresh and mixed text stays legible at native size.

Iteration 01 keeps the amber plate and creates a visible gutter below each
section rail and between adjacent rows. The long Multi-Crossbow, Blade
Boomerang and Portal Grenade labels clear their aligned right-hand states.
The empty squad slots and ammo wording are still the same in both fixtures.

Iteration 02 places shared capacity above three equal owner slots and puts
Hire on its own full-width row. The fresh capture shows quiet, explicitly empty
slots. In the mixed crop, Takeo's `Next: WONDER` touches `NEED 10000` on the
shared baseline, and the old footer meets the bottom of Hire. Keep the
structure and give those fields separate vertical space.

Iteration 03 puts each price or limit on the same right-aligned bottom
baseline. The mixed crop gives both `Next: WONDER` and `NEED 10000` room at
720p. The fresh crop keeps all three empty slots the same size, and both
states have a clean gap between Hire and the feedback footer.

Iteration 04 tells players to select a weapon row with an ammo price. The
default footer fits on both maps. The mixed Der Riese and Nacht captures
keep Blade Boomerang marked `OWNED`, keep Portal Grenade's charge count
clear of its name, and distinguish the affordable Rifle-to-SMG action
from the short-balance LMG-to-Wonder action.

Iteration 04 was reviewed on Der Riese and Nacht at 1280×720 and
1920×1080. The frontend tour timed out after the iteration 04 720p Station frames,
so the published contact sheets use the Station-only capture path. The
Nacht carryover scenario shows three owned Companions and one player. The
full-capacity capture shows `MAXED`, a focused upgrade and `SQUAD FULL`.

Iteration 05 labels the separate action `Hire Rifle Companion`. The
mixed crop now reads as a hire even when the status says `NEED 5000`.
The fresh capture keeps the same action and price alignment.

Iteration 06 matches the weapon rows' 13-unit gap between title and effect
baselines on the Companion cards. At 720p, the mixed capture shows a clear
gap between `Nikolai: RIFLE` and `Next: SMG` without crowding either price.

Iteration 07 adds a muted `Hire below` hint to each empty slot. The fresh
and mixed Der Riese crops show the hint, title-to-tier spacing and Hire
action together at 720p without overlap. The final capture and Station
contact sheet are in `iter-07/`.

The final test build and seven focused offline menu tests passed. The
source comparison matched all 24 literal names and 17 response tokens.
The cross-file GSC reference count is 497 of 499. The full offline gate
passed at iteration 04 with 1,399 tests and one skip. Extended final live
verification was deferred to the integrated branch.
