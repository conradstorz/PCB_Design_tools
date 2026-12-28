"""Runs pcb-docs on projects with a drawn board and checks the section schematic. These tests use the real KiCad."""

from pathlib import Path

import pdfplumber
import pytest
from command import EXAMPLES, PdfPages, copy_project, edit_sheet, needs_kicad, pcb_docs, rejected, replace_once, squash

pytestmark = needs_kicad

LETTER = (792, 612)


@pytest.fixture
def light(tmp_path: Path) -> Path:
    """The correct project with one drawn board."""
    return copy_project(EXAMPLES / "cupboard-light", tmp_path)


def build(project: Path) -> Path:
    """Runs a build that must succeed, and returns the section schematic it wrote."""
    result = pcb_docs(project)
    assert result.returncode == 0, result.stderr
    return project / "hardware" / "cupboard-light" / "cupboard-light-schematic.pdf"


def build_schematic(project: Path) -> PdfPages:
    return PdfPages(build(project))


def test_the_top_sheet_is_page_1_and_every_section_has_a_page(light: Path) -> None:
    schematic = build_schematic(light)

    assert schematic.page_sizes == [LETTER] * 4
    top, *sections = schematic.pages
    for section, page in zip(("Power input", "Door sensor", "Light driver"), sections, strict=True):
        assert squash(section) in top
        assert squash(f"Title: cupboard-light: {section}") in page


def test_section_pages_show_every_off_board_connection(light: Path) -> None:
    _, power, sensor, driver = build_schematic(light).pages

    for page, connector, texts in (
        (power, "J1", ("12V_IN", "12 V DC", "12 V DC supply +", "GND", "0 V", "12 V DC supply -")),
        (sensor, "J2", ("DOOR_OPEN", "6 V DC", "Reed switch, wire 1", "GND", "0 V", "Reed switch, wire 2")),
        (driver, "J3", ("+12V", "12 V DC", "LED strip +", "LIGHT-", "0 to 12 V DC", "LED strip -")),
    ):
        for text in (connector, *texts):
            assert squash(text) in page


def test_pin_numbers_are_printed_beside_each_connector(light: Path) -> None:
    with pdfplumber.open(build(light)) as pdf:
        for page, connector, pins in zip(pdf.pages[1:], ("J1", "J2", "J3"), ("12", "123", "12"), strict=True):
            words = page.extract_words()
            (at,) = [word for word in words if word["text"] == connector and word["top"] > 100]  # Below the explanation.
            beside = [
                word["text"]
                for word in words
                if 0 < word["x0"] - at["x0"] < 40 and 20 < word["top"] - at["top"] < 50 and word["text"].isdigit()
            ]
            assert "".join(beside) == pins


def test_section_pages_show_each_test_point_reading_and_whether_it_is_calculated(light: Path) -> None:
    _, power, sensor, _ = build_schematic(light).pages

    assert squash("Expected Reading: 12 V DC") in power
    assert squash("Expected Reading: 0 V") in power
    assert "Calculated:no" in power
    assert "Calculated:yes" not in power
    assert squash("Expected Reading: 6 V DC door open, 0 V door closed") in sensor
    assert "Calculated:yes" in sensor


def test_section_links_show_their_signal_and_the_other_section(light: Path) -> None:
    top, _, sensor, driver = build_schematic(light).pages

    assert "DOOR_OPEN" in top
    assert "DOOR_OPEN" in sensor and squash("to Light driver") in sensor
    assert "DOOR_OPEN" in driver and squash("from Door sensor") in driver


def test_every_page_shows_the_version_and_date(light: Path) -> None:
    for page in build_schematic(light).pages:
        assert "Rev:V1" in page
        assert "Date:2026-12-27" in page


def test_top_sheet_is_page_1_whatever_its_page_number(light: Path) -> None:
    edit_sheet(light, "cupboard-light", '(page "1")', '(page "9")')

    assert "Id:9/4" in build_schematic(light).pages[0]


def set_paper(project: Path, sheet: str, paper: str) -> None:
    edit_sheet(project, sheet, '(paper "USLetter")', f"(paper {paper})")


@pytest.mark.parametrize(
    ("sheet", "place"),
    [
        ("door-sensor", 'board "cupboard-light", section "Door sensor": '),
        ("cupboard-light", 'board "cupboard-light", top sheet: '),
    ],
)
def test_sheet_that_is_not_us_letter_is_rejected(light: Path, sheet: str, place: str) -> None:
    set_paper(light, sheet, '"A4"')

    messages = rejected(light)

    assert f"{place}isn't US Letter" in messages
    assert "297 × 210 mm" in messages
    assert "1 problem found" in messages


@pytest.mark.parametrize("paper", ['"USLetter" portrait', '"User" 279.4 215.9'])
def test_us_letter_is_accepted_however_it_is_set(light: Path, paper: str) -> None:
    set_paper(light, "door-sensor", paper)

    assert len(build_schematic(light).pages) == 4


def test_right_sheet_is_named_when_a_section_has_sheets_of_its_own(light: Path) -> None:
    board = light / "hardware" / "cupboard-light"
    blank = '(kicad_sch (version 20260306) (generator "eeschema") (paper "A4") (title_block (date "today") (rev "V1")))'
    (board / "outputs.kicad_sch").write_text(blank, encoding="utf-8")
    sheet = """(sheet (at 200 150) (size 20 20) (uuid "5a5b1f0e-4c0f-4b52-9d5c-0d6f2a1c0001")
        (property "Sheetname" "Fuse{slash}Outputs" (at 200 149 0))
        (property "Sheetfile" "outputs.kicad_sch" (at 200 171 0)))
        (embedded_fonts no)\n)\n"""
    path = board / "power-input.kicad_sch"
    text, end, _ = path.read_text(encoding="utf-8").rpartition("(embedded_fonts no)")
    assert end
    path.write_text(text + sheet, encoding="utf-8")

    messages = rejected(light)

    assert 'section "Power input", sheet "Fuse/Outputs": isn\'t US Letter' in messages
    assert "1 problem found" in messages


@pytest.mark.parametrize("blank", ["", " ", "~"])
def test_test_point_without_an_expected_reading_is_rejected(light: Path, blank: str) -> None:
    edit_sheet(light, "power-input", '"Expected Reading" "12 V DC"', f'"Expected Reading" "{blank}"')

    messages = rejected(light)

    assert 'board "cupboard-light", section "Power input", test point TP1: has no expected reading' in messages
    assert '"Expected Reading"' in messages
    assert "1 problem found" in messages


def test_test_point_with_another_symbol_is_still_checked(light: Path) -> None:
    path = light / "hardware" / "cupboard-light" / "door-sensor.kicad_sch"
    text = path.read_text(encoding="utf-8").replace("Connector:TestPoint", "MyParts:Probe_Loop")
    text = text.replace('(symbol "TestPoint_', '(symbol "Probe_Loop_')
    path.write_text(text.replace('"Expected Reading"', '"Reading"'), encoding="utf-8")

    assert "test point TP3: has no expected reading" in rejected(light)


def test_test_point_with_a_connector_symbol_needs_no_wiring_facts(light: Path) -> None:
    path = light / "hardware" / "cupboard-light" / "door-sensor.kicad_sch"
    text = path.read_text(encoding="utf-8").replace("Connector:TestPoint", "Connector:Conn_01x01_Pin")
    path.write_text(text.replace('(symbol "TestPoint_', '(symbol "Conn_01x01_Pin_'), encoding="utf-8")

    build(light)

    assert "TP3" not in (light / "hardware" / "cupboard-light-wiring.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("value", ["", "maybe"])
def test_test_point_that_does_not_say_whether_it_is_calculated_is_rejected(light: Path, value: str) -> None:
    edit_sheet(light, "door-sensor", '"Calculated" "yes"', f'"Calculated" "{value}"')

    messages = rejected(light)

    assert 'section "Door sensor", test point TP3: ' in messages
    assert '"Calculated" must be yes or no' in messages


def test_sheet_without_the_board_version_or_a_date_is_rejected(light: Path) -> None:
    edit_sheet(light, "door-sensor", '(rev "V1")', '(rev "V2")')
    edit_sheet(light, "light-driver", '(rev "V1")', "")
    edit_sheet(light, "cupboard-light", '(date "2026-12-27")', "")

    messages = rejected(light)

    assert 'section "Door sensor": its title block has version "V2", but' in messages
    assert 'section "Light driver": its title block has no version' in messages
    assert "top sheet: its title block has no date" in messages
    assert "3 problems found" in messages


def test_drawing_sheet_that_does_not_print_the_version_and_date_is_rejected(light: Path) -> None:
    board = light / "hardware" / "cupboard-light"
    drawing_sheet = """(kicad_wks (version 20231118) (generator "pl_editor") (generator_version "9.0")
        (setup (textsize 1.5 1.5) (linewidth 0.15) (textlinewidth 0.15)
        (left_margin 10) (right_margin 10) (top_margin 10) (bottom_margin 10))
        (tbtext "Page ${#}" (name "") (pos 50 10)))"""
    (board / "plain.kicad_wks").write_text(drawing_sheet, encoding="utf-8")
    replace_once(
        board / "cupboard-light.kicad_pro", '"meta"', '"schematic": {"page_layout_descr_file": "plain.kicad_wks"},\n  "meta"'
    )

    messages = rejected(light)

    assert 'top sheet: its page doesn\'t show the version and the date' in messages
    assert 'section "Door sensor": its page doesn\'t show the version and the date' in messages
    assert "4 problems found" in messages


def test_variables_kicad_does_not_know_are_rejected(light: Path) -> None:
    edit_sheet(light, "door-sensor", '(date "2026-12-27")', '(date "${ISSUED}")')
    edit_sheet(light, "power-input", '"Expected Reading" "0 V"', '"Expected Reading" "${READING}"')

    messages = rejected(light)

    assert 'section "Door sensor": its title block\'s date has a variable that KiCad doesn\'t know, "${ISSUED}"' in messages
    assert 'test point TP2: its expected reading has a variable that KiCad doesn\'t know, "${READING}"' in messages
    assert "2 problems found" in messages


def test_reading_from_a_project_variable_is_accepted(light: Path) -> None:
    project = light / "hardware" / "cupboard-light" / "cupboard-light.kicad_pro"
    replace_once(project, '"meta"', '"text_variables": {"READING": "0 V"},\n  "meta"')
    edit_sheet(light, "power-input", '"Expected Reading" "0 V"', '"Expected Reading" "${READING}"')

    assert squash("Expected Reading: 0 V") in build_schematic(light).pages[1]


def test_version_from_a_project_variable_is_accepted(light: Path) -> None:
    project = light / "hardware" / "cupboard-light" / "cupboard-light.kicad_pro"
    replace_once(project, '"meta"', '"text_variables": {"VERSION": "V1"},\n  "meta"')
    edit_sheet(light, "door-sensor", '(rev "V1")', '(rev "${VERSION}")')

    assert "Rev:V1" in build_schematic(light).pages[2]


def test_new_problems_are_reported_together_with_the_others(light: Path) -> None:
    build_schematic(light)  # The failed build must leave these outputs as they are.
    set_paper(light, "door-sensor", '"A4"')
    edit_sheet(light, "power-input", '"Expected Reading" "0 V"', '"Expected Reading" ""')
    edit_sheet(light, "power-input", '"Pin 1 Wire Color" "cable\'s own"', '"Pin 1 Wire Color" ""')
    replace_once(light / "hardware" / "overview.toml", 'to = "Light driver"', 'to = "Light drivr"')

    messages = rejected(light)

    for text in ("isn't US Letter", "TP2: has no expected reading", "has no wire color", '"Light drivr"'):
        assert text in messages
    assert "4 problems found" in messages


def test_schematic_kicad_cannot_read_is_reported_once(light: Path) -> None:
    (light / "hardware" / "cupboard-light" / "cupboard-light.kicad_sch").write_text("(kicad_sch)", encoding="utf-8")

    assert "1 problem found" in rejected(light)
