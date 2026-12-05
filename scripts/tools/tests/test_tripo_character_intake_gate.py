"""Unit tests for scripts/tools/tripo_character_intake_gate.py using synthetic GLB 2.0 & PNG fixtures."""
from __future__ import annotations

import io
import json
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image

TOOLS_DIR = Path(__file__).resolve().parents[1]
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import tripo_character_intake_gate as gate  # noqa: E402


def _make_capsule(
    p0: tuple[float, float, float],
    p1: tuple[float, float, float],
    rx: float,
    rz: float,
    nu: int = 24,
    nv: int = 20,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Create a watertight, outward-wound UV-mapped closed spheroid/capsule along p0->p1."""
    a = np.array(p0, dtype=np.float64)
    b = np.array(p1, dtype=np.float64)
    axis = b - a
    alen = float(np.linalg.norm(axis))
    d = axis / max(alen, 1e-8)
    up_ref = np.array([0.0, 0.0, 1.0]) if abs(d[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    u_vec = np.cross(up_ref, d)
    u_vec /= np.linalg.norm(u_vec)
    v_vec = np.cross(d, u_vec)
    mid = 0.5 * (a + b)
    ry = 0.5 * alen

    thetas = np.linspace(0.0, np.pi, nv + 1)
    phis = np.linspace(0.0, 2.0 * np.pi, nu + 1)
    verts = np.zeros((nv + 1, nu + 1, 3), dtype=np.float64)
    uvs = np.zeros((nv + 1, nu + 1, 2), dtype=np.float64)
    for iv, th in enumerate(thetas):
        s_th = np.sin(th)
        c_th = np.cos(th)
        for iu, ph in enumerate(phis):
            # Snap exact pole and periodic seam coordinates so GLB welding merges seamlessly.
            c_ph = 1.0 if (iu == 0 or iu == nu) else np.cos(ph)
            s_ph = 0.0 if (iu == 0 or iu == nu) else np.sin(ph)
            if iv == 0:
                pt = mid + d * ry
            elif iv == nv:
                pt = mid - d * ry
            else:
                pt = mid + d * (ry * c_th) + u_vec * (rx * s_th * c_ph) + v_vec * (rz * s_th * s_ph)
            verts[iv, iu] = pt
            uvs[iv, iu] = [0.05 + 0.90 * (iu / nu), 0.05 + 0.90 * (iv / nv)]

    tris: list[list[int]] = []
    stride = nu + 1
    for iv in range(nv):
        for iu in range(nu):
            v00 = iv * stride + iu
            v01 = iv * stride + (iu + 1)
            v10 = (iv + 1) * stride + iu
            v11 = (iv + 1) * stride + (iu + 1)
            if iv > 0:
                tris.append([v00, v10, v01])
            if iv < nv - 1:
                tris.append([v01, v10, v11])

    pts = verts.reshape(-1, 3)
    uv_flat = uvs.reshape(-1, 2)
    t_arr = np.array(tris, dtype=np.uint32)
    # Ensure outward winding relative to component midpoint.
    c0, c1, c2 = pts[t_arr[:, 0]] - mid, pts[t_arr[:, 1]], pts[t_arr[:, 2]]
    svol = float(np.sum(np.einsum("ij,ij->i", c0, np.cross(c1 - pts[t_arr[:, 0]], c2 - pts[t_arr[:, 0]]))))
    if svol < 0.0:
        t_arr = t_arr[:, [0, 2, 1]]
    return pts, t_arr, uv_flat


def build_synthetic_humanoid_parts(*, arm_x: float = 0.42) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Assemble clean A-pose humanoid parts (~6,600 tris, height ~1.0 in Y-up glTF)."""
    parts = [
        _make_capsule((0.0, 0.42, 0.0), (0.0, 0.78, 0.0), rx=0.14, rz=0.10, nu=32, nv=24),  # torso
        _make_capsule((0.0, 0.79, 0.0), (0.0, 0.99, 0.0), rx=0.09, rz=0.10, nu=32, nv=24),  # head
        _make_capsule((-0.09, 0.00, 0.0), (-0.09, 0.44, 0.0), rx=0.055, rz=0.06, nu=24, nv=20),  # leg L
        _make_capsule((0.09, 0.00, 0.0), (0.09, 0.44, 0.0), rx=0.055, rz=0.06, nu=24, nv=20),   # leg R
        _make_capsule((-0.14, 0.73, 0.0), (-arm_x, 0.47, 0.0), rx=0.042, rz=0.042, nu=24, nv=20),  # arm L
        _make_capsule((0.14, 0.73, 0.0), (arm_x, 0.47, 0.0), rx=0.042, rz=0.042, nu=24, nv=20),    # arm R
    ]
    ps, ts, uvs = [], [], []
    off = 0
    for p, t, u in parts:
        ps.append(p)
        ts.append(t + off)
        uvs.append(u)
        off += len(p)
    return np.vstack(ps), np.vstack(ts), np.vstack(uvs)


def _png_bytes(width: int, height: int, color: tuple[int, int, int] = (160, 165, 172)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def write_glb(
    out_path: Path,
    prim_specs: list[dict],
    images_spec: list[tuple[int, int]],
    materials_spec: list[dict],
) -> None:
    """Write a compliant GLB 2.0 binary file for test cases."""
    bin_parts: list[bytes] = []
    buffer_views: list[dict] = []
    accessors: list[dict] = []

    def add_bv(raw: bytes, target: int | None = None) -> int:
        offset = sum(len(x) for x in bin_parts)
        pad = (-len(raw)) % 4
        bin_parts.append(raw + (b"\x00" * pad))
        bv = {"buffer": 0, "byteOffset": offset, "byteLength": len(raw)}
        if target is not None:
            bv["target"] = target
        buffer_views.append(bv)
        return len(buffer_views) - 1

    def add_acc(arr: np.ndarray, comp_type: int, acc_type: str, target: int, with_minmax: bool = False) -> int:
        bv_idx = add_bv(arr.tobytes(), target=target)
        acc: dict = {"bufferView": bv_idx, "componentType": comp_type, "count": int(len(arr)), "type": acc_type}
        if with_minmax:
            acc["min"] = [float(v) for v in arr.min(axis=0)]
            acc["max"] = [float(v) for v in arr.max(axis=0)]
        accessors.append(acc)
        return len(accessors) - 1

    gltf_prims = []
    for spec in prim_specs:
        pos = np.ascontiguousarray(spec["pos"], dtype=np.float32)
        tris = np.ascontiguousarray(spec["tris"], dtype=np.uint32).reshape(-1)
        pos_acc = add_acc(pos, 5126, "VEC3", 34962, with_minmax=True)
        idx_acc = add_acc(tris, 5125, "SCALAR", 34963)
        attrs = {"POSITION": pos_acc}
        if spec.get("uv") is not None:
            uv = np.ascontiguousarray(spec["uv"], dtype=np.float32)
            attrs["TEXCOORD_0"] = add_acc(uv, 5126, "VEC2", 34962)
        gltf_prims.append({"attributes": attrs, "indices": idx_acc, "material": spec.get("material", 0)})

    images = []
    textures = []
    for idx, (w, h) in enumerate(images_spec):
        bv_idx = add_bv(_png_bytes(w, h))
        images.append({"bufferView": bv_idx, "mimeType": "image/png"})
        textures.append({"source": idx})

    bin_bytes = b"".join(bin_parts)
    gltf = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": gltf_prims}],
        "materials": materials_spec,
        "textures": textures,
        "images": images,
        "buffers": [{"byteLength": len(bin_bytes)}],
        "bufferViews": buffer_views,
        "accessors": accessors,
    }
    json_raw = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    json_pad = (-len(json_raw)) % 4
    json_chunk = json_raw + (b" " * json_pad)

    total_len = 12 + 8 + len(json_chunk) + 8 + len(bin_bytes)
    header = struct.pack("<III", 0x46546C67, 2, total_len)
    j_hdr = struct.pack("<II", len(json_chunk), 0x4E4F534A)
    b_hdr = struct.pack("<II", len(bin_bytes), 0x004E4942)
    out_path.write_bytes(header + j_hdr + json_chunk + b_hdr + bin_bytes)


def _check_map(report: dict) -> dict[str, dict]:
    return {c["name"]: c for c in report["checks"]}


def test_clean_watertight_apose_passes(tmp_path: Path) -> None:
    p, t, u = build_synthetic_humanoid_parts()
    glb = tmp_path / "clean.glb"
    write_glb(
        glb,
        [{"pos": p, "tris": t, "uv": u, "material": 0}],
        [(4096, 4096)],
        [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}, "doubleSided": False}],
    )
    rep = gate.run_gate(glb, out_dir=tmp_path / "out", no_render=True)
    assert rep["verdict"] == "PASS", rep
    assert rep["exit_code"] == 0


def test_micro_shard_debris_fails(tmp_path: Path) -> None:
    p, t, u = build_synthetic_humanoid_parts()
    shard_p = []
    shard_t = []
    shard_u = []
    base = len(p)
    for k in range(60):
        ox = -0.3 + 0.01 * k
        tri_pts = np.array([[ox, 0.90, 0.12], [ox + 0.002, 0.90, 0.12], [ox, 0.903, 0.12]])
        shard_p.append(tri_pts)
        shard_u.append(np.array([[0.1, 0.1], [0.2, 0.1], [0.1, 0.2]]))
        shard_t.append(np.array([[base + 3 * k, base + 3 * k + 1, base + 3 * k + 2]]))
    p2 = np.vstack([p, *shard_p])
    t2 = np.vstack([t, *shard_t])
    u2 = np.vstack([u, *shard_u])

    glb = tmp_path / "shards.glb"
    write_glb(
        glb,
        [{"pos": p2, "tris": t2, "uv": u2, "material": 0}],
        [(4096, 4096)],
        [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}, "doubleSided": False}],
    )
    rep = gate.run_gate(glb, out_dir=tmp_path / "out", no_render=True)
    cm = _check_map(rep)
    assert rep["verdict"] == "FAIL_REGENERATE"
    assert rep["exit_code"] == 1
    assert cm["micro_shard_debris"]["status"] == "FAIL"


def test_head_zone_ripped_open_fails(tmp_path: Path) -> None:
    p, t, u = build_synthetic_humanoid_parts()
    # Delete rear head hemisphere faces (y > 0.80 and z < -0.01) to mimic thin-mask / missing back-head GLB.
    tri_centers = p[t].mean(axis=1)
    keep = ~((tri_centers[:, 1] > 0.80) & (tri_centers[:, 2] < -0.01))
    glb = tmp_path / "open_head.glb"
    write_glb(
        glb,
        [{"pos": p, "tris": t[keep], "uv": u, "material": 0}],
        [(4096, 4096)],
        [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}, "doubleSided": False}],
    )
    rep = gate.run_gate(glb, out_dir=tmp_path / "out", no_render=True)
    cm = _check_map(rep)
    assert rep["verdict"] == "FAIL_REGENERATE"
    assert cm["head_zone_watertightness"]["status"] == "FAIL"


def test_zero_uv_area_fails(tmp_path: Path) -> None:
    p, t, u = build_synthetic_humanoid_parts()
    u_zero = np.full_like(u, 0.5)
    glb = tmp_path / "zero_uv.glb"
    write_glb(
        glb,
        [{"pos": p, "tris": t, "uv": u_zero, "material": 0}],
        [(4096, 4096)],
        [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}, "doubleSided": False}],
    )
    rep = gate.run_gate(glb, out_dir=tmp_path / "out", no_render=True)
    cm = _check_map(rep)
    assert rep["verdict"] == "FAIL_REGENERATE"
    assert cm["uv_and_texture_completeness"]["status"] == "FAIL"


def test_single_mesh_partial_edit_mismatch_fails(tmp_path: Path) -> None:
    p_torso, t_torso, u_torso = _make_capsule((0.0, 0.00, 0.0), (0.0, 0.80, 0.0), rx=0.14, rz=0.10, nu=32, nv=24)
    p_head, t_head, u_head = _make_capsule((0.0, 0.81, 0.0), (0.0, 1.00, 0.0), rx=0.09, rz=0.10, nu=32, nv=24)
    p_armL, t_armL, u_armL = _make_capsule((-0.14, 0.72, 0.0), (-0.42, 0.45, 0.0), rx=0.04, rz=0.04, nu=24, nv=20)
    p_armR, t_armR, u_armR = _make_capsule((0.14, 0.72, 0.0), (0.42, 0.45, 0.0), rx=0.04, rz=0.04, nu=24, nv=20)
    # Two extra dummy closed limbs appended into prim 0 to cross 5000 tris cleanly.
    p_legL, t_legL, u_legL = _make_capsule((-0.09, 0.00, 0.0), (-0.09, 0.44, 0.0), rx=0.055, rz=0.06, nu=24, nv=20)
    p_legR, t_legR, u_legR = _make_capsule((0.09, 0.00, 0.0), (0.09, 0.44, 0.0), rx=0.055, rz=0.06, nu=24, nv=20)

    body_pts = np.vstack([p_torso, p_armL, p_armR, p_legL, p_legR])
    offs = [0, len(p_torso), len(p_torso) + len(p_armL), len(p_torso) + len(p_armL) + len(p_armR), len(p_torso) + len(p_armL) + len(p_armR) + len(p_legL)]
    body_tris = np.vstack([t_torso + offs[0], t_armL + offs[1], t_armR + offs[2], t_legL + offs[3], t_legR + offs[4]])
    body_uvs = np.vstack([u_torso, u_armL, u_armR, u_legL, u_legR])

    glb = tmp_path / "frankenstein.glb"
    write_glb(
        glb,
        [
            {"pos": body_pts, "tris": body_tris, "uv": body_uvs, "material": 0},
            {"pos": p_head, "tris": t_head, "uv": u_head, "material": 1},
        ],
        [(4096, 4096), (1024, 1024)],
        [
            {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}, "doubleSided": False},
            {"pbrMetallicRoughness": {"baseColorTexture": {"index": 1}}, "doubleSided": True},
        ],
    )
    rep = gate.run_gate(glb, out_dir=tmp_path / "out", no_render=True)
    cm = _check_map(rep)
    assert rep["verdict"] == "FAIL_REGENERATE"
    assert cm["uv_and_texture_completeness"]["status"] == "FAIL"


def test_tight_pose_flag_behavior(tmp_path: Path) -> None:
    p, t, u = build_synthetic_humanoid_parts(arm_x=0.19)  # arm_span_H ~= 0.44 < 0.50
    glb = tmp_path / "tight_pose.glb"
    write_glb(
        glb,
        [{"pos": p, "tris": t, "uv": u, "material": 0}],
        [(4096, 4096)],
        [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}, "doubleSided": False}],
    )
    rep_fail = gate.run_gate(glb, out_dir=tmp_path / "out_default", no_render=True, allow_tight_pose=False)
    assert rep_fail["verdict"] == "FAIL_REGENERATE"
    assert rep_fail["exit_code"] == 1
    assert _check_map(rep_fail)["rigging_pose_and_separability"]["status"] == "FAIL"

    rep_warn = gate.run_gate(glb, out_dir=tmp_path / "out_allow", no_render=True, allow_tight_pose=True)
    assert rep_warn["verdict"] == "WARN_REVIEW"
    assert rep_warn["exit_code"] == 2
    assert _check_map(rep_warn)["rigging_pose_and_separability"]["status"] == "WARN"


def test_backface_magenta_pixel_counter(tmp_path: Path) -> None:
    def save_img(slug: str, frac: float) -> dict[str, str]:
        arr = np.full((100, 100, 3), 120, dtype=np.uint8)
        n_mag = int(round(10000 * frac))
        if n_mag > 0:
            rows = n_mag // 100
            rem = n_mag % 100
            if rows > 0:
                arr[:rows, :, :] = [255, 0, 255]
            if rem > 0:
                arr[rows, :rem, :] = [255, 0, 255]
        p = tmp_path / f"{slug}.png"
        Image.fromarray(arr, mode="RGB").save(p)
        return {"slug": slug, "title": slug, "path": str(p)}

    clean_views = [save_img("01_full_front", 0.0), save_img("05_head_front_close", 0.0)]
    chk_clean, _ = gate.analyze_backface_images(clean_views)
    assert chk_clean["status"] == "PASS"

    warn_views = [save_img("01_full_front", 0.002), save_img("05_head_front_close", 0.0)]  # 0.2% full -> WARN
    chk_warn, _ = gate.analyze_backface_images(warn_views)
    assert chk_warn["status"] == "WARN"

    fail_views = [save_img("01_full_front", 0.0), save_img("05_head_front_close", 0.01)]  # 1.0% close-up -> FAIL
    chk_fail, _ = gate.analyze_backface_images(fail_views)
    assert chk_fail["status"] == "FAIL"

    chk_downgrade, _ = gate.analyze_backface_images(fail_views, allow_open_shell=True)
    assert chk_downgrade["status"] == "WARN"
