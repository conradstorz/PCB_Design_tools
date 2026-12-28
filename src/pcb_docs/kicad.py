"""Finds KiCad and reads schematics through its netlist export."""

import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from pcb_docs.model import Problem

SUPPORTED = "10"


class KicadNotFound(Exception):
    """No supported KiCad is installed where this tool looks."""


@dataclass(frozen=True)
class Part:
    ref: str
    library: str
    symbol: str
    section: str  # Empty for a part on the top sheet.
    fields: dict[str, str]
    nets: dict[str, str]  # The net of each pin, by pin number. A pin that connects to nothing has an empty one.


def find_kicad() -> Path:
    """Finds KiCad's command line program on the path, then in the usual per-user and system folders."""
    others = []
    for program in _candidates():
        try:
            version = _run(program, "version").stdout.strip()
        except OSError:
            continue
        if version.split(".")[0] == SUPPORTED:
            return program
        others.append(f"{version} at {program}")
    found = f" Found only version {', '.join(others)}." if others else ""
    raise KicadNotFound(
        f"KiCad {SUPPORTED} wasn't found on the path or in its usual folders, and it is needed to read "
        f"schematics.{found} Install it from https://www.kicad.org/download/"
    )


def _candidates() -> Iterator[Path]:
    if on_path := shutil.which("kicad-cli"):
        yield Path(on_path)
    for variable, below in (("LOCALAPPDATA", "Programs/KiCad"), ("PROGRAMFILES", "KiCad")):
        if folder := os.environ.get(variable):
            yield from sorted(Path(folder, below).glob("*/bin/kicad-cli.exe"))
    for applications in (Path.home() / "Applications", Path("/Applications")):
        program = applications / "KiCad/KiCad.app/Contents/MacOS/kicad-cli"
        if program.is_file():
            yield program


def _run(program: Path, *arguments: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([program, *arguments], capture_output=True, encoding="utf-8", errors="replace")


def read_schematic(kicad: Path, schematic: Path) -> tuple[list[Part], list[Problem]]:
    """Reads a board's parts, and lists anything that keeps KiCad from exporting all of them correctly."""
    settings = schematic.with_suffix(".kicad_prl")
    had_settings = settings.exists()
    with tempfile.TemporaryDirectory() as folder:
        netlist = Path(folder, "netlist.xml")
        result = _run(kicad, "sch", "export", "netlist", "--format", "kicadxml", "--output", netlist, schematic)
        if not had_settings:
            settings.unlink(missing_ok=True)  # KiCad adds this file, but a build changes only its own outputs.
        if result.returncode != 0 or not netlist.is_file():
            said = " ".join((result.stderr + " " + result.stdout).split())
            return [], [Problem(f"KiCad can't read {schematic}: {said}")]
        root = ET.parse(netlist).getroot()

    nets = {
        (node.get("ref", ""), node.get("pin", "")): net.get("name", "")
        for net in root.iterfind("nets/net")
        for node in net.iterfind("node")
        if not net.get("name", "").startswith("unconnected-(")
    }
    parts = [_part(component, nets) for component in root.iterfind("components/comp")]
    problems = _missing_sheets(root, schematic.parent, {part.section for part in parts})
    unnumbered = [part for part in parts if "?" in part.ref]
    problems += [
        Problem(f"part {part.ref} has no number yet; annotate the schematic", part.section) for part in unnumbered
    ]
    if "annotation errors" in result.stdout and not unnumbered:
        problems.append(Problem("two or more parts have the same reference; annotate the schematic"))
    return parts, problems


def _missing_sheets(root: ET.Element, folder: Path, sections_with_parts: set[str]) -> list[Problem]:
    """Finds sheets whose file is missing. KiCad exports those as empty sheets, without an error.

    The export has only the name of a sheet's file, not its folder, so this looks in every folder of the board.
    """
    present = {path.name for path in folder.rglob("*.kicad_sch")}
    problems = []
    for sheet in root.iterfind("design/sheet"):
        section, file = _section(sheet.get("name", "")), sheet.findtext("title_block/source", "")
        if file not in present and section not in sections_with_parts:
            problems.append(Problem(f"its sheet's file, {file}, wasn't found", section))
    return problems


def _section(sheet_path: str) -> str:
    return _unescape(sheet_path.strip("/").split("/")[0])


def _part(component: ET.Element, nets: dict[tuple[str, str], str]) -> Part:
    ref = component.get("ref", "")
    source = component.find("libsource")
    sheet = component.find("sheetpath")
    sheet_names = sheet.get("names", "") if sheet is not None else ""
    return Part(
        ref=ref,
        library=source.get("lib", "") if source is not None else "",
        symbol=source.get("part", "") if source is not None else "",
        section=_section(sheet_names),
        fields={field.get("name", ""): field.text or "" for field in component.iterfind("fields/field")},
        nets={
            number: _unescape(nets.get((ref, number), "").split("/")[-1])
            for pin in component.iterfind("units/unit/pins/pin")
            if (number := pin.get("num", ""))
        },
    )


def _unescape(name: str) -> str:
    """Turns KiCad's codes for special characters, such as {slash}, back into the characters."""
    codes = {"slash": "/", "backslash": "\\", "lt": "<", "gt": ">", "colon": ":", "dblquote": '"', "brace": "{"}
    return re.sub(r"\{(\w+)\}", lambda code: codes.get(code[1], code[0]), name)
