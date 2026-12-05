"""Count mesh geometry in the .blend file Blender already opened.

Run from the command line with the blend file loaded:

  blender -b model.blend --python-exit-code 1 --python count_blend_polys.py

No `--` arguments are required.  The default output is the historical text line
format consumed by existing shell pipelines.  Add `-- --json` for one JSON line:

  blender -b model.blend --python-exit-code 1 --python count_blend_polys.py -- --json

On failure the script prints one compact JSON error object and exits non-zero.
"""
from __future__ import annotations

import argparse
import json
import sys

import bpy

TOOL_NAME = "count_blend_polys"


class _CliParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise ValueError(message)


def script_args(argv: list[str] | None) -> list[str]:
    """Only parse arguments after Blender's `--`; no-argument mode stays unchanged."""
    if argv is not None:
        return argv
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1 :]
    return []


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


def collect_report() -> dict:
    mesh_objects = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    vertices = sum(len(obj.data.vertices) for obj in mesh_objects)
    polygons = sum(len(obj.data.polygons) for obj in mesh_objects)
    triangles = sum(
        sum(max(0, len(poly.vertices) - 2) for poly in obj.data.polygons)
        for obj in mesh_objects
    )
    top_meshes = [
        {
            "name": obj.name,
            "polygons": len(obj.data.polygons),
            "vertices": len(obj.data.vertices),
        }
        for obj in sorted(
            mesh_objects,
            key=lambda item: len(item.data.polygons),
            reverse=True,
        )[:12]
    ]
    return {
        "status": "ok",
        "blend": bpy.data.filepath,
        "mesh_object_count": len(mesh_objects),
        "vertex_count": vertices,
        "polygon_count": polygons,
        "triangle_count_estimate": triangles,
        "top_meshes_by_polygons": top_meshes,
    }


def run(argv: list[str] | None = None) -> int:
    parser = _CliParser(description="Count mesh objects, vertices, and polygons in the open blend.")
    parser.add_argument("--json", action="store_true", help="Emit one JSON line instead of text.")
    args = parser.parse_args(script_args(argv))

    report = collect_report()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, separators=(",", ":")))
        return 0

    print(f"mesh_object_count={report['mesh_object_count']}")
    print(f"vertex_count={report['vertex_count']}")
    print(f"polygon_count={report['polygon_count']}")
    print(f"triangle_count_estimate={report['triangle_count_estimate']}")
    print("top_meshes_by_polygons:")
    for item in report["top_meshes_by_polygons"]:
        print(f"{item['polygons']:>6} polys | {item['vertices']:>6} verts | {item['name']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        return run(argv)
    except Exception as exc:
        return error_report(exc)


if __name__ == "__main__":
    raise SystemExit(main())
