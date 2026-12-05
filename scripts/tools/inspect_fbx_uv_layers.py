"""Import an FBX file and report every mesh UV layer and material.

Run with Blender's argument separator and exit-code convention:

  blender -b --python-exit-code 1 --python inspect_fbx_uv_layers.py -- \
      --input model.fbx --output uv_layers.json

On failure the script prints one compact JSON error object and exits non-zero.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy

TOOL_NAME = "inspect_fbx_uv_layers"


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
    parser = _CliParser(
        description="Import an FBX file and report every mesh UV layer and material."
    )
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(script_args(argv))

    input_path = Path(args.input).resolve()
    output_path = Path(args.output).resolve()
    if not input_path.is_file():
        raise FileNotFoundError(f"FBX file not found: {input_path}")

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=str(input_path))

    meshes = []
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH":
            continue
        meshes.append(
            {
                "object": obj.name,
                "data": obj.data.name,
                "vertices": len(obj.data.vertices),
                "polygons": len(obj.data.polygons),
                "loops": len(obj.data.loops),
                "uv_layers": [
                    {
                        "index": index,
                        "name": layer.name,
                        "active": layer == obj.data.uv_layers.active,
                        "active_render": layer.active_render,
                        "loop_count": len(layer.data),
                    }
                    for index, layer in enumerate(obj.data.uv_layers)
                ],
                "materials": [
                    slot.material.name if slot.material else None
                    for slot in obj.material_slots
                ],
            }
        )

    report = {
        "input": str(input_path),
        "meshes": meshes,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, separators=(",", ":")))
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        return run(argv)
    except Exception as exc:
        return error_report(exc)


if __name__ == "__main__":
    raise SystemExit(main())
