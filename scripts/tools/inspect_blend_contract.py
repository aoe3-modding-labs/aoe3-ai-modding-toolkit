"""Open a .blend file and write a read-only geometry, material, UV, and rig report.

Run with Blender's argument separator and exit-code convention:

  blender -b --python-exit-code 1 --python inspect_blend_contract.py -- \
      --input scene.blend --output report.json

On failure the script prints one compact JSON error object and exits non-zero.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import struct
import sys
from pathlib import Path
from typing import Any

import bpy

TOOL_NAME = "inspect_blend_contract"


def rounded(values: Any, digits: int = 9) -> list[float]:
    return [round(float(value), digits) for value in values]


def json_safe(value: Any) -> Any:
    """Convert Blender ID properties and array-like values into strict JSON values."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).hex()
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_safe(item) for item in value]
    to_list = getattr(value, "to_list", None)
    if callable(to_list):
        return [json_safe(item) for item in to_list()]
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        return {str(key): json_safe(item) for key, item in to_dict().items()}
    name = getattr(value, "name", None)
    if isinstance(name, str) and hasattr(value, "bl_rna"):
        return {"type": type(value).__name__, "name": name}
    try:
        items = list(value)
    except TypeError:
        return str(value)
    return [json_safe(item) for item in items]


def matrix_rows(matrix: Any) -> list[list[float]]:
    return [rounded(row) for row in matrix]


def update_hash(hasher: Any, values: Any) -> None:
    for value in values:
        if isinstance(value, int):
            hasher.update(struct.pack("<q", value))
        else:
            hasher.update(struct.pack("<d", float(value)))


def mesh_geometry_hash(obj: bpy.types.Object) -> str:
    mesh = obj.data
    hasher = hashlib.sha256()
    hasher.update(obj.name.encode("utf-8"))
    for vertex in mesh.vertices:
        update_hash(hasher, vertex.co)
    for polygon in mesh.polygons:
        update_hash(hasher, [len(polygon.vertices), *polygon.vertices])
    return hasher.hexdigest().upper()


def mesh_skin_hash(obj: bpy.types.Object) -> str:
    mesh = obj.data
    hasher = hashlib.sha256()
    hasher.update(obj.name.encode("utf-8"))
    group_names = [group.name for group in obj.vertex_groups]
    for name in group_names:
        hasher.update(name.encode("utf-8"))
        hasher.update(b"\0")
    for vertex in mesh.vertices:
        entries = sorted(
            (int(item.group), round(float(item.weight), 9))
            for item in vertex.groups
        )
        update_hash(hasher, [vertex.index, len(entries)])
        for group_index, weight in entries:
            update_hash(hasher, [group_index, weight])
    return hasher.hexdigest().upper()


def mesh_report(obj: bpy.types.Object) -> dict[str, Any]:
    mesh = obj.data
    base_triangle_count = sum(
        max(0, len(polygon.vertices) - 2) for polygon in mesh.polygons
    )
    evaluated_triangle_count = base_triangle_count
    if obj.modifiers:
        depsgraph = bpy.context.evaluated_depsgraph_get()
        evaluated_object = obj.evaluated_get(depsgraph)
        evaluated_mesh = evaluated_object.to_mesh()
        try:
            evaluated_triangle_count = sum(
                max(0, len(polygon.vertices) - 2)
                for polygon in evaluated_mesh.polygons
            )
        finally:
            evaluated_object.to_mesh_clear()

    material_polygon_counts: dict[str, int] = {}
    for polygon in mesh.polygons:
        if polygon.material_index < len(obj.material_slots):
            material = obj.material_slots[polygon.material_index].material
            material_name = material.name if material else "<empty>"
        else:
            material_name = "<out-of-range>"
        material_polygon_counts[material_name] = (
            material_polygon_counts.get(material_name, 0) + 1
        )

    vertex_group_stats = []
    for group in obj.vertex_groups:
        assigned = 0
        total_weight = 0.0
        minimum = math.inf
        maximum = 0.0
        for vertex in mesh.vertices:
            for membership in vertex.groups:
                if membership.group == group.index:
                    weight = float(membership.weight)
                    assigned += 1
                    total_weight += weight
                    minimum = min(minimum, weight)
                    maximum = max(maximum, weight)
                    break
        vertex_group_stats.append(
            {
                "name": group.name,
                "index": group.index,
                "assigned_vertex_count": assigned,
                "weight_min": round(minimum, 9) if assigned else None,
                "weight_max": round(maximum, 9) if assigned else None,
                "weight_sum": round(total_weight, 9),
            }
        )

    weighted_vertices = sum(1 for vertex in mesh.vertices if vertex.groups)
    return {
        "data_name": mesh.name,
        "vertex_count": len(mesh.vertices),
        "edge_count": len(mesh.edges),
        "polygon_count": len(mesh.polygons),
        "loop_count": len(mesh.loops),
        "triangle_count_base": base_triangle_count,
        "triangle_count_evaluated": evaluated_triangle_count,
        "bounds_local": {
            "min": rounded(
                (
                    min(vertex.co.x for vertex in mesh.vertices),
                    min(vertex.co.y for vertex in mesh.vertices),
                    min(vertex.co.z for vertex in mesh.vertices),
                )
            )
            if mesh.vertices
            else None,
            "max": rounded(
                (
                    max(vertex.co.x for vertex in mesh.vertices),
                    max(vertex.co.y for vertex in mesh.vertices),
                    max(vertex.co.z for vertex in mesh.vertices),
                )
            )
            if mesh.vertices
            else None,
        },
        "materials": [
            {
                "slot_index": index,
                "slot_name": slot.name,
                "material": slot.material.name if slot.material else None,
            }
            for index, slot in enumerate(obj.material_slots)
        ],
        "material_polygon_counts": material_polygon_counts,
        "uv_layers": [
            {
                "name": layer.name,
                "active": layer == mesh.uv_layers.active,
                "active_render": layer.active_render,
                "loop_count": len(layer.data),
            }
            for layer in mesh.uv_layers
        ],
        "color_attributes": [
            {
                "name": attribute.name,
                "domain": attribute.domain,
                "data_type": attribute.data_type,
            }
            for attribute in mesh.color_attributes
        ],
        "vertex_groups": vertex_group_stats,
        "weighted_vertex_count": weighted_vertices,
        "unweighted_vertex_count": len(mesh.vertices) - weighted_vertices,
        "modifiers": [
            {
                "name": modifier.name,
                "type": modifier.type,
                "object": getattr(getattr(modifier, "object", None), "name", None),
            }
            for modifier in obj.modifiers
        ],
        "geometry_sha256": mesh_geometry_hash(obj),
        "skinning_sha256": mesh_skin_hash(obj),
    }


def armature_report(obj: bpy.types.Object) -> dict[str, Any]:
    armature = obj.data
    bones = []
    for bone in armature.bones:
        _axis, roll = bpy.types.Bone.AxisRollFromMatrix(bone.matrix_local.to_3x3())
        bones.append(
            {
                "name": bone.name,
                "parent": bone.parent.name if bone.parent else None,
                "use_deform": bone.use_deform,
                "head_local": rounded(bone.head_local),
                "tail_local": rounded(bone.tail_local),
                "roll": round(float(roll), 9),
                # Legacy diagnostic retained under an accurate name: this is the
                # Z component of matrix_local's Euler decomposition, not bone roll.
                "matrix_local_euler_z": round(
                    float(bone.matrix_local.to_euler().z), 9
                ),
                "matrix_local": matrix_rows(bone.matrix_local),
            }
        )
    return {
        "data_name": armature.name,
        "display_type": obj.display_type,
        "bone_count": len(armature.bones),
        "bones": bones,
    }


def object_report(obj: bpy.types.Object) -> dict[str, Any]:
    report: dict[str, Any] = {
        "name": obj.name,
        "type": obj.type,
        "parent": obj.parent.name if obj.parent else None,
        "parent_type": obj.parent_type,
        "location": rounded(obj.location),
        "rotation_mode": obj.rotation_mode,
        "rotation_euler": rounded(obj.rotation_euler),
        "scale": rounded(obj.scale),
        "matrix_world": matrix_rows(obj.matrix_world),
        "hide_render": obj.hide_render,
        "hide_viewport": obj.hide_viewport,
    }
    if obj.type == "MESH":
        report["mesh"] = mesh_report(obj)
    elif obj.type == "ARMATURE":
        report["armature"] = armature_report(obj)
    return report


def material_report(material: bpy.types.Material) -> dict[str, Any]:
    report: dict[str, Any] = {
        "name": material.name,
        "diffuse_color": rounded(material.diffuse_color),
        "use_nodes": material.use_nodes,
        "custom_properties": {
            key: json_safe(material[key])
            for key in material.keys()
            if key != "_RNA_UI"
        },
    }
    if material.use_nodes and material.node_tree:
        principled = material.node_tree.nodes.get("Principled BSDF")
        if principled:
            report["principled"] = {
                "base_color": rounded(principled.inputs["Base Color"].default_value),
                "metallic": round(float(principled.inputs["Metallic"].default_value), 9),
                "roughness": round(float(principled.inputs["Roughness"].default_value), 9),
            }
    return report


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
        description="Open a Blend file and write a read-only geometry, material, UV, and rig report."
    )
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(script_args(argv))

    input_path = Path(args.input).resolve()
    output_path = Path(args.output).resolve()
    if not input_path.is_file():
        raise FileNotFoundError(f"Blend file not found: {input_path}")

    bpy.ops.wm.open_mainfile(filepath=str(input_path))
    scene = bpy.context.scene
    objects = sorted(scene.objects, key=lambda item: item.name.lower())
    report = {
        "input": str(input_path),
        "input_sha256": hashlib.sha256(input_path.read_bytes()).hexdigest().upper(),
        "blender_version": bpy.app.version_string,
        "scene": scene.name,
        "unit_settings": {
            "system": scene.unit_settings.system,
            "scale_length": scene.unit_settings.scale_length,
            "length_unit": scene.unit_settings.length_unit,
        },
        "object_count": len(objects),
        "objects_by_type": {
            object_type: sum(1 for obj in objects if obj.type == object_type)
            for object_type in sorted({obj.type for obj in objects})
        },
        "objects": [object_report(obj) for obj in objects],
        "materials": [
            material_report(material)
            for material in sorted(
                bpy.data.materials,
                key=lambda item: item.name.lower(),
            )
        ],
        "images": sorted(
            [
                {
                    "name": image.name,
                    "filepath": bpy.path.abspath(image.filepath) if image.filepath else "",
                    "size": list(image.size),
                    "source": image.source,
                }
                for image in bpy.data.images
            ],
            key=lambda item: item["name"].lower(),
        ),
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(
            report,
            ensure_ascii=False,
            indent=2,
            default=json_safe,
            allow_nan=False,
        ),
        encoding="utf-8",
    )
    print(json.dumps({
        "status": "ok",
        "input": str(input_path),
        "output": str(output_path),
        "object_count": report["object_count"],
        "objects_by_type": report["objects_by_type"],
    }, ensure_ascii=False, separators=(",", ":")))
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        return run(argv)
    except Exception as exc:
        return error_report(exc)


if __name__ == "__main__":
    raise SystemExit(main())
