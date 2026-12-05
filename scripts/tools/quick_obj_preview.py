"""Quick OBJ preview renders (workbench) for orientation and geometry checks.

Views are camera directions in Blender space.  The default axis mapping targets
AoE3 Granny OBJ dumps (Y-up, +Z along the model's long axis) so `x+` reads as a
side view and `z+` down that axis for those assets.  Other OBJ conventions still
render; pass the views that make sense for the model.

Each view is written to `<out-stem>_<view>.png` next to --out, so multiple views
never overwrite one another and a parent directory containing ".png" is never
rewritten.  Relative --out paths are resolved against the real cwd, as Blender's
own resolution differs from the caller's.  On failure the script prints one
compact JSON error object and exits non-zero (run Blender with
`--python-exit-code 1`).
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

import bpy
import mathutils

TOOL_NAME = "quick_obj_preview"

# Named aliases so asset READMEs can say "side"/"iso" instead of axis labels.
VIEWS = {
    "x+": mathutils.Vector((1, 0, 0)), "side": mathutils.Vector((1, 0, 0)),
    "x-": mathutils.Vector((-1, 0, 0)), "sideR": mathutils.Vector((-1, 0, 0)),
    "y-": mathutils.Vector((0, -1, 0)), "front": mathutils.Vector((0, -1, 0)),
    "y+": mathutils.Vector((0, 1, 0)), "rear": mathutils.Vector((0, 1, 0)),
    "z+": mathutils.Vector((0, 0, 1)), "top": mathutils.Vector((0, 0, 1)),
    "persp": mathutils.Vector((0.7, -1.0, 0.5)), "iso": mathutils.Vector((0.7, -1.0, 0.5)),
    "isoLow": mathutils.Vector((0.8, -0.8, 0.12)),
}
PALETTE = [
    (0.80, 0.20, 0.20, 1.0), (0.20, 0.65, 0.85, 1.0), (0.30, 0.75, 0.30, 1.0),
    (0.85, 0.70, 0.20, 1.0), (0.65, 0.35, 0.80, 1.0), (0.85, 0.45, 0.20, 1.0),
    (0.25, 0.75, 0.70, 1.0), (0.75, 0.30, 0.55, 1.0),
]


class _CliParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise ValueError(message)


def script_args(argv: list[str] | None) -> list[str]:
    """Arguments after Blender's `--`, falling back to direct-script argv."""
    if argv is not None:
        return argv
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1 :]
    return sys.argv[1:]


def error_report(error: BaseException) -> int:
    print(
        json.dumps(
            {
                "status": "error",
                "tool": TOOL_NAME,
                "error": f"{type(error).__name__}: {error}",
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
    )
    return 1


def cli(argv: list[str] | None = None) -> argparse.Namespace:
    parser = _CliParser(
        description="Render one or more workbench preview views of an OBJ file."
    )
    parser.add_argument("--obj", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--views", default="x+,y-,z+,persp",
                        help=f"comma list of {','.join(sorted(VIEWS))}")
    parser.add_argument("--object-colors", action="store_true",
                        help="colour each imported object differently (island/component review)")
    parser.add_argument("--wire-objects", default="",
                        help="comma list of object name substrings to draw as wireframe context")
    parser.add_argument("--res", type=int, default=800)
    args = parser.parse_args(script_args(argv))

    if args.res < 1:
        raise ValueError("--res must be >= 1")
    args.obj = str(Path(args.obj).resolve())
    args.out = str(Path(args.out).resolve())
    if not Path(args.obj).is_file():
        raise FileNotFoundError(f"OBJ file not found: {args.obj}")
    if Path(args.out).is_dir():
        raise IsADirectoryError(f"--out must be a file path, got directory: {args.out}")
    view_names = [name for name in args.views.split(",") if name]
    if not view_names:
        raise ValueError("--views must contain at least one view")
    unknown = [name for name in view_names if name not in VIEWS]
    if unknown:
        raise ValueError(f"unknown --views {unknown}; choose from {sorted(VIEWS)}")
    if len(view_names) != len(set(view_names)):
        raise ValueError(f"duplicate --views entries: {view_names}")
    args.view_names = view_names
    return args


def look_at(obj, target):
    obj.rotation_euler = (obj.location - target).to_track_quat("Z", "Y").to_euler()


def render_paths(out: str | Path, view_names: list[str]) -> list[Path]:
    """Return one PNG path per view without touching the caller's directory name."""
    out_path = Path(out)
    stem = out_path.stem or out_path.name or "preview"
    return [out_path.parent / f"{stem}_{name}.png" for name in view_names]


def run(argv: list[str] | None = None) -> int:
    args = cli(argv)
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    # Default mapping keeps the model standing and its long axis reading left-to-right.
    bpy.ops.wm.obj_import(filepath=args.obj, forward_axis="NEGATIVE_Z", up_axis="Y")
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if not meshes:
        raise RuntimeError(f"OBJ contains no mesh objects: {args.obj}")
    for i, o in enumerate(meshes):
        if args.object_colors:
            o.color = PALETTE[i % len(PALETTE)]
    wire_keys = [s for s in args.wire_objects.split(",") if s.strip()]
    for o in meshes:
        if any(s in o.name for s in wire_keys):
            o.display_type = "WIRE"
    xs, ys, zs = [], [], []
    for o in meshes:
        for v in o.data.vertices:
            w = o.matrix_world @ v.co
            xs.append(w.x); ys.append(w.y); zs.append(w.z)
    if not xs:
        raise RuntimeError(f"OBJ meshes contain no vertices: {args.obj}")
    span = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))
    if span <= 1e-9:
        raise RuntimeError(f"OBJ geometry is degenerate (zero span), cannot frame: {args.obj}")
    c = mathutils.Vector(((min(xs)+max(xs))/2, (min(ys)+max(ys))/2, (min(zs)+max(zs))/2))
    sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
    sun.rotation_euler = (math.radians(50), 0, math.radians(30))
    bpy.context.scene.collection.objects.link(sun)
    cam_d = bpy.data.cameras.new("c"); cam_d.type = "ORTHO"
    cam_d.ortho_scale = span * 1.3; cam_d.clip_end = span * 20
    cam = bpy.data.objects.new("c", cam_d)
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    bpy.context.scene.render.engine = "BLENDER_WORKBENCH"
    bpy.context.scene.display.shading.light = "STUDIO"
    bpy.context.scene.render.resolution_x = args.res
    bpy.context.scene.render.resolution_y = args.res
    bpy.context.scene.render.image_settings.file_format = "PNG"
    if args.object_colors:
        # Object colouring is how component/island reviews read; otherwise leave the
        # workbench default alone so plain orientation checks look exactly as before.
        bpy.context.scene.display.shading.color_type = "OBJECT"
    d = span * 3
    for name, render_path in zip(args.view_names, render_paths(args.out, args.view_names)):
        cam.location = c + VIEWS[name] * d
        look_at(cam, c)
        render_path.parent.mkdir(parents=True, exist_ok=True)
        bpy.context.scene.render.filepath = str(render_path)
        bpy.ops.render.render(write_still=True)
        print("saved", render_path, flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        return run(argv)
    except Exception as exc:
        return error_report(exc)


if __name__ == "__main__":
    raise SystemExit(main())
