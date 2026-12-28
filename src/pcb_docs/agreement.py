"""Checks that the overview description and a board's schematic show the same things.

A fact that is damaged, on either side, is already reported by another check. It is taken to agree with
anything that it could stand for, so that one mistake isn't reported twice.
"""

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from itertools import combinations

from pcb_docs.kicad import FLOATING, Net, Part, Schematic
from pcb_docs.model import Board, OffBoardConnection, Overview, Problem, goes_to
from pcb_docs.wiring import is_connector

CONTINUED = re.compile(r"(.+) \(\d+\)")  # The name of a sheet that continues a section, such as "Light driver (2)".


def check(overview: Overview, board: Board, schematic: Schematic) -> list[Problem]:
    return _Comparison(overview, board, schematic).problems()


def check_pin_counts(overview: Overview, schematics: Mapping[str, Schematic]) -> list[str]:
    """Finds board links that don't have as many connector pins on one board as on the other.

    The schematics are those of the drawn boards, by the board's name. A pin that is damaged or isn't in the
    overview is already reported, so the signals that it could have are left out.
    """
    comparisons = {
        board.name: _Comparison(overview, board, schematics[board.name])
        for board in overview.boards
        if board.name in schematics and schematics[board.name].complete
    }
    problems = []
    for one, other in combinations(comparisons, 2):
        signals = [
            link.signal
            for link in overview.board_links
            if {overview.board_of(link.source), overview.board_of(link.target)} == {one, other}
        ]
        for signal in dict.fromkeys(signals):
            here = comparisons[one].pins_of_board_link(signal, other)
            there = comparisons[other].pins_of_board_link(signal, one)
            if here and there and len(here) != len(there):
                problems.append(
                    f'boards "{one}" and "{other}", board link "{signal}": {_pins(here)} on "{one}" '
                    f'({", ".join(here)}), but {_pins(there)} on "{other}" ({", ".join(there)}); '
                    "each wire needs a pin at both ends"
                )
    return problems



@dataclass(frozen=True)
class _Pin:
    """A connector pin that goes off the board. Its signal or destination is empty if that is damaged."""

    part: Part
    number: str
    sheet: str
    section: str
    signal: str
    destination: str

    def goes_to(self, far_end: str) -> bool:
        return not self.destination or not far_end or goes_to(self.destination, far_end)

    def could_be(self, connection: OffBoardConnection) -> bool:
        return (
            connection.section in ("", self.section)
            and self.signal in ("", connection.signal)
            and self.goes_to(connection.far_end)
        )


class _Comparison:
    def __init__(self, overview: Overview, board: Board, schematic: Schematic) -> None:
        self._overview = overview
        self._schematic = schematic
        # To one board, a board link is an off-board connection whose far end is the other board.
        self._board_links = {
            OffBoardConnection(here, link.signal, overview.board_of(there), "")
            for link in overview.board_links
            for here, there in ((link.source, link.target), (link.target, link.source))
        }
        self._off_board = list(dict.fromkeys((*overview.off_board, *sorted(self._board_links, key=str))))
        self._other_boards = [other.name for other in overview.boards if other.name != board.name]
        boards = {known.name for known in overview.boards}
        self._described = [section.name for section in overview.sections if section.board == board.name]
        # A section on an unknown board may belong to this one.
        self._possibly_described = {*self._described, *(s.name for s in overview.sections if s.board not in boards)}
        self._sheets = {sheet.path[0] for sheet in schematic.sheets if sheet.path}
        self._drawn = {self._section(sheet) for sheet in self._sheets}
        self._unreadable = {self._section(s.path[0]) for s in schematic.sheets if s.path and not s.readable}

    def problems(self) -> list[Problem]:
        problems = self._check_sections()
        if not self._schematic.annotated:
            text = "section links and off-board connections were not compared; annotate the schematic first"
            return [*problems, Problem(text)]
        return problems + self._check_parts_on_top_sheet() + self._check_links() + self._check_off_board()

    def pins_of_board_link(self, signal: str, other_board: str) -> list[str]:
        """Names the pins that carry the signal to the other board, or none if a wrong pin makes that uncertain."""
        pins = [pin for pin in self._off_board_pins() if pin.signal in ("", signal)]
        if not all(pin.signal and pin.destination and self._matches(pin) for pin in pins):
            return []
        return [f"{pin.part.ref} pin {pin.number}" for pin in pins if goes_to(pin.destination, other_board)]

    def _section(self, sheet: str) -> str:
        """The section that a sheet belongs to. Several sheets can share one."""
        continued = CONTINUED.fullmatch(sheet)
        return continued[1] if continued and continued[1] in self._sheets else sheet

    def _check_sections(self) -> list[Problem]:
        problems = []
        for name in self._described:
            if name in self._drawn:
                continue
            text = "is in overview.toml, but the schematic has no sheet with that name"
            if name in self._sheets:
                text = f'is in overview.toml, but its sheet continues the section "{self._section(name)}"'
            problems.append(Problem(text, name))
        for name in sorted(self._drawn - self._possibly_described):
            problems.append(Problem("is in the schematic, but not in overview.toml", name))
        return problems

    def _check_parts_on_top_sheet(self) -> list[Problem]:
        """Finds parts whose links and off-board connections can't be compared, because no section has them.

        A part with only power, such as a grounded mounting hole, has neither.
        """
        power = self._overview.power.signals
        return [
            Problem(f"part {part.ref} isn't in a section; move it to a section's sheet", item="top sheet")
            for part in self._schematic.parts
            if not part.section
            and (
                is_connector(part)
                or any(net and net != FLOATING and net.signal not in power for net in part.nets.values())
            )
        ]

    def _check_links(self) -> list[Problem]:
        power = self._overview.power.signals
        joined = {
            net: sections
            for net, sections in self._sections_by_net().items()
            if len(sections) > 1 and net.signal not in power
        }
        problems = []
        for link in self._overview.links:
            ends = {link.source, link.target}
            if link.signal in power or not ends <= set(self._described) or ends & self._unreadable:
                continue
            if not any(net.signal == link.signal and ends <= sections for net, sections in joined.items()):
                text = f"overview.toml has it between {_pair(link.source, link.target)}, but the schematic doesn't"
                problems.append(Problem(text, item=_link(link.signal)))
        for net, sections in joined.items():
            first, *others = self._groups(net.signal, sections)
            for other in others:
                text = f"the schematic has it between {_pair(first[0], other[0])}, but overview.toml doesn't"
                if not any(net.signal == link.signal for link in self._overview.links):
                    text += "; if it is a power rail, add it as a [[power.rail]] instead of a section link"
                problems.append(Problem(text, item=_link(net.signal)))
        return problems

    def _sections_by_net(self) -> dict[Net, set[str]]:
        joined: dict[Net, set[str]] = {}
        for part in self._schematic.parts:
            for pin, net in part.nets.items():
                if net and net != FLOATING and (sheet := part.section_of(pin)):
                    joined.setdefault(net, set()).add(self._section(sheet))
        return joined

    def _groups(self, signal: str, sections: set[str]) -> list[list[str]]:
        """Divides a net's sections into groups that the overview's links for the signal don't join.

        There is one group if they agree, because a net in three sections needs only two links.
        """
        groups = [[section] for section in sorted(sections)]
        for link in self._overview.links:
            if link.signal != signal:
                continue
            ends = {end for end in (link.source, link.target) if end}
            if not ends <= sections:
                continue
            if len(ends) < 2:
                return [sorted(sections)]  # The link's other end is wrong, and could be any of them.
            touched = [group for group in groups if ends & set(group)]
            groups = [group for group in groups if group not in touched] + [sorted(sum(touched, []))]
        return sorted(groups)

    def _check_off_board(self) -> list[Problem]:
        problems = []
        confirmed: set[OffBoardConnection] = set()
        for pin in self._off_board_pins():
            matches = self._matches(pin)
            confirmed.update(matches)
            if pin.signal and not matches:
                item = f"{pin.part.described_as('connector')}, pin {pin.number}"
                problems.append(Problem(self._not_in_overview(pin), pin.sheet, item))
        missing = [
            Problem(
                "is in overview.toml, but no connector in the section has it",
                connection.section,
                f"{self._kind(connection)} {_connection(connection.signal, connection.far_end)}",
            )
            for connection in self._off_board
            if connection.section in self._described
            and connection.section not in self._unreadable
            and connection not in confirmed
        ]
        return missing + problems

    def _matches(self, pin: _Pin) -> list[OffBoardConnection]:
        """The overview's connections that the pin could be."""
        matches = [connection for connection in self._off_board if pin.could_be(connection)]
        if pin.signal and pin.destination:
            # A pin that goes to "Fan, left" isn't also the one that goes to "Fan", if both are listed.
            longest = max((len(match.far_end) for match in matches), default=0)
            matches = [match for match in matches if len(match.far_end) == longest]
        return matches

    def _kind(self, connection: OffBoardConnection) -> str:
        return "board link" if connection in self._board_links else "off-board connection"

    def _off_board_pins(self) -> Iterator[_Pin]:
        for part in filter(is_connector, self._schematic.parts):
            for number, net in part.nets.items():
                sheet = part.section_of(number)
                destination = part.text(f"Pin {number} Destination")
                if not net or not sheet or (net == FLOATING and not destination):
                    continue
                signal = net.signal if net.has_label else ""
                yield _Pin(part, number, sheet, self._section(sheet), signal, destination)

    def _not_in_overview(self, pin: _Pin) -> str:
        to_board = any(goes_to(pin.destination, name) for name in self._other_boards)
        kind = "board link" if to_board else "off-board connection"
        text = f"its {kind} {_connection(pin.signal, pin.destination)} isn't in overview.toml"
        others = [
            f'"{connection.far_end}"'
            for connection in self._off_board
            if connection.far_end and (connection.section, connection.signal) == (pin.section, pin.signal)
        ]
        if others:
            text += (
                f", which has it to {' and '.join(others)}; the pin's destination must be the same, "
                'and can add details after a comma, such as "Fan, wire 1"'
            )
        return text


def _pins(pins: list[str]) -> str:
    return "1 pin" if len(pins) == 1 else f"{len(pins)} pins"


def _connection(signal: str, far_end: str) -> str:
    return f'"{signal}"' + (f' to "{far_end}"' if far_end else "")


def _link(signal: str) -> str:
    return f'section link "{signal}"'


def _pair(one: str, other: str) -> str:
    return f'"{one}" and "{other}"'
