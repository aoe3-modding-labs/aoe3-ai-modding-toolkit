"""Synthetic tests for the public BC1/BC3 and DDT tools."""
from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "scripts" / "tools"
sys.path.insert(0, str(TOOLS))

import ddt_predeploy_gate as gate
import read_ddt


def color_block() -> bytes:
    return struct.pack("<HHI", 0xF800, 0x07E0, 0)


def write_single_level(path: Path, format_byte: int, payload: bytes) -> None:
    raw = bytearray(b"RTS3")
    raw.extend((0, 0, format_byte, 1))
    raw.extend(struct.pack("<II", 4, 4))
    raw.extend(struct.pack("<II", 24, len(payload)))
    raw.extend(payload)
    path.write_bytes(raw)


def run_gate(candidate: Path, contract_path: Path, contract: dict) -> tuple[int, dict]:
    contract_path.write_text(json.dumps(contract), encoding="utf-8")
    report_path = candidate.with_suffix(".report.json")
    with mock.patch.object(sys, "argv", [
        "ddt_predeploy_gate.py", str(candidate), "--contract", str(contract_path),
        "--report", str(report_path),
    ]):
        code = gate.main()
    return code, json.loads(report_path.read_text(encoding="utf-8"))


def test_read_ddt_decodes_synthetic_bc1(tmp_path):
    path = tmp_path / "red_bc1.ddt"
    write_single_level(path, 4, color_block())
    image = read_ddt.read_ddt(path)
    assert image.size == (4, 4)
    assert image.getpixel((0, 0)) == (255, 0, 0)
    assert image.info["declared_size"] == (4, 4)
    assert image.info["params"] == [0, 0, 4, 1]


def test_gate_decodes_synthetic_bc3_rgba(tmp_path):
    path = tmp_path / "red_bc3.ddt"
    payload = bytes((255, 255)) + b"\x00" * 6 + color_block()
    write_single_level(path, 9, payload)
    ddt = gate.load_ddt(path)
    assert gate.codec_of(ddt) == "bc3"
    image = gate.decode_ddt(ddt)
    assert image.mode == "RGBA"
    assert image.getpixel((0, 0)) == (255, 0, 0, 255)


def test_ddt_gate_passes_valid_contract_and_rejects_format_mismatch(tmp_path):
    candidate = tmp_path / "candidate.ddt"
    write_single_level(candidate, 4, color_block())
    contract = {
        "scope": "self-produced",
        "params_expected": [0, 0, 4],
        "size_expected": [4, 4],
        "mips_expected": 1,
        "content": "basecolor",
        "max_white_frac": 0.0,
        "noise_ceiling": 10.0,
        "alpha_policy": "opaque",
    }
    code, report = run_gate(candidate, tmp_path / "contract.json", contract)
    assert code == 0, report
    assert report["passed"]
    assert report["checks"]["decodable"]

    mismatch = tmp_path / "mismatch.ddt"
    write_single_level(mismatch, 9, color_block())
    code, report = run_gate(mismatch, tmp_path / "mismatch.json", {
        "scope": "self-produced",
        "content": "basecolor",
        "max_white_frac": 1.0,
        "noise_ceiling": 10.0,
    })
    assert code == 1
    assert not report["checks"]["format_matches_payload"]


def make_test_png(path: Path) -> None:
    image = Image.new("RGBA", (8, 4))
    for y in range(4):
        for x in range(8):
            image.putpixel((x, y), (x * 29, y * 61, (x + y) * 17, 255 - x * 7))
    image.save(path)


DOTNET = shutil.which("dotnet")


@pytest.mark.skipif(DOTNET is None, reason="dotnet SDK is not installed")
@pytest.mark.parametrize(("fmt", "format_byte", "block_size"), [("bc1", 4, 8), ("bc3", 9, 16)])
def test_dotnet_encoder_roundtrip_from_source(tmp_path, fmt, format_byte, block_size):
    source = TOOLS / "ddt_bcn_encoder_dotnet"
    work = tmp_path / f"encoder_{fmt}"
    work.mkdir()
    for name in ("Program.cs", "ddt_bcn_encoder_dotnet.csproj"):
        shutil.copy2(source / name, work / name)
    project = work / "ddt_bcn_encoder_dotnet.csproj"
    env = {
        **os.environ,
        "DOTNET_CLI_HOME": str(work / "dotnet_home"),
        "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
        "DOTNET_SKIP_FIRST_TIME_EXPERIENCE": "1",
        "DOTNET_NOLOGO": "1",
    }

    def run(arguments: list[str]) -> subprocess.CompletedProcess:
        proc = subprocess.run(
            [DOTNET, "run", "--project", str(project), "--configuration", "Release", "--", *arguments],
            cwd=work, env=env, capture_output=True, text=True, timeout=180, check=False,
        )
        assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
        return proc

    png = work / "input.png"
    ddt = work / "output.ddt"
    decoded = work / "decoded.png"
    make_test_png(png)
    encode_args = [str(png)]
    if fmt == "bc1":
        encode_args += ["--format", "bc1"]
    encode_args += ["--params", f"0,0,{format_byte}", "--mips", "1", "--output", str(ddt)]
    run(encode_args)

    raw = ddt.read_bytes()
    assert raw[:4] == b"RTS3"
    assert raw[6] == format_byte
    assert raw[7] == 1
    assert struct.unpack_from("<II", raw, 8) == (8, 4)
    assert len(raw) == 24 + 2 * block_size

    run(["--decode", str(ddt), "--output", str(decoded), "--level", "0"])
    with Image.open(decoded) as image:
        assert image.size == (8, 4)
