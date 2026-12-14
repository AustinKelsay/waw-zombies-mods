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

from scripts import generate_bz_weapon_models, station_audio, streamed_wav


class StationAudioTests(unittest.TestCase):
    def test_reader_clicks_land_on_the_two_survey_pins_in_both_directions(self):
        pins = [u for u, _ in generate_bz_weapon_models._CHART_PINS[1:]]
        times = station_audio.reader_times()
        self.assertEqual(len(times), 4)
        self.assertEqual(sorted(times), list(times))
        for t, pin in zip(times, pins + pins[::-1]):
            returning = t > 1.3
            start, duration = station_audio.RUNS["class"][int(returning)]
            rise, fall = (0.20, 0.30) if returning else (0.15, 0.20)
            elapsed = t - start
            # Integrate the mover's velocity independently of the cue scheduler.
            speed = [min(1, (i + 0.5) / (1000 * rise), (duration - (i + 0.5) / 1000) / fall)
                     for i in range(round(duration * 1000))]
            fraction = sum(speed[:round(elapsed * 1000)]) / sum(speed)
            position = 17.2 * (fraction - 0.5) * (-1 if returning else 1)
            self.assertAlmostEqual(position, 19.6 * (pin - 0.5), delta=0.02)

    def test_perk_stream_reaches_the_drain_during_the_piston_hold(self):
        with wave.open(io.BytesIO(station_audio.render("perks"))) as stream:
            pcm = array("h", stream.readframes(stream.getnframes()))
        if sys.byteorder == "big":
            pcm.byteswap()
        # The old motor and impact have faded in this gap, before refill at 0.85.
        for ms in range(690, 810, 30):
            segment = pcm[round(ms * stream.getframerate() / 1000):round((ms + 30) * stream.getframerate() / 1000)]
            self.assertGreater(math.sqrt(sum(s * s for s in segment) / len(segment)), 210, ms)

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
