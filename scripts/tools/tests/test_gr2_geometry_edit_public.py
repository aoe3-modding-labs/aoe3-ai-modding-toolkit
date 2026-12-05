from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[3]
TOOLS_DIR = ROOT / "scripts" / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import gr2_obj_io  # noqa: E402
import gr2_part_edit  # noqa: E402

PART_EDIT = TOOLS_DIR / "gr2_part_edit.py"
TOOL_NAMES = ("gr2_vertex_patch_dotnet", "gr2_units_rescale_dotnet", "gr2_scale_dotnet")
PUBLIC_SOURCES = (
    Path("scripts/tools/gr2_part_edit.py"),
    Path("scripts/tools/gr2_obj_io.py"),
    *(Path("scripts/tools") / name / filename
      for name in TOOL_NAMES
      for filename in ("Program.cs", f"{name}.csproj")),
    Path("scripts/tools/tests/test_gr2_geometry_edit_public.py"),
)
FORBIDDEN_EXPORT_SUFFIXES = {
    ".bin", ".ddt", ".dll", ".exe", ".gr2", ".hkt", ".npy", ".obj", ".pdb"
}
PRIVATE_PATTERNS = (
    re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+[^\s`\"'<>|\\/]+", re.IGNORECASE),
    re.compile(r"\b7656119\d{10}\b"),
    re.compile(
        r"(?:agent[-_]hub|mods[\\/]+local[\\/]|artifacts[\\/]+releases[\\/]|"
        r"docs[\\/]+pipeline[\\/]|user_paths\.json|asset_registry\.json)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
        re.IGNORECASE,
    ),
)
DOTNET = shutil.which("dotnet")
requires_dotnet = pytest.mark.skipif(DOTNET is None, reason=".NET 8 SDK is not available")
requires_windows_x86 = pytest.mark.skipif(
    os.name != "nt" or DOTNET is None,
    reason="the self-contained win-x86 regression executables require Windows and the .NET SDK",
)

SYNTHETIC_OBJ = """\
# synthetic connected-component fixture
o synthShape
v 0 0 0
v 1 0 0
v 0 1 0
v 0 0 1
v 1 1 1
v 10 0 0
v 11 0 0
v 10 1 0
v 10 0 1
v 20 0 0
v 21 0 0
v 20 1 0
v 0 0 0
v 1 0 0
v 0 1 0
f 1 2 3
f 1 4 5
f 6 7 8
f 6 8 9
f 6 9 7
f 7 9 8
f 10 11 12
f 13 14 15
"""

HARNESS_CSPROJ = """\
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net8.0</TargetFramework>
    <ImplicitUsings>enable</ImplicitUsings>
    <Nullable>enable</Nullable>
    <StartupObject>TestHarness</StartupObject>
  </PropertyGroup>
</Project>
"""

GR2_SCALE_HARNESS = r"""using System.Reflection;

internal static class TestHarness
{
    private static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }

    private static object? Invoke(string name, params object?[] arguments)
    {
        var method = typeof(Program).GetMethod(name, BindingFlags.NonPublic | BindingFlags.Static)
            ?? throw new MissingMethodException(name);
        try { return method.Invoke(null, arguments); }
        catch (TargetInvocationException ex) when (ex.InnerException is not null) { throw ex.InnerException; }
    }

    private static void ExpectException<T>(Action action, string message) where T : Exception
    {
        try { action(); }
        catch (Exception ex) when (ex is T) { return; }
        throw new InvalidOperationException(message);
    }

    public static int Main()
    {
        var main = typeof(Program).GetMethod("Main", BindingFlags.NonPublic | BindingFlags.Static)!;
        int platform = (int)main.Invoke(null, new object?[] { new string[] { "in.gr2", "out.gr2", "32", "1", "1", "1" } })!;
        Check(platform == 1, "x64 platform guard");
        var matrix = new float[] { 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 5, 6, 7, 1 };
        var inverse = (float[])Invoke("ScaleInverseWorld", matrix, 2f, 4f, 5f)!;
        Check(inverse.SequenceEqual(new float[] { 0.5f, 0, 0, 0, 0, 0.25f, 0, 0, 0, 0, 0.2f, 0, 5, 6, 7, 1 }),
            "inverse world rows");
        var shear = (float[])Invoke("ScaleBoneShear", new float[] { 1, 0, 0, 0, 1, 0, 0, 0, 1 }, 2f, 4f, 5f)!;
        Check(shear.SequenceEqual(new float[] { 2, 0, 0, 0, 4, 0, 0, 0, 5 }), "shear rows");
        ExpectException<InvalidDataException>(() => Invoke("ScaleInverseWorld", new float[15], 1f, 1f, 1f),
            "short matrix rejected");
        ExpectException<InvalidDataException>(() => Invoke("ScaleBoneShear", new float[8], 1f, 1f, 1f),
            "short shear rejected");
        Console.WriteLine("MANAGED_STUB_PASS gr2_scale");
        return 0;
    }
}
"""

UNITS_RESCALE_HARNESS = r"""using System.Reflection;

internal static class TestHarness
{
    private static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }

    private static object? Invoke(string name, params object?[] arguments)
    {
        var method = typeof(Program).GetMethod(name, BindingFlags.NonPublic | BindingFlags.Static)
            ?? throw new MissingMethodException(name);
        try { return method.Invoke(null, arguments); }
        catch (TargetInvocationException ex) when (ex.InnerException is not null) { throw ex.InnerException; }
    }

    private static void ExpectException<T>(Action action, string message) where T : Exception
    {
        try { action(); }
        catch (Exception ex) when (ex is T) { return; }
        throw new InvalidOperationException(message);
    }

    public static int Main(string[] args)
    {
        string dir = args[0];
        var main = typeof(Program).GetMethod("Main", BindingFlags.NonPublic | BindingFlags.Static)!;
        int platform = (int)main.Invoke(null, new object?[] { new string[] { "in.gr2", "params.json", "out.gr2" } })!;
        Check(platform == 2, "x64 platform guard");
        var identity = (float[])Invoke("Invert3", new float[] { 1, 0, 0, 0, 1, 0, 0, 0, 1 })!;
        Check(identity.SequenceEqual(new float[] { 1, 0, 0, 0, 1, 0, 0, 0, 1 }), "identity inverse");
        var rotation = (float[])Invoke("QuaternionRotationTransposed",
            new float[] { 0f, 0f, (float)Math.Sqrt(0.5), (float)Math.Sqrt(0.5) })!;
        Check(Math.Abs(rotation[0]) < 1e-6 && Math.Abs(rotation[1] - 1) < 1e-6
              && Math.Abs(rotation[3] + 1) < 1e-6 && Math.Abs(rotation[4]) < 1e-6, "z90 rotation");
        var multiply = (float[])Invoke("Multiply3",
            new float[] { 1, 2, 3, 0, 1, 4, 5, 6, 0 },
            new float[] { 1, 0, 0, 0, 1, 0, 0, 0, 1 })!;
        Check(multiply.SequenceEqual(new float[] { 1, 2, 3, 0, 1, 4, 5, 6, 0 }), "identity multiply");
        ExpectException<InvalidDataException>(() => Invoke("Invert3",
            new float[] { 1, 2, 3, 2, 4, 6, 0, 0, 1 }), "singular inverse rejected");
        var p50 = (double)Invoke("Percentile50Norm", new float[] { 3, 4, 0 })!;
        Check(Math.Abs(p50 - 5.0) < 1e-9, "median norm");

        string good = Path.Combine(dir, "good.json");
        File.WriteAllText(good, "{\"scale\":1.5,\"world_pivot\":[0,0,0]}");
        object parsed = Invoke("ParseParams", good)!;
        var scaleProperty = parsed.GetType().GetProperty("scale")!;
        Check((float?)scaleProperty.GetValue(parsed) == 1.5f, "scale parsed");
        Invoke("ValidateParams", parsed);

        string legacy = Path.Combine(dir, "legacy.json");
        File.WriteAllText(legacy, "{\"scale\":1.0,\"donor_base_es\":[0,0,0],\"translation_common_m\":[0,0,0],\"translation_damage_raw\":[0,0,0]}");
        Invoke("ValidateParams", Invoke("ParseParams", legacy)!);

        string typo = Path.Combine(dir, "typo.json");
        File.WriteAllText(typo, "{\"scael\":2.0}");
        ExpectException<InvalidDataException>(() => Invoke("ParseParams", typo), "typo key rejected");

        string missing = Path.Combine(dir, "missing.json");
        File.WriteAllText(missing, "{\"units_per_meter\":2.0}");
        ExpectException<InvalidDataException>(() => Invoke("ValidateParams", Invoke("ParseParams", missing)!), "missing scale rejected");

        string shortPivot = Path.Combine(dir, "short.json");
        File.WriteAllText(shortPivot, "{\"scale\":1.0,\"world_pivot\":[0,0]}");
        ExpectException<InvalidDataException>(() => Invoke("ValidateParams", Invoke("ParseParams", shortPivot)!), "short pivot rejected");

        Console.WriteLine("MANAGED_STUB_PASS units_rescale");
        return 0;
    }
}
"""

VERTEX_PATCH_HARNESS = r"""using System.Reflection;

internal static class TestHarness
{
    private static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }

    private static object? Invoke(string name, params object?[] arguments)
    {
        var method = typeof(Program).GetMethod(name, BindingFlags.NonPublic | BindingFlags.Static)
            ?? throw new MissingMethodException(name);
        try { return method.Invoke(null, arguments); }
        catch (TargetInvocationException ex) when (ex.InnerException is not null) { throw ex.InnerException; }
    }

    private static void ExpectException<T>(Action action, string message) where T : Exception
    {
        try { action(); }
        catch (Exception ex) when (ex is T) { return; }
        throw new InvalidOperationException(message);
    }

    public static int Main(string[] args)
    {
        string bin = Path.Combine(args[0], "positions.bin");
        var main = typeof(Program).GetMethod("Main", BindingFlags.NonPublic | BindingFlags.Static)!;
        int usage = (int)main.Invoke(null, new object?[] { new string[0] })!;
        Check(usage == 2, "x64/usage guard");
        using (var writer = new BinaryWriter(File.Create(bin)))
        {
            writer.Write(1.5f);
            writer.Write(-2f);
            writer.Write(0.25f);
        }
        var values = (float[])Invoke("ReadBin", bin, 3)!;
        Check(values.SequenceEqual(new float[] { 1.5f, -2f, 0.25f }), "read bin");
        ExpectException<InvalidDataException>(() => Invoke("ReadBin", bin, 4), "size mismatch rejected");
        var empty = (string)Invoke("Str", IntPtr.Zero)!;
        Check(empty.Length == 0, "null string");
        Console.WriteLine("MANAGED_STUB_PASS gr2_vertex_patch");
        return 0;
    }
}
"""


def _run_part_edit(*arguments: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(PART_EDIT), *[str(argument) for argument in arguments]],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


def _census(dump_obj: Path, prefix: Path, min_faces: int = 1) -> subprocess.CompletedProcess[str]:
    result = _run_part_edit(
        "census", "--obj", dump_obj, "--group", "synthShape",
        "--out-prefix", prefix, "--min-faces", str(min_faces),
    )
    assert result.returncode == 0, result.stderr
    return result


def _read_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_positions(path: Path) -> np.ndarray:
    return np.fromfile(path, dtype="<f4").reshape(-1, 3)


def _parse_emitted_obj(path: Path) -> dict[str, dict]:
    groups: dict[str, dict] = {}
    current: dict | None = None
    global_vertices = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if not parts or parts[0].startswith("#"):
            continue
        if parts[0] == "o":
            current = {"verts": 0, "start": global_vertices + 1, "faces": []}
            groups[parts[1]] = current
        elif parts[0] == "v":
            assert current is not None
            global_vertices += 1
            current["verts"] += 1
        elif parts[0] == "f":
            assert current is not None
            indices = [int(token.split("/")[0]) for token in parts[1:]]
            assert len(indices) == 3
            end = current["start"] + current["verts"] - 1
            assert all(current["start"] <= index <= end for index in indices)
            current["faces"].append(tuple(indices))
    return groups


@pytest.fixture
def dump_obj(tmp_path: Path) -> Path:
    path = tmp_path / "dump.obj"
    path.write_text(SYNTHETIC_OBJ, encoding="utf-8")
    return path


def test_public_export_closure_is_text_only() -> None:
    assert len(PUBLIC_SOURCES) == 9
    assert len(set(PUBLIC_SOURCES)) == len(PUBLIC_SOURCES)
    for relative_path in PUBLIC_SOURCES:
        assert relative_path.suffix.lower() not in FORBIDDEN_EXPORT_SUFFIXES
        assert not any(part in {"bin", "obj", "publish"} for part in relative_path.parts)
        assert (ROOT / relative_path).is_file(), relative_path


def test_public_sources_do_not_contain_private_markers() -> None:
    for relative_path in PUBLIC_SOURCES:
        text = (ROOT / relative_path).read_text(encoding="utf-8")
        for pattern in PRIVATE_PATTERNS:
            assert pattern.search(text) is None, f"{relative_path}: {pattern.pattern}"


def test_csproj_declares_optional_runtime_without_compile_time_references() -> None:
    for tool_name in TOOL_NAMES:
        project_path = TOOLS_DIR / tool_name / f"{tool_name}.csproj"
        project = ET.parse(project_path).getroot()
        property_group = project.find("PropertyGroup")
        assert property_group is not None, tool_name
        properties = {child.tag: (child.text or "").strip() for child in property_group}
        assert properties["TargetFramework"] == "net8.0", tool_name
        assert properties["RuntimeIdentifier"] == "win-x86", tool_name
        assert properties["PlatformTarget"] == "x86", tool_name
        assert properties["ImplicitUsings"] == "enable", tool_name
        assert properties["Nullable"] == "enable", tool_name
        for tag in ("Compile", "Content", "EmbeddedResource", "Reference", "ProjectReference", "PackageReference"):
            assert project.findall(f".//{tag}") == [], f"{tool_name}: unexpected {tag}"

        runtime_groups = [group for group in project.findall("ItemGroup") if group.findall("None")]
        assert len(runtime_groups) == 1, tool_name
        group = runtime_groups[0]
        assert group.attrib.get("Condition") == "'$(GrannyDllPath)' != ''"
        runtime_items = group.findall("None")
        assert len(runtime_items) == 1
        assert runtime_items[0].attrib == {
            "Include": "$(GrannyDllPath)",
            "Link": "granny2.dll",
            "CopyToOutputDirectory": "PreserveNewest",
            "CopyToPublishDirectory": "PreserveNewest",
        }


def test_part_edit_components_leave_unreferenced_vertices_unassigned() -> None:
    verts = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [9, 9, 9]], dtype=np.float64)
    labels, groups = gr2_part_edit.components(verts, [(0, 1, 2)])
    assert labels.tolist() == [0, 0, 0, -1]
    assert groups == {0: [0, 1, 2]}


def test_census_min_faces_counts_faces_not_vertices(tmp_path: Path, dump_obj: Path) -> None:
    source = gr2_obj_io.read_groups(dump_obj)["synthShape"]
    assert len(source.verts) == 15 and len(source.faces) == 8
    prefix = tmp_path / "faces3"
    result = _census(dump_obj, prefix, 3)
    islands = _read_json(tmp_path / "faces3_islands.json")["islands"]
    assert [island["island"] for island in islands] == [1]
    assert islands[0]["faces"] == 4
    assert islands[0]["verts"] == 4
    assert "1 components over" in result.stdout
    assert (tmp_path / "faces3_faces.txt").read_text(encoding="utf-8").count("\n") == 7
    assert np.load(tmp_path / "faces3_labels.npy").shape == (15,)

    _census(dump_obj, tmp_path / "faces0", 0)
    by_id = {island["island"]: island for island in _read_json(tmp_path / "faces0_islands.json")["islands"]}
    assert sorted(by_id) == [0, 1, 2, 3]
    assert by_id[0]["verts"] == 5 and by_id[0]["faces"] == 2
    assert by_id[3]["verts"] == 3 and by_id[3]["faces"] == 1

    negative = _run_part_edit(
        "census", "--obj", dump_obj, "--group", "synthShape",
        "--out-prefix", tmp_path / "negative", "--min-faces", "-1",
    )
    assert negative.returncode != 0
    assert "cannot be negative" in negative.stderr

    missing = _run_part_edit(
        "census", "--obj", dump_obj, "--group", "absent",
        "--out-prefix", tmp_path / "missing",
    )
    assert missing.returncode != 0
    assert "no group 'absent'" in missing.stderr


def test_grow_absorbs_coincident_cap_only(tmp_path: Path, dump_obj: Path) -> None:
    prefix = tmp_path / "census"
    _census(dump_obj, prefix)
    grow_file = tmp_path / "grow.json"
    result = _run_part_edit(
        "grow", "--prefix", prefix, "--seeds", "0", "--epsilon", "0.001", "--out", grow_file,
    )
    assert result.returncode == 0, result.stderr
    payload = _read_json(grow_file)
    assert payload["seed_islands"] == [0]
    assert payload["added_islands"] == [3]
    assert payload["final_islands"] == [0, 3]
    assert payload["vertices_covered"] == 8

    absent = _run_part_edit("grow", "--prefix", prefix, "--seeds", "99", "--out", grow_file)
    assert absent.returncode != 0
    assert "seed islands absent: [99]" in absent.stderr

    negative = _run_part_edit("grow", "--prefix", prefix, "--seeds", "0", "--epsilon", "-0.1")
    assert negative.returncode != 0
    assert "--epsilon must be finite and non-negative" in negative.stderr


def test_emit_obj_splits_components_and_merges_small_ones(tmp_path: Path, dump_obj: Path) -> None:
    prefix = tmp_path / "census"
    _census(dump_obj, prefix)
    out_obj = tmp_path / "islands.obj"
    result = _run_part_edit("emit-obj", "--prefix", prefix, "--out-obj", out_obj, "--min-faces", "3")
    assert result.returncode == 0, result.stderr
    groups = _parse_emitted_obj(out_obj)
    assert set(groups) == {"isl00", "misc"}
    assert groups["isl00"]["verts"] == 4 and len(groups["isl00"]["faces"]) == 4
    assert groups["misc"]["verts"] == 11 and len(groups["misc"]["faces"]) == 4
    assert _read_json(Path(str(out_obj) + ".map.json")) == {"isl00": {"island": 1, "faces": 4}}

    out_all = tmp_path / "islands_all.obj"
    assert _run_part_edit("emit-obj", "--prefix", prefix, "--out-obj", out_all, "--min-faces", "0").returncode == 0
    all_groups = _parse_emitted_obj(out_all)
    assert set(all_groups) == {"isl00", "isl01", "isl02", "isl03"}
    assert {name: len(group["faces"]) for name, group in all_groups.items()} == {
        "isl00": 4, "isl01": 2, "isl02": 1, "isl03": 1,
    }

    negative = _run_part_edit("emit-obj", "--prefix", prefix, "--out-obj", tmp_path / "bad.obj", "--min-faces", "-1")
    assert negative.returncode != 0
    assert "cannot be negative" in negative.stderr


def test_params_default_and_explicit_collapse_are_identical(tmp_path: Path, dump_obj: Path) -> None:
    prefix = tmp_path / "census"
    _census(dump_obj, prefix)
    default_dir = tmp_path / "default"
    assert _run_part_edit("params", "--prefix", prefix, "--mesh", "synthShape",
                          "--islands", "1", "--out-dir", default_dir).returncode == 0
    explicit_dir = tmp_path / "explicit"
    assert _run_part_edit("params", "--prefix", prefix, "--mesh", "synthShape",
                          "--islands", "1", "--collapse", "--out-dir", explicit_dir).returncode == 0

    params = _read_json(default_dir / "params.json")
    assert params["mesh"] == "synthShape"
    assert params["vertex_count"] == 15
    assert params["bone_edits"] == [] and params["inverse_world_updates"] == []
    assert params["obb_updates"] == []

    official = _read_positions(default_dir / "official_positions.bin")
    patched = _read_positions(default_dir / "patched_positions.bin")
    expected = official.copy()
    centroid = np.array([10.25, 0.25, 0.25])
    expected[5:8] = centroid + 0.0004 * gr2_part_edit.SPECK_SHAPE
    expected[8] = centroid
    assert np.allclose(patched, expected, atol=1e-6)
    assert np.array_equal(patched, _read_positions(explicit_dir / "patched_positions.bin"))
    report = _read_json(default_dir / "report.json")
    assert report["mode"].startswith("collapse")
    assert report["vertices_moved"] == 4


def test_params_no_collapse_writes_identity_patch_and_refreshes_obb(tmp_path: Path, dump_obj: Path) -> None:
    prefix = tmp_path / "census"
    _census(dump_obj, prefix)
    out_dir = tmp_path / "identity"
    result = _run_part_edit(
        "params", "--prefix", prefix, "--mesh", "synthShape", "--islands", "0",
        "--no-collapse", "--obb-binding", "synthBone", "--out-dir", out_dir,
    )
    assert result.returncode == 0, result.stderr
    official = _read_positions(out_dir / "official_positions.bin")
    patched = _read_positions(out_dir / "patched_positions.bin")
    assert np.array_equal(patched, official)
    report = _read_json(out_dir / "report.json")
    assert report["mode"] == "no vertex edit (collapse disabled)"
    assert report["vertices_moved"] == 0
    obb = _read_json(out_dir / "params.json")["obb_updates"]
    assert len(obb) == 1 and obb[0]["bone_name"] == "synthBone"
    assert obb[0]["obb_min"] == pytest.approx([0.0, 0.0, 0.0])
    assert obb[0]["obb_max"] == pytest.approx([21.0, 1.0, 1.0])


def test_params_translate_moves_only_selected_island(tmp_path: Path, dump_obj: Path) -> None:
    prefix = tmp_path / "census"
    _census(dump_obj, prefix)
    out_dir = tmp_path / "translated"
    result = _run_part_edit(
        "params", "--prefix", prefix, "--mesh", "synthShape",
        "--islands", "2", "--translate", "1,-2,0.5", "--out-dir", out_dir,
    )
    assert result.returncode == 0, result.stderr
    official = _read_positions(out_dir / "official_positions.bin")
    patched = _read_positions(out_dir / "patched_positions.bin")
    moved = np.any(np.abs(patched - official) > 1e-6, axis=1)
    assert moved.tolist() == [False] * 9 + [True] * 3 + [False] * 3
    assert np.allclose(patched[9:12], official[9:12] + np.array([1.0, -2.0, 0.5]), atol=1e-6)
    assert _read_json(out_dir / "report.json")["mode"].startswith("translate")

    short = _run_part_edit("params", "--prefix", prefix, "--mesh", "synthShape",
                           "--islands", "2", "--translate", "1,2", "--out-dir", tmp_path / "short")
    assert short.returncode != 0
    assert "--translate wants dx,dy,dz" in short.stderr

    conflicting = _run_part_edit("params", "--prefix", prefix, "--mesh", "synthShape",
                                 "--islands", "2", "--no-collapse", "--translate", "1,2,3",
                                 "--out-dir", tmp_path / "conflict")
    assert conflicting.returncode != 0
    assert "not allowed with argument" in conflicting.stderr


def test_params_uses_grow_file_and_rejects_unknown_islands(tmp_path: Path, dump_obj: Path) -> None:
    prefix = tmp_path / "census"
    _census(dump_obj, prefix)
    grow_file = tmp_path / "grow.json"
    assert _run_part_edit("grow", "--prefix", prefix, "--seeds", "0", "--out", grow_file).returncode == 0
    out_dir = tmp_path / "grown"
    assert _run_part_edit("params", "--prefix", prefix, "--mesh", "synthShape",
                          "--grow-file", grow_file, "--out-dir", out_dir).returncode == 0
    report = _read_json(out_dir / "report.json")
    assert report["islands"] == [0, 3]
    assert report["vertices_moved"] == 8

    unknown = _run_part_edit("params", "--prefix", prefix, "--mesh", "synthShape",
                             "--islands", "99", "--out-dir", tmp_path / "unknown")
    assert unknown.returncode != 0
    assert "not referenced components" in unknown.stderr

    bad_grow = tmp_path / "bad_grow.json"
    bad_grow.write_text(json.dumps({"final_islands": [0, "x"]}), encoding="utf-8")
    malformed = _run_part_edit("params", "--prefix", prefix, "--mesh", "synthShape",
                               "--grow-file", bad_grow, "--out-dir", tmp_path / "malformed")
    assert malformed.returncode != 0
    assert "final_islands must contain integers" in malformed.stderr

    absent = _run_part_edit("params", "--prefix", prefix, "--mesh", "synthShape",
                            "--grow-file", tmp_path / "absent.json", "--out-dir", tmp_path / "absent")
    assert absent.returncode != 0
    assert "cannot read --grow-file" in absent.stderr


def test_part_edit_source_contract_keeps_single_obj_io_dependency() -> None:
    text = PART_EDIT.read_text(encoding="utf-8")
    assert "from gr2_obj_io import read_groups" in text
    assert 'mode.add_argument("--no-collapse"' in text
    assert "face_counts" in text and "nf < args.min_faces" in text
    assert "island(s) {unknown} are not referenced components" in text


def test_dotnet_source_contracts() -> None:
    scale = (TOOLS_DIR / "gr2_scale_dotnet" / "Program.cs").read_text(encoding="utf-8")
    assert scale.index("IntPtr.Size != 4") < scale.index("args.Length")
    assert scale.index("refusing to overwrite") < scale.index("GrannyReadEntireFile(src)")
    assert "source_sha256" in scale and "output_sha256" in scale and ".scale.json" in scale
    assert "ScaleInverseWorld" in scale and "ScaleBoneShear" in scale
    assert "CultureInfo.InvariantCulture" in scale

    units = (TOOLS_DIR / "gr2_units_rescale_dotnet" / "Program.cs").read_text(encoding="utf-8")
    assert "JsonDocument.Parse" in units
    assert "unknown key(s)" in units and "LegacyAnnotationKeys" in units
    assert "missing required key 'scale'" in units
    assert "params_sha256" in units
    assert units.index("File.Exists(source)") < units.index("GrannyReadEntireFile(source)")

    vertex = (TOOLS_DIR / "gr2_vertex_patch_dotnet" / "Program.cs").read_text(encoding="utf-8")
    assert "verified = true" in vertex and ".patch.json" in vertex


def _copy_tool_project(tool_name: str, destination: Path) -> Path:
    source = TOOLS_DIR / tool_name
    target = destination / tool_name
    target.mkdir(parents=True)
    for filename in ("Program.cs", f"{tool_name}.csproj"):
        shutil.copyfile(source / filename, target / filename)
    return target / f"{tool_name}.csproj"


def _dotnet(*arguments: str, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    assert DOTNET is not None
    return subprocess.run(
        [DOTNET, *arguments],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def _dotnet_ok(*arguments: str) -> subprocess.CompletedProcess[str]:
    result = _dotnet(*arguments)
    assert result.returncode == 0, f"{' '.join(arguments)}\n{result.stdout}\n{result.stderr}"
    return result


@requires_dotnet
def test_all_projects_build_without_runtime_and_copy_explicit_fake_runtime(tmp_path: Path) -> None:
    fake_runtime = tmp_path / "provided runtime" / "granny2.dll"
    fake_runtime.parent.mkdir()
    fake_runtime.write_bytes(b"synthetic runtime placeholder; never loaded")

    for tool_name in TOOL_NAMES:
        project = _copy_tool_project(tool_name, tmp_path / tool_name / "source")
        clean_output = tmp_path / tool_name / "clean"
        _dotnet_ok(
            "build", str(project), "--configuration", "Release",
            "--nologo", "--verbosity", "quiet", "--output", str(clean_output),
        )
        assert (clean_output / f"{tool_name}.dll").is_file(), tool_name
        assert not (clean_output / "granny2.dll").exists(), tool_name

        configured_output = tmp_path / tool_name / "configured"
        _dotnet_ok(
            "build", str(project), "--configuration", "Release",
            "--nologo", "--verbosity", "quiet", "--output", str(configured_output),
            f"--property:GrannyDllPath={fake_runtime.resolve()}",
        )
        copied_runtime = configured_output / "granny2.dll"
        assert copied_runtime.is_file(), tool_name
        assert copied_runtime.read_bytes() == fake_runtime.read_bytes(), tool_name


@requires_dotnet
@pytest.mark.parametrize(
    "tool_name, harness_source, marker",
    (
        ("gr2_scale_dotnet", GR2_SCALE_HARNESS, "MANAGED_STUB_PASS gr2_scale"),
        ("gr2_units_rescale_dotnet", UNITS_RESCALE_HARNESS, "MANAGED_STUB_PASS units_rescale"),
        ("gr2_vertex_patch_dotnet", VERTEX_PATCH_HARNESS, "MANAGED_STUB_PASS gr2_vertex_patch"),
    ),
    ids=("scale", "units_rescale", "vertex_patch"),
)
def test_private_pure_functions_are_reflection_testable(
    tmp_path: Path, tool_name: str, harness_source: str, marker: str
) -> None:
    project_dir = tmp_path / tool_name
    project_dir.mkdir()
    shutil.copyfile(TOOLS_DIR / tool_name / "Program.cs", project_dir / "Program.cs")
    (project_dir / "TestHarness.cs").write_text(harness_source, encoding="utf-8")
    (project_dir / "harness.csproj").write_text(HARNESS_CSPROJ, encoding="utf-8")
    output = project_dir / "out"
    _dotnet_ok(
        "build", str(project_dir / "harness.csproj"), "--configuration", "Release",
        "--nologo", "--verbosity", "quiet", "--output", str(output),
    )
    result = subprocess.run(
        [DOTNET, str(output / "harness.dll"), str(project_dir)],
        check=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert marker in result.stdout


@pytest.fixture(scope="module")
def published_tools(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    if DOTNET is None or os.name != "nt":
        pytest.skip("the self-contained win-x86 regression executables require Windows and the .NET SDK")
    base = tmp_path_factory.mktemp("published")
    executables: dict[str, Path] = {}
    for tool_name in ("gr2_units_rescale_dotnet", "gr2_scale_dotnet"):
        project = _copy_tool_project(tool_name, base / tool_name / "source")
        output = base / tool_name / "publish"
        _dotnet_ok(
            "publish", str(project), "--configuration", "Release", "--runtime", "win-x86",
            "--self-contained", "true", "--nologo", "--verbosity", "quiet", "--output", str(output),
        )
        assert not (output / "granny2.dll").exists(), tool_name
        executables[tool_name] = output / f"{tool_name}.exe"
    return executables


def _pe_machine(path: Path) -> int:
    data = path.read_bytes()
    pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
    return struct.unpack_from("<H", data, pe_offset + 4)[0]


def _run_exe(executable: Path, *arguments: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(executable), *[str(argument) for argument in arguments]],
        check=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )


@requires_windows_x86
def test_gr2_scale_rejects_bad_preconditions_before_reading_gr2(
    tmp_path: Path, published_tools: dict[str, Path]
) -> None:
    executable = published_tools["gr2_scale_dotnet"]
    assert _pe_machine(executable) == 0x14C

    usage = _run_exe(executable)
    assert usage.returncode == 1
    assert "usage: gr2_scale" in usage.stderr

    existing = tmp_path / "existing.gr2"
    existing.write_bytes(b"synthetic")
    overwrite = _run_exe(executable, "missing.gr2", existing, "32", "1", "1", "1")
    assert overwrite.returncode == 6
    assert "refusing to overwrite" in overwrite.stderr

    same = _run_exe(executable, "same.gr2", "same.gr2", "32", "1", "1", "1")
    assert same.returncode == 6
    assert "must be different files" in same.stderr

    zero = _run_exe(executable, "missing.gr2", tmp_path / "new.gr2", "32", "0", "1", "1")
    assert zero.returncode == 6
    assert "finite and non-zero" in zero.stderr

    missing = _run_exe(executable, "missing.gr2", tmp_path / "new2.gr2", "32", "1", "1", "1")
    assert missing.returncode == 2
    assert "input not found" in missing.stderr

    bad_tag = _run_exe(executable, "missing.gr2", tmp_path / "new3.gr2", "not-a-tag", "1", "1", "1")
    assert bad_tag.returncode == 6
    assert "invalid argument" in bad_tag.stderr


@requires_windows_x86
def test_gr2_units_rescale_rejects_unknown_or_incomplete_params_before_reading_gr2(
    tmp_path: Path, published_tools: dict[str, Path]
) -> None:
    executable = published_tools["gr2_units_rescale_dotnet"]
    assert _pe_machine(executable) == 0x14C

    usage = _run_exe(executable)
    assert usage.returncode == 2
    assert "usage: gr2_units_rescale_dotnet" in usage.stderr

    def params(name: str, payload: object) -> Path:
        path = tmp_path / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    typo = _run_exe(executable, "missing.gr2", params("typo.json", {"scael": 2.0}), "out.gr2")
    assert typo.returncode == 2
    assert "unknown key" in typo.stderr and "scael" in typo.stderr

    missing_scale = _run_exe(executable, "missing.gr2", params("missing.json", {"units_per_meter": 2.0}), "out.gr2")
    assert missing_scale.returncode == 2
    assert "missing required key 'scale'" in missing_scale.stderr

    short_pivot = _run_exe(
        executable, "missing.gr2",
        params("short.json", {"scale": 1.0, "world_pivot": [0, 0]}), "out.gr2",
    )
    assert short_pivot.returncode == 2
    assert "world_pivot needs 3 floats" in short_pivot.stderr

    legacy = _run_exe(
        executable, "missing.gr2",
        params("legacy.json", {
            "scale": 1.0,
            "donor_base_es": [0, 0, 0],
            "translation_common_m": [0, 0, 0],
            "translation_damage_raw": [0, 0, 0],
        }),
        "out.gr2",
    )
    assert legacy.returncode == 2
    assert "input not found" in legacy.stderr
    assert "unknown key" not in legacy.stderr

    legacy_typo = _run_exe(
        executable, "missing.gr2",
        params("legacy_typo.json", {"scale": 1.0, "translation_comon_m": [0, 0, 0]}), "out.gr2",
    )
    assert legacy_typo.returncode == 2
    assert "unknown key" in legacy_typo.stderr and "translation_comon_m" in legacy_typo.stderr

    existing = tmp_path / "existing.gr2"
    existing.write_bytes(b"synthetic")
    overwrite = _run_exe(executable, "missing.gr2", params("valid.json", {"scale": 1.0}), existing)
    assert overwrite.returncode == 2
    assert "output exists" in overwrite.stderr
