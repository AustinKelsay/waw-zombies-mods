# Player Bot recorder fixture (#224)

`diagnostic-v1/` is a compact, checkout-local **scripted diagnostic**, not
a human reference or an eligible route. It was exported from the passing
2026-12-07 leased Enhanced Nacht recorder check on plebdev-ultra using the
measured calibration for build
`ac9331d4d70b708f3d0329e0d17cc81eb0069bc576b2f88ed8d624b0794b9439`.
See `fixture.json` for the authoritative complete build ID, calibration
SHA-256, frame timestamps/digests, labels, input digest and fixture digest.

Full recording (115 MiB, retrieved locally on the rig, not in /tmp):

```
~/Games/waw-zombies-dev/playerbot-recordings/diagnostic-20261207T123142Z-868249-5b31ccde2296
```

Raw archive digest:
`ca7fda095ba359f48081e14dbf6efbabecedf50e04fe1bd4bda45e433b61b8f2`.

The live game produced 50 full 1280x720 frames in about 10 seconds; capture
brackets were 79–111 ms. The independent game dispatch journal agreed with
both relative navigation steps and all six key/button edges. Independent
world samples observed yaw -180 → 172 → -180; no target tracking or firing
was used. The four representative frames are the initial game, the turned
static scene, the restored fixed window scene near the ordinary Use hold
(no repair prompt/success claimed), and the final HUD score. The latter
shows 500 points, corroborated by the independent world sample. The
diagnostic does not earn income or traverse HELP, so no score transition or
route success is claimed. The negative labels were added in offline review.

Verify the full recording on the rig (includes private independent observer
evidence and measured calibration), or inspect the compact fixture offline.
The offline fixture deliberately excludes private observer telemetry.

```sh
python3 scripts/record_playerbot.py validate \
  "$HOME/Games/waw-zombies-dev/playerbot-recordings/diagnostic-20261207T123142Z-868249-5b31ccde2296" --diagnostic
python3 -m unittest discover -s tests -p 'test_playerbot_recorder.py' -v
```

#225 supplies the separately labelled, actually human reference, not this
scripted example.
