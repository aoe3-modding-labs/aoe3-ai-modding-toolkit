"""Build a tiny Havok tagfile in memory and verify the real parser and CLI."""
from __future__ import annotations

import json
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "scripts" / "tools"
sys.path.insert(0, str(TOOLS))

from havok_tagfile import Tagfile


def encode_varint(value: int) -> bytes:
    assert 0 <= value < 128
    return bytes((value,))


def section(name: str, payload: bytes, flags: int = 0x40000000) -> bytes:
    size = 8 + len(payload)
    return struct.pack(">I", size | flags) + name.encode("ascii") + payload


def synthetic_hkt() -> bytes:
    tstr = b"\x00hkpRigidBody"
    tna1 = encode_varint(2) + encode_varint(1) + encode_varint(0)
    fstr = b""
    tbdy = b"".join((
        encode_varint(1), encode_varint(0), encode_varint(9),
        encode_varint(7), encode_varint(0), encode_varint(1), encode_varint(0),
    ))
    type_section = section("TYPE", b"".join((
        section("TSTR", tstr), section("TNA1", tna1), section("FSTR", fstr),
        section("TBDY", tbdy), section("TPAD", b""),
    )), 0)
    item = section("ITEM", struct.pack("<III", 0, 0, 0) + struct.pack("<III", 1 | (1 << 28), 0, 1))
    return section("TAG0", b"".join((
        section("SDKV", b"2018"), section("DATA", b""), type_section, section("INDX", item, 0),
    )), 0)


def test_tagfile_report_and_selftest_cli(tmp_path):
    path = tmp_path / "synthetic.hkt"
    path.write_bytes(synthetic_hkt())
    tagfile = Tagfile(path)
    report = tagfile.report()
    assert report["counts"] == {"hkpRigidBody": 1}
    assert tagfile.get(1) == {}

    proc = subprocess.run(
        [sys.executable, str(TOOLS / "havok_tagfile.py"), str(path), "--selftest"],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    summary = json.loads(proc.stdout)
    assert summary["ok"] is True
    assert summary["type_count"] == 1
    assert summary["item_count"] == 1
    assert summary["rigid_body_items"] == 1


def test_tagfile_rejects_truncated_input(tmp_path):
    path = tmp_path / "broken.hkt"
    path.write_bytes(b"BAD")
    with pytest.raises(Exception):
        Tagfile(path)
