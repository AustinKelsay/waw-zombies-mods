"""Original mono PCM for the cabinets and their rooms, staged as spatial one-shots."""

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
    "arsenal": ((0.0, 0.65), (1.15, 0.95)),
    "pap": ((0.0, 3.00),),
}


def _crossing(fraction: float, duration: float, rise: float, fall: float) -> float:
    """Invert the GSC MoveTo/RotateRoll speed ramp at a mechanical contact."""
    distance = fraction * (duration - 0.5 * (rise + fall))
    if distance < rise * 0.5:
        return math.sqrt(2 * rise * distance)
    remaining = duration - 0.5 * (rise + fall) - distance
    if remaining < fall * 0.5:
        return duration - math.sqrt(2 * fall * remaining)
    return distance + rise * 0.5


def reader_times() -> tuple[float, ...]:
    """Both passes over the brass stops, in the order the pins are reached."""
    stops = [0.5 + (u - 0.5) * 19.6 / 17.2 for u in (0.20, 0.755)]
    (out, forward), (back, reverse) = RUNS["class"]
    return tuple([out + _crossing(u, forward, 0.15, 0.20) for u in stops] +
                 [back + _crossing(1 - u, reverse, 0.20, 0.30) for u in reversed(stops)])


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
        air = low = phase = rotor = 0.0
        for i in range(3 * RATE):
            t = i / RATE
            envelope = math.sin(math.pi * t / 3) ** 2
            air += 0.19 * (rng.uniform(-1, 1) - air)
            low += 0.04 * (air - low)
            if name == "draft":
                # Air whistling through the bunker's bent louvers.
                phase += math.tau * (284 + 14 * envelope + 3 * math.sin(t * 7)) / RATE
                # Four blades pass twice around in three seconds. Match
                # the speed ramps of the grille motor.
                speed = min(1, t / 0.8, (3 - t) / 1.4)
                rotor += math.tau * 8 * speed / (1.9 * RATE)
                voice = (0.36 * low + 0.074 * air + 0.022 * math.sin(phase + low)) * (1 + 0.23 * math.sin(rotor))
            elif name == "relay":
                phase = math.tau * 100 * t
                voice = (0.055 * math.sin(phase) + 0.032 * math.sin(phase * 3)
                         + 0.035 * air) * (0.78 + 0.22 * math.sin(t * 17))
                # Leave only a weak hum through the brownout.
                if 0.50 <= t < 2.35:
                    voice *= 0.32 + 0.68 * math.exp(-19 * abs(t - 0.65))
            elif name == "drip":
                voice = 0.22 * low + 0.035 * air
            else:
                phase += math.tau * (75 + 17 * envelope) / RATE
                voice = (0.065 * math.sin(phase) + 0.05 * math.sin(phase * 2.03)
                         + 0.19 * low) * (0.8 + 0.2 * math.sin(phase / 11))
                release = max(0.0, min(1.0, (t - 1.15) / 0.06, (2.10 - t) / 0.62))
                voice += 0.21 * release * (air - low)
            samples[i] = envelope * voice
        if name == "drip":
            # Three arrivals at the lip of the funnel. The short second
            # partial belongs to the same droplet as the rising bubble tone.
            for offset, pitch in ((0.45, 536), (1.35, 720), (2.40, 612)):
                for i in range(RATE // 3):
                    t = i / RATE
                    ring = math.sin(math.tau * pitch * t * (1 + 1.4 * t))
                    metal = 0.055 * math.sin(math.tau * 1428 * t) * math.exp(-59 * t)
                    samples[round(offset * RATE) + i] += (0.17 * ring * math.exp(-24 * t) + metal) * min(t * 320, 1)
        elif name == "relay":
            contact(0.50, 0.11, 380)
            contact(0.65, 0.08, 640)
            contact(2.45, 0.09, 267)
        elif name == "turbine":
            # A short dwell at pressure separates the outward and return
            # runs. Leave room for the hiss while the wheel is still.
            for start, duration in ((0, 1.15), (1.55, 1.10)):
                for phase in (0.21, 0.48, 0.73, 0.99):
                    contact(start + duration * phase, 0.048, rng.uniform(107, 123))
            contact(2.95, 0.062, 178)
    if name == "latch":
        contact(0, 0.28, 191)
        contact(0.042, 0.16, 318)
    elif name == "clink":
        # The tray hits the stop, then the bottles rock against the metal
        # lip. Two slightly different pitches beat as the glass rings down.
        contact(0, 0.24, 166)
        for start, pitch, gain in ((0.009, 1174, 0.14), (0.023, 1191, 0.09), (0.083, 1174, 0.047)):
            offset = round(start * RATE)
            # Fade to silence just before the end of the 240 ms stream.
            length = round(0.225 * RATE) - offset
            for i in range(length):
                t = i / RATE
                phase = math.tau * pitch * t
                ring = math.sin(phase) + 0.44 * math.sin(phase * 2.69) * math.exp(-26 * t)
                envelope = min(1, t * 1100, (length - i) / (0.02 * RATE))
                samples[offset + i] += gain * ring * math.exp(-23 * t) * envelope
    for index, (start, duration) in enumerate(runs):
        offset = round(start * RATE)
        contact(start, 0.15 if index else 0.22, 245 + 49 * index)
        phase = low = high = wheel = 0.0
        ramp_up, ramp_down = ((0.35, 0.75) if name == "pap" else
                              (0.20, 0.30) if index else (0.15, 0.20))
        for i in range(round(duration * RATE)):
            t = i / RATE
            speed = min(1, t / ramp_up, (duration - t) / ramp_down)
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
                # Three turns of the flywheel. Each of its six blades
                # passes the grille once per revolution, even while braking.
                wheel += math.tau * 3 * speed / ((duration - 0.5 * (ramp_up + ramp_down)) * RATE)
                air = (0.18 + 0.10 * math.sin(6 * wheel)) * low
                bearing = 0.031 * math.sin(54 * wheel + 0.35 * math.sin(wheel))
                voice = (0.13 * math.sin(phase * 69) + 0.08 * math.sin(phase * 138) +
                         0.035 * math.sin(phase * 345) + air + bearing) * (0.86 + 0.14 * math.sin(6 * wheel))
            samples[offset + i] += speed * voice
        if name in ("class", "arsenal", "pap"):
            teeth = {"class": 13, "arsenal": 5, "pap": 16}[name]
            for tooth in range(1, teeth):
                # Even spacing on the wheel gives longer gaps near both stops.
                at = _crossing(tooth / teeth, duration, ramp_up, ramp_down)
                contact(start + at, 0.075 if name == "class" else 0.13,
                        (570 if name == "class" else 163) + rng.uniform(-12, 12))
        if index == 0 and len(runs) > 1:
            contact(start + duration, 0.28, 302)
    # The secondary mechanisms land independently of the main carriage.
    # Bake their contacts into the same spatial stream to preserve voice slots.
    if name == "perks":
        contact(0.45, 0.10, 810)
        contact(0.55, 0.13, 412)
        # The stream reaches the drain at 0.60 and cuts off at 1.25.
        # Brief, overlapping chirps give the splash a liquid texture.
        t = 0.60
        while t < 1.25:
            phase = 0.0
            pitch, gain = rng.uniform(410, 1060), rng.uniform(0.024, 0.073)
            for i in range(round(0.095 * RATE)):
                age = i / RATE
                phase += math.tau * pitch * (1 + 4 * age) / RATE
                bubble = math.sin(phase) + 0.16 * math.sin(2.11 * phase)
                samples[round(t * RATE) + i] += gain * bubble * min(1, age * 900) * math.exp(-54 * age)
            t += rng.uniform(0.007, 0.031)
        contact(1.35, 0.12, 518)
        contact(2.05, 0.13, 260)
    elif name == "class":
        contact(0.55, 0.18, 432)
        contact(0.70, 0.12, 681)
        for at, pitch in zip(reader_times(), (943, 1257, 1257, 943)):
            contact(at, 0.12 if at < 1.30 else 0.078, pitch)
    elif name == "arsenal":
        contact(0.65, 0.23, 145)
        # The keys rebound against the stop in quick succession.
        for i, pitch in enumerate((612, 756, 834)):
            contact(0.68 + 0.032 * i, 0.11 - 0.016 * i, pitch)
        contact(0.90, 0.12, 248)
        contact(2.05, 0.13, 156)
        contact(2.10, 0.14, 107)
    elif name == "pap":
        contact(0.85, 0.26, 104)
        contact(1.60, 0.18, 167)
        contact(2.65, 0.18, 203)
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
    for name in (*RUNS, "latch", "clink", *ROOM_TONES):
        (directory / f"{name}.wav").write_bytes(render(name))
