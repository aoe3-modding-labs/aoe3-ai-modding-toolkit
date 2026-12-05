"""Generic gate contract runner: run every contract in a directory.

Usage:
  run_gate_contracts.py <contracts_dir> [--report-dir DIR]

Each contract JSON must carry a "candidate" field (absolute path to the GR2).
Reports default to artifacts/reports/gate/<contracts_dir_name>/.
Exit code 0 iff all contracts pass.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GATE = ROOT / "scripts/tools/gr2_predeploy_gate.py"
DDT_GATE = ROOT / "scripts/tools/ddt_predeploy_gate.py"


def gate_for(contract: dict) -> Path:
    # Texture contracts deploy their own gate (explicit marker or .ddt candidate);
    # everything else is a GR2 contract.
    cand = str(contract.get("candidate", ""))
    if contract.get("gate") == "ddt" or cand.lower().endswith(".ddt"):
        return DDT_GATE
    return GATE


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("contracts_dir")
    parser.add_argument("--report-dir")
    args = parser.parse_args()
    contracts_dir = Path(args.contracts_dir)
    if not contracts_dir.is_absolute():
        contracts_dir = ROOT / contracts_dir
    report_dir = Path(args.report_dir) if args.report_dir else ROOT / f"artifacts/reports/gate/{contracts_dir.name}"
    report_dir.mkdir(parents=True, exist_ok=True)

    results = []
    for contract_path in sorted(contracts_dir.glob("*.json")):
        contract = json.loads(contract_path.read_text(encoding="utf-8-sig"))
        candidate = contract.get("candidate")
        if not candidate:
            results.append({"contract": contract_path.name, "passed": False, "failed": ["NO_CANDIDATE"]})
            continue
        report_path = report_dir / f"{contract_path.stem}.json"
        out = subprocess.run(
            [sys.executable, str(gate_for(contract)), candidate, "--contract", str(contract_path), "--report", str(report_path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        try:
            report = json.loads(out.stdout)
            failed = [k for k, v in report["checks"].items() if not v]
            results.append({"contract": contract_path.name, "passed": report["passed"], "failed": failed,
                            "notes": report.get("notes", [])})
        except json.JSONDecodeError:
            results.append({"contract": contract_path.name, "passed": False, "failed": ["GATE_ERROR"],
                            "stderr": (out.stdout + out.stderr)[-400:]})
    ok = all(r["passed"] for r in results)
    for r in results:
        mark = "PASS" if r["passed"] else "FAIL"
        detail = "" if r["passed"] else "  <- " + ",".join(r["failed"])
        print(f"{mark}  {r['contract']}{detail}")
        if "stderr" in r:
            print("   ", r["stderr"][:300])
    print(json.dumps({"all_passed": ok, "count": len(results)}))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
