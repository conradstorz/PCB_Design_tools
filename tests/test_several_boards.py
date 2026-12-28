"""Runs pcb-docs on projects with several boards. The tests of drawn boards use the real KiCad."""

import re
import uuid
from pathlib import Path

import pytest
from command import (
    EXAMPLES,
    PdfPages,
    copy_project,
    edit_overview,
    edit_sheet,
    needs_kicad,
    pcb_docs,
    rejected,
    replace_once,
    snapshot,
    squash,
)


@pytest.fixture
def fan(tmp_path: Path) -> Path:
    """A project with a controller and a display, neither drawn yet."""
    project = copy_project(EXAMPLES / "workshop-fan", tmp_path)
    boards = '[[board]]\nname = "display"\nversion = "V2"\nschematic = "display/display.kicad_sch"\ndrawn = false\n'
    section = '[[section]]\nname = "Readout"\nboard = "display"\ndoes = "Shows the temperature."\n'
    links = "".join(
        f'[[board_link]]\nsignal = "{signal}"\nfrom = "Controller"\nto = "Readout"\nvoltage = "{voltage}"\n'
        for signal, voltage in (("SHOW", "3.3 V DC"), ("GND", "0 V"))
    )
    first = '[[section]]\nname = "Power supply"\n'
    edit_overview(project, first, boards + section + links + first)
    return project


def overview_text(project: Path) -> str:
    result = pcb_docs(project)
    assert result.returncode == 0, result.stderr
    (path,) = (project / "hardware").glob("*-overview.pdf")
    return "".join(PdfPages(path).pages)


def test_overview_shows_each_connection_between_boards_on_both_boards(fan: Path) -> None:
    _, controller, display = overview_text(fan).split(squash("(not drawn yet)"))

    assert squash("Board: display Readout SHOW (3.3 V DC) GND (0 V)") in controller
    assert squash("Board: fan-controller Controller SHOW (3.3 V DC) GND (0 V)") in display


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        pytest.param(
            '[[link]]\nsignal = "FAN_ON"\nfrom = "Controller"\nto = "Fan driver"',
            '[[link]]\nsignal = "FAN_ON"\nfrom = "Controller"\nto = "Readout"',
            ['section link 2 "FAN_ON"', '"fan-controller" and "display"', "as a [[board_link]]"],
            id="section link between boards",
        ),
        pytest.param(
            'signal = "SHOW"\nfrom = "Controller"\nto = "Readout"',
            'signal = "SHOW"\nfrom = "Controller"\nto = "Fan driver"',
            ['board link 1 "SHOW"', 'same board, "fan-controller"', "as a [[link]]"],
            id="board link on one board",
        ),
        pytest.param(
            'signal = "SHOW"\nfrom = "Controller"\nto = "Readout"',
            'signal = "SHOW"\nfrom = "Controller"\nto = "Controller"',
            ['board link 1 "SHOW"', "itself"],
            id="board link to itself",
        ),
        pytest.param(
            'signal = "SHOW"\nfrom = "Controller"\nto = "Readout"',
            'signal = "SHOW"\nfrom = "Controller"\nto = "Redout"',
            ['board link 1 "SHOW"', 'unknown section, "Redout"'],
            id="unknown section",
        ),
        pytest.param(
            'signal = "GND"\nfrom = "Controller"',
            'signal = "SHOW"\nfrom = "Controller"',
            ['board link "SHOW" from "Controller" to "Readout": listed more than once'],
            id="duplicate",
        ),
        pytest.param(
            'signal = "FAN-"\nto = "Fan"',
            'signal = "FAN-"\nto = "display, J1"',
            ['"FAN-"', 'another board of this project, "display"', "as a [[board_link]]"],
            id="off-board connection to another board",
        ),
        pytest.param(
            'signal = "FAN-"\nto = "Fan"',
            'signal = "FAN-"\nto = "Display"',
            ['"FAN-"', 'another board of this project, "display"', "as a [[board_link]]"],
            id="off-board connection to another board in other capitals",
        ),
        pytest.param('"SHOW"', '"' + "S" * 40 + '"', ["board link", "S" * 40, "too long"], id="name too long"),
    ],
)
def test_connection_mistakes_are_named_once(fan: Path, old: str, new: str, expected: list[str]) -> None:
    edit_overview(fan, old, new)

    messages = rejected(fan)

    for text in expected:
        assert text in messages
    assert "1 problem found" in messages


def test_connections_between_two_undrawn_boards_are_said_to_be_unchecked(fan: Path) -> None:
    result = pcb_docs(fan)

    assert 'Board links between "fan-controller" and "display" were not checked: ' in result.stdout
    assert "neither board is drawn yet" in result.stdout


@pytest.fixture
def bell(tmp_path: Path) -> Path:
    """The correct project with two drawn boards."""
    return copy_project(EXAMPLES / "desk-bell", tmp_path)


def undraw(project: Path, board: str) -> None:
    for file in (project / "hardware" / board).iterdir():
        file.unlink()
    schematic = f'schematic = "{board}/{board}.kicad_sch"\n'
    edit_overview(project, schematic, schematic + "drawn = false\n")


def wiring_lines(project: Path) -> list[str]:
    (path,) = (project / "hardware").glob("*-wiring.md")
    return path.read_text(encoding="utf-8").splitlines()


DESK_ROWS = [
    "| desk | J1 | 1 | +12V | 12 V DC | red | buzzer, J2 pin 1 |",
    "| desk | J1 | 2 | PRESSED | 0 to 12 V DC | white | buzzer, J2 pin 2 |",
    "| desk | J1 | 3 | GND | 0 V | black | buzzer, J2 pin 3 |",
]
BUZZER_ROWS = [
    "| buzzer | J1 | 1 | 12V_IN | 12 V DC | cable's own | 12 V DC supply + |",
    "| buzzer | J1 | 2 | GND | 0 V | cable's own | 12 V DC supply - |",
    "| buzzer | J2 | 1 | +12V | 12 V DC | red | desk, J1 pin 1 |",
    "| buzzer | J2 | 2 | PRESSED | 0 to 12 V DC | white | desk, J1 pin 2 |",
    "| buzzer | J2 | 3 | GND | 0 V | black | desk, J1 pin 3 |",
]


@needs_kicad
def test_one_build_makes_every_document_for_both_boards(bell: Path) -> None:
    before = snapshot(bell)

    text = overview_text(bell)

    hardware = bell / "hardware"
    assert snapshot(bell).keys() - before.keys() == {
        hardware / "desk-bell-overview.pdf",
        hardware / "desk-bell-wiring.md",
        hardware / "desk" / "desk-schematic.pdf",
        hardware / "buzzer" / "buzzer-schematic.pdf",
    }
    for name in ("Board: desk V1", "Button", "Press light", "Board: buzzer V1", "Power input", "Buzzer driver"):
        assert squash(name) in text
    for board, sections in (("desk", ("Button", "Press light")), ("buzzer", ("Power input", "Buzzer driver"))):
        _, *pages = PdfPages(hardware / board / f"{board}-schematic.pdf").pages
        for section, page in zip(sections, pages, strict=True):
            assert squash(f"Title: {board}: {section}") in page
    assert [line for line in wiring_lines(bell) if "| J" in line] == DESK_ROWS + BUZZER_ROWS


@needs_kicad
@pytest.mark.parametrize(
    ("board", "sheet", "section", "connector", "other"),
    [("desk", "button", "Button", "J1", "buzzer"), ("buzzer", "buzzer-driver", "Buzzer driver", "J2", "desk")],
)
def test_board_link_missing_from_either_schematic_is_rejected(
    bell: Path, board: str, sheet: str, section: str, connector: str, other: str
) -> None:
    assert pcb_docs(bell).returncode == 0  # The failed build must leave these outputs as they are.
    old = f'"Pin 2 Destination" "{other}, '
    edit_sheet(bell, sheet, old, '"Pin 2 Destination" "Spare, ', board)

    messages = rejected(bell)

    place = f'Problem: board "{board}", section "{section}"'
    missing = "is in overview.toml, but no connector in the section has it"
    assert f'{place}, board link "PRESSED" to "{other}": {missing}' in messages
    assert f'{place}, connector {connector}, pin 2: its off-board connection "PRESSED" to "Spare, ' in messages
    assert "2 problems found" in messages


@needs_kicad
def test_board_link_missing_from_the_overview_is_rejected_on_both_boards(bell: Path) -> None:
    link = '[[board_link]]\nsignal = "PRESSED"\nfrom = "Button"\nto = "Buzzer driver"\nvoltage = "0 to 12 V DC"\n'
    edit_overview(bell, link, "")

    messages = rejected(bell)

    for place, destination in (
        ('board "desk", section "Button", connector J1, pin 2', "buzzer, J2 pin 2"),
        ('board "buzzer", section "Buzzer driver", connector J2, pin 2', "desk, J1 pin 2"),
    ):
        assert f'{place}: its board link "PRESSED" to "{destination}" isn\'t in overview.toml' in messages
    assert "2 problems found" in messages


@needs_kicad
@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('"PRESSED"\nfrom = "Button"\nto = "Buzzer driver"', '"PRESSED"\nfrom = "Button"\nto = "Buzzer drivr"'),
        ('"PRESSED"\nfrom = "Button"\nto = "Buzzer driver"', '"PRESSED"\nfrom = "Buton"\nto = "Buzzer driver"'),
        ('[[board_link]]\nsignal = "GND"', '[[link]]\nsignal = "GND"'),
    ],
)
def test_damaged_board_link_is_reported_once(bell: Path, old: str, new: str) -> None:
    edit_overview(bell, old, new)

    assert "1 problem found" in rejected(bell)


@needs_kicad
@pytest.mark.parametrize(
    ("drawn", "undrawn", "rows"), [("desk", "buzzer", DESK_ROWS), ("buzzer", "desk", BUZZER_ROWS)]
)
def test_one_board_can_be_drawn_before_the_other(
    bell: Path, drawn: str, undrawn: str, rows: list[str]
) -> None:
    undraw(bell, undrawn)

    result = pcb_docs(bell)

    assert result.returncode == 0, result.stderr
    assert f'Board "{drawn}": the overview and the schematic agree.' in result.stdout
    assert f'Board "{undrawn}" is marked as not drawn yet: agreement check skipped' in result.stdout
    assert f'Board links between "desk" and "buzzer" were checked only on "{drawn}"' in result.stdout
    assert [path.name for path in (bell / "hardware").glob("*/*.pdf")] == [f"{drawn}-schematic.pdf"]
    lines = wiring_lines(bell)
    assert [line for line in lines if "| J" in line] == rows
    assert f"## Board: {undrawn} V1" in lines
    assert "This board isn't drawn yet, so its connectors aren't listed." in lines


@needs_kicad
def test_drawn_board_is_still_checked_while_the_other_is_not_drawn(bell: Path) -> None:
    undraw(bell, "buzzer")
    edit_sheet(bell, "button", '"Pin 2 Destination" "buzzer, ', '"Pin 2 Destination" "Spare, ', "desk")

    assert 'board "desk", section "Button", board link "PRESSED" to "buzzer": ' in rejected(bell)


@needs_kicad
@pytest.mark.parametrize(
    ("board", "sheet"), [("desk", "button"), ("buzzer", "buzzer-driver")]
)
def test_problem_on_either_board_leaves_every_output_unchanged(
    bell: Path, board: str, sheet: str
) -> None:
    assert pcb_docs(bell).returncode == 0
    replace_once(bell / "hardware" / "overview.toml", "It needs no\ncontroller.", "It has no\ncontroller.")
    edit_sheet(bell, sheet, '"Pin 2 Wire Color" "white"', '"Pin 2 Wire Color" ""', board)

    messages = rejected(bell)  # Compares every file before and after.

    assert f'board "{board}"' in messages
    assert "pin 2: has no wire color" in messages
    assert "1 problem found" in messages


def add_second_cable(project: Path, board: str, sheet: str, connector: str) -> None:
    """Adds connector J9, a copy of the one that goes to the other board, with the same signals on its pins."""
    path = project / "hardware" / board / f"{sheet}.kicad_sch"
    text = path.read_text(encoding="utf-8")
    starts = [found.start() for found in re.finditer(r"\(symbol\n\t\t\(lib_id ", text)]
    parts = [text[start:end] for start, end in zip(starts, starts[1:], strict=False)]
    (part,) = [part for part in parts if f'(property "Reference" "{connector}"' in part]
    part = part.replace(f'"{connector}"', '"J9"').replace("(at 101.6 71.12 0)", "(at 101.6 165.1 0)", 1)
    labels = "".join(
        f'({kind} "{signal}" {shape}(at 106.68 {y} 0) (uuid "x"))\n'
        for kind, signal, shape, y in (
            ("global_label", "+12V", "(shape input) ", 162.56),
            ("label", "PRESSED", "", 165.1),
            ("global_label", "GND", "(shape input) ", 167.64),
        )
    )
    added = re.sub(r'\(uuid "[^"]*"\)', lambda _: f'(uuid "{uuid.uuid4()}")', part + labels)
    path.write_text(text[: starts[0]] + added + text[starts[0] :], encoding="utf-8")


@needs_kicad
def test_boards_with_different_numbers_of_pins_for_a_board_link_are_rejected(bell: Path) -> None:
    add_second_cable(bell, "desk", "button", "J1")

    messages = rejected(bell)

    for signal, pin in (("+12V", 1), ("PRESSED", 2), ("GND", 3)):
        assert (
            f'Problem: boards "desk" and "buzzer", board link "{signal}": 2 pins on "desk" (J1 pin {pin}, J9 pin {pin}), '
            f'but 1 pin on "buzzer" (J2 pin {pin})'
        ) in messages
    assert "3 problems found" in messages


@needs_kicad
def test_boards_with_the_same_number_of_pins_for_a_board_link_agree(bell: Path) -> None:
    add_second_cable(bell, "desk", "button", "J1")
    add_second_cable(bell, "buzzer", "buzzer-driver", "J2")

    result = pcb_docs(bell)

    assert result.returncode == 0, result.stderr


@needs_kicad
@pytest.mark.parametrize("destination", ["", "Buzer, J2 pin 3"])
def test_pin_with_a_wrong_destination_is_not_also_reported_as_a_different_number(
    bell: Path, destination: str
) -> None:
    add_second_cable(bell, "desk", "button", "J1")
    path = bell / "hardware" / "desk" / "button.kicad_sch"
    old = '"Pin 3 Destination" "buzzer, J2 pin 3"'
    path.write_text(
        path.read_text(encoding="utf-8").replace(old, f'"Pin 3 Destination" "{destination}"', 1), encoding="utf-8"
    )

    messages = rejected(bell)

    assert "connector J9, pin 3: " in messages
    assert 'board link "GND"' not in messages
    assert "3 problems found" in messages  # The other two are the numbers of pins for +12V and PRESSED.
