"""DDT content predeploy gate (universal engine, zero asset branches).

Companion to gr2_predeploy_gate.py: that gate checks the model and whether
texture *references* resolve; this gate checks the texture *content* — the
failure classes that slipped through twice already:
  - transparent atlas regions AI-filled with white (market Age2 con texture)
  - near-random noise shipped as a "verified" normal map (rocket_wagon_b)
  - container params outside every convention the game/Resource Manager
    actually renders correctly (v1 washed-out incident)
  - AI watermark baked into a deployed atlas

Tier 1 universal hard rules run for ANY DDT. Tier 2 checks activate from
contract data only (reference texture, content class, alpha policy).
No reference declared -> Tier 2 skipped with a known_unknown note.

Usage:
  ddt_predeploy_gate.py <candidate.ddt> --contract <contract.json> [--report out.json]

Contract JSON fields (all optional except where noted):
  scope              "self-produced" | "official-byte-copy" (copy: T1 container
                     checks only, content rules skipped)
  reference          path to a verified-working same-slot texture (template)
  alpha_tolerance    max |transparent_frac(candidate) - transparent_frac(ref)|
                     (default 0.01; also enables cutout pairing when ref has alpha)
  params_expected    [b0,b1,b2] lock for the RTS3 param bytes
  size_expected      [width, height]
  mips_expected      int
  content            "basecolor" | "normal" | "masks" | "details"
                     (normal: channel + endpoint stats; masks/details: no white budget)
  max_white_frac     fail when opaque near-white fraction exceeds this (default 0.15)
  noise_ceiling      fail when zlib payload ratio exceeds this (default 0.93)
  alpha_policy       "opaque" | "cutout"     (cutout requires real transparent px)
  source_png         original art for a decode-vs-source note (never a hard check)
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
import zlib
from pathlib import Path

from PIL import Image

KNOWN_FORMAT_BYTES = {4, 5, 8, 9}  # bc1, bc1+1bit-alpha, bc3, bc3-hq (RTS3 dialect)


def from_565(c: int) -> tuple[int, int, int]:
    return (((c >> 11) & 31) * 255 // 31, ((c >> 5) & 63) * 255 // 63, (c & 31) * 255 // 31)


def decode_level0(raw: bytes, w: int, h: int, off: int, ln: int, dxt5: bool,
                  punchthrough: bool) -> Image.Image:
    """Decode one mip level of BC1/BC3 payload. BC1 with format byte 5 uses
    1-bit alpha blocks (c0<=c1, index 3 = transparent) when punchthrough=True."""
    data = raw[off:off + ln]
    img = Image.new("RGBA", (w, h))
    px = img.load()
    step = 16 if dxt5 else 8
    pos = 0
    for by in range(0, h, 4):
        for bx in range(0, w, 4):
            if dxt5:
                a0, a1 = data[pos], data[pos + 1]
                abits = int.from_bytes(data[pos + 2:pos + 8], "little")
                if a0 > a1:
                    alpha = [a0, a1] + [((7 - i) * a0 + i * a1) // 7 for i in range(1, 7)]
                else:
                    alpha = [a0, a1] + [((5 - i) * a0 + i * a1) // 5 for i in range(1, 5)] + [0, 255]
                coff = pos + 8
            else:
                alpha = [255] * 8
                coff = pos
            c0, c1, idx = struct.unpack_from("<HHI", data, coff)
            p0, p1 = from_565(c0), from_565(c1)
            if not dxt5 and punchthrough and c0 <= c1:
                pal = [p0, p1, tuple((p0[k] + p1[k]) // 2 for k in range(3)), None]
            else:
                pal = [p0, p1,
                       tuple((2 * p0[k] + p1[k]) // 3 for k in range(3)),
                       tuple((p0[k] + 2 * p1[k]) // 3 for k in range(3))]
            for i in range(16):
                ci = (idx >> (2 * i)) & 3
                rgb = pal[ci]
                if rgb is None:
                    px[bx + (i % 4), by + (i // 4)] = (0, 0, 0, 0)
                else:
                    a = alpha[(abits >> (3 * i)) & 7] if dxt5 else 255
                    px[bx + (i % 4), by + (i // 4)] = (rgb[0], rgb[1], rgb[2], a)
            pos += step
    return img


def load_ddt(path: Path) -> dict:
    raw = path.read_bytes()
    if len(raw) < 16 or raw[:4] != b"RTS3":
        raise RuntimeError(f"not an RTS3 ddt: {path}")
    params = list(raw[4:8])
    w = int.from_bytes(raw[8:12], "little")
    h = int.from_bytes(raw[12:16], "little")
    mips = params[3]
    table_ok = w > 0 and h > 0 and mips >= 1 and len(raw) >= 16 + mips * 8
    levels = []
    if table_ok:
        for m in range(mips):
            off = int.from_bytes(raw[16 + m * 8:20 + m * 8], "little")
            ln = int.from_bytes(raw[20 + m * 8:24 + m * 8], "little")
            levels.append((off, ln))
        table_ok = all(0 <= o <= len(raw) and 0 < l <= len(raw) - o for o, l in levels)
    return {"raw": raw, "params": params, "w": w, "h": h, "mips": mips,
            "levels": levels, "table_ok": table_ok}


def codec_of(ddt: dict) -> str | None:
    """Classify level-0 payload: 'bc1' (8B blocks) or 'bc3' (16B blocks).
    Format byte 9 files in the wild carry BC3 payloads too (RTS3 dialect)."""
    if not ddt["table_ok"]:
        return None
    w, h = ddt["w"], ddt["h"]
    blocks = (w // 4) * (h // 4)
    ln = ddt["levels"][0][1]
    if ln == blocks * 8:
        return "bc1"
    if ln == blocks * 16:
        return "bc3"
    return None


def decode_ddt(ddt: dict) -> Image.Image:
    codec = codec_of(ddt)
    if codec is None:
        raise RuntimeError("level-0 payload size matches neither BC1 nor BC3")
    off, ln = ddt["levels"][0]
    return decode_level0(ddt["raw"], ddt["w"], ddt["h"], off, ln,
                         dxt5=(codec == "bc3"), punchthrough=(ddt["params"][2] == 5))


def stats_of(img: Image.Image) -> dict:
    buf = img.tobytes()  # RGBA, 4 bytes/px
    n = len(buf) // 4
    if n == 0:
        return {"n": 0, "transparent_frac": 0.0, "white_frac": 0.0, "rgb_mean": (0.0, 0.0, 0.0)}
    transparent = white = 0
    rs = gs = bs = on = 0
    for i in range(0, len(buf), 4):
        a = buf[i + 3]
        if a < 10:
            transparent += 1
            continue
        r, g, b = buf[i], buf[i + 1], buf[i + 2]
        if a >= 128:
            on += 1
            rs += r
            gs += g
            bs += b
            if r > 235 and g > 235 and b > 235:
                white += 1
    if on == 0:
        for i in range(0, len(buf), 4):
            r, g, b = buf[i], buf[i + 1], buf[i + 2]
            rs += r
            gs += g
            bs += b
            if r > 235 and g > 235 and b > 235:
                white += 1
        on = n
    on = max(on, 1)
    return {"n": n, "transparent_frac": transparent / n, "white_frac": white / n,
            "rgb_mean": (rs / on, gs / on, bs / on)}


def block_endpoint_frac(ddt: dict) -> float | None:
    """Fraction of DXT color blocks in 3-color/1-bit-alpha mode (c0<=c1).
    Clean encodes are ~0; random data is ~40%."""
    codec = codec_of(ddt)
    if codec != "bc3":
        return None
    off, ln = ddt["levels"][0]
    data = ddt["raw"][off:off + ln]
    blocks = len(data) // 16
    bad = 0
    for i in range(blocks):
        c0, c1 = struct.unpack_from("<HH", data, i * 16 + 8)
        if c0 <= c1:
            bad += 1
    return bad / blocks if blocks else None


def noise_ratio(ddt: dict) -> float:
    off, ln = ddt["levels"][0]
    payload = ddt["raw"][off:off + ln]
    return len(zlib.compress(payload, 6)) / len(payload)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("candidate")
    parser.add_argument("--contract", required=True)
    parser.add_argument("--report")
    args = parser.parse_args()
    candidate = Path(args.candidate)
    contract = json.loads(Path(args.contract).read_text(encoding="utf-8-sig"))
    scope = contract.get("scope", "self-produced")
    checks: dict[str, bool] = {}
    notes: list[str] = []

    ddt = load_ddt(candidate)

    # ---- T0 contract enum strictness: a typo must fail loudly, not silently
    # skip the check it was meant to enable ----
    for key, allowed in (("scope", {"self-produced", "official-byte-copy"}),
                         ("content", {"basecolor", "normal", "masks", "details"}),
                         ("alpha_policy", {"opaque", "cutout"})):
        if contract.get(key) is not None and contract[key] not in allowed:
            notes.append(f"contract {key}={contract[key]!r} not in {sorted(allowed)}")
            checks["contract_enums_valid"] = False

    # ---- T1.1 container sanity ----
    checks["container_sane"] = ddt["table_ok"]
    if not ddt["table_ok"]:
        notes.append("RTS3 header or mip table out of bounds")

    # ---- T1.2 dimensions: multiple of 4, power of two, sane mips ----
    w, h, mips = ddt["w"], ddt["h"], ddt["mips"]
    def pot(v: int) -> bool:
        return v > 0 and (v & (v - 1)) == 0
    checks["dimensions_valid"] = bool(w % 4 == 0 and h % 4 == 0 and pot(w) and pot(h) and mips >= 1)

    # ---- T1.2b mip chain: per-level payload sizes, ordering, no overlap ----
    codec = codec_of(ddt)
    if ddt["table_ok"] and codec:
        step = 8 if codec == "bc1" else 16
        prev_end = -1
        for m, (off, ln) in enumerate(ddt["levels"]):
            lw, lh = max(4, w >> m), max(4, h >> m)
            expected = (lw // 4) * (lh // 4) * step
            if ln != expected or off < prev_end:
                checks["mip_chain_valid"] = False
                notes.append(f"mip {m}: length {ln} != expected {expected}, or overlapping offset")
                break
            prev_end = off + ln

    # ---- T1.3 format byte in the known-working set (contract may pin exact) ----
    fmt = ddt["params"][2]
    if contract.get("params_expected") is not None:
        checks["params_match_contract"] = ddt["params"][:3] == list(contract["params_expected"])
        if not checks["params_match_contract"]:
            notes.append(f"params {ddt['params'][:3]} != contract {contract['params_expected']}")
    else:
        checks["format_byte_known"] = fmt in KNOWN_FORMAT_BYTES
        if not checks["format_byte_known"]:
            notes.append(f"format byte {fmt} outside known-working set {sorted(KNOWN_FORMAT_BYTES)}")

    # ---- T1.3b format byte vs actual payload layout ----
    if codec:
        header_bc1 = fmt in (4, 5)
        if (codec == "bc1") != header_bc1:
            checks["format_matches_payload"] = False
            notes.append(f"format byte {fmt} implies {'BC1' if header_bc1 else 'BC3'} "
                         f"but payload layout is {codec}")

    # ---- T1.4 decodable + content stats ----
    img = None
    if checks["container_sane"] and codec_of(ddt):
        try:
            img = decode_ddt(ddt)
            checks["decodable"] = True
        except Exception as exc:  # noqa: BLE001
            checks["decodable"] = False
            notes.append(f"level-0 decode failed: {exc}")
    elif checks["container_sane"]:
        checks["decodable"] = False
        notes.append("payload size matches neither BC1 nor BC3 block layout")

    if scope == "official-byte-copy":
        notes.append("official byte-copy: content rules skipped by scope declaration")
        report = {"candidate": str(candidate), "contract": str(args.contract),
                  "scope": scope, "checks": checks, "notes": notes,
                  "passed": all(checks.values())}
        if args.report:
            Path(args.report).parent.mkdir(parents=True, exist_ok=True)
            Path(args.report).write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 0 if all(checks.values()) else 1

    # ---- T1.5 noise ceiling (rocket_wagon_b class: near-random payload) ----
    if checks.get("decodable"):
        ratio = noise_ratio(ddt)
        ceiling = float(contract.get("noise_ceiling", 0.93))
        checks["noise_below_ceiling"] = ratio <= ceiling
        notes.append(f"zlib payload ratio {ratio:.3f} (ceiling {ceiling}; clean textures 0.4-0.85)")

    # ---- T1.6 white budget (market white-fill class; basecolor only — masks/AO
    # and detail channels may legitimately be white-heavy) ----
    content = contract.get("content")
    if img is not None:
        st = stats_of(img)
        if content in {"masks", "details"}:
            notes.append(f"white budget skipped ({content} content class)")
        else:
            if content is None:
                notes.append("content undeclared — white budget applied assuming basecolor")
            max_white = float(contract.get("max_white_frac", 0.15))
            checks["white_within_budget"] = st["white_frac"] <= max_white
            notes.append(f"opaque near-white {st['white_frac'] * 100:.1f}% (budget {max_white * 100:.0f}%)")

    # ---- T1.7 alpha policy ----
    if img is not None and contract.get("alpha_policy"):
        pol = contract["alpha_policy"]
        tf = st["transparent_frac"]
        if pol == "opaque":
            checks["alpha_policy_opaque"] = tf < 0.001
        elif pol == "cutout":
            checks["alpha_policy_cutout"] = tf > 0.001
            if not checks["alpha_policy_cutout"]:
                notes.append("material is cutout (alpha-tested) but texture carries no transparent pixels")

    # ---- T2.0 explicit container locks (independent of reference) ----
    if contract.get("size_expected"):
        checks["size_match"] = [w, h] == list(contract["size_expected"])
        if not checks["size_match"]:
            notes.append(f"size {w}x{h} != contract {contract['size_expected']}")
    if contract.get("mips_expected"):
        checks["mips_match"] = mips == int(contract["mips_expected"])
        if not checks["mips_match"]:
            notes.append(f"mips {mips} != contract {contract['mips_expected']}")

    # ---- T2.1 reference template: alpha mask (total + spatial) + container ----
    reference = contract.get("reference")
    if reference:
        ref_path = Path(reference)
        ref_ddt = load_ddt(ref_path)
        ref_img = decode_ddt(ref_ddt)
        ref_st = stats_of(ref_img)
        checks["reference_decodable"] = True
        if not contract.get("size_expected"):
            checks["size_match_reference"] = (w, h) == (ref_ddt["w"], ref_ddt["h"])
        if img is not None:
            tol = float(contract.get("alpha_tolerance", 0.01))
            dev = abs(st["transparent_frac"] - ref_st["transparent_frac"])
            notes.append(f"transparent frac {st['transparent_frac'] * 100:.2f}% vs reference "
                         f"{ref_st['transparent_frac'] * 100:.2f}% (tol {tol * 100:.1f}%)")
            if (w, h) == (ref_ddt["w"], ref_ddt["h"]):
                # Spatial match: a flipped/shifted mask with the same transparent
                # AREA must still fail — compare per-pixel cutout masks.
                cb, rb = img.tobytes(), ref_img.tobytes()
                mism = sum(1 for i in range(3, len(cb), 4)
                           if (cb[i] < 128) != (rb[i] < 128)) / (len(cb) // 4)
                checks["alpha_mask_matches_reference"] = dev <= tol and mism <= tol
                notes.append(f"alpha mask spatial mismatch {mism * 100:.2f}% (tol {tol * 100:.1f}%)")
            else:
                checks["alpha_mask_matches_reference"] = dev <= tol
    else:
        if scope == "self-produced":
            notes.append("KNOWN_UNKNOWN: no reference texture declared; Tier-2 template checks skipped")

    # ---- T2.2 normal-map content class ----
    if contract.get("content") == "normal" and img is not None:
        r, g, b = st["rgb_mean"]
        checks["normal_channels_sane"] = b > r and b > g
        ep = block_endpoint_frac(ddt)
        if ep is not None:
            checks["normal_endpoints_sane"] = ep <= 0.10
            notes.append(f"normal map: rgb_mean=({r:.0f},{g:.0f},{b:.0f}), "
                         f"3-color blocks {ep * 100:.1f}% (clean officials ~0-5%, noise ~40%)")

    # ---- T3.1 watermark heuristic (note only) ----
    if img is not None:
        cw, ch = int(w * 0.18), int(h * 0.05)
        if cw > 0 and ch > 0:
            corner = img.crop((w - cw, h - ch, w, h))
            cst = stats_of(corner)
            if cst["white_frac"] > 0.01 and cst["white_frac"] > 3 * max(st["white_frac"], 1e-6):
                notes.append(f"WARNING: bottom-right corner near-white {cst['white_frac'] * 100:.1f}% "
                             f"is {cst['white_frac'] / max(st['white_frac'], 1e-6):.0f}x the global rate — "
                             "possible embedded watermark/logo")

    # ---- T3.2 roundtrip vs source art (note only) ----
    if img is not None and contract.get("source_png"):
        src = Image.open(contract["source_png"]).convert("RGBA").resize((w, h))
        sb, cb = src.tobytes(), img.tobytes()
        diff = sum(abs(sb[i + k] - cb[i + k]) for i in range(0, len(sb), 4) for k in range(3)) / (len(sb) // 4 * 3)
        notes.append(f"decode-vs-source mean abs channel diff {diff:.1f}/255")

    passed = all(checks.values())
    report = {"candidate": str(candidate), "contract": str(args.contract),
              "scope": scope, "checks": checks, "notes": notes, "passed": passed}
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
