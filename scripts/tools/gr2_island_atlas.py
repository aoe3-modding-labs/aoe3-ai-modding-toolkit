"""Render one labelled image per mesh island for visual review.

Usage:
  blender --background --python scripts/tools/gr2_island_atlas.py -- \
    --island-obj <islands.obj> --context-obj <full.obj> --out-dir <dir> \
    [--min-faces 12] [--views 2]

For every island object in the island-split OBJ this writes
  <out>/islNN_v0.png   the component alone
  <out>/islNN_v1.png   the component solid with the whole context model as wireframe
The island id lives in the filename, so a reviewer can name the components that
make up a visual feature by id, and `<out>/_table.txt` maps those ids back to
bounding boxes.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

PALETTE = [
    (0.80, 0.20, 0.20, 1.0), (0.20, 0.65, 0.85, 1.0), (0.30, 0.75, 0.30, 1.0),
    (0.85, 0.70, 0.20, 1.0), (0.65, 0.35, 0.80, 1.0), (0.85, 0.45, 0.20, 1.0),
    (0.25, 0.75, 0.70, 1.0), (0.75, 0.30, 0.55, 1.0), (0.55, 0.65, 0.25, 1.0),
    (0.35, 0.40, 0.80, 1.0), (0.80, 0.55, 0.45, 1.0), (0.40, 0.80, 0.55, 1.0),
]


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--island-obj", required=True)
    ap.add_argument("--context-obj", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--min-faces", type=int, default=12)
    ap.add_argument("--views", type=int, default=2)
    return ap.parse_args(argv)


def setup():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "OBJECT"
    scene.display.shading.show_cavity = True
    scene.render.resolution_x = 700
    scene.render.resolution_y = 520
    if not bpy.data.worlds:
        bpy.data.worlds.new("w")
    scene.world = bpy.data.worlds[0]
    scene.world.color = (0.93, 0.93, 0.95)


def import_obj(path: str, suffix: str):
    before = set(bpy.data.objects)
    bpy.ops.wm.obj_import(filepath=str(Path(path).resolve()), forward_axis="NEGATIVE_Z", up_axis="Y")
    new = [o for o in bpy.data.objects if o not in before]
    for obj in new:
        obj.name = obj.name.split(".")[0] + suffix
    return new


def local_bbox(obj):
    pts = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    mn = Vector((min(p[i] for p in pts) for i in range(3)))
    mx = Vector((max(p[i] for p in pts) for i in range(3)))
    return mn, mx


def frame(cam, center, radius, yaw_deg, pitch_deg):
    yaw, pitch = math.radians(yaw_deg), math.radians(pitch_deg)
    dirv = Vector((math.cos(pitch) * math.cos(yaw),
                   math.cos(pitch) * math.sin(yaw),
                   math.sin(pitch)))
    cam.location = center + dirv * max(radius * 4.0, 0.35)
    cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()


def main():
    args = parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    setup()
    scene = bpy.context.scene

    islands = [o for o in import_obj(args.island_obj, "") if o.type == "MESH"]
    context = [o for o in import_obj(args.context_obj, "_ctx") if o.type == "MESH"]
    for i, obj in enumerate(islands):
        obj.color = PALETTE[i % len(PALETTE)]
    for obj in context:
        obj.display_type = "WIRE"
        obj.color = (0.4, 0.4, 0.4, 1.0)

    cam_data = bpy.data.cameras.new("cam")
    cam = bpy.data.objects.new("cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam_data.lens = 50

    picked = sorted((o for o in islands if len(o.data.polygons) >= args.min_faces), key=lambda o: o.name)
    table = [f"islands total={len(islands)} picked(faces>={args.min_faces})={len(picked)}"]
    for obj in picked:
        mn, mx = local_bbox(obj)
        center = (mn + mx) / 2
        size = mx - mn
        radius = max(size.length / 2, 0.06)
        table.append(
            f"{obj.name}: faces={len(obj.data.polygons)} verts={len(obj.data.vertices)} "
            f"blender_min=({mn.x:.3f},{mn.y:.3f},{mn.z:.3f}) max=({mx.x:.3f},{mx.y:.3f},{mx.z:.3f})"
        )
        for view in range(args.views):
            for other in islands:
                other.hide_render = other is not obj
            for ctx in context:
                ctx.hide_render = view == 0
            frame(cam, center, radius, 40 + view * 160, 16 + view * 6)
            scene.render.filepath = str(out_dir / f"{obj.name}_v{view}.png")
            bpy.ops.render.render(write_still=True)
    (out_dir / "_table.txt").write_text("\n".join(table), encoding="utf-8")
    print("\n".join(table[:4]))
    print("rendered", len(picked) * args.views, "images to", out_dir)


if __name__ == "__main__":
    main()
