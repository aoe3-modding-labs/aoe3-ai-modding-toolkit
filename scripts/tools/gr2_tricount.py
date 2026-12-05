"""Count triangles (and vertices) in an AoE3 DE GR2 via TriTopology indices.

Reuses gr2_reader.py's container + type-tree parsing (official b867b0ca
files only — compressed 29de6cc0 exporter output not supported).
Pairs with gr2_bounds.py for size context.

Usage:
    python scripts/tools/gr2_tricount.py <file.gr2> [more.gr2 ...]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gr2_reader import (  # noqa: E402
    ArrayOfReferencesMember,
    GR2File,
    ReferenceToArrayMember,
    find_member,
)


def tri_counts(g: GR2File):
    fi_type, fi_ref = g.file_info()
    tt_member = find_member(fi_type, "TriTopologies")
    if tt_member is None or tt_member.type != ArrayOfReferencesMember:
        return None, "no TriTopologies"
    tt_refs = g.read_member(fi_ref[0], fi_ref[1], tt_member)
    tt_type = g.parse_type(tt_member.ref_type[0], tt_member.ref_type[1])
    idx_member = find_member(tt_type, "Indices")
    if idx_member is None or idx_member.type != ReferenceToArrayMember:
        return None, "no Indices member"

    tris = 0
    for sect, off in tt_refs:
        val = g.read_member(sect, off, idx_member)
        if not val:
            continue
        _ptr, count = val
        tris += count // 3

    verts = 0
    vd_member = find_member(fi_type, "VertexDatas")
    if vd_member is not None and vd_member.type == ArrayOfReferencesMember:
        vd_refs = g.read_member(fi_ref[0], fi_ref[1], vd_member)
        vd_type = g.parse_type(vd_member.ref_type[0], vd_member.ref_type[1])
        verts_member = find_member(vd_type, "Vertices")
        for sect, off in vd_refs:
            moff = off + verts_member.offset
            verts += g.i32(g.sdo(sect) + moff + 8)  # variant-array count slot
    return (tris, verts), f"{len(tt_refs)} topologies"


def main():
    if len(sys.argv) < 2:
        print("usage: gr2_tricount.py <file.gr2> [more.gr2 ...]")
        return 1
    for path in sys.argv[1:]:
        name = Path(path).name
        try:
            counts, note = tri_counts(GR2File(path))
        except Exception as e:  # compressed or unexpected layout
            print(f"{name}: FAILED ({e})")
            continue
        if counts is None:
            print(f"{name}: FAILED ({note})")
            continue
        tris, verts = counts
        print(f"{name}: {tris} tris, {verts} verts ({note})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
