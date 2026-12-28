"""Runs pcb-docs on projects whose overview and schematic disagree. These tests use the real KiCad."""

import re
from pathlib import Path

import pytest
from command import PROJECTS, copy_project, edit_overview, edit_sheet, needs_kicad, pcb_docs, rejected

pytestmark = needs_kicad


def test_correct_project_is_said_to_agree(light: Path) -> None:
    result = pcb_docs(light)

    assert result.returncode == 0, result.stderr
    assert 'Board "cupboard-light": the overview and the schematic agree.' in result.stdout


@pytest.mark.parametrize(
    ("project", "place", "difference"),
    [
        ("section-not-drawn", 'section "Power light"', "is in overview.toml, but the schematic has no sheet"),
        ("section-not-in-overview", 'section "Power light"', "is in the schematic, but not in overview.toml"),
        (
            "link-not-drawn",
            'section link "LAMP_LIT"',
            'overview.toml has it between "Lamp driver" and "Button input", but the schematic doesn\'t',
        ),
        (
            "link-not-in-overview",
            'section link "BUTTON"',
            'the schematic has it between "Button input" and "Lamp driver", but overview.toml doesn\'t',
        ),
        (
            "off-board-not-drawn",
            'section "Lamp driver", off-board connection "BUZZER-" to "Buzzer"',
            "is in overview.toml, but no connector in the section has it",
        ),
        (
            "off-board-not-in-overview",
            'section "Lamp driver", connector J3, pin 2',
            'its off-board connection "LAMP-" to "Lamp -" isn\'t in overview.toml',
        ),
    ],
)
def test_example_of_each_disagreement_is_rejected(
    tmp_path: Path, project: str, place: str, difference: str
) -> None:
    messages = rejected(copy_project(PROJECTS / project, tmp_path))

    assert f'Problem: board "{project}", {place}: {difference}' in messages
    assert "1 problem found" in messages


def test_part_with_units_in_two_sections_is_followed_pin_by_pin(tmp_path: Path) -> None:
    result = pcb_docs(copy_project(PROJECTS / "shared-part", tmp_path))

    assert result.returncode == 0, result.stderr


def test_section_that_continues_on_a_second_sheet_is_one_section(tmp_path: Path) -> None:
    result = pcb_docs(copy_project(PROJECTS / "continued-section", tmp_path))

    assert result.returncode == 0, result.stderr


def test_rail_missing_from_the_power_path_is_taken_for_a_link(light: Path) -> None:
    edit_overview(light, 'name = "+12V"', 'name = "+24V"')

    messages = rejected(light)

    assert 'section link "+12V"' in messages
    assert "if it is a power rail, add it as a [[power.rail]]" in messages


def test_link_that_joins_three_sections_needs_no_link_for_every_pair(light: Path) -> None:
    """The door signal also reaches the power input section, by the global label that replaces the link."""
    for sheet in ("door-sensor", "light-driver"):
        path = light / "hardware" / "cupboard-light" / f"{sheet}.kicad_sch"
        path.write_text(
            path.read_text(encoding="utf-8").replace('(hierarchical_label "DOOR_OPEN"', '(global_label "DOOR_OPEN"'),
            encoding="utf-8",
        )
    edit_sheet(light, "power-input", '(label "12V_IN"', '(global_label "DOOR_OPEN"')
    edit_overview(light, 'signal = "12V_IN"', 'signal = "DOOR_OPEN"')

    messages = rejected(light)
    assert 'section link "DOOR_OPEN": the schematic has it between "Door sensor" and "Power input"' in messages
    assert "1 problem found" in messages

    link = '[[link]]\nsignal = "DOOR_OPEN"\nfrom = "Light driver"\nto = "Power input"\n\n[[link]]'
    edit_overview(light, "[[link]]", link)
    result = pcb_docs(light)
    assert result.returncode == 0, result.stderr


def test_same_label_on_two_unjoined_signals_is_not_a_link(light: Path) -> None:
    edit_sheet(light, "light-driver", '(hierarchical_label "DOOR_OPEN"', '(global_label "DOOR_OPEN"')

    assert 'section link "DOOR_OPEN": overview.toml has it between "Door sensor" and "Light driver"' in rejected(light)


@pytest.mark.parametrize("signal", ["+12V", "GND"])
def test_power_rail_listed_as_a_section_link_is_rejected(light: Path, signal: str) -> None:
    link = f'[[link]]\nsignal = "{signal}"\nfrom = "Door sensor"\nto = "Light driver"\n\n[[link]]'
    edit_overview(light, "[[link]]", link)

    messages = rejected(light)

    assert f'section link 1 "{signal}"' in messages
    assert "power path" in messages
    assert "1 problem found" in messages


def test_section_name_may_contain_a_slash(light: Path) -> None:
    edit_sheet(light, "cupboard-light", '"Door sensor"', '"Door/window sensor"')
    overview = light / "hardware" / "overview.toml"
    text = overview.read_text(encoding="utf-8").replace('"Door sensor"', '"Door/window sensor"')
    overview.write_text(text, encoding="utf-8")

    result = pcb_docs(light)

    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "other", ["Reed switch 2", "Reed switch #2", "Reed switch-2", "Reed switch (2)", "Reed switches"]
)
def test_off_board_connection_to_another_far_end_is_rejected(light: Path, other: str) -> None:
    edit_sheet(light, "door-sensor", '"Pin 1 Destination" "Reed switch, wire 1"', f'"Pin 1 Destination" "{other}"')

    messages = rejected(light)

    assert 'section "Door sensor", off-board connection "DOOR_OPEN" to "Reed switch": ' in messages
    assert f'connector J2, pin 1: its off-board connection "DOOR_OPEN" to "{other}" ' in messages
    assert "2 problems found" in messages


def test_far_end_whose_name_starts_with_another_ones_is_told_apart(light: Path) -> None:
    edit_overview(light, 'signal = "DOOR_OPEN"\nto = "Reed switch"', 'signal = "DOOR_OPEN"\nto = "Reed"')

    assert 'off-board connection "DOOR_OPEN" to "Reed": ' in rejected(light)


@pytest.mark.parametrize(
    "destination", ["Reed switch", "Reed switch -", "Reed switch+", "Reed switch +, red", "Reed switch, 2"]
)
def test_destination_can_add_details_to_the_far_end(light: Path, destination: str) -> None:
    edit_sheet(light, "door-sensor", '"Reed switch, wire 1"', f'"{destination}"')

    result = pcb_docs(light)

    assert result.returncode == 0, result.stderr


def test_off_board_connection_without_its_far_end_is_reported_once(light: Path) -> None:
    edit_overview(light, 'signal = "DOOR_OPEN"\nto = "Reed switch"', 'signal = "DOOR_OPEN"')

    messages = rejected(light)

    assert '"to" is missing' in messages
    assert "1 problem found" in messages


def move_to_top_sheet(light: Path, symbol: str, changes: dict[str, str], drawing: str = "") -> None:
    """Copies a part of the door sensor's sheet to the top sheet, with changes to its text and more drawn there."""
    board = light / "hardware" / "cupboard-light"
    top = (board / "cupboard-light.kicad_sch").read_text(encoding="utf-8")
    sheet = (board / "door-sensor.kicad_sch").read_text(encoding="utf-8")
    start = sheet.index("(lib_symbols")
    library = sheet[start : sheet.index("(junction", start)]
    at = sheet.index(f'(symbol\n\t\t(lib_id "{symbol}")')
    part = sheet[at : sheet.index("(symbol\n\t\t(lib_id", at + 10)]
    for old, new in changes.items():
        part = part.replace(old, new)
    part = re.sub(r'\(path "(/[^/"]*)/[^"]*"', r'(path "\1"', part)
    top = top.replace("(lib_symbols)", library).replace("(sheet_instances", part + drawing + "(sheet_instances")
    (board / "cupboard-light.kicad_sch").write_text(top, encoding="utf-8")


def test_connector_outside_every_section_is_rejected(light: Path) -> None:
    move_to_top_sheet(light, "Connector:Conn_01x03_Pin", {'"J2"': '"J9"'})

    assert "top sheet: part J9 isn't in a section; move it to a section's sheet" in rejected(light)


def top_sheet_resistor(light: Path, signal: str) -> None:
    """Puts a resistor on the top sheet with one end on a signal and the other on GND."""
    labels = "".join(
        f'(global_label "{name}" (shape input) (at 137.16 {y} 0) (uuid "5a5b1f0e-4c0f-4b52-9d5c-0d6f2a1c00{y:.0f}"))\n'
        for name, y in ((signal, 72.39), ("GND", 80.01))
    )
    move_to_top_sheet(light, "Device:R", {'"R1"': '"R9"'}, labels)


def test_part_that_joins_signals_outside_every_section_is_rejected(light: Path) -> None:
    top_sheet_resistor(light, "DOOR_OPEN")

    assert "top sheet: part R9 isn't in a section" in rejected(light)


def test_part_on_the_top_sheet_with_only_power_is_accepted(light: Path) -> None:
    top_sheet_resistor(light, "+12V")

    result = pcb_docs(light)

    assert result.returncode == 0, result.stderr


def test_off_board_connections_of_a_continued_section_are_compared(tmp_path: Path) -> None:
    project = copy_project(PROJECTS / "continued-section", tmp_path)
    edit_overview(project, 'signal = "LAMP-"', 'signal = "LAMP"')

    messages = rejected(project)

    assert 'section "Lamp driver", off-board connection "LAMP" to "Lamp": ' in messages
    assert 'section "Lamp driver (2)", connector J3, pin 2: its off-board connection "LAMP-"' in messages
    assert "2 problems found" in messages


def test_every_disagreement_is_reported_in_one_run_with_other_problems(light: Path) -> None:
    assert pcb_docs(light).returncode == 0  # The failed build must leave these outputs as they are.
    text = '[[section]]\nname = "Alarm"\nboard = "cupboard-light"\ndoes = "Beeps."\n\n[[link]]\nsignal = "BEEP"'
    edit_overview(light, '[[link]]\nsignal = "DOOR_OPEN"', text)
    edit_overview(light, 'signal = "LIGHT-"', 'signal = "LIGHT"')
    edit_sheet(light, "power-input", '"Pin 1 Wire Color" "cable\'s own"', '"Pin 1 Wire Color" ""')

    messages = rejected(light)

    for part in (
        'section "Alarm": is in overview.toml',
        'section link "BEEP": overview.toml has it',
        'section link "DOOR_OPEN": the schematic has it',
        'off-board connection "LIGHT" to "LED strip": is in overview.toml',
        'connector J3, pin 2: its off-board connection "LIGHT-"',
        "connector J1, pin 1: has no wire color",
    ):
        assert part in messages
    assert "6 problems found" in messages


def test_links_and_connections_are_not_compared_until_every_part_has_its_own_reference(light: Path) -> None:
    path = light / "hardware" / "cupboard-light" / "light-driver.kicad_sch"
    path.write_text(path.read_text(encoding="utf-8").replace('"J3"', '"J1"'), encoding="utf-8")
    edit_overview(light, 'signal = "LIGHT-"', 'signal = "LIGHT"')

    messages = rejected(light)

    assert "section links and off-board connections were not compared" in messages
    assert "off-board connection \"" not in messages
