"""Run the DCC queue against a synthetic local child process on Windows."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "tools" / "run_dcc_queued.ps1"
POWERSHELL = shutil.which("powershell") or shutil.which("powershell.exe") or shutil.which("pwsh")


@pytest.mark.skipif(os.name != "nt" or POWERSHELL is None, reason="Windows PowerShell is required")
def test_dcc_queue_completes_synthetic_job(tmp_path):
    busy = subprocess.run(
        [POWERSHELL, "-NoProfile", "-Command",
         "$p = @(Get-Process -Name blender,3dsmax -ErrorAction SilentlyContinue); $p.Count"],
        capture_output=True, text=True, timeout=15, check=False,
    )
    if busy.stdout.strip() not in ("", "0"):
        pytest.skip("A real Blender or 3ds Max process is using the DCC queue")

    job_file = tmp_path / "job.json"
    log_file = tmp_path / "child.log"
    job = {
        "cwd": str(tmp_path),
        "label": "synthetic-public-test",
        "program": sys.executable,
        "arguments": [
            "-c",
            "from pathlib import Path; Path('job.done').write_text('ok', encoding='utf-8'); print('DCC_QUEUE_OK')",
        ],
        "log": str(log_file),
    }
    job_file.write_text(json.dumps(job), encoding="utf-8")
    proc = subprocess.run(
        [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
         "-JobFile", str(job_file), "-QueueTimeoutSeconds", "20"],
        capture_output=True, text=True, timeout=35, check=False,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    assert "DCC_QUEUE_OK" in proc.stdout
    assert (tmp_path / "job.done").read_text(encoding="utf-8") == "ok"
    assert "DCC_QUEUE_OK" in log_file.read_text(encoding="utf-8")

    records = list((tmp_path / "artifacts" / "reports" / "dcc_queue").glob("*.json"))
    assert len(records) == 1
    record = json.loads(records[0].read_text(encoding="utf-8"))
    assert record["state"] == "completed"
    assert record["exit_code"] == 0
