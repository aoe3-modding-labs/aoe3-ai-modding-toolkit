"""Pre-deploy gate for self-written animfiles (and any deployed mod XML).

Why this exists: one mistyped closing tag in a hand-written animfile made the whole
unit invisible in game, and a typo'd `<file>` path does the same silently — neither
is covered by the GR2 gate, which only inspects model files.  This gate parses the
XML and resolves every referenced asset against, in order: the mod itself, the
**installed game archives** (the only ground truth; the local unpacked tree is
partial), then the local unpack as a fallback.

Usage:
  python scripts/tools/animfile_predeploy_gate.py <file.xml> --mod-root <ROOT> [--json]

Non-animfile XML (protomods.xml and friends) is checked for well-formedness only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# The archives store compiled text assets as `<path>.xml.xmb` / `<path>.particle.xmb`,
# so a bare ref must be probed both ways or a perfectly good reference reads as missing.
ART_SUFFIXES = [".gr2", ".xml", ".composite", ".particle", ".material", ".ddt", ".tga", ".srf", ".nif"]
PROBES = [s + tail for s in ART_SUFFIXES + [""] for tail in ("", ".xmb", ".XMB")]
OFFICIAL_UNPACK = Path(os.environ["AOE3_OFFICIAL_UNPACK"]) if os.environ.get("AOE3_OFFICIAL_UNPACK") else None


@lru_cache(maxsize=4)
def game_index(bar_root: str, glob: str) -> frozenset[str]:
    from game_bar_files import path_index

    return frozenset(path_index(Path(bar_root), glob))


def refs_of(root: ET.Element) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag in ("file", "include") and (el.text or "").strip():
            out.append((tag, el.text.strip()))
    return out


def resolve(
    ref: str,
    mod_art: Path,
    bars: frozenset[str],
    official_unpack: Path | None = None,
) -> str:
    """Return 'mod' | 'game-archive' | 'official-unpack' | 'MISSING' for one reference."""
    rel = ref.replace("/", "\\")
    # PopcornFX animfile paths are relative to this archive directory, e.g.
    # smoke\collapse_smoke_5x5.pkfx. They are not ordinary art-rooted files.
    if rel.lower().endswith(".pkfx") and not rel.lower().startswith("popcornfx\\particles\\"):
        rooted = "popcornfx\\particles\\" + rel
        where = resolve(rooted, mod_art, bars, official_unpack)
        if where != "MISSING":
            return where
    posix = rel.replace("\\", "/")
    mod_base = mod_art / posix
    for suffix in PROBES:
        if (mod_base.parent / (mod_base.name + suffix)).is_file():
            return "mod"
    for suffix in PROBES:
        if (rel + suffix).lower() in bars:
            return "game-archive"
    unpack = official_unpack if official_unpack is not None else OFFICIAL_UNPACK
    if unpack is not None:
        probe = unpack / posix
        for suffix in PROBES:
            if (probe.parent / (probe.name + suffix)).is_file():
                return "official-unpack"
    return "MISSING"


def check_crlf_bytes(raw: bytes) -> tuple[bool, int, int, int]:
    """Return (is_crlf_only, crlf_count, bare_lf_count, bare_cr_count)."""
    crlf = raw.count(b"\r\n")
    bare_lf = raw.count(b"\n") - crlf
    bare_cr = raw.count(b"\r") - crlf
    return (bare_lf == 0 and bare_cr == 0), crlf, bare_lf, bare_cr


def check_material(path: Path) -> dict:
    """Validate a .material sidecar XML for well-formedness, root tag, and pure CRLF."""
    checks: dict[str, bool] = {}
    notes: list[str] = []
    raw = path.read_bytes()
    try:
        root = ET.fromstring(raw.decode("utf-8-sig"))
        checks["xml_well_formed"] = True
    except (UnicodeDecodeError, ET.ParseError) as exc:
        return {"passed": False, "checks": {"xml_well_formed": False},
                "notes": [f"parse error: {exc}"]}

    is_material = root.tag == "material"
    checks["is_material"] = is_material
    if not is_material:
        notes.append(f"expected root <material>, got <{root.tag}>")

    crlf_ok, crlf, bare_lf, bare_cr = check_crlf_bytes(raw)
    checks["material_crlf_only"] = crlf_ok
    if not crlf_ok:
        notes.append(
            f".material has non-CRLF line endings (crlf={crlf}, bare_lf={bare_lf}, bare_cr={bare_cr}); "
            "write pure Windows CRLF (\\r\\n)"
        )
    return {"passed": all(checks.values()), "checks": checks, "notes": notes}


def check(path: Path, mod_root: Path, use_bars: bool = True,
          candidate_root: Path | None = None,
          bar_root: Path | None = None,
          official_unpack: Path | None = None,
) -> dict:
    checks: dict[str, bool] = {}
    notes: list[str] = []
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
        root = ET.fromstring(text)
        checks["xml_well_formed"] = True
    except (UnicodeDecodeError, ET.ParseError) as exc:
        return {"passed": False, "checks": {"xml_well_formed": False},
                "notes": [f"parse error: {exc}"]}

    is_animfile = root.tag == "animfile"
    checks["is_animfile"] = is_animfile
    if not is_animfile:
        return {"passed": True, "checks": checks,
                "notes": ["not an <animfile>; well-formedness only"]}

    # AoE3 DE's animfile parser silently fails to match multi-line named tags
    # (e.g. <attachment>cape\n<include>, <component>ModelComp\n, <anim>Idle\n)
    # when terminated by bare LF instead of Windows CRLF (PITFALLS #12; 2026-11-23/27).
    crlf_ok, crlf, bare_lf, bare_cr = check_crlf_bytes(raw)
    checks["animfile_crlf_only"] = crlf_ok
    if not crlf_ok:
        lf_named = re.findall(r"<(?:attachment|component|anim|submodel)>[^<\r\n]+\n\s*<", text)
        detail = f"; bare-LF named tags={lf_named[:4]}" if lf_named else ""
        notes.append(
            f"animfile has non-CRLF line endings (crlf={crlf}, bare_lf={bare_lf}, bare_cr={bare_cr}){detail}"
        )

    bars: frozenset[str] = frozenset()
    if use_bars:
        try:
            if bar_root is None:
                from game_bar_files import BAR_DIR

                bar_root = BAR_DIR
            bars = game_index(str(bar_root), "*.bar")
        except Exception as exc:  # noqa: BLE001
            notes.append(f"game archive index unavailable ({exc}); mod+unpack only")

    mod_art = mod_root / "art"
    candidate_art = candidate_root / "art" if candidate_root is not None else None
    missing: list[str] = []
    served: dict[str, int] = {}
    for kind, ref in refs_of(root):
        # includes are art-rooted like <file>; some refs already carry an art prefix
        candidate = ref[4:] if ref.lower().startswith("art" + "\\" + "units") else ref
        where = resolve(candidate, mod_art, bars, official_unpack)
        if where == "MISSING" and candidate_art is not None:
            where = resolve(candidate, candidate_art, frozenset(), official_unpack)
            if where == "mod":
                where = "candidate"
        served[where] = served.get(where, 0) + 1
        if where == "MISSING":
            missing.append(f"{kind}:{ref}")
    checks["animfile_refs_resolve"] = not missing
    if missing:
        notes.append(f"references that resolve nowhere: {missing[:6]}")
    notes.append(f"reference sources: {served}")

    # component names live in element text; a definition carries children (assetreference,
    # tech, attach...), a use inside <anim>/<attachment> is a leaf
    defined = {c.text.strip() for c in root.iter("component")
               if len(c) and (c.text or "").strip()}
    used = {c.text.strip() for c in root.iter("component")
            if not len(c) and (c.text or "").strip()}
    dangling = sorted(used - defined)
    checks["components_defined"] = not dangling
    if dangling:
        notes.append(f"<component> uses without a definition: {dangling}")

    # A <submodel> is only rendered when a top-level <component> reaches it
    # (official pattern: <component>X<submodelref ref="Name"/></component>).
    # A model wrapped only in a submodel, without a top-level component, can
    # remain invisible even when the XML itself is well-formed.
    submodels = {(s.text or "").strip() for s in root.findall("submodel")}
    if submodels:
        top_components = root.findall("component")
        checks["submodel_reached_from_top_component"] = bool(top_components)
        if not top_components:
            notes.append(f"<submodel> {sorted(submodels)} present but no top-level <component>")
    bad_refs = sorted({r.get("ref", "") for r in root.iter("submodelref")} - submodels)
    checks["submodelrefs_resolve"] = not bad_refs
    if bad_refs:
        notes.append(f"<submodelref> to undefined submodels: {bad_refs}")

    # <attach a="X"> silently drops the attachment if X is not defined by an
    # <attachment> element in the same animfile (attachments are not shared across files).
    defined_attachments = {
        (a.text or "").strip().lower()
        for a in root.iter("attachment")
        if (a.text or "").strip()
    }
    used_attachments = {
        el.attrib["a"].strip()
        for el in root.iter("attach")
        if el.attrib.get("a", "").strip()
    }
    dangling_attachments = sorted(
        a for a in used_attachments if a.lower() not in defined_attachments
    )
    checks["attachments_defined"] = not dangling_attachments
    if dangling_attachments:
        notes.append(f"<attach a=...> references undefined <attachment>: {dangling_attachments}")

    return {"passed": all(checks.values()), "checks": checks, "notes": notes}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("xml")
    ap.add_argument("--mod-root", required=True)
    ap.add_argument("--no-bars", action="store_true", help="skip the game archive index")
    ap.add_argument("--bar-root", default="", help="directory containing the installed AoE3 Art .bar files")
    ap.add_argument("--official-unpack", default="", help="optional unpacked Art fallback")
    args = ap.parse_args()
    report = check(
        Path(args.xml),
        Path(args.mod_root),
        use_bars=not args.no_bars,
        bar_root=Path(args.bar_root) if args.bar_root else None,
        official_unpack=Path(args.official_unpack) if args.official_unpack else None,
    )
    report["candidate"] = str(Path(args.xml).resolve())
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
