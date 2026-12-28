"""Runs pcb-docs the way another project does: packaged, through uvx, from that project's own folder."""

import subprocess
from pathlib import Path

import pytest
from command import EXAMPLES, REPO, copy_project, needs_kicad


@pytest.fixture(scope="module")
def wheel(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The packaged tool. A fresh one, because uv may reuse an old build of a source folder."""
    folder = tmp_path_factory.mktemp("wheel")
    subprocess.run(["uv", "build", "--wheel", "--out-dir", folder, REPO], check=True, capture_output=True)
    (path,) = folder.glob("*.whl")
    return path


@pytest.mark.parametrize(
    ("example", "outputs"),
    [
        ("workshop-fan", {"workshop-fan-overview.pdf"}),
        pytest.param(
            "cupboard-light",
            {"cupboard-light-overview.pdf", "cupboard-light-wiring.md", "cupboard-light/cupboard-light-schematic.pdf"},
            marks=needs_kicad,
        ),
        pytest.param(
            "desk-bell",
            {
                "desk-bell-overview.pdf",
                "desk-bell-wiring.md",
                "desk/desk-schematic.pdf",
                "buzzer/buzzer-schematic.pdf",
            },
            marks=needs_kicad,
        ),
    ],
)
def test_every_example_builds_from_its_own_folder_outside_this_repo(
    wheel: Path, tmp_path: Path, example: str, outputs: set[str]
) -> None:
    project = copy_project(EXAMPLES / example, tmp_path)

    result = subprocess.run(
        ["uvx", "--from", str(wheel), "pcb-docs", "."], cwd=project, capture_output=True, encoding="utf-8"
    )

    assert result.returncode == 0, result.stderr
    hardware = project / "hardware"
    made = {path.relative_to(hardware).as_posix() for pattern in ("*.pdf", "*.md") for path in hardware.rglob(pattern)}
    assert made == outputs
