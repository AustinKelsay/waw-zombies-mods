"""Render generated Base Zombies models to PNG previews with Blender (offline art iteration aid).

Builds each named mesh with ``generate_bz_weapon_models``, writes a textured OBJ, and renders each
requested view with headless Blender. Unlit materials become emissive.

    python3 scripts/preview_bz_models.py --out /tmp/previews --all
    python3 scripts/preview_bz_models.py --out /tmp/previews --views side,three_quarter --size 900 bz_companion_rig

Materials use the generated colour maps (``--flat`` for plain colours). WaW lighting, fog and the
view-model FOV are not modelled.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import generate_bz_weapon_models as bz_models  # noqa: E402

VIEWS = ("side", "three_quarter", "front", "top", "back_three_quarter", "left", "left_three_quarter")

BLENDER_SCRIPT = r'''
import bpy, json, math, sys
from mathutils import Vector
args = json.loads(sys.argv[sys.argv.index("--") + 1])
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = "BLENDER_EEVEE" if "BLENDER_EEVEE" in [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items] else "BLENDER_EEVEE_NEXT"
scene.render.resolution_x = args["size"]
scene.render.resolution_y = args["size"]
scene.render.film_transparent = args["transparent"]
world = bpy.data.worlds.new("w"); scene.world = world
if world.node_tree is None:
    world.use_nodes = True
world.node_tree.nodes["Background"].inputs[0].default_value = (0.035, 0.038, 0.045, 1)
world.node_tree.nodes["Background"].inputs[1].default_value = 1.0
bpy.ops.wm.obj_import(filepath=args["obj"], forward_axis="Y", up_axis="Z")
objs = [o for o in scene.objects if o.type == "MESH"]
for o in objs:
    for slot in o.material_slots:
        mat = slot.material
        info = args["mats"].get(mat.name, {"rgb": [128, 128, 128], "glow": False})
        if mat.node_tree is None:
            mat.use_nodes = True
        nt = mat.node_tree
        bsdf = nt.nodes.get("Principled BSDF")
        rgb = [c / 255.0 for c in info["rgb"]]
        rgb = [c ** 2.2 for c in rgb]
        bsdf.inputs["Base Color"].default_value = (*rgb, 1)
        bsdf.inputs["Roughness"].default_value = info.get("rough", 0.5)
        bsdf.inputs["Metallic"].default_value = info.get("metal", 0.0)
        tex = None
        if info.get("tex"):
            tex = nt.nodes.new("ShaderNodeTexImage")
            tex.image = bpy.data.images.load(info["tex"])
            nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        if info["glow"]:
            bsdf.inputs["Emission Color"].default_value = (*rgb, 1)
            if tex is not None:
                nt.links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
            bsdf.inputs["Emission Strength"].default_value = 2.5
mn = Vector((1e9, 1e9, 1e9)); mx = Vector((-1e9, -1e9, -1e9))
for o in objs:
    for v in o.data.vertices:
        w = o.matrix_world @ v.co
        mn = Vector(map(min, mn, w)); mx = Vector(map(max, mx, w))
center = (mn + mx) / 2
radius = max((mx - mn).length / 2, 0.01)
def add_light(name, loc, energy, size):
    ld = bpy.data.lights.new(name, "AREA"); ld.energy = energy; ld.size = size
    lo = bpy.data.objects.new(name, ld); scene.collection.objects.link(lo)
    lo.location = center + Vector(loc) * radius * 4
    d = center - lo.location; lo.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
scale = (radius * 4) ** 2
add_light("key", (-0.6, -1.0, 0.9), 60 * scale, radius * 3)
add_light("fill", (0.8, -0.4, 0.3), 18 * scale, radius * 3)
add_light("rim", (0.5, 1.0, 0.6), 40 * scale, radius * 2)
cam_d = bpy.data.cameras.new("cam"); cam_d.lens = 85
cam = bpy.data.objects.new("cam", cam_d); scene.collection.objects.link(cam); scene.camera = cam
dirs = {
    "side": (0, -1, 0.0),
    "three_quarter": (0.75, -1, 0.45),
    "front": (1, 0, 0.1),
    "top": (0.001, 0, 1),
    "back_three_quarter": (-0.8, -1, 0.4),
    "left": (0, 1, 0.0),
    "left_three_quarter": (-0.6, 1, 0.45),
}
for view in args["views"]:
    d = Vector(dirs[view]).normalized()
    cam.location = center + d * radius * 5.4
    cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = args["out_prefix"] + "_" + view + ".png"
    bpy.ops.render.render(write_still=True)
'''


def _material_info(name: str) -> dict:
    spec = next((s for s in bz_models.MATERIAL_SPECS if s.name == name), None)
    if spec is None:
        return {"rgb": [128, 128, 128], "glow": False}
    glow = spec.material_type == "model unlit"
    metal = spec.surface_type == "metal"
    return {
        "rgb": list(spec.base_rgb),
        "glow": glow,
        "metal": 0.6 if metal else 0.0,
        "rough": 0.42 if metal else 0.7,
    }


def write_obj(mesh: bz_models.MeshBuilder, obj_path: Path, tex_dir: Path | None = None) -> dict:
    lines = [f"mtllib {obj_path.stem}.mtl"]
    for (x, y, z), _bone in mesh.verts:
        lines.append(f"v {x:.5f} {y:.5f} {z:.5f}")
    n_index = 0
    by_mat: dict[int, list[bz_models.FaceDef]] = {}
    for face in mesh.faces:
        by_mat.setdefault(face.mat_idx, []).append(face)
    for mat_idx, faces in by_mat.items():
        lines.append(f"usemtl {mesh.materials[mat_idx]}")
        for f in faces:
            for n in (f.n0, f.n1, f.n2):
                lines.append(f"vn {n[0]:.5f} {n[1]:.5f} {n[2]:.5f}")
            for uv in (f.uv0, f.uv1, f.uv2):
                lines.append(f"vt {uv[0]:.5f} {1.0 - uv[1]:.5f}")
            i = n_index + 1
            lines.append(f"f {f.v0 + 1}/{i}/{i} {f.v1 + 1}/{i + 1}/{i + 1} {f.v2 + 1}/{i + 2}/{i + 2}")
            n_index += 3
    obj_path.write_text("\n".join(lines) + "\n", encoding="ascii")
    mtl = [f"newmtl {m}\nKd 0.5 0.5 0.5\n" for m in mesh.materials]
    obj_path.with_suffix(".mtl").write_text("\n".join(mtl), encoding="ascii")
    infos = {m: _material_info(m) for m in mesh.materials}
    if tex_dir is not None:
        for name, info in infos.items():
            tex = _color_map(name, tex_dir)
            if tex is not None:
                info["tex"] = str(tex)
    return infos


def _color_map(name: str, tex_dir: Path, size: int = 256) -> Path | None:
    """Generate (once per run) the material's real colour map so previews show the shipped textures."""
    # Each render owns a temporary texture directory. A process-wide cache
    # would point at deleted files on the next render.
    color = tex_dir / f"{name.removeprefix('mtl_')}_c.tga"
    if color.is_file():
        return color
    spec = next((s for s in bz_models.MATERIAL_SPECS if s.name == name), None)
    if spec is None or spec.material_type not in ("model phong", "model unlit"):
        return None
    tex_dir.mkdir(parents=True, exist_ok=True)
    bz_models.generate_material_textures(spec, tex_dir, size=size)
    return color


def mesh_by_name() -> dict[str, bz_models.MeshBuilder]:
    return {m.name: m for m in bz_models.build_all_meshes()}


def render(
    names: list[str], out_dir: Path, views: list[str], size: int, blender: str,
    flat: bool = False, transparent: bool = False,
) -> list[Path]:
    meshes = mesh_by_name()
    missing = [n for n in names if n not in meshes]
    if missing:
        raise SystemExit(f"unknown model(s): {', '.join(missing)}")
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "render.py"
        script.write_text(BLENDER_SCRIPT, encoding="utf-8")
        for name in names:
            obj = Path(tmp) / f"{name}.obj"
            mats = write_obj(meshes[name], obj, None if flat else Path(tmp) / "tex")
            args = {"obj": str(obj), "mats": mats, "views": views, "size": size, "out_prefix": str(out_dir / name)}
            args["transparent"] = transparent
            subprocess.run(
                [blender, "-b", "--factory-startup", "--python-exit-code", "1", "-P", str(script), "--", json.dumps(args)],
                check=True,
                stdout=subprocess.DEVNULL,
            )
            written.extend(out_dir / f"{name}_{v}.png" for v in views)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--all", action="store_true", help="render every generated XMODEL")
    parser.add_argument("models", nargs="*", help="XMODEL names from generate_bz_weapon_models.build_all_meshes()")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--views", default="side,three_quarter,top", help=f"comma list of {', '.join(VIEWS)}")
    parser.add_argument("--size", type=int, default=700)
    parser.add_argument("--blender", default=shutil.which("blender") or "blender")
    parser.add_argument("--flat", action="store_true", help="flat material colours instead of the generated textures")
    parser.add_argument("--transparent", action="store_true", help="render cutouts for the illustrated guide")
    args = parser.parse_args(argv)
    views = [v.strip() for v in args.views.split(",") if v.strip()]
    if args.all == bool(args.models):
        parser.error("provide model names or --all")
    if not views or args.size <= 0:
        parser.error("provide at least one view and a positive size")
    bad = [v for v in views if v not in VIEWS]
    if bad:
        raise SystemExit(f"unknown view(s): {', '.join(bad)}")
    names = list(bz_models.ALL_CUSTOM_XMODELS) if args.all else args.models
    for path in render(
        names, args.out, views, args.size, args.blender, flat=args.flat, transparent=args.transparent
    ):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
