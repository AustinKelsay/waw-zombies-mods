"""Author head-led, additive gestures for WaW's Companion animtree.

The converter subtracts a neutral stick skeleton. Only J_Spine4, J_Neck and J_Head
survive conversion. The breathing, hands and foot placement come from the running
player-body animation. No model or base animation is extracted to build these clips.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import struct

from generate_bz_weapon_models import BoneDef, MeshBuilder, Vec3, v_add, v_cross, v_dot, v_scale

BONES = ("J_SpineUpper", "J_Spine4", "J_Neck", "J_Head")
FPS = 30
IDENTITY = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))
# Local axes for a left turn, chin drop and ear tilt. A rotation about raw X
# tilts an alert soldier's head sideways. Project the upright axes into each
# joint's frame, averaged over a full stock idle on Nacht and Der Riese.
AXES = (
    ((.906, -.381, .045), (-.21, -.32, .87), (.32, .81, .38)),
    ((.772, -.618, .052), (-.30, -.29, .88), (.54, .70, .41)),
    ((.850, -.423, .260), (-.31, -.07, .92), (.38, .88, .21)),
)
# Delay in frames, share of the turn, pitch and tilt. The eyes lead the chest by 133 ms.
JOINTS = ((4, (.14, .10, .15)), (2, (.31, .34, .30)), (0, (.55, .56, .55)))


@dataclass(frozen=True)
class Clip:
    frames: int  # Intervals. The final sample is explicit, at rest.
    keys: tuple[tuple[int, float, float, float], ...]  # frame, yaw, pitch, cant in degrees
    side: int = 1


# Each scan has an attack, a distinct held action and a softer release. The quiet
# tail gives the shoulders time to catch up before the clip ends.
_SCANS = {
    # Lean in, listen, straighten slightly and look away.
    "radio": Clip(96, (
        (0, 0, 0, 0), (7, -1, 1, 0), (27, 18, -2, -3), (44, 21, -1, -5),
        (56, 18, 1, -2), (82, -1, 1, 0), (92, 0, 0, 0),
    )),
    # Check the doorway, look back, then take a second, wider look.
    "cells": Clip(96, (
        (0, 0, 0, 0), (12, 17, -2, 1), (24, 7, 1, 0), (39, 25, -3, 2),
        (54, 23, -1, 1), (75, -2, 2, 0), (92, 0, 0, 0),
    )),
    # Check the floor at the edge of the light before lifting the chin.
    "reel": Clip(96, (
        (0, 0, 0, 0), (16, 1, 11, 3), (27, 4, 10, 4), (48, 16, -2, 1),
        (58, 15, -1, 0), (78, 3, 1, -1), (92, 0, 0, 0),
    )),
    # One scalable glance follows the player. A separate branch can nod during the turn.
    "turn": Clip(54, (
        (0, 0, 0, 0), (15, 35, -1, 1), (28, 34, 0, 0), (47, -1, 0, 0), (50, 0, 0, 0),
    )),
}

CLIPS = {
    f"bz_watch_{name}_{side}": Clip(clip.frames, clip.keys, direction)
    for name, clip in _SCANS.items() for side, direction in (("left", 1), ("right", -1))
}
CLIPS["bz_watch_nod"] = Clip(42, (
    (0, 0, 0, 0), (7, 0, -3, 0), (17, 0, 12, -1), (27, 0, -1, 0), (38, 0, 0, 0),
))
CLIPS["bz_watch_fall"] = Clip(54, (
    (0, 0, 0, 0), (5, 0, -2, 1), (17, 0, 19, 2), (30, 0, 17, 1), (50, 0, 0, 0),
))


def sample(clip: Clip, frame: int) -> Vec3:
    """Zero velocity at each held beat. Mirror yaw and cant but keep the chin height."""
    if frame <= 0 or frame >= clip.keys[-1][0]:
        return 0., 0., 0.
    for a, b in zip(clip.keys, clip.keys[1:]):
        if frame <= b[0]:
            u = (frame - a[0]) / (b[0] - a[0])
            w = u * u * (3 - 2 * u)
            yaw, pitch, cant = (start + w * (end - start) for start, end in zip(a[1:], b[1:]))
            return yaw * clip.side, pitch, cant * clip.side
    raise AssertionError("Bad gesture timing")


def _rotate(v: Vec3, rotation: Vec3) -> Vec3:
    """Apply a rotation vector, measured in degrees, without interpolating matrix entries."""
    angle = math.hypot(*rotation)
    if angle < 1e-8:
        return v
    axis = v_scale(rotation, 1 / angle)
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return v_add(v_add(v_scale(v, c), v_scale(v_cross(axis, v), s)), v_scale(axis, v_dot(axis, v) * (1 - c)))


def pose(clip: Clip, frame: int):
    """Convert local rotations into the absolute bone transforms required by XANIM_EXPORT."""
    position, basis = (0., 0., 0.), IDENTITY
    chain = [(position, basis)]
    for (delay, weights), axes in zip(JOINTS, AXES):
        turn = sample(clip, frame - delay)
        rotation = (0., 0., 0.)
        for weight, angle, axis in zip(weights, turn, axes):
            rotation = v_add(rotation, v_scale(axis, angle * weight))
        position = v_add(position, basis[0])
        # Transform the child's axes by the parent's orientation.
        rows = tuple(zip(*basis))
        local = (_rotate(unit, rotation) for unit in IDENTITY)
        basis = tuple(tuple(v_dot(row, axis) for row in rows) for axis in local)
        chain.append((position, basis))
    return chain


def reference() -> str:
    """A unit-length reference chain with one dummy triangle per joint, never linked as an XMODEL."""
    mesh = MeshBuilder("bz_watch_reference", [BoneDef(bone, i - 1, (int(i > 0), 0, 0))
                                              for i, bone in enumerate(BONES)])
    for i in range(len(BONES)):
        mesh.add_tri("reference", *(mesh.add_vert((i, y, z), i) for y, z in ((0, 0), (0, 1), (1, 0))))
    return mesh.to_xmodel_export()


def export(clip: Clip) -> str:
    def vec(v):
        return " ".join(f"{value:.7f}" for value in v)

    lines = ["ANIMATION", "VERSION 3", "", f"NUMPARTS {len(BONES)}"]
    lines.extend(f'PART {i} "{bone}"' for i, bone in enumerate(BONES))
    lines += ["", f"FRAMERATE {FPS}", f"NUMFRAMES {clip.frames + 1}", ""]
    for index in range(clip.frames + 1):
        lines.append(f"FRAME {index}")
        for i, (position, (x, y, z)) in enumerate(pose(clip, index)):
            lines += [f"PART {i}", "OFFSET " + vec(position), "SCALE 1 1 1",
                      "X " + vec(x), "Y " + vec(y), "Z " + vec(z), ""]
    lines += ["NOTETRACKS", ""]
    for i in range(len(BONES)):
        lines += [f"PART {i}", "NUMTRACKS 0", ""]
    return "\n".join(lines) + "\n"


def _definition(name: str) -> str:
    return f'''    "{name}" ( "xanim.gdf" )
    {{
        "filename" "{name}.XANIM_EXPORT"
        "model" "bz_watch_reference.XMODEL_EXPORT"
        "looping" "0"
        "type" "additive"
        "useBones" "1"
        "angleError" "0.05"
        "translationError" "0.025"
    }}
'''


def compile_clips(tools_root: Path, convert: Callable[[str], None]) -> dict:
    """Run under the build lease. Rebuild an individual clip on source or payload drift."""
    raw = tools_root / "raw/xanim"
    cache = raw.parent / "bz_watch_manifest.json"
    try:
        prior = json.loads(cache.read_text())
    except (OSError, ValueError):
        prior = {}
    if not isinstance(prior, dict):
        prior = {}
    rig = reference()
    entries = {name: _definition(name) for name in CLIPS}
    sources = {name: export(clip) for name, clip in CLIPS.items()}
    pending = []
    hashes = {}
    for name, source in sources.items():
        source_hash = hashlib.sha256((rig + entries[name] + source).encode()).hexdigest()
        path = raw / name
        payload = path.read_bytes() if path.is_file() else b""
        hashes[name] = {"source": source_hash, "sha256": hashlib.sha256(payload).hexdigest()}
        if not payload or prior.get(name) != hashes[name]:
            pending.append(name)
    if pending:
        for directory in ("source_data", "xanim_export", "model_export"):
            (tools_root / directory).mkdir(exist_ok=True)
        (tools_root / "source_data/bz_watch.gdt").write_text("{\n" + "".join(entries.values()) + "}\n")
        (tools_root / "model_export/bz_watch_reference.XMODEL_EXPORT").write_text(rig)
        for name in pending:
            (tools_root / "xanim_export" / f"{name}.XANIM_EXPORT").write_text(sources[name])
            path = raw / name
            path.unlink(missing_ok=True)
            convert(name)
            data = path.read_bytes() if path.is_file() else b""
            # WaW version 17, three animated joints, non-looping additive type 6.
            header = struct.pack("<HHHBBH", 17, CLIPS[name].frames, 3, 0, 6, FPS)
            if not data.startswith(header) or not all(b.lower().encode() + b"\0" in data for b in BONES[1:]):
                raise RuntimeError(f"Missing or invalid additive Companion animation {name}")
            hashes[name]["sha256"] = hashlib.sha256(data).hexdigest()
        tmp = cache.with_suffix(".tmp")
        tmp.write_text(json.dumps(hashes, indent=2, sort_keys=True) + "\n")
        tmp.replace(cache)
    return hashes
