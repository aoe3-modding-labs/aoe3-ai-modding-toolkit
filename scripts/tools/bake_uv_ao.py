"""Bake an ambient occlusion map from a Blender mesh UV layout.

Run with Blender's argument separator and exit-code convention:

  blender -b --python-exit-code 1 --python bake_uv_ao.py -- \
      --blend scene.blend --object-name Mesh --output ao.png

On failure the script prints one compact JSON error object and exits non-zero.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy

TOOL_NAME = "bake_uv_ao"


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


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = _CliParser(
        description="Bake an ambient occlusion map from a Blender mesh UV layout."
    )
    parser.add_argument("--blend", required=True, help="Source .blend file.")
    parser.add_argument("--object-name", required=True, help="Mesh object to bake.")
    parser.add_argument("--output", required=True, help="Output AO PNG path.")
    parser.add_argument("--uv-layer", default="", help="UV layer to bake. Defaults to active UV.")
    parser.add_argument("--size", type=int, default=2048, help="AO texture size.")
    parser.add_argument("--samples", type=int, default=96, help="Cycles bake samples.")
    parser.add_argument("--margin", type=int, default=12, help="Bake margin in pixels.")
    args = parser.parse_args(script_args(argv))
    if args.size < 1:
        raise ValueError("--size must be >= 1")
    if args.samples < 1:
        raise ValueError("--samples must be >= 1")
    if args.margin < 0:
        raise ValueError("--margin must be >= 0")
    return args


def set_active_uv(obj: bpy.types.Object, uv_layer: str) -> str:
    if not obj.data.uv_layers:
        raise RuntimeError(f"{obj.name} has no UV layers")
    if uv_layer:
        if uv_layer not in obj.data.uv_layers:
            raise RuntimeError(f"UV layer not found on {obj.name}: {uv_layer}")
        obj.data.uv_layers.active = obj.data.uv_layers[uv_layer]
    return obj.data.uv_layers.active.name


def prepare_bake_image(obj: bpy.types.Object, size: int) -> bpy.types.Image:
    image = bpy.data.images.new("ao_bake_image", width=size, height=size, alpha=False, float_buffer=False)
    image.generated_color = (1.0, 1.0, 1.0, 1.0)
    if not obj.data.materials:
        obj.data.materials.append(bpy.data.materials.new("ao_bake_material"))
    for material in obj.data.materials:
        if material is None:
            continue
        material.use_nodes = True
        nodes = material.node_tree.nodes
        image_node = nodes.new(type="ShaderNodeTexImage")
        image_node.name = "AO_BAKE_TARGET"
        image_node.image = image
        nodes.active = image_node
    return image


def run(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    blend_path = Path(args.blend).resolve()
    output_path = Path(args.output).resolve()
    if not blend_path.is_file():
        raise FileNotFoundError(f"Blend file not found: {blend_path}")

    bpy.ops.wm.open_mainfile(filepath=str(blend_path))
    obj = bpy.data.objects.get(args.object_name)
    if obj is None:
        raise KeyError(f"Object not found: {args.object_name}")
    if obj.type != "MESH":
        raise TypeError(f"{args.object_name} is {obj.type}, expected MESH")

    uv_layer = set_active_uv(obj, args.uv_layer)
    image = prepare_bake_image(obj, args.size)

    bpy.context.scene.render.engine = "CYCLES"
    bpy.context.scene.cycles.samples = args.samples
    bpy.context.scene.cycles.use_denoising = False
    bpy.context.scene.view_settings.view_transform = "Standard"
    bpy.context.scene.view_settings.look = "None"
    bpy.context.scene.view_settings.exposure = 0
    bpy.context.scene.view_settings.gamma = 1

    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode="OBJECT")

    bpy.context.scene.render.bake.margin = args.margin
    bpy.ops.object.bake(type="AO", use_clear=True, margin=args.margin)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.filepath_raw = str(output_path)
    image.file_format = "PNG"
    image.save_render(filepath=str(output_path), scene=bpy.context.scene)
    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise RuntimeError(f"AO bake did not write a usable image: {output_path}")

    print(json.dumps({
        "status": "ok",
        "blend": str(blend_path),
        "object": obj.name,
        "uv_layer": uv_layer,
        "output": str(output_path),
        "size": args.size,
        "samples": args.samples,
        "margin": args.margin,
    }, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        return run(argv)
    except Exception as exc:
        return error_report(exc)


if __name__ == "__main__":
    raise SystemExit(main())
