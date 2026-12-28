"""Reads and checks the overview description file."""

import re
import tomllib
from collections.abc import Collection, Iterable
from dataclasses import replace
from pathlib import Path
from typing import Any

from pcb_docs.fonts import missing_characters
from pcb_docs.model import (
    Board,
    BoardLink,
    OffBoardConnection,
    Output,
    Overview,
    PowerPath,
    Rail,
    Section,
    SectionLink,
    goes_to,
)

FUSE = "fuse"


class UnreadableDescription(Exception):
    """The description file is missing or isn't valid TOML, so nothing in it can be checked."""


def load(path: Path) -> tuple[Overview, list[str]]:
    """Reads the description file and lists every problem in it.

    The overview leaves out anything too damaged to use, so its layout can still be checked. A section
    link, board link or off-board connection whose section is wrong stays in it, with that section left
    blank, and so does an off-board connection without a far end. A connection listed as the wrong kind is
    moved to the right one.
    """
    problems: list[str] = []
    top = _Table(_read(path), "", problems)
    name = top.file_name("name")
    purpose = top.text("purpose")

    boards = []
    for table in top.tables("board", required=True):
        board = Board(
            table.file_name("name"), table.version("version"), table.text("schematic"), table.flag("drawn", True)
        )
        table.reject_unknown_keys()
        if board.schematic:
            _check_schematic(board, path.parent, table)
        if board.name:
            boards.append(board)
    _reject_duplicates((f'board "{board.name}"' for board in boards), problems)
    board_names = {board.name for board in boards}

    sections = []
    all_boards_known = True
    for table in top.tables("section", required=True):
        section = Section(table.text("name"), table.text("board"), table.text("does"))
        table.reject_unknown_keys()
        if section.board not in board_names:
            all_boards_known = False
            if section.board:
                table.problem(f'"board" names an unknown board, "{section.board}"')
        if section.name:
            sections.append(section)
    _reject_duplicates((f'section "{section.name}"' for section in sections), problems)
    if all_boards_known:
        for empty in sorted(board_names - {section.board for section in sections}):
            problems.append(f'board "{empty}": has no sections')
    board_of = {section.name: section.board for section in sections}

    links = []
    link_tables = []
    misplaced_links = []
    misplaced_board_links = []
    for table in top.tables("link", numbered=True):
        link = SectionLink(table.text("signal"), table.reference("from", board_of), table.reference("to", board_of))
        table.reject_unknown_keys()
        if not link.signal:
            continue
        if not (link.source and link.target):
            pass  # Already reported.
        elif link.source == link.target:
            table.problem(f'joins section "{link.source}" to itself')
            link = replace(link, target="")
        elif {board_of[link.source], board_of[link.target]} <= board_names and (
            board_of[link.source] != board_of[link.target]
        ):
            table.problem(
                f'joins sections on different boards, "{board_of[link.source]}" and "{board_of[link.target]}"; '
                "list it as a [[board_link]] instead"
            )
            misplaced_board_links.append(BoardLink(link.signal, link.source, link.target, ""))
            continue
        links.append(link)
        link_tables.append(table)
    _reject_duplicates(
        (
            f'section link "{link.signal}" from "{link.source}" to "{link.target}"'
            for link in links
            if link.source and link.target
        ),
        problems,
    )

    board_links = []
    for table in top.tables("board_link", numbered=True):
        board_link = BoardLink(
            table.text("signal"),
            table.reference("from", board_of),
            table.reference("to", board_of),
            table.text("voltage", required=False),
        )
        table.reject_unknown_keys()
        if not board_link.signal:
            continue
        source_board, target_board = board_of.get(board_link.source), board_of.get(board_link.target)
        if board_link.source and board_link.source == board_link.target:
            table.problem(f'joins section "{board_link.source}" to itself')
            board_link = replace(board_link, target="")
        elif source_board in board_names and source_board == target_board:
            table.problem(f'joins two sections of the same board, "{source_board}"; list it as a [[link]] instead')
            misplaced_links.append(SectionLink(board_link.signal, board_link.source, board_link.target))
            continue
        board_links.append(board_link)
    _reject_duplicates(
        (
            f'board link "{link.signal}" from "{link.source}" to "{link.target}"'
            for link in board_links
            if link.source and link.target
        ),
        problems,
    )

    off_board = []
    for table in top.tables("off_board", numbered=True):
        connection = OffBoardConnection(
            table.reference("section", board_of),
            table.text("signal"),
            table.text("to"),
            table.text("voltage", required=False),
        )
        table.reject_unknown_keys()
        if not connection.signal:
            continue
        other_boards = board_names - {board_of.get(connection.section)}
        far_end = connection.far_end.lower()  # Other capitals must not keep it from being compared on that board.
        if other_board := next((name for name in sorted(other_boards) if goes_to(far_end, name.lower())), ""):
            table.problem(f'goes to another board of this project, "{other_board}"; list it as a [[board_link]] instead')
            misplaced_board_links.append(BoardLink(connection.signal, connection.section, "", connection.voltage))
            continue
        off_board.append(connection)
    _reject_duplicates(
        (
            f'off-board connection "{c.signal}" from "{c.section}" to "{c.far_end}"'
            for c in off_board
            if c.section and c.far_end
        ),
        problems,
    )

    power = _power_path(top, board_of)
    for table, link in zip(link_tables, links, strict=True):
        if link.signal in power.signals:
            table.problem("is a power rail or GND, which the power path covers; delete this section link")

    outputs = []
    for table in top.tables("output", required=True, may_be_empty=True):
        output = Output(
            table.text("name"),
            table.reference("section", board_of),
            table.text("on_power_loss"),
            table.text("on_controller_failure"),
        )
        table.reject_unknown_keys()
        outputs.append(output)
    _reject_duplicates((f'output "{output.name}"' for output in outputs if output.name), problems)
    top.reject_unknown_keys()

    overview = Overview(
        name,
        purpose,
        tuple(boards),
        tuple(sections),
        (*links, *misplaced_links),
        (*board_links, *misplaced_board_links),
        tuple(off_board),
        power,
        tuple(outputs),
    )
    return overview, problems


def _read(path: Path) -> dict[str, Any]:
    try:
        # utf-8-sig, because some Windows editors start a file with a byte order mark.
        return tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise UnreadableDescription(f"description file not found: {path}") from None
    except OSError as error:
        raise UnreadableDescription(f"can't read {path}: {error.strerror}") from None
    except UnicodeDecodeError:
        raise UnreadableDescription(f"{path} isn't saved as UTF-8; save it again with that encoding") from None
    except tomllib.TOMLDecodeError as error:
        raise UnreadableDescription(f"{path} isn't valid TOML: {error}") from None


def _check_schematic(board: Board, folder: Path, table: "_Table") -> None:
    exists = (folder / board.schematic).is_file()
    if not board.schematic.endswith(".kicad_sch"):
        table.problem(f'"schematic" must be a .kicad_sch file, not "{board.schematic}"')
    elif board.drawn and not exists:
        table.problem(
            f'schematic not found: {board.schematic}. If the board isn\'t drawn yet, add "drawn = false" to it'
        )
    elif not board.drawn and exists:
        table.problem(f'marked as not drawn yet, but {board.schematic} exists. Delete "drawn = false"')


def _power_path(top: "_Table", sections: Collection[str]) -> PowerPath:
    table = top.table("power")
    if table is None:
        return PowerPath("", "", "", ())
    source, voltage, fuse = table.text("source"), table.text("voltage"), table.text("fuse")
    entries = table.tables("rail", what="power.rail", required=True)
    table.reject_unknown_keys()
    rails = []
    for entry in entries:
        rail = Rail(entry.text("name"), entry.text("voltage"), entry.text("from"), entry.references("feeds", sections))
        entry.reject_unknown_keys()
        if rail.name == FUSE:
            entry.problem(f'a rail can\'t be called "{FUSE}"')
        rails.append((entry, rail))
    _reject_duplicates((f'rail "{rail.name}"' for _, rail in rails if rail.name), table.problems)

    source_of = {rail.name: rail.source for _, rail in rails if rail.name}
    for entry, rail in rails:
        if rail.source and rail.source != FUSE and rail.source not in source_of:
            entry.problem(f'"from" must be "{FUSE}" or the name of another rail, not "{rail.source}"')
        passed = {rail.name}
        at = rail.source
        while at in source_of and at not in passed:
            passed.add(at)
            at = source_of[at]
        if at and at == rail.name:
            entry.problem("is part of a loop of rails that feed each other and never reach the fuse")
    return PowerPath(source, voltage, fuse, tuple(rail for _, rail in rails))


def _reject_duplicates(items: Iterable[str], problems: list[str]) -> None:
    seen: dict[str, int] = {}
    for item in items:
        seen[item] = seen.get(item, 0) + 1
    problems.extend(f"{item}: listed more than once" for item, count in seen.items() if count > 1)


class _Table:
    """One table of the file. Reading a bad value reports it and gives an empty one."""

    def __init__(self, data: dict[str, Any], item: str, problems: list[str]) -> None:
        self._data = data
        self._item = item
        self._read: set[str] = set()
        self.problems = problems

    def problem(self, text: str) -> None:
        self.problems.append(f"{self._item}: {text}" if self._item else text)

    def _get(self, key: str) -> Any:
        self._read.add(key)
        return self._data.get(key)

    def text(self, key: str, required: bool = True) -> str:
        value = self._get(key)
        if value is None:
            if required:
                self.problem(f'"{key}" is missing')
            return ""
        if not isinstance(value, str):
            self.problem(f'"{key}" must be text in quotes')
            return ""
        text = " ".join(value.split())
        if not text:
            self.problem(f'"{key}" is empty')
        missing = missing_characters(text)
        if missing:
            listed = ", ".join(f'"{character}"' for character in missing)
            self.problem(f'"{key}" has characters the PDF\'s font can\'t show: {listed}')
        return text

    def file_name(self, key: str) -> str:
        text = self.text(key)
        if text and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", text):
            self.problem(
                f'"{key}" is part of a file name, so use only letters, digits, "-", "_" and ".", '
                f'starting with a letter or digit, not "{text}"'
            )
        return text

    def version(self, key: str) -> str:
        text = self.text(key)
        if text and not re.fullmatch(r"V[1-9][0-9]*", text):
            self.problem(f'"{key}" must be written like V1, V2 or V3, not "{text}"')
        return text

    def flag(self, key: str, default: bool) -> bool:
        value = self._get(key)
        if value is None:
            return default
        if not isinstance(value, bool):
            self.problem(f'"{key}" must be true or false, without quotes')
            return default
        return value

    def reference(self, key: str, sections: Collection[str]) -> str:
        """The name of a known section."""
        name = self.text(key)
        if name and name not in sections:
            self.problem(f'"{key}" names an unknown section, "{name}"')
            return ""
        return name

    def references(self, key: str, sections: Collection[str]) -> tuple[str, ...]:
        value = self._get(key)
        if value is None:
            self.problem(f'"{key}" is missing')
            return ()
        if not isinstance(value, list) or not value or not all(isinstance(name, str) for name in value):
            self.problem(f'"{key}" must be a list of section names, such as ["Controller"]')
            return ()
        for name in value:
            if name not in sections:
                self.problem(f'"{key}" names an unknown section, "{name}"')
        return tuple(name for name in value if name in sections)

    def table(self, key: str) -> "_Table | None":
        value = self._get(key)
        if value is None:
            self.problem(f"[{key}] is missing")
            return None
        if not isinstance(value, dict):
            self.problem(f"{key} must be written as a [{key}] table")
            return None
        return _Table(value, key, self.problems)

    def tables(
        self, key: str, what: str = "", required: bool = False, may_be_empty: bool = False, numbered: bool = False
    ) -> list["_Table"]:
        what = what or key
        value = self._get(key)
        if value is None or value == []:
            if value is None and may_be_empty:
                self.problems.append(
                    f'there are no [[{what}]] entries; if there is nothing to list, write "{what} = []" '
                    "near the top of the file"
                )
            elif required and not may_be_empty:
                self.problems.append(f"there are no [[{what}]] entries")
            return []
        if not isinstance(value, list) or not all(isinstance(entry, dict) for entry in value):
            self.problems.append(f"{what} must be written as [[{what}]] tables")
            return []
        kinds = {
            "link": "section link",
            "board_link": "board link",
            "off_board": "off-board connection",
            "power.rail": "rail",
        }
        kind = kinds.get(what, what)
        name_key = "signal" if numbered else "name"
        entries = []
        for number, entry in enumerate(value, start=1):
            name = entry.get(name_key)
            named = isinstance(name, str) and name.strip()
            item = kind + (f" {number}" if numbered or not named else "") + (f' "{name}"' if named else "")
            entries.append(_Table(entry, item, self.problems))
        return entries

    def reject_unknown_keys(self) -> None:
        for key in self._data:
            if key not in self._read:
                self.problem(f'unknown key "{key}"')
