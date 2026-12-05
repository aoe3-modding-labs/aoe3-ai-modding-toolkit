"""Donor audit for the building-donor route (docs/WORKFLOWS_ZH.md).

Scores an official building as a potential donor BEFORE any work starts, so
"uncertainty never becomes fact" applies to donor selection too: every item
is measured from the unpacked official tree, never assumed from filenames
alone.

Verdicts:
  full_host            skeleton + damaged GR2 + parseable HKT physics +
                       deathanim + at least one construction stage + complete
                       material/texture graph — inherit skeleton/physics/
                       animation wholesale (goryeo_martial_hall route)
  geometry_donor_only  usable meshes/textures but physics or animation
                       missing — contributes geometry and textures ONLY;
                       skeleton/HKT/animation must come from a single host
  insufficient         main GR2 unreadable or absent

Rule encoded here (martial-hall lesson): anything that shows up in the
skeleton, the HKT, or animation curves must have exactly ONE source;
anything that shows up only in vertices and textures may have many.

Usage:
  donor_audit.py <official_stem> [--art-root DIR] [--report out.json]

The official Art directory must be supplied with --art-root or the
AOE3_OFFICIAL_UNPACK environment variable; there is no machine-specific default.

Example:
  donor_audit.py japan_dojo_age2 --art-root /path/to/official/Art
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/tools"))

SKELETON_TOOL = ROOT / "scripts/tools/granny_mesh_contract_dump_dotnet/publish/granny_mesh_contract_dump_dotnet.exe"
BOUNDS_TOOL = ROOT / "scripts/tools/granny_mesh_bounds_dotnet/bin/Release/net8.0/win-x86/publish/granny_mesh_bounds_dotnet.exe"


def run_json(cmd: list[str]):
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode != 0:
        raise RuntimeError(f"tool failed ({result.returncode}): {Path(cmd[0]).name}")
    return json.loads(result.stdout)


def skeleton_bone_count(gr2: Path, workdir: Path) -> int | None:
    if not SKELETON_TOOL.is_file():
        return None
    out = workdir / ".donor_audit_skeleton.json"
    try:
        result = subprocess.run([str(SKELETON_TOOL), str(gr2), str(out), "--skeleton-only"],
                                capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        if result.returncode != 0 or not out.exists():
            return None
        data = json.loads(out.read_text(encoding="utf-8-sig"))
        skeletons = data.get("skeletons") or []
        if not skeletons:
            return 0
        return len(skeletons[0].get("bones") or skeletons[0].get("reported_bones") or [])
    finally:
        out.unlink(missing_ok=True)


def mesh_summary(gr2: Path) -> dict | None:
    if not BOUNDS_TOOL.is_file():
        return None
    meshes = run_json([str(BOUNDS_TOOL), str(gr2)])[0]["meshes"]
    real = [m for m in meshes if m["vertex_count"] > 0]
    return {"meshes": len(real), "vertices": sum(m["vertex_count"] for m in real)}


def audit(stem: str, art_root: Path) -> dict:
    findings: dict = {"stem": stem, "art_root": str(art_root)}
    hits = sorted(art_root.rglob(f"{stem}.gr2")) if art_root.is_dir() else []
    if not hits:
        return {**findings, "verdict": "insufficient", "missing": ["main gr2 not found under art-root"]}
    base = hits[0].parent
    findings["donor_dir"] = str(base)

    def sibling(*suffixes: str) -> Path | None:
        for s in suffixes:
            p = base / f"{stem}{s}"
            if p.is_file():
                return p
        return None

    # main model
    main = hits[0]
    findings["main_gr2"] = str(main)
    findings["bone_count"] = skeleton_bone_count(main, base)
    findings["main_meshes"] = mesh_summary(main)

    # damaged state + Havok physics
    damaged = sibling("_damaged.gr2", "_damage.gr2", "_damag.gr2")
    findings["damaged_gr2"] = str(damaged) if damaged else None
    hkt = sibling("_damaged.hkt", "_damage.hkt", "_damag.hkt", ".hkt")
    physics: dict = {"hkt": str(hkt) if hkt else None, "parseable": False, "rigid_bodies": 0}
    if hkt:
        try:
            from havok_tagfile import Tagfile
            counts = Tagfile(hkt).report()["counts"]
            physics["parseable"] = True
            physics["rigid_bodies"] = sum(v for k, v in counts.items() if "RigidBody" in k)
        except Exception as exc:  # noqa: BLE001
            physics["error"] = str(exc)
    findings["physics"] = physics

    # death + construction states
    deathanim = sibling("_deathanim.gr2", "_deathanime.gr2")
    deathmodel = sibling("_deathmodel.gr2", "_death.gr2")
    findings["deathanim_gr2"] = str(deathanim) if deathanim else None
    findings["deathmodel_gr2"] = str(deathmodel) if deathmodel else None
    con_stages = sorted(p.name for p in base.glob(f"{stem}._con_stage*.gr2")) + \
                 sorted(p.name for p in base.glob(f"{stem}_con*.gr2")) + \
                 sorted(p.name for p in base.glob(f"{stem}_age*_con*.gr2"))
    findings["construction_stages"] = sorted(set(con_stages))

    # material graph + texture resolution (official tree is the base game here)
    material = sibling(".material")
    mat: dict = {"material": str(material) if material else None, "submaterials": [], "textures_missing": []}
    if material:
        try:
            root_el = ET.parse(material).getroot()
            mat["submaterials"] = sorted(e.get("name") for e in root_el.iter("submaterial") if e.get("name"))
            try:
                donor_prefix = str(base.relative_to(art_root)).lower()
            except ValueError:
                donor_prefix = ""
            missing, external_unverified = [], []
            for tex in root_el.iter("texture"):
                override = tex.get("override")
                if not override:
                    continue
                rel = override.replace("/", "\\")
                resolved = ((art_root / (rel + ".ddt")).is_file() or (art_root / rel).is_file()
                            or (base / (rel + ".ddt")).is_file() or (base / rel).is_file())
                if resolved:
                    continue
                # Refs outside the donor's own subtree belong to other base-game
                # archives; when the unpack tree lacks them they are UNVERIFIABLE,
                # not a donor defect (gate T1.9: base-game files are not ours to lock).
                if donor_prefix and rel.lower().startswith(donor_prefix):
                    missing.append(override)
                else:
                    external_unverified.append(override)
            mat["textures_missing"] = sorted(missing)
            mat["external_textures_unverified"] = sorted(external_unverified)
        except ET.ParseError as exc:
            mat["parse_error"] = str(exc)
    findings["material_graph"] = mat

    findings["dmg"] = sibling(".dmg") is not None
    findings["xml"] = sibling(".xml") is not None

    missing = []
    if findings["bone_count"] in (None, 0):
        missing.append("skeleton")
    if not damaged:
        missing.append("damaged.gr2")
    if not physics["parseable"]:
        missing.append("damaged.hkt (unparseable or absent)")
    if not deathanim:
        missing.append("deathanim.gr2")
    if not findings["construction_stages"]:
        missing.append("construction stage gr2")
    if not mat["submaterials"] or mat["textures_missing"]:
        missing.append("material graph / textures")

    if findings["bone_count"] and not missing:
        verdict = "full_host"
    elif findings["bone_count"] and findings["main_meshes"]:
        verdict = "geometry_donor_only"
    else:
        verdict = "insufficient"
    findings["verdict"] = verdict
    findings["missing_for_full_host"] = missing
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit an official building as a donor for the building-donor route.")
    parser.add_argument("stem", help="official file stem, e.g. japan_dojo_age2")
    parser.add_argument(
        "--art-root",
        metavar="DIR",
        default=os.environ.get("AOE3_OFFICIAL_UNPACK"),
        help="unpacked official Art directory (or set AOE3_OFFICIAL_UNPACK)",
    )
    parser.add_argument("--report")
    args = parser.parse_args()
    if not args.art_root:
        parser.error("official Art root is required; pass --art-root DIR or set AOE3_OFFICIAL_UNPACK")

    findings = audit(args.stem, Path(args.art_root))
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(json.dumps(findings, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"verdict: {findings['verdict']}")
    if findings.get("donor_dir"):
        print(f"donor dir: {findings['donor_dir']}")
        print(f"bones: {findings['bone_count']}  meshes: {findings.get('main_meshes')}")
        print(f"physics: parseable={findings['physics']['parseable']} rigid_bodies={findings['physics']['rigid_bodies']}")
        print(f"states: damaged={bool(findings['damaged_gr2'])} deathanim={bool(findings['deathanim_gr2'])} "
              f"deathmodel={bool(findings['deathmodel_gr2'])} con={findings['construction_stages']}")
        print(f"materials: {findings['material_graph'].get('submaterials')} "
              f"missing_textures={len(findings['material_graph'].get('textures_missing', []))} "
              f"external_unverified={len(findings['material_graph'].get('external_textures_unverified', []))}")
    if findings.get("missing_for_full_host"):
        print("missing for full_host:", ", ".join(findings["missing_for_full_host"]))
    return 0 if findings["verdict"] == "full_host" else 1


if __name__ == "__main__":
    sys.exit(main())
