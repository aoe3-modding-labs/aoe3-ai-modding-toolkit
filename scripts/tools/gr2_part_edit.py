"""Edit whole mesh parts of a Granny model: census → grow the set → emit patch params.

This is the tool that "delete a visible component" work needs, and it exists
because the first 国崩炮 pass shipped an incomplete set: a Granny mesh splits a
single visual part into several connected components along UV/material seams, so
the solid plus its thin side/end caps are separate components.  Missing a cap
leaves it standing as a floating rod or plate in game.

Sub-commands
  census  --obj dump.obj --group meshName --out-prefix P [--min-faces 1]
          → P_verts.npy P_labels.npy P_faces.txt P_islands.json/.txt
            --min-faces counts triangles, not vertices: a seam cap with 2
            triangles needs --min-faces 1 or 2, not 3
  grow    --prefix P --seeds 15,16,... [--epsilon 0.005] [--out grow.json]
          → absorbs every component whose vertices all coincide with the set
            (bbox containment is NOT used: barrel rings live inside the legs'
            bounding box but nowhere near their vertices)
  emit-obj --prefix P --out-obj islands.obj [--min-faces 4]
          → one OBJ object per component, for per-part visual review
            (Blender splits objects on `o`, so ids live in the object name;
            each object's `f` lines follow its `v` block while indices stay
            global 1-based, as the OBJ format requires)
  params  --prefix P --mesh meshName (--islands 1,2,3 | --grow-file grow.json)
          (--collapse [--speck 0.0004] | --no-collapse | --translate dx,dy,dz)
          --out-dir D
          → D/params.json + patched_positions.bin + official_positions.bin for
            gr2_vertex_patch (topology/weights/UVs/normals untouched)
            --no-collapse writes an identity patch; with --obb-binding it
            refreshes only the binding OBB

Island ids are stable across the two culverin models only because their cannon
meshes are byte-identical; verify with `census` on each model, never assume.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gr2_obj_io import read_groups  # noqa: E402

SPECK_SHAPE = np.array([[1.0, 1.0, 0.0], [-1.0, 1.0, 0.0], [1.0, -1.0, 0.0]])


def parse_int_list(text: str, what: str) -> list[int]:
    try:
        return [int(item) for item in text.split(",") if item.strip()]
    except ValueError as exc:
        raise SystemExit(f"{what} must be a comma-separated list of integers: {text!r}") from exc


def components(verts: np.ndarray, faces: list[tuple[int, int, int]]):
    """Return (labels per vertex, {label: vertex indices}) with file-order numbering."""
    parent = list(range(len(verts)))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for a, b, c in faces:
        for x, y in ((a, b), (b, c)):
            rx, ry = find(x), find(y)
            if rx != ry:
                parent[ry] = rx

    labels = np.full(len(verts), -1, dtype=np.int64)
    seen: dict[int, int] = {}
    for v in sorted({x for tri in faces for x in tri}):
        r = find(v)
        if r not in seen:
            seen[r] = len(seen)
        labels[v] = seen[r]
    groups: dict[int, list[int]] = {}
    for v, lab in enumerate(labels):
        if lab >= 0:
            groups.setdefault(int(lab), []).append(v)
    return labels, groups


def cmd_census(args: argparse.Namespace) -> None:
    if args.min_faces < 0:
        raise SystemExit("--min-faces counts triangles and cannot be negative")
    groups = read_groups(args.obj)
    if args.group not in groups:
        raise SystemExit(f"no group {args.group!r}; have {sorted(groups)}")
    g = groups[args.group]
    labels, comps = components(g.verts, g.faces)
    face_counts = {lab: 0 for lab in comps}
    for tri in g.faces:
        face_counts[int(labels[tri[0]])] += 1
    islands = []
    for lab, idx in sorted(comps.items()):
        nf = face_counts[lab]
        if nf < args.min_faces:
            continue
        pts = g.verts[idx]
        islands.append({
            "island": lab, "faces": nf, "verts": len(idx),
            "min": [round(float(x), 4) for x in pts.min(0)],
            "max": [round(float(x), 4) for x in pts.max(0)],
            "size": [round(float(x), 4) for x in (pts.max(0) - pts.min(0))],
            "centroid": [round(float(x), 4) for x in pts.mean(0)],
        })
    p = Path(args.out_prefix)
    p.parent.mkdir(parents=True, exist_ok=True)
    np.save(str(p) + "_verts.npy", g.verts)
    np.save(str(p) + "_labels.npy", labels)
    Path(str(p) + "_faces.txt").write_text(
        "\n".join(" ".join(str(i) for i in tri) for tri in g.faces), encoding="utf-8")
    Path(str(p) + "_islands.json").write_text(
        json.dumps({"group": args.group, "obj": str(args.obj), "islands": islands}, indent=1),
        encoding="utf-8")
    lines = [f"group={args.group} verts={len(g.verts)} faces={len(g.faces)} components={len(islands)}"]
    for s in sorted(islands, key=lambda x: -x["faces"]):
        lines.append(f"island {s['island']:3d} faces={s['faces']:5d} verts={s['verts']:4d} "
                     f"size={s['size']} c={s['centroid']}")
    Path(str(p) + "_islands.txt").write_text("\n".join(lines), encoding="utf-8")
    print(f"{p}_islands.json: {len(islands)} components over {len(g.verts)} verts "
          f"(min-faces {args.min_faces}); {sum(i['verts'] for i in islands)} referenced")


def cmd_grow(args: argparse.Namespace) -> None:
    if not math.isfinite(args.epsilon) or args.epsilon < 0:
        raise SystemExit(f"--epsilon must be finite and non-negative, got {args.epsilon}")
    verts = np.load(str(args.prefix) + "_verts.npy")
    labels = np.load(str(args.prefix) + "_labels.npy")
    ids = [int(x) for x in np.unique(labels) if x >= 0]
    comp = {int(i): verts[labels == i] for i in ids}
    seeds = set(parse_int_list(args.seeds, "--seeds"))
    if not seeds:
        raise SystemExit("--seeds is empty")
    missing = seeds - set(ids)
    if missing:
        raise SystemExit(f"seed islands absent: {sorted(missing)}")

    def max_dist(points: np.ndarray, pool: np.ndarray) -> float:
        return float(np.linalg.norm(points[:, None, :] - pool[None, :, :], axis=2).min(axis=1).max())

    pool = np.vstack([comp[i] for i in sorted(seeds)])
    chosen, added = set(seeds), []
    changed = True
    while changed:
        changed = False
        for i in ids:
            if i in chosen:
                continue
            if max_dist(comp[i], pool) <= args.epsilon:
                chosen.add(i)
                added.append(i)
                pool = np.vstack([pool, comp[i]])
                changed = True
    out = {
        "prefix": str(args.prefix), "epsilon": args.epsilon,
        "seed_islands": sorted(seeds), "added_islands": added,
        "final_islands": sorted(chosen),
        "vertices_covered": int(np.isin(labels, list(chosen)).sum()),
        "per_island": [{"island": i, "verts": int(len(comp[i])),
                        "min": [round(float(x), 4) for x in comp[i].min(0)],
                        "max": [round(float(x), 4) for x in comp[i].max(0)]}
                       for i in sorted(chosen)],
    }
    text = json.dumps(out, indent=1)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(f"seeds={len(seeds)} absorbed={len(added)} final={len(chosen)} "
          f"verts={out['vertices_covered']} (epsilon {args.epsilon})")
    print("absorbed:", added or "nothing (seed set was already closed)")


def cmd_params(args: argparse.Namespace) -> None:
    if args.translate and args.collapse is not None:
        raise SystemExit("--translate cannot be combined with --collapse/--no-collapse")
    verts = np.load(str(args.prefix) + "_verts.npy")
    labels = np.load(str(args.prefix) + "_labels.npy")
    if args.grow_file:
        try:
            payload = json.loads(Path(args.grow_file).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise SystemExit(f"cannot read --grow-file {args.grow_file}: {exc}") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("final_islands"), list):
            raise SystemExit(f"--grow-file {args.grow_file}: expected an object with a final_islands list")
        raw_targets = payload["final_islands"]
        if any(isinstance(value, bool) or not isinstance(value, int) for value in raw_targets):
            raise SystemExit(f"--grow-file {args.grow_file}: final_islands must contain integers")
        targets = list(raw_targets)
    else:
        targets = parse_int_list(args.islands, "--islands")
    if not targets:
        raise SystemExit("no islands selected (pass --islands or --grow-file)")
    targets = list(dict.fromkeys(targets))
    known = {int(x) for x in np.unique(labels) if x >= 0}
    unknown = [isl for isl in targets if isl not in known]
    if unknown:
        raise SystemExit(f"island(s) {unknown} are not referenced components; have {sorted(known)}")

    patched = verts.copy()
    detail = []
    if args.translate:
        try:
            shift = np.array([float(x) for x in args.translate.split(",")], dtype=np.float64)
        except ValueError as exc:
            raise SystemExit(f"--translate wants dx,dy,dz: {args.translate!r}") from exc
        if shift.shape != (3,):
            raise SystemExit("--translate wants dx,dy,dz")
        if not np.isfinite(shift).all():
            raise SystemExit("--translate components must be finite")
        for isl in targets:
            sel = labels == isl
            patched[sel] = verts[sel] + shift
            detail.append({"island": isl, "verts": int(sel.sum()), "shift": shift.tolist()})
        mode = f"translate {shift.tolist()}"
    elif args.collapse is False:
        mode = "no vertex edit (collapse disabled)"
    else:
        if not math.isfinite(args.speck) or args.speck < 0:
            raise SystemExit(f"--speck must be finite and non-negative, got {args.speck}")
        for isl in targets:
            sel = labels == isl
            idx = np.flatnonzero(sel)
            if idx.size < 3:
                raise SystemExit(f"island {isl} has {idx.size} verts — collapse needs >=3")
            centroid = verts[idx].mean(axis=0)
            patched[idx] = centroid
            patched[idx[:3]] = centroid + args.speck * SPECK_SHAPE
            detail.append({"island": isl, "verts": int(idx.size),
                           "centroid": [round(float(x), 4) for x in centroid],
                           "extent": [round(float(x), 4) for x in
                                      (verts[idx].max(0) - verts[idx].min(0))]})
        mode = f"collapse to {args.speck} speck"

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    obb = []
    if args.obb_binding:
        obb = [{"bone_name": args.obb_binding,
                "obb_min": [float(x) for x in patched.min(0)],
                "obb_max": [float(x) for x in patched.max(0)]}]
    (out / "params.json").write_text(json.dumps({
        "mesh": args.mesh, "vertex_count": int(len(verts)),
        "bone_edits": [], "inverse_world_updates": [], "obb_updates": obb}, indent=1),
        encoding="utf-8")
    np.asarray(patched, dtype="<f4").tofile(out / "patched_positions.bin")
    np.asarray(verts, dtype="<f4").tofile(out / "official_positions.bin")

    report = {
        "mesh": args.mesh, "mode": mode, "prefix": str(args.prefix),
        "islands": targets, "island_detail": detail,
        "vertices_moved": int((np.abs(patched - verts).max(axis=1) > 1e-6).sum()),
        "bounds_official": [[round(float(x), 4) for x in verts.min(0)],
                            [round(float(x), 4) for x in verts.max(0)]],
        "bounds_patched": [[round(float(x), 4) for x in patched.min(0)],
                           [round(float(x), 4) for x in patched.max(0)]],
    }
    (out / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps({k: report[k] for k in
                      ("mesh", "mode", "islands", "vertices_moved", "bounds_patched")}, indent=1))


def cmd_emit_obj(args: argparse.Namespace) -> None:
    """Write one OBJ whose objects are connected components (per-part review render).

    Blender's importer splits objects on `o`, not `g`, so the emitted file uses `o`
    per island; a reviewer can then hide/colour one component at a time.
    """
    if args.min_faces < 0:
        raise SystemExit("--min-faces counts triangles and cannot be negative")
    verts = np.load(str(args.prefix) + "_verts.npy")
    labels = np.load(str(args.prefix) + "_labels.npy")
    faces = [tuple(int(x) for x in line.split())
             for line in Path(str(args.prefix) + "_faces.txt").read_text().splitlines() if line.strip()]
    counts: dict[int, int] = {}
    for tri in faces:
        counts[int(labels[tri[0]])] = counts.get(int(labels[tri[0]]), 0) + 1
    big = sorted((i for i in counts if counts[i] >= args.min_faces), key=lambda i: -counts[i])
    key_of_label = {
        lab: (f"isl{big.index(lab):02d}" if lab in big else "misc")
        for lab in {int(value) for value in labels}
    }

    lines: list[str] = ["# per-component export (gr2_part_edit emit-obj)"]
    by_key: dict[str, list[int]] = {}
    for v, lab in enumerate(labels):
        by_key.setdefault(key_of_label[int(lab)], []).append(v)
    faces_by_key: dict[str, list[tuple[int, int, int]]] = {}
    for tri in faces:
        faces_by_key.setdefault(key_of_label[int(labels[tri[0]])], []).append(tri)
    remap: dict[str, dict[int, int]] = {}
    offset = 0
    for key in sorted(by_key):
        remap[key] = {v: offset + index + 1 for index, v in enumerate(by_key[key])}
        offset += len(by_key[key])
    moved = 0
    for key in sorted(by_key):
        lines.append(f"o {key}")
        for v in by_key[key]:
            lines.append("v %.6f %.6f %.6f" % tuple(verts[v]))
        for tri in faces_by_key.get(key, []):
            lines.append("f " + " ".join(str(remap[key][i]) for i in tri))
            moved += 1
    dst = Path(args.out_obj)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text("\n".join(lines) + "\n", encoding="utf-8")
    mapping = {key_of_label[i]: {"island": i, "faces": counts[i]} for i in big}
    Path(str(dst) + ".map.json").write_text(json.dumps(mapping, indent=1), encoding="utf-8")
    print(f"wrote {dst}: objects={len(by_key)} faces={moved} islands_kept={len(big)} "
          f"(merge-under {args.min_faces} faces -> misc)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("census")
    c.add_argument("--obj", required=True)
    c.add_argument("--group", required=True)
    c.add_argument("--out-prefix", required=True)
    c.add_argument("--min-faces", type=int, default=1,
                   help="minimum triangles per component (faces, not vertices); seam caps can have 2")
    c.set_defaults(func=cmd_census)

    g = sub.add_parser("grow")
    g.add_argument("--prefix", required=True)
    g.add_argument("--seeds", required=True)
    g.add_argument("--epsilon", type=float, default=0.005)
    g.add_argument("--out", default="")
    g.set_defaults(func=cmd_grow)

    e = sub.add_parser("emit-obj")
    e.add_argument("--prefix", required=True)
    e.add_argument("--out-obj", required=True)
    e.add_argument("--min-faces", type=int, default=4,
                   help="components smaller than this merge into one 'misc' object")
    e.set_defaults(func=cmd_emit_obj)

    q = sub.add_parser("params")
    q.add_argument("--prefix", required=True)
    q.add_argument("--mesh", required=True)
    q.add_argument("--islands", default="")
    q.add_argument("--grow-file", default="")
    mode = q.add_mutually_exclusive_group()
    mode.add_argument("--collapse", action="store_true", default=None,
                      help="collapse selected islands to a speck (default when no mode flag is given)")
    mode.add_argument("--no-collapse", action="store_false", dest="collapse",
                      help="write an identity patch; with --obb-binding this refreshes only the OBB")
    mode.add_argument("--translate", default="", help="dx,dy,dz instead of collapsing")
    q.add_argument("--speck", type=float, default=0.0004)
    q.add_argument("--obb-binding", default="", help="shift this mesh-local binding's OBB too")
    q.add_argument("--out-dir", required=True)
    q.set_defaults(func=cmd_params)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
