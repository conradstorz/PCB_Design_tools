"""The facts in an overview description file, and problems found on a board."""

import re
from dataclasses import dataclass

DETAILS = re.compile(r"\s*[+\-−–]?\s*(,.*)?")  # What a destination can add to the far end's name.


@dataclass(frozen=True)
class Board:
    name: str
    version: str
    schematic: str
    drawn: bool


@dataclass(frozen=True)
class Section:
    name: str
    board: str
    does: str


@dataclass(frozen=True)
class SectionLink:
    signal: str
    source: str
    target: str


@dataclass(frozen=True)
class OffBoardConnection:
    section: str
    signal: str
    far_end: str
    voltage: str


@dataclass(frozen=True)
class BoardLink:
    signal: str
    source: str
    target: str
    voltage: str


@dataclass(frozen=True)
class Rail:
    name: str
    voltage: str
    source: str
    feeds: tuple[str, ...]


@dataclass(frozen=True)
class PowerPath:
    source: str
    voltage: str
    fuse: str
    rails: tuple[Rail, ...]

    @property
    def signals(self) -> set[str]:
        """The signals that carry power, and so aren't section links."""
        return {"GND", *(rail.name for rail in self.rails)}


@dataclass(frozen=True)
class Output:
    name: str
    section: str
    on_power_loss: str
    on_controller_failure: str


@dataclass(frozen=True)
class Overview:
    name: str
    purpose: str
    boards: tuple[Board, ...]
    sections: tuple[Section, ...]
    links: tuple[SectionLink, ...]
    board_links: tuple[BoardLink, ...]
    off_board: tuple[OffBoardConnection, ...]
    power: PowerPath
    outputs: tuple[Output, ...]

    def board_of(self, section: str) -> str:
        """The name of the board that has the section, or nothing if either is unknown."""
        boards = {board.name for board in self.boards}
        return next((s.board for s in self.sections if s.name == section and s.board in boards), "")


def goes_to(destination: str, far_end: str) -> bool:
    """Accepts "LED strip +" and "LED strip, wire 1" for "LED strip", but not "LED strip 2"."""
    details = destination.removeprefix(far_end)
    return details != destination and DETAILS.fullmatch(details) is not None


@dataclass(frozen=True)
class Problem:
    """Something wrong on a board's schematic."""

    text: str
    section: str = ""
    item: str = ""

    def describe(self, board: Board) -> str:
        section = f'section "{self.section}"' if self.section else ""
        place = ", ".join(filter(None, (f'board "{board.name}"', section, self.item)))
        return f"{place}: {self.text}"
