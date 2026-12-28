"""Draws the KiCad schematics of the example and test projects.

Run it after changing a drawing here, then commit the KiCad files it writes:

    uv run python tools/draw_examples.py

It needs KiCad 10's symbol libraries. Set KICAD10_SYMBOL_DIR if they aren't in KiCad's usual folder.
Positions are in millimeters from the top left of the sheet, and wires must meet pins on a 1.27 mm grid.
"""

import copy
import os
import re
import uuid
from collections import Counter
from functools import cache
from pathlib import Path
from typing import Any

REPO = Path(__file__).parent.parent
VERSION = "V1"
DATE = "2026-12-27"
TEXT = 2.0  # The smallest printed text, in millimeters.

Point = tuple[float, float]
Node = list[Any]


class Quoted(str):
    """Text that KiCad's files have in quotes."""


Q = Quoted


# Reading and writing KiCad's file format


def parse(text: str) -> Node:
    stack: list[Node] = [[]]
    for token in re.findall(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+', text):
        if token == "(":
            stack.append([])
        elif token == ")":
            done = stack.pop()
            stack[-1].append(done)
        elif token.startswith('"'):
            stack[-1].append(Q(re.sub(r"\\(.)", lambda found: "\n" if found[1] == "n" else found[1], token[1:-1])))
        else:
            stack[-1].append(token)
    root: Node = stack[0][0]
    return root


def dump(node: Any, depth: int = 0) -> str:
    if isinstance(node, Quoted):
        return '"' + node.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    if not isinstance(node, list):
        return f"{node:g}" if isinstance(node, float) else str(node)
    if not any(isinstance(item, list) for item in node):
        return "(" + " ".join(map(dump, node)) + ")"
    lines = ["("]
    for item in node:
        if isinstance(item, list):
            lines.append("\n" + "\t" * (depth + 1) + dump(item, depth + 1))
        else:
            lines.append((" " if lines[-1] != "(" else "") + dump(item))
    return "".join(lines) + "\n" + "\t" * depth + ")"


def children(node: Node, key: str) -> list[Node]:
    return [item for item in node if isinstance(item, list) and item and item[0] == key]


# KiCad's symbol libraries


def symbol_folder() -> Path:
    if chosen := os.environ.get("KICAD10_SYMBOL_DIR"):
        return Path(chosen)
    for variable, below in (("LOCALAPPDATA", "Programs"), ("PROGRAMFILES", "")):
        folder = Path(os.environ.get(variable, ""), below, "KiCad", "10.0", "share", "kicad", "symbols")
        if folder.is_dir():
            return folder
    raise SystemExit("KiCad 10's symbols weren't found. Set KICAD10_SYMBOL_DIR to their folder.")


@cache
def library(name: str) -> dict[str, Node]:
    text = (symbol_folder() / f"{name}.kicad_sym").read_text(encoding="utf-8")
    return {symbol[1]: symbol for symbol in children(parse(text), "symbol")}


def library_symbol(lib_id: str) -> Node:
    """The symbol as a schematic stores it: complete, even if the library derives it from another."""
    library_name, name = lib_id.split(":")
    symbol = copy.deepcopy(library(library_name)[name])
    if base := children(symbol, "extends"):
        parent = copy.deepcopy(library(library_name)[base[0][1]])
        own = {item[1]: item for item in children(symbol, "property")}
        for index, item in enumerate(parent):
            if isinstance(item, list) and item[0] == "property":
                parent[index] = own.pop(item[1], item)
            elif isinstance(item, list) and item[0] == "symbol":
                item[1] = Q(item[1].replace(parent[1], name, 1))
        symbol = parent + list(own.values())
    symbol[1] = Q(lib_id)
    return symbol


def pin_positions(symbol: Node, unit: int = 1) -> dict[str, Point]:
    """The pins of one unit of the symbol, and those that all its units share."""
    return {
        children(pin, "number")[0][1]: (float(children(pin, "at")[0][1]), float(children(pin, "at")[0][2]))
        for drawing in children(symbol, "symbol")
        if int(drawing[1].split("_")[-2]) in (0, unit)
        for pin in children(drawing, "pin")
    }


# Drawing


def effects(size: float = TEXT, justify: str = "", bold: bool = False) -> Node:
    font: Node = ["font", ["size", size, size]] + ([["bold", "yes"]] if bold else [])
    return ["effects", font] + ([["justify", *justify.split()]] if justify else [])


class Board:
    """One KiCad project: a top sheet, and one sheet for each section."""

    def __init__(self, folder: Path, purpose: str) -> None:
        self.name = folder.name
        self.folder = folder
        self.power_symbols = 0
        self.top = Sheet(self, self.name, "")
        self.top.text((20, 25), purpose)
        self.sheets = [self.top]

    def uid(self, *parts: object) -> Quoted:
        """The same identifier on every run, so that redrawing changes only what is different."""
        return Q(uuid.uuid5(uuid.NAMESPACE_URL, "/".join(["pcb-docs", self.name, *map(str, parts)])))

    def section(self, name: str, at: Point, explanation: str, links: dict[str, tuple[str, str, float]]) -> "Sheet":
        """Adds a section's sheet, and its box on the top sheet.

        Each link has a direction, the side of the box it is on, and its distance from the box's top.
        """
        sheet = Sheet(self, name, f"/{self.uid('sheet', name)}")
        sheet.text((20, 25), explanation)
        self.sheets.append(sheet)
        width, height = 50.8, 30.48
        box: Node = ["sheet", ["at", *at], ["size", width, height], ["stroke", ["width", 0.25], ["type", "solid"]]]
        box += [["fill", ["color", 0, 0, 0, 0]], ["uuid", self.uid("sheet", name)]]
        label = effects(TEXT, "left bottom")
        box.append(["property", Q("Sheetname"), Q(name), ["at", at[0], at[1] - 1, 0], label])
        below = ["at", at[0], at[1] + height + 1, 0]
        box.append(["property", Q("Sheetfile"), Q(sheet.file_name), below, effects(TEXT, "left top")])
        for signal, (direction, side, down) in links.items():
            position = (at[0] + (width if side == "right" else 0), at[1] + down)
            angle = 0 if side == "right" else 180
            pin = ["pin", Q(signal), direction, ["at", *position, angle], ["uuid", self.uid("link", name, signal)]]
            box.append([*pin, effects(TEXT, side)])
        page = Q(len(self.sheets))
        path = ["path", Q(f"/{self.uid('root')}"), ["page", page]]
        box.append(["instances", ["project", Q(self.name), path]])
        self.top.items.append(box)
        return sheet

    def save(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        for sheet in self.sheets:
            (self.folder / sheet.file_name).write_text(dump(sheet.contents()) + "\n", encoding="utf-8", newline="\n")
        project = f'{{\n  "meta": {{\n    "filename": "{self.name}.kicad_pro",\n    "version": 3\n  }}\n}}\n'
        (self.folder / f"{self.name}.kicad_pro").write_text(project, encoding="utf-8", newline="\n")


class Sheet:
    def __init__(self, board: Board, title: str, path: str) -> None:
        self.board = board
        self.title = title
        self.path = path
        self.file_name = re.sub(r"\W+", "-", title.lower()).strip("-") + ".kicad_sch" if path else f"{title}.kicad_sch"
        self.symbols: dict[str, Node] = {}
        self.items: list[Node] = []
        self.segments: list[tuple[Point, Point]] = []
        self.pins: list[Point] = []

    def _uid(self, *parts: object) -> Quoted:
        return self.board.uid(self.title, *parts)

    def text(self, at: Point, text: str, bold: bool = False) -> None:
        self.items.append(
            [
                "text",
                Q(text),
                ["exclude_from_sim", "no"],
                ["at", *at, 0],
                effects(TEXT, "left top", bold),
                ["uuid", self._uid("text", *at)],
            ]
        )

    def part(
        self,
        ref: str,
        lib_id: str,
        value: str,
        at: Point,
        turn: int | str = 0,
        footprint: str = "",
        fields: dict[str, tuple[str, Point, bool]] | None = None,
        ref_at: Point = (3, -1.5),
        value_at: Point = (3, 1.5),
        unit: int = 1,
    ) -> dict[str, Point]:
        """Places a part and returns where its pins are.

        turn is 0, 90, 180 or 270 degrees counterclockwise, or "mirror" to swap left and right. Each field
        has a value, a position relative to the part, and whether its name is shown too.
        """
        symbol = self.symbols.setdefault(lib_id, library_symbol(lib_id))
        power = ref.startswith("#")
        item: Node = ["symbol", ["lib_id", Q(lib_id)], ["at", *at, 0 if turn == "mirror" else turn]]
        if turn == "mirror":
            item.append(["mirror", "y"])
        item += [["unit", unit], ["exclude_from_sim", "no"], ["in_bom", "yes"], ["on_board", "yes"], ["dnp", "no"]]
        item.append(["uuid", self._uid("part", ref, *([unit] if unit > 1 else []))])
        # KiCad turns a field's text with its part, so undo that to keep all text upright and to the right.
        side = "right" if turn in (180, "mirror") else "left"
        angle = 90 if turn in (90, 270) else 0
        shown = {
            "Reference": (ref, ref_at, False),
            "Value": (value, value_at, False),
            **(fields or {}),
        }
        for name, (text, offset, show_name) in shown.items():
            entry = ["property", Q(name), Q(text), ["at", at[0] + offset[0], at[1] + offset[1], angle]]
            entry += [["show_name", "yes" if show_name else "no"]]
            if power and name == "Reference":
                entry.append(["hide", "yes"])
            item.append([*entry, effects(TEXT, side)])
        item.append(["property", Q("Footprint"), Q(footprint), ["at", *at, 0], ["hide", "yes"], effects()])
        pins = {}
        for number, (x, y) in pin_positions(symbol, unit).items():
            if turn == "mirror":
                x = -x
            else:
                for _ in range(int(turn) // 90):
                    x, y = -y, x
            pins[number] = (round(at[0] + x, 2), round(at[1] - y, 2))
            item.append(["pin", Q(number), ["uuid", self._uid("pin", ref, number)]])
        path = Q(f"/{self.board.uid('root')}{self.path}")
        instance = ["path", path, ["reference", Q(ref)], ["unit", unit]]
        item.append(["instances", ["project", Q(self.board.name), instance]])
        self.items.append(item)
        self.pins += pins.values()
        return pins

    def connector(
        self,
        ref: str,
        lib_id: str,
        value: str,
        at: Point,
        footprint: str,
        wiring: dict[int, tuple[str, str, str]],
    ) -> dict[str, Point]:
        """Places a connector with its pins on the right and its wiring in columns on the left.

        wiring has the voltage, wire color and destination of each connected pin.
        """
        symbol = library_symbol(lib_id)
        columns = {"Voltage": -78.0, "Wire Color": -55.0, "Destination": -34.0}
        fields = {
            f"Pin {number} {name}": (text, (x, -pin_positions(symbol)[str(number)][1]), False)
            for number, texts in wiring.items()
            for (name, x), text in zip(columns.items(), texts, strict=True)
        }
        top = min(-y for _, y in pin_positions(symbol).values())
        for name, x in columns.items():
            self.text((at[0] + x, at[1] + top - 6), name.capitalize(), bold=True)
        above = ((-4, top - 9), (-4, top - 6))
        pins_on_left = pin_positions(symbol)["1"][0] < 0
        pins = self.part(ref, lib_id, value, at, "mirror" if pins_on_left else 0, footprint, fields, *above)
        for number, position in pins.items():
            if int(number) not in wiring:
                self.items.append(["no_connect", ["at", *position], ["uuid", self._uid("unused", ref, number)]])
        return pins

    def test_point(self, ref: str, signal: str, at: Point, reading: str, calculated: bool) -> None:
        fields = {
            "Expected Reading": (reading, (3.0, -6.0), True),
            "Calculated": ("yes" if calculated else "no", (3.0, -3.0), True),
        }
        footprint = "TestPoint:TestPoint_THTPad_D2.0mm_Drill1.0mm"
        self.part(ref, "Connector:TestPoint", signal, at, 0, footprint, fields, (3, -12), (3, -9))

    def power(self, name: str, at: Point) -> None:
        """A symbol that joins this point to a power rail or GND on every sheet."""
        self.board.power_symbols += 1
        ref = f"#PWR{self.board.power_symbols:02d}"
        name_at = (-3.0, 5.5) if name == "GND" else (-3.0, -5.5)
        self.part(ref, f"power:{name}", name, at, value_at=name_at)

    def power_flag(self, at: Point) -> None:
        """Tells KiCad's electrical check that power arrives here from off the board."""
        self.board.power_symbols += 1
        self.part(f"#FLG{self.board.power_symbols:02d}", "power:PWR_FLAG", "PWR_FLAG", at, value_at=(-6, -5.5))

    def wire(self, *points: Point) -> None:
        for start, end in zip(points, points[1:], strict=False):
            assert start[0] == end[0] or start[1] == end[1], f"slanted wire on {self.title}: {start} to {end}"
            self.segments.append((start, end))

    def label(self, signal: str, at: Point) -> None:
        justify = effects(TEXT, "left bottom")
        self.items.append(["label", Q(signal), ["at", *at, 0], justify, ["uuid", self._uid("label", signal, *at)]])

    def link(self, signal: str, direction: str, at: Point, side: str) -> None:
        """A section link. side is where its text goes from the end of the wire."""
        angle, justify = (0, "left") if side == "right" else (180, "right")
        entry = ["hierarchical_label", Q(signal), ["shape", direction], ["at", *at, angle], effects(TEXT, justify)]
        self.items.append([*entry, ["uuid", self._uid("link", signal)]])

    def _junctions(self) -> list[Point]:
        ends = Counter(self.pins)
        for start, end in self.segments:
            ends[start] += 1
            ends[end] += 1

        def crossed(point: Point) -> bool:
            return any(
                point not in (a, b)
                and min(a[0], b[0]) <= point[0] <= max(a[0], b[0])
                and min(a[1], b[1]) <= point[1] <= max(a[1], b[1])
                for a, b in self.segments
            )

        return [point for point, count in ends.items() if count > 2 or crossed(point)]

    def contents(self) -> Node:
        board = self.board
        stroke = ["stroke", ["width", 0], ["type", "default"]]
        drawn: Node = [
            ["junction", ["at", *at], ["diameter", 0], ["color", 0, 0, 0, 0], ["uuid", self._uid("junction", *at)]]
            for at in self._junctions()
        ]
        drawn += [
            ["wire", ["pts", ["xy", *start], ["xy", *end]], stroke, ["uuid", self._uid("wire", *start, *end)]]
            for start, end in self.segments
        ]
        title = f"{board.name}: {self.title}" if self.path else board.name
        root = board.uid("root") if not self.path else self._uid("file")
        contents: Node = ["kicad_sch", ["version", 20260306], ["generator", Q("eeschema")]]
        contents += [["generator_version", Q("10.0")], ["uuid", root], ["paper", Q("USLetter")]]
        contents.append(["title_block", ["title", Q(title)], ["date", Q(DATE)], ["rev", Q(VERSION)]])
        contents += [["lib_symbols", *self.symbols.values()], *drawn, *self.items]
        if not self.path:
            contents.append(["sheet_instances", ["path", Q("/"), ["page", Q("1")]]])
        contents.append(["embedded_fonts", "no"])
        return contents


# The boards

RESISTOR = "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal"
FUSE = "Fuse:Fuseholder_Cylinder-5x20mm_Stelvio-Kontek_PTF78_Horizontal_Open"
CABLE = "cable's own"


def terminal(pins: int) -> str:
    return f"TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-{pins}-5.08_1x{pins:02d}_P5.08mm_Horizontal"


def header(pins: int) -> str:
    return f"Connector_PinHeader_2.54mm:PinHeader_1x{pins:02d}_P2.54mm_Vertical"


def cupboard_light() -> Board:
    """The correct single-board example."""
    board = Board(
        REPO / "examples/cupboard-light/hardware/cupboard-light",
        "Lights a cupboard while its door is open.\n+12V and GND go to every section and aren't drawn here.\n"
        "An example for pcb-docs, not a proven design: check every part's datasheet before building it.",
    )

    power = board.section(
        "Power input",
        (30.48, 60.96),
        "Fuses the 12 V input. F1 protects the wiring if anything on the board or in the light shorts.\n"
        "WARNING: J1 has no protection against swapped wires. Check its polarity before connecting it.",
        {},
    )
    supply = {1: ("12 V DC", CABLE, "12 V DC supply +"), 2: ("0 V", CABLE, "12 V DC supply -")}
    j1 = power.connector("J1", "Connector:Screw_Terminal_01x02", "12 V IN", (101.6, 76.2), terminal(2), supply)
    f1 = power.part("F1", "Device:Fuse", "0.8 A glass", (137.16, 76.2), 90, FUSE, None, (9, -6), (9, -3.5))
    left, right = sorted(f1.values())
    power.wire(j1["1"], left)
    power.label("12V_IN", (111.76, 76.2))
    power.wire(right, (157.48, 76.2), (177.8, 76.2), (203.2, 76.2))
    power.power("+12V", (157.48, 76.2))
    power.power_flag((177.8, 76.2))
    power.test_point("TP1", "+12V", (203.2, 76.2), "12 V DC", calculated=False)
    power.wire(j1["2"], (111.76, 78.74), (111.76, 109.22), (157.48, 109.22), (177.8, 109.22), (203.2, 109.22))
    power.power("GND", (111.76, 109.22))
    power.power_flag((177.8, 109.22))
    power.test_point("TP2", "GND", (203.2, 109.22), "0 V", calculated=False)

    sensor = board.section(
        "Door sensor",
        (106.68, 60.96),
        "R1 pulls DOOR_OPEN high while the door is open. The closed door's magnet closes the reed switch,\n"
        "which pulls it to GND. The switch is inside this board's enclosure, beside the door.",
        {"DOOR_OPEN": ("output", "right", 15.24)},
    )
    reed = {1: ("6 V DC", "white", "Reed switch, wire 1"), 2: ("0 V", "black", "Reed switch, wire 2")}
    j2 = sensor.connector("J2", "Connector:Conn_01x03_Pin", "REED SWITCH", (101.6, 91.44), header(3), reed)
    node = (137.16, j2["1"][1])
    r1 = sensor.part("R1", "Device:R", "10k", (137.16, 76.2), 0, RESISTOR)
    sensor.wire(j2["1"], node, (177.8, node[1]), (213.36, node[1]))
    sensor.wire(r1["2"], node)
    sensor.power("+12V", r1["1"])
    sensor.wire(j2["2"], (116.84, j2["2"][1]), (116.84, 109.22))
    sensor.power("GND", (116.84, 109.22))
    sensor.test_point("TP3", "DOOR_OPEN", (165.1, node[1]), "6 V DC door open, 0 V door closed", calculated=True)
    sensor.link("DOOR_OPEN", "output", (213.36, node[1]), "right")
    sensor.text((213.36, node[1] + 3), "to Light driver")

    driver = board.section(
        "Light driver",
        (182.88, 60.96),
        "Q1 connects the light to GND while DOOR_OPEN is high. R2 and the Door sensor's R1 halve 12 V, so its\n"
        "gate gets 6 V. R2 also holds Q1 off when DOOR_OPEN isn't driven.",
        {"DOOR_OPEN": ("input", "left", 15.24)},
    )
    light = {1: ("12 V DC", CABLE, "LED strip +"), 2: ("0 to 12 V DC", CABLE, "LED strip -")}
    j3 = driver.connector("J3", "Connector:Screw_Terminal_01x02", "LIGHT 0.5 A MAX", (101.6, 60.96), terminal(2), light)
    driver.wire(j3["1"], (134.62, j3["1"][1]))
    driver.power("+12V", (134.62, j3["1"][1]))
    fet = "Package_TO_SOT_THT:TO-220-3_Vertical"
    q1 = driver.part("Q1", "Transistor_FET:IRLZ44N", "IRLZ44N", (200.66, 99.06), 0, fet, None, (10, -1.5), (10, 1.5))
    driver.wire(j3["2"], (q1["2"][0], j3["2"][1]), q1["2"])
    driver.label("LIGHT-", (142.24, j3["2"][1]))
    driver.power("GND", (q1["3"][0], 124.46))
    driver.wire(q1["3"], (q1["3"][0], 124.46))
    driver.link("DOOR_OPEN", "input", (81.28, 99.06), "left")
    driver.text((60.96, 102), "from Door sensor")
    gate = (132.08, 99.06)
    driver.wire((81.28, 99.06), gate, q1["1"])
    r2 = driver.part("R2", "Device:R", "10k", (132.08, 111.76), 0, RESISTOR)
    driver.wire(gate, r2["1"])
    driver.wire(r2["2"], (132.08, 124.46))
    driver.power("GND", (132.08, 124.46))

    board.top.wire((157.48, 76.2), (182.88, 76.2))
    board.top.label("DOOR_OPEN", (160.02, 76.2))
    return board


def desk() -> Board:
    """The board with the button in the correct two-board example."""
    board = Board(
        REPO / "examples/desk-bell/hardware/desk",
        "The button at the front desk. It gets its power from the buzzer board.\n"
        "+12V and GND go to every section and aren't drawn here.\n"
        "An example for pcb-docs, not a proven design: check every part's datasheet before building it.",
    )

    explanation = (
        "SW1 connects PRESSED to +12V while it is held down. The buzzer board pulls PRESSED low otherwise.\n"
        "WARNING: J1 has no protection against swapped wires. Check them against the buzzer board's J2 before connecting power."
    )
    button = board.section("Button", (30.48, 60.96), explanation, {"PRESSED": ("output", "right", 15.24)})
    cable = {
        1: ("12 V DC", "red", "buzzer, J2 pin 1"),
        2: ("0 to 12 V DC", "white", "buzzer, J2 pin 2"),
        3: ("0 V", "black", "buzzer, J2 pin 3"),
    }
    j1 = button.connector("J1", "Connector:Screw_Terminal_01x03", "TO BUZZER", (101.6, 71.12), terminal(3), cable)
    supply = j1["1"][1]
    button.wire(j1["1"], (124.46, supply), (144.78, supply), (165.1, supply))
    button.power("+12V", (124.46, supply))
    button.power_flag((144.78, supply))
    button.test_point("TP1", "+12V", (165.1, supply), "12 V DC", calculated=False)
    button.wire(j1["2"], (116.84, j1["2"][1]), (116.84, 121.92), (170.18, 121.92), (170.18, 106.68))
    switch = "Button_Switch_THT:SW_PUSH_6mm"
    sw1 = button.part("SW1", "Switch:SW_Push", "PRESS", (152.4, 106.68), 0, switch, None, (-4, -8), (-4, -5.5))
    button.power("+12V", (137.16, 106.68))
    button.wire((137.16, 106.68), sw1["1"])
    button.wire(sw1["2"], (170.18, 106.68), (177.8, 106.68), (236.22, 106.68))
    button.test_point("TP2", "PRESSED", (177.8, 106.68), "12 V DC pressed, 0 V released", calculated=True)
    button.link("PRESSED", "output", (236.22, 106.68), "right")
    button.text((226.06, 109.68), "to Press light")
    button.wire(j1["3"], (111.76, j1["3"][1]), (111.76, 142.24), (137.16, 142.24), (165.1, 142.24))
    button.power("GND", (111.76, 142.24))
    button.power_flag((137.16, 142.24))
    button.test_point("TP3", "GND", (165.1, 142.24), "0 V", calculated=False)

    explanation = "D1 is lit while the button is held down. R1 sets its current to about 10 mA."
    light = board.section("Press light", (106.68, 60.96), explanation, {"PRESSED": ("input", "left", 15.24)})
    r1 = light.part("R1", "Device:R", "1k", (132.08, 88.9), 0, RESISTOR)
    led = "LED_THT:LED_D5.0mm"
    d1 = light.part("D1", "Device:LED", "green", (132.08, 104.14), 90, led, None, (12, -1.5), (12, 1.5))
    light.link("PRESSED", "input", (81.28, 76.2), "left")
    light.text((60.96, 79.2), "from Button")
    light.wire((81.28, 76.2), (132.08, 76.2), r1["1"])
    light.wire(r1["2"], d1["2"])
    light.wire(d1["1"], (132.08, 116.84))
    light.power("GND", (132.08, 116.84))

    board.top.wire((81.28, 76.2), (106.68, 76.2))
    board.top.label("PRESSED", (83.82, 76.2))
    return board


def buzzer() -> Board:
    """The board with the buzzer in the correct two-board example."""
    board = Board(
        REPO / "examples/desk-bell/hardware/buzzer",
        "Sounds a buzzer in the back room while the button on the desk board is held down.\n"
        "+12V and GND go to every section and aren't drawn here.\n"
        "An example for pcb-docs, not a proven design: check every part's datasheet before building it.",
    )

    power = board.section(
        "Power input",
        (30.48, 60.96),
        "Fuses the 12 V input. F1 protects the wiring if anything on either board or in the cable shorts.\n"
        "WARNING: J1 has no protection against swapped wires. Check its polarity before connecting it.",
        {},
    )
    supply = {1: ("12 V DC", CABLE, "12 V DC supply +"), 2: ("0 V", CABLE, "12 V DC supply -")}
    j1 = power.connector("J1", "Connector:Screw_Terminal_01x02", "12 V IN", (101.6, 76.2), terminal(2), supply)
    f1 = power.part("F1", "Device:Fuse", "0.1 A glass", (137.16, 76.2), 90, FUSE, None, (9, -6), (9, -3.5))
    left, right = sorted(f1.values())
    power.wire(j1["1"], left)
    power.label("12V_IN", (111.76, 76.2))
    power.wire(right, (157.48, 76.2), (177.8, 76.2), (203.2, 76.2))
    power.power("+12V", (157.48, 76.2))
    power.power_flag((177.8, 76.2))
    power.test_point("TP1", "+12V", (203.2, 76.2), "12 V DC", calculated=False)
    power.wire(j1["2"], (111.76, 78.74), (111.76, 109.22), (157.48, 109.22), (177.8, 109.22), (203.2, 109.22))
    power.power("GND", (111.76, 109.22))
    power.power_flag((177.8, 109.22))
    power.test_point("TP2", "GND", (203.2, 109.22), "0 V", calculated=False)

    driver = board.section(
        "Buzzer driver",
        (106.68, 60.96),
        "Q1 connects the buzzer to GND while PRESSED is high. R1 and R2 halve 12 V, so its gate gets 6 V.\n"
        "R2 also holds Q1 off when the button is released or the desk board isn't connected.\n"
        "WARNING: J2 has no protection against swapped wires. Check them against the desk board's J1 before connecting power.",
        {},
    )
    cable = {
        1: ("12 V DC", "red", "desk, J1 pin 1"),
        2: ("0 to 12 V DC", "white", "desk, J1 pin 2"),
        3: ("0 V", "black", "desk, J1 pin 3"),
    }
    j2 = driver.connector("J2", "Connector:Screw_Terminal_01x03", "TO DESK", (101.6, 71.12), terminal(3), cable)
    driver.wire(j2["1"], (124.46, j2["1"][1]))
    driver.power("+12V", (124.46, j2["1"][1]))
    driver.wire(j2["3"], (111.76, j2["3"][1]), (111.76, 134.62))
    driver.power("GND", (111.76, 134.62))
    gate = 106.68
    r1 = driver.part("R1", "Device:R", "10k", (139.7, gate), 90, RESISTOR, None, (3, -5), (3, -2.5))
    left, right = sorted(r1.values())
    driver.wire(j2["2"], (116.84, j2["2"][1]), (116.84, gate), left)
    driver.label("PRESSED", (119.38, gate))
    q1 = driver.part(
        "Q1", "Transistor_FET:2N7000", "2N7000", (238.76, gate), 0, "Package_TO_SOT_THT:TO-92_Inline",
        None, (8, -1.5), (8, 1.5),
    )
    driver.wire(right, (154.94, gate), (157.48, gate), q1["2"])
    r2 = driver.part("R2", "Device:R", "10k", (154.94, 119.38), 0, RESISTOR)
    driver.wire((154.94, gate), r2["1"])
    driver.wire(r2["2"], (154.94, 134.62))
    driver.power("GND", (154.94, 134.62))
    driver.test_point("TP3", "GATE", (157.48, gate), "6 V DC pressed, 0 V released", calculated=True)
    drain = q1["3"][0]
    beeper = "Buzzer_Beeper:Buzzer_12x9.5RM7.6"
    bz1 = driver.part("BZ1", "Device:Buzzer", "12 V", (drain + 2.54, 78.74), 0, beeper, None, (6, -1.5), (6, 1.5))
    driver.power("+12V", (drain, 68.58))
    driver.wire((drain, 68.58), bz1["1"])
    driver.wire(bz1["2"], q1["3"])
    driver.wire(q1["1"], (drain, 134.62))
    driver.power("GND", (drain, 134.62))
    return board


def many_pins() -> Board:
    """A test project whose connector and pin numbers would be out of order if sorted as text."""
    board = Board(REPO / "tests/projects/many-pins/hardware/many-pins", "Joins a panel's cable to a lamp's.")
    joint = board.section("Joint", (30.48, 60.96), "Carries four signals straight across.", {})
    signals = {1: "LAMP_A", 2: "LAMP_B", 3: "LAMP_C", 4: "LAMP_D"}
    ends = {1: 1, 2: 2, 3: 10, 4: 11}
    lamp = {pin: ("12 V DC", "blue", f"Lamps, wire {pin}") for pin in signals}
    j10 = joint.connector("J10", "Connector:Conn_01x04_Pin", "LAMPS", (101.6, 60.96), header(4), lamp)
    panel = {ends[pin]: ("12 V DC", "green", f"Panel, terminal {pin}") for pin in signals}
    j2 = joint.connector("J2", "Connector:Conn_01x12_Pin", "PANEL", (101.6, 104.14), header(12), panel)
    for pin, signal in signals.items():
        start, end = j10[str(pin)], j2[str(ends[pin])]
        across = 160.02 - 5.08 * pin
        joint.wire(start, (across, start[1]), (across, end[1]), end)
        joint.label(signal, (111.76, start[1]))
    return board


def lamp(project: str, power_light: bool = False, continued: bool = False, shared_part: bool = False) -> Board:
    """A test project's board, on which a button lights a lamp.

    It can have a section that lights an LED, a second sheet for the lamp driver, or a part with one half in
    each of two sections.
    """
    board = Board(REPO / f"tests/projects/{project}/hardware/{project}", "Lights a lamp while a button is held down.")

    power = board.section("Power input", (20.32, 60.96), "Takes in 12 V from a fused supply.", {})
    supply = {1: ("12 V DC", CABLE, "12 V DC supply +"), 2: ("0 V", CABLE, "12 V DC supply -")}
    j1 = power.connector("J1", "Connector:Conn_01x02_Pin", "12 V IN", (101.6, 76.2), header(2), supply)
    power.wire(j1["1"], (137.16, j1["1"][1]), (157.48, j1["1"][1]))
    power.power("+12V", (137.16, j1["1"][1]))
    power.power_flag((157.48, j1["1"][1]))
    power.wire(j1["2"], (116.84, j1["2"][1]), (116.84, 109.22), (157.48, 109.22))
    power.power("GND", (116.84, 109.22))
    power.power_flag((157.48, 109.22))

    link = {"BUTTON": ("output", "right", 15.24)}
    button = board.section("Button input", (96.52, 60.96), "R1 holds BUTTON low until the button is pressed.", link)
    wires = {1: ("12 V DC", "red", "Button, wire 1"), 2: ("0 to 12 V DC", "white", "Button, wire 2")}
    j2 = button.connector("J2", "Connector:Conn_01x02_Pin", "BUTTON", (101.6, 76.2), header(2), wires)
    button.wire(j2["1"], (137.16, j2["1"][1]))
    button.power("+12V", (137.16, j2["1"][1]))
    node = (116.84, 99.06)
    r1 = button.part("R1", "Device:R", "10k", (116.84, 111.76), 0, RESISTOR)
    button.wire(j2["2"], (116.84, j2["2"][1]), node, r1["1"])
    button.wire(r1["2"], (116.84, 124.46))
    button.power("GND", (116.84, 124.46))
    if shared_part:
        button.label("PRESSED", (121.92, node[1]))
        supplies = button.part("U1", "Amplifier_Operational:LM358", "LM358", (195.58, 71.12), unit=3)
        button.power("+12V", supplies["8"])
        button.power("GND", supplies["4"])
    end = buffer(button, 1, node) if shared_part else node
    button.wire(end, (213.36, end[1]))
    button.link("BUTTON", "output", (213.36, end[1]), "right")

    link = {"BUTTON": ("input", "left", 15.24)}
    if continued:
        link["GATE"] = ("output", "right", 22.86)
    driver = board.section("Lamp driver", (172.72, 60.96), "Q1 connects the lamp to GND while BUTTON is high.", link)
    start = (81.28, 99.06)
    driver.link("BUTTON", "input", start, "left")
    if continued:
        r2 = driver.part("R2", "Device:R", "100", (152.4, 99.06), 90, RESISTOR, None, (-3, -5), (-3, -2.5))
        left, right = sorted(r2.values())
        driver.wire(start, left)
        driver.wire(right, (213.36, 99.06))
        driver.link("GATE", "output", (213.36, 99.06), "right")
        link = {"GATE": ("input", "left", 15.24)}
        driver = board.section("Lamp driver (2)", (172.72, 121.92), "The rest of the lamp driver.", link)
        driver.link("GATE", "input", start, "left")
    gate = buffer(driver, 2, start) if shared_part else start
    if shared_part:
        driver.label("GATE", (gate[0] + 5.08, gate[1]))
    lamp_wires = {1: ("12 V DC", CABLE, "Lamp +"), 2: ("0 to 12 V DC", CABLE, "Lamp -")}
    j3 = driver.connector("J3", "Connector:Conn_01x02_Pin", "LAMP", (101.6, 60.96), header(2), lamp_wires)
    driver.wire(j3["1"], (137.16, j3["1"][1]))
    driver.power("+12V", (137.16, j3["1"][1]))
    fet = "Package_TO_SOT_THT:TO-220-3_Vertical"
    q1 = driver.part("Q1", "Transistor_FET:IRLZ44N", "IRLZ44N", (200.66, gate[1]), 0, fet, None, (10, -1.5), (10, 1.5))
    driver.wire(gate, q1["1"])
    driver.wire(j3["2"], (q1["2"][0], j3["2"][1]), q1["2"])
    driver.label("LAMP-", (142.24, j3["2"][1]))
    driver.wire(q1["3"], (q1["3"][0], 124.46))
    driver.power("GND", (q1["3"][0], 124.46))

    if power_light:
        light = board.section("Power light", (20.32, 121.92), "D1 is lit while the board has power.", {})
        r3 = light.part("R3", "Device:R", "1k", (101.6, 76.2), 0, RESISTOR)
        led = "LED_THT:LED_D5.0mm"
        d1 = light.part("D1", "Device:LED", "green", (101.6, 91.44), 90, led, None, (12, -1.5), (12, 1.5))
        light.power("+12V", r3["1"])
        light.wire(r3["2"], d1["2"])
        light.power("GND", d1["1"])

    board.top.wire((147.32, 76.2), (172.72, 76.2))
    board.top.label("BUTTON", (149.86, 76.2))
    if continued:
        across = ((233.68, 83.82), (233.68, 114.3), (165.1, 114.3), (165.1, 137.16))
        board.top.wire((223.52, 83.82), *across, (172.72, 137.16))
        board.top.label("GATE", (180.34, 114.3))
    return board


def buffer(sheet: Sheet, unit: int, start: Point) -> Point:
    """Draws half of U1 as a buffer with its input at start, and returns where its output is."""
    at = (157.48, start[1] + 2.54)
    above: tuple[Point, Point] = ((0, -11), (0, -8.5))
    u1 = sheet.part("U1", "Amplifier_Operational:LM358", "LM358", at, 0, "", None, *above, unit=unit)
    plus, minus, output = (u1[pin] for pin in (("3", "2", "1") if unit == 1 else ("5", "6", "7")))
    sheet.wire(start, plus)
    below = start[1] + 12.7
    sheet.wire(minus, (minus[0], below), (output[0], below), output)
    return output


if __name__ == "__main__":
    lamps = (
        lamp("section-not-drawn"),
        lamp("section-not-in-overview", power_light=True),
        lamp("link-not-drawn"),
        lamp("link-not-in-overview"),
        lamp("off-board-not-drawn"),
        lamp("off-board-not-in-overview"),
        lamp("continued-section", continued=True),
        lamp("shared-part", shared_part=True),
    )
    for drawn in (cupboard_light(), desk(), buzzer(), many_pins(), *lamps):
        drawn.save()
        print(f"Drew {drawn.folder.relative_to(REPO)}")
