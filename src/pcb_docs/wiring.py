"""Makes the wiring table from the schematics."""

import re
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date

from pcb_docs.kicad import FLOATING, Net, Part
from pcb_docs.model import Board, Problem

# Each connector symbol has one field for each of these facts about each connected pin, such as "Pin 1 Wire Color".
FACTS = ("Voltage", "Wire Color", "Destination")
PIN_FIELD = re.compile(rf"Pin (\S+) (?:{'|'.join(FACTS)})")

HEADING = ("Connector", "Pin", "Signal", "Voltage", "Wire color", "Destination")


@dataclass(frozen=True)
class Row:
    connector: str
    pin: str
    signal: str  # Empty for an unused pin.
    voltage: str
    color: str
    destination: str


def read_wiring(parts: Iterable[Part]) -> tuple[list[Row], list[Problem]]:
    """Reads every connector pin's wiring, and lists each fact that is missing or can't be right."""
    rows: list[Row] = []
    problems: list[Problem] = []
    connectors = sorted(filter(_is_connector, parts), key=lambda part: _numeric_order(part.ref))
    nets = {net for part in connectors for net in part.nets.values() if net}
    uses = Counter(net.signal for net in nets)  # Different sheets can use the same label for different nets.
    for part in connectors:
        connector = f"connector {part.ref}" if part.section else f"top sheet, connector {part.ref}"
        for name in part.fields:
            field = PIN_FIELD.fullmatch(name)
            if field and field[1] not in part.nets:
                problems.append(Problem(f'has a field "{name}" but no pin {field[1]}', part.section, connector))
        for pin in sorted(part.nets, key=_numeric_order):
            net = part.nets[pin]
            facts = {fact: _fact(part, pin, fact) for fact in FACTS}
            signal = "" if net is None else net.signal if uses[net.signal] == 1 else net.full_name
            rows.append(Row(part.ref, pin, signal, *facts.values()))
            problems += [Problem(text, part.section, f"{connector}, pin {pin}") for text in _mistakes(pin, net, facts)]
    return rows, problems


def _fact(part: Part, pin: str, fact: str) -> str:
    text = " ".join(part.fields.get(f"Pin {pin} {fact}", "").split())
    return "" if text == "~" else text  # KiCad's own mark for an empty field.


def _mistakes(pin: str, net: Net | None, facts: dict[str, str]) -> Iterator[str]:
    if net == FLOATING:
        yield "isn't connected to anything; connect it, or put a no-connect flag on it if it is unused"
        return
    if net is None:
        filled = [f'"Pin {pin} {fact}"' for fact, text in facts.items() if text]
        if filled:
            yield f"isn't connected to anything, but {' and '.join(filled)} is filled in"
        return
    if net.signal.startswith("Net-("):  # KiCad makes up such a name for a net that has none.
        yield "its signal has no name; add a net label"
    for fact, text in facts.items():
        if not text:
            yield f'has no {fact.lower()}; fill in the field "Pin {pin} {fact}"'


def _is_connector(part: Part) -> bool:
    """Accepts any sign of a connector, because one that is overlooked would be missing without notice."""
    if part.symbol.startswith("TestPoint"):  # KiCad keeps these among its connectors.
        return False
    return (
        re.match(r"(?:J|P|X|CN|CON|TB)\d", part.ref) is not None
        or part.library.startswith("Connector")
        or any(PIN_FIELD.fullmatch(name) for name in part.fields)
    )


def _numeric_order(name: str) -> list[tuple[bool, int, str]]:
    """Sorts numbers inside names by value, so that J2 comes before J10."""
    pieces = re.findall(r"[0-9]+|[^0-9]+", name)
    return [(False, int(piece), "") if piece[0] in "0123456789" else (True, 0, piece) for piece in pieces]


def render(project: str, wiring: list[tuple[Board, list[Row]]], built: date) -> str:
    lines = [
        f"# Wiring table: {project}",
        "",
        f"Made from the schematic by pcb-docs on {built}. To change it, change the schematic and build again.",
    ]
    for board, rows in wiring:
        lines += ["", f"## Board: {board.name} {board.version}", ""]
        if not rows:
            lines.append("This board has no connectors.")
            continue
        lines += [_line(HEADING), "|" + "---|" * len(HEADING)]
        for row in rows:
            if row.signal:
                facts = (row.signal, row.voltage, row.color, row.destination)
            else:
                facts = ("unused", "–", "–", "–")
            lines.append(_line((row.connector, row.pin, *facts)))
    return "\n".join(lines) + "\n"


def _line(cells: Iterable[str]) -> str:
    return "| " + " | ".join(re.sub(r"([\\|*<`~\[\]])", r"\\\1", cell) for cell in cells) + " |"
