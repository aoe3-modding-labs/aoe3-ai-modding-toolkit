from __future__ import annotations

import os
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _candidates(subdir: str, exe_name: str) -> tuple[Path, ...]:
    tool_root = REPO_ROOT / "scripts/tools" / subdir
    return (
        tool_root / "bin/Release/net8.0/win-x86/publish" / exe_name,
        tool_root / "publish" / exe_name,
    )


def ensure_dotnet_tool(subdir: str, exe_name: str) -> Path:
    candidates = _candidates(subdir, exe_name)
    for candidate in candidates:
        if candidate.is_file():
            return candidate

    tool_root = REPO_ROOT / "scripts/tools" / subdir
    project = tool_root / f"{subdir}.csproj"
    if not project.is_file():
        raise FileNotFoundError(project)
    command = [
        "dotnet", "publish", str(project),
        "--configuration", "Release", "--runtime", "win-x86",
        "--self-contained", "true", "--nologo", "--verbosity", "quiet",
    ]
    granny2_dll = os.environ.get("AOE3_GRANNY2_DLL")
    if granny2_dll:
        runtime = Path(granny2_dll).expanduser().resolve()
        command.append(f"--property:GrannyDllPath={runtime}")
    subprocess.run(command, check=True)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"{exe_name} was not produced by {project}")
