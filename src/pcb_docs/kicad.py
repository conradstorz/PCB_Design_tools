"""Finds KiCad, reads schematics through its netlist export, and exports them as PDFs."""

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
SHEET = re.compile(r'\(property "Sheetname" "([^"]*)".*?\(property "Sheetfile" "([^"]*)"', re.DOTALL)


class KicadNotFound(Exception):
    """No supported KiCad is installed where this tool looks."""


@dataclass(frozen=True)
class Net:
    signal: str
    full_name: str  # Starts with the names of the net's sheets, if it belongs to one below the top sheet.


FLOATING = Net("", "")  # The net of a pin that has neither a wire nor a no-connect flag.


@dataclass(frozen=True)
class Part:
    ref: str
    library: str
    symbol: str
    section: str  # Empty for a part on the top sheet.
    fields: dict[str, str]
    nets: dict[str, Net | None]  # By pin number. A pin with a no-connect flag has None.

    def described_as(self, kind: str) -> str:
        """Names the part in a problem. Its section, if it has one, is named separately."""
        return f"{kind} {self.ref}" if self.section else f"top sheet, {kind} {self.ref}"

    def text(self, field: str) -> str:
        """The field's text, or nothing if the field is missing or empty."""
        text = " ".join(self.fields.get(field, "").split())
        return "" if text == "~" else text  # KiCad's own mark for an empty field.


@dataclass(frozen=True)
class Sheet:
    path: tuple[str, ...]  # The names of the sheets down to this one. Empty for the top sheet.
    version: str
    date: str
    readable: bool  # If not, KiCad shows an empty sheet in its place.


@dataclass(frozen=True)
class Schematic:
    parts: list[Part]
    sheets: list[Sheet]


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


def read_schematic(kicad: Path, schematic: Path) -> tuple[Schematic | None, list[Problem]]:
    """Reads a board's schematic, and lists anything that keeps KiCad from exporting all of it correctly.

    It is None if KiCad can't read it at all.
    """
    netlist, said = _export_netlist(kicad, schematic)
    if netlist is None:
        return None, [Problem(f"KiCad can't read {schematic}: {said}")]

    root = ET.fromstring(netlist)
    nets = {
        (node.get("ref", ""), node.get("pin", "")): _net(net.get("name", ""), node.get("pintype", ""))
        for net in root.iterfind("nets/net")
        for node in net.iterfind("node")
    }
    parts = [_part(component, nets) for component in root.iterfind("components/comp")]
    unreadable = _unreadable_sheets(kicad, schematic)
    problems = [Problem(text, path[0]) for path, text in unreadable.items()]
    unnumbered = [part for part in parts if "?" in part.ref]
    problems += [
        Problem(f"part {part.ref} has no number yet; annotate the schematic", part.section) for part in unnumbered
    ]
    if "annotation errors" in said and not unnumbered:
        problems.append(Problem("two or more parts have the same reference; annotate the schematic"))
    sheets = [_sheet(sheet, set(map("/".join, unreadable))) for sheet in root.iterfind("design/sheet")]
    return Schematic(parts, sheets), problems


def export_pdf(kicad: Path, schematic: Path) -> tuple[bytes | None, list[Problem]]:
    """Exports a PDF of every sheet. The top sheet is always first, whatever its page number is."""
    pdf, said = _export(kicad, schematic, "pdf", "--no-background-color")
    return (pdf, []) if pdf else (None, [Problem(f"KiCad can't make a PDF of {schematic}: {said}")])


def _export_netlist(kicad: Path, schematic: Path) -> tuple[bytes | None, str]:
    return _export(kicad, schematic, "netlist", "--format", "kicadxml")


def _export(kicad: Path, schematic: Path, kind: str, *options: str) -> tuple[bytes | None, str]:
    """Returns the exported file, or None if KiCad can't make it, and what KiCad said."""
    settings = schematic.with_suffix(".kicad_prl")
    had_settings = settings.exists()
    with tempfile.TemporaryDirectory() as folder:
        exported = Path(folder, "exported")
        result = _run(kicad, "sch", "export", kind, *options, "--output", exported, schematic)
        if not had_settings:
            settings.unlink(missing_ok=True)  # KiCad adds this file, but a build changes only its own outputs.
        said = " ".join((result.stderr + " " + result.stdout).split())
        succeeded = result.returncode == 0 and exported.is_file()
        return exported.read_bytes() if succeeded else None, said


def _unreadable_sheets(
    kicad: Path, file: Path, sheet: tuple[str, ...] = (), above: tuple[Path, ...] = ()
) -> dict[tuple[str, ...], str]:
    """Finds sheets whose file is missing or damaged, and says what is wrong with each.

    KiCad exports those as empty sheets without an error, and its netlist doesn't say where it looked. So
    this reads the names of the sheet files, and nothing else, from the schematic files. It then exports
    each file by itself, because KiCad does report an error for that.
    """
    unreadable = {}
    for name, sheet_file in SHEET.findall(file.read_text(encoding="utf-8")):
        below = (*sheet, unescape(name))
        path = file.parent / sheet_file
        if "${" in sheet_file or path in above:
            continue  # Only KiCad knows the values of its path variables.
        if not path.is_file():
            unreadable[below] = f"its sheet file {sheet_file}, named in {file.name}, wasn't found"
        elif _export_netlist(kicad, path)[0] is None:
            unreadable[below] = f"KiCad can't read its sheet file {sheet_file}"
        else:
            unreadable |= _unreadable_sheets(kicad, path, below, (*above, path))
    return unreadable


def _net(name: str, pin_type: str) -> Net | None:
    if name.startswith("unconnected-("):
        return None if "no_connect" in pin_type else FLOATING
    path = name.removeprefix("/").split("/")
    return Net(unescape(path[-1]), "/".join(map(unescape, path)))


def _sheet_path(names: str) -> tuple[str, ...]:
    return tuple(unescape(name) for name in names.split("/") if name)


def _sheet(sheet: ET.Element, unreadable: set[str]) -> Sheet:
    version, date = (sheet.findtext(f"title_block/{name}", "").strip() for name in ("rev", "date"))
    path = _sheet_path(sheet.get("name", ""))
    # Joined, because the netlist doesn't tell a slash in a sheet's name from one between two sheets.
    return Sheet(path, version, date, "/".join(path) not in unreadable)


def _part(component: ET.Element, nets: dict[tuple[str, str], Net | None]) -> Part:
    ref = component.get("ref", "")
    source = component.find("libsource")
    sheet = component.find("sheetpath")
    sheet_names = sheet.get("names", "") if sheet is not None else ""
    return Part(
        ref=ref,
        library=source.get("lib", "") if source is not None else "",
        symbol=source.get("part", "") if source is not None else "",
        section=next(iter(_sheet_path(sheet_names)), ""),
        fields={field.get("name", ""): field.text or "" for field in component.iterfind("fields/field")},
        nets={
            number: nets.get((ref, number), FLOATING)
            for pin in component.iterfind("units/unit/pins/pin")
            if (number := pin.get("num", ""))
        },
    )


def unescape(name: str) -> str:
    """Turns KiCad's codes for special characters, such as {slash}, back into the characters."""
    codes = {"slash": "/", "backslash": "\\", "lt": "<", "gt": ">", "colon": ":", "dblquote": '"', "brace": "{"}
    return re.sub(r"\{(\w+)\}", lambda code: codes.get(code[1], code[0]), name)
