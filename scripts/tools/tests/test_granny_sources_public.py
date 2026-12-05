from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TOOLS_DIR = ROOT / "scripts" / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import dotnet_tool  # noqa: E402

TOOL_NAMES = (
    "granny_contract_dump_dotnet",
    "granny_mesh_contract_dump_dotnet",
    "granny_mesh_bounds_dotnet",
    "granny_material_name_dump_dotnet",
    "granny_vertex_component_dump_dotnet",
    "granny_anim_dump_dotnet",
    "granny_obj_dump_dotnet",
)
TOOL_SOURCES = tuple(
    Path("scripts/tools") / name / filename
    for name in TOOL_NAMES
    for filename in ("Program.cs", f"{name}.csproj")
)
PUBLIC_SOURCES = (
    Path("scripts/tools/dotnet_tool.py"),
    *TOOL_SOURCES,
    Path("scripts/tools/granny_anim_dump_dotnet/README.md"),
    Path("scripts/tools/tests/test_granny_sources_public.py"),
)
FORBIDDEN_EXPORT_SUFFIXES = {
    ".bin", ".obj", ".dll", ".exe", ".pdb", ".gr2", ".ddt", ".hkt", ".bar"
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


def _copy_tool_sources(tool_name: str, destination: Path) -> Path:
    project_dir = destination / "scripts" / "tools" / tool_name
    project_dir.mkdir(parents=True)
    for filename in ("Program.cs", f"{tool_name}.csproj"):
        shutil.copyfile(TOOLS_DIR / tool_name / filename, project_dir / filename)
    return project_dir / f"{tool_name}.csproj"


def _run_dotnet(*arguments: str, timeout: int = 180) -> subprocess.CompletedProcess[str]:
    assert DOTNET is not None
    return subprocess.run(
        [DOTNET, *arguments],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def test_public_export_closure_is_text_only_and_self_contained() -> None:
    assert len(PUBLIC_SOURCES) == 17
    assert len(set(PUBLIC_SOURCES)) == len(PUBLIC_SOURCES)
    for relative_path in PUBLIC_SOURCES:
        assert relative_path.suffix.lower() not in FORBIDDEN_EXPORT_SUFFIXES
        assert not any(part in {"bin", "obj", "publish"} for part in relative_path.parts)
        source = ROOT / relative_path
        assert source.is_file(), relative_path
        source.read_text(encoding="utf-8")

    for tool_name in TOOL_NAMES:
        project_path = TOOLS_DIR / tool_name / f"{tool_name}.csproj"
        project = ET.parse(project_path).getroot()
        for tag in ("Compile", "Content", "EmbeddedResource", "Reference", "ProjectReference", "PackageReference"):
            assert project.findall(f".//{tag}") == [], f"{tool_name}: unexpected {tag}"

        runtime_groups = [group for group in project.findall("ItemGroup") if group.findall("None")]
        assert len(runtime_groups) == 1, tool_name
        group = runtime_groups[0]
        assert group.attrib.get("Condition") == "'$(GrannyDllPath)' != ''"
        runtime_items = group.findall("None")
        assert len(runtime_items) == 1
        runtime = runtime_items[0]
        assert runtime.attrib == {
            "Include": "$(GrannyDllPath)",
            "Link": "granny2.dll",
            "CopyToOutputDirectory": "PreserveNewest",
            "CopyToPublishDirectory": "PreserveNewest",
        }


def test_public_sources_do_not_contain_private_markers() -> None:
    for relative_path in PUBLIC_SOURCES:
        text = (ROOT / relative_path).read_text(encoding="utf-8")
        for pattern in PRIVATE_PATTERNS:
            assert pattern.search(text) is None, f"{relative_path}: {pattern.pattern}"


def test_source_contract_preserves_existing_cli_modes() -> None:
    expected_tokens = {
        "granny_contract_dump_dotnet": ("input.gr2",),
        "granny_mesh_contract_dump_dotnet": ("output.json", "--skeleton-only"),
        "granny_mesh_bounds_dotnet": ("foreach (var input in args)",),
        "granny_material_name_dump_dotnet": ("input.gr2",),
        "granny_vertex_component_dump_dotnet": ("--counts-only", "input.gr2"),
        "granny_anim_dump_dotnet": ("--output", "--values"),
        "granny_obj_dump_dotnet": ("--bones", "out.obj"),
    }
    for tool_name, tokens in expected_tokens.items():
        program = (TOOLS_DIR / tool_name / "Program.cs").read_text(encoding="utf-8")
        assert "Main(string[] args)" in program
        assert 'GrannyDll = "granny2.dll"' in program
        for token in tokens:
            assert token in program, f"{tool_name}: missing {token}"


def test_vertex_component_main_uses_type_names_and_converted_positions() -> None:
    program = (TOOLS_DIR / "granny_vertex_component_dump_dotnet" / "Program.cs").read_text(encoding="utf-8")
    assert "ReadVertexFormat(vd.VertexType, GrannyGetTotalObjectSize(vd.VertexType))" in program
    assert "components.AddRange(format.Members.Select(member => member.Name))" in program
    assert "ReadConvertedPositionBounds(info, vdPtr, vd.VertexCount)" in program
    assert "GrannyCopyMeshVertices(mesh, positionType, buffer)" in program
    assert "return ReadPositionBounds(buffer, vertexCount, 12, 0)" in program
    assert "PtrAt(vd.VertexComponentNames" not in program
    assert "const int stride = 44" not in program


def test_dotnet_tool_forwards_optional_runtime_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dotnet_tool, "REPO_ROOT", tmp_path)
    project = tmp_path / "scripts/tools/example/example.csproj"
    project.parent.mkdir(parents=True)
    project.write_text("<Project />", encoding="utf-8")
    expected = tmp_path / "scripts/tools/example/bin/Release/net8.0/win-x86/publish/example.exe"
    commands: list[list[str]] = []

    def fake_publish(command: list[str], check: bool) -> None:
        assert check is True
        commands.append(command)
        expected.parent.mkdir(parents=True, exist_ok=True)
        expected.write_bytes(b"synthetic executable")

    monkeypatch.setattr(dotnet_tool.subprocess, "run", fake_publish)
    monkeypatch.delenv("AOE3_GRANNY2_DLL", raising=False)
    assert dotnet_tool.ensure_dotnet_tool("example", "example.exe") == expected
    assert not any("GrannyDllPath" in argument for argument in commands[0])
    runtime_index = commands[0].index("--runtime")
    assert commands[0][runtime_index + 1] == "win-x86"

    expected.unlink()
    runtime = tmp_path / "runtime with spaces" / "granny2.dll"
    runtime.parent.mkdir()
    runtime.write_bytes(b"synthetic placeholder; never loaded")
    monkeypatch.setenv("AOE3_GRANNY2_DLL", str(runtime))
    assert dotnet_tool.ensure_dotnet_tool("example", "example.exe") == expected
    assert commands[1][-1] == f"--property:GrannyDllPath={runtime.resolve()}"


@requires_dotnet
def test_dotnet_tool_publishes_source_only_project_and_runs_usage_without_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool_name = "granny_contract_dump_dotnet"
    source_root = tmp_path / "source-only-repo"
    _copy_tool_sources(tool_name, source_root)
    monkeypatch.setattr(dotnet_tool, "REPO_ROOT", source_root)
    monkeypatch.delenv("AOE3_GRANNY2_DLL", raising=False)

    executable = dotnet_tool.ensure_dotnet_tool(tool_name, f"{tool_name}.exe")
    assert executable.is_file()
    assert not (executable.parent / "granny2.dll").exists()
    if os.name == "nt":
        result = subprocess.run(
            [str(executable)],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        assert result.returncode == 1, result.stderr
        assert "Usage: granny_contract_dump_dotnet input.gr2" in result.stderr


@requires_dotnet
def test_all_projects_build_without_runtime_and_copy_explicit_fake_runtime(tmp_path: Path) -> None:
    fake_runtime = tmp_path / "provided runtime" / "granny2.dll"
    fake_runtime.parent.mkdir()
    fake_runtime.write_bytes(b"synthetic runtime placeholder; build copies but never loads it")

    for tool_name in TOOL_NAMES:
        project = _copy_tool_sources(tool_name, tmp_path)
        clean_output = tmp_path / f"{tool_name}-without-runtime"
        _run_dotnet(
            "build", str(project), "--configuration", "Release",
            "--nologo", "--verbosity", "quiet", "--output", str(clean_output),
        )
        assert (clean_output / f"{tool_name}.dll").is_file(), tool_name
        assert not (clean_output / "granny2.dll").exists(), tool_name

        configured_output = tmp_path / f"{tool_name}-with-fake-runtime"
        _run_dotnet(
            "build", str(project), "--configuration", "Release",
            "--nologo", "--verbosity", "quiet", "--output", str(configured_output),
            f"--property:GrannyDllPath={fake_runtime.resolve()}",
        )
        copied_runtime = configured_output / "granny2.dll"
        assert copied_runtime.is_file(), tool_name
        assert copied_runtime.read_bytes() == fake_runtime.read_bytes(), tool_name


@requires_dotnet
@pytest.mark.skipif(os.name != "nt", reason="the x86 managed regression executable requires Windows")
def test_vertex_component_type_layout_and_bounds_with_managed_stub(tmp_path: Path) -> None:
    tool_name = "granny_vertex_component_dump_dotnet"
    project = _copy_tool_sources(tool_name, tmp_path)
    project.write_text(
        """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net8.0</TargetFramework>
    <PlatformTarget>x86</PlatformTarget>
    <ImplicitUsings>enable</ImplicitUsings>
    <Nullable>enable</Nullable>
    <StartupObject>TestHarness</StartupObject>
  </PropertyGroup>
</Project>
""",
        encoding="utf-8",
    )
    (project.parent / "TestHarness.cs").write_text(
        r'''using System.Runtime.InteropServices;

internal static class TestHarness
{
    private static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }

    public static int Main()
    {
        string[] names =
        {
            "Position", "BoneWeights", "BoneIndices", "Normal",
            "Tangent", "Binormal", "TangentBinormalCross", "TextureCoordinates0"
        };
        int[] kinds = { 10, 14, 12, 10, 10, 10, 10, 10 };
        int[] widths = { 3, 4, 4, 3, 3, 3, 3, 2 };
        int[] offsets = { 0, 12, 16, 20, 32, 44, 56, 68 };
        IntPtr type = Marshal.AllocHGlobal(32 * (names.Length + 1));
        IntPtr vertices = Marshal.AllocHGlobal(2 * 76);
        var strings = new List<IntPtr>();
        try
        {
            for (int i = 0; i < 32 * (names.Length + 1); i++) Marshal.WriteByte(type, i, 0);
            for (int i = 0; i < 2 * 76; i++) Marshal.WriteByte(vertices, i, 0x7F);
            for (int i = 0; i < names.Length; i++)
            {
                IntPtr name = Marshal.StringToHGlobalAnsi(names[i]);
                strings.Add(name);
                Marshal.WriteInt32(type, i * 32, kinds[i]);
                Marshal.WriteInt32(type, i * 32 + 4, name.ToInt32());
                Marshal.WriteInt32(type, i * 32 + 12, widths[i]);
            }

            var format = Program.ReadVertexFormat(type, 76);
            Check(format.Stride == 76, "type-derived stride");
            Check(format.Members.Count == 8, "component count");
            Check(format.Members.Select(member => member.Name).SequenceEqual(names), "component names");
            Check(format.Members.Select(member => member.Offset).SequenceEqual(offsets), "packed offsets");

            bool rejectedWrongStride = false;
            try { Program.ReadVertexFormat(type, 44); }
            catch (InvalidDataException) { rejectedWrongStride = true; }
            Check(rejectedWrongStride, "legacy 44-byte stride must be rejected");

            void WritePosition(int vertex, float x, float y, float z)
            {
                int offset = vertex * format.Stride;
                Marshal.WriteInt32(vertices, offset, BitConverter.SingleToInt32Bits(x));
                Marshal.WriteInt32(vertices, offset + 4, BitConverter.SingleToInt32Bits(y));
                Marshal.WriteInt32(vertices, offset + 8, BitConverter.SingleToInt32Bits(z));
            }
            WritePosition(0, 1, 2, 3);
            WritePosition(1, -4, 5, -2);
            var bounds = Program.ReadPositionBounds(vertices, 2, format.Stride, 0);
            Check(bounds.HasValue, "bounds available");
            Check(bounds.Value.Min.SequenceEqual(new float[] { -4, 2, -2 }), "minimum position");
            Check(bounds.Value.Max.SequenceEqual(new float[] { 1, 5, 3 }), "maximum position");
            Console.WriteLine("MANAGED_STUB_PASS components=8 stride=76 min=-4,2,-2 max=1,5,3");
            return 0;
        }
        finally
        {
            foreach (IntPtr value in strings) Marshal.FreeHGlobal(value);
            Marshal.FreeHGlobal(vertices);
            Marshal.FreeHGlobal(type);
        }
    }
}
''',
        encoding="utf-8",
    )
    output = tmp_path / "managed-stub-publish"
    _run_dotnet(
        "publish", str(project), "--configuration", "Release",
        "--runtime", "win-x86", "--self-contained", "true",
        "--nologo", "--verbosity", "quiet", "--output", str(output),
    )
    assert not (output / "granny2.dll").exists()
    result = subprocess.run(
        [str(output / f"{tool_name}.exe")],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "MANAGED_STUB_PASS components=8 stride=76 min=-4,2,-2 max=1,5,3" in result.stdout


@pytest.mark.skipif(
    os.name != "nt"
    or DOTNET is None
    or os.environ.get("RUN_GRANNY_INTEGRATION") != "1"
    or not os.environ.get("AOE3_GRANNY2_DLL"),
    reason="opt-in real Granny DLL load probe; real GR2 parsing is not covered",
)
def test_opt_in_real_dll_loads_and_rejects_synthetic_empty_input(tmp_path: Path) -> None:
    tool_name = "granny_contract_dump_dotnet"
    project = _copy_tool_sources(tool_name, tmp_path)
    output = tmp_path / "published"
    runtime = Path(os.environ["AOE3_GRANNY2_DLL"]).expanduser().resolve()
    if not runtime.is_file():
        pytest.skip("configured Granny DLL is unavailable")
    _run_dotnet(
        "publish", str(project), "--configuration", "Release",
        "--runtime", "win-x86", "--self-contained", "true",
        "--nologo", "--verbosity", "quiet", "--output", str(output),
        f"--property:GrannyDllPath={runtime}",
    )
    synthetic_input = tmp_path / "empty.gr2"
    synthetic_input.write_bytes(b"")
    result = subprocess.run(
        [str(output / f"{tool_name}.exe"), str(synthetic_input)],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert result.returncode == 3, result.stderr
    assert "GrannyReadEntireFile failed" in result.stderr
