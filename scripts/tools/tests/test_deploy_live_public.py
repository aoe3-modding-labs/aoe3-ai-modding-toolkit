"""Synthetic controlled-deployment tests for the public deploy tool."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[3]
SOURCE_DEPLOY = ROOT / "scripts" / "tools" / "deploy_live.py"
SOURCE_XML_GATE = ROOT / "scripts" / "tools" / "animfile_predeploy_gate.py"


class Sandbox(NamedTuple):
    repo: Path
    deploy: Path
    mod_root: Path


@pytest.fixture
def sandbox(tmp_path: Path) -> Sandbox:
    repo = tmp_path / "repo"
    tools = repo / "scripts" / "tools"
    tools.mkdir(parents=True)
    deploy = tools / SOURCE_DEPLOY.name
    shutil.copy2(SOURCE_DEPLOY, deploy)
    shutil.copy2(SOURCE_XML_GATE, tools / SOURCE_XML_GATE.name)
    mod_root = tmp_path / "mods" / "sandbox" / "controlled"
    mod_root.mkdir(parents=True)
    return Sandbox(repo, deploy, mod_root)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def run_deploy(sandbox: Sandbox, *args: str, apply: bool = False) -> subprocess.CompletedProcess:
    command = [
        sys.executable,
        str(sandbox.deploy),
        "--mod-root",
        str(sandbox.mod_root),
        "--no-animfile-bars",
    ]
    if apply:
        command.append("--apply")
    command.extend(args)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run(
        command,
        cwd=sandbox.repo,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def write_manifest(path: Path, files: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"files": files}), encoding="utf-8")
    return path


def read_report(result: subprocess.CompletedProcess) -> tuple[Path, dict]:
    matches = re.findall(r"(?m)report: (.+)$", result.stdout)
    assert matches, result.stdout + result.stderr
    path = Path(matches[-1].strip())
    return path, json.loads(path.read_text(encoding="utf-8"))


def assert_success(result: subprocess.CompletedProcess) -> None:
    assert result.returncode == 0, result.stdout + result.stderr


def test_manifest_dry_run_apply_backup_readback_and_rollback(sandbox: Sandbox) -> None:
    payloads = {
        "data/settings.xml": b"<protounits>\r\n  <unit>Example</unit>\r\n</protounits>\r\n",
        "art/textures/swatch.ddt": b"SYNTHETIC-DDT\x00\x01",
        "data/readme.txt": b"candidate text\n",
        "data/created.cfg": b"new file\n",
    }
    originals = {
        "data/settings.xml": b"old xml\r\n",
        "art/textures/swatch.ddt": b"old texture",
        "data/readme.txt": b"old text\n",
    }
    stage = sandbox.repo / "stage"
    entries = {}
    for rel, payload in payloads.items():
        source = stage / "payload" / rel
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(payload)
        entries[rel] = {
            "source": source.relative_to(stage).as_posix(),
            "sha256": sha256(source),
        }
    for rel, payload in originals.items():
        live = sandbox.mod_root / rel
        live.parent.mkdir(parents=True, exist_ok=True)
        live.write_bytes(payload)
    manifest = write_manifest(stage / "manifest.json", entries)

    dry = run_deploy(sandbox, "--manifest", str(manifest))
    assert_success(dry)
    dry_path, dry_report = read_report(dry)
    assert dry_report["applied"] is False
    assert len(dry_report["deployed"]) == len(payloads)
    assert not (dry_path.parent / "backup").exists()
    for rel, payload in originals.items():
        assert (sandbox.mod_root / rel).read_bytes() == payload
    assert not (sandbox.mod_root / "data/created.cfg").exists()

    applied = run_deploy(sandbox, "--manifest", str(manifest), apply=True)
    assert_success(applied)
    apply_path, apply_report = read_report(applied)
    assert apply_path.parent != dry_path.parent
    assert apply_report["applied"] is True
    operations = {
        Path(op["dst"]).relative_to(sandbox.mod_root).as_posix(): op
        for op in apply_report["deployed"]
    }
    assert set(operations) == set(payloads)
    for rel, payload in payloads.items():
        live = sandbox.mod_root / rel
        source = stage / "payload" / rel
        assert live.read_bytes() == payload
        assert operations[rel]["sha256"] == sha256(live) == sha256(source)
        if rel in originals:
            backup = Path(operations[rel]["backup"])
            assert backup == apply_path.parent / "backup" / rel
            assert backup.read_bytes() == originals[rel]
        else:
            assert "backup" not in operations[rel]

    rollback_dry = run_deploy(sandbox, "--rollback-from", str(apply_path))
    assert_success(rollback_dry)
    rollback_dry_path, rollback_dry_report = read_report(rollback_dry)
    assert rollback_dry_path.parent != apply_path.parent
    assert rollback_dry_report["applied"] is False
    for rel, payload in payloads.items():
        assert (sandbox.mod_root / rel).read_bytes() == payload

    rollback = run_deploy(sandbox, "--rollback-from", str(apply_path), apply=True)
    assert_success(rollback)
    rollback_path, rollback_report = read_report(rollback)
    assert rollback_path.parent not in {apply_path.parent, rollback_dry_path.parent}
    assert "ROLLBACK-NO-BACKUP" in rollback.stdout
    assert len(rollback_report["deployed"]) == len(originals)
    for rel, payload in originals.items():
        live = sandbox.mod_root / rel
        assert live.read_bytes() == payload
        operation = next(
            op for op in rollback_report["deployed"]
            if Path(op["dst"]) == live
        )
        assert operation["sha256"] == sha256(live)
        assert Path(operation["backup"]).read_bytes() == payloads[rel]
    assert (sandbox.mod_root / "data/created.cfg").read_bytes() == payloads["data/created.cfg"]

    changed = run_deploy(sandbox, "--rollback-from", str(apply_path), apply=True)
    assert changed.returncode != 0
    assert "live file changed after the rollback report" in changed.stderr
    for rel, payload in originals.items():
        assert (sandbox.mod_root / rel).read_bytes() == payload


def test_invalid_manifests_are_refused_without_writes(sandbox: Sandbox) -> None:
    stage = sandbox.repo / "stage"
    source = stage / "payload.txt"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"candidate")
    target = sandbox.mod_root / "art/invalid.txt"
    cases = [
        ("empty", {}, "non-empty files mapping"),
        ("missing", {"art/invalid.txt": {"source": "payload.txt"}}, "source and sha256"),
        (
            "digest",
            {"art/invalid.txt": {"source": "payload.txt", "sha256": "not-a-digest"}},
            "invalid manifest sha256",
        ),
    ]
    for name, files, marker in cases:
        manifest = write_manifest(stage / f"{name}.json", files)
        result = run_deploy(sandbox, "--manifest", str(manifest), apply=True)
        assert result.returncode != 0
        assert marker in result.stderr
        assert not target.exists()

    malformed = stage / "malformed.json"
    malformed.write_text("{not-json", encoding="utf-8")
    result = run_deploy(sandbox, "--manifest", str(malformed), apply=True)
    assert result.returncode != 0
    assert not target.exists()


def test_manifest_source_hash_mismatch_preserves_live_file(sandbox: Sandbox) -> None:
    source = sandbox.repo / "stage/payload.txt"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"candidate")
    live = sandbox.mod_root / "art/existing.txt"
    live.parent.mkdir(parents=True)
    live.write_bytes(b"original")
    manifest = write_manifest(
        sandbox.repo / "stage/manifest.json",
        {"art/existing.txt": {"source": "payload.txt", "sha256": "0" * 64}},
    )
    result = run_deploy(sandbox, "--manifest", str(manifest), apply=True)
    assert result.returncode != 0
    assert "manifest source SHA-256 mismatch" in result.stderr
    assert live.read_bytes() == b"original"


def test_duplicate_destination_is_refused_before_copy(sandbox: Sandbox) -> None:
    first = sandbox.repo / "first.txt"
    second = sandbox.repo / "second.txt"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    live = sandbox.mod_root / "art/duplicate.txt"
    live.parent.mkdir(parents=True)
    live.write_bytes(b"original")
    result = run_deploy(
        sandbox,
        f"{first}=art/duplicate.txt",
        f"{second}=art/./duplicate.txt",
        apply=True,
    )
    assert result.returncode != 0
    assert "duplicate destination" in result.stderr
    assert live.read_bytes() == b"original"


def test_destination_containment_and_manifest_paths_are_enforced(sandbox: Sandbox) -> None:
    source = sandbox.repo / "payload.txt"
    source.write_bytes(b"candidate")
    outside = sandbox.repo.parent / "outside.txt"
    for destination in ("../escape.txt", str(outside), "."):
        result = run_deploy(sandbox, f"{source}={destination}", apply=True)
        assert result.returncode != 0
        assert "destination escapes mod root" in result.stderr
    assert not outside.exists()
    assert not (sandbox.repo.parent / "escape.txt").exists()
    assert sandbox.mod_root.is_dir()

    for index, destination in enumerate(("../manifest_escape.txt", str(outside))):
        manifest = write_manifest(
            sandbox.repo / f"manifest_{index}.json",
            {destination: {"source": "payload.txt", "sha256": sha256(source)}},
        )
        result = run_deploy(sandbox, "--manifest", str(manifest), apply=True)
        assert result.returncode != 0
        assert "manifest destination must be mod-relative" in result.stderr
    assert not outside.exists()
    assert not (sandbox.repo.parent / "manifest_escape.txt").exists()


def test_rollback_rejects_backup_outside_report_root(sandbox: Sandbox) -> None:
    live = sandbox.mod_root / "art/item.txt"
    live.parent.mkdir(parents=True)
    live.write_bytes(b"candidate")
    external_backup = sandbox.repo.parent / "external_backup.txt"
    external_backup.write_bytes(b"original")
    report = sandbox.repo / "prior_report.json"
    report.write_text(json.dumps({
        "applied": True,
        "mod_root": str(sandbox.mod_root),
        "deployed": [{
            "dst": str(live),
            "backup": str(external_backup),
            "sha256": sha256(live),
        }],
    }), encoding="utf-8")
    result = run_deploy(sandbox, "--rollback-from", str(report), apply=True)
    assert result.returncode != 0
    assert "rollback source is outside deploy backups" in result.stderr
    assert live.read_bytes() == b"candidate"


def test_sha256_readback_mismatch_is_detected(sandbox: Sandbox) -> None:
    spec = importlib.util.spec_from_file_location("deploy_live_readback_test", sandbox.deploy)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    source = sandbox.repo / "candidate.txt"
    source.write_bytes(b"candidate")
    live = sandbox.mod_root / "art/readback.txt"
    live.parent.mkdir(parents=True)
    live.write_bytes(b"original")
    real_copy2 = shutil.copy2

    def corrupting_copy(src, dst):
        result = real_copy2(src, dst)
        if Path(dst).resolve() == live.resolve():
            live.write_bytes(b"corrupted")
        return result

    argv = [
        str(sandbox.deploy),
        "--mod-root",
        str(sandbox.mod_root),
        "--apply",
        f"{source}=art/readback.txt",
    ]
    with mock.patch.object(sys, "argv", argv), mock.patch.object(
        module.shutil, "copy2", side_effect=corrupting_copy
    ), pytest.raises(RuntimeError, match="SHA-256 readback mismatch"):
        module.main()
    assert live.read_bytes() == b"corrupted"
    backups = list(
        (sandbox.repo / "artifacts/reports/deploy_live").glob("*/backup/art/readback.txt")
    )
    assert len(backups) == 1
    assert backups[0].read_bytes() == b"original"
