#!/usr/bin/env python3
"""Generate custom CoD:WaW XMODEL_EXPORT v6 weapon meshes, 512px TGA textures, and GDT manifest.

Pure Python stdlib (deterministic, zero external pip dependencies) so both offline unit tests
on macOS/Linux and live Mod Tools builds via Treyarch's converter.exe on plebdev-ultra produce
identical, validated assets.

Custom weapon lineup:
  1. Cryo Cannon      -> viewmodel_bz_cryo_cannon (12 tesla_gun bones) + world_bz_cryo_cannon
  2. Multi-Crossbow   -> viewmodel_bz_multi_crossbow (10 fg42_scoped bones) + world_bz_multi_crossbow + bz_crossbow_bolt
  3. Blade Boomerang  -> viewmodel_bz_blade_boomerang (7 colt45 bones) + world_bz_blade_boomerang + bz_boomerang_blade_air
  4. Acid Sprayer     -> viewmodel_bz_acid_sprayer (2 flamethrower bones) + world_bz_acid_sprayer
"""

from __future__ import annotations

import argparse
import math
import struct
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterable, Sequence

ASSET_SUBDIR = "bz_weapons"
GDT_FILENAME = "bz_weapons.gdt"
DEFAULT_TEX_SIZE = 512

# Canonical custom asset names (exported for build_mod.py and offline unit tests).
CUSTOM_WEAPON_VIEWMODELS: dict[str, str] = {
    "bz_acid_sprayer": "viewmodel_bz_acid_sprayer",
    "bz_cryo_cannon": "viewmodel_bz_cryo_cannon",
    "bz_multi_crossbow": "viewmodel_bz_multi_crossbow",
}

CUSTOM_WEAPON_WORLDMODELS: dict[str, str] = {
    "bz_acid_sprayer": "world_bz_acid_sprayer",
    "bz_cryo_cannon": "world_bz_cryo_cannon",
    "bz_multi_crossbow": "world_bz_multi_crossbow",
}

# Wave 3 (NSV-W3, Sheet 10 — PaP variant weapons for the 3 PaP-eligible special primaries; the Blade
# Boomerang moved to the Melee Slot and lost its PaP tiers, ADR-0011)
CUSTOM_PAP_WEAPON_VIEWMODELS: dict[str, str] = {
    "bz_acid_sprayer_pap1": "viewmodel_bz_acid_sprayer_pap1",
    "bz_acid_sprayer_pap2": "viewmodel_bz_acid_sprayer_pap2",
    "bz_cryo_cannon_pap1": "viewmodel_bz_cryo_cannon_pap1",
    "bz_cryo_cannon_pap2": "viewmodel_bz_cryo_cannon_pap2",
    "bz_multi_crossbow_pap1": "viewmodel_bz_multi_crossbow_pap1",
    "bz_multi_crossbow_pap2": "viewmodel_bz_multi_crossbow_pap2",
}

CUSTOM_PAP_WEAPON_WORLDMODELS: dict[str, str] = {
    "bz_acid_sprayer_pap1": "world_bz_acid_sprayer_pap1",
    "bz_acid_sprayer_pap2": "world_bz_acid_sprayer_pap2",
    "bz_cryo_cannon_pap1": "world_bz_cryo_cannon_pap1",
    "bz_cryo_cannon_pap2": "world_bz_cryo_cannon_pap2",
    "bz_multi_crossbow_pap1": "world_bz_multi_crossbow_pap1",
    "bz_multi_crossbow_pap2": "world_bz_multi_crossbow_pap2",
}

CUSTOM_PROJECTILE_XMODELS: tuple[str, ...] = (
    "bz_crossbow_bolt",
    "bz_boomerang_blade_air",
    "bz_portal_orb_air",
    "bz_pap_cluster_sub",
)

# Item-slot weapons (ADR-0006, ADR-0011): the Blade Boomerang's viewmodel is borrowed for its Melee Slot throw.
CUSTOM_SPECIAL_WEAPON_VIEWMODELS: dict[str, str] = {
    "bz_portal_grenade": "viewmodel_bz_portal_grenade",
    "bz_war_club": "viewmodel_bz_war_club",
    "bz_blade_boomerang": "viewmodel_bz_blade_boomerang",
}

CUSTOM_SPECIAL_WEAPON_WORLDMODELS: dict[str, str] = {
    "bz_portal_grenade": "world_bz_portal_grenade",
    "bz_war_club": "world_bz_war_club",
    "bz_blade_boomerang": "world_bz_blade_boomerang",
}

# Wall-buy display models (ADR-0011) with no weapon of their own: the Bowie Knife hangs on the
# Nacht, Verrueckt and Shi No Numa walls (Der Riese keeps its stock Bowie wall buy).
CUSTOM_WALLBUY_XMODELS: tuple[str, ...] = (
    "world_bz_bowie_knife",
)

CUSTOM_OFFHAND_WEAPON_VIEWMODELS: dict[str, str] = {
    "bz_pap_cluster_grenade": "viewmodel_bz_pap_cluster",
}

CUSTOM_OFFHAND_WEAPON_WORLDMODELS: dict[str, str] = {
    "bz_pap_cluster_grenade": "world_bz_pap_cluster",
}

# Sheet 10 Phase 3 companion pack, attached to each Companion's j_spine4.
COMPANION_RIG_XMODEL = "bz_companion_rig"
COMPANION_PACKS = (COMPANION_RIG_XMODEL, "bz_companion_rig_cell", "bz_companion_rig_reel")

# Base Zombies ADR-0014 Bonus Points Power-up: a banded stack of field scrip, dropped as a stock
# powerup script_model (stock powerup_on glow on tag_origin, 0 FX).
BONUS_POINTS_POWERUP_XMODEL = "bz_powerup_bonus_points"

CUSTOM_STATION_XMODELS: tuple[str, ...] = (
    "bz_station_perks_kiosk",
    "bz_station_class_kiosk",
    "bz_station_arsenal_kiosk",
    "bz_station_pap_kiosk",
)

# Leave the three ampoule strips intact. Fit the chart at its actual aspect
# ratio so there is a dedicated strip below it for the illuminated instrument.
_CHART_HEIGHT = 14.8 / 19.6
_PEGBOARD_HEIGHT = 18.6 / 45.6
_BENCH_WIDTH = 0.96
_BENCH_HEIGHT = _BENCH_WIDTH * 15 / 32.7
_STATION_DIALS = {
    "perks": (0.165, 0.02, 0.335, 0.19),
    "class": (0.025, 0.775, 0.235, 0.985),
}


def _chart_uv(u: float, v: float) -> tuple[float, float]:
    return u, v * _CHART_HEIGHT


# Sample each Station's existing glass between the panel markings. UVs run
# across the width of the pilot, then around its two luminous facets.
_PILOT_GLASS = {
    "perks": (0.85, 0.30, 0.90, 0.72),
    "class": (*_chart_uv(0.235, 0.299), *_chart_uv(0.265, 0.321)),
    "arsenal": (0.490, 0.48, 0.510, 0.52),
    "pap": (0.12, 0.43, 0.38, 0.57),
}

ROOM_FIXTURES = (
    ("bz_room_vent", "bz_room_fan"),
    ("bz_room_relay", "bz_room_tube"),
    ("bz_room_collector", "bz_room_drops"),
    ("bz_room_valve", "bz_room_wheel"),
)

ROOM_INDICATORS = ("bz_room_vane", "bz_room_contact", "bz_room_crown", "bz_room_band")

ALL_CUSTOM_XMODELS: tuple[str, ...] = (
    "viewmodel_bz_acid_sprayer",
    "world_bz_acid_sprayer",
    "viewmodel_bz_cryo_cannon",
    "world_bz_cryo_cannon",
    "viewmodel_bz_multi_crossbow",
    "world_bz_multi_crossbow",
    "bz_crossbow_bolt",
    "viewmodel_bz_blade_boomerang",
    "world_bz_blade_boomerang",
    "bz_boomerang_blade_air",
    "viewmodel_bz_portal_grenade",
    "world_bz_portal_grenade",
    "bz_portal_orb_air",
    "viewmodel_bz_war_club",
    "world_bz_war_club",
    "bz_station_perks_kiosk",
    "bz_station_class_kiosk",
    "bz_station_arsenal_kiosk",
    "bz_station_pap_kiosk",
    "bz_station_pap_roller",
    "bz_station_needle",
    "bz_station_doser",
    "bz_station_plotter",
    "bz_station_crank",
    "bz_station_float",
    "bz_station_motes",
    "bz_station_sill",
    "bz_station_sleeves",
    "bz_station_seal",
    "bz_station_screen",
    "bz_station_jaw",
    "bz_station_tap",
    "bz_station_stream",
    "bz_station_reader",
    "bz_station_till",
    "bz_station_flywheel",
    *(f"bz_station_{kind}_pilot" for kind in _PILOT_GLASS),
    *(name for pair in ROOM_FIXTURES for name in pair),
    "bz_room_relief",
    *ROOM_INDICATORS,
    "bz_vend_case",
    "bz_vend_carrier",
    # Wave 2 (NSV-W2, Sheet 09 — 7 XMODELs, +3 weapons, 0 FX)
    "viewmodel_bz_pap_cluster",
    "world_bz_pap_cluster",
    "bz_pap_cluster_sub",
    # ADR-0011 wall-buy Bowie Knife (the retired PaP Bowie's blade without its coil windows)
    "world_bz_bowie_knife",
    # Wave 3 (NSV-W3, Sheet 10 — 12 XMODELs, +6 weapons, 0 FX)
    "viewmodel_bz_acid_sprayer_pap1",
    "world_bz_acid_sprayer_pap1",
    "viewmodel_bz_acid_sprayer_pap2",
    "world_bz_acid_sprayer_pap2",
    "viewmodel_bz_cryo_cannon_pap1",
    "world_bz_cryo_cannon_pap1",
    "viewmodel_bz_cryo_cannon_pap2",
    "world_bz_cryo_cannon_pap2",
    "viewmodel_bz_multi_crossbow_pap1",
    "world_bz_multi_crossbow_pap1",
    "viewmodel_bz_multi_crossbow_pap2",
    "world_bz_multi_crossbow_pap2",
    # One field radio per squad position, all sharing the same two materials.
    *COMPANION_PACKS,
    # ADR-0014 Bonus Points Power-up — banded stack of field scrip (+1 XMODEL, 0 FX)
    "bz_powerup_bonus_points",
)

KINO_MATERIALS = ("loadscreen_kinodertoten", "menu_map_kinodertoten")

ALL_CUSTOM_MATERIALS: tuple[str, ...] = (
    "mtl_bz_cryo_hull",
    "mtl_bz_cryo_dark",
    "mtl_bz_cryo_glow",
    "mtl_bz_xbow_wood",
    "mtl_bz_xbow_metal",
    "mtl_bz_xbow_brass",
    "mtl_bz_xbow_glow",
    "mtl_bz_blade_steel",
    "mtl_bz_blade_leather",
    "mtl_bz_blade_brass",
    "mtl_bz_blade_glow",
    "mtl_bz_acid_metal",
    "mtl_bz_acid_hazard",
    "mtl_bz_acid_glow",
    "mtl_bz_acid_stream",
    "mtl_bz_acid_billow",
    "mtl_bz_acid_drips",
    "mtl_bz_acid_mist",
    "mtl_bz_portal_ring",
    "mtl_bz_portal_core",
    "mtl_bz_portal_trim",
    "mtl_bz_club_wood",
    "mtl_bz_club_iron",
    "mtl_bz_club_glow",
    "mtl_bz_kiosk_frame",
    "mtl_bz_kiosk_enamel",
    "mtl_bz_kiosk_iron",
    "mtl_bz_kiosk_935",
    "mtl_bz_kiosk_brass",
    "mtl_bz_kiosk_perks_glow",
    "mtl_bz_kiosk_class_glow",
    "mtl_bz_kiosk_arsenal_glow",
    "mtl_bz_kiosk_pap_glow",
    "mtl_bz_room_glass",
    "mtl_bz_vend_glass",
    # Wave 2 (NSV-W2, Sheet 09)
    "mtl_bz_pap_cluster_steel",
    "mtl_bz_pap_cluster_wood",
    "mtl_bz_pap_cluster_glow",
    "mtl_bz_pap_melee_steel",
    # Wave 3 (NSV-W3, Sheet 10 — Stage 1 & Stage 2 PaP weapon finishes, zero violet bleed)
    "mtl_bz_pap1_steel",
    "mtl_bz_pap1_brass",
    "mtl_bz_pap2_steel",
    "mtl_bz_pap2_trim",
    "mtl_bz_acid_glow_pap1",
    "mtl_bz_acid_glow_pap2",
    "mtl_bz_cryo_glow_pap1",
    "mtl_bz_cryo_glow_pap2",
    "mtl_bz_xbow_glow_pap1",
    "mtl_bz_xbow_glow_pap2",
    # Sheet 13 — War Club leather trim atlas (the PaP club finish retired with ADR-0011)
    "mtl_bz_club_pap_trim",
    # Sheet 10 Phase 3 — Companion field-relay pack
    "mtl_bz_companion_steel",
    "mtl_bz_companion_iff",
    # ADR-0014 Bonus Points Power-up — field scrip paper atlas (note face | page edges)
    "mtl_bz_scrip_paper",
    # Wave 4 (NSV-W4, Sheets 11-12 — 24 linked 2D HUD icon materials, 0 FX)
    "bz_icon_class_medic",
    "bz_icon_class_titan",
    "bz_icon_class_assassin",
    "bz_icon_class_broker",
    "bz_icon_perk_staminup",
    "bz_icon_perk_mulekick",
    "bz_icon_perk_armorpiercing",
    "bz_icon_perk_lucky",
    "bz_icon_perk_lightweight",
    "bz_icon_perk_jugg_t2",
    "bz_icon_perk_speed_t2",
    "bz_icon_perk_dtap_t2",
    "bz_icon_perk_revive_t2",
    "bz_icon_perk_staminup_t2",
    "bz_icon_perk_mulekick_t2",
    "bz_icon_perk_armorpiercing_t2",
    "bz_icon_perk_lightweight_t2",
    "bz_icon_perk_lucky_t2",
    "bz_icon_perk_brawler",
    "bz_icon_perk_brawler_t2",
    "bz_icon_apex_dblammo",
    "bz_icon_apex_lightheavy",
    "bz_icon_apex_secondchance",
    "bz_icon_apex_blastshield",
    "bz_icon_apex_grenadier",
    "bz_icon_pap2_badge",
    *KINO_MATERIALS,
)

EFFECT_MATERIALS: tuple[str, ...] = (
    "mtl_bz_acid_stream",
    "mtl_bz_acid_billow",
    "mtl_bz_acid_drips",
    "mtl_bz_acid_mist",
)

HUD_ICON_MATERIALS: tuple[str, ...] = (
    "bz_icon_class_medic",
    "bz_icon_class_titan",
    "bz_icon_class_assassin",
    "bz_icon_class_broker",
    "bz_icon_perk_staminup",
    "bz_icon_perk_mulekick",
    "bz_icon_perk_armorpiercing",
    "bz_icon_perk_lucky",
    "bz_icon_perk_lightweight",
    "bz_icon_perk_jugg_t2",
    "bz_icon_perk_speed_t2",
    "bz_icon_perk_dtap_t2",
    "bz_icon_perk_revive_t2",
    "bz_icon_perk_staminup_t2",
    "bz_icon_perk_mulekick_t2",
    "bz_icon_perk_armorpiercing_t2",
    "bz_icon_perk_lightweight_t2",
    "bz_icon_perk_lucky_t2",
    "bz_icon_perk_brawler",
    "bz_icon_perk_brawler_t2",
    "bz_icon_apex_dblammo",
    "bz_icon_apex_lightheavy",
    "bz_icon_apex_secondchance",
    "bz_icon_apex_blastshield",
    "bz_icon_apex_grenadier",
    "bz_icon_pap2_badge",
)


# ---------------------------------------------------------------------------
# Vector math helpers
# ---------------------------------------------------------------------------

Vec3 = tuple[float, float, float]


def v_add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def v_sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def v_scale(a: Vec3, s: float) -> Vec3:
    return (a[0] * s, a[1] * s, a[2] * s)


def v_cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def v_dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def v_norm(a: Vec3) -> Vec3:
    mag = math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])
    if mag < 1e-8:
        return (0.0, 0.0, 1.0)
    return (a[0] / mag, a[1] / mag, a[2] / mag)


def rot_x(p: Vec3, deg: float) -> Vec3:
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return (p[0], p[1] * c - p[2] * s, p[1] * s + p[2] * c)


def rot_y(p: Vec3, deg: float) -> Vec3:
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return (p[0] * c + p[2] * s, p[1], -p[0] * s + p[2] * c)


def rot_z(p: Vec3, deg: float) -> Vec3:
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return (p[0] * c - p[1] * s, p[0] * s + p[1] * c, p[2])


def clamp01(v: float) -> float:
    return 0.0 if v < 0.0 else (1.0 if v > 1.0 else v)


def clamp255(v: float) -> int:
    iv = int(round(v))
    return 0 if iv < 0 else (255 if iv > 255 else iv)


# ---------------------------------------------------------------------------
# Procedural 3D Mesh Builder -> CoD:WaW XMODEL_EXPORT VERSION 6
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BoneDef:
    name: str
    parent: int  # -1 for root
    offset: Vec3


@dataclass(frozen=True)
class FaceDef:
    mat_idx: int
    v0: int
    v1: int
    v2: int
    n0: Vec3
    n1: Vec3
    n2: Vec3
    uv0: tuple[float, float]
    uv1: tuple[float, float]
    uv2: tuple[float, float]


class MeshBuilder:
    """Builds clean, UV-mapped, bone-weighted triangle meshes for XMODEL_EXPORT v6."""

    def __init__(self, name: str, bones: Sequence[BoneDef], model_type: str = "animated") -> None:
        self.name = name
        self.bones = list(bones)
        self.model_type = model_type
        self.verts: list[tuple[Vec3, int]] = []  # (xyz, bone_idx)
        self.faces: list[FaceDef] = []
        self.materials: list[str] = []
        self._mat_map: dict[str, int] = {}
        self._vert_map: dict[tuple[int, int, int, int], int] = {}

    def mat(self, mat_name: str) -> int:
        if mat_name not in self._mat_map:
            self._mat_map[mat_name] = len(self.materials)
            self.materials.append(mat_name)
        return self._mat_map[mat_name]

    def add_vert(self, pos: Vec3, bone_idx: int = 0) -> int:
        key = (round(pos[0] * 10000), round(pos[1] * 10000), round(pos[2] * 10000), bone_idx)
        existing = self._vert_map.get(key)
        if existing is not None:
            return existing
        idx = len(self.verts)
        self.verts.append((pos, bone_idx))
        self._vert_map[key] = idx
        return idx

    def add_tri(
        self,
        mat_name: str,
        i0: int,
        i1: int,
        i2: int,
        uv0: tuple[float, float] = (0.0, 0.0),
        uv1: tuple[float, float] = (1.0, 0.0),
        uv2: tuple[float, float] = (0.0, 1.0),
        n0: Vec3 | None = None,
        n1: Vec3 | None = None,
        n2: Vec3 | None = None,
    ) -> None:
        p0, p1, p2 = self.verts[i0][0], self.verts[i1][0], self.verts[i2][0]
        fn = v_norm(v_cross(v_sub(p1, p0), v_sub(p2, p0)))
        self.faces.append(
            FaceDef(
                mat_idx=self.mat(mat_name),
                v0=i0,
                v1=i1,
                v2=i2,
                n0=v_norm(n0) if n0 is not None else fn,
                n1=v_norm(n1) if n1 is not None else fn,
                n2=v_norm(n2) if n2 is not None else fn,
                uv0=uv0,
                uv1=uv1,
                uv2=uv2,
            )
        )

    def add_quad(
        self,
        mat_name: str,
        p0: Vec3,
        p1: Vec3,
        p2: Vec3,
        p3: Vec3,
        bone_idx: int = 0,
        uv_scale: float = 0.08,
        double_sided: bool = False,
    ) -> None:
        """Add an oriented quad (p0->p1->p2->p3 CCW outward) with planar UVs."""
        i0 = self.add_vert(p0, bone_idx)
        i1 = self.add_vert(p1, bone_idx)
        i2 = self.add_vert(p2, bone_idx)
        i3 = self.add_vert(p3, bone_idx)
        w = math.sqrt(v_dot(v_sub(p1, p0), v_sub(p1, p0))) * uv_scale
        h = math.sqrt(v_dot(v_sub(p3, p0), v_sub(p3, p0))) * uv_scale
        w = max(w, 0.08)
        h = max(h, 0.08)
        self.add_tri(mat_name, i0, i1, i2, (0.0, 0.0), (w, 0.0), (w, h))
        self.add_tri(mat_name, i0, i2, i3, (0.0, 0.0), (w, h), (0.0, h))
        if double_sided:
            self.add_tri(mat_name, i0, i2, i1, (0.0, 0.0), (w, h), (w, 0.0))
            self.add_tri(mat_name, i0, i3, i2, (0.0, 0.0), (0.0, h), (w, h))

    def add_quad_uv(
        self,
        mat_name: str,
        p0: Vec3,
        p1: Vec3,
        p2: Vec3,
        p3: Vec3,
        uv0: tuple[float, float] = (0.0, 1.0),
        uv1: tuple[float, float] = (1.0, 1.0),
        uv2: tuple[float, float] = (1.0, 0.0),
        uv3: tuple[float, float] = (0.0, 0.0),
        bone_idx: int = 0,
    ) -> None:
        """Add an oriented quad (p0->p1->p2->p3 CCW outward) with explicit [0,1] UVs."""
        i0 = self.add_vert(p0, bone_idx)
        i1 = self.add_vert(p1, bone_idx)
        i2 = self.add_vert(p2, bone_idx)
        i3 = self.add_vert(p3, bone_idx)
        self.add_tri(mat_name, i0, i1, i2, uv0, uv1, uv2)
        self.add_tri(mat_name, i0, i2, i3, uv0, uv2, uv3)

    def add_beveled_box(
        self,
        mat_name: str,
        center: Vec3,
        size: Vec3,
        bevel: float = 0.6,
        bone_idx: int = 0,
        rot_xyz: Vec3 = (0.0, 0.0, 0.0),
        uv_scale: float = 0.04,
    ) -> None:
        """Chamfered box along Z (inset top & bottom faces) for realistic industrial specular catch-lights."""
        sx, sy, sz = size
        b = min(bevel, sx * 0.24, sy * 0.24, sz * 0.24)
        if b < 1e-4:
            self.add_box(mat_name, center, size, bone_idx=bone_idx, rot_xyz=rot_xyz, uv_scale=uv_scale)
            return
        hx, hy, hz = sx * 0.5, sy * 0.5, sz * 0.5
        rx, ry, rz = rot_xyz

        def xf(p: Vec3) -> Vec3:
            if rx:
                p = rot_x(p, rx)
            if ry:
                p = rot_y(p, ry)
            if rz:
                p = rot_z(p, rz)
            return v_add(p, center)

        # 4 horizontal rings: bottom inset, lower shoulder, upper shoulder, top inset
        rings_spec = (
            (hx - b, hy - b, -hz),
            (hx, hy, -hz + b),
            (hx, hy, +hz - b),
            (hx - b, hy - b, +hz),
        )
        rings = [
            [
                xf((-ax, -ay, az)),
                xf((+ax, -ay, az)),
                xf((+ax, +ay, az)),
                xf((-ax, +ay, az)),
            ]
            for ax, ay, az in rings_spec
        ]
        # Bottom (-Z) and Top (+Z) caps
        self.add_quad(mat_name, rings[0][0], rings[0][3], rings[0][2], rings[0][1], bone_idx=bone_idx, uv_scale=uv_scale)
        self.add_quad(mat_name, rings[3][0], rings[3][1], rings[3][2], rings[3][3], bone_idx=bone_idx, uv_scale=uv_scale)
        # 3 side bands (bottom chamfer, vertical wall, top chamfer)
        for band in range(3):
            r0 = rings[band]
            r1 = rings[band + 1]
            for k in range(4):
                kn = (k + 1) % 4
                self.add_quad(mat_name, r0[k], r0[kn], r1[kn], r1[k], bone_idx=bone_idx, uv_scale=uv_scale)

    def add_extruded_yz_profile(
        self,
        mat_name: str,
        x_back: float,
        x_front: float,
        yz_pts: Sequence[tuple[float, float]],
        bone_idx: int = 0,
        uv_scale: float = 0.04,
        front_uv_fit: bool = False,
    ) -> None:
        """Extrude a convex CCW 2D polygon in the (Y, Z) plane from x_back to x_front (+X front face)."""
        n = len(yz_pts)
        if n < 3:
            return
        # Ensure CCW in (Y, Z) so +X cap faces +X outward: signed area > 0
        area = sum(
            yz_pts[i][0] * yz_pts[(i + 1) % n][1] - yz_pts[(i + 1) % n][0] * yz_pts[i][1]
            for i in range(n)
        )
        pts = list(yz_pts) if area > 0.0 else list(reversed(yz_pts))
        cy = sum(p[0] for p in pts) / n
        cz = sum(p[1] for p in pts) / n
        min_y = min(p[0] for p in pts)
        max_y = max(p[0] for p in pts)
        min_z = min(p[1] for p in pts)
        max_z = max(p[1] for p in pts)
        span_y = max(max_y - min_y, 1e-4)
        span_z = max(max_z - min_z, 1e-4)

        def cap_uv(py: float, pz: float, flip_u: bool = False) -> tuple[float, float]:
            if front_uv_fit:
                u = (py - min_y) / span_y
                v = 1.0 - (pz - min_z) / span_z
                return (1.0 - u if flip_u else u, v)
            return ((py - min_y) * uv_scale, (pz - min_z) * uv_scale)

        # Front cap (+X outward: normal +X -> in YZ plane CCW: center -> p[i] -> p[i+1])
        # Viewer standing at +X looking -X sees -Y on the left and +Y on the right -> flip_u=False reads left-to-right!
        c_front = self.add_vert((x_front, cy, cz), bone_idx)
        c_front_uv = cap_uv(cy, cz, flip_u=False)
        for i in range(n):
            inext = (i + 1) % n
            va = self.add_vert((x_front, pts[i][0], pts[i][1]), bone_idx)
            vb = self.add_vert((x_front, pts[inext][0], pts[inext][1]), bone_idx)
            self.add_tri(
                mat_name,
                c_front,
                va,
                vb,
                c_front_uv,
                cap_uv(pts[i][0], pts[i][1], flip_u=False),
                cap_uv(pts[inext][0], pts[inext][1], flip_u=False),
                (1.0, 0.0, 0.0),
                (1.0, 0.0, 0.0),
                (1.0, 0.0, 0.0),
            )
        # Back cap (-X outward: reverse winding)
        c_back = self.add_vert((x_back, cy, cz), bone_idx)
        c_back_uv = cap_uv(cy, cz, flip_u=True)
        for i in range(n):
            inext = (i + 1) % n
            va = self.add_vert((x_back, pts[i][0], pts[i][1]), bone_idx)
            vb = self.add_vert((x_back, pts[inext][0], pts[inext][1]), bone_idx)
            self.add_tri(
                mat_name,
                c_back,
                vb,
                va,
                c_back_uv,
                cap_uv(pts[inext][0], pts[inext][1], flip_u=True),
                cap_uv(pts[i][0], pts[i][1], flip_u=True),
                (-1.0, 0.0, 0.0),
                (-1.0, 0.0, 0.0),
                (-1.0, 0.0, 0.0),
            )
        # Perimeter walls: CCW outward around extruded rim
        for i in range(n):
            inext = (i + 1) % n
            b0 = (x_back, pts[i][0], pts[i][1])
            f0 = (x_front, pts[i][0], pts[i][1])
            f1 = (x_front, pts[inext][0], pts[inext][1])
            b1 = (x_back, pts[inext][0], pts[inext][1])
            self.add_quad(mat_name, b0, b1, f1, f0, bone_idx=bone_idx, uv_scale=uv_scale)

    def add_box(
        self,
        mat_name: str,
        center: Vec3,
        size: Vec3,
        bone_idx: int = 0,
        rot_xyz: Vec3 = (0.0, 0.0, 0.0),
        uv_scale: float = 0.08,
        omit_back: bool = False,
    ) -> None:
        hx, hy, hz = size[0] * 0.5, size[1] * 0.5, size[2] * 0.5
        corners_local = [
            (-hx, -hy, -hz),
            (+hx, -hy, -hz),
            (+hx, +hy, -hz),
            (-hx, +hy, -hz),
            (-hx, -hy, +hz),
            (+hx, -hy, +hz),
            (+hx, +hy, +hz),
            (-hx, +hy, +hz),
        ]
        rx, ry, rz = rot_xyz
        pts: list[Vec3] = []
        for p in corners_local:
            if rx:
                p = rot_x(p, rx)
            if ry:
                p = rot_y(p, ry)
            if rz:
                p = rot_z(p, rz)
            pts.append(v_add(p, center))
        # 6 outward-facing CCW quads
        quads = (
            (0, 3, 2, 1),  # -Z
            (4, 5, 6, 7),  # +Z
            (0, 1, 5, 4),  # -Y
            (2, 3, 7, 6),  # +Y
            (0, 4, 7, 3),  # -X
            (1, 2, 6, 5),  # +X
        )
        for a, b, c, d in quads:
            if omit_back and (a, b, c, d) == (0, 4, 7, 3):
                continue
            self.add_quad(mat_name, pts[a], pts[b], pts[c], pts[d], bone_idx=bone_idx, uv_scale=uv_scale)

    def add_tapered_prism(
        self,
        mat_name: str,
        p_start: Vec3,
        p_end: Vec3,
        r_start: float,
        r_end: float,
        sides: int = 10,
        bone_idx: int = 0,
        cap_start: bool = True,
        cap_end: bool = True,
        angle_offset_deg: float = 0.0,
        scale_y: float = 1.0,
        scale_z: float = 1.0,
        uv_u_repeat: float = 1.0,
        uv_v_repeat: float | None = None,
        rim_fan: bool = False,
    ) -> None:
        """Cylinder / cone / hexagonal or octagonal tube between any two 3D points."""
        axis = v_sub(p_end, p_start)
        length = math.sqrt(v_dot(axis, axis))
        if length < 1e-6:
            return
        fwd = v_scale(axis, 1.0 / length)
        up_ref: Vec3 = (0.0, 0.0, 1.0) if abs(fwd[2]) < 0.92 else (0.0, 1.0, 0.0)
        right = v_norm(v_cross(up_ref, fwd))
        up = v_norm(v_cross(fwd, right))

        ring0_pts: list[Vec3] = []
        ring1_pts: list[Vec3] = []
        ring_dirs: list[Vec3] = []
        ring_cap_uvs: list[tuple[float, float]] = []
        for s in range(sides):
            ang = math.radians(angle_offset_deg + (360.0 * s / sides))
            ca, sa = math.cos(ang), math.sin(ang)
            radial = v_add(v_scale(right, ca * scale_y), v_scale(up, sa * scale_z))
            # The surface gradient uses inverse ellipse scales and the axial
            # slope. A radial normal alone makes every bevel shade like a tube.
            gradient = v_add(v_scale(right, ca / scale_y), v_scale(up, sa / scale_z))
            ring_dirs.append(v_norm(v_add(gradient, v_scale(fwd, (r_start - r_end) / length))))
            ring0_pts.append(v_add(p_start, v_scale(radial, r_start)))
            ring1_pts.append(v_add(p_end, v_scale(radial, r_end)))
            ring_cap_uvs.append((0.5 + 0.45 * ca, 0.5 + 0.45 * sa))

        v_repeat = max(length * 0.08, 0.12) if uv_v_repeat is None else uv_v_repeat
        for s in range(sides):
            sn = (s + 1) % sides
            i0 = self.add_vert(ring0_pts[s], bone_idx)
            i1 = self.add_vert(ring1_pts[s], bone_idx)
            i2 = self.add_vert(ring1_pts[sn], bone_idx)
            i3 = self.add_vert(ring0_pts[sn], bone_idx)
            u0 = (s / sides) * uv_u_repeat
            u1 = ((s + 1) / sides) * uv_u_repeat
            n_s = ring_dirs[s]
            n_sn = ring_dirs[sn]
            # Consistent right-handed outward CCW winding internally; to_xmodel_export writes WaW CW order.
            self.add_tri(mat_name, i0, i3, i2, (u0, 0.0), (u1, 0.0), (u1, v_repeat), n_s, n_sn, n_sn)
            self.add_tri(mat_name, i0, i2, i1, (u0, 0.0), (u1, v_repeat), (u0, v_repeat), n_s, n_sn, n_s)

        # Caps with a constant normal and planar UVs can fan from a rim vertex
        # on the cabinets. Retain the centre on existing assets that address the
        # centre triangle or reassign a fixed count of cap faces to a decal.
        for start, radius, ring, centre, normal, capped in (
            (True, r_start, ring0_pts, p_start, v_scale(fwd, -1.0), cap_start),
            (False, r_end, ring1_pts, p_end, fwd, cap_end),
        ):
            if not capped or radius <= 1e-5:
                continue
            anchor = self.add_vert(ring[0] if rim_fan else centre, bone_idx)
            uv = ring_cap_uvs[0] if rim_fan else (0.5, 0.5)
            for i in range(1, sides - 1) if rim_fan else range(sides):
                j = (i + 1) % sides
                a, b = (j, i) if start else (i, j)
                self.add_tri(mat_name, anchor, self.add_vert(ring[a], bone_idx), self.add_vert(ring[b], bone_idx),
                             uv, ring_cap_uvs[a], ring_cap_uvs[b], normal, normal, normal)

    def add_swept_blade(
        self,
        steel_mat: str,
        glow_mat: str,
        spine_pts: Sequence[Vec3],
        widths: Sequence[float],
        thicknesses: Sequence[float],
        normal_axis: Vec3 = (0.0, 0.0, 1.0),
        bone_idx: int = 0,
        glow_outer: bool = True,
    ) -> None:
        """Build a sharp diamond-section curved blade strip with a glowing outer cutting bevel."""
        n_axis = v_norm(normal_axis)
        rings: list[tuple[Vec3, Vec3, Vec3, Vec3, Vec3]] = []
        count = len(spine_pts)
        for idx in range(count):
            p = spine_pts[idx]
            if idx == 0:
                tang = v_norm(v_sub(spine_pts[1], spine_pts[0]))
            elif idx == count - 1:
                tang = v_norm(v_sub(spine_pts[-1], spine_pts[-2]))
            else:
                tang = v_norm(v_sub(spine_pts[idx + 1], spine_pts[idx - 1]))
            side = v_norm(v_cross(n_axis, tang))
            w = widths[idx]
            t = thicknesses[idx]
            inner = v_add(p, v_scale(side, -w * 0.45))
            mid_top = v_add(p, v_scale(n_axis, +t * 0.5))
            mid_bot = v_add(p, v_scale(n_axis, -t * 0.5))
            bevel_top = v_add(v_add(p, v_scale(side, +w * 0.38)), v_scale(n_axis, +t * 0.16))
            bevel_bot = v_add(v_add(p, v_scale(side, +w * 0.38)), v_scale(n_axis, -t * 0.16))
            outer = v_add(p, v_scale(side, +w * 0.62))
            rings.append((inner, mid_top, bevel_top, outer, mid_bot, bevel_bot))  # type: ignore[arg-type]

        edge_mat = glow_mat if glow_outer else steel_mat
        for idx in range(count - 1):
            a = rings[idx]
            b = rings[idx + 1]
            # All 6 facets wound consistently CCW outward around the blade cross-section!
            # side = n_axis x tang, so walking inner(-side) -> top(+n_axis) -> outer(+side) -> bot(-n_axis)
            # has outward normal = (+tang) x (next - prev), i.e. quad order (a_prev, b_prev, b_next, a_next).
            self.add_quad(steel_mat, a[0], b[0], b[1], a[1], bone_idx=bone_idx, uv_scale=0.14)
            self.add_quad(steel_mat, a[1], b[1], b[2], a[2], bone_idx=bone_idx, uv_scale=0.14)
            self.add_quad(edge_mat, a[2], b[2], b[3], a[3], bone_idx=bone_idx, uv_scale=0.20)
            self.add_quad(edge_mat, a[3], b[3], b[5], a[5], bone_idx=bone_idx, uv_scale=0.20)
            self.add_quad(steel_mat, a[5], b[5], b[4], a[4], bone_idx=bone_idx, uv_scale=0.14)
            self.add_quad(steel_mat, a[4], b[4], b[0], a[0], bone_idx=bone_idx, uv_scale=0.14)

        # Cap both root and tip ends so blades are closed watertight solids (F6)!
        loop_order = (0, 1, 2, 3, 5, 4)
        for end_ring, center_pt, is_tip in ((rings[0], spine_pts[0], False), (rings[-1], spine_pts[-1], True)):
            ci = self.add_vert(center_pt, bone_idx)
            for k in range(len(loop_order)):
                p_cur = end_ring[loop_order[k]]
                p_nxt = end_ring[loop_order[(k + 1) % len(loop_order)]]
                ia = self.add_vert(p_cur, bone_idx)
                ib = self.add_vert(p_nxt, bone_idx)
                if is_tip:
                    self.add_tri(steel_mat, ci, ib, ia, (0.5, 0.5), (0.8, 0.5), (0.5, 0.8))
                else:
                    self.add_tri(steel_mat, ci, ia, ib, (0.5, 0.5), (0.5, 0.8), (0.8, 0.5))

    def to_xmodel_export(self) -> str:
        lines: list[str] = [
            f"// Generated by scripts/generate_bz_weapon_models.py ({self.name})",
            "MODEL",
            "VERSION 6",
            "",
            f"NUMBONES {len(self.bones)}",
        ]
        for idx, bone in enumerate(self.bones):
            lines.append(f'BONE {idx} {bone.parent} "{bone.name}"')
        lines.append("")
        # Compute world-space offsets for each bone in XMODEL_EXPORT
        world_offsets: list[Vec3] = []
        for idx, bone in enumerate(self.bones):
            if bone.parent < 0:
                wpos = bone.offset
            else:
                wpos = v_add(world_offsets[bone.parent], bone.offset)
            world_offsets.append(wpos)
            lines.append(f"BONE {idx}")
            lines.append(f"OFFSET {wpos[0]:.6f}, {wpos[1]:.6f}, {wpos[2]:.6f}")
            lines.append("SCALE 1.000000, 1.000000, 1.000000")
            lines.append("X 1.000000, 0.000000, 0.000000")
            lines.append("Y 0.000000, 1.000000, 0.000000")
            lines.append("Z 0.000000, 0.000000, 1.000000")
            lines.append("")

        lines.append(f"NUMVERTS {len(self.verts)}")
        for idx, (pos, bone_idx) in enumerate(self.verts):
            lines.append(f"VERT {idx}")
            lines.append(f"OFFSET {pos[0]:.6f}, {pos[1]:.6f}, {pos[2]:.6f}")
            lines.append("BONES 1")
            lines.append(f"BONE {bone_idx} 1.000000")
            lines.append("")

        lines.append(f"NUMFACES {len(self.faces)}")
        # CoD:WaW (DirectX9 XMODEL_EXPORT v6) treats clockwise vertex order (v0, v2, v1 relative
        # to right-handed outward normals) as front-facing under cullFace=Back*.
        for face in self.faces:
            lines.append(f"TRI 0 {face.mat_idx} 0 0")
            for vi, ni, uvi in (
                (face.v0, face.n0, face.uv0),
                (face.v2, face.n2, face.uv2),
                (face.v1, face.n1, face.uv1),
            ):
                lines.append(f"VERT {vi}")
                lines.append(f"NORMAL {ni[0]:.6f} {ni[1]:.6f} {ni[2]:.6f}")
                lines.append("COLOR 1.000000 1.000000 1.000000 1.000000")
                lines.append(f"UV 1 {uvi[0]:.6f} {uvi[1]:.6f}")
        lines.append("")
        lines.append("NUMOBJECTS 1")
        lines.append(f'OBJECT 0 "{self.name}_mesh"')
        lines.append("")
        lines.append(f"NUMMATERIALS {len(self.materials)}")
        for idx, mat_name in enumerate(self.materials):
            lines.extend(
                [
                    f'MATERIAL {idx} "{mat_name}" "Phong" ""',
                    "COLOR 0.800000 0.800000 0.800000 1.000000",
                    "TRANSPARENCY 0.000000 0.000000 0.000000 1.000000",
                    "AMBIENTCOLOR 0.000000 0.000000 0.000000 1.000000",
                    "INCANDESCENCE 0.000000 0.000000 0.000000 1.000000",
                    "COEFFS 0.800000 0.000000",
                    "GLOW 0.000000 0",
                    "REFRACTIVE 6 1.000000",
                    "SPECULARCOLOR 0.500000 0.500000 0.500000 1.000000",
                    "REFLECTIVECOLOR 0.000000 0.000000 0.000000 1.000000",
                    "REFLECTIVE 1 0.500000",
                    "BLINN -1.000000 -1.000000",
                    "PHONG 20.000000",
                    "",
                ]
            )
        return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Exact WaW Donor Bone Hierarchies (decoded directly from raw/xmodelparts)
# ---------------------------------------------------------------------------

BONES_FLAMETHROWER: tuple[BoneDef, ...] = (
    BoneDef("j_gun", -1, (0.0, 0.0, 0.0)),
    BoneDef("tag_flash", 0, (17.71, 0.0, -0.29)),
)

BONES_TESLA: tuple[BoneDef, ...] = (
    BoneDef("j_gun", -1, (0.0, 0.0, 0.0)),
    BoneDef("j_bolt", 0, (17.57, 1.03, 1.31)),
    BoneDef("j_bulb_1", 0, (7.89, 2.95, 1.13)),
    BoneDef("j_bulb_2", 0, (9.64, 2.95, 1.13)),
    BoneDef("j_bulb_3", 0, (11.39, 2.95, 1.13)),
    BoneDef("j_clip", 0, (9.72, 1.07, -12.77)),
    BoneDef("j_switch", 0, (6.24, 1.33, 1.26)),
    BoneDef("j_switch_cover", 0, (6.24, 1.52, 1.74)),
    BoneDef("tag_brass", 0, (9.64, 2.95, 1.13)),
    BoneDef("tag_flash", 0, (41.0, 0.0, 2.16)),
    BoneDef("tag_fx_1", 0, (2.05, 0.0, 2.74)),
    BoneDef("j_charging_hinge", 1, (0.76, 0.05, -0.02)),
)

BONES_FG42_SCOPED: tuple[BoneDef, ...] = (
    BoneDef("j_gun", -1, (0.0, 0.0, 0.0)),
    BoneDef("j_bolt", 0, (7.66, -1.96, 1.90)),
    BoneDef("j_clip", 0, (0.76, 0.98, 2.56)),
    BoneDef("tag_bipod_left", 0, (12.50, 0.47, 1.71)),
    BoneDef("tag_bipod_right", 0, (12.50, -0.90, 1.71)),
    BoneDef("tag_brass", 0, (0.41, -0.72, 2.83)),
    BoneDef("tag_flash", 0, (26.67, -0.12, 2.76)),
    BoneDef("tag_iron_sights", 0, (0.63, -0.12, 4.39)),
    BoneDef("tag_scope", 0, (1.18, -0.18, 3.40)),
    BoneDef("tag_telescopic", 0, (1.14, 0.11, 4.28)),
)

BONES_COLT45: tuple[BoneDef, ...] = (
    BoneDef("j_gun", -1, (0.0, 0.0, 0.0)),
    BoneDef("j_bolt", 0, (-1.95, 0.07, 1.57)),
    BoneDef("j_clip", 0, (-1.34, 0.07, -1.24)),
    BoneDef("joint1", 0, (-2.12, 0.05, 0.27)),
    BoneDef("joint2", 0, (0.90, 0.44, 0.39)),
    BoneDef("tag_brass", 0, (0.96, -0.34, 1.12)),
    BoneDef("tag_flash", 0, (5.43, 0.08, 1.18)),
)

BONES_RIGID: tuple[BoneDef, ...] = (
    BoneDef("tag_origin", -1, (0.0, 0.0, 0.0)),
)

BONES_WORLD_WEAPON: tuple[BoneDef, ...] = (
    BoneDef("tag_origin", -1, (0.0, 0.0, 0.0)),
    BoneDef("tag_flash", 0, (18.0, 0.0, 1.0)),
)


def world_weapon_bones(tag_flash: Vec3) -> tuple[BoneDef, ...]:
    """Return a world-model skeleton with tag_flash positioned at the weapon's actual emitter."""
    return (
        BoneDef("tag_origin", -1, (0.0, 0.0, 0.0)),
        BoneDef("tag_flash", 0, tag_flash),
    )


# ---------------------------------------------------------------------------
# 1. CRYO CANNON (1945 Group 935 "Kaeltewaffe" — Chipped Wintertarnung + Dewar Flasks)
# ---------------------------------------------------------------------------


# Each primary shares a single opaque unlit sheet between its original lamps
# (left half), round instrument (top right) and maker's plate (bottom right).
# Keep a gutter around every island for DXT blocks and the smaller mip levels.
def _pack_lamps(mesh: MeshBuilder, start: int, material: str) -> None:
    for i in range(start, len(mesh.faces)):
        f = mesh.faces[i]
        if mesh.materials[f.mat_idx] == material:
            uv = [(0.03 + u * 0.44, 0.03 + v * 0.94) for u, v in (f.uv0, f.uv1, f.uv2)]
            mesh.faces[i] = replace(f, uv0=uv[0], uv1=uv[1], uv2=uv[2])


def _instrument_face(mesh: MeshBuilder, material: str, center: Vec3, radius: float,
                     sides: int, *, bezel: tuple[str, float, float] | None = None) -> None:
    """Single rear-facing disk. The player's right is -Y and the top is +Z."""
    x, y, z = center
    v = 0.25 if bezel else 0.75
    pivot = mesh.add_vert(center)
    rim = []
    lip = []
    for i in range(sides):
        a = math.tau * i / sides
        c, s = math.cos(a), math.sin(a)
        if bezel:
            _, outer, depth = bezel
            lip.append(mesh.add_vert((x - depth, y + outer * c, z + outer * s)))
        point = mesh.add_vert((x, y + radius * c, z + radius * s))
        rim.append((point, (0.75 - 0.22 * c, v - 0.22 * s)))
    for i, (vertex, uv) in enumerate(rim):
        nxt, next_uv = rim[(i + 1) % sides]
        mesh.add_tri(material, pivot, nxt, vertex, (0.75, v), next_uv, uv)
        if bezel:
            # A continuous annulus keeps the tangent frame and mip level
            # consistent across the diagonal of each narrow strip.
            j = (i + 1) % sides
            u0, u1 = i / sides, (i + 1) / sides
            mesh.add_tri(bezel[0], lip[i], vertex, nxt, (u0, 0.20), (u0, 0.24), (u1, 0.24))
            mesh.add_tri(bezel[0], lip[i], nxt, lip[j], (u0, 0.20), (u1, 0.24), (u1, 0.20))


def _fit_makers_plate(mesh: MeshBuilder, start: int, material: str) -> None:
    """Fit the lower tile directly to the rear wall, preserving its animation weights."""
    faces = [i for i in range(start, len(mesh.faces)) if mesh.faces[i].n0[0] < -0.999]
    if len(faces) != 2:
        raise ValueError("Expected one planar rear wall")
    points = [mesh.verts[j][0] for i in faces for j in
              (mesh.faces[i].v0, mesh.faces[i].v1, mesh.faces[i].v2)]
    _, ys, zs = zip(*points)

    def uv(index: int) -> tuple[float, float]:
        _, y, z = mesh.verts[index][0]
        return (0.53 + 0.44 * (max(ys) - y) / (max(ys) - min(ys)),
                0.53 + 0.44 * (max(zs) - z) / (max(zs) - min(zs)))

    for i in faces:
        f = mesh.faces[i]
        mesh.faces[i] = replace(f, mat_idx=mesh.mat(material), uv0=uv(f.v0), uv1=uv(f.v1), uv2=uv(f.v2))


def build_cryo_cannon(name: str, is_world: bool = False) -> MeshBuilder:
    bones = world_weapon_bones((41.0, 0.0, 2.16)) if is_world else BONES_TESLA
    m = MeshBuilder(name, bones, model_type="animated")
    b_gun = 0
    b_bolt = 0 if is_world else 1
    b_bulbs = (0, 0, 0) if is_world else (2, 3, 4)
    b_switch = 0 if is_world else 6

    hull = "mtl_bz_cryo_hull"   # Chipped Wintertarnung whitewash over Panzergrau steel
    dark = "mtl_bz_cryo_dark"   # Parkerized / blued steel
    glow = "mtl_bz_cryo_glow"   # Opaque unlit glacial cyan (#10a5f6) and instrument sheet
    brass = "mtl_bz_xbow_brass"  # Restrained weathered brass dial bezel/valve collars (<=10%, 4-slot cap)
    s_cyl = 6 if is_world else 8

    # Short folding stock with a thick upper tube and a vertical stamped heel.
    m.add_beveled_box(dark, (-6.42, 0.0, -1.96), (1.20, 2.55, 6.06), bevel=0.28, bone_idx=b_gun)
    m.add_tapered_prism(dark, (-6.35, 0.0, 0.38), (1.98, 0.0, 0.62), 0.99, 1.08, sides=s_cyl, bone_idx=b_gun, cap_start=False, cap_end=False)
    m.add_tapered_prism(dark, (-6.30, 0.0, -4.20), (-0.72, 0.0, 0.38), 0.48, 0.41, sides=4, bone_idx=b_gun, cap_start=False, cap_end=False)
    m.add_tapered_prism(dark, (0.91, 0.0, 0.62), (2.52, 0.0, 0.62), 1.23, 1.31, sides=s_cyl, bone_idx=b_gun, cap_end=False)
    m.add_tapered_prism(brass, (1.22, 0.0, 0.62), (1.59, 0.0, 0.62), 1.30, 1.30, sides=s_cyl, bone_idx=b_gun, cap_start=False)

    # A swept palm swell joins the sloping grip tang below the stock socket.
    m.add_beveled_box(dark, (1.46, 0.0, -1.32), (3.82, 2.08, 1.24), bevel=0.29, bone_idx=b_gun, rot_xyz=(0.0, -9.0, 0.0))
    grip_sections = (
        (-0.49, -5.94, 0.91, 0.65, 0.24),
        (-0.52, -5.66, 1.17, 0.91, 0.27),
        (-0.05, -3.67, 1.02, 0.86, 0.23),
        (0.62, -1.45, 0.92, 0.78, 0.19),
    )
    grip_rings = []
    for x, z, half_length, half_width, chamfer in grip_sections:
        rear, front = x - half_length, x + half_length
        inset = half_width - chamfer
        grip_rings.append((
            (rear, -inset, z), (rear + chamfer, -half_width, z),
            (front - chamfer, -half_width, z), (front, -inset, z),
            (front, inset, z), (front - chamfer, half_width, z),
            (rear + chamfer, half_width, z), (rear, inset, z),
        ))
    for lower, upper in zip(grip_rings, grip_rings[1:]):
        for i in range(len(lower)):
            j = (i + 1) % len(lower)
            m.add_quad(dark, lower[i], lower[j], upper[j], upper[i], bone_idx=b_gun)
    for cap in (tuple(reversed(grip_rings[0])), grip_rings[-1]):
        for i in range(1, len(cap) - 1):
            m.add_tri(dark, *(m.add_vert(point, b_gun) for point in (cap[0], cap[i], cap[i + 1])))

    # A visible trigger sits within the open, bridged guard.
    m.add_beveled_box(dark, (1.75, 0.0, -4.11), (2.83, 0.82, 0.39), bevel=0.09, bone_idx=b_gun)
    m.add_box(dark, (3.13, 0.0, -3.43), (0.41, 0.82, 1.50), bone_idx=b_gun, rot_xyz=(0.0, 18.0, 0.0))
    m.add_box(dark, (2.00, 0.0, -2.90), (0.19, 0.29, 1.13), bone_idx=b_gun, rot_xyz=(0.0, 19.0, 0.0))

    # Turned lip and recessed porcelain dial. Keep the needle in the same
    # texture as the ticks so the two cannot shimmer against each other.
    s_dial = 8 if is_world else 20
    m.add_tapered_prism(brass, (1.52, 0.0, 2.74), (2.42, 0.0, 2.74), 0.87, 0.80,
                        sides=s_dial, cap_start=False, cap_end=False)
    _instrument_face(m, glow, (1.58, 0.0, 2.74), 0.73, s_dial, bezel=(brass, 0.87, 0.06))

    # A deep rear casting sweeps up from the flasks into the radiator mount.
    receiver_sections = (
        (2.05, 2.04, -2.40, 3.23),
        (2.43, 2.36, -2.86, 3.30),
        (6.90, 1.86, -2.75, 3.30),
        (13.12, 1.86, -2.48, 3.30),
        (19.68, 1.65, -0.24, 3.16),
        (22.20, 1.53, 0.63, 3.26),
    )
    receiver_rings = []
    chamfer = 0.40
    for x, half_width, low_z, high_z in receiver_sections:
        inset = half_width - chamfer
        receiver_rings.append((
            (x, -inset, low_z), (x, inset, low_z),
            (x, half_width, low_z + chamfer), (x, half_width, high_z - chamfer),
            (x, inset, high_z), (x, -inset, high_z),
            (x, -half_width, high_z - chamfer), (x, -half_width, low_z + chamfer),
        ))
    receiver_materials = (dark, hull, dark, hull, hull, hull, dark, hull)
    stamped_faces = set()
    for section, (rear, front) in enumerate(zip(receiver_rings, receiver_rings[1:])):
        for i, material in enumerate(receiver_materials):
            j = (i + 1) % len(rear)
            u0, u1 = rear[0][0] * 0.12, front[0][0] * 0.12
            v0, v1 = i / len(rear), (i + 1) / len(rear)
            if section == 1 and i in (2, 6):
                # Fit one stamped plate to each cheek of the rear casting.
                u0, u1 = 0.02, 0.98
                v0, v1 = (0.95, 0.62) if i == 2 else (0.62, 0.95)
                stamped_faces.update((len(m.faces), len(m.faces) + 1))
            m.add_quad_uv(
                material, rear[i], rear[j], front[j], front[i],
                (u0, v0), (u0, v1), (u1, v1), (u1, v0), bone_idx=b_gun,
            )
    rear_cap = tuple(reversed(receiver_rings[0]))
    front_cap = receiver_rings[-1]
    for cap in (rear_cap, front_cap):
        for i in range(1, len(cap) - 1):
            points = (cap[0], cap[i], cap[i + 1])
            m.add_tri(dark, *(m.add_vert(point, b_gun) for point in points),
                      *((0.5 - y * 0.15, 0.5 - z * 0.11) for _, y, z in points))

    if not is_world:
        # Dressed edges on the casting catch the room light on either
        # side of the dial. Keep the fasteners on the fixed casting.
        for side in (-1, 1):
            m.add_beveled_box(hull, (2.02, side * 1.51, 1.40), (0.20, 0.42, 3.12), bevel=0.09)
            for z in (0.26, 2.56):
                m.add_tapered_prism(dark, (1.86, side * 1.51, z), (1.95, side * 1.51, z),
                                    0.16, 0.19, sides=6, cap_end=False)
                m.add_tapered_prism(brass, (1.82, side * 1.51, z), (1.87, side * 1.51, z),
                                    0.09, 0.12, sides=6, cap_end=False)

    # Shallow reinforced edges around the dorsal channel, below the sight aperture.
    for side in (-1, 1):
        m.add_box(hull, (8.10, side * 1.07, 3.31), (10.80, 0.24, 0.08), bone_idx=b_gun)
    m.add_box(dark, (8.10, 0.0, 3.30), (10.42, 1.89, 0.04), bone_idx=b_gun)

    # Hinged steel switch latch on left upper flank (skinned to j_switch)
    m.add_beveled_box(dark, (6.24, 1.97, 1.52), (1.08, 0.34, 0.86), bevel=0.0 if is_world else 0.08, bone_idx=b_switch)

    # An inboard saddle and two end cheeks frame the independently moving flasks.
    for saddle_z in (0.52, 3.56):
        m.add_box(dark, (9.64, 2.05, saddle_z), (6.28, 0.44, 0.34), bone_idx=b_gun)
    for end_x in (6.66, 12.62):
        cheek = len(m.faces)
        m.add_beveled_box(dark, (end_x, 2.63, 2.03), (0.55, 1.84, 3.38), bevel=0.12, bone_idx=b_gun)
        if end_x == 6.66:
            _fit_makers_plate(m, cheek, glow)
    m.add_tapered_prism(brass, (12.56, 2.76, 0.66), (14.87, 1.88, 0.66), 0.25, 0.24, sides=s_cyl, bone_idx=b_gun, cap_start=False, cap_end=False)
    s_flask = 6 if is_world else 8
    flask_y = 2.95
    jacket_r = 0.80
    jacket_lo, jacket_hi = 0.58, 3.61
    window_turn = 27.0
    facet_start = 90.0 + window_turn - 180.0 / s_flask
    facet_depth = jacket_r * math.cos(math.pi / s_flask)
    facet_half = jacket_r * math.sin(math.pi / s_flask)
    # The shoulders and rolled cage bands stay with each Dewar during reload.
    flask_profile = (
        (dark, 0.02, 0.39, 0.60, 0.72),
        (hull, 0.39, jacket_lo, 0.72, jacket_r),
        (hull, jacket_hi, 3.79, jacket_r, 0.79),
        (dark, 3.79, 4.11, 0.79, 0.72),
        (dark, 4.11, 4.40, 0.72, 0.43),
        (hull, 4.40, 4.74, 0.43, 0.46),
    )
    lamps = len(m.faces)
    for b_idx, bx in zip(b_bulbs, (7.89, 9.64, 11.39)):
        for section, (material, lo, hi, r_lo, r_hi) in enumerate(flask_profile):
            m.add_tapered_prism(
                material, (bx, flask_y, lo), (bx, flask_y, hi), r_lo, r_hi,
                sides=s_flask, bone_idx=b_idx, cap_start=section == 0,
                cap_end=section == len(flask_profile) - 1, angle_offset_deg=facet_start,
            )

        for i in range(1, s_flask):
            a0 = math.radians(facet_start + 360.0 * i / s_flask)
            a1 = math.radians(facet_start + 360.0 * (i + 1) / s_flask)
            x0, y0 = bx + jacket_r * math.cos(a0), flask_y + jacket_r * math.sin(a0)
            x1, y1 = bx + jacket_r * math.cos(a1), flask_y + jacket_r * math.sin(a1)
            m.add_quad(dark, (x0, y0, jacket_lo), (x1, y1, jacket_lo), (x1, y1, jacket_hi), (x0, y0, jacket_hi), bone_idx=b_idx)

        # Inset the opaque cyan face into the rearward-facing jacket facet.
        window_rings = []
        for half, depth, lo, hi in ((facet_half, facet_depth, jacket_lo, jacket_hi), (0.18, facet_depth - 0.062, 0.76, 3.39)):
            window_rings.append([
                v_add((bx, flask_y, 0.0), rot_z((u, depth, z), window_turn))
                for u, z in ((half, lo), (-half, lo), (-half, hi), (half, hi))
            ])
        rim, window = window_rings
        for i in range(4):
            j = (i + 1) % 4
            m.add_quad(dark, rim[i], rim[j], window[j], window[i], bone_idx=b_idx)
        m.add_quad_uv(glow, *window, bone_idx=b_idx)

    # Bold right-flank dark-steel condenser housing + narrow cold indicator slit (x=10..21, y=-2.8, ~11u x 3.2u)
    m.add_tapered_prism(dark, (10.0, -2.75, 1.25), (21.0, -2.75, 1.25), 1.44, 1.40, sides=s_cyl, bone_idx=b_gun)
    for cx in ((13.0, 18.0) if is_world else (11.8, 15.5, 19.2)):
        m.add_tapered_prism(hull, (cx - 0.26, -2.75, 1.25), (cx + 0.26, -2.75, 1.25), 1.56, 1.56, sides=s_cyl, bone_idx=b_gun)
    m.add_box(glow, (15.5, -4.16, 1.25), (6.4, 0.14, 0.28), bone_idx=b_gun)
    _pack_lamps(m, lamps, glow)
    m.add_tapered_prism(brass, (20.8, -2.75, 1.25), (23.2, -1.25, 1.72), 0.38, 0.32, sides=s_flask, bone_idx=b_gun, cap_start=False, cap_end=False)

    # Animated cryo-vent bolt shroud (skinned to j_bolt)
    m.add_tapered_prism(dark, (15.8, 1.79, 1.55), (19.4, 1.79, 1.55), 0.50, 0.42, sides=s_flask, bone_idx=b_bolt)

    # Five stepped fins carry almost to the bell, with a deep valley between each.
    s_barrel = 8 if is_world else 12
    barrel_z = 2.16
    m.add_tapered_prism(dark, (21.0, 0.0, barrel_z), (35.62, 0.0, barrel_z), 1.50, 1.30, sides=s_barrel, bone_idx=b_gun, cap_start=False, cap_end=False)
    m.add_tapered_prism(hull, (21.62, 0.0, barrel_z), (22.48, 0.0, barrel_z), 1.96, 1.79, sides=s_barrel, bone_idx=b_gun)
    for i in range(5):
        x = 22.91 + i * 2.69
        radius = 2.39 - i * 0.032
        m.add_tapered_prism(dark, (x - 0.48, 0.0, barrel_z), (x + 0.48, 0.0, barrel_z), radius, radius - 0.12, sides=s_barrel, bone_idx=b_gun)

    # One continuous bell profile from the narrow neck around the lip into the throat.
    bell_profile = (
        (34.42, 1.30), (35.61, 1.46), (37.90, 2.25), (40.40, 2.35),
        (40.67, 2.39), (40.89, 2.26), (40.78, 2.04), (36.92, 1.24),
    )
    bell_rings = []
    for i, (x, radius) in enumerate(bell_profile):
        x0, r0 = bell_profile[max(0, i - 1)]
        x1, r1 = bell_profile[min(i + 1, len(bell_profile) - 1)]
        ring = []
        for side in range(s_barrel):
            angle = math.tau * side / s_barrel
            y, z = math.cos(angle), math.sin(angle)
            vert = m.add_vert((x, radius * y, barrel_z + radius * z), b_gun)
            normal = v_norm((r0 - r1, (x1 - x0) * y, (x1 - x0) * z))
            ring.append((vert, normal))
        bell_rings.append(ring)
    for i, (back, front) in enumerate(zip(bell_rings, bell_rings[1:])):
        material = hull if 4 <= i <= 5 else dark
        v0, v1 = i / len(bell_profile), (i + 1) / len(bell_profile)
        for side in range(s_barrel):
            next_side = (side + 1) % s_barrel
            a, na = back[side]
            b, nb = back[next_side]
            c, nc = front[next_side]
            d, nd = front[side]
            u0, u1 = side / s_barrel, (side + 1) / s_barrel
            m.add_tri(material, a, b, c, (u0, v0), (u1, v0), (u1, v1), na, nb, nc)
            m.add_tri(material, a, c, d, (u0, v0), (u1, v1), (u0, v1), na, nc, nd)
    throat_x, throat_r = bell_profile[-1]
    throat_center = m.add_vert((throat_x, 0.0, barrel_z), b_gun)
    throat_verts = [index for index, _ in bell_rings[-1]]
    throat_uvs = []
    for index in throat_verts:
        _, y, z = m.verts[index][0]
        throat_uvs.append((0.5 + 0.45 * y / throat_r, 0.5 + 0.45 * (z - barrel_z) / throat_r))
    for i, a in enumerate(throat_verts):
        j = (i + 1) % len(throat_verts)
        m.add_tri(dark, throat_center, a, throat_verts[j], (0.5, 0.5), throat_uvs[i], throat_uvs[j])

    # Forged annular sight, centered at (3.8, 0, 5.10) with an open 1.82u aperture.
    m.add_beveled_box(dark, (3.8, 0.0, 3.61), (0.44, 0.72, 1.11), bevel=0.08, bone_idx=b_gun)
    sight_sides = 10 if is_world else 16
    sight_profile = ((3.64, 0.91), (3.64, 1.13), (3.96, 1.13), (3.96, 0.91))
    for i in range(sight_sides):
        a0 = math.tau * i / sight_sides
        a1 = math.tau * ((i + 1) % sight_sides) / sight_sides
        for j, (x0, r0) in enumerate(sight_profile):
            x1, r1 = sight_profile[(j + 1) % len(sight_profile)]
            m.add_quad(
                hull if j == 0 else dark,
                (x0, r0 * math.cos(a0), 5.10 + r0 * math.sin(a0)),
                (x0, r0 * math.cos(a1), 5.10 + r0 * math.sin(a1)),
                (x1, r1 * math.cos(a1), 5.10 + r1 * math.sin(a1)),
                (x1, r1 * math.cos(a0), 5.10 + r1 * math.sin(a0)),
                bone_idx=b_gun,
            )

    # Reserve the upper band of the steel atlas for the receiver's stamped side plates.
    steel_idx = m.materials.index(dark)
    for i, face in enumerate(m.faces):
        if face.mat_idx == steel_idx and i not in stamped_faces:
            uv0, uv1, uv2 = ((u, 0.04 + 0.48 * v) for u, v in (face.uv0, face.uv1, face.uv2))
            m.faces[i] = replace(face, uv0=uv0, uv1=uv1, uv2=uv2)

    return m


# ---------------------------------------------------------------------------
# 2. MULTI-CROSSBOW (1945 Stacked Leaf-Spring Prods + Left 3-Bolt Cassette + ZFG42 Scope)
# ---------------------------------------------------------------------------


def _add_crossbow_strap(
    mesh: MeshBuilder,
    material: str,
    path: Sequence[Vec3],
    width_axis: Vec3,
    width: float,
    thickness: float | Sequence[float],
) -> None:
    """Sweep a solid rectangular strip around a crossbow fitting."""
    half_width = v_scale(width_axis, width * 0.5)
    depths = [thickness] * len(path) if isinstance(thickness, (int, float)) else thickness
    rings = []
    for i, (point, depth) in enumerate(zip(path, depths)):
        tangent = v_sub(path[min(i + 1, len(path) - 1)], path[max(i - 1, 0)])
        half_depth = v_scale(v_norm(v_cross(width_axis, tangent)), depth * 0.5)
        rings.append([
            v_sub(v_sub(point, half_width), half_depth),
            v_sub(v_add(point, half_width), half_depth),
            v_add(v_add(point, half_width), half_depth),
            v_add(v_sub(point, half_width), half_depth),
        ])
    mesh.add_quad(material, *rings[0])
    for a, b in zip(rings, rings[1:]):
        for i in range(4):
            j = (i + 1) % 4
            mesh.add_quad(material, a[i], b[i], b[j], a[j])
    mesh.add_quad(material, *reversed(rings[-1]))


def _add_crossbow_bolt(
    mesh: MeshBuilder,
    origin: Vec3,
    sides: int,
    bone_idx: int = 0,
) -> None:
    """Use the same bolt profile in the rail, cassette and rigid projectile."""
    metal = "mtl_bz_xbow_metal"
    glow = "mtl_bz_xbow_glow"
    lamps = len(mesh.faces)
    sections = (
        (-5.08, 0.105, metal), (+2.10, 0.12, glow), (+2.19, 0.35, glow),
        (+3.24, 0.35, glow), (+3.34, 0.26, metal),
    )
    # The world bolt keeps two barbs without the intermediate turned shoulders.
    if sides == 4:
        sections += ((+4.08, 0.15, metal), (+4.16, 0.26, metal), (+5.60, 0.00, metal))
    else:
        sections += (
            (+3.55, 0.23, metal), (+3.60, 0.34, metal), (+4.12, 0.19, metal),
            (+4.17, 0.28, metal), (+4.68, 0.15, metal), (+4.73, 0.23, metal),
            (+5.60, 0.00, metal),
        )
    radial = [(math.cos(math.tau * i / sides), math.sin(math.tau * i / sides)) for i in range(sides)]
    rings = [
        [mesh.add_vert(v_add(origin, (x, y * r, z * r)), bone_idx) for y, z in radial]
        for x, r, _ in sections
    ]
    for i, (a, b) in enumerate(zip(rings, rings[1:])):
        x0, _, finish = sections[i]
        x1, r1, _ = sections[i + 1]
        for j in range(sides):
            k = (j + 1) % sides
            u0, u1 = 0.72 * j / sides, 0.72 * (j + 1) / sides
            uv_length = 1.0 if finish == glow else 0.71
            v0, v1 = (x0 + 5.6) / 11.2 * uv_length, (x1 + 5.6) / 11.2 * uv_length
            mesh.add_tri(finish, a[j], a[k], b[k], (u0, v0), (u1, v0), (u1, v1))
            if r1:
                mesh.add_tri(finish, a[j], b[k], b[j], (u0, v0), (u1, v1), (u0, v1))
    # Two rounded-in-profile amber tines leave an open string notch.
    nock = (
        (-5.00, -0.15), (-5.00, +0.15), (-5.60, +0.19), (-5.60, +0.08),
        (-5.36, +0.065), (-5.36, -0.065), (-5.60, -0.08), (-5.60, -0.19),
    )
    bottom, top = [
        [v_add(origin, (x, y, z)) for x, y in nock] for z in (-0.108, +0.108)
    ]
    for i in range(len(nock)):
        j = (i + 1) % len(nock)
        mesh.add_quad(glow, bottom[i], bottom[j], top[j], top[i], bone_idx=bone_idx)
    for region in ((0, 1, 4, 5), (1, 2, 3, 4), (0, 5, 6, 7)):
        mesh.add_quad(glow, *(top[i] for i in region), bone_idx=bone_idx)
        mesh.add_quad(glow, *(bottom[i] for i in reversed(region)), bone_idx=bone_idx)
    _pack_lamps(mesh, lamps, glow)
    for fdeg in (0.0, 120.0, 240.0):
        angle = math.radians(fdeg)
        y, z = math.cos(angle), math.sin(angle)
        vane = [
            v_add(origin, (x, y * r, z * r))
            for x, r in ((-5.00, 0.10), (-2.54, 0.10), (-3.03, 0.28), (-4.89, 0.47))
        ]
        if sides == 4:
            a, b, c = [mesh.add_vert(vane[i], bone_idx) for i in (0, 1, 3)]
            mesh.add_tri(metal, a, b, c)
            mesh.add_tri(metal, a, c, b)
        else:
            mesh.add_quad(metal, *vane, bone_idx=bone_idx, double_sided=True)


def build_multi_crossbow(name: str, is_world: bool = False) -> MeshBuilder:
    bones = world_weapon_bones((26.67, -0.12, 2.76)) if is_world else BONES_FG42_SCOPED
    m = MeshBuilder(name, bones, model_type="animated")
    b_gun = 0
    b_bolt = 0 if is_world else 1  # j_bolt: right-side steel cocking sled (7.66, -1.96, 1.90)
    b_clip = 0 if is_world else 2  # j_clip: left-side removable 3-bolt cassette (0.76, 0.98, 2.56)

    wood = "mtl_bz_xbow_wood"    # Oiled straight-grain dark walnut (#583520)
    metal = "mtl_bz_xbow_metal"  # Stamped blued steel (#2a2e33)
    brass = "mtl_bz_xbow_brass"  # Weathered brass scope turrets only
    s_cyl = 6 if is_world else 10

    # Continuous walnut butt, raised comb and curved wrist. The grip falls in
    # the donor hand envelope, while the butt widens into a thin steel plate.
    stock_sections = (
        (-10.17, 0.64, -3.86, 1.18),
        (-10.02, 0.77, -4.02, 1.35),
        (-9.84, 0.80, -3.98, 1.35),
        (-8.07, 0.83, -3.45, 1.35),
        (-5.83, 0.79, -2.77, 1.40),
        (-4.78, 0.76, -2.47, 1.36),
        (-4.29, 0.70, -2.38, 1.21),
        (-3.58, 0.60, -2.45, 0.80),
        (-2.66, 0.53, -2.63, 0.56),
        (-1.69, 0.58, -2.78, 0.80),
        (-0.84, 0.67, -2.40, 1.19),
        (+0.12, 0.77, -1.38, 1.62),
        (+1.80, 0.93, +0.12, 2.03),
    )
    if is_world:
        stock_sections = stock_sections[:3] + stock_sections[4:6] + stock_sections[7:10] + stock_sections[11:]
    section_profile = (
        (-0.56, 0.0), (+0.56, 0.0), (+1.0, 0.16), (+1.0, 0.83),
        (+0.52, 1.0), (-0.52, 1.0), (-1.0, 0.83), (-1.0, 0.16),
    )
    stock_rings = [
        [(x, half_width * y, heel + (comb - heel) * z) for y, z in section_profile]
        for x, half_width, heel, comb in stock_sections
    ]
    stock_indices = [[m.add_vert(point) for point in ring] for ring in stock_rings]
    normals = []
    for i, ring in enumerate(stock_rings):
        prev = stock_rings[max(i - 1, 0)]
        next_ring = stock_rings[min(i + 1, len(stock_rings) - 1)]
        normals.append([
            v_cross(v_sub(ring[(j + 1) % 8], ring[j - 1]), v_sub(next_ring[j], prev[j]))
            for j in range(8)
        ])
    for i, (a, b) in enumerate(zip(stock_indices, stock_indices[1:])):
        finish = metal if i < 2 else wood
        v0, v1 = ((stock_sections[i + end][0] + 10.17) * 0.065 for end in (0, 1))
        na, nb = normals[i:i + 2]
        for j in range(8):
            k = (j + 1) % 8
            u0, u1 = j / 8, (j + 1) / 8
            m.add_tri(finish, a[j], a[k], b[k], (u0, v0), (u1, v0), (u1, v1), na[j], na[k], nb[k])
            m.add_tri(finish, a[j], b[k], b[j], (u0, v0), (u1, v1), (u0, v1), na[j], nb[k], nb[j])
    butt_rim = stock_rings[0][::-1]
    butt_indices = stock_indices[0][::-1]
    butt_uv = [(0.14 + 0.103 * y / 0.64, 0.879 + 0.10 * (z + 3.86) / 5.04) for _, y, z in butt_rim]
    for i in range(1, len(butt_rim) - 1):
        m.add_tri(metal, butt_indices[0], butt_indices[i], butt_indices[i + 1],
                  butt_uv[0], butt_uv[i], butt_uv[i + 1])
        m.add_tri(wood, stock_indices[-1][0], stock_indices[-1][i], stock_indices[-1][i + 1])

    m.add_tapered_prism(wood, (1.5, 0.0, 1.14), (17.2, 0.0, 1.32), 1.26, 1.02, sides=s_cyl, bone_idx=b_gun, scale_y=0.82, scale_z=0.84)
    # Fixed lever loop, swept below the wrist so the trigger opening
    # remains legible from both rear views.
    _add_crossbow_strap(m, metal, (
        (2.75, 0.0, 0.86), (3.06, 0.0, -0.38), (2.83, 0.0, -1.11),
        (2.00, 0.0, -1.53), (1.34, 0.0, -2.04), (0.41, 0.0, -3.16),
        (-0.36, 0.0, -3.50), (-1.0, 0.0, -3.23), (-1.71, 0.0, -2.40),
    ), (0.0, 1.0, 0.0), 0.40, 0.19)
    m.add_box(metal, (1.54, 0.0, -0.16), (0.23, 0.16, 1.14), bone_idx=b_gun, rot_xyz=(0.0, -18.0, 0.0))

    # Shallow stamped receiver with a raised side seam and an open
    # three-channel flight rail. The narrow ribs leave the loaded bolt visible.
    receiver = len(m.faces)
    m.add_beveled_box(metal, (3.91, 0.0, 1.76), (8.65, 3.18, 0.91), bevel=0.13, bone_idx=b_gun)

    def receiver_uv(index: int) -> tuple[float, float]:
        x, y, z = m.verts[index][0]
        along = (x + 0.415) / 8.65
        return (0.028 + 0.72 * (along if y > 0.0 else 1.0 - along), 0.754 + 0.122 * (z - 1.435) / 0.65)

    for i in range(receiver, len(m.faces)):
        face = m.faces[i]
        if abs(face.n0[1]) > 0.99:
            m.faces[i] = replace(face, uv0=receiver_uv(face.v0), uv1=receiver_uv(face.v1),
                                 uv2=receiver_uv(face.v2))

    m.add_box(metal, (14.72, 0.0, 1.86), (15.44, 2.86, 0.68), bone_idx=b_gun, uv_scale=0.054)
    for y in (-1.40, -0.49, +0.49, +1.40):
        m.add_box(metal, (14.72, y, 2.39), (15.42, 0.19, 0.43), bone_idx=b_gun, uv_scale=0.044)
    if not is_world:
        # The world receiver carries the seam in its stamped atlas.
        for side in (-1.0, 1.0):
            m.add_box(metal, (3.91, side * 1.57, 2.14), (8.45, 0.18, 0.22), bone_idx=b_gun)

    # A fixed right-hand channel surrounds the donor's moving steel sled.
    for z in (1.59, 2.21):
        m.add_box(metal, (7.66, -1.79, z), (4.9, 0.56, 0.13), bone_idx=b_gun)
    m.add_box(metal, (7.66, -1.91, 1.90), (3.9, 0.40, 0.38), bone_idx=b_bolt)
    m.add_tapered_prism(metal, (7.66, -2.03, 1.90), (7.66, -2.84, 1.90),
                        0.22, 0.26, sides=4 if is_world else 8, bone_idx=b_bolt, cap_start=False)

    if not is_world:
        # A pressed reveal across the flat rear wall. This leaves the
        # upgrade stamps and the separate moving plate unobstructed.
        for z in (1.41, 2.11):
            m.add_beveled_box(metal, (-0.415, 0, z), (0.09, 3.00, 0.095), bevel=0.04)

    # The left-facing cassette window exposes both ends of all three bolts.
    # Its narrow frame and ammunition ride on j_clip with the donor reload.
    bolt_sides = 4 if is_world else 6
    _add_crossbow_bolt(m, (15.8, 0.0, 2.68), bolt_sides, b_gun)
    back, rim, opening = (
        [(x0, y, z0), (x0, y, z1), (x1, y, z1), (x1, y, z0)]
        for x0, x1, y, z0, z1 in (
            (0.39, 12.12, 1.49, -0.07, 2.75),
            (0.39, 12.12, 2.88, -0.07, 2.75),
            (0.59, 11.93, 2.88, 0.11, 2.57),
        )
    )
    inside = [(x, 1.56, z) for x, _, z in opening]
    for i in range(4):
        j = (i + 1) % 4
        wall = len(m.faces)
        m.add_quad(metal, back[i], back[j], rim[j], rim[i], bone_idx=b_clip, uv_scale=0.054)
        if i == 0:
            _fit_makers_plate(m, wall, "mtl_bz_xbow_glow")
        m.add_quad(metal, rim[i], rim[j], opening[j], opening[i], bone_idx=b_clip, uv_scale=0.054)
        m.add_quad(metal, opening[i], opening[j], inside[j], inside[i], bone_idx=b_clip, uv_scale=0.054)
    m.add_quad(metal, *inside, bone_idx=b_clip, uv_scale=0.058)
    m.add_quad(metal, *reversed(back), bone_idx=b_clip, uv_scale=0.054)
    for z in (0.46, 1.34, 2.22):
        _add_crossbow_bolt(m, (6.26, 2.54, z), bolt_sides, b_clip)

    # Three continuous leaf springs, staggered in length beneath the front riser.
    m.add_box(metal, (21.1, 0.0, 1.78), (2.6, 5.5, 1.58), bone_idx=b_gun)
    for side in (-1.0, +1.0):
        def flank(points: Sequence[Vec3]) -> list[Vec3]:
            return [(x, y * side, z) for x, y, z in points]

        # Roll the end of the long leaf back into an open eye. Shorter
        # leaves follow the same camber and end under the clamp saddles.
        hook = (
            (16.01, 12.58, 1.80), (15.62, 12.61, 1.78), (15.34, 12.39, 1.77),
            (15.34, 12.09, 1.79), (15.56, 11.91, 1.82), (15.82, 11.93, 1.84),
        )
        for leaf, (span, samples) in enumerate(((1.0, 5), (0.76, 3), (0.58, 2))):
            if not is_world:
                samples += 1
            path = []
            for i in range(samples):
                t = span * i / (samples - 1)
                path.append((20.88 - 4.47 * t ** 2.25, 2.45 + 9.85 * t,
                             2.44 - 0.60 * t ** 1.4 - leaf * 0.31))
            # The last leaf rolls into the hook as one piece.
            if leaf == 0:
                depths = [0.95 - 0.57 * (i / (samples - 1)) ** 3 for i in range(samples)]
                path.extend(hook)
                depths.extend([0.30] * len(hook))
            else:
                depths = [0.95] * samples
            _add_crossbow_strap(m, metal, flank(path), (0.0, 0.0, 1.0), 0.28, depths)

        # Dark steel U-bolts encircle the spring stack. The exposed legs
        # terminate at the bottom leaf, with small nuts on the viewmodel.
        for cx, cy, cz, bottom in ((20.55, 5.25, 2.67, 1.63), (19.55, 8.42, 2.48, 1.65)):
            clamp_path = (
                (cx + 0.61, cy, bottom), (cx + 0.61, cy, cz - 0.16),
                (cx + 0.40, cy, cz), (cx - 0.40, cy, cz),
                (cx - 0.61, cy, cz - 0.16), (cx - 0.61, cy, bottom),
            )
            if is_world:
                clamp_path = clamp_path[:1] + clamp_path[2:4] + clamp_path[-1:]
            _add_crossbow_strap(m, metal, flank(clamp_path), (0.0, 1.0, 0.0), 0.20, 0.18)
            if not is_world:
                for dx in (-0.61, +0.61):
                    m.add_tapered_prism(metal, (cx + dx, side * cy, bottom - 0.06),
                                        (cx + dx, side * cy, bottom + 0.09), 0.18, 0.18, sides=6)

        # The taut string seats inside each eye, where the serving
        # thickens around the attachment and at the loaded bolt's nock.
        eye = flank((hook[-1],))[0]
        nock = (10.30, 0.0, 2.67)
        serving = v_add(eye, v_scale(v_sub(nock, eye), 0.075))
        center_wrap = v_add(nock, v_scale(v_sub(eye, nock), 0.050))
        string_start = len(m.faces)
        m.add_tapered_prism(metal, eye, nock, 0.095, 0.095, sides=4,
                            cap_start=False, cap_end=False)
        for start, end in ((eye, serving), (center_wrap, nock)):
            m.add_tapered_prism(metal, start, end, 0.127, 0.127, sides=3,
                                cap_start=False, cap_end=False)
        for i in range(string_start, len(m.faces)):
            face = m.faces[i]
            uv0, uv1, uv2 = [(0.46 + 0.27 * u, 0.892 + 0.08 * v) for u, v in (face.uv0, face.uv1, face.uv2)]
            m.faces[i] = replace(face, uv0=uv0, uv1=uv1, uv2=uv2)

    # Flat-tread open stirrup, canted down below the reticle.
    _add_crossbow_strap(m, metal, (
        (21.95, -2.22, 1.48), (24.92, -2.14, 0.80), (26.39, -1.50, 0.55),
        (26.39, +1.50, 0.55), (24.92, +2.14, 0.80), (21.95, +2.22, 1.48),
    ), (0.0, 0.0, 1.0), 0.32, 0.34)

    # ZFG42 with recessed opaque lens seats, a narrow center tube, and
    # broad ocular/objective bells. Flatten its section to preserve ADS.
    scope_y, scope_z = -0.18, 3.01
    scope_sides = 6 if is_world else 16
    for x in (0.70, 5.25):
        m.add_box(metal, (x, scope_y, 2.45), (0.51, 0.83, 0.53), bone_idx=b_gun)
    scope_sections = (
        (-1.62, 0.40), (-1.99, 0.41), (-1.99, 0.54), (-1.17, 0.54),
        (+0.48, 0.27), (+4.96, 0.27), (+6.29, 0.49),
        (+7.98, 0.54), (+7.98, 0.41), (+7.63, 0.39),
    )
    radial = [(math.cos(math.tau * j / scope_sides), math.sin(math.tau * j / scope_sides))
              for j in range(scope_sides)]
    scope_rings = [
        [m.add_vert((x, scope_y + r * 1.47 * y, scope_z + r * z)) for y, z in radial]
        for x, r in scope_sections
    ]
    barrel_normals = [(0.0, y / 1.47, z) for y, z in radial]
    for i, (a, b) in enumerate(zip(scope_rings, scope_rings[1:])):
        v0, v1 = (0.855 + (i + end) * 0.004 for end in (0, 1))
        for j in range(scope_sides):
            k = (j + 1) % scope_sides
            u0, u1 = (0.80 + 0.18 * (j + end) / scope_sides for end in (0, 1))
            # Turned lips keep a hard face normal. The barrel uses continuous radial normals.
            n0, n1 = (None, None) if i in (0, 1, 7, 8) else (barrel_normals[j], barrel_normals[k])
            m.add_tri(metal, a[j], a[k], b[k], (u0, v0), (u1, v0), (u1, v1), n0, n1, n1)
            m.add_tri(metal, a[j], b[k], b[j], (u0, v0), (u1, v1), (u0, v1), n0, n1, n0)
    # Keep the reflections on both opaque faces through both finish swaps.
    lens_uv = [(0.75 - 0.22 * y, 0.25 - 0.22 * z) for y, z in radial]
    for ring, step in ((scope_rings[0], -1), (scope_rings[-1], 1)):
        for j in range(1, scope_sides - 1):
            a, b = j * step, (j + 1) * step
            m.add_tri("mtl_bz_xbow_glow", ring[0], ring[a], ring[b], lens_uv[0], lens_uv[a], lens_uv[b])

    m.add_box(metal, (3.06, scope_y, 3.00), (0.81, 0.77, 0.48), bone_idx=b_gun)
    m.add_tapered_prism(brass, (3.06, scope_y, 3.20), (3.06, scope_y, 3.55),
                        0.24, 0.23, sides=5 if is_world else 8, bone_idx=b_gun, cap_start=False)
    m.add_tapered_prism(brass, (3.06, 0.20, 3.02), (3.06, 0.60, 3.02),
                        0.22, 0.21, sides=5 if is_world else 8, bone_idx=b_gun, cap_start=False)

    return m


def build_crossbow_bolt() -> MeshBuilder:
    """Build the opaque amber 11.2u projectile shown in the cassette."""
    m = MeshBuilder("bz_crossbow_bolt", BONES_RIGID, model_type="rigid")
    _add_crossbow_bolt(m, (0.0, 0.0, 0.0), sides=8)
    return m


# ---------------------------------------------------------------------------
# 3. BLADE BOOMERANG (WWII Aircraft Propeller Tri-Blade — Cold Steel + Crimson Hub/Tip Pellets)
# ---------------------------------------------------------------------------


_BOOMERANG_HELD_HUB = (0.35, 0.0, 2.05)
_BOOMERANG_HELD_AXIS = v_norm((-0.72, 0.42, 0.55))


def _paddle_blade_width(u: float, root: float, peak: float) -> float:
    """Narrow shank, broad paddle and an elliptical tip closing at the span limit."""
    flare = min(u / 0.68, 1.0)
    round_tip = max(0.0, (u - 0.74) / 0.26)
    return (root + (peak - root) * flare**2 * (3.0 - 2.0 * flare)) * math.sqrt(max(0.0, 1.0 - round_tip**2))


def _boomerang_blade_direction(radial: Vec3, side: Vec3, u: float) -> Vec3:
    sweep = math.radians(8.0 * u)
    return v_add(v_scale(radial, math.cos(sweep)), v_scale(side, math.sin(sweep)))


def _add_boomerang_airfoil(
    m: MeshBuilder, hub: Vec3, axis: Vec3, radial: Vec3, scale: float, root_radius: float, tip_radius: float,
    wrapped: bool,
) -> None:
    """Build both faces of a twisted paddle with a continuous spanwise grain."""
    steel = "mtl_bz_blade_steel"
    side = v_cross(axis, radial)
    shank = (0.0, 0.10, 0.21, 0.26) if wrapped else (0.0, 0.18)
    stations = (*shank, 0.38, 0.57, 0.74, 0.85, 0.92, 0.97, 1.0)
    rings = []
    for u in stations:
        radius = root_radius + u * (tip_radius - root_radius)
        along = _boomerang_blade_direction(radial, side, u)
        center = v_add(hub, v_scale(along, radius))
        pitch = math.radians(7.0 - 11.0 * u)
        chord = v_add(v_scale(v_cross(axis, along), math.cos(pitch)), v_scale(axis, math.sin(pitch)))
        normal = v_cross(along, chord)
        width = _paddle_blade_width(u, 0.40, 1.15) * scale
        camber = width * (0.10 - 0.045 * u)
        if wrapped and 0.10 <= u <= 0.26:
            width += 0.11 * scale
            camber += 0.055 * scale
        offsets = ((-0.50, 0.0), (-0.12, camber), (0.50, 0.0), (-0.12, -camber))
        ring = [
            m.add_vert(v_add(center, v_add(v_scale(chord, span * width), v_scale(normal, height))))
            for span, height in offsets
        ]
        rings.append((ring, normal, chord))

    # Split shading across the edge, but interpolate it along each airfoil face.
    for j, (lower, upper) in enumerate(zip(rings, rings[1:])):
        a, na, ca = lower
        b, nb, cb = upper
        material = steel
        v0, v1 = stations[j], stations[j + 1]
        if wrapped and j == 1:
            material = "mtl_bz_blade_leather"
            v0, v1 = 0.0, 0.78
        elif wrapped and j == 2:
            material = "mtl_bz_blade_brass"
            v0, v1 = 0.66, 0.91
        for i, (across_a, across_b, face) in enumerate(((0.0, 0.38, 1), (0.38, 1.0, 1), (1.0, 0.38, -1), (0.38, 0.0, -1))):
            k = (i + 1) % 4
            da, db = (across_a - 0.38) * 0.56, (across_b - 0.38) * 0.56
            n0, n1 = (v_add(v_scale(na, face), v_scale(ca, d)) for d in (da, db))
            n2, n3 = (v_add(v_scale(nb, face), v_scale(cb, d)) for d in (da, db))
            uv0, uv1 = (across_a, v0), (across_b, v0)
            uv2, uv3 = (across_a, v1), (across_b, v1)
            if b[i] != b[k]:
                m.add_tri(material, a[i], b[i], b[k], uv0, uv2, uv3, n0, n2, n3)
            m.add_tri(material, a[i], b[k], a[k], uv0, uv3, uv1, n0, n3, n1)
    root = rings[0][0]
    m.add_tri(steel, root[0], root[1], root[2])
    m.add_tri(steel, root[0], root[2], root[3])


def _add_boomerang_blade_inserts(
    m: MeshBuilder, hub: Vec3, axis: Vec3, radial: Vec3, scale: float, root_radius: float, tip_radius: float,
    hole_depth: float, hole_sides: int,
) -> None:
    side = v_cross(axis, radial)

    def blade_point(u: float) -> Vec3:
        along = _boomerang_blade_direction(radial, side, u)
        return v_add(hub, v_scale(along, root_radius + u * (tip_radius - root_radius)))

    # Blind lightening marks on both faces. Sample the dark seam in the shared
    # leather map to shade the hole interiors without adding a material slot.
    for u, radius in ((0.42, 0.21), (0.59, 0.19), (0.75, 0.16)):
        center = blade_point(u)
        for face in (-1, 1):
            normal = v_scale(axis, face)
            floor = v_add(center, v_scale(normal, hole_depth))
            ids = []
            uvs = []
            for i in range(hole_sides):
                angle = face * math.tau * i / hole_sides
                ca, sa = math.cos(angle), math.sin(angle)
                delta = v_add(v_scale(radial, ca), v_scale(side, sa))
                ids.append(m.add_vert(v_add(floor, v_scale(delta, radius * scale))))
                uvs.append((0.103 + 0.0015 * ca, 0.103 + 0.0015 * sa))
            for i in range(1, hole_sides - 1):
                m.add_tri("mtl_bz_blade_leather", ids[0], ids[i], ids[i + 1], uvs[0], uvs[i], uvs[i + 1], normal, normal, normal)

    tip = blade_point(0.92)
    offset = v_scale(axis, 0.11 * scale)
    m.add_tapered_prism("mtl_bz_blade_glow", v_sub(tip, offset), v_add(tip, offset), 0.105 * scale, 0.105 * scale, sides=8)


def _add_boomerang_stirrup(m: MeshBuilder, hub: Vec3, hub_axis: Vec3, scale: float) -> None:
    """A closed steel stirrup with a leather palm rail and a rear hub mount."""
    steel = "mtl_bz_blade_steel"
    leather = "mtl_bz_blade_leather"
    lateral: Vec3 = (0.94, 0.34, 0.0)
    plane_normal = v_cross(lateral, (0.0, 0.0, 1.0))
    # Each row gives lateral offset, height and strap half-width. The broad
    # straight rail follows the donor's grip, with the bowed return alongside it.
    profile = (
        (0.03, 1.00, 0.14), (0.34, 0.79, 0.14), (0.42, 0.42, 0.22),
        (0.38, -0.91, 0.22), (0.19, -1.22, 0.14), (-0.30, -1.22, 0.12),
        (-0.61, -0.95, 0.12), (-0.70, -0.38, 0.12), (-0.57, 0.38, 0.12),
        (-0.28, 0.85, 0.12),
    )
    points = [
        v_scale(v_add(v_scale(lateral, x + 0.70 * clamp01((1.0 - z) / 0.70)), (0.0, 0.0, z)), scale)
        for x, z, _ in profile
    ]
    mount_side = v_norm(v_cross(hub_axis, (0.0, 0.0, 1.0)))
    mount = v_add(hub, v_scale(v_add(v_scale(mount_side, 0.62), v_scale(hub_axis, -0.18)), scale))
    m.add_tapered_prism(steel, points[0], mount, 0.20 * scale, 0.24 * scale, sides=8)

    sides = 8
    rings = []
    for i, point in enumerate(points):
        tangent = v_norm(v_sub(points[(i + 1) % len(points)], points[i - 1]))
        across = v_cross(plane_normal, tangent)
        half_width = profile[i][2] * scale
        half_depth = (0.16 if i in (2, 3) else 0.10) * scale
        ring = []
        for j in range(sides):
            angle = (j + 0.5) * math.tau / sides
            offset = v_add(v_scale(across, math.cos(angle) * half_width), v_scale(plane_normal, math.sin(angle) * half_depth))
            ring.append(m.add_vert(v_add(point, offset)))
        rings.append(ring)

    for i, ring in enumerate(rings):
        next_ring = rings[(i + 1) % len(rings)]
        material = leather if 1 <= i <= 3 else steel
        for j in range(sides):
            k = (j + 1) % sides
            uv0, uv1 = (j / sides, i / len(rings)), ((j + 1) / sides, i / len(rings))
            uv2, uv3 = ((j + 1) / sides, (i + 1) / len(rings)), (j / sides, (i + 1) / len(rings))
            m.add_tri(material, ring[j], ring[k], next_ring[k], uv0, uv1, uv2)
            m.add_tri(material, ring[j], next_ring[k], next_ring[j], uv0, uv2, uv3)


def _add_boomerang_hub(m: MeshBuilder, hub: Vec3, axis: Vec3, scale: float, sides: int) -> None:
    """Turn a single closed profile with bevels around both crimson inlays."""
    steel, brass, glow = "mtl_bz_blade_steel", "mtl_bz_blade_brass", "mtl_bz_blade_glow"
    profile = ((-0.35, 0.38), (-0.29, 0.43), (-0.29, 0.56), (-0.20, 0.82),
               (0.20, 0.82), (0.29, 0.56), (0.29, 0.43), (0.35, 0.38))
    materials = (steel, glow, brass, brass, brass, glow, steel)
    across = v_norm(v_cross(axis, (0.0, 0.0, 1.0)))
    up = v_cross(axis, across)
    spokes = [v_add(v_scale(across, math.cos(i * math.tau / sides)), v_scale(up, math.sin(i * math.tau / sides)))
              for i in range(sides)]
    rings = [
        [m.add_vert(v_add(hub, v_scale(v_add(v_scale(axis, z), v_scale(spoke, radius)), scale))) for spoke in spokes]
        for z, radius in profile
    ]
    for j, material in enumerate(materials):
        a, b = rings[j], rings[j + 1]
        z0, r0 = profile[j]
        z1, r1 = profile[j + 1]
        normals = [v_add(v_scale(spoke, z1 - z0), v_scale(axis, r0 - r1)) for spoke in spokes]
        v0, v1 = (0.02, 0.04) if material == steel else (0.14, 0.43)
        for i in range(sides):
            k = (i + 1) % sides
            u0, u1 = i / sides, (i + 1) / sides
            m.add_tri(material, a[i], a[k], b[k], (u0, v0), (u1, v0), (u1, v1), normals[i], normals[k], normals[k])
            m.add_tri(material, a[i], b[k], b[i], (u0, v0), (u1, v1), (u0, v1), normals[i], normals[k], normals[i])

    cap_uvs = [(0.5 + 0.45 * math.cos(i * math.tau / sides), 0.035 + 0.023 * math.sin(i * math.tau / sides))
               for i in range(sides)]
    for ring, sign in ((rings[0], -1), (rings[-1], 1)):
        normal = v_scale(axis, sign)
        for i in range(1, sides - 1):
            j, k = (i, i + 1) if sign == 1 else (i + 1, i)
            m.add_tri(steel, ring[0], ring[j], ring[k], cap_uvs[0], cap_uvs[j], cap_uvs[k], normal, normal, normal)


def build_blade_boomerang_held(name: str, is_world: bool = False) -> MeshBuilder:
    """WWII propeller tri-blade boomerang (<=4.5u 1P / 8.62u WM) w/ leather stirrup grip, lightening holes & 1 wrapped ID blade."""
    bones = world_weapon_bones((4.5, 0.0, 2.05)) if is_world else BONES_COLT45
    m = MeshBuilder(name, bones, model_type="animated")
    scale = 2.45 if is_world else 1.0
    hub = v_scale(_BOOMERANG_HELD_HUB, scale)
    hub_axis = _BOOMERANG_HELD_AXIS
    if not is_world:
        # The grenade wind-up takes the top of the stirrup past the camera.
        # Extend the mount away from the lens while keeping the palm rail
        # on the hand and the full 3.52u blade radius.
        hub = v_sub(hub, v_scale(hub_axis, 1.65))
    _add_boomerang_stirrup(m, hub, hub_axis, scale)
    _add_boomerang_hub(m, hub, hub_axis, scale, sides=12 if is_world else 16)

    # 3 taut airfoil-tapered brushed-steel WWII propeller blades + 3 recessed lightening holes + tiny crimson tip pellet
    # Arm 0 carries the EXACT ONE asymmetric leather-wrapped + brass ID spine band!
    radial_hint = (0.62, 0.52, 0.58)
    u_axis = v_norm(v_sub(radial_hint, v_scale(hub_axis, v_dot(radial_hint, hub_axis))))
    v_axis = v_norm(v_cross(hub_axis, u_axis))
    for arm in range(3):
        # Clock the wrapped blade above the grip and leave the stirrup opening clear.
        angle = math.radians(arm * 120.0 - 10.0)
        radial = v_add(v_scale(u_axis, math.cos(angle)), v_scale(v_axis, math.sin(angle)))
        _add_boomerang_airfoil(m, hub, hub_axis, radial, scale, 0.62 * scale, 3.52 * scale, wrapped=(arm == 0))
        _add_boomerang_blade_inserts(
            m, hub, hub_axis, radial, scale, 0.62 * scale, 3.52 * scale, hole_depth=0.10 * scale, hole_sides=8,
        )
    return m


def build_blade_boomerang_air() -> MeshBuilder:
    """Airborne YZ-plane WWII propeller tri-blade (10.15u radius, <=750 verts, matching Arm 0 ID wrap & lightening holes)."""
    m = MeshBuilder("bz_boomerang_blade_air", BONES_RIGID, model_type="rigid")
    hub = (0.0, 0.0, 0.0)
    axis = (1.0, 0.0, 0.0)  # RotateRoll spins the airfoil in its YZ plane.
    _add_boomerang_hub(m, hub, axis, scale=2.40, sides=8)
    scale = 10.15 / 3.52
    for arm in range(3):
        angle = math.radians(arm * 120.0 + 133.0)
        radial = (0.0, math.cos(angle), math.sin(angle))
        _add_boomerang_airfoil(m, hub, axis, radial, scale, 1.48, 10.15, wrapped=(arm == 0))
        _add_boomerang_blade_inserts(m, hub, axis, radial, scale, 1.48, 10.15, hole_depth=0.28, hole_sides=6)
    return m


# ---------------------------------------------------------------------------
# 4. ACID SPRAYER (1945 Flammenwerfer-41 Chemical Wand — Low Olivgruen Tank + Plain Bell)
# ---------------------------------------------------------------------------


def build_acid_sprayer(name: str, is_world: bool = False) -> MeshBuilder:
    bones = world_weapon_bones((17.71, 0.0, -0.29)) if is_world else BONES_FLAMETHROWER
    m = MeshBuilder(name, bones, model_type="animated")
    b_gun = 0

    metal = "mtl_bz_acid_metal"    # Panzergrau / parkerized steel (#363c42)
    enamel = "mtl_bz_acid_hazard"  # Olivgruen / Feldgrau enamel (#424b3a) w/ Gruenkreuz patina
    glow = "mtl_bz_acid_glow"      # Opaque unlit bright lime-green (#68f030) and instrument sheet
    brass = "mtl_bz_xbow_brass"    # Weathered brass rear-dome dial bezel & valve trim (<=10%, 4-slot cap)
    s_cyl = 8 if is_world else 12

    # Stamped rear cap, cylindrical manifold and turned shoulder into the wand.
    # The cap at -5.60 and tag_flash at 17.71 preserve the 23.31u length.
    receiver_y, receiver_z = -0.38, -0.29
    m.add_tapered_prism(metal, (-5.60, receiver_y, receiver_z), (-5.37, receiver_y, receiver_z),
                        1.24, 1.42, sides=s_cyl, bone_idx=b_gun, cap_start=False, cap_end=False)
    _instrument_face(m, glow, (-5.60, receiver_y, receiver_z), 1.24, s_cyl)
    m.add_tapered_prism(metal, (-5.37, receiver_y, receiver_z), (-0.98, receiver_y, receiver_z),
                        1.42, 1.42, sides=s_cyl, bone_idx=b_gun, cap_start=False, cap_end=False)
    m.add_tapered_prism(metal, (-0.98, receiver_y, receiver_z), (-0.48, receiver_y, receiver_z),
                        1.42, 1.07, sides=s_cyl, bone_idx=b_gun, cap_start=False)
    # Raked Bakelite grip, centered on the donor hand position.
    grip_heel = (-4.35, -2.11, -4.85)
    grip_crown = (-2.65, -1.59, -0.85)
    grip_axis = v_sub(grip_crown, grip_heel)
    grip_length = math.sqrt(v_dot(grip_axis, grip_axis))
    heel_plate = v_sub(grip_heel, v_scale(grip_axis, 0.045))
    m.add_tapered_prism(metal, heel_plate, grip_heel, 0.95, 1.00, sides=8, bone_idx=b_gun,
                        angle_offset_deg=22.5, scale_y=0.63, scale_z=0.94, cap_end=False)
    grip_start = len(m.faces)
    m.add_tapered_prism(enamel, grip_heel, grip_crown, 1.00, 0.85, sides=8, bone_idx=b_gun,
                        angle_offset_deg=22.5, scale_y=0.63, scale_z=0.94, cap_start=False, cap_end=False)

    def grip_uv(uv: tuple[float, float]) -> tuple[float, float]:
        # Bakelite occupies the lower left tile on the tank atlas.
        return 0.04 + 0.23 * uv[0], 0.78 + 0.18 * (1.0 - uv[1] / (grip_length * 0.08))

    for i in range(grip_start, len(m.faces)):
        face = m.faces[i]
        m.faces[i] = replace(face, uv0=grip_uv(face.uv0), uv1=grip_uv(face.uv1), uv2=grip_uv(face.uv2))

    # The bent steel trigger guard leaves an open loop ahead of the grip.
    guard = [(-2.35, -1.30, -1.15), (-1.30, -1.05, -2.15), (-0.55, -0.80, -1.35), (-0.65, -0.70, -0.55)]
    for i in range(len(guard) - 1):
        m.add_tapered_prism(metal, guard[i], guard[i + 1], 0.13, 0.13, sides=6, bone_idx=b_gun)
    m.add_tapered_prism(metal, (-2.8, -1.50, -1.75), (-0.4, -0.35, -0.45), 0.44, 0.52, sides=6, bone_idx=b_gun)

    # A thick breech tube gives way to the compact ribbed sleeve and the slim extension.
    m.add_tapered_prism(metal, (-0.92, 0.0, -0.29), (5.05, 0.0, -0.29),
                        1.08, 1.08, sides=s_cyl, bone_idx=b_gun)
    m.add_tapered_prism(metal, (4.95, 0.0, -0.29), (15.0, 0.0, -0.29),
                        0.64, 0.61, sides=s_cyl, bone_idx=b_gun)
    rib_count = 8 if is_world else 12
    rib_pitch = 4.50 / rib_count
    for i in range(rib_count):
        x0 = 5.05 + i * rib_pitch
        crest = x0 + rib_pitch * 0.42
        x1 = x0 + rib_pitch
        m.add_tapered_prism(metal, (x0, 0.0, -0.29), (crest, 0.0, -0.29), 0.88, 1.07,
                            sides=s_cyl, bone_idx=b_gun, cap_start=i == 0, cap_end=False)
        m.add_tapered_prism(metal, (crest, 0.0, -0.29), (x1, 0.0, -0.29), 1.07, 0.88,
                            sides=s_cyl, bone_idx=b_gun, cap_start=False, cap_end=i == rib_count - 1)
    # The rail joins the two tank strap hangers to the underside of the wand.
    m.add_beveled_box(metal, (5.95, 1.32, 0.30), (5.65, 1.63, 0.46), bevel=0.08, bone_idx=b_gun)

    # Dominant Mass 1 (Sheet 02): a squat domed Olivgruen reagent tank hung low and outboard-left under the wand,
    # top Z <= 2.0 so the wand and bell stay clear in 1P. Domed ends, gauge dial on the rear dome facing the player.
    tank_y, tank_z, tank_r = 2.45, -2.00, 2.20
    tank_x0, tank_x1 = 2.6, 9.4
    sleeve_start = len(m.faces)
    m.add_tapered_prism(enamel, (tank_x0, tank_y, tank_z), (tank_x1, tank_y, tank_z), tank_r, tank_r, sides=s_cyl,
                        bone_idx=b_gun, cap_start=False, cap_end=False, angle_offset_deg=-180.0)
    axial_span = (tank_x1 - tank_x0) * 0.08

    def sleeve_uv(uv: tuple[float, float]) -> tuple[float, float]:
        # Texture U reads muzzle-to-rear on +Y. Within the sleeve's 72% of V,
        # the top is one quarter of a turn from the seam and +Y is halfway down.
        return 1.0 - uv[1] / axial_span, 0.72 * (1.0 - uv[0])

    for i in range(sleeve_start, len(m.faces)):
        face = m.faces[i]
        m.faces[i] = replace(face, uv0=sleeve_uv(face.uv0), uv1=sleeve_uv(face.uv1), uv2=sleeve_uv(face.uv2))
    dome_steps = 3
    dome_depth = 1.25
    for end_x, sign in ((tank_x0, -1.0), (tank_x1, 1.0)):
        def dome_normal(vertex: int) -> Vec3:
            x, y, z = m.verts[vertex][0]
            return v_norm(((x - end_x) / dome_depth**2, (y - tank_y) / tank_r**2, (z - tank_z) / tank_r**2))

        prev_x, prev_r = end_x, tank_r
        for i in range(1, dome_steps + 1):
            ang = math.radians(90.0 * i / dome_steps)
            nx = end_x + sign * dome_depth * math.sin(ang)
            nr = max(tank_r * math.cos(ang), 0.35)
            last = i == dome_steps
            p0, p1 = ((prev_x, tank_y, tank_z), (nx, tank_y, tank_z)) if sign > 0 else ((nx, tank_y, tank_z), (prev_x, tank_y, tank_z))
            r0, r1 = (prev_r, nr) if sign > 0 else (nr, prev_r)
            dome_start = len(m.faces)
            m.add_tapered_prism(enamel, p0, p1, r0, r1, sides=s_cyl, bone_idx=b_gun,
                                cap_start=last and sign < 0, cap_end=last and sign > 0)
            for face_index in range(dome_start, len(m.faces)):
                face = m.faces[face_index]
                # Use only unmarked enamel on the shells. Smooth the sloped
                # surfaces with the ellipsoid normal and leave the end cap flat.
                uvs = tuple((u, 0.05 + v * 0.18) for u, v in (face.uv0, face.uv1, face.uv2))
                normals = (face.n0, face.n1, face.n2)
                if face_index < dome_start + s_cyl * 2:
                    normals = tuple(dome_normal(vertex) for vertex in (face.v0, face.v1, face.v2))
                m.faces[face_index] = replace(face, uv0=uvs[0], uv1=uvs[1], uv2=uvs[2],
                                              n0=normals[0], n1=normals[1], n2=normals[2])
            prev_x, prev_r = nx, nr
    # Brass-bezel pressure dial on the rear dome, facing the player (-X).
    s_dial = 8 if is_world else 12
    dial_x = tank_x0 - dome_depth
    dial_z = tank_z + 0.15
    m.add_tapered_prism(brass, (dial_x - 0.41, tank_y, dial_z), (dial_x + 0.10, tank_y, dial_z), 0.82, 0.88,
                        sides=s_dial, bone_idx=b_gun, cap_start=False)
    _instrument_face(m, glow, (dial_x - 0.34, tank_y, dial_z), 0.67, s_dial, bezel=(brass, 0.82, 0.07))
    # Front dome valve and short feed return into the wand.
    m.add_tapered_prism(brass, (tank_x1 + dome_depth - 0.05, tank_y, tank_z), (tank_x1 + 1.5, tank_y, tank_z),
                        0.40, 0.40, sides=8, bone_idx=b_gun)
    m.add_tapered_prism(metal, (tank_x1 + 1.4, tank_y, tank_z), (11.55, 0.25, -0.54),
                        0.25, 0.22, sides=8, bone_idx=b_gun)
    # Two riveted straps around the tank and the hangers up to the wand.
    for ring_x in (tank_x0 + 0.9, tank_x1 - 0.9):
        m.add_tapered_prism(metal, (ring_x - 0.24, tank_y, tank_z), (ring_x + 0.24, tank_y, tank_z), tank_r + 0.07, tank_r + 0.07,
                            sides=s_cyl, bone_idx=b_gun)
        m.add_beveled_box(metal, (ring_x, 2.24, 0.27), (0.48, 0.72, 0.32), bevel=0.06, bone_idx=b_gun)
    # The sight window runs up the visible flank and curls over the crown.
    # Short tapered end segments leave a steel bezel around the opaque lime strip.
    lamps = len(m.faces)
    window_x = 7.20
    width_profile = (0.34, 0.88, 1.0, 1.0, 1.0, 0.88, 0.34)
    span_steps = len(width_profile) - 1
    for mat, radius, half_width, start, stop in (
        (metal, tank_r + 0.045, 0.36, -29.0, 113.0),
        (glow, tank_r + 0.073, 0.19, -23.0, 106.0),
    ):
        edges = []
        for i, scale in enumerate(width_profile):
            angle = math.radians(start + (stop - start) * i / span_steps)
            y = tank_y + math.cos(angle) * radius
            z = tank_z + math.sin(angle) * radius
            edges.append(((window_x - half_width * scale, y, z), (window_x + half_width * scale, y, z)))
        for i in range(span_steps):
            lo0, hi0 = edges[i]
            lo1, hi1 = edges[i + 1]
            v0, v1 = 1.0 - i / span_steps, 1.0 - (i + 1) / span_steps
            m.add_quad_uv(mat, lo0, lo1, hi1, hi0, (0.0, v0), (0.0, v1), (1.0, v1), (1.0, v0), bone_idx=b_gun)

    _pack_lamps(m, lamps, glow)

    # A single cast-iron profile runs from the root, over the 2.72u rolled
    # mouth at tag_flash, and into the recessed bore.
    bell_profile = (
        (14.85, 0.604), (15.30, 0.66), (16.28, 0.90), (17.40, 1.24),
        (17.57, 1.36), (17.71, 1.33), (17.71, 1.19), (17.54, 1.15),
        (16.34, 0.78), (15.35, 0.49),
    )
    bell_rings = []
    for i, (x, r) in enumerate(bell_profile):
        prev_x, prev_r = bell_profile[max(0, i - 1)]
        next_x, next_r = bell_profile[min(i + 1, len(bell_profile) - 1)]
        dx, dr = next_x - prev_x, next_r - prev_r
        ring = []
        for side in range(s_cyl):
            angle = math.tau * side / s_cyl
            cy, sz = math.cos(angle), math.sin(angle)
            vertex = m.add_vert((x, r * cy, -0.29 + r * sz), b_gun)
            ring.append((vertex, v_norm((-dr, dx * cy, dx * sz))))
        bell_rings.append(ring)
    for i, (ring, next_ring) in enumerate(zip(bell_rings, bell_rings[1:])):
        # Sample the unmarked interior of the steel texture.
        v0, v1 = (0.22 + 0.055 * j for j in (i, i + 1))
        for side in range(s_cyl):
            j = (side + 1) % s_cyl
            u0, u1 = (0.12 + 0.76 * s / s_cyl for s in (side, side + 1))
            a, na = ring[side]
            b, nb = ring[j]
            c, nc = next_ring[j]
            d, nd = next_ring[side]
            m.add_tri(metal, a, b, c, (u0, v0), (u1, v0), (u1, v1), na, nb, nc)
            m.add_tri(metal, a, c, d, (u0, v0), (u1, v1), (u0, v1), na, nc, nd)
    bore_center = m.add_vert((bell_profile[-1][0], 0.0, -0.29), b_gun)
    for side, (vertex, _) in enumerate(bell_rings[-1]):
        nxt, _ = bell_rings[-1][(side + 1) % s_cyl]
        m.add_tri(metal, bore_center, vertex, nxt)

    return m


# ---------------------------------------------------------------------------
# 5. PORTAL GRENADE (1945 Stick Handle + 4-Prong Chalice + 1 Meridian Hoop + E115 Shard)
# ---------------------------------------------------------------------------


def _add_gyro_ring(
    m: MeshBuilder,
    mat_name: str,
    center: Vec3,
    radius: float,
    tube_r: float,
    axis_u: Vec3,
    axis_v: Vec3,
    segs: int = 16,
    bone_idx: int = 0,
    radius_v: float | None = None,
) -> None:
    """Sweep a bevelled steel band around the ellipse, keeping a hard inner lip."""
    rv = radius if radius_v is None else radius_v
    normal = v_norm(v_cross(axis_u, axis_v))
    # The two outside chamfers catch light as the cage rolls past the eye.
    # Preserve a broad, flat face on each side for the index marks.
    profile = ((1, -0.52), (1, 0.52), (0.62, 0.90), (-1, 0.90),
               (-1, -0.90), (0.62, -0.90))
    bands = []
    for i in range(segs):
        angle = math.tau * i / segs
        c, s = math.cos(angle), math.sin(angle)
        pos = v_add(center, v_add(v_scale(axis_u, radius * c), v_scale(axis_v, rv * s)))
        radial = v_norm(v_add(v_scale(axis_u, c / radius), v_scale(axis_v, s / rv)))
        row = []
        for x, y in profile:
            offset = v_add(v_scale(radial, x * tube_r), v_scale(normal, y * tube_r))
            row.append(m.add_vert(v_add(pos, offset), bone_idx))
        bands.append((row, radial))

    for i, (row, a) in enumerate(bands):
        nxt, b = bands[(i + 1) % segs]
        for k, (x, y) in enumerate(profile):
            j = (k + 1) % len(profile)
            dx, dy = profile[j][0] - x, profile[j][1] - y
            n0 = v_norm(v_add(v_scale(a, dy), v_scale(normal, -dx)))
            n1 = v_norm(v_add(v_scale(b, dy), v_scale(normal, -dx)))
            # Dedicated wrap in the top quarter of the steel sheet. Each
            # chamfer uses a separate normal, continuous around the ellipse.
            u, w = i / segs, (i + 1) / segs
            v, t = k / 24, (k + 1) / 24
            m.add_tri(mat_name, row[k], nxt[k], nxt[j], (u, v), (w, v), (w, t), n0, n1, n1)
            m.add_tri(mat_name, row[k], nxt[j], row[j], (u, v), (w, t), (u, t), n0, n1, n0)


def _add_portal_crystal(m: MeshBuilder, center: Vec3, radius: float, half_height: float, sides: int) -> None:
    """A single UV wrap from pole to pole. Stagger the cuts to break up the rotating silhouette."""
    core = "mtl_bz_portal_core"
    rings = []
    for height, width, phase in ((-0.67, 0.62, 0.24), (-0.18, 0.96, 0.0),
                                 (0.26, 0.92, 0.33), (0.68, 0.57, 0.12)):
        ring = []
        for i in range(sides):
            angle = math.tau * (i + phase) / sides
            r = radius * width * (0.96 + 0.04 * math.cos(3 * angle))
            offset = (r * math.cos(angle), r * math.sin(angle),
                      half_height * (height + 0.055 * math.sin(2 * angle)))
            ring.append(m.add_vert(v_add(center, offset)))
        rings.append(ring)
    bottom = m.add_vert(v_sub(center, (0, 0, half_height)))
    top = m.add_vert(v_add(center, (0, 0, half_height)))
    for i in range(sides):
        j = (i + 1) % sides
        u, w = i / sides, (i + 1) / sides
        mid = (u + w) / 2
        m.add_tri(core, bottom, rings[0][j], rings[0][i], (mid, 1), (w, 0.84), (u, 0.84))
        for k, (lower, upper) in enumerate(zip(rings, rings[1:])):
            v0, v1 = 0.84 - k * 0.23, 0.84 - (k + 1) * 0.23
            m.add_tri(core, lower[i], lower[j], upper[i], (u, v0), (w, v0), (u, v1))
            m.add_tri(core, upper[i], lower[j], upper[j], (u, v1), (w, v0), (w, v1))
        m.add_tri(core, top, rings[-1][i], rings[-1][j], (mid, 0), (u, 0.15), (w, 0.15))


def _fit_portal_steel(m: MeshBuilder, start: int, end: int) -> None:
    """Keep the index marks on the hoops, away from the grip and fasteners."""
    metal = m.materials.index("mtl_bz_portal_ring")

    def knurl(uv: tuple[float, float]) -> tuple[float, float]:
        return (uv[0], 0.27 + 0.70 * uv[1])

    for i, face in enumerate(m.faces):
        if face.mat_idx == metal and not start <= i < end:
            m.faces[i] = replace(face, uv0=knurl(face.uv0), uv1=knurl(face.uv1), uv2=knurl(face.uv2))


def build_portal_grenade_held(name: str, is_world: bool = False) -> MeshBuilder:
    """Held Portal Grenade: knurled Stielhandgranate handle + 4-prong chalice + 1 meridian hoop + equatorial clamp (ZERO top spire!)."""
    bones = world_weapon_bones((4.0, 0.0, 2.0)) if is_world else BONES_COLT45
    m = MeshBuilder(name, bones, model_type="animated")
    b_gun = 0

    ring = "mtl_bz_portal_ring"  # Blued steel / dark iron
    trim = "mtl_bz_portal_trim"  # Riveted weathered brass collar & prongs

    scale = 1.65 if is_world else 1.0
    center: Vec3 = (1.5 * scale, 0.0, 2.15 * scale)
    segs = 16 if is_world else 24

    # Knurled dark-iron Stielhandgranate stick handle w/ bottom pommel cap + cord-wrap ribs + riveted brass collar
    m.add_tapered_prism(ring, (-0.06 * scale, 0.0, -2.25 * scale), (0.02 * scale, 0.0, -1.92 * scale), 0.44 * scale, 0.40 * scale, sides=10, bone_idx=b_gun)
    m.add_tapered_prism(ring, (0.0, 0.0, -1.95 * scale), (0.35 * scale, 0.0, 0.15 * scale), 0.36 * scale, 0.44 * scale, sides=10, bone_idx=b_gun)
    if not is_world:
        for rz in (-1.4, -0.95, -0.50, -0.05):
            u = (rz + 1.95) / 2.10
            rx = u * 0.35 * scale
            m.add_tapered_prism(ring, (rx, 0.0, (rz - 0.08) * scale), (rx, 0.0, (rz + 0.08) * scale), 0.42 * scale, 0.42 * scale, sides=10, bone_idx=b_gun)
    m.add_tapered_prism(ring, (0.32 * scale, 0.0, 0.10 * scale), (center[0] * 0.72, 0.0, center[2] - 1.30 * scale), 0.58 * scale, 0.80 * scale, sides=10, bone_idx=b_gun)

    # Visible 4-prong forged steel/brass chalice cradling the raw Element-115 shard
    chalice_base = (center[0] * 0.75, 0.0, center[2] - 1.25 * scale)
    for deg in (45.0, 135.0, 225.0, 315.0):
        rad = math.radians(deg)
        dx, dy = math.cos(rad), math.sin(rad)
        p0 = v_add(chalice_base, (dx * 0.58 * scale, dy * 0.58 * scale, 0.0))
        p1 = v_add(center, (dx * 1.48 * scale, dy * 1.48 * scale, -0.25 * scale))
        p2 = v_add(center, (dx * 1.56 * scale, dy * 1.56 * scale, +0.44 * scale))
        m.add_tapered_prism(trim, p0, p1, 0.15 * scale, 0.12 * scale, sides=6, bone_idx=b_gun)
        m.add_tapered_prism(ring, p1, p2, 0.12 * scale, 0.08 * scale, sides=6, bone_idx=b_gun)

    # Faceted dark-violet Element-115 crystal shard (core radius 1.38u held / 2.28u world)
    _add_portal_crystal(m, center, 1.38 * scale, 1.60 * scale, sides=8)

    # Two stepped collars tie the cup into the grip.
    for z, r in ((0.28, 0.67), (0.53, 0.78)):
        m.add_tapered_prism(ring, v_scale((z + 0.26, 0, z), scale),
                            v_scale((z + 0.36, 0, z + 0.10), scale), r * scale,
                            r * scale, sides=12)
    # EXACTLY ONE thick rectangular-section blued-steel meridian hoop + ONE equatorial brass clamp ring (ZERO top pole spire!)
    first_hoop = len(m.faces)
    _add_gyro_ring(m, ring, center, 2.04 * scale, 0.19 * scale, (1.0, 0.0, 0.0), (0.0, 0.0, 1.0), segs=segs, bone_idx=b_gun)
    _add_gyro_ring(m, ring, center, 1.98 * scale, 0.14 * scale, (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), segs=segs, bone_idx=b_gun)
    end_hoops = len(m.faces)
    for side in (-1, 1):
        for angle in (45, 135):
            # A small brass pin on each cheek.
            a = math.radians(angle)
            pos = v_add(center, v_scale((2.04 * math.cos(a), 0, 2.04 * math.sin(a)), scale))
            m.add_tapered_prism(trim, v_add(pos, (0, side * 0.15 * scale, 0)),
                                v_add(pos, (0, side * 0.21 * scale, 0)),
                                0.117 * scale, 0.091 * scale, sides=6, cap_start=False)
        mount = v_add(center, (side * 2.02 * scale, 0, 0))
        m.add_beveled_box(trim, mount, v_scale((0.46, 0.62, 0.54), scale), bevel=0.08 * scale)
        m.add_tapered_prism(ring, v_add(mount, (0, -0.37 * scale, 0)),
                            v_add(mount, (0, 0.37 * scale, 0)), 0.14 * scale, 0.14 * scale, sides=6)
    _fit_portal_steel(m, first_hoop, end_hoops)
    return m


def build_portal_orb_air() -> MeshBuilder:
    """Deployed Portal Anchor (25u exact tip-to-tip height +-12.5u, full 360-deg equatorial + meridian hoop, <=900v)."""
    m = MeshBuilder("bz_portal_orb_air", BONES_RIGID, model_type="rigid")
    ring = "mtl_bz_portal_ring"
    trim = "mtl_bz_portal_trim"
    center: Vec3 = (0.0, 0.0, 0.0)
    _add_portal_crystal(m, center, 5.2, 6.44, sides=8)
    # 1 elongated vertical oval blued-steel meridian hoop + 1 full 360-deg brass equatorial clamp ring (mitered, ZERO gaps!)
    first_hoop = len(m.faces)
    _add_gyro_ring(m, ring, center, 7.2, 0.78, (1.0, 0.0, 0.0), (0.0, 0.0, 1.0), segs=16, bone_idx=0, radius_v=9.5)
    _add_gyro_ring(m, ring, center, 7.6, 0.62, (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), segs=16, bone_idx=0)
    end_hoops = len(m.faces)
    # 4 riveted equatorial clamp lugs
    for deg in (0.0, 90.0, 180.0, 270.0):
        rad = math.radians(deg)
        p0 = (math.cos(rad) * 6.8, math.sin(rad) * 6.8, 0.0)
        p1 = (math.cos(rad) * 9.2, math.sin(rad) * 9.2, 0.0)
        m.add_tapered_prism(trim, p0, p1, 0.96, 0.62, sides=5)
        stud = (math.cos(rad) * 9.45, math.sin(rad) * 9.45, 0.0)
        m.add_tapered_prism(ring, p1, stud, 0.38, 0.32, sides=4)
    # Twin stepped pole emitter collars + sharp tapered spires spanning exact +/-12.5u (25.0u tip-to-tip!)
    m.add_tapered_prism(ring, (0.0, 0.0, 8.8), (0.0, 0.0, 10.1), 1.32, 0.94, sides=6, bone_idx=0)
    m.add_tapered_prism(trim, (0.0, 0.0, 10.0), (0.0, 0.0, 12.5), 0.76, 0.12, sides=6, bone_idx=0)
    m.add_tapered_prism(ring, (0.0, 0.0, -8.8), (0.0, 0.0, -10.1), 1.32, 0.94, sides=6, bone_idx=0)
    m.add_tapered_prism(trim, (0.0, 0.0, -10.0), (0.0, 0.0, -12.5), 0.76, 0.12, sides=6, bone_idx=0)
    _fit_portal_steel(m, first_hoop, end_hoops)
    return m


# ---------------------------------------------------------------------------
# 6. WAR CLUB (1945 Trench-Knife D-Guard + Domed Pommel + Octagonal 8-Lug Solenoid Head)
# ---------------------------------------------------------------------------


def _remap_faces_to_atlas(m: MeshBuilder, first: int, last: int, mat_name: str, u0: float, u1: float,
                          v_range: tuple[float, float] | None = None) -> None:
    """Map faces to one atlas region. Preserve V tiling unless a vertical range is given."""
    mat_idx = m.mat(mat_name)
    span = u1 - u0

    def squeeze(uv: tuple[float, float]) -> tuple[float, float]:
        v = uv[1] if v_range is None else v_range[0] + clamp01(uv[1]) * (v_range[1] - v_range[0])
        return (u0 + clamp01(uv[0]) * span, v)

    for i in range(first, last):
        f = m.faces[i]
        m.faces[i] = FaceDef(mat_idx=mat_idx, v0=f.v0, v1=f.v1, v2=f.v2, n0=f.n0, n1=f.n1, n2=f.n2,
                             uv0=squeeze(f.uv0), uv1=squeeze(f.uv1), uv2=squeeze(f.uv2))


def _drop_unused_materials(m: MeshBuilder) -> None:
    """Rebuild the material list from the faces that still use each slot."""
    used = sorted({f.mat_idx for f in m.faces})
    remap = {old: new for new, old in enumerate(used)}
    m.materials = [m.materials[i] for i in used]
    m._mat_map = {name: i for i, name in enumerate(m.materials)}
    m.faces = [
        FaceDef(mat_idx=remap[f.mat_idx], v0=f.v0, v1=f.v1, v2=f.v2, n0=f.n0, n1=f.n1, n2=f.n2,
                uv0=f.uv0, uv1=f.uv1, uv2=f.uv2)
        for f in m.faces
    ]


def build_war_club_held(name: str, is_world: bool) -> MeshBuilder:
    """Sheet 07 War Club: flared octagonal iron head with 4 framed solenoid windows, 8-lug collar + crown lug,
    charred ash shaft, stitched leather grip inside a WWI D-guard, domed pommel. (The Sheet 13 PaP finish
    retired with the PaP War Club, ADR-0011.)"""
    bones = world_weapon_bones((12.0, 0.0, 2.5)) if is_world else BONES_COLT45
    m = MeshBuilder(name, bones, model_type="animated")
    b_gun = 0
    s = 1.85 if is_world else 1.0

    # The PaP finish branches below stay off: the base club geometry is unchanged by its retirement.
    pap = False
    wood = "mtl_bz_club_wood"
    iron = "mtl_bz_club_iron"
    glow = "mtl_bz_club_glow"
    leather = "mtl_bz_blade_leather"
    trim = "mtl_bz_club_pap_trim"

    # The grip axis is fixed by the colt45 melee hand animations: only the head and guard change shape.
    def pt(t: float) -> Vec3:
        return ((-1.2 + t * 11.4) * s, 0.0, (-2.4 + t * 10.6) * s)

    axis = v_norm(v_sub(pt(1.0), pt(0.0)))
    side_u = (0.0, 1.0, 0.0)
    side_v = v_norm(v_cross(axis, side_u))
    bow_dir = v_norm(v_add(v_scale(side_v, -0.28), v_scale(side_u, +0.96)))

    def radial(deg: float) -> Vec3:
        a = math.radians(deg)
        return v_add(v_scale(side_u, math.cos(a)), v_scale(side_v, math.sin(a)))

    # Clock the octagon so two alternating windows face a rear three-quarter view.
    head_roll = -19.0

    def ring_pt(t: float, r: float, k: int) -> Vec3:
        return v_add(pt(t), v_scale(radial(head_roll + 45.0 * k), r * s))

    def head_face_out(k: int) -> Vec3:
        return radial(head_roll + 45.0 * k + 22.5)

    etched_faces: set[int] = set()

    def quad_out(mat: str, a: Vec3, b: Vec3, c: Vec3, d: Vec3, outward: Vec3,
                 etch_v: tuple[float, float] | None = None) -> None:
        n = v_cross(v_sub(b, a), v_sub(c, a))
        flip = v_dot(n, outward) < 0.0
        if etch_v is not None:
            v0, v1 = etch_v
            corners = ((a, (0.02, v0)), (b, (0.98, v0)), (c, (0.98, v1)), (d, (0.02, v1)))
            if flip:
                corners = (corners[0], corners[3], corners[2], corners[1])
            points, uvs = zip(*corners)
            first = len(m.faces)
            m.add_quad_uv(mat, *points, *uvs, bone_idx=b_gun)
            etched_faces.update(range(first, len(m.faces)))
            return
        if flip:
            a, b, c, d = a, d, c, b
        m.add_quad(mat, a, b, c, d, bone_idx=b_gun, uv_scale=0.18)

    def lerp(a: Vec3, b: Vec3, f: float) -> Vec3:
        return v_add(a, v_scale(v_sub(b, a), f))

    # 1. Domed iron pommel + stepped ferrule below the fist (no butt spike).
    dome_c, dome_r = -0.385, 0.88  # dome centre (t) and radius (u)
    dome_len = dome_r / 15.57  # 15.57u of axis per unit of t
    prev_t, prev_r = dome_c - dome_len * 0.99, dome_r * 0.14
    for i in range(1, 5):
        ang = math.radians(90.0 - 90.0 * i / 4)
        t_i, r_i = dome_c - dome_len * math.sin(ang), dome_r * math.cos(ang)
        m.add_tapered_prism(iron, pt(prev_t), pt(t_i), prev_r * s, r_i * s, sides=10, bone_idx=b_gun,
                            cap_start=(i == 1), cap_end=False)
        prev_t, prev_r = t_i, r_i
    m.add_tapered_prism(iron, pt(dome_c), pt(-0.37), 0.88 * s, 0.86 * s, sides=10, bone_idx=b_gun,
                        cap_start=False, cap_end=False)
    m.add_tapered_prism(iron, pt(-0.37), pt(-0.32), 0.86 * s, 0.66 * s, sides=10, bone_idx=b_gun, cap_start=False)

    # 2. Stitched leather grip with two binding rings, inside a flat forged D-guard bow.
    grip_first = len(m.faces)
    m.add_tapered_prism(leather, pt(-0.32), pt(0.20), 0.58 * s, 0.62 * s, sides=10,
                        bone_idx=b_gun, uv_v_repeat=1.0 if pap else None)
    for t_ring in (-0.20, 0.06):
        m.add_tapered_prism(leather, pt(t_ring), pt(t_ring + 0.025), 0.66 * s, 0.66 * s, sides=10, bone_idx=b_gun)
    if pap:
        # Sheet 13: oxblood grip from the left half of the trim atlas (keeps the club at 4 material slots).
        _remap_faces_to_atlas(m, grip_first, len(m.faces), trim, 0.02, 0.48)
    m.add_tapered_prism(iron, pt(0.18), pt(0.26), 0.86 * s, 0.80 * s, sides=8, bone_idx=b_gun)
    guard_path = [
        (-0.36, 0.62), (-0.36, 1.75), (-0.345, 2.24), (-0.31, 2.48),
        (0.15, 2.48), (0.194, 2.24), (0.22, 1.75), (0.22, 0.65),
    ]
    guard_centres = [v_add(pt(t), v_scale(bow_dir, offset * s)) for t, offset in guard_path]
    guard_normal = v_norm(v_cross(axis, bow_dir))
    guard_sections = []
    for i, centre in enumerate(guard_centres):
        before = guard_centres[max(i - 1, 0)]
        after = guard_centres[min(i + 1, len(guard_centres) - 1)]
        tangent = v_norm(v_sub(after, before))
        thickness = v_scale(v_cross(guard_normal, tangent), 0.11 * s)
        width = v_scale(guard_normal, 0.32 * s)
        guard_sections.append([
            v_add(v_add(centre, v_scale(thickness, thin)), v_scale(width, wide))
            for thin, wide in ((1, 1), (1, -1), (-1, -1), (-1, 1))
        ])
    for i, (a, b) in enumerate(zip(guard_sections, guard_sections[1:])):
        centre = lerp(guard_centres[i], guard_centres[i + 1], 0.5)
        for k in range(4):
            j = (k + 1) % 4
            edge = lerp(lerp(a[k], a[j], 0.5), lerp(b[k], b[j], 0.5), 0.5)
            quad_out(iron, a[k], a[j], b[j], b[k], v_sub(edge, centre))
    quad_out(iron, *guard_sections[0], v_sub(guard_centres[0], guard_centres[1]))
    quad_out(iron, *guard_sections[-1], v_sub(guard_centres[-1], guard_centres[-2]))

    # 3. Straight charred ash shaft into an iron neck ferrule.
    # Both models share a continuous taper. The band below the ferrule samples
    # brass on the PaP copy and the same continuous wood grain on the base copy.
    shaft_sections = (0.25, 0.516, 0.567, 0.59)
    shaft_start, shaft_end = shaft_sections[0], shaft_sections[-1]
    shaft_length = math.dist(pt(shaft_start), pt(shaft_end))
    shaft_v_per_t = shaft_length * 0.08 / (shaft_end - shaft_start)
    shaft_sides = 8
    for t0, t1 in zip(shaft_sections, shaft_sections[1:]):
        brass_band = pap and t0 == shaft_sections[1]
        r0, r1 = (s * (0.62 + 0.12 * (t - shaft_start) / (shaft_end - shaft_start)) for t in (t0, t1))
        first = len(m.faces)
        span = 0.92 if brass_band else shaft_v_per_t * (t1 - t0)
        m.add_tapered_prism(wood, pt(t0), pt(t1), r0, r1, sides=shaft_sides, bone_idx=b_gun,
                            cap_start=t0 == shaft_start, cap_end=t1 == shaft_end, uv_v_repeat=span)
        last_side = first + 2 * shaft_sides
        v_offset = 0.04 if brass_band else shaft_v_per_t * (t0 - shaft_start)
        for i in range(first, last_side):
            f = m.faces[i]
            uv0, uv1, uv2 = ((u, v + v_offset) for u, v in (f.uv0, f.uv1, f.uv2))
            m.faces[i] = replace(f, uv0=uv0, uv1=uv1, uv2=uv2)
        if brass_band:
            _remap_faces_to_atlas(m, first, last_side, trim, 0.52, 0.98)
    m.add_tapered_prism(iron, pt(0.57), pt(0.61), 0.96 * s, 1.10 * s, sides=8, bone_idx=b_gun,
                        angle_offset_deg=head_roll, cap_end=False)

    # 4. Flared octagonal head: lower flare, eight wall panels, four of them framed coil windows.
    t_flare0, t_wall0, t_wall1 = 0.61, 0.70, 0.99
    r_flare0, r_wall0, r_wall1 = 1.10, 2.18, 2.54
    for k in range(8):
        out = head_face_out(k)
        # Continue the wall's etched lines over the matching shoulder facet.
        etch_v = (0.97, 0.84) if pap and k % 2 == 1 else None
        quad_out(iron, ring_pt(t_flare0, r_flare0, k), ring_pt(t_flare0, r_flare0, k + 1),
                 ring_pt(t_wall0, r_wall0, k + 1), ring_pt(t_wall0, r_wall0, k), out, etch_v)

    win_x0, win_x1, win_y0, win_y1, win_depth = 0.13, 0.87, 0.13, 0.86, 0.34
    for k in range(8):
        out = head_face_out(k)
        a, b = ring_pt(t_wall0, r_wall0, k), ring_pt(t_wall0, r_wall0, k + 1)
        d, c = ring_pt(t_wall1, r_wall1, k), ring_pt(t_wall1, r_wall1, k + 1)

        def face(x: float, y: float) -> Vec3:
            return lerp(lerp(a, b, x), lerp(d, c, x), y)

        if k % 2 == 1:
            quad_out(iron, a, b, c, d, out, (0.84, 0.54) if pap else None)
            continue
        # Window frame: four bands around the opening, then an inward lip down to the coil.
        for (x0, x1, y0, y1) in ((0.0, 1.0, 0.0, win_y0), (0.0, 1.0, win_y1, 1.0),
                                 (0.0, win_x0, win_y0, win_y1), (win_x1, 1.0, win_y0, win_y1)):
            quad_out(iron, face(x0, y0), face(x1, y0), face(x1, y1), face(x0, y1), out)
        inner = [face(win_x0, win_y0), face(win_x1, win_y0), face(win_x1, win_y1), face(win_x0, win_y1)]
        sunk = [v_sub(p, v_scale(out, win_depth * s)) for p in inner]
        for i in range(4):
            j = (i + 1) % 4
            mid = v_scale(v_add(inner[i], inner[j]), 0.5)
            centre = v_scale(v_add(inner[0], inner[2]), 0.5)
            quad_out(iron, inner[i], inner[j], sunk[j], sunk[i], v_sub(centre, mid))
    # Wound solenoid coil seen through the windows, with dark end plates.
    coil_y0, coil_y1 = win_y0 - 0.02, win_y1 + 0.02
    wall_len = t_wall1 - t_wall0
    coil_t0, coil_t1 = t_wall0 + wall_len * coil_y0, t_wall0 + wall_len * coil_y1
    apothem_factor = math.cos(math.radians(22.5))
    coil_r0 = (r_wall0 + (r_wall1 - r_wall0) * coil_y0) * apothem_factor - win_depth
    coil_r1 = (r_wall0 + (r_wall1 - r_wall0) * coil_y1) * apothem_factor - win_depth
    m.add_tapered_prism(glow, pt(coil_t0), pt(coil_t1), coil_r0 * s, coil_r1 * s, sides=12,
                        bone_idx=b_gun, uv_v_repeat=1.0)

    # 5. A beveled collar and an octagonal crown with flat cast faces.
    t_c0, t_c1, collar_r = 1.002, 1.064, 2.76
    crown_t, crown_r = 1.15, 1.52
    cap_profile = [
        (t_wall1, r_wall1), (t_c0, collar_r), (t_c1, collar_r),
        (1.078, 2.54), (1.095, 2.51), (crown_t, crown_r),
    ]
    for (t0, r0), (t1, r1) in zip(cap_profile, cap_profile[1:]):
        for k in range(8):
            quad_out(iron, ring_pt(t0, r0, k), ring_pt(t0, r0, k + 1),
                     ring_pt(t1, r1, k + 1), ring_pt(t1, r1, k), head_face_out(k))
    crown_centre = m.add_vert(pt(crown_t), b_gun)
    for k in range(8):
        a = m.add_vert(ring_pt(crown_t, crown_r, k), b_gun)
        b = m.add_vert(ring_pt(crown_t, crown_r, k + 1), b_gun)
        m.add_tri(iron, crown_centre, a, b)

    def add_lug(base: Vec3, tip: Vec3, across: Vec3, half_width: float, half_height: float) -> None:
        forward = v_norm(v_sub(tip, base))
        tall = v_cross(forward, across)
        corners = [
            v_add(v_scale(across, w * half_width * s), v_scale(tall, h * half_height * s))
            for w, h in ((-1, -1), (1, -1), (1, 1), (-1, 1))
        ]
        roots = [v_add(base, corner) for corner in corners]
        tips = [v_add(tip, v_scale(corner, 0.18)) for corner in corners]
        for k in range(4):
            j = (k + 1) % 4
            quad_out(iron, roots[k], roots[j], tips[j], tips[k], v_add(corners[k], corners[j]))
        quad_out(iron, *tips, forward)

    # Eight collar lugs and one shorter, broad lug on the top of the crown.
    add_lug(pt(crown_t - 0.006), pt(1.208), radial(head_roll), 0.54, 0.54)
    collar_centre = pt((t_c0 + t_c1) * 0.5)
    apothem = collar_r * apothem_factor
    for k in range(8):
        out = head_face_out(k)
        base = v_add(collar_centre, v_scale(out, (apothem - 0.04) * s))
        tip = v_add(collar_centre, v_scale(out, (apothem + 0.54) * s))
        add_lug(base, tip, v_cross(axis, out), 0.47, 0.39)
    if pap:
        # Only the solid head facets sample the etched half of the steel texture.
        def plain_steel_uv(uv: tuple[float, float]) -> tuple[float, float]:
            return (0.02 + 0.96 * clamp01(uv[0]), 0.02 + 0.44 * clamp01(uv[1]))

        iron_idx = m.mat(iron)
        for i, f in enumerate(m.faces):
            if f.mat_idx == iron_idx and i not in etched_faces:
                m.faces[i] = replace(f, uv0=plain_steel_uv(f.uv0), uv1=plain_steel_uv(f.uv1), uv2=plain_steel_uv(f.uv2))
        _drop_unused_materials(m)  # the grip's leather and the ring's wood slots were fully remapped
    return m


# ---------------------------------------------------------------------------
# 6b. COMPANION FIELD-RELAY PACK (Sheet 10 — rigid j_spine4 attachment, Workshop Amber #ffb020 IFF)
# ---------------------------------------------------------------------------

# Companion body axes in j_spine4's local frame, averaged from in-game GetTagAngles traces of the
# Ultimis and Marine bodies (the two differ by ~25 deg, so each is ~9-14 deg off this compromise).
COMPANION_RIG_SPINE_FWD: Vec3 = (0.3747, 0.7850, 0.4934)
COMPANION_RIG_SPINE_LEFT: Vec3 = (-0.2335, -0.4351, 0.8696)
COMPANION_RIG_SPINE_UP: Vec3 = (0.8973, -0.4410, 0.0203)
# Pack centre relative to j_spine4 in body axes: behind the shoulder blades, a little below the bone.
COMPANION_RIG_OFFSET: Vec3 = (-8.6, 0.0, -1.6)  # raised and pushed back to clear Nikolai's stock satchel


def _body_to_spine(p: Vec3) -> Vec3:
    """Map a body-frame point (+X facing, +Y left, +Z up; origin at the pack centre) into j_spine4 space."""
    x, y, z = v_add(p, COMPANION_RIG_OFFSET)
    return v_add(
        v_add(v_scale(COMPANION_RIG_SPINE_FWD, x), v_scale(COMPANION_RIG_SPINE_LEFT, y)),
        v_scale(COMPANION_RIG_SPINE_UP, z),
    )


# Each panel gets one complete stamping, including its edge wear. The top
# half holds the service door and shutters, the bottom half a
# bolted panel, a warning stripe and the bare casting for small parts.
_FIELD_UV = {
    "door": (0.01, 0.01, 0.49, 0.49),
    **{f"shutter{i}": (262 / 512, (4 + 25 * i) / 512, 506 / 512, (23 + 25 * i) / 512) for i in range(5)},
    "panel": (0.01, 0.51, 0.49, 0.99),
    "stripe": (0.51, 0.515, 0.99, 0.655),
    "casting": (0.51, 0.69, 0.99, 0.815),
    "drawer": (417 / 512, 348 / 512, 489 / 512, 375 / 512),
    # Keep at least four texels between these enamel inserts and other fittings.
    "scale": (345 / 512, 381 / 512, 487 / 512, 395 / 512),
    **{f"tag{i}": ((346 + 16 * i) / 512, 402 / 512, (360 + 16 * i) / 512, 424 / 512) for i in range(9)},
}


class _FieldMesh(MeshBuilder):
    """Rigid sheet-metal cases. Keep the atlas out of the donor rigs."""

    def __init__(self, name: str, metal: str) -> None:
        super().__init__(name, BONES_RIGID, model_type="rigid")
        self.metal = metal
        self.covered: set[int] = set()

    def panel(self, region: str, bl: Vec3, br: Vec3, tr: Vec3, tl: Vec3) -> None:
        u, v, r, b = _FIELD_UV[region]
        first = len(self.faces)
        self.add_quad_uv(self.metal, bl, br, tr, tl, (u, b), (r, b), (r, v), (u, v))
        self.covered.update((first, first + 1))

    def folded_panel(self, region: str, center: Vec3, size: Vec3, edge: str, *, closed: bool = False) -> None:
        """Front stamping and four returns, with an optional back for a moving drawer."""
        x, y, z = center
        depth, w, h = size[0], size[1] / 2, size[2] / 2
        front = [(x + depth / 2, y + dy, z + dz) for dy, dz in ((-w, -h), (w, -h), (w, h), (-w, h))]
        back = [(px - depth, py, pz) for px, py, pz in front]
        self.panel(region, *front)
        # Keep even the full-width slat returns on the plain casting,
        # clear of the drawer lock to its right.
        scale = min(0.08, 2 / max(size))
        for i in range(4):
            self.add_quad(edge, back[i - 1], back[i], front[i], front[i - 1], uv_scale=scale)
        if closed:
            self.add_quad(edge, *reversed(back), uv_scale=scale)

    def add_quad(self, mat_name: str, p0: Vec3, p1: Vec3, p2: Vec3, p3: Vec3,
                 bone_idx: int = 0, uv_scale: float = 0.08, double_sided: bool = False) -> None:
        w, h = math.dist(p0, p1), math.dist(p0, p3)
        if (mat_name == self.metal and not double_sided and bone_idx == 0
                and min(w, h) >= 3.5 and max(w, h) <= 4 * min(w, h)):
            self.panel("panel", p0, p1, p2, p3)
        else:
            super().add_quad(mat_name, p0, p1, p2, p3, bone_idx, uv_scale, double_sided)

    def conduit(self, mat: str, x: float, path: list[tuple[float, float]], radius: float) -> None:
        """Sweep a continuous tube in the cabinet plane. Bury both ends in fittings."""
        points = [(x, y, z) for y, z in path]
        tangents = [v_norm(v_sub(b, a)) for a, b in zip(points, points[1:])]
        rings = []
        for i, point in enumerate(points):
            tangent = v_norm(v_add(tangents[max(0, i - 1)], tangents[min(i, len(tangents) - 1)]))
            across = v_cross(tangent, (1, 0, 0))
            ring = []
            for j in range(5):
                angle = math.tau * j / 5
                normal = v_add((math.cos(angle), 0, 0), v_scale(across, math.sin(angle)))
                ring.append(v_add(point, v_scale(normal, radius)))
            rings.append(ring)
        for start, end in zip(rings, rings[1:]):
            for j in range(5):
                self.add_quad(mat, start[j - 1], start[j], end[j], end[j - 1])

    def service_doors(self, x: float, y: float, z: float, width: float, height: float) -> None:
        # Both side covers stand off the cabinet on a rolled steel return.
        for side in (-1, 1):
            a, b = x + side * width / 2, x - side * width / 2
            face = side * (y + 0.45)
            lo, hi = z - height / 2, z + height / 2
            corners = [(a, face, lo), (b, face, lo), (b, face, hi), (a, face, hi)]
            self.panel("door", *corners)
            inset = (0, -side * 0.9, 0)
            for start, end in zip(corners, corners[1:] + corners[:1]):
                self.add_quad(self.metal, end, start, v_add(start, inset), v_add(end, inset))

    def gauge(self, x: float, y: float, z: float, r: float, bezel: str, *,
              dial: tuple[str, tuple[float, float, float, float]]) -> None:
        self.add_tapered_prism(bezel, (x - 0.2, y, z), (x + 0.55, y, z),
                               r * 1.10, r, sides=12, cap_start=False, cap_end=False)
        paint, (u, v, right, bottom) = dial
        center = self.add_vert((x + 0.55, y, z))
        rim = []
        for i in range(12):
            a = math.tau * i / 12
            c, s = math.cos(a), math.sin(a)
            vert = self.add_vert((x + 0.55, y + r * c, z + r * s))
            rim.append((vert, (u + (right - u) * (0.5 + 0.5 * c), v + (bottom - v) * (0.5 - 0.5 * s))))
        for (a, uv_a), (b, uv_b) in zip(rim, rim[1:] + rim[:1]):
            self.covered.add(len(self.faces))
            self.add_tri(paint, center, a, b, ((u + right) / 2, (v + bottom) / 2), uv_a, uv_b)

    def finish_metal(self) -> None:
        # Tubes, mouldings and small fittings retain their original UV
        # proportions, scaled together to stay inside the unmarked area.
        u, v, r, b = _FIELD_UV["casting"]

        def fit(uv: tuple[float, float]) -> tuple[float, float]:
            return (u + (r - u) * uv[0] / 4, v + (b - v) * uv[1] / 4)

        for i, f in enumerate(self.faces):
            if f.mat_idx != self.mat(self.metal) or i in self.covered:
                continue
            self.faces[i] = replace(f, uv0=fit(f.uv0), uv1=fit(f.uv1), uv2=fit(f.uv2))


# Only the pack uses these UVs. The top half of its steel sheet used to
# duplicate a cabinet door and dial. Leave padding for the normal-map mips.
_PACK_DRUM = (0.52, 0.98, 0.025, 0.475)
_PACK_RAILS = (0.050, 0.154, 0.258)


def _pack_rail(m: _FieldMesh, y: float, slot: int) -> None:
    """Fold a retaining strip into the case. Its four return edges disappear into the steel."""
    front = [(-3.50, y + dy, z) for dy, z in ((0.46, -5.17), (-0.46, -5.17), (-0.46, 6.40), (0.46, 6.40))]
    u = _PACK_RAILS[slot]
    first = len(m.faces)
    m.add_quad_uv(m.metal, *front, (u - 0.019, 0.475), (u + 0.019, 0.475),
                  (u + 0.019, 0.025), (u - 0.019, 0.025))
    m.covered.update((first, first + 1))
    for a, b in zip(front, front[1:] + front[:1]):
        m.add_quad(m.metal, b, a, v_add(a, (0.63, 0, 0)), v_add(b, (0.63, 0, 0)))


def _pack_hardware_uv(m: _FieldMesh, first: int, last: int, part: str) -> None:
    # The four kick plates are on the kiosk material. On the pack steel
    # the same strip can hold fittings with their own normal and gloss.
    u0, u1, v0, v1 = {
        "coil": (0.51, 0.74, 0.855, 0.985),
        "socket": (0.76, 0.89, 0.855, 0.985),
        "screw": (0.91, 0.99, 0.88, 0.96),
    }[part]
    _remap_faces_to_atlas(m, first, last, m.metal, u0, u1, (v0, v1))
    m.covered.update(range(first, last))


def _pack_loop(m: _FieldMesh, trim: str) -> None:
    # One bent copper loop. The parallel rails meet at mitred corners.
    # Both open ends are buried in ribbed insulators on the mounting plate.
    outer = [(-5.34, 8.6), (-5.34, 12.86), (-4.60, 13.66), (-2.20, 13.66), (-1.46, 12.86), (-1.46, 8.6)]
    inner = [(-4.66, 8.6), (-4.66, 12.57), (-4.32, 12.94), (-2.48, 12.94), (-2.14, 12.57), (-2.14, 8.6)]
    for i in range(len(outer) - 1):
        loop = (outer[i], outer[i + 1], inner[i + 1], inner[i])
        front = [(-1.66, y, z) for y, z in loop]
        back = [(-0.84, y, z) for y, z in loop]
        m.add_quad_uv(trim, *front)
        m.add_quad_uv(trim, *reversed(back))
        for j in (0, 2):
            m.add_quad_uv(trim, front[j + 1], front[j], back[j], back[j + 1])
    m.add_box(m.metal, (-1.25, -3.40, 8.04), (1.56, 4.28, 1.05))
    for y in (-5.0, -1.8):
        start = len(m.faces)
        m.add_tapered_prism(m.metal, (-1.25, y, 8.45), (-1.25, y, 9.57),
                            0.73, 0.64, sides=8, cap_start=False, uv_v_repeat=1.0)
        _pack_hardware_uv(m, start, start + 16, "socket")
        m.add_tapered_prism(m.metal, (-2.02, y, 8.1), (-2.27, y, 8.1),
                            0.41, 0.33, sides=6, cap_start=False)
        _pack_hardware_uv(m, len(m.faces) - 6, len(m.faces), "screw")


def build_companion_rig(name: str = COMPANION_RIG_XMODEL) -> MeshBuilder:
    """Sheet 10 field-relay pack: 12u W x 6u D x 14u H steel body, flush spine plate, rear twin amber chevrons,
    amber side bars, a 360 deg amber collar around a ~10u whip antenna, and a battery drum underneath."""
    steel = "mtl_bz_companion_steel"
    m = _FieldMesh(name, steel)
    slot = COMPANION_PACKS.index(name)
    amber = "mtl_bz_companion_iff"

    # Main body, slightly chamfered, and the flush spine plate against the back.
    m.add_beveled_box(steel, (0.0, 0.0, 0.6), (6.0, 12.0, 12.8), bevel=0.55, bone_idx=0)
    m.add_box(steel, (3.25, 0.0, 0.6), (0.5, 10.4, 11.6), omit_back=True)
    # Lid: a stepped cap with the 360 deg amber collar ring and the whip antenna on top.
    m.add_beveled_box(steel, (0.0, 0.0, 7.35), (5.2, 10.6, 0.7), bevel=0.25, bone_idx=0)
    m.add_tapered_prism(amber, (0.0, 0.0, 7.6), (0.0, 0.0, 8.5), 1.50, 1.50, sides=12, cap_start=False)
    # The collar already closes the base of the antenna.
    m.add_tapered_prism(steel, (0.0, 0.0, 8.5), (0.0, 0.0, 9.1), 0.9, 0.55, sides=10, cap_start=False)
    m.add_tapered_prism(steel, (0.0, 0.0, 9.1), (0.0, 0.0, 18.6), 0.16, 0.09, sides=6, cap_start=False, cap_end=False)
    m.add_tapered_prism(steel, (0.0, 0.0, 18.5), (0.0, 0.0, 19.0), 0.26, 0.12, sides=6, bone_idx=0)
    # Clock the drum seam toward the spine. Both ends disappear under the retaining rings.
    start = len(m.faces)
    m.add_tapered_prism(steel, (-0.66, -5.6, -6.6), (-0.66, 5.6, -6.6), 1.55, 1.55, sides=10,
                        cap_start=False, cap_end=False, angle_offset_deg=180, uv_v_repeat=1.0)
    u0, u1, v0, v1 = _PACK_DRUM
    _remap_faces_to_atlas(m, start, len(m.faces), steel, u0, u1, (v0, v1))
    m.covered.update(range(start, len(m.faces)))
    for y in (-6.1, 5.6):
        m.add_tapered_prism(steel, (-0.66, y, -6.6), (-0.66, y + 0.5, -6.6), 1.75, 1.75, sides=10,
                            cap_start=y < 0, cap_end=y > 0)
        _pack_hardware_uv(m, len(m.faces) - 10, len(m.faces), "screw")

    # Map the complete recessed plate to all three viewing angles. Fold
    # the edges into the case without a second coplanar face at the back.
    rear = -3.0
    plate_first = len(m.faces)
    rim = [(rear - 0.24, y, z) for y, z in ((4.6, -4.3), (-4.6, -4.3), (-4.6, 5.9), (4.6, 5.9))]
    m.add_quad_uv(amber, *rim)
    for a, b in zip(rim, rim[1:] + rim[:1]):
        m.add_quad(steel, b, a, v_add(a, (0.32, 0, 0)), v_add(b, (0.32, 0, 0)))
    # Wrap the dark backing around both flanks. In fog the steel otherwise
    # washes into the side bar as the Marine turns his shoulders.
    for side in (-1, 1):
        y = side * 6.04
        start, end = side * 2.58, -side * 2.58
        m.add_quad_uv(amber, (start, y, -3.7), (end, y, -3.7), (end, y, 6.18), (start, y, 6.18))
    plate_last = len(m.faces)
    # Mitre the two strokes at the peak so they read as one raised mark
    # at arm's length. The return edges disappear into the dark plate.
    for cz in (2.96, -1.12):
        edge = [(rear - 0.92, y, cz + dz) for y, dz in (
            (0, 1.82), (3.74, -0.50), (2.86, -1.87),
            (0, -0.10), (-2.86, -1.87), (-3.74, -0.50),
        )]
        # Both chevron halves share a mitre and the same glass edge profile.
        m.add_quad_uv(amber, *edge[:4])
        m.add_quad_uv(amber, *edge[3:], edge[0], (0, 0), (1, 0), (1, 1), (0, 1))
        for a, b in zip(edge, edge[1:] + edge[:1]):
            m.add_quad(amber, b, a, v_add(a, (0.72, 0, 0)), v_add(b, (0.72, 0, 0)))
    # Side flanks (+/-Y): one vertical amber bar each, between two steel vent ribs.
    for side in (-1.0, 1.0):
        y = side * 6.05
        m.add_box(amber, (-0.3, y, 1.2), (1.94, 0.34, 7.6), bone_idx=0)
        for dx in (-2.18, 1.58):
            m.add_box(steel, (dx, y, 1.2), (0.5, 0.3, 8.6), bone_idx=0)

    # Reinforced side rails and short rain louvres below the side markers.
    for side in (-1, 1):
        _pack_rail(m, side * 5.10, slot)
        for z in (-4.75, -3.92, -3.09):
            m.add_box(steel, (0, side * 6.04, z), (3.8, 0.35, 0.39), rot_xyz=(-side * 22, 0, 0))

    # The same spine plate and IFF sight lines on all three radios. The
    # fittings above the lid change the silhouette even in profile.
    trim_first = len(m.faces)
    if slot == 0:
        _pack_loop(m, amber)
    elif slot == 1:
        # Two ceramic-capped reserve cells in their retaining sockets.
        for side in (-1, 1):
            y = side * 3.55
            start = len(m.faces)
            m.add_tapered_prism(steel, (-0.5, y, 7.6), (-0.5, y, 11.55),
                                1.64, 1.48, sides=8, cap_start=False, uv_v_repeat=1.0)
            _pack_hardware_uv(m, start, start + 16, "socket")
            # Match the socket's facets. A hexagon sinks through its flats.
            m.add_tapered_prism(amber, (-0.5, y, 10.07), (-0.5, y, 11.35),
                                1.62, 1.58, sides=8, cap_start=False, cap_end=False, uv_v_repeat=1.0)
            m.add_tapered_prism(steel, (-0.5, y, 11.55), (-0.5, y, 11.92),
                                1.17, 1.11, sides=6, cap_start=False, cap_end=False)
            m.add_tapered_prism(steel, (-0.5, y, 11.92), (-0.5, y, 12.45),
                                1.11, 0.75, sides=6, cap_start=False)
            _pack_hardware_uv(m, len(m.faces) - 6, len(m.faces), "screw")
    else:
        # Cable drum with two flanges on the opposite shoulder.
        m.add_box(steel, (-0.3, 3.45, 8.2), (4.1, 3.0, 1.4))
        m.add_tapered_prism(steel, (-2.2, 3.45, 10.2), (1.6, 3.45, 10.2),
                            1.6, 1.6, sides=8, cap_start=False, cap_end=False, uv_v_repeat=1.0)
        _pack_hardware_uv(m, len(m.faces) - 16, len(m.faces), "coil")
        for x in (-2.65, 1.55):
            m.add_tapered_prism(steel, (x, 3.45, 10.2), (x + 0.5, 3.45, 10.2),
                                2.35, 2.35, sides=8, cap_start=x > 0)
        # The forward flange has a perforated face on the same IFF page.
        rim = [m.add_vert((-2.65, 3.45 + 2.35 * math.cos(i * math.tau / 8),
                           10.2 + 2.35 * math.sin(i * math.tau / 8))) for i in range(8)]
        for i, a in enumerate(rim):
            m.add_tri(amber, m.add_vert((-2.65, 3.45, 10.2)), a, rim[i - 1], (0.5, 0.5),
                      (0.5 + 0.5 * math.cos(i * math.tau / 8), 0.5 + 0.5 * math.sin(i * math.tau / 8)),
                      (0.5 + 0.5 * math.cos((i - 1) * math.tau / 8), 0.5 + 0.5 * math.sin((i - 1) * math.tau / 8)))
        for end, sign in ((-2.65, -1), (2.05, 1)):
            m.add_tapered_prism(steel, (end, 3.45, 10.2), (end + sign * 0.37, 3.45, 10.2),
                                0.61, 0.49, sides=6, cap_start=False)
            _pack_hardware_uv(m, len(m.faces) - 6, len(m.faces), "screw")
    trim_last = len(m.faces)
    # Short amber pips beneath the chevrons identify the same slot in fog.
    for i in range(slot + 1):
        y = (i - slot / 2) * 1.72
        m.add_quad_uv(amber, (-3.31, y + 0.54, -3.94), (-3.31, y - 0.54, -3.94),
                      (-3.31, y - 0.54, -3.35), (-3.31, y + 0.54, -3.35))

    # A folded lower radio panel and two narrow retaining bands on the cell.
    m.panel("stripe", (-3.05, 4.2, -5.2), (-3.05, -4.2, -5.2),
            (-3.05, -4.2, -4.5), (-3.05, 4.2, -4.5))
    for y in (-3.7, 3.7):
        m.add_tapered_prism(steel, (-0.66, y - 0.28, -6.6), (-0.66, y + 0.28, -6.6),
                            1.69, 1.69, sides=10, cap_start=False, cap_end=False)
    m.finish_metal()

    # The last fifth carries low-luminance copper, ivory and the punched
    # reel. Keep the bright marks and their black backplate uncontaminated.
    trim = ((0.25, 0.43), (0.54, 0.71), (0.02, 0.18))[slot]
    amber_idx = m.materials.index(amber)
    for i, f in enumerate(m.faces):
        if f.mat_idx != amber_idx:
            continue
        if trim_first <= i < trim_last:
            _remap_faces_to_atlas(m, i, i + 1, amber, 0.82, 0.98, trim)
        elif plate_first <= i < plate_last:
            _remap_faces_to_atlas(m, i, i + 1, amber, 0.56, 0.765)
        else:
            _remap_faces_to_atlas(m, i, i + 1, amber, 0.10, 0.40)

    # Re-express the body-frame mesh in j_spine4 space (positions and normals).
    m.verts = [(_body_to_spine(p), bone) for p, bone in m.verts]
    m._vert_map = {}
    origin = _body_to_spine((0.0, 0.0, 0.0))

    def rot(n: Vec3) -> Vec3:
        return v_sub(_body_to_spine(n), origin)

    m.faces = [
        FaceDef(mat_idx=f.mat_idx, v0=f.v0, v1=f.v1, v2=f.v2, n0=rot(f.n0), n1=rot(f.n1), n2=rot(f.n2),
                uv0=f.uv0, uv1=f.uv1, uv2=f.uv2)
        for f in m.faces
    ]
    return m


# ---------------------------------------------------------------------------
# 7. STATION KIOSKS (4 Distinct 1945 Group 935 Silhouettes — +X Front, z=-4..0 Skirt, <=72u H)
# ---------------------------------------------------------------------------


# Match each patch's texel aspect to the physical glass. Otherwise the
# coarser axis selects a mip that blurs the lettering or graduations.
_SERUM_HALF_WIDTH = 0.48 * 1.36 / 24.0
_PRESS_HALF_HEIGHT = 0.22 * 7.6 / 19.6


class _Cabinet(_FieldMesh):
    """Keep only the outside of a static assembly. Moving parts never act as occluders."""

    def __init__(self, name: str, metal: str) -> None:
        super().__init__(name, metal)
        self.solids: list[tuple[Vec3, Vec3, Vec3, float]] = []

    def add_box(self, mat_name: str, center: Vec3, size: Vec3, bone_idx: int = 0,
                rot_xyz: Vec3 = (0, 0, 0), uv_scale: float = 0.08, omit_back: bool = False) -> None:
        super().add_box(mat_name, center, size, bone_idx, rot_xyz, uv_scale, omit_back)
        if not omit_back:
            self.solids.append((center, v_scale(size, 0.5), rot_xyz, 0.0))

    def add_beveled_box(self, mat_name: str, center: Vec3, size: Vec3, bevel: float = 0.6,
                        bone_idx: int = 0, rot_xyz: Vec3 = (0, 0, 0), uv_scale: float = 0.04) -> None:
        super().add_beveled_box(mat_name, center, size, bevel, bone_idx, rot_xyz, uv_scale)
        b = min(bevel, min(size) * 0.24)
        if b >= 1e-4:
            self.solids.append((center, v_scale(size, 0.5), rot_xyz, b))

    def finish_metal(self) -> None:
        super().finish_metal()
        for center, half, angles, bevel in self.solids:
            # A box with rolled upper and lower edges is a convex intersection
            # of planes. Require the whole triangle inside one box and at least
            # one corner strictly inside. Coplanar, protruding and moving faces stay.
            inside = set()
            deep = set()
            for i, (point, _) in enumerate(self.verts):
                v = v_sub(point, center)
                for angle, rotate in zip(reversed(angles), (rot_z, rot_y, rot_x)):
                    if angle:
                        v = rotate(v, -angle)
                x, y, z = (abs(a) - b for a, b in zip(v, half))
                extent = max(x, y, z, max(x, y) + z + bevel)
                if extent <= 1e-6:
                    inside.add(i)
                    if extent < -1e-4:
                        deep.add(i)
            if deep:
                self.faces = [f for f in self.faces if not (
                    f.v0 in inside and f.v1 in inside and f.v2 in inside
                    and (f.v0 in deep or f.v1 in deep or f.v2 in deep))]

        live = sorted({i for f in self.faces for i in (f.v0, f.v1, f.v2)})
        if len(live) != len(self.verts):
            index = {old: new for new, old in enumerate(live)}
            self.verts = [self.verts[i] for i in live]
            self._vert_map = {k: index[i] for k, i in self._vert_map.items() if i in index}
            self.faces = [replace(f, v0=index[f.v0], v1=index[f.v1], v2=index[f.v2]) for f in self.faces]


def build_station_kiosk(name: str, kind: str) -> MeshBuilder:
    """1945 Group 935 Station Kiosk (rigid tag_origin, +X front, z=-4..0 burial skirt, <=72u H, <=1,500 verts, <=4 mats)."""
    frame = "mtl_bz_kiosk_frame"
    m = _Cabinet(name, frame)
    enamel = "mtl_bz_kiosk_enamel"  # Olivgruen Group 935 apothecary steel (#424b3a)
    iron = "mtl_bz_kiosk_iron"      # Dark forged parkerized iron (#262b30)
    plate935 = "mtl_bz_kiosk_935"   # Stamped "935" riveted steel faceplate
    brass = "mtl_bz_kiosk_brass"    # Restrained weathered brass (<=10%)
    glow_by_kind = {
        "perks": "mtl_bz_kiosk_perks_glow",
        "class": "mtl_bz_kiosk_class_glow",
        "arsenal": "mtl_bz_kiosk_arsenal_glow",
        "pap": "mtl_bz_kiosk_pap_glow",
    }
    glow = glow_by_kind[kind]

    def add_aabb(mat: str, x0: float, y0: float, z0: float, x1: float, y1: float, z1: float, bevel: float = 0.0) -> None:
        c = ((x0 + x1) * 0.5, (y0 + y1) * 0.5, (z0 + z1) * 0.5)
        sz = (abs(x1 - x0), abs(y1 - y0), abs(z1 - z0))
        if bevel > 0.0:
            m.add_beveled_box(mat, c, sz, bevel=bevel, bone_idx=0)
        else:
            m.add_box(mat, c, sz, bone_idx=0, uv_scale=0.04)

    if kind == "perks":
        # 1) Specialty Perk Station (26u W x 22u D x 70u H, Emerald #12a856, <=1,450v / <=1,100t, 4 mats)
        # Tall narrow 16-segment smooth-arched Olivgruen Group 935 Serum & Ampoule Dispensary over bolted Panzergrau plinth!
        add_aabb(frame, -11.0, -13.0, -4.0, 11.0, 13.0, 4.5, bevel=0.7)
        add_aabb(frame, -10.2, -12.0, 4.5, 10.2, 12.0, 7.6)
        add_aabb(brass, -9.8, -11.6, 7.4, 9.8, 11.6, 8.4)
        # True smooth 16-segment rounded-arch Olivgruen cabinet body (z=8.4..70.0u!)
        arch_pts: list[tuple[float, float]] = [(-11.4, 8.4), (11.4, 8.4), (11.4, 58.6)]
        for s in range(1, 16):
            ang = math.radians(180.0 * s / 16.0)
            arch_pts.append((math.cos(ang) * 11.4, 58.6 + math.sin(ang) * 11.4))
        arch_pts.append((-11.4, 58.6))
        m.add_extruded_yz_profile(enamel, -10.0, 7.2, arch_pts, bone_idx=0, uv_scale=0.04)
        # Raised Panzergrau front outer arch trim pillars & recessed shadow alcove framing the 3 serum tubes
        # The two outer rails carry glass behind the sliding pressure sleeves.
        # Their rear faces are buried in the enamel casting.
        for y in (-10.2, 10.2):
            m.add_box(frame, (8.3, y, 33.5), (2.6, 2.8, 50.2), omit_back=True)
            m.add_quad_uv(glow, (9.65, y - 0.76, 29.5), (9.65, y + 0.76, 29.5),
                          (9.65, y + 0.76, 40.5), (9.65, y - 0.76, 40.5),
                          (0.786, 0.93), (0.828, 0.93), (0.828, 0.07), (0.786, 0.07))
        add_aabb(frame, 7.0, -11.6, 8.4, 9.8, 11.6, 25.0, bevel=0.35)
        # A continuous curved moulding shares each section across adjacent spans.
        sections = []
        for i in range(13):
            angle = math.pi * i / 12
            section = []
            for x, r in ((7.0, 9.4), (9.1, 9.4), (9.6, 9.9), (9.6, 11.1), (9.1, 11.6), (7.0, 11.6)):
                section.append((x, r * math.cos(angle), 58.6 + r * math.sin(angle)))
            sections.append(section)
        for left, right in zip(sections, sections[1:]):
            for j in range(len(left) - 1):  # back of the moulding seats against the arch
                k = j + 1
                m.add_quad(frame, left[j], left[k], right[k], right[j])
        # Continuous seamless 12-segment narrow curved arched emerald transom strip following the arch (Sheet 08 / O13!)
        r_in, r_out = 6.8, 8.3
        for s in range(12):
            a0 = math.radians(164.0 - 148.0 * s / 12.0)
            a1 = math.radians(164.0 - 148.0 * (s + 1) / 12.0)
            p_bl = (7.60, math.cos(a0) * r_in, 58.6 + math.sin(a0) * r_in)
            p_br = (7.60, math.cos(a1) * r_in, 58.6 + math.sin(a1) * r_in)
            p_tr = (7.60, math.cos(a1) * r_out, 58.6 + math.sin(a1) * r_out)
            p_tl = (7.60, math.cos(a0) * r_out, 58.6 + math.sin(a0) * r_out)
            # Sweep a single frosted lens across the whole arch. The last
            # quarter of the serum atlas is reserved for this transom.
            u0 = 0.77 + 0.21 * s / 12
            u1 = 0.77 + 0.21 * (s + 1) / 12
            m.add_quad_uv(glow, p_bl, p_br, p_tr, p_tl, (u0, 0.92), (u1, 0.92), (u1, 0.08), (u0, 0.08))
        # 3 slender steel-caged emerald serum ampoules (recessed vertical slits clear of collars, ZERO ring clipping!)
        for tube, ty in enumerate((-5.6, 0.0, 5.6)):
            m.add_tapered_prism(frame, (7.7, ty, 27.0), (7.7, ty, 54.0), 1.65, 1.65, sides=6,
                                cap_start=False, cap_end=False)  # buried inside the end collars
            # Each chamber has its own fill line and inspection scale.
            center = (tube + 0.5) / 4
            u0, u1 = center - _SERUM_HALF_WIDTH, center + _SERUM_HALF_WIDTH
            m.add_quad_uv(
                glow,
                (9.55, ty - 0.68, 28.4),
                (9.55, ty + 0.68, 28.4),
                (9.55, ty + 0.68, 52.4),
                (9.55, ty - 0.68, 52.4),
                (u0, 0.98), (u1, 0.98), (u1, 0.02), (u0, 0.02),
            )
            # Side framing iron rails hugging the slit (no mid-ring crossing over the glass!)
            add_aabb(frame, 8.8, ty - 1.15, 28.0, 9.65, ty - 0.68, 52.8)
            add_aabb(frame, 8.8, ty + 0.68, 28.0, 9.65, ty + 1.15, 52.8)
            m.add_tapered_prism(brass, (7.7, ty, 25.6), (7.7, ty, 27.6), 1.94, 1.94, sides=6, cap_end=False, rim_fan=True)
            m.add_tapered_prism(brass, (7.7, ty, 53.2), (7.7, ty, 55.2), 1.94, 1.94, sides=6, cap_start=False, rim_fan=True)
        # Paired return pipes run outside the green inspection windows.
        for side in (-1, 1):
            m.conduit(brass, 9.68, [(side * y, z) for y, z in
                       ((8.5, 23), (10.9, 27), (12.25, 32), (12.25, 49), (11, 54), (8.5, 56))], 0.72)
            for z in (23, 56):
                m.add_box(frame, (9.7, side * 8.6, z), (2, 2.4, 1.8), omit_back=True)
        m.panel("stripe", (12.76, -6.9, 13), (12.76, 6.9, 13), (12.76, 6.9, 15.2), (12.76, -6.9, 15.2))
        m.service_doors(-1.4, 11.65, 32, 13.6, 29)
        m.gauge(7.22, 0, 60.45, 3.75, brass, dial=(glow, _STATION_DIALS[kind]))
        # Cast returns at the shoulder and foot of the arched shell.
        for z in (9.6, 56.6):
            add_aabb(frame, -10.3, -11.8, z, 7.3, 11.8, z + 1.1)
        # Strainer slots and a spindle joining the tap to its crossbar.
        for y in (-4, -2, 0, 2, 4):
            # Flush dark slots in the brass grate.
            m.add_quad(frame, (10.0, y - 0.28, 13.47), (11.7, y - 0.28, 13.47),
                       (11.7, y + 0.28, 13.47), (10.0, y + 0.28, 13.47))
        # Genuine recessed cast-iron drip catch basin (4 rim walls + recessed floor) + protruding curved brass gooseneck tap! (O13)
        add_aabb(frame, 9.4, -7.2, 11.4, 12.6, 7.2, 13.0)        # basin floor
        add_aabb(frame, 12.0, -7.2, 13.0, 12.7, 7.2, 15.2)                    # front lip wall
        add_aabb(frame, 9.4, -7.2, 13.0, 12.6, -6.4, 15.2)                    # left rim wall
        add_aabb(frame, 9.4, 6.4, 13.0, 12.6, 7.2, 15.2)                      # right rim wall
        add_aabb(brass, 9.8, -6.2, 13.0, 11.9, 6.2, 13.4)                     # brass drain grate inside basin
        m.add_tapered_prism(brass, (9.4, 0.0, 21.4), (11.6, 0.0, 21.4), 0.72, 0.56, sides=6, bone_idx=0, rim_fan=True)
        m.add_tapered_prism(brass, (11.4, 0.0, 21.6), (11.4, 0.0, 17.8), 0.46, 0.36, sides=6,
                            cap_end=False, rim_fan=True)
        # Flare the mouth and leave a real opening for the falling dose.
        def nozzle(i, radius, z):
            angle = math.tau * i / 8
            return 11.4 + math.cos(angle) * radius, math.sin(angle) * radius, z

        for i in range(8):
            m.add_quad(brass, nozzle(i, 0.62, 17.64), nozzle(i + 1, 0.62, 17.64),
                       nozzle(i + 1, 0.32, 18.58), nozzle(i, 0.32, 18.58))
            m.add_quad(brass, nozzle(i + 1, 0.62, 17.64), nozzle(i, 0.62, 17.64),
                       nozzle(i, 0.33, 17.79), nozzle(i + 1, 0.33, 17.79))

    elif kind == "class":
        # 2) Class Station (32u W x 26u D x 58u H, Cobalt #186ce2, 4 mats: frame/plate935/brass/glow)
        # Waist-high tapered Group 935 Field Command Switchboard Lectern + open rear fork yoke & pointed "935" shield!
        add_aabb(frame, -13.0, -16.0, -4.0, 13.0, 16.0, 4.2, bevel=0.8)
        add_aabb(frame, -10.8, -13.2, 4.2, 10.8, 13.2, 7.6, bevel=0.5)
        # Slimmer tapered pedestal column (authentic lectern silhouette, NOT a fat cube!)
        add_aabb(frame, -7.8, -9.8, 7.6, 7.2, 9.8, 32.0, bevel=0.5)
        m.service_doors(-0.3, 10.05, 19.6, 11.8, 18.8)
        # The cast foot flares out from the column to meet the plinth.
        for side in (-1, 1):
            m.add_beveled_box(frame, (-0.3, side * 10.55, 10.25), (17.6, 1.9, 6.1),
                              bevel=0.4, rot_xyz=(side * 22, 0, 0))
        m.gauge(7.24, 0, 24, 3.75, brass, dial=(glow, _STATION_DIALS[kind]))
        # Circular stamped "935" plinth medallion on lower front pedestal (outward +X CCW: -Y -> +Y)!
        m.add_tapered_prism(frame, (6.8, 0.0, 13.5), (7.8, 0.0, 13.5), 4.2, 4.2, sides=9, cap_start=False)
        m.add_quad_uv(
            plate935,
            (7.86, -3.2, 10.6),
            (7.86, +3.2, 10.6),
            (7.86, +3.2, 16.4),
            (7.86, -3.2, 16.4),
            bone_idx=0,
        )
        # Wide flared angled command switchboard console desk (32u W x 26u D, sloped 20 deg toward player!)
        m.add_beveled_box(frame, (1.2, 0.0, 35.8), (22.0, 31.0, 6.2), bevel=0.65, bone_idx=0, rot_xyz=(0.0, 20.0, 0.0))
        # Raised riveted side cheek bezels flanking ONE continuous backlit frosted map-glass tactical plate!
        m.add_beveled_box(frame, (1.6, -12.8, 37.8), (18.5, 4.2, 3.2), bevel=0.35, bone_idx=0, rot_xyz=(0.0, 20.0, 0.0))
        m.add_beveled_box(frame, (1.6, +12.8, 37.8), (18.5, 4.2, 3.2), bevel=0.35, bone_idx=0, rot_xyz=(0.0, 20.0, 0.0))
        # The chart takes the full width. Keep its glass texels square on the tilted plane.
        # Sloped plane centered at (1.8, 0, 39.2), pitch +20 deg (+X slopes down toward viewer)
        cp = math.cos(math.radians(20.0))
        sp = math.sin(math.radians(20.0))
        dx_h, dy_h = 7.4, 9.8
        sc_c = (1.6, 0.0, 39.35)
        p_bl = (sc_c[0] + dx_h * cp, sc_c[1] - dy_h, sc_c[2] - dx_h * sp)
        p_br = (sc_c[0] + dx_h * cp, sc_c[1] + dy_h, sc_c[2] - dx_h * sp)
        p_tr = (sc_c[0] - dx_h * cp, sc_c[1] + dy_h, sc_c[2] + dx_h * sp)
        p_tl = (sc_c[0] - dx_h * cp, sc_c[1] - dy_h, sc_c[2] + dx_h * sp)
        m.add_quad_uv(glow, p_bl, p_br, p_tr, p_tl, _chart_uv(0, 1), _chart_uv(1, 1), (1, 0), (0, 0))
        # A raised rim follows the map glass pitch, closing the gap to the desk.
        for dx, dy, length, width in ((-7.8, 0, 0.84, 21.2), (7.8, 0, 0.84, 21.2),
                                      (0, -10.2, 14.8, 0.84), (0, 10.2, 14.8, 0.84)):
            pos = v_add(sc_c, rot_y((dx, dy, -0.14), 20))
            m.add_box(brass, pos, (length, width, 0.88), rot_xyz=(0, 20, 0))
        # Fixed graduation marks let the player read the travelling rule.
        # Both scales follow the same 20-degree pitch as the glass and rails.
        for dx in (-7.8, 7.8):
            marks = [v_add(sc_c, rot_y((dx + x, y, 0.332), 20))
                     for x, y in ((0.38, -9.3), (0.38, 9.3), (-0.38, 9.3), (-0.38, -9.3))]
            m.panel("scale", *marks)
        # Tactile brass rotary dials & toggle switches mounted on left/right control cheeks & lower rail!
        for dy in (-12.8, +12.8):
            for rx_off, rz_off in ((-3.5, 40.8), (1.0, 39.2), (5.5, 37.6)):
                m.add_tapered_prism(brass, (rx_off, dy, rz_off - 0.3), (rx_off + 0.5, dy, rz_off + 0.9), 0.95, 0.82, sides=6, cap_start=False, rim_fan=True)
        for dy in (-6.0, 0.0, +6.0):
            m.add_tapered_prism(brass, (9.6, dy, 35.8), (10.8, dy, 36.4), 0.72, 0.62, sides=6, cap_start=False, rim_fan=True)
        # Slender curved open rear steel fork yoke holding pointed heraldic "935" shield crest (peaking cleanly at z=58.0u!)
        for sy in (-1.0, +1.0):
            m.add_tapered_prism(frame, (-6.2, sy * 3.8, 39.5), (-7.8, sy * 7.6, 46.5), 0.85, 0.78, sides=6, cap_start=False, cap_end=False)
            m.add_tapered_prism(frame, (-7.8, sy * 7.6, 46.5), (-7.8, sy * 6.8, 52.7), 0.78, 0.72, sides=6, cap_start=False, cap_end=False)
        m.add_tapered_prism(frame, (-7.8, -7.2, 45.8), (-7.8, 7.2, 45.8), 0.72, 0.72, sides=6, bone_idx=0, rim_fan=True)
        # Patch leads hang in open air between the crest and the console cheeks.
        for side in (-1, 1):
            m.conduit(brass, -7.6, [(side * y, z) for y, z in
                       ((6.8, 52.7), (9.3, 53.3), (11.5, 51.4), (12.1, 48), (13.7, 45.5), (14, 41))], 0.5)
            m.add_box(frame, (7.35, side * 7.5, 18.5), (2.3, 2.4, 22), rot_xyz=(side * 7, 0, 0))
        # Bridge the daylight between the fork and the shield with two
        # turned pivots. Blue enamel inserts face the approaching player.
        for side in (-1, 1):
            m.add_tapered_prism(brass, (-7.8, side * 4.9, 52.7), (-7.8, side * 7.6, 52.7),
                                0.68, 0.68, sides=8, cap_start=False, rim_fan=True)
            y = side * 6.8
            m.add_tapered_prism(brass, (-7.85, y, 52.7), (-6.4, y, 52.7),
                                1.21, 1.06, sides=8, cap_start=False, rim_fan=True)
            m.add_quad_uv(glow, (-6.35, y - 0.58, 52.12), (-6.35, y + 0.58, 52.12),
                          (-6.35, y + 0.58, 53.28), (-6.35, y - 0.58, 53.28),
                          _chart_uv(0.243, 0.324), _chart_uv(0.257, 0.324),
                          _chart_uv(0.257, 0.296), _chart_uv(0.243, 0.296))

    elif kind == "arsenal":
        # 3) Arsenal & Squad Workbench (54u W x 28u D x 62u H, Amber #de7616, <=1,450v / <=1,100t, 4 mats)
        # Wide armored Field Armorer's Workbench w/ paneled drawers, BOLD front-LEFT vise, contoured WWII rifle rack & louvered hood!
        add_aabb(frame, -14.0, -27.0, -4.0, 14.0, 27.0, 4.2, bevel=0.75)
        # Bolted tool chest carcass (z=4.2..30.0) + 9 recessed drawer fronts + 3D brass handles!
        add_aabb(frame, -13.0, -25.4, 4.2, 11.4, 25.4, 30.2, bevel=0.45)
        for column, dy in enumerate((-15.5, 0.0, +15.5)):
            for row, dz in enumerate((10.0, 17.5, 24.8)):
                tab = (2 - row) * 3 + column
                if tab != 4:  # drawer five and its pull are on the moving till
                    _drawer(m, 11.6, dy, dz, tab)
        m.service_doors(-0.8, 25.6, 17.2, 19.6, 20.8)
        for side in (-1, 1):
            y = side * 25
            m.add_box(iron, (3.1, y, 55.0), (5.6, 2.7, 1.9), rot_xyz=(0, -46, 0))
        # Thick dark forged-iron armored benchtop slab (z=30.2..33.0) with lighter steel front edge trim!
        add_aabb(iron, -13.8, -26.8, 30.2, 13.8, 26.8, 33.0, bevel=0.40)
        # Inset drafting square between the vise and the right-hand upright.
        bottom = .55 + _BENCH_HEIGHT
        m.add_quad_uv(glow, (13.1, -10.7, 33.08), (13.1, 22.0, 33.08),
                      (-1.9, 22.0, 33.08), (-1.9, -10.7, 33.08),
                      (.02, bottom), (.98, bottom), (.98, .55), (.02, .55))
        # Worn safety rail and a bank of amber inspection lights under the canopy.
        m.panel("stripe", (13.86, -26, 30.6), (13.86, 26, 30.6), (13.86, 26, 32.6), (13.86, -26, 32.6))
        for y in (-16, -8, 0, 8, 16):
            m.add_quad_uv(glow, (3.45, y - 3.6, 56.5), (3.45, y + 3.6, 56.5),
                          (3.45, y + 3.6, 57.6), (3.45, y - 3.6, 57.6),
                          (0.49, 0.51), (0.51, 0.51), (0.51, 0.49), (0.49, 0.49))
        m.add_box(iron, (2.1, 0, 56.98), (2.6, 44, 1.36), omit_back=True)
        for side in (-1, 1):
            m.add_box(brass, (2.45, side * 24.8, 45), (1.4, 1.6, 23), omit_back=True)
        # BOLD sculpted heavy machinist's bench vise on PLAYER'S FRONT-LEFT (y = -22..-12, high-contrast steel jaw plates!)
        m.add_tapered_prism(frame, (8.8, -17.2, 32.9), (8.8, -17.2, 34.8), 4.2, 3.6, sides=8, cap_start=False, rim_fan=True)
        add_aabb(frame, 5.4, -20.8, 34.6, 9.6, -13.6, 40.4, bevel=0.40)        # tall rear fixed jaw + anvil deck
        add_aabb(iron, 9.4, -20.6, 38.2, 10.2, -13.8, 40.2)                   # contrasting machined jaw face
        add_aabb(frame, 11.4, -20.8, 34.6, 15.2, -13.6, 40.2, bevel=0.40)     # tall sliding front jaw
        add_aabb(iron, 10.8, -20.6, 38.2, 11.6, -13.8, 40.0)                  # contrasting front jaw face
        add_aabb(iron, 8.6, -19.0, 34.6, 12.2, -15.4, 37.2)                   # forged slide beam
        m.add_tapered_prism(brass, (15.0, -17.2, 36.8), (16.98, -17.2, 36.8), 0.72, 0.72, sides=6, cap_start=False, rim_fan=True)
        # The backlit pegboard occupies the top strip. Keep its holes round on the wide panel.
        add_aabb(frame, -13.6, -26.2, 33.0, -5.6, 26.2, 57.5, bevel=0.4)
        m.add_quad_uv(
            glow,
            (-5.45, -22.8, 36.2),
            (-5.45, +22.8, 36.2),
            (-5.45, +22.8, 54.8),
            (-5.45, -22.8, 54.8),
            (0, _PEGBOARD_HEIGHT), (1, _PEGBOARD_HEIGHT), (1, 0), (0, 0),
        )
        # 3 contoured extruded WWII weapon silhouette cards mounted in front of the amber pegboard (A6/S6/G3/O16!)
        # Top: Kar98k bolt-action rifle (angled sloped buttstock, narrow wrist, receiver, long tapered barrel + front sight)
        def add_sloped_card(mat: str, y0: float, z0: float, y1: float, z1: float, h0: float, h1: float) -> None:
            pts_c = [(y0, z0 - h0 * 0.5), (y1, z1 - h1 * 0.5), (y1, z1 + h1 * 0.5), (y0, z0 + h0 * 0.5)]
            # The back of each relief is buried in the rack. Keep the four visible edges.
            a, b, c, d = [(-3.9, y, z) for y, z in pts_c]
            m.add_quad(mat, a, b, c, d)
            for start, end in ((a, b), (c, d), (d, a), (b, c)):
                m.add_quad(mat, end, start, (-5.0, start[1], start[2]), (-5.0, end[1], end[2]))

        # 1) Kar98k (top row, z~51.5)
        add_sloped_card(iron, -20.2, 50.6, -10.5, 51.9, 3.0, 1.35)    # angled wooden buttstock -> wrist
        add_sloped_card(iron, -10.6, 51.9, +4.2, 52.1, 1.65, 1.35)    # receiver + handguard
        add_sloped_card(iron, +4.0, 52.2, +20.2, 52.2, 0.72, 0.52)    # long tapered rifle barrel
        add_aabb(iron, -5.0, 17.6, 52.4, -3.9, 18.6, 53.6)            # hooded front sight post
        add_aabb(brass, -5.0, -6.2, 51.2, -3.7, -5.4, 52.5)           # bolt handle knob
        # 2) STG-44 assault rifle (middle row, z~45.5 — sloped stock, angled grip, curved banana mag, gas tube!)
        add_sloped_card(iron, -19.2, 44.8, -9.8, 45.9, 2.8, 1.45)     # sloped buttstock
        add_sloped_card(iron, -10.0, 45.9, +7.6, 46.1, 1.85, 1.55)    # stamped receiver + handguard
        add_sloped_card(iron, -7.8, 43.0, -5.8, 45.4, 1.45, 1.50)     # angled pistol grip
        add_sloped_card(iron, +0.4, 41.6, +3.6, 45.4, 1.75, 1.85)     # curved forward-swept banana magazine!
        add_sloped_card(iron, +7.4, 46.2, +18.2, 46.2, 0.86, 0.62)    # gas tube + barrel
        add_aabb(iron, -5.0, 15.6, 46.4, -3.9, 16.5, 47.6)            # front sight triangle
        # 3) MP40 SMG (bottom row, z~39.2 — slim wire stock strut, receiver, grip, vertical stick mag, muzzle nut!)
        add_sloped_card(iron, -18.0, 38.8, -11.5, 39.7, 0.65, 0.65)   # underfolder steel stock strut
        add_aabb(iron, -5.0, -18.4, 37.8, -3.9, -17.5, 39.8)          # buttplate
        add_sloped_card(iron, -12.0, 39.8, +5.8, 40.0, 1.55, 1.35)    # tubular receiver
        add_sloped_card(iron, -10.8, 37.2, -9.0, 39.3, 1.25, 1.30)    # angled Bakelite grip
        add_sloped_card(iron, -1.2, 36.2, +0.6, 39.4, 1.15, 1.20)     # slender vertical stick magazine
        add_sloped_card(iron, +5.6, 40.1, +14.8, 40.1, 0.68, 0.56)    # barrel + muzzle nut
        for y in (-25, 25):
            m.add_box(frame, (1.4, y, 57.1), (8.4, 3.2, 1.2))
        # Side uprights + flush louvered overhead hood (<=3u overhang, peaking at z=62.0u!)
        for sy in (-25.0, +25.0):
            add_aabb(frame, -13.6, sy - 1.5, 33.0, 2.2, sy + 1.5, 57.8)
        add_aabb(iron, -14.0, -26.6, 57.4, 3.0, 26.6, 62.0, bevel=0.55)
        for lz in (58.6, 60.2):
            add_aabb(frame, 2.8, -22.5, lz, 3.4, 22.5, lz + 0.55)

    else:
        # 4) Pack-a-Punch Prototype Processing Press (<=42u overall W incl. detached +Y flue to 68.0u H, 600-1,150t, 4 mats!)
        # Squat heavy armored press w/ crisp vector "935" header, ribbed 12-sided grooved steel roller pack, narrow violet slit,
        # and detached PLAYER'S-RIGHT exhaust flue + FORWARD-VISIBLE caged violet sight tube (A7/S7/F10/F24/F27/O10)!
        add_aabb(frame, -15.0, -18.6, -4.0, 15.0, 18.6, 4.8, bevel=0.80)
        # Broad heavy bolted cast-iron lower body + stepped press shoulders (body width 34.8u -> flue fits inside 42u overall!)
        add_aabb(frame, -14.0, -17.4, 4.8, 13.0, 17.4, 21.0, bevel=0.50)
        for sy in (-14.2, +14.2):
            add_aabb(frame, -14.0, sy - 3.3, 21.0, 13.4, sy + 3.3, 44.0)
        m.service_doors(-0.5, 17.65, 32.5, 19.5, 19.2)
        m.panel("stripe", (14.46, -10.8, 21.0), (14.46, 10.8, 21.0),
                (14.46, 10.8, 22.85), (14.46, -10.8, 22.85))
        # Deep dark shadowed intake throat cavity behind the rollers
        add_aabb(iron, -14.0, -11.0, 21.0, 3.4, 11.0, 44.0)
        # Angled lighter-steel weapon-intake feed lip & upper baffle so intake mouth reads clearly in dark maps (G14/O10!)
        add_aabb(frame, 3.4, -11.0, 20.8, 14.4, 11.0, 23.0)
        add_aabb(iron, 3.4, -11.0, 41.4, 13.6, 11.0, 43.8)
        # Deep louvres break up the blank apron under the intake.
        for z in (8.4, 11.4, 14.4, 17.4):
            m.add_box(iron, (13.18, 0, z), (1.45, 22.0, 1.55), rot_xyz=(0, 18, 0))
        for y in (-13.5, 13.5):
            add_aabb(frame, 12.8, y - 0.85, 6.8, 14.0, y + 0.85, 19.0)
        # Fixed axles under the animated sleeves. The rotating mesh has
        # its pivot at each axle centre. Ends sit inside the shoulders.
        for rz in (26.2, 38.4):
            m.add_tapered_prism(iron, (8.6, -11.1, rz), (8.6, +11.1, rz), 2.95, 2.95,
                                sides=12, cap_start=False, cap_end=False)
        # ONE narrow, deep-recessed moody horizontal violet plasma slit between the rollers (outward +X CCW: -Y -> +Y!)
        m.add_quad_uv(
            glow,
            (4.0, -10.2, 30.2),
            (4.0, +10.2, 30.2),
            (4.0, +10.2, 34.4),
            (4.0, -10.2, 34.4),
            bone_idx=0,
        )
        # Squat riveted upper armored press crown (z=43.8..57.6 so the right-side flue towers 10.4u proud to exact 68.0u! F10/O10)
        add_aabb(frame, -14.5, -18.0, 43.8, 13.6, 18.0, 55.4, bevel=0.60)
        add_aabb(iron, -13.4, -16.6, 55.4, 12.4, 16.6, 57.6)
        # Cut a window in the riveted steel plate. Matching edges on the
        # enamel insert prevent a second stencil flickering through at range.
        for left, right, low, high in ((-12.4, -9.8, 45.2, 54.4), (9.8, 12.4, 45.2, 54.4),
                                       (-9.8, 9.8, 45.2, 46.0), (-9.8, 9.8, 53.6, 54.4)):
            u0, u1 = 0.5 + left / 24.8, 0.5 + right / 24.8
            v0, v1 = (54.4 - low) / 9.2, (54.4 - high) / 9.2
            m.add_quad_uv(plate935, (13.72, left, low), (13.72, right, low),
                          (13.72, right, high), (13.72, left, high),
                          (u0, v0), (u1, v0), (u1, v1), (u0, v1))
        # DETACHED asymmetric PLAYER'S-RIGHT (+Y) exhaust flue rising 10.4u proud to exact 68.0u H w/ clean air gap outside crown (total W <= 40.6u! F31)
        m.add_tapered_prism(iron, (-2.2, +20.1, 22.0), (-2.2, +20.1, 67.6), 1.65, 1.50, sides=8, cap_end=False)
        m.add_tapered_prism(frame, (-2.2, +20.1, 65.0), (-2.2, +20.1, 68.0), 1.85, 1.75, sides=8, cap_start=False, rim_fan=True)
        for bz in (28.0, 50.0):
            add_aabb(frame, -3.8, 17.2, bz - 1.3, -0.4, 20.3, bz + 1.3)
        # FORWARD-OFFSET unoccluded caged vertical violet plasma sight-tube at x=+10.2, y=+18.8 (visible head-on AND oblique! F10/O10)
        m.add_tapered_prism(glow, (10.2, +18.8, 24.5), (10.2, +18.8, 52.0), 1.42, 1.42, sides=8, cap_start=False, cap_end=False, uv_v_repeat=1.0)
        for cz in (24.0, 38.2, 52.4):
            m.add_tapered_prism(iron, (10.2, +18.8, cz - 0.85), (10.2, +18.8, cz + 0.85), 1.82, 1.82, sides=8, bone_idx=0, rim_fan=True)
        for c_ang in (45.0, 135.0, 225.0, 315.0):
            rad = math.radians(c_ang)
            m.add_tapered_prism(
                iron,
                (10.2 + math.cos(rad) * 1.72, 18.8 + math.sin(rad) * 1.72, 24.0),
                (10.2 + math.cos(rad) * 1.72, 18.8 + math.sin(rad) * 1.72, 52.4),
                0.22,
                0.22,
                sides=4,
                cap_start=False,
                cap_end=False,
            )
        # A high return over the crown, with a pair of boxed compression fittings.
        m.conduit(frame, -2.2, [(2, 57), (2, 61), (4, 63), (13, 63), (16, 60), (20, 60)], 1.16)
        for y, z in ((2, 58), (18.6, 60)):
            m.add_box(iron, (-2.2, y, z), (3.6, 3.6, 3.6))
        for y in (-14.2, 14.2):
            m.add_quad_uv(glow, (13.46, y - 0.95, 25.2), (13.46, y + 0.95, 25.2),
                          (13.46, y + 0.95, 39.2), (13.46, y - 0.95, 39.2),
                          (0.32, 0.98), (0.68, 0.98), (0.68, 0.02), (0.32, 0.02))
            for z in (24.4, 40):
                m.add_box(iron, (13.6, y, z), (1.4, 6.4, 1.3), omit_back=True)
        for bz in (24.0, 52.4):
            add_aabb(iron, 8.6, 17.0, bz - 0.9, 11.6, 19.2, bz + 0.9)
        # Reserve the right half of the existing plasma sheet for the
        # ceramic name insert. The rivets and outer frame remain lit steel.
        _pack_press_glass(m, glow)
        top, bottom = 0.5 - _PRESS_HALF_HEIGHT, 0.5 + _PRESS_HALF_HEIGHT
        m.add_quad_uv(glow, (13.72, -9.8, 46.0), (13.72, 9.8, 46.0),
                      (13.72, 9.8, 53.6), (13.72, -9.8, 53.6),
                      (0.53, bottom), (0.97, bottom), (0.97, top), (0.53, top))
    m.finish_metal()
    return m


def _pack_press_glass(m: MeshBuilder, glow: str) -> None:
    """Keep the slit, sight glass and moving marks off the name insert."""
    for i, face in enumerate(m.faces):
        if m.materials[face.mat_idx] == glow:
            _remap_faces_to_atlas(m, i, i + 1, glow, 0.025, 0.475)


# The four rooms share one opaque light sheet. All pivots are relative to
# the wall, so the moving models can reuse the normal script_model fitting.
_ROOM_FRAME = "mtl_bz_kiosk_frame"
_ROOM_IRON = "mtl_bz_kiosk_iron"
_ROOM_BRASS = "mtl_bz_kiosk_brass"
_ROOM_GLASS = "mtl_bz_room_glass"
_PRESSURE_DIAL = (0.01, 0.76, 0.24, 0.99)
_WHEEL_ENAMEL = (0.26, 0.76, 0.49, 0.99)


def _room_light(m: MeshBuilder, x: float, y: float, z: float, width: float, height: float,
                uv: tuple[float, float, float, float]) -> None:
    left, right = y - width / 2, y + width / 2
    low, high = z - height / 2, z + height / 2
    u, v, r, b = uv
    m.add_quad_uv(_ROOM_GLASS, (x, left, low), (x, right, low), (x, right, high), (x, left, high),
                  (u, b), (r, b), (r, v), (u, v))


def _rim(m: MeshBuilder, material: str, x: float, depth: float, outer: float, inner: float, sides: int,
         *, painted: bool = False) -> None:
    """Rolled circular surround, open in the centre so the machinery shows through."""
    def point(index: int, radius: float, face: float) -> Vec3:
        a = math.tau * index / sides
        return face, radius * math.cos(a), radius * math.sin(a)

    def painted_uv(p: Vec3) -> tuple[float, float]:
        u, v, right, bottom = _WHEEL_ENAMEL
        return u + (right - u) * (0.5 + p[1] / (2 * outer)), v + (bottom - v) * (0.5 - p[2] / (2 * outer))

    for i in range(sides):
        a, b = (point(k, outer, x) for k in (i, i + 1))
        c, d = (point(k, inner, x) for k in (i, i + 1))
        offset = (-depth, 0, 0)
        if painted:
            m.add_quad_uv(_ROOM_GLASS, a, b, d, c, *(painted_uv(p) for p in (a, b, d, c)))
        else:
            m.add_quad(material, a, b, d, c)
        m.add_quad(material, b, a, v_add(a, offset), v_add(b, offset))
        m.add_quad(material, c, d, v_add(d, offset), v_add(c, offset))


def build_room_vent() -> tuple[MeshBuilder, MeshBuilder]:
    """Nacht. A caged exhaust fan, backlit through a perforated bronze duct."""
    case = _FieldMesh("bz_room_vent", _ROOM_FRAME)
    case.add_beveled_box(case.metal, (0.35, 0, 0), (4.4, 25.5, 25.5), bevel=0.8)
    _room_light(case, 2.61, 0, 0, 21.75, 21.75, (0.005, 0.005, 0.495, 0.495))
    _rim(case, _ROOM_IRON, 6.3, 3.82, 11.1, 9.75, 20)
    for y in (-7.5, -3.75, 0, 3.75, 7.5):
        case.add_box(case.metal, (6.48, y, 0), (0.48, 0.43, 2 * math.sqrt(10.5 ** 2 - y * y)))
    for z in (-4.25, 4.25):
        case.add_box(case.metal, (6.88, 0, z), (0.44, 19.6, 0.45))
    for y in (-10, 10):
        for z in (-10, 10):
            case.add_tapered_prism(_ROOM_BRASS, (2.48, y, z), (3.05, y, z), 0.94, 0.82, sides=6, cap_start=False)
    # A second, narrow duct below the grille. The draft pushes open its
    # striped damper to expose the warm louvers behind it.
    case.add_beveled_box(case.metal, (1.28, 0, -15.5), (5.0, 21.6, 7.2), bevel=0.37)
    _room_light(case, 3.84, 0, -15.6, 15.8, 4.25, (0.114, 0.17, 0.386, 0.25))
    for z in (-16.7, -15.5, -14.3):
        case.add_box(_ROOM_IRON, (4, 0, z), (0.54, 16.1, 0.44), omit_back=True)
    for y in (-9.32, 9.32):
        case.add_box(_ROOM_BRASS, (4.15, y, -12.7), (3.6, 1.9, 2.18), omit_back=True)
    case.finish_metal()

    fan = _FieldMesh("bz_room_fan", _ROOM_FRAME)
    # Four swept, pitched vanes. The narrow painted tips pass behind the stationary grille.
    for i in range(4):
        corners = [(0.25, 1.4, -0.9), (0.50, 6.6, -3.0), (0.44, 8.5, -2.3),
                   (-0.23, 9.05, 0.7), (-0.58, 7.7, 2.5), (-0.24, 1.4, 0.8)]
        ring = [rot_x(p, i * 90) for p in corners]
        center = fan.add_vert(rot_x((0.0, 5.6, -0.25), i * 90))
        for a, b in zip(ring, ring[1:] + ring[:1]):
            fan.add_tri(fan.metal, center, fan.add_vert(a), fan.add_vert(b))
            fan.add_quad(_ROOM_IRON, b, a, v_add(a, (-0.26, 0, 0)), v_add(b, (-0.26, 0, 0)))
        fan.add_quad_uv(_ROOM_GLASS, *[rot_x(p, i * 90) for p in
                        ((0.62, 7.3, -2.3), (0.59, 8.3, -2.1), (-0.07, 8.75, 0.65), (-0.13, 7.7, 1.2))],
                        (0.09, 0.72), (0.13, 0.72), (0.13, 0.69), (0.09, 0.69))
    fan.add_tapered_prism(fan.metal, (-1.48, 0, 0), (0.75, 0, 0), 2.45, 2.24, sides=12, cap_start=False)
    fan.add_tapered_prism(_ROOM_BRASS, (0.68, 0, 0), (1.32, 0, 0), 1.31, 1.17, sides=6, cap_start=False)
    fan.finish_metal()
    return case, fan


def build_room_vane() -> MeshBuilder:
    """Brass hinge, counterweighted steel flap and downward-pointing witness mark."""
    m = _FieldMesh("bz_room_vane", _ROOM_FRAME)
    # Installed at yaw 90. Local -Y is the outward side of the flap.
    m.add_tapered_prism(_ROOM_BRASS, (-9.24, 0, 0), (9.24, 0, 0), 0.76, 0.76,
                        sides=8, cap_start=False, cap_end=False)
    m.add_beveled_box(m.metal, (0, 0, -3.06), (16.6, 0.60, 5.8), bevel=0.14)
    m.panel("stripe", (-8.0, -0.34, -5.72), (8.0, -0.34, -5.72), (8.0, -0.34, -3.11), (-8.0, -0.34, -3.11))
    for side in (-1, 1):
        x1, x2 = sorted((0, 3.5 * side))
        z1, z2 = -2.87 + abs(x1) * 0.23, -2.87 + abs(x2) * 0.23
        m.add_quad_uv(_ROOM_GLASS, (x1, -0.35, z1), (x2, -0.35, z2),
                      (x2, -0.35, z2 + 1.12), (x1, -0.35, z1 + 1.12),
                      (0.06, 0.68), (0.20, 0.68), (0.20, 0.60), (0.06, 0.60))
        m.add_tapered_prism(_ROOM_IRON, (side * 6.7, 0, 0), (side * 7.95, 0, 0),
                            0.94, 0.94, sides=8, rim_fan=True)
    m.finish_metal()
    return m


def build_room_relay() -> tuple[MeshBuilder, MeshBuilder]:
    """Verruckt. A protected opal ward lamp on ceramic stand-offs."""
    box = _FieldMesh("bz_room_relay", _ROOM_FRAME)
    box.add_beveled_box(box.metal, (-0.15, 0, 0), (4, 27.6, 12.8), bevel=0.77)
    for side in (-1, 1):
        y = side * 10.7
        box.add_tapered_prism(_ROOM_IRON, (5.6, y - 1.55, 0), (5.6, y + 1.55, 0), 4.7, 4.7, sides=10)
        box.add_tapered_prism(_ROOM_BRASS, (5.6, y - 0.4, 0), (5.6, y + 0.4, 0), 4.97, 4.97,
                              sides=10, cap_start=False, cap_end=False)
        box.add_box(box.metal, (6, 0, side * 4.16), (9.7, 22.4, 0.82))
        box.add_box(box.metal, (10.85, 0, side * 1.9), (0.45, 21, 0.39))
    for y in (-8, -4, 0, 4, 8):
        box.add_box(box.metal, (10.52, y, 0), (0.52, 0.44, 8.9))
    # Carry the contacts out over the guard. From the cabinet below the
    # lamp the player should still see the pilot windows under the grille.
    box.add_beveled_box(box.metal, (3.55, 0, 9.05), (10.7, 21.6, 6.2), bevel=0.46)
    for side in (-1, 1):
        y = 9.38 * side
        box.add_tapered_prism(_ROOM_IRON, (8.72, y, 8.7), (11.55, y, 8.7),
                              2.26, 1.82, sides=10, cap_start=False, rim_fan=True)
        box.add_tapered_prism(_ROOM_BRASS, (11.4, y, 8.7), (13.8, y, 8.7),
                              1.28, 0.92, sides=8, cap_start=False, rim_fan=True)
        _room_light(box, 11.59, y, 8.7, 2.46, 2.46, (0.06, 0.56, 0.19, 0.67))
        guide = 6.70 * side
        box.add_tapered_prism(_ROOM_BRASS, (10.22, guide, 6.35), (10.22, guide, 11.92),
                              0.35, 0.35, sides=6, rim_fan=True)
        for z in (6.67, 11.66):
            box.add_box(box.metal, (9.54, guide, z), (2, 1.36, 0.74), omit_back=True)
    for y in (-3.7, 0, 3.7):
        box.add_beveled_box(_ROOM_IRON, (9.13, y, 9.16), (0.89, 3.38, 4.96), bevel=0.20)
        _room_light(box, 9.62, y, 10.28, 2.64, 1.62, (0.29, 0.55, 0.42, 0.70))
        _room_light(box, 9.62, y, 8.10, 2.64, 1.62, (0.70, 0.20, 0.80, 0.30))
    box.finish_metal()

    # The long axis is local X (installed at 90 degrees). One blackened
    # half, one opal half. A partial turn exposes the edge of the lamp.
    tube = MeshBuilder("bz_room_tube", BONES_RIGID, model_type="rigid")
    for i in range(12):
        p, q = [rot_x((0, -3.42, 0), (k - 3) * 30) for k in (i, i + 1)]
        a, b = (-9.3, p[1], p[2]), (9.3, p[1], p[2])
        c, d = (9.3, q[1], q[2]), (-9.3, q[1], q[2])
        if i < 6:
            top, bottom = 0.02 + 0.46 * i / 6, 0.02 + 0.46 * (i + 1) / 6
            tube.add_quad_uv(_ROOM_GLASS, a, d, c, b, (0.51, top), (0.51, bottom), (0.99, bottom), (0.99, top))
        else:
            tube.add_quad(_ROOM_IRON, a, d, c, b)
    return box, tube


def build_room_contact() -> MeshBuilder:
    """A spring contact, sliding over two rows of pilot windows."""
    m = _FieldMesh("bz_room_contact", _ROOM_FRAME)
    # The thin leaf slides just clear of the glass. A deep lip would
    # expose both rows of lights to anyone under the lamp.
    m.add_beveled_box(m.metal, (-0.46, 0, 0), (0.20, 12.0, 2.04), bevel=0.04)
    m.add_tapered_prism(_ROOM_BRASS, (-0.27, -6.98, 0), (-0.27, 6.98, 0),
                        0.16, 0.16, sides=6, cap_start=False, cap_end=False)
    # The cheeks slide along the two upright guides on the lamp housing.
    for side in (-1, 1):
        m.add_box(_ROOM_IRON, (0, side * 6.7, 0), (1.95, 1.62, 1.5))
        m.add_tapered_prism(_ROOM_BRASS, (0.90, side * 6.7, 0), (1.38, side * 6.7, 0),
                            0.64, 0.55, sides=6, cap_start=False, rim_fan=True)
    m.finish_metal()
    return m


def build_room_collector() -> tuple[MeshBuilder, MeshBuilder]:
    """Shi No Numa. A patched header leaks into a blue graduated catch glass."""
    tank = _FieldMesh("bz_room_collector", _ROOM_FRAME)
    # The thatch slopes toward the top of the unit. Stand the face proud
    # of the straw and tie the header to the sump with two outside stays.
    tank.add_beveled_box(tank.metal, (0.65, 0, 0), (7.3, 21.2, 42), bevel=0.7)
    for y in (-9.0, 9.0):
        tank.add_tapered_prism(_ROOM_BRASS, (4.9, y, -11.6), (4.9, y, 13.0), 0.64, 0.64,
                               sides=6, cap_start=False, cap_end=False)
        for z in (-9.8, 10.9):
            tank.add_tapered_prism(tank.metal, (4.9, y, z - 0.96), (4.9, y, z + 0.96),
                                   1.25, 1.27, sides=6)
    # Cast header, return pipe and the two collars on the downspout.
    tank.add_box(_ROOM_IRON, (5.1, 0, 15.9), (7.0, 20.5, 8.0))
    tank.conduit(_ROOM_BRASS, 6, [(-5.4, 13.5), (-5.4, 8), (-6.9, 5), (-6.9, -7), (-5.4, -11.3)], 0.86)
    for z in (10.5, 12.4):
        tank.add_tapered_prism(tank.metal, (6, 3, z - 1.1), (6, 3, z + 1), 2.6, 2.24, sides=8, cap_end=False)
    tank.add_tapered_prism(_ROOM_BRASS, (6, 3, 8.5), (6, 3, 10.3), 2.13, 1.93, sides=8, cap_end=False)
    tank.add_tapered_prism(tank.metal, (6, 3, -11), (6, 3, -7.9), 2.5, 5.2, sides=12, cap_start=False)
    # A rolled brass lip catches the light against the dark backing. The
    # outlet above it has the same bright witness line.
    tank.add_tapered_prism(_ROOM_BRASS, (6, 3, -8.35), (6, 3, -7.3), 5.3, 5.55, sides=12, cap_start=False)
    tank.add_tapered_prism(_ROOM_IRON, (6, 3, -7.32), (6, 3, -7.24), 4.8, 4.8, sides=12, cap_start=False)
    tank.add_tapered_prism(_ROOM_BRASS, (6, 3, 11.52), (6, 3, 12.25), 2.84, 2.84, sides=8)
    tank.add_box(tank.metal, (5.0, 0, -15.4), (6.5, 19.8, 9.7))
    _room_light(tank, 8.3, 0, -15.5, 15.9, 5.2, (0.515, 0.54, 0.985, 0.82))
    tank.panel("stripe", (8.66, -9, 13.4), (8.66, 9, 13.4), (8.66, 9, 17.2), (8.66, -9, 17.2))
    for y in (-8.2, 8.2):
        tank.add_tapered_prism(_ROOM_BRASS, (8.5, y, 18.53), (9.12, y, 18.53),
                               0.83, 0.74, sides=6, cap_start=False)
    tank.finish_metal()

    drop = MeshBuilder("bz_room_drops", BONES_RIGID, model_type="rigid")
    for y, z, r in ((0, 0, 0.75), (-0.26, 2.6, 0.43), (0.31, 4.3, 0.27)):
        start = len(drop.faces)
        drop.add_tapered_prism(_ROOM_GLASS, (0, y, z - r), (0, y, z), r * 0.41, r, sides=6, cap_end=False)
        drop.add_tapered_prism(_ROOM_GLASS, (0, y, z), (0, y, z + r * 2), r, 0.07, sides=6, cap_start=False)
        _remap_faces_to_atlas(drop, start, len(drop.faces), _ROOM_GLASS, 0.52, 0.97, (0.88, 0.97))
    return tank, drop


def build_room_crown() -> MeshBuilder:
    """Six little jets and their beads, all returning below the funnel rim."""
    m = MeshBuilder("bz_room_crown", BONES_RIGID, model_type="rigid")
    for i, height in enumerate((2.52, 1.94, 1.48, 2.25, 1.61, 1.87)):
        a = i * 60 + 17
        start = len(m.faces)
        base, tip = rot_z((0.7, 0, -0.63), a), rot_z((2.1, 0, height * 0.57), a)
        m.add_tapered_prism(_ROOM_GLASS, base, tip, 0.35, 0.09, sides=4, cap_start=False, cap_end=False)
        center = rot_z((2.7, 0, height), a)
        m.add_tapered_prism(_ROOM_GLASS, v_add(center, (0, 0, -0.31)), center, 0.045, 0.26,
                            sides=3, cap_start=False, cap_end=False)
        m.add_tapered_prism(_ROOM_GLASS, center, v_add(center, (0, 0, 0.37)), 0.26, 0.045,
                            sides=3, cap_start=False, cap_end=False)
        _remap_faces_to_atlas(m, start, len(m.faces), _ROOM_GLASS, 0.53, 0.97, (0.88, 0.97))
    return m


def build_room_valve() -> tuple[MeshBuilder, MeshBuilder]:
    """Der Riese. A flanged return line with an offset gauge and relief outlet."""
    pipe = _FieldMesh("bz_room_valve", _ROOM_FRAME)
    pipe.add_box(pipe.metal, (0, 0, 0), (5, 15, 42), omit_back=True)
    # Both ends disappear inside the wall flanges.
    pipe.add_tapered_prism(_ROOM_IRON, (5.4, 0, -28), (5.4, 0, 26), 4.4, 4.4, sides=12,
                           cap_start=False, cap_end=False)
    for z in (-21, -14, 14, 21):
        pipe.add_tapered_prism(pipe.metal, (5.4, 0, z - 1.1), (5.4, 0, z + 1.1), 5.55, 5.55, sides=8, rim_fan=True)
    for z in (-27, 25):
        pipe.add_box(pipe.metal, (4, 0, z), (13, 14, 4.2), omit_back=True)
    pipe.conduit(_ROOM_BRASS, 5.0, [(0, 8.5), (-8, 8.5), (-12, 12.5), (-12, 16.0)], 1.3)
    pipe.add_tapered_prism(pipe.metal, (2.6, -12, 17.4), (8, -12, 17.4), 4.86, 4.86, sides=12, cap_end=False, rim_fan=True)
    pipe.gauge(8.1, -12, 17.4, 4.5, _ROOM_BRASS, dial=(_ROOM_GLASS, _PRESSURE_DIAL))
    pipe.conduit(pipe.metal, 6.5, [(0, 4.5), (8.2, 4.5), (13, 9.3), (13, 14.8)], 2.1)
    pipe.add_tapered_prism(_ROOM_IRON, (6.5, 13, 10.7), (6.5, 13, 16), 2.82, 2.89, sides=8, rim_fan=True)
    pipe.add_tapered_prism(_ROOM_BRASS, (8, 0, 0), (13, 0, 0), 3.8, 2.4, sides=8, cap_start=False)
    pipe.finish_metal()

    wheel = _FieldMesh("bz_room_wheel", _ROOM_FRAME)
    _rim(wheel, _ROOM_IRON, 1.3, 2.55, 11, 8.75, 20, painted=True)
    for i in range(5):
        a = 72 * i + 18
        wheel.add_box(wheel.metal, rot_x((0, 5.5, 0), a), (1.72, 8.25, 1.74), rot_xyz=(a, 0, 0))
        # A long bone-white index and four small copper registration marks.
        u, width = (0.09, 1.68) if i == 1 else (0.33, 0.53)
        wheel.add_quad_uv(_ROOM_GLASS, *[rot_x(p, a) for p in
                          ((1.36, 9, -width), (1.36, 10.6, -width), (1.36, 10.6, width), (1.36, 9, width))],
                          (u, 0.71), (u + 0.04, 0.71), (u + 0.04, 0.66), (u, 0.66))
    wheel.add_tapered_prism(_ROOM_BRASS, (-1.32, 0, 0), (1.75, 0, 0), 2.85, 2.4, sides=8, rim_fan=True)
    wheel.add_tapered_prism(wheel.metal, (1.6, 0, 0), (2.35, 0, 0), 1.65, 1.58, sides=6, cap_start=False)
    wheel.finish_metal()
    return pipe, wheel


def build_room_band() -> MeshBuilder:
    """Pale pressure follower constrained by the two lower flanges."""
    m = MeshBuilder("bz_room_band", BONES_RIGID, model_type="rigid")
    # Only the visible arc of the collar is exposed outside the backplate.
    for i in range(-4, 4):
        a, b = math.radians(i * 30), math.radians((i + 1) * 30)
        p = (4.83 * math.cos(a), 4.83 * math.sin(a))
        q = (4.83 * math.cos(b), 4.83 * math.sin(b))
        for z0, z1, lo, hi in ((-0.76, 0.32, 0.07, 0.21), (0.32, 0.76, 0.31, 0.45)):
            m.add_quad_uv(_ROOM_GLASS, (*p, z0), (*q, z0), (*q, z1), (*p, z1),
                          (lo, 0.69), (hi, 0.69), (hi, 0.57), (lo, 0.57))
    return m


def build_room_relief() -> MeshBuilder:
    """A red cap exposes four pale slots as the relief spring lifts it."""
    cap = _FieldMesh("bz_room_relief", _ROOM_FRAME)
    # The bottom stays inside the outlet even at full lift. Alternate the
    # broad ivory facets with dark metal so the opening reads against brick.
    cap.add_tapered_prism(_ROOM_IRON, (0, 0, -5.1), (0, 0, 0.2), 1.97, 1.97, sides=8,
                          angle_offset_deg=-22.5, cap_start=False, cap_end=False, uv_v_repeat=1)
    for first in range(0, len(cap.faces), 4):
        _remap_faces_to_atlas(cap, first, first + 2, _ROOM_GLASS, 0.05, 0.21, (0.54, 0.72))
    rim = len(cap.faces)
    cap.add_tapered_prism(_ROOM_GLASS, (0, 0, 0.05), (0, 0, 1.63), 3.72, 3.34, sides=8,
                          angle_offset_deg=-22.5, uv_v_repeat=1)
    _remap_faces_to_atlas(cap, rim, len(cap.faces), _ROOM_GLASS, 0.28, 0.47, (0.53, 0.72))
    cap.add_tapered_prism(_ROOM_BRASS, (0, 0, 1.5), (0, 0, 2.8), 1.77, 1.54, sides=6, cap_start=False)
    return cap


_VEND_GLASS = "mtl_bz_vend_glass"


def _vend_bottle(m: MeshBuilder, z: float) -> None:
    """One returnable bottle. A single wrap continues from the heel to the crown."""
    profile = ((-3.15, 1.20), (-2.82, 1.47), (0.48, 1.47), (1.21, 0.74),
               (2.52, 0.59), (2.70, 0.72), (3.08, 0.72))
    previous = []
    for height, radius in profile:
        ring = []
        for i in range(9):
            angle = math.tau * (i / 8 - 0.5)
            pos = (0.31 + radius * math.cos(angle), radius * math.sin(angle), z + height)
            ring.append((pos, (0.02 + 0.70 * i / 8, 0.49 - 0.15 * height)))
        if previous:
            for i in range(8):
                quad = (previous[i], previous[i + 1], ring[i + 1], ring[i])
                m.add_quad_uv(_VEND_GLASS, *(p for p, _ in quad), *(uv for _, uv in quad))
        previous = ring
    # The tray closes the heel. Reuse the fluted crown colour for its flat top.
    rim = [m.add_vert(p) for p, _ in previous[:8]]
    for i in range(1, 7):
        m.add_tri(_VEND_GLASS, rim[0], rim[i], rim[i + 1], (0.33, 0.04), (0.37, 0.07), (0.42, 0.04))


def build_vend_rack() -> tuple[MeshBuilder, MeshBuilder]:
    """A rotating bottle magazine in the unused right-hand window of the rolled machines."""
    case = _FieldMesh("bz_vend_case", _ROOM_FRAME)
    for sign in (-1, 1):
        case.add_box(case.metal, (-0.08, sign * 3.03, 0), (6.36, 0.88, 39.5), omit_back=True)
        case.add_box(_ROOM_BRASS, (3.10, sign * 2.75, 0), (0.31, 0.40, 38.8), omit_back=True)
        case.add_box(_ROOM_IRON, (0, 0, sign * 19.55), (5.20, 5.22, 0.38))
        # The two hoods mask the exchange of the first and last trays.
        case.add_beveled_box(case.metal, (2.86, 0, sign * 15.22), (0.68, 5.28, 9.1), bevel=0.15)
        lo, hi = sign * 15.22 - 3.53, sign * 15.22 + 3.53
        v = 0.52 if sign == 1 else 0.77
        case.add_quad_uv(_VEND_GLASS, (3.24, -2.24, lo), (3.24, 2.24, lo), (3.24, 2.24, hi), (3.24, -2.24, hi),
                         (0.77, v + 0.21), (0.98, v + 0.21), (0.98, v), (0.77, v))
        case.add_box(_ROOM_IRON, (3.16, 0, sign * 11.13), (0.40, 6.52, 0.68), omit_back=True)
        for y in (-2.76, 2.76):
            case.add_tapered_prism(_ROOM_BRASS, (3.33, y, sign * 11.13), (3.53, y, sign * 11.13),
                                   0.265, 0.21, sides=6, cap_start=False, uv_v_repeat=1)
    case.finish_metal()

    carrier = MeshBuilder("bz_vend_carrier", BONES_RIGID, model_type="rigid")
    for row in (-1, 0, 1, 2):
        z = 7.6 * row
        # With power off only the backs of the trays face the customer.
        carrier.add_box(_ROOM_IRON, (-1.25, 0, z), (0.17, 3.94, 7.55))
        carrier.add_quad_uv(_VEND_GLASS, (-1.37, 1.86, z - 3.64), (-1.37, -1.86, z - 3.64),
                            (-1.37, -1.86, z + 3.64), (-1.37, 1.86, z + 3.64),
                            (0.77, 0.48), (0.98, 0.48), (0.98, 0.02), (0.77, 0.02))
        carrier.add_box(_ROOM_BRASS, (0.22, 0, z - 3.34), (2.88, 3.48, 0.4), omit_back=True)
        _vend_bottle(carrier, z)
    return case, carrier


def build_station_tap() -> MeshBuilder:
    """Stopcock and crossbar, yawing on the spindle above the spout."""
    m = MeshBuilder("bz_station_tap", BONES_RIGID, model_type="rigid")
    brass = "mtl_bz_kiosk_brass"
    m.add_tapered_prism(brass, (0, 0, 0.02), (0, 0, 1.22), 0.42, 0.34, sides=8, cap_start=False, rim_fan=True)
    m.add_tapered_prism(brass, (0, -2, 1.10), (0, 2, 1.10), 0.30, 0.30, sides=6, rim_fan=True)
    return m


def build_station_stream() -> MeshBuilder:
    """The tap opens into the grate. The entire stream retracts inside the closed pipe."""
    m = MeshBuilder("bz_station_stream", BONES_RIGID, model_type="rigid")
    glass = "mtl_bz_kiosk_perks_glow"
    m.add_tapered_prism(glass, (0, 0, -4.47), (0, 0, 0.07), 0.15, 0.26, sides=6,
                        cap_end=False, uv_v_repeat=1, rim_fan=True)
    _remap_faces_to_atlas(m, 0, len(m.faces), glass, 0.856, 0.886, (0.12, 0.69))
    return m


def build_station_reader() -> MeshBuilder:
    """A brass tracing ring with four glass pointers on the moving straightedge."""
    m = MeshBuilder("bz_station_reader", BONES_RIGID, model_type="rigid")
    brass = "mtl_bz_kiosk_brass"

    def rim(a, radius, z):
        return rot_y((math.cos(a) * radius, math.sin(a) * radius, z), 20)

    for i in range(12):
        a, b = math.tau * i / 12, math.tau * (i + 1) / 12
        m.add_quad(brass, rim(a, 1.16, 0.14), rim(b, 1.16, 0.14), rim(b, 1.10, 0.48), rim(a, 1.10, 0.48))
        m.add_quad(brass, rim(a, 1.10, 0.48), rim(b, 1.10, 0.48), rim(b, 0.78, 0.48), rim(a, 0.78, 0.48))
        m.add_quad(brass, rim(a, 0.78, 0.48), rim(b, 0.78, 0.48), rim(b, 0.76, 0.17), rim(a, 0.76, 0.17))
        if i % 3 == 0:
            m.add_tri("mtl_bz_kiosk_class_glow", m.add_vert(rim(a - 0.19, 1.06, 0.50)),
                      m.add_vert(rim(a + 0.19, 1.06, 0.50)), m.add_vert(rim(a, 0.38, 0.50)),
                      _chart_uv(0.237, 0.315), _chart_uv(0.263, 0.315), _chart_uv(0.25, 0.303))
    return m


def _drawer(m: _FieldMesh, x: float, y: float, z: float, tab: int, *, moving: bool = False) -> None:
    """Four folds around a stamped face, an enamel number and a brass pull."""
    brass = "mtl_bz_kiosk_brass"
    iron = "mtl_bz_kiosk_iron"
    m.folded_panel("drawer", (x, y, z), (1, 13.6, 5.2), iron, closed=moving)
    m.panel(f"tag{tab}", (x + 0.55, y + 4.51, z - 1.59), (x + 0.55, y + 6.53, z - 1.59),
            (x + 0.55, y + 6.53, z + 1.59), (x + 0.55, y + 4.51, z + 1.59))
    m.add_tapered_prism(brass, (x + 1, y - 3.4, z), (x + 1, y + 3.4, z), 0.38, 0.38,
                        sides=5, cap_start=False, cap_end=False)
    for sign in (-1, 1):
        start, edge = y + sign * 3.4, y + sign * 4.2
        m.add_quad(brass, (x + 1.05, start, z - 0.38), (x + 0.50, edge, z - 0.48),
                   (x + 0.50, edge, z + 0.48), (x + 1.05, start, z + 0.38), double_sided=True)


def build_station_till() -> MeshBuilder:
    """Drawer five carries a sliding steel tray with a row of illuminated stops."""
    m = _FieldMesh("bz_station_till", "mtl_bz_kiosk_frame")
    _drawer(m, 0, 0, 0, 4, moving=True)
    m.add_box(m.metal, (-2.45, 0, -2.04), (4, 12.8, 0.44), omit_back=True)
    for side in (-1, 1):
        m.add_box(m.metal, (-2.45, 6.14 * side, -0.12), (4, 0.50, 3.95), omit_back=True)
    # Lift the back of each amber key onto the retaining bar. The keys
    # clear the front lip from eye height, then disappear into the chest.
    m.add_box(m.metal, (-3.72, 0, 0), (0.44, 12.0, 4.84), omit_back=True)
    for y in (-4.3, 0, 4.3):
        m.add_quad_uv("mtl_bz_kiosk_arsenal_glow", (-0.48, y - 1.08, 2.10), (-0.48, y + 1.08, 2.10),
                      (-3.70, y + 1.08, 2.44), (-3.70, y - 1.08, 2.44),
                      (0.49, 0.52), (0.51, 0.52), (0.51, 0.48), (0.49, 0.48))
    m.finish_metal()
    return m


def build_station_flywheel() -> MeshBuilder:
    """A dished rotor over the lower louvres. Keep the rim and spindle proud of the slots."""
    m = _FieldMesh("bz_station_flywheel", "mtl_bz_kiosk_frame")
    m.add_tapered_prism(m.metal, (-1.09, 0, 0), (0, 0, 0), 5.07, 4.65, sides=16,
                        cap_start=False, cap_end=False)
    for i in range(16):
        a, b = i * math.tau / 16, (i + 1) * math.tau / 16
        m.add_tri("mtl_bz_kiosk_pap_glow", m.add_vert((-0.1, 0, 0)),
                  m.add_vert((0, 4.65 * math.cos(a), 4.65 * math.sin(a))),
                  m.add_vert((0, 4.65 * math.cos(b), 4.65 * math.sin(b))),
                  (0.75, 0.825), (0.75 + 0.14 * math.cos(a), 0.825 - 0.14 * math.sin(a)),
                  (0.75 + 0.14 * math.cos(b), 0.825 - 0.14 * math.sin(b)))
    m.add_tapered_prism("mtl_bz_kiosk_iron", (-0.12, 0, 0), (0.6, 0, 0), 1.57, 1.28,
                        sides=8, cap_start=False, rim_fan=True)
    m.finish_metal()
    return m


def build_station_sleeves() -> MeshBuilder:
    """The counterstroke reveals the two emerald return windows."""
    m = _FieldMesh("bz_station_sleeves", "mtl_bz_kiosk_frame")
    for y in (-10.2, 10.2):
        m.add_box(m.metal, (0, y, 0), (0.72, 2.58, 12.3), omit_back=True)
        # Pressed diagonal safety paint and polished brass edges.
        m.panel("stripe", (0.38, y + 1.14, -5.8), (0.38, y + 1.14, 5.8),
                (0.38, y - 1.14, 5.8), (0.38, y - 1.14, -5.8))
        for z in (-5.45, 5.45):
            m.add_quad("mtl_bz_kiosk_brass", (0.415, y - 1.26, z - 0.48), (0.415, y + 1.26, z - 0.48),
                       (0.415, y + 1.26, z + 0.48), (0.415, y - 1.26, z + 0.48))
    m.finish_metal()
    return m


def build_station_seal() -> MeshBuilder:
    """Two-sided enamel crest. The reverse is a raised cobalt compass rose."""
    m = _FieldMesh("bz_station_seal", "mtl_bz_kiosk_frame")
    # The yoke pivots are centred at z=52.7. Keep the entire swept radius
    # inside the fork, including the raised point on the back of the plate.
    outline = [(-5.4, 5.1), (5.4, 5.1), (5.4, -0.6), (3.2, -3.25), (0, -5.15),
               (-3.2, -3.25), (-5.4, -0.6)]
    m.add_extruded_yz_profile(m.metal, -1.05, 0.8, outline)
    m.add_extruded_yz_profile("mtl_bz_kiosk_935", 0.72, 1.22,
                              [(y * 0.84, z * 0.84) for y, z in outline], front_uv_fit=True)
    # Four long cardinal points, four short intercardinal points. Each pair
    # of triangular facets reflects the same chart pin at a different intensity.
    centre = m.add_vert((-1.58, 0, -0.3))
    for i in range(16):
        vertices = []
        for k in (i, i + 1):
            a = -k * math.tau / 16
            radius = (4.1, 1.35, 2.85, 1.35)[k % 4]
            vertices.append(m.add_vert((-1.12, radius * math.cos(a), -0.3 + radius * math.sin(a))))
        u = 0.25 if i % 2 else 0.46
        m.add_tri("mtl_bz_kiosk_class_glow", centre, *vertices,
                  _chart_uv(u, 0.31), _chart_uv(u - 0.012, 0.32), _chart_uv(u + 0.012, 0.32))
    m.finish_metal()
    # RotateRoll acts on local X. The installed axle runs along the cabinet's Y.
    def on_axle(point: Vec3) -> Vec3:
        x, y, z = point
        return y, -x, z
    m.verts = [(on_axle(pos), bone) for pos, bone in m.verts]
    m._vert_map.clear()
    m.faces = [replace(f, n0=on_axle(f.n0), n1=on_axle(f.n1), n2=on_axle(f.n2)) for f in m.faces]
    return m


def build_station_screen() -> MeshBuilder:
    """A slatted work guard rises through the slot behind the bench."""
    m = _FieldMesh("bz_station_screen", "mtl_bz_kiosk_frame")
    glow = "mtl_bz_kiosk_arsenal_glow"
    for i in range(5):
        z = -2.1 - i * 4.18
        m.folded_panel(f"shutter{i}", (0, 0, z), (0.6, 45.6, 3.6), m.metal)
    m.panel("stripe", (0.33, -22.5, -3.6), (0.33, 22.5, -3.6),
            (0.33, 22.5, -0.45), (0.33, -22.5, -0.45))
    # Twin amber chevrons echo the field radios. Stay between pegboard holes.
    for z in (-9.2, -14.7):
        for side in (-1, 1):
            a, b = sorted((0, side * 8.8))
            za, zb = z - abs(a) * 0.42, z - abs(b) * 0.42
            m.add_quad_uv(glow, (0.4, a, za), (0.4, b, zb), (0.4, b, zb + 2.2), (0.4, a, za + 2.2),
                          (0.49, 0.52), (0.51, 0.52), (0.51, 0.48), (0.49, 0.48))
    m.finish_metal()
    return m


def build_station_jaw() -> MeshBuilder:
    """One half of the intake guard. Install the second at 180 degrees."""
    m = _FieldMesh("bz_station_jaw", "mtl_bz_kiosk_frame")
    m.add_box(m.metal, (0, 0, 0), (0.48, 6.48, 18.1))
    m.panel("stripe", (0.26, 3.15, -8.8), (0.26, 3.15, 8.8),
            (0.26, -3.15, 8.8), (0.26, -3.15, -8.8))
    # One half of the locking ring on each moving plate. At full travel
    # the centreline is 3.4 units inboard of this pivot. Leave a 0.4 seam.
    # Turn the insert sideways on the plasma sheet, above the 935 plate.
    m.add_quad_uv("mtl_bz_kiosk_pap_glow", (0.31, -0.70, -4.2), (0.31, 3.20, -4.2),
                  (0.31, 3.20, 4.2), (0.31, -0.70, 4.2),
                  (0.54, 0.265), (0.54, 0.07), (0.96, 0.07), (0.96, 0.265))
    m.finish_metal()
    return m


def build_station_sill() -> MeshBuilder:
    """One face shows above the kick plate. The other three sit inside the plinth."""
    metal = "mtl_bz_kiosk_frame"
    m = MeshBuilder("bz_station_sill", BONES_RIGID, model_type="rigid")
    for tile in range(4):
        a = -tile * math.pi / 2
        x, y = 6 * math.cos(a), 6 * math.sin(a)
        left, right = 0.506 + 0.125 * tile, 0.619 + 0.125 * tile
        m.add_quad_uv(metal, (x + y, y - x, -1.4), (x - y, y + x, -1.4),
                      (x - y, y + x, 1.4), (x + y, y - x, 1.4),
                      (left, 0.99), (right, 0.99), (right, 0.85), (left, 0.85))
    return m


def build_station_motes() -> MeshBuilder:
    """Four dust flakes in the spill of the sight glasses. Two instances drift independently."""
    m = MeshBuilder("bz_station_motes", BONES_RIGID, model_type="rigid")
    # Tiny tetrahedra stay visible edge-on. Sample different tones of the
    # existing glass so each flake picks up a glint as the cluster rolls.
    for x, y, z, r in ((0, -3.8, 2.7, 0.110), (1, -0.6, -4.4, 0.080),
                       (-1, 2.4, 5.6, 0.093), (0.5, 4.5, -1.3, 0.125)):
        verts = [m.add_vert((x + a * r, y + b * r, z + c * r), 0)
                 for a, b, c in ((1, 1, 1), (1, -1, -1), (-1, 1, -1), (-1, -1, 1))]
        for a, b, c, u in ((0, 1, 2, 0.784), (0, 3, 1, 0.816),
                           (0, 2, 3, 0.799), (1, 3, 2, 0.862)):
            m.add_tri("mtl_bz_kiosk_perks_glow", verts[a], verts[b], verts[c],
                      (u, 0.51), (u + 0.004, 0.51), (u, 0.53))
    return m


def build_station_pilot(kind: str) -> MeshBuilder:
    """Horizontal drum lamp. Two facets of glass roll into view above a steel back."""
    m = _FieldMesh(f"bz_station_{kind}_pilot", "mtl_bz_kiosk_frame")
    m.add_tapered_prism(m.metal, (-3.8, 0, 0), (3.8, 0, 0), 0.90, 0.90,
                        sides=8, uv_v_repeat=1.0)
    left, top, right, bottom = _PILOT_GLASS[kind]
    glass = m.mat(f"mtl_bz_kiosk_{kind}_glow")
    # +Y across the cabinet, so local -Y is the front. At zero roll the
    # illuminated quadrant faces up. A positive roll uncovers it gradually.
    for index in range(2, 6):
        face = m.faces[index]
        uv = [(left + (right - left) * v, top + (bottom - top) * (8 * u - 1) / 2)
              for u, v in (face.uv0, face.uv1, face.uv2)]
        m.faces[index] = replace(face, mat_idx=glass, uv0=uv[0], uv1=uv[1], uv2=uv[2])
    m.finish_metal()
    return m


def build_station_needle() -> MeshBuilder:
    """Counterweighted hand, with its spindle at local zero and its tip at twelve."""
    m = _FieldMesh("bz_station_needle", "mtl_bz_kiosk_frame")
    m.add_extruded_yz_profile(m.metal, 0.08, 0.26,
                              [(0, -1.02), (0.34, -0.12), (0, 2.87), (-0.34, -0.12)])
    m.finish_metal()
    return m


def build_station_doser() -> MeshBuilder:
    """Three synchronized brass slides ride the rails flanking the ampoules."""
    m = MeshBuilder("bz_station_doser", BONES_RIGID, model_type="rigid")
    for y in (-5.6, 0, 5.6):
        m.add_box("mtl_bz_kiosk_brass", (0, y, 0), (0.56, 2.72, 1.28))
    return m


def build_station_plotter() -> MeshBuilder:
    """Straightedge with a steel carriage on each raised end of the map glass."""
    m = _FieldMesh("bz_station_plotter", "mtl_bz_kiosk_frame")
    m.add_box("mtl_bz_kiosk_brass", (0, 0, 0), (15.6, 0.56, 0.42), rot_xyz=(0, 20, 0))
    for x in (-7.8, 7.8):
        m.add_box(m.metal, rot_y((x, 0, 0), 20), (1.16, 1.62, 0.82), rot_xyz=(0, 20, 0))
    m.finish_metal()
    return m


def build_station_crank() -> MeshBuilder:
    """Vise tommy bar about its screw axis, with amber enamel stops."""
    m = MeshBuilder("bz_station_crank", BONES_RIGID, model_type="rigid")
    brass = "mtl_bz_kiosk_brass"
    m.add_tapered_prism(brass, (0, -4.55, 0), (0, 4.55, 0), 0.36, 0.36,
                        sides=6, cap_start=False, cap_end=False)
    # Eight-tooth index wheel rides the same spindle as the crank.
    m.add_tapered_prism(brass, (-1.48, 0, 0), (-0.68, 0, 0), 2.6, 2.36, sides=8, cap_start=False)
    for i in range(4):
        m.add_box(brass, (-1.04, 0, 0), (0.64, 6.1, 0.92), rot_xyz=(45 * i, 0, 0), omit_back=True)
    first_stop = len(m.faces)
    for side in (-1, 1):
        m.add_tapered_prism("mtl_bz_kiosk_arsenal_glow", (0, side * 4.44, 0), (0, side * 5.4, 0),
                            0.7, 1.04, sides=4, cap_start=False, angle_offset_deg=45,
                            scale_y=0.5, uv_v_repeat=1)
    # Sample between the pegboard holes. The flattened heads clear the
    # cabinet's 17u front limit even when the handle is vertical.
    for i in range(first_stop, len(m.faces)):
        face = m.faces[i]
        uv = [(0.49 + u * 0.02, 0.48 + v * 0.04) for u, v in (face.uv0, face.uv1, face.uv2)]
        m.faces[i] = replace(face, uv0=uv[0], uv1=uv[1], uv2=uv[2])
    return m


def build_station_float() -> MeshBuilder:
    """Dark sight-glass band between the upper two fixed ferrules."""
    m = MeshBuilder("bz_station_float", BONES_RIGID, model_type="rigid")
    m.add_tapered_prism("mtl_bz_kiosk_iron", (0, 0, -0.78), (0, 0, 0.78),
                        1.52, 1.52, sides=8, cap_start=False, cap_end=False)
    return m


def build_press_roller() -> MeshBuilder:
    """Four traction rings on a common local X axis. Both drums share this mesh."""
    frame = "mtl_bz_kiosk_frame"
    m = _FieldMesh("bz_station_pap_roller", frame)
    for index, x in enumerate((-7.2, -2.4, 2.4, 7.2)):
        start = len(m.faces)
        m.add_tapered_prism(frame, (x - 0.88, 0, 0), (x + 0.88, 0, 0), 3.38, 3.38, sides=12, uv_v_repeat=1, rim_fan=True)
        # A pair of violet enamel marks runs in a shallow chevron across
        # the four rings. Fit each to a facet instead of overlaying a decal.
        for facet in ((0, 6) if index in (1, 2) else (5, 11)):
            i = start + 2 * facet
            for j in (i, i + 1):
                face = m.faces[j]
                uvs = [(0.30 + (u * 12 - facet) * 0.40, 0.41 + 0.18 * v)
                       for u, v in (face.uv0, face.uv1, face.uv2)]
                m.faces[j] = replace(face, mat_idx=m.mat("mtl_bz_kiosk_pap_glow"),
                                     uv0=uvs[0], uv1=uvs[1], uv2=uvs[2])
    _pack_press_glass(m, "mtl_bz_kiosk_pap_glow")
    m.finish_metal()
    return m


# ---------------------------------------------------------------------------
# 8. WAVE 2: ARSENAL UPGRADES (Sheet 09 — 7 XMODELs)
# ---------------------------------------------------------------------------


def build_pap_cluster_grenade(name: str, is_world: bool = False) -> MeshBuilder:
    """1945 smooth-cylinder M24 Geballte Ladung (14.5u L x 5.6u dia; 0 US pineapple grooves; VM <=1,650v, WM <=950v)."""
    bones = world_weapon_bones((4.0, 0.0, 2.0)) if is_world else BONES_COLT45
    m = MeshBuilder(name, bones, model_type="animated")
    b_gun = 0
    steel = "mtl_bz_pap_cluster_steel"
    wood = "mtl_bz_pap_cluster_wood"
    brass = "mtl_bz_xbow_brass"
    glow = "mtl_bz_pap_cluster_glow"

    s = 1.0 if not is_world else 1.15
    sides = 8 if is_world else 12

    # Turned oiled walnut M24 stick handle + screwed bottom steel fuse cap (14.5u overall length!)
    m.add_tapered_prism(steel, (0.0, 0.0, -5.8 * s), (0.0, 0.0, -4.9 * s), 0.56 * s, 0.58 * s, sides=sides, bone_idx=b_gun)
    m.add_tapered_prism(wood, (0.0, 0.0, -4.9 * s), (0.0, 0.0, 3.6 * s), 0.54 * s, 0.48 * s, sides=sides, bone_idx=b_gun)
    m.add_tapered_prism(brass, (0.0, 0.0, 3.2 * s), (0.0, 0.0, 4.0 * s), 0.62 * s, 0.68 * s, sides=sides, bone_idx=b_gun)

    # Central smooth cylindrical M24 head + #ffc448 PaP arming band
    m.add_tapered_prism(steel, (0.0, 0.0, 3.8 * s), (0.0, 0.0, 8.7 * s), 1.28 * s, 1.28 * s, sides=sides, bone_idx=b_gun)
    m.add_tapered_prism(glow, (0.0, 0.0, 5.9 * s), (0.0, 0.0, 6.5 * s), 1.32 * s, 1.32 * s, sides=sides, bone_idx=b_gun, cap_start=False, cap_end=False)

    # 4 strapped smooth cylindrical submunition canisters ringing the M24 head (total ~5.6u dia!) + copper wire clamps
    for k in range(4):
        ang = math.radians(k * 90.0 + 45.0)
        cy = math.cos(ang) * 1.92 * s
        cz_x = math.sin(ang) * 1.92 * s
        m.add_tapered_prism(steel, (cz_x, cy, 4.1 * s), (cz_x, cy, 8.3 * s), 0.88 * s, 0.88 * s, sides=sides, bone_idx=b_gun)
        # Rolled rims catch light above and below the painted band.
        for z in (4.14, 8.09):
            m.add_tapered_prism(steel, (cz_x, cy, z * s), (cz_x, cy, (z + 0.17) * s),
                                0.91 * s, 0.91 * s, sides=sides)
        m.add_tapered_prism(glow, (cz_x, cy, 5.95 * s), (cz_x, cy, 6.45 * s), 0.91 * s, 0.91 * s, sides=sides, bone_idx=b_gun, cap_start=False, cap_end=False)
    m.add_tapered_prism(brass, (0.0, 0.0, 5.0 * s), (0.0, 0.0, 5.45 * s), 2.80 * s, 2.80 * s, sides=8, bone_idx=b_gun, cap_start=False, cap_end=False)
    m.add_tapered_prism(brass, (0.0, 0.0, 7.15 * s), (0.0, 0.0, 7.55 * s), 2.80 * s, 2.80 * s, sides=8, bone_idx=b_gun, cap_start=False, cap_end=False)
    return m


def build_pap_cluster_submunition() -> MeshBuilder:
    """Detached 2.0u dia x 4.5u H smooth cylindrical M24 submunition (<=340 verts, 0 FX)."""
    m = MeshBuilder("bz_pap_cluster_sub", BONES_RIGID, model_type="rigid")
    steel = "mtl_bz_pap_cluster_steel"
    glow = "mtl_bz_pap_cluster_glow"
    m.add_tapered_prism(steel, (0.0, 0.0, -2.25), (0.0, 0.0, +2.25), 1.0, 1.0, sides=8, bone_idx=0)
    for z in (-2.20, 1.98):
        m.add_tapered_prism(steel, (0, 0, z), (0, 0, z + 0.18), 1.06, 1.06, sides=8)
    m.add_tapered_prism(glow, (0.0, 0.0, -0.35), (0.0, 0.0, +0.35), 1.04, 1.04, sides=8, bone_idx=0, cap_start=False, cap_end=False)
    m.add_tapered_prism(steel, (0.0, 0.0, +2.20), (0.0, 0.0, +2.55), 0.42, 0.36, sides=6, bone_idx=0)
    return m


def build_bowie_knife(name: str, is_world: bool = False) -> MeshBuilder:
    """Bowie Knife wall-buy model (ADR-0011): clipped-point heavy blade and stacked leather grip, plain
    brushed steel (the retired Sheet 09 PaP Bowie without its coil windows; WM <=520v)."""
    bones = world_weapon_bones((8.0, 0.0, 1.5)) if is_world else BONES_COLT45
    m = MeshBuilder(name, bones, model_type="animated")
    b_gun = 0
    steel = "mtl_bz_pap_melee_steel"
    leather = "mtl_bz_blade_leather"
    s = 1.40 if is_world else 1.0
    sides = 6 if is_world else 8

    m.add_tapered_prism(steel, (-0.5 * s, 0.0, -3.1 * s), (-0.2 * s, 0.0, -2.4 * s), 0.48 * s, 0.56 * s, sides=sides, bone_idx=b_gun)
    m.add_tapered_prism(leather, (-0.2 * s, 0.0, -2.4 * s), (0.3 * s, 0.0, 1.3 * s), 0.48 * s, 0.52 * s, sides=sides, bone_idx=b_gun)
    m.add_box(steel, (0.45 * s, 0.0, 1.45 * s), (2.45 * s, 0.72 * s, 0.38 * s), bone_idx=b_gun)
    # A single clipped silhouette with a raised central flat and two bevels.
    # Keep the old wall mount, tip position and overall length.
    sections = []
    for z, left, right, depth in ((1.50, 0.05, 1.54, 0.15), (2.15, 0.20, 1.94, 0.17),
                                   (7.8, 1.82, 3.61, 0.16), (9.3, 2.36, 3.68, 0.13),
                                   (10.6, 3.18, 3.82, 0.09)):
        span = right - left
        sections.append([(x * s, y * s, z * s) for x, y in (
            (left, 0), (left + span * 0.32, -depth), (right - span * 0.12, -depth),
            (right, 0), (right - span * 0.12, depth), (left + span * 0.32, depth))])
    tip = m.add_vert(v_scale((4.15, 0, 11.8), s))
    for i in range(6):
        j = (i + 1) % 6
        for lower, upper in zip(sections, sections[1:]):
            m.add_quad(steel, lower[i], lower[j], upper[j], upper[i])
        m.add_tri(steel, m.add_vert(sections[-1][i]), m.add_vert(sections[-1][j]), tip)
    for i in range(1, 5):
        m.add_tri(steel, *(m.add_vert(sections[0][j]) for j in (0, i + 1, i)))
    return m


# ---------------------------------------------------------------------------
# 9. BONUS POINTS POWER-UP (Base Zombies ADR-0014 — banded stack of field scrip, 0 FX)
# ---------------------------------------------------------------------------

# Atlas regions of mtl_bz_scrip_paper (see the "field_scrip" texture style).
SCRIP_FACE_U = (0.0, 0.5)
SCRIP_EDGE_U = (0.5, 1.0)


def _add_scrip_bundle(m: MeshBuilder, center: Vec3, size: Vec3, yaw: float, paper: str) -> None:
    """One bundle of notes: the note face on the top and bottom, page edges on the four sides."""
    hx, hy, hz = size[0] * 0.5, size[1] * 0.5, size[2] * 0.5
    corners = [
        (-hx, -hy, -hz), (+hx, -hy, -hz), (+hx, +hy, -hz), (-hx, +hy, -hz),
        (-hx, -hy, +hz), (+hx, -hy, +hz), (+hx, +hy, +hz), (-hx, +hy, +hz),
    ]
    pts = [v_add(rot_z(c, yaw) if yaw else c, center) for c in corners]
    fu0, fu1 = SCRIP_FACE_U
    eu0, eu1 = SCRIP_EDGE_U
    # Note faces: the long side runs along U, so the medallion and its "935" read along the bundle.
    m.add_quad_uv(paper, pts[4], pts[5], pts[6], pts[7], (fu0, 1.0), (fu1, 1.0), (fu1, 0.0), (fu0, 0.0))
    m.add_quad_uv(paper, pts[0], pts[3], pts[2], pts[1], (fu0, 0.0), (fu0, 1.0), (fu1, 1.0), (fu1, 0.0))
    # Page edges: V runs bottom to top so the sheet lines stack along Z.
    for a, b, c, d in ((0, 1, 5, 4), (2, 3, 7, 6), (3, 0, 4, 7), (1, 2, 6, 5)):
        m.add_quad_uv(paper, pts[a], pts[b], pts[c], pts[d], (eu0, 1.0), (eu1, 1.0), (eu1, 0.0), (eu0, 0.0))


def build_bonus_points_powerup() -> MeshBuilder:
    """ADR-0014 Bonus Points: three slightly fanned 13u x 6.2u bundles of field scrip (~5.3u tall) bound by
    one stitched leather strap with a small brass buckle on top. Rigid tag_origin at the stack's centre,
    so the stock powerup_wobble() spin and the stock powerup_on glow (PlayFXOnTag tag_origin) work as
    for any stock Power-up. 3 material slots, opaque model phong only, brass <= 10% of the surface."""
    m = MeshBuilder(BONUS_POINTS_POWERUP_XMODEL, BONES_RIGID, model_type="rigid")
    paper = "mtl_bz_scrip_paper"
    leather = "mtl_bz_blade_leather"
    brass = "mtl_bz_kiosk_brass"

    bundle = (13.0, 6.2, 1.7)
    for cz, rz, dx, dy in ((-1.8, -6.0, -0.4, 0.3), (0.0, 4.0, 0.3, -0.2), (1.8, -1.5, 0.0, 0.0)):
        _add_scrip_bundle(m, (dx, dy, cz), bundle, rz, paper)

    # Strap: one closed band around the stack (it clears the fanned bundles' corners), 1.8u wide.
    # Offset toward the short end to leave the central 935 medallion legible.
    strap_x = -3.85
    strap_y, strap_z, strap_w, t = 3.85, 2.65, 1.8, 0.22
    m.add_box(leather, (strap_x, 0.0, strap_z + t * 0.5), (strap_w, 2.0 * strap_y + 2.0 * t, t), uv_scale=0.12)
    m.add_box(leather, (strap_x, 0.0, -strap_z - t * 0.5), (strap_w, 2.0 * strap_y + 2.0 * t, t), uv_scale=0.12)
    for side in (-1.0, 1.0):
        m.add_box(leather, (strap_x, side * (strap_y + t * 0.5), 0.0), (strap_w, t, 2.0 * strap_z), uv_scale=0.12)

    # Brass buckle frame and tongue on top of the strap.
    top = strap_z + t
    m.add_box(brass, (strap_x, -1.0, top + 0.15), (2.3, 0.28, 0.3))
    m.add_box(brass, (strap_x, 1.0, top + 0.15), (2.3, 0.28, 0.3))
    for side in (-1.0, 1.0):
        m.add_box(brass, (strap_x + side * 1.01, 0.0, top + 0.15), (0.28, 1.72, 0.3))
    m.add_box(brass, (strap_x, 0.0, top + 0.12), (0.22, 1.72, 0.24))
    return m


# ---------------------------------------------------------------------------
# Procedural 32-bit Uncompressed TGA Texture Generator (Diffuse, Normal, Spec)
# ---------------------------------------------------------------------------


def write_tga_rgba(path: Path, width: int, height: int, pixels_rgba: bytearray) -> None:
    """Write an uncompressed 32-bit top-left origin TGA (BGRA byte order)."""
    if len(pixels_rgba) != width * height * 4:
        raise ValueError(f"Expected {width * height * 4} bytes, got {len(pixels_rgba)}")
    header = struct.pack("<BBBHHBHHHHBB", 0, 0, 2, 0, 0, 0, 0, 0, width, height, 32, 0x28)
    bgra = bytearray(len(pixels_rgba))
    bgra[0::4] = pixels_rgba[2::4]
    bgra[1::4] = pixels_rgba[1::4]
    bgra[2::4] = pixels_rgba[0::4]
    bgra[3::4] = pixels_rgba[3::4]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + bgra)


def _hash2(x: int, y: int) -> float:
    n = (x * 374761393 + y * 668265263) & 0xFFFFFFFF
    n = ((n ^ (n >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((n ^ (n >> 16)) & 0xFFFF) / 65535.0


def _height_to_normal_tga(path: Path, size: int, heightmap: list[float], strength: float = 2.6) -> None:
    buf = bytearray(size * size * 4)
    for y in range(size):
        ym = (y - 1) % size
        yp = (y + 1) % size
        row_m = ym * size
        row_c = y * size
        row_p = yp * size
        for x in range(size):
            xm = (x - 1) % size
            xp = (x + 1) % size
            dx = (heightmap[row_c + xp] - heightmap[row_c + xm]) * strength
            dy = (heightmap[row_p + x] - heightmap[row_m + x]) * strength
            nx, ny, nz = v_norm((-dx, -dy, 1.0))
            off = (row_c + x) * 4
            buf[off + 0] = clamp255((nx * 0.5 + 0.5) * 255.0)
            buf[off + 1] = clamp255((ny * 0.5 + 0.5) * 255.0)
            buf[off + 2] = clamp255((nz * 0.5 + 0.5) * 255.0)
            buf[off + 3] = 255
    write_tga_rgba(path, size, size, buf)


@dataclass(frozen=True)
class MaterialSpec:
    name: str
    material_type: str  # "model phong", "model unlit", or "effect"
    surface_type: str
    style: str
    base_rgb: tuple[int, int, int]
    accent_rgb: tuple[int, int, int]
    spec_rgb: tuple[int, int, int] = (140, 140, 140)
    gloss: int = 160
    blend_func: str = "Replace*"
    z_feather: bool = False
    fogable: bool = True


MATERIAL_SPECS: tuple[MaterialSpec, ...] = (
    # 1945 Group 935 Field-Retrofitted Dieselpunk Palette (ADR-0007 / NORTHSTAR_SPEC.md v2.1)
    # Calibrated WaW specular levels (<=72 metals, 16-24 wood/leather) so Der Riese's cool sky never tints brass olive.
    # Cryo Cannon ("Kaeltewaffe": chipped Wintertarnung <=185 over Panzergrau steel + glacial cyan #10a5f6)
    MaterialSpec("mtl_bz_cryo_hull", "model phong", "metal", "cryo_brushed_whitewash", (54, 60, 66), (153, 159, 164), (50, 54, 58), 150),
    MaterialSpec("mtl_bz_cryo_dark", "model phong", "metal", "cryo_stamped_steel", (50, 55, 60), (118, 124, 129), (48, 52, 58), 176),
    MaterialSpec("mtl_bz_cryo_glow", "model unlit", "glass", "cryo_frost_slit", (16, 165, 246), (114, 220, 255)),
    # Multi-Crossbow (oiled dark walnut #583520, stamped blued steel #2a2e33, weathered brass #9b7b3c, amber #ffb020)
    MaterialSpec("mtl_bz_xbow_wood", "model phong", "wood", "xbow_oiled_walnut", (111, 72, 46), (49, 27, 17), (25, 20, 16), 93),
    MaterialSpec("mtl_bz_xbow_metal", "model phong", "metal", "xbow_workshop_steel", (42, 46, 51), (90, 99, 107), (40, 46, 52), 145),
    MaterialSpec("mtl_bz_xbow_brass", "model phong", "metal", "brushed_metal", (164, 130, 64), (108, 82, 36), (60, 48, 24), 195),
    MaterialSpec("mtl_bz_xbow_glow", "model unlit", "glass", "xbow_sodium_amber", (255, 176, 32), (190, 103, 15)),
    # Blade Boomerang (WWII brushed propeller steel, stitched leather #4a2e1e, weathered bronze, deep industrial crimson #c81840)
    MaterialSpec("mtl_bz_blade_steel", "model phong", "metal", "boomerang_brushed_steel", (175, 179, 181), (218, 220, 221), (60, 62, 64), 210),
    MaterialSpec("mtl_bz_blade_leather", "model phong", "cloth", "leather", (78, 48, 30), (44, 26, 14), (18, 14, 10), 65),
    MaterialSpec("mtl_bz_blade_brass", "model phong", "metal", "boomerang_bronze", (108, 81, 55), (177, 142, 83), (60, 48, 24), 195),
    MaterialSpec("mtl_bz_blade_glow", "model unlit", "glass", "boomerang_crimson", (232, 30, 80), (150, 10, 39)),
    # Acid Sprayer (Flammenwerfer-41: Panzergrau steel #363c42, Olivgruen tank w/ Gruenkreuz + "AETZEND", bright lime #68f030)
    MaterialSpec("mtl_bz_acid_metal", "model phong", "metal", "panel_metal", (64, 70, 78), (98, 106, 116), (46, 50, 54), 155),
    MaterialSpec("mtl_bz_acid_hazard", "model phong", "metal", "acid_tank_enamel", (66, 75, 58), (177, 179, 151), (38, 42, 34), 135),
    MaterialSpec("mtl_bz_acid_glow", "model unlit", "glass", "acid_glow", (104, 240, 48), (192, 255, 132)),
    # Acid Sprayer Gas Stream (2D FLAMETABLEFILE effect materials, 0 added FX slots — ADR-0004)
    MaterialSpec("mtl_bz_acid_stream", "effect", "<none>", "acid_stream", (32, 235, 58), (190, 255, 120), blend_func="Add", z_feather=False, fogable=False),
    MaterialSpec("mtl_bz_acid_billow", "effect", "<none>", "acid_billow", (28, 220, 52), (175, 255, 102), blend_func="Add", z_feather=True, fogable=False),
    MaterialSpec("mtl_bz_acid_drips", "effect", "<none>", "acid_drips", (46, 248, 66), (215, 255, 138), blend_func="Add", z_feather=True, fogable=False),
    MaterialSpec("mtl_bz_acid_mist", "effect", "<none>", "acid_mist", (72, 175, 62), (145, 220, 96), blend_func="Blend", z_feather=True, fogable=True),
    # Portal Grenade (blued steel #2a2e33, faceted dark-violet E115 shard #8e22da, weathered brass #9b7b3c)
    MaterialSpec("mtl_bz_portal_ring", "model phong", "metal", "portal_steel", (46, 52, 58), (82, 88, 98), (52, 56, 62), 195),
    MaterialSpec("mtl_bz_portal_core", "model unlit", "glass", "portal_glow", (142, 34, 218), (224, 152, 255)),
    MaterialSpec("mtl_bz_portal_trim", "model phong", "metal", "brushed_metal", (162, 128, 62), (108, 82, 36), (60, 48, 24), 195),
    # War Club (charred ash #563824, forged blackened iron #2a2e33, deep forge red-orange #ff4a12 solenoid coils)
    MaterialSpec("mtl_bz_club_wood", "model phong", "wood", "war_club_charred_ash", (87, 65, 47), (31, 25, 21), (17, 15, 13), 67),
    MaterialSpec("mtl_bz_club_iron", "model phong", "metal", "war_club_hammered_iron", (47, 51, 56), (117, 120, 122), (54, 56, 58), 158),
    MaterialSpec("mtl_bz_club_glow", "model unlit", "glass", "war_club_winding", (255, 74, 18), (255, 126, 50)),
    # In-World Station Kiosks (lifted value Panzergrau + Olivgruen + forged iron + SDF stamped "935" so silhouettes read in Verruckt!)
    MaterialSpec("mtl_bz_kiosk_frame", "model phong", "metal", "field_casting", (96, 104, 112), (138, 148, 158), (54, 58, 64), 175),
    MaterialSpec("mtl_bz_kiosk_enamel", "model phong", "metal", "olivgruen_enamel", (94, 108, 80), (130, 144, 110), (42, 46, 38), 145),
    MaterialSpec("mtl_bz_kiosk_iron", "model phong", "metal", "forged_iron", (64, 70, 78), (104, 114, 124), (56, 60, 66), 190),
    MaterialSpec("mtl_bz_kiosk_935", "model phong", "metal", "kiosk_plate_935", (86, 94, 102), (218, 222, 226), (48, 52, 58), 165),
    MaterialSpec("mtl_bz_kiosk_brass", "model phong", "metal", "brushed_metal", (172, 138, 68), (112, 84, 36), (60, 48, 24), 190),
    MaterialSpec("mtl_bz_kiosk_perks_glow", "model unlit", "glass", "kiosk_perks_serum", (16, 154, 78), (94, 210, 138)),
    MaterialSpec("mtl_bz_kiosk_class_glow", "model unlit", "glass", "kiosk_class_map", (26, 86, 174), (96, 162, 218)),
    MaterialSpec("mtl_bz_kiosk_arsenal_glow", "model unlit", "glass", "kiosk_arsenal_pegboard", (176, 76, 12), (214, 118, 26)),
    MaterialSpec("mtl_bz_kiosk_pap_glow", "model unlit", "glass", "kiosk_pap_slit", (142, 34, 218), (212, 118, 248)),
    MaterialSpec("mtl_bz_room_glass", "model unlit", "glass", "room_glass", (195, 142, 83), (253, 237, 199)),
    MaterialSpec("mtl_bz_vend_glass", "model unlit", "glass", "vend_glass", (28, 99, 91), (218, 204, 164)),
    # Wave 2: Arsenal Upgrades (Sheet 09 — 100% opaque WaW 1.7)
    MaterialSpec("mtl_bz_pap_cluster_steel", "model phong", "metal", "panel_metal", (54, 60, 66), (80, 88, 96), (48, 52, 56), 165),
    MaterialSpec("mtl_bz_pap_cluster_wood", "model phong", "wood", "wood_grain", (88, 53, 32), (48, 26, 12), (20, 16, 12), 78),
    MaterialSpec("mtl_bz_pap_cluster_glow", "model unlit", "glass", "amber_glow", (255, 196, 72), (255, 232, 152)),
    MaterialSpec("mtl_bz_pap_melee_steel", "model phong", "metal", "brushed_metal", (42, 46, 51), (78, 84, 92), (56, 60, 64), 195),
    # Wave 3: Custom Primary Pack-a-Punch Stage 1 & Stage 2 Finishes (Sheet 10 — 0 violet bleed, +/-8 deg hue lock)
    MaterialSpec("mtl_bz_pap1_steel", "model phong", "metal", "pap1_etched", (37, 42, 50), (155, 123, 60), (54, 56, 58), 185),
    MaterialSpec("mtl_bz_pap1_brass", "model phong", "metal", "brushed_metal", (155, 123, 60), (108, 82, 36), (64, 52, 26), 205),
    MaterialSpec("mtl_bz_pap2_steel", "model phong", "metal", "pap2_crystalline", (25, 29, 34), (138, 146, 156), (62, 66, 70), 205),
    MaterialSpec("mtl_bz_pap2_trim", "model phong", "metal", "pap2_crystalline", (138, 146, 156), (82, 90, 98), (66, 70, 72), 215),
    MaterialSpec("mtl_bz_acid_glow_pap1", "model unlit", "glass", "acid_glow", (114, 245, 61), (198, 255, 152)),
    MaterialSpec("mtl_bz_acid_glow_pap2", "model unlit", "glass", "acid_glow", (152, 255, 110), (226, 255, 196)),
    MaterialSpec("mtl_bz_cryo_glow_pap1", "model unlit", "glass", "cryo_frost_slit", (56, 196, 255), (186, 244, 255)),
    MaterialSpec("mtl_bz_cryo_glow_pap2", "model unlit", "glass", "cryo_frost_slit", (138, 226, 255), (228, 250, 255)),
    MaterialSpec("mtl_bz_xbow_glow_pap1", "model unlit", "glass", "amber_glow", (255, 196, 72), (255, 234, 160)),
    MaterialSpec("mtl_bz_xbow_glow_pap2", "model unlit", "glass", "amber_glow", (255, 220, 130), (255, 246, 206)),
    # Sheet 13 — War Club PaP: hotter red-orange solenoid coil (#ff3008)
    # Sheet 13 — PaP War Club trim atlas: oxblood stitched grip (left half) + brass shaft ring (right half)
    MaterialSpec("mtl_bz_club_pap_trim", "model phong", "cloth", "club_pap_stitched_trim", (98, 30, 26), (48, 12, 10), (36, 30, 22), 110),
    # Sheet 10 Phase 3 — Companion pack: Panzergrau steel + Workshop Amber (#ffb020) IFF markings
    MaterialSpec("mtl_bz_companion_steel", "model phong", "metal", "field_casting", (76, 84, 92), (112, 120, 130), (50, 54, 58), 165),
    # noFog: the IFF must read at ~500u even in Verrueckt's warm courtyard fog (companion_pack_gates_asylum).
    MaterialSpec("mtl_bz_companion_iff", "model unlit", "glass", "iff_atlas", (255, 176, 32), (255, 237, 57), fogable=False),
    # ADR-0014 Bonus Points: pale Olivgruen field-scrip paper with dark green intaglio ink. One atlas:
    # u < 0.5 is the note face (border, guilloche bands, "935" medallion), u >= 0.5 the stacked page edges.
    MaterialSpec("mtl_bz_scrip_paper", "model phong", "cloth", "field_scrip", (170, 172, 134), (46, 66, 44), (30, 30, 26), 70),
    # Wave 4: 19 Linked 64x64 2D HUD Icons (Sheet 11 — Shield / Square / Gold-T2 / Bronze-Circle / Steel-Diamond)
    MaterialSpec("bz_icon_class_medic", "2d", "<none>", "hud_class_medic", (42, 48, 54), (224, 52, 64), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_class_titan", "2d", "<none>", "hud_class_titan", (42, 48, 54), (176, 186, 196), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_class_assassin", "2d", "<none>", "hud_class_assassin", (42, 48, 54), (232, 30, 80), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_class_broker", "2d", "<none>", "hud_class_broker", (42, 48, 54), (222, 182, 74), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_perk_staminup", "2d", "<none>", "hud_perk_staminup", (54, 44, 24), (255, 192, 52), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_perk_mulekick", "2d", "<none>", "hud_perk_mulekick", (28, 56, 36), (92, 224, 118), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_perk_armorpiercing", "2d", "<none>", "hud_perk_armorpiercing", (28, 44, 62), (76, 198, 255), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_perk_lucky", "2d", "<none>", "hud_perk_lucky", (24, 52, 44), (122, 226, 84), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_perk_lightweight", "2d", "<none>", "hud_perk_lightweight", (24, 56, 60), (150, 240, 230), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_perk_jugg_t2", "2d", "<none>", "hud_t2_jugg", (128, 28, 36), (255, 220, 130), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_perk_speed_t2", "2d", "<none>", "hud_t2_speed", (28, 108, 54), (255, 220, 130), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_perk_dtap_t2", "2d", "<none>", "hud_t2_dtap", (152, 86, 20), (255, 220, 130), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_perk_revive_t2", "2d", "<none>", "hud_t2_revive", (24, 108, 148), (255, 220, 130), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_perk_staminup_t2", "2d", "<none>", "hud_t2_staminup", (142, 96, 22), (255, 220, 130), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_perk_mulekick_t2", "2d", "<none>", "hud_t2_mulekick", (34, 114, 56), (255, 220, 130), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_perk_armorpiercing_t2", "2d", "<none>", "hud_t2_armorpiercing", (34, 84, 136), (255, 220, 130), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_perk_lightweight_t2", "2d", "<none>", "hud_t2_lightweight", (34, 104, 112), (255, 220, 130), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_perk_lucky_t2", "2d", "<none>", "hud_t2_lucky", (22, 70, 72), (255, 220, 130), blend_func="Blend", fogable=False),
    # ADR-0011 Brawler: Beveled Steel Square, oxblood field, ember clenched fist (Tier II gold bezel + "II")
    MaterialSpec("bz_icon_perk_brawler", "2d", "<none>", "hud_perk_brawler", (66, 26, 22), (255, 132, 74), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_perk_brawler_t2", "2d", "<none>", "hud_t2_brawler", (122, 40, 30), (255, 220, 130), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_apex_dblammo", "2d", "<none>", "hud_apex_dblammo", (148, 108, 52), (248, 222, 152), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_apex_lightheavy", "2d", "<none>", "hud_apex_lightheavy", (148, 108, 52), (248, 222, 152), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_apex_secondchance", "2d", "<none>", "hud_apex_secondchance", (148, 108, 52), (248, 222, 152), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_apex_blastshield", "2d", "<none>", "hud_apex_blastshield", (148, 108, 52), (248, 222, 152), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_apex_grenadier", "2d", "<none>", "hud_apex_grenadier", (148, 108, 52), (248, 222, 152), blend_func="Blend", fogable=False),
    MaterialSpec("bz_icon_pap2_badge", "2d", "<none>", "hud_pap2_diamond", (42, 48, 56), (255, 220, 130), blend_func="Blend", fogable=False),
    *(MaterialSpec(name, "2d", "<none>", "kino_theatre", (0, 0, 0), (0, 0, 0),
                   blend_func="Blend", fogable=False) for name in KINO_MATERIALS),
)


def _render_hud_icon_64(spec: MaterialSpec, size: int = 64) -> bytearray:
    """Render a crisp 2D HUD icon (default 64x64) with monochrome-distinct silhouette (Sheet 11 / ADR-0007)."""
    buf = bytearray(size * size * 4)
    br, bg, bb = spec.base_rgb
    ar, ag, ab = spec.accent_rgb
    style = spec.style
    is_shield = style.startswith("hud_class_")
    is_perk = style.startswith("hud_perk_")
    is_t2 = style.startswith("hud_t2_")
    is_apex = style.startswith("hud_apex_")
    is_diamond = style == "hud_pap2_diamond"

    def _sample(nx: float, ny: float) -> tuple[int, int, int, int]:
        # nx, ny in [-1, 1], ny=-1 top, ny=+1 bottom
        ax, ay = abs(nx), abs(ny)
        # 1. Silhouette SDF (negative inside, positive outside)
        if is_shield:
            # Pointed WWII heraldic shield: flat top y=-0.88, tapered curved lower point to y=+0.92
            if ny < -0.88 or ny > 0.92:
                return (0, 0, 0, 0)
            max_w = 0.80 if ny <= 0.05 else max(0.0, 0.80 * (1.0 - ((ny - 0.05) / 0.87) ** 1.45))
            if ax > max_w:
                return (0, 0, 0, 0)
            edge = min(max_w - ax, ny - (-0.88), 0.92 - ny)
            if edge < 0.09:
                return (20, 24, 28, 255)
            if edge < 0.17:
                return (142, 150, 160, 255)
            r, g, b = br, bg, bb
            # Distinct class center glyphs
            glyph = False
            if style == "hud_class_medic":
                glyph = (ax < 0.16 and -0.48 < ny < 0.36) or (ax < 0.44 and -0.22 < ny < 0.10)
            elif style == "hud_class_titan":
                glyph = (ax < 0.46 and abs(ny - (-0.18 + ax * 0.55)) < 0.11) or (ax < 0.40 and abs(ny - (0.14 + ax * 0.55)) < 0.10)
            elif style == "hud_class_assassin":
                glyph = (ax < 0.09 and -0.52 < ny < 0.48) or (ax < 0.36 and abs(ny - 0.10) < 0.07) or (abs(math.hypot(nx, ny + 0.10) - 0.34) < 0.06)
            elif style == "hud_class_broker":
                glyph = (ax < 0.42 and abs(ny + 0.28) < 0.08) or (ax < 0.34 and abs(ny + 0.02) < 0.08) or (ax < 0.44 and abs(ny - 0.24) < 0.08)
            if glyph:
                return (ar, ag, ab, 255)
            return (r, g, b, 255)

        if is_perk or is_t2:
            # Beveled square (0.86 half-width, 0.12 corner chamfer)
            if ax > 0.88 or ay > 0.88 or (ax + ay) > 1.62:
                return (0, 0, 0, 0)
            edge = min(0.88 - ax, 0.88 - ay, (1.62 - (ax + ay)) * 0.707)
            if is_t2:
                # Dark-separated bright gold (#ffdc82) Tier-2 bezel!
                if edge < 0.07:
                    return (18, 16, 14, 255)
                if edge < 0.19:
                    return (255, 220, 130, 255)
                if edge < 0.25:
                    return (22, 20, 18, 255)
            else:
                if edge < 0.08:
                    return (18, 20, 24, 255)
                if edge < 0.16:
                    return (136, 144, 154, 255)

            # Baked wide-gap bottom-right "II" Roman bars for Tier-2 (0 extra HUD elements!)
            if is_t2 and nx > 0.18 and ny > 0.16:
                if nx > 0.22 and ny > 0.20:
                    # Dark backing pill for high legibility
                    in_bar1 = (0.32 <= nx <= 0.43) and (0.28 <= ny <= 0.64)
                    in_bar2 = (0.53 <= nx <= 0.64) and (0.28 <= ny <= 0.64)
                    in_cap = (0.28 <= nx <= 0.68) and ((0.26 <= ny <= 0.32) or (0.60 <= ny <= 0.66))
                    if in_bar1 or in_bar2 or in_cap:
                        return (255, 228, 142, 255)
                    return (20, 18, 16, 255)

            # Inner perk symbol
            sym = False
            sx, sy = (nx + 0.06, ny + 0.06) if is_t2 else (nx, ny)
            if "staminup" in style:
                sym = (abs(sy + sx * 0.55) < 0.14 and -0.45 < sx < 0.42) or (sx > 0.05 and abs(sy - (0.38 - sx)) < 0.12)
            elif "mulekick" in style:
                sym = (-0.44 < sx < 0.44) and (abs(sy + 0.26) < 0.09 or abs(sy) < 0.09 or abs(sy - 0.26) < 0.09)
            elif "armorpiercing" in style:
                sym = (abs(sx) < 0.38 and abs(sy + 0.28 - abs(sx) * 0.9) < 0.11) or (abs(sx) < 0.12 and -0.18 < sy < 0.44)
            elif "lucky" in style:
                # Four-leaf clover: four round leaves and a short stem
                leaf = math.hypot(abs(sx) - 0.21, abs(sy + 0.08) - 0.21)
                sym = leaf < 0.20 or (abs(sx - 0.06) < 0.07 and 0.02 < sy < 0.56)
            elif "lightweight" in style:
                # Feather: a slanted quill with two barb strokes
                quill = abs(sy + sx * 0.9) < 0.07 and abs(sx) < 0.46
                barb_a = abs(sy + sx * 0.9 - 0.30) < 0.05 and -0.10 < sx < 0.32
                barb_b = abs(sy + sx * 0.9 + 0.30) < 0.05 and -0.32 < sx < 0.10
                sym = quill or barb_a or barb_b
            elif "brawler" in style:
                # Clenched fist: four knuckles over a square palm, thumb folded across the front
                knuckle = any(abs(sx - kx) < 0.082 and -0.40 < sy < -0.19 for kx in (-0.27, -0.09, 0.09, 0.27))
                palm = abs(sx) < 0.36 and -0.15 < sy < 0.32
                thumb = abs(sy - 0.02 + (sx + 0.10) * 0.45) < 0.055 and -0.36 < sx < 0.16
                cuff = abs(sx) < 0.26 and 0.38 < sy < 0.54
                sym = (knuckle or palm or cuff) and not thumb
            elif "jugg" in style:
                sym = (abs(sx) < 0.15 and -0.44 < sy < 0.40) or (abs(sx) < 0.42 and -0.15 < sy < 0.15)
            elif "speed" in style:
                sym = (abs(sx + 0.16) < 0.14 and -0.42 < sy < 0.42) or (abs(sx - 0.18) < 0.10 and -0.34 < sy < 0.34)
            elif "dtap" in style:
                sym = (abs(sx + 0.20) < 0.11 and -0.42 < sy < 0.42) or (abs(sx - 0.20) < 0.11 and -0.42 < sy < 0.42)
            elif "revive" in style:
                sym = (abs(sx) < 0.13 and -0.44 < sy < 0.44) or (abs(sx) < 0.44 and -0.13 < sy < 0.13)
            if sym:
                return (248, 246, 238, 255) if is_t2 else (ar, ag, ab, 255)
            return (br, bg, bb, 255)

        if is_apex:
            # Circular antique-bronze Apex medallion
            dist = math.hypot(nx, ny)
            if dist > 0.90:
                return (0, 0, 0, 0)
            if dist > 0.80:
                return (28, 20, 14, 255)
            if dist > 0.68:
                return (188, 144, 74, 255)
            if dist > 0.62:
                return (46, 32, 18, 255)
            sym = False
            if style == "hud_apex_dblammo":
                sym = (abs(nx + 0.18) < 0.10 and -0.36 < ny < 0.36) or (abs(nx - 0.18) < 0.10 and -0.36 < ny < 0.36) or (abs(ny - 0.26) < 0.08 and ax < 0.34)
            elif style == "hud_apex_lightheavy":
                sym = (abs(ny + 0.24 - ax * 0.7) < 0.10 and ax < 0.44) or (abs(ny - 0.18) < 0.10 and ax < 0.38)
            elif style == "hud_apex_secondchance":
                sym = (dist < 0.20) or (ax < 0.08 and ay < 0.46) or (ay < 0.08 and ax < 0.46) or (abs(ax - ay) < 0.08 and dist < 0.44)
            elif style == "hud_apex_blastshield":
                sym = (abs(dist - 0.36) < 0.10 and ny < 0.20) or (ax < 0.12 and -0.22 < ny < 0.36)
            elif style == "hud_apex_grenadier":
                # Frag grenade: round body, fuse neck, lever and pin ring
                sym = math.hypot(nx, ny - 0.14) < 0.27 or (ax < 0.10 and -0.36 < ny < -0.08)
                sym = sym or (abs(ny + 0.32) < 0.06 and -0.10 < nx < 0.30) or abs(math.hypot(nx + 0.24, ny + 0.28) - 0.11) < 0.045
            if sym:
                return (ar, ag, ab, 255)
            return (br, bg, bb, 255)

        if is_diamond:
            # Brushed-steel Double-PaP "II" diamond (zero violet!)
            man = ax + ay
            if man > 0.92:
                return (0, 0, 0, 0)
            if man > 0.82:
                return (20, 24, 28, 255)
            if man > 0.70:
                return (146, 154, 164, 255)
            if man > 0.62:
                return (ar, ag, ab, 255)
            # Bold centered Roman "II" in warm gold #ffdc82
            bar1 = (-0.24 <= nx <= -0.09) and (-0.32 <= ny <= 0.32)
            bar2 = (0.09 <= nx <= 0.24) and (-0.32 <= ny <= 0.32)
            caps = (-0.30 <= nx <= 0.30) and ((-0.34 <= ny <= -0.24) or (0.24 <= ny <= 0.34))
            if bar1 or bar2 or caps:
                return (ar, ag, ab, 255)
            return (br, bg, bb, 255)

        return (br, bg, bb, 255)

    for y in range(size):
        for x in range(size):
            # 2x2 supersampling for crisp anti-aliased silhouettes
            sr_t = sg_t = sb_t = sa_t = 0
            for sy in (0.25, 0.75):
                for sx in (0.25, 0.75):
                    nx = ((x + sx) / size) * 2.0 - 1.0
                    ny = ((y + sy) / size) * 2.0 - 1.0
                    r, g, b, a = _sample(nx, ny)
                    sr_t += r * a
                    sg_t += g * a
                    sb_t += b * a
                    sa_t += a
            off = (y * size + x) * 4
            if sa_t > 0:
                buf[off + 0] = clamp255(sr_t / sa_t)
                buf[off + 1] = clamp255(sg_t / sa_t)
                buf[off + 2] = clamp255(sb_t / sa_t)
                buf[off + 3] = clamp255(sa_t / 4.0)
            else:
                buf[off + 0] = 0
                buf[off + 1] = 0
                buf[off + 2] = 0
                buf[off + 3] = 0
    return buf


_FBM_CACHE: dict[tuple[int, int], list[float]] = {}


def _smoothstep(t: float) -> float:
    return t * t * (3.0 - 2.0 * t)


def _get_tile_fbm(size: int, seed: int) -> list[float]:
    """Deterministic seamlessly tileable 3-octave smooth bilinear value-noise fBm in [0, 1]."""
    key = (size, seed)
    cached = _FBM_CACHE.get(key)
    if cached is not None:
        return cached
    out = [0.0] * (size * size)
    # 3 octaves: coarse (4 cells), mid (12 cells), fine (32 cells), clamped to <= size
    octaves = (
        (min(4, max(2, size // 4)), 0.52, seed * 17 + 1),
        (min(12, max(2, size // 2)), 0.31, seed * 31 + 7),
        (min(32, max(2, size)), 0.17, seed * 53 + 19),
    )
    for freq, amp, oseed in octaves:
        grid = [_hash2((gx % freq) + oseed * 97, (gy % freq) + oseed * 193) for gy in range(freq) for gx in range(freq)]
        xs = [(x * freq) / size for x in range(size)]
        x0s = [int(fx) % freq for fx in xs]
        x1s = [(ix + 1) % freq for ix in x0s]
        txs = [_smoothstep(fx - int(fx)) for fx in xs]
        for y in range(size):
            fy = (y * freq) / size
            y0 = int(fy) % freq
            y1 = (y0 + 1) % freq
            ty = _smoothstep(fy - int(fy))
            r0 = y0 * freq
            r1 = y1 * freq
            row_off = y * size
            for x in range(size):
                ix0, ix1, tx = x0s[x], x1s[x], txs[x]
                a = grid[r0 + ix0] * (1.0 - tx) + grid[r0 + ix1] * tx
                b = grid[r1 + ix0] * (1.0 - tx) + grid[r1 + ix1] * tx
                out[row_off + x] += (a * (1.0 - ty) + b * ty) * amp
    _FBM_CACHE[key] = out
    return out


# ---------------------------------------------------------------------------
# Smooth Anti-Aliased Vector SDF 1945 Wehrmacht DIN Stencil Renderer ("935" & "AETZEND")
# ---------------------------------------------------------------------------


def _sd_seg(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    vx, vy = bx - ax, by - ay
    wx, wy = px - ax, py - ay
    denom = vx * vx + vy * vy
    t = clamp01((wx * vx + wy * vy) / denom) if denom > 1e-8 else 0.0
    dx, dy = wx - vx * t, wy - vy * t
    return math.hypot(dx, dy)


def _sd_arc_ellipse(px: float, py: float, cx: float, cy: float, rx: float, ry: float, a0: float, a1: float) -> float:
    """Signed distance to an elliptical stroke arc from angle a0 to a1 (radians, 0=+X, +pi/2=+Y)."""
    # Map point to normalized circle space to find nearest parameter, then measure true distance
    nx = (px - cx) / max(rx, 1e-5)
    ny = (py - cy) / max(ry, 1e-5)
    ang = math.atan2(ny, nx)
    # Unwrap angle into [a0, a1]
    two_pi = math.tau
    while ang < a0 - math.pi:
        ang += two_pi
    while ang > a1 + math.pi:
        ang -= two_pi
    best = min(max(ang, a0), a1)
    qx = cx + math.cos(best) * rx
    qy = cy + math.sin(best) * ry
    return math.hypot(px - qx, py - qy)


def _sdf_din_digit(ch: str, lx: float, ly: float) -> float:
    """Signed distance (negative inside) for crisp 1945 Wehrmacht DIN stencil digits '9','3','5' in [0,1]x[0,1]."""
    stroke = 0.095
    if ch == "9":
        # Upper rounded oval bowl + right stem sweeping down into lower hook, with stencil bridges!
        d = min(
            _sd_arc_ellipse(lx, ly, 0.48, 0.30, 0.33, 0.22, math.radians(-165.0), math.radians(175.0)),
            _sd_seg(lx, ly, 0.80, 0.30, 0.80, 0.72),
            _sd_arc_ellipse(lx, ly, 0.48, 0.72, 0.32, 0.20, math.radians(0.0), math.radians(155.0)),
        ) - stroke
        # Stencil bridge gaps at left-top of bowl & right waist
        if (0.44 < lx < 0.52 and ly < 0.14) or (0.70 < lx < 0.92 and 0.48 < ly < 0.55):
            return 0.06
        return d
    if ch == "3":
        # Twin DIN stencil arcs with crisp center waist bridge
        d = min(
            _sd_arc_ellipse(lx, ly, 0.46, 0.28, 0.34, 0.20, math.radians(-155.0), math.radians(78.0)),
            _sd_arc_ellipse(lx, ly, 0.46, 0.72, 0.35, 0.20, math.radians(-78.0), math.radians(160.0)),
            _sd_seg(lx, ly, 0.36, 0.50, 0.64, 0.50),
        ) - stroke
        if 0.64 < lx < 0.88 and 0.45 < ly < 0.55:
            return 0.06
        return d
    if ch == "5":
        # Crisp DIN flat top bar + vertical drop + rounded lower belly with stencil bridge
        d = min(
            _sd_seg(lx, ly, 0.20, 0.10, 0.82, 0.10),
            _sd_seg(lx, ly, 0.20, 0.10, 0.20, 0.46),
            _sd_seg(lx, ly, 0.20, 0.46, 0.52, 0.46),
            _sd_arc_ellipse(lx, ly, 0.48, 0.69, 0.34, 0.22, math.radians(-82.0), math.radians(165.0)),
        ) - stroke
        if 0.12 < lx < 0.30 and 0.26 < ly < 0.33:
            return 0.06
        return d
    return 1.0


def _sample_935_stencil_alpha(u: float, v: float, pixel_step: float) -> float:
    """Return smooth anti-aliased [0,1] stencil coverage for '935' at UV (u,v) (ZERO blocky 5x7 pixels!)."""
    if not (0.16 <= v <= 0.74 and 0.10 <= u <= 0.90):
        return 0.0
    # 3 digit slots across u in [0.12..0.88] -> slot width 0.253 (digit 0.215 + gap 0.038)
    rel_u = (u - 0.12) / 0.253
    g_idx = int(rel_u)
    if g_idx < 0 or g_idx > 2:
        return 0.0
    lu = (rel_u - g_idx) / 0.85
    if lu < -0.05 or lu > 1.05:
        return 0.0
    lv = (v - 0.18) / 0.54
    if lv < -0.05 or lv > 1.05:
        return 0.0
    ch = "935"[g_idx]
    d = _sdf_din_digit(ch, lu, lv)
    aa = max(pixel_step * 4.5, 0.014)
    return clamp01(0.5 - d / aa)


def _sdf_stencil_letter(ch: str, lx: float, ly: float) -> float:
    """Vector SDF stroke glyph for the acid tank stencil."""
    w = 0.11
    segs: tuple[tuple[float, float, float, float], ...]
    if ch == "Ä":
        legs = ((0.14, 0.92, 0.50, 0.32), (0.86, 0.92, 0.50, 0.32), (0.28, 0.69, 0.72, 0.69))
        letter = min(_sd_seg(lx, ly, a, b, c, d) for a, b, c, d in legs) - w
        dots = min(math.hypot(lx - x, ly - 0.08) for x in (0.29, 0.71)) - 0.09
        return min(letter, dots)
    elif ch == "E":
        segs = ((0.18, 0.10, 0.18, 0.90), (0.26, 0.10, 0.84, 0.10), (0.26, 0.50, 0.72, 0.50), (0.26, 0.90, 0.84, 0.90))
    elif ch == "T":
        segs = ((0.12, 0.10, 0.88, 0.10), (0.50, 0.16, 0.50, 0.90))
    elif ch == "Z":
        segs = ((0.16, 0.10, 0.84, 0.10), (0.84, 0.10, 0.16, 0.90), (0.16, 0.90, 0.84, 0.90))
    elif ch == "N":
        segs = ((0.16, 0.90, 0.16, 0.10), (0.16, 0.10, 0.84, 0.90), (0.84, 0.90, 0.84, 0.10))
    elif ch == "D":
        d_arc = _sd_arc_ellipse(lx, ly, 0.42, 0.50, 0.40, 0.40, math.radians(-90.0), math.radians(90.0))
        d_stem = _sd_seg(lx, ly, 0.18, 0.10, 0.18, 0.90)
        d_top = _sd_seg(lx, ly, 0.18, 0.10, 0.42, 0.10)
        d_bot = _sd_seg(lx, ly, 0.18, 0.90, 0.42, 0.90)
        return min(d_arc, d_stem, d_top, d_bot) - w
    else:
        return 1.0
    return min(_sd_seg(lx, ly, a, b, c, d) for a, b, c, d in segs) - w


def _sample_aetzend_alpha(u: float, v: float, pixel_step: float) -> float:
    """Sample the upright ÄTZEND stencil in the strap-free outboard bay."""
    u0, u1 = 0.47, 0.77
    v0, v1 = 0.516, 0.553
    if not (u0 <= u < u1 and v0 <= v <= v1):
        return 0.0
    word = "ÄTZEND"
    slot = (u1 - u0) / len(word)
    rel = (u - u0) / slot
    idx = int(rel)
    if idx < 0 or idx >= len(word):
        return 0.0
    lx = (rel - idx) / 0.84
    if lx < -0.05 or lx > 1.05:
        return 0.0
    ly = (v - v0) / (v1 - v0)
    d = _sdf_stencil_letter(word[idx], lx, ly)
    return clamp01(0.5 - d / max(pixel_step * 8.0, 0.022))


def _pack_trim(u: float, v: float, cloud: float, grain: float) -> Vec3:
    """Punched take-up reel, varnished loop windings and ceramic cell collars."""
    patina = 0.77 + 0.27 * cloud + 0.12 * grain
    if v < 0.215:
        x, y = (u - 0.90) / 0.08, (v - 0.10) / 0.08
        radius = math.hypot(x, y)
        angle = (math.atan2(y, x) + math.pi / 6) % (math.pi / 3) - math.pi / 6
        hole = math.hypot(radius * math.cos(angle) - 0.56, radius * math.sin(angle))
        if hole < 0.19:
            return v_scale((26, 19, 15), 0.68 + 0.48 * math.sin(radius * 74) ** 2)
        if hole < 0.236 or 0.77 < radius < 0.83:
            return v_scale((171, 122, 69), patina * (1.08 + 0.42 * math.sin(angle)))
        if radius < 0.35 or radius > 0.91:
            return v_scale((42, 46, 49), patina)
        return v_scale((110, 96, 80), patina * (1.04 - 0.38 * y))
    if v < 0.49:
        # The top and bottom lugs are insulated. Between them the windings
        # turn the bend as each mitred length wraps the same section of atlas.
        t = (u - 0.82) / 0.16
        if min(t, 1 - t) < 0.056:
            return v_scale((70, 46, 28), patina)
        ridge = math.sin(t * math.pi * 9) ** 2
        return v_scale((157, 92, 48), patina * (0.48 + 0.52 * ridge))
    # A recessed seal between the two lips of the porcelain insulator.
    t = (v - 0.54) / 0.17
    if abs(t - 0.44) < 0.055:
        return v_scale((63, 40, 23), patina)
    if t < 0.13 or t > 0.83:
        return v_scale((129, 100, 61), patina)
    shade = 0.57 + 0.43 * math.sin((u - 0.82) * math.tau / 0.16) ** 2
    return v_scale((162, 149, 115), patina * shade)


def _relay_plate(x: float, y: float, cloud: float, grain: float) -> Vec3:
    """Pressed blued steel around the markers. Keep the centre dark in fog."""
    edge = min(x, 1 - x, y, 1 - y)
    if edge < 0.012:
        return 10, 12, 14
    wear = 0.71 + 0.39 * cloud + 0.21 * grain
    if edge < 0.031:
        return v_scale((75, 76, 70) if y < 0.5 else (43, 44, 43), wear)
    dx, dy = abs(x - 0.5) - 0.414, abs(y - 0.5) - 0.42
    radius = math.hypot(dx, dy)
    if radius < 0.048:
        if radius > 0.037 or abs(dx + dy * 0.7) < 0.008:
            return 11, 12, 14
        return v_scale((137, 110, 71), wear * (0.95 - dy * 6))
    if edge < 0.053:
        return v_scale((26, 29, 32), wear)
    # The narrow shoulder sits outside the luminous strokes and the slot pips.
    if abs(x - 0.5) > 0.405:
        if 0.18 < y < 0.82:
            tooth = (y * 15) % 1
            if tooth < 0.33:
                return 9, 11, 12
            if tooth < 0.48:
                return v_scale((46, 49, 49), wear)
    # Black enamel is recessed below the pressed rim. Keep a dark gap on
    # either side of the bright glass even as the plate turns away.
    return v_scale((7, 9, 12), wear)


def _vend_glass(u: float, v: float, cloud: float, tarnish: float) -> tuple[float, float, float]:
    """Opaque glass and stove enamel. Reserve the last quarter for the rack's three signs."""
    patina = 0.74 + 0.38 * cloud - 0.29 * clamp01(10 * (tarnish - 0.65))
    if u >= 0.75:
        x = (u - 0.875) / 0.105
        y = (v - 0.25) / 0.23 if v < 0.5 else (v % 0.25 - 0.125) / 0.105
        edge = min(1 - abs(x), 1.65 * (1 - abs(y)))
        if 0.035 < edge < 0.098:
            rgb = (138, 118, 83)
        elif v < 0.5:
            # A broken yellow bolt on a black shutter, visible before the switch is thrown.
            left = -0.49 - 0.82 * y if y < 0.10 else -0.075 - 0.50 * y
            right = -0.15 - 1.04 * y if y < -0.12 else 0.45 - 1.20 * y
            mark = -0.70 < y < 0.75 and left < x < right
            if 0.77 < abs(y) < 0.88 and abs(x) < 0.83 and (x + y * 1.6) % 0.56 < 0.28:
                mark = True
            rgb = (185, 124, 43) if mark else (24, 26, 26)
        elif v < 0.75:
            # Six branched arms, centered on the rounded cold-store badge.
            r = math.hypot(x, y * 1.58)
            a = math.atan2(x, y * 1.58) % (math.pi / 3)
            a = min(a, math.pi / 3 - a)
            along, across = r * math.cos(a), r * math.sin(a)
            ice = along < 0.68 and (across < 0.055 or along < 0.55 and abs(along - across - 0.35) < 0.063)
            rgb = (197, 216, 199) if ice or 0.74 < r < 0.81 else (27, 58, 57)
        else:
            bar = y + abs(x) * 0.43
            down = abs(x) < 0.71 and any(abs(bar - h) < 0.105 for h in (-0.32, 0.12, 0.56))
            rgb = (207, 184, 136) if down else (76, 38, 28)
        return rgb[0] * patina, rgb[1] * patina, rgb[2] * patina

    x = (u - 0.37) / 0.70
    light = 0.49 + 0.51 * max(0, math.cos(math.tau * x))
    if v < 0.099:
        flute = 0.74 + 0.26 * math.sin(math.tau * x * 24)
        copper = (1.18 if v < 0.046 else flute) * light * patina
        return 238 * copper, 142 * copper, 65 * copper
    # Fibrous paper label, red rule and a faded printer's mark.
    band = abs(v - 0.612 + 0.004 * (cloud - 0.5))
    if band < 0.128:
        ink = _sample_935_stencil_alpha(0.5 + x * 3.4, 0.45 + (v - 0.612) * 4.1, 0.007)
        if 0.087 < band < 0.112 or (0.184 < abs(x) < 0.405 and band < 0.022):
            ink = 1.0
        aged = patina * (0.45 + 0.55 * light)
        return (226 - 107 * ink) * aged, (207 - 171 * ink) * aged, (155 - 126 * ink) * aged

    # Vertical window reflections break across the shoulder and thick base.
    bend = 0.024 * clamp01((0.42 - v) * 9)
    strip = clamp01(1 - abs(x + 0.115 + bend) * 39) + 0.72 * clamp01(1 - abs(x - 0.154) * 68)
    lip = max(clamp01(1 - abs(v - seam) * 72) for seam in (0.123, 0.384, 0.437, 0.887, 0.945))
    gleam = (strip * 154 + lip * 68 * light) * patina
    # Pinpricks of condensation on the chilled side of the glass.
    i, j = math.floor(x * 30), math.floor(v * 21)
    seed = _hash2(i, j)
    if seed > 0.58:
        dx = x * 30 - i - 0.18 - (seed * 13 % 1) * 0.64
        dy = v * 21 - j - 0.21 - (seed * 19 % 1) * 0.58
        if dx * dx + dy * dy < 0.03 * seed ** 2:
            gleam += 80 if dy > 0 else -16
    tint = (0.76 + 0.56 * cloud) * light * (0.65 if v < 0.22 or v > 0.91 else 1)
    return 22 * tint + gleam, 119 * tint + gleam, 106 * tint + gleam


def _room_glass(u: float, v: float, cloud: float, tarnish: float) -> tuple[float, float, float]:
    """Perforated intake, opal tube, paint and water. No alpha or additive passes."""
    x, y = (u * 2) % 1, (v * 2) % 1
    if v < 0.5 and u < 0.5:
        radius = math.hypot(x - 0.5, y - 0.5)
        if radius > 0.465:
            return 22, 21, 18
        # Staggered holes with a light-catching lower edge.
        row = int(y * 17)
        dx = ((x * 17 + (row % 2) / 2) % 1) - 0.5
        dy = y * 17 - row - 0.5
        hole = clamp01((0.365 - math.hypot(dx, dy)) * 34)
        glow = (0.39 + 0.61 * hole) * (1.24 - 1.14 * radius + 0.28 * cloud)
        return 185 * glow, 129 * glow, 63 * glow
    if v < 0.5:
        # Opal glass, with a pair of warm filaments on a cooler white ground.
        falloff = 1 - abs(y - 0.5) * 1.75
        edge = clamp01(6 * min(x, 1 - x)) ** 0.5
        grime = 0.93 + 0.17 * cloud - 0.42 * clamp01(7 * (tarnish - 0.62))
        filament = clamp01(1 - 25 * abs(abs(y - 0.50) - 0.13))
        light = (0.17 + 0.83 * falloff) * (0.27 + 0.73 * edge) * grime
        return 249 * light + 75 * filament, 202 * light + 68 * filament, 121 * light + 44 * filament
    if u < 0.5 and v >= 0.75:
        # These two swatches share the lower strip of the room sheet. The
        # shaded parapet at Der Riese otherwise hides the handwheel at rest.
        l, t, r, b = _PRESSURE_DIAL if u < 0.25 else _WHEEL_ENAMEL
        dx, dy = 2 * (u - l) / (r - l) - 1, 2 * (v - t) / (b - t) - 1
        if u < 0.25:
            return _porcelain_dial(dx, dy, False, (81, 94, 82), painted_hand=False)
        radius = math.hypot(dx, dy)
        edge = clamp01(abs(radius - 0.89) * 9.5)
        wear = clamp01((tarnish + 0.22 * edge - 0.82) * 8)
        ridge = clamp01(1 - abs(radius - 0.937) * 34)
        shade = (0.69 + 0.41 * cloud - 0.18 * dy) * (1 - 0.57 * edge ** 2)
        red = (131 + 58 * ridge, 38 + 34 * ridge, 23 + 21 * ridge)
        return v_scale(v_add(v_scale(red, 1 - wear), v_scale((110, 98, 74), wear)), shade)
    if u < 0.5:
        wear = 0.69 + 0.38 * cloud - 0.38 * clamp01(6 * (tarnish - 0.60))
        if x < 0.5:
            return 176 * wear, 156 * wear, 107 * wear
        return 161 * wear, 60 * wear, 27 * wear
    if v > 0.85:
        bead = 0.54 + 0.44 * math.cos(math.tau * (x - 0.32)) ** 6 + 0.18 * cloud
        return 154 * bead, 215 * bead, 237 * bead
    # A dark line under the water meniscus and alternating long and short graduations.
    low = 0.29 + 0.035 * math.cos(x * math.tau) + 0.02 * cloud
    mark = round(x * 20)
    if abs(x * 20 - mark) < 0.083 and 0.11 < y < (0.40 if mark % 4 == 2 else 0.24):
        return 198, 193, 153
    if abs(y - low) < 0.014:
        return 134, 189, 190
    if y < low:
        return 23, 31, 34
    blue = (0.73 + 0.36 * cloud) * (1.12 - y)
    return 42 * blue, 140 * blue, 167 * blue


def _pack_straps(u: float, v: float, cloud: float, grain: float) -> tuple[Vec3, float, float]:
    """Blued ribs, oiled leather and steel buckles with matching height and gloss."""
    patina = 0.76 + 0.26 * cloud + 0.16 * grain
    if u >= 0.5:
        # Corrugated battery casing. A black and ivory polarity badge sits on the
        # middle of the curved surface, between the two actual retaining rings.
        u0, u1, v0, v1 = _PACK_DRUM
        x = (u - 0.75) / (u1 - u0)
        y = (v - 0.25) / (v1 - v0)
        radius = math.hypot(x, 1.15 * y)
        if radius < 0.118:
            if radius > 0.097:
                return v_scale((154, 126, 79), patina), 0.78, 0.94
            if max(abs(x), abs(y)) < 0.064 and min(abs(x), abs(y)) < 0.015:
                return v_scale((190, 170, 119), patina), 0.69, 0.45
            return (28, 29, 27), 0.60, 0.53
        if 0.14 < abs(y) < 0.31:
            ridge = 0.5 - 0.5 * math.cos((abs(y) - 0.14) * 4 * math.tau / 0.17)
            return v_scale((99, 101, 96), patina * (0.38 + 0.62 * ridge)), 0.22 + 0.46 * ridge, 0.43 + 0.51 * ridge
        if abs(y) > 0.42:
            return v_scale((117, 78, 40), patina), 0.60, 0.90
        return v_scale((58, 63, 65), patina), 0.47, 0.76

    slot = min(range(len(_PACK_RAILS)), key=lambda i: abs(u - _PACK_RAILS[i]))
    x, y = abs(u - _PACK_RAILS[slot]) / 0.019, (v - 0.025) / 0.45
    end = min(y, 1 - y)
    # Roller buckle, rivet and one, two or three pale stitches.
    if end < 0.18:
        if end < 0.026 or end > 0.145 or x > 0.69:
            return v_scale((154, 132, 91), patina), 0.79, 0.93
        if math.hypot(x, (end - 0.086) * 24) < 0.33:
            return v_scale((183, 169, 127), patina), 0.86, 0.96
        return (29, 26, 24), 0.30, 0.41
    if x < 0.72 and any(abs(y - 0.25 - k * 0.045) < 0.011 for k in range(slot + 1)):
        return v_scale((192, 175, 134), patina), 0.71, 0.42
    if 0.63 < x < 0.86 and (y * 30) % 1 < 0.57:
        return v_scale((140, 100, 69), patina), 0.63, 0.36
    return v_scale((91, 51, 30), patina * (1 - 0.53 * x ** 2)), 0.51 + 0.10 * grain, 0.36


def _pack_hardware(u: float, v: float, cloud: float, grain: float) -> tuple[Vec3, float, float]:
    """Wound cable, ribbed sockets and slotted heads on the pack's steel sheet."""
    patina = 0.78 + cloud * 0.26 + grain * 0.13
    t = (v - 0.855) / 0.13
    if u < 0.75:
        # Eight broad turns. Both ends of the sheet meet around the axle.
        ridge = math.sqrt(max(0, 1 - ((t * 8) % 1 * 2 - 1) ** 2))
        color = v_scale((153, 81, 43), patina * (0.28 + 0.72 * ridge))
        return color, 0.19 + 0.55 * ridge, 0.32 + 0.66 * ridge
    if u < 0.90:
        lip = min(t, 1 - t)
        if lip < 0.095:
            return v_scale((163, 124, 71), patina), 0.70, 0.89
        if lip < 0.146:
            return v_scale((22, 25, 28), patina), 0.23, 0.25
        rib = 0.5 + 0.5 * math.cos(t * 8 * math.pi)
        return v_scale((81, 94, 98), patina * (0.35 + 0.65 * rib)), 0.30 + 0.29 * rib, 0.42 + 0.5 * rib
    x, y = (u - 0.95) / 0.04, (v - 0.92) / 0.04
    radius = math.hypot(x, y)
    if radius > 0.72:
        return v_scale((84, 91, 91), patina), 0.5, 0.65
    if radius > 0.59 or (radius < 0.49 and abs(x + y * 0.65) < 0.115):
        return (19, 17, 16), 0.22, 0.26
    return v_scale((177, 135, 77), patina * (1 - 0.32 * radius)), 0.81 - 0.3 * radius, 0.87


_DRAWER_DIGITS = (
    (4, 12, 4, 4, 4, 4, 14), (14, 17, 1, 2, 4, 8, 31), (30, 1, 1, 14, 1, 1, 30),
    (2, 6, 10, 18, 31, 2, 2), (31, 16, 16, 30, 1, 1, 30), (14, 16, 16, 30, 17, 17, 14),
    (31, 1, 2, 4, 8, 8, 8), (14, 17, 17, 14, 17, 17, 14), (14, 17, 17, 15, 1, 1, 14),
)


def _drawer_paint(u: float, v: float, cloud: float, grain: float) -> tuple[Vec3, float, float]:
    """Stamped edge, two pull sockets and a cylinder lock. Coordinates in texels."""
    x, y = u * 512 - 417, v * 512 - 348
    edge = min(x, 72 - x, y, 27 - y)
    wear = 0.66 + 0.44 * cloud + 0.23 * grain
    if edge < 0.9:
        return (33, 34, 36), 0.28, 0.4
    if edge < 2.5:
        shine = 1.26 if y <= 2.5 or x <= 2.5 else 0.54
        return v_scale((124, 127, 124), shine * wear), 0.70, 0.97
    if edge < 3.6:
        return (45, 45, 47), 0.31, 0.46
    socket = math.hypot(abs(x - 36) - 21, y - 13.5)
    if socket < 4.3:
        if socket > 3.3:
            return (35, 32, 31), 0.32, 0.49
        return v_scale((121, 90, 47), wear), 0.70, 0.92
    lock = math.hypot(x - 8.5, y - 13.5)
    if lock < 3.6:
        if lock > 2.9 or (abs(x - 8.5) < 0.85 and abs(y - 13.5) < 2.1):
            return (27, 25, 21), 0.22, 0.24
        return v_scale((187, 149, 87), wear), 0.73, 1.0
    # A dark polished thumb recess under the real pull. Keep the bevel
    # out of the enamel tag at the right end of the drawer.
    recess = math.hypot(max(0, abs(x - 36) - 11), y - 13.5)
    depth = clamp01((7.0 - recess) / 2)
    return v_scale((83, 93, 97), wear * (1 - depth * 0.51)), 0.53 - 0.26 * depth, 0.67 + 0.25 * depth


def _cabinet_marks(u: float, v: float, wear: float) -> tuple[Vec3, float, float]:
    """Baked enamel, stamped recesses and exposed metal on the kiosk sheet."""
    x, y = int(u * 512) - 344, int(v * 512) - 380
    ink = (23, 23, 26), 0.33, 0.30
    white = 168 + 15 * wear
    porcelain = (white, white * 0.94, white * 0.79), 0.55, 0.46
    if y < 21:
        # A longer tick at each third division and a red centre line.
        if not 0 < y < 15:
            return ink
        if abs(x - 72) <= 1:
            return (155, 42, 25), 0.44, 0.48
        if x % 4 < 2 and y < (13 if x % 12 < 2 else 8):
            return ink
        return porcelain
    # Start each 2 × 2 ink cell on an even texel in both dimensions.
    # The first mip then retains the five columns and seven rows of ink.
    y -= 21
    number, x = divmod(x - 1, 16)
    if x < 2 or x > 13 or y < 2 or y > 21:
        return (104, 83, 48), 0.69, 0.91
    if 3 <= x < 13 and 5 <= y < 19:
        bits = _DRAWER_DIGITS[number][(y - 5) // 2]
        if bits & (16 >> ((x - 3) // 2)):
            return ink
    if x in (7, 8) and y in (3, 20):
        return ink
    return porcelain


def _shutter_surface(u: float, v: float, dirt: float, chip: float, grain: float) -> tuple[Vec3, float, float]:
    """Rolled steel shutter leaves in the old dial quadrant."""
    x, y = u * 512 - 262, v * 512
    end = min(x, 244 - x)
    patina = .79 + .27 * dirt + .16 * grain
    n = min(4, int(y // 25))
    y = y - 25 * n - 4
    # Rolled steel lips, shadows under the folds and a long pressed channel.
    if y < 1.8:
        return v_scale((171, 167, 149), patina), .8, .95
    if y > 17:
        return (24, 26, 27), .29, .42
    if end < 3 or 25 < end < 27:
        return (34, 36, 35), .35, .32
    # Four slotted bronze studs on two retaining straps. Small nicks
    # vary with the physical slat instead of tiling along the rack.
    if end < 26:
        screw_x = end - (8 if end < 14 else 20)
        screw_y = y - 9.5
        radius = math.hypot(screw_x, screw_y)
        if radius < 4.5:
            slot = abs(screw_x + (.25 - .15 * n) * screw_y) < .8
            if radius > 3.2 or slot:
                return (35, 31, 27), .27, .4
            return v_scale((175, 147, 92), 1 - .12 * screw_y), .77, 1.0
        ledge = min(end - 3, 25 - end, y, 19 - y)
        tone = .73 + .38 * (ledge < 2) - .2 * chip
        return v_scale((120, 122, 112), tone * patina), .56, .79
    # Small worn index marks pair up at either end when the shield rises.
    if abs(end - 36 + y * .36) < 2.6 and 3 < y < 16 and chip < .72:
        return v_scale((180, 157, 105), patina), .65, .56
    bevel = max(abs(y - 9.5), 43 - end)
    depth = clamp01((6 - bevel) * .45)
    lip = clamp01(1 - abs(bevel - 4.5) * .8)
    light = (1 - .42 * depth + .44 * lip * (1 if y > 9 else -1)) * patina
    return v_scale((86, 91, 93), light), .58 - .28 * depth, .71 - .32 * depth


def _bench_liner(u: float, v: float, cloud: float, grain: float) -> Vec3:
    """Green drafting square below the pegboard. Opaque ink under the hood, no amber spill."""
    x = 244 * (u - .02) / _BENCH_WIDTH
    y = 112 * (v - .55) / _BENCH_HEIGHT
    edge = min(x, 244 - x, y, 112 - y)
    # The forged slab goes almost black in Nacht. Keep the insert matte
    # under the cabinet lamps, darker along the back and under the vise.
    light = .35 + .24 * clamp01(y / 66) - .14 * clamp01((46 - x) / 40)
    light *= .80 + .20 * cloud + .14 * grain
    if edge < 1.7:
        return (14, 16, 17)
    if edge < 4:
        return v_scale((161, 156, 130), light)
    rule = min(110 - y, x - 2)
    if rule < 15:
        # Long divisions every fourth mark survive the lower mip levels.
        tick = (x - 16) / 6 if y >= 95 else (96 - y) / 6
        if abs(tick - round(tick)) < .13 and rule < (12 if round(tick) % 4 == 0 else 7):
            return (19, 18, 17)
        return v_scale((173, 164, 135), light)
    # Compass arcs, a quartered centre and an enamel shop stamp.
    if 169 < x < 226 and 35 < y < 66:
        mark = _sample_935_stencil_alpha((x - 172) / 51, (y - 37) / 27, .01)
        return v_scale((49 + 157 * mark, 49 + 146 * mark, 45 + 118 * mark), light)
    dx, dy = x - 93, y - 52
    radius = math.hypot(dx, dy)
    rule_dist = min(abs(dx), abs(dy), *(abs(radius - r) for r in (11, 27, 36, 39)))
    line = clamp01((1.20 - rule_dist) * 1.75)
    grid = min(abs((dx + 6) % 12 - 6), abs((dy + 6) % 12 - 6))
    chalk = (37 * clamp01((1 - grid) * 1.8) * (1 - line) + 113 * line) * (.73 + .34 * cloud)
    return v_scale((61 + chalk, 86 + .79 * chalk, 79 + .56 * chalk), light)


def _field_surface(u: float, v: float, a: float, b: float, wear: float, grain: float,
                   pixel: float) -> tuple[tuple[float, float, float], float, float]:
    """Colour, relief and specular response from the same stamping masks."""
    x, y = (u * 2) % 1, (v * 2) % 1
    dirt = 0.7 * a + 0.3 * b
    chip = clamp01((wear - 0.50) * 5 + grain * 0.4)
    val = 54 + 47 * dirt + 13 * grain
    height, gloss = 0.48 + 0.08 * dirt + 0.02 * grain, 0.56 + 0.36 * dirt
    color = (val * 0.88, val * 0.94, val)
    if u >= 0.5 and v >= 0.5:
        if v > 0.84:
            # Four kick plates: bunker dust, flaking ivory, swamp verdigris, furnace soot.
            tile = min(3, int(x * 4))
            across = (x * 4) % 1
            down = (v - 0.84) / 0.16
            if min(across, 1 - across) < 0.09 or abs(down - 0.5) > 0.39:
                return (63, 65, 70), 0.27, 0.35
            if math.hypot((min(across, 1 - across) - 0.17) * 4, down - 0.5) < 0.17:
                return (176, 156, 119), 0.77, 0.93
            patina = ((152, 122, 82), (192, 187, 153), (60, 125, 96), (54, 41, 34))[tile]
            deposit = clamp01(0.22 + down * 0.6 + (a - 0.5) * 2.4 - chip * 0.6)
            return tuple(146 + (c - 146) * deposit for c in patina), 0.57 - chip * 0.1, 1 - 0.65 * deposit
        if v < 0.67:
            # Faded, diagonally painted intake lip with a rolled edge.
            dy = abs(v - 0.585)
            stripe = (x * 7 + v * 4 + grain * 0.05) % 1 < 0.48
            if dy < 0.053 and chip < 0.75:
                color = (191, 145, 56) if stripe else (29, 31, 32)
                gloss = 0.43
            elif dy < 0.060:
                color, height = (147, 144, 129), 0.68
        return color, height, gloss

    if u >= 0.5:
        return _shutter_surface(u, v, dirt, chip, grain)

    # A bevel, rubber seam and slotted screw heads follow the actual panel
    # perimeter. Keep the broad middle quiet for hardware on top of it.
    edge = min(x, 1 - x, y, 1 - y)
    screw_x, screw_y = min(x, 1 - x) - 0.099, min(y, 1 - y) - 0.099
    screw = math.hypot(screw_x, screw_y)
    if screw < 0.044:
        if screw > 0.030:
            return (30, 31, 32), 0.24, 0.35
        val = 143 - screw_y * 1700 if abs(screw_x + 0.5 * screw_y) > 0.005 else 48
        return (val, val, val * 0.97), 0.81, 1.14
    if edge < 0.05:
        return (23, 25, 26), 0.22, 0.29
    if edge < 0.066 + 0.023 * chip:
        val = 103 + 55 * chip
        return (val, val * 1.02, val * 1.04), 0.68, 1.14
    # Oxide collects below the upper screw heads. Feather the stain into
    # the casting and break up the streak with the same grain as the relief.
    if 0.125 < y < 0.66:
        run = (y - 0.125) / (0.52 if x < 0.5 else 0.34)
        offset = abs(screw_x + 0.016 * (b - 0.5) + 0.004 * math.sin(37 * y))
        stain = clamp01(1 - run) * clamp01(1 - offset / 0.044) * (0.52 + 0.46 * chip)
        if stain > 0:
            rust = (119 + 42 * dirt, 53 + 24 * dirt, 24 + 12 * dirt)
            return tuple(c + (r - c) * stain for c, r in zip(color, rust)), height - stain * 0.085, gloss * (1 - 0.74 * stain)
    if v >= 0.5:
        shade = (0.76 + 0.24 * clamp01((edge - 0.07) * 8)) * (0.91 + 0.18 * y)
        return tuple(c * shade for c in color), height, gloss

    # Recessed service cover. Repeated shallow lips have dark undersides,
    # even when distant mips erase the normal-map detail.
    if 0.15 < x < 0.85 and 0.18 < y < 0.48:
        t = (y - 0.18) * 20 % 1
        val = (16 + 115 * math.sin(math.pi * min(t * 1.4, 1))) * (0.77 + 0.33 * dirt)
        return (val * 0.87, val * 0.96, val), 0.2 + val / 240, 0.63
    if 0.18 < x < 0.82 and 0.585 < y < 0.805:
        ink = _sample_935_stencil_alpha((x - 0.18) / 0.64, (y - 0.585) / 0.22, pixel * 5)
        val = 32 + 145 * ink * (1 - 0.63 * chip)
        return (val, val * 0.97, val * 0.86), 0.40, 0.33
    if 0.16 < x < 0.84 and (0.56 < y < 0.575 or 0.815 < y < 0.83):
        return (148, 128, 91), 0.61, 0.84
    return (val * 0.73, val * 0.81, val * 0.84), height, gloss


def _porcelain_dial(x: float, y: float, cold: bool, ink: tuple[int, int, int], *,
                    painted_hand: bool = True) -> Vec3:
    """Opaque enamel and printed scale. Leave the dial clear for a moving hand."""
    radius = math.hypot(x, y)
    angle = math.atan2(x, -y)
    dark = (13, 17, 19)
    if radius > 0.93:
        return (55, 58, 54) if 0.95 < radius < 0.98 else dark
    if radius > 0.79 and abs(angle) < 2.35:
        if angle > 1.65:
            return (152, 48, 28)
        return v_scale(ink, 0.77)
    if abs(angle) < 2.38:
        tick = round(angle / (math.pi / 12))
        major = tick % 3 == 0
        if abs(angle - tick * math.pi / 12) < (0.051 if major else 0.025):
            if (0.55 if major else 0.67) < radius < 0.79:
                return dark
    if radius < 0.064:
        return (160, 128, 76)
    # The two dials lean in opposite directions to read even in silhouette.
    if radius < 0.15 or (painted_hand and _sd_seg(x if cold else -x, y, 0.14, 0.16, -0.49, -0.56) < 0.052):
        return dark
    if abs(x) < 0.32 and 0.28 < y < 0.54:
        if _sample_935_stencil_alpha(0.5 + x * 1.16, (y - 0.41) * 2.3 + 0.45, 0.01) > 0.5:
            return (48, 49, 44)
    shade = 0.80 + 0.07 * y - 0.39 * radius ** 7
    return v_scale((147, 166, 166) if cold else (168, 155, 114), shade)


def _enamel_proof(x: float, y: float, tier: int, lamp: tuple[int, int, int],
                  round_cap: bool) -> Vec3:
    """Die-struck steel, rolled border, slotted fixings and an inlaid rank."""
    trim = ((111, 119, 120), (200, 147, 65), (176, 191, 204))[tier]
    if round_cap:
        edge = math.hypot(x, y)
        spacing = 0.57
        screw_y = y
        rim = 0.81
    else:
        edge = max(abs(x), abs(y), (abs(x) + abs(y)) / 1.78)
        spacing = 0.59
        screw_y = (abs(y) - 0.70) * 2
        rim = 0.87
    # Patina is deliberately dark. Only the inlays should stand out in a cellar.
    steel = (41, 47, 50)
    if edge > rim:
        if edge > 0.96 or edge < rim + 0.035:
            return (12, 15, 16)
        return v_scale(trim, 0.44 - 0.27 * y - 0.14 * x)
    dx = abs(x) - spacing
    screw = math.hypot(dx, screw_y)
    if screw < 0.122:
        if screw > 0.09 or abs(screw_y + dx * 0.58) < 0.018:
            return (11, 13, 14)
        return v_scale(trim, 0.62 - 2.5 * screw_y)
    if not round_cap:
        if 0.49 < abs(y) < 0.54 and abs(x) < 0.70:
            return v_scale(trim, 0.50)
        if abs(x) < 0.29 and 0.59 < y < 0.76:
            return v_scale(lamp, 0.69)
        y *= 1.9
    diamond = abs(x) + abs(y) * 0.85
    if 0.54 < diamond < 0.60:
        return v_scale(trim, 0.66)
    if diamond < 0.54:
        if tier == 0:
            if _sample_935_stencil_alpha(0.5 + x, 0.45 + 1.64 * y, 0.01) > 0.5:
                return (120, 124, 114)
        else:
            # The wide spaces between the bars survive 4x4 compression and mip filtering.
            bar = abs(x) if tier == 1 else abs(abs(x) - 0.155)
            if bar < (0.094 if tier == 1 else 0.082) and abs(y) < 0.27:
                return trim
        return (16, 20, 23)
    if round_cap and ((abs(y) > 0.62 and abs(x) < 0.33) or (0.70 < edge < 0.735)):
        return v_scale(lamp, 0.65) if abs(x) < 0.33 else v_scale(trim, 0.4)
    return v_scale(steel, 0.78 - 0.30 * y - 0.12 * x + 0.06 * math.sin(edge * 120))


def _instrument_pixel(x: float, y: float, family: str, tier: int, lower: bool,
                      lamp: tuple[int, int, int]) -> Vec3:
    if lower:
        return _enamel_proof(x, y, tier, lamp, family == "acid")
    if family != "xbow":
        return _porcelain_dial(x, y, family == "cryo", lamp)
    # Two offset reflections in smoked glass, with a dark field between them.
    r = math.hypot(x, y)
    if r > 0.87:
        return (8, 10, 11)
    crescent = max(0.0, 1.0 - abs(r - 0.76) * 10) * max(0.0, y)
    sky = math.exp(-((x + 0.26) ** 2 * 3.8 + (y + 0.40 - x * 0.22) ** 2 * 19))
    glint = math.exp(-((x + 0.43) ** 2 * 30 + (y + 0.52) ** 2 * 180))
    return v_add(v_add((8, 14, 15), v_scale(lamp, crescent * 0.29)),
                 v_scale((76, 94, 95), sky + glint))


def _station_dial(kind: str, u: float, v: float, pixel: float = 0) -> Vec3 | None:
    """Opaque backlit porcelain. Only the separate steel hand moves over this face."""
    l, t, r, b = _STATION_DIALS[kind]
    # A three-texel gutter keeps serum and chart colours out of the rim at distance.
    if not (l - .006 < u < r + .006 and t - .006 < v < b + .006):
        return None
    cold = kind == "class"
    band = (46, 110, 189) if cold else (38, 139, 90)
    # At arm's length the gauge covers more screen pixels than the atlas
    # provides. Integrate the printed scale over each texel before compression.
    dx, dy = 2 * (u - l) / (r - l) - 1, 2 * (v - t) / (b - t) - 1
    samples = (0.125, 0.375, 0.625, 0.875) if pixel else (0,)
    width = 2 * pixel / (r - l)
    result = (0.0, 0.0, 0.0)
    for j in samples:
        for i in samples:
            x, y = dx + i * width, dy + j * width
            ink = _porcelain_dial(x, y, cold, band, painted_hand=False)
            # Recessed rim and an off-axis reflection on the enamel.
            falloff = 1 - 0.24 * clamp01((math.hypot(x, y) - 0.61) * 3) - 0.08 * (x - y)
            glint = 9 * clamp01(1 - 6 * abs(y + .56 - .32 * x))
            result = v_add(result, v_add(v_scale(ink, falloff), (glint, glint, glint)))
    return v_scale(result, 1.0 / len(samples) ** 2)


def _station_serum(u: float, v: float, noise: float) -> tuple[float, float]:
    """Three independent sight glasses and one continuous curved lamp."""
    lane = int(4 * u)
    if lane == 3:
        x = clamp01((u - 0.77) / 0.21)
        # Narrow cast separators interrupt the lens at the two shoulders.
        end = clamp01(min(x, 1 - x) * 14)
        rib = 0.37 if 0.276 < abs(x - 0.5) < 0.30 else 1.0
        return 0.34 + 0.42 * (1 - v), (0.53 + 0.38 * math.sin(math.pi * v)) * end * rib

    x = clamp01(0.5 + (u - (lane + 0.5) / 4) / (2 * _SERUM_HALF_WIDTH))
    edge = abs(2 * x - 1)
    surface = (0.30, 0.135, 0.425)[lane] - 0.011 * edge ** 2
    highlight = clamp01(1 - abs(x - 0.24) * 9)
    # Fixed volumes, etched divisions on the right and a dark air pocket
    # above each curved meniscus. Keep marks broad enough to survive mips.
    if x > 0.64 and abs((v * 10 + 0.5) % 1 - 0.5) < 0.076:
        return 0.81, 0.74
    if abs(v - surface) < 0.014:
        return 1.0, 1.14 - edge * 0.26
    if v < surface:
        return 0.28, 0.05 + 0.25 * highlight
    depth = clamp01((v - surface) / (0.98 - surface))
    body = (1 - 0.82 * edge ** 2) * (1 - 0.42 * depth)
    return clamp01(0.17 + 0.24 * body + highlight * 0.62), 0.12 + body * (0.72 + 0.24 * noise) + 0.30 * highlight


# The diagonal is the reader's path on 19.6 by 14.8 units of glass.
# The remaining pin also supplies the blue lens on the lamp and shield.
_CHART_PINS = ((0.25, 0.31), (0.20, 0.676), (0.755, 0.351))


def _station_chart(u: float, v: float, noise: float) -> tuple[float, float]:
    """Frosted contour chart with three survey pins linked by a ruled route."""
    margin = min(u, v, 1 - u, 1 - v)
    if margin < 0.036:
        return 0.08, 0.17
    if margin < 0.051:
        return 0.58, 0.92
    pins = _CHART_PINS
    for px, py in pins:
        distance = math.hypot(u - px, (v - py) * 0.75)
        if distance < 0.025 or 0.043 < distance < 0.059:
            return 1.0, 1.37
        if distance < 0.074:
            return 0.05, 0.25
    if any(_sd_seg(u, v, *a, *b) < 0.010 for a, b in zip(pins, pins[1:] + pins[:1])):
        return 0.90, 1.04
    river = abs(v - 0.34 - 0.30 * u - 0.085 * math.sin(9 * u + 0.4))
    if river < 0.030:
        return 0.06, 0.19
    if river < 0.043:
        return 0.67, 0.85
    # Broad hand-drawn hills keep their shapes when the map is seen at
    # grazing angles. Fine noise alone disappears into the blue ground.
    elevation = min(math.hypot(u - x, 0.74 * (v - y))
                    for x, y in ((0.14, 0.85), (0.47, 0.06), (0.98, 0.39))) + 0.075 * (noise - 0.5)
    shade = 0.42 + 0.16 * clamp01(margin * 5) + 0.08 * noise
    if (elevation * 14) % 1 < 0.21:
        return 0.62, shade * 1.28
    if (u * 8) % 1 < 0.07 or (v * 6) % 1 < 0.07:
        return 0.04, 0.36
    return 0.10, shade


def _flywheel_glass(x: float, y: float, grain: float) -> Vec3:
    """A violet six-vane rotor with one long white witness line on its outer scale."""
    radius = math.hypot(x, y)
    angle = math.atan2(y, x) + math.pi * 0.5
    worn = 0.79 + 0.28 * grain
    if radius > 0.92:
        return v_scale((113, 107, 121), worn * (0.86 - 0.36 * y))
    if radius > 0.75:
        if abs(angle) < 0.056:
            return 255, 233, 201
        tick = (angle * 36 / math.tau) % 1
        if tick < 0.33 and radius > 0.83:
            return 136, 105, 169
        return 26, 19, 36
    if radius < 0.39 or radius > 0.71:
        return v_scale((86, 55, 108), worn)
    swept = (angle * 6 / math.tau - radius * 0.85) % 1
    if swept < 0.41:
        return 21, 14, 31
    brightness = min(1, (1 - swept) * 2.45) * worn
    return v_scale((178, 91, 241), 0.28 + 0.68 * brightness)


def _press_collar(across: float, rise: float, cloud: float, grain: float) -> Vec3:
    """Half of a recessed violet annulus, in cabinet units from the closed seam."""
    r = math.hypot(across, rise)
    if r > 3.92:
        return 14, 13, 18
    angle = math.atan2(rise, across)
    # A thin rolled rim and four indexing lugs sit outside the luminous glass.
    if r > 3.53:
        lip = clamp01(1 - abs(r - 3.74) / 0.14)
        rim = 27 + 23 * lip + 8 * cloud + 5 * grain
        if abs(math.cos(2 * angle)) < 0.22:
            return 107 + 14 * lip, 79 + 10 * lip, 44 + 18 * lip
        return rim, rim * 0.93, rim * 1.13
    if r > 2.41:
        glass = 0.6 + 0.31 * clamp01(1 - abs(r - 3.05) / 0.54) + 0.09 * cloud
        glint = 32 * clamp01(1 - abs(r - 3.30) / 0.12)
        return 170 * glass + glint, 77 * glass + glint, 245 * glass + glint
    if 1.55 < r < 2.2 and abs(math.sin(12 * angle)) < 0.24:
        # Fine stamped ticks around the central socket.
        return 67, 59, 79
    hub = max(abs(across), 0.5 * abs(across) + 0.866 * abs(rise))
    if 0.73 < hub < 1.23:
        value = 57 + 13 * math.cos(angle * 6) + 7 * grain
        return value, value * 0.87, value * 0.76
    return 16 + cloud * 9, 14 + cloud * 8, 21 + cloud * 14


def _kino_theatre(size: int) -> bytearray:
    """A deserted cinema seen from the aisle. Design in screen space before WaW stretches the square map image."""
    pixels = bytearray()
    for row in range(size):
        y = row / size
        for col in range(size):
            x = abs(col / size - .5)
            grain = _hash2(col, row)
            # Brass arches around a pool of projector light, with gathered velvet wings.
            radius = math.hypot(x * 1.65, max(.41 - y, 0))
            light = max(0, 1 - math.hypot(x * 2.9, (y - .43) * 2.2))
            r, g, b = 18 + light * 130, 29 + light * 138, 35 + light * 134
            if radius > .51:
                r, g, b = 13, 17, 20
                if .515 < radius < .584:
                    edge = int((radius - .515) * 150) % 4
                    r, g, b = (139, 98, 53) if edge == 1 else (51, 39, 32)
                elif .37 < x < .44 and .27 < y < .62:
                    glow = max(0, 1 - abs(x - .405) * 33) * max(0, 1 - abs(y - .44) * 6)
                    r, g, b = 22 + glow * 226, 22 + glow * 127, 21 + glow * 39
            elif x > .24 - (y - .50) ** 2 or y < .18 + .065 * abs(math.sin(x * 22)):
                fold = (.55 + .44 * math.cos(255 * x + 17 * y * y)) * (1 - y)
                r, g, b = 44 + 122 * fold, 12 + 24 * fold, 18 + 13 * fold
            elif y < .32 or y > .59 or x > .18:
                r, g, b = r * .33, g * .36, b * .38
            if y > .64:
                # Steps and rows of seats in perspective.
                depth = (y - .64) * 3
                r, g, b = 41 - 22 * depth, 38 - 22 * depth, 34 - 16 * depth
                if y < .70:
                    r, g, b = (106, 78, 48) if int(y * 200) % 4 == 0 else (18, 16, 15)
                for index in range(5):
                    top = .699 + .025 * index + .009 * index ** 2
                    width = .034 + .014 * index
                    if x < width * 1.5:
                        continue
                    offset = (x / width) % 1 - .5
                    lip = top + width * offset ** 2
                    if y >= lip:
                        r, g, b = (92, 55, 41) if y < lip + .005 else (22, 13, 15)
            # The light shaft and suspended dust break the symmetry.
            beam = max(0, 1 - abs(col / size - .31 - y * .42) / (.016 + .28 * y))
            haze = beam * max(0, 1 - y * 1.65) * (110 if grain < .993 else 390)
            shade = max(.18, 1 - x * x * 2 - (y - .47) ** 2)
            for channel in (r, g, b):
                pixels.append(min(255, max(0, int((channel + haze) * shade + 12 * grain - 6))))
            pixels.append(255)
    return pixels


def generate_material_textures(spec: MaterialSpec, tex_dir: Path, size: int = DEFAULT_TEX_SIZE) -> dict[str, str]:
    """Generate deterministic 32-bit TGA textures for one material; return relative asset paths."""
    if spec.material_type == "2d":
        stem = spec.name.removeprefix("mtl_")
        c_file = tex_dir / f"{stem}_c.tga"
        if spec.name in KINO_MATERIALS:
            side = min(size, 256) if spec.name.startswith("menu_map_") else size
            write_tga_rgba(c_file, side, side, _kino_theatre(side))
        else:
            icon_size = min(size, 64)
            write_tga_rgba(c_file, icon_size, icon_size, _render_hud_icon_64(spec, size=icon_size))
        return {"colorMap": f"texture_assets\\\\{ASSET_SUBDIR}\\\\{c_file.name}"}

    color_buf = bytearray(size * size * 4)
    spec_buf = bytearray(size * size * 4)
    gloss_buf = bytearray(size * size * 4)
    hmap = [0.5] * (size * size)

    br, bg, bb = spec.base_rgb
    ar, ag, ab = spec.accent_rgb
    sr, sg, sb = spec.spec_rgb
    gl = spec.gloss
    style = spec.style
    family = spec.name.split("_")[2] if spec.name.startswith(
        ("mtl_bz_acid_glow", "mtl_bz_cryo_glow", "mtl_bz_xbow_glow")) else None
    tier = 2 if spec.name.endswith("_pap2") else 1 if spec.name.endswith("_pap1") else 0

    fbm_a = _get_tile_fbm(size, 1)
    fbm_b = _get_tile_fbm(size, 2)
    fbm_c = _get_tile_fbm(size, 3)
    inv_size = 1.0 / size

    for y in range(size):
        v = y * inv_size
        row_off = y * size
        for x in range(size):
            u = x * inv_size
            idx = row_off + x
            na = fbm_a[idx]          # smooth [0, 1] organic mottling
            nb = fbm_b[idx]          # secondary organic noise
            nc = fbm_c[idx]          # tertiary wear mask
            n_fine = _hash2(x, y) - 0.5
            mix = 0.0
            shade = 1.0
            h = 0.5 + (na - 0.5) * 0.14 + n_fine * 0.04
            spec_mult = 1.0

            if family:
                if u >= 0.5:
                    rgb = _instrument_pixel((u - 0.75) / 0.22, (v % 0.5 - 0.25) / 0.22,
                                            family, tier, v >= 0.5, spec.base_rgb)
                    light = 0.99 + (na - 0.5) * 0.15 + n_fine * 0.10
                    off = idx * 4
                    color_buf[off:off + 4] = bytes([clamp255(c * light) for c in rgb] + [255])
                    continue
                u = clamp01((u - 0.03) / 0.44)

            if style == "wintertarnung":
                # Coherent hand-brushed 1945 Wintertarnung whitewash (~30% chalky wash streaks over Panzergrau steel! A9/S8)
                bx = (x // 2) % size
                by = (y * 2) % size
                brush = fbm_b[by * size + bx]
                edge_d = min(u, 1.0 - u, v, 1.0 - v)
                wash_field = na * 0.52 + brush * 0.48
                if wash_field > 0.46:
                    wash = clamp01((wash_field - 0.46) * 4.4) * (0.80 + 0.20 * nc)
                else:
                    wash = 0.0
                # Edge scuffing / worn gunmetal scratches along panel edges
                edge_chip = 1.0 if (edge_d < 0.045 and nb > 0.46) else 0.0
                scratch = 1.0 if (nb > 0.76 and abs(na - 0.50) < 0.045) else 0.0
                mix = clamp01(wash * 0.94 + edge_chip * 0.45 + scratch * 0.30)
                shade = 0.90 + 0.20 * nc
                h = 0.48 + wash * 0.16 + (na - 0.5) * 0.10 + n_fine * 0.04
                spec_mult = (0.50 if wash > 0.45 else 1.04) + scratch * 0.22
            elif style == "acid_tank_enamel":
                if v >= 0.74 and u < 0.31:
                    # Dark mottled Bakelite, polished along the length by wear.
                    br, bg, bb = (45, 33, 24)
                    ar, ag, ab = (81, 63, 45)
                    grain = fbm_b[((y // 4) % size) * size + x]
                    mix = clamp01(0.16 + (grain - 0.5) * 0.46)
                    shade = 0.88 + 0.23 * na
                    h = 0.51 + (grain - 0.5) * 0.10
                    spec_mult = 0.53
                else:
                    br, bg, bb = spec.base_rgb
                    grime = clamp01((0.46 - na) * 2.2)
                    streak = fbm_c[((y // 3) % size) * size + x]
                    sleeve_v = v / 0.72
                    # U spans the 6.8u sleeve, V spans its 13.82u circumference.
                    du_w = abs(u - 0.61) * 6.8
                    dv_w = abs(sleeve_v - 0.464) * 13.82
                    in_cross = (du_w < 0.12 and dv_w < 0.36) or (dv_w < 0.12 and du_w < 0.36)
                    mark_a = 1.0 if in_cross else _sample_aetzend_alpha(u, sleeve_v, inv_size)
                    chip_f = clamp01(0.86 + (na - 0.35) * 0.40)
                    ar, ag, ab = (100, 133, 84) if in_cross else spec.accent_rgb
                    if mark_a > 0.05:
                        mix = mark_a * 0.96 * chip_f
                        shade = 1.04 + 0.06 * nb
                        h = 0.64
                        spec_mult = 0.70
                    else:
                        mix = clamp01(0.06 + (streak - 0.5) * 0.14)
                        shade = 0.86 + 0.24 * na - grime * 0.16
                        h = 0.52 - grime * 0.08 + n_fine * 0.04
                        spec_mult = 0.84 - grime * 0.20
            elif style == "cryo_brushed_whitewash":
                # Layer thin brush streaks over broad worn patches of whitewash.
                brush = fbm_b[((y * 6) % size) * size + x // 2]
                wash_field = 0.50 * na + 0.32 * brush + 0.18 * nc
                chip = clamp01((nc - 0.62) * 8.0) * clamp01((nb - 0.47) * 6.0)
                chalk = clamp01((wash_field - 0.515) * 22.0) * (1.0 - 0.78 * chip)
                abrasion = clamp01((nb - 0.60) * 5.0) * clamp01(1.0 - abs(brush - 0.53) * 28.0)
                mix = clamp01(0.05 + chalk * 0.88 + abrasion * 0.19)
                shade = 0.94 + 0.13 * nc
                h = 0.48 + chalk * 0.08 - abrasion * 0.035 + n_fine * 0.045
                spec_mult = 1.0 - 0.45 * chalk + abrasion * 0.22
            elif style == "cryo_stamped_steel":
                grain = fbm_b[((y * 9) % size) * size + x // 2]
                scuff = clamp01((nc - 0.48) * 4.0) * clamp01(1.0 - abs(grain - 0.58) * 19.0)
                mix = clamp01(0.11 + (na - 0.5) * 0.17 + scuff * 0.73)
                shade = 0.87 + 0.21 * nb
                h = 0.51 + 0.07 * (grain - 0.5) - 0.045 * scuff + n_fine * 0.035
                spec_mult = 0.84 + 0.36 * scuff
                if v > 0.59:
                    # A recessed rectangular pressing, with paint rubbed off its rim and rivet heads.
                    px, py = abs(u - 0.50), abs((v - 0.62) / 0.33 - 0.50)
                    edge = max(px - 0.34, py - 0.31, (px + py - 0.61) * 0.71)
                    lip = clamp01(1.0 - abs(edge) * 48.0)
                    recess = clamp01(-edge * 34.0)
                    rivet = clamp01(1.0 - math.hypot(px - 0.405, py - 0.38) * 33.0)
                    mix = clamp01(mix + lip * (0.34 + 0.24 * nc) + 0.70 * rivet)
                    shade *= 1.0 - 0.15 * recess
                    h += 0.09 * lip - 0.12 * recess + 0.12 * rivet
                    spec_mult += 0.24 * lip + 0.35 * rivet
            elif style == "acid_enamel":
                # Olivgruen chemical reagent tank w/ world-aspect-corrected circular Gruenkreuz + strap-free axial SDF "AETZEND" (A8/S8/G9!)
                grime = clamp01((0.46 - na) * 2.2)
                streak = fbm_c[((y // 3) % size) * size + x]
                # Tank circumference = 2*pi*1.28 = 8.04u per U, length = 12.5u per V -> scale (du*8.04, dv*12.5) for true circular emblem!
                # Primary Gruenkreuz in foreground top-outboard bay (u=0.19, v=0.20 -> x=3.3u, clear of x=1.65 strap!) + secondary outer flank (0.90, 0.48)
                in_cross = False
                cross_ring = False
                for cu, cv in ((0.19, 0.20), (0.90, 0.48)):
                    du_w = abs(u - cu) * 8.04
                    dv_w = abs(v - cv) * 12.50
                    if (du_w < 0.13 and dv_w < 0.46) or (dv_w < 0.13 and du_w < 0.46):
                        in_cross = True
                    if abs(math.hypot(du_w, dv_w) - 0.56) < 0.09:
                        cross_ring = True
                # Axial SDF "AETZEND" lettering running along strap-free central top bay (v=0.30..0.72, u=0.09..0.26)
                txt_a = _sample_aetzend_alpha(u, v, inv_size)
                mark_a = max(txt_a, 1.0 if (in_cross or cross_ring) else 0.0)
                chip_f = clamp01(0.86 + (na - 0.35) * 0.40)
                if mark_a > 0.05:
                    mix = mark_a * 0.96 * chip_f
                    shade = 1.04 + 0.06 * nb
                    h = 0.64
                    spec_mult = 0.70
                else:
                    br, bg, bb = spec.base_rgb
                    grime = clamp01((0.46 - na) * 2.2)
                    streak = fbm_c[((y // 3) % size) * size + x]
                    sleeve_v = v / 0.72
                    # U spans the 6.8u sleeve, V spans its 13.82u circumference.
                    du_w = abs(u - 0.61) * 6.8
                    dv_w = abs(sleeve_v - 0.464) * 13.82
                    in_cross = (du_w < 0.12 and dv_w < 0.36) or (dv_w < 0.12 and du_w < 0.36)
                    mark_a = 1.0 if in_cross else _sample_aetzend_alpha(u, sleeve_v, inv_size)
                    chip_f = clamp01(0.86 + (na - 0.35) * 0.40)
                    ar, ag, ab = (100, 133, 84) if in_cross else spec.accent_rgb
                    if mark_a > 0.05:
                        mix = mark_a * 0.96 * chip_f
                        shade = 1.04 + 0.06 * nb
                        h = 0.64
                        spec_mult = 0.70
                    else:
                        mix = clamp01(0.06 + (streak - 0.5) * 0.14)
                        shade = 0.86 + 0.24 * na - grime * 0.16
                        h = 0.52 - grime * 0.08 + n_fine * 0.04
                        spec_mult = 0.84 - grime * 0.20
            elif style == "olivgruen_enamel":
                # Authentic weathered 1945 Wehrmacht Olivgruen enamel w/ chipped steel edge highlights & oil patina
                grime = clamp01((0.46 - na) * 2.0)
                edge_d = min(u, 1.0 - u, v, 1.0 - v)
                edge_wear = clamp01((0.042 - edge_d) / 0.042) * clamp01((nb - 0.30) * 2.4)
                chip = clamp01((nb - 0.74) * 4.2) * (0.5 + 0.5 * nc)
                streak = fbm_c[((y // 3) % size) * size + x]
                mix = clamp01(0.14 + chip * 0.65 + edge_wear * 0.68 + (streak - 0.5) * 0.18)
                shade = 0.88 + 0.22 * na - grime * 0.16 + edge_wear * 0.14
                h = 0.52 - grime * 0.08 - chip * 0.18 + n_fine * 0.04
                spec_mult = 0.82 - grime * 0.20 + (chip + edge_wear) * 0.34
            elif style == "xbow_workshop_steel":
                brush = fbm_b[(y // 4) * size + x]
                scratch = clamp01((brush - 0.66) * 3.6) * clamp01((nb - 0.39) * 1.8)
                h = 0.51 + (brush - 0.5) * 0.16 + n_fine * 0.035
                br, bg, bb = spec.base_rgb
                ar, ag, ab = spec.accent_rgb
                if u >= 0.79 and v >= 0.85:
                    lip = max(clamp01(1.0 - abs(v - edge) / 0.0035) for edge in (0.862, 0.867, 0.885))
                    knurl = (math.sin(u * math.tau * 145.0) * 0.5 + 0.5) * lip
                    mix = 0.46 * lip + 0.30 * knurl
                    shade = 0.54 + 0.16 * na + 0.63 * lip
                    spec_mult = 0.34 + 0.33 * lip
                elif u < 0.78 and 0.744 <= v <= 0.88:
                    # Stamped receiver web, including its raised rails and the shop proof.
                    along, rise = (u - 0.028) / 0.72, (v - 0.754) / 0.122
                    rib = clamp01(1.0 - min(abs(rise - 0.12), abs(rise - 0.87)) / 0.075)
                    proof = _sample_935_stencil_alpha((along - 0.54) / 0.22, rise, inv_size)
                    chip = clamp01((nc - 0.51) * 4.2)
                    mix = clamp01(rib * (0.38 + 0.52 * chip) + 0.56 * proof + 0.13 * scratch)
                    shade = 0.77 + 0.27 * na + rib * 0.18
                    h += 0.15 * rib - 0.18 * proof
                    spec_mult = 0.53 + 0.31 * rib
                elif u < 0.28 and v > 0.88:
                    # Blued buttplate with parallel checkering and two flush screw heads.
                    across, rise = (u - 0.14) / 0.103, (v - 0.879) / 0.10
                    dy = (rise - (0.81 if rise > 0.5 else 0.19)) * 2.6
                    screw_radius = math.hypot(across * 0.72, dy)
                    slot = abs(across - 0.65 * dy) < 0.06
                    if screw_radius < 0.19:
                        mix = 0.08 if slot else 0.79
                        shade = 0.75 + 0.23 * na
                        h = 0.38 if slot else 0.61
                    else:
                        tread = clamp01(1.0 - abs(math.remainder(rise * 23.0, 1.0)) * 5.0)
                        edge = clamp01((abs(across) - 0.47) * 2.2)
                        mix = 0.15 + 0.22 * tread + 0.32 * edge * scratch
                        shade = 0.71 + 0.21 * na
                        h += 0.08 * tread
                    spec_mult = 0.55 + mix * 0.30
                elif 0.44 < u < 0.75 and v > 0.88:
                    # Neutral waxed string and fine diagonal serving.
                    br, bg, bb = 92, 86, 74
                    ar, ag, ab = 151, 145, 129
                    twist = math.sin(math.tau * (v * 197.0 - u * 16.0))
                    mix = 0.30 + 0.24 * twist
                    shade = 0.91 + 0.13 * na
                    spec_mult = 0.26
                else:
                    mix = clamp01(0.14 + 0.42 * scratch + (nc - 0.5) * 0.25)
                    shade = 0.76 + 0.33 * na
                    spec_mult = 0.64 + 0.24 * scratch
            elif style == "room_glass":
                br, bg, bb = _room_glass(u, v, na, nc)
            elif style == "vend_glass":
                br, bg, bb = _vend_glass(u, v, na, nc)
            elif style == "field_casting":
                if spec.name == "mtl_bz_companion_steel" and v < 0.5:
                    (br, bg, bb), h, spec_mult = _pack_straps(u, v, na, n_fine)
                elif spec.name == "mtl_bz_companion_steel" and u > 0.5 and v > 0.84:
                    (br, bg, bb), h, spec_mult = _pack_hardware(u, v, na, n_fine)
                elif spec.name == "mtl_bz_kiosk_frame" and 414 <= 512 * u < 492 and 345 <= 512 * v < 378:
                    (br, bg, bb), h, spec_mult = _drawer_paint(u, v, nb, n_fine)
                elif spec.name == "mtl_bz_kiosk_frame" and 344 <= 512 * u < 489 and 380 <= 512 * v < 425:
                    (br, bg, bb), h, spec_mult = _cabinet_marks(u, v, nc)
                else:
                    (br, bg, bb), h, spec_mult = _field_surface(u, v, na, nb, nc, n_fine, inv_size)
            elif style == "panel_metal":
                # Weathered cast-iron / Panzergrau armor plate w/ baked edge wear, recessed perimeter seam & rivets (F13/O11)
                streak = fbm_b[((y // 4) % size) * size + x]
                wear = clamp01((nc - 0.62) * 2.6)
                edge_d = min(u, 1.0 - u, v, 1.0 - v)
                seam = edge_d < 0.009
                bevel_hi = (0.009 <= edge_d < 0.026) and (nb > 0.34)
                rivet_hit = False
                if 0.028 < edge_d < 0.062:
                    for rv in (0.08, 0.25, 0.50, 0.75, 0.92):
                        if math.hypot(u - rv, v - 0.044) < 0.013 or math.hypot(u - rv, v - 0.956) < 0.013:
                            rivet_hit = True
                            break
                        if math.hypot(u - 0.044, v - rv) < 0.013 or math.hypot(u - 0.956, v - rv) < 0.013:
                            rivet_hit = True
                            break
                if seam:
                    mix = 0.0
                    shade = 0.46
                    h = 0.14
                    spec_mult = 0.32
                elif rivet_hit:
                    mix = 0.78
                    shade = 1.14
                    h = 0.92
                    spec_mult = 1.20
                elif bevel_hi:
                    mix = 0.58 + 0.25 * nc
                    shade = 1.08
                    h = 0.70
                    spec_mult = 1.12
                else:
                    mix = clamp01(0.10 + wear * 0.58 + (streak - 0.5) * 0.20)
                    shade = 0.84 + 0.28 * na
                    h = 0.50 + (na - 0.5) * 0.22 + (nb - 0.5) * 0.12 + n_fine * 0.05
                    spec_mult = 0.86 + wear * 0.30
            elif style == "forged_iron":
                # Dark forged parkerized cast iron with hammered micro-pitting & crisp burnished edge wear
                edge_d = min(u, 1.0 - u, v, 1.0 - v)
                edge_hi = clamp01((0.032 - edge_d) / 0.032) * clamp01((nb - 0.35) * 2.5)
                pit = (na - 0.5) * 0.34 + (nb - 0.5) * 0.20
                burnish = clamp01((nc - 0.58) * 2.5)
                mix = clamp01(0.12 + burnish * 0.56 + edge_hi * 0.52)
                shade = 0.86 + 0.26 * na + edge_hi * 0.16
                h = 0.50 + pit + n_fine * 0.06
                spec_mult = 0.88 + burnish * 0.32 + edge_hi * 0.24
            elif style == "kiosk_plate_935":
                # Heavy riveted steel faceplate with smooth vector SDF 1945 DIN stenciled "935" & crisp upward wing bar (A5/S5/G2/F4/O9!)
                edge_d = min(u, 1.0 - u, v, 1.0 - v)
                border = edge_d < 0.042
                bevel_lip = (0.042 <= edge_d < 0.058)
                rivet = (
                    math.hypot(u - 0.08, v - 0.10) < 0.024
                    or math.hypot(u - 0.92, v - 0.10) < 0.024
                    or math.hypot(u - 0.08, v - 0.90) < 0.024
                    or math.hypot(u - 0.92, v - 0.90) < 0.024
                )
                stencil_a = _sample_935_stencil_alpha(u, v, inv_size)
                # Crisp split horizontal divider bar below "935" (zero curved frown bar! O9/F27)
                bar_a = 1.0 if ((0.81 <= v <= 0.855) and (0.18 <= u <= 0.82) and abs(u - 0.50) > 0.03) else 0.0
                if border:
                    mix = 0.0
                    shade = 0.54 + 0.14 * na
                    h = 0.24
                    spec_mult = 0.55
                elif bevel_lip:
                    mix = 0.35
                    shade = 1.06
                    h = 0.72
                    spec_mult = 1.08
                elif rivet:
                    mix = 0.55
                    shade = 1.14
                    h = 0.92
                    spec_mult = 1.18
                elif stencil_a > 0.04 or bar_a > 0.04:
                    # Weathered stenciled paint w/ subtle organic chipping & crisp embossed edge height!
                    cov = max(stencil_a, bar_a * 0.72)
                    chip_f = clamp01(0.78 + (na - 0.32) * 0.55)
                    mix = cov * 0.90 * chip_f
                    shade = 0.98 + 0.08 * nb
                    h = 0.52 + cov * 0.24
                    spec_mult = 0.86 + cov * 0.20
                else:
                    mix = clamp01(0.06 + max(0.0, nc - 0.62) * 0.36)
                    shade = 0.84 + 0.24 * na
                    h = 0.50 + (na - 0.5) * 0.18 + n_fine * 0.04
                    spec_mult = 0.92
            elif style == "boomerang_brushed_steel":
                # The blade UVs put the grinding marks along the span.
                grain = fbm_b[(y // 7) * size + x]
                hairline = _hash2(x, y // max(1, size // 12)) - 0.5
                wear = clamp01((0.13 - min(u, 1.0 - u)) * 8.0)
                oxide = clamp01((0.48 - nc) * 2.8)
                mix = clamp01(0.13 + wear * 0.48 + (grain - 0.5) * 0.32)
                shade = 0.91 + grain * 0.12 + hairline * 0.09 - oxide * 0.17
                shade *= 0.56 + 0.44 * clamp01((v - 0.06) / 0.07)
                h = 0.50 + (grain - 0.5) * 0.12 + hairline * 0.045 + n_fine * 0.015
                spec_mult = 0.96 + wear * 0.14 - oxide * 0.25
            elif style == "boomerang_bronze":
                # Dark, turned bronze below the seam, with a brighter ID band above it.
                turning = math.sin(v * math.tau * 43.0) * 0.5 + 0.5
                patina = clamp01((0.56 - nb) * 2.5)
                band = clamp01((v - 0.53) / 0.10)
                mix = clamp01(0.35 * turning + 0.82 * band - patina * 0.22)
                shade = 0.86 + turning * 0.12 - patina * 0.20 + band * 0.13
                h = 0.50 + (turning - 0.5) * 0.06 + (nb - 0.5) * 0.12
                spec_mult = 0.96 - patina * 0.28
                ar, ag, ab = spec.accent_rgb
                if band > 0.9:
                    # Chipped yellow identification paint on the wrapped blade only.
                    ar, ag, ab = (215, 158, 48)
                    mix = 0.94 - 0.66 * clamp01((0.34 - nc) * 10)
                    spec_mult *= 0.58
            elif style == "boomerang_crimson":
                mix = 0.20 + na * 0.18
                shade = 0.80 + nb * 0.09
            elif style == "brushed_metal":
                # Anisotropic fine brushed gunmetal / WWII propeller steel / weathered brass
                bx = (x // 8) % size
                streak = fbm_b[y * size + bx]
                fine_line = fbm_c[y * size + ((x // 4) % size)]
                patina = clamp01((0.48 - na) * 1.9)
                mix = clamp01(0.14 + (streak - 0.5) * 0.36 + patina * 0.32)
                shade = 0.84 + 0.26 * streak - patina * 0.18
                h = 0.50 + (fine_line - 0.5) * 0.22 + (streak - 0.5) * 0.14 + n_fine * 0.04
                spec_mult = 1.08 - patina * 0.32
                if spec.name == "mtl_bz_kiosk_brass":
                    # Burnished ridges break through oxidised, lathe-cut brass.
                    bright = clamp01((fine_line - 0.46) * 5 + n_fine * 0.4)
                    shade *= 1.12 + 0.26 * bright - 0.35 * patina
                    spec_mult *= 0.78 + 0.38 * bright
                    h += 0.055 * bright
            elif style == "war_club_charred_ash":
                # Long, irregular ash fibers run with the shaft, with soot in the open grain.
                warp = int((na - 0.5) * size * 0.11)
                grain_x = (x * 5 + warp) % size
                fiber = fbm_b[(y // 5) * size + grain_x]
                fine = fbm_c[(y // 7) * size + ((grain_x * 3) % size)]
                char = clamp01((0.59 - fiber) * 3.2 + (0.51 - nc) * 0.72)
                pore = clamp01((0.46 - fine) * 4.4)
                mix = clamp01(0.12 + 0.55 * char + 0.22 * pore)
                shade = 0.91 + fiber * 0.19 - pore * 0.18
                h = 0.53 + (fiber - 0.5) * 0.24 - pore * 0.14 + n_fine * 0.022
                spec_mult = 0.97 - char * 0.36 - pore * 0.20
            elif style == "xbow_oiled_walnut":
                # Broad, slightly wavy heartwood stripes with narrow, open pores
                # following the long grain along V. The top of the comb is polished.
                wander = math.sin(v * math.tau) * 0.024 + (na - 0.5) * 0.066
                column = int((u + wander) * size) % size
                stripe = fbm_b[(y // 10) * size + (column * 3) % size]
                fine_grain = fbm_c[(y // 7) * size + (column * 6) % size]
                pore = clamp01((0.52 - fine_grain) * 4.8)
                figuring = 0.5 + 0.5 * math.sin((u + wander) * math.tau * 9.0)
                polish = clamp01(1.0 - abs(u - 0.565) * 7.0) * clamp01((stripe - 0.36) * 3.0)
                mix = clamp01(0.12 + 0.45 * stripe + 0.11 * figuring + 0.23 * pore - 0.16 * polish)
                shade = 0.83 + 0.22 * (1.0 - stripe) - 0.12 * pore + 0.085 * polish
                h = 0.54 + (figuring - 0.5) * 0.08 - pore * 0.18 + n_fine * 0.027
                spec_mult = 0.78 + 0.21 * polish - 0.23 * pore
            elif style == "wood_grain":
                # Smooth oiled WWII walnut aligned LENGTHWISE along V (tapered prism axial coordinate! A10)
                wy = (y // 7) % size
                warp = int((na - 0.5) * size * 0.07)
                wx = (x + warp) % size
                fiber_hi = fbm_c[wy * size + wx]
                fiber_lo = fbm_b[(y // 11) % size * size + ((wx * 2) % size)]
                pore = 1.0 if (fiber_hi < 0.22 and n_fine < -0.25) else 0.0
                mix = clamp01(0.16 + fiber_lo * 0.44 + fiber_hi * 0.22 + pore * 0.14)
                shade = 0.84 + 0.28 * (1.0 - fiber_lo) - pore * 0.14
                h = 0.52 + (fiber_lo - 0.5) * 0.18 - pore * 0.14 + n_fine * 0.03
                spec_mult = 0.84 + (1.0 - fiber_lo) * 0.24 - pore * 0.22
            elif style == "field_scrip":
                # ADR-0014 field scrip atlas. u < 0.5: one note face (bu, v in [0, 1]) with a double ink
                # border, wavy guilloche bands, a ringed oval medallion around a stencilled "935", and
                # corner rosettes. u >= 0.5: stacked page edges, a dark line between every sheet.
                if u < 0.5:
                    bu = u * 2.0
                    ink = 0.0
                    edge_d = min(bu, 1.0 - bu, v, 1.0 - v)
                    if 0.035 < edge_d < 0.06 or 0.085 < edge_d < 0.10:
                        ink = 0.9
                    elif 0.06 <= edge_d <= 0.085:
                        # Guilloche band between the two border lines.
                        wave = math.sin((bu + v) * 90.0) * math.sin((bu - v) * 70.0)
                        ink = 0.55 if wave > 0.35 else 0.12
                    else:
                        ex = (bu - 0.5) / 0.22
                        ey = (v - 0.5) / 0.36
                        r = math.hypot(ex, ey)
                        if 0.92 < r < 1.0 or 1.06 < r < 1.10:
                            ink = 0.9
                        elif r <= 0.92:
                            # "935" inside the medallion, scaled into its box.
                            mu = 0.5 + (bu - 0.5) / 0.40
                            mv = 0.5 + (v - 0.5) / 0.62
                            ink = 0.85 * _sample_935_stencil_alpha(mu, mv, inv_size * 2.5)
                            if ink < 0.05:
                                ink = 0.10 + 0.08 * (math.sin(r * 60.0) > 0.6)
                        else:
                            # Fine diagonal intaglio hatching across the field, heavier toward the ends.
                            hatch = math.sin((bu * 1.6 - v) * 140.0) > 0.55
                            end_w = max(0.0, abs(bu - 0.5) - 0.28) * 2.6
                            ink = (0.22 + end_w * 0.5) if hatch else 0.04
                            for cu in (0.17, 0.83):
                                for cv in (0.22, 0.78):
                                    d = math.hypot((bu - cu) * 1.9, v - cv)
                                    if d < 0.085 and math.sin(d * 150.0) > 0.0:
                                        ink = 0.75
                    mix = clamp01(ink * (0.86 + 0.14 * na))
                    shade = 0.90 + 0.16 * na - 0.05 * nc
                    h = 0.50 + ink * 0.10 + n_fine * 0.03
                    spec_mult = 0.95 - ink * 0.25
                else:
                    sheets = 22.0
                    f = (v * sheets) % 1.0
                    gap = f < 0.18
                    mix = 0.62 if gap else clamp01(0.04 + (nb - 0.5) * 0.10)
                    shade = (0.70 if gap else 1.0) * (0.92 + 0.12 * na)
                    h = 0.30 if gap else 0.56 + n_fine * 0.03
                    spec_mult = 0.6 if gap else 0.9
            elif style == "leather":
                # Diagonal wrapped stitched leather strips w/ pebbled hide grain & dark stitch seams
                diag = (u * 5.0 + v * 5.0) % 1.0
                seam = diag < 0.065
                stitch = (0.09 < diag < 0.14) and (((u * 26.0 - v * 26.0) % 1.0) < 0.42)
                pebble = (nb - 0.5) * 0.32 + (nc - 0.5) * 0.18
                if math.hypot(u - 0.103, v - 0.103) < 0.018:
                    # Dark inset sampled by the rotor circles, even after mip filtering.
                    mix = 0.94
                    shade = 0.24
                    h = 0.20
                    spec_mult = 0.16
                elif seam:
                    mix = 0.88
                    shade = 0.55
                    h = 0.16
                    spec_mult = 0.35
                elif stitch:
                    mix = 0.12
                    shade = 1.12
                    h = 0.78
                    spec_mult = 0.75
                else:
                    mix = clamp01(0.28 + pebble + (na - 0.5) * 0.25)
                    shade = 0.84 + 0.24 * na
                    h = 0.56 + pebble * 0.45 + n_fine * 0.05
                    spec_mult = 0.86
            elif style == "club_pap_stitched_trim":
                # Sheet 13 PaP War Club trim atlas (one material slot): oxblood stitched leather grip for
                # u < 0.5 and the brushed brass shaft ring for u >= 0.5. Faces map into one half each.
                if u < 0.5:
                    br, bg, bb = 86, 35, 31
                    ar, ag, ab = 135, 85, 64
                    lu = (u - 0.02) / 0.46
                    wrap = (lu + 4.0 * v) % 1.0
                    seam = clamp01((0.046 - min(wrap, 1.0 - wrap)) / 0.025)
                    thread_phase = (lu * 31.0 - (wrap - 0.13) * 3.0) % 1.0
                    stitch = clamp01((0.055 - abs(wrap - 0.13)) / 0.024)
                    stitch *= clamp01((0.36 - abs(thread_phase - 0.5)) / 0.12)
                    pebble = fbm_c[((y * 11) % size) * size + (x * 11) % size]
                    wear = clamp01((nb - 0.47) * 1.4)
                    mix = clamp01(0.30 * wear + 0.66 * stitch)
                    shade = 0.84 + 0.34 * na + (pebble - 0.5) * 0.32 - 0.62 * seam
                    h = 0.53 + (pebble - 0.5) * 0.25 - 0.26 * seam + 0.19 * stitch
                    spec_mult = 0.65 + 0.50 * wear - 0.32 * seam
                else:
                    br, bg, bb = 172, 136, 66
                    ar, ag, ab = 108, 82, 36
                    streak = fbm_b[y * size + ((x // 8) % size)]
                    patina = clamp01((0.48 - na) * 1.9)
                    edge = min(v, 1.0 - v)
                    groove = clamp01((0.037 - abs(edge - 0.20)) / 0.018)
                    cell = ((u - 0.52) / 0.46 * 24.0) % 1.0
                    chevron = 0.34 + 0.53 * abs(cell - 0.5)
                    stamp = clamp01((0.036 - abs(v - chevron)) / 0.018)
                    recess = max(groove, stamp * 0.68)
                    mix = clamp01(0.12 + (streak - 0.5) * 0.34 + patina * 0.30 + recess * 0.58)
                    shade = 0.90 + 0.21 * streak - patina * 0.19 - recess * 0.23
                    h = 0.53 + (streak - 0.5) * 0.12 + n_fine * 0.03 - recess * 0.25
                    spec_mult = 1.72 - patina * 0.51 - recess * 0.72
            elif style == "war_club_hammered_iron":
                peen_row = ((y * 7) % size) * size
                peen_x = (x * 7) % size
                peen = fbm_a[peen_row + peen_x]
                peen_lip = fbm_a[peen_row + ((peen_x + size // 35) % size)]
                pit = clamp01((0.54 - peen) * 3.4)
                lip = clamp01((peen_lip - peen) * 4.5) * (0.46 + 0.54 * pit)
                soot = clamp01((0.49 - nc) * 1.8)
                edge = min(u, 1.0 - u)
                worn_edge = clamp01(1.0 - edge * 40.0) * clamp01((nb - 0.28) * 2.9)
                mix = clamp01(0.10 + lip * 0.48 + worn_edge * 0.50)
                shade = 0.98 - 0.26 * pit - 0.22 * soot + (nb - 0.5) * 0.19
                h = 0.58 - pit * 0.25 + lip * 0.18 + n_fine * 0.023
                spec_mult = 0.91 + lip * 0.30 + worn_edge * 0.35 - pit * 0.24
            elif style == "corroded_metal":
                # Hammered blackened WWII trench-mace iron w/ organic peen dimples & burnished high ridges
                dimple = fbm_a[((y * 2) % size) * size + ((x * 2) % size)]
                ridge = clamp01((dimple - 0.58) * 2.8)
                soot = clamp01((0.40 - nb) * 2.4)
                mix = clamp01(0.14 + ridge * 0.62)
                shade = 0.78 + 0.34 * dimple - soot * 0.26
                h = 0.48 + (dimple - 0.5) * 0.42 - soot * 0.12 + n_fine * 0.05
                spec_mult = 0.90 + ridge * 0.36 - soot * 0.32
            elif style == "club_pap_satin_steel":
                # Compensate for the tall panel UVs so the pits stay round on the face.
                peen_y = (y * (29 if v >= 0.5 else 11)) % size
                peen_x = (x * 6) % size
                peen = fbm_b[peen_y * size + peen_x]
                lip = fbm_b[peen_y * size + (peen_x + size // 22) % size]
                pit = clamp01((0.45 - peen) * 4.6)
                burnish = clamp01((lip - peen) * 3.4) * pit
                oxide = clamp01((0.51 - nc) * 2.4)
                shade = 0.98 - 0.25 * pit - 0.14 * oxide + 0.33 * burnish + (na - 0.5) * 0.19
                h = 0.56 - 0.23 * pit + 0.10 * burnish + n_fine * 0.026
                spec_mult = 0.92 - 0.23 * oxide - 0.20 * pit + 0.05 * burnish
                if 0.57 < v < 0.945:
                    # Two fine parallel tracks per edge bend inwards over the shoulder.
                    edge = min(u, 1.0 - u)
                    track = 0.105 + 1.26 * max(0.0, v - 0.825)
                    d = min(abs(edge - track), abs(edge - track - 0.034))
                    etch = clamp01((0.010 - d) / 0.006)
                    mix = etch * (0.83 + 0.14 * nb)
                    h -= 0.14 * etch
                    spec_mult += 0.23 * etch
            elif style == "pap1_etched":
                # Interlocked stepped diamonds, with a recessed brass thread
                # and a raised lip of blued metal along the engraved channel.
                dx = abs((4 * u) % 1 - 0.5)
                dy = abs((4 * v) % 1 - 0.5)
                span = dx + dy
                outer = abs(span - 0.5)
                inner = abs(max(dx, dy) + 0.40 * min(dx, dy) - 0.275)
                rosette = abs(math.hypot(dx, dy) - 0.087)
                dist = min(outer, inner if min(dx, dy) > 0.045 else 1, rosette)
                line = clamp01((0.023 - dist) * 76)
                lip = clamp01(1 - abs(dist - 0.031) * 95)
                oxide = clamp01((0.48 - nc) * 4)
                mix = line * (0.94 - 0.49 * oxide)
                shade = 0.80 + 0.37 * nb + 0.36 * lip + 0.10 * line
                h += 0.10 * lip - 0.19 * line
                spec_mult = 0.74 + 0.35 * lip + 0.33 * line - 0.22 * oxide
            elif style == "pap2_crystalline":
                # Cut steel lozenges. Mirrored facets alternate across the
                # bevel to read as relief, even at the lower world-model mips.
                # Keep the same six cells as the tier-II UV layout.
                dx, dy = (u * 6) % 1 - 0.5, (v * 6) % 1 - 0.5
                radius = abs(dx) + abs(dy)
                inlay = clamp01((0.46 - radius) * 24)
                bevel = clamp01(1 - abs(radius - 0.415) * 20)
                edge = clamp01(1 - abs(abs(dx) - abs(dy)) * 32)
                face = dx if abs(dx) > abs(dy) else -dy
                silver = 0.22 + 0.15 * (face > 0) + 0.12 * (dy > dx)
                brushed = _hash2(x // 14, y) - 0.5
                mix = clamp01((silver * inlay + 0.55 * bevel + 0.19 * edge * inlay) * (0.80 + 0.33 * na))
                shade = 0.83 + 0.21 * nb + 0.17 * brushed
                h = 0.78 - 0.70 * min(radius, 0.46) + 0.11 * bevel + 0.02 * brushed
                spec_mult = 0.84 + 0.32 * bevel + 0.12 * edge * inlay + 0.12 * brushed
            elif style in ("kiosk_perks_serum", "kiosk_class_map"):
                serum = style == "kiosk_perks_serum"
                color = _station_dial("perks" if serum else "class", u, v, inv_size)
                if color is not None:
                    off = idx * 4
                    color_buf[off:off + 4] = bytes((*map(clamp255, color), 255))
                    continue
                if serum:
                    mix, shade = _station_serum(u, v, na)
                else:
                    mix, shade = _station_chart(u, v / _CHART_HEIGHT, na)
            elif style == "kiosk_arsenal_pegboard":
                if v > .535:
                    color = _bench_liner(u, v, na, n_fine)
                    off = idx * 4
                    color_buf[off:off + 4] = bytes((*map(clamp255, color), 255))
                    continue
                # A uniform lens strip separates the board and the liner.
                # The crank, hood, chevrons and drawer keys all sample here.
                if v > .43:
                    mix, shade = .46, .70
                else:
                    row = v / _PEGBOARD_HEIGHT
                    du = abs(u - 0.5) * 2.0
                    dv = abs(row - 0.5) * 2.0
                    vignette = clamp01(1.0 - (du * du * 0.56 + dv * dv * 0.62))
                    pu = ((u * 16.0) % 1.0) - 0.5
                    pv = ((row * 12.0) % 1.0) - 0.5
                    hole = math.hypot(pu * 1.84, pv) < 0.21
                    frame_shadow = du > 0.92 or dv > 0.90
                    if frame_shadow:
                        mix = 0.0
                        shade = 0.16
                    elif hole:
                        mix = 0.0
                        shade = 0.18 * (0.45 + 0.55 * vignette)
                    else:
                        mix = clamp01(0.10 + vignette * 0.36 + (na - 0.5) * 0.08)
                        # Scalloped light pools fall from the five shades along the hood.
                        pool = (0.5 + 0.5 * math.cos((u - 0.5) * math.tau * 5)) * (1 - row) ** 3
                        shade = min(0.72, 0.28 + 0.42 * vignette + 0.32 * pool)
            elif style == "kiosk_pap_slit":
                if u >= 0.5 and v > 0.65:
                    color = _flywheel_glass((u - 0.75) / 0.14, (v - 0.825) / 0.14, n_fine)
                    off = idx * 4
                    color_buf[off:off + 4] = bytes((*map(clamp255, color), 255))
                    continue
                if u >= 0.5 and v < 0.32:
                    color = _press_collar((v - 0.06) * 20, (u - 0.75) * 20, na, n_fine)
                    off = idx * 4
                    color_buf[off:off + 4] = bytes((*map(clamp255, color), 255))
                    continue
                if u >= 0.5:
                    # Subdued violet enamel reads in shadow without a second
                    # light source. Leave a gutter between the two atlas tiles.
                    ix = (u - 0.53) / 0.44
                    iy = 0.5 + (v - 0.5) / (2 * _PRESS_HALF_HEIGHT)
                    ink = _sample_935_stencil_alpha(ix, iy, inv_size / 0.44)
                    if 0.805 < iy < 0.85 and 0.04 < abs(ix - 0.5) < 0.34:
                        ink = 0.55
                    if 0.012 < min(ix, iy, 1 - ix, 1 - iy) < 0.029:
                        ink = 0.22
                    light = ink * (0.74 + 0.22 * na - 0.12 * iy)
                    off = idx * 4
                    color_buf[off:off + 4] = bytes((clamp255(12 + 126 * light), clamp255(10 + 90 * light),
                                                   clamp255(18 + 154 * light), 255))
                    continue
                u = clamp01((u - 0.025) / 0.45)
                du = abs(u - 0.5) * 2.0
                dv = abs(v - 0.5) * 2.0
                core_v = clamp01(1.0 - dv * 0.96)
                core_u = clamp01(1.0 - du * du * 0.55)
                arc = clamp01(0.5 + 0.5 * math.sin(u * math.tau * 5.0 + (na - 0.5) * 4.0))
                intensity = (core_v * core_v) * core_u
                mix = clamp01(intensity * (0.45 + 0.45 * arc))
                filament = clamp01(1 - abs(v - 0.50 + 0.08 * math.sin(u * math.tau * 3) + (nb - 0.5) * 0.48) * 22)
                mix = clamp01(mix + 0.62 * filament)
                shade = 0.18 + 0.74 * intensity + 0.37 * filament
            elif style == "club_pap_hot_winding":
                turn = (v * 18.0 - u) % 1.0
                wire = math.sin(math.pi * turn)
                gleam = clamp01(1.0 - abs(turn - 0.40) * 5.5)
                # The windings run hot between two dark terminal bands.
                end = min(v, 1.0 - v)
                heat = clamp01((end - 0.048) / 0.048)
                br, bg, bb = (cold + (hot - cold) * heat for cold, hot in zip((38, 29, 27), spec.base_rgb))
                mix = 0.26 * gleam * heat
                shade = 0.11 + heat * (0.71 * wire ** 1.2 + 0.12 * gleam) * (0.94 + 0.10 * nb)
                shade += (1.0 - heat) * (0.54 + 0.20 * nb)
                h = 0.27 + 0.55 * wire * heat
            elif style == "war_club_winding":
                # One UV wrap around the core advances the helix by one turn.
                turn = (v * 18.0 - u) % 1.0
                wire = math.sin(math.pi * turn)
                gleam = clamp01(1.0 - abs(turn - 0.37) * 5.5)
                mix = gleam * 0.40
                shade = (0.11 + 0.53 * wire ** 0.85 + 0.08 * gleam) * (0.91 + 0.15 * nb)
                h = 0.24 + 0.54 * wire
            elif style == "solenoid_coil":
                # Wound copper kinetic solenoid wire coils glowing deep forge red-orange between dark wire wraps!
                wrap = math.sin(v * math.tau * 18.0) * 0.5 + 0.5
                du = abs(u - 0.5) * 2.0
                edge_shadow = clamp01(1.0 - du * du * 0.55)
                if wrap < 0.32:
                    # Dark oxidized copper wire gap shadow
                    mix = 0.0
                    shade = 0.22 * edge_shadow
                else:
                    mix = clamp01((wrap - 0.32) * 1.15 * edge_shadow)
                    shade = (0.48 + 0.50 * wrap) * edge_shadow
            elif style == "portal_steel":
                # Machined index scale and two bevels around the meridian.
                pitch = abs(math.remainder(48 * u, 1.0))
                band = v * 24
                if 1 < band < 2 or 5 < band < 6:
                    mix, shade, h, spec_mult = 0.84, 1.40, 0.69, 1.16
                elif (2 < band < 3 or 4 < band < 5) and pitch < 0.08:
                    mix, shade, h = 0.76, 1.29, 0.30
                elif v > 0.25:
                    diamond = min(abs(math.remainder((u + v) * 24, 1)),
                                  abs(math.remainder((u - v) * 24, 1)))
                    mix = 0.24 + 0.20 * nb
                    shade = 0.60 + 0.36 * clamp01(diamond * 8)
                    h = 0.42 + 0.16 * clamp01(diamond * 5)
                else:
                    mix, shade = 0.17 + 0.44 * nc, 0.73 + 0.28 * na
            elif style == "portal_glow":
                # Dark amethyst planes around a hot internal fracture. Match
                # the eight facets of the mesh, including the 0/1 wrap.
                sector = u * 8
                cut = int(sector)
                t = sector - cut
                row = int(v * 4)
                plane = (cut * 3 + row * 2 + (t + (v * 4 % 1) > 1)) % 7
                facet = plane / 6
                seam = min(t, 1 - t, abs(t + (v * 4 % 1) - 1))
                edge = clamp01(1 - seam * 22)
                fracture = abs(na - 0.50) + 0.006 * (nb - 0.5)
                hot = clamp01(1 - fracture * 68) ** 2
                haze = clamp01(1 - fracture * 11) ** 2
                depth = clamp01(1 - abs(v - 0.46) * 2)
                mix = clamp01(0.08 * facet + 0.18 * edge + 0.16 * haze + 0.82 * hot)
                shade = 0.10 + 0.39 * facet + 0.17 * depth + 0.16 * edge + 0.42 * haze + 0.62 * hot
            elif style == "iff_atlas":
                # Dark backing behind the amber chevrons preserves contrast in the courtyard fog.
                # Lid trim occupies a separate strip, well away from the IFF and its mip bleed.
                if u < 0.5:
                    br, bg, bb = spec.base_rgb
                    ar, ag, ab = spec.accent_rgb
                    # Bright filament inside the amber lens. Keep both outside edges
                    # at workshop amber so the two bars remain legible through bloom.
                    edge = min(v, 1 - v)
                    mix = clamp01((edge - 0.07) * 4.9) * (0.94 + 0.06 * na)
                    shade = 0.90 + 0.10 * clamp01(edge * 28)
                elif u > 0.80:
                    br, bg, bb = _pack_trim(u, v, na, n_fine)
                    mix = 0.0
                    shade = 1.0
                else:
                    br, bg, bb = _relay_plate((u - 0.56) / 0.205, v, na, n_fine)
                    mix = 0.0
                    shade = 1.0
            elif style == "xbow_sodium_amber":
                # Worn sodium-amber enamel, with contact shading at each end of the charge.
                collar_edge = clamp01((abs(v - 0.739) - 0.036) * 75.0)
                abrasion = clamp01((nc - 0.52) * 4.0) * (0.35 + 0.65 * nb)
                mix = clamp01(0.14 + 0.21 * collar_edge + 0.18 * abrasion)
                shade = 0.77 + 0.13 * na - 0.12 * collar_edge
            elif style == "cryo_frost_slit":
                # Blue core with an opaque painted frost meniscus at the foot of the window.
                edge = clamp01(min(u, 1.0 - u) * 6.0)
                frost = clamp01((v - 0.78 + (na - 0.5) * 0.22) * 5.0)
                mix = 0.06 + 0.32 * frost + 0.12 * nb
                shade = (0.52 + 0.41 * edge) * (0.90 + 0.10 * nc)
            elif style in ("cryo_glow", "acid_glow", "amber_glow", "crimson_glow"):
                # Recessed armored sight-slit / glowing core w/ dark edge vignette (bloom-safe crimson cap <= 0.78! F12)
                du = abs(u - 0.5) * 2.0
                dv = abs(v - 0.5) * 2.0
                edge_v = clamp01(1.0 - max(du, dv) ** 3 * 0.58)
                if style == "crimson_glow":
                    mix = clamp01(0.18 + na * 0.28)
                    shade = 0.48 + 0.30 * edge_v
                else:
                    mix = clamp01(0.24 + na * 0.46 + (nb - 0.5) * 0.20)
                    shade = 0.56 + 0.44 * edge_v
            elif style in ("acid_stream", "acid_billow", "acid_drips", "acid_mist"):
                # Alpha-feathered 2D chemical stream/cloud/droplet sprites for FLAMETABLEFILE
                du = (u - 0.5) * 2.0
                dv = (v - 0.5) * 2.0
                r_dist = math.sqrt(du * du + dv * dv)
                if style == "acid_stream":
                    core = clamp01(1.0 - abs(dv) * 1.15)
                    streak = 0.65 + 0.35 * math.sin(u * math.tau * 5.0 + dv * 3.0)
                    alpha_f = (core * core) * clamp01(streak + (na - 0.5) * 0.30)
                    mix = clamp01(core * 0.85)
                elif style == "acid_billow":
                    radial = clamp01(1.0 - r_dist)
                    swirl = 0.6 + 0.4 * math.sin((u * 3.0 + v * 2.0) * math.tau + (na - 0.5) * 3.0)
                    alpha_f = (radial * radial) * swirl
                    mix = clamp01(radial * 0.90)
                elif style == "acid_drips":
                    radial = clamp01(1.0 - r_dist * 1.05)
                    drop = max(0.0, math.sin(u * math.tau * 4.0) * math.sin(v * math.tau * 4.0))
                    alpha_f = clamp01((radial * radial) * (0.45 + 0.75 * drop))
                    mix = clamp01(0.45 + 0.55 * drop)
                else:
                    radial = clamp01(1.0 - r_dist)
                    alpha_f = (radial * radial) * (0.42 + 0.22 * math.cos((u - v) * math.tau * 2.0))
                    mix = clamp01(radial * 0.65)
                r_c = clamp255(br * (1.0 - mix) + ar * mix)
                g_c = clamp255(bg * (1.0 - mix) + ag * mix)
                b_c = clamp255(bb * (1.0 - mix) + ab * mix)
                a_c = clamp255(alpha_f * 255.0)
                if spec.blend_func == "Add":
                    r_c = clamp255(r_c * alpha_f)
                    g_c = clamp255(g_c * alpha_f)
                    b_c = clamp255(b_c * alpha_f)
                off = idx * 4
                color_buf[off + 0] = r_c
                color_buf[off + 1] = g_c
                color_buf[off + 2] = b_c
                color_buf[off + 3] = a_c
                continue

            r = clamp255((br * (1.0 - mix) + ar * mix) * shade + n_fine * 7.0)
            g = clamp255((bg * (1.0 - mix) + ag * mix) * shade + n_fine * 7.0)
            b = clamp255((bb * (1.0 - mix) + ab * mix) * shade + n_fine * 7.0)
            if style == "wintertarnung":
                # Keep emitted Cryo Wintertarnung whitewash strictly <= 185 per NORTHSTAR_SPEC palette cap (S16!)
                r = min(r, 185)
                g = min(g, 185)
                b = min(b, 185)
            off = idx * 4
            color_buf[off + 0] = r
            color_buf[off + 1] = g
            color_buf[off + 2] = b
            color_buf[off + 3] = 255
            hmap[idx] = h

            # Enforce calibrated WaW specular pixel ceiling AFTER style multiplier (<=74 PaP, <=78 general! A13/S13)
            spec_cap = 74.0 if ("_pap1" in spec.name or "_pap2" in spec.name) else 78.0
            spec_buf[off + 0] = clamp255(min(spec_cap, sr * spec_mult))
            spec_buf[off + 1] = clamp255(min(spec_cap, sg * spec_mult))
            spec_buf[off + 2] = clamp255(min(spec_cap, sb * spec_mult))
            spec_buf[off + 3] = 255

            gv = clamp255(gl * spec_mult)
            gloss_buf[off + 0] = gv
            gloss_buf[off + 1] = gv
            gloss_buf[off + 2] = gv
            gloss_buf[off + 3] = 255

    stem = spec.name.removeprefix("mtl_")
    paths: dict[str, str] = {}
    c_file = tex_dir / f"{stem}_c.tga"
    write_tga_rgba(c_file, size, size, color_buf)
    paths["colorMap"] = f"texture_assets\\\\{ASSET_SUBDIR}\\\\{c_file.name}"

    if spec.material_type == "model phong":
        n_file = tex_dir / f"{stem}_n.tga"
        s_file = tex_dir / f"{stem}_s.tga"
        g_file = tex_dir / f"{stem}_g.tga"
        _height_to_normal_tga(n_file, size, hmap)
        write_tga_rgba(s_file, size, size, spec_buf)
        write_tga_rgba(g_file, size, size, gloss_buf)
        paths["normalMap"] = f"texture_assets\\\\{ASSET_SUBDIR}\\\\{n_file.name}"
        paths["specColorMap"] = f"texture_assets\\\\{ASSET_SUBDIR}\\\\{s_file.name}"
        paths["cosinePowerMap"] = f"texture_assets\\\\{ASSET_SUBDIR}\\\\{g_file.name}"

    return paths


# ---------------------------------------------------------------------------
# GDT Generator (material.gdf + xmodel.gdf)
# ---------------------------------------------------------------------------


def build_gdt_text(
    material_paths: dict[str, tuple[MaterialSpec, dict[str, str]]],
    xmodel_entries: Sequence[tuple[str, str, str]],
) -> str:
    """Build a valid WaW source_data/*.gdt manifest for converter.exe."""
    blocks: list[str] = ["{"]
    for mat_name, (spec, paths) in material_paths.items():
        if spec.material_type == "2d":
            lines = [
                f'\t"{mat_name}" ( "material.gdf" )',
                "\t{",
                '\t\t"alphaTest" "Always*"',
                f'\t\t"blendFunc" "{spec.blend_func}"',
                f'\t\t"colorMap" "{paths["colorMap"]}"',
                '\t\t"colorTint" "1.000000 1.000000 1.000000 1.000000"',
                '\t\t"cullFace" "None"',
                '\t\t"depthTest" "Always"',
                '\t\t"depthWrite" "Off"',
                '\t\t"filterColor" "mip standard (2x bilinear)*"',
                '\t\t"materialType" "2d"',
                '\t\t"nopicmipColor" "1"',
                '\t\t"polygonOffset" "None*"',
                f'\t\t"surfaceType" "{spec.surface_type}"',
                '\t\t"template" "material.template"',
                '\t\t"tileColor" "no tile"',
                '\t\t"usage" "<not in editor>"',
                "\t}",
            ]
            blocks.append("\n".join(lines))
            continue

        if spec.material_type == "effect":
            lines = [
                f'\t"{mat_name}" ( "material.gdf" )',
                "\t{",
                '\t\t"alphaTest" "Always*"',
                f'\t\t"blendFunc" "{spec.blend_func}"',
                f'\t\t"colorMap" "{paths["colorMap"]}"',
                '\t\t"colorTint" "1.000000 1.000000 1.000000 1.000000"',
                '\t\t"cullFace" "None*"',
                '\t\t"depthTest" "LessEqual*"',
                '\t\t"depthWrite" "Off*"',
                '\t\t"filterColor" "mip standard (2x bilinear)*"',
                f'\t\t"fogable" "{"1" if spec.fogable else "0"}"',
                '\t\t"materialType" "effect"',
                '\t\t"nopicmipColor" "0"',
                '\t\t"polygonOffset" "None*"',
                '\t\t"sort" "Effect - Auto Sort*"',
                f'\t\t"surfaceType" "{spec.surface_type}"',
                '\t\t"template" "material.template"',
                '\t\t"tileColor" "no tile"',
                '\t\t"usage" "<not in editor>"',
                f'\t\t"zFeather" "{"1" if spec.z_feather else "0"}"',
                '\t\t"zFeatherDepth" "40"',
                "\t}",
            ]
            blocks.append("\n".join(lines))
            continue

        lines = [
            f'\t"{mat_name}" ( "material.gdf" )',
            "\t{",
            '\t\t"alphaTest" "Always*"',
            f'\t\t"blendFunc" "{spec.blend_func}"',
            f'\t\t"colorMap" "{paths["colorMap"]}"',
            '\t\t"colorTint" "1.000000 1.000000 1.000000 1.000000"',
            '\t\t"cullFace" "Back*"',
            '\t\t"depthTest" "LessEqual*"',
            '\t\t"depthWrite" "<auto>*"',
            '\t\t"filterColor" "mip standard (2x bilinear)*"',
            f'\t\t"materialType" "{spec.material_type}"',
            '\t\t"nopicmipColor" "0"',
            '\t\t"polygonOffset" "None*"',
            f'\t\t"surfaceType" "{spec.surface_type}"',
            '\t\t"template" "material.template"',
            '\t\t"tileColor" "tile both*"',
            '\t\t"usage" "<not in editor>"',
        ]
        if not spec.fogable:
            # material.gdf "noFog": always drawn as if there were no fog (the companion IFF markings).
            lines.append('\t\t"noFog" "1"')
        if "normalMap" in paths:
            lines.extend(
                [
                    '\t\t"filterNormal" "mip standard (2x bilinear)*"',
                    f'\t\t"normalMap" "{paths["normalMap"]}"',
                    '\t\t"tileNormal" "tile both*"',
                    '\t\t"useLegacyNormalEncoding" "1"',
                ]
            )
        if "specColorMap" in paths:
            lines.extend(
                [
                    '\t\t"filterSpecular" "mip standard (2x bilinear)*"',
                    f'\t\t"specColorMap" "{paths["specColorMap"]}"',
                    f'\t\t"cosinePowerMap" "{paths["cosinePowerMap"]}"',
                    '\t\t"tileSpecular" "tile both*"',
                ]
            )
        lines.append("\t}")
        blocks.append("\n".join(lines))

    for xm_name, rel_export_path, xm_type in xmodel_entries:
        blocks.append(
            "\n".join(
                [
                    f'\t"{xm_name}" ( "xmodel.gdf" )',
                    "\t{",
                    '\t\t"allowHidingAllParts" "0"',
                    '\t\t"collisionLOD" "None"',
                    f'\t\t"filename" "{rel_export_path}"',
                    '\t\t"highLodDist" "0"',
                    f'\t\t"type" "{xm_type}"',
                    "\t}",
                ]
            )
        )
    blocks.append("}")
    return "\n".join(blocks) + "\n"


# ---------------------------------------------------------------------------
# Public entry point (callable from build_mod.py or CLI)
# ---------------------------------------------------------------------------


def _clone_mesh_for_pap_tier(
    base_mesh: MeshBuilder,
    new_name: str,
    mat_remap: dict[str, str],
    weapon_key: str,
    pap_tier: int,
    is_world: bool,
) -> MeshBuilder:
    """Clone one of the 4 custom primary meshes into a Stage-1 or Stage-2 PaP finish (<=4 material slots)."""
    m = MeshBuilder(new_name, base_mesh.bones, model_type=base_mesh.model_type)
    m.verts = list(base_mesh.verts)
    m._vert_map = base_mesh._vert_map.copy()
    for face in base_mesh.faces:
        orig_mat = base_mesh.materials[face.mat_idx]
        mapped_mat = mat_remap.get(orig_mat, orig_mat)
        m.faces.append(
            FaceDef(
                mat_idx=m.mat(mapped_mat),
                v0=face.v0,
                v1=face.v1,
                v2=face.v2,
                n0=face.n0,
                n1=face.n1,
                n2=face.n2,
                uv0=face.uv0,
                uv1=face.uv1,
                uv2=face.uv2,
            )
        )

    # Subtle 1P-visible rear dorsal collar (Stage 1) or parallel "II" crest bars (Stage 2)
    accent = "mtl_bz_pap1_brass" if pap_tier == 1 else "mtl_bz_pap2_trim"
    glow = f"mtl_bz_{weapon_key}_glow_pap{pap_tier}"
    if weapon_key == "acid":
        # Restrict etching to the uninterrupted rear sleeve. Repeating it
        # across each narrow rib, inner lip and end cap produced broken stamps.
        steel = m.mat(mat_remap["mtl_bz_acid_metal"])
        cell = 1.0 / (4 if pap_tier == 1 else 6)
        for i, face in enumerate(m.faces):
            if face.mat_idx != steel:
                continue
            xs = [m.verts[j][0][0] for j in (face.v0, face.v1, face.v2)]
            uvs = (face.uv0, face.uv1, face.uv2)
            if min(xs) == -5.37 and max(xs) == -0.98:
                uvs = tuple((u * 2 * cell, 0.5 * cell + (x + 3.175) * cell / 4.39)
                            for (u, _), x in zip(uvs, xs))
            else:
                uvs = tuple((cell * (0.045 + 0.08 * u), cell * (0.055 + 0.08 * v)) for u, v in uvs)
            m.faces[i] = replace(face, uv0=uvs[0], uv1=uvs[1], uv2=uvs[2])
        if pap_tier == 1:
            m.add_tapered_prism(accent, (1.6, 0.0, -0.29), (2.2, 0.0, -0.29), 1.16, 1.16,
                                sides=8 if is_world else 12, bone_idx=0)
        else:
            m.add_box(accent, (2.4, -0.28, 0.78), (1.4, 0.16, 0.16), bone_idx=0)
            m.add_box(accent, (2.4, +0.28, 0.78), (1.4, 0.16, 0.16), bone_idx=0)
            lamps = len(m.faces)
            m.add_box(glow, (2.4, 0.0, 0.79), (1.0, 0.24, 0.10), bone_idx=0)
            _pack_lamps(m, lamps, glow)
    elif weapon_key == "cryo":
        # Sample unetched steel from the corner of one motif cell on the main mesh.
        # Use the full cell only for the small proof marks on the receiver panels.
        etched_steel = mat_remap["mtl_bz_cryo_dark"]
        cell = 1.0 / (4 if pap_tier == 1 else 6)
        for i, face in enumerate(m.faces):
            if m.materials[face.mat_idx] != etched_steel:
                continue
            uv0, uv1, uv2 = (
                (cell * (0.045 + 0.08 * u), cell * (0.055 + 0.08 * v))
                for u, v in (face.uv0, face.uv1, face.uv2)
            )
            m.faces[i] = replace(face, uv0=uv0, uv1=uv1, uv2=uv2)
        rear_mark = (3.00, 2.304)
        front_mark = (4.52, 2.134)
        for side in (-1, 1):
            (x0, y0), (x1, y1) = (rear_mark, front_mark) if side < 0 else (front_mark, rear_mark)
            m.add_quad_uv(
                etched_steel, (x0, side * y0, -0.48), (x1, side * y1, -0.48),
                (x1, side * y1, 1.07), (x0, side * y0, 1.07),
                (0.0, cell), (cell, cell), (cell, 0.0), (0.0, 0.0),
            )

        # Flush dorsal band in Tier 1 and twin proof marks in Tier 2.
        if pap_tier == 1:
            m.add_quad(accent, (4.18, -0.94, 3.33), (5.40, -0.94, 3.33), (5.40, 0.94, 3.33), (4.18, 0.94, 3.33))
        else:
            for y in (-0.28, 0.28):
                m.add_quad(accent, (4.40, y - 0.09, 3.33), (5.78, y - 0.09, 3.33), (5.78, y + 0.09, 3.33), (4.40, y + 0.09, 3.33))
    elif weapon_key == "xbow":
        if pap_tier == 1:
            # Reserve the brass pattern for the two broad side panels.
            steel = m.materials.index("mtl_bz_pap1_steel")
            for i, face in enumerate(m.faces):
                if face.mat_idx != steel:
                    continue
                uvs = (face.uv0, face.uv1, face.uv2)
                if all(0.028 <= u <= 0.750 and 0.753 <= v <= 0.877 for u, v in uvs):
                    uvs = tuple((u * 1.5, (v - 0.754) * 2.1) for u, v in uvs)
                else:
                    uvs = tuple((0.012 + 0.019 * u, 0.012 + 0.019 * v) for u, v in uvs)
                m.faces[i] = replace(face, uv0=uvs[0], uv1=uvs[1], uv2=uvs[2])
        else:
            # Leave the gunmetal in the dark field. The stamped receiver web
            # and waxed string sample the shared atlas's brighter cut steel.
            steel = m.materials.index("mtl_bz_pap2_steel")

            def obsidian_uv(uv: tuple[float, float]) -> tuple[float, float]:
                return (0.019 + 0.020 * clamp01(uv[0]), 0.019 + 0.020 * clamp01(uv[1]))

            for i, face in enumerate(m.faces):
                if face.mat_idx != steel:
                    continue
                uvs = (face.uv0, face.uv1, face.uv2)
                if all(0.028 <= u <= 0.750 and 0.753 <= v <= 0.877 for u, v in uvs):
                    uvs = tuple((u, 0.024 + (v - 0.754) * 2.1) for u, v in uvs)
                elif all(0.459 <= u <= 0.732 and v >= 0.891 for u, v in uvs):
                    # Give the bright line a finite width so its tangent frame survives export.
                    uvs = tuple((0.0833 + (u - 0.595) * 0.025, 0.045 + (v - 0.89) * 0.84) for u, v in uvs)
                else:
                    uvs = tuple(obsidian_uv(uv) for uv in uvs)
                m.faces[i] = replace(face, uv0=uvs[0], uv1=uvs[1], uv2=uvs[2])
            # The rear end cap carries the two proof bars at either side of the wrist.
            for y in (-0.34, +0.34):
                m.add_quad_uv(accent, (-0.418, y + 0.102, 1.52), (-0.418, y - 0.102, 1.52),
                              (-0.418, y - 0.102, 2.04), (-0.418, y + 0.102, 2.04),
                              (0.02, 0.02), (0.22, 0.02), (0.22, 0.17), (0.02, 0.17))
        # The dorsal collar caps the raised flight rails on both tiers.
        m.add_quad_uv(accent, (8.10, -1.495, 2.608), (9.27, -1.495, 2.608),
                      (9.27, 1.495, 2.608), (8.10, 1.495, 2.608),
                      (0.02, 0.02), (0.26, 0.02), (0.26, 0.68), (0.02, 0.68))
    elif weapon_key == "blade" and pap_tier == 2:
        # Tier 1 gets the brass hub bezel through mat_remap. Tier 2 adds the
        # proof stamp to the boss on each face where it cannot cross the inlay.
        scale = 2.45 if is_world else 1.0
        hub = v_scale(_BOOMERANG_HELD_HUB, scale)
        axis = _BOOMERANG_HELD_AXIS
        across = v_norm(v_cross((0.0, 0.0, 1.0), axis))
        up = v_cross(axis, across)
        for face in (-1, 1):
            cap = v_add(hub, v_scale(axis, face * 0.352 * scale))
            for x in (-0.075, 0.075):
                corners = [
                    v_add(cap, v_scale(v_add(v_scale(across, face * (x + dx)), v_scale(up, dz)), scale))
                    for dx, dz in ((-0.023, -0.17), (0.023, -0.17), (0.023, 0.17), (-0.023, 0.17))
                ]
                m.add_quad_uv(accent, *corners)
    return m


def build_all_meshes() -> list[MeshBuilder]:
    acid_vm = build_acid_sprayer("viewmodel_bz_acid_sprayer", is_world=False)
    acid_wm = build_acid_sprayer("world_bz_acid_sprayer", is_world=True)
    cryo_vm = build_cryo_cannon("viewmodel_bz_cryo_cannon", is_world=False)
    cryo_wm = build_cryo_cannon("world_bz_cryo_cannon", is_world=True)
    xbow_vm = build_multi_crossbow("viewmodel_bz_multi_crossbow", is_world=False)
    xbow_wm = build_multi_crossbow("world_bz_multi_crossbow", is_world=True)
    blade_vm = build_blade_boomerang_held("viewmodel_bz_blade_boomerang", is_world=False)
    blade_wm = build_blade_boomerang_held("world_bz_blade_boomerang", is_world=True)

    pap_variants: list[MeshBuilder] = []
    pap_specs = (
        (
            "acid",
            "bz_acid_sprayer",
            acid_vm,
            acid_wm,
            {
                "mtl_bz_acid_metal": "mtl_bz_pap1_steel",
                "mtl_bz_xbow_brass": "mtl_bz_pap1_brass",
                "mtl_bz_acid_glow": "mtl_bz_acid_glow_pap1",
            },
            {
                "mtl_bz_acid_metal": "mtl_bz_pap2_steel",
                "mtl_bz_xbow_brass": "mtl_bz_pap2_trim",
                "mtl_bz_acid_glow": "mtl_bz_acid_glow_pap2",
            },
        ),
        (
            "cryo",
            "bz_cryo_cannon",
            cryo_vm,
            cryo_wm,
            {
                "mtl_bz_cryo_dark": "mtl_bz_pap1_steel",
                "mtl_bz_xbow_brass": "mtl_bz_pap1_brass",
                "mtl_bz_cryo_glow": "mtl_bz_cryo_glow_pap1",
            },
            {
                "mtl_bz_cryo_dark": "mtl_bz_pap2_steel",
                "mtl_bz_xbow_brass": "mtl_bz_pap2_trim",
                "mtl_bz_cryo_glow": "mtl_bz_cryo_glow_pap2",
            },
        ),
        (
            "xbow",
            "bz_multi_crossbow",
            xbow_vm,
            xbow_wm,
            {
                "mtl_bz_xbow_metal": "mtl_bz_pap1_steel",
                "mtl_bz_xbow_brass": "mtl_bz_pap1_brass",
                "mtl_bz_xbow_glow": "mtl_bz_xbow_glow_pap1",
            },
            {
                "mtl_bz_xbow_metal": "mtl_bz_pap2_steel",
                "mtl_bz_xbow_brass": "mtl_bz_pap2_trim",
                "mtl_bz_xbow_glow": "mtl_bz_xbow_glow_pap2",
            },
        ),
    )
    for wkey, base_weap, vm, wm, remap1, remap2 in pap_specs:
        pap_variants.append(
            _clone_mesh_for_pap_tier(vm, f"viewmodel_{base_weap}_pap1", remap1, wkey, 1, False)
        )
        pap_variants.append(
            _clone_mesh_for_pap_tier(wm, f"world_{base_weap}_pap1", remap1, wkey, 1, True)
        )
        pap_variants.append(
            _clone_mesh_for_pap_tier(vm, f"viewmodel_{base_weap}_pap2", remap2, wkey, 2, False)
        )
        pap_variants.append(
            _clone_mesh_for_pap_tier(wm, f"world_{base_weap}_pap2", remap2, wkey, 2, True)
        )

    return [
        acid_vm,
        acid_wm,
        cryo_vm,
        cryo_wm,
        xbow_vm,
        xbow_wm,
        build_crossbow_bolt(),
        blade_vm,
        blade_wm,
        build_blade_boomerang_air(),
        build_portal_grenade_held("viewmodel_bz_portal_grenade", is_world=False),
        build_portal_grenade_held("world_bz_portal_grenade", is_world=True),
        build_portal_orb_air(),
        build_war_club_held("viewmodel_bz_war_club", is_world=False),
        build_war_club_held("world_bz_war_club", is_world=True),
        build_station_kiosk("bz_station_perks_kiosk", "perks"),
        build_station_kiosk("bz_station_class_kiosk", "class"),
        build_station_kiosk("bz_station_arsenal_kiosk", "arsenal"),
        build_station_kiosk("bz_station_pap_kiosk", "pap"),
        build_press_roller(),
        build_station_needle(),
        build_station_doser(),
        build_station_plotter(),
        build_station_crank(),
        build_station_float(),
        build_station_motes(),
        build_station_sill(),
        build_station_sleeves(),
        build_station_seal(),
        build_station_screen(),
        build_station_jaw(),
        build_station_tap(),
        build_station_stream(),
        build_station_reader(),
        build_station_till(),
        build_station_flywheel(),
        *(build_station_pilot(kind) for kind in _PILOT_GLASS),
        *build_room_vent(),
        *build_room_relay(),
        *build_room_collector(),
        *build_room_valve(),
        build_room_relief(),
        build_room_vane(),
        build_room_contact(),
        build_room_crown(),
        build_room_band(),
        *build_vend_rack(),
        # Wave 2 (NSV-W2, Sheet 09 — 7 XMODELs)
        build_pap_cluster_grenade("viewmodel_bz_pap_cluster", is_world=False),
        build_pap_cluster_grenade("world_bz_pap_cluster", is_world=True),
        build_pap_cluster_submunition(),
        # ADR-0011 wall-buy Bowie Knife (1 XMODEL)
        build_bowie_knife("world_bz_bowie_knife", is_world=True),
        # Wave 3 (NSV-W3, Sheet 10 — 12 XMODELs)
        *pap_variants,
        # Sheet 10 field radio and its two loadouts.
        *(build_companion_rig(name) for name in COMPANION_PACKS),
        # ADR-0014 Bonus Points Power-up (1 XMODEL)
        build_bonus_points_powerup(),
    ]


def generate_all_assets(tools_root: Path, tex_size: int = DEFAULT_TEX_SIZE) -> dict[str, list[str]]:
    """Write all custom XMODEL_EXPORTs, 32-bit TGA textures, and bz_weapons.gdt into tools_root."""
    model_dir = tools_root / "model_export" / ASSET_SUBDIR
    tex_dir = tools_root / "texture_assets" / ASSET_SUBDIR
    gdt_path = tools_root / "source_data" / GDT_FILENAME
    model_dir.mkdir(parents=True, exist_ok=True)
    tex_dir.mkdir(parents=True, exist_ok=True)
    gdt_path.parent.mkdir(parents=True, exist_ok=True)

    material_paths: dict[str, tuple[MaterialSpec, dict[str, str]]] = {}
    generated_images: list[str] = []
    for spec in MATERIAL_SPECS:
        paths = generate_material_textures(spec, tex_dir, size=tex_size)
        material_paths[spec.name] = (spec, paths)
        for p in paths.values():
            generated_images.append(Path(p.replace("\\\\", "/")).stem)

    meshes = build_all_meshes()
    xmodel_entries: list[tuple[str, str, str]] = []
    for mesh in meshes:
        export_path = model_dir / f"{mesh.name}.XMODEL_EXPORT"
        export_path.write_text(mesh.to_xmodel_export(), encoding="ascii")
        rel_win = f"{ASSET_SUBDIR}\\\\{export_path.name}"
        xmodel_entries.append((mesh.name, rel_win, mesh.model_type))

    gdt_text = build_gdt_text(material_paths, xmodel_entries)
    gdt_path.write_text(gdt_text, encoding="ascii")

    return {
        "materials": [spec.name for spec in MATERIAL_SPECS],
        "xmodels": [mesh.name for mesh in meshes],
        "images": sorted(set(generated_images)),
        "gdt": [str(gdt_path)],
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tools-root",
        type=Path,
        required=True,
        help="Path to WaW Mod Tools game root containing model_export/, texture_assets/, source_data/",
    )
    parser.add_argument("--tex-size", type=int, default=DEFAULT_TEX_SIZE)
    args = parser.parse_args(argv)
    summary = generate_all_assets(args.tools_root, tex_size=args.tex_size)
    print(
        f"Generated {len(summary['xmodels'])} custom XMODEL_EXPORTs, "
        f"{len(summary['materials'])} materials, {len(summary['images'])} TGA textures -> {summary['gdt'][0]}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
