"""Blender background helper: render 8 normalized diagnostic views of an AI/Tripo GLB
with Neon-Magenta Backfacing Injection so interior holes and missing back-shells stand out
immediately (without touching the source GLB).

Invoked by scripts/tools/tripo_character_intake_gate.py:
  blender --background --python-exit-code 1 --python _tripo_intake_render_blender.py -- \
      <glb_path> <out_dir> <render_meta_json>
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector


def _parse_args() -> tuple[Path, Path, Path]:
    if "--" not in sys.argv:
        raise RuntimeError("Expected `-- <glb_path> <out_dir> <render_meta_json>`")
    args = sys.argv[sys.argv.index("--") + 1 :]
    if len(args) < 3:
        raise RuntimeError("Need 3 arguments: <glb_path> <out_dir> <render_meta_json>")
    return Path(args[0]).resolve(), Path(args[1]).resolve(), Path(args[2]).resolve()


def _gather_world_verts(mesh_objs: list[bpy.types.Object]) -> np.ndarray:
    chunks = []
    for obj in mesh_objs:
        me = obj.data
        n = len(me.vertices)
        if n == 0:
            continue
        buf = np.empty(n * 3, dtype=np.float64)
        me.vertices.foreach_get("co", buf)
        pts = buf.reshape((n, 3))
        mw = np.array(obj.matrix_world, dtype=np.float64)
        pts_w = pts @ mw[:3, :3].T + mw[:3, 3]
        chunks.append(pts_w)
    if not chunks:
        raise RuntimeError("No mesh vertices found in GLB")
    return np.vstack(chunks)


def _normalize_scene(mesh_objs: list[bpy.types.Object]) -> np.ndarray:
    top_objs = [o for o in bpy.context.scene.objects if o.parent is None and o.type != "CAMERA" and o.type != "LIGHT"]
    root = bpy.data.objects.new("INTAKE_NORM_ROOT", None)
    bpy.context.scene.collection.objects.link(root)
    for o in top_objs:
        o.parent = root
    bpy.context.view_layer.update()

    # Step 1: Uniform scale to Z-height = 1.80m
    pts = _gather_world_verts(mesh_objs)
    h = float(pts[:, 2].max() - pts[:, 2].min())
    if h <= 1e-6:
        raise RuntimeError("Zero height GLB")
    s = 1.80 / h
    root.scale = (s, s, s)
    bpy.context.view_layer.update()

    # Step 2: Align lateral arm-span along Blender X using upper body [0.45..0.80]
    pts = _gather_world_verts(mesh_objs)
    z0, z1 = float(pts[:, 2].min()), float(pts[:, 2].max())
    zn = (pts[:, 2] - z0) / max(z1 - z0, 1e-6)
    ub = (zn > 0.45) & (zn < 0.80)
    sx = float(np.percentile(pts[ub, 0], 99.5) - np.percentile(pts[ub, 0], 0.5))
    sy = float(np.percentile(pts[ub, 1], 99.5) - np.percentile(pts[ub, 1], 0.5))
    if sy > sx:
        root.rotation_euler = (0.0, 0.0, math.pi / 2.0)
        bpy.context.view_layer.update()

    # Step 3: Face front toward -Y using foot protrusion relative to ankles (immune to back capes/quivers)
    pts = _gather_world_verts(mesh_objs)
    z0, z1 = float(pts[:, 2].min()), float(pts[:, 2].max())
    zn = (pts[:, 2] - z0) / max(z1 - z0, 1e-6)
    feet = zn < 0.045
    ankles = (zn >= 0.07) & (zn <= 0.14)
    if not ankles.any():
        ankles = (zn > 0.35) & (zn < 0.85)
    if feet.any() and ankles.any():
        med_y = float(np.median(pts[ankles, 1]))
        protrude_neg = med_y - float(np.percentile(pts[feet, 1], 2))
        protrude_pos = float(np.percentile(pts[feet, 1], 98)) - med_y
        if protrude_pos > protrude_neg:
            root.rotation_euler = (0.0, 0.0, float(root.rotation_euler.z) + math.pi)
            bpy.context.view_layer.update()

    # Step 4: Center torso XY at (0, 0) and rest minimum Z at 0.0
    pts = _gather_world_verts(mesh_objs)
    z0, z1 = float(pts[:, 2].min()), float(pts[:, 2].max())
    zn = (pts[:, 2] - z0) / max(z1 - z0, 1e-6)
    core = (zn > 0.35) & (zn < 0.85)
    cx = float(np.median(pts[core, 0])) if core.any() else float(np.median(pts[:, 0]))
    cy = float(np.median(pts[core, 1])) if core.any() else float(np.median(pts[:, 1]))
    root.location = (-cx, -cy, -z0)
    bpy.context.view_layer.update()
    return _gather_world_verts(mesh_objs)


def _inject_magenta_backface(mat: bpy.types.Material) -> None:
    if not mat.use_nodes:
        mat.use_nodes = True
    mat.use_backface_culling = False
    nt = mat.node_tree
    if nt is None or "_INTAKE_BACKFACE_MIX" in nt.nodes:
        return

    out_node = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None)
    if out_node is None:
        out_node = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
    if out_node is None:
        out_node = nt.nodes.new("ShaderNodeOutputMaterial")

    if out_node.inputs["Surface"].is_linked:
        orig_socket = out_node.inputs["Surface"].links[0].from_socket
        for lk in list(out_node.inputs["Surface"].links):
            nt.links.remove(lk)
    else:
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.inputs["Base Color"].default_value = (0.55, 0.55, 0.55, 1.0)
        orig_socket = bsdf.outputs["BSDF"]

    geom = nt.nodes.new("ShaderNodeNewGeometry")
    geom.name = "_INTAKE_GEOM"
    em = nt.nodes.new("ShaderNodeEmission")
    em.name = "_INTAKE_BACKFACE_EM"
    em.inputs["Color"].default_value = (1.0, 0.0, 1.0, 1.0)
    em.inputs["Strength"].default_value = 1.2
    mix = nt.nodes.new("ShaderNodeMixShader")
    mix.name = "_INTAKE_BACKFACE_MIX"

    nt.links.new(geom.outputs["Backfacing"], mix.inputs["Fac"])
    nt.links.new(orig_socket, mix.inputs[1])
    nt.links.new(em.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out_node.inputs["Surface"])


def _setup_lighting_and_render(scene: bpy.types.Scene) -> bpy.types.Object:
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 16
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.05
    scene.cycles.use_denoising = False
    scene.cycles.max_bounces = 2
    scene.cycles.diffuse_bounces = 1
    scene.cycles.glossy_bounces = 1
    scene.cycles.transparent_max_bounces = 2

    scene.render.resolution_x = 512
    scene.render.resolution_y = 512
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"

    # Standard transform keeps neon magenta #FF00FF saturated for threshold scanning.
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0

    world = bpy.data.worlds.new("IntakeWorld")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg is not None:
        bg.inputs["Color"].default_value = (0.28, 0.30, 0.34, 1.0)
        bg.inputs["Strength"].default_value = 0.85

    def add_sun(name: str, direction: tuple[float, float, float], energy: float) -> None:
        ldata = bpy.data.lights.new(name, type="SUN")
        ldata.energy = energy
        ldata.angle = math.radians(12.0)
        lobj = bpy.data.objects.new(name, ldata)
        scene.collection.objects.link(lobj)
        lobj.rotation_euler = Vector(direction).to_track_quat("-Z", "Y").to_euler()

    add_sun("KeySun", (-0.55, -0.75, -0.45), 2.2)
    add_sun("FillSun", (0.70, -0.55, -0.20), 1.0)
    add_sun("RimSun", (0.25, 0.85, -0.50), 1.1)

    cdata = bpy.data.cameras.new("IntakeCam")
    cdata.lens = 52.0
    cdata.clip_start = 0.02
    cdata.clip_end = 50.0
    cobj = bpy.data.objects.new("IntakeCam", cdata)
    scene.collection.objects.link(cobj)
    scene.camera = cobj
    return cobj


def _aim_camera(cam: bpy.types.Object, pos: tuple[float, float, float], target: tuple[float, float, float], lens: float = 52.0) -> None:
    cam.data.lens = lens
    cam.location = Vector(pos)
    vec = Vector(target) - Vector(pos)
    cam.rotation_euler = vec.to_track_quat("-Z", "Y").to_euler()


def _box_center_span(pts: np.ndarray, mask: np.ndarray, min_span: float) -> tuple[tuple[float, float, float], float]:
    sub = pts[mask]
    if len(sub) < 10:
        sub = pts
    bmin = sub.min(axis=0)
    bmax = sub.max(axis=0)
    center = tuple(float(v) for v in (0.5 * (bmin + bmax)))
    span = max(min_span, float((bmax - bmin).max()))
    return center, span


def main() -> None:
    glb_path, out_dir, meta_json = _parse_args()
    views_dir = out_dir / "views"
    views_dir.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb_path))

    scene = bpy.context.scene
    mesh_objs = [o for o in scene.objects if o.type == "MESH" and len(o.data.vertices) > 0]
    if not mesh_objs:
        raise RuntimeError(f"No non-empty MESH objects imported from {glb_path}")

    pts = _normalize_scene(mesh_objs)

    default_mat = bpy.data.materials.new("_INTAKE_DEFAULT_GRAY")
    default_mat.use_nodes = True
    bsdf = next((n for n in default_mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = (0.52, 0.52, 0.52, 1.0)

    seen_mats = set()
    for obj in mesh_objs:
        if len(obj.data.materials) == 0:
            obj.data.materials.append(default_mat)
        for idx, mat in enumerate(obj.data.materials):
            if mat is None:
                obj.data.materials[idx] = default_mat
                mat = default_mat
            if mat.name not in seen_mats:
                _inject_magenta_backface(mat)
                seen_mats.add(mat.name)

    cam = _setup_lighting_and_render(scene)

    full_center, full_span = _box_center_span(pts, np.ones(len(pts), dtype=bool), 1.80)
    d_full = full_span * 1.65

    head_mask = pts[:, 2] >= 1.48
    (hx, hy, hz), h_span = _box_center_span(pts, head_mask, 0.28)
    d_head = max(0.46, h_span * 1.55)

    torso_mask = (pts[:, 2] >= 1.02) & (pts[:, 2] <= 1.54) & (np.abs(pts[:, 0]) <= 0.36)
    (tx, ty, tz), t_span = _box_center_span(pts, torso_mask, 0.50)
    d_torso = max(0.75, t_span * 1.70)

    # Focus hand view on lower lateral limb tip (prefer right hand X < 0; mirror cleanly if missing).
    max_abs_x = max(float(np.percentile(np.abs(pts[:, 0]), 99.5)), 0.12)
    hand_band = (pts[:, 2] >= 0.55) & (pts[:, 2] <= 1.42)
    right_hand = hand_band & (pts[:, 0] < -0.58 * max_abs_x)
    left_hand = hand_band & (pts[:, 0] > 0.58 * max_abs_x)
    if right_hand.sum() >= 25:
        hand_mask = right_hand
        hand_side = -1.0
    elif left_hand.sum() >= 25:
        hand_mask = left_hand
        hand_side = 1.0
    else:
        hand_mask = hand_band & (pts[:, 0] <= -0.10)
        hand_side = -1.0
    (ax, ay, az), a_span = _box_center_span(pts, hand_mask, 0.28)
    d_hand = max(0.45, min(0.85, a_span * 2.0))

    specs = [
        ("01_full_front", "Full Front", (0.0, -d_full, full_center[2]), (0.0, 0.0, full_center[2]), 52.0),
        ("02_full_side", "Full Side", (d_full, 0.0, full_center[2]), (0.0, 0.0, full_center[2]), 52.0),
        ("03_full_back", "Full Back", (0.0, d_full, full_center[2]), (0.0, 0.0, full_center[2]), 52.0),
        (
            "04_full_rts_34",
            "RTS 3/4 (~42 deg)",
            (-0.56 * d_full, -0.68 * d_full, 0.92 + 0.80 * d_full),
            (0.0, 0.0, 0.92),
            50.0,
        ),
        ("05_head_front_close", "Head/Hat Front Close", (hx, hy - d_head, hz), (hx, hy, hz), 58.0),
        ("06_head_side_close", "Head/Hat Side Close", (hx + d_head, hy, hz), (hx, hy, hz), 58.0),
        (
            "07_torso_collar_close",
            "Torso/Collar Close",
            (tx + 0.08 * d_torso, ty - d_torso, tz + 0.14 * d_torso),
            (tx, ty, tz),
            55.0,
        ),
        (
            "08_hands_close",
            "Hand/Sleeve Close",
            (ax + hand_side * 0.32 * d_hand, ay - d_hand, az + 0.20 * d_hand),
            (ax, ay, az),
            58.0,
        ),
    ]

    rendered = []
    for slug, title, cam_pos, tgt, lens in specs:
        _aim_camera(cam, cam_pos, tgt, lens=lens)
        out_png = views_dir / f"{slug}.png"
        scene.render.filepath = str(out_png)
        bpy.ops.render.render(write_still=True)
        rendered.append({"slug": slug, "title": title, "path": str(out_png)})

    meta_json.write_text(
        json.dumps({"glb": str(glb_path), "views": rendered}, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
