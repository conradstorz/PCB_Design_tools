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
    name: str  # As KiCad writes it. Two nets can have the same label, but never the same name.

    @property
    def signal(self) -> str:
        return unescape(self.name.split("/")[-1])

    @property
    def full_name(self) -> str:
        """Starts with the names of the net's sheets, if it belongs to one below the top sheet."""
        return "/".join(map(unescape, self.name.removeprefix("/").split("/")))

    @property
    def has_label(self) -> bool:
        return self != FLOATING and not self.name.startswith("Net-(")  # KiCad makes up such a name if there is none.


FLOATING = Net("")  # The net of a pin that has neither a wire nor a no-connect flag.


@dataclass(frozen=True)
class Part:
    ref: str
    library: str
    symbol: str
    section: str  # The sheet below the top sheet that has the part. Empty for a part on the top sheet.
    fields: dict[str, str]
    nets: dict[str, Net | None]  # By pin number. A pin with a no-connect flag has None.
    pin_sections: dict[str, str]  # Of the pins that are on another section's sheet than the part's first unit.

    def section_of(self, pin: str) -> str:
        return self.pin_sections.get(pin, self.section)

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
    annotated: bool  # If not, KiCad mixes up the pins of parts that have the same reference.

    @property
    def complete(self) -> bool:
        """Whether every part and its pins could be read."""
        return self.annotated and all(sheet.readable for sheet in self.sheets)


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
    paths = _sheet_paths(root)
    unreadable, netlists = _read_sheets(kicad, schematic)
    pin_sections = _pin_sections({path[0]: netlist for path, netlist in netlists.items() if len(path) == 1})
    parts = [_part(component, nets, paths, pin_sections) for component in root.iterfind("components/comp")]
    problems = [Problem(text, path[0]) for path, text in unreadable.items()]
    unnumbered = [part for part in parts if "?" in part.ref]
    problems += [
        Problem(f"part {part.ref} has no number yet; annotate the schematic", part.section) for part in unnumbered
    ]
    annotated = "annotation errors" not in said and not unnumbered
    if not annotated and not unnumbered:
        problems.append(Problem("two or more parts have the same reference; annotate the schematic"))
    sheets = [_sheet(sheet, paths, set(unreadable)) for sheet in root.iterfind("design/sheet")]
    return Schematic(parts, sheets, annotated), problems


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


def _read_sheets(
    kicad: Path, file: Path, sheet: tuple[str, ...] = (), above: tuple[Path, ...] = ()
) -> tuple[dict[tuple[str, ...], str], dict[tuple[str, ...], bytes]]:
    """Says what is wrong with each sheet whose file is missing or damaged, and exports a netlist of each other one.

    KiCad exports those as empty sheets without an error, and its netlist doesn't say where it looked. So
    this reads the names of the sheet files, and nothing else, from the schematic files. It then exports
    each file by itself, because KiCad does report an error for that.
    """
    unreadable: dict[tuple[str, ...], str] = {}
    netlists: dict[tuple[str, ...], bytes] = {}
    for name, sheet_file in SHEET.findall(file.read_text(encoding="utf-8")):
        below = (*sheet, unescape(name))
        path = file.parent / sheet_file
        if "${" in sheet_file or path in above:
            continue  # Only KiCad knows the values of its path variables.
        if not path.is_file():
            unreadable[below] = f"its sheet file {sheet_file}, named in {file.name}, wasn't found"
        elif (netlist := _export_netlist(kicad, path)[0]) is None:
            unreadable[below] = f"KiCad can't read its sheet file {sheet_file}"
        else:
            netlists[below] = netlist
            unreadable_below, netlists_below = _read_sheets(kicad, path, below, (*above, path))
            unreadable |= unreadable_below
            netlists |= netlists_below
    return unreadable, netlists


def _pin_sections(netlists: dict[str, bytes]) -> dict[tuple[str, str], str]:
    """Finds the section of each part's pins, from the netlist of each section's sheet by itself.

    The board's own netlist puts all of a part on the sheet that has its first unit. A pin is left out if it
    seems to be on several sheets, which happens when a sheet file is used more than once.
    """
    found: dict[tuple[str, str], list[str]] = {}
    for section, netlist in netlists.items():
        for node in ET.fromstring(netlist).iterfind("nets/net/node"):
            found.setdefault((node.get("ref", ""), node.get("pin", "")), []).append(section)
    return {pin: sections[0] for pin, sections in found.items() if len(sections) == 1}


def _net(name: str, pin_type: str) -> Net | None:
    if name.startswith("unconnected-("):
        return None if "no_connect" in pin_type else FLOATING
    return Net(name)


def _sheet_paths(root: ET.Element) -> dict[str, tuple[str, ...]]:
    """Finds each sheet's path by its identifier.

    A sheet's name can have a slash in it, so only the name of the sheet above tells where its own name starts.
    """
    names = {sheet.get("tstamps", ""): sheet.get("name", "") for sheet in root.iterfind("design/sheet")}
    paths: dict[str, tuple[str, ...]] = {"/": ()}
    for sheet in sorted(names, key=lambda sheet: sheet.count("/")):
        above = sheet.rstrip("/").rpartition("/")[0] + "/"
        if sheet != "/":
            own_name = names[sheet].removeprefix(names.get(above, "/")).strip("/")
            paths[sheet] = (*paths.get(above, ()), unescape(own_name))
    return paths


def _sheet(sheet: ET.Element, paths: dict[str, tuple[str, ...]], unreadable: set[tuple[str, ...]]) -> Sheet:
    version, date = (sheet.findtext(f"title_block/{name}", "").strip() for name in ("rev", "date"))
    path = paths[sheet.get("tstamps", "")]
    return Sheet(path, version, date, path not in unreadable)


def _part(
    component: ET.Element,
    nets: dict[tuple[str, str], Net | None],
    paths: dict[str, tuple[str, ...]],
    pin_sections: dict[tuple[str, str], str],
) -> Part:
    ref = component.get("ref", "")
    source = component.find("libsource")
    sheet = component.find("sheetpath")
    path = paths.get(sheet.get("tstamps", ""), ()) if sheet is not None else ()
    pins = [number for pin in component.iterfind("units/unit/pins/pin") if (number := pin.get("num", ""))]
    several_units = len(component.findall("units/unit")) > 1
    return Part(
        ref=ref,
        library=source.get("lib", "") if source is not None else "",
        symbol=source.get("part", "") if source is not None else "",
        section=path[0] if path else "",
        fields={field.get("name", ""): field.text or "" for field in component.iterfind("fields/field")},
        nets={pin: nets.get((ref, pin), FLOATING) for pin in pins},
        pin_sections={pin: pin_sections[ref, pin] for pin in pins if several_units and (ref, pin) in pin_sections},
    )


def unescape(name: str) -> str:
    """Turns KiCad's codes for special characters, such as {slash}, back into the characters."""
    codes = {"slash": "/", "backslash": "\\", "lt": "<", "gt": ">", "colon": ":", "dblquote": '"', "brace": "{"}
    return re.sub(r"\{(\w+)\}", lambda code: codes.get(code[1], code[0]), name)
