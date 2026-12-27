"""The facts in an overview description file."""

from dataclasses import dataclass
from datetime import date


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


@dataclass(frozen=True)
class Output:
    name: str
    section: str
    on_power_loss: str
    on_controller_failure: str


@dataclass(frozen=True)
class Overview:
    name: str
    date: date | None
    purpose: str
    boards: tuple[Board, ...]
    sections: tuple[Section, ...]
    links: tuple[SectionLink, ...]
    off_board: tuple[OffBoardConnection, ...]
    power: PowerPath
    outputs: tuple[Output, ...]
