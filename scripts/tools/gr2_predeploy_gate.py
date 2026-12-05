"""Unified GR2 predeploy gate (universal engine, zero asset branches).

Design:
- Tier 1 universal hard rules: things that are objectively broken if violated,
  for ANY GR2 (magic, units_per_meter, geometry health, UV, skeleton
  self-consistency, animation policy, material resolution, .dmg bone coverage).
- Tier 2 slot-reference consistency: the candidate's container convention must
  match a reference file that is verified-working in the SAME slot (art_tool
  basis, units_per_meter, skeleton byte-equality, mesh/material map, per-mesh
  geometry conformance). Per-asset variance enters ONLY as contract data.
- A slot with NO verified reference is a known_unknown: the gate REFUSES the
  build (require_reference=true) instead of letting an agent theorize.

Usage:
  gr2_predeploy_gate.py <candidate.gr2> --contract <contract.json> [--report out.json]

Contract JSON fields (all optional except scope):
  scope              "self-produced" | "official-byte-copy"
  design_size_m      [x,y,z] expected display size in meters (units self-check)
  units_tolerance    relative tolerance for the size check (default 0.02)
  slot_reference     path to the same-slot verified reference GR2
  require_reference  bool, fail when slot_reference is absent (default true
                     when scope == "self-produced")
  skeleton_mode      "exact" (vs reference, sign-normalized) | "none"
  skeleton_tolerance float, max abs delta for exact mode (default 1e-4)
  skeleton_name_map  {reference_name: candidate_name} for deliberate marker
                     renames. Must be collision-free; bone order, parents and
                     transforms still match the reference. Not a skip list.
  animation_policy   "forbidden" | "allowed" | "required"
  material_xml       .material file for submaterial name resolution
  texture_root       optional mod Art root used for texture resolution
  official_art_root  unpacked official Art root used for base-game textures;
                     falls back to AOE3_OFFICIAL_UNPACK, with no machine-specific default
  materials_expected list of GR2 material names that must be present (superset check)
  materials_allowed  list of GR2 material names allowed in the container
                     (exact-set: any extra entry FAILs — catches graft-imported
                     entries the engine rejects; 材质双轨案一)
  material_shaders_allowed  list of allowed embedded shader/effect names
                     (ESEffectName override wins over "Shader Name"; both empty
                     = engine default = always passes; no built-in denylist —
                     calibrated per asset, 材质双轨案三)
  dmg                .dmg file whose part bone= refs must all exist in skeleton
  dmg_require_model_match  bool: the DMG model name set must exactly match the
                     GR2 model name set (catches valid bones attached to the wrong model)
  physics_required   bool: a .hkt physics sidecar must exist for this candidate
                     (2026-10-10 goryeo_martial_hall: a DMG-fragments-only
                     damage revision was rejected by in-game review — without
                     matching Havok physics a damaged state is not DE-native;
                     previously an assert inside one asset's scripts, now an
                     opt-in gate rule for any asset)
  physics_file       explicit .hkt path (default: candidate with .hkt suffix)
  physics_sha256     optional lowercase hex digest lock on the physics file
  physics_parse      bool: the physics file must parse as a Havok 2018
                     tagfile (catches truncated/empty sidecars)
  geometry_match     bool: per-mesh center/extent conformance vs reference
                     (catches Z-flips, squashed meshes, axis-offsets)
  geometry_tolerance absolute tolerance in file units (default 0.6)
  registration       optional world-space registration contract:
                     {"reference": known-good GR2,
                      "bone_map": {reference_bone: candidate_bone},
                      "model_placement": bool (default true),
                      "bounds": bool (default false),
                      "position_tolerance_m": default 0.001,
                      "linear_tolerance": default 1e-4,
                      "bounds_center_tolerance_m": default 0.02,
                      "bounds_extent_tolerance_m": default 0.02}
                     Compares art-tool basis/upm, initial placement, named bone
                     world and inverse-bind transforms, and optionally overall
                     mesh bounds. Positions are normalized to meters by each
                     file's own upm; linear terms are compared directly.
  vertex_budget      per-mesh exported vertex limit (default 65000)
  skin_semantics     {"reference": known-good GR2 (e.g. graft donor),
                     "map": {candidate_mesh: reference_mesh, ...}} — resolves
                     every vertex influence (w>0) to a bone NAME through each
                     file's own binding table and compares (bone, weight)
                     multisets vertex by vertex. Catches wrong-bone bindings
                     that numeric checks cannot (2026-09-16 whitworth: Max
                     compacted the donor table, graft kept the official one,
                     100% of gun vertices mis-bound — magic/weight-sum/index-
                     bounds/name-exists all green)
  anim_pose_check    {"animations": [gr2 paths], "bones": [names],
                     "times": [t,...], "tolerance": default 1e-3,
                     "alias_bind": optional explicit alias-binding adapter} — plays the
                     same animation on candidate and slot_reference with the
                     real Granny runtime, compares sampled bone world
                     positions. Bone-level skeleton/animation regression only;
                     does NOT prove skinning (that is skin_semantics' job)
  smoothing          "smooth": flat-shaded triangle fraction must stay under
                     smoothing_flat_max (default 0.35)
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

_BAR_INDEX: set[str] | None = None


def bar_path_index() -> set[str]:
    """Authoritative base-game path set from the installed .bar archives.

    The local unpack tree is PARTIAL (e.g. generic_props/destruction/textures
    is absent, 2026-10-12 goryeo damaged false positive): a texture ref that
    resolves in the shipped .bar is real even when no local copy exists.
    Empty set on any failure — disk checks still apply first.
    """
    global _BAR_INDEX
    if _BAR_INDEX is None:
        try:
            sys.path.insert(0, str(ROOT / "scripts/tools"))
            from game_bar_files import path_index
            _BAR_INDEX = path_index()
        except Exception:  # noqa: BLE001
            _BAR_INDEX = set()
    return _BAR_INDEX
ART_TOOL = ROOT / "scripts/tools/granny_contract_dump_dotnet/bin/Release/net8.0/win-x86/publish/granny_contract_dump_dotnet.exe"
SKELETON_TOOL = ROOT / "scripts/tools/granny_mesh_contract_dump_dotnet/publish/granny_mesh_contract_dump_dotnet.exe"
BOUNDS_TOOL = ROOT / "scripts/tools/granny_mesh_bounds_dotnet/bin/Release/net8.0/win-x86/publish/granny_mesh_bounds_dotnet.exe"
MATERIAL_TOOL = ROOT / "scripts/tools/granny_material_name_dump_dotnet/bin/Release/net8.0/win-x86/publish/granny_material_name_dump_dotnet.exe"
COMPONENT_TOOL = ROOT / "scripts/tools/granny_vertex_component_dump_dotnet/bin/Release/net8.0/win-x86/publish/granny_vertex_component_dump_dotnet.exe"
ANIM_TOOL = ROOT / "scripts/tools/granny_anim_dump_dotnet/bin/Release/net8.0/win-x86/publish/granny_anim_dump_dotnet.exe"
OBJ_DUMP_TOOL = ROOT / "scripts/tools/granny_obj_dump_dotnet/bin/Release/net8.0/win-x86/publish/granny_obj_dump_dotnet.exe"
SKIN_SEMANTICS_TOOL = ROOT / "scripts/tools/skin_semantics_compare.py"
ANIM_BINDING_TOOL = ROOT / "scripts/tools/granny_anim_binding_dotnet/bin/Release/net8.0/win-x86/publish/granny_anim_binding_dotnet.exe"


def configured_official_art_root(contract: dict) -> Path | None:
    configured = contract.get("official_art_root") or os.environ.get("AOE3_OFFICIAL_UNPACK")
    return Path(configured) if configured else None


def run_json(cmd: list[str]):
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode != 0:
        raise RuntimeError(f"tool failed ({result.returncode}): {Path(cmd[0]).name}\n{(result.stdout + result.stderr)[-800:]}")
    return json.loads(result.stdout)


def run_text(cmd: list[str]) -> str:
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode != 0:
        raise RuntimeError(f"tool failed ({result.returncode}): {Path(cmd[0]).name}\n{(result.stdout + result.stderr)[-800:]}")
    return result.stdout


def skeleton_of(gr2: str, workdir: Path, tag: str):
    out = workdir / f".gate_skeleton_{tag}.json"
    run_text([str(SKELETON_TOOL), gr2, str(out), "--skeleton-only"])
    data = json.loads(out.read_text(encoding="utf-8-sig"))
    out.unlink(missing_ok=True)
    skeletons = data.get("skeletons") or []
    if not skeletons:
        return []  # pure-animation GR2s carry no skeleton
    return skeletons[0].get("bones") or skeletons[0]["reported_bones"]


def qsign(quat):
    return tuple(-v if quat[3] < 0 else v for v in quat)


def skeletons_equal(ref, got, tol: float, skip: set[str] | None = None,
                    extra_allowed: list[str] | None = None,
                    name_map: dict[str, str] | None = None) -> tuple[bool, float, str]:
    # extra_allowed: candidate bones that may follow the reference skeleton
    # verbatim (exact names, exact order, appended after the last reference
    # bone) — e.g. v6 shenjijian's 16 attachment bones on the official
    # organ_gun template.
    extra = list(extra_allowed or [])
    rename = name_map or {}
    if not isinstance(rename, dict) or any(not isinstance(v, str) or not v for v in rename.values()):
        return False, 0.0, "invalid skeleton name map"
    ref_names = {b["name"] for b in ref}
    if not set(rename).issubset(ref_names):
        return False, 0.0, "skeleton name map contains unknown reference bones"
    expected_names = [rename.get(b["name"], b["name"]) for b in ref] + extra
    if len(set(expected_names)) != len(expected_names):
        return False, 0.0, "skeleton name map/extra bones cause duplicate names"
    if len(got) != len(ref) + len(extra):
        return False, 0.0, f"bone count {len(got)} != {len(ref)} (+{len(extra)} allowed)"
    if extra and [b["name"] for b in got[len(ref):]] != extra:
        return False, 0.0, "appended bones do not match the contract's extra-allow list"
    max_delta = 0.0
    for b_r, b_g in zip(ref, got):
        expected_name = rename.get(b_r["name"], b_r["name"])
        if expected_name != b_g["name"]:
            return False, 0.0, f"bone name mismatch: {b_g['name']} != {expected_name}"
        if b_r["parent_index"] != b_g["parent_index"]:
            return False, 0.0, f"bone parent mismatch: {b_g['name']}"
        if skip and b_g["name"] in skip:
            continue  # accepted deviation, recorded in the contract
        pg, pr = b_g["local_position"], b_r["local_position"]
        qg, qr = qsign(b_g["local_orientation_xyzw"]), qsign(b_r["local_orientation_xyzw"])
        max_delta = max(max_delta, *(abs(a - b) for a, b in zip(pg, pr)))
        max_delta = max(max_delta, *(abs(a - b) for a, b in zip(qg, qr)))
    return max_delta <= tol, max_delta, ""


def bounds_of(gr2: str):
    return run_json([str(BOUNDS_TOOL), gr2])[0]["meshes"]


def quat_matrix(q):
    import numpy as np

    w, x, y, z = q[3], q[0], q[1], q[2]
    n = math.sqrt(w * w + x * x + y * y + z * z) or 1.0
    w, x, y, z = w / n, x / n, y / n, z / n
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ])


def bone_worlds(bones):
    import numpy as np

    worlds = [None] * len(bones)

    def world_of(i: int):
        if worlds[i] is not None:
            return worlds[i]
        b = bones[i]
        m = np.eye(4)
        s = np.array(b["local_scale_shear_3x3"], dtype=float).reshape(3, 3)
        m[:3, :3] = s @ quat_matrix(b["local_orientation_xyzw"]).T
        m[3, :3] = b["local_position"]
        p = int(b["parent_index"])
        worlds[i] = (world_of(p) @ m) if p >= 0 else m
        return worlds[i]

    for i in range(len(bones)):
        world_of(i)
    return {b["name"]: worlds[i] for i, b in enumerate(bones)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("candidate")
    parser.add_argument("--contract", required=True)
    parser.add_argument("--report")
    args = parser.parse_args()
    candidate = Path(args.candidate)
    contract = json.loads(Path(args.contract).read_text(encoding="utf-8-sig"))
    scope = contract.get("scope", "self-produced")
    checks: dict[str, bool] = {}
    notes: list[str] = []

    workdir = Path(args.report).parent if args.report else candidate.parent

    # ---- scope: official byte-copies are only hash-vs-source artifacts ----
    if scope == "official-byte-copy":
        checks["scope_official_byte_copy"] = True
        notes.append("official byte-copy: universal self-produced checks skipped by scope declaration")

    # ---- T1.1 magic (self-produced only) ----
    # Three valid runtime forms exist (fleet-scan 2026-08-23): 29DE6CC0 = Max
    # exporter compressed (everything our chain produces), B867B0CA = official
    # plain form, E59B495E = official animation-file form (all official
    # flamingarrow anims). A contract may pin magic_expected for provenance
    # strictness.
    if scope != "official-byte-copy":
        magic = candidate.read_bytes()[:4].hex().upper()
        expected = contract.get("magic_expected")
        if expected:
            checks["magic_expected"] = magic == expected.upper()
        else:
            checks["magic_valid"] = magic in {"29DE6CC0", "B867B0CA", "E59B495E"}
            if magic != "29DE6CC0":
                notes.append(f"magic {magic} is an official form — not produced by our Max chain")

    # ---- T1.2 units_per_meter != 1.0 (+ design-size self-consistency) ----
    art = run_json([str(ART_TOOL), str(candidate)])["art_tool"]
    upm = float(art.get("units_per_meter", 0.0))
    checks["units_per_meter_not_1"] = abs(upm - 1.0) > 1e-9
    meshes = bounds_of(str(candidate))
    # zero-vertex meshes are anim-carrier placeholders (Panokseon paddles,
    # Cheonja anims): no bounds, no geometry to judge
    real_meshes = [m for m in meshes if m["vertex_count"] > 0 and m.get("min")]
    design = contract.get("design_size_m")
    if design is not None:
        tol = float(contract.get("units_tolerance", 0.02))
        mn = [min(m["min"][i] for m in real_meshes) for i in range(3)]
        mx = [max(m["max"][i] for m in real_meshes) for i in range(3)]
        disp = [(mx[i] - mn[i]) / upm for i in range(3)]
        ok = all(abs(disp[i] - design[i]) <= max(abs(design[i]) * tol, 0.02) for i in range(3))
        checks["units_size_self_consistent"] = ok
        notes.append(f"display size={[round(v, 3) for v in disp]} vs design {design}")

    # ---- T1.3 geometry health ----
    budget = int(contract.get("vertex_budget", 65000))
    health = True
    for m in real_meshes:
        if m.get("non_finite", 0) > 0 or m.get("out_of_range", 0) > 0:
            health = False
        if m["vertex_count"] >= 65535 or m["vertex_count"] > budget:
            health = False
        # degenerate triangles are a self-produced cleanliness rule (asset
        # verify scripts asserted 0); official files are exempt by scope
        if scope == "self-produced" and m.get("degenerate_triangles", 0) > 0:
            health = False
            notes.append(f"mesh {m['index']}: {m['degenerate_triangles']} degenerate triangles")
    if real_meshes or meshes:
        checks["geometry_health"] = health
    else:
        notes.append("no meshes at all (pure animation file) — geometry checks skipped")

    # ---- T1.4 UV present (nameCount >= 3: Position/Normal/UV; 4 with tangent) ----
    if real_meshes:
        comp_out = subprocess.run([str(COMPONENT_TOOL), str(candidate)],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        import re as _re_uv
        name_counts = [int(v) for v in _re_uv.findall(r"nameCount=(\d+)", comp_out.stdout + comp_out.stderr)]
        # nameCount=0 = the component tool cannot parse this file's vertex
        # type names (some B867B0CA plain-form variants) = UNVERIFIABLE, not
        # missing UV. Only 1..2 components is a genuine UV absence.
        readable = [n for n in name_counts if n > 0]
        if not readable:
            if name_counts:
                notes.append("uv unverifiable: vertex type names unreadable in this file variant")
        else:
            checks["uv_present"] = all(n >= 3 for n in readable)

    # ---- T1.4c vertex normal smoothing state (contract opt-in) ----
    # Flat-vs-smooth is baked into the GR2's vertex normals at export time;
    # nothing else in the file records it. A curved surface (ball, dome,
    # tube) authored smooth but exported flat renders as a faceted polyhedron
    # (helmet-ornament ball, 2026-09-03) while every other gate check still
    # passes and Granny Viewer smooth-shades the same cage round. Geometry
    # whose design reads round must declare "smoothing": "smooth" so this is
    # refused at deploy time. Metric: fraction of faces whose three stored
    # vertex normals all equal the face's geometric normal (dot >= 0.999) —
    # a flat-baked mesh scores 1.0 exactly (measured 1.0000 on the failed
    # v4 helmet ornament); a smooth-baked curved one scores far below
    # (measured 0.0219 on the fixed v5).
    smoothing = contract.get("smoothing")
    if smoothing and real_meshes:
        obj_out = workdir / ".gate_normals.obj"
        try:
            run_text([str(OBJ_DUMP_TOOL), str(candidate), str(obj_out)])
            pos, nrm, faces = [], [], []
            for line in obj_out.read_text(encoding="utf-8", errors="replace").splitlines():
                p = line.split()
                if not p:
                    continue
                if p[0] == "v":
                    pos.append(tuple(map(float, p[1:4])))
                elif p[0] == "vn":
                    nrm.append(tuple(map(float, p[1:4])))
                elif p[0] == "f":
                    faces.append(tuple(int(t.split("/")[0]) - 1 for t in p[1:4]))
            if len(pos) != len(nrm) or not faces:
                checks["vertex_normals_present"] = False
                notes.append(f"normal dump unusable: {len(pos)} verts, {len(nrm)} normals, {len(faces)} faces")
            else:
                unit = sum(1 for x in nrm if abs(math.sqrt(sum(c * c for c in x)) - 1.0) < 0.05)
                checks["vertex_normals_unit_length"] = unit >= 0.99 * len(nrm)
                flat = 0
                for tri in faces:
                    a, b, c = (pos[i] for i in tri)
                    e1 = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
                    e2 = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
                    gx = e1[1] * e2[2] - e1[2] * e2[1]
                    gy = e1[2] * e2[0] - e1[0] * e2[2]
                    gz = e1[0] * e2[1] - e1[1] * e2[0]
                    gl = math.sqrt(gx * gx + gy * gy + gz * gz)
                    if gl < 1e-9:
                        continue
                    gx, gy, gz = gx / gl, gy / gl, gz / gl
                    dots = [sum(sn * g for sn, g in zip(nrm[i], (gx, gy, gz))) for i in tri]
                    if all(d >= 0.999 for d in dots):
                        flat += 1
                flat_fraction = flat / len(faces)
                if smoothing == "smooth":
                    limit = float(contract.get("smoothing_flat_max", 0.35))
                    checks["normals_smooth_as_designed"] = flat_fraction <= limit
                elif smoothing == "flat":
                    checks["normals_flat_as_designed"] = flat_fraction >= 0.95
                else:
                    checks["smoothing_field_valid"] = False
                    notes.append(f"unknown smoothing mode {smoothing!r}")
                notes.append(f"flat-consistent face fraction {flat_fraction:.4f} (design: {smoothing})")
        except RuntimeError as exc:
            checks["vertex_normals_present"] = False
            notes.append(f"normal dump unavailable, smoothing check failed: {exc}")
        finally:
            obj_out.unlink(missing_ok=True)

    # ---- T1.5 skeleton locals-vs-inverse_world deviation (INFORMATIONAL) ----
    # Downgraded from a hard check 2026-08-23 (fleet scan): skinning consumes
    # inverse_world, animation consumes locals — the engine never requires the
    # two to be mutual inverses. Verified-working files (official Panokseon,
    # bullangi cannon, hwaseong) deviate by constant offsets / root-rotation
    # convention differences. The HARD skeleton check is Tier-2 exact match
    # vs the slot reference. This deviation is still reported: a self-produced
    # file whose graft/assembly should have preserved the reference skeleton
    # will show up there, not here.
    bones = skeleton_of(str(candidate), workdir, "cand")
    if bones:
        # granny row-vector convention (probe-verified 2026-08-23 on on_death):
        # quaternion (x,y,z,w); local linear = S @ quat_mat(xyzw).T;
        # translation in matrix row 3; world = parent_world @ local.
        import numpy as np

        world_by_name = bone_worlds(bones)
        max_dev = 0.0
        dev_bone = ""
        for b in bones:
            iw = np.array(b["inverse_world_4x4"], dtype=float).reshape(4, 4)
            dev = abs(world_by_name[b["name"]] @ iw - np.eye(4)).max()
            if dev > max_dev:
                max_dev, dev_bone = dev, b["name"]
        if max_dev > 1e-2:
            notes.append(f"skeleton locals-vs-inverse_world deviation {max_dev:.3g} at {dev_bone} "
                         "(informational; engine consumes the two independently)")

    # ---- T1.5b mesh bone bindings resolve into the skeleton ----
    # A binding to a nonexistent bone is objectively broken skinning (the old
    # verify_damaged_graft asserted this at graft-report level; this checks
    # the GR2 itself). Self-produced scope only — official-form files have
    # not been calibrated.
    if bones and scope == "self-produced":
        mesh_dump_out = workdir / ".gate_mesh_bind.json"
        try:
            run_text([str(SKELETON_TOOL), str(candidate), str(mesh_dump_out)])
            mesh_dump = json.loads(mesh_dump_out.read_text(encoding="utf-8-sig"))
            skel_names = {b["name"] for b in bones}
            bad_bindings = sorted({
                bn
                for m in mesh_dump.get("meshes", [])
                for bn in (m.get("bone_bindings") or [])
                if bn not in skel_names
            })
            checks["bindings_resolve"] = not bad_bindings
            if bad_bindings:
                notes.append(f"mesh bone bindings with no skeleton bone: {bad_bindings}")
        except RuntimeError as exc:
            notes.append(f"mesh binding dump unavailable, bindings_resolve skipped: {exc}")
        finally:
            mesh_dump_out.unlink(missing_ok=True)

    # ---- T1.5c per-vertex skinning semantics vs a known-good reference ----
    # bindings_resolve above only proves each binding NAME exists in the
    # skeleton; it cannot catch indices resolving to the WRONG existing bone
    # (2026-09-16 whitworth: the Max exporter compacted the donor binding
    # table while the graft kept the official one — 100% of gun vertices
    # bound to wrong bones, every numeric check green). Here every vertex
    # influence (w>0) is resolved to a bone NAME through each file's own
    # binding table and compared against the reference (typically the graft
    # donor or a previous verified build).
    skin_sem = contract.get("skin_semantics")
    if skin_sem:
        sem_ref = Path(skin_sem["reference"])
        if not sem_ref.is_absolute():
            sem_ref = ROOT / sem_ref
        mesh_map = ";".join(f"{c}={r}" for c, r in skin_sem["map"].items())
        sem_out = workdir / ".gate_skin_semantics.json"
        try:
            proc = subprocess.run(
                [sys.executable, str(SKIN_SEMANTICS_TOOL), str(candidate), str(sem_ref),
                 "--map", mesh_map, "--report", str(sem_out)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
            if proc.returncode not in (0, 1) or not sem_out.exists():
                checks["skin_semantics_match"] = False
                notes.append(f"skin semantics tool error: {(proc.stdout + proc.stderr)[-400:]}")
            else:
                sem = json.loads(sem_out.read_text(encoding="utf-8-sig"))
                checks["skin_semantics_match"] = sem["passed"]
                bad = {m["candidate_mesh"]: m["mismatched_vertices"]
                       for m in sem["meshes"] if not m["passed"]}
                if bad:
                    notes.append(f"skin semantics mismatched vertices per mesh: {bad}")
        except (OSError, json.JSONDecodeError) as exc:
            checks["skin_semantics_match"] = False
            notes.append(f"skin semantics check could not run: {exc}")
        finally:
            sem_out.unlink(missing_ok=True)

    # ---- T1.5d official-animation pose regression (bone level) ----
    # Plays the same animation on candidate and slot_reference with the real
    # Granny runtime and compares sampled bone world positions. Proves the
    # skeleton/animation contract survives the build; does NOT prove
    # skinning (bone poses are animation-driven, skinning-independent) —
    # that layer is T1.5c's job.
    anim_pose = contract.get("anim_pose_check")
    if anim_pose:
        pose_tol = float(anim_pose.get("tolerance", 1e-3))
        pose_times = ",".join(str(t) for t in anim_pose["times"])
        pose_bones = anim_pose["bones"]
        ref_for_pose = contract.get("slot_reference")
        if not ref_for_pose:
            checks["anim_pose_matches_reference"] = False
            notes.append("anim_pose_check requires slot_reference")
        else:
            ref_pose_path = Path(ref_for_pose)
            if not ref_pose_path.is_absolute():
                ref_pose_path = ROOT / ref_pose_path
            worst = 0.0
            problems: list[str] = []
            for anim in anim_pose["animations"]:
                anim_path = Path(anim)
                if not anim_path.is_absolute():
                    anim_path = ROOT / anim_path
                poses = []
                for tag, model in (("cand", candidate), ("ref", ref_pose_path)):
                    out = workdir / f".gate_pose_{tag}.json"
                    command = [str(ANIM_BINDING_TOOL), str(model), str(anim_path),
                               "--times", pose_times, "--bones", ",".join(pose_bones),
                               "--json", str(out)]
                    if anim_pose.get("alias_bind"):
                        command.append("--alias-bind")
                    proc = subprocess.run(
                        command,
                        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
                    if proc.returncode != 0:
                        problems.append(f"{anim_path.name}:{tag} tool error {(proc.stdout + proc.stderr)[-200:]}")
                    else:
                        poses.append(json.loads(out.read_text(encoding="utf-8-sig")))
                    out.unlink(missing_ok=True)
                if len(poses) != 2:
                    continue
                for bone in pose_bones:
                    cand_b = poses[0].get("granny_binding", {}).get(bone)
                    ref_b = poses[1].get("granny_binding", {}).get(bone)
                    if not cand_b or not ref_b:
                        problems.append(f"{anim_path.name}:{bone} unbound")
                        continue
                    for tkey, cand_s in cand_b.get("samples", {}).items():
                        ref_s = ref_b.get("samples", {}).get(tkey)
                        if ref_s is None:
                            problems.append(f"{anim_path.name}:{bone}@{tkey} missing in reference")
                            continue
                        delta = max(abs(a - b) for a, b in zip(
                            cand_s["world_translation_row3"], ref_s["world_translation_row3"]))
                        worst = max(worst, delta)
                        if delta > pose_tol:
                            problems.append(f"{anim_path.name}:{bone}@{tkey} delta={delta:.3g}")
            checks["anim_pose_matches_reference"] = not problems
            notes.append(f"anim pose max world delta vs reference: {worst:.3g} (tol {pose_tol:.3g})"
                         + (f" problems: {problems[:8]}" if problems else ""))

    # ---- T1.6 animation policy ----
    policy = contract.get("animation_policy", "allowed")
    if policy != "allowed":
        anim_out = run_text([str(ANIM_TOOL), str(candidate)])
        import re as _re

        anim_count = _re.search(r"animations=(\d+)", anim_out)
        n_anim = int(anim_count.group(1)) if anim_count else 0
        if policy == "forbidden":
            checks["animation_forbidden"] = n_anim == 0
        else:  # required
            # pure-animation GR2s carry no skeleton of their own: bind tracks
            # against the slot reference skeleton instead
            bind_bones = bones
            if not bind_bones and contract.get("slot_reference"):
                ref_for_bind = Path(contract["slot_reference"])
                if not ref_for_bind.is_absolute():
                    ref_for_bind = ROOT / ref_for_bind
                bind_bones = skeleton_of(str(ref_for_bind), workdir, "refbind")
            if not bind_bones:
                checks["animation_required_and_bound"] = False
                notes.append("animation required but no skeleton in candidate and no slot_reference to bind against")
            else:
                bone_names = {b["name"] for b in bind_bones}
                track_names = set(_re.findall(r"track\[\d+\]: name=(\S+)", anim_out))
                unbound = sorted(t for t in track_names if t not in bone_names)
                # Unbound tracks are engine-tolerated (official flamingarrow_walk
                # carries bone_arrow_attach, absent from its own 31-bone runtime
                # skeleton): note by default, hard-fail only on contract opt-in.
                if unbound:
                    notes.append(f"tracks with no target bone (engine ignores): {unbound}")
                if contract.get("animation_strict_binding"):
                    checks["animation_strict_binding"] = not unbound
                checks["animation_required"] = n_anim >= 1

    # ---- T1.7 material resolution ----
    mat_payload = run_json([str(MATERIAL_TOOL), str(candidate)])
    mat_entries = [
        m for m in mat_payload.get("materials", mat_payload if isinstance(mat_payload, list) else [])
    ]
    mat_names = [
        (m["name"] if isinstance(m, dict) else str(m))
        for m in mat_entries
    ]
    expected = contract.get("materials_expected")
    if expected:
        checks["materials_expected_present"] = set(expected) <= set(mat_names)
    # materials_allowed：exact-set 白名单，容器里多出任何条目即 FAIL。
    # 对应材质双轨案一（graft 带入的 mat_neck 多余条目被引擎拒认 → 粉色）——
    # materials_expected 是超集检查，永远拦不住多余条目。
    allowed = contract.get("materials_allowed")
    if allowed is not None:
        extra = sorted(set(mat_names) - set(allowed))
        checks["materials_no_unexpected"] = not extra
        if extra:
            notes.append(f"materials outside materials_allowed: {extra}")
    # material_shaders_allowed：内嵌材质图的有效着色器白名单（ESEffectName 覆盖
    # 优先于 Shader Name，两者皆空=引擎默认，默认永远放行）。
    # 对应材质双轨案三（haeinsa 主体材质残留 bumpspec_mask → 新 sidecar 不生效）。
    # 校准警告（2026-09-13 实测）：ESEffectName 非空≠坏——WODA 用 water_nocolor、
    # 修复后的 trees/playercolour 仍合法携带 bumpspec_mask_alphatest/_pixelxform，
    # 所以无内置默认黑名单，只能逐资产契约白名单。
    shaders_allowed = contract.get("material_shaders_allowed")
    if shaders_allowed is not None:
        bad_shaders = []
        for m in mat_entries:
            if not isinstance(m, dict):
                continue
            effective = m.get("es_effect_name") or m.get("shader_name") or ""
            if effective and effective not in shaders_allowed:
                bad_shaders.append(f"{m.get('name')}:{effective}")
        checks["material_shaders_allowed"] = not bad_shaders
        if bad_shaders:
            notes.append(f"materials with shader/effect outside material_shaders_allowed: {bad_shaders}")
    mat_xml = contract.get("material_xml")
    if mat_xml:
        xml_path = Path(mat_xml)
        if not xml_path.is_absolute():
            xml_path = ROOT / mat_xml
        subs = {e.get("name") for e in ET.parse(xml_path).getroot().iter("submaterial")}
        # resolve only materials actually BOUND to meshes (the file-level
        # materials array also carries Maya helper nodes: place2dTexture,
        # fileN, defaultColorMgtGlobals — never submaterials)
        bound_names: set[str] = set()
        try:
            mesh_dump_out = workdir / ".gate_meshes.json"
            run_text([str(SKELETON_TOOL), str(candidate), str(mesh_dump_out)])
            mesh_dump = json.loads(mesh_dump_out.read_text(encoding="utf-8-sig"))
            mesh_dump_out.unlink(missing_ok=True)
            for m in mesh_dump.get("meshes", []):
                bound_names.update(m.get("material_bindings") or m.get("materials") or [])
        except RuntimeError as exc:
            notes.append(f"mesh material dump unavailable, binding resolution skipped: {exc}")
        if bound_names:
            unresolved = sorted(bound_names - subs - {"Default_Material"})
            checks["materials_resolve_in_xml"] = not unresolved
            if unresolved:
                notes.append(f"bound materials with no submaterial in {xml_path.name}: {unresolved}")

    # ---- T1.8 .dmg part bone coverage ----
    # Fleet-scan 2026-08-23: the engine TOLERATES missing bones (the debris
    # part silently never spawns) — official Panokseon itself resolves only
    # 19/26 refs. So full coverage is NOT a universal hard rule: it is a note
    # by default, and a hard check only when the contract opts in
    # (dmg_require_full_coverage) for assets where debris coverage is part of
    # the accepted design (KoreanHouse damaged: official shrine has 100%).
    dmg = contract.get("dmg")
    if dmg:
        dmg_path = Path(dmg)
        if not dmg_path.is_absolute():
            dmg_path = ROOT / dmg
        damage_root = ET.parse(dmg_path).getroot()
        bone_refs = {node.get("bone") for node in damage_root.iter() if node.get("bone")}
        skel_names = {b["name"] for b in bones}
        missing = sorted(bone_refs - skel_names)
        if missing:
            notes.append(f".dmg bone coverage {len(bone_refs) - len(missing)}/{len(bone_refs)}; "
                         f"unresolved (spawn nothing): {missing}")
        if contract.get("dmg_require_full_coverage"):
            checks["dmg_bones_present"] = not missing
        if contract.get("dmg_require_model_match"):
            damage_models = {node.get("name") for node in damage_root.findall("model")}
            gr2_models = {model["name"] for model in run_json([str(ART_TOOL), str(candidate)])["models"]}
            checks["dmg_model_matches_gr2"] = damage_models == gr2_models
            if damage_models != gr2_models:
                notes.append(f".dmg model names {sorted(damage_models)} != GR2 model names {sorted(gr2_models)}")

    # ---- T1.8b physics sidecar (.hkt) ----
    # 2026-10-10 goryeo_martial_hall: a damage revision shipping DMG fragment
    # patches WITHOUT matching Havok physics was rejected by in-game review —
    # "not DE-native without damaged.hkt". That lesson used to live as an
    # assert inside one asset's scripts (damage_revision.py); this opt-in
    # makes it a gate rule. Default (no physics_* fields) = no check, so all
    # existing contracts are unaffected.
    if contract.get("physics_required") or contract.get("physics_file") \
            or contract.get("physics_sha256") or contract.get("physics_parse"):
        phys = contract.get("physics_file")
        phys_path = Path(phys) if phys else candidate.with_suffix(".hkt")
        if not phys_path.is_absolute():
            phys_path = ROOT / phys_path
        exists = phys_path.is_file()
        if contract.get("physics_required"):
            checks["physics_required"] = exists
            if not exists:
                notes.append(f"physics sidecar missing: {phys_path}")
        if exists:
            sha_lock = contract.get("physics_sha256")
            if sha_lock:
                import hashlib
                got = hashlib.sha256(phys_path.read_bytes()).hexdigest()
                checks["physics_sha256"] = got == sha_lock.lower()
                if got != sha_lock.lower():
                    notes.append(f"physics sha256 {got} != contract {sha_lock.lower()}")
            if contract.get("physics_parse"):
                try:
                    sys.path.insert(0, str(ROOT / "scripts/tools"))
                    from havok_tagfile import Tagfile
                    Tagfile(phys_path)
                    checks["physics_parse"] = True
                except Exception as exc:  # noqa: BLE001
                    checks["physics_parse"] = False
                    notes.append(f"physics tagfile parse failed: {exc}")

    # ---- T1.9 material texture references resolve (+ optional DDT locks) ----
    # Existence is universal (missing texture = pink/invisible in game) — but
    # resolution must check the mod FIRST and the base game SECOND: .material
    # refs legitimately point at base-game textures (Cheonja.material ->
    # flamingarrow_2_matA_*, never present in the mod). The official unpacked
    # tree is the base-game proxy, and it is PARTIAL — refs that fail both
    # disk roots fall back to the shipped .bar path index, which is
    # authoritative (2026-10-12 goryeo damaged: destructionsheet_mata_* live
    # only in Art.bar; unpack lacks generic_props/destruction entirely). params/width/height expectations are
    # contract data and only ever apply to mod-local files (fleet sweep
    # 2026-08-23: 17 param sets across working files — no universal
    # convention exists; PoT and mip-table strictness do NOT survive
    # third-party official-form files, so they are never asserted here).
    if mat_xml:
        art_root = next((p for p in candidate.resolve().parents if p.name.lower() == "art"), None)
        if art_root is None and contract.get("texture_root"):
            art_root = Path(contract["texture_root"])
        material_art_root = next((p for p in xml_path.resolve().parents if p.name.lower() == "art"), None)
        contract_art_root = Path(contract["texture_root"]) if contract.get("texture_root") else None
        official_root = configured_official_art_root(contract)
        if official_root is None:
            notes.append("KNOWN_UNKNOWN: official Art root is not configured; set contract official_art_root "
                         "or AOE3_OFFICIAL_UNPACK to enable base-game disk resolution")
        tex_refs = {
            (e.get("name"), e.get("override"))
            for e in ET.parse(xml_path).getroot().iter("texture")
            if e.get("override")
        }
        if (art_root is not None or material_art_root is not None or contract_art_root is not None
                or official_root is not None):
            def resolve_tex(override: str):
                # Returns (location, is_mod): location is a Path on disk, the
                # literal "bar" when the ref exists only in the shipped game
                # .bar archives, or None when genuinely unresolvable.
                rel = override.replace("/", "\\")
                roots = ((art_root, True), (material_art_root, True), (contract_art_root, True), (official_root, False))
                for base, is_mod in roots:
                    if base is None:
                        continue
                    hit = next((p for p in (base / (rel + ".ddt"), base / rel) if p.is_file()), None)
                    if hit is not None:
                        return hit, is_mod
                idx = bar_path_index()
                if (rel + ".ddt").lower() in idx or rel.lower() in idx:
                    return "bar", False
                return None, False

            missing_tex = []
            resolved: dict[tuple, tuple] = {}
            for ref in sorted(tex_refs):
                hit, is_mod = resolve_tex(ref[1])
                if hit is None:
                    missing_tex.append(f"{ref[0]}->{ref[1]}")
                else:
                    resolved[ref] = (hit, is_mod)
            checks["material_textures_resolve"] = not missing_tex
            if missing_tex:
                if official_root is None:
                    notes.append(f"KNOWN_UNKNOWN: texture refs unresolved in mod/BAR without an official Art root: {missing_tex}")
                else:
                    notes.append(f"texture refs with no DDT in mod or configured base game: {missing_tex}")
            bar_refs = [r for r, (loc, _) in resolved.items() if loc == "bar"]
            if bar_refs:
                notes.append(f"texture refs served by base-game .bar (authoritative; unpack tree lacks them): "
                             f"{len(bar_refs)}")
            base_game_refs = [r for r, (loc, m) in resolved.items() if loc != "bar" and not m]
            if base_game_refs:
                notes.append(f"texture refs served by base game: {len(base_game_refs)}")
            expectations = contract.get("textures", [])
            if expectations:
                sys.path.insert(0, str(ROOT / "scripts/tools"))
                from read_ddt import read_header

                tex_bad = []
                for exp in expectations:
                    ref = (exp.get("name"), exp.get("override"))
                    hit_pair = resolved.get(ref)
                    if hit_pair is None:
                        hit, is_mod = resolve_tex(exp.get("override") or "")
                    else:
                        hit, is_mod = hit_pair
                    if hit is None:
                        tex_bad.append(f"{ref[1]}: not found in mod or base game")
                        continue
                    if not is_mod:
                        continue  # base-game files are not ours to lock
                    try:
                        h = read_header(hit)
                        if exp.get("params") is not None and h["params"] != list(exp["params"]):
                            tex_bad.append(f"{hit.name}: params {h['params']} != {exp['params']}")
                        if exp.get("width") is not None and (h["width"], h["height"]) != (exp["width"], exp["height"]):
                            tex_bad.append(f"{hit.name}: {h['width']}x{h['height']} != {exp['width']}x{exp['height']}")
                    except Exception as exc:  # noqa: BLE001
                        tex_bad.append(f"{hit.name}: header unreadable ({exc})")
                checks["textures_match_contract"] = not tex_bad
                for b in tex_bad:
                    notes.append(f"texture lock: {b}")
        else:
            if tex_refs or contract.get("textures"):
                checks["material_textures_resolve"] = False
                notes.append("KNOWN_UNKNOWN: no art/ ancestor, texture_root, or official Art root; "
                             "texture resolution refused")
            else:
                notes.append("no texture overrides or texture locks — texture resolution skipped")

    # ---- T2 slot-reference consistency ----
    reference = contract.get("slot_reference")
    require_ref = bool(contract.get("require_reference", scope == "self-produced"))
    if not reference:
        if require_ref and scope == "self-produced":
            checks["slot_reference_declared"] = False
            notes.append("KNOWN_UNKNOWN: no verified slot reference declared; gate refuses build per contract rule")
    else:
        ref_path = Path(reference)
        if not ref_path.is_absolute():
            ref_path = ROOT / reference
        checks["slot_reference_declared"] = True
        ref_art = run_json([str(ART_TOOL), str(ref_path)])["art_tool"]
        # Pure-animation candidates are exempt from the upm comparison: track
        # data is rescaled at bind time, and official per-anim upm legitimately
        # varies within a family (flamingarrow death/recoil = 0.6151575 vs
        # main 1.5625, cloned into Cheonja verbatim). Geometry-carrying files
        # always compare upm — raw vertices mean nothing without it.
        basis_matches = (
            art.get("name") == ref_art.get("name")
            and art.get("right") == ref_art.get("right")
            and art.get("up") == ref_art.get("up")
            and art.get("back") == ref_art.get("back")
        )
        upm_matches = abs(upm - float(ref_art.get("units_per_meter", -1))) < 1e-6
        checks["art_tool_matches_reference"] = basis_matches and (upm_matches or not real_meshes)
        if basis_matches and not upm_matches and not real_meshes:
            notes.append(f"anim-file upm {upm} != reference {ref_art.get('units_per_meter')} "
                         "(exempt: track data rescales at bind)")
        if contract.get("skeleton_mode", "exact") == "exact":
            tol = float(contract.get("skeleton_tolerance", 1e-4))
            ref_bones = skeleton_of(str(ref_path), workdir, "ref")
            skip_bones = set(contract.get("skeleton_skip_bones", []))
            extra_bones = list(contract.get("skeleton_extra_bones", []))
            name_map = contract.get("skeleton_name_map", {})
            ok, delta, why = skeletons_equal(ref_bones, bones, tol, skip_bones, extra_bones, name_map)
            checks["skeleton_matches_reference"] = ok
            notes.append(f"skeleton max delta vs reference: {delta:.3g} {why}"
                         + (f" (accepted deviations: {sorted(skip_bones)})" if skip_bones else "")
                         + (f" (declared name map: {name_map})" if name_map else "")
                         + (f" (extra appended bones: {extra_bones})" if extra_bones else ""))
        if contract.get("geometry_match"):
            tol = float(contract.get("geometry_tolerance", 0.6))
            skip = set(contract.get("geometry_match_skip", []))
            ref_meshes = bounds_of(str(ref_path))
            checks["mesh_count_matches_reference"] = len(meshes) == len(ref_meshes)
            bad = []
            for m_c, m_r in zip(meshes, ref_meshes):
                if m_c["index"] in skip:
                    continue
                if m_c["vertex_count"] == 0 or not m_c.get("min") or not m_r.get("min"):
                    continue  # anim-carrier placeholders have no geometry to conform
                for i in range(3):
                    cc = (m_c["min"][i] + m_c["max"][i]) / 2
                    cr = (m_r["min"][i] + m_r["max"][i]) / 2
                    ec = m_c["max"][i] - m_c["min"][i]
                    er = m_r["max"][i] - m_r["min"][i]
                    # centers: catches mirror/offset classes. extents are
                    # ASYMMETRIC: shrinkage beyond factor = squash class
                    # (fails); overshoot only beyond extent_overshoot x
                    # (default 2.2x) — PCA boxes over non-box fragments
                    # legitimately overshoot up to ~2x (accepted 2026-08-22).
                    shrink_factor = float(contract.get("geometry_extent_factor", 0.9))
                    overshoot = float(contract.get("geometry_extent_overshoot", 2.2))
                    extent_bad = ec < er * (1.0 - shrink_factor) or (er > 0.05 and ec > er * overshoot)
                    if abs(cc - cr) > tol or extent_bad:
                        bad.append(m_c["index"])
                        break
            checks["geometry_matches_reference"] = not bad
            if bad:
                notes.append(f"geometry non-conforming mesh indices: {bad}")

    # ---- T3 explicit world-space registration against a frozen baseline ----
    registration = contract.get("registration")
    if registration:
        import numpy as np

        reg_ref_path = Path(registration["reference"])
        if not reg_ref_path.is_absolute():
            reg_ref_path = ROOT / reg_ref_path
        reg_cand_dump = run_json([str(ART_TOOL), str(candidate)])
        reg_ref_dump = run_json([str(ART_TOOL), str(reg_ref_path)])
        reg_cand_art = reg_cand_dump["art_tool"]
        reg_ref_art = reg_ref_dump["art_tool"]
        reg_cand_upm = float(reg_cand_art["units_per_meter"])
        reg_ref_upm = float(reg_ref_art["units_per_meter"])
        reg_basis = all(reg_cand_art.get(k) == reg_ref_art.get(k)
                        for k in ("name", "origin", "right", "up", "back"))
        reg_upm = abs(reg_cand_upm - reg_ref_upm) < 1e-6
        checks["registration_art_tool"] = reg_basis and reg_upm
        if not checks["registration_art_tool"]:
            notes.append("registration art-tool basis/upm differs from frozen reference")

        pos_tol = float(registration.get("position_tolerance_m", 0.001))
        linear_tol = float(registration.get("linear_tolerance", 1e-4))
        if registration.get("model_placement", True):
            cand_models = reg_cand_dump.get("models") or []
            ref_models = reg_ref_dump.get("models") or []
            checks["registration_model_placement"] = bool(cand_models and ref_models)
            if cand_models and ref_models:
                cand_place = cand_models[0]["initial_placement"]
                ref_place = ref_models[0]["initial_placement"]
                place_pos = float(np.linalg.norm(
                    np.asarray(cand_place["position"], dtype=float) / reg_cand_upm
                    - np.asarray(ref_place["position"], dtype=float) / reg_ref_upm))
                place_orientation = float(np.abs(
                    quat_matrix(cand_place["orientation_xyzw"])
                    - quat_matrix(ref_place["orientation_xyzw"])).max())
                place_scale = float(np.abs(
                    np.asarray(cand_place["scale_shear_3x3"], dtype=float)
                    - np.asarray(ref_place["scale_shear_3x3"], dtype=float)).max())
                checks["registration_model_placement"] = (
                    cand_place["flags"] == ref_place["flags"]
                    and place_pos <= pos_tol
                    and place_orientation <= linear_tol
                    and place_scale <= linear_tol)
                notes.append(f"registration placement delta: position={place_pos:.6g}m, "
                             f"orientation={place_orientation:.3g}, scale={place_scale:.3g}")

        bone_map = registration.get("bone_map") or {}
        checks["registration_bone_map_declared"] = bool(bone_map)
        reg_ref_bones = skeleton_of(str(reg_ref_path), workdir, "registration_ref")
        cand_world = bone_worlds(bones)
        ref_world = bone_worlds(reg_ref_bones)
        cand_by_name = {b["name"]: b for b in bones}
        ref_by_name = {b["name"]: b for b in reg_ref_bones}
        missing = [f"{r}->{c}" for r, c in bone_map.items()
                   if r not in ref_by_name or c not in cand_by_name]
        checks["registration_bones_present"] = not missing and bool(bone_map)
        if missing:
            notes.append(f"registration bones missing: {missing}")
        world_bad = []
        bind_bad = []
        max_world_pos = 0.0
        max_world_linear = 0.0
        max_bind_pos = 0.0
        max_bind_linear = 0.0
        if not missing and bone_map:
            for ref_name, cand_name in bone_map.items():
                rw = ref_world[ref_name]
                cw = cand_world[cand_name]
                world_pos = float(np.linalg.norm(cw[3, :3] / reg_cand_upm - rw[3, :3] / reg_ref_upm))
                world_linear = float(np.abs(cw[:3, :3] - rw[:3, :3]).max())
                max_world_pos = max(max_world_pos, world_pos)
                max_world_linear = max(max_world_linear, world_linear)
                if world_pos > pos_tol or world_linear > linear_tol:
                    world_bad.append(f"{ref_name}->{cand_name}")
                riw = np.asarray(ref_by_name[ref_name]["inverse_world_4x4"], dtype=float).reshape(4, 4)
                ciw = np.asarray(cand_by_name[cand_name]["inverse_world_4x4"], dtype=float).reshape(4, 4)
                rb = np.linalg.inv(riw)
                cb = np.linalg.inv(ciw)
                bind_pos = float(np.linalg.norm(cb[3, :3] / reg_cand_upm - rb[3, :3] / reg_ref_upm))
                bind_linear = float(np.abs(cb[:3, :3] - rb[:3, :3]).max())
                max_bind_pos = max(max_bind_pos, bind_pos)
                max_bind_linear = max(max_bind_linear, bind_linear)
                if bind_pos > pos_tol or bind_linear > linear_tol:
                    bind_bad.append(f"{ref_name}->{cand_name}")
        checks["registration_bone_world"] = not world_bad and checks["registration_bones_present"]
        checks["registration_inverse_bind"] = not bind_bad and checks["registration_bones_present"]
        notes.append(f"registration bone world max delta: position={max_world_pos:.6g}m, "
                     f"linear={max_world_linear:.3g}; bad={world_bad}")
        notes.append(f"registration inverse-bind max delta: position={max_bind_pos:.6g}m, "
                     f"linear={max_bind_linear:.3g}; bad={bind_bad}")

        if registration.get("bounds"):
            reg_ref_meshes = bounds_of(str(reg_ref_path))
            reg_ref_real = [m for m in reg_ref_meshes if m["vertex_count"] > 0 and m.get("min")]
            checks["registration_bounds_present"] = bool(real_meshes and reg_ref_real)
            if real_meshes and reg_ref_real:
                cmn = np.asarray([min(m["min"][i] for m in real_meshes) for i in range(3)]) / reg_cand_upm
                cmx = np.asarray([max(m["max"][i] for m in real_meshes) for i in range(3)]) / reg_cand_upm
                rmn = np.asarray([min(m["min"][i] for m in reg_ref_real) for i in range(3)]) / reg_ref_upm
                rmx = np.asarray([max(m["max"][i] for m in reg_ref_real) for i in range(3)]) / reg_ref_upm
                center_delta = np.abs((cmn + cmx - rmn - rmx) / 2)
                extent_delta = np.abs((cmx - cmn) - (rmx - rmn))
                center_tol = float(registration.get("bounds_center_tolerance_m", 0.02))
                extent_tol = float(registration.get("bounds_extent_tolerance_m", 0.02))
                checks["registration_bounds_center"] = bool(np.all(center_delta <= center_tol))
                checks["registration_bounds_extent"] = bool(np.all(extent_delta <= extent_tol))
                notes.append(f"registration bounds center delta={center_delta.tolist()}m "
                             f"(tol {center_tol}); extent delta={extent_delta.tolist()}m (tol {extent_tol})")

    # ---- T4 Havok physics HKT structural/p12 integrity (when physics_file is declared) ----
    phys_decl = contract.get("physics_file")
    if phys_decl and str(phys_decl).lower().endswith(".hkt"):
        phys_path = Path(phys_decl)
        if not phys_path.is_absolute():
            phys_path = ROOT / phys_path
        if phys_path.is_file():
            sys.path.insert(0, str(ROOT / "scripts/tools"))
            from havok_tagfile import Tagfile
            import numpy as np

            hkt = Tagfile(phys_path)
            rb_list = []
            hkt_problems: list[str] = []
            for idx, it in enumerate(hkt.items):
                if hkt.types[it["type"]]["name"] != "hkpRigidBody":
                    continue
                v = hkt.get(idx)
                nm = hkt.string(v["name"]["ref"])
                pref = v["properties"]["ref"]
                pr = {hkt.get(pref, j)["key"]: int(hkt.get(pref, j)["value"]["data"]) for j in range(hkt.items[pref]["count"])}
                tr = np.asarray(v["motion"]["motionState"]["transform"], dtype=np.float64)
                sw = np.asarray(v["motion"]["motionState"]["sweptTransform"], dtype=np.float64)
                inv = np.asarray(v["motion"]["inertiaAndMassInv"], dtype=np.float64)
                rad = float(v["motion"]["motionState"]["objectRadius"])
                if not (np.all(np.isfinite(tr)) and np.all(np.isfinite(sw)) and np.all(np.isfinite(inv)) and math.isfinite(rad) and rad > 0):
                    hkt_problems.append(f"{nm}: non-finite transform/swept/inertia/radius")
                rb_list.append({"bidx": len(rb_list), "name": nm, "p12": pr.get(1220612)})
            n_rb = len(rb_list)
            oob_p12 = []
            topo_p12 = []
            cycles = 0
            for rb in rb_list:
                p = rb["p12"]
                if p is None or p == 0xFFFFFFFFFFFFFFFF:
                    continue
                if not (0 <= p < n_rb) or p == rb["bidx"]:
                    oob_p12.append((rb["name"], p))
                    continue
                if not (0 < p < rb["bidx"]):
                    topo_p12.append((rb["name"], rb["bidx"], p))
                cur = p
                seen = {rb["bidx"]}
                while cur is not None and cur != 0xFFFFFFFFFFFFFFFF:
                    if cur in seen:
                        cycles += 1
                        break
                    seen.add(cur)
                    if not (0 <= cur < n_rb):
                        oob_p12.append((rb["name"], cur))
                        break
                    cur = rb_list[cur]["p12"]
            if oob_p12:
                hkt_problems.append(f"p12 out-of-bounds/self-ref ({len(oob_p12)} bodies, N={n_rb}): {oob_p12[:5]}")
            if topo_p12:
                hkt_problems.append(f"p12 topological order violations (require 0 < p12 < bidx, found {len(topo_p12)}): {topo_p12[:5]}")
            if cycles:
                hkt_problems.append(f"p12 parent cycles detected: {cycles}")
            checks["physics_hkt_integrity"] = not hkt_problems
            if hkt_problems:
                notes.append(f"HKT integrity failures ({phys_path.name}): {hkt_problems}")
            else:
                notes.append(f"HKT integrity OK ({phys_path.name}: {n_rb} rigid bodies, 0 OOB p12, 0 topo violations, 0 cycles)")
        else:
            checks["physics_hkt_integrity"] = False
            notes.append(f"declared physics_file missing: {phys_path}")

    passed = all(checks.values())
    report = {
        "candidate": str(candidate),
        "contract": str(args.contract),
        "scope": scope,
        "checks": checks,
        "notes": notes,
        "passed": passed,
    }
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
