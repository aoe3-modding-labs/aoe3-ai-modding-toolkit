"""Retarget an official AoE3 Bip01 animation onto a Mixamo-named rig.

The three Granny inspection executables are resolved from their canonical
public-toolkit publish locations. Point at compatible local builds with
--contract-dump/--anim-dump/--anim-bind or GRANNY_CONTRACT_DUMP,
GRANNY_ANIM_DUMP and GRANNY_ANIM_BIND when they live elsewhere.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
CANONICAL_CONTRACT_DUMP = (
    REPO_ROOT / "scripts" / "tools" / "granny_contract_dump_dotnet" /
    "bin" / "Release" / "net8.0" / "win-x86" / "publish" / "granny_contract_dump_dotnet.exe"
)
CANONICAL_ANIM_DUMP = (
    REPO_ROOT / "scripts" / "tools" / "granny_anim_dump_dotnet" /
    "bin" / "Release" / "net8.0" / "win-x86" / "publish" / "granny_anim_dump_dotnet.exe"
)
CANONICAL_ANIM_BIND = (
    REPO_ROOT / "scripts" / "tools" / "granny_anim_binding_dotnet" /
    "bin" / "Release" / "net8.0" / "win-x86" / "publish" / "granny_anim_binding_dotnet.exe"
)
GRANNY_CONTRACT_DUMP_ENV = "GRANNY_CONTRACT_DUMP"
GRANNY_ANIM_DUMP_ENV = "GRANNY_ANIM_DUMP"
GRANNY_ANIM_BIND_ENV = "GRANNY_ANIM_BIND"


def resolve_granny_tool(explicit: Path | None, env_var: str, canonical: Path) -> Path:
    """Select an explicit path first, then the environment, then the canonical build."""
    if explicit is not None:
        return Path(explicit).expanduser()
    configured = os.environ.get(env_var)
    if configured:
        return Path(configured).expanduser()
    return canonical


def require_granny_tool(path: Path, env_var: str) -> Path:
    if not path.is_file():
        raise FileNotFoundError(
            f"Granny tool not found: {path}. Build the matching scripts/tools project, "
            f"or set {env_var} / pass the matching CLI option."
        )
    return path


TARGET_TO_SOURCE = {
    "mixamorig_Root": "Bip01",
    "mixamorig_Hips": "Bip01_Pelvis",
    "mixamorig_Spine": "Bip01_Spine",
    "mixamorig_Spine1": "Bip01_Spine1",
    "mixamorig_Spine2": "Bip01_Spine1",
    "mixamorig_Neck": "Bip01_Head",
    "mixamorig_Head": "Bip01_Head",
    "mixamorig_HeadTop_End": "Bip01_Head",
    "mixamorig_LeftShoulder": "Bip01_L_Clavicle",
    "mixamorig_LeftArm": "Bip01_L_UpperArm",
    "mixamorig_LeftForeArm": "Bip01_L_ForeArm",
    "mixamorig_LeftHand": "Bip01_L_Hand",
    "mixamorig_LeftFinger_01": "Bip01_L_Hand",
    "mixamorig_RightShoulder": "Bip01_R_Clavicle",
    "mixamorig_RightArm": "Bip01_R_UpperArm",
    "mixamorig_RightForeArm": "Bip01_R_ForeArm",
    "mixamorig_RightHand": "Bip01_R_Hand",
    "mixamorig_RightFinger_01": "Bip01_R_Hand",
    "mixamorig_LeftUpLeg": "Bip01_L_Thigh",
    "mixamorig_LeftLeg": "Bip01_L_Calf",
    "mixamorig_LeftFoot": "Bip01_L_Foot",
    "mixamorig_LeftToeBase": "Bip01_L_Foot",
    "mixamorig_LeftToe_End": "Bip01_L_Foot",
    "mixamorig_RightUpLeg": "Bip01_R_Thigh",
    "mixamorig_RightLeg": "Bip01_R_Calf",
    "mixamorig_RightFoot": "Bip01_R_Foot",
    "mixamorig_RightToeBase": "Bip01_R_Foot",
    "mixamorig_RightToe_End": "Bip01_R_Foot",
}

SOURCE_TO_MAX = np.array(
    [
        [1.0, 0.0, 0.0],
        [0.0, 0.0, 1.0],
        [0.0, -1.0, 0.0],
    ],
    dtype=np.float64,
)


def source_to_max(matrix: np.ndarray, unit_scale: float) -> np.ndarray:
    out = np.eye(4, dtype=np.float64)
    out[:3, :3] = SOURCE_TO_MAX.T @ matrix[:3, :3] @ SOURCE_TO_MAX
    out[3, :3] = (matrix[3, :3] @ SOURCE_TO_MAX) * unit_scale
    return out


def orthonormalize(matrix: np.ndarray) -> np.ndarray:
    u, _, vt = np.linalg.svd(matrix.astype(np.float64))
    rotation = u @ vt
    if np.linalg.det(rotation) < 0:
        u[:, -1] *= -1
        rotation = u @ vt
    return rotation


def rotation_delta(before: np.ndarray, after: np.ndarray) -> np.ndarray:
    return orthonormalize(after) @ orthonormalize(before).T


def hand_frame_offset(reference: np.ndarray, pose: np.ndarray, weapon_index: int, hand_index: int) -> np.ndarray:
    hand_delta = rotation_delta(reference[hand_index, :3, :3], pose[hand_index, :3, :3])
    grip_offset = reference[weapon_index, 3, :3] - reference[hand_index, 3, :3]
    return pose[hand_index, 3, :3] + grip_offset @ hand_delta


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Retarget an official AoE3 Bip01 animation onto a Mixamo-named rig.")
    parser.add_argument("--source-model", required=True)
    parser.add_argument("--source-anim", required=True)
    parser.add_argument("--source-sdk", required=True, help="granny-sdk.json for the source model")
    parser.add_argument("--rig-dir", required=True, help="Directory containing prepared_rig.json/.npz")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--clip-name", default="aoe3_chop")
    parser.add_argument("--keyframes", type=int, default=41)
    parser.add_argument("--contract-dump", help=f"granny_contract_dump_dotnet executable (env: {GRANNY_CONTRACT_DUMP_ENV})")
    parser.add_argument("--anim-dump", help=f"granny_anim_dump_dotnet executable (env: {GRANNY_ANIM_DUMP_ENV})")
    parser.add_argument("--anim-bind", help=f"granny_anim_binding_dotnet executable (env: {GRANNY_ANIM_BIND_ENV})")
    return parser


def main() -> int:
    args = build_parser().parse_args()

    source_model = Path(args.source_model).resolve()
    source_anim = Path(args.source_anim).resolve()
    source_sdk = Path(args.source_sdk).resolve()
    rig_dir = Path(args.rig_dir).resolve()
    out_dir = Path(args.out_dir).resolve()
    if (out_dir / "prepared_rig.json").exists() or (out_dir / "prepared_rig.npz").exists():
        raise RuntimeError(f"refusing to overwrite an existing retarget build: {out_dir}")
    contract_exe = require_granny_tool(
        resolve_granny_tool(args.contract_dump, GRANNY_CONTRACT_DUMP_ENV, CANONICAL_CONTRACT_DUMP),
        GRANNY_CONTRACT_DUMP_ENV,
    )
    anim_dump_exe = require_granny_tool(
        resolve_granny_tool(args.anim_dump, GRANNY_ANIM_DUMP_ENV, CANONICAL_ANIM_DUMP),
        GRANNY_ANIM_DUMP_ENV,
    )
    bind_exe = require_granny_tool(
        resolve_granny_tool(args.anim_bind, GRANNY_ANIM_BIND_ENV, CANONICAL_ANIM_BIND),
        GRANNY_ANIM_BIND_ENV,
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    contract = json.loads(subprocess.check_output([str(contract_exe), str(source_model)], text=True))
    source_bones = contract["models"][0]["skeleton_bones"]
    anim_text = subprocess.check_output([str(anim_dump_exe), str(source_anim)], text=True)
    if "animations=0" in anim_text:
        raise RuntimeError("source GR2 has no animation")

    probe_report = out_dir / "source_duration.json"
    subprocess.run(
        [
            str(bind_exe),
            str(source_model),
            str(source_anim),
            "--alias-bind",
            "--times",
            "0",
            "--bones",
            source_bones[0],
            "--json",
            str(probe_report),
        ],
        check=True,
        capture_output=True,
    )
    probe = json.loads(probe_report.read_text(encoding="utf-8-sig"))
    duration = float(probe["track_group"]["duration"])
    keyframes = max(2, args.keyframes)
    times = [duration * i / (keyframes - 1) for i in range(keyframes)]
    samples_path = out_dir / "source_samples.json"
    subprocess.run(
        [
            str(bind_exe),
            str(source_model),
            str(source_anim),
            "--alias-bind",
            "--times",
            ",".join(f"{value:.6f}" for value in times),
            "--bones",
            ",".join(source_bones),
            "--json",
            str(samples_path),
        ],
        check=True,
        capture_output=True,
    )
    samples = json.loads(samples_path.read_text(encoding="utf-8-sig"))

    sdk = json.loads(source_sdk.read_text(encoding="utf-8-sig"))
    source_rest: dict[str, np.ndarray] = {}
    for skeleton in sdk["skeletons"]:
        for bone in skeleton["reported_bones"]:
            rest = np.linalg.inv(np.asarray(bone["inverse_world_4x4"], dtype=np.float64).reshape(4, 4))
            source_rest[bone["name"]] = source_to_max(rest, 39.37008)

    rig_meta = json.loads((rig_dir / "prepared_rig.json").read_text(encoding="utf-8"))
    rig_npz = np.load(rig_dir / "prepared_rig.npz")
    bind = rig_npz["bind_max"].astype(np.float64)
    target_bones = rig_meta["bones"]
    target_names = [bone["name"] for bone in target_bones]
    target_index = {name: i for i, name in enumerate(target_names)}

    left_prop = "Bip01_Prop1"
    right_prop = "Bip01_Prop2"
    if "Bip01_Prop1" in source_rest and "Bip01_Prop2" in source_rest:
        left_distance = np.linalg.norm(source_rest["Bip01_Prop1"][3, :3] - source_rest["Bip01_L_Hand"][3, :3])
        right_distance = np.linalg.norm(source_rest["Bip01_Prop1"][3, :3] - source_rest["Bip01_R_Hand"][3, :3])
        if right_distance < left_distance:
            left_prop, right_prop = right_prop, left_prop
    bone_map = dict(TARGET_TO_SOURCE)
    bone_map["mixamorig_WeaponLeft"] = left_prop
    bone_map["mixamorig_WeaponRight"] = right_prop

    source_pelvis_height = abs(float(source_rest["Bip01_Pelvis"][3, 2]))
    if source_pelvis_height < 1e-3:
        raise RuntimeError(f"invalid source pelvis height after coordinate conversion: {source_pelvis_height}")
    target_root = target_index["mixamorig_Root"]
    target_hips = target_index["mixamorig_Hips"]
    target_rest_offset = bind[target_hips, 3, :3] - bind[target_root, 3, :3]
    translation_scale = float(np.linalg.norm(target_rest_offset) / source_pelvis_height)
    if not 0.05 < translation_scale < 20.0:
        raise RuntimeError(f"implausible retarget translation scale: {translation_scale}")

    def source_world_at(time_value: float) -> dict[str, np.ndarray]:
        available_times = samples["granny_binding"]["Bip01"]["samples"].keys()
        closest_key = min(available_times, key=lambda value: abs(float(value) - time_value))
        return {
            name: source_to_max(
                np.asarray(entry["samples"][closest_key]["world_4x4_row3_translation"], dtype=np.float64).reshape(4, 4),
                39.37008,
            )
            for name, entry in samples["granny_binding"].items()
        }

    source_reference = source_world_at(0.0)
    reference = rig_npz["anim_idle_a_2"][0] if "anim_idle_a_2" in rig_npz.files else bind
    frames = np.repeat(reference[None, :, :, :], keyframes, axis=0)
    weapon_pairs = []
    for weapon_name, hand_name in (("mixamorig_WeaponLeft", "mixamorig_LeftHand"), ("mixamorig_WeaponRight", "mixamorig_RightHand")):
        if weapon_name in target_index and hand_name in target_index and bone_map[weapon_name] in source_reference:
            weapon_pairs.append((target_index[weapon_name], target_index[hand_name], bone_map[weapon_name]))

    for frame_index in range(keyframes):
        source_pose = source_world_at(times[frame_index])
        # The engine already turns the unit toward the tree. Do not transfer the
        # source clip's whole-character yaw, which would turn it away again.
        source_root_delta = rotation_delta(source_reference["Bip01"][:3, :3], source_pose["Bip01"][:3, :3])
        source_root_inverse = source_root_delta.T
        for target in target_bones:
            index = int(target["index"])
            if index == 0:
                frames[frame_index, index] = np.eye(4)
                continue
            name = target["name"]
            if name == "mixamorig_Root":
                frames[frame_index, index] = reference[index]
                continue
            parent = int(target["parent_index"])
            source_name = bone_map.get(name)
            if source_name not in source_reference or source_name not in source_pose:
                parent_delta = rotation_delta(reference[parent, :3, :3], frames[frame_index, parent, :3, :3])
                frames[frame_index, index, :3, :3] = parent_delta @ reference[index, :3, :3]
                offset = reference[index, 3, :3] - reference[parent, 3, :3]
                frames[frame_index, index, 3, :3] = frames[frame_index, parent, 3, :3] + offset @ parent_delta
                continue

            source_delta = rotation_delta(source_reference[source_name][:3, :3], source_pose[source_name][:3, :3])
            frames[frame_index, index, :3, :3] = source_root_inverse @ source_delta @ reference[index, :3, :3]
            if parent <= 0 or name == "mixamorig_Hips":
                frames[frame_index, index, 3, :3] = reference[index, 3, :3] + (
                    source_pose[source_name][3, :3] - source_reference[source_name][3, :3]
                ) * translation_scale
            else:
                parent_delta = rotation_delta(reference[parent, :3, :3], frames[frame_index, parent, :3, :3])
                offset = reference[index, 3, :3] - reference[parent, 3, :3]
                frames[frame_index, index, 3, :3] = frames[frame_index, parent, 3, :3] + offset @ parent_delta
            frames[frame_index, index, 3, 3] = 1.0

        for weapon_index, hand_index, _source_weapon in weapon_pairs:
            # Auxiliary weapon bones are siblings of the body, not children of
            # a hand. Their positions must follow the animated grip, not Root.
            frames[frame_index, weapon_index, 3, :3] = hand_frame_offset(
                reference, frames[frame_index], weapon_index, hand_index
            )
            frames[frame_index, weapon_index, 3, 3] = 1.0

    clip_name = args.clip_name
    payload = {key: rig_npz[key] for key in rig_npz.files}
    payload[f"anim_{clip_name}"] = frames
    np.savez_compressed(out_dir / "prepared_rig.npz", **payload)
    rig_meta["clips"] = [
        {
            "clip": clip_name,
            "source": f"AoE3:{source_anim.name}",
            "keyframes": keyframes,
            "duration_sec": duration,
        }
    ]
    rig_meta["probe_bones"] = [
        "mixamorig_Root",
        "mixamorig_LeftHand",
        "mixamorig_WeaponLeft",
    ]
    rig_meta["retarget"] = {
        "source_model": str(source_model),
        "source_animation": str(source_anim),
        "source_sdk": str(source_sdk),
        "translation_scale": translation_scale,
        "left_weapon_source": left_prop,
        "right_weapon_source": right_prop,
    }
    (out_dir / "prepared_rig.json").write_text(json.dumps(rig_meta, indent=2), encoding="utf-8")

    hand_index = target_index["mixamorig_LeftHand"]
    hand_positions = frames[:, hand_index, 3, :3]
    motion_range = hand_positions.max(axis=0) - hand_positions.min(axis=0)
    if float(np.linalg.norm(motion_range)) < 1.0:
        raise RuntimeError(f"retarget produced insufficient left-hand motion: {motion_range}")
    report = {
        "status": "PASS",
        "clip": clip_name,
        "duration_sec": duration,
        "keyframes": keyframes,
        "translation_scale": translation_scale,
        "left_weapon_source": left_prop,
        "right_weapon_source": right_prop,
        "left_hand_motion_range_inches": motion_range.tolist(),
        "output_dir": str(out_dir),
    }
    (out_dir / "retarget_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
