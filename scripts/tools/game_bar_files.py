"""Read the installed AoE3 DE .bar archives (read-only).

Two uses:
  * `entries()` — the authoritative list of what the shipped game actually contains.
    The local unpacked tree is partial, so "is this referenced asset real?" can only
    be answered against the archives (a lane material/animfile legitimately points at
    base-game files that no local copy has).
  * `--needle` CLI — extract specific payloads (e.g. official textures, sound defs)
    that the unpack omitted.

Usage:
  python scripts/tools/game_bar_files.py --needle ashigaru_2age --ext .ddt --out-dir <dir>
  python scripts/tools/game_bar_files.py --list --bar-root <dir> --glob "*.bar"
"""

from __future__ import annotations

import argparse
import mmap
import os
import struct
from pathlib import Path

import bar_archive


BAR_DIR = Path(os.environ.get("AOE3_ART_DIR", r"C:\Program Files (x86)\Steam\steamapps\common\AoE3DE\Game\Art"))


def load_reader():
    return bar_archive


def path_index(bar_root: Path = BAR_DIR, glob: str = "*.bar") -> set[str]:
    """Just the lowercase path set — cheap to keep around for reference checks."""
    import contextlib
    import io

    br = load_reader()
    found: set[str] = set()
    for bar in sorted(Path(bar_root).glob(glob)):
        with bar.open("rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as data:
            # the shared reader logs to stdout; keep it quiet so callers can emit JSON
            with contextlib.redirect_stdout(io.StringIO()):
                entries = list(br.read_entries(data))
        for rel, _offset, _size, _compressed in entries:
            found.add(rel.lower())
    return found


def payload(data: bytes, offset: int, size: int, compressed: int) -> bytes:
    raw = data[offset : offset + size]
    if not compressed:
        return raw
    if raw[:4] != b"alz4":
        return raw
    (_magic, raw_size, lz4_size, _version) = struct.unpack_from("<4sIII", raw, 0)
    import lz4.block

    return lz4.block.decompress(raw[16 : 16 + lz4_size], uncompressed_size=raw_size)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--needle", default="", help="case-insensitive substring of the archive path")
    ap.add_argument("--out-dir", default="", help="where to write extracted payloads")
    ap.add_argument("--ext", default=".ddt", help="only extract payloads with this suffix")
    ap.add_argument("--bar-root", default="", help="directory containing .bar files (default: the Art dir)")
    ap.add_argument("--glob", default="*.bar", help="bar filename pattern, e.g. 'Data.bar'")
    ap.add_argument("--list", action="store_true", help="print how many entries the bars hold, extract nothing")
    args = ap.parse_args()

    if args.list:
        idx = path_index(Path(args.bar_root) if args.bar_root else BAR_DIR, args.glob)
        print(f"{args.bar_root or BAR_DIR} {args.glob}: {len(idx)} entries")
        return
    if not (args.needle and args.out_dir):
        raise SystemExit("--needle and --out-dir are required unless --list")

    out = Path(args.out_dir).resolve()
    artifacts_root = (Path.cwd() / "artifacts").resolve()
    if not out.is_relative_to(artifacts_root):
        raise SystemExit(f"refusing to write outside artifacts/: {out}")
    out.mkdir(parents=True, exist_ok=True)
    br = load_reader()
    bar_root = Path(args.bar_root) if args.bar_root else BAR_DIR

    found = 0
    for bar in sorted(bar_root.glob(args.glob)):
        with bar.open("rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as data:
            try:
                entries = list(br.read_entries(data))
            except Exception as exc:  # noqa: BLE001
                print(f"{bar.name}: unreadable ({exc})")
                continue
            for rel, offset, size, compressed in entries:
                if args.needle.lower() not in rel.lower():
                    continue
                if not rel.lower().endswith(args.ext):
                    continue
                rel_flat = rel.replace("\\", "__")
                target = out / rel_flat
                target.write_bytes(payload(data, offset, size, int(compressed)))
                print(f"{bar.name}: {rel} -> {target.name} ({target.stat().st_size} bytes)")
                found += 1
    print(f"extracted {found} file(s) to {out}")


if __name__ == "__main__":
    main()
