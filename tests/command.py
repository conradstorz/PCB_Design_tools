"""Runs the pcb-docs command on copies of the example and test projects."""

import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).parent.parent
EXAMPLES = REPO / "examples"
PROJECTS = REPO / "tests" / "projects"


def copy_project(source: Path, tmp_path: Path) -> Path:
    project = tmp_path / source.name
    shutil.copytree(source, project)
    return project


def pcb_docs(*arguments: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    command = shutil.which("pcb-docs")
    assert command, "pcb-docs isn't installed; run the tests with: uv run pytest"
    return subprocess.run([command, *map(str, arguments)], capture_output=True, encoding="utf-8", env=env)


def rejected(project: Path, env: dict[str, str] | None = None) -> str:
    """Runs a build that must fail, and returns its messages."""
    before = snapshot(project)
    result = pcb_docs(project, env=env)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Traceback" not in result.stderr
    assert snapshot(project) == before, "a failed build changed the project's files"
    return result.stderr


def snapshot(project: Path) -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in project.rglob("*") if path.is_file()}


def replace_once(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, f"{old!r} must appear exactly once in {path.name}"
    path.write_text(text.replace(old, new), encoding="utf-8")
