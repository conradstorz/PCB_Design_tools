"""Checks what the section schematic PDF will show. KiCad draws the PDF itself."""

import io
import re
from collections.abc import Iterable, Iterator
from typing import Any

from pypdf import PdfReader
from pypdf.generic import Destination

from pcb_docs.kicad import Part, Sheet, unescape
from pcb_docs.model import Board, Problem

LETTER = (612, 792)  # Points, short side first.
POINTS_PER_MM = 72 / 25.4
SHEET_BOOKMARK = re.compile(r"(.*) \(Page [^()]*\)", re.DOTALL)  # Others list a sheet's symbols and labels.


def check_test_points(parts: Iterable[Part]) -> list[Problem]:
    problems = []
    for part in parts:
        if not _is_test_point(part):
            continue
        item = f"test point {part.ref}" if part.section else f"top sheet, test point {part.ref}"
        if not part.text("Expected Reading"):
            text = 'has no expected reading; fill in the field "Expected Reading"'
            problems.append(Problem(text, part.section, item))
        if part.text("Calculated").lower() not in ("yes", "no"):
            text = 'its field "Calculated" must be yes or no, to say whether the expected reading was calculated'
            problems.append(Problem(text, part.section, item))
    return problems


def _is_test_point(part: Part) -> bool:
    """Accepts any sign of a test point, because one that is overlooked could lack a reading without notice."""
    return (
        part.symbol.startswith("TestPoint")
        or re.match(r"TP\d", part.ref) is not None
        or "Expected Reading" in part.fields
    )


def check_title_blocks(sheets: Iterable[Sheet], board: Board) -> list[Problem]:
    """Finds sheets whose page wouldn't show the board's version and a date."""
    problems = []
    for sheet in sheets:
        if not sheet.version:
            text = f'its title block has no revision; set it to "{board.version}"'
            problems.append(_sheet_problem(text, sheet.path))
        elif board.version and sheet.version != board.version:
            text = f'its title block has revision "{sheet.version}", but overview.toml has "{board.version}"'
            problems.append(_sheet_problem(text, sheet.path))
        if not sheet.date:
            problems.append(_sheet_problem("its title block has no date", sheet.path))
    return problems


def check_page_sizes(pdf: bytes) -> list[Problem]:
    reader = PdfReader(io.BytesIO(pdf))
    paths = dict(_sheet_pages(reader, reader.outline, ()))
    problems = []
    for number, page in enumerate(reader.pages):
        width, height = float(page.mediabox.width), float(page.mediabox.height)
        if all(abs(side - letter) < 1 for side, letter in zip(sorted((width, height)), LETTER, strict=True)):
            continue
        size = f"{width / POINTS_PER_MM:.0f} × {height / POINTS_PER_MM:.0f} mm"
        text = f"isn't US Letter, but {size}; change its paper size in KiCad's page settings"
        if number in paths:
            problems.append(_sheet_problem(text, paths[number]))
        else:
            problems.append(Problem(text, item=f"page {number + 1} of the section schematic"))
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
