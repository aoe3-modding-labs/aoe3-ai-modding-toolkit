from __future__ import annotations

import csv
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "scripts" / "tools"
sys.path.insert(0, str(TOOLS))

import skin_semantics_compare as skin  # noqa: E402


PROJECT_FILES = {
    "granny_anim_binding_dotnet": (
        "Program.cs",
        "granny_anim_binding_dotnet.csproj",
        "README.md",
    ),
    "granny_weight_dump_dotnet": (
        "Program.cs",
        "RemapMode.cs",
        "granny_weight_dump_dotnet.csproj",
        "README.md",
    ),
    "granny_mesh_graft_dotnet": (
        "Program.cs",
        "SingleMeshMode.cs",
        "granny_mesh_graft_dotnet.csproj",
        "README.md",
    ),
}

PRIVATE_PATTERNS = {
    "Windows user profile": re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+", re.IGNORECASE),
    "private asset tool path": re.compile(r"scripts[\\/]+shenjijian", re.IGNORECASE),
    "cross-project runtime path": re.compile(r"\.\.[\\/]+granny_anim_dump_dotnet", re.IGNORECASE),
    "local mod path": re.compile(r"mods[\\/]+local[\\/]", re.IGNORECASE),
    "private pipeline path": re.compile(r"docs[\\/]+pipeline[\\/]", re.IGNORECASE),
    "private release path": re.compile(r"artifacts[\\/]+releases[\\/]", re.IGNORECASE),
    "session archive reference": re.compile(r"agent[-_]hub", re.IGNORECASE),
    "Steam ID": re.compile(r"\b7656119\d{10}\b"),
    "session UUID": re.compile(
        r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
        re.IGNORECASE,
    ),
}


def _write_dump(
    directory: Path,
    mesh_name: str,
    binding_bones: list[str],
    rows: list[list[tuple[int, int]]],
) -> dict:
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / f"{mesh_name}_weights.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=["vertex", *(f"w{i}" for i in range(4)), *(f"i{i}" for i in range(4))])
        writer.writeheader()
        for vertex, influences in enumerate(rows, start=1):
            assert 0 < len(influences) <= 4
            padded = influences + [(0, 0)] * (4 - len(influences))
            row = {"vertex": vertex}
            for slot, (weight, binding_index) in enumerate(padded):
                row[f"w{slot}"] = weight
                row[f"i{slot}"] = binding_index
            writer.writerow(row)
    report = {
        "meshes": [
            {
                "name": mesh_name,
                "vertex_count": len(rows),
                "binding_bones": binding_bones,
            }
        ]
    }
    (directory / "weight_dump_report.json").write_text(json.dumps(report), encoding="utf-8")
    return report


def _fake_weight_dump(tmp_path: Path) -> Path:
    script = tmp_path / "fake_weight_dump.py"
    script.write_text(
        "import json\n"
        "import shutil\n"
        "import sys\n"
        "from pathlib import Path\n"
        "spec = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))\n"
        "shutil.copytree(spec['dump'], Path(sys.argv[2]), dirs_exist_ok=True)\n",
        encoding="utf-8",
    )
    if os.name == "nt":
        launcher = tmp_path / "fake_weight_dump.cmd"
        launcher.write_text(f'@echo off\r\n"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
        return launcher
    script.write_text(f"#!{sys.executable}\n{script.read_text(encoding='utf-8')}", encoding="utf-8")
    script.chmod(0o755)
    return script


def _dump_input(path: Path, dump_dir: Path) -> Path:
    path.write_text(json.dumps({"dump": str(dump_dir)}), encoding="utf-8")
    return path


def test_same_numeric_weights_resolving_to_different_bones_fail(tmp_path: Path) -> None:
    candidate_report = _write_dump(tmp_path / "candidate", "body", ["root"], [[(255, 0)]])
    reference_report = _write_dump(tmp_path / "reference", "body", ["hand"], [[(255, 0)]])

    result = skin.compare_mesh(
        tmp_path / "candidate",
        tmp_path / "reference",
        "body",
        "body",
        candidate_report,
        reference_report,
    )

    assert result["passed"] is False
    assert result["mismatched_vertices"] == 1
    assert result["first_mismatches"] == [
        {"vertex": 1, "candidate": [("root", 255)], "reference": [("hand", 255)]}
    ]


def test_equivalent_influences_pass_across_binding_and_slot_order(tmp_path: Path) -> None:
    candidate_report = _write_dump(
        tmp_path / "candidate",
        "body",
        ["root", "hand"],
        [[(60, 0), (195, 1)], [(0, 0), (255, 1)]],
    )
    reference_report = _write_dump(
        tmp_path / "reference",
        "reference_body",
        ["hand", "root"],
        [[(195, 0), (60, 1)], [(255, 0), (0, 1)]],
    )

    result = skin.compare_mesh(
        tmp_path / "candidate",
        tmp_path / "reference",
        "body",
        "reference_body",
        candidate_report,
        reference_report,
    )

    assert result["passed"] is True
    assert result["mismatched_vertices"] == 0
    assert result["first_mismatches"] == []


def test_cli_uses_explicit_fake_dump_and_writes_pass_and_fail_reports(tmp_path: Path) -> None:
    executable = _fake_weight_dump(tmp_path)
    candidate_report = _write_dump(
        tmp_path / "candidate_dump",
        "candidate_mesh",
        ["root", "hand"],
        [[(60, 0), (195, 1)]],
    )
    reference_report = _write_dump(
        tmp_path / "reference_dump",
        "reference_mesh",
        ["hand", "root"],
        [[(195, 0), (60, 1)]],
    )
    assert candidate_report and reference_report
    candidate = _dump_input(tmp_path / "candidate.json", tmp_path / "candidate_dump")
    reference = _dump_input(tmp_path / "reference.json", tmp_path / "reference_dump")
    report_path = tmp_path / "reports" / "skin.json"

    def run(reference_input: Path, output: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                str(TOOLS / "skin_semantics_compare.py"),
                str(candidate),
                str(reference_input),
                "--map",
                "candidate_mesh=reference_mesh",
                "--report",
                str(output),
                "--weight-dump",
                str(executable),
            ],
            capture_output=True,
            text=True,
            check=False,
        )

    passed = run(reference, report_path)
    assert passed.returncode == 0, passed.stderr
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report == json.loads(passed.stdout)
    assert report["candidate"] == str(candidate)
    assert report["reference"] == str(reference)
    assert report["passed"] is True
    assert len(report["meshes"]) == 1
    mesh = report["meshes"][0]
    assert mesh["candidate_mesh"] == "candidate_mesh"
    assert mesh["reference_mesh"] == "reference_mesh"
    assert mesh["candidate_vertices"] == mesh["reference_vertices"] == 1
    assert mesh["candidate_binding_bones"] == ["root", "hand"]
    assert mesh["reference_binding_bones"] == ["hand", "root"]
    assert mesh["slot_mapping"] == [
        {"index": 0, "candidate": "root", "reference": "hand"},
        {"index": 1, "candidate": "hand", "reference": "root"},
    ]

    _write_dump(
        tmp_path / "mismatch_dump",
        "reference_mesh",
        ["other", "root"],
        [[(195, 0), (60, 1)]],
    )
    mismatch = _dump_input(tmp_path / "mismatch.json", tmp_path / "mismatch_dump")
    failed = run(mismatch, report_path)
    assert failed.returncode == 1, failed.stderr
    failed_report = json.loads(report_path.read_text(encoding="utf-8"))
    assert failed_report == json.loads(failed.stdout)
    assert failed_report["passed"] is False
    assert failed_report["meshes"][0]["mismatched_vertices"] == 1
    assert failed_report["meshes"][0]["first_mismatches"][0]["candidate"] == [["hand", 195], ["root", 60]]
    assert failed_report["meshes"][0]["first_mismatches"][0]["reference"] == [["other", 195], ["root", 60]]


def test_weight_dump_resolution_has_only_canonical_and_explicit_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GRANNY_WEIGHT_DUMP", raising=False)
    assert skin.resolve_weight_dump() == skin.CANONICAL_WEIGHT_DUMP
    assert skin.CANONICAL_WEIGHT_DUMP.parent.name == "publish"
    assert skin.CANONICAL_WEIGHT_DUMP.parents[5].name == "granny_weight_dump_dotnet"

    configured = tmp_path / "configured_dump"
    monkeypatch.setenv("GRANNY_WEIGHT_DUMP", str(configured))
    assert skin.resolve_weight_dump() == configured
    explicit = tmp_path / "explicit_dump"
    assert skin.resolve_weight_dump(explicit) == explicit


@pytest.mark.parametrize("project_name", sorted(PROJECT_FILES))
def test_dotnet_source_closure_and_public_privacy(project_name: str) -> None:
    project_dir = TOOLS / project_name
    expected_files = set(PROJECT_FILES[project_name])
    actual_files = {
        path.name
        for path in project_dir.iterdir()
        if path.is_file() and path.suffix in {".cs", ".csproj", ".md"}
    }
    assert actual_files == expected_files

    for filename in sorted(expected_files):
        text = (project_dir / filename).read_text(encoding="utf-8-sig")
        for label, pattern in PRIVATE_PATTERNS.items():
            assert pattern.search(text) is None, f"{project_name}/{filename}: {label}"

    project_file = project_dir / f"{project_name}.csproj"
    project_xml = ET.parse(project_file)
    for element in project_xml.getroot().iter():
        include = element.attrib.get("Include")
        if not include or "$(" in include:
            continue
        for item in include.split(";"):
            included_path = (project_dir / item.replace("\\", "/")).resolve()
            assert included_path.is_relative_to(project_dir.resolve())
            assert included_path.name in expected_files
            assert included_path.suffix.lower() not in {".dll", ".exe", ".pdb", ".gr2", ".bin", ".obj"}
            assert included_path.is_file()


DOTNET = shutil.which("dotnet")


@pytest.mark.skipif(DOTNET is None, reason="dotnet SDK is not installed")
def test_remap_rejects_fifth_influence_before_native_write(tmp_path: Path) -> None:
    work = tmp_path / "remap_contract"
    work.mkdir()
    shutil.copy2(TOOLS / "granny_weight_dump_dotnet" / "RemapMode.cs", work / "RemapMode.cs")
    (work / "RemapContract.csproj").write_text(
        """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net8.0</TargetFramework>
    <ImplicitUsings>enable</ImplicitUsings>
    <Nullable>enable</Nullable>
    <EnableDefaultCompileItems>false</EnableDefaultCompileItems>
  </PropertyGroup>
  <ItemGroup>
    <Compile Include="RemapMode.cs" />
    <Compile Include="Harness.cs" />
  </ItemGroup>
</Project>
""",
        encoding="utf-8",
    )
    (work / "Harness.cs").write_text(
        """using System.Runtime.InteropServices;
using System.Text.Json;

internal static partial class Program
{
    private const string GrannyDll = "granny2.dll";

    [StructLayout(LayoutKind.Sequential)]
    private struct Variant { public IntPtr Type, Object; }

    [StructLayout(LayoutKind.Sequential)]
    private struct FileInfo
    {
        public int MeshCount;
        public int SkeletonCount;
        public IntPtr Meshes;
        public IntPtr Skeletons;
    }

    private record Entry(int Type, string Name, int Offset, int Count);

    private static IntPtr GetModuleHandle(string name) => throw new InvalidOperationException("native stub called");
    private static IntPtr GetProcAddress(IntPtr module, string name) => throw new InvalidOperationException("native stub called");
    private static IntPtr GrannyReadEntireFile(string path) => throw new InvalidOperationException("native read called");
    private static IntPtr GrannyGetFileInfo(IntPtr file) => throw new InvalidOperationException("native read called");
    private static void GrannyFreeFile(IntPtr file) => throw new InvalidOperationException("native free called");
    private static bool Readable(IntPtr pointer, int bytes) => false;
    private static string Str(IntPtr value) => "";
    private static List<Entry> ParseDllVertexType(IntPtr type) => throw new InvalidOperationException("native stub called");
    private static int GrannyGetMeshVertexCount(IntPtr mesh) => throw new InvalidOperationException("native stub called");
    private static void GrannyCopyMeshVertices(IntPtr mesh, IntPtr type, IntPtr destination) =>
        throw new InvalidOperationException("native stub called");

    private static float[][] ReadPositions(string path)
    {
        using var document = JsonDocument.Parse(File.ReadAllText(path));
        return document.RootElement.EnumerateArray()
            .Select(item => item.EnumerateArray().Select(value => value.GetSingle()).ToArray())
            .ToArray();
    }

    private static int Main(string[] args)
    {
        if (args.Length == 2 && args[0] == "parse")
        {
            var vertices = ReadRemap(args[1]);
            var weights = vertices[0].Weights;
            Console.WriteLine($"ACCEPTED_WEIGHT_COUNT={weights.Count};SUM={weights.Values.Sum()}");
            return weights.Count == 4 && weights.Values.Sum() == 255 ? 0 : 3;
        }
        if (args.Length == 3 && args[0] == "plan")
        {
            var expected = ReadRemap(args[1]);
            var plan = BuildRemapPlan(expected, ReadPositions(args[2]), out double maxError, out string mode);
            Console.WriteLine($"PLAN_MODE={mode};PLAN={string.Join(",", plan)};MAX_ERROR={maxError:R}");
            return 0;
        }
        if (args.Length == 3 && args[0] == "plan-reject")
        {
            try
            {
                BuildRemapPlan(ReadRemap(args[1]), ReadPositions(args[2]), out _, out _);
                Console.Error.WriteLine("UNEXPECTED_AMBIGUOUS_PLAN_SUCCESS");
                return 12;
            }
            catch (InvalidDataException error) when (error.Message.Contains("ambiguous duplicate position", StringComparison.Ordinal))
            {
                Console.WriteLine($"AMBIGUITY_REJECTED={error.Message}");
                return 0;
            }
        }
        if (args.Length == 4 && args[0] == "reject")
        {
            try
            {
                RemapWeights(args[1], args[2], args[3]);
                Console.Error.WriteLine("UNEXPECTED_REMAP_SUCCESS");
                return 10;
            }
            catch (InvalidDataException error) when (error.Message.Contains("maximum is 4", StringComparison.Ordinal))
            {
                Console.WriteLine($"REJECTED_BEFORE_NATIVE_WRITE={error.Message}");
                return 0;
            }
            catch (Exception error)
            {
                Console.Error.WriteLine($"UNEXPECTED_REMAP_ERROR={error.GetType().FullName}: {error.Message}");
                return 11;
            }
        }
        return 2;
    }
}
""",
        encoding="utf-8",
    )

    def write_remap(path: Path, weights: dict[str, int]) -> None:
        path.write_text(
            json.dumps({"vertices": [{"position": [0, 0, 0], "weights": weights}]}),
            encoding="utf-8",
        )

    valid = work / "four.json"
    invalid = work / "five.json"
    write_remap(valid, {"root": 64, "hand": 64, "spine": 64, "arm": 63})
    write_remap(invalid, {f"bone_{index}": 51 for index in range(5)})
    output = work / "native_write" / "output.gr2"
    env = {
        **os.environ,
        "DOTNET_CLI_HOME": str(work / "dotnet_home"),
        "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
        "DOTNET_SKIP_FIRST_TIME_EXPERIENCE": "1",
        "DOTNET_NOLOGO": "1",
        "NUGET_PACKAGES": str(work / "nuget_packages"),
    }
    for variable in ("AOE3_GRANNY2_DLL", "GrannyDllPath", "GrannyRuntimePath"):
        env.pop(variable, None)

    def run(arguments: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [DOTNET, *arguments],
            cwd=work,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            check=False,
        )

    project = work / "RemapContract.csproj"
    built = run(["build", str(project), "--configuration", "Release", "--nologo"])
    assert built.returncode == 0, built.stdout + "\n" + built.stderr
    assert not list(work.rglob("granny2.dll"))

    parsed = run(["run", "--project", str(project), "--configuration", "Release", "--no-build", "--", "parse", str(valid)])
    assert parsed.returncode == 0, parsed.stdout + "\n" + parsed.stderr
    assert "ACCEPTED_WEIGHT_COUNT=4;SUM=255" in parsed.stdout

    rejected = run([
        "run", "--project", str(project), "--configuration", "Release", "--no-build", "--",
        "reject", "missing-source.gr2", str(invalid), str(output),
    ])
    assert rejected.returncode == 0, rejected.stdout + "\n" + rejected.stderr
    assert "REJECTED_BEFORE_NATIVE_WRITE=remap vertex has 5 influences; maximum is 4" in rejected.stdout
    assert "UNEXPECTED_REMAP_ERROR" not in rejected.stderr
    assert not output.exists()
    assert not output.parent.exists()


    def write_plan_case(
        name: str,
        expected_positions: list[list[float]],
        actual_positions: list[list[float]],
        bones: list[str],
    ) -> tuple[Path, Path]:
        remap = work / f"{name}.json"
        remap.write_text(
            json.dumps({
                "vertices": [
                    {"position": position, "weights": {bone: 255}}
                    for position, bone in zip(expected_positions, bones, strict=True)
                ]
            }),
            encoding="utf-8",
        )
        actual = work / f"{name}_actual.json"
        actual.write_text(json.dumps(actual_positions), encoding="utf-8")
        return remap, actual

    def assert_plan(name: str, expected_positions: list[list[float]], actual_positions: list[list[float]],
                    bones: list[str], mode: str, plan: str) -> None:
        remap, actual = write_plan_case(name, expected_positions, actual_positions, bones)
        result = run([
            "run", "--project", str(project), "--configuration", "Release", "--no-build", "--",
            "plan", str(remap), str(actual),
        ])
        assert result.returncode == 0, result.stdout + "\n" + result.stderr
        assert f"PLAN_MODE={mode};PLAN={plan};MAX_ERROR=0" in result.stdout

    assert_plan(
        "unique_identity",
        [[0, 0, 0], [1, 0, 0]],
        [[0, 0, 0], [1, 0, 0]],
        ["root", "hand"],
        "index",
        "0,1",
    )
    assert_plan(
        "duplicate_identity",
        [[0, 0, 0], [0, 0, 0], [1, 0, 0]],
        [[0, 0, 0], [0, 0, 0], [1, 0, 0]],
        ["root", "hand", "spine"],
        "index",
        "0,1,2",
    )
    assert_plan(
        "unique_reorder",
        [[1, 0, 0], [0, 0, 0], [0, 1, 0]],
        [[0, 1, 0], [1, 0, 0], [0, 0, 0]],
        ["root", "hand", "spine"],
        "unique-position",
        "2,0,1",
    )

    ambiguous_remap, ambiguous_actual = write_plan_case(
        "duplicate_ambiguous",
        [[0, 0, 0], [0, 0, 0], [2, 0, 0]],
        [[0, 0, 0], [1, 0, 0], [2, 0, 0]],
        ["root", "hand", "spine"],
    )
    ambiguous = run([
        "run", "--project", str(project), "--configuration", "Release", "--no-build", "--",
        "plan-reject", str(ambiguous_remap), str(ambiguous_actual),
    ])
    assert ambiguous.returncode == 0, ambiguous.stdout + "\n" + ambiguous.stderr
    assert "AMBIGUITY_REJECTED=vertex 0 has an ambiguous duplicate position: remap indices 0 and 1 both match" in ambiguous.stdout
    assert "UNEXPECTED_AMBIGUOUS_PLAN_SUCCESS" not in ambiguous.stderr


@pytest.mark.skipif(DOTNET is None, reason="dotnet SDK is not installed")
def test_obj_group_comparison_accepts_g_and_o_and_fails_without_data(tmp_path: Path) -> None:
    work = tmp_path / "obj_contract"
    work.mkdir()
    program_source = (TOOLS / "granny_weight_dump_dotnet" / "Program.cs").read_text(encoding="utf-8")
    entry = "static int Main(string[] args)"
    assert program_source.count(entry) == 1
    (work / "Program.cs").write_text(program_source.replace(entry, "static int DumpMain(string[] args)"), encoding="utf-8")
    shutil.copy2(TOOLS / "granny_weight_dump_dotnet" / "RemapMode.cs", work / "RemapMode.cs")
    (work / "ObjContract.csproj").write_text(
        """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net8.0</TargetFramework>
    <ImplicitUsings>enable</ImplicitUsings>
    <Nullable>enable</Nullable>
    <EnableDefaultCompileItems>false</EnableDefaultCompileItems>
  </PropertyGroup>
  <ItemGroup>
    <Compile Include="Program.cs" />
    <Compile Include="RemapMode.cs" />
    <Compile Include="ObjHarness.cs" />
  </ItemGroup>
</Project>
""",
        encoding="utf-8",
    )
    (work / "ObjHarness.cs").write_text(
        """using System.Text.Json;

internal static partial class Program
{
    private static float[][] ReadActualPositions(string path)
    {
        using var document = JsonDocument.Parse(File.ReadAllText(path));
        return document.RootElement.EnumerateArray()
            .Select(item => item.EnumerateArray().Select(value => value.GetSingle()).ToArray())
            .ToArray();
    }

    private static int Main(string[] args)
    {
        if (args.Length == 2 && args[0] == "parse")
        {
            var groups = ParseObjGroups(args[1]);
            Console.WriteLine(string.Join(";", groups.OrderBy(pair => pair.Key)
                .Select(pair => $"{pair.Key}={pair.Value.Count}")));
            return 0;
        }
        if (args.Length == 4 && args[0] == "compare")
        {
            double delta = CompareObjGroup(ParseObjGroups(args[1]), args[2], ReadActualPositions(args[3]));
            Console.WriteLine($"POSITION_DELTA={delta:R}");
            return 0;
        }
        if (args.Length == 4 && args[0] == "reject")
        {
            try
            {
                CompareObjGroup(ParseObjGroups(args[1]), args[2], ReadActualPositions(args[3]));
                Console.Error.WriteLine("UNEXPECTED_EMPTY_COMPARISON_SUCCESS");
                return 12;
            }
            catch (InvalidDataException error)
            {
                Console.WriteLine($"COMPARE_REJECTED={error.Message}");
                return 0;
            }
        }
        return 2;
    }
}
""",
        encoding="utf-8",
    )
    project = work / "ObjContract.csproj"
    env = {
        **os.environ,
        "DOTNET_CLI_HOME": str(work / "dotnet_home"),
        "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
        "DOTNET_SKIP_FIRST_TIME_EXPERIENCE": "1",
        "DOTNET_NOLOGO": "1",
        "NUGET_PACKAGES": str(work / "nuget_packages"),
    }
    for variable in ("AOE3_GRANNY2_DLL", "GrannyDllPath", "GrannyRuntimePath"):
        env.pop(variable, None)

    def run(arguments: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [DOTNET, *arguments],
            cwd=work,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            check=False,
        )

    built = run(["build", str(project), "--configuration", "Release", "--nologo"])
    assert built.returncode == 0, built.stdout + "\n" + built.stderr
    assert not list(work.rglob("granny2.dll"))

    obj = work / "groups.obj"
    obj.write_text(
        "g body\nv 0 0 0\nv 1 0 0\no armor\nv 0 1 0\n",
        encoding="utf-8",
    )
    body_positions = work / "body.json"
    body_positions.write_text("[[0,0,0],[1,0,0]]", encoding="utf-8")
    armor_positions = work / "armor.json"
    armor_positions.write_text("[[0,1,0]]", encoding="utf-8")

    def harness(mode: str, obj_path: Path, mesh: str | None = None, positions: Path | None = None) -> subprocess.CompletedProcess[str]:
        arguments = ["run", "--project", str(project), "--configuration", "Release", "--no-build", "--", mode, str(obj_path)]
        if mesh is not None:
            arguments.append(mesh)
        if positions is not None:
            arguments.append(str(positions))
        return run(arguments)

    parsed = harness("parse", obj)
    assert parsed.returncode == 0, parsed.stdout + "\n" + parsed.stderr
    assert "armor=1;body=2" in parsed.stdout
    for mesh, positions in (("body", body_positions), ("armor", armor_positions)):
        compared = harness("compare", obj, mesh, positions)
        assert compared.returncode == 0, compared.stdout + "\n" + compared.stderr
        assert "POSITION_DELTA=0" in compared.stdout

    missing = work / "missing.obj"
    missing.write_text("g other\nv 0 0 0\n", encoding="utf-8")
    missing_result = harness("reject", missing, "body", armor_positions)
    assert missing_result.returncode == 0, missing_result.stdout + "\n" + missing_result.stderr
    assert "COMPARE_REJECTED=OBJ has no vertex data for mesh 'body'" in missing_result.stdout

    empty = work / "empty.obj"
    empty.write_text("g body\n", encoding="utf-8")
    empty_result = harness("reject", empty, "body", armor_positions)
    assert empty_result.returncode == 0, empty_result.stdout + "\n" + empty_result.stderr
    assert "COMPARE_REJECTED=OBJ contains no grouped vertex data" in empty_result.stdout

    mismatch = harness("reject", obj, "body", armor_positions)
    assert mismatch.returncode == 0, mismatch.stdout + "\n" + mismatch.stderr
    assert "COMPARE_REJECTED=body: OBJ vertex count 2 != GR2 1" in mismatch.stdout
