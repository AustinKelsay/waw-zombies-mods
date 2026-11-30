"""Shared Hellhound lane and Acid/Cryo shot geometry for the client visual scenarios (TH-T6, #143).

Everything is calibrated on plebdev-ultra at 1280x720; regions are fractions of the client
area so a client with another window size maps onto the same part of the view.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from waw_harness import oracles
from waw_harness.capture import Image

GAIT_FRAMES = 9
GAIT_INTERVAL_S = 0.21  # >= 200 ms between frames
# HUD intro text and the round splash fade out before this; they would sit in the background frame.
INTRO_S = 14.0

ELEMENTS = {"acid": "bz_acid_sprayer", "cryo": "bz_cryo_cannon"}
ELEMENT_EVENT = {"acid": "ELEM_ACID_PUDDLE", "cryo": "ELEM_CRYO_FREEZE"}
FX_SHOTS = 3
FX_FRAMES_PER_SHOT = 3
FX_CLEAR_S = 9.0  # an acid puddle and its glow are gone after this


@dataclass(frozen=True)
class GaitLane:
    """A dog running right to left or left to right across a static camera, beside no furniture."""

    camera: tuple[int, int, int, int, int]  # x y z yaw pitch
    observer_camera: tuple[int, int, int, int, int]  # second player: same lane, out of the first one's view
    start: tuple[int, int, int, int]  # x y z yaw
    goal: tuple[int, int, int]
    region: tuple[float, float, float, float]  # left of the viewmodel, above the HUD
    glide_goal: tuple[int, int, int]
    glide_ms: int

    def spawn_command(self) -> str:
        return "spawn_dog_at {} {} {} {} {} {} {}".format(*self.start, *self.goal)

    def glide_command(self) -> str:
        return "glide_dog_model {} {} {} {} {} {} {} {}".format(*self.start, *self.glide_goal, self.glide_ms)


# Der Riese courtyard: lit floor and a plain iron wall behind the dog, stations out of the way.
FACTORY_LANE = GaitLane(
    camera=(-40, -370, 1, 0, 6), observer_camera=(-40, -430, 1, 8, 6), start=(140, -190, 1, 270), goal=(140, -640, 1),
    region=(0.0, 0.306, 0.578, 0.555), glide_goal=(140, -460, 1), glide_ms=1900,
)
# Shot target: the mainframe stairs from the open courtyard floor.
FX_STAND = (-40, -260, 1)
FX_TARGET = (-40, 60, 40)
FX_REGION = (0.35, 0.25, 0.18, 0.30)  # blast, above and left of a recoiling viewmodel


def pixel_region(fractions: tuple[float, float, float, float], width: int, height: int) -> tuple[int, int, int, int]:
    x, y, w, h = fractions
    return round(x * width), round(y * height), round(w * width), round(h * height)


def region_for(fractions: tuple[float, float, float, float], image: Image) -> tuple[int, int, int, int]:
    return pixel_region(fractions, image.width, image.height)


def yaw_to(origin: tuple[int, int, int], target: tuple[int, int, int]) -> int:
    return round(math.degrees(math.atan2(target[1] - origin[1], target[0] - origin[0])))


def grade_gait(frames: list[tuple[float, Image]], background: Image, lane: GaitLane = FACTORY_LANE) -> oracles.GaitCheck:
    return oracles.hellhound_gait_check(frames, background, region_for(lane.region, background))


def peak_fx_frame(element: str, baseline: Image, frames: list[Image]) -> Image:
    return oracles.fx_peak(element, baseline, frames, region_for(FX_REGION, baseline))


def grade_fx(element: str, host: tuple[Image, Image], client: tuple[Image, Image]) -> oracles.FxCheck:
    return oracles.elemental_fx_check(
        element, host, client, host_region=region_for(FX_REGION, host[0]), client_region=region_for(FX_REGION, client[0]),
    )
