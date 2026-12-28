"""Projects that several test files use."""

from pathlib import Path

import pytest
from command import EXAMPLES, copy_project


@pytest.fixture
def light(tmp_path: Path) -> Path:
    """The correct project with one drawn board."""
    return copy_project(EXAMPLES / "cupboard-light", tmp_path)
