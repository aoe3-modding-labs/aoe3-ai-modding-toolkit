"""Synthetic BAR and animfile tests for the public read-only tool group."""
from __future__ import annotations

import mmap
import os
import shutil
import struct
import sys
from pathlib import Path
from unittest import mock

import lz4.block
import pytest

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "scripts" / "tools"
sys.path.insert(0, str(TOOLS))

import animfile_predeploy_gate as gate
import bar_archive
import game_bar_files


def build_bar(entries: list[tuple[str, bytes, int]], version: int = 6) -> bytes:
    encoded = []
    for name, payload, compressed in entries:
        if compressed:
            block = lz4.block.compress(payload, store_size=False)
            raw = struct.pack("<4sIII", b"alz4", len(payload), len(block), 1) + block
        else:
            raw = payload
        encoded.append((name, raw))

    root_name = "art"
    table = bytearray(struct.pack("<I", len(root_name)) + root_name.encode("utf-16-le"))
    table.extend(struct.pack("<I", len(encoded)))

    def record(offset: int, size: int, name: str, compressed: int) -> bytes:
        rec = bytearray(struct.pack("<q" if version > 3 else "<i", offset))
        rec.extend(struct.pack("<ii", size, size))
        if version >= 5:
            rec.extend(b"\x00" * 4)
        if version < 6:
            rec.extend(b"\x00" * 8)
        rec.extend(struct.pack("<I", len(name)) + name.encode("utf-16-le"))
        if version > 3:
            rec.extend(struct.pack("<I", compressed))
        return bytes(rec)

    table_len = len(table) + sum(len(record(0, len(raw), name, 0)) for name, raw in encoded)
    table_offset = 284 + (12 if version > 3 else 4)
    offset = table_offset + table_len
    for name, raw in encoded:
        compressed = int(raw[:4] == b"alz4")
        table.extend(record(offset, len(raw), name, compressed))
        offset += len(raw)
    header = bytearray(b"ESPN" + struct.pack("<I", version))
    header.extend(b"\x00" * (284 - len(header)))
    if version > 3:
        header.extend(struct.pack("<Iq", 0, table_offset))
    else:
        header.extend(struct.pack("<i", table_offset))
    return bytes(header + table + b"".join(raw for _name, raw in encoded))


def write_bar(path: Path, entries: list[tuple[str, bytes, int]], version: int = 6) -> None:
    path.write_bytes(build_bar(entries, version))


def test_bar_plain_compressed_and_legacy_layout(tmp_path):
    plain = b"plain-payload"
    packed = b"compressed-payload" * 20
    data = build_bar([
        ("units\\test\\plain.ddt", plain, 0),
        ("units\\test\\packed.ddt", packed, 1),
    ])
    with mmap.mmap(-1, len(data)) as mm:
        mm.write(data)
        mm.seek(0)
        root, entries = bar_archive.iter_bar_entries(mm)
    assert root == "art"
    for (_name, offset, size, compressed), expected in zip(entries, (plain, packed)):
        assert game_bar_files.payload(data, offset, size, compressed) == expected

    legacy = build_bar([("units\\legacy\\old.ddt", b"legacy", 0)], version=3)
    with mmap.mmap(-1, len(legacy)) as mm:
        mm.write(legacy)
        mm.seek(0)
        entries = bar_archive.read_entries(mm)
    assert entries[0][0] == "units\\legacy\\old.ddt"


def test_path_index_and_cli_output_containment(tmp_path):
    bar_root = tmp_path / "bars"
    bar_root.mkdir()
    payload = b"synthetic-model"
    write_bar(bar_root / "Data.bar", [
        ("units\\hero\\sage_idle_a.gr2", payload, 0),
        ("textures\\shared\\wood.ddt", b"texture", 1),
    ])
    assert game_bar_files.path_index(bar_root) == {
        "units\\hero\\sage_idle_a.gr2", "textures\\shared\\wood.ddt",
    }

    out_root = Path.cwd() / "artifacts" / f"_core_bar_{os.getpid()}"
    escape = Path.cwd() / f"_core_bar_escape_{os.getpid()}"
    try:
        out_dir = out_root / "needle"
        with mock.patch.object(sys, "argv", [
            "game_bar_files.py", "--needle", "sage_idle_a", "--ext", ".gr2",
            "--bar-root", str(bar_root), "--out-dir", str(out_dir),
        ]):
            game_bar_files.main()
        extracted = list(out_dir.iterdir())
        assert len(extracted) == 1
        assert extracted[0].read_bytes() == payload

        outside = tmp_path / "new_outside_directory"
        with mock.patch.object(sys, "argv", [
            "game_bar_files.py", "--needle", "sage", "--ext", ".gr2",
            "--bar-root", str(bar_root), "--out-dir", str(outside),
        ]):
            with pytest.raises(SystemExit):
                game_bar_files.main()
        assert not outside.exists()

        traversal = Path.cwd() / "artifacts" / ".." / escape.name
        with mock.patch.object(sys, "argv", [
            "game_bar_files.py", "--needle", "sage", "--ext", ".gr2",
            "--bar-root", str(bar_root), "--out-dir", str(traversal),
        ]):
            with pytest.raises(SystemExit):
                game_bar_files.main()
        assert not escape.exists()
    finally:
        shutil.rmtree(out_root, ignore_errors=True)
        shutil.rmtree(escape, ignore_errors=True)


def write_animfile(path: Path, refs: list[str], newline: str = "\r\n") -> None:
    lines = ["<animfile>", "  <component>ModelComp"]
    lines.append(f'    <assetreference type="TMModel"><file>{refs[0]}</file></assetreference>')
    lines.append("  </component>")
    for index, ref in enumerate(refs[1:], 1):
        lines.append(f'  <anim>Idle{index}<assetreference type="TMAnimation"><file>{ref}</file></assetreference></anim>')
    lines.append("</animfile>")
    path.write_bytes((newline.join(lines) + newline).encode("utf-8"))


def test_animfile_resolves_mod_bar_and_explicit_unpack(tmp_path):
    bar_root = tmp_path / "game_art"
    bar_root.mkdir()
    write_bar(bar_root / "Data.bar", [("units\\test\\game_anim.gr2", b"g", 0)])
    mod_root = tmp_path / "mod"
    (mod_root / "art" / "units" / "test").mkdir(parents=True)
    (mod_root / "art" / "units" / "test" / "mymod_model.gr2").write_bytes(b"m")
    official = tmp_path / "official"
    (official / "units" / "test").mkdir(parents=True)
    (official / "units" / "test" / "unpack_anim.gr2").write_bytes(b"u")
    xml = tmp_path / "candidate.xml"
    write_animfile(xml, [
        "units\\test\\mymod_model", "units\\test\\game_anim", "units\\test\\unpack_anim",
    ])
    report = gate.check(xml, mod_root, bar_root=bar_root, official_unpack=official)
    assert report["passed"], report
    assert "official-unpack" in "".join(report["notes"])


def test_animfile_rejects_missing_reference_and_bare_lf(tmp_path):
    mod_root = tmp_path / "mod"
    (mod_root / "art").mkdir(parents=True)
    xml = tmp_path / "bad.xml"
    write_animfile(xml, ["units\\test\\missing"], newline="\n")
    report = gate.check(xml, mod_root, use_bars=False)
    assert not report["passed"]
    assert not report["checks"]["animfile_crlf_only"]
    assert not report["checks"]["animfile_refs_resolve"]


def test_material_and_attachment_rules(tmp_path):
    good = tmp_path / "good.material"
    good.write_bytes(b"<material>\r\n  <submaterial name=\"matA\" />\r\n</material>\r\n")
    assert gate.check_material(good)["passed"]
    bad = tmp_path / "bad.material"
    bad.write_bytes(b"<material>\n  <submaterial name=\"matA\" />\n</material>\n")
    assert not gate.check_material(bad)["passed"]

    mod_root = tmp_path / "mod"
    (mod_root / "art" / "units" / "test").mkdir(parents=True)
    (mod_root / "art" / "units" / "test" / "model.gr2").write_bytes(b"m")
    xml = tmp_path / "attachment.xml"
    xml.write_bytes(
        b"<animfile>\r\n  <component>ModelComp\r\n"
        b'    <assetreference type="GrannyModel"><file>units\\test\\model</file></assetreference>\r\n'
        b'    <attach a="missing" frombone="bone_a" tobone="Bip01" />\r\n'
        b"  </component>\r\n</animfile>\r\n"
    )
    report = gate.check(xml, mod_root, use_bars=False)
    assert not report["checks"]["attachments_defined"]
