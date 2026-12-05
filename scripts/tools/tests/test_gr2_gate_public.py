"""Synthetic public tests for the GR2 gate and batch contract runner."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "scripts" / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import gr2_predeploy_gate as gate  # noqa: E402
import run_gate_contracts as contract_runner  # noqa: E402


def _write_placeholder(path: Path, text: str = "GR2 synthetic placeholder\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _candidate(tmp_path: Path) -> Path:
    return _write_placeholder(tmp_path / "mod" / "art" / "units" / "example" / "candidate.gr2")


def _base_contract(candidate: Path) -> dict:
    return {
        "scope": "self-produced",
        "magic_expected": candidate.read_bytes()[:4].hex().upper(),
        "require_reference": False,
        "materials_expected": ["mata"],
        "materials_allowed": ["mata"],
        "material_shaders_allowed": ["standard"],
    }


def _write_material(path: Path, override: str = "shared/example_base") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "<material><submaterial name=\"mata\">"
        f"<texture name=\"BaseColor\" override=\"{override}\" />"
        "</submaterial></material>\n",
        encoding="utf-8",
    )
    return path


class FakeDumpTools:
    def __init__(self) -> None:
        self.upm = 2.0
        self.uv_count = 4
        self.degenerate = 0
        self.materials = [{"name": "mata", "es_effect_name": "standard", "shader_name": ""}]
        self.seen: set[str] = set()

    def run_json(self, cmd: list[str]) -> dict | list:
        tool = Path(cmd[0])
        self.seen.add(str(tool))
        if tool == gate.ART_TOOL:
            return {
                "art_tool": {
                    "name": "synthetic-art-tool",
                    "origin": [0, 0, 0],
                    "right": [1, 0, 0],
                    "up": [0, 0, 1],
                    "back": [0, -1, 0],
                    "units_per_meter": self.upm,
                },
                "models": [],
            }
        if tool == gate.BOUNDS_TOOL:
            return [{
                "meshes": [{
                    "index": 0,
                    "vertex_count": 3,
                    "min": [-1, -1, 0],
                    "max": [1, 1, 2],
                    "non_finite": 0,
                    "out_of_range": 0,
                    "degenerate_triangles": self.degenerate,
                }],
            }]
        if tool == gate.MATERIAL_TOOL:
            return {"materials": self.materials}
        raise AssertionError(f"unexpected JSON tool: {cmd}")

    def run_text(self, cmd: list[str]) -> str:
        tool = Path(cmd[0])
        self.seen.add(str(tool))
        if tool == gate.SKELETON_TOOL:
            Path(cmd[2]).write_text(json.dumps({
                "skeletons": [],
                "meshes": [{"material_bindings": ["mata"], "bone_bindings": []}],
            }), encoding="utf-8")
            return ""
        if tool == gate.ANIM_TOOL:
            return "animations=0\n"
        if tool == gate.OBJ_DUMP_TOOL:
            Path(cmd[2]).write_text(
                "v 0 0 0\nv 1 0 0\nv 0 1 0\n"
                "vn 0 0 -1\nvn 0 0 -1\nvn 0 0 -1\n"
                "f 1//1 2//2 3//3\n",
                encoding="utf-8",
            )
            return ""
        raise AssertionError(f"unexpected text tool: {cmd}")

    def subprocess_run(self, cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
        tool = Path(cmd[0])
        if tool == gate.COMPONENT_TOOL:
            self.seen.add(str(tool))
            return subprocess.CompletedProcess(cmd, 0, stdout=f"nameCount={self.uv_count}\n", stderr="")
        if tool == Path(sys.executable) and Path(cmd[1]) == gate.SKIN_SEMANTICS_TOOL:
            self.seen.add(str(gate.SKIN_SEMANTICS_TOOL))
            report = Path(cmd[cmd.index("--report") + 1])
            report.write_text(json.dumps({
                "passed": True,
                "meshes": [{"candidate_mesh": "mesh", "passed": True, "mismatched_vertices": 0}],
            }), encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if tool == gate.ANIM_BINDING_TOOL:
            self.seen.add(str(tool))
            report = Path(cmd[cmd.index("--json") + 1])
            report.write_text(json.dumps({
                "granny_binding": {
                    "root": {"samples": {"0.0": {"world_translation_row3": [0, 0, 0]}}},
                },
            }), encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        raise AssertionError(f"unexpected subprocess: {cmd}")


@pytest.fixture
def fake_dumps(monkeypatch: pytest.MonkeyPatch) -> FakeDumpTools:
    fake = FakeDumpTools()
    monkeypatch.setattr(gate, "run_json", fake.run_json)
    monkeypatch.setattr(gate, "run_text", fake.run_text)
    monkeypatch.setattr(gate.subprocess, "run", fake.subprocess_run)
    monkeypatch.setattr(gate, "bar_path_index", lambda: set())
    return fake


def _run_gate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    candidate: Path,
    name: str,
    contract: dict,
) -> tuple[int, dict]:
    contract_path = tmp_path / f"{name}.contract.json"
    report_path = tmp_path / f"{name}.report.json"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [
        "gr2_predeploy_gate.py", str(candidate),
        "--contract", str(contract_path), "--report", str(report_path),
    ])
    code = gate.main()
    return code, json.loads(report_path.read_text(encoding="utf-8"))


def test_official_art_root_contract_env_and_no_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    contract_root = tmp_path / "contract-art"
    environment_root = tmp_path / "environment-art"
    monkeypatch.setenv("AOE3_OFFICIAL_UNPACK", str(environment_root))
    assert gate.configured_official_art_root({"official_art_root": str(contract_root)}) == contract_root
    assert gate.configured_official_art_root({}) == environment_root
    monkeypatch.delenv("AOE3_OFFICIAL_UNPACK")
    assert gate.configured_official_art_root({}) is None
    assert gate.configured_official_art_root({"official_art_root": ""}) is None


def test_gate_cli_pass_and_fail_with_fake_dumps(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fake_dumps: FakeDumpTools,
    capsys: pytest.CaptureFixture[str],
) -> None:
    candidate = _candidate(tmp_path)
    contract = _base_contract(candidate)
    code, report = _run_gate(tmp_path, monkeypatch, candidate, "pass", contract)
    assert code == 0
    assert report["passed"] is True
    assert all(report["checks"].values())
    assert json.loads(capsys.readouterr().out)["passed"] is True

    fake_dumps.upm = 1.0
    fake_dumps.uv_count = 2
    fake_dumps.degenerate = 1
    fake_dumps.materials.append({"name": "unexpected", "es_effect_name": "rogue", "shader_name": ""})
    contract["magic_expected"] = "00000000"
    contract["materials_allowed"] = []
    code, report = _run_gate(tmp_path, monkeypatch, candidate, "fail", contract)
    assert code == 1
    assert report["passed"] is False
    for check in (
        "magic_expected", "units_per_meter_not_1", "geometry_health", "uv_present",
        "materials_no_unexpected", "material_shaders_allowed",
    ):
        assert report["checks"][check] is False
    assert json.loads(capsys.readouterr().out)["passed"] is False


@pytest.mark.parametrize("source", ["contract", "environment"])
def test_gate_resolves_official_texture_from_configuration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fake_dumps: FakeDumpTools,
    source: str,
) -> None:
    candidate = _candidate(tmp_path)
    material = _write_material(candidate.with_suffix(".material"))
    official_root = tmp_path / f"{source}-official-art"
    _write_placeholder(official_root / "shared" / "example_base.ddt", "synthetic texture\n")
    contract = _base_contract(candidate)
    contract["material_xml"] = str(material)
    if source == "contract":
        monkeypatch.setenv("AOE3_OFFICIAL_UNPACK", str(tmp_path / "unused-environment-art"))
        contract["official_art_root"] = str(official_root)
    else:
        monkeypatch.setenv("AOE3_OFFICIAL_UNPACK", str(official_root))
    monkeypatch.setattr(
        gate, "bar_path_index",
        lambda: pytest.fail("BAR fallback must not run after an official disk hit"),
    )

    code, report = _run_gate(tmp_path, monkeypatch, candidate, f"official-{source}", contract)
    assert code == 0, report
    assert report["checks"]["material_textures_resolve"] is True
    assert report["checks"]["materials_resolve_in_xml"] is True
    assert any("served by base game: 1" in note for note in report["notes"])


def test_gate_without_official_root_marks_unknown_and_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fake_dumps: FakeDumpTools,
) -> None:
    candidate = _candidate(tmp_path)
    material = _write_material(candidate.with_suffix(".material"))
    monkeypatch.delenv("AOE3_OFFICIAL_UNPACK", raising=False)
    contract = _base_contract(candidate)
    contract["material_xml"] = str(material)

    code, report = _run_gate(tmp_path, monkeypatch, candidate, "unknown-official", contract)
    assert code == 1
    assert report["checks"]["material_textures_resolve"] is False
    assert any(
        "KNOWN_UNKNOWN" in note and "official_art_root" in note and "AOE3_OFFICIAL_UNPACK" in note
        for note in report["notes"]
    )


def test_gate_without_official_root_still_accepts_mod_local_texture(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fake_dumps: FakeDumpTools,
) -> None:
    candidate = _candidate(tmp_path)
    material = _write_material(candidate.with_suffix(".material"))
    _write_placeholder(tmp_path / "mod" / "art" / "shared" / "example_base.ddt", "synthetic texture\n")
    monkeypatch.delenv("AOE3_OFFICIAL_UNPACK", raising=False)
    contract = _base_contract(candidate)
    contract["material_xml"] = str(material)

    code, report = _run_gate(tmp_path, monkeypatch, candidate, "mod-local", contract)
    assert code == 0, report
    assert report["checks"]["material_textures_resolve"] is True
    assert any("KNOWN_UNKNOWN" in note for note in report["notes"])


def test_gate_artless_layout_without_any_root_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fake_dumps: FakeDumpTools,
) -> None:
    candidate = _write_placeholder(tmp_path / "plain" / "candidate.gr2")
    material = _write_material(tmp_path / "contracts" / "candidate.material")
    monkeypatch.delenv("AOE3_OFFICIAL_UNPACK", raising=False)
    contract = _base_contract(candidate)
    contract["material_xml"] = str(material)

    code, report = _run_gate(tmp_path, monkeypatch, candidate, "artless-unknown", contract)
    assert code == 1
    assert report["checks"]["material_textures_resolve"] is False
    assert any("no art/ ancestor, texture_root, or official Art root" in note for note in report["notes"])
    assert not any("texture resolution skipped" in note for note in report["notes"])


@pytest.mark.parametrize("root_field", ["texture_root", "official_art_root"])
def test_gate_artless_layout_with_configured_root_passes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fake_dumps: FakeDumpTools,
    root_field: str,
) -> None:
    candidate = _write_placeholder(tmp_path / "plain" / "candidate.gr2")
    material = _write_material(tmp_path / "contracts" / "candidate.material")
    configured_root = tmp_path / f"configured-{root_field}"
    _write_placeholder(configured_root / "shared" / "example_base.ddt", "synthetic texture\n")
    monkeypatch.delenv("AOE3_OFFICIAL_UNPACK", raising=False)
    contract = _base_contract(candidate)
    contract["material_xml"] = str(material)
    contract[root_field] = str(configured_root)

    code, report = _run_gate(tmp_path, monkeypatch, candidate, f"artless-{root_field}", contract)
    assert code == 0, report
    assert report["checks"]["material_textures_resolve"] is True


def test_gate_explicit_texture_root_preserves_bar_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fake_dumps: FakeDumpTools,
) -> None:
    candidate = _write_placeholder(tmp_path / "plain" / "candidate.gr2")
    material = _write_material(tmp_path / "contracts" / "candidate.material")
    monkeypatch.delenv("AOE3_OFFICIAL_UNPACK", raising=False)
    monkeypatch.setattr(gate, "bar_path_index", lambda: {"shared\\example_base.ddt"})
    contract = _base_contract(candidate)
    contract["material_xml"] = str(material)
    contract["texture_root"] = str(tmp_path / "empty-mod-art")

    code, report = _run_gate(tmp_path, monkeypatch, candidate, "artless-bar", contract)
    assert code == 0, report
    assert report["checks"]["material_textures_resolve"] is True
    assert any("served by base-game .bar" in note for note in report["notes"])


def test_gate_optional_tools_use_existing_command_contracts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fake_dumps: FakeDumpTools,
) -> None:
    candidate = _candidate(tmp_path)
    reference = _write_placeholder(tmp_path / "reference.gr2")
    donor = _write_placeholder(tmp_path / "skin-reference.gr2")
    animation = _write_placeholder(tmp_path / "animation.gr2")
    contract = _base_contract(candidate)
    contract.update({
        "slot_reference": str(reference),
        "require_reference": True,
        "skeleton_mode": "none",
        "geometry_match": True,
        "animation_policy": "forbidden",
        "smoothing": "smooth",
        "skin_semantics": {"reference": str(donor), "map": {"mesh": "reference_mesh"}},
        "anim_pose_check": {"animations": [str(animation)], "bones": ["root"], "times": [0.0]},
    })

    code, report = _run_gate(tmp_path, monkeypatch, candidate, "optional-tools", contract)
    assert code == 0, report
    assert all(report["checks"].values())
    expected_tools = {
        str(tool) for tool in (
            gate.ART_TOOL, gate.SKELETON_TOOL, gate.BOUNDS_TOOL, gate.MATERIAL_TOOL,
            gate.COMPONENT_TOOL, gate.ANIM_TOOL, gate.OBJ_DUMP_TOOL,
            gate.SKIN_SEMANTICS_TOOL, gate.ANIM_BINDING_TOOL,
        )
    }
    assert expected_tools <= fake_dumps.seen


def test_skeleton_comparison_pure_logic() -> None:
    reference = [{
        "name": "root",
        "parent_index": -1,
        "local_position": [0, 0, 0],
        "local_orientation_xyzw": [0, 0, 0, 1],
    }]
    matching = [dict(reference[0])]
    moved = [dict(reference[0], local_position=[1, 0, 0])]
    assert gate.skeletons_equal(reference, matching, 1e-4) == (True, 0.0, "")
    ok, delta, _reason = gate.skeletons_equal(reference, moved, 1e-4)
    assert ok is False
    assert delta == 1.0


def _batch_contract(path: Path, candidate: str | Path, **extra) -> None:
    path.write_text(json.dumps({"candidate": str(candidate), **extra}), encoding="utf-8")


def _patch_batch_runner(
    monkeypatch: pytest.MonkeyPatch,
    commands: list[list[str]],
) -> None:
    def fake_run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
        commands.append(cmd)
        contract_path = Path(cmd[cmd.index("--contract") + 1])
        report_path = Path(cmd[cmd.index("--report") + 1])
        passed = not contract_path.stem.startswith("bad")
        report = {"checks": {"synthetic": passed}, "passed": passed, "notes": []}
        report_path.write_text(json.dumps(report), encoding="utf-8")
        return subprocess.CompletedProcess(
            cmd, 0 if passed else 1, stdout=json.dumps(report), stderr="",
        )

    monkeypatch.setattr(contract_runner.subprocess, "run", fake_run)


def test_batch_runner_dispatches_gr2_and_ddt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    contracts = tmp_path / "contracts"
    contracts.mkdir()
    reports = tmp_path / "reports"
    _batch_contract(contracts / "model.json", _write_placeholder(tmp_path / "model.gr2"))
    _batch_contract(
        contracts / "texture.json",
        _write_placeholder(tmp_path / "texture.ddt", "synthetic texture\n"),
    )
    commands: list[list[str]] = []
    _patch_batch_runner(monkeypatch, commands)
    monkeypatch.setattr(sys, "argv", [
        "run_gate_contracts.py", str(contracts), "--report-dir", str(reports),
    ])

    assert contract_runner.main() == 0
    assert [Path(cmd[1]) for cmd in commands] == [contract_runner.GATE, contract_runner.DDT_GATE]
    assert (reports / "model.json").is_file()
    assert (reports / "texture.json").is_file()
    summary = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert summary == {"all_passed": True, "count": 2}
    assert contract_runner.gate_for({"candidate": "texture.payload", "gate": "ddt"}) == contract_runner.DDT_GATE


def test_batch_runner_aggregates_failure_and_missing_candidate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    contracts = tmp_path / "contracts"
    contracts.mkdir()
    _batch_contract(contracts / "good.json", _write_placeholder(tmp_path / "good.gr2"))
    _batch_contract(contracts / "bad.json", _write_placeholder(tmp_path / "bad.gr2"))
    _batch_contract(contracts / "missing.json", "")
    commands: list[list[str]] = []
    _patch_batch_runner(monkeypatch, commands)
    monkeypatch.setattr(sys, "argv", [
        "run_gate_contracts.py", str(contracts), "--report-dir", str(tmp_path / "reports"),
    ])

    assert contract_runner.main() == 1
    assert len(commands) == 2
    output = capsys.readouterr().out
    assert "NO_CANDIDATE" in output
    assert "bad.json" in output
    summary = json.loads(output.strip().splitlines()[-1])
    assert summary == {"all_passed": False, "count": 3}
