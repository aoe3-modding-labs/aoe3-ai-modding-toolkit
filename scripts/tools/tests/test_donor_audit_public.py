"""Exercise donor auditing with synthetic assets and fake GR2 inspection tools."""
from __future__ import annotations

import json
import re
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "scripts" / "tools"
sys.path.insert(0, str(TOOLS))

import donor_audit  # noqa: E402

STEM = "synthetic_host"
TEMPLATES = TOOLS / "building_route_templates"


def _encode_varint(value: int) -> bytes:
    assert 0 <= value < 128
    return bytes((value,))


def _section(name: str, payload: bytes, flags: int = 0x40000000) -> bytes:
    return struct.pack(">I", 8 + len(payload) | flags) + name.encode("ascii") + payload


def _synthetic_hkt() -> bytes:
    type_names = b"\x00hkpRigidBody"
    type_name_indices = _encode_varint(2) + _encode_varint(1) + _encode_varint(0)
    type_body = b"".join((
        _encode_varint(1), _encode_varint(0), _encode_varint(9),
        _encode_varint(7), _encode_varint(0), _encode_varint(1), _encode_varint(0),
    ))
    type_section = _section("TYPE", b"".join((
        _section("TSTR", type_names),
        _section("TNA1", type_name_indices),
        _section("FSTR", b""),
        _section("TBDY", type_body),
        _section("TPAD", b""),
    )), 0)
    item = _section(
        "ITEM",
        struct.pack("<III", 0, 0, 0) + struct.pack("<III", 1 | (1 << 28), 0, 1),
    )
    return _section("TAG0", b"".join((
        _section("SDKV", b"2018"),
        _section("DATA", b""),
        type_section,
        _section("INDX", item, 0),
    )), 0)


def _make_synthetic_art(art_root: Path) -> Path:
    donor_dir = art_root / "buildings" / STEM
    donor_dir.mkdir(parents=True)
    for suffix in (".gr2", "_damaged.gr2", "_deathanim.gr2", "_con_stage1.gr2"):
        (donor_dir / f"{STEM}{suffix}").write_bytes(b"synthetic model placeholder")
    (donor_dir / f"{STEM}_damaged.hkt").write_bytes(_synthetic_hkt())

    texture = art_root / "buildings" / STEM / "textures" / "body_BaseColor.ddt"
    texture.parent.mkdir(parents=True)
    texture.write_bytes(b"synthetic texture placeholder")
    (donor_dir / f"{STEM}.material").write_text(
        "<material>"
        "<submaterial name=\"stone\"/>"
        f"<texture override=\"buildings\\{STEM}\\textures\\body_BaseColor\"/>"
        "</material>",
        encoding="utf-8",
    )
    return art_root


@pytest.fixture
def fake_gr2_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    skeleton_tool = tmp_path / "fake_skeleton_tool"
    bounds_tool = tmp_path / "fake_bounds_tool"
    skeleton_tool.write_text("fake", encoding="utf-8")
    bounds_tool.write_text("fake", encoding="utf-8")
    monkeypatch.setattr(donor_audit, "SKELETON_TOOL", skeleton_tool)
    monkeypatch.setattr(donor_audit, "BOUNDS_TOOL", bounds_tool)
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
        calls.append(cmd)
        if Path(cmd[0]) == skeleton_tool:
            Path(cmd[2]).write_text(
                json.dumps({"skeletons": [{"bones": [{"name": "root"}, {"name": "branch"}]}]}),
                encoding="utf-8",
            )
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if Path(cmd[0]) == bounds_tool:
            stdout = json.dumps([{"meshes": [
                {"vertex_count": 7},
                {"vertex_count": 5},
                {"vertex_count": 0},
            ]}])
            return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")
        raise AssertionError(f"unexpected tool invocation: {cmd}")

    monkeypatch.setattr(donor_audit.subprocess, "run", fake_run)
    return calls


@pytest.mark.parametrize("configuration", ["cli", "environment"])
def test_full_host_with_explicit_art_root_configuration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
    fake_gr2_tools: list[list[str]],
    configuration: str,
) -> None:
    art_root = _make_synthetic_art(tmp_path / "Art")
    report_path = tmp_path / "audit.json"
    argv = ["donor_audit.py", STEM]
    if configuration == "cli":
        monkeypatch.setenv("AOE3_OFFICIAL_UNPACK", str(tmp_path / "wrong-root"))
        argv.extend(["--art-root", str(art_root)])
    else:
        monkeypatch.setenv("AOE3_OFFICIAL_UNPACK", str(art_root))
    argv.extend(["--report", str(report_path)])
    monkeypatch.setattr(sys, "argv", argv)

    assert donor_audit.main() == 0
    findings = json.loads(report_path.read_text(encoding="utf-8"))
    assert findings["verdict"] == "full_host"
    assert findings["art_root"] == str(art_root)
    assert findings["bone_count"] == 2
    assert findings["main_meshes"] == {"meshes": 2, "vertices": 12}
    assert findings["physics"]["parseable"] is True
    assert findings["physics"]["rigid_bodies"] == 1
    assert findings["material_graph"]["textures_missing"] == []
    assert findings["missing_for_full_host"] == []
    assert len(fake_gr2_tools) == 2
    assert "verdict: full_host" in capsys.readouterr().out


def test_geometry_donor_only_with_unparseable_synthetic_hkt(
    tmp_path: Path,
    fake_gr2_tools: list[list[str]],
) -> None:
    art_root = _make_synthetic_art(tmp_path / "Art")
    hkt = art_root / "buildings" / STEM / f"{STEM}_damaged.hkt"
    hkt.write_bytes(b"not a Havok tagfile")

    findings = donor_audit.audit(STEM, art_root)

    assert findings["verdict"] == "geometry_donor_only"
    assert findings["physics"]["parseable"] is False
    assert "damaged.hkt (unparseable or absent)" in findings["missing_for_full_host"]
    assert len(fake_gr2_tools) == 2


def test_insufficient_when_main_model_is_absent(
    tmp_path: Path,
    fake_gr2_tools: list[list[str]],
) -> None:
    art_root = tmp_path / "Art"
    art_root.mkdir()

    findings = donor_audit.audit(STEM, art_root)

    assert findings["verdict"] == "insufficient"
    assert findings["missing"] == ["main gr2 not found under art-root"]
    assert fake_gr2_tools == []


def test_missing_art_root_configuration_is_rejected_before_audit(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
) -> None:
    monkeypatch.delenv("AOE3_OFFICIAL_UNPACK", raising=False)
    monkeypatch.setattr(sys, "argv", ["donor_audit.py", STEM])

    def unexpected_audit(*args) -> dict:
        pytest.fail("audit must not run without an explicit official Art root")

    monkeypatch.setattr(donor_audit, "audit", unexpected_audit)
    with pytest.raises(SystemExit) as exc:
        donor_audit.main()

    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert "official Art root is required" in error
    assert "--art-root DIR" in error
    assert "AOE3_OFFICIAL_UNPACK" in error


def test_templates_use_public_links_and_path_placeholders() -> None:
    forbidden = (
        "c:" + "\\users\\",
        "docs" + "/pipeline",
        "docs" + "\\pipeline",
        "mods" + "/local",
        "artifacts" + "/releases",
        "agent" + "-hub",
        "agent" + "_hub",
    )
    path_prefixes = {
        "candidate": "<MOD_ART>/",
        "slot_reference": "<REPO>/",
        "material_xml": "<REPO>/",
        "texture_root": "<REPO>/",
    }

    def check_value(key: str, value) -> None:
        if isinstance(value, dict):
            for child_key, child in value.items():
                check_value(child_key, child)
        elif isinstance(value, list):
            for child in value:
                check_value(key, child)
        elif isinstance(value, str):
            lowered = value.lower()
            assert all(marker not in lowered for marker in forbidden)
            assert not re.match(r"^[a-z]:[\\/]", lowered)
            assert not value.startswith("\\\\")
            if key in path_prefixes:
                assert value.startswith(path_prefixes[key])
            if key == "override":
                assert value.startswith("buildings\\<ASSET>\\")

    json_paths = sorted(TEMPLATES.glob("*.json"))
    assert json_paths
    for path in json_paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        check_value("", data)

    readme = (TEMPLATES / "README.md").read_text(encoding="utf-8")
    assert "../../../docs/WORKFLOWS_ZH.md" in readme
    assert "docs" + "/pipeline" not in readme
    assert "<OFFICIAL_ART>" in readme
