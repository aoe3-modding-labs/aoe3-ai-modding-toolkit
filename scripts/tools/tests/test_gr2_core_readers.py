"""Synthetic GR2 container tests; no exported game model is required."""
from __future__ import annotations

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "scripts" / "tools"
sys.path.insert(0, str(TOOLS))

from gr2_bounds import mesh_bounds
from gr2_reader import GR2File
from gr2_tricount import tri_counts


def build_synthetic_gr2() -> bytes:
    root_type, vd_type, tt_type, comp_type, int_type = 0, 132, 220, 308, 396
    root_obj, vd_refs, tt_refs = 440, 464, 472
    vd_obj, tt_obj, vertices, indices = 480, 500, 512, 536
    strings_at = 560
    names = ("VertexDatas", "TriTopologies", "Vertices", "Indices", "Position")
    string_offsets = {}
    string_data = bytearray()
    for name in names:
        string_offsets[name] = strings_at + len(string_data)
        string_data.extend(name.encode("ascii") + b"\x00")
    data = bytearray(strings_at) + string_data
    fixups: list[tuple[int, int]] = []

    def node(off: int, typ: int, name: str | None = None,
             ref_type: int | None = None, array_width: int = 0) -> None:
        struct.pack_into("<I", data, off, typ)
        struct.pack_into("<i", data, off + 20, array_width)
        if name is not None:
            fixups.append((off + 4, string_offsets[name]))
        if ref_type is not None:
            fixups.append((off + 12, ref_type))

    node(root_type, 4, "VertexDatas", vd_type)
    node(root_type + 44, 4, "TriTopologies", tt_type)
    node(root_type + 88, 0)
    node(vd_type, 5, "Vertices", comp_type)
    node(vd_type + 44, 0)
    node(tt_type, 3, "Indices", int_type)
    node(tt_type + 44, 0)
    node(comp_type, 10, "Position", array_width=3)
    node(comp_type + 44, 0)
    node(int_type, 0)

    struct.pack_into("<I", data, root_obj, 1)
    struct.pack_into("<I", data, root_obj + 12, 1)
    fixups.extend(((root_obj + 4, vd_refs), (root_obj + 16, tt_refs)))
    fixups.extend(((vd_refs, vd_obj), (tt_refs, tt_obj)))
    struct.pack_into("<I", data, vd_obj + 8, 2)
    fixups.extend(((vd_obj, comp_type), (vd_obj + 12, vertices)))
    struct.pack_into("<I", data, tt_obj, 6)
    fixups.append((tt_obj + 4, indices))
    struct.pack_into("<6f", data, vertices, 1.0, 2.0, 3.0, -1.0, 4.0, 0.0)
    struct.pack_into("<6I", data, indices, 0, 1, 0, 1, 0, 1)

    data_base = 148
    fixup_base = data_base + len(data)
    output = bytearray(fixup_base)
    struct.pack_into("<I", output, 16, 32)
    struct.pack_into(
        "<18I", output, 32,
        7, 0, 0, 72, 1,
        0, root_type, 0, root_obj, 0xB867B0CA,
        0, 0, 0, 0, 0, 0, 0, 0,
    )
    struct.pack_into(
        "<11I", output, 104,
        0, data_base, len(data), len(data), 4, 0, 0,
        fixup_base, len(fixups), 0, 0,
    )
    output[data_base:] = data
    for pointer_off, target_off in fixups:
        output.extend(struct.pack("<III", pointer_off, 0, target_off))
    struct.pack_into("<I", output, 0x24, len(output))
    return bytes(output)


def test_reader_bounds_and_triangle_count(tmp_path):
    path = tmp_path / "synthetic.gr2"
    path.write_bytes(build_synthetic_gr2())
    gr2 = GR2File(path)
    assert gr2.version == 7
    assert gr2.type_tag == 0xB867B0CA
    root, _root_obj = gr2.file_info()
    assert [member.name for member in root.members] == ["VertexDatas", "TriTopologies"]

    bounds, note = mesh_bounds(gr2)
    assert bounds == ([-1.0, 2.0, 0.0], [1.0, 4.0, 3.0]), note
    counts, note = tri_counts(gr2)
    assert counts == (2, 2), note
