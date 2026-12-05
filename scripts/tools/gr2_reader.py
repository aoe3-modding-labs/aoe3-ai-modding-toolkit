"""Minimal Granny 2.11 (GR2 v7, 64-bit) reader for AoE3 DE asset introspection.

Parses the GR2 container (magic, file_header, sections, pointer fixups),
the self-describing type tree (44-byte data_type_definition nodes), and
walks typed objects to extract skeleton bone rest poses and animation
transform-track keyframes.

Scope: read-only introspection. Validated against official
frigate.gr2 / frigate_walk.gr2 (Granny SDK 2.11.9.1, file format 7).
"""
from __future__ import annotations

import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

# member_type enum (granny_data_type_definition.h)
EndMember = 0
InlineMember = 1
ReferenceMember = 2
ReferenceToArrayMember = 3
ArrayOfReferencesMember = 4
VariantReferenceMember = 5
ReferenceToVariantArrayMember = 7
StringMember = 8
TransformMember = 9
Real32Member = 10
Int8Member = 11
UInt8Member = 12
BinormalInt8Member = 13
NormalUInt8Member = 14
Int16Member = 15
UInt16Member = 16
BinormalInt16Member = 17
NormalUInt16Member = 18
Int32Member = 19
UInt32Member = 20
Real16Member = 21
EmptyReferenceMember = 22

MEMBER_TYPE_NAME = {
    0: "End", 1: "Inline", 2: "Reference", 3: "RefToArray", 4: "ArrayOfRef",
    5: "VariantRef", 7: "RefToVariantArray", 8: "String", 9: "Transform",
    10: "Real32", 11: "Int8", 12: "UInt8", 13: "BinormalInt8", 14: "NormalUInt8",
    15: "Int16", 16: "UInt16", 17: "BinormalInt16", 18: "NormalUInt16",
    19: "Int32", 20: "UInt32", 21: "Real16", 22: "EmptyRef",
}

# Built-in member byte sizes (packed, no alignment padding in AoE3 DE serialization).
BUILTIN_SIZE = {
    Real32Member: 4, Real16Member: 2,
    Int8Member: 1, UInt8Member: 1, BinormalInt8Member: 1, NormalUInt8Member: 1,
    Int16Member: 2, UInt16Member: 2, BinormalInt16Member: 2, NormalUInt16Member: 2,
    Int32Member: 4, UInt32Member: 4,
    StringMember: 8, ReferenceMember: 8, VariantReferenceMember: 8,
    EmptyReferenceMember: 8, ReferenceToVariantArrayMember: 8,
    ReferenceToArrayMember: 12,      # {count(4), ptr(8)@4} -- confirmed vs tri_topology
    ArrayOfReferencesMember: 12,  # {count(4), ptr(8)}
    TransformMember: 68,          # {flags(4)+pos(12)+quat(16)+scale(36)}
}

NODE_SIZE = 44  # data_type_definition node, 64-bit


@dataclass
class Member:
    type: int
    name: str
    ref_type: Optional[tuple]   # (sect, off) of referenced type def, or None
    array_width: int
    offset: int = 0             # byte offset within parent struct (computed)


@dataclass
class TypeDef:
    members: list  # list[Member], excluding the EndMember terminator
    sect: int
    off: int


class GR2File:
    def __init__(self, path):
        self.path = str(path)
        self.data = Path(path).read_bytes()
        self._N = len(self.data)
        self._parse_header()
        self._parse_fixups()
        self._type_cache = {}

    _N = 0  # set in __init__

    # ---- low-level helpers ----
    def u32(self, o):
        if o < 0 or o + 4 > self._N:
            return 0
        return struct.unpack_from("<I", self.data, o)[0]

    def i32(self, o):
        if o < 0 or o + 4 > self._N:
            return 0
        return struct.unpack_from("<i", self.data, o)[0]

    def f32(self, o):
        if o < 0 or o + 4 > self._N:
            return 0.0
        return struct.unpack_from("<f", self.data, o)[0]

    def cstr(self, off):
        end = self.data.find(b"\x00", off)
        return self.data[off:end].decode("latin1", errors="replace")

    def sdo(self, i):
        return self.sections[i][1]  # DataOffset

    # ---- header / sections / fixups ----
    def _parse_header(self):
        d = self.data
        # grn_file_magic_value (32 bytes): MagicValue[4] + HeaderSize + HeaderFormat + Reserved[2]
        self.magic = d[0:16]
        self.header_size = self.u32(16)
        # grn_file_header @ 0x20 (72 bytes)
        self.version = self.u32(0x20)
        self.total_size = self.u32(0x24)
        self.crc = self.u32(0x28)
        sec_arr_off = self.u32(0x2C)
        self.sec_count = self.u32(0x30)
        self.root_type_si = self.u32(0x34)
        self.root_type_off = self.u32(0x38)
        self.root_obj_si = self.u32(0x3C)
        self.root_obj_off = self.u32(0x40)
        self.type_tag = self.u32(0x44)
        # section array at 32 + sec_arr_off, 44 bytes each
        sec_base = 32 + sec_arr_off
        self.sections = []
        for i in range(self.sec_count):
            o = sec_base + i * 44
            self.sections.append(struct.unpack_from("<11I", d, o))

    def _parse_fixups(self):
        self.fixmaps = {}
        for si in range(self.sec_count):
            pfo, pfc = self.sections[si][7], self.sections[si][8]
            m = {}
            for k in range(pfc):
                o = pfo + k * 12
                m[self.u32(o)] = (self.u32(o + 4), self.u32(o + 8))
            self.fixmaps[si] = m

    def resolve(self, sect, off_in_sec):
        """Resolve a pointer field at (sect, off_in_sec) via fixup -> (tsi, toff) or None."""
        return self.fixmaps[sect].get(off_in_sec)

    # ---- type tree ----
    def parse_type(self, sect, off):
        key = (sect, off)
        if key in self._type_cache:
            return self._type_cache[key]
        members = []
        o = off
        for _ in range(500):
            f = self.sdo(sect) + o
            typ = self.u32(f)
            nm = self.resolve(sect, o + 4)
            rt = self.resolve(sect, o + 12)
            aw = self.i32(f + 20)
            name = self.cstr(self.sdo(nm[0]) + nm[1]) if nm else ""
            members.append(Member(type=typ, name=name, ref_type=rt, array_width=aw))
            if typ == EndMember:
                break
            o += NODE_SIZE
        td = TypeDef(members=members[:-1], sect=sect, off=off)  # drop EndMember
        # compute member offsets (packed)
        cur = 0
        for m in td.members:
            m.offset = cur
            cur += self.member_size(m)
        self._type_cache[key] = td
        return td

    def member_size(self, m: Member):
        t = m.type
        if t in BUILTIN_SIZE:
            base = BUILTIN_SIZE[t]
        elif t == InlineMember:
            base = self._inline_size(m.ref_type)
        else:
            base = 8  # default pointer-ish
        if m.array_width > 0:
            base *= m.array_width
        return base

    def _inline_size(self, ref_type):
        if ref_type is None:
            return 0
        td = self.parse_type(ref_type[0], ref_type[1])
        return sum(self.member_size(mm) for mm in td.members)

    # ---- object reading ----
    def read_member(self, sect, base_off, m: Member):
        """Read a member's value at (sect, base_off + m.offset)."""
        off = base_off + m.offset
        t = m.type
        if t == StringMember:
            r = self.resolve(sect, off)
            return self.cstr(self.sdo(r[0]) + r[1]) if r else ""
        if t in (ReferenceMember, VariantReferenceMember, EmptyReferenceMember):
            r = self.resolve(sect, off)
            return r  # (tsi, toff)
        if t == ArrayOfReferencesMember:
            count = self.i32(self.sdo(sect) + off)
            r = self.resolve(sect, off + 4)
            if not r or count == 0:
                return []
            arr = []
            for i in range(count):
                er = self.resolve(r[0], r[1] + i * 8)
                arr.append(er)
            return arr
        if t == ReferenceToArrayMember:
            count = self.i32(self.sdo(sect) + off)
            r = self.resolve(sect, off + 4)
            if not r or count == 0:
                return []
            # inline array of count elements of ref_type
            return (r, count)
        if t == TransformMember:
            return self.read_transform(sect, off)
        if t == Real32Member:
            return self.f32(self.sdo(sect) + off)
        if t in (Int32Member, UInt32Member):
            return self.i32(self.sdo(sect) + off)
        if t in (Int16Member, UInt16Member, BinormalInt16Member, NormalUInt16Member):
            return struct.unpack_from("<h", self.data, self.sdo(sect) + off)[0]
        if t in (Int8Member, UInt8Member, BinormalInt8Member, NormalUInt8Member):
            return self.data[self.sdo(sect) + off]
        if t == InlineMember:
            td = self.parse_type(m.ref_type[0], m.ref_type[1]) if m.ref_type else None
            return td  # caller can recurse
        return None

    def read_transform(self, sect, off):
        o = self.sdo(sect) + off
        flags = self.u32(o)
        pos = struct.unpack_from("<3f", self.data, o + 4)
        quat = struct.unpack_from("<4f", self.data, o + 16)
        scale = struct.unpack_from("<9f", self.data, o + 32)  # 3x3
        return {"flags": flags, "position": pos, "orientation": quat, "scale": scale}

    # ---- high-level ----
    def file_info(self):
        rt = self.parse_type(self.root_type_si, self.root_type_off)
        return rt, (self.root_obj_si, self.root_obj_off)

    def get_member_by_name(self, td: TypeDef, sect, base_off, name):
        for m in td.members:
            if m.name == name:
                return self.read_member(sect, base_off, m)
        return None


def find_member(td: TypeDef, name):
    for m in td.members:
        if m.name == name:
            return m
    return None


def extract_skeleton(g: GR2File):
    """Return list of bones: {name, parent, local_transform} from a model GR2."""
    fi_type, fi_ref = g.file_info()
    # Skeletons = ArrayOfReferencesMember
    skel_arr = g.get_member_by_name(fi_type, fi_ref[0], fi_ref[1], "Skeletons")
    if not skel_arr:
        return None, "no Skeletons member"
    # skel_arr is list of (si,off) refs to skeleton structs
    if not skel_arr:
        return None, "empty Skeletons array"
    skel_ref = skel_arr[0]
    # parse skeleton type: find member 'Bones'
    # skeleton type is referenced by file_info.Skeletons member's ref_type
    sk_member = find_member(fi_type, "Skeletons")
    skel_type = g.parse_type(sk_member.ref_type[0], sk_member.ref_type[1])
    bones_val = g.get_member_by_name(skel_type, skel_ref[0], skel_ref[1], "Bones")
    bone_count = g.get_member_by_name(skel_type, skel_ref[0], skel_ref[1], "BoneCount")
    # Bones is ReferenceToArray -> (ptr_ref, count) inline array of bone structs
    bones_member = find_member(skel_type, "Bones")
    bone_type = g.parse_type(bones_member.ref_type[0], bones_member.ref_type[1]) if bones_member.ref_type else None
    bones = []
    if bones_member.type == ReferenceToArrayMember:
        ptr_ref, count = bones_val
        for i in range(count):
            boff = ptr_ref[1] + i * g._inline_size(bones_member.ref_type)
            b = read_bone(g, bone_type, ptr_ref[0], boff)
            bones.append(b)
    elif bones_member.type == ArrayOfReferencesMember:
        for br in bones_val:
            b = read_bone(g, bone_type, br[0], br[1])
            bones.append(b)
    return bones, skel_type


def read_bone(g: GR2File, bone_type: TypeDef, sect, off):
    name = g.get_member_by_name(bone_type, sect, off, "Name")
    parent = g.get_member_by_name(bone_type, sect, off, "ParentIndex")
    lt = g.get_member_by_name(bone_type, sect, off, "LocalTransform")
    return {"name": name, "parent": parent, "local_transform": lt, "off": off, "sect": sect}


def _read_ref_array(g: GR2File, member: Member, sect, off):
    """Read a ReferenceToArray of inline structs -> (elem_type, sect, base, count, stride)."""
    val = g.read_member(sect, off, member)
    if not val:
        return None
    ptr_ref, count = val
    elem_type = g.parse_type(member.ref_type[0], member.ref_type[1]) if member.ref_type else None
    stride = g._inline_size(member.ref_type)
    return elem_type, ptr_ref[0], ptr_ref[1], count, stride


def _iter_member_structs(g: GR2File, member: Member, sect, off):
    """Yield (elem_type, esect, eoff) for each struct in an array member,
    handling both ReferenceToArray (inline) and ArrayOfReferences."""
    if member.type == ReferenceToArrayMember:
        pack = _read_ref_array(g, member, sect, off)
        if pack:
            etype, esect, ebase, count, stride = pack
            for i in range(count):
                yield etype, esect, ebase + i * stride
    else:
        for ref in (g.read_member(sect, off, member) or []):
            if ref:
                etype = g.parse_type(member.ref_type[0], member.ref_type[1]) if member.ref_type else None
                yield etype, ref[0], ref[1]


def extract_meshes(g: GR2File):
    """Return mesh contract: name, material names, bone-binding bone names,
    vertex/index counts, for every mesh in a plain-magic GR2."""
    fi_type, fi_ref = g.file_info()
    meshes_member = find_member(fi_type, "Meshes")
    if meshes_member is None:
        return []
    mesh_refs = g.read_member(fi_ref[0], fi_ref[1], meshes_member)
    mesh_type = g.parse_type(meshes_member.ref_type[0], meshes_member.ref_type[1])

    vd_member = find_member(fi_type, "VertexDatas")
    tt_member = find_member(fi_type, "TriTopologies")
    vd_refs = g.read_member(fi_ref[0], fi_ref[1], vd_member) if vd_member else []
    tt_refs = g.read_member(fi_ref[0], fi_ref[1], tt_member) if tt_member else []
    vd_type = g.parse_type(vd_member.ref_type[0], vd_member.ref_type[1]) if vd_member else None
    tt_type = g.parse_type(tt_member.ref_type[0], tt_member.ref_type[1]) if tt_member else None

    out = []
    for mi, mref in enumerate(mesh_refs):
        sect, off = mref
        entry = {"index": mi}
        entry["name"] = g.get_member_by_name(mesh_type, sect, off, "Name")
        # materials
        mats = []
        mat_member = find_member(mesh_type, "MaterialBindings")
        if mat_member is not None:
            for mb_type, msect, moff in _iter_member_structs(g, mat_member, sect, off):
                mat_ref = g.get_member_by_name(mb_type, msect, moff, "Material")
                if mat_ref:
                    mm = find_member(mb_type, "Material")
                    mt = g.parse_type(mm.ref_type[0], mm.ref_type[1])
                    mats.append(g.get_member_by_name(mt, mat_ref[0], mat_ref[1], "Name"))
        entry["materials"] = mats
        # bone bindings
        bones = []
        bb_member = find_member(mesh_type, "BoneBindings")
        if bb_member is not None:
            for bb_type, bsect, boff in _iter_member_structs(g, bb_member, sect, off):
                bones.append(g.get_member_by_name(bb_type, bsect, boff, "BoneName"))
        entry["bone_bindings"] = [b for b in bones if b]
        # vertex / index counts
        vdi = g.get_member_by_name(mesh_type, sect, off, "VertexDataIndex")
        tti = g.get_member_by_name(mesh_type, sect, off, "TriTopologyIndex")
        entry["vertex_data_index"] = vdi
        entry["tri_topology_index"] = tti
        if vd_type is not None and isinstance(vdi, int) and 0 <= vdi < len(vd_refs) and vd_refs[vdi]:
            vc = g.get_member_by_name(vd_type, vd_refs[vdi][0], vd_refs[vdi][1], "VertexCount")
            if vc is None:  # some serializations omit explicit count
                vc = "?"
            entry["vertex_count"] = vc
        if tt_type is not None and isinstance(tti, int) and 0 <= tti < len(tt_refs) and tt_refs[tti]:
            ic = g.get_member_by_name(tt_type, tt_refs[tti][0], tt_refs[tti][1], "IndexCount")
            vc2 = g.get_member_by_name(tt_type, tt_refs[tti][0], tt_refs[tti][1], "VertexCount")
            entry["index_count"] = ic
            entry["skinned_vertex_count"] = vc2
        out.append(entry)
    return out


def extract_models(g: GR2File):
    """Return model entries: name + initial placement + skeleton binding bone names."""
    fi_type, fi_ref = g.file_info()
    models_member = find_member(fi_type, "Models")
    if models_member is None:
        return []
    model_refs = g.read_member(fi_ref[0], fi_ref[1], models_member)
    model_type = g.parse_type(models_member.ref_type[0], models_member.ref_type[1])
    out = []
    for mref in model_refs:
        sect, off = mref
        entry = {"name": g.get_member_by_name(model_type, sect, off, "Name")}
        sb_member = find_member(model_type, "SkeletonBinding")
        if sb_member is not None and sb_member.ref_type:
            sb_ref = g.read_member(sect, off, sb_member)
            if sb_ref:
                sb_type = g.parse_type(sb_member.ref_type[0], sb_member.ref_type[1])
                bones_m = find_member(sb_type, "Bones")
                names = []
                if bones_m is not None and bones_m.type == ReferenceToArrayMember:
                    pack = _read_ref_array(g, bones_m, sb_ref[0], sb_ref[1])
                    if pack:
                        bt, bsect, bbase, bcount, bstride = pack
                        for i in range(bcount):
                            names.append(g.get_member_by_name(bt, bsect, bbase + i * bstride, "BoneName"))
                entry["skeleton_bones"] = [n for n in names if n]
        ip = g.get_member_by_name(model_type, sect, off, "InitialPlacement")
        entry["initial_placement"] = ip
        out.append(entry)
    return out


def main():
    if len(sys.argv) < 2:
        print("usage: gr2_reader.py <file.gr2> [--bones] [--meshes]")
        return
    path = sys.argv[1]
    g = GR2File(path)
    print(f"file: {path}")
    print(f"version={g.version} sections={g.sec_count} type_tag={g.type_tag:#x}")
    fi_type, fi_ref = g.file_info()
    print("file_info members:")
    for m in fi_type.members:
        print(f"  {MEMBER_TYPE_NAME.get(m.type, m.type):12} {m.name:16} off={m.offset:#x} size={g.member_size(m)}")
    if "--meshes" in sys.argv:
        meshes = extract_meshes(g)
        print(f"\n=== MESHES ({len(meshes)}) ===")
        for m in meshes:
            print(f"  [{m['index']}] {m['name']}")
            print(f"      materials={m['materials']}")
            print(f"      bone_bindings({len(m['bone_bindings'])})={m['bone_bindings']}")
            print(f"      vertices={m.get('vertex_count')} indices={m.get('index_count')} skinned_verts={m.get('skinned_vertex_count')}")
        models = extract_models(g)
        print(f"\n=== MODELS ({len(models)}) ===")
        for mo in models:
            sb = mo.get("skeleton_bones", [])
            print(f"  {mo['name']}: skeleton_bones({len(sb)})={sb[:8]}{'...' if len(sb) > 8 else ''}")
        return
    bones, skel_type = extract_skeleton(g)
    if bones:
        print(f"\n=== SKELETON ({len(bones)} bones) ===")
        print("bone type members:")
        for m in (skel_type.members):
            bm = None
        # print bone type layout
        sk_bones_m = find_member(skel_type, "Bones")
        if sk_bones_m and sk_bones_m.ref_type:
            bt = g.parse_type(sk_bones_m.ref_type[0], sk_bones_m.ref_type[1])
            for m in bt.members:
                print(f"  bone.{MEMBER_TYPE_NAME.get(m.type, m.type):12} {m.name:16} off={m.offset:#x} size={g.member_size(m)}")
        print(f"\nbone count: {len(bones)}")
        for b in bones:
            lt = b["local_transform"]
            if lt:
                p = tuple(round(x, 4) for x in lt["position"])
                q = tuple(round(x, 4) for x in lt["orientation"])
                import math
                qn = math.sqrt(sum(v * v for v in lt["orientation"]))
                print(f"  {b['name']:20} parent={b['parent']:3} pos={p} quat={q} qnorm={qn:.4f}")
            else:
                print(f"  {b['name']:20} parent={b['parent']} (no LocalTransform)")


if __name__ == "__main__":
    main()
