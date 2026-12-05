"""Blender helper: bake object rotation/scale into mesh vertices and lift min Z to 0.

Contract
--------
normalize_transform(obj, verbose=False):
  - Applies obj rotation and scale to the mesh vertices (rotation/scale become identity).
  - Leaves location unchanged.
  - Translates the mesh along local Z so its lowest vertex is at Z=0.
  - Returns a dict with before/after transforms and min-Z values.
  - Prints a human-readable summary to stderr only when verbose=True, so JSON
    written to stdout or a file is never polluted.

The function must run inside Blender with obj already active and selected.
The module-level CLI accepts arguments after Blender's `--`:

  blender -b --python-exit-code 1 --python normalize_transform.py -- \
      --input scene.blend --object MeshName --output report.json [--verbose]

It does not delete UV layers, modify materials, reset object location, or loop
over multiple objects by itself; the CLI loops over repeated `--object` values.
The module-level CLI writes a JSON report but does not save the .blend file.
On failure the script prints one compact JSON error object and exits non-zero
(run Blender with `--python-exit-code 1`).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

TOOL_NAME = "normalize_transform"


def normalize_transform(obj, verbose: bool = False) -> dict[str, Any]:
    """Bake obj rotation/scale into its mesh and lift the lowest vertex to local Z=0."""
    import bpy  # Lazy import keeps the module importable for static checks without bpy.

    before = {
        "location": tuple(obj.location),
        "rotation_euler": tuple(obj.rotation_euler),
        "scale": tuple(obj.scale),
    }
    min_z_before = float(min((v.co.z for v in obj.data.vertices), default=0.0))

    # location=False keeps the object origin in place; rotation/scale bake into the mesh.
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)

    min_z_after_apply = float(min((v.co.z for v in obj.data.vertices), default=0.0))
    offset = 0.0
    if min_z_after_apply < -1e-6:
        offset = -min_z_after_apply
        for vertex in obj.data.vertices:
            vertex.co.z += offset
        obj.data.update()

    after = {
        "location": tuple(obj.location),
        "rotation_euler": tuple(obj.rotation_euler),
        "scale": tuple(obj.scale),
    }

    result = {
        "object": obj.name,
        "before": before,
        "after": after,
        "min_z_before": min_z_before,
        "min_z_after_apply": min_z_after_apply,
        "min_z_final": min_z_after_apply + offset,
        "z_offset": offset,
    }
    if verbose:
        print(f"[normalize_transform] {obj.name}:", file=sys.stderr)
        print(
            f"  before: rot={before['rotation_euler']}, scale={before['scale']}, "
            f"min_z={min_z_before:.4f}",
            file=sys.stderr,
        )
        print(
            f"  after:  rot={after['rotation_euler']}, scale={after['scale']}, "
            f"min_z={min_z_after_apply + offset:.4f}",
            file=sys.stderr,
        )
        print(f"  z_offset applied: {offset:.4f}", file=sys.stderr)
    return result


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


def run(argv: list[str] | None = None) -> int:
    import bpy

    parser = _CliParser(
        description="Normalize one or more Blender mesh objects and report before/after transforms."
    )
    parser.add_argument("--input", required=True, help="Source .blend file.")
    parser.add_argument(
        "--object",
        action="append",
        required=True,
        dest="objects",
        help="Mesh object name; repeat for multiple objects.",
    )
    parser.add_argument("--output", default="", help="Optional JSON report path.")
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Write human-readable details to stderr; JSON output stays clean.",
    )
    args = parser.parse_args(script_args(argv))

    input_path = Path(args.input).resolve()
    if not input_path.is_file():
        raise FileNotFoundError(f"Blend file not found: {input_path}")

    bpy.ops.wm.open_mainfile(filepath=str(input_path))
    results = []
    for object_name in args.objects:
        obj = bpy.data.objects.get(object_name)
        if obj is None:
            raise KeyError(f"Object not found: {object_name}")
        if obj.type != "MESH":
            raise TypeError(f"{object_name} is {obj.type}, expected MESH")
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        results.append(normalize_transform(obj, verbose=args.verbose))

    payload = {
        "status": "ok",
        "blend": str(input_path),
        "objects": results,
    }
    if args.output:
        output_path = Path(args.output).resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False),
            encoding="utf-8",
        )
        print(
            json.dumps(
                {
                    "status": "ok",
                    "output": str(output_path),
                    "object_count": len(results),
                },
                ensure_ascii=False,
                separators=(",", ":"),
            )
        )
    else:
        print(
            json.dumps(
                payload,
                ensure_ascii=False,
                separators=(",", ":"),
                allow_nan=False,
            )
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        return run(argv)
    except Exception as exc:
        return error_report(exc)


if __name__ == "__main__":
    raise SystemExit(main())
