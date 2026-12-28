"""Checks what the section schematic PDF will show. KiCad draws the PDF itself."""

import io
import re
from collections.abc import Iterable, Iterator
from typing import Any

from pypdf import PdfReader
from pypdf.generic import Destination

from pcb_docs.kicad import Part, Schematic, Sheet, unescape
from pcb_docs.model import Board, Problem

READING = "Expected Reading"
CALCULATED = "Calculated"
UNKNOWN_VARIABLE = "${"  # KiCad replaces the variables that it knows.
LETTER = (612, 792)  # Points, short side first.
POINTS_PER_MM = 72 / 25.4
SHEET_BOOKMARK = re.compile(r"(.*) \(Page [^()]*\)", re.DOTALL)  # Others list a sheet's symbols and labels.


def check(schematic: Schematic, pdf: bytes | None, board: Board) -> list[Problem]:
    problems = _check_test_points(schematic.parts) + _check_title_blocks(schematic.sheets, board)
    if pdf:
        problems += _check_pages(pdf, schematic.sheets)
    return problems


def _check_test_points(parts: Iterable[Part]) -> list[Problem]:
    problems = []
    for part in filter(_is_test_point, parts):
        item = part.described_as("test point")
        reading = part.text(READING)
        if not reading:
            problems.append(Problem(f'has no expected reading; fill in the field "{READING}"', part.section, item))
        elif UNKNOWN_VARIABLE in reading:
            problems.append(Problem(f"its expected reading {_unknown_variable(reading)}", part.section, item))
        if part.text(CALCULATED).lower() not in ("yes", "no"):
            text = f'its field "{CALCULATED}" must be yes or no, to say whether the expected reading was calculated'
            problems.append(Problem(text, part.section, item))
    return problems


def _unknown_variable(text: str) -> str:
    return f'has a variable that KiCad doesn\'t know, "{text}"'


def _is_test_point(part: Part) -> bool:
    """Accepts any sign of a test point, because one that is overlooked could lack a reading without notice."""
    return (
        part.symbol.startswith("TestPoint")
        or re.match(r"TP\d", part.ref) is not None
        or READING in part.fields
    )


def _check_title_blocks(sheets: Iterable[Sheet], board: Board) -> list[Problem]:
    problems = []
    for sheet in sheets:
        if not sheet.readable:
            continue  # Already reported.
        if not sheet.version:
            text = f'its title block has no version; set "Revision" to "{board.version}" in KiCad\'s page settings'
            problems.append(_sheet_problem(text, sheet.path))
        elif board.version and sheet.version != board.version:
            text = f'its title block has version "{sheet.version}", but overview.toml has "{board.version}"'
            problems.append(_sheet_problem(text, sheet.path))
        if not sheet.date:
            problems.append(_sheet_problem("its title block has no date", sheet.path))
        elif UNKNOWN_VARIABLE in sheet.date:
            problems.append(_sheet_problem(f"its title block's date {_unknown_variable(sheet.date)}", sheet.path))
    return problems


def _check_pages(pdf: bytes, sheets: Iterable[Sheet]) -> list[Problem]:
    reader = PdfReader(io.BytesIO(pdf))
    paths = dict(_sheet_pages(reader, reader.outline, ()))
    # Joined, because the netlist doesn't tell a slash in a sheet's name from one between two sheets.
    sheet_at = {"/".join(sheet.path): sheet for sheet in sheets}
    problems = []
    for number, page in enumerate(reader.pages):
        sheet = sheet_at.get("/".join(paths[number])) if number in paths else None
        if not sheet:
            text = f"can't tell which sheet is on page {number + 1} of the section schematic"
            problems.append(Problem(text))
            continue
        if not sheet.readable:
            continue  # Already reported.
        path = paths[number]
        width, height = float(page.mediabox.width), float(page.mediabox.height)
        if any(abs(side - letter) >= 1 for side, letter in zip(sorted((width, height)), LETTER, strict=True)):
            size = f"{width / POINTS_PER_MM:.0f} × {height / POINTS_PER_MM:.0f} mm"
            text = f"isn't US Letter, but {size}; change its paper size in KiCad's page settings"
            problems.append(_sheet_problem(text, path))
        # A project can have its own drawing sheet, which may leave these out.
        printed = "".join(page.extract_text().split())
        facts = {"version": sheet.version, "date": sheet.date}
        if hidden := [f"the {name}" for name, fact in facts.items() if "".join(fact.split()) not in printed]:
            text = f"its page doesn't show {' and '.join(hidden)}; add them to the project's drawing sheet"
            problems.append(_sheet_problem(text, path))
    return problems


def _sheet_pages(
    reader: PdfReader, bookmarks: list[Any], above: tuple[str, ...]
) -> Iterator[tuple[int, tuple[str, ...]]]:
    """Finds each page's sheet from the PDF's bookmarks.

    The netlist lists the sheets too, but in another order when a section has sheets of its own.
    """
    path: tuple[str, ...] | None = None
    for bookmark in bookmarks:
        if isinstance(bookmark, Destination):
            name = SHEET_BOOKMARK.fullmatch(bookmark.title or "")
            path = (*above, unescape(name[1])) if name else None
            page = reader.get_destination_page_number(bookmark)
            if path and page is not None:
                yield page, path[1:]  # The first is the top sheet.
        elif path:
            yield from _sheet_pages(reader, bookmark, path)


def _sheet_problem(text: str, path: tuple[str, ...]) -> Problem:
    if not path:
        return Problem(text, item="top sheet")
    section, *below = path
    return Problem(text, section, f'sheet "{"/".join(below)}"' if below else "")
