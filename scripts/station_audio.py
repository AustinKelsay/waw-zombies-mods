"""Original mono PCM for the four cabinet mechanisms, staged as 3D one-shots."""

from __future__ import annotations

import math
import random
import struct
from functools import cache
from pathlib import Path

RATE = 22050
ROOM_TONES = ("draft", "relay", "drip", "turbine")
# Outbound and return runs in seconds, measured from the start of the stroke.
# The press motor drives the rollers continuously while the sight band moves.
RUNS = {
    "perks": ((0.0, 0.60), (0.85, 1.25)),
    "class": ((0.0, 1.05), (1.30, 0.75)),
    "arsenal": ((0.0, 0.70), (0.95, 0.95)),
    "pap": ((0.0, 3.00),),
}


@cache
def render(name: str) -> bytes:
    """Build each stroke from a speed envelope, filtered friction and resonant impacts."""
    runs = RUNS.get(name, ())
    end = sum(runs[-1]) if runs else 0
    if name in ROOM_TONES:
        end = 3.0
    samples = [0.0] * round((end + 0.24) * RATE)
    rng = random.Random(name)

    def contact(start: float, strength: float, pitch: float) -> None:
        # Short body resonance and two inharmonic, faster-decaying metal partials.
        offset = round(start * RATE)
        for i in range(min(len(samples) - offset, round(0.20 * RATE))):
            t = i / RATE
            phase = math.tau * t * pitch
            body = math.sin(phase) * math.exp(-42 * t)
            ring = (0.58 * math.sin(phase * 3.17) + 0.33 * math.sin(phase * 6.41)) * math.exp(-63 * t)
            attack = rng.uniform(-1, 1) * math.exp(-270 * t)
            samples[offset + i] += strength * min(t * 1600, 1) * (body + ring + attack)

    if name in ROOM_TONES:
        # Short spatial accents with a soft tail. The attack is deliberately
        # slower and quieter than the transaction sounds.
        air = low = phase = 0.0
        for i in range(3 * RATE):
            t = i / RATE
            envelope = math.sin(math.pi * t / 3) ** 2
            air += 0.19 * (rng.uniform(-1, 1) - air)
            low += 0.04 * (air - low)
            if name == "draft":
                # Air whistling through the bunker's bent louvers.
                phase += math.tau * (284 + 14 * envelope + 3 * math.sin(t * 7)) / RATE
                voice = 0.34 * low + 0.06 * air + 0.022 * math.sin(phase + low)
            elif name == "relay":
                phase = math.tau * 100 * t
                voice = (0.055 * math.sin(phase) + 0.032 * math.sin(phase * 3)
                         + 0.035 * air) * (0.78 + 0.22 * math.sin(t * 17))
            elif name == "drip":
                voice = 0.22 * low + 0.035 * air
            else:
                phase += math.tau * (75 + 17 * envelope) / RATE
                voice = (0.065 * math.sin(phase) + 0.05 * math.sin(phase * 2.03)
                         + 0.19 * low) * (0.8 + 0.2 * math.sin(phase / 11))
            samples[i] = envelope * voice
        if name == "drip":
            for offset, pitch in ((0.47, 536), (1.29, 720), (1.44, 862), (2.32, 612)):
                for i in range(RATE // 3):
                    t = i / RATE
                    ring = math.sin(math.tau * pitch * t * (1 + 1.4 * t))
                    samples[round(offset * RATE) + i] += 0.17 * ring * min(t * 320, 1) * math.exp(-24 * t)
        elif name == "relay":
            contact(0.50, 0.11, 380)
            contact(0.56, 0.08, 640)
            contact(2.35, 0.09, 267)
        elif name == "turbine":
            for i in range(7):
                contact(0.48 + i * 0.33, 0.045, 115)
    if name == "latch":
        contact(0, 0.28, 191)
        contact(0.042, 0.16, 318)
    for index, (start, duration) in enumerate(runs):
        offset = round(start * RATE)
        contact(start, 0.15 if index else 0.22, 245 + 49 * index)
        phase = low = high = 0.0
        for i in range(round(duration * RATE)):
            t = i / RATE
            speed = min(1, t / (0.35 if name == "pap" else 0.15),
                        (duration - t) / (0.75 if name == "pap" else 0.25))
            noise = rng.uniform(-1, 1)
            low += 0.08 * (noise - low)
            high += 0.55 * (noise - high)
            friction = high - low
            phase += math.tau * (0.32 + 0.68 * speed) / RATE
            if name == "perks":
                # A valve vents under pressure, then refills with a softer rush.
                voice = (0.41 if not index else 0.20) * friction + 0.20 * low
                voice += 0.035 * math.sin(phase * 540 + 12 * low)
            elif name == "class":
                # A light toothed carriage running on brass rails.
                voice = 0.13 * friction + 0.055 * math.sin(phase * 356) + 0.034 * math.sin(phase * 712)
            elif name == "arsenal":
                voice = 0.33 * low + 0.09 * math.sin(phase * 127 + 0.48 * math.sin(phase * 7))
            else:
                voice = (0.13 * math.sin(phase * 69) + 0.08 * math.sin(phase * 138) +
                         0.035 * math.sin(phase * 345) + 0.24 * low) * (0.8 + 0.2 * math.sin(phase * 8))
            samples[offset + i] += speed * voice
        if name in ("class", "arsenal", "pap"):
            teeth = {"class": 13, "arsenal": 5, "pap": 16}[name]
            for tooth in range(1, teeth):
                # Even spacing on the wheel gives longer gaps near both stops.
                frac = math.acos(1 - 2 * tooth / teeth) / math.pi
                contact(start + duration * frac, 0.075 if name == "class" else 0.13,
                        (570 if name == "class" else 163) + rng.uniform(-12, 12))
        if index == 0 and len(runs) > 1:
            contact(start + duration, 0.28, 302)
    pcm = struct.pack(f"<{len(samples)}h", *(round(v * 32767) for v in samples))
    return _streamed_pcm(pcm)


def _streamed_pcm(pcm: bytes) -> bytes:
    """WaW 1.7 requires a PRIV/SNDS descriptor before the PCM samples."""
    fmt = struct.pack("<HHIIHH", 1, 1, RATE, RATE * 2, 2, 16)
    # Version 5, sample rate, channels, frames and data bytes, padded to
    # the 2044-byte descriptor used by the engine's mono PCM streams.
    descriptor = struct.pack("<4s5I", b"SNDS", 5, RATE, 1, len(pcm) // 2, len(pcm)).ljust(2044, b"\0")
    body = b"WAVE"
    for tag, payload in ((b"fmt ", fmt), (b"PRIV", descriptor), (b"data", pcm)):
        body += struct.pack("<4sI", tag, len(payload)) + payload
    return b"RIFF" + struct.pack("<I", len(body)) + body


def stage(stage_dir: Path) -> None:
    directory = stage_dir / "sound" / "bz_stations"
    directory.mkdir(parents=True, exist_ok=True)
    for name in (*RUNS, "latch", *ROOM_TONES):
        (directory / f"{name}.wav").write_bytes(render(name))
