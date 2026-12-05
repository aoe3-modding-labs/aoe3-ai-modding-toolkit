"""Add a helper bone that takes rotation and position from two animated bones.

Operates on a prepared_rig.json/.npz pair and needs only numpy beyond the
standard library. No asset-specific pipeline module is imported, so the tool
can be copied into the public toolkit unchanged.

Usage:
    python scripts/tools/aoe3_attachment_bone.py --rig-dir build --out-dir build_attach \
        --bone-name mixamorig_BowGrip --rotation-bone mixamorig_WeaponLeft \
        --position-bone mixamorig_LeftHand --parent-bone mixamorig_Root \
        --clips aoe3_chop,rangedattack_a_2
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np


def add_attachment_bone(
    rig_dir: Path,
    out_dir: Path,
    bone_name: str,
    rotation_bone: str,
    position_bone: str,
    parent_bone: str,
    clips: list[str],
    merge_rig_dir: Path | None = None,
) -> dict:
    rig_dir = rig_dir.resolve()
    out_dir = out_dir.resolve()
    if (out_dir / "prepared_rig.json").exists() or (out_dir / "prepared_rig.npz").exists():
        raise RuntimeError(f"refusing to overwrite an existing attachment build: {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
    meta = json.loads((rig_dir / "prepared_rig.json").read_text(encoding="utf-8"))
    with np.load(rig_dir / "prepared_rig.npz") as source:
        payload = {key: source[key] for key in source.files}
    if merge_rig_dir is not None:
        merge_rig_dir = merge_rig_dir.resolve()
        override_meta = json.loads((merge_rig_dir / "prepared_rig.json").read_text(encoding="utf-8"))
        meta_by_clip = {entry["clip"]: entry for entry in meta["clips"]}
        meta_by_clip.update({entry["clip"]: entry for entry in override_meta["clips"]})
        meta["clips"] = list(meta_by_clip.values())
        with np.load(merge_rig_dir / "prepared_rig.npz") as override:
            for key in override.files:
                if key.startswith("anim_"):
                    payload[key] = override[key]

    names = {bone["name"]: int(bone["index"]) for bone in meta["bones"]}
    if bone_name in names:
        raise RuntimeError(f"attachment bone already exists: {bone_name}")
    for name in (rotation_bone, position_bone, parent_bone):
        if name not in names:
            raise RuntimeError(f"missing source bone: {name}")
    missing = [f"anim_{clip}" for clip in clips if f"anim_{clip}" not in payload]
    if missing:
        raise RuntimeError(f"missing clips for attachment bone: {missing}")
    clip_metadata = {entry["clip"]: entry for entry in meta["clips"]}
    missing_metadata = [clip for clip in clips if clip not in clip_metadata]
    if missing_metadata:
        raise RuntimeError(f"missing clip metadata for attachment bone: {missing_metadata}")

    new_index = len(meta["bones"])
    bind = np.concatenate([payload["bind_max"], np.eye(4)[None]], axis=0)
    rotation_index = names[rotation_bone]
    position_index = names[position_bone]
    for key, frames in list(payload.items()):
        if not key.startswith("anim_"):
            continue
        clip_name = key[5:]
        if clip_name in clips:
            helper = frames[:, rotation_index].copy()
            helper[:, 3, :3] = frames[:, position_index, 3, :3]
        else:
            reference = frames[0, rotation_index].copy()
            reference[3, :3] = frames[0, position_index, 3, :3]
            helper = np.repeat(reference[None], len(frames), axis=0)
        payload[key] = np.concatenate([frames, helper[:, None]], axis=1)
    payload["bind_max"] = bind
    meta["bones"].append({"index": new_index, "name": bone_name, "parent_index": names[parent_bone]})
    meta["clips"] = [clip_metadata[clip] for clip in clips]
    meta["probe_bones"] = list(dict.fromkeys([*meta.get("probe_bones", []), rotation_bone, position_bone, bone_name]))
    meta["attachment_bone"] = {
        "name": bone_name,
        "rotation_from": rotation_bone,
        "position_from": position_bone,
        "parent": parent_bone,
    }
    np.savez_compressed(out_dir / "prepared_rig.npz", **payload)
    (out_dir / "prepared_rig.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    report = {"status": "PASS", "bone_count": len(meta["bones"]), "clips": clips, "attachment_bone": meta["attachment_bone"]}
    (out_dir / "attachment_bone_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Add a bone that takes rotation and position from two animated bones.")
    parser.add_argument("--rig-dir", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--bone-name", required=True)
    parser.add_argument("--rotation-bone", required=True)
    parser.add_argument("--position-bone", required=True)
    parser.add_argument("--parent-bone", required=True)
    parser.add_argument("--clips", required=True)
    parser.add_argument("--merge-rig-dir")
    args = parser.parse_args()
    report = add_attachment_bone(
        Path(args.rig_dir), Path(args.out_dir), args.bone_name, args.rotation_bone,
        args.position_bone, args.parent_bone, args.clips.split(","),
        Path(args.merge_rig_dir) if args.merge_rig_dir else None,
    )
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
