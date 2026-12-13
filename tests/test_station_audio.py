"""Station one-shots must be audible, streamable, and matched to their strokes."""

from array import array
import csv
import io
import math
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import wave

from scripts import station_audio, streamed_wav


class StationAudioTests(unittest.TestCase):
    def test_three_water_impacts_are_separated_by_quiet_falls(self):
        with wave.open(io.BytesIO(station_audio.render("drip")), "rb") as stream:
            rate = stream.getframerate()
            pcm = array("h", stream.readframes(stream.getnframes()))
        if sys.byteorder == "big":
            pcm.byteswap()
        # One peak per visible fall, even when the secondary resonance is present.
        peaks = []
        for window in range(0, 300, 5):
            start, end = round(rate * window / 100), round(rate * (window + 5) / 100)
            if max(map(abs, pcm[start:end])) > 4200:
                peaks.append(window)
        self.assertEqual(peaks, [45, 135, 240])

    def test_ordinary_pcm_without_the_engine_descriptor_fails_the_build_audit(self):
        ordinary = station_audio.render("latch").replace(b"PRIV", b"JUNK", 1)
        self.assertEqual(streamed_wav.streamed_wav_problems(ordinary), ["missing PRIV chunk before data"])

    def test_all_aliases_ship_with_distinct_localized_one_shots(self):
        mod = Path(__file__).resolve().parents[1] / "mod"
        self.assertIn("sound,bz_stations,,all_sp", (mod / "mod.csv").read_text().splitlines())
        with (mod / "soundaliases/bz_stations.csv").open(newline="") as data:
            aliases = list(csv.DictReader(data))
        lengths = {"perks": 2.10, "class": 2.05, "arsenal": 2.10, "pap": 3.0, "latch": 0, "clink": 0}
        lengths.update(dict.fromkeys(("draft", "relay", "drip", "turbine"), 3.0))
        self.assertCountEqual([a["name"] for a in aliases], ["bz_station_" + k for k in lengths])
        with tempfile.TemporaryDirectory() as tmp:
            station_audio.stage(Path(tmp))
            waves = set()
            for alias in aliases:
                name = alias["name"].removeprefix("bz_station_")
                with self.subTest(name=name):
                    self.assertEqual((alias["spatialized"], alias["type"]), ("3d", "streamed"))
                    self.assertLess(int(alias["dist_min"]), int(alias["dist_max"]))
                    data = (Path(tmp) / "sound" / alias["file"].replace("\\", "/")).read_bytes()
                    waves.add(data)
                    self.assertEqual(streamed_wav.streamed_wav_problems(data), [])
                    with wave.open(io.BytesIO(data)) as stream:
                        self.assertEqual(stream.getparams()[:3], (1, 2, 22050))
                        count = stream.getnframes()
                        self.assertAlmostEqual(count / 22050, lengths[name] + 0.24, places=4)
                        samples = array("h", stream.readframes(count))
                    descriptor = struct.unpack_from("<4sI4s5I", data, 36)
                    self.assertEqual(descriptor, (b"PRIV", 2044, b"SNDS", 5, 22050, 1, count, 2 * count))
                    if sys.byteorder == "big":
                        samples.byteswap()
                    self.assertEqual(len(samples), count)
                    self.assertLess(max(map(abs, samples)), 32767)
                    self.assertGreater(math.sqrt(sum(s * s for s in samples) / count), 250)
                    self.assertLessEqual(max(map(abs, samples[-100:])), 3)
            self.assertEqual(len(waves), len(lengths))
