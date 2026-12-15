# Golden OCR corpus (#289, 2026-12-10)

Real rendered frames from the recorded #289 takes, cut into the OCR bands that
`scripts/waw_harness/playerbot_ocr.py` reads. `labels.json` is the ground truth; the gate is
`tests/test_playerbot_ocr_corpus.py`.

## Provenance

* 65 frames: `integration.mp4` frames at 10 s intervals (frame index `200 * k`, 20 fps) from 12 takes
  (take 5, 6, 7, 8, 9, 10, 11, 13, 1b, 2r, 3, 4). Each entry names its take directory and frame index.
* 32 frames: full-frame captures (`wall-cue-*`, `wall-after-press-*`, `wall-bought-*`, `station-*`,
  `repair-capture-*`, `loss-*`, `recovery-*`) under the same recordings root.

The bands are cut by `scripts/build_playerbot_ocr_corpus.py` (exact frames, no resampling):

    python3 scripts/build_playerbot_ocr_corpus.py --recordings ~/Games/waw-zombies-dev/playerbot-recordings

The 12 combined prompts include `take21-wall-cue-4` from the first resupply trip.
A bright window behind the ammo price makes the whole-line OCR unreliable on that capture.
The reader can recheck the final digits against their shadows in the same crop.

## Labels

Each label was read by eye from the rendered crops. `prompt` values:

| label | rendered text | reader result |
|---|---|---|
| `kar98k:gun` | `Press & hold F or O to buy Kar98k [Cost: 200]` | `kar98k:gun` (a press is allowed) |
| `station:perk` | `Hold F or O to open the Specialty Perk Station` | `station:perk` (a Station prompt vetoes Use) |
| `wall:combined` | `For Weapon [Cost: 200], For Ammo [Cost: 100]` | `wall:combined` (both prices required, only eligible for `kar98k:ammo` with confirmed ownership, a fresh sample of the equipped Kar98k showing low ammo and at least 100 points on this frame) |
| `other:door` | `Press & hold F or O to Open Door [Cost: 1000]` | `unknown` (abstain) |
| `menu` | a Station panel covers the prompt band | `none` or `unknown`, never a canonical prompt |
| `none` | no prompt text | `none` |

`panel_open` is true when `SPECIALTY PERK STATION` is in the header. `score`, `weapon`, `clip` and
`reserve` are `null` where a panel or a blur hides the HUD. Digits are labelled only where legible.

## Coverage and gaps

Covered: normal spawn gameplay, bright walls and windows (take 13 and take 9), the Kar98k buy prompt,
the Station prompt, an open Station panel (take 10), a bright white flash (take 5), the repair window (take 8),
HUD values from 300 to 2440 points and clip/reserve values from 0 to 4 and 0 to 50.

This corpus contains no Carbine prompt or verified game-over screen. The `loss-*` captures
show gameplay with the HUD hidden. The repair window frames in this set read `none`.
The complete barrier prompt and Station panel checks have separate fixtures and tests
in `tests/fixtures/playerbot_panel/` and `tests/test_playerbot_ocr.py`.

## Gate

The gate requires every combined offer to match and rejects any incorrect actionable label.
Clip and reserve accuracy is informational. The shop uses the equipped gun's engine sample
for ammo counts during a refill.
