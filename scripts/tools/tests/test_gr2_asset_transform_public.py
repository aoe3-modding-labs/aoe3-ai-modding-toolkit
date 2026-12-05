from __future__ import annotations

import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TOOLS_DIR = ROOT / "scripts" / "tools"
TOOL_NAMES = (
    "gr2_uv_patch_dotnet",
    "gr2_bone_rename_dotnet",
    "granny_anim_split_dotnet",
    "granny_anim_merge_dotnet",
    "gr2_anim_scale_dotnet",
)
RUNTIME_ITEM = {
    "Include": "$(GrannyDllPath)",
    "Link": "granny2.dll",
    "CopyToOutputDirectory": "PreserveNewest",
    "CopyToPublishDirectory": "PreserveNewest",
}
PRIVATE_USER_PATH = re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+[^\s`\"'<>|\\/]+", re.IGNORECASE)
HARNESS_PROJECT = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net8.0</TargetFramework>
    <ImplicitUsings>enable</ImplicitUsings>
    <Nullable>enable</Nullable>
    <StartupObject>TestHarness</StartupObject>
  </PropertyGroup>
</Project>
"""
DOTNET = shutil.which("dotnet")
requires_dotnet = pytest.mark.skipif(DOTNET is None, reason=".NET 8 SDK is not available")
requires_windows = pytest.mark.skipif(os.name != "nt", reason="the x86 CLI regression runs on Windows")


def _tool_files(tool_name: str) -> list[Path]:
    directory = TOOLS_DIR / tool_name
    return sorted(
        path
        for path in directory.rglob("*")
        if path.is_file() and not any(part in {"bin", "obj", "publish"} for part in path.parts)
    )


def _copy_tool_sources(tool_name: str, destination: Path) -> Path:
    project_dir = destination / "scripts" / "tools" / tool_name
    project_dir.mkdir(parents=True)
    for filename in ("Program.cs", f"{tool_name}.csproj"):
        shutil.copyfile(TOOLS_DIR / tool_name / filename, project_dir / filename)
    return project_dir / f"{tool_name}.csproj"


def _run_dotnet(*arguments: str, timeout: int = 300) -> subprocess.CompletedProcess[str]:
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


def _run(executable: Path, *arguments: str, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(executable), *arguments],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def test_projects_share_conditional_runtime_copy_and_avoid_private_paths() -> None:
    for tool_name in TOOL_NAMES:
        project_path = TOOLS_DIR / tool_name / f"{tool_name}.csproj"
        project = ET.parse(project_path).getroot()
        assert project.findtext(".//TargetFramework") == "net8.0", tool_name
        assert project.findtext(".//PlatformTarget") == "x86", tool_name
        for tag in ("Compile", "Content", "EmbeddedResource", "Reference", "ProjectReference", "PackageReference"):
            assert project.findall(f".//{tag}") == [], f"{tool_name}: unexpected {tag}"

        runtime_groups = [group for group in project.findall("ItemGroup") if group.findall("None")]
        assert len(runtime_groups) == 1, tool_name
        group = runtime_groups[0]
        assert group.attrib.get("Condition") == "'$(GrannyDllPath)' != ''"
        runtime_items = group.findall("None")
        assert len(runtime_items) == 1
        assert runtime_items[0].attrib == RUNTIME_ITEM

        for element in project.iter():
            for value in element.attrib.values():
                assert "granny_anim_dump_dotnet" not in value, f"{tool_name}: hard-coded donor path"
                assert "lib/win32" not in value and "lib\\win32" not in value, tool_name

    for tool_name in TOOL_NAMES:
        for path in _tool_files(tool_name):
            text = path.read_text(encoding="utf-8")
            assert PRIVATE_USER_PATH.search(text) is None, path


def test_uv_patch_readme_declares_experimental_input_contract() -> None:
    readme = TOOLS_DIR / "gr2_uv_patch_dotnet" / "README.md"
    text = readme.read_text(encoding="utf-8")
    for token in (
        "实验性",
        "official_positions.bin",
        "official_uv.bin",
        "params.json",
        "没有生产者",
        "拒绝覆盖",
        "x86",
        "NOT_RUN",
    ):
        assert token in text, token


def test_scale_and_bone_rename_refuse_overwrite_before_loading_runtime() -> None:
    for tool_name in ("gr2_bone_rename_dotnet", "gr2_anim_scale_dotnet"):
        program = (TOOLS_DIR / tool_name / "Program.cs").read_text(encoding="utf-8")
        assert "IntPtr.Size != 4" in program, tool_name
        assert "output exists" in program, tool_name
        assert "ERROR: run as x86" in program, tool_name


@requires_dotnet
def test_projects_build_without_runtime_and_copy_explicit_runtime(tmp_path: Path) -> None:
    fake_runtime = tmp_path / "provided runtime" / "granny2.dll"
    fake_runtime.parent.mkdir()
    fake_runtime.write_bytes(b"synthetic runtime placeholder; build copies but never loads it")

    for tool_name in TOOL_NAMES:
        project = _copy_tool_sources(tool_name, tmp_path)

        plain_output = tmp_path / f"{tool_name}-without-runtime"
        _run_dotnet(
            "build", str(project), "--configuration", "Release",
            "--nologo", "--verbosity", "quiet", "--output", str(plain_output),
        )
        assert (plain_output / f"{tool_name}.dll").is_file(), tool_name
        assert not (plain_output / "granny2.dll").exists(), tool_name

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
@requires_windows
def test_x86_usage_and_overwrite_refusal_without_runtime(tmp_path: Path) -> None:
    executables: dict[str, Path] = {}
    for tool_name in TOOL_NAMES:
        project = _copy_tool_sources(tool_name, tmp_path)
        output = tmp_path / f"publish-{tool_name}"
        _run_dotnet(
            "publish", str(project), "--configuration", "Release",
            "--runtime", "win-x86", "--self-contained", "true",
            "--nologo", "--verbosity", "quiet", "--output", str(output),
        )
        executable = output / f"{tool_name}.exe"
        assert executable.is_file(), tool_name
        assert not (output / "granny2.dll").exists(), tool_name
        executables[tool_name] = executable

    for tool_name in TOOL_NAMES:
        result = _run(executables[tool_name])
        assert result.returncode == 1, f"{tool_name}: {result.stderr}"
        assert "usage:" in result.stderr.lower(), tool_name

    bone = executables["gr2_bone_rename_dotnet"]
    dummy = tmp_path / "dummy.bin"
    dummy.write_bytes(b"not a gr2")
    existing = tmp_path / "existing.gr2"
    existing.write_bytes(b"do not overwrite")
    expected = {
        ("--map", "bad"): "bad mapping",
        ("--tag", "x"): "invalid --tag",
    }
    for extra, message in expected.items():
        result = _run(bone, str(dummy), str(tmp_path / "new.gr2"), *extra)
        assert result.returncode == 1, result.stderr
        assert message in result.stderr, result.stderr
    result = _run(bone, str(dummy), str(tmp_path / "new.gr2"))
    assert result.returncode == 1
    assert "nothing to do" in result.stderr
    result = _run(bone, str(dummy), str(existing), "--map", "a=b")
    assert result.returncode == 3
    assert "output exists" in result.stderr

    scale = executables["gr2_anim_scale_dotnet"]
    model = tmp_path / "model.gr2"
    patched = tmp_path / "patched.gr2"
    bones = tmp_path / "bones.csv"
    model.write_bytes(b"not a gr2")
    patched.write_bytes(b"not a gr2")
    bones.write_text("# comment\nbone_a\n", encoding="utf-8")
    result = _run(scale, str(dummy), str(model), str(patched), "nope", str(bones), str(tmp_path / "scaled.gr2"))
    assert result.returncode == 1
    assert "invalid scale" in result.stderr
    result = _run(scale, str(dummy), str(model), str(patched), "2", str(bones), str(existing))
    assert result.returncode == 3
    assert "output exists" in result.stderr

    uv_patch = executables["gr2_uv_patch_dotnet"]
    params = tmp_path / "params.json"
    params.write_text("{}", encoding="utf-8")
    positions = tmp_path / "positions.bin"
    uvs = tmp_path / "uvs.bin"
    positions.write_bytes(b"\0" * 12)
    uvs.write_bytes(b"\0" * 8)
    result = _run(uv_patch, str(dummy), str(params), str(positions), str(uvs), str(existing))
    assert result.returncode == 3
    assert "output exists" in result.stderr

    for tool_name in ("granny_anim_split_dotnet", "granny_anim_merge_dotnet"):
        result = _run(executables[tool_name], str(dummy), str(dummy), str(existing))
        assert result.returncode != 0, tool_name
        assert "already exists" in result.stderr, result.stderr


@requires_dotnet
@requires_windows
def test_x86_guard_rejects_64bit_host(tmp_path: Path) -> None:
    for tool_name in TOOL_NAMES:
        source_root = tmp_path / f"anycpu-{tool_name}"
        project = _copy_tool_sources(tool_name, source_root)
        output = tmp_path / f"anycpu-{tool_name}-output"
        intermediate = tmp_path / f"anycpu-{tool_name}-obj"
        _run_dotnet(
            "build", str(project), "--configuration", "Release",
            "--nologo", "--verbosity", "quiet", "--output", str(output),
            "--property:PlatformTarget=AnyCPU",
            f"--property:BaseIntermediateOutputPath={intermediate}{os.sep}",
            "--property:RuntimeIdentifier=",
        )
        result = _run(Path(DOTNET or "dotnet"), str(output / f"{tool_name}.dll"))
        assert result.returncode == 2, f"{tool_name}: {result.stderr}"
        assert "run as x86" in result.stderr.lower(), tool_name


BONE_RENAME_HARNESS = r'''internal static class TestHarness
{
    private static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }

    public static int Main()
    {
        var map = new Dictionary<string, string>(StringComparer.Ordinal) { ["Bip01_Head"] = "Head" };
        Check(Program.MapName("Bip01_Head", map, "pikeman") == "Head", "explicit map must win");
        Check(Program.MapName("Bip01_Neck", map, "pikeman") == "Pikeman_Neck", "pikeman preset");
        Check(Program.MapName("Bip01", map, "pikeman") == "Pikeman", "pikeman root");
        Check(Program.MapName("Bip01_L_Hand", map, "bip01space") == "Bip01 L Hand", "bip01space preset");
        Check(Program.MapName("bone_x", map, "none") == "bone_x", "non-prefixed name unchanged");
        var parsed = Program.ParseMap(" a = b , c=d ");
        Check(parsed["a"] == "b" && parsed["c"] == "d", "parse map");
        foreach (var bad in new[] { "a", "=b", "a=", "a=b,a=c", "" })
        {
            bool threw = false;
            try { Program.ParseMap(bad); } catch (FormatException) { threw = true; }
            Check(threw, "reject mapping " + bad);
        }
        Console.WriteLine("MANAGED_STUB_PASS bone_rename");
        return 0;
    }
}
'''
ANIM_SCALE_HARNESS = r'''internal static class TestHarness
{
    private static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }

    public static int Main()
    {
        Check(Program.TrackBoneName("Transform:bone_launchpoint") == "bone_launchpoint", "last colon");
        Check(Program.TrackBoneName("bone_x") == "bone_x", "no colon");
        Check(Program.TrackBoneName("a:b:c") == "c", "multiple colons");
        var bones = Program.ParseBoneList(new[] { "# comment", "", " bone_a ", "bone_b\t" });
        Check(bones.SequenceEqual(new[] { "bone_a", "bone_b" }), "bone list parsing");
        Console.WriteLine("MANAGED_STUB_PASS anim_scale");
        return 0;
    }
}
'''
UV_PATCH_HARNESS = r'''internal static class TestHarness
{
    private static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }

    private static Program.Params Params(string mesh, int count, params Program.UvWrite[] writes)
    {
        return new Program.Params { mesh = mesh, vertex_count = count, uv_writes = writes.ToList() };
    }

    private static Program.UvWrite Write(int index, params float[] uv)
    {
        return new Program.UvWrite { index = index, uv = uv };
    }

    private static bool Rejects(Program.Params prm)
    {
        try { Program.ValidateParams(prm); }
        catch (InvalidDataException) { return true; }
        return false;
    }

    public static int Main()
    {
        Program.ValidateParams(Params("mesh", 2, Write(0, 0.5f, 0.25f), Write(1, 0f, 1f)));
        Check(Rejects(Params("", 2, Write(0, 0f, 0f))), "empty mesh");
        Check(Rejects(Params("mesh", 0, Write(0, 0f, 0f))), "zero vertex count");
        Check(Rejects(Params("mesh", 2)), "empty writes");
        Check(Rejects(Params("mesh", 2, Write(-1, 0f, 0f))), "negative index");
        Check(Rejects(Params("mesh", 2, Write(2, 0f, 0f))), "index at count");
        Check(Rejects(Params("mesh", 2, Write(0, 0f))), "short uv");
        Check(Rejects(Params("mesh", 2, Write(0, 0f, float.NaN))), "nan uv");
        Check(Rejects(Params("mesh", 2, Write(0, 0f, 0f), Write(0, 1f, 1f))), "duplicate index");
        Console.WriteLine("MANAGED_STUB_PASS uv_patch");
        return 0;
    }
}
'''
HARNESSES = {
    "gr2_bone_rename_dotnet": BONE_RENAME_HARNESS,
    "gr2_anim_scale_dotnet": ANIM_SCALE_HARNESS,
    "gr2_uv_patch_dotnet": UV_PATCH_HARNESS,
}


@requires_dotnet
@requires_windows
def test_pure_helpers_and_input_contract_with_managed_stub(tmp_path: Path) -> None:
    for tool_name, harness_source in HARNESSES.items():
        source_dir = tmp_path / f"harness-{tool_name}"
        source_dir.mkdir()
        shutil.copyfile(TOOLS_DIR / tool_name / "Program.cs", source_dir / "Program.cs")
        (source_dir / "harness.csproj").write_text(HARNESS_PROJECT, encoding="utf-8")
        (source_dir / "TestHarness.cs").write_text(harness_source, encoding="utf-8")
        output = tmp_path / f"harness-output-{tool_name}"
        _run_dotnet(
            "build", str(source_dir / "harness.csproj"), "--configuration", "Release",
            "--nologo", "--verbosity", "quiet", "--output", str(output),
        )
        result = _run(Path(DOTNET or "dotnet"), str(output / "harness.dll"))
        assert result.returncode == 0, f"{tool_name}: {result.stderr}"
        assert "MANAGED_STUB_PASS" in result.stdout, tool_name
