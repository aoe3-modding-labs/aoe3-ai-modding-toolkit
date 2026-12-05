from __future__ import annotations

import ast
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TOOLS_DIR = ROOT / "scripts" / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import gr2_obj_io  # noqa: E402

IMPORTER_DIR = TOOLS_DIR / "blender_gr2_importer"
IMPORTER_FILES = (
    "__init__.py",
    "import_gr2_for_blender5.py",
    "README.md",
    "CHANGES.md",
    "UPSTREAM_README.md",
)
IMPORTER_PRESENT = IMPORTER_DIR.is_dir()
IMPORTER_SOURCES = tuple(
    Path("scripts/tools/blender_gr2_importer") / name for name in IMPORTER_FILES
)
PUBLIC_SOURCES = (
    Path("scripts/tools/gr2_obj_io.py"),
    Path("scripts/tools/gr2_island_atlas.py"),
    Path("scripts/tools/tests/test_blender_gr2_public.py"),
)
requires_importer = pytest.mark.skipif(
    not IMPORTER_PRESENT,
    reason="blender_gr2_importer is private-only (upstream license undeclared)",
)
TEXT_SUFFIXES = {".py", ".md"}
FORBIDDEN_SUFFIXES = {
    ".bin", ".obj", ".dll", ".exe", ".pdb", ".gr2", ".ddt", ".fbx", ".glb",
    ".gltf", ".blend", ".blend1", ".hkt", ".bar", ".png", ".jpg", ".tga",
}
PRIVATE_PATTERNS = (
    re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+[^\s`\"'<>|\\/]+", re.IGNORECASE),
    re.compile(r"\b7656119\d{10}\b"),
    re.compile(
        r"(?:agent[-_]hub|mods[\\/]+local[\\/]|artifacts[\\/]+releases[\\/]|"
        r"docs[\\/]+pipeline[\\/]|user_paths\.json|asset_registry\.json)",
        re.IGNORECASE,
    ),
    re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE),
)
SPECIFIC_ASSET_PATTERNS = (
    re.compile(r"BG3 Extract", re.IGNORECASE),
    re.compile(r"Intellect_Devourer", re.IGNORECASE),
    re.compile(r"INTDEV_", re.IGNORECASE),
    re.compile(r"gltf_tests", re.IGNORECASE),
    re.compile(r"raw_intdev", re.IGNORECASE),
)

SYNTHETIC_OBJ = """\
# synthetic dump: o/g pairing, v/vn/vt, and mixed face forms
o alpha
g alpha
v 0 0 0
v 1 0 0
v 0 1 0
vt 0 0
vt 1 0
vt 0 1
vn 0 0 1
vn 0 0 1
vn 0 0 1
f 1/1/1 2/2/2 3/3/3

o beta
v 5 0 0
v 6 0 0
v 5 1 0
vn 0 1 0
vn 0 1 0
vn 0 1 0
f 4//4 5//5 6//6

o gamma
v -1 -1 0
v -2 -1 0
v -1 -2 0
f 7 8 9
"""


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def _load_import_module(monkeypatch: pytest.MonkeyPatch):
    bpy = types.ModuleType("bpy")
    bpy.ops = types.SimpleNamespace(wm=types.SimpleNamespace(console_toggle=lambda: None))
    addon_utils = types.ModuleType("addon_utils")
    addon_utils.check = lambda *_args, **_kwargs: (True, True)
    addon_utils.enable = lambda *_args, **_kwargs: None
    monkeypatch.setitem(sys.modules, "bpy", bpy)
    monkeypatch.setitem(sys.modules, "addon_utils", addon_utils)
    monkeypatch.setattr(sys, "dont_write_bytecode", True)

    spec = importlib.util.spec_from_file_location(
        "blender_gr2_importer_public_test", IMPORTER_DIR / "import_gr2_for_blender5.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_public_export_closure_is_text_only() -> None:
    assert len(PUBLIC_SOURCES) == 3
    assert len(set(PUBLIC_SOURCES)) == len(PUBLIC_SOURCES)
    checked = list(PUBLIC_SOURCES)
    if IMPORTER_PRESENT:
        checked.extend(IMPORTER_SOURCES)
    for relative_path in checked:
        assert relative_path.suffix.lower() in TEXT_SUFFIXES, relative_path
        assert relative_path.suffix.lower() not in FORBIDDEN_SUFFIXES
        source = ROOT / relative_path
        assert source.is_file(), relative_path
        assert source.stat().st_size < 512 * 1024, relative_path
        raw = source.read_bytes()
        assert b"\x00" not in raw, relative_path
        raw.decode("utf-8")

    if not IMPORTER_PRESENT:
        return
    actual_importer_files = {
        path.name
        for path in IMPORTER_DIR.iterdir()
        if path.is_file() and not path.name.startswith(".")
    }
    assert actual_importer_files == set(IMPORTER_FILES)
    for path in IMPORTER_DIR.rglob("*"):
        if path.is_file():
            assert path.suffix.lower() not in FORBIDDEN_SUFFIXES, path


def test_public_sources_do_not_contain_private_markers() -> None:
    for relative_path in PUBLIC_SOURCES:
        text = (ROOT / relative_path).read_text(encoding="utf-8")
        for pattern in PRIVATE_PATTERNS:
            assert pattern.search(text) is None, f"{relative_path}: {pattern.pattern}"

    if not IMPORTER_PRESENT:
        return
    for name in IMPORTER_FILES:
        text = (IMPORTER_DIR / name).read_text(encoding="utf-8")
        assert "GB3" not in text, name
        assert "BG3 Extract" not in text, name

    for name in ("__init__.py", "import_gr2_for_blender5.py"):
        text = (IMPORTER_DIR / name).read_text(encoding="utf-8")
        for pattern in SPECIFIC_ASSET_PATTERNS:
            assert pattern.search(text) is None, f"{name}: {pattern.pattern}"


@requires_importer
def test_importer_readme_documents_external_dependencies_and_license() -> None:
    text = (IMPORTER_DIR / "README.md").read_text(encoding="utf-8")
    for token in ("divine.exe", "rootreader.exe", "granny2.dll"):
        assert token in text
    assert "不是零依赖" in text
    assert "不随本目录分发" in text
    assert "自行合法取得" in text
    assert "未声明 LICENSE" in text
    assert "GB3" not in text
    assert "zero-dependency" not in text.lower()
    assert "included with this addon" not in text


@requires_importer
def test_importer_runtime_paths_are_not_hardcoded() -> None:
    init_text = (IMPORTER_DIR / "__init__.py").read_text(encoding="utf-8")
    logic_text = (IMPORTER_DIR / "import_gr2_for_blender5.py").read_text(encoding="utf-8")
    assert "F:\\" not in init_text
    assert "BG3" not in init_text
    assert "excess_icospheres.add" not in logic_text
    assert 'bpy.data.collections["glTF_not_exported"]' not in logic_text
    assert "temppath = None" in logic_text


@requires_importer
def test_importer_helpers_accept_posix_paths_and_missing_armature(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load_import_module(monkeypatch)
    assert module.get_filename_ext(None) == (None, None, None)
    assert module.get_filename_ext("") == (None, None, None)
    assert module.get_filename_ext("assets/model.GR2") == ("assets", "model.GR2", "gr2")
    assert module.get_filename_ext("model.GR2") == ("", "model.GR2", "gr2")
    assert module.get_filename_ext("archive.tar.GR2") == ("", "archive.tar.GR2", "gr2")

    if os.name == "nt":
        assert module.get_filename_ext(r"C:\art\model.GR2") == (r"C:\art", "model.GR2", "gr2")

    assert module.conform_to_armature("missing.gr2", None) is None
    assert module._divine_game() == "bg3"
    module.settings = {"divine_game": "aoe3"}
    assert module._divine_game() == "aoe3"
    module.settings = {"divine_game": "   "}
    assert module._divine_game() == "bg3"


def test_island_atlas_source_closure_and_entrypoint() -> None:
    path = TOOLS_DIR / "gr2_island_atlas.py"
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported <= {"__future__", "argparse", "math", "sys", "pathlib", "bpy", "mathutils"}
    assert 'if __name__ == "__main__":' in source
    assert "def main()" in source
    assert "whole gun" not in source
    assert "Blender Foundation" not in source
    assert ("scripts/" + "guobenpao") not in source


def test_read_groups_parses_v_vn_vt_and_g_o(tmp_path: Path) -> None:
    path = _write(tmp_path / "dump.obj", SYNTHETIC_OBJ)
    groups = gr2_obj_io.read_groups(path)

    assert list(groups) == ["alpha", "beta", "gamma"]
    alpha = groups["alpha"]
    assert alpha.global_first == 1
    assert alpha.count == 3
    assert alpha.verts.tolist() == [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
    assert alpha.faces == [(0, 1, 2)]
    assert (len(alpha.raw_v), len(alpha.raw_vt), len(alpha.raw_vn), len(alpha.raw_f)) == (3, 3, 3, 1)

    beta = groups["beta"]
    assert beta.global_first == 4
    assert beta.count == 3
    assert beta.faces == [(0, 1, 2)]
    assert len(beta.raw_vn) == 3
    assert beta.raw_vt == []

    gamma = groups["gamma"]
    assert gamma.global_first == 7
    assert gamma.verts.tolist() == [[-1.0, -1.0, 0.0], [-2.0, -1.0, 0.0], [-1.0, -2.0, 0.0]]
    assert gamma.faces == [(0, 1, 2)]


def test_empty_o_then_g_declaration_merges_without_duplicate(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "merged.obj",
        "o alpha\ng alpha\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n",
    )
    groups = gr2_obj_io.read_groups(path)
    assert list(groups) == ["alpha"]
    assert groups["alpha"].count == 3

    different_name = _write(
        tmp_path / "different_name.obj",
        "o object_name\ng group_name\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n",
    )
    assert list(gr2_obj_io.read_groups(different_name)) == ["object_name"]


def test_split_writes_standalone_local_index_objs(tmp_path: Path) -> None:
    path = _write(tmp_path / "dump.obj", SYNTHETIC_OBJ)
    written = gr2_obj_io.split_obj(path, tmp_path / "part")

    assert [item.name for item in written] == [
        "part__alpha.obj", "part__beta.obj", "part__gamma.obj"
    ]
    beta_text = written[1].read_text(encoding="utf-8")
    assert "f 1//1 2//2 3//3" in beta_text

    for output in written:
        parsed = gr2_obj_io.read_groups(output)
        assert len(parsed) == 1
        group = next(iter(parsed.values()))
        assert group.global_first == 1
        assert group.count == 3
        assert group.faces == [(0, 1, 2)]


def test_verts_bin_writes_little_endian_float32_xyz(tmp_path: Path) -> None:
    path = _write(tmp_path / "dump.obj", SYNTHETIC_OBJ)
    destination = tmp_path / "verts.bin"
    gr2_obj_io.verts_bin(path, "gamma", destination)

    import numpy as np

    expected = np.asarray(
        [[-1.0, -1.0, 0.0], [-2.0, -1.0, 0.0], [-1.0, -2.0, 0.0]], dtype="<f4"
    ).tobytes()
    assert destination.read_bytes() == expected
    assert destination.stat().st_size == 36

    with pytest.raises(SystemExit, match="no group"):
        gr2_obj_io.verts_bin(path, "missing", tmp_path / "missing.bin")


def test_cli_split_and_verts_bin(tmp_path: Path) -> None:
    path = _write(tmp_path / "dump.obj", SYNTHETIC_OBJ)
    prefix = tmp_path / "cli_part"
    split = subprocess.run(
        [sys.executable, str(TOOLS_DIR / "gr2_obj_io.py"), "--split", str(path), "--out-prefix", str(prefix)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    assert split.returncode == 0, split.stderr
    assert sorted(item.name for item in tmp_path.glob("cli_part__*.obj")) == [
        "cli_part__alpha.obj", "cli_part__beta.obj", "cli_part__gamma.obj"
    ]

    binary = tmp_path / "cli.bin"
    verts = subprocess.run(
        [
            sys.executable, str(TOOLS_DIR / "gr2_obj_io.py"),
            "--verts-bin", str(path), "--group", "gamma", "--out", str(binary),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    assert verts.returncode == 0, verts.stderr
    assert binary.stat().st_size == 36


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("g g\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf -1 -2 -3\n", "negative face index"),
        ("g g\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 0 1 2\n", "1-based"),
        ("g g\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 4\n", "outside this group's block"),
        ("g g\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3 4\n", "non-triangle"),
        ("g g\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1/1 2/2 3/3\n", "no vt lines"),
        ("g g\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1//1 2//1 3//1\n", "no vn lines"),
        (
            "g g\nv 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nvt 1 0\nf 1/1 2/2 3/3\n",
            "face component 1",
        ),
        (
            "g g\nv 0 0 0\nv 1 0 0\nv 0 1 0\nvn 0 0 1\nvn 0 0 1\nf 1//1 2//2 3//3\n",
            "face component 2",
        ),
        ("v 0 0 0\nf 1 1 1\n", "before any group declaration"),
        ("g a\nv 0 0 0\nf 1 1 1\ng a\nv 1 0 0\n", "duplicate group name"),
        ("g empty\nf 1 2 3\n", "no vertex lines"),
        ("", "no mesh groups found"),
        ("g g\nv 0 0\n", "at least x y z"),
        ("g g\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf x 2 3\n", "non-integer"),
        ("g g\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1/1/1/1 2 3\n", "invalid face vertex"),
    ],
)
def test_read_groups_rejects_invalid_input(tmp_path: Path, body: str, message: str) -> None:
    path = _write(tmp_path / "bad.obj", body)
    with pytest.raises(ValueError, match=re.escape(message)):
        gr2_obj_io.read_groups(path)


def test_write_group_obj_rejects_negative_reindex_before_writing(tmp_path: Path) -> None:
    group = gr2_obj_io.MeshGroup(
        name="shifted",
        verts=gr2_obj_io.np.asarray([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]),
        faces=[],
        global_first=4,
        raw_v=["v 0 0 0", "v 1 0 0", "v 0 1 0"],
        raw_f=["f 1 2 3"],
    )
    destination = tmp_path / "should_not_exist.obj"
    with pytest.raises(ValueError, match="re-indexed face components"):
        gr2_obj_io.write_group_obj(group, destination)
    assert not destination.exists()


def _find_blender() -> Path | None:
    configured = os.environ.get("BLENDER_EXE")
    if configured:
        candidate = Path(configured)
        return candidate if candidate.is_file() else None
    found = shutil.which("blender")
    return Path(found) if found else None


BLENDER = _find_blender()


def _blender_environment(tmp_path: Path) -> dict[str, str]:
    environment = dict(os.environ)
    environment.update(
        {
            "PYTHONDONTWRITEBYTECODE": "1",
            "BLENDER_USER_CONFIG": str(tmp_path / "blender_config"),
            "BLENDER_USER_SCRIPTS": str(tmp_path / "blender_scripts"),
            "BLENDER_USER_DATAFILES": str(tmp_path / "blender_datafiles"),
        }
    )
    return environment


def _blender_major_version() -> int | None:
    if BLENDER is None:
        return None
    result = subprocess.run(
        [str(BLENDER), "--version"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False, timeout=60,
    )
    match = re.search(r"Blender\s+(\d+)\.", result.stdout)
    return int(match.group(1)) if result.returncode == 0 and match else None


@requires_importer
@pytest.mark.skipif(
    BLENDER is None,
    reason="Blender executable is not available; set BLENDER_EXE to run the add-on registration smoke",
)
def test_importer_registers_in_headless_blender(tmp_path: Path) -> None:
    major = _blender_major_version()
    if major != 5:
        pytest.skip(f"Blender 5 is required for the add-on registration smoke (found {major})")

    script = tmp_path / "register_importer.py"
    script.write_text(
        "import sys\n"
        "sys.dont_write_bytecode = True\n"
        f"sys.path.insert(0, {str(TOOLS_DIR)!r})\n"
        "import blender_gr2_importer as addon\n"
        "addon.register()\n"
        "addon.unregister()\n"
        "print('REGISTER_SMOKE_OK')\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [str(BLENDER), "--background", "--factory-startup", "--python", str(script)],
        cwd=tmp_path,
        env=_blender_environment(tmp_path),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=120,
    )
    combined = result.stdout + "\n" + result.stderr
    assert result.returncode == 0, combined[-2000:]
    assert "REGISTER_SMOKE_OK" in combined, combined[-2000:]


def _cube_obj(name: str, origin: tuple[float, float, float]) -> str:
    ox, oy, oz = origin
    vertices = [
        (0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
        (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1),
    ]
    triangles = [
        (0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
        (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
        (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7),
    ]
    lines = [f"o {name}"]
    lines.extend(f"v {x + ox:.6f} {y + oy:.6f} {z + oz:.6f}" for x, y, z in vertices)
    lines.extend(f"f {a + 1} {b + 1} {c + 1}" for a, b, c in triangles)
    return "\n".join(lines) + "\n"


@pytest.mark.skipif(
    BLENDER is None,
    reason="Blender 5 executable is not available; set BLENDER_EXE to run the headless smoke",
)
def test_island_atlas_headless_smoke_on_synthetic_meshes(tmp_path: Path) -> None:
    assert BLENDER is not None
    version = subprocess.run(
        [str(BLENDER), "--version"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False, timeout=60,
    )
    if version.returncode != 0 or not re.search(r"Blender 5\.", version.stdout):
        pytest.skip(f"Blender 5 is required for this smoke: {version.stdout.strip() or version.stderr.strip()}")

    islands = _write(
        tmp_path / "islands.obj",
        _cube_obj("isl00", (0.0, 0.0, 0.0)) + _cube_obj("isl01", (3.0, 0.0, 0.0)),
    )
    context = _write(tmp_path / "context.obj", _cube_obj("whole", (-1.0, -1.0, 0.0)))
    out_dir = tmp_path / "atlas"
    result = subprocess.run(
        [
            str(BLENDER), "--background", "--factory-startup",
            "--python", str(TOOLS_DIR / "gr2_island_atlas.py"), "--",
            "--island-obj", str(islands),
            "--context-obj", str(context),
            "--out-dir", str(out_dir),
            "--min-faces", "1",
            "--views", "1",
        ],
        cwd=tmp_path,
        env=_blender_environment(tmp_path),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=240,
    )
    combined = result.stdout + "\n" + result.stderr
    if result.returncode != 0:
        backend_markers = (
            "Unable to open a display", "EGL", "OpenGL", "GPU", "Workbench",
            "Cannot initialize", "failed to create", "No available video device",
        )
        if any(marker.lower() in combined.lower() for marker in backend_markers):
            pytest.skip(f"Blender has no usable headless graphics backend here: {combined[-800:]}")
        pytest.fail(f"Blender island-atlas smoke failed ({result.returncode}):\n{combined[-2000:]}")

    table = (out_dir / "_table.txt").read_text(encoding="utf-8")
    assert "islands total=2" in table, table
    assert "picked(faces>=1)=2" in table, table
    images = sorted(out_dir.glob("*_v0.png"))
    assert [image.name for image in images] == ["isl00_v0.png", "isl01_v0.png"]
    for image in images:
        assert image.stat().st_size > 100, image
