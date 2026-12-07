# #251 — Solo terminal evidence

These unmodified client images come from the retained failed Sol take
`agent-reference-20261207T143045Z-aa1` (#225 comment 7485442869):

| Fixture | Frame | SHA-256 |
|---|---:|---|
| before_game_over.png | 1131 | 948ba4102f39db4ca44efd5de2337f3831b5f7e1d19c08bb03c7b26640da071f |
| game_over.png (held-out positive) | 1133 | 492b3a44355051cc39ee922d06e9bc174627c8c6a5610aa1ceb10a173fdbc5fd |

The title's luminance-stroke exemplar in `playerbot_terminal.py` was derived
from frame 1134 (SHA-256
`8d5ed277d1b7b1d1b25b49d98b89c38002556b7fe763382b1516dc7a2505b53c`).
Frame 1132 has a very faint title that does not meet the conservative contrast
threshold. Frame 1133 is the first independently recognized frame; both it and
1134 visibly contain GAME OVER / You Survived 1 Round. This is a stock
16:9 title recognizer, not general OCR or a claim of calibration on other modes
or UI layouts. Same-epoch END_GAME and recent atomic Solo attribution are
required even for a matching image. The recorder also forwards fresh console
observations during the existing bridge ACK wait. A frame that precedes log
arrival is supported only at the later observation time, and the actual bridge
exception is journaled separately from rig cleanup. Failed replay retains
confirmed trailing cleanup releases without accepting unjournaled gameplay.

## Replay the archived failure (offline, no rig lease)

From the repository, on a machine with the preserved take:

```sh
take="$HOME/Games/waw-zombies-dev/playerbot-recordings/agent-reference-20261207T143045Z-aa1"
sha256sum -c "$take.tar.sha256"
python3 scripts/grade_playerbot.py "$take/observer/attempt.json" --expect rig_failed --reason rig_failure
for i in 1 2 3; do
    python3 scripts/record_playerbot.py review-failure "$take" "/tmp/playerbot-251-review-$i"
    python3 scripts/grade_playerbot.py "/tmp/playerbot-251-review-$i/attempt.json" --expect player_died --reason player_died
    sha256sum "/tmp/playerbot-251-review-$i"/{attempt.json,events.jsonl}
done
```

The separate failure review verifies the entire route seal; it never validates
or exports the take as a completed reference and never changes the raw files.
The archive SHA-256 is
`206fcbf1eefb38bc0aaa8bf51191d1e83c870d9df84029ff77dfff0c11811673`.
Sealed route digest:
`17078c75847cddaa559b6f360d66591aa1d8a9cd296ba36586b3dbf20d0f8585`.
Unchanged annotation SHA-256:
`9777cd449fb2e3eba4dbef0c59a8782587f5d534e731942038e8db5df1bd758f`.

| Evidence | Attempt-relative ms |
|---|---:|
| Atomic alive Solo sample (WaveTest, seq 284) | 226172.529 |
| END_GAME, console.log:1854852 (Nacht, READY epoch console.log:1573501) | 226381.019 |
| First recognized GAME OVER, frame 1133 midpoint | 226749.370 |
| Frame 1133 capture completed (supported death time) | 226793.814 |
| Previously annotated GAME OVER, frame 1134 midpoint | 226947.748 |
| Missing ACK 285 / terminal rig failure | 227120.030 |

All three reviewed verdicts: `player_died/player_died` at 226793.814 ms;
original verdict: `rig_failed/rig_failure` at 227120.030339 ms. Both are
ineligible (`unknown_settings`). The missing ACK and incomplete audit remain
recorded. The reviewed events SHA-256 is
`985d0dade88f59a7851fd1588d8c300b08e11f4377f6a601e4f91ea597b3dcd5`;
reviewed attempt SHA-256 is
`046aca40973415cf27195d44bdb71a9e0a628b72098d223ced9bffc0c6a5f068`
for all three runs.
