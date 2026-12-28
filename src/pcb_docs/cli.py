"""The pcb-docs command."""

import argparse
import io
import os
import sys
import tempfile
from collections.abc import Iterator
from datetime import date
from itertools import combinations
from pathlib import Path

from pcb_docs import agreement, overview_pdf, section_schematic, wiring
from pcb_docs.description import UnreadableDescription, load
from pcb_docs.kicad import KicadNotFound, export_pdf, find_kicad, read_schematic
from pcb_docs.model import Overview


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")  # Names may have characters the console's code page lacks.
    parser = argparse.ArgumentParser(prog="pcb-docs", description="Builds a board project's design documents.")
    parser.add_argument(
        "project", type=Path, help="the project's folder, which has the description file hardware/overview.toml"
    )
    return _build(parser.parse_args().project)


def _build(project: Path) -> int:
    if not project.is_dir():
        return _fail([f"project folder not found: {project}"])
    hardware = project / "hardware"
    try:
        overview, problems = load(hardware / "overview.toml")
    except UnreadableDescription as error:
        return _fail([str(error)])

    built = date.today()
    pdf, layout_problems = overview_pdf.render(overview, built)
    problems += layout_problems

    # A missing schematic is already reported.
    drawn = [board for board in overview.boards if board.drawn and (hardware / board.schematic).is_file()]
    boards_wiring = {}
    schematic_pdfs = {}
    schematics = {}
    try:
        kicad = find_kicad() if drawn else Path()
    except KicadNotFound as error:
        problems.append(str(error))
    else:
        for board in drawn:
            path = hardware / board.schematic
            schematic, board_problems = read_schematic(kicad, path)
            if schematic:
                schematics[board.name] = schematic
                rows, wiring_problems = wiring.read_wiring(schematic.parts)
                boards_wiring[board.name] = rows
                pdf_of_schematic, pdf_problems = export_pdf(kicad, path)
                if pdf_of_schematic:
                    schematic_pdfs[path.with_name(f"{board.name}-schematic.pdf")] = pdf_of_schematic
                board_problems += wiring_problems + pdf_problems
                board_problems += section_schematic.check(schematic, pdf_of_schematic, board)
                board_problems += agreement.check(overview, board, schematic)
            problems += [problem.describe(board) for problem in board_problems]
        problems += agreement.check_pin_counts(overview, schematics)
    if problems:
        return _fail(problems)

    outputs = {hardware / f"{overview.name}-overview.pdf": pdf}
    if drawn:
        table = wiring.render(overview.name, overview.boards, boards_wiring, built)
        outputs[hardware / f"{overview.name}-wiring.md"] = table.encode()
        outputs |= schematic_pdfs
    try:
        _replace_all(outputs)
    except CantReplace as error:
        return _fail([str(error)])

    for board in overview.boards:
        if board.drawn:
            print(f'Board "{board.name}": the overview and the schematic agree.')
        else:
            print(
                f'Board "{board.name}" is marked as not drawn yet: agreement check skipped, '
                "no wiring rows or section schematic made."
            )
    for notice in _unchecked_board_links(overview):
        print(notice)
    for output in outputs:
        print(f"Wrote {output}")
    return 0


def _unchecked_board_links(overview: Overview) -> Iterator[str]:
    """Says which board links weren't compared with the schematics at both of their ends."""
    linked = [{overview.board_of(link.source), overview.board_of(link.target)} for link in overview.board_links]
    for one, other in combinations(overview.boards, 2):
        if {one.name, other.name} not in linked or (one.drawn and other.drawn):
            continue
        links = f'Board links between "{one.name}" and "{other.name}"'
        if one.drawn or other.drawn:
            drawn, undrawn = (one, other) if one.drawn else (other, one)
            yield f'{links} were checked only on "{drawn.name}", because "{undrawn.name}" isn\'t drawn yet.'
        else:
            yield f"{links} were not checked: neither board is drawn yet."


def _fail(problems: list[str]) -> int:
    for problem in problems:
        print(f"Problem: {problem}", file=sys.stderr)
    count = "1 problem" if len(problems) == 1 else f"{len(problems)} problems"
    print(f"{count} found. No files were changed.", file=sys.stderr)
    return 1


class CantReplace(Exception):
    """An output couldn't be written, and every earlier output is still as it was."""


def _replace_all(outputs: dict[Path, bytes]) -> None:
    """Writes every file or, on any error, leaves all the earlier ones as they were."""
    earlier: dict[Path, bytes | None] = {}
    for path, content in outputs.items():
        try:
            before = path.read_bytes() if path.exists() else None
            _replace(path, content)
        except OSError as error:
            for done, old in earlier.items():
                if old is None:
                    done.unlink()
                else:
                    _replace(done, old)
            reason = f"can't write {path}: {error.strerror}. If it is open in another program, close it"
            raise CantReplace(reason) from None
        earlier[path] = before


def _replace(path: Path, content: bytes) -> None:
    """Writes the whole file or, on any error, leaves the earlier one as it was."""
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-")
    temporary = Path(name)
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(content)
        os.replace(temporary, path)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    sys.exit(main())
