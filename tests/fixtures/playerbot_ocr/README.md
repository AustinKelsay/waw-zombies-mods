# Golden OCR corpus (#289, 2026-12-10)

Real rendered frames from the recorded #289 takes, cut into the OCR bands that
`scripts/waw_harness/playerbot_ocr.py` reads. `labels.json` is the ground truth; the gate is
`tests/test_playerbot_ocr_corpus.py`.

## Provenance

* 65 frames: `integration.mp4` frames at 10 s intervals (frame index `200 * k`, 20 fps) from 12 takes
  (take 5, 6, 7, 8, 9, 10, 11, 13, 1b, 2r, 3, 4). Each entry names its take directory and frame index.
* 31 frames: full-frame captures (`wall-cue-*`, `wall-after-press-*`, `wall-bought-*`, `station-*`,
  `repair-capture-*`, `loss-*`, `recovery-*`) under the same recordings root.

The bands are cut by `scripts/build_playerbot_ocr_corpus.py` (exact frames, no resampling):

    python3 scripts/build_playerbot_ocr_corpus.py --recordings ~/Games/waw-zombies-dev/playerbot-recordings

The committed crops are byte-identical to the 10 s frame grid they were labelled from.

## Labels

Each label was read by eye from the rendered crops. `prompt` values:

| label | rendered text | reader result |
|---|---|---|
| `kar98k:gun` | `Press & hold F or O to buy Kar98k [Cost: 200]` | `kar98k:gun` (a press is allowed) |
| `station:perk` | `Hold F or O to open the Specialty Perk Station` | `station:perk` (a Station prompt vetoes Use) |
| `wall:combined` | `For Weapon [Cost: 200], For Ammo [Cost: 100]` | `wall:combined` (the reader never presses it; the shop resolves it to `kar98k:ammo` only when the Kar98k is owned, low on ammo and the balance covers 100, and otherwise abstains) |
| `other:door` | `Press & hold F or O to Open Door [Cost: 1000]` | `unknown` (abstain) |
| `menu` | a Station panel covers the prompt band | `none` or `unknown`, never a canonical prompt |
| `none` | no prompt text | `none` |

`panel_open` is true when `SPECIALTY PERK STATION` is in the header. `score`, `weapon`, `clip` and
`reserve` are `null` where a panel or a blur hides the HUD. Digits are labelled only where legible.

## Coverage and gaps

Covered: normal spawn gameplay, bright walls and windows (take 13 and take 9), the Kar98k buy prompt,
the Station prompt, an open Station panel (take 10), a bright white flash (take 5), the repair window (take 8),
HUD values from 300 to 2440 points and clip/reserve values from 0 to 4 and 0 to 50.

Not covered: M1 Carbine (no Carbine prompt or name in the 289 takes), `board:repair` (no repair prompt was
ever captured: the repair window frames read `none`), and a verified game-over screen. The `loss-*` captures
show gameplay with the HUD hidden and are labelled `none` only.

## Result (2026-12-10, `tests/test_playerbot_ocr_corpus.py`)

See the PR for the accuracy table. Clip and reserve digits fall below the 90% gate, and the gate fails
for them until they are improved.
