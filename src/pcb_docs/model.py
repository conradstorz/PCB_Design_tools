"""The facts in an overview description file, and problems found on a board."""

from dataclasses import dataclass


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
    off_board: tuple[OffBoardConnection, ...]
    power: PowerPath
    outputs: tuple[Output, ...]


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
