"""Mandatory pre-rigging intake gate for Tripo / AI-generated character GLBs.

Runs structural, topological, pose-separability, texture/UV, anatomical proportion,
and optional Blender 8-panel neon-magenta backface visual checks BEFORE spending
decimation/rigging/agent effort on a broken or incomplete AI mesh.

Read-only on the source GLB; outputs go under `--out-dir` (default:
`<repo>/artifacts/intake_gate/<stem>_<timestamp>/`).

Exit codes:
  0  PASS             Ready for user visual sign-off and subsequent rigging
  2  WARN_REVIEW      Minor/borderline flags; must review intake_sheet.jpg carefully
  1  FAIL_REGENERATE  Rejected — stop and regenerate cleanly in Tripo instead of patching
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components

REPO_ROOT = Path(__file__).resolve().parents[2]
RENDER_HELPER = Path(__file__).resolve().with_name("_tripo_intake_render_blender.py")

CLOSEUP_FAIL_SLUGS = {"05_head_front_close", "06_head_side_close", "07_torso_collar_close"}

CHECKLIST_ZH = [
    "1. 头脸/帽额交界：面部完整、帽檐与额头自然衔接且 RTS 3/4 俯视角能看清五官与胡须。",
    "2. 帽子/头盔与轮廓：主剪影符合参考图，无牛角/飞碟/怪冠畸变。",
    "3. 领口/胸襟/材质：无破洞、无红蓝混色溢色、无跨块错层折皱。",
    "4. 绑骨姿态与连体风险：对称标准 A-Pose/T-Pose，双手与裤腿分离，无连体武器及违和连体大披风。",
    "5. 手脚比例：五指手掌自然未畸大或糊成团，双腿比例正常未被长袍吞没。",
    "6. 洋红背面曝光：8 张图（尤其特写 05/06/07）无刺眼洋红 (#FF00FF) 空洞/单面破口。",
]


class GlbParseError(RuntimeError):
    """Raised when the input file is not a readable GLB 2.0 character asset."""


@dataclass
class ParsedGlb:
    """Extracted geometry, UV, primitive, and embedded texture metadata from a GLB."""

    positions: np.ndarray
    triangles: np.ndarray
    uvs: np.ndarray | None
    non_finite_pos: int
    non_finite_uv: int
    missing_uv_prims: int
    mesh_count: int
    prim_count: int
    has_skin: bool
    double_sided_flags: list[bool]
    tex_sizes: list[tuple[int, int]]
    bad_textures: int
    prim_tex_sizes: list[tuple[int, int] | None]


def find_blender(explicit: str | None = None) -> Path | None:
    """Locate Blender executable without hardcoded personal paths."""
    if explicit:
        p = Path(explicit)
        return p if p.is_file() else None
    env_p = os.environ.get("BLENDER_EXE")
    if env_p:
        p = Path(env_p)
        if p.is_file():
            return p
    prog = os.environ.get("ProgramFiles") or r"C:\Program Files"
    bf_dir = Path(prog) / "Blender Foundation"
    if bf_dir.is_dir():
        candidates = sorted(bf_dir.glob("Blender */blender.exe"), reverse=True)
        for cand in candidates:
            if cand.is_file():
                return cand
    which = shutil.which("blender")
    return Path(which) if which else None


def _read_accessor(gltf: dict[str, Any], bin_chunk: bytes, acc_idx: int) -> np.ndarray:
    comp_dtype = {
        5120: np.int8,
        5121: np.uint8,
        5122: np.int16,
        5123: np.uint16,
        5125: np.uint32,
        5126: np.float32,
    }
    type_cnt = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}

    acc = gltf["accessors"][acc_idx]
    if "bufferView" not in acc:
        raise GlbParseError(f"Accessor {acc_idx} missing bufferView (sparse accessors unsupported)")
    bv = gltf["bufferViews"][acc["bufferView"]]
    dt = np.dtype(comp_dtype[acc["componentType"]])
    cnt = int(acc["count"])
    nc = type_cnt[acc["type"]]
    byte_off = int(bv.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
    elem_bytes = dt.itemsize * nc
    stride = int(bv.get("byteStride", elem_bytes))

    if byte_off + (cnt - 1) * stride + elem_bytes > len(bin_chunk):
        raise GlbParseError(f"Accessor {acc_idx} out of BIN buffer bounds")

    if stride == elem_bytes:
        arr = np.frombuffer(bin_chunk, dtype=dt, count=cnt * nc, offset=byte_off)
        out = arr.reshape((cnt, nc)) if nc > 1 else arr
    else:
        out = np.empty((cnt, nc), dtype=dt)
        for i in range(cnt):
            out[i] = np.frombuffer(bin_chunk, dtype=dt, count=nc, offset=byte_off + i * stride)
        if nc == 1:
            out = out[:, 0]

    if acc.get("normalized") and np.issubdtype(dt, np.integer):
        info = np.iinfo(dt)
        denom = float(info.max if np.issubdtype(dt, np.unsignedinteger) else max(abs(info.min), info.max))
        out = out.astype(np.float64) / denom
    return out


def _node_local_matrix(node: dict[str, Any]) -> np.ndarray:
    if "matrix" in node:
        return np.array(node["matrix"], dtype=np.float64).reshape((4, 4), order="F")
    mat = np.eye(4, dtype=np.float64)
    s = np.array(node.get("scale", [1.0, 1.0, 1.0]), dtype=np.float64)
    x, y, z, w = (float(v) for v in node.get("rotation", [0.0, 0.0, 0.0, 1.0]))
    t = node.get("translation", [0.0, 0.0, 0.0])
    rot = np.array(
        [
            [1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - z * w), 2.0 * (x * z + y * w)],
            [2.0 * (x * y + z * w), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - x * w)],
            [2.0 * (x * z - y * w), 2.0 * (y * z + x * w), 1.0 - 2.0 * (x * x + y * y)],
        ],
        dtype=np.float64,
    )
    mat[:3, :3] = rot * s[None, :]
    mat[:3, 3] = t
    return mat


def _decode_texture_size(
    gltf: dict[str, Any],
    bin_chunk: bytes,
    mat_idx: int | None,
    cache: dict[int, tuple[int, int] | None],
) -> tuple[tuple[int, int] | None, bool, bool]:
    """Return (base_tex_size, had_tex_ref, decode_failed) for a primitive material."""
    materials = gltf.get("materials", [])
    if mat_idx is None or mat_idx < 0 or mat_idx >= len(materials):
        return None, False, False
    mat = materials[mat_idx]
    btex = mat.get("pbrMetallicRoughness", {}).get("baseColorTexture")
    if not btex:
        return None, False, False
    tex_idx = int(btex["index"])
    if tex_idx in cache:
        sz = cache[tex_idx]
        return sz, True, (sz is None)

    textures = gltf.get("textures", [])
    images = gltf.get("images", [])
    if tex_idx < 0 or tex_idx >= len(textures):
        cache[tex_idx] = None
        return None, True, True
    src_idx = textures[tex_idx].get("source")
    if src_idx is None or src_idx < 0 or src_idx >= len(images):
        cache[tex_idx] = None
        return None, True, True
    img = images[src_idx]
    if "bufferView" not in img:
        cache[tex_idx] = None
        return None, True, True

    bv = gltf["bufferViews"][img["bufferView"]]
    bo = int(bv.get("byteOffset", 0))
    bl = int(bv["byteLength"])
    raw = bin_chunk[bo : bo + bl]
    try:
        with Image.open(io.BytesIO(raw)) as im:
            sz = (int(im.width), int(im.height))
    except Exception:
        cache[tex_idx] = None
        return None, True, True

    cache[tex_idx] = sz
    return sz, True, False


def parse_glb(glb_path: Path) -> ParsedGlb:
    """Parse a binary GLB 2.0 file and extract merged world-space mesh + texture metadata."""
    try:
        data = glb_path.read_bytes()
    except OSError as exc:
        raise GlbParseError(f"Cannot read file: {exc}") from exc

    if len(data) < 20:
        raise GlbParseError("File too small to be a valid GLB 2.0")
    magic, version, length = struct.unpack_from("<III", data, 0)
    if magic != 0x46546C67 or version != 2:
        raise GlbParseError(f"Invalid GLB header (magic={magic:#x}, version={version})")
    if length > len(data):
        raise GlbParseError("Truncated GLB payload")

    off = 12
    gltf: dict[str, Any] | None = None
    bin_chunk = b""
    while off + 8 <= length:
        clen, ctype = struct.unpack_from("<II", data, off)
        if off + 8 + clen > length:
            raise GlbParseError("Truncated GLB chunk")
        cdata = data[off + 8 : off + 8 + clen]
        off += 8 + clen
        if ctype == 0x4E4F534A:
            try:
                gltf = json.loads(cdata.decode("utf-8"))
            except Exception as exc:
                raise GlbParseError(f"Invalid glTF JSON chunk: {exc}") from exc
        elif ctype == 0x004E4942:
            bin_chunk = cdata

    if gltf is None:
        raise GlbParseError("Missing glTF JSON chunk")

    nodes = gltf.get("nodes", [])
    parents: dict[int, int] = {}
    for idx, node in enumerate(nodes):
        for child in node.get("children", []):
            parents[int(child)] = idx

    def node_world(idx: int) -> np.ndarray:
        mat = _node_local_matrix(nodes[idx])
        visited = {idx}
        cur = idx
        while cur in parents:
            cur = parents[cur]
            if cur in visited:
                raise GlbParseError("Cycle in node hierarchy")
            visited.add(cur)
            mat = _node_local_matrix(nodes[cur]) @ mat
        return mat

    mesh_nodes = [(i, int(n["mesh"])) for i, n in enumerate(nodes) if "mesh" in n]
    if not mesh_nodes:
        mesh_nodes = [(None, mi) for mi in range(len(gltf.get("meshes", [])))]
    if not mesh_nodes:
        raise GlbParseError("GLB contains zero meshes")

    all_pos: list[np.ndarray] = []
    all_tris: list[np.ndarray] = []
    all_uv: list[np.ndarray] = []
    v_off = 0
    prim_count = 0
    missing_uv_prims = 0
    non_finite_pos = 0
    non_finite_uv = 0
    double_sided_flags: list[bool] = []
    prim_tex_sizes: list[tuple[int, int] | None] = []
    seen_tex_sizes: list[tuple[int, int]] = []
    bad_textures = 0
    tex_cache: dict[int, tuple[int, int] | None] = {}
    materials = gltf.get("materials", [])

    for ni, mi in mesh_nodes:
        world = node_world(ni) if ni is not None else np.eye(4, dtype=np.float64)
        mesh = gltf["meshes"][mi]
        for prim in mesh.get("primitives", []):
            prim_count += 1
            mode = int(prim.get("mode", 4))
            if mode != 4:
                raise GlbParseError(f"Unsupported non-triangle primitive mode={mode}")
            attrs = prim.get("attributes", {})
            if "POSITION" not in attrs:
                raise GlbParseError("Primitive missing POSITION attribute")

            pos = _read_accessor(gltf, bin_chunk, int(attrs["POSITION"])).astype(np.float64)
            if not np.isfinite(pos).all():
                non_finite_pos += int((~np.isfinite(pos)).any(axis=1).sum())
            pos_w = (pos @ world[:3, :3].T) + world[:3, 3]

            if "TEXCOORD_0" in attrs:
                uv = _read_accessor(gltf, bin_chunk, int(attrs["TEXCOORD_0"])).astype(np.float64)
                if not np.isfinite(uv).all():
                    non_finite_uv += int((~np.isfinite(uv)).any(axis=1).sum())
            else:
                missing_uv_prims += 1
                uv = np.zeros((len(pos), 2), dtype=np.float64)

            if "indices" in prim:
                idx_raw = _read_accessor(gltf, bin_chunk, int(prim["indices"])).astype(np.int64)
                if len(idx_raw) % 3 != 0:
                    raise GlbParseError("Index buffer length not divisible by 3")
                tris = idx_raw.reshape(-1, 3)
            else:
                if len(pos) % 3 != 0:
                    raise GlbParseError("Non-indexed POSITION length not divisible by 3")
                tris = np.arange(len(pos), dtype=np.int64).reshape(-1, 3)

            mat_idx = prim.get("material")
            if mat_idx is not None and 0 <= int(mat_idx) < len(materials):
                double_sided_flags.append(bool(materials[int(mat_idx)].get("doubleSided", False)))
            else:
                double_sided_flags.append(False)

            tex_sz, had_ref, dec_fail = _decode_texture_size(gltf, bin_chunk, mat_idx, tex_cache)
            prim_tex_sizes.append(tex_sz)
            if tex_sz is not None and tex_sz not in seen_tex_sizes:
                seen_tex_sizes.append(tex_sz)
            if had_ref and dec_fail:
                bad_textures += 1

            all_pos.append(pos_w)
            all_uv.append(uv)
            all_tris.append(tris + v_off)
            v_off += len(pos)

    if not all_pos:
        raise GlbParseError("No triangles found in GLB primitives")

    return ParsedGlb(
        positions=np.vstack(all_pos),
        triangles=np.vstack(all_tris),
        uvs=None if missing_uv_prims == prim_count else np.vstack(all_uv),
        non_finite_pos=non_finite_pos,
        non_finite_uv=non_finite_uv,
        missing_uv_prims=missing_uv_prims,
        mesh_count=len(mesh_nodes),
        prim_count=prim_count,
        has_skin=bool(gltf.get("skins")),
        double_sided_flags=double_sided_flags,
        tex_sizes=seen_tex_sizes,
        bad_textures=bad_textures,
        prim_tex_sizes=prim_tex_sizes,
    )


def _worst_status(a: str, b: str) -> str:
    rank = {"PASS": 0, "WARN": 1, "FAIL": 2}
    return a if rank[a] >= rank[b] else b


def _make_check(name: str, status: str, reasons: list[str], detail: dict[str, Any]) -> dict[str, Any]:
    return {"name": name, "status": status, "reasons": reasons, "detail": detail}


def evaluate_geometry_and_structure(
    parsed: ParsedGlb,
    *,
    allow_open_shell: bool = False,
    allow_tight_pose: bool = False,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Compute quantitative metrics and run the 7 geometry/pose/UV checks."""
    P = parsed.positions
    T = parsed.triangles
    n_verts = len(P)
    n_tris = len(T)

    if n_tris == 0 or n_verts == 0 or parsed.non_finite_pos > 0:
        fail_chk = _make_check(
            "file_and_geometry_valid",
            "FAIL",
            [f"Invalid geometry: verts={n_verts}, tris={n_tris}, non_finite={parsed.non_finite_pos}"],
            {"verts": n_verts, "tris": n_tris, "non_finite_pos": parsed.non_finite_pos},
        )
        return {"verts": n_verts, "tris": n_tris}, [fail_chk]

    bmin = P.min(axis=0)
    bmax = P.max(axis=0)
    size = bmax - bmin
    H = float(size[1])
    if H <= 1e-6:
        fail_chk = _make_check(
            "file_and_geometry_valid",
            "FAIL",
            [f"Degenerate height H={H}"],
            {"size": [float(v) for v in size]},
        )
        return {"verts": n_verts, "tris": n_tris, "height": H}, [fail_chk]

    # Weld vertices by quantized coordinates (1e-5 * H) because GLB splits UV/normal seams.
    eps = max(H * 1e-5, 1e-6)
    q = np.round(P / eps).astype(np.int64)
    _, uniq_idx, inv = np.unique(q, axis=0, return_index=True, return_inverse=True)
    Pw = P[uniq_idx]
    n_wv = len(Pw)
    Tw = inv[T]
    valid_w = (Tw[:, 0] != Tw[:, 1]) & (Tw[:, 1] != Tw[:, 2]) & (Tw[:, 0] != Tw[:, 2])
    Tv = Tw[valid_w]

    # Triangle area + signed volume on original P/T
    p0, p1, p2 = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    cross = np.cross(p1 - p0, p2 - p0)
    tri_area = 0.5 * np.linalg.norm(cross, axis=1)
    zero_geo_tris = int((tri_area <= (H * 1e-6) ** 2).sum())
    zero_geo_pct = 100.0 * zero_geo_tris / max(n_tris, 1)
    signed_volume = float(np.sum(np.einsum("ij,ij->i", p0, np.cross(p1, p2))) / 6.0)

    # Edge manifoldness & open boundaries
    if len(Tv) > 0:
        edges = np.vstack(
            [
                np.sort(Tv[:, [0, 1]], axis=1),
                np.sort(Tv[:, [1, 2]], axis=1),
                np.sort(Tv[:, [2, 0]], axis=1),
            ]
        )
        ekeys = edges[:, 0].astype(np.int64) * (n_wv + 1) + edges[:, 1].astype(np.int64)
        ukeys, cnts = np.unique(ekeys, return_counts=True)
        total_edges = len(ukeys)
        open_mask = cnts == 1
        open_edges_n = int(open_mask.sum())
        nonmanif_edges_n = int((cnts > 2).sum())
        nonmanif_pct = 100.0 * nonmanif_edges_n / max(total_edges, 1)

        adj = csr_matrix((np.ones(len(edges), dtype=np.int8), (edges[:, 0], edges[:, 1])), shape=(n_wv, n_wv))
        n_cc, cc_labels = connected_components(adj, directed=False)
        cc_sizes = np.bincount(cc_labels)
        micro_shards = int((cc_sizes <= 15).sum())
        small_cc = int(((cc_sizes > 15) & (cc_sizes < 100)).sum())
        main_cc_frac = float(cc_sizes.max() / max(n_wv, 1))
    else:
        total_edges = 0
        open_edges_n = 0
        nonmanif_edges_n = 0
        nonmanif_pct = 0.0
        ukeys = np.array([], dtype=np.int64)
        open_mask = np.array([], dtype=bool)
        n_cc = 0
        micro_shards = 0
        small_cc = 0
        main_cc_frac = 0.0

    # Open boundary perimeter, max single hole diagonal, and head-zone open boundary
    wy = (Pw[:, 1] - bmin[1]) / H
    open_len_H = 0.0
    head_open_edges = 0
    head_open_len_H = 0.0
    max_hole_diag_H = 0.0
    if open_edges_n > 0:
        open_e = ukeys[open_mask]
        oe0 = open_e // (n_wv + 1)
        oe1 = open_e % (n_wv + 1)
        elen = np.linalg.norm(Pw[oe0] - Pw[oe1], axis=1)
        open_len_H = float(elen.sum() / H)

        head_m = (wy[oe0] >= 0.76) | (wy[oe1] >= 0.76)
        head_open_edges = int(head_m.sum())
        if head_m.any():
            head_open_len_H = float(elen[head_m].sum() / H)

        ov = np.unique(np.concatenate([oe0, oe1]))
        omap = np.full(n_wv, -1, dtype=np.int64)
        omap[ov] = np.arange(len(ov))
        oadj = csr_matrix((np.ones(len(oe0), dtype=np.int8), (omap[oe0], omap[oe1])), shape=(len(ov), len(ov)))
        nl, llab = connected_components(oadj, directed=False)
        for li in range(nl):
            pts = Pw[ov[llab == li]]
            diag = float(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0)) / H)
            if diag > max_hole_diag_H:
                max_hole_diag_H = diag

    # Check 1: file_and_geometry_valid
    c1_status = "PASS"
    c1_reasons: list[str] = []
    if n_tris < 5000:
        c1_status = "FAIL"
        c1_reasons.append(f"Triangle count too low ({n_tris} < 5000)")
    if zero_geo_pct > 0.5:
        c1_status = "FAIL"
        c1_reasons.append(f"Zero-area triangles {zero_geo_pct:.2f}% > 0.5%")
    if open_len_H < 0.2 and signed_volume <= 0.0:
        c1_status = "FAIL"
        c1_reasons.append(f"Inverted/inside-out winding on closed mesh (signed_volume={signed_volume:.4f} <= 0)")

    # Check 2: micro_shard_debris
    c2_status = "PASS"
    c2_reasons: list[str] = []
    if micro_shards > 50:
        c2_status = "FAIL"
        c2_reasons.append(f"Massive fragmented micro-shards: {micro_shards} <=15-vert islands (> 50 limit)")
    elif micro_shards > 5:
        c2_status = "WARN"
        c2_reasons.append(f"Elevated micro-shard islands: {micro_shards} (> 5)")

    # Check 3: head_zone_watertightness
    c3_status = "PASS"
    c3_reasons: list[str] = []
    if head_open_len_H > 0.50:
        if allow_open_shell and micro_shards <= 5:
            c3_status = "WARN"
            c3_reasons.append(f"Head-zone open boundary length={head_open_len_H:.2f}*H > 0.50 (--allow-open-shell downgraded)")
        else:
            c3_status = "FAIL"
            c3_reasons.append(f"Head/collar ripped open: head_open_len_H={head_open_len_H:.2f}*H > 0.50 ({head_open_edges} edges)")
    elif head_open_len_H > 0.12:
        c3_status = "WARN"
        c3_reasons.append(f"Head-zone open seams: head_open_len_H={head_open_len_H:.2f}*H > 0.12")

    # Check 4: body_watertightness_and_holes
    c4_status = "PASS"
    c4_reasons: list[str] = []
    any_ds = any(parsed.double_sided_flags)
    if (open_len_H > 2.0 and max_hole_diag_H > 0.15 and not allow_open_shell) or nonmanif_pct > 2.0:
        c4_status = "FAIL"
        if open_len_H > 2.0 and max_hole_diag_H > 0.15:
            c4_reasons.append(f"Large unclosed body shell: open_len_H={open_len_H:.2f}, max_hole_diag_H={max_hole_diag_H:.3f}")
        if nonmanif_pct > 2.0:
            c4_reasons.append(f"Severe non-manifold edges {nonmanif_pct:.2f}% > 2.0%")
    else:
        if open_len_H > 0.30:
            c4_status = _worst_status(c4_status, "WARN")
            c4_reasons.append(f"Open boundary perimeter open_len_H={open_len_H:.2f} > 0.30")
        if max_hole_diag_H > 0.05:
            c4_status = _worst_status(c4_status, "WARN")
            c4_reasons.append(f"Open hole max_hole_diag_H={max_hole_diag_H:.3f} > 0.05")
        if nonmanif_pct > 0.5:
            c4_status = _worst_status(c4_status, "WARN")
            c4_reasons.append(f"Non-manifold edges {nonmanif_pct:.2f}% > 0.5%")
        if any_ds:
            c4_status = _worst_status(c4_status, "WARN")
            c4_reasons.append("Material sets doubleSided=true (AoE3 renders single-sided)")

    # Check 5: uv_and_texture_completeness
    c5_status = "PASS"
    c5_reasons: list[str] = []
    zero_uv_tris = 0
    zero_uv_pct = 0.0
    if parsed.uvs is not None:
        uv0, uv1, uv2 = parsed.uvs[T[:, 0]], parsed.uvs[T[:, 1]], parsed.uvs[T[:, 2]]
        uv_area = 0.5 * np.abs((uv1[:, 0] - uv0[:, 0]) * (uv2[:, 1] - uv0[:, 1]) - (uv2[:, 0] - uv0[:, 0]) * (uv1[:, 1] - uv0[:, 1]))
        zero_uv_tris = int((uv_area <= 1e-10).sum())
        zero_uv_pct = 100.0 * zero_uv_tris / max(n_tris, 1)

    if parsed.missing_uv_prims > 0:
        c5_status = "FAIL"
        c5_reasons.append(f"{parsed.missing_uv_prims} primitive(s) missing TEXCOORD_0")
    if parsed.non_finite_uv > 0:
        c5_status = "FAIL"
        c5_reasons.append(f"{parsed.non_finite_uv} non-finite UV coords")
    if zero_uv_pct > 1.0:
        c5_status = "FAIL"
        c5_reasons.append(f"Zero-area UV triangles {zero_uv_pct:.2f}% > 1.0% (risks Granny tangent hang)")

    all_tex_dims = [d for wh in parsed.tex_sizes for d in wh]
    if parsed.bad_textures > 0 or not all_tex_dims:
        c5_status = "FAIL"
        c5_reasons.append(f"Missing or unreadable baseColorTexture (bad={parsed.bad_textures}, found={len(parsed.tex_sizes)})")
    else:
        min_tex_dim = min(all_tex_dims)
        max_tex_dim = max(all_tex_dims)
        if min_tex_dim < 512:
            c5_status = "FAIL"
            c5_reasons.append(f"Texture resolution too low: {min_tex_dim}px < 512px")
        if parsed.mesh_count == 1 and parsed.prim_count > 1:
            if max_tex_dim / max(min_tex_dim, 1) >= 2.0:
                c5_status = "FAIL"
                c5_reasons.append(
                    f"Single-mesh partial-edit texture mismatch across {parsed.prim_count} primitives: sizes={parsed.tex_sizes}"
                )
            if len(set(parsed.double_sided_flags)) > 1:
                c5_status = "FAIL"
                c5_reasons.append(
                    f"Single-mesh mixed doubleSided flags across {parsed.prim_count} primitives: {parsed.double_sided_flags}"
                )
        if c5_status != "FAIL":
            if zero_uv_pct > 0.05:
                c5_status = _worst_status(c5_status, "WARN")
                c5_reasons.append(f"Zero-area UV triangles {zero_uv_pct:.2f}% > 0.05%")
            if min_tex_dim < 2048:
                c5_status = _worst_status(c5_status, "WARN")
                c5_reasons.append(f"Texture resolution < 2048px ({parsed.tex_sizes})")

    # Check 6: rigging_pose_and_separability
    yn = (P[:, 1] - bmin[1]) / H
    ub = (yn > 0.45) & (yn < 0.80)
    ub_pts = P[ub] if ub.sum() >= 20 else P
    sx = float(np.percentile(ub_pts[:, 0], 99.5) - np.percentile(ub_pts[:, 0], 0.5))
    sz = float(np.percentile(ub_pts[:, 2], 99.5) - np.percentile(ub_pts[:, 2], 0.5))
    lat_ax, dep_ax = (0, 2) if sx >= sz else (2, 0)

    core = (yn > 0.40) & (yn < 0.95)
    core_pts = P[core] if core.sum() >= 20 else P
    c_lat = float(np.median(core_pts[:, lat_ax]))
    c_dep = float(np.median(core_pts[:, dep_ax]))
    lat = (P[:, lat_ax] - c_lat) / H
    dep_bloat_H = float(size[dep_ax] / H)

    arm_span_H = float((np.percentile(lat[ub], 99.8) - np.percentile(lat[ub], 0.2)) if ub.sum() >= 20 else (np.percentile(lat, 99.8) - np.percentile(lat, 0.2)))
    lp = float(np.percentile(lat[ub] if ub.sum() >= 20 else lat, 99.5))
    ln = float(-np.percentile(lat[ub] if ub.sum() >= 20 else lat, 0.5))
    lr_sym = float(min(lp, ln) / max(lp, ln, 1e-6))
    is_upright = H >= 0.7 * max(float(size[0]), float(size[2]))

    c6_status = "PASS"
    c6_reasons: list[str] = []
    if not is_upright:
        c6_status = "FAIL"
        c6_reasons.append(f"Character not upright along glTF +Y (H={H:.3f}, X={size[0]:.3f}, Z={size[2]:.3f})")
    if arm_span_H < 0.50:
        lvl = "WARN" if allow_tight_pose else "FAIL"
        c6_status = _worst_status(c6_status, lvl)
        c6_reasons.append(f"Arms too tight to torso for clean rigging: arm_span_H={arm_span_H:.2f} < 0.50 (prefer A/T-pose >= 0.65)")
    elif arm_span_H < 0.65:
        c6_status = _worst_status(c6_status, "WARN")
        c6_reasons.append(f"Narrow arm pose: arm_span_H={arm_span_H:.2f} < 0.65 (verify armpit separation visually)")
    if lr_sym < 0.75:
        c6_status = _worst_status(c6_status, "WARN")
        c6_reasons.append(f"Left-right asymmetry lr_sym={lr_sym:.2f} < 0.75 (possible fused weapon/prop)")
    if dep_bloat_H > 0.42:
        c6_status = _worst_status(c6_status, "WARN")
        c6_reasons.append(f"Excess front-back depth dep_bloat_H={dep_bloat_H:.2f} > 0.42 (possible bulky fused cape/pack)")

    # Check 7: anatomy_proportions
    slice_fracs = [float(((yn >= s0) & (yn < s0 + 0.1)).mean()) for s0 in np.linspace(0.0, 0.9, 10)]
    min_slice = min(slice_fracs)
    leg_slice = sum(slice_fracs[:4])

    hd = (yn > 0.80) & (yn < 0.94)
    head_min_sec = 0.0
    sec_counts: list[int] = [0] * 8
    if hd.sum() > 20:
        dep_n = (P[:, dep_ax] - c_dep) / H
        hl = lat[hd] - float(np.mean(lat[hd]))
        hdd = dep_n[hd] - float(np.mean(dep_n[hd]))
        rad = np.hypot(hl, hdd)
        ang = np.arctan2(hdd, hl)
        bins = np.linspace(-np.pi, np.pi, 9)
        hist, _ = np.histogram(ang[rad > 0.015], bins=bins)
        sec_counts = [int(v) for v in hist]
        head_min_sec = float(hist.min() / max(int(hist.sum()), 1))

    c7_status = "PASS"
    c7_reasons: list[str] = []
    if min_slice < 0.002 or leg_slice < 0.08:
        c7_status = "FAIL"
        c7_reasons.append(f"Severe vertical density collapse: min_slice={min_slice:.4f}, leg_slice={leg_slice:.3f}")
    elif leg_slice < 0.18:
        c7_status = _worst_status(c7_status, "WARN")
        c7_reasons.append(f"Sparse lower leg/boot density: leg_slice={leg_slice:.3f} < 0.18")
    if head_min_sec == 0.0:
        c7_status = "FAIL"
        c7_reasons.append(f"Missing azimuthal coverage in head zone (flat-mask/half-head): sectors={sec_counts}")
    elif head_min_sec < 0.025:
        c7_status = _worst_status(c7_status, "WARN")
        c7_reasons.append(f"Weak azimuthal coverage in head zone: head_min_sec={head_min_sec:.3f} < 0.025")

    checks = [
        _make_check(
            "file_and_geometry_valid",
            c1_status,
            c1_reasons,
            {
                "verts": n_verts,
                "welded_verts": n_wv,
                "tris": n_tris,
                "zero_geo_tris": zero_geo_tris,
                "zero_geo_pct": round(zero_geo_pct, 3),
                "signed_volume": round(signed_volume, 5),
            },
        ),
        _make_check(
            "micro_shard_debris",
            c2_status,
            c2_reasons,
            {"n_cc": int(n_cc), "micro_shards": micro_shards, "small_cc": small_cc, "main_cc_frac": round(main_cc_frac, 4)},
        ),
        _make_check(
            "head_zone_watertightness",
            c3_status,
            c3_reasons,
            {"head_open_edges": head_open_edges, "head_open_len_H": round(head_open_len_H, 4)},
        ),
        _make_check(
            "body_watertightness_and_holes",
            c4_status,
            c4_reasons,
            {
                "open_edges": open_edges_n,
                "open_len_H": round(open_len_H, 4),
                "max_hole_diag_H": round(max_hole_diag_H, 4),
                "non_manifold_edges": nonmanif_edges_n,
                "non_manifold_edge_pct": round(nonmanif_pct, 4),
                "any_double_sided": any_ds,
            },
        ),
        _make_check(
            "uv_and_texture_completeness",
            c5_status,
            c5_reasons,
            {
                "missing_uv_prims": parsed.missing_uv_prims,
                "non_finite_uv": parsed.non_finite_uv,
                "zero_uv_tris": zero_uv_tris,
                "zero_uv_pct": round(zero_uv_pct, 4),
                "mesh_count": parsed.mesh_count,
                "prim_count": parsed.prim_count,
                "tex_sizes": parsed.tex_sizes,
                "bad_textures": parsed.bad_textures,
                "double_sided_flags": parsed.double_sided_flags,
            },
        ),
        _make_check(
            "rigging_pose_and_separability",
            c6_status,
            c6_reasons,
            {
                "upright": is_upright,
                "lat_axis": "X" if lat_ax == 0 else "Z",
                "arm_span_H": round(arm_span_H, 4),
                "lr_symmetry": round(lr_sym, 4),
                "depth_bloat_H": round(dep_bloat_H, 4),
            },
        ),
        _make_check(
            "anatomy_proportions",
            c7_status,
            c7_reasons,
            {
                "min_slice": round(min_slice, 4),
                "leg_slice": round(leg_slice, 4),
                "head_min_sec": round(head_min_sec, 4),
                "head_sectors": sec_counts,
            },
        ),
    ]

    metrics = {
        "verts": n_verts,
        "welded_verts": n_wv,
        "tris": n_tris,
        "meshes": parsed.mesh_count,
        "prims": parsed.prim_count,
        "height_raw": round(H, 5),
        "micro_shards": micro_shards,
        "open_len_H": round(open_len_H, 3),
        "head_open_len_H": round(head_open_len_H, 3),
        "max_hole_diag_H": round(max_hole_diag_H, 3),
        "non_manifold_pct": round(nonmanif_pct, 3),
        "arm_span_H": round(arm_span_H, 3),
        "depth_bloat_H": round(dep_bloat_H, 3),
        "lr_symmetry": round(lr_sym, 3),
        "min_slice": round(min_slice, 4),
        "leg_slice": round(leg_slice, 3),
        "head_min_sec": round(head_min_sec, 4),
        "zero_uv_pct": round(zero_uv_pct, 4),
        "tex_sizes": parsed.tex_sizes,
        "any_double_sided": any_ds,
    }
    return metrics, checks


def analyze_backface_images(view_specs: list[dict[str, str]], *, allow_open_shell: bool = False) -> tuple[dict[str, Any], dict[str, float]]:
    """Measure neon-magenta (#FF00FF) exposed-backface pixel percentage per view."""
    per_view: dict[str, float] = {}
    reasons: list[str] = []
    status = "PASS"

    for item in view_specs:
        slug = item["slug"]
        img_path = Path(item["path"])
        with Image.open(img_path) as im:
            arr = np.asarray(im.convert("RGB"))
        mag_mask = (arr[:, :, 0] > 210) & (arr[:, :, 1] < 55) & (arr[:, :, 2] > 210)
        pct = round(float(100.0 * mag_mask.mean()), 4)
        per_view[slug] = pct

        fail_thr = 0.30 if slug in CLOSEUP_FAIL_SLUGS else 1.50
        if pct > fail_thr:
            lvl = "WARN" if allow_open_shell else "FAIL"
            status = _worst_status(status, lvl)
            reasons.append(f"{slug}: exposed magenta backface {pct:.2f}% > {fail_thr:.2f}%")
        elif pct > 0.10:
            status = _worst_status(status, "WARN")
            reasons.append(f"{slug}: exposed magenta backface {pct:.2f}% > 0.10%")

    check = _make_check(
        "visual_backface_exposure",
        status,
        reasons,
        {"magenta_pct_by_view": per_view, "max_magenta_pct": max(per_view.values(), default=0.0)},
    )
    return check, per_view


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for name in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf", "simsun.ttc", "consola.ttf", "arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            continue
    return ImageFont.load_default()


def build_intake_contact_sheet(
    view_specs: list[dict[str, str]],
    magenta_by_view: dict[str, float],
    *,
    glb_name: str,
    verdict: str,
    metrics: dict[str, Any],
    out_jpg: Path,
) -> None:
    """Compose a labeled 4x2 (2048x1100) contact sheet for fast human/agent audit."""
    tile = 512
    cols, rows = 4, 2
    header_h = 76
    canvas = Image.new("RGB", (cols * tile, header_h + rows * tile), (24, 26, 30))
    draw = ImageDraw.Draw(canvas)

    badge_colors = {
        "PASS": (34, 139, 72),
        "WARN_REVIEW": (200, 128, 24),
        "FAIL_REGENERATE": (196, 40, 48),
    }
    badge_col = badge_colors.get(verdict, (90, 90, 90))
    draw.rectangle([16, 12, 260, 64], fill=badge_col)
    font_lg = _load_font(22)
    font_sm = _load_font(15)
    draw.text((28, 25), verdict, fill=(255, 255, 255), font=font_lg)

    summary_line1 = (
        f"Source: {glb_name}   |   Tris: {metrics.get('tris', 0):,}   "
        f"Shards: {metrics.get('micro_shards', 0)}   OpenLenH: {metrics.get('open_len_H', 0):.2f}   "
        f"HeadOpenH: {metrics.get('head_open_len_H', 0):.2f}   ArmSpanH: {metrics.get('arm_span_H', 0):.2f}"
    )
    max_mag = max(magenta_by_view.values(), default=0.0)
    summary_line2 = (
        f"LEGEND: NEON MAGENTA (#FF00FF) = EXPOSED BACKFACE / MISSING WALL  |  "
        f"MaxMagenta: {max_mag:.2f}%  |  Symmetry: {metrics.get('lr_symmetry', 0):.2f}  |  doubleSided: {metrics.get('any_double_sided', False)}"
    )
    draw.text((278, 13), summary_line1, fill=(236, 240, 245), font=font_sm)
    draw.text((278, 42), summary_line2, fill=(255, 130, 255), font=font_sm)

    for idx, item in enumerate(view_specs[: cols * rows]):
        r, c = divmod(idx, cols)
        x0 = c * tile
        y0 = header_h + r * tile
        with Image.open(item["path"]) as im:
            cell = im.convert("RGB").resize((tile, tile), Image.Resampling.BILINEAR)
        canvas.paste(cell, (x0, y0))
        draw.rectangle([x0, y0, x0 + tile - 1, y0 + 26], fill=(16, 18, 22))
        mag = magenta_by_view.get(item["slug"], 0.0)
        label = f"{idx + 1}. {item['title']}   [MAG {mag:.2f}%]"
        txt_col = (255, 110, 255) if mag > 0.10 else (230, 234, 240)
        draw.text((x0 + 8, y0 + 5), label, fill=txt_col, font=font_sm)
        draw.rectangle([x0, y0, x0 + tile - 1, y0 + tile - 1], outline=(58, 62, 70), width=1)

    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_jpg, format="JPEG", quality=93)


def build_regenerate_hints(checks: list[dict[str, Any]]) -> list[str]:
    """Generate actionable Chinese Tripo re-generation tips based on failed/warned checks."""
    hints: list[str] = []
    by_name = {c["name"]: c for c in checks if c["status"] != "PASS"}
    if "micro_shard_debris" in by_name or "head_zone_watertightness" in by_name or "uv_and_texture_completeness" in by_name:
        hints.append(
            "避免在 Tripo 网页端做“只换帽子/局部擦除”产生撕裂碎面和混合分辨率贴图；直接用完整文字+参考图重新生成整个人物，确保 360° 闭环无破口。"
        )
    if "body_watertightness_and_holes" in by_name or "visual_backface_exposure" in by_name:
        hints.append(
            "提示词强调『watertight closed solid manifold mesh, solid sleeves and skirt thickness, no paper-thin floating flaps』，消除单面漏洞与内壁反转。"
        )
    if "rigging_pose_and_separability" in by_name:
        hints.append(
            "使用对称『standard A-pose or T-pose, arms held cleanly away from torso, empty hands, no weapon, no fused long cloak/cape attached to arms』。"
        )
    if "anatomy_proportions" in by_name:
        hints.append(
            "提示词确保『full 360 degree sculpted head and hair under wide-brim hat, visible forehead above eyes, two clearly separated legs and boots below tunic』。"
        )
    if not hints:
        hints.append("几何/结构检查无阻断项，请逐条核对 intake_sheet.jpg 六项人工缺陷清单，确认无造型/帽额/手部缺陷后再进入绑骨。")
    return hints


def run_gate(
    glb_path: Path,
    *,
    out_dir: Path,
    no_render: bool = False,
    allow_open_shell: bool = False,
    allow_tight_pose: bool = False,
    blender_exe: str | None = None,
) -> dict[str, Any]:
    """Run full pre-rigging intake gate and write intake_report.json (+ intake_sheet.jpg)."""
    glb_path = glb_path.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    sha256 = hashlib.sha256(glb_path.read_bytes()).hexdigest().upper() if glb_path.is_file() else ""
    metrics: dict[str, Any] = {}
    checks: list[dict[str, Any]] = []
    view_specs: list[dict[str, str]] = []
    sheet_path: Path | None = None

    try:
        parsed = parse_glb(glb_path)
    except GlbParseError as exc:
        checks = [_make_check("file_and_geometry_valid", "FAIL", [str(exc)], {"path": str(glb_path)})]
        report = {
            "verdict": "FAIL_REGENERATE",
            "exit_code": 1,
            "source_glb": str(glb_path),
            "source_sha256": sha256,
            "metrics": metrics,
            "checks": checks,
            "intake_sheet": None,
            "tripo_regenerate_hints": ["源文件不是完整可读的 GLB 2.0 模型，请从 Tripo 重新导出标准 GLB。"],
            "required_manual_checklist": CHECKLIST_ZH,
        }
        (out_dir / "intake_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return report

    metrics, checks = evaluate_geometry_and_structure(
        parsed,
        allow_open_shell=allow_open_shell,
        allow_tight_pose=allow_tight_pose,
    )

    if not no_render:
        blender_path = find_blender(blender_exe)
        if blender_path is None:
            checks.append(
                _make_check(
                    "visual_backface_exposure",
                    "FAIL",
                    ["Blender executable not found (pass --blender or set BLENDER_EXE)"],
                    {},
                )
            )
        else:
            meta_json = out_dir / "render_meta.json"
            cmd = [
                str(blender_path),
                "--background",
                "--python-exit-code",
                "1",
                "--python",
                str(RENDER_HELPER),
                "--",
                str(glb_path),
                str(out_dir),
                str(meta_json),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
            if proc.returncode != 0 or not meta_json.is_file():
                checks.append(
                    _make_check(
                        "visual_backface_exposure",
                        "FAIL",
                        [f"Blender intake render failed (exit={proc.returncode}): {(proc.stderr or proc.stdout)[-400:]}"],
                        {},
                    )
                )
            else:
                meta = json.loads(meta_json.read_text(encoding="utf-8"))
                view_specs = meta["views"]
                bf_check, mag_map = analyze_backface_images(view_specs, allow_open_shell=allow_open_shell)
                checks.append(bf_check)
                metrics["max_magenta_pct"] = bf_check["detail"]["max_magenta_pct"]

    statuses = [c["status"] for c in checks]
    if "FAIL" in statuses:
        verdict, exit_code = "FAIL_REGENERATE", 1
    elif "WARN" in statuses:
        verdict, exit_code = "WARN_REVIEW", 2
    else:
        verdict, exit_code = "PASS", 0

    if view_specs:
        sheet_path = out_dir / "intake_sheet.jpg"
        mag_map = next(c["detail"]["magenta_pct_by_view"] for c in checks if c["name"] == "visual_backface_exposure")
        build_intake_contact_sheet(
            view_specs,
            mag_map,
            glb_name=glb_path.name,
            verdict=verdict,
            metrics=metrics,
            out_jpg=sheet_path,
        )

    report = {
        "verdict": verdict,
        "exit_code": exit_code,
        "source_glb": str(glb_path),
        "source_sha256": sha256,
        "flags": {
            "no_render": no_render,
            "allow_open_shell": allow_open_shell,
            "allow_tight_pose": allow_tight_pose,
        },
        "metrics": metrics,
        "checks": checks,
        "intake_sheet": str(sheet_path) if sheet_path else None,
        "tripo_regenerate_hints": build_regenerate_hints(checks),
        "required_manual_checklist": CHECKLIST_ZH,
    }
    (out_dir / "intake_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def _print_zh_summary(report: dict[str, Any]) -> None:
    verdict = report["verdict"]
    m = report.get("metrics", {})
    print(f"=== Tripo 人物准入门禁结果: {verdict} (exit={report['exit_code']}) ===")
    print(f"源文件: {report['source_glb']}")
    if m:
        print(
            f"规模: verts={m.get('verts', 0):,} (welded={m.get('welded_verts', 0):,}), tris={m.get('tris', 0):,} | "
            f"碎片={m.get('micro_shards', 0)} | 开放边/H={m.get('open_len_H', 0)} (头部={m.get('head_open_len_H', 0)}) | "
            f"臂展/H={m.get('arm_span_H', 0)} | 对称={m.get('lr_symmetry', 0)}"
        )
    for chk in report.get("checks", []):
        tag = f"[{chk['status']:<4}]"
        msg = "; ".join(chk["reasons"]) if chk["reasons"] else "OK"
        print(f"  {tag} {chk['name']}: {msg}")
    if report.get("intake_sheet"):
        print(f"审图拼版: {report['intake_sheet']}")
    print("建议动作:")
    for hint in report.get("tripo_regenerate_hints", []):
        print(f"  - {hint}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Mandatory Tripo/AI character GLB pre-rigging intake gate")
    ap.add_argument("glb", type=Path, help="Path to source .glb character model")
    ap.add_argument("--out-dir", type=Path, default=None, help="Output directory for report and intake_sheet.jpg")
    ap.add_argument("--no-render", action="store_true", help="Skip Blender 8-panel render and magenta backface check")
    ap.add_argument("--allow-open-shell", action="store_true", help="Downgrade non-fragmented open shells from FAIL to WARN")
    ap.add_argument("--allow-tight-pose", action="store_true", help="Downgrade narrow arm span (< 0.50*H) from FAIL to WARN")
    ap.add_argument("--blender", default=None, help="Explicit path to blender.exe")
    ap.add_argument("--json", action="store_true", help="Print full JSON report to stdout")
    args = ap.parse_args(argv)

    out_dir = args.out_dir
    if out_dir is None:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        out_dir = REPO_ROOT / "artifacts" / "intake_gate" / f"{args.glb.stem}_{stamp}"

    report = run_gate(
        args.glb,
        out_dir=out_dir,
        no_render=args.no_render,
        allow_open_shell=args.allow_open_shell,
        allow_tight_pose=args.allow_tight_pose,
        blender_exe=args.blender,
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_zh_summary(report)
    return int(report["exit_code"])


if __name__ == "__main__":
    sys.exit(main())
