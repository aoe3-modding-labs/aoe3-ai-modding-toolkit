"""Synthetic coverage for the public character retarget/attachment tools.

No GR2, DLL, or real Granny runtime is required. The retarget end-to-end tests
use fake executables that emit the same JSON shapes as the canonical tools, so
they prove the Python orchestration and math only; real GR2 retargeting is
NOT_RUN here and must be validated separately with a compatible 32-bit runtime.
"""

from __future__ import annotations

import ast
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "scripts" / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import aoe3_attachment_bone as attachment  # noqa: E402
import aoe3_retarget_mixamo as retarget  # noqa: E402


# ---------------------------------------------------------------------------
# Retarget math
# ---------------------------------------------------------------------------


def _z_rotation(angle: float) -> np.ndarray:
    cosine, sine = math.cos(angle), math.sin(angle)
    return np.array(
        [
            [cosine, -sine, 0.0],
            [sine, cosine, 0.0],
            [0.0, 0.0, 1.0],
        ]
    )


def test_source_to_max_converts_y_up_to_z_up_as_a_proper_rotation() -> None:
    converted_axis = np.array([0.0, 1.0, 0.0]) @ retarget.SOURCE_TO_MAX
    assert np.allclose(converted_axis, [0.0, 0.0, 1.0])
    assert np.isclose(np.linalg.det(retarget.SOURCE_TO_MAX), 1.0)

    matrix = np.eye(4)
    matrix[3, :3] = [0.0, 1.0, 0.0]
    converted = retarget.source_to_max(matrix, 39.37008)
    assert np.allclose(converted[3, :3], [0.0, 0.0, 39.37008])
    assert np.allclose(converted[:3, :3] @ converted[:3, :3].T, np.eye(3))
    assert np.isclose(np.linalg.det(converted[:3, :3]), 1.0)


def test_source_to_max_preserves_rotation_about_the_up_axis() -> None:
    source = np.eye(4)
    source[:3, :3] = np.array(
        [
            [math.cos(0.4), 0.0, math.sin(0.4)],
            [0.0, 1.0, 0.0],
            [-math.sin(0.4), 0.0, math.cos(0.4)],
        ]
    )
    converted = retarget.source_to_max(source, 1.0)
    assert np.allclose(converted[:3, :3], _z_rotation(0.4), atol=1e-12)


def test_orthonormalize_repairs_scale_and_negative_determinant() -> None:
    scaled = np.diag([2.0, 0.5, 1.0])
    repaired = retarget.orthonormalize(scaled)
    assert np.allclose(repaired @ repaired.T, np.eye(3), atol=1e-12)
    assert np.isclose(np.linalg.det(repaired), 1.0)

    reflected = np.diag([1.0, 1.0, -1.0])
    assert np.linalg.det(reflected) < 0.0
    corrected = retarget.orthonormalize(reflected)
    assert np.allclose(corrected @ corrected.T, np.eye(3), atol=1e-12)
    assert np.isclose(np.linalg.det(corrected), 1.0)


def test_rotation_delta_composes_and_inverts() -> None:
    before = _z_rotation(0.3)
    after = _z_rotation(1.1)
    delta = retarget.rotation_delta(before, after)
    assert np.allclose(delta, _z_rotation(0.8), atol=1e-12)
    assert np.allclose(delta @ before, after, atol=1e-12)
    assert np.allclose(retarget.rotation_delta(after, before), delta.T, atol=1e-12)


def test_hand_frame_offset_rotates_the_grip_offset_without_stretching() -> None:
    reference = np.repeat(np.eye(4)[None], 2, axis=0)
    reference[1, 3, :3] = [1.0, 2.0, 3.0]
    pose = reference.copy()
    pose[0, :3, :3] = [[0.0, 1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]
    pose[0, 3, :3] = [40.0, -60.0, 80.0]
    pose[1, :3, :3] = pose[0, :3, :3]

    result = retarget.hand_frame_offset(reference, pose, 1, 0)
    assert np.allclose(result, [38.0, -59.0, 83.0])
    assert np.isclose(np.linalg.norm(result - pose[0, 3, :3]), math.sqrt(14.0))


# ---------------------------------------------------------------------------
# Retarget parameters and tool resolution
# ---------------------------------------------------------------------------


REQUIRED_ARGS = [
    "--source-model", "model.gr2",
    "--source-anim", "anim.gr2",
    "--source-sdk", "sdk.json",
    "--rig-dir", "rig",
    "--out-dir", "out",
]


def test_retarget_parser_defaults_match_the_existing_contract() -> None:
    args = retarget.build_parser().parse_args(REQUIRED_ARGS)
    assert args.clip_name == "aoe3_chop"
    assert args.keyframes == 41
    assert args.contract_dump is None
    assert args.anim_dump is None
    assert args.anim_bind is None

    overridden = retarget.build_parser().parse_args(
        [
            *REQUIRED_ARGS,
            "--clip-name", "synthetic_clip",
            "--keyframes", "9",
            "--contract-dump", "contract.exe",
            "--anim-dump", "dump.exe",
            "--anim-bind", "bind.exe",
        ]
    )
    assert overridden.clip_name == "synthetic_clip"
    assert overridden.keyframes == 9
    assert overridden.contract_dump == "contract.exe"
    assert overridden.anim_dump == "dump.exe"
    assert overridden.anim_bind == "bind.exe"


def test_retarget_tool_resolution_prefers_cli_then_env_then_canonical(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(retarget.GRANNY_CONTRACT_DUMP_ENV, raising=False)
    assert (
        retarget.resolve_granny_tool(None, retarget.GRANNY_CONTRACT_DUMP_ENV, retarget.CANONICAL_CONTRACT_DUMP)
        == retarget.CANONICAL_CONTRACT_DUMP
    )

    environment_tool = tmp_path / "environment" / "contract.exe"
    explicit_tool = tmp_path / "explicit" / "contract.exe"
    monkeypatch.setenv(retarget.GRANNY_CONTRACT_DUMP_ENV, str(environment_tool))
    assert (
        retarget.resolve_granny_tool(None, retarget.GRANNY_CONTRACT_DUMP_ENV, retarget.CANONICAL_CONTRACT_DUMP)
        == environment_tool
    )
    assert (
        retarget.resolve_granny_tool(
            explicit_tool, retarget.GRANNY_CONTRACT_DUMP_ENV, retarget.CANONICAL_CONTRACT_DUMP
        )
        == explicit_tool
    )

    for canonical, tool_dir in (
        (retarget.CANONICAL_CONTRACT_DUMP, "granny_contract_dump_dotnet"),
        (retarget.CANONICAL_ANIM_DUMP, "granny_anim_dump_dotnet"),
        (retarget.CANONICAL_ANIM_BIND, "granny_anim_binding_dotnet"),
    ):
        assert canonical.name == f"{tool_dir}.exe"
        assert canonical.parent.name == "publish"
        assert canonical.parents[5].name == tool_dir
        assert canonical.parents[6].name == "tools"


def test_retarget_and_attachment_import_without_aomr_modules_or_binaries(tmp_path: Path) -> None:
    for name in ("aoe3_retarget_mixamo.py", "aoe3_attachment_bone.py"):
        shutil.copyfile(TOOLS / name, tmp_path / name)
        source = (TOOLS / name).read_text(encoding="utf-8")
        assert "aomr_build_gr2" not in source
        imported: set[str] = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        assert "aomr_build_gr2" not in imported
        assert "aomr_to_aoe3" not in imported

    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            "import aoe3_retarget_mixamo, aoe3_attachment_bone; print('IMPORT_OK')",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "IMPORT_OK" in completed.stdout


# ---------------------------------------------------------------------------
# Synthetic prepared_rig.json/.npz fixtures
# ---------------------------------------------------------------------------


TARGET_BONES = [
    (0, "mixamorig_Root", -1, (0.0, 0.0, 0.0)),
    (1, "mixamorig_Hips", 0, (0.0, 0.0, 35.0)),
    (2, "mixamorig_Spine", 1, (0.0, 0.0, 37.0)),
    (3, "mixamorig_Spine1", 2, (0.0, 0.0, 39.0)),
    (4, "mixamorig_Neck", 3, (0.0, 0.0, 41.0)),
    (5, "mixamorig_Head", 4, (0.0, 0.0, 43.0)),
    (6, "mixamorig_LeftShoulder", 3, (10.0, 0.0, 40.0)),
    (7, "mixamorig_LeftArm", 6, (15.0, 0.0, 40.0)),
    (8, "mixamorig_LeftForeArm", 7, (25.0, 0.0, 40.0)),
    (9, "mixamorig_LeftHand", 8, (27.0, 0.0, 40.0)),
    (10, "mixamorig_RightShoulder", 3, (-10.0, 0.0, 40.0)),
    (11, "mixamorig_RightArm", 10, (-15.0, 0.0, 40.0)),
    (12, "mixamorig_RightForeArm", 11, (-25.0, 0.0, 40.0)),
    (13, "mixamorig_RightHand", 12, (-27.0, 0.0, 40.0)),
    (14, "mixamorig_WeaponLeft", 0, (27.0, 1.0, 40.0)),
]

SOURCE_REST = {
    "Bip01": (0.0, 0.0, 0.0),
    "Bip01_Pelvis": (0.0, 0.9, 0.0),
    "Bip01_Spine": (0.0, 1.1, 0.0),
    "Bip01_Spine1": (0.0, 1.3, 0.0),
    "Bip01_Head": (0.0, 1.6, 0.0),
    "Bip01_L_Clavicle": (0.1, 1.5, 0.0),
    "Bip01_L_UpperArm": (0.2, 1.5, 0.0),
    "Bip01_L_ForeArm": (0.35, 1.5, 0.0),
    "Bip01_L_Hand": (0.5, 1.5, 0.0),
    "Bip01_R_Clavicle": (-0.1, 1.5, 0.0),
    "Bip01_R_UpperArm": (-0.2, 1.5, 0.0),
    "Bip01_R_ForeArm": (-0.35, 1.5, 0.0),
    "Bip01_R_Hand": (-0.5, 1.5, 0.0),
    "Bip01_Prop1": (0.5, 1.5, 0.05),
}


def _translation_matrix(translation: tuple[float, float, float]) -> np.ndarray:
    matrix = np.eye(4)
    matrix[3, :3] = translation
    return matrix


def _write_target_rig(directory: Path, clips: list[str] | None = None) -> None:
    directory.mkdir(parents=True)
    meta = {
        "asset_name": "fixture",
        "gr2_stem": "fixture",
        "anim_prefix": "fixture",
        "bones": [
            {"index": index, "name": name, "parent_index": parent}
            for index, name, parent, _translation in TARGET_BONES
        ],
        "clips": [
            {"clip": clip, "duration_sec": 1.0, "keyframes": 9}
            for clip in (clips or ["aoe3_chop"])
        ],
        "meshes": [],
        "probe_bones": [],
    }
    bind = np.stack(
        [
            _translation_matrix(translation)
            for _index, _name, _parent, translation in TARGET_BONES
        ]
    )
    np.savez(directory / "prepared_rig.npz", bind_max=bind)
    (directory / "prepared_rig.json").write_text(json.dumps(meta), encoding="utf-8")


def _write_source_sdk(path: Path) -> None:
    reported_bones = []
    for name, translation in SOURCE_REST.items():
        inverse_world = np.eye(4)
        inverse_world[3, :3] = -np.asarray(translation)
        reported_bones.append(
            {"name": name, "inverse_world_4x4": inverse_world.reshape(-1).tolist()}
        )
    path.write_text(
        json.dumps({"skeletons": [{"reported_bones": reported_bones}]}),
        encoding="utf-8",
    )


FAKE_TOOL_SOURCE = r'''
import json
import math
import os
import sys
from pathlib import Path

spec = json.loads(Path(os.environ["FAKE_GRANNY_SPEC"]).read_text(encoding="utf-8"))
mode = sys.argv[1]
args = sys.argv[2:]

if mode == "contract":
    print(json.dumps({"models": [{"skeleton_bones": spec["bones"]}]}))
    raise SystemExit(0)

if mode == "anim-dump":
    print(f"models=1 skeletons=1 meshes=0 animations={spec.get('animations', 1)}")
    raise SystemExit(0)

if mode == "bind":
    times = []
    bones = []
    json_path = None
    index = 0
    while index < len(args):
        token = args[index]
        if token == "--times":
            times.extend(args[index + 1].split(","))
            index += 2
        elif token == "--bones":
            bones.extend(args[index + 1].split(","))
            index += 2
        elif token == "--json":
            json_path = args[index + 1]
            index += 2
        else:
            index += 1
    if json_path is None:
        print("missing --json", file=sys.stderr)
        raise SystemExit(2)

    duration = float(spec.get("duration", 1.0))
    rest = spec["rest"]
    rotate = spec.get("rotate_y", {})

    def world(bone, time_value):
        matrix = [list(row) for row in rest[bone]]
        angle = float(rotate.get(bone, 0.0)) * (time_value / duration if duration else 0.0)
        if angle:
            cosine, sine = math.cos(angle), math.sin(angle)
            matrix[0] = [cosine, 0.0, sine, 0.0]
            matrix[1] = [0.0, 1.0, 0.0, 0.0]
            matrix[2] = [-sine, 0.0, cosine, 0.0]
        return [value for row in matrix for value in row]

    report = {
        "track_group": {"duration": duration},
        "granny_binding": {
            bone: {
                "samples": {
                    value: {"world_4x4_row3_translation": world(bone, float(value))}
                    for value in times
                }
            }
            for bone in bones
        },
    }
    Path(json_path).write_text(json.dumps(report), encoding="utf-8")
    print(f"wrote {len(bones)} bones x {len(times)} samples")
    raise SystemExit(0)

print(f"unknown mode: {mode}", file=sys.stderr)
raise SystemExit(2)
'''


def _write_fake_tools(directory: Path) -> dict[str, Path]:
    directory.mkdir(parents=True)
    script = directory / "fake_granny.py"
    script.write_text(FAKE_TOOL_SOURCE, encoding="utf-8")
    spec = {
        "bones": list(SOURCE_REST),
        "duration": 1.0,
        "animations": 1,
        "rest": {
            name: _translation_matrix(translation).tolist()
            for name, translation in SOURCE_REST.items()
        },
        "rotate_y": {"Bip01_L_ForeArm": math.pi / 2.0},
    }
    spec_path = directory / "fake_spec.json"
    spec_path.write_text(json.dumps(spec), encoding="utf-8")

    launchers: dict[str, Path] = {}
    for mode, filename in (
        ("contract", "fake_contract_dump"),
        ("anim-dump", "fake_anim_dump"),
        ("bind", "fake_anim_bind"),
    ):
        if os.name == "nt":
            launcher = directory / f"{filename}.cmd"
            launcher.write_text(
                f'@echo off\r\n"{sys.executable}" "{script}" {mode} %*\r\n',
                encoding="utf-8",
            )
        else:
            launcher = directory / f"{filename}.sh"
            launcher.write_text(
                f'#!/bin/sh\nexec "{sys.executable}" "{script}" {mode} "$@"\n',
                encoding="utf-8",
            )
            launcher.chmod(0o755)
        launchers[mode] = launcher
    return {"launchers": launchers, "spec": spec_path}


def _retarget_command(
    model: Path, anim: Path, sdk: Path, rig: Path, out: Path, *extra: str
) -> list[str]:
    return [
        sys.executable,
        str(TOOLS / "aoe3_retarget_mixamo.py"),
        "--source-model", str(model),
        "--source-anim", str(anim),
        "--source-sdk", str(sdk),
        "--rig-dir", str(rig),
        "--out-dir", str(out),
        "--clip-name", "synthetic_clip",
        "--keyframes", "9",
        *extra,
    ]


def _prepare_retarget_inputs(tmp_path: Path) -> tuple[Path, Path, Path, Path, Path, dict[str, Path]]:
    fake = _write_fake_tools(tmp_path / "fake granny tools")
    model = tmp_path / "source_model.gr2"
    anim = tmp_path / "source_anim.gr2"
    model.write_bytes(b"synthetic model placeholder; the fake tool never reads it")
    anim.write_bytes(b"synthetic animation placeholder; the fake tool never reads it")
    sdk = tmp_path / "granny-sdk.json"
    _write_source_sdk(sdk)
    rig = tmp_path / "rig"
    _write_target_rig(rig)
    return model, anim, sdk, rig, fake["spec"], fake["launchers"]


def _assert_retarget_output(out: Path) -> None:
    meta = json.loads((out / "prepared_rig.json").read_text(encoding="utf-8"))
    assert meta["clips"] == [
        {
            "clip": "synthetic_clip",
            "source": "AoE3:source_anim.gr2",
            "keyframes": 9,
            "duration_sec": 1.0,
        }
    ]
    assert meta["probe_bones"] == [
        "mixamorig_Root",
        "mixamorig_LeftHand",
        "mixamorig_WeaponLeft",
    ]
    assert meta["retarget"]["left_weapon_source"] == "Bip01_Prop1"
    assert meta["retarget"]["right_weapon_source"] == "Bip01_Prop2"
    expected_scale = 35.0 / (0.9 * 39.37008)
    assert math.isclose(meta["retarget"]["translation_scale"], expected_scale, rel_tol=1e-9)

    report = json.loads((out / "retarget_report.json").read_text(encoding="utf-8"))
    assert report["status"] == "PASS"
    assert report["clip"] == "synthetic_clip"
    assert report["keyframes"] == 9
    assert report["duration_sec"] == 1.0
    assert np.linalg.norm(report["left_hand_motion_range_inches"]) > 1.0

    with np.load(out / "prepared_rig.npz") as payload:
        frames = payload["anim_synthetic_clip"]
        bind = payload["bind_max"]
    assert frames.shape == (9, len(TARGET_BONES), 4, 4)
    assert bind.shape == (len(TARGET_BONES), 4, 4)
    assert np.allclose(frames[:, 0], np.eye(4))
    assert np.allclose(frames[:, 1, 3, :3], [0.0, 0.0, 35.0])

    hand_positions = frames[:, 9, 3, :3]
    motion = hand_positions.max(axis=0) - hand_positions.min(axis=0)
    assert np.linalg.norm(motion) > 1.0
    assert np.allclose(frames[:, 14, 3, :3] - hand_positions, [0.0, 1.0, 0.0])


# ---------------------------------------------------------------------------
# Retarget end-to-end with fake executables
# ---------------------------------------------------------------------------


def test_retarget_cli_overrides_environment_and_writes_synthetic_clip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model, anim, sdk, rig, spec, launchers = _prepare_retarget_inputs(tmp_path)
    missing = tmp_path / "must-not-be-used.exe"
    for variable in (
        retarget.GRANNY_CONTRACT_DUMP_ENV,
        retarget.GRANNY_ANIM_DUMP_ENV,
        retarget.GRANNY_ANIM_BIND_ENV,
    ):
        monkeypatch.setenv(variable, str(missing))
    monkeypatch.setenv("FAKE_GRANNY_SPEC", str(spec))

    out = tmp_path / "out with spaces"
    completed = subprocess.run(
        _retarget_command(
            model, anim, sdk, rig, out,
            "--contract-dump", str(launchers["contract"]),
            "--anim-dump", str(launchers["anim-dump"]),
            "--anim-bind", str(launchers["bind"]),
        ),
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout)["status"] == "PASS"
    _assert_retarget_output(out)
    assert (out / "source_duration.json").is_file()
    assert (out / "source_samples.json").is_file()


def test_retarget_environment_overrides_are_used_without_cli_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model, anim, sdk, rig, spec, launchers = _prepare_retarget_inputs(tmp_path)
    monkeypatch.setenv("FAKE_GRANNY_SPEC", str(spec))
    monkeypatch.setenv(retarget.GRANNY_CONTRACT_DUMP_ENV, str(launchers["contract"]))
    monkeypatch.setenv(retarget.GRANNY_ANIM_DUMP_ENV, str(launchers["anim-dump"]))
    monkeypatch.setenv(retarget.GRANNY_ANIM_BIND_ENV, str(launchers["bind"]))

    out = tmp_path / "out_env"
    completed = subprocess.run(
        _retarget_command(model, anim, sdk, rig, out),
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    _assert_retarget_output(out)


def test_retarget_refuses_to_overwrite_an_existing_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model, anim, sdk, rig, _spec, _launchers = _prepare_retarget_inputs(tmp_path)
    out = tmp_path / "existing"
    out.mkdir()
    (out / "prepared_rig.json").write_text("{}", encoding="utf-8")
    monkeypatch.delenv(retarget.GRANNY_CONTRACT_DUMP_ENV, raising=False)
    monkeypatch.delenv(retarget.GRANNY_ANIM_DUMP_ENV, raising=False)
    monkeypatch.delenv(retarget.GRANNY_ANIM_BIND_ENV, raising=False)

    completed = subprocess.run(
        _retarget_command(model, anim, sdk, rig, out),
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode != 0
    assert "refusing to overwrite an existing retarget build" in completed.stderr
    assert (out / "prepared_rig.json").read_text(encoding="utf-8") == "{}"


def test_retarget_reports_a_missing_tool_before_creating_the_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model, anim, sdk, rig, _spec, _launchers = _prepare_retarget_inputs(tmp_path)
    monkeypatch.delenv(retarget.GRANNY_CONTRACT_DUMP_ENV, raising=False)
    monkeypatch.delenv(retarget.GRANNY_ANIM_DUMP_ENV, raising=False)
    monkeypatch.delenv(retarget.GRANNY_ANIM_BIND_ENV, raising=False)
    out = tmp_path / "not_created"

    completed = subprocess.run(
        _retarget_command(
            model, anim, sdk, rig, out,
            "--contract-dump", str(tmp_path / "missing_contract.exe"),
        ),
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode != 0
    assert "Granny tool not found" in completed.stderr
    assert retarget.GRANNY_CONTRACT_DUMP_ENV in completed.stderr
    assert not out.exists()


# ---------------------------------------------------------------------------
# Attachment bone
# ---------------------------------------------------------------------------


def _write_attachment_rig(root: Path, clips: list[dict]) -> None:
    root.mkdir()
    (root / "prepared_rig.json").write_text(
        json.dumps(
            {
                "asset_name": "fixture",
                "gr2_stem": "fixture",
                "anim_prefix": "fixture",
                "bones": [
                    {"index": 0, "name": "mixamorig_Root", "parent_index": -1},
                    {"index": 1, "name": "mixamorig_WeaponLeft", "parent_index": 0},
                    {"index": 2, "name": "mixamorig_LeftHand", "parent_index": 0},
                ],
                "clips": clips,
                "meshes": [],
                "probe_bones": [],
            }
        ),
        encoding="utf-8",
    )
    bind = np.repeat(np.eye(4)[None], 3, axis=0)
    chop = np.repeat(bind[None], 7, axis=0)
    chop[:, 1, 3, 0] = 4.0
    chop[:, 2, 3, 0] = 50.0
    ranged = np.repeat(bind[None], 11, axis=0)
    ranged[:, 1, 3, 0] = 5.0
    ranged[:, 2, 3, 0] = 60.0
    np.savez(root / "prepared_rig.npz", bind_max=bind, anim_aoe3_chop=chop, anim_rangedattack_a_2=ranged)


def _attachment_call(base: Path, out: Path, *, clips: list[str] | None = None, merge: Path | None = None) -> dict:
    return attachment.add_attachment_bone(
        base,
        out,
        "mixamorig_BowGrip",
        "mixamorig_WeaponLeft",
        "mixamorig_LeftHand",
        "mixamorig_Root",
        clips or ["aoe3_chop", "rangedattack_a_2"],
        merge,
    )


def test_attachment_adds_a_bone_that_follows_rotation_and_position(tmp_path: Path) -> None:
    base = tmp_path / "base"
    _write_attachment_rig(
        base,
        [
            {"clip": "aoe3_chop", "duration_sec": 0.2, "keyframes": 7},
            {"clip": "rangedattack_a_2", "duration_sec": 0.4, "keyframes": 11},
        ],
    )
    out = tmp_path / "out"
    report = _attachment_call(base, out)

    assert report["status"] == "PASS"
    assert report["bone_count"] == 4
    assert report["attachment_bone"] == {
        "name": "mixamorig_BowGrip",
        "rotation_from": "mixamorig_WeaponLeft",
        "position_from": "mixamorig_LeftHand",
        "parent": "mixamorig_Root",
    }
    meta = json.loads((out / "prepared_rig.json").read_text(encoding="utf-8"))
    assert meta["bones"][-1] == {
        "index": 3,
        "name": "mixamorig_BowGrip",
        "parent_index": 0,
    }
    assert meta["probe_bones"] == [
        "mixamorig_WeaponLeft",
        "mixamorig_LeftHand",
        "mixamorig_BowGrip",
    ]
    with np.load(out / "prepared_rig.npz") as payload:
        assert payload["bind_max"].shape == (4, 4, 4)
        assert np.allclose(payload["bind_max"][3], np.eye(4))
        frames = payload["anim_aoe3_chop"]
        assert frames.shape == (7, 4, 4, 4)
        assert np.allclose(frames[:, 3, 3, 0], 50.0)
        assert np.allclose(frames[:, 3, :3, :3], frames[:, 1, :3, :3])
        assert np.allclose(frames[:, 3, 3, 1:3], 0.0)
        assert np.allclose(frames[:, 3, 3, 3], 1.0)

    report_on_disk = json.loads((out / "attachment_bone_report.json").read_text(encoding="utf-8"))
    assert report_on_disk == report


def test_attachment_merges_override_clip_metadata(tmp_path: Path) -> None:
    base = tmp_path / "base"
    override = tmp_path / "override"
    _write_attachment_rig(
        base,
        [
            {"clip": "aoe3_chop", "duration_sec": 0.2, "keyframes": 7},
            {"clip": "rangedattack_a_2", "duration_sec": 0.4, "keyframes": 11},
        ],
    )
    _write_attachment_rig(
        override,
        [{"clip": "aoe3_chop", "source": "official-chop", "duration_sec": 0.2, "keyframes": 7}],
    )
    out = tmp_path / "merged"
    _attachment_call(base, out, merge=override)
    meta = json.loads((out / "prepared_rig.json").read_text(encoding="utf-8"))
    assert meta["clips"][0]["source"] == "official-chop"
    assert [entry["clip"] for entry in meta["clips"]] == ["aoe3_chop", "rangedattack_a_2"]


def test_attachment_rejects_a_duplicate_bone(tmp_path: Path) -> None:
    base = tmp_path / "base"
    _write_attachment_rig(base, [{"clip": "aoe3_chop", "keyframes": 7}])
    with pytest.raises(RuntimeError, match="attachment bone already exists: mixamorig_LeftHand"):
        attachment.add_attachment_bone(
            base,
            tmp_path / "out",
            "mixamorig_LeftHand",
            "mixamorig_WeaponLeft",
            "mixamorig_LeftHand",
            "mixamorig_Root",
            ["aoe3_chop"],
        )


def test_attachment_rejects_a_missing_source_bone(tmp_path: Path) -> None:
    base = tmp_path / "base"
    _write_attachment_rig(base, [{"clip": "aoe3_chop", "keyframes": 7}])
    with pytest.raises(RuntimeError, match="missing source bone: mixamorig_RightHand"):
        attachment.add_attachment_bone(
            base,
            tmp_path / "out",
            "mixamorig_BowGrip",
            "mixamorig_WeaponLeft",
            "mixamorig_RightHand",
            "mixamorig_Root",
            ["aoe3_chop"],
        )


def test_attachment_rejects_a_missing_clip(tmp_path: Path) -> None:
    base = tmp_path / "base"
    _write_attachment_rig(base, [{"clip": "aoe3_chop", "keyframes": 7}])
    with pytest.raises(RuntimeError, match=r"missing clips for attachment bone: \['anim_missing_clip'\]"):
        _attachment_call(base, tmp_path / "out", clips=["missing_clip"])


def test_attachment_rejects_missing_clip_metadata(tmp_path: Path) -> None:
    base = tmp_path / "base"
    _write_attachment_rig(base, [{"clip": "other", "keyframes": 7}])
    with pytest.raises(RuntimeError, match=r"missing clip metadata for attachment bone: \['aoe3_chop'\]"):
        attachment.add_attachment_bone(
            base,
            tmp_path / "out",
            "mixamorig_BowGrip",
            "mixamorig_WeaponLeft",
            "mixamorig_LeftHand",
            "mixamorig_Root",
            ["aoe3_chop"],
        )


def test_attachment_refuses_to_overwrite_an_existing_build(tmp_path: Path) -> None:
    base = tmp_path / "base"
    _write_attachment_rig(base, [{"clip": "aoe3_chop", "keyframes": 7}])
    out = tmp_path / "existing"
    out.mkdir()
    (out / "prepared_rig.npz").write_bytes(b"do not touch")
    with pytest.raises(RuntimeError, match="refusing to overwrite an existing attachment build"):
        _attachment_call(base, out)
    assert (out / "prepared_rig.npz").read_bytes() == b"do not touch"


def test_attachment_cli_writes_the_same_report(tmp_path: Path) -> None:
    base = tmp_path / "base"
    _write_attachment_rig(base, [{"clip": "aoe3_chop", "keyframes": 7}])
    out = tmp_path / "cli out"
    completed = subprocess.run(
        [
            sys.executable,
            str(TOOLS / "aoe3_attachment_bone.py"),
            "--rig-dir", str(base),
            "--out-dir", str(out),
            "--bone-name", "mixamorig_BowGrip",
            "--rotation-bone", "mixamorig_WeaponLeft",
            "--position-bone", "mixamorig_LeftHand",
            "--parent-bone", "mixamorig_Root",
            "--clips", "aoe3_chop",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    printed = json.loads(completed.stdout)
    on_disk = json.loads((out / "attachment_bone_report.json").read_text(encoding="utf-8"))
    assert printed == on_disk
    with np.load(out / "prepared_rig.npz") as payload:
        assert payload["anim_aoe3_chop"].shape == (7, 4, 4, 4)
