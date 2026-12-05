"""Shared reader/writer for `granny_obj_dump_dotnet` OBJ dumps.

This logic used to be duplicated across asset scripts, which is exactly where a
silent off-by-one once produced empty renders plus garbage triangles.  The
module owns that logic and makes the index-range assertion unconditional.

A Granny OBJ dump writes one block per mesh: `g <meshName>` (some exporters also
emit a matching `o <meshName>`), its `v`, `vn`, `vt`, then its `f` lines, with
**global** 1-based vertex indices that are contiguous per mesh.  Everything here
keys off that fact and fails loudly if it does not hold.  Negative indices,
zero indices, non-triangular faces and vt/vn references without a matching
block are rejected rather than guessed at.

CLI (library use is via the importable functions):
  python scripts/tools/gr2_obj_io.py --split dump.obj --out-prefix PART
  python scripts/tools/gr2_obj_io.py --verts-bin dump.obj --group meshShape --out verts.bin
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np


@dataclass
class MeshGroup:
    name: str
    verts: np.ndarray                      # (n,3) float64, file order == GR2 vertex order
    faces: list[tuple[int, int, int]]      # local indices (0-based)
    global_first: int                      # 1-based global index of verts[0]
    raw_v: list[str] = field(default_factory=list)
    raw_vn: list[str] = field(default_factory=list)
    raw_vt: list[str] = field(default_factory=list)
    raw_f: list[str] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.verts)


def _has_geometry(block: dict) -> bool:
    return any(block[key] for key in ("v", "vn", "vt", "f"))


def _parse_vertices(path: Path, block: dict) -> np.ndarray:
    rows: list[list[float]] = []
    for lineno, _line, parts in block["v"]:
        if len(parts) < 4:
            raise ValueError(f"{path}:{lineno}: vertex needs at least x y z")
        try:
            rows.append([float(parts[1]), float(parts[2]), float(parts[3])])
        except ValueError as exc:
            raise ValueError(f"{path}:{lineno}: invalid vertex coordinates {parts[1:4]!r}") from exc
    return np.asarray(rows, dtype=np.float64).reshape(-1, 3)


def _validate_aux_lines(path: Path, block: dict, key: str) -> None:
    for lineno, _line, parts in block[key]:
        if len(parts) < 2:
            raise ValueError(f"{path}:{lineno}: {key} line has no values")
        for component in parts[1:]:
            try:
                float(component)
            except ValueError as exc:
                raise ValueError(f"{path}:{lineno}: invalid {key} value {component!r}") from exc


def _parse_face(
    path: Path,
    lineno: int,
    parts: list[str],
    name: str,
    start: int,
    vertex_count: int,
    vt_count: int,
    vn_count: int,
) -> tuple[int, int, int]:
    tokens = parts[1:]
    if len(tokens) != 3:
        raise ValueError(
            f"{path}:{lineno}: group {name}: non-triangle face with {len(tokens)} vertices; "
            "this reader only accepts triangles"
        )

    triple: list[int] = []
    for token in tokens:
        components = token.split("/")
        if len(components) > 3:
            raise ValueError(f"{path}:{lineno}: group {name}: invalid face vertex {token!r}")
        values: list[int | None] = []
        for position in range(3):
            component = components[position] if position < len(components) else ""
            if component == "":
                if position == 0:
                    raise ValueError(f"{path}:{lineno}: group {name}: face vertex {token!r} has no position index")
                values.append(None)
                continue
            try:
                value = int(component)
            except ValueError as exc:
                raise ValueError(f"{path}:{lineno}: group {name}: non-integer face index {component!r}") from exc
            if value < 0:
                raise ValueError(
                    f"{path}:{lineno}: group {name}: negative face index {value} is not supported; "
                    "the dump must use positive global indices"
                )
            if value == 0:
                raise ValueError(f"{path}:{lineno}: group {name}: OBJ face indices are 1-based, got 0")

            if position == 0:
                low, high = start, start + vertex_count - 1
            elif position == 1:
                if vt_count == 0:
                    raise ValueError(f"{path}:{lineno}: group {name}: face references vt but group has no vt lines")
                low, high = start, start + vt_count - 1
            else:
                if vn_count == 0:
                    raise ValueError(f"{path}:{lineno}: group {name}: face references vn but group has no vn lines")
                low, high = start, start + vn_count - 1
            if not low <= value <= high:
                raise ValueError(
                    f"{path}:{lineno}: group {name}: face component {position} index {value} "
                    f"outside this group's block {low}..{high}"
                )
            values.append(value)
        assert values[0] is not None
        triple.append(values[0])
    return triple[0], triple[1], triple[2]


def read_groups(path: str | Path) -> dict[str, MeshGroup]:
    """Parse an OBJ dump into mesh groups, re-indexed locally, indices verified."""
    path = Path(path)
    blocks: list[dict] = []
    cur: dict | None = None
    for lineno, raw_line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        key = parts[0]
        if key in ("g", "o"):
            if len(parts) < 2:
                raise ValueError(f"{path}:{lineno}: {key} line has no group name")
            name = parts[1]
            if cur is not None and not _has_geometry(cur):
                # Common exporters emit `o Cube` followed by `g Cube` (or the
                # reverse) for the same block.  Keep the first declared name
                # rather than creating an empty duplicate group.
                continue
            cur = {"name": name, "lineno": lineno, "v": [], "vn": [], "vt": [], "f": []}
            blocks.append(cur)
        elif key in ("v", "vn", "vt", "f"):
            if cur is None:
                raise ValueError(f"{path}:{lineno}: {key} line before any group declaration")
            cur[key].append((lineno, line, parts))
        else:
            continue

    if not blocks:
        raise ValueError(f"{path}: no mesh groups found")

    out: dict[str, MeshGroup] = {}
    start = 1
    for block in blocks:
        name = block["name"]
        if name in out:
            raise ValueError(f"{path}: duplicate group name {name}")
        verts = _parse_vertices(path, block)
        vertex_count = len(verts)
        if vertex_count == 0:
            raise ValueError(f"{path}:{block['lineno']}: group {name} has no vertex lines")
        _validate_aux_lines(path, block, "vt")
        _validate_aux_lines(path, block, "vn")
        vt_count = len(block["vt"])
        vn_count = len(block["vn"])

        faces: list[tuple[int, int, int]] = []
        for lineno, _line, parts in block["f"]:
            face = _parse_face(path, lineno, parts, name, start, vertex_count, vt_count, vn_count)
            faces.append(tuple(index - start for index in face))

        out[name] = MeshGroup(
            name=name,
            verts=verts,
            faces=faces,
            global_first=start,
            raw_v=[line for _, line, _ in block["v"]],
            raw_vn=[line for _, line, _ in block["vn"]],
            raw_vt=[line for _, line, _ in block["vt"]],
            raw_f=[line for _, line, _ in block["f"]],
        )
        start += vertex_count
    return out


def _reindex_faces(group: MeshGroup) -> tuple[list[str], int]:
    """Rewrite this group's `f` lines from global to 1-based local indices.

    The dump uses `v`, `vt` (and optional `vn`) indices that are contiguous with
    the vertex block, so every component shifts by the same delta; anything that
    does not land inside its own component range is a hard error, because a
    silently out-of-range index is what made a previous per-group export render
    empty garbage.
    """
    delta = group.global_first - 1
    limits = (group.count, len(group.raw_vt), len(group.raw_vn))
    out: list[str] = []
    bad = 0
    for line in group.raw_f:
        parts = line.split()
        if len(parts) != 4:
            raise ValueError(f"group {group.name}: non-triangle face line {line!r}")
        new: list[str] = [parts[0]]
        for token in parts[1:]:
            components = token.split("/")
            if len(components) > 3 or not components or components[0] == "":
                raise ValueError(f"group {group.name}: invalid face vertex {token!r}")
            shifted: list[str] = []
            for position, component in enumerate(components):
                if component == "":
                    shifted.append("")
                    continue
                value = int(component) - delta
                if not 1 <= value <= limits[position]:
                    bad += 1
                shifted.append(str(value))
            new.append("/".join(shifted))
        out.append(" ".join(new))
    return out, bad


def write_group_obj(group: MeshGroup, out_path: str | Path) -> Path:
    """Write one standalone, valid OBJ for a single group (re-indexed from 1)."""
    faces, bad = _reindex_faces(group)
    if bad:
        raise ValueError(
            f"{out_path}: group {group.name}: {bad} re-indexed face components fell out of range "
            f"(v=1..{group.count}, vt=1..{len(group.raw_vt)}, vn=1..{len(group.raw_vn)}) — "
            "refusing to emit a silently broken mesh"
        )
    lines = [f"o {group.name}"] + group.raw_v + group.raw_vn + group.raw_vt + faces
    dst = Path(out_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"  {group.name}: out_of_range_refs=0 verts={group.count} faces={len(faces)}")
    return dst


def split_obj(obj_path: str | Path, out_prefix: str | Path) -> list[Path]:
    groups = read_groups(obj_path)
    written = []
    for group in groups.values():
        path = write_group_obj(group, f"{out_prefix}__{group.name}.obj")
        written.append(path)
        print(f"{path.name}: verts={group.count} faces={len(group.faces)} (global {group.global_first}..)")
    return written


def verts_bin(obj_path: str | Path, group: str, out_path: str | Path) -> Path:
    groups = read_groups(obj_path)
    if group not in groups:
        raise SystemExit(f"no group {group!r} in {obj_path}; have {sorted(groups)}")
    arr = np.asarray(groups[group].verts, dtype="<f4")
    if arr.ndim != 2 or arr.shape[1] != 3:
        raise ValueError(f"{obj_path}: group {group}: expected (n,3) vertices, got {arr.shape}")
    dst = Path(out_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    arr.tofile(dst)
    print(f"{group}: {len(arr)} verts -> {dst.name} ({dst.stat().st_size} bytes)")
    return dst


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--split", metavar="DUMP.OBJ", help="write one OBJ per mesh group")
    ap.add_argument("--out-prefix", default="")
    ap.add_argument("--verts-bin", metavar="DUMP.OBJ", help="write one group's positions as <f4 xyz")
    ap.add_argument("--group", default="")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    if args.split:
        if not args.out_prefix:
            raise SystemExit("--split needs --out-prefix")
        split_obj(args.split, args.out_prefix)
    elif args.verts_bin:
        if not (args.group and args.out):
            raise SystemExit("--verts-bin needs --group and --out")
        verts_bin(args.verts_bin, args.group, args.out)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
