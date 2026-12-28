"""Runs pcb-docs on projects with a drawn board and checks the wiring table. These tests use the real KiCad."""

import os
import re
import shutil
from datetime import date
from pathlib import Path

import pytest
from command import EXAMPLES, PROJECTS, copy_project, pcb_docs, rejected, replace_once, snapshot


def kicad_is_installed() -> bool:
    """Looks without pcb-docs' own search, so that a fault in that search fails tests, not skips them."""
    folders = (Path(os.environ.get("LOCALAPPDATA", "."), "Programs"), Path(os.environ.get("PROGRAMFILES", ".")))
    installed = any((folder / "KiCad/10.0/bin/kicad-cli.exe").is_file() for folder in folders)
    return installed or shutil.which("kicad-cli") is not None


needs_kicad = pytest.mark.skipif(not kicad_is_installed(), reason="KiCad 10 isn't installed")


@pytest.fixture
def light(tmp_path: Path) -> Path:
    """The correct project with one drawn board."""
    return copy_project(EXAMPLES / "cupboard-light", tmp_path)


def wiring_rows(project: Path) -> list[list[str]]:
    """The cells of each row of the wiring table, without its heading."""
    result = pcb_docs(project)
    assert result.returncode == 0, result.stderr
    (path,) = (project / "hardware").glob("*-wiring.md")
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("|")]
    heading, rule, *rows = [[cell.strip() for cell in line.strip("|").split("|")] for line in lines]
    assert heading == ["Connector", "Pin", "Signal", "Voltage", "Wire color", "Destination"]
    assert set("".join(rule)) == {"-"}
    return rows


@needs_kicad
def test_wiring_table_lists_every_connector_pin_of_the_schematic(light: Path) -> None:
    assert wiring_rows(light) == [
        ["J1", "1", "12V_IN", "12 V DC", "cable's own", "12 V DC supply +"],
        ["J1", "2", "GND", "0 V", "cable's own", "12 V DC supply -"],
        ["J2", "1", "DOOR_OPEN", "6 V DC", "white", "Reed switch, wire 1"],
        ["J2", "2", "GND", "0 V", "black", "Reed switch, wire 2"],
        ["J2", "3", "unused", "–", "–", "–"],
        ["J3", "1", "+12V", "12 V DC", "cable's own", "LED strip +"],
        ["J3", "2", "LIGHT-", "0 to 12 V DC", "cable's own", "LED strip -"],
    ]


@needs_kicad
def test_connectors_and_pins_are_in_numeric_order(tmp_path: Path) -> None:
    rows = wiring_rows(copy_project(PROJECTS / "many-pins", tmp_path))

    in_order = [("J2", str(pin)) for pin in range(1, 13)] + [("J10", str(pin)) for pin in range(1, 5)]
    assert [(connector, pin) for connector, pin, *_ in rows] == in_order


@needs_kicad
def test_wiring_table_shows_its_board_version_and_build_date(light: Path) -> None:
    wiring_rows(light)

    text = (light / "hardware" / "cupboard-light-wiring.md").read_text(encoding="utf-8")
    assert "cupboard-light V1" in text
    assert date.today().isoformat() in text


@needs_kicad
def test_drawn_board_says_the_agreement_check_was_not_run(light: Path) -> None:
    result = pcb_docs(light)

    assert result.returncode == 0, result.stderr
    assert 'Board "cupboard-light"' in result.stdout
    assert "agreement check was not run" in result.stdout


@needs_kicad
def test_a_successful_build_adds_only_its_outputs(light: Path) -> None:
    before = snapshot(light)

    wiring_rows(light)

    added = snapshot(light).keys() - before.keys()
    assert {path.name for path in added} == {"cupboard-light-overview.pdf", "cupboard-light-wiring.md"}


def edit_sheet(project: Path, sheet: str, old: str, new: str) -> None:
    replace_once(project / "hardware" / "cupboard-light" / f"{sheet}.kicad_sch", old, new)


@needs_kicad
@pytest.mark.parametrize(
    ("field", "value", "blank", "missing"),
    [
        ("Pin 1 Wire Color", "cable's own", "", "no wire color"),
        ("Pin 1 Wire Color", "cable's own", " ", "no wire color"),
        ("Pin 1 Wire Color", "cable's own", "~", "no wire color"),
        ("Pin 1 Destination", "12 V DC supply +", "", "no destination"),
        ("Pin 1 Voltage", "12 V DC", "", "no voltage"),
    ],
)
def test_connected_pin_without_a_wiring_fact_is_rejected(
    light: Path, field: str, value: str, blank: str, missing: str
) -> None:
    edit_sheet(light, "power-input", f'"{field}" "{value}"', f'"{field}" "{blank}"')

    messages = rejected(light)

    assert f'board "cupboard-light", section "Power input", connector J1, pin 1: has {missing}' in messages
    assert f'"{field}"' in messages
    assert "1 problem found" in messages


@needs_kicad
def test_mistakes_in_the_description_and_on_two_sheets_are_all_reported_in_one_run(light: Path) -> None:
    replace_once(light / "hardware" / "overview.toml", 'to = "Light driver"', 'to = "Light drivr"')
    edit_sheet(light, "power-input", '"Pin 1 Wire Color" "cable\'s own"', '"Pin 1 Wire Color" ""')
    edit_sheet(light, "light-driver", '"Pin 2 Destination" "LED strip -"', '"Pin 2 Destination" ""')

    messages = rejected(light)

    assert '"Light drivr"' in messages
    assert 'section "Power input", connector J1, pin 1' in messages
    assert 'section "Light driver", connector J3, pin 2' in messages
    assert "3 problems found" in messages


@needs_kicad
def test_unused_pin_with_wiring_facts_is_rejected(light: Path) -> None:
    edit_sheet(light, "door-sensor", '"Pin 2 Destination"', '"Pin 3 Destination"')

    messages = rejected(light)

    assert "connector J2, pin 2: has no destination" in messages
    assert "connector J2, pin 3: " in messages
    assert "isn't connected" in messages


@needs_kicad
def test_wiring_facts_for_a_pin_the_connector_lacks_are_rejected(light: Path) -> None:
    edit_sheet(light, "door-sensor", '"Pin 2 Destination"', '"Pin 4 Destination"')

    assert 'connector J2: has a field "Pin 4 Destination" but no pin 4' in rejected(light)


@needs_kicad
def test_signal_without_a_name_is_rejected(light: Path) -> None:
    path = light / "hardware" / "cupboard-light" / "power-input.kicad_sch"
    before, label, after = path.read_text(encoding="utf-8").partition('(label "12V_IN"')
    assert label
    path.write_text(before + '(text "12V_IN"' + after, encoding="utf-8")

    assert "connector J1, pin 1: its signal has no name" in rejected(light)


@needs_kicad
def test_connector_with_an_unusual_reference_is_still_listed(light: Path) -> None:
    path = light / "hardware" / "cupboard-light" / "light-driver.kicad_sch"
    text = path.read_text(encoding="utf-8").replace("Connector:Screw_Terminal", "MyParts:Screw_Terminal")
    path.write_text(re.sub(r'"Pin (\d) ', r'"Not pin \1 ', text.replace('"J3"', '"TB3"')), encoding="utf-8")

    assert 'connector TB3, pin 2: has no wire color' in rejected(light)


@needs_kicad
def test_characters_that_would_break_the_table_are_escaped(light: Path) -> None:
    edit_sheet(light, "light-driver", '"LED strip -"', '"LED | strip *-*"')

    pcb_docs(light)

    text = (light / "hardware" / "cupboard-light-wiring.md").read_text(encoding="utf-8")
    assert r"| LED \| strip \*-\* |" in text


@needs_kicad
def test_parts_without_a_number_are_rejected(light: Path) -> None:
    path = light / "hardware" / "cupboard-light" / "light-driver.kicad_sch"
    path.write_text(path.read_text(encoding="utf-8").replace('"J3"', '"J?"'), encoding="utf-8")

    messages = rejected(light)

    assert 'board "cupboard-light"' in messages
    assert "J?" in messages


@needs_kicad
def test_two_parts_with_the_same_reference_are_rejected(light: Path) -> None:
    path = light / "hardware" / "cupboard-light" / "light-driver.kicad_sch"
    path.write_text(path.read_text(encoding="utf-8").replace('"J3"', '"J1"'), encoding="utf-8")

    messages = rejected(light)

    assert 'board "cupboard-light"' in messages
    assert "same reference" in messages


@needs_kicad
def test_missing_section_sheet_is_rejected(light: Path) -> None:
    (light / "hardware" / "cupboard-light" / "light-driver.kicad_sch").unlink()

    messages = rejected(light)

    assert 'board "cupboard-light", section "Light driver"' in messages
    assert "light-driver.kicad_sch" in messages


@needs_kicad
@pytest.mark.parametrize("damage", ["empty schematic", "cut short", "not UTF-8"])
def test_damaged_section_sheet_is_rejected(light: Path, damage: str) -> None:
    path = light / "hardware" / "cupboard-light" / "light-driver.kicad_sch"
    contents = {"empty schematic": b"(kicad_sch)", "cut short": path.read_bytes()[:9000], "not UTF-8": b"\xff\xfe\xe9"}
    path.write_bytes(contents[damage])

    messages = rejected(light)

    assert 'board "cupboard-light", section "Light driver": KiCad can\'t read' in messages
    assert "light-driver.kicad_sch" in messages


@needs_kicad
def test_sheet_file_in_another_folder_than_the_schematic_says_is_rejected(light: Path) -> None:
    edit_sheet(light, "cupboard-light", '"light-driver.kicad_sch"', '"sheets/light-driver.kicad_sch"')

    messages = rejected(light)

    assert 'board "cupboard-light", section "Light driver"' in messages
    assert "sheets/light-driver.kicad_sch" in messages


@needs_kicad
def test_missing_sheet_inside_a_section_is_rejected(light: Path) -> None:
    sheet = """(sheet (at 200 150) (size 20 20) (uuid "5a5b1f0e-4c0f-4b52-9d5c-0d6f2a1c0001")
        (property "Sheetname" "Outputs" (at 200 149 0)) (property "Sheetfile" "outputs.kicad_sch" (at 200 171 0)))
        (embedded_fonts no)\n)\n"""
    path = light / "hardware" / "cupboard-light" / "light-driver.kicad_sch"
    text, end, _ = path.read_text(encoding="utf-8").rpartition("(embedded_fonts no)")
    assert end
    path.write_text(text + sheet, encoding="utf-8")

    messages = rejected(light)

    assert 'section "Light driver"' in messages
    assert "outputs.kicad_sch" in messages


@needs_kicad
def test_sheets_in_their_own_folder_are_read(light: Path) -> None:
    board = light / "hardware" / "cupboard-light"
    (board / "sheets").mkdir()
    (board / "light-driver.kicad_sch").rename(board / "sheets" / "light-driver.kicad_sch")
    edit_sheet(light, "cupboard-light", '"light-driver.kicad_sch"', '"sheets/light-driver.kicad_sch"')

    assert [row[0] for row in wiring_rows(light)][-1] == "J3"


@needs_kicad
def test_unconnected_pin_without_a_no_connect_flag_is_rejected(light: Path) -> None:
    path = light / "hardware" / "cupboard-light" / "door-sensor.kicad_sch"
    text, count = re.subn(r'\(no_connect\s+\(at [^)]*\)\s+\(uuid [^)]*\)\s*\)', "", path.read_text(encoding="utf-8"))
    assert count == 1
    path.write_text(text, encoding="utf-8")

    messages = rejected(light)

    assert "connector J2, pin 3: isn't connected" in messages
    assert "no-connect flag" in messages


@needs_kicad
def test_different_signals_with_the_same_label_are_told_apart(light: Path) -> None:
    edit_sheet(light, "light-driver", '(label "LIGHT-"', '(label "12V_IN"')

    signals = [row[2] for row in wiring_rows(light)]

    assert signals[0] == "Power input/12V_IN"
    assert signals[-1] == "Light driver/12V_IN"


@needs_kicad
def test_schematic_kicad_cannot_read_is_reported_with_other_mistakes(light: Path) -> None:
    replace_once(light / "hardware" / "overview.toml", 'to = "Light driver"', 'to = "Light drivr"')
    (light / "hardware" / "cupboard-light" / "cupboard-light.kicad_sch").write_text("(kicad_sch)", encoding="utf-8")

    messages = rejected(light)

    assert 'board "cupboard-light": KiCad can\'t read' in messages
    assert '"Light drivr"' in messages


@needs_kicad
def test_failed_build_leaves_both_earlier_outputs_unchanged(light: Path) -> None:
    wiring_rows(light)
    replace_once(light / "hardware" / "overview.toml", "It needs no controller.", "It has no controller.")
    edit_sheet(light, "power-input", '"Pin 1 Wire Color" "cable\'s own"', '"Pin 1 Wire Color" ""')

    rejected(light)  # Compares every file before and after.


@needs_kicad
@pytest.mark.parametrize("blocked", ["cupboard-light-overview.pdf", "cupboard-light-wiring.md"])
@pytest.mark.parametrize("built_before", [True, False])
def test_when_one_output_cannot_be_replaced_neither_is(light: Path, blocked: str, built_before: bool) -> None:
    if built_before:
        wiring_rows(light)
        (light / "hardware" / blocked).unlink()
        replace_once(light / "hardware" / "overview.toml", "It needs no controller.", "It has no controller.")
        edit_sheet(light, "power-input", '"Pin 1 Destination" "12 V DC supply +"', '"Pin 1 Destination" "Supply +"')
    (light / "hardware" / blocked).mkdir()

    assert blocked in rejected(light)


@pytest.fixture
def no_kicad(tmp_path: Path) -> dict[str, str]:
    """An environment in which KiCad can't be found."""
    empty = tmp_path / "empty"
    empty.mkdir()
    return {**os.environ, "PATH": str(empty), "LOCALAPPDATA": str(empty), "PROGRAMFILES": str(empty)}


def test_missing_kicad_is_reported_with_other_mistakes(light: Path, no_kicad: dict[str, str]) -> None:
    replace_once(light / "hardware" / "overview.toml", 'to = "Light driver"', 'to = "Light drivr"')

    messages = rejected(light, no_kicad)

    assert "KiCad 10 wasn't found" in messages
    assert "https://www.kicad.org/download/" in messages
    assert '"Light drivr"' in messages


def test_project_without_a_drawn_board_needs_no_kicad(tmp_path: Path, no_kicad: dict[str, str]) -> None:
    fan = copy_project(EXAMPLES / "workshop-fan", tmp_path)

    result = pcb_docs(fan, env=no_kicad)

    assert result.returncode == 0, result.stderr
    assert not list((fan / "hardware").glob("*-wiring.md"))


@needs_kicad
def test_kicad_on_the_path_is_used(light: Path, no_kicad: dict[str, str]) -> None:
    folders = [
        Path(os.environ[name], below, "KiCad/10.0/bin")
        for name, below in (("LOCALAPPDATA", "Programs"), ("PROGRAMFILES", ""))
        if name in os.environ
    ]
    on_path = os.pathsep.join([*map(str, folders), os.environ["PATH"]])

    result = pcb_docs(light, env={**no_kicad, "PATH": on_path})

    assert result.returncode == 0, result.stderr
