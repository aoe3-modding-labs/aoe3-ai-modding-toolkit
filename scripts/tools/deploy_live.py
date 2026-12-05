"""Unified live-mod deploy entry — the ONLY sanctioned way to write into a
live mod. The gate check is built into THIS entry (not per-asset scripts),
so it cannot be forgotten or skipped by any caller.

Rules enforced on every invocation:
1. explicit --mod-root, boundary check ("mods" in path), default dry-run
   (--apply required to write)
2. every .gr2 destination must have a contract whose `candidate` equals the
   destination path -> the gate runs on the SOURCE artifact right now
   (no stale-report games; PASS required)
3. a .gr2 with no contract is allowed ONLY as an official byte-copy
   (source sha256 in the official fleet index); anything else is a
   known_unknown and REFUSED
4. a .ddt destination with a contract must PASS the DDT content gate right now
   (alpha mask vs template, white budget, noise ceiling, container params);
   official byte-copies deploy free; no-contract DDTs warn (refuse with
   --strict-ddt); other non-GR2 files deploy under discipline only
5. a .gr2 whose contract lacks all material fields (material_xml /
   materials_expected / materials_allowed / material_shaders_allowed) leaves
   the 材质双轨 family unchecked: warn by default, refuse with --strict-material
6. every .xml destination runs animfile_predeploy_gate (well-formed XML; for
   <animfile>: pure CRLF, ref resolution, defined components/submodels/attachments);
   every .material destination must be well-formed <material> XML with pure CRLF
7. exact-file backup before overwrite + SHA-256 readback after copy

Usage:
  deploy_live.py --mod-root M [--apply] SRC=DST [SRC=DST ...]
  deploy_live.py --mod-root M [--apply] --manifest STAGE_MANIFEST.json
  deploy_live.py --mod-root M [--apply] --rollback-from PRIOR_DEPLOY_REPORT.json
    SRC: local artifact path; DST: mod-relative path (art/...)
    manifest: {"files": {relative_path: {"source": path, "sha256": hex}}}
    rollback: exact backups only; current live hashes must match the prior candidate
"""

from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GATE = ROOT / "scripts/tools/gr2_predeploy_gate.py"
ANIMFILE_GATE = ROOT / "scripts/tools/animfile_predeploy_gate.py"
DDT_GATE = ROOT / "scripts/tools/ddt_predeploy_gate.py"
MATERIAL_CONTRACT_KEYS = ("material_xml", "materials_expected",
                          "materials_allowed", "material_shaders_allowed")
OFFICIAL_INDEX = ROOT / "artifacts/reports/fleet_scan/official_hash_index.json"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def norm(path: Path) -> str:
    return str(path).lower().replace("/", "\\")


def contract_map() -> dict[str, Path]:
    out: dict[str, Path] = {}
    for cpath in ROOT.glob("scripts/*/contracts/*.json"):
        try:
            c = json.loads(cpath.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError:
            continue
        cand = c.get("candidate")
        if cand:
            out[norm(Path(cand))] = cpath
    return out


def official_hashes() -> set[str]:
    if not OFFICIAL_INDEX.is_file():
        return set()
    return set(json.loads(OFFICIAL_INDEX.read_text(encoding="utf-8")).keys())


def load_manifest(path: str) -> tuple[list[str], dict[str, str]]:
    manifest_path = Path(path).resolve()
    data = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    files = data.get("files", data)
    if not isinstance(files, dict) or not files:
        raise RuntimeError("manifest must contain a non-empty files mapping")
    pairs: list[str] = []
    expected: dict[str, str] = {}
    for rel, item in files.items():
        rel_path = Path(rel)
        if rel_path.is_absolute() or ".." in rel_path.parts:
            raise RuntimeError(f"manifest destination must be mod-relative: {rel}")
        if not isinstance(item, dict):
            raise RuntimeError(f"manifest entry must contain source and sha256: {rel}")
        src_s, digest = item.get("source"), item.get("sha256")
        if not src_s or not digest:
            raise RuntimeError(f"manifest entry must contain source and sha256: {rel}")
        src = Path(src_s)
        if not src.is_absolute():
            src = manifest_path.parent / src
        src = src.resolve()
        digest = str(digest).upper()
        if len(digest) != 64 or any(c not in "0123456789ABCDEF" for c in digest):
            raise RuntimeError(f"invalid manifest sha256 for {rel}")
        pairs.append(f"{src}={rel_path.as_posix()}")
        expected[str(src).lower()] = digest
    return pairs, expected


def gate_check(gate: Path, src: Path, contract: Path, workdir: Path) -> tuple[bool, list[str], list[str]]:
    report_path = workdir / f"gate_{src.stem}.json"
    out = subprocess.run(
        [sys.executable, str(gate), str(src), "--contract", str(contract), "--report", str(report_path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    try:
        report = json.loads(out.stdout)
        failed = [k for k, v in report["checks"].items() if not v]
        return bool(report["passed"]), failed, report.get("notes", [])
    except json.JSONDecodeError:
        return False, ["GATE_ERROR"], [(out.stdout + out.stderr)[-400:]]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mod-root", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--strict-ddt", action="store_true",
                        help="refuse .ddt deploys that have no contract (default: warn only)")
    parser.add_argument("--strict-material", action="store_true",
                        help="refuse .gr2 deploys whose contract lacks material fields "
                             "(material_xml/materials_expected/materials_allowed/material_shaders_allowed); "
                             "default: warn only. 材质双轨 family hardening, 2026-09-13")
    parser.add_argument("--allow-animfile-issues", action="store_true",
                        help="downgrade animfile gate failures to warnings (default: refuse)")
    parser.add_argument("--no-animfile-bars", action="store_true",
                        help="skip the installed-game archive index when resolving animfile refs")
    parser.add_argument("--manifest", help="stage manifest: files -> {source, sha256}")
    parser.add_argument("--rollback-from", help="prior deploy_report.json; restore its exact backups without candidate gates")
    parser.add_argument("pairs", nargs="*", help="SRC=DST (DST mod-relative)")
    args = parser.parse_args()
    mod_root = Path(args.mod_root).resolve()
    if "mods" not in str(mod_root).lower():
        raise RuntimeError(f"boundary check failed: {mod_root}")
    manifest_hashes: dict[str, str] = {}
    if args.manifest:
        manifest_pairs, manifest_hashes = load_manifest(args.manifest)
        args.pairs.extend(manifest_pairs)
        print(f"MANIFEST {len(manifest_pairs)} file(s) from {Path(args.manifest).resolve()}")
    rollback_expected: dict[str, dict] = {}
    if args.rollback_from:
        if args.manifest or args.pairs:
            parser.error("--rollback-from cannot be combined with --manifest or SRC=DST pairs")
        report_path = Path(args.rollback_from).resolve()
        previous = json.loads(report_path.read_text(encoding="utf-8-sig"))
        if not previous.get("applied"):
            raise RuntimeError(f"rollback report was not applied: {report_path}")
        if Path(previous["mod_root"]).resolve() != mod_root:
            raise RuntimeError("rollback report mod root differs from --mod-root")
        backup_root = (ROOT / "artifacts/reports/deploy_live").resolve()
        for prior in previous.get("deployed", []):
            if not prior.get("backup"):
                # File did not exist before that deploy: nothing to restore. Report it so the
                # operator removes it explicitly (this tool never deletes live files).
                print(f"ROLLBACK-NO-BACKUP {prior['dst']} (newly created by prior deploy, sha256 {prior['sha256']}); remove manually")
                continue
            src = Path(prior["backup"]).resolve()
            if backup_root not in src.parents:
                raise RuntimeError(f"rollback source is outside deploy backups: {src}")
            dst = Path(prior["dst"]).resolve()
            if mod_root not in dst.parents:
                raise RuntimeError(f"rollback destination escapes mod root: {dst}")
            rollback_expected[norm(dst)] = {
                "candidate_sha256": prior["sha256"],
                "backup_sha256": sha256(src),
                "report": str(report_path),
            }
            args.pairs.append(f"{src}={dst.relative_to(mod_root).as_posix()}")
    if not args.pairs:
        parser.error("provide SRC=DST pairs, --manifest, or --rollback-from")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_root = ROOT / "artifacts/reports/deploy_live"
    report_root.mkdir(parents=True, exist_ok=True)
    for serial in range(1000):
        suffix = "" if serial == 0 else f"_{serial:02d}"
        workdir = report_root / f"{stamp}{suffix}"
        try:
            workdir.mkdir()
            break
        except FileExistsError:
            continue
    else:
        raise RuntimeError(f"could not allocate a unique deploy report directory under {report_root}")

    contracts = contract_map()
    official = official_hashes()
    operations = []
    refused = []
    destinations: set[Path] = set()

    for pair in args.pairs:
        if "=" not in pair:
            raise RuntimeError(f"bad pair (want SRC=DST): {pair}")
        src_s, dst_s = pair.split("=", 1)
        src = Path(src_s).resolve()
        dst = (mod_root / dst_s).resolve()
        if not src.is_file():
            raise FileNotFoundError(src)
        if mod_root not in dst.parents:
            raise RuntimeError(f"destination escapes mod root: {dst}")
        if dst in destinations:
            raise RuntimeError(f"duplicate destination: {dst_s}")
        destinations.add(dst)
        expected_hash = manifest_hashes.get(str(src).lower())
        if expected_hash and sha256(src) != expected_hash:
            raise RuntimeError(f"manifest source SHA-256 mismatch: {src}")
        suffix = dst.suffix.lower()
        op: dict = {"src": str(src), "dst": str(dst),
                    "kind": "gr2" if suffix == ".gr2" else "ddt" if suffix == ".ddt" else "other"}
        rollback = rollback_expected.get(norm(dst))
        if rollback is not None:
            if not dst.is_file() or sha256(dst) != rollback["candidate_sha256"]:
                raise RuntimeError(f"live file changed after the rollback report; refusing to overwrite: {dst}")
            op["rollback"] = rollback
            operations.append(op)
            print(f"ROLLBACK {dst.name}: exact backup from {Path(rollback['report']).parent.name}")
            continue
        if op["kind"] == "gr2":
            contract = contracts.get(norm(dst))
            if contract is not None:
                passed, failed, notes = gate_check(GATE, src, contract, workdir)
                op["gate"] = {"contract": str(contract), "passed": passed, "failed": failed}
                if not passed:
                    op["refuse_reason"] = f"gate FAIL: {failed}"
                    refused.append(op)
                    print(f"REFUSE {dst.name}: gate FAIL {failed} (contract {contract.parent.parent.name}/{contract.name})")
                    for n in notes[-3:]:
                        print(f"       note: {n[:160]}")
                    continue
                print(f"GATE PASS {dst.name} ({contract.parent.parent.name}/{contract.name})")
                # 材质双轨 hardening: a contract without any material field leaves
                # the whole family (extra entries / legacy shader / unresolved
                # bindings) unchecked — the probe-deployer bypass channel.
                try:
                    cdata = json.loads(contract.read_text(encoding="utf-8-sig"))
                except (OSError, ValueError):
                    cdata = {}
                if not any(k in cdata for k in MATERIAL_CONTRACT_KEYS):
                    msg = ("contract has no material fields -- material dual-track family checks off "
                           "(want one of: material_xml/materials_expected/materials_allowed/material_shaders_allowed)")
                    if args.strict_material:
                        op["refuse_reason"] = msg + " (--strict-material)"
                        refused.append(op)
                        print(f"REFUSE {dst.name}: {msg}")
                        continue
                    op["gate"]["material_fields"] = "absent"
                    print(f"       note: {msg}")
            elif sha256(src) in official:
                op["gate"] = {"official_byte_copy": True}
                print(f"OFFICIAL-COPY {dst.name} (hash in official index)")
            else:
                op["refuse_reason"] = "known_unknown: no contract and not an official byte-copy"
                refused.append(op)
                print(f"REFUSE {dst.name}: no contract, not an official byte-copy — write a contract first")
                continue
        elif suffix == ".xml":
            # A hand-written animfile is the one artifact class with no gate at all,
            # and it fails silently in the worst way: one mistyped closing tag or one
            # typo'd <file> path and the unit simply never renders.
            import importlib

            sys.path.insert(0, str(Path(__file__).resolve().parent))
            agate = importlib.import_module("animfile_predeploy_gate")
            candidate_root = next((p for p in src.parents if p.name == "stage"), None)
            report = agate.check(src, mod_root, use_bars=not args.no_animfile_bars,
                                 candidate_root=candidate_root)
            op["gate"] = {"animfile": report}
            if not report["passed"]:
                if args.allow_animfile_issues:
                    print(f"WARNING {dst.name}: animfile gate FAIL {list(report['checks'])} "
                          "— deploying anyway (--allow-animfile-issues)")
                else:
                    op["refuse_reason"] = f"animfile gate FAIL: {report['notes'][:2]}"
                    refused.append(op)
                    print(f"REFUSE {dst.name}: animfile gate FAIL {report['notes'][:2]}")
                    continue
            print(f"ANIMFILE GATE PASS {dst.name}")
        elif suffix == ".material":
            import importlib

            sys.path.insert(0, str(Path(__file__).resolve().parent))
            agate = importlib.import_module("animfile_predeploy_gate")
            report = agate.check_material(src)
            op["gate"] = {"material": report}
            if not report["passed"]:
                if args.allow_animfile_issues:
                    print(f"WARNING {dst.name}: material gate FAIL {list(report['checks'])} "
                          "— deploying anyway (--allow-animfile-issues)")
                else:
                    op["refuse_reason"] = f"material gate FAIL: {report['notes'][:2]}"
                    refused.append(op)
                    print(f"REFUSE {dst.name}: material gate FAIL {report['notes'][:2]}")
                    continue
            print(f"MATERIAL GATE PASS {dst.name}")
        elif op["kind"] == "ddt":
            # Content gate for textures: the GR2 gate only covers whether texture
            # refs resolve, not whether the texture content is broken (alpha
            # filled white, noise normal maps, bad container params).
            contract = contracts.get(norm(dst))
            if contract is not None:
                passed, failed, notes = gate_check(DDT_GATE, src, contract, workdir)
                op["gate"] = {"contract": str(contract), "passed": passed, "failed": failed, "gate": "ddt"}
                if not passed:
                    op["refuse_reason"] = f"ddt gate FAIL: {failed}"
                    refused.append(op)
                    print(f"REFUSE {dst.name}: ddt gate FAIL {failed} (contract {contract.parent.parent.name}/{contract.name})")
                    for n in notes[-3:]:
                        print(f"       note: {n[:160]}")
                    continue
                print(f"DDT GATE PASS {dst.name} ({contract.parent.parent.name}/{contract.name})")
            elif sha256(src) in official:
                op["gate"] = {"official_byte_copy": True}
                print(f"OFFICIAL-COPY {dst.name} (hash in official index)")
            elif args.strict_ddt:
                op["refuse_reason"] = "known_unknown: no ddt contract and not an official byte-copy"
                refused.append(op)
                print(f"REFUSE {dst.name}: no ddt contract (--strict-ddt) — write a contract first")
                continue
            else:
                op["gate"] = {"ungated": True}
                print(f"WARNING {dst.name}: no ddt contract — deploying ungated "
                      "(known_unknown; write a contract to enable the content gate)")
        operations.append(op)

    if refused:
        summary = {"stamp": stamp, "applied": False, "refused": refused, "deployed": []}
        (workdir / "deploy_report.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(f"\n{len(refused)} file(s) REFUSED; nothing was deployed. report: {workdir / 'deploy_report.json'}")
        return 1

    for op in operations:
        src, dst = Path(op["src"]), Path(op["dst"])
        backup = None
        if dst.exists():
            backup = workdir / "backup" / dst.relative_to(mod_root)
        print(f"{'APPLY' if args.apply else 'DRY'}: {src.name} -> {dst.relative_to(mod_root)}")
        if not args.apply:
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        if backup is not None:
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dst, backup)
            op["backup"] = str(backup)
        shutil.copy2(src, dst)
        if sha256(dst) != sha256(src):
            raise RuntimeError(f"SHA-256 readback mismatch: {dst}")
        op["sha256"] = sha256(dst)

    summary = {"stamp": stamp, "applied": bool(args.apply), "mod_root": str(mod_root),
               "deployed": operations, "refused": []}
    (workdir / "deploy_report.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\n{len(operations)} file(s) {'deployed' if args.apply else 'would deploy'}; report: {workdir / 'deploy_report.json'}")
    if args.apply:
        print(f"backup dir: {workdir / 'backup'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
