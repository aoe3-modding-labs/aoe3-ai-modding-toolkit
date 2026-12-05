#!/usr/bin/env python3
"""Compare per-vertex skinning semantics between two GR2 files.

Every influence with w>0 is resolved to a bone name through each file's own
binding table. The resolved (bone, weight) multisets are compared vertex by
vertex, so equal numeric indices cannot hide different bone assignments.

The canonical granny_weight_dump_dotnet executable is used by default. Set
GRANNY_WEIGHT_DUMP or pass --weight-dump to select an explicit compatible tool.

Usage:
    python scripts/tools/skin_semantics_compare.py <candidate.gr2> <reference.gr2>
        --map "candMesh1=refMesh1;candMesh2=refMesh2;..." [--report out.json]
        [--weight-dump path/to/granny_weight_dump_dotnet.exe]

Exit code 0 = every mapped mesh semantically equal, 1 = mismatch, 2 = usage/tool error.
"""
import argparse
import csv
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CANONICAL_WEIGHT_DUMP = (
    REPO_ROOT / "scripts" / "tools" / "granny_weight_dump_dotnet" /
    "bin" / "Release" / "net8.0" / "win-x86" / "publish" / "granny_weight_dump_dotnet.exe"
)
WEIGHT_DUMP = CANONICAL_WEIGHT_DUMP


def resolve_weight_dump(explicit: Path | None = None) -> Path:
    if explicit is not None:
        return explicit
    configured = os.environ.get("GRANNY_WEIGHT_DUMP")
    return Path(configured) if configured else WEIGHT_DUMP


def run_dump(gr2: Path, out_dir: Path, weight_dump: Path | None = None) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    tool = resolve_weight_dump(weight_dump)
    proc = subprocess.run([str(tool), str(gr2), str(out_dir)],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"weight dump failed for {gr2}: {proc.stdout[-500:]} {proc.stderr[-500:]}")
    return json.loads((out_dir / "weight_dump_report.json").read_text(encoding="utf-8-sig"))


def load_weights(csv_path: Path) -> list[list[tuple[int, int]]]:
    """Per vertex, list of (binding_index, weight) for w>0 slots."""
    rows = []
    with open(csv_path, newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            infl = []
            for s in range(4):
                w = int(row[f"w{s}"])
                if w > 0:
                    infl.append((int(row[f"i{s}"]), w))
            rows.append(infl)
    return rows


def resolve(rows, binding_bones) -> list[list[tuple[str, int]]]:
    out = []
    for infl in rows:
        out.append(sorted((binding_bones[i], w) for i, w in infl))
    return out


def compare_mesh(cand_dir: Path, ref_dir: Path, cand_mesh: str, ref_mesh: str,
                 cand_report: dict, ref_report: dict) -> dict:
    cand_meta = next(m for m in cand_report["meshes"] if m["name"] == cand_mesh)
    ref_meta = next(m for m in ref_report["meshes"] if m["name"] == ref_mesh)
    result = {
        "candidate_mesh": cand_mesh,
        "reference_mesh": ref_mesh,
        "candidate_vertices": cand_meta["vertex_count"],
        "reference_vertices": ref_meta["vertex_count"],
        "candidate_binding_bones": cand_meta["binding_bones"],
        "reference_binding_bones": ref_meta["binding_bones"],
        "slot_mapping": [
            {"index": i, "candidate": c,
             "reference": r["binding_bones"][i] if i < len(r["binding_bones"]) else None}
            for i, c in enumerate(cand_meta["binding_bones"])
            for r in [ref_meta]
        ],
        "mismatched_vertices": 0,
        "first_mismatches": [],
        "passed": False,
    }
    if cand_meta["vertex_count"] != ref_meta["vertex_count"]:
        result["first_mismatches"].append(
            {"error": f"vertex count differs: {cand_meta['vertex_count']} vs {ref_meta['vertex_count']}"})
        return result

    cand_rows = resolve(load_weights(cand_dir / f"{cand_mesh}_weights.csv"), cand_meta["binding_bones"])
    ref_rows = resolve(load_weights(ref_dir / f"{ref_mesh}_weights.csv"), ref_meta["binding_bones"])
    mismatches = []
    for v, (c, r) in enumerate(zip(cand_rows, ref_rows), start=1):
        if c != r:
            mismatches.append({"vertex": v, "candidate": c, "reference": r})
    result["mismatched_vertices"] = len(mismatches)
    result["first_mismatches"] = mismatches[:10]
    result["passed"] = not mismatches
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("candidate", type=Path)
    ap.add_argument("reference", type=Path)
    ap.add_argument("--map", required=True, dest="mesh_map",
                    help='semicolon list "candMesh=refMesh;..."')
    ap.add_argument("--report", type=Path)
    ap.add_argument("--weight-dump", type=Path,
                    help="compatible weight-dump executable (overrides GRANNY_WEIGHT_DUMP)")
    args = ap.parse_args()

    weight_dump = resolve_weight_dump(args.weight_dump)
    if not weight_dump.is_file():
        print(f"missing tool: {weight_dump}", file=sys.stderr)
        return 2
    pairs = []
    for item in args.mesh_map.split(";"):
        item = item.strip()
        if item:
            c, _, r = item.partition("=")
            pairs.append((c.strip(), r.strip()))
    if not pairs:
        print("empty --map", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory(prefix="skinsem_") as tmp:
        tmp = Path(tmp)
        cand_report = run_dump(args.candidate, tmp / "cand", weight_dump)
        ref_report = run_dump(args.reference, tmp / "ref", weight_dump)
        meshes = [compare_mesh(tmp / "cand", tmp / "ref", c, r, cand_report, ref_report)
                  for c, r in pairs]

    report = {
        "candidate": str(args.candidate),
        "reference": str(args.reference),
        "meshes": meshes,
        "passed": all(m["passed"] for m in meshes),
    }
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(text, encoding="utf-8")
    print(text)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
