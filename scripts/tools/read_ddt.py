"""Decode an AoE3 RTS3 DDT (DXT1) texture back to PNG for readback checks.

Matches the writers in scripts/tools/aoe3_texture_set.py and
scripts/pipelines/current/deploy_louchuan_textures_v10.py:

  base header (16 bytes):
    4s magic "RTS3"
    4B params (0,0,4,10)  -> params[3] = mip count
    u32 width, u32 height (LE)
  mip table (mip_count * 8 bytes):
    per level: u32 data offset (absolute), u32 data length
  payload: DXT1 4x4 blocks, 8 bytes per block, c0>c1 4-color mode,
           levels stored largest first.

Usage:
  python scripts/tools/read_ddt.py <input.ddt> <output.png> [--level N]
"""

from __future__ import annotations

import argparse
import struct
from pathlib import Path

from PIL import Image


def from_565(c: int) -> tuple[int, int, int]:
    r = ((c >> 11) & 31) * 255 // 31
    g = ((c >> 5) & 63) * 255 // 63
    b = (c & 31) * 255 // 31
    return r, g, b


def decode_dxt1_image(data: bytes, width: int, height: int) -> Image.Image:
    if width % 4 or height % 4:
        raise ValueError(f"DXT1 size must be multiple of 4, got {width}x{height}")
    expected = (width // 4) * (height // 4) * 8
    if len(data) < expected:
        raise ValueError(f"payload too short: {len(data)} < {expected}")
    image = Image.new("RGB", (width, height))
    px = image.load()
    offset = 0
    for by in range(0, height, 4):
        for bx in range(0, width, 4):
            c0, c1, indices = struct.unpack_from("<HHI", data, offset)
            offset += 8
            p0 = from_565(c0)
            p1 = from_565(c1)
            if c0 > c1:
                palette = [
                    p0,
                    p1,
                    ((2 * p0[0] + p1[0]) // 3, (2 * p0[1] + p1[1]) // 3, (2 * p0[2] + p1[2]) // 3),
                    ((p0[0] + 2 * p1[0]) // 3, (p0[1] + 2 * p1[1]) // 3, (p0[2] + 2 * p1[2]) // 3),
                ]
            else:
                palette = [
                    p0,
                    p1,
                    ((p0[0] + p1[0]) // 2, (p0[1] + p1[1]) // 2, (p0[2] + p1[2]) // 2),
                    (0, 0, 0),
                ]
            for i in range(16):
                idx = (indices >> (2 * i)) & 3
                px[bx + (i % 4), by + (i // 4)] = palette[idx]
    return image


def read_header(path: Path) -> dict:
    raw = path.read_bytes()
    if len(raw) < 16:
        raise ValueError(f"file too small: {path}")
    magic = raw[:4]
    if magic != b"RTS3":
        raise ValueError(f"bad magic {magic!r} in {path}")
    params = list(raw[4:8])
    width = int.from_bytes(raw[8:12], "little")
    height = int.from_bytes(raw[12:16], "little")
    mip_count = params[3]
    table_end = 16 + mip_count * 8
    if len(raw) < table_end:
        raise ValueError(f"file too small for mip table: {path}")
    mips = []
    for level in range(mip_count):
        offset, length = struct.unpack_from("<II", raw, 16 + level * 8)
        side_w = max(width >> level, 4)
        side_h = max(height >> level, 4)
        expected = (side_w // 4) * (side_h // 4) * 8
        if length < expected:
            raise ValueError(
                f"mip {level} payload too short: {length} < {expected} in {path}"
            )
        if offset + expected > len(raw):
            raise ValueError(f"mip {level} range outside file in {path}")
        mips.append({"offset": offset, "length": length, "width": side_w, "height": side_h})
    return {"raw": raw, "params": params, "width": width, "height": height, "mips": mips}


def read_ddt(path: Path, level: int = 0) -> Image.Image:
    header = read_header(path)
    if level >= len(header["mips"]):
        raise ValueError(f"level {level} not present in {path}")
    mip = header["mips"][level]
    data = header["raw"][mip["offset"]:mip["offset"] + mip["length"]]
    image = decode_dxt1_image(data, mip["width"], mip["height"])
    image.info["params"] = header["params"]
    image.info["level"] = level
    image.info["declared_size"] = (header["width"], header["height"])
    return image


def main() -> None:
    parser = argparse.ArgumentParser(description="Decode RTS3 DDT (DXT1) to PNG.")
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--level", type=int, default=0)
    args = parser.parse_args()
    image = read_ddt(args.input, args.level)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    image.save(args.output, format="PNG")
    print({
        "input": str(args.input),
        "output": str(args.output),
        "params": image.info["params"],
        "declared_size": image.info["declared_size"],
        "decoded_size": image.size,
        "level": image.info["level"],
    })


if __name__ == "__main__":
    main()
