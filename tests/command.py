"""Runs the pcb-docs command on copies of the example and test projects."""

import os
import shutil
import subprocess
from pathlib import Path

import pdfplumber
import pytest

REPO = Path(__file__).parent.parent
EXAMPLES = REPO / "examples"
PROJECTS = REPO / "tests" / "projects"


def kicad_is_installed() -> bool:
    """Looks without pcb-docs' own search, so that a fault in that search fails tests, not skips them."""
    folders = (Path(os.environ.get("LOCALAPPDATA", "."), "Programs"), Path(os.environ.get("PROGRAMFILES", ".")))
    installed = any((folder / "KiCad/10.0/bin/kicad-cli.exe").is_file() for folder in folders)
    return installed or shutil.which("kicad-cli") is not None


needs_kicad = pytest.mark.skipif(not kicad_is_installed(), reason="KiCad 10 isn't installed")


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


def edit_overview(project: Path, old: str, new: str) -> None:
    """Changes one place in the project's description file."""
    replace_once(project / "hardware" / "overview.toml", old, new)


def edit_sheet(project: Path, sheet: str, old: str, new: str, board: str = "cupboard-light") -> None:
    """Changes one place in one of a board's schematic files."""
    replace_once(project / "hardware" / board / f"{sheet}.kicad_sch", old, new)


class PdfPages:
    """What a reader sees in a PDF."""

    def __init__(self, path: Path) -> None:
        with pdfplumber.open(path) as pdf:
            self.page_sizes = [(page.width, page.height) for page in pdf.pages]
            # In drawing order, so that a wrapped label stays together whatever is printed beside it.
            self.pages = [squash("".join(char["text"] for char in page.chars)) for page in pdf.pages]
            self.fonts = {
                (char["fontname"].split("+")[-1], char["size"]) for page in pdf.pages for char in page.chars
            }


def squash(text: str) -> str:
    """Drops white space, because where text wraps isn't part of what a test checks."""
    return "".join(text.split())
