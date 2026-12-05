"""Dump model-space bounding box from an AoE3 DE GR2 via vertex positions.

Reuses gr2_reader.py's container + type-tree parsing. AoE3 DE serializes
granny_vertex_data.Vertices as a packed variant array:
    +0  type-ptr (8)   -> vertex component type-def chain (44-byte nodes)
    +8  count    (4)
    +12 blob-ptr (8)   -> raw vertex bytes
The component chain gives each named member's size; stride is the sum,
bounds come from the "Position" float3 of every vertex.

Scope: rigid/static introspection (bounds ignore bone animation; for
single-bone rigid buildings this equals world bounds). Read-only.

Usage:
    python scripts/tools/gr2_bounds.py <file.gr2> [more.gr2 ...]
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gr2_reader import (  # noqa: E402
    ArrayOfReferencesMember,
    GR2File,
    find_member,
)


def mesh_bounds(g: GR2File):
    fi_type, fi_ref = g.file_info()
    vd_arr_member = find_member(fi_type, "VertexDatas")
    if vd_arr_member is None or vd_arr_member.type != ArrayOfReferencesMember:
        return None, "no VertexDatas array"
    vd_refs = g.read_member(fi_ref[0], fi_ref[1], vd_arr_member)
    if not vd_refs:
        return None, "empty VertexDatas"
    vd_type = g.parse_type(vd_arr_member.ref_type[0], vd_arr_member.ref_type[1])
    verts_member = find_member(vd_type, "Vertices")
    if verts_member is None:
        return None, "no Vertices member"

    lo = [float("inf")] * 3
    hi = [float("-inf")] * 3
    total = 0
    for sect, off in vd_refs:
        moff = off + verts_member.offset
        type_ref = g.resolve(sect, moff + 0)
        blob_ref = g.resolve(sect, moff + 12)
        count = g.i32(g.sdo(sect) + moff + 8)
        if not type_ref or not blob_ref or count <= 0:
            continue
        comp_td = g.parse_type(type_ref[0], type_ref[1])
        stride = 0
        pos_off = None
        for m in comp_td.members:
            if m.name == "Position" and pos_off is None:
                pos_off = stride
            stride += g.member_size(m)
        if pos_off is None or stride <= 0:
            return None, "component chain has no Position member"
        base = g.sdo(blob_ref[0]) + blob_ref[1]
        for i in range(count):
            x, y, z = struct.unpack_from("<3f", g.data, base + i * stride + pos_off)
            if x < lo[0]:
                lo[0] = x
            if y < lo[1]:
                lo[1] = y
            if z < lo[2]:
                lo[2] = z
            if x > hi[0]:
                hi[0] = x
            if y > hi[1]:
                hi[1] = y
            if z > hi[2]:
                hi[2] = z
        total += count
    if total == 0:
        return None, "no vertices read"
    return (lo, hi), f"{len(vd_refs)} vertex-data blobs, {total} verts"


def main():
    if len(sys.argv) < 2:
        print("usage: gr2_bounds.py <file.gr2> [more.gr2 ...]")
        return 1
    for path in sys.argv[1:]:
        g = GR2File(path)
        bounds, note = mesh_bounds(g)
        name = Path(path).name
        if bounds is None:
            print(f"{name}: FAILED ({note})")
            continue
        lo, hi = bounds
        size = [hi[i] - lo[i] for i in range(3)]
        print(f"{name}: {note}")
        print(f"  min=({lo[0]:.3f}, {lo[1]:.3f}, {lo[2]:.3f})")
        print(f"  max=({hi[0]:.3f}, {hi[1]:.3f}, {hi[2]:.3f})")
        print(f"  size=({size[0]:.3f}, {size[1]:.3f}, {size[2]:.3f})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
