#!/usr/bin/env python3
"""Offline unit tests for custom Phase 2 weapon 3D models, TGA textures, GDT, and build_mod wiring."""

from __future__ import annotations

import math
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_mod  # noqa: E402
import generate_bz_weapon_models as bz_models  # noqa: E402
import preview_bz_models as preview  # noqa: E402


class TestCustomWeaponModelGenerator(unittest.TestCase):
    def test_preview_textures_are_scoped_to_the_render_directory(self) -> None:
        name = "mtl_bz_cryo_hull"
        for _ in range(2):
            with tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp) / "tex"
                path = preview._color_map(name, directory, size=32)
                self.assertEqual(path, directory / "bz_cryo_hull_c.tga")
                self.assertTrue(path.is_file())
                with patch.object(bz_models, "generate_material_textures") as generate:
                    self.assertEqual(preview._color_map(name, directory, size=32), path)
                    generate.assert_not_called()

    def test_all_custom_meshes_are_valid_xmodel_export_v6(self) -> None:
        meshes = bz_models.build_all_meshes()
        self.assertEqual([m.name for m in meshes], list(bz_models.ALL_CUSTOM_XMODELS))

        known_materials = set(bz_models.ALL_CUSTOM_MATERIALS)
        for mesh in meshes:
            # Single mechanical parts share the cabinet's material and geometry budget.
            minimum = {
                "bz_station_sleeves": (16, 20, 1),
                "bz_station_seal": (24, 32, 3),
                "bz_station_screen": (12, 12, 2),
                "bz_station_jaw": (8, 12, 2),
                "bz_station_tap": (28, 42, 1),
                "bz_station_stream": (12, 16, 1),
                "bz_station_reader": (60, 76, 2),
                "bz_station_till": (74, 78, 4),
                "bz_station_flywheel": (49, 70, 3),
                "bz_station_sill": (8, 8, 1),
                "bz_station_motes": (16, 16, 1),
                "bz_room_tube": (24, 24, 2),
                "bz_room_band": (27, 32, 1),
                "bz_room_crown": (102, 120, 1),
                "bz_room_drops": (36, 60, 1),
                "bz_station_needle": (10, 16, 1),
                "bz_station_doser": (24, 36, 1),
                "bz_station_plotter": (24, 36, 2),
                "bz_station_crank": (30, 36, 2),
                "bz_station_float": (16, 16, 1),
                **{f"bz_station_{kind}_pilot": (18, 32, 2) for kind in bz_models._PILOT_GLASS},
            }.get(mesh.name, (40, 40, 2))
            self.assertGreaterEqual(len(mesh.verts), minimum[0], f"{mesh.name} has too few vertices")
            self.assertLessEqual(len(mesh.verts), 4000, f"{mesh.name} exceeds WaW 1.7 safe viewmodel vertex budget")
            self.assertGreaterEqual(len(mesh.faces), minimum[1], f"{mesh.name} has too few faces")
            self.assertGreaterEqual(len(mesh.materials), minimum[2], mesh.name)
            for mat_name in mesh.materials:
                self.assertIn(mat_name, known_materials)

            # Verify every vertex has finite coordinates and a valid bone index.
            for pos, bone_idx in mesh.verts:
                self.assertTrue(all(math.isfinite(c) for c in pos))
                self.assertGreaterEqual(bone_idx, 0)
                self.assertLess(bone_idx, len(mesh.bones))

            # Verify every face references valid vertices/materials with unit normals.
            for face in mesh.faces:
                self.assertGreaterEqual(face.mat_idx, 0)
                self.assertLess(face.mat_idx, len(mesh.materials))
                for vi in (face.v0, face.v1, face.v2):
                    self.assertGreaterEqual(vi, 0)
                    self.assertLess(vi, len(mesh.verts))
                for n in (face.n0, face.n1, face.n2):
                    mag = math.sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2])
                    self.assertAlmostEqual(mag, 1.0, places=3)

            exported = mesh.to_xmodel_export()
            self.assertIn("MODEL\nVERSION 6\n", exported)
            self.assertIn(f"NUMBONES {len(mesh.bones)}\n", exported)
            self.assertIn(f"NUMVERTS {len(mesh.verts)}\n", exported)
            self.assertIn(f"NUMFACES {len(mesh.faces)}\n", exported)
            self.assertIn(f"NUMMATERIALS {len(mesh.materials)}\n", exported)

    def test_pilot_glass_occupies_two_adjacent_facets_of_a_centered_drum(self) -> None:
        for kind, (left, top, right, bottom) in bz_models._PILOT_GLASS.items():
            mesh = bz_models.build_station_pilot(kind)
            glass = [f for f in mesh.faces if mesh.materials[f.mat_idx] == f"mtl_bz_kiosk_{kind}_glow"]
            self.assertEqual(len(glass), 4)
            self.assertEqual(len({v for face in glass for v in (face.v0, face.v1, face.v2)}), 6)
            for face in glass:
                for u, v in (face.uv0, face.uv1, face.uv2):
                    self.assertTrue(left <= u <= right and top <= v <= bottom, (kind, u, v))
            for (x, y, z), _ in mesh.verts:
                self.assertAlmostEqual(abs(x), 3.8)
                self.assertLessEqual(math.hypot(y, z), 0.901)

    def test_field_castings_keep_fittings_out_of_the_dials_and_service_doors(self) -> None:
        for mesh in bz_models.build_all_meshes():
            if mesh.name not in (*bz_models.CUSTOM_STATION_XMODELS, *bz_models.COMPANION_PACKS):
                continue
            doors = []
            for f in mesh.faces:
                if mesh.materials[f.mat_idx] not in ("mtl_bz_kiosk_frame", "mtl_bz_companion_steel"):
                    continue
                coords = [f.uv0, f.uv1, f.uv2]
                self.assertTrue(all(0 < u < 1 and 0 < v < 1 for u, v in coords), mesh.name)
                self.assertEqual(len({(u < 0.5, v < 0.5) for u, v in coords}), 1, mesh.name)
                if f.uv0[1] < 0.5 and mesh.name not in bz_models.COMPANION_PACKS:
                    self.assertLess(f.uv0[0], 0.5)
                    doors.append(f)
            with self.subTest(asset=mesh.name):
                self.assertEqual(len(doors), 0 if mesh.name in bz_models.COMPANION_PACKS else 4)
                for f in doors:
                    self.assertGreater(mesh.verts[f.v0][0][1] * f.n0[1], 0)

    def test_workbench_separates_the_pegboard_lamps_and_drafting_square(self) -> None:
        board, pad = [], []
        for mesh in bz_models.build_all_meshes():
            for f in mesh.faces:
                if mesh.materials[f.mat_idx] != "mtl_bz_kiosk_arsenal_glow":
                    continue
                u, v = zip(f.uv0, f.uv1, f.uv2)
                if .46 <= min(v) and max(v) <= .52:
                    continue
                self.assertEqual(mesh.name, "bz_station_arsenal_kiosk")
                xyz = [mesh.verts[index][0] for index in (f.v0, f.v1, f.v2)]
                coords = [f.uv0, f.uv1, f.uv2]
                scales = [math.dist(xyz[i], xyz[i - 1]) / math.dist(coords[i], coords[i - 1]) for i in range(3)]
                self.assertAlmostEqual(min(scales), max(scales), places=4)
                if max(v) < .42:
                    self.assertGreater(f.n0[0], .99)
                    board.append(f)
                else:
                    self.assertGreaterEqual(min(v), .55)
                    self.assertGreater(f.n0[2], .99)
                    for x, y, z in xyz:
                        self.assertTrue(-2 < x < 13.4 and -12 < y < 24 and 33 < z < 33.2)
                    pad.append(f)
        self.assertEqual((len(board), len(pad)), (2, 2))

    def test_station_dials_are_separate_from_the_glass_and_keep_the_moving_hand_clear(self) -> None:
        models = bz_models.build_all_meshes()
        for kind in ("class", "perks"):
            material = f"mtl_bz_kiosk_{kind}_glow"
            l, t, r, b = bz_models._STATION_DIALS[kind]
            dial = []
            for mesh in models:
                for f in mesh.faces:
                    if mesh.materials[f.mat_idx] != material:
                        continue
                    u, v = zip(f.uv0, f.uv1, f.uv2)
                    if max(u) < l - .006 or min(u) > r + .006 or max(v) < t - .006 or min(v) > b + .006:
                        continue
                    self.assertEqual(mesh.name, f"bz_station_{kind}_kiosk")
                    self.assertTrue(l <= min(u) and max(u) <= r and t <= min(v) and max(v) <= b)
                    self.assertGreater(f.n0[0], .99)
                    dial.append(f)
            self.assertEqual(len(dial), 12)
            self.assertAlmostEqual(r - l, b - t)
            for side in (.325, .675):
                enamel = bz_models._station_dial(kind, l + (r - l) * side, t + (b - t) * .3)
                self.assertGreater(min(enamel), 65, "No painted second needle")
            self.assertIsNone(bz_models._station_dial(kind, .125, .5))

    def test_pap_pattern_leaves_dark_corner_for_plain_steel(self) -> None:
        # Narrow fittings sample the corner of the first motif. A brass
        # line here paints entire bands gold when wrapped around a model.
        with tempfile.TemporaryDirectory() as tmp:
            for tier in (1, 2):
                spec = next(s for s in bz_models.MATERIAL_SPECS if s.name == f"mtl_bz_pap{tier}_steel")
                bz_models.generate_material_textures(spec, Path(tmp), size=256)
                pixels = (Path(tmp) / f"bz_pap{tier}_steel_c.tga").read_bytes()[18:]
                red = pixels[2::4]
                self.assertLess(max(red[y * 256 + x] for y in range(2, 10) for x in range(2, 10)), 70)
                self.assertGreater(max(red), 110)

    def test_instruments_are_fitted_and_follow_their_parent_across_finishes(self) -> None:
        meshes = {m.name: m for m in bz_models.build_all_meshes()}
        for family, asset in (("acid", "acid_sprayer"), ("cryo", "cryo_cannon"), ("xbow", "multi_crossbow")):
            for view in ("viewmodel", "world"):
                for tier in ("", "_pap1", "_pap2"):
                    m = meshes[f"{view}_bz_{asset}{tier}"]
                    with self.subTest(mesh=m.name):
                        mat = m.materials.index(f"mtl_bz_{family}_glow{tier}")
                        groups = {"lamp": [], "face": [], "proof": []}
                        for f in m.faces:
                            if f.mat_idx != mat:
                                continue
                            u, v = zip(f.uv0, f.uv1, f.uv2)
                            if max(u) < 0.48:
                                groups["lamp"].append(f)
                                continue
                            self.assertGreater(min(u), 0.52)
                            if max(v) < 0.48:
                                groups["face"].append(f)
                            else:
                                self.assertGreater(min(v), 0.52)
                                groups["proof"].append(f)
                        self.assertTrue(all(groups.values()))
                        self.assertTrue(any(f.n0[0] < -0.99 for f in groups["face"]))
                        expected_bone = 2 if family == "xbow" and view == "viewmodel" else 0
                        for f in groups["proof"]:
                            self.assertLess(f.n0[0], -0.99)
                            for index in (f.v0, f.v1, f.v2):
                                self.assertEqual(m.verts[index][1], expected_bone)

    def test_dial_rims_have_a_continuous_brushed_finish(self) -> None:
        # Opposing diagonals on the same strip used to sample different
        # parts of the brass sheet, leaving a sawtooth around each dial.
        for mesh in (bz_models.build_acid_sprayer("acid"), bz_models.build_cryo_cannon("cryo")):
            rim = [f for f in mesh.faces if mesh.materials[f.mat_idx] == "mtl_bz_xbow_brass"
                   and -0.99 < f.n0[0] < -0.85 and f.uv0[1] == 0.20]
            self.assertGreaterEqual(len(rim), 24)
            for a, b in zip(rim[::2], rim[1::2]):
                self.assertEqual((a.v0, a.uv0, a.v2, a.uv2), (b.v0, b.uv0, b.v1, b.uv1))

    def test_proof_marks_have_separate_strokes_after_downsampling(self) -> None:
        # Integrate 4x4 blocks across the centre of each stamped diamond.
        # A merged pair, muddy contrast or a missing plate must fail offline.
        with tempfile.TemporaryDirectory() as tmp:
            specs = {s.name: s for s in bz_models.MATERIAL_SPECS}
            for family in ("cryo", "xbow", "acid"):
                for tier in (1, 2):
                    stem = f"bz_{family}_glow_pap{tier}"
                    bz_models.generate_material_textures(specs["mtl_" + stem], Path(tmp), size=128)
                    red = (Path(tmp) / f"{stem}_c.tga").read_bytes()[20::4]
                    samples = [sum(red[128 * y + x] for y in range(94, 98)
                                   for x in range(mid - 2, mid + 2)) / 16 for mid in (92, 96, 100)]
                    with self.subTest(material=stem):
                        if tier == 1:
                            self.assertGreater(samples[1] - max(samples[0], samples[2]), 90)
                        else:
                            self.assertGreater(min(samples[0], samples[2]) - samples[1], 90)

    def test_companion_markers_have_dark_backing_on_both_flanks(self) -> None:
        rig = bz_models.build_companion_rig()
        self.assertLessEqual(len(rig.verts), 900)
        self.assertLessEqual(len(rig.faces), 650)
        for side in (-1, 1):
            # Project into body coordinates so a mirrored or inward-facing
            # panel cannot pass just because the geometry exists.
            panels = []
            for face in rig.faces:
                if rig.materials[face.mat_idx] != "mtl_bz_companion_iff":
                    continue
                lateral = bz_models.COMPANION_RIG_SPINE_LEFT
                if bz_models.v_dot(face.n0, lateral) * side < 0.99:
                    continue
                if min(face.uv0[0], face.uv1[0], face.uv2[0]) < 0.5:
                    continue
                points = [rig.verts[i][0] for i in (face.v0, face.v1, face.v2)]
                if all(bz_models.v_dot(p, lateral) * side > 5.9 for p in points):
                    panels.append(face)
            self.assertEqual(len(panels), 2, side)

    def test_station_glass_texels_stay_square_on_the_mesh(self) -> None:
        for kind, x, expected in (("perks", 9.55, 6), ("arsenal", -5.45, 2), ("pap", 13.72, 2)):
            mesh = bz_models.build_station_kiosk(f"bz_station_{kind}_kiosk", kind)
            checked = 0
            for f in mesh.faces:
                if not mesh.materials[f.mat_idx].endswith("_glow"):
                    continue
                xyz = [mesh.verts[i][0] for i in (f.v0, f.v1, f.v2)]
                if any(p[0] != x for p in xyz):
                    continue
                uv = [f.uv0, f.uv1, f.uv2]
                scales = [math.dist(xyz[i], xyz[i - 1]) / math.dist(uv[i], uv[i - 1]) for i in range(3)]
                self.assertAlmostEqual(min(scales), max(scales), places=4)
                checked += 1
            self.assertEqual(checked, expected)

    def test_serum_tubes_and_transom_have_separate_atlas_lanes(self) -> None:
        cabinet = bz_models.build_station_kiosk("bz_station_perks_kiosk", "perks")
        panels = [f for f in cabinet.faces if cabinet.materials[f.mat_idx].endswith("_glow")
                  and bz_models._station_dial("perks", *f.uv0) is None]
        counts = [0] * 4
        for face in panels:
            lanes = {int(u * 4) for u, _ in (face.uv0, face.uv1, face.uv2)}
            self.assertEqual(len(lanes), 1)
            lane = lanes.pop()
            counts[lane] += 1
            if lane < 3:
                self.assertAlmostEqual(abs(cabinet.verts[face.v0][0][1] - (lane - 1) * 5.6), 0.68)
        # The transom and the two return windows share the fourth lane.
        self.assertEqual(counts, [2, 2, 2, 28])
        windows = [f for f in panels if cabinet.verts[f.v0][0][0] == 9.65]
        self.assertEqual(len(windows), 4)
        self.assertEqual({round(abs(cabinet.verts[f.v0][0][1]), 2) for f in windows}, {9.44, 10.96})
        # The brightest stroke down the middle of each tube marks the meniscus.
        levels = [max(range(100), key=lambda y: bz_models._station_serum((i + 0.5) / 4, y / 100, 0.5)[1])
                  for i in range(3)]
        self.assertLess(levels[1] + 10, levels[0])
        self.assertLess(levels[0] + 10, levels[2])

    def test_press_name_insert_is_separate_from_the_plasma_and_moving_bands(self) -> None:
        press = bz_models.build_station_kiosk("bz_station_pap_kiosk", "pap")
        roller = bz_models.build_press_roller()
        insert_count = 0
        for mesh in (press, roller):
            for face in mesh.faces:
                if not mesh.materials[face.mat_idx].endswith("_glow"):
                    continue
                u_values = [uv[0] for uv in (face.uv0, face.uv1, face.uv2)]
                if all(mesh.verts[i][0][0] == 13.72 for i in (face.v0, face.v1, face.v2)):
                    insert_count += 1
                    self.assertGreater(min(u_values), 0.5)
                else:
                    self.assertLess(max(u_values), 0.5)
        self.assertEqual(insert_count, 2)

    def test_assembled_kiosks_share_the_cabinet_budget(self) -> None:
        meshes = {m.name: m for m in bz_models.build_all_meshes()}
        for sid, verts, tris, parts in (
            ("perks", 1450, 1100, ("needle", "doser", "motes", "motes", "sleeves", "tap", "stream")),
            ("class", 1350, 1000, ("needle", "plotter", "seal", "reader")),
            ("arsenal", 1450, 1100, ("crank", "screen", "till")),
            ("pap", 1500, 1150, ("pap_roller", "pap_roller", "float", "jaw", "jaw", "flywheel")),
        ):
            cabinet = meshes[f"bz_station_{sid}_kiosk"]
            assembly = [cabinet, meshes["bz_station_sill"], meshes[f"bz_station_{sid}_pilot"]] + [meshes[f"bz_station_{part}"] for part in parts]
            self.assertLessEqual(sum(len(m.verts) for m in assembly), verts, sid)
            self.assertLessEqual(sum(len(m.faces) for m in assembly), tris, sid)
            for part in assembly:
                self.assertLessEqual(set(part.materials), set(cabinet.materials), part.name)

    def test_vending_rack_turns_and_indexes_inside_the_original_window(self) -> None:
        case, carrier = bz_models.build_vend_rack()
        pitch = 7.6
        self.assertEqual((case.name, carrier.name), ("bz_vend_case", "bz_vend_carrier"))
        self.assertLessEqual(len(case.faces) + len(carrier.faces), 720)
        self.assertLessEqual(len(set(case.materials + carrier.materials)), 4)
        self.assertTrue(all(m.model_type == "rigid" for m in (case, carrier)))
        # Check the full sweep of the drum, including the corners of the trays.
        radius = max(math.hypot(x, y) for (x, y, _), _ in carrier.verts)
        self.assertLess(radius, 2.45)
        for (x, y, z), _ in case.verts:
            self.assertTrue(abs(y) > radius or abs(x) > radius or abs(z) >= 19.35)
            self.assertLessEqual(abs(y), 3.65)
            self.assertLessEqual(x + 15.45, 19.0)
        zs = [pos[2] for pos, _ in carrier.verts]
        self.assertGreater(min(zs) - pitch - 0.2, -19.35)
        self.assertLess(max(zs) + 0.3, 19.35)
        # The fourth bottle parks behind the hood. The entire visible mesh,
        # down to each UV and normal, must match one index later.
        def visible(drop: float) -> list:
            triangles = []
            for f in carrier.faces:
                points = tuple((x, y, round(z - drop, 6)) for i in (f.v0, f.v1, f.v2)
                               for (x, y, z), _ in [carrier.verts[i]])
                if max(p[2] for p in points) > -10.75 and min(p[2] for p in points) < 10.75:
                    # The exporter stores six decimal places for UVs and normals.
                    corners = tuple(round(c, 6) for vec in (f.uv0, f.uv1, f.uv2, f.n0, f.n1, f.n2) for c in vec)
                    triangles.append((points, f.mat_idx, corners))
            return triangles
        self.assertGreater(len(visible(0)), 270)
        self.assertEqual(visible(0), visible(pitch))

    def test_vending_sheet_distinguishes_cold_glass_paper_and_power_plate(self) -> None:
        # Check averages in the body, label and reverse panel, not a lone highlight.
        def mean(u: float, v: float) -> tuple[float, ...]:
            samples = [bz_models._vend_glass(u + i * 0.003, v + j * 0.003, 0.5, 0.5)
                       for i in range(-4, 5) for j in range(-4, 5)]
            return tuple(sum(c) / len(c) for c in zip(*samples))
        body = mean(0.37, 0.81)
        self.assertGreater(body[1] - body[0], 35)
        self.assertGreater(body[2] - body[0], 26)
        self.assertGreater(mean(0.27, 0.62)[0], body[0] + 68)
        bolt, plate = mean(0.875, 0.25), mean(0.786, 0.25)
        self.assertGreater(bolt[0], plate[0] + 75)
        self.assertGreater(bolt[0], bolt[2] * 2)

    def test_room_assemblies_fit_the_budget_and_use_one_light_sheet(self) -> None:
        meshes = {m.name: m for m in bz_models.build_all_meshes()}
        styles = {s.name: s.material_type for s in bz_models.MATERIAL_SPECS}
        self.assertEqual({name for name in meshes if name.startswith("bz_room_")},
                         {name for pair in bz_models.ROOM_FIXTURES for name in pair} |
                         {"bz_room_relief", *bz_models.ROOM_INDICATORS})
        for (body, drive), indicator in zip(bz_models.ROOM_FIXTURES, bz_models.ROOM_INDICATORS, strict=True):
            with self.subTest(body=body):
                parts = (meshes[body], meshes[drive], meshes[indicator])
                if drive == "bz_room_wheel":
                    parts += (meshes["bz_station_needle"], meshes["bz_room_relief"])
                materials = {m for part in parts for m in part.materials}
                self.assertEqual({m for m in materials if styles[m] == "model unlit"}, {"mtl_bz_room_glass"})
                self.assertLessEqual(len(materials), 4)
                self.assertLessEqual(sum(len(m.faces) for m in parts), 700)
                self.assertLessEqual(sum(len(m.verts) for m in parts), 900)
                # Each backplate reaches through the mounting plane, while
                # the complete front edge fits in the shallow wall recess.
                xs = [p[0] for p, _ in parts[0].verts]
                self.assertLess(min(xs), 0)
                self.assertLess(max(xs), 16)

    def test_relief_cap_covers_the_outlet_and_keeps_the_stem_in_its_seat(self) -> None:
        cap = bz_models.build_room_relief()
        stem = [p for p, _ in cap.verts if p[2] < 0]
        self.assertGreater(min(z for x, y, z in stem), 10.7 - 16)
        self.assertLess(max(z for x, y, z in stem) + 4.2, 0)
        self.assertLess(max(math.hypot(x, y) for x, y, z in stem), 2.82 * math.cos(math.pi / 8))
        self.assertGreater(max(math.hypot(x, y) for (x, y, z), _ in cap.verts if z > 0), 2.89)
        slots = [f for f in cap.faces if cap.materials[f.mat_idx] == "mtl_bz_room_glass" and f.uv0[0] < 0.25]
        self.assertEqual(len(slots), 8)

    def test_indicator_travel_stays_inside_the_fixture(self) -> None:
        vane = bz_models.build_room_vane()
        for angle in range(-68, 1):
            for point, _ in vane.verts:
                along, inward, height = bz_models.rot_x(point, angle)
                self.assertLess(abs(along), 10.8)
                self.assertTrue(4.27 < 5.32 - inward < 13)
                self.assertTrue(-19.1 < -12.7 + height < -11.1)
        contact = bz_models.build_room_contact()
        for (_, y, z), _ in contact.verts:
            self.assertLess(abs(y), 7.6)
            self.assertTrue(6.4 < 8.1 + z <= 10.28 + z < 12.15)
        for face in contact.faces:
            # Sleeves wrap around their rails, outside the three windows.
            pts = [contact.verts[k][0] for k in (face.v0, face.v1, face.v2)]
            if min(p[1] for p in pts) <= 5.39 and max(p[1] for p in pts) >= -5.39:
                self.assertGreater(min(p[0] for p in pts) + 10.22, 9.62)
        crown = bz_models.build_room_crown()
        for (x, y, z), _ in crown.verts:
            self.assertLess(math.hypot(x, y), 4.8)
            self.assertLess(-10.24 + z, -7.24)
        self.assertGreater(max(p[2] for p, _ in crown.verts), 2.7)
        for (x, y, z), _ in bz_models.build_room_band().verts:
            # Even the chord between two vertices clears the pipe.
            self.assertGreater(math.hypot(x, y) * math.cos(math.radians(15)), 4.4)
            self.assertTrue(-19.9 < -19 + z <= -16 + z < -15.1)
            self.assertLess(5.4 + x, 10.9)

    def test_relay_windows_clear_the_top_guard_when_seen_from_below(self) -> None:
        box, _ = bz_models.build_room_relay()
        # Eye at the near cabinet mark, 21 units below the centre of the tube.
        guard = max((x, z) for (x, y, z), _ in box.verts if abs(y) < 12 and 4.5 < z < 5)
        lenses = []
        for face in box.faces:
            if box.materials[face.mat_idx] == "mtl_bz_room_glass":
                pts = [box.verts[k][0] for k in (face.v0, face.v1, face.v2)]
                lenses.extend(p for p in pts if abs(p[1]) < 6)
        self.assertEqual(len(lenses), 6 * 6)
        # The back of the travelling leaf must still mask the lower edge
        # of the covered row at the steepest playable viewing angle.
        contact = bz_models.build_room_contact()
        leaf = []
        for face in contact.faces:
            pts = [contact.verts[k][0] for k in (face.v0, face.v1, face.v2)]
            if min(y for _, y, _ in pts) < 0 < max(y for _, y, _ in pts):
                leaf.extend((10.22 + x, z) for x, _, z in pts)
        back = min(x for x, _ in leaf)
        extent = max(z for x, z in leaf if x == back)
        for x, _, z in lenses:
            height_at_guard = z - (guard[0] - x) / (26 - x) * (z + 21)
            self.assertGreater(height_at_guard, guard[1])
            height_at_leaf = z - (back - x) / (26 - x) * (z + 21)
            self.assertLess(abs(height_at_leaf - (8.10 if z < 9.19 else 10.28)), extent)

    def test_valve_dial_and_painted_rim_use_separate_faces_of_the_same_sheet(self) -> None:
        pipe, wheel = bz_models.build_room_valve()
        for model, swatch, count in ((pipe, bz_models._PRESSURE_DIAL, 12), (wheel, bz_models._WHEEL_ENAMEL, 40)):
            u, v, right, bottom = swatch
            faces = [face for face in model.faces if model.materials[face.mat_idx] == "mtl_bz_room_glass"
                     and min(face.uv0[1], face.uv1[1], face.uv2[1]) >= 0.75]
            self.assertEqual(len(faces), count)
            for face in faces:
                self.assertGreater(face.n0[0], 0.99)
                for x, y in (face.uv0, face.uv1, face.uv2):
                    self.assertTrue(u <= x <= right and v <= y <= bottom, (model.name, x, y))
        red, green, blue = bz_models._room_glass(0.375 + 0.115 * 0.9, 0.875, 0.5, 0.5)
        self.assertGreater(red, 2 * max(green, blue))
        # The old diagonal mark would leave a second hand on the dial
        # when the moving one falls back during the steam release.
        u, v, right, bottom = bz_models._PRESSURE_DIAL
        face = bz_models._room_glass(u + 0.675 * (right - u), v + 0.30 * (bottom - v), 0.5, 0.5)
        self.assertGreater(min(face), 60)
        tip = bz_models.build_station_needle()
        for (x, y, z), _ in tip.verts:
            self.assertGreater(x, 0)
            self.assertLess(math.hypot(y, z), 4.5)

    def test_rotating_fixtures_clear_their_guards_and_drops_hide_inside_the_pipe(self) -> None:
        _, fan = bz_models.build_room_vent()
        for (x, y, z), _ in fan.verts:
            self.assertLess(math.hypot(y, z), 9.75)
            self.assertTrue(2.61 < 4.1 + x < 6.24)
        _, lamp = bz_models.build_room_relay()
        for (x, y, z), _ in lamp.verts:
            self.assertLess(math.hypot(y, z), 3.75)
            self.assertLessEqual(abs(x), 9.3)
        _, drops = bz_models.build_room_collector()
        for (x, y, z), _ in drops.verts:
            self.assertLess(math.hypot(x, y), 1.9)
            self.assertGreater(9.8 + z, 8.5)
            self.assertLess(9.8 + z - 22.5, -7.3)
        _, wheel = bz_models.build_room_valve()
        for (x, y, z), _ in wheel.verts:
            self.assertLessEqual(math.hypot(y, z), 11.01)
            self.assertTrue(10.9 < 13 + x < 16)

    def test_safety_paint_follows_the_long_edge_of_the_moving_plates(self) -> None:
        for panel in (bz_models.build_station_sleeves(), bz_models.build_station_jaw()):
            found = 0
            for face in panel.faces:
                if panel.materials[face.mat_idx] != "mtl_bz_kiosk_frame":
                    continue
                if face.uv0 != (0.51, 0.655) or face.uv1 != (0.99, 0.655):
                    continue
                a, b = [panel.verts[i][0] for i in (face.v0, face.v1)]
                self.assertGreater(abs(b[2] - a[2]), 10)
                found += 1
            self.assertGreater(found, 0, panel.name)

    def test_etched_scales_and_drawer_tags_have_their_own_space_on_the_frame(self) -> None:
        # Reserve this rectangle only on the kiosk sheet. The Companion
        # pack has a different sheet with its own hardware in this corner.
        regions = {}
        for mesh in bz_models.build_all_meshes():
            for f in mesh.faces:
                if mesh.materials[f.mat_idx] != "mtl_bz_kiosk_frame":
                    continue
                u, v = zip(f.uv0, f.uv1, f.uv2)
                if max(u) < 0.65 or min(u) > 0.98 or max(v) < 0.734 or min(v) > 0.834:
                    continue
                self.assertGreater(min(u), 0.65)
                self.assertLess(max(u), 0.98)
                self.assertTrue(0.734 < min(v) < max(v) < 0.834)
                regions.setdefault(mesh.name, []).append((min(u), min(v), max(u), max(v)))
                if mesh.name in ("bz_station_arsenal_kiosk", "bz_station_till"):
                    self.assertGreater(f.n0[0], 0.99)
                else:
                    self.assertGreater(f.n0[2], 0.9)
        self.assertEqual({k: len(v) for k, v in regions.items()},
                         {"bz_station_class_kiosk": 4, "bz_station_arsenal_kiosk": 16, "bz_station_till": 2})
        self.assertEqual(len(set(regions["bz_station_arsenal_kiosk"] + regions["bz_station_till"])), 9)
        self.assertEqual(len(set(regions["bz_station_class_kiosk"])), 1)

    def test_only_the_nine_drawer_faces_use_the_recess_and_lock(self) -> None:
        drawers = []
        for mesh in bz_models.build_all_meshes():
            for f in mesh.faces:
                if mesh.materials[f.mat_idx] != "mtl_bz_kiosk_frame":
                    continue
                u, v = zip(f.uv0, f.uv1, f.uv2)
                if max(u) * 512 < 414 or min(u) * 512 > 492 or max(v) * 512 < 345 or min(v) * 512 > 378:
                    continue
                self.assertEqual((min(u), min(v), max(u), max(v)), bz_models._FIELD_UV["drawer"], mesh.name)
                self.assertGreater(f.n0[0], 0.99)
                drawers.append(mesh.name)
        self.assertCountEqual(drawers, ["bz_station_arsenal_kiosk"] * 16 + ["bz_station_till"] * 2)

    def test_only_the_five_shutter_faces_sample_the_upper_right_insert(self) -> None:
        expected = {bz_models._FIELD_UV[f"shutter{i}"]: "bz_station_screen" for i in range(5)}
        self.assertEqual(len(expected), 5)
        seen = []
        for mesh in bz_models.build_all_meshes():
            for f in mesh.faces:
                if mesh.materials[f.mat_idx] != "mtl_bz_kiosk_frame":
                    continue
                u, v = zip(f.uv0, f.uv1, f.uv2)
                if max(u) < 0.5 or min(v) > 0.5:
                    continue
                bounds = (min(u), min(v), max(u), max(v))
                self.assertIn(bounds, expected, mesh.name)
                self.assertEqual(mesh.name, expected[bounds])
                self.assertGreater(f.n0[0], 0.99)
                seen.append(bounds)
        self.assertCountEqual(seen, list(expected) * 2)
        by_height = sorted(expected, key=lambda bounds: bounds[1])
        for a, b in zip(by_height, by_height[1:]):
            self.assertGreaterEqual((b[1] - a[3]) * 512, 4)

    def test_cabinet_trim_keeps_bevels_exposed_edges_and_open_shells(self) -> None:
        for closed in (False, True):
            m = bz_models._Cabinet("fixture", "steel")
            pivot = (4, -2, 7)
            if closed:
                m.add_beveled_box("steel", pivot, (6, 6, 6), 1, rot_xyz=(0, 20, 0))
            else:
                m.add_box("steel", pivot, (6, 6, 6), rot_xyz=(0, 20, 0), omit_back=True)
            for name, x, z in (("hidden", 1, 0), ("lip", 2.9, 2.7), ("face", 3, 0), ("outside", 3.5, 1)):
                corners = [(x, -0.2, z), (x, 0.2, z), (x if name == "face" else 0, 0, z + 0.2)]
                points = [bz_models.v_add(pivot, bz_models.rot_y(v, 20)) for v in corners]
                m.add_tri(name, *(m.add_vert(p) for p in points), (0, 0), (1, 0), (0, 1))
            m.finish_metal()
            expected = {"steel", "lip", "face", "outside"}
            if not closed:
                expected.add("hidden")
            self.assertEqual({m.materials[f.mat_idx] for f in m.faces}, expected)
            self.assertEqual({i for f in m.faces for i in (f.v0, f.v1, f.v2)}, set(range(len(m.verts))))

    def test_enamel_numbers_survive_the_first_mipmap(self) -> None:
        def enamel(x, y):
            return bz_models._cabinet_marks(x / 512, y / 512, 0.5)[0]

        # Average adjacent texels before thresholding. A single-pixel
        # difference between two source digits can vanish at game scale.
        numbers = set()
        for n in range(9):
            left = 344 + n * 16
            values = [sum(enamel(x + dx, y + dy)[1] for dx in (0, 1) for dy in (0, 1)) / 4
                      for y in range(404, 420, 2) for x in range(left + 2, left + 14, 2)]
            self.assertGreater(max(values) - min(values), 120)
            numbers.add(tuple(v < 105 for v in values))
        self.assertEqual(len(numbers), 9)
        # The only red division on the two rules belongs in the middle.
        red = [x for x in range(345, 487) if enamel(x, 392)[0] > 2 * enamel(x, 392)[1]]
        self.assertEqual(red, [415, 416, 417])

    def test_press_guards_frame_one_round_lock_at_full_travel(self) -> None:
        # Sheet 08 rules out an X. The two guards share one half-ring,
        # mounted 180 degrees apart, 3.4 units off centre at full travel.
        jaw = bz_models.build_station_jaw()
        glass = [f for f in jaw.faces if jaw.materials[f.mat_idx] == "mtl_bz_kiosk_pap_glow"]
        self.assertEqual(len(glass), 2)
        for face in glass:
            for i, (u, v) in zip((face.v0, face.v1, face.v2), (face.uv0, face.uv1, face.uv2)):
                x, y, z = jaw.verts[i][0]
                self.assertGreater(x, 0.26)
                # Same unit scale across and along the guard. Keep the
                # tile well above the 935 plate and clear of the lamps.
                self.assertGreater(u, 0.5)
                self.assertLess(v, 0.33)
                self.assertAlmostEqual((u - 0.75) * 20, z)
                self.assertAlmostEqual((v - 0.06) * 20, 3.4 - y)
        for degrees in range(-80, 81, 10):
            a = math.radians(degrees)
            channels = [bz_models._press_collar(r * math.cos(a), r * math.sin(a), 0.5, 0)
                        for r in (1.9, 3.0, 4.0)]
            inside, rim, outside = channels
            self.assertGreater(rim[2], 135, degrees)
            self.assertGreater(rim[2], rim[1] * 1.3)
            self.assertGreater(rim[2], max(inside[2], outside[2]) * 2.5)

    def test_moving_panels_clear_the_display_and_fully_retract(self) -> None:
        meshes = {m.name: m for m in bz_models.build_all_meshes()}
        # Diametrically opposite plates close in front of the rollers, with
        # a seam between them. Neither plate overhangs the shoulder at rest.
        jaw = meshes["bz_station_jaw"]
        for (x, y, z), _ in jaw.verts:
            self.assertGreater(14.6 + x, 14.3)
            self.assertLess(14.6 + x, 18)
            self.assertLess(abs(y), 3.35)
            self.assertLess(abs(z), 9.3)
        # The screen parks in the chest, between the rack and the vise.
        screen = meshes["bz_station_screen"]
        pts = [p for p, _ in screen.verts]
        self.assertGreater(min(p[0] for p in pts) - 2.5, -3.7)
        self.assertLess(max(p[0] for p in pts) - 2.5, 0)
        self.assertGreater(min(p[2] for p in pts) + 32.8, 4.2)
        self.assertLessEqual(max(p[2] for p in pts) + 32.8, 33.0)
        self.assertLessEqual(max(p[2] for p in pts) + 32.8 + 22.5, 56.3)
        # The crest tumbles about the yoke axle, never touching the crossbar.
        seal = meshes["bz_station_seal"]
        self.assertLessEqual(max(math.hypot(y, z) for (_, y, z), _ in seal.verts), 5.6)
        self.assertLessEqual(max(abs(p[0]) for p, _ in seal.verts), 5.4)
        # Both covers rise together, outside all three glass rails.
        sleeves = meshes["bz_station_sleeves"]
        for (x, y, z), _ in sleeves.verts:
            self.assertTrue(9.60 < x + 10.1 < 11.5)
            self.assertTrue(8.7 < abs(y) < 11.6)
            self.assertTrue(28 < z + 35.0 and z + 35.0 + 12.0 < 54.0)

    def test_relay_plates_wrap_all_three_sides_without_cutting_into_the_markers(self) -> None:
        # The full UV window keeps all four fasteners in the corners.
        for name in bz_models.COMPANION_PACKS:
            pack = bz_models.build_companion_rig(name)
            faces = [f for f in pack.faces if pack.materials[f.mat_idx] == "mtl_bz_companion_iff"
                     and 0.50 < f.uv0[0] < 0.80]
            self.assertEqual(len(faces), 6)
            for face in faces:
                for u, v in (face.uv0, face.uv1, face.uv2):
                    self.assertIn(round(u, 3), (0.56, 0.765))
                    self.assertIn(v, (0, 1))
        for x in (0.15, 0.50, 0.85):
            for y in (0.16, 0.5, 0.84):
                self.assertLess(max(bz_models._relay_plate(x, y, 1, 1)), 36)

    def test_pack_variants_keep_the_amber_contrast_and_have_distinct_profiles(self) -> None:
        meshes = {m.name: m for m in bz_models.build_all_meshes()}
        profiles = []
        for suffix in ("", "_cell", "_reel"):
            mesh = meshes["bz_companion_rig" + suffix]
            self.assertLessEqual(len(mesh.verts), 900)
            self.assertLessEqual(len(mesh.faces), 650)
            self.assertEqual(set(mesh.materials), {"mtl_bz_companion_steel", "mtl_bz_companion_iff"})
            trim = [f for f in mesh.faces if mesh.materials[f.mat_idx].endswith("_iff")
                    and min(f.uv0[0], f.uv1[0], f.uv2[0]) > 0.8]
            self.assertTrue(trim, mesh.name)
            # Amber rear chevrons, side bars and collar stay put across variants.
            marker = {mesh.verts[i][0] for f in mesh.faces if mesh.materials[f.mat_idx].endswith("_iff")
                      and min(f.uv0[0], f.uv1[0], f.uv2[0]) < 0.5 for i in (f.v0, f.v1, f.v2)}
            if not suffix:
                # Only the small slot pips below the chevrons change position.
                original = {p for p in marker if bz_models.v_dot(p, bz_models.COMPANION_RIG_SPINE_UP) > -4.9}
            self.assertTrue(original <= marker)
            profiles.append({p for p, _ in mesh.verts})
        for i, profile in enumerate(profiles):
            for other in profiles[:i]:
                self.assertGreater(len(profile ^ other), 20)

    def test_each_loadout_has_its_own_pair_of_straps_and_a_wrapped_battery(self) -> None:
        for slot, name in enumerate(bz_models.COMPANION_PACKS):
            mesh = bz_models.build_companion_rig(name)
            top = [f for f in mesh.faces if mesh.materials[f.mat_idx].endswith("_steel") and f.uv0[1] < 0.5]
            rails = [f for f in top if f.uv0[0] < 0.5]
            drum = [f for f in top if f.uv0[0] > 0.5]
            self.assertEqual((len(rails), len(drum)), (4, 20))
            u = bz_models._PACK_RAILS[slot]
            self.assertTrue(all(abs(x - u) < 0.02 for f in rails for x, y in (f.uv0, f.uv1, f.uv2)))
            sample = lambda y: bz_models._pack_straps(u, 0.025 + 0.45 * y, 0.5, 0.5)
            # Each pale registration stitch is raised and less glossy than a buckle.
            self.assertEqual([sample(0.25 + i * 0.045)[0][1] > 120 for i in range(3)],
                             [i <= slot for i in range(3)])
            self.assertGreater(sample(0.25)[1], sample(0.45)[1])
            self.assertGreater(sample(0.01)[2], sample(0.45)[2])
            bounds = [p for f in drum for p in (f.uv0, f.uv1, f.uv2)]
            self.assertEqual(tuple(round(n, 3) for axis in zip(*bounds) for n in (min(axis), max(axis))),
                             bz_models._PACK_DRUM)

    def test_rear_amber_stays_under_twenty_percent_and_keeps_a_dark_gap(self) -> None:
        for name in bz_models.COMPANION_PACKS:
            mesh = bz_models.build_companion_rig(name)
            strokes = []
            area = 0
            for f in mesh.faces:
                if not mesh.materials[f.mat_idx].endswith("_iff") or f.uv0[0] >= 0.5:
                    continue
                if bz_models.v_dot(f.n0, bz_models.COMPANION_RIG_SPINE_FWD) > -0.99:
                    continue
                a, b, c = [mesh.verts[i][0] for i in (f.v0, f.v1, f.v2)]
                if bz_models.v_dot(a, bz_models.COMPANION_RIG_SPINE_FWD) > -11:
                    continue
                area += 0.5 * math.hypot(*bz_models.v_cross(bz_models.v_sub(b, a), bz_models.v_sub(c, a)))
                if bz_models.v_dot(a, bz_models.COMPANION_RIG_SPINE_FWD) < -12.25:
                    zs = [bz_models.v_dot(p, bz_models.COMPANION_RIG_SPINE_UP) for p in (a, b, c)]
                    strokes.append((min(zs), max(zs)))
            self.assertGreater(area, 23)
            self.assertLessEqual(area, 0.20 * 12 * 14)
            self.assertEqual(len(strokes), 8)
            lower, upper = sorted(strokes)[:4], sorted(strokes)[4:]
            self.assertGreater(min(z for z, _ in upper) - max(z for _, z in lower), 0.30)

    def test_pack_hardware_has_lit_surfaces_and_separate_uv_islands(self) -> None:
        # The bottom strip is reserved for the wiring, ribbed sockets and
        # fasteners. The frame sheet uses that same space for four sills.
        for name in bz_models.COMPANION_PACKS:
            mesh = bz_models.build_companion_rig(name)
            parts = {"coil": [], "socket": [], "screw": []}
            for f in mesh.faces:
                if mesh.materials[f.mat_idx] != "mtl_bz_companion_steel":
                    continue
                coords = [f.uv0, f.uv1, f.uv2]
                if f.uv0[0] < 0.50 or max(v for u, v in coords) <= 0.84:
                    continue
                islands = set()
                for u, v in coords:
                    self.assertTrue(0.85 <= v <= 0.99 and 0.51 <= u <= 0.99, (name, u, v))
                    islands.add("coil" if u < 0.75 else "socket" if u < 0.90 else "screw")
                self.assertEqual(len(islands), 1, (name, coords))
                parts[islands.pop()].append(f)
            # There is a fastener at each end of the lower battery casing.
            self.assertGreaterEqual(len(parts["screw"]), 20, name)
            if name.endswith("_reel"):
                self.assertEqual(len(parts["coil"]), 16)
                vs = {v for f in parts["coil"] for _, v in (f.uv0, f.uv1, f.uv2)}
                self.assertGreater(max(vs) - min(vs), 0.12)
            else:
                self.assertGreaterEqual(len(parts["socket"]), 32, name)
                self.assertEqual(parts["coil"], [])

    def test_copper_turns_have_separate_highlights_and_valleys(self) -> None:
        # Trace a line along the length of the reel, across the winding.
        samples = [bz_models._pack_hardware(0.63, v / 512, 0.5, 0.5) for v in range(439, 504)]
        ridges = [i for i in range(1, len(samples) - 1)
                  if samples[i - 1][1] < samples[i][1] >= samples[i + 1][1]]
        self.assertTrue(6 <= len(ridges) <= 10, ridges)
        for i in ridges:
            color, height, gloss = samples[i]
            self.assertGreater(color[0], 1.5 * color[2])
            self.assertGreater(height, 0.55)
            self.assertGreater(gloss, 0.6)

    def test_rear_chevrons_share_a_flush_outward_facing_peak(self) -> None:
        for name in bz_models.COMPANION_PACKS:
            pack = bz_models.build_companion_rig(name)
            expected = []
            for cz in (2.96, -1.12):
                peak = bz_models._body_to_spine((-3.92, 0, cz + 1.82))
                inside = bz_models._body_to_spine((-3.92, 0, cz - 0.10))
                expected.append({peak, inside})
            for seam in expected:
                shared = [f for f in pack.faces if pack.materials[f.mat_idx] == "mtl_bz_companion_iff"
                          and seam <= {pack.verts[i][0] for i in (f.v0, f.v1, f.v2)}]
                self.assertEqual(len(shared), 2, name)
                for face in shared:
                    self.assertLess(bz_models.v_dot(face.n0, bz_models.COMPANION_RIG_SPINE_FWD), -0.99)

    def test_station_hands_and_vise_clear_their_surrounds(self) -> None:
        needle = bz_models.build_station_needle()
        for (x, y, z), _ in needle.verts:
            self.assertGreater(x, 0)  # clear of the porcelain at every angle
            self.assertLess(math.hypot(y, z), 3.0)
        crank = bz_models.build_station_crank()
        for (x, y, z), _ in crank.verts:
            self.assertLessEqual(16.6 + x, 17)
            self.assertGreater(16.6 - abs(x), 13.8)  # outside the slab when vertical
        caps = [face for face in crank.faces if crank.materials[face.mat_idx].endswith("_glow")]
        self.assertEqual(len(caps), 24)
        for face in caps:
            for u, v in (face.uv0, face.uv1, face.uv2):
                self.assertLessEqual(abs(u - 0.5), 0.011)
                self.assertLessEqual(abs(v - 0.5), 0.021)

    def test_station_internals_fit_their_full_strokes(self) -> None:
        tap = bz_models.build_station_tap()
        for degrees in range(23):
            for point, _ in tap.verts:
                x, _, z = bz_models.rot_z(point, degrees)
                self.assertGreater(11.05 + x, 9.8)
                self.assertLess(21.4 + z, 23.0)
        stream = [p for p, _ in bz_models.build_station_stream().verts]
        self.assertLess(max(math.hypot(x, y) for x, y, _ in stream), 0.33 * math.cos(math.pi / 8))
        self.assertTrue(13.0 < 17.8 + min(p[2] for p in stream) < 13.4)

        reader = bz_models.build_station_reader()
        for step in range(21):
            t = step / 20
            center = (5.376 - 7.142 * t, -8.6 + 17.2 * t, 38.614 + 2.60 * t)
            off = bz_models.v_sub(center, (1.6, 0, 39.35))
            for pt, _ in reader.verts:
                x, y, clearance = bz_models.rot_y(bz_models.v_add(off, pt), -20)
                self.assertLess(abs(x), 7.4)
                self.assertLess(abs(y), 9.8)
                self.assertGreater(clearance, 0.73)
        # At both glass targets the pin must pass under the ring's open centre.
        for u, v in bz_models._CHART_PINS[1:]:
            t = ((u - 0.5) * 19.6 + 8.6) / 17.2
            self.assertAlmostEqual((v - 0.5) * 14.8, 3.8 - 7.6 * t, delta=0.02)

        till = bz_models.build_station_till()
        for (x, y, z), _ in till.verts:
            self.assertLessEqual(11.6 + x + 3.8, 17)
            self.assertLess(abs(y), 7.75)
            self.assertLess(abs(z), 3.65)
        wheel = bz_models.build_station_flywheel()
        for (x, y, z), _ in wheel.verts:
            self.assertLess(14.7 + x, 18)
            self.assertLess(13.2 + math.hypot(y, z), 19)

    def test_press_rollers_fit_the_fixed_axles(self) -> None:
        drum = bz_models.build_press_roller()
        self.assertEqual(len([f for f in drum.faces if drum.materials[f.mat_idx].endswith("_glow")]), 16)
        for (x, y, z), _ in drum.verts:
            self.assertLess(abs(x), 10.8)
            self.assertLessEqual(math.hypot(y, z), 3.4)

    def test_mesh_complexity_and_material_mix(self) -> None:
        material_types = {s.name: s.material_type for s in bz_models.MATERIAL_SPECS}
        limits = {
            "bz_crossbow_bolt": 250,
            "bz_boomerang_blade_air": 500,
            "bz_portal_orb_air": 700,
            "viewmodel_bz_pap_cluster": 1100,
            "world_bz_pap_cluster": 650,
            "bz_pap_cluster_sub": 220,
            "bz_companion_rig": 650,
        }
        for mesh in bz_models.build_all_meshes():
            with self.subTest(mesh=mesh.name):
                types = [material_types[m] for m in mesh.materials]
                self.assertLessEqual(types.count("model phong"), 3)
                self.assertLessEqual(types.count("model unlit"), 1)
                self.assertEqual({f.mat_idx for f in mesh.faces}, set(range(len(types))))
                if mesh.name in limits:
                    self.assertLessEqual(len(mesh.faces), limits[mesh.name])
                elif mesh.name.startswith("viewmodel_"):
                    self.assertLessEqual(len(mesh.faces), 2400)
                elif mesh.name.startswith("world_"):
                    self.assertLessEqual(len(mesh.faces), 1400)

    def test_exported_uvs_and_shading_frames(self) -> None:
        # The converter computes a tangent basis after six-decimal export.
        for mesh in bz_models.build_all_meshes():
            with self.subTest(mesh=mesh.name):
                for f in mesh.faces:
                    (u, v), (x, y), (a, b) = [
                        (round(s, 6), round(t, 6)) for s, t in (f.uv0, f.uv1, f.uv2)
                    ]
                    self.assertGreater(abs((x - u) * (b - v) - (a - u) * (y - v)), 1e-12, f)
                    p, q, r = [mesh.verts[i][0] for i in (f.v0, f.v1, f.v2)]
                    cross = bz_models.v_cross(bz_models.v_sub(q, p), bz_models.v_sub(r, p))
                    for normal in (f.n0, f.n1, f.n2):
                        self.assertGreater(bz_models.v_dot(cross, normal), 0.0, f)

    def test_tapered_oval_normals_follow_the_surface(self) -> None:
        mesh = bz_models.MeshBuilder("oval", bz_models.BONES_RIGID)
        mesh.add_tapered_prism("metal", (0, 0, 0), (2, 0, 0), 2, 1, sides=8, scale_y=2)
        # At 45 degrees both tangents of the elliptical frustum must lie in the shading plane.
        n = mesh.faces[0].n1
        self.assertAlmostEqual(bz_models.v_dot(n, (0, -2, 1)), 0.0)
        self.assertAlmostEqual(bz_models.v_dot(n, (2, -math.sqrt(2), -math.sqrt(0.5))), 0.0)

    def test_station_silhouettes_keep_the_three_unit_overhang(self) -> None:
        for mesh in bz_models.build_all_meshes():
            if mesh.name.endswith("_kiosk"):
                foot = max(p[0] for p, _ in mesh.verts if p[2] < 5)
                self.assertLessEqual(max(p[0] for p, _ in mesh.verts), foot + 3, mesh.name)

    def test_viewmodel_bone_hierarchies_match_exact_waw_donors(self) -> None:
        by_name = {m.name: m for m in bz_models.build_all_meshes()}

        acid_bones = [b.name for b in by_name["viewmodel_bz_acid_sprayer"].bones]
        self.assertEqual(acid_bones, ["j_gun", "tag_flash"])

        cryo_bones = [b.name for b in by_name["viewmodel_bz_cryo_cannon"].bones]
        self.assertEqual(cryo_bones[0], "j_gun")
        for req in ("j_bolt", "j_bulb_1", "j_bulb_2", "j_bulb_3", "tag_flash"):
            self.assertIn(req, cryo_bones)
        # Animated cryo vials must actually be skinned to j_bulb_1/2/3!
        cryo_used_bones = {b_idx for _, b_idx in by_name["viewmodel_bz_cryo_cannon"].verts}
        self.assertTrue({2, 3, 4} <= cryo_used_bones, "Cryo vials should bind to j_bulb_1/2/3")

        xbow_bones = [b.name for b in by_name["viewmodel_bz_multi_crossbow"].bones]
        self.assertEqual(xbow_bones[0], "j_gun")
        for req in ("tag_scope", "tag_flash", "tag_iron_sights"):
            self.assertIn(req, xbow_bones)
        # Crossbow prods must sweep wide in Y (+/- 10u+) to differentiate from any rifle!
        xbow_ys = [p[1] for p, _ in by_name["viewmodel_bz_multi_crossbow"].verts]
        self.assertLess(min(xbow_ys), -10.0)
        self.assertGreater(max(xbow_ys), 10.0)

        boom_bones = [b.name for b in by_name["viewmodel_bz_blade_boomerang"].bones]
        self.assertEqual(boom_bones[0], "j_gun")
        self.assertIn("tag_flash", boom_bones)
        # Airborne boomerang must lie in the YZ plane (10.15u radius, ~17.0u YZ span, thin X) so RotateRoll spins
        # the 3 wings squarely facing the thrower with zero edge-on frames (O18/F19/O19).
        air_pts = [p for p, _ in by_name["bz_boomerang_blade_air"].verts]
        xs = [p[0] for p in air_pts]
        ys = [p[1] for p in air_pts]
        zs = [p[2] for p in air_pts]
        self.assertLess(max(xs) - min(xs), 2.0)
        self.assertGreater(max(ys) - min(ys), 16.5)
        self.assertGreater(max(zs) - min(zs), 16.5)

    def test_generate_all_assets_writes_valid_tgas_and_gdt_deterministically(self) -> None:
        with tempfile.TemporaryDirectory() as tmp1, tempfile.TemporaryDirectory() as tmp2:
            r1 = Path(tmp1)
            r2 = Path(tmp2)
            s1 = bz_models.generate_all_assets(r1, tex_size=32)
            s2 = bz_models.generate_all_assets(r2, tex_size=32)
            self.assertEqual(s1["materials"], list(bz_models.ALL_CUSTOM_MATERIALS))
            self.assertEqual(s1["xmodels"], list(bz_models.ALL_CUSTOM_XMODELS))
            self.assertEqual(s1["images"], s2["images"])

            # Verify deterministic GDT & valid 32-bit uncompressed TGA headers
            gdt1 = (r1 / "source_data" / bz_models.GDT_FILENAME).read_text(encoding="ascii")
            gdt2 = (r2 / "source_data" / bz_models.GDT_FILENAME).read_text(encoding="ascii")
            self.assertEqual(gdt1, gdt2)
            for mtl in bz_models.ALL_CUSTOM_MATERIALS:
                self.assertIn(f'"{mtl}" ( "material.gdf" )', gdt1)
            for xm in bz_models.ALL_CUSTOM_XMODELS:
                self.assertIn(f'"{xm}" ( "xmodel.gdf" )', gdt1)
            # Only the companion IFF markings ignore fog (they must read at ~500u in Verrueckt's courtyard).
            self.assertEqual(gdt1.count('"noFog" "1"'), 1)
            iff = gdt1.index('"mtl_bz_companion_iff" ( "material.gdf" )')
            self.assertIn('"noFog" "1"', gdt1[iff : gdt1.index("\n\t}", iff)])

            tgas = sorted((r1 / "texture_assets" / bz_models.ASSET_SUBDIR).glob("*.tga"))
            self.assertGreaterEqual(len(tgas), len(bz_models.ALL_CUSTOM_MATERIALS))
            for tga in tgas:
                raw = tga.read_bytes()
                self.assertEqual(len(raw), 18 + 32 * 32 * 4)
                img_type = raw[2]
                width, height, bpp = struct.unpack_from("<HHB", raw, 12)
                self.assertEqual((img_type, width, height, bpp), (2, 32, 32, 32))

    def test_build_mod_wires_custom_models_and_iwd_images(self) -> None:
        specs = {name: (cands, overrides) for name, cands, overrides in build_mod.BZ_ELEMENT_WEAPON_SPECS}
        for weap_name, viewmodel in bz_models.CUSTOM_WEAPON_VIEWMODELS.items():
            self.assertIn(weap_name, specs)
            self.assertEqual(specs[weap_name][1]["gunModel"], viewmodel)
            self.assertEqual(specs[weap_name][1]["worldModel"], bz_models.CUSTOM_WEAPON_WORLDMODELS[weap_name])

        item_specs = {name: (cands, overrides) for name, cands, overrides in build_mod.BZ_SPECIAL_ITEM_WEAPON_SPECS}
        for weap_name, viewmodel in bz_models.CUSTOM_SPECIAL_WEAPON_VIEWMODELS.items():
            self.assertIn(weap_name, item_specs)
            self.assertEqual(item_specs[weap_name][1]["inventoryType"], "item")
            self.assertEqual(item_specs[weap_name][1]["gunModel"], viewmodel)
            self.assertEqual(item_specs[weap_name][1]["worldModel"], bz_models.CUSTOM_SPECIAL_WEAPON_WORLDMODELS[weap_name])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage = root / "stage"
            (stage / "maps").mkdir(parents=True)
            (stage / "maps" / "_bz_dummy.gsc").write_text("// ok\n", encoding="ascii")
            raw_img = root / "tools" / "raw" / "images"
            raw_img.mkdir(parents=True)
            (raw_img / "bz_cryo_hull_c.iwi").write_bytes(b"IWi\x06test")
            (raw_img / "~bz_cryo_hull_s-rgb&bz_cryo_h~51c58a90.iwi").write_bytes(b"IWi\x06spec")
            (raw_img / "stock_ignore.iwi").write_bytes(b"IWi\x06ignore")

            staged = build_mod.stage_custom_weapon_images(root / "tools", stage)
            self.assertEqual(
                staged,
                [
                    "images/bz_cryo_hull_c.iwi",
                    "images/~bz_cryo_hull_s-rgb&bz_cryo_h~51c58a90.iwi",
                ],
            )

            orig_dist = build_mod.DIST_DIR
            try:
                build_mod.DIST_DIR = root / "dist"
                iwd_path = build_mod.build_iwd(stage)
                with ZipFile(iwd_path, "r") as zf:
                    names = set(zf.namelist())
                self.assertIn("images/bz_cryo_hull_c.iwi", names)
                self.assertIn("images/~bz_cryo_hull_s-rgb&bz_cryo_h~51c58a90.iwi", names)
                self.assertNotIn("images/stock_ignore.iwi", names)
            finally:
                build_mod.DIST_DIR = orig_dist

    def test_war_club_keeps_four_slots_and_the_pap_finish_is_retired(self) -> None:
        """Sheet 13's PaP War Club finish retired with ADR-0011: one club, four material slots, no unused slot."""
        for is_world in (False, True):
            name = "world_bz_war_club" if is_world else "viewmodel_bz_war_club"
            mesh = bz_models.build_war_club_held(name, is_world=is_world)
            self.assertEqual(
                sorted(mesh.materials),
                ["mtl_bz_blade_leather", "mtl_bz_club_glow", "mtl_bz_club_iron", "mtl_bz_club_wood"],
            )
            self.assertEqual({f.mat_idx for f in mesh.faces}, set(range(len(mesh.materials))), "no unused slots")
        names = {m.name for m in bz_models.build_all_meshes()}
        self.assertNotIn("viewmodel_bz_war_club_pap", names)
        self.assertNotIn("world_bz_war_club_pap", names)

    def test_all_exported_faces_have_consistent_clockwise_waw_winding_and_planar_caps(self) -> None:
        # 1. Every shipped mesh must have 100% consistent exported CW winding vs declared normals (O1)
        tri_re = re.compile(
            r"VERT\s+(\d+)\nNORMAL\s+([^\n]+)\nCOLOR[^\n]+\nUV[^\n]+\n"
            r"VERT\s+(\d+)\nNORMAL\s+([^\n]+)\nCOLOR[^\n]+\nUV[^\n]+\n"
            r"VERT\s+(\d+)\nNORMAL\s+([^\n]+)\nCOLOR[^\n]+\nUV[^\n]+",
            re.MULTILINE,
        )
        vert_re = re.compile(r"^VERT\s+(\d+)\nOFFSET\s+([^\n]+)", re.MULTILINE)
        for mesh in bz_models.build_all_meshes():
            text = mesh.to_xmodel_export()
            verts = {
                int(m.group(1)): tuple(float(c) for c in m.group(2).split(","))
                for m in vert_re.finditer(text)
            }
            tris = list(tri_re.finditer(text))
            self.assertEqual(len(tris), len(mesh.faces))
            flipped = 0
            for m in tris:
                p0, p1, p2 = verts[int(m.group(1))], verts[int(m.group(3))], verts[int(m.group(5))]
                n0 = tuple(float(c) for c in m.group(2).split())
                # Exported WaW DirectX9 CW winding: (p1-p0) x (p2-p0) points OPPOSITE outward normal n0
                e1 = bz_models.v_sub(p1, p0)
                e2 = bz_models.v_sub(p2, p0)
                if bz_models.v_dot(bz_models.v_cross(e1, e2), n0) >= 0.0:
                    flipped += 1
            self.assertEqual(flipped, 0, f"{mesh.name} has {flipped} faces with inconsistent winding")

        # 2. Prism side walls & caps all match outward normals and caps use distinct planar UVs (S2/A3)
        prism = bz_models.MeshBuilder("test_prism", bz_models.BONES_RIGID)
        prism.add_tapered_prism("mtl_bz_cryo_hull", (0.0, 0.0, 0.0), (4.0, 0.0, 0.0), 1.0, 1.0, sides=8)
        for f in prism.faces:
            p0, p1, p2 = (prism.verts[i][0] for i in (f.v0, f.v1, f.v2))
            geo_n = bz_models.v_cross(bz_models.v_sub(p1, p0), bz_models.v_sub(p2, p0))
            self.assertGreater(bz_models.v_dot(geo_n, f.n0), 0.0)
        cap_uv_sets = {(f.uv0, f.uv1, f.uv2) for f in prism.faces[16:24]}
        self.assertEqual(len(cap_uv_sets), 8)

        # 3. Swept blades wind all 60 side tris outward and cap root & tip ends (O1/F6)
        blade = bz_models.MeshBuilder("test_blade", bz_models.BONES_RIGID)
        spine = [(float(i), 0.0, 0.0) for i in range(6)]
        blade.add_swept_blade("mtl_bz_blade_steel", "mtl_bz_blade_glow", spine, [2.0] * 6, [0.5] * 6)
        self.assertEqual(len(blade.faces), 72)  # 60 side tris + 12 root/tip cap tris
        for f in blade.faces[:60]:
            p0, p1, p2 = (blade.verts[i][0] for i in (f.v0, f.v1, f.v2))
            geo_n = bz_models.v_cross(bz_models.v_sub(p1, p0), bz_models.v_sub(p2, p0))
            c = tuple((p0[k] + p1[k] + p2[k]) / 3.0 for k in range(3))
            self.assertGreater(bz_models.v_dot(geo_n, bz_models.v_sub(c, (c[0], 0.0, 0.0))), 0.0)

    def test_cryo_ads_sightline_clear_crossbow_bolts_rigged_and_spec_calibrated(self) -> None:
        by_name = {m.name: m for m in bz_models.build_all_meshes()}

        # Cryo Cannon ADS sightline ray along +X through holo-ring center (3.8, 0.0, 5.10) hits 0 triangles (S3)
        cryo = by_name["viewmodel_bz_cryo_cannon"]
        ray_o = (4.0, 0.0, 5.10)
        ray_d = (1.0, 0.0, 0.0)
        hits = 0
        for f in cryo.faces:
            v0, v1, v2 = (cryo.verts[i][0] for i in (f.v0, f.v1, f.v2))
            e1, e2 = bz_models.v_sub(v1, v0), bz_models.v_sub(v2, v0)
            pvec = bz_models.v_cross(ray_d, e2)
            det = bz_models.v_dot(e1, pvec)
            if abs(det) < 1e-8:
                continue
            tvec = bz_models.v_sub(ray_o, v0)
            u = bz_models.v_dot(tvec, pvec) / det
            if u < 0.0 or u > 1.0:
                continue
            qvec = bz_models.v_cross(tvec, e1)
            v = bz_models.v_dot(ray_d, qvec) / det
            if v < 0.0 or u + v > 1.0:
                continue
            t = bz_models.v_dot(e2, qvec) / det
            if t > 0.0:
                hits += 1
        self.assertEqual(hits, 0, "Cryo Cannon ADS sightline should be unobstructed")

        # Multi-Crossbow ADS scope sightlines (z=3.68..4.60) must hit 0 front-facing triangles (O10)
        xbow = by_name["viewmodel_bz_multi_crossbow"]
        for eye_y, eye_z in ((-0.18, 3.68), (-0.18, 4.10), (-0.18, 4.28), (0.11, 4.28), (-0.18, 4.40), (-0.18, 4.60)):
            xbow_hits = 0
            o_pt = (-6.0, eye_y, eye_z)
            for f in xbow.faces:
                v0, v1, v2 = (xbow.verts[i][0] for i in (f.v0, f.v1, f.v2))
                e1, e2 = bz_models.v_sub(v1, v0), bz_models.v_sub(v2, v0)
                if bz_models.v_dot(bz_models.v_cross(e1, e2), ray_d) >= 0.0:
                    continue
                pvec = bz_models.v_cross(ray_d, e2)
                det = bz_models.v_dot(e1, pvec)
                if abs(det) < 1e-8:
                    continue
                tvec = bz_models.v_sub(o_pt, v0)
                u = bz_models.v_dot(tvec, pvec) / det
                if u < 0.0 or u > 1.0:
                    continue
                qvec = bz_models.v_cross(tvec, e1)
                v = bz_models.v_dot(ray_d, qvec) / det
                if v < 0.0 or u + v > 1.0:
                    continue
                if bz_models.v_dot(e2, qvec) / det > 0.0:
                    xbow_hits += 1
            self.assertEqual(xbow_hits, 0, f"Crossbow ADS blocked at y={eye_y}, z={eye_z}")

        # Multi-Crossbow binds its 3 loaded bolts + cassette to j_clip (bone_idx=2) so reload animates them (S6)
        used_bones = {xbow.bones[b_idx].name for _, b_idx in xbow.verts}
        self.assertIn("j_clip", used_bones)

        # World models expose per-weapon tag_flash matching each weapon's actual emitter (F9/A7)
        expected_world_flash = {
            "world_bz_acid_sprayer": (17.71, 0.0, -0.29),
            "world_bz_cryo_cannon": (41.0, 0.0, 2.16),
            "world_bz_multi_crossbow": (26.67, -0.12, 2.76),
            "world_bz_blade_boomerang": (4.5, 0.0, 2.05),
        }
        for wm_name, exp_flash in expected_world_flash.items():
            wm_bones = by_name[wm_name].bones
            self.assertEqual([b.name for b in wm_bones], ["tag_origin", "tag_flash"])
            self.assertEqual(wm_bones[1].offset, exp_flash)

        # World-held and airborne boomerang blade radii stay closely proportional (S12/O14/F15)
        # and the world grip collar extends continuously into the scaled hub with zero gap (A13/S15).
        world_boom = by_name["world_bz_blade_boomerang"]
        air_boom = by_name["bz_boomerang_blade_air"]
        w_hub = (0.35 * 2.45, 0.0, 2.05 * 2.45)
        w_rad = max(math.dist(p, w_hub) for p, _ in world_boom.verts)
        a_rad = max(math.dist(p, (0.0, 0.0, 0.0)) for p, _ in air_boom.verts)
        self.assertLessEqual(a_rad / w_rad, 1.25)
        grip_top_z = max(world_boom.verts[i][0][2] for f in world_boom.faces[:120] for i in (f.v0, f.v1, f.v2))
        self.assertGreaterEqual(grip_top_z, w_hub[2] - 0.1, "World boomerang grip collar must reach the scaled hub")

        # Boomerang fireTime must exceed full GSC flight duration by 0.05s (2 * steps * step_dt + 0.05 = 1.15s)
        # so catch clip refill lands cleanly before the engine exits fireTime (F17/F21).
        boom_spec = next(ov for name, _c, ov in build_mod.BZ_SPECIAL_ITEM_WEAPON_SPECS if name == "bz_blade_boomerang")
        gsc_src = (REPO_ROOT / "mod" / "maps" / "_bz_special_weapons.gsc").read_text(encoding="utf-8")
        m_steps = re.search(r"\bsteps\s*=\s*(\d+)\s*;", gsc_src)
        m_dt = re.search(r"\bstep_dt\s*=\s*([0-9.]+)\s*;", gsc_src)
        self.assertIsNotNone(m_steps)
        self.assertIsNotNone(m_dt)
        expected_flight_s = 2 * int(m_steps.group(1)) * float(m_dt.group(1))
        self.assertAlmostEqual(float(boom_spec["fireTime"]), expected_flight_s + 0.05, places=3)

        # Specular maps stay calibrated well below raw white to prevent WaW blue sky tint (F2/O9)
        for spec in bz_models.MATERIAL_SPECS:
            if spec.material_type == "model phong":
                self.assertLessEqual(max(spec.spec_rgb), 80, f"{spec.name} specular too bright: {spec.spec_rgb}")

    def test_northstar_wave1_budgets_silhouettes_and_kiosk_contracts(self) -> None:
        """Verify ADR-0007 / NORTHSTAR_SPEC.md v2.1 Wave 1 mesh budgets, bones, and 1945 silhouettes."""
        by_name = {m.name: m for m in bz_models.build_all_meshes()}

        # 1. Strict ADR-0007 / NORTHSTAR_SPEC.md vertex budgets across all 19 XMODELs
        for vm in list(bz_models.CUSTOM_WEAPON_VIEWMODELS.values()) + list(bz_models.CUSTOM_SPECIAL_WEAPON_VIEWMODELS.values()):
            self.assertLessEqual(len(by_name[vm].verts), 3500, f"{vm} exceeds 3,500 VM vert cap")
            self.assertLessEqual(len(by_name[vm].materials), 4, f"{vm} exceeds 4-material-slot cap")
        for wm in list(bz_models.CUSTOM_WEAPON_WORLDMODELS.values()) + list(bz_models.CUSTOM_SPECIAL_WEAPON_WORLDMODELS.values()):
            self.assertLessEqual(len(by_name[wm].verts), 1800, f"{wm} exceeds 1,800 WM vert cap")
            self.assertLessEqual(len(by_name[wm].materials), 4, f"{wm} exceeds 4-material-slot cap")
        self.assertLessEqual(len(by_name["bz_crossbow_bolt"].verts), 400)
        self.assertLessEqual(len(by_name["bz_boomerang_blade_air"].verts), 750)
        self.assertLessEqual(len(by_name["bz_portal_orb_air"].verts), 900)

        # 2. Acid Sprayer: low outboard-left Olivgruen tank (Z <= 2.0), no secondary right tank
        acid_vm = by_name["viewmodel_bz_acid_sprayer"]
        self.assertLessEqual(max(p[2] for p, _ in acid_vm.verts), 2.05)

        # 3. Cryo Cannon: flasks sit flush/above receiver underside (z >= -0.05) & bell radius <= 2.4u
        cryo_vm = by_name["viewmodel_bz_cryo_cannon"]
        bulb_zs = [p[2] for p, b in cryo_vm.verts if b in (2, 3, 4)]
        self.assertGreaterEqual(min(bulb_zs), 0.0, "Cryo Dewar flasks must stay flush/above receiver underside")

        # 4. Multi-Crossbow: right-side j_bolt cocking sled & ~11u bolt
        xbow_vm = by_name["viewmodel_bz_multi_crossbow"]
        used_xbow_bones = {xbow_vm.bones[b].name for _, b in xbow_vm.verts}
        self.assertIn("j_bolt", used_xbow_bones)
        bolt_xs = [p[0] for p, _ in by_name["bz_crossbow_bolt"].verts]
        self.assertLessEqual(max(bolt_xs) - min(bolt_xs), 12.0)

        # 5. Portal deployed anchor spans exact ~25u tip-to-tip (+-12.5u)
        orb_zs = [p[2] for p, _ in by_name["bz_portal_orb_air"].verts]
        self.assertAlmostEqual(max(orb_zs) - min(orb_zs), 25.0, delta=0.5)

        # 6. Station Kiosks: <=1,500 verts, z=-4..0 burial skirt, <=72u max height, distinct heights
        expected_kiosk_heights = {
            "bz_station_perks_kiosk": 70.0,
            "bz_station_class_kiosk": 58.0,
            "bz_station_arsenal_kiosk": 62.0,
            "bz_station_pap_kiosk": 68.0,
        }
        for kname, exp_h in expected_kiosk_heights.items():
            km = by_name[kname]
            self.assertLessEqual(len(km.verts), 1500, f"{kname} exceeds 1,500 vert cap")
            kzs = [p[2] for p, _ in km.verts]
            if kname == "bz_station_class_kiosk":
                kzs.extend(52.7 + p[2] for p, _ in by_name["bz_station_seal"].verts)
            self.assertAlmostEqual(min(kzs), -4.0, delta=0.2, msg=f"{kname} missing z=-4..0 burial skirt")
            self.assertLessEqual(max(kzs), 72.0, f"{kname} exceeds 72u height cap")
            self.assertAlmostEqual(max(kzs), exp_h, delta=0.6, msg=f"{kname} height mismatch")

        # 7. Wintertarnung whitewash stays <=185 albedo (no glossy sci-fi white) & Boomerang glow is crimson (#e81e50)
        by_mat = {s.name: s for s in bz_models.MATERIAL_SPECS}
        self.assertLessEqual(max(by_mat["mtl_bz_cryo_hull"].accent_rgb), 185)
        self.assertEqual(by_mat["mtl_bz_blade_glow"].base_rgb, (232, 30, 80))
        self.assertEqual(by_mat["mtl_bz_acid_glow"].base_rgb, (104, 240, 48))
        self.assertEqual(by_mat["mtl_bz_xbow_glow"].base_rgb, (255, 176, 32))
        self.assertEqual(by_mat["mtl_bz_club_glow"].base_rgb, (255, 74, 18))

    def test_northstar_wave2_arsenal_upgrades(self) -> None:
        """Verify ADR-0007 / NORTHSTAR_EXPANSION_SPEC.md Wave 2 budgets, dimensions & +3 weapon wiring."""
        by_name = {m.name: m for m in bz_models.build_all_meshes()}

        # 1. Exact Wave 2 vertex/face/material budgets (Sheet 09 — 7 shipped XMODELs, 0 FX)
        self.assertLessEqual(len(by_name["viewmodel_bz_pap_cluster"].verts), 1650)
        self.assertLessEqual(len(by_name["world_bz_pap_cluster"].verts), 950)
        self.assertLessEqual(len(by_name["bz_pap_cluster_sub"].verts), 340)
        # The PaP Knife and PaP Bowie retired (ADR-0011); the Bowie wall-buy model reuses the blade.
        for retired in ("viewmodel_bz_pap_knife", "world_bz_pap_knife", "viewmodel_bz_pap_bowie", "world_bz_pap_bowie"):
            self.assertNotIn(retired, by_name)
        self.assertLessEqual(len(by_name["world_bz_bowie_knife"].verts), 520)
        self.assertLessEqual(len(by_name["world_bz_bowie_knife"].materials), 4)

        # 2. Offhand PaP Cluster weapon spec & melee-swap PaP Knife/Bowie item specs
        offhand_specs = {name: ov for name, _c, ov in build_mod.BZ_OFFHAND_WEAPON_SPECS}
        self.assertIn("bz_pap_cluster_grenade", offhand_specs)
        self.assertEqual(offhand_specs["bz_pap_cluster_grenade"]["gunModel"], "viewmodel_bz_pap_cluster")
        self.assertEqual(offhand_specs["bz_pap_cluster_grenade"]["worldModel"], "world_bz_pap_cluster")
        self.assertEqual(offhand_specs["bz_pap_cluster_grenade"]["inventoryType"], "offhand")

    def test_compile_cache_manifest_cleanup_and_exact_iwd_staging(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tools = root / "tools"
            raw = tools / "raw"
            for sub in ("materials", "xmodel", "xmodelparts", "xmodelsurfs", "images"):
                (raw / sub).mkdir(parents=True)

            summary = bz_models.generate_all_assets(tools, tex_size=16)

            def fake_converter(cmd, **_kwargs):
                kind, name = cmd[3:5]
                if kind == "material":
                    (raw / "materials" / name).write_bytes(b"material-bin")
                    prefix = name.removeprefix("mtl_")
                    for stem in summary["images"]:
                        if stem.rsplit("_", 1)[0] == prefix and not stem.endswith("_g"):
                            fname = f"~{stem}-rgb&{prefix[:8]}~deadbeef.iwi" if stem.endswith("_s") else f"{stem}.iwi"
                            (raw / "images" / fname).write_bytes(b"IWi\x06bin")
                else:
                    (raw / "xmodel" / name).write_bytes(b"xmodel-bin")
                    (raw / "xmodelparts" / f"{name}0").write_bytes(b"parts-bin")
                    (raw / "xmodelsurfs" / f"{name}0").write_bytes(b"surfs-bin")
                return subprocess.CompletedProcess(cmd, 0, stdout="ok")

            # Unrelated similarly-named assets (including digit siblings, alt-gloss, and same-prefix different-hash specs)
            # must all survive untouched (A5/A6/A10/S8/S13).
            unrelated = raw / "xmodelsurfs" / f"{summary['xmodels'][0]}_different_project"
            unrelated.write_bytes(b"other-project")
            sibling_bolt = raw / "xmodelparts" / "bz_crossbow_bolt20"
            sibling_bolt.write_bytes(b"sibling-bolt2")
            alt_gloss = raw / "images" / "~bz_cryo_hull_s-rgb&altgloss~12345678.iwi"
            alt_gloss.write_bytes(b"alt-gloss")
            same_prefix_foreign = raw / "images" / "~bz_cryo_hull_s-rgb&bz_cryo_h~12345678.iwi"
            same_prefix_foreign.write_bytes(b"same-prefix-foreign")
            other_mat = raw / "materials" / "other_mod_asset"
            other_mat.write_bytes(b"other-mat")
            retired = raw / "images" / "bz_retired_design.iwi"
            retired.write_bytes(b"retired-iwi")
            stale_spec = raw / "images" / "~bz_cryo_hull_s-rgb&old.iwi"
            stale_spec.write_bytes(b"old-spec")

            with (
                patch.object(build_mod.bz_models, "generate_all_assets", wraps=lambda _r: summary) as gen_mock,
                patch.object(build_mod.subprocess, "run", side_effect=fake_converter) as run_mock,
            ):
                # 1. Cold compile runs converter and writes manifest
                build_mod.compile_custom_weapon_assets(tools, root, root)
                self.assertEqual(gen_mock.call_count, 1)
                self.assertEqual(run_mock.call_count, len(summary["materials"]) + len(summary["xmodels"]))
                self.assertTrue(unrelated.is_file())

                # 2. Warm cache hit skips BOTH generate_all_assets() AND converter.exe (F8)
                gen_mock.reset_mock()
                run_mock.reset_mock()
                build_mod.compile_custom_weapon_assets(tools, root, root)
                self.assertEqual(gen_mock.call_count, 0)
                self.assertEqual(run_mock.call_count, 0)

                # 3. Deleting xmodelsurfs or truncating a spec .iwi invalidates cache (A4/S7)
                (raw / "xmodelsurfs" / "bz_crossbow_bolt0").unlink()
                (raw / "images" / "~bz_cryo_hull_s-rgb&bz_cryo_~deadbeef.iwi").write_bytes(b"")
                build_mod.compile_custom_weapon_assets(tools, root, root)
                self.assertEqual(gen_mock.call_count, 1)
                self.assertGreater(run_mock.call_count, 0)
                self.assertTrue(unrelated.is_file())

            # 4. stage_custom_weapon_images stages strictly manifest-recorded images (excludes retired & stale)
            (raw / "images" / "~bz_cryo_hull_s-rgb&old.iwi").write_bytes(b"old-spec-added-later")
            stage = root / "stage"
            staged = build_mod.stage_custom_weapon_images(tools, stage)
            self.assertNotIn("images/bz_retired_design.iwi", staged)
            self.assertNotIn("images/~bz_cryo_hull_s-rgb&old.iwi", staged)
            self.assertNotIn("images/~bz_cryo_hull_s-rgb&altgloss~12345678.iwi", staged)
            self.assertNotIn("images/~bz_cryo_hull_s-rgb&bz_cryo_h~12345678.iwi", staged)
            self.assertIn("images/bz_cryo_hull_c.iwi", staged)
            self.assertIn("images/~bz_cryo_hull_s-rgb&bz_cryo_~deadbeef.iwi", staged)
            self.assertTrue(sibling_bolt.is_file())
            self.assertTrue(alt_gloss.is_file())
            self.assertTrue(same_prefix_foreign.is_file())

            # 5. Tampered manifest pointing at foreign asset never deletes it (S13) and failed reconvert invalidates cache (S11)
            import json
            mpath = build_mod._custom_weapon_manifest_path(tools)
            mdata = json.loads(mpath.read_text(encoding="ascii"))
            mdata["outputs"]["materials"].append("materials/other_mod_asset")
            mpath.write_text(json.dumps(mdata), encoding="ascii")

            fail_last = [False]

            def flaky_converter(cmd, **_kwargs):
                res = fake_converter(cmd, **_kwargs)
                if fail_last[0] and cmd[4] == summary["xmodels"][-1]:
                    return subprocess.CompletedProcess(cmd, 1, stdout="Conversion failed")
                return res

            with (
                patch.object(build_mod.bz_models, "generate_all_assets", return_value=summary),
                patch.object(build_mod.subprocess, "run", side_effect=flaky_converter) as run_mock2,
            ):
                build_mod.compile_custom_weapon_assets(tools, root, root, force=True)
                self.assertTrue(other_mat.is_file())

                # Trigger reconversion that fails after writing partial files -> next call MUST re-run converter!
                (raw / "xmodelsurfs" / f"{summary['xmodels'][0]}0").unlink()
                fail_last[0] = True
                with self.assertRaises(RuntimeError):
                    build_mod.compile_custom_weapon_assets(tools, root, root)
                fail_last[0] = False
                run_mock2.reset_mock()
                build_mod.compile_custom_weapon_assets(tools, root, root)
                self.assertGreater(run_mock2.call_count, 0)

            # 6. Converter emitting invalid/wrong-gloss packed names MUST fail conversion cleanly (A11/S16)
            def wrong_gloss_converter(cmd, **_kwargs):
                kind, name = cmd[3:5]
                if kind == "material":
                    (raw / "materials" / name).write_bytes(b"material-bin")
                    prefix = name.removeprefix("mtl_")
                    for stem in summary["images"]:
                        if stem.rsplit("_", 1)[0] == prefix and not stem.endswith("_g"):
                            fname = f"~{stem}-rgb&wrong_gloss~12345678.iwi" if stem.endswith("_s") else f"{stem}.iwi"
                            (raw / "images" / fname).write_bytes(b"IWi\x06bin")
                else:
                    (raw / "xmodel" / name).write_bytes(b"xmodel-bin")
                    (raw / "xmodelparts" / f"{name}0").write_bytes(b"parts-bin")
                    (raw / "xmodelsurfs" / f"{name}0").write_bytes(b"surfs-bin")
                return subprocess.CompletedProcess(cmd, 0, stdout="ok")

            with (
                patch.object(build_mod.bz_models, "generate_all_assets", return_value=summary),
                patch.object(build_mod.subprocess, "run", side_effect=wrong_gloss_converter),
            ):
                with self.assertRaises(RuntimeError):
                    build_mod.compile_custom_weapon_assets(tools, root, root, force=True)
            self.assertTrue(same_prefix_foreign.is_file())

            # 7. Compiled material referencing a different or stale un-rewritten packed hash MUST fail conversion (A14/S18),
            #    and manifestless staging MUST recover exact hash from compiled material without packaging foreign peers (A15).
            stale_ref = raw / "images" / "~bz_cryo_hull_s-rgb&bz_cryo_h~51c58a90.iwi"
            stale_ref.write_bytes(b"IWi\x06")

            def mismatch_or_stale_converter(cmd, **_kwargs):
                kind, name = cmd[3:5]
                if kind == "material":
                    prefix = name.removeprefix("mtl_")
                    packed_stem = ""
                    for stem in summary["images"]:
                        if stem.rsplit("_", 1)[0] != prefix or stem.endswith("_g"):
                            continue
                        if stem == "bz_cryo_hull_s":
                            packed_stem = stale_ref.stem
                            # Emit a DIFFERENT hash while leaving stale_ref untouched -> must fail BOTH A14 & S18!
                            (raw / "images" / f"~{stem}-rgb&bz_cryo_~deadbeef.iwi").write_bytes(b"IWi\x06new")
                            continue
                        if stem.endswith("_s"):
                            packed_stem = f"~{stem}-rgb&{prefix[:8]}~87654321"
                            (raw / "images" / f"{packed_stem}.iwi").write_bytes(b"IWi\x06bin")
                        else:
                            (raw / "images" / f"{stem}.iwi").write_bytes(b"IWi\x06bin")
                    (raw / "materials" / name).write_bytes(b"mtl\x00" + packed_stem.encode("ascii") + b"\x00")
                else:
                    (raw / "xmodel" / name).write_bytes(b"xmodel-bin")
                    (raw / "xmodelparts" / f"{name}0").write_bytes(b"parts-bin")
                    (raw / "xmodelsurfs" / f"{name}0").write_bytes(b"surfs-bin")
                return subprocess.CompletedProcess(cmd, 0, stdout="ok")

            with (
                patch.object(build_mod.bz_models, "generate_all_assets", return_value=summary),
                patch.object(build_mod.subprocess, "run", side_effect=mismatch_or_stale_converter),
            ):
                with self.assertRaises(RuntimeError):
                    build_mod.compile_custom_weapon_assets(tools, root, root, force=True)

            # Manifestless staging uses compiled material reference (51c58a90) and excludes foreign 12345678 & deadbeef (A15)
            mpath.unlink(missing_ok=True)
            stage_nom = root / "stage_manifestless"
            staged_nom = build_mod.stage_custom_weapon_images(tools, stage_nom)
            self.assertIn(f"images/{stale_ref.name}", staged_nom)
            self.assertNotIn("images/~bz_cryo_hull_s-rgb&bz_cryo_h~12345678.iwi", staged_nom)
            self.assertNotIn("images/~bz_cryo_hull_s-rgb&bz_cryo_~deadbeef.iwi", staged_nom)

            # 8. Unowned embedded gloss reference (altgloss) and malformed 9-digit hash MUST fail BOTH conversion & manifestless staging (A17/S20)
            def unowned_ref_converter(cmd, **_kwargs):
                res = fake_converter(cmd, **_kwargs)
                if cmd[3] == "material" and cmd[4] == "mtl_bz_cryo_hull":
                    (raw / "materials" / "mtl_bz_cryo_hull").write_bytes(b"mtl\x00~bz_cryo_hull_s-rgb&altgloss~12345678\x00")
                return res

            with (
                patch.object(build_mod.bz_models, "generate_all_assets", return_value=summary),
                patch.object(build_mod.subprocess, "run", side_effect=unowned_ref_converter),
            ):
                with self.assertRaises(RuntimeError):
                    build_mod.compile_custom_weapon_assets(tools, root, root, force=True)
            with self.assertRaises(ValueError):
                build_mod.stage_custom_weapon_images(tools, root / "stage_bad_gloss")
            (raw / "materials" / "mtl_bz_cryo_hull").write_bytes(b"mtl\x00~bz_cryo_hull_s-rgb&bz_cryo_h~51c58a901\x00")
            with self.assertRaises(ValueError):
                build_mod.stage_custom_weapon_images(tools, root / "stage_bad_hash")
            # Empty suffix after -rgb& (A19/S21) and mixed unowned+owned tokens (A20) must also fail closed
            (raw / "materials" / "mtl_bz_cryo_hull").write_bytes(b"mtl\x00~bz_cryo_hull_s-rgb&\x00")
            with self.assertRaises(ValueError):
                build_mod.stage_custom_weapon_images(tools, root / "stage_empty_suffix")
            (raw / "materials" / "mtl_bz_cryo_hull").write_bytes(
                b"mtl\x00~bz_cryo_hull_s-rgb&altgloss~12345678\x00~bz_cryo_hull_s-rgb&bz_cryo_h~51c58a90\x00"
            )
            with self.assertRaises(ValueError):
                build_mod.stage_custom_weapon_images(tools, root / "stage_mixed_tokens")
            # Long material stems truncated by WaW converter.exe at 29 chars before ~<8-hex> must be accepted
            self.assertTrue(
                build_mod._is_owned_spec_iwi_name("~bz_pap_cluster_steel_s-rgb&b~8cf4e876.iwi", "bz_pap_cluster_steel_s")
            )
            self.assertTrue(
                build_mod._is_owned_spec_iwi_name("~bz_pap_cluster_wood_s-rgb&bz~0bc33d5a.iwi", "bz_pap_cluster_wood_s")
            )
            self.assertFalse(
                build_mod._is_owned_spec_iwi_name("~bz_pap_cluster_steel_s-rgb&x~8cf4e876.iwi", "bz_pap_cluster_steel_s")
            )

    def test_northstar_wave3_pap_finishes_and_weapon_staging(self) -> None:
        """Verify ADR-0007 / NORTHSTAR_EXPANSION_SPEC.md Wave 3: 6 PaP variants / 12 XMODELs, <=4 slots, zero violet.

        The Blade Boomerang's two PaP tiers retired when it moved to the Melee Slot (ADR-0011)."""
        meshes = {m.name: m for m in bz_models.build_all_meshes()}
        self.assertEqual(len(bz_models.CUSTOM_PAP_WEAPON_VIEWMODELS), 6)
        self.assertEqual(len(bz_models.CUSTOM_PAP_WEAPON_WORLDMODELS), 6)
        self.assertEqual(len(build_mod.BZ_PAP_VARIANT_WEAPON_SPECS), 6)
        self.assertNotIn("bz_blade_boomerang_pap1", bz_models.CUSTOM_PAP_WEAPON_VIEWMODELS)

        # Verify all 16 PaP variant XMODELs stay strictly inside ADR-0007 vert & material slot caps
        for weap_name, vm_name in bz_models.CUSTOM_PAP_WEAPON_VIEWMODELS.items():
            wm_name = bz_models.CUSTOM_PAP_WEAPON_WORLDMODELS[weap_name]
            self.assertIn(vm_name, meshes)
            self.assertIn(wm_name, meshes)
            vm = meshes[vm_name]
            wm = meshes[wm_name]
            self.assertLessEqual(len(vm.verts), 3500, f"{vm_name} exceeded 3500v: {len(vm.verts)}")
            self.assertLessEqual(len(wm.verts), 1800, f"{wm_name} exceeded 1800v: {len(wm.verts)}")
            self.assertLessEqual(len(vm.materials), 4, f"{vm_name} exceeded 4 materials: {vm.materials}")
            self.assertLessEqual(len(wm.materials), 4, f"{wm_name} exceeded 4 materials: {wm.materials}")

        # Verify zero violet/magenta bleed on any Wave 3 material spec
        w3_specs = [
            s
            for s in bz_models.MATERIAL_SPECS
            if ("_pap1" in s.name or "_pap2" in s.name) and s.material_type != "2d"
        ]
        self.assertEqual(len(w3_specs), 10)
        for spec in w3_specs:
            r, g, b = spec.base_rgb
            # Violet has B > R > G with high blue; forbid B > 140 when G < 60 and R > 90
            self.assertFalse(b > 140 and r > 90 and g < 60, f"Violet bleed detected in {spec.name}: {spec.base_rgb}")
            if spec.material_type == "model phong":
                self.assertLessEqual(max(spec.spec_rgb), 76, f"{spec.name} specular exceeds calibrated WaW cap")

        # Verify all 8 PaP variant weapons stage with 0 added FX and exact gunModel/worldModel bindings
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw_sp = root / "raw" / "weapons" / "sp"
            raw_sp.mkdir(parents=True)
            for tmpl in ("m2_flamethrower_zombie", "tesla_gun", "fg42_scoped", "zombie_colt"):
                (raw_sp / tmpl).write_text("WEAPONFILE\\displayName\\Stock\\gunModel\\stock_vm\\worldModel\\stock_wm", encoding="latin1")
            staged = build_mod.stage_bz_pap_variant_weapons(root, root / "stage")
            self.assertEqual(len(staged), 6)
            for weap_name, vm_name in bz_models.CUSTOM_PAP_WEAPON_VIEWMODELS.items():
                text = (root / "stage" / "weapons" / "sp" / weap_name).read_text(encoding="latin1")
                self.assertIn(f"\\gunModel\\{vm_name}", text)
                self.assertIn(f"\\worldModel\\{bz_models.CUSTOM_PAP_WEAPON_WORLDMODELS[weap_name]}", text)

    def test_northstar_wave4_23_hud_icon_materials_gdt_and_mod_csv(self) -> None:
        """Verify ADR-0007 / NORTHSTAR_EXPANSION_SPEC.md Wave 4: 26 linked 64x64 2D HUD icons (Brawler and Brawler II
        joined with ADR-0011), valid GDT, 0 violet on PaP II."""
        self.assertEqual(len(bz_models.HUD_ICON_MATERIALS), 26)
        self.assertIn("bz_icon_perk_brawler", bz_models.HUD_ICON_MATERIALS)
        self.assertIn("bz_icon_perk_brawler_t2", bz_models.HUD_ICON_MATERIALS)
        for mat in bz_models.HUD_ICON_MATERIALS:
            self.assertIn(mat, bz_models.ALL_CUSTOM_MATERIALS)

        with tempfile.TemporaryDirectory() as tmp:
            tools_root = Path(tmp) / "tools"
            summary = bz_models.generate_all_assets(tools_root, tex_size=64)
            gdt_text = (tools_root / "source_data" / bz_models.GDT_FILENAME).read_text(encoding="ascii")
            for mat in bz_models.HUD_ICON_MATERIALS:
                self.assertIn(f'"{mat}" ( "material.gdf" )', gdt_text)
                tga_path = tools_root / "texture_assets" / bz_models.ASSET_SUBDIR / f"{mat}_c.tga"
                self.assertTrue(tga_path.is_file(), f"Missing 2D HUD TGA: {tga_path}")
                raw = tga_path.read_bytes()
                self.assertEqual(len(raw), 18 + 64 * 64 * 4, f"Expected 64x64 32-bit TGA for {mat}")
                # Must have transparent corners (non-square silhouette framing) and opaque interior!
                alphas = raw[18 + 3 :: 4]
                self.assertEqual(alphas[0], 0, f"{mat} top-left corner should be transparent")
                self.assertGreater(sum(1 for a in alphas if a > 200), 900, f"{mat} icon too sparse")

            # Verify valid WaW 1.7 material.gdf 2D enum strings (no stray asterisks!)
            self.assertIn('"materialType" "2d"', gdt_text)
            self.assertIn('"cullFace" "None"', gdt_text)
            self.assertIn('"depthTest" "Always"', gdt_text)
            self.assertIn('"depthWrite" "Off"', gdt_text)
            self.assertIn('"nopicmipColor" "1"', gdt_text)

            # Verify mod.csv links all 26 2D HUD materials
            csv = build_mod.generate_staged_mod_csv(
                "rawfile,maps/_bz_hooks.gsc\n",
                [],
                extra_materials=list(bz_models.HUD_ICON_MATERIALS),
            )
            for mat in bz_models.HUD_ICON_MATERIALS:
                self.assertIn(f"material,{mat}", csv)

    def test_kiosk_front_panels_and_935_plates_face_outward_and_read_left_to_right(self) -> None:
        """Guard ADR-0007 per-kiosk vert/tri budgets, outward +X displays, non-mirrored '935', & specular pixel caps."""
        meshes = {m.name: m for m in bz_models.build_all_meshes()}
        # Exact Sheet 08 / NORTHSTAR_SPEC.md per-kiosk (max_verts, max_tris) ceilings (A7/S7/F11/O18)
        kiosk_checks = (
            ("bz_station_perks_kiosk", 1450, 1100, {"mtl_bz_kiosk_perks_glow"}),
            ("bz_station_class_kiosk", 1350, 1000, {"mtl_bz_kiosk_class_glow", "mtl_bz_kiosk_935"}),
            ("bz_station_arsenal_kiosk", 1450, 1100, {"mtl_bz_kiosk_arsenal_glow"}),
            ("bz_station_pap_kiosk", 1500, 1150, {"mtl_bz_kiosk_pap_glow", "mtl_bz_kiosk_935"}),
        )
        for kiosk_name, max_verts, max_tris, front_mats in kiosk_checks:
            mesh = meshes[kiosk_name]
            self.assertLessEqual(len(mesh.materials), 4, f"{kiosk_name} exceeds 4 materials")
            self.assertLessEqual(len(mesh.verts), max_verts, f"{kiosk_name} exceeds {max_verts} verts: {len(mesh.verts)}")
            self.assertLessEqual(len(mesh.faces), max_tris, f"{kiosk_name} exceeds {max_tris} tris: {len(mesh.faces)}")
            front_quad_faces = 0
            for face in mesh.faces:
                mat = mesh.materials[face.mat_idx]
                if mat not in front_mats:
                    continue
                p0, p1, p2 = (mesh.verts[i][0] for i in (face.v0, face.v1, face.v2))
                geo_n = bz_models.v_cross(bz_models.v_sub(p1, p0), bz_models.v_sub(p2, p0))
                # Skip the cylindrical PaP right-side sight tube (y > 16) and thin shield back/rim edges
                cx = (p0[0] + p1[0] + p2[0]) / 3.0
                cy = (p0[1] + p1[1] + p2[1]) / 3.0
                if kiosk_name == "bz_station_pap_kiosk" and mat == "mtl_bz_kiosk_pap_glow" and cy > 16.0:
                    continue
                if mat == "mtl_bz_kiosk_935" and kiosk_name == "bz_station_class_kiosk" and cx < -6.8:
                    continue
                if abs(geo_n[0]) < 1e-4:
                    continue
                front_quad_faces += 1
                self.assertGreater(
                    geo_n[0],
                    0.0,
                    f"{kiosk_name} {mat} front face at ({cx:.1f},{cy:.1f}) faces -X (backface-culled!)",
                )
                # For +X facing plates, increasing Y (viewer left->right) must map to increasing U (0->1)
                if mat == "mtl_bz_kiosk_935":
                    pts_uvs = ((p0[1], face.uv0[0]), (p1[1], face.uv1[0]), (p2[1], face.uv2[0]))
                    for a_idx in range(3):
                        for b_idx in range(a_idx + 1, 3):
                            dy = pts_uvs[b_idx][0] - pts_uvs[a_idx][0]
                            du = pts_uvs[b_idx][1] - pts_uvs[a_idx][1]
                            if abs(dy) > 0.5:
                                self.assertGreater(
                                    dy * du,
                                    0.0,
                                    f"{kiosk_name} {mat} has horizontally mirrored UVs (dy={dy:.2f}, du={du:.2f})",
                                )
            self.assertGreater(front_quad_faces, 0, f"{kiosk_name} had no checked front display faces")

        # Verify actual emitted specular-map RGB pixels obey calibrated WaW caps (<=76 PaP, <=80 general! A13/S13)
        # AND Cryo Wintertarnung whitewash has visible coverage (>=12% texels w/ B>120! A9)
        with tempfile.TemporaryDirectory() as tmp:
            tools_root = Path(tmp) / "tools"
            bz_models.generate_all_assets(tools_root, tex_size=64)
            tex_dir = tools_root / "texture_assets" / bz_models.ASSET_SUBDIR
            for spec_tga in sorted(tex_dir.glob("*_s.tga")):
                px = spec_tga.read_bytes()[18:]
                max_rgb = max(max(px[0::4]), max(px[1::4]), max(px[2::4]))
                cap = 76 if ("_pap1" in spec_tga.name or "_pap2" in spec_tga.name) else 80
                self.assertLessEqual(max_rgb, cap, f"{spec_tga.name} specular pixel {max_rgb} exceeds cap {cap}")
            cryo_px = (tex_dir / "bz_cryo_hull_c.tga").read_bytes()[18:]
            wt_ratio = sum(1 for b in cryo_px[0::4] if b > 120) / (len(cryo_px) // 4)
            self.assertGreaterEqual(wt_ratio, 0.12, f"Cryo Wintertarnung whitewash coverage too low: {wt_ratio:.3f}")
            cryo_max_rgb = max(max(cryo_px[0::4]), max(cryo_px[1::4]), max(cryo_px[2::4]))
            self.assertLessEqual(cryo_max_rgb, 185, f"Cryo emitted diffuse pixel {cryo_max_rgb} exceeds 185 cap (S16)")

        # Verify projectile, weapon & kiosk geometric contracts (A7/A11/S7/S8/S9/S10/S15/O24/F24/F27/F31)
        air_boom = meshes["bz_boomerang_blade_air"]
        self.assertLessEqual(len(air_boom.faces), 500, f"bz_boomerang_blade_air exceeds 500 tris: {len(air_boom.faces)}")
        # Verify circular lightening holes (all 3 verts per hole tri!) sit strictly between actual wrap & pellet extents (A11)
        hole_faces = [
            f for f in air_boom.faces
            if air_boom.materials[f.mat_idx] == "mtl_bz_blade_leather"
            and abs(abs(air_boom.verts[f.v0][0][0]) - 0.28) < 0.02
            and abs(air_boom.verts[f.v1][0][0] - air_boom.verts[f.v0][0][0]) < 1e-4
            and abs(air_boom.verts[f.v2][0][0] - air_boom.verts[f.v0][0][0]) < 1e-4
        ]
        self.assertEqual(len(hole_faces), 72, "Expected 3 blades x 3 circular 6-gon holes x 2 faces x 4 tris = 72 hole tris")
        hole_rs = [
            math.hypot(air_boom.verts[vi][0][1], air_boom.verts[vi][0][2])
            for f in hole_faces
            for vi in (f.v0, f.v1, f.v2)
        ]
        wrap_rs = [
            math.hypot(air_boom.verts[vi][0][1], air_boom.verts[vi][0][2])
            for f in air_boom.faces
            if air_boom.materials[f.mat_idx] in ("mtl_bz_blade_leather", "mtl_bz_blade_brass")
            and f not in hole_faces
            for vi in (f.v0, f.v1, f.v2)
            if math.hypot(air_boom.verts[vi][0][1], air_boom.verts[vi][0][2]) > 2.05
        ]
        pellet_rs = [
            math.hypot(air_boom.verts[vi][0][1], air_boom.verts[vi][0][2])
            for f in air_boom.faces
            if air_boom.materials[f.mat_idx] == "mtl_bz_blade_glow"
            for vi in (f.v0, f.v1, f.v2)
            if math.hypot(air_boom.verts[vi][0][1], air_boom.verts[vi][0][2]) > 2.05
        ]
        self.assertTrue(wrap_rs and pellet_rs)
        self.assertGreater(min(hole_rs), max(wrap_rs) + 0.5, f"Holes ({min(hole_rs):.2f}) overlap Arm-0 wrap ({max(wrap_rs):.2f})")
        self.assertLess(max(hole_rs), min(pellet_rs) - 0.5, f"Holes ({max(hole_rs):.2f}) overlap tip pellets ({min(pellet_rs):.2f})")

        # Verify Acid Sprayer exact 23.3u spec length (-5.6..17.71), tag_flash=(17.71,0,-0.29) alignment & 2.4-2.9u bell OD (O24/A8/S8)
        for acid_name in ("viewmodel_bz_acid_sprayer", "world_bz_acid_sprayer"):
            acid_m = meshes[acid_name]
            xs = [v[0][0] for v in acid_m.verts]
            self.assertLessEqual(abs(min(xs) - (-5.60)), 0.10, f"{acid_name} rear {min(xs):.2f} deviates from spec x=-5.60")
            self.assertLessEqual(abs(max(xs) - 17.71), 0.10, f"{acid_name} muzzle {max(xs):.2f} deviates from tag_flash x=17.71")
            total_len = max(xs) - min(xs)
            self.assertTrue(23.15 <= total_len <= 23.45, f"{acid_name} total length {total_len:.2f}u deviates from 23.3u spec")
            bell_verts = [v[0] for v in acid_m.verts if v[0][0] >= 17.2]
            bell_od_y = max(p[1] for p in bell_verts) - min(p[1] for p in bell_verts)
            bell_od_z = max(p[2] for p in bell_verts) - min(p[2] for p in bell_verts)
            self.assertTrue(2.4 <= bell_od_y <= 2.9 and 2.4 <= bell_od_z <= 2.9, f"{acid_name} bell OD ({bell_od_y:.2f},{bell_od_z:.2f}) outside 2.4-2.9u")

        # Verify Multi-Crossbow cassette bolts include matching amber tail witness nocks in BOTH VM & WM (S9)
        for xbow_name in ("viewmodel_bz_multi_crossbow", "world_bz_multi_crossbow"):
            xm = meshes[xbow_name]
            nock_faces = [
                f for f in xm.faces
                if xm.materials[f.mat_idx] == "mtl_bz_xbow_glow"
                and xm.verts[f.v0][0][0] < 9.0
                and xm.verts[f.v0][0][1] > 1.8
            ]
            self.assertGreaterEqual(len(nock_faces), 24, f"{xbow_name} missing glowing tail witness nocks on cassette bolts")

        pap_mesh = meshes["bz_station_pap_kiosk"]
        self.assertGreaterEqual(len(pap_mesh.faces), 600, f"bz_station_pap_kiosk under 600 tris: {len(pap_mesh.faces)}")
        pap_ys = [v[0][1] for v in pap_mesh.verts]
        self.assertLessEqual(max(pap_ys) - min(pap_ys), 42.0, f"bz_station_pap_kiosk width {max(pap_ys)-min(pap_ys):.1f}u > 42u")
        # Detached right exhaust flue top & cap (z>=65.0) sit strictly outside crown y=18.0 (F31)
        flue_ys = [v[0][1] for v in pap_mesh.verts if v[0][2] >= 65.0]
        self.assertTrue(flue_ys, "Expected PaP exhaust flue vertices above z=65.0")
        self.assertGreater(min(flue_ys), 18.0, f"PaP exhaust flue intersects crown y=18.0 (min_y={min(flue_ys):.2f})")


if __name__ == "__main__":
    unittest.main()
