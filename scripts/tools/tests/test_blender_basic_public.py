"""Public regression tests for the Blender basic tool group.

All Blender binary inputs (.blend/.fbx/.obj) are synthesized under pytest's
tmp_path, so this module never stores assets.  Blender-dependent tests skip
explicitly when no executable is discoverable; set BLENDER_BIN to a Blender
4.0+ binary to run them.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import types
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1]
REPO = TOOLS.parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import normalize_transform as normalize_module  # noqa: E402

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
BLENDER_GROUP_SOURCES = (
    "scripts/tools/inspect_blend_contract.py",
    "scripts/tools/inspect_fbx_uv_layers.py",
    "scripts/tools/normalize_transform.py",
    "scripts/tools/bake_uv_ao.py",
    "scripts/tools/quick_obj_preview.py",
    "scripts/tools/count_blend_polys.py",
    "scripts/tools/tests/test_blender_basic_public.py",
)


def _discover_blender() -> str | None:
    for env_name in ("BLENDER_BIN", "BLENDER"):
        raw = os.environ.get(env_name)
        if not raw:
            continue
        candidate = Path(raw)
        if candidate.is_file():
            return str(candidate)
        found = shutil.which(raw)
        if found:
            return found
    found = shutil.which("blender")
    if found:
        return found
    if os.name == "nt":
        program_files = os.environ.get("ProgramFiles", "C:/Program Files")
        candidates = sorted(
            Path(program_files).glob("Blender Foundation/Blender */blender.exe")
        )
        if candidates:
            return str(candidates[-1])
    return None


BLENDER = _discover_blender()


def _blender_version(executable: str) -> tuple[int, int]:
    proc = subprocess.run(
        [executable, "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    match = re.search(r"Blender\s+(\d+)\.(\d+)", proc.stdout)
    return (int(match.group(1)), int(match.group(2))) if match else (0, 0)


@pytest.fixture(scope="session")
def blender_bin() -> str:
    if BLENDER is None:
        pytest.skip(
            "Blender executable not found; set BLENDER_BIN to run headless integration tests"
        )
    version = _blender_version(BLENDER)
    if version < (4, 0):
        pytest.skip(
            f"Blender {version[0]}.{version[1]} is too old for the 4.x OBJ/FBX operators; "
            "set BLENDER_BIN to Blender 4.0+"
        )
    return BLENDER


def _run_blender(
    blender: str,
    script: Path,
    args: tuple[str, ...] = (),
    *,
    blend: Path | None = None,
    dashdash: bool = True,
) -> subprocess.CompletedProcess:
    command = [blender, "-b"]
    command.append(str(blend) if blend is not None else "--factory-startup")
    command.extend(["--python-exit-code", "1", "--python", str(script)])
    if dashdash:
        command.append("--")
        command.extend(str(arg) for arg in args)
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )


def _json_objects(text: str) -> list[dict]:
    objects: list[dict] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("{"):
            continue
        try:
            value = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            objects.append(value)
    return objects


def _error_object(proc: subprocess.CompletedProcess) -> dict:
    errors = [item for item in _json_objects(proc.stdout) if item.get("status") == "error"]
    assert len(errors) == 1, proc.stdout + "\n" + proc.stderr
    assert proc.stdout.strip().splitlines()[-1].startswith("{")
    return errors[0]


def _png_dimensions(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == PNG_SIGNATURE
    return struct.unpack(">II", data[16:24])


# ---------------------------------------------------------------------------
# Fake bpy: normalize_transform contract without a Blender installation
# ---------------------------------------------------------------------------


class _FakeVertex:
    def __init__(self, coordinates: tuple[float, float, float]) -> None:
        self.co = types.SimpleNamespace(x=coordinates[0], y=coordinates[1], z=coordinates[2])


class _FakeMesh:
    def __init__(self, coordinates: list[tuple[float, float, float]]) -> None:
        self.vertices = [_FakeVertex(item) for item in coordinates]
        self.update_calls = 0

    def update(self) -> None:
        self.update_calls += 1


class _FakeObject:
    def __init__(
        self,
        name: str,
        coordinates: list[tuple[float, float, float]],
        *,
        location: tuple[float, float, float] = (0.0, 0.0, 0.0),
        rotation_euler: tuple[float, float, float] = (0.0, 0.0, 0.0),
        scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
    ) -> None:
        self.name = name
        self.data = _FakeMesh(coordinates)
        self.location = list(location)
        self.rotation_euler = list(rotation_euler)
        self.scale = list(scale)


def _install_fake_bpy(monkeypatch: pytest.MonkeyPatch):
    module = types.ModuleType("bpy")
    calls: list[dict] = []

    def transform_apply(*, location: bool, rotation: bool, scale: bool) -> None:
        calls.append({"location": location, "rotation": rotation, "scale": scale})
        obj = module.context.view_layer.objects.active
        rotation_x, _rotation_y, rotation_z = obj.rotation_euler
        scale_x, scale_y, scale_z = obj.scale
        cos_z, sin_z = math.cos(rotation_z), math.sin(rotation_z)
        for vertex in obj.data.vertices:
            x = vertex.co.x * scale_x
            y = vertex.co.y * scale_y
            z = vertex.co.z * scale_z
            vertex.co.x = x * cos_z - y * sin_z
            vertex.co.y = x * sin_z + y * cos_z
            vertex.co.z = z
        # The real operator keeps Euler X/Y untouched only when it is zero; this
        # unit fixture uses zero X/Y, so identity is the correct fake result.
        obj.rotation_euler = [0.0, 0.0, 0.0]
        obj.scale = [1.0, 1.0, 1.0]

    module.ops = types.SimpleNamespace(
        object=types.SimpleNamespace(transform_apply=transform_apply)
    )
    module.context = types.SimpleNamespace(
        view_layer=types.SimpleNamespace(objects=types.SimpleNamespace(active=None))
    )
    monkeypatch.setitem(sys.modules, "bpy", module)
    return module, calls


def test_normalize_transform_with_fake_bpy(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
) -> None:
    bpy, calls = _install_fake_bpy(monkeypatch)
    obj = _FakeObject(
        "FakeMesh",
        [(1.0, 0.0, -1.0), (0.0, 1.0, -1.0)],
        location=(5.0, 6.0, 7.0),
        rotation_euler=(0.0, 0.0, math.pi / 2),
        scale=(2.0, 2.0, 1.0),
    )
    bpy.context.view_layer.objects.active = obj

    result = normalize_module.normalize_transform(obj)

    assert calls == [{"location": False, "rotation": True, "scale": True}]
    assert result["before"]["location"] == (5.0, 6.0, 7.0)
    assert result["after"]["location"] == (5.0, 6.0, 7.0)
    assert result["before"]["scale"] == (2.0, 2.0, 1.0)
    assert result["after"]["scale"] == (1.0, 1.0, 1.0)
    assert result["after"]["rotation_euler"] == (0.0, 0.0, 0.0)
    assert result["min_z_before"] == pytest.approx(-1.0)
    assert result["min_z_after_apply"] == pytest.approx(-1.0)
    assert result["z_offset"] == pytest.approx(1.0)
    assert result["min_z_final"] == pytest.approx(0.0)
    assert min(vertex.co.z for vertex in obj.data.vertices) == pytest.approx(0.0)
    assert obj.data.update_calls == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""

    verbose_obj = _FakeObject(
        "VerboseMesh",
        [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0)],
        rotation_euler=(0.0, 0.0, math.pi / 2),
    )
    bpy.context.view_layer.objects.active = verbose_obj
    normalize_module.normalize_transform(verbose_obj, verbose=True)

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "[normalize_transform]" in captured.err
    assert len(calls) == 2


# ---------------------------------------------------------------------------
# Static public-source guarantees
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("relative_path", BLENDER_GROUP_SOURCES[:-1])
def test_public_sources_have_guarded_main_and_no_local_paths(relative_path: str) -> None:
    text = (REPO / relative_path).read_text(encoding="utf-8")
    lowered = text.lower()
    forbidden_markers = (
        "c:" + "\\users\\",
        "c:" + "/users/",
        "/" + "home/",
        "blender foundation",
    )
    assert all(marker not in lowered for marker in forbidden_markers)
    assert 'if __name__ == "__main__":' in text


def test_quick_obj_preview_uses_per_view_paths() -> None:
    text = (TOOLS / "quick_obj_preview.py").read_text(encoding="utf-8")
    assert '.replace(".png"' not in text
    assert "render_paths(" in text
    assert "no mesh objects" in text


def test_blender_group_passes_public_toolkit_gates(tmp_path: Path) -> None:
    manifest_path = REPO / "public" / "manifest.json"
    if not manifest_path.is_file():
        pytest.skip("public manifest is not part of the exported package")
    import build_public_toolkit as builder

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    existing_targets = {item["target"] for item in manifest["exports"]}
    for relative_path in BLENDER_GROUP_SOURCES:
        if relative_path not in existing_targets:
            manifest["exports"].append(
                {"source": relative_path, "target": relative_path}
            )
    temporary_manifest = tmp_path / "manifest.json"
    temporary_manifest.write_text(json.dumps(manifest), encoding="utf-8")

    report = builder.check_toolkit(REPO, temporary_manifest)

    assert report["status"] == "OK"
    assert report["errors"] == []


# ---------------------------------------------------------------------------
# Synthetic Blender assets (generated at test time; never committed)
# ---------------------------------------------------------------------------

_ASSET_BUILD_SCRIPT = r'''
import bpy
import json
import os
from pathlib import Path

root = Path(os.environ["BLENDER_BASIC_ASSET_ROOT"])
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

mesh = bpy.data.meshes.new("SyntheticMesh")
vertices = [
    (-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0),
    (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1),
]
faces = [
    (0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4),
    (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7),
]
mesh.from_pydata(vertices, [], faces)
mesh.update()

uv_map = mesh.uv_layers.new(name="UVMap")
light_map = mesh.uv_layers.new(name="LightMap")
for loop in mesh.loops:
    index = loop.vertex_index
    uv_map.data[loop.index].uv = ((index % 2), (index // 2) / 3.0)
    light_map.data[loop.index].uv = (0.25, 0.75)

material = bpy.data.materials.new("SyntheticMaterial")
material.use_nodes = True
material["id_array"] = [1, 2, 3]
material["id_group"] = {"label": "probe", "weights": [0.25, 0.5], "enabled": True}
material["scalar"] = 2.5

obj = bpy.data.objects.new("SyntheticMeshObject", mesh)
scene.collection.objects.link(obj)
obj.data.materials.append(material)
obj.rotation_euler = (0.35, 0.0, 0.5)
obj.scale = (1.5, 1.5, 1.5)

armature = bpy.data.armatures.new("SyntheticArmature")
rig = bpy.data.objects.new("SyntheticRig", armature)
scene.collection.objects.link(rig)
bpy.ops.object.select_all(action="DESELECT")
rig.select_set(True)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
bone = armature.edit_bones.new("Root")
bone.head = (0, 0, 0)
bone.tail = (0, 1, 0)
bone.roll = 0.75
bpy.ops.object.mode_set(mode="OBJECT")

bpy.ops.object.select_all(action="DESELECT")
obj.select_set(True)
bpy.context.view_layer.objects.active = obj
bpy.ops.export_scene.fbx(
    filepath=str(root / "synthetic.fbx"),
    use_selection=True,
    add_leaf_bones=False,
)
bpy.ops.wm.obj_export(
    filepath=str(root / "synthetic.obj"),
    export_selected_objects=True,
)

modifier = obj.modifiers.new("Subdivision", "SUBSURF")
modifier.levels = 1
modifier.render_levels = 1
bpy.ops.wm.save_as_mainfile(filepath=str(root / "synthetic.blend"))

(root / "assets.json").write_text(json.dumps({
    "blend": str(root / "synthetic.blend"),
    "fbx": str(root / "synthetic.fbx"),
    "obj": str(root / "synthetic.obj"),
    "mesh_object": "SyntheticMeshObject",
    "armature_object": "SyntheticRig",
    "uv_layers": ["UVMap", "LightMap"],
    "bone": "Root",
    "bone_roll": 0.75,
    "base_triangle_count": 12,
    "subsurf_triangle_count": 48,
}), encoding="utf-8")
'''


@pytest.fixture(scope="session")
def synthetic_assets(tmp_path_factory: pytest.TempPathFactory, blender_bin: str):
    root = tmp_path_factory.mktemp("blender_basic_assets")
    build_script = root / "build_assets.py"
    build_script.write_text(_ASSET_BUILD_SCRIPT, encoding="utf-8")
    env = dict(os.environ, BLENDER_BASIC_ASSET_ROOT=str(root))
    proc = subprocess.run(
        [
            blender_bin,
            "-b",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(build_script),
        ],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    assets = json.loads((root / "assets.json").read_text(encoding="utf-8"))
    return root, assets


# ---------------------------------------------------------------------------
# Headless Blender integration tests
# ---------------------------------------------------------------------------


def test_inspect_blend_contract_reports_json_safe_properties(
    blender_bin: str,
    synthetic_assets,
) -> None:
    root, assets = synthetic_assets
    output = root / "contract.json"
    proc = _run_blender(
        blender_bin,
        TOOLS / "inspect_blend_contract.py",
        ("--input", assets["blend"], "--output", output),
    )

    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["object_count"] == 2
    mesh_object = next(
        item for item in report["objects"] if item["name"] == assets["mesh_object"]
    )
    mesh = mesh_object["mesh"]
    assert mesh["triangle_count_base"] == assets["base_triangle_count"]
    assert mesh["triangle_count_evaluated"] == assets["subsurf_triangle_count"]

    material = next(
        item for item in report["materials"] if item["name"] == "SyntheticMaterial"
    )
    assert material["custom_properties"] == {
        "id_array": [1, 2, 3],
        "id_group": {"label": "probe", "weights": [0.25, 0.5], "enabled": True},
        "scalar": 2.5,
    }

    rig = next(
        item for item in report["objects"] if item["name"] == assets["armature_object"]
    )
    bone = rig["armature"]["bones"][0]
    assert bone["roll"] == pytest.approx(assets["bone_roll"], abs=1e-6)
    assert bone["matrix_local_euler_z"] == pytest.approx(0.0, abs=1e-6)

    status = [item for item in _json_objects(proc.stdout) if item.get("status") == "ok"]
    assert status and status[-1]["object_count"] == 2


def test_inspect_fbx_uv_layers_reports_all_layers(
    blender_bin: str,
    synthetic_assets,
) -> None:
    root, assets = synthetic_assets
    output = root / "uv_layers.json"
    proc = _run_blender(
        blender_bin,
        TOOLS / "inspect_fbx_uv_layers.py",
        ("--input", assets["fbx"], "--output", output),
    )

    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    report = json.loads(output.read_text(encoding="utf-8"))
    assert len(report["meshes"]) == 1
    mesh = report["meshes"][0]
    assert [layer["name"] for layer in mesh["uv_layers"]] == assets["uv_layers"]
    assert all(layer["loop_count"] == mesh["loops"] for layer in mesh["uv_layers"])


def test_normalize_transform_cli_lifts_and_clears_transform(
    blender_bin: str,
    synthetic_assets,
) -> None:
    root, assets = synthetic_assets
    output = root / "normalize.json"
    proc = _run_blender(
        blender_bin,
        TOOLS / "normalize_transform.py",
        (
            "--input",
            assets["blend"],
            "--object",
            assets["mesh_object"],
            "--output",
            output,
            "--verbose",
        ),
    )

    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    payload = json.loads(output.read_text(encoding="utf-8"))
    entry = payload["objects"][0]
    assert entry["before"]["scale"] == pytest.approx((1.5, 1.5, 1.5))
    assert entry["after"]["scale"] == pytest.approx((1.0, 1.0, 1.0))
    assert entry["after"]["rotation_euler"] == pytest.approx((0.0, 0.0, 0.0), abs=1e-6)
    assert entry["before"]["location"] == entry["after"]["location"]
    assert entry["z_offset"] > 0.1
    assert entry["min_z_final"] == pytest.approx(0.0, abs=1e-6)
    assert "[normalize_transform]" in proc.stderr
    assert len([line for line in proc.stdout.splitlines() if line.strip().startswith("{")]) == 1


def test_bake_uv_ao_writes_low_resolution_png(
    blender_bin: str,
    synthetic_assets,
) -> None:
    root, assets = synthetic_assets
    output = root / "ao.png"
    proc = _run_blender(
        blender_bin,
        TOOLS / "bake_uv_ao.py",
        (
            "--blend",
            assets["blend"],
            "--object-name",
            assets["mesh_object"],
            "--output",
            output,
            "--size",
            "32",
            "--samples",
            "2",
            "--margin",
            "2",
        ),
    )

    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    assert output.is_file()
    assert output.stat().st_size > 100
    assert _png_dimensions(output) == (32, 32)


def test_quick_obj_preview_writes_one_png_per_view(
    blender_bin: str,
    synthetic_assets,
) -> None:
    root, assets = synthetic_assets
    out = root / "preview"
    proc = _run_blender(
        blender_bin,
        TOOLS / "quick_obj_preview.py",
        ("--obj", assets["obj"], "--out", out, "--views", "x+,y-", "--res", "64"),
    )

    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    paths = [Path(f"{out}_x+.png"), Path(f"{out}_y-.png")]
    for path in paths:
        assert path.is_file()
        assert _png_dimensions(path) == (64, 64)
    assert not Path(f"{out}.png").exists()


def test_quick_obj_preview_rejects_empty_obj(
    blender_bin: str,
    tmp_path: Path,
) -> None:
    empty_obj = tmp_path / "empty.obj"
    empty_obj.write_text("# no geometry\n", encoding="utf-8")
    proc = _run_blender(
        blender_bin,
        TOOLS / "quick_obj_preview.py",
        ("--obj", empty_obj, "--out", tmp_path / "empty.png", "--views", "x+"),
    )

    assert proc.returncode != 0
    error = _error_object(proc)
    assert error["tool"] == "quick_obj_preview"
    lowered = error["error"].lower()
    assert "no mesh" in lowered or "no vertices" in lowered


def test_count_blend_polys_text_and_json_modes(
    blender_bin: str,
    synthetic_assets,
) -> None:
    _, assets = synthetic_assets
    script = TOOLS / "count_blend_polys.py"

    text_proc = _run_blender(blender_bin, script, blend=Path(assets["blend"]), dashdash=False)
    assert text_proc.returncode == 0, text_proc.stdout + "\n" + text_proc.stderr
    assert "mesh_object_count=1" in text_proc.stdout
    assert "vertex_count=8" in text_proc.stdout
    assert "polygon_count=6" in text_proc.stdout
    assert "triangle_count_estimate=12" in text_proc.stdout
    assert assets["mesh_object"] in text_proc.stdout

    json_proc = _run_blender(
        blender_bin,
        script,
        ("--json",),
        blend=Path(assets["blend"]),
    )
    assert json_proc.returncode == 0, json_proc.stdout + "\n" + json_proc.stderr
    report = [
        item for item in _json_objects(json_proc.stdout) if item.get("status") == "ok"
    ][-1]
    assert report["mesh_object_count"] == 1
    assert report["vertex_count"] == 8
    assert report["polygon_count"] == 6
    assert report["triangle_count_estimate"] == 12
    assert report["top_meshes_by_polygons"][0]["name"] == assets["mesh_object"]


@pytest.mark.parametrize(
    ("script_name", "tool_name", "arguments"),
    [
        (
            "inspect_blend_contract.py",
            "inspect_blend_contract",
            ("--input", "{missing}", "--output", "{output}"),
        ),
        (
            "inspect_fbx_uv_layers.py",
            "inspect_fbx_uv_layers",
            ("--input", "{missing}", "--output", "{output}"),
        ),
        (
            "normalize_transform.py",
            "normalize_transform",
            ("--input", "{missing}", "--object", "Missing", "--output", "{output}"),
        ),
        (
            "bake_uv_ao.py",
            "bake_uv_ao",
            (
                "--blend",
                "{missing}",
                "--object-name",
                "Missing",
                "--output",
                "{output}",
            ),
        ),
        (
            "quick_obj_preview.py",
            "quick_obj_preview",
            ("--obj", "{missing}", "--out", "{output}", "--views", "x+"),
        ),
        ("count_blend_polys.py", "count_blend_polys", ("--bogus",)),
    ],
)
def test_entrypoints_emit_single_line_json_errors(
    blender_bin: str,
    tmp_path: Path,
    script_name: str,
    tool_name: str,
    arguments: tuple[str, ...],
) -> None:
    missing = tmp_path / "missing.blend"
    output = tmp_path / "output.json"
    formatted = tuple(
        argument.format(missing=missing, output=output) for argument in arguments
    )
    proc = _run_blender(blender_bin, TOOLS / script_name, formatted)

    assert proc.returncode != 0
    error = _error_object(proc)
    assert error["tool"] == tool_name
    assert isinstance(error["error"], str) and error["error"]
