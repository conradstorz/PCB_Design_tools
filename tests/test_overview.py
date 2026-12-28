"""Runs pcb-docs on example projects and checks only what a designer would see."""

import shutil
import subprocess
from datetime import date
from pathlib import Path

import pdfplumber
import pytest

REPO = Path(__file__).parent.parent
EXAMPLES = REPO / "examples"
PROJECTS = REPO / "tests" / "projects"


def copy_project(source: Path, tmp_path: Path) -> Path:
    project = tmp_path / source.name
    shutil.copytree(source, project)
    return project


def pcb_docs(*arguments: Path) -> subprocess.CompletedProcess[str]:
    command = shutil.which("pcb-docs")
    assert command, "pcb-docs isn't installed; run the tests with: uv run pytest"
    return subprocess.run([command, *map(str, arguments)], capture_output=True, encoding="utf-8")


@pytest.fixture
def fan(tmp_path: Path) -> Path:
    """The correct project whose board isn't drawn yet."""
    return copy_project(EXAMPLES / "workshop-fan", tmp_path)


def test_undrawn_board_gets_an_overview_and_a_notice(fan: Path) -> None:
    result = pcb_docs(fan)

    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert (fan / "hardware" / "workshop-fan-overview.pdf").is_file()
    assert "fan-controller" in result.stdout
    assert "not drawn yet" in result.stdout
    assert "agreement check skipped" in result.stdout


class OverviewPdf:
    """What a reader sees in an overview PDF."""

    def __init__(self, path: Path) -> None:
        with pdfplumber.open(path) as pdf:
            self.page_sizes = [(page.width, page.height) for page in pdf.pages]
            # In drawing order, so that a wrapped label stays together whatever is printed beside it.
            self.pages = [squash("".join(char["text"] for char in page.chars)) for page in pdf.pages]
            self.fonts = {
                (char["fontname"].split("+")[-1], char["size"]) for page in pdf.pages for char in page.chars
            }


def squash(text: str) -> str:
    """Drops white space, because where text wraps isn't part of what a test checks."""
    return "".join(text.split())


@pytest.fixture
def today() -> str:
    """The build date the PDFs must show. Tests that straddle midnight would see the next day."""
    return date.today().isoformat()


def build_overview(project: Path) -> OverviewPdf:
    result = pcb_docs(project)
    assert result.returncode == 0, result.stderr
    (path,) = (project / "hardware").glob("*-overview.pdf")
    return OverviewPdf(path)


def test_overview_opens_with_the_purpose_on_us_letter_with_version_and_build_date(fan: Path, today: str) -> None:
    overview = build_overview(fan)

    assert overview.page_sizes == [(612, 792)] * len(overview.pages)
    assert squash("Keeps a small workshop from overheating.") in overview.pages[0]
    for page in overview.pages:
        assert "fan-controllerV1" in page
        assert today in page


def test_block_diagram_shows_every_section_link_and_off_board_connection(fan: Path) -> None:
    text = "".join(build_overview(fan).pages)

    for name in ("Power supply", "Controller", "Temperature input", "Fan driver"):
        assert squash(name) in text
    assert squash("Switches the fan. A resistor holds it off when its input floats.") in text
    for link_end in (
        "TEMP_SENSE to Controller",
        "TEMP_SENSE from Temperature input",
        "FAN_ON to Fan driver",
        "FAN_ON from Controller",
    ):
        assert squash(link_end) in text
    for connection in ("12V_IN (12 V DC)", "PROBE (up to 3.3 V DC)", "FAN+ (12 V DC)", "FAN-"):
        assert squash(connection) in text
    for far_end in ("12 V DC supply", "Temperature probe on the wall"):
        assert squash(far_end) in text


def test_overview_shows_the_power_path_with_voltages_and_fuse(fan: Path) -> None:
    text = "".join(build_overview(fan).pages)

    assert squash("Supply: Bought 12 V DC supply, plugged into an outlet (12 V DC)") in text
    assert squash("Plain glass fuse, rating TBD until the fan's current is measured") in text
    assert squash("+12V 12 V DC fuse Power supply, Fan driver") in text
    assert squash("+5V 5 V DC +12V Controller") in text


def test_overview_shows_what_each_output_does_on_power_loss_and_controller_failure(fan: Path) -> None:
    text = "".join(build_overview(fan).pages)

    assert squash("Fan (Fan driver) Stops. Stops: the resistor holds the driver off") in text


def test_all_text_is_at_least_2_mm_tall(fan: Path) -> None:
    # The letter "x" is 0.547 of the font size in DejaVu Sans, so 10.4 pt makes it 2.0 mm.
    fonts = build_overview(fan).fonts

    assert {name for name, _ in fonts} == {"DejaVuSans", "DejaVuSans-Bold"}
    assert min(size for _, size in fonts) >= 10.4


def test_overview_may_fill_two_pages(tmp_path: Path, today: str) -> None:
    overview = build_overview(copy_project(PROJECTS / "plant-watering", tmp_path))

    assert len(overview.pages) == 2
    for number, page in enumerate(overview.pages, start=1):
        assert f"plant-wateringV1·{today}·Page{number}of2" in page


def test_tall_diagram_continues_on_the_second_page(tmp_path: Path) -> None:
    first, second = build_overview(copy_project(PROJECTS / "plant-watering", tmp_path)).pages

    assert "continued" not in first
    assert squash("Board: plant-watering V1 (not drawn yet), continued") in second
    assert squash("SPILL from Spill cutoff") in first
    assert squash("SPILL to Controller") in second


def test_signals_between_the_same_two_ends_share_a_line_and_are_all_named(tmp_path: Path) -> None:
    text = "".join(build_overview(copy_project(PROJECTS / "plant-watering", tmp_path)).pages)

    assert squash("SOIL_1, SOIL_2, SOIL_3, SOIL_4 to Controller") in text
    assert squash("PROBE_1, PROBE_2, PROBE_3, PROBE_4 (up to 3.3 V DC)") in text


def rejected(project: Path) -> str:
    """Runs a build that must fail, and returns its messages."""
    before = snapshot(project)
    result = pcb_docs(project)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Traceback" not in result.stderr
    assert snapshot(project) == before, "a failed build changed the project's files"
    return result.stderr


def snapshot(project: Path) -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in project.rglob("*") if path.is_file()}


def edit(project: Path, old: str, new: str) -> None:
    """Changes one place in the project's description file."""
    path = project / "hardware" / "overview.toml"
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, f"{old!r} must appear exactly once"
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_overview_longer_than_two_pages_is_rejected(tmp_path: Path) -> None:
    messages = rejected(copy_project(PROJECTS / "too-long", tmp_path))

    assert "more than two pages" in messages


def test_section_taller_than_a_page_is_rejected(fan: Path) -> None:
    edit(fan, "Switches the fan.", "Switches the fan. " * 60)

    assert "more than two pages" in rejected(fan)


def add_rails(project: Path, count: int) -> None:
    rail = '\n[[power.rail]]\nname = "R{}"\nvoltage = "5 V DC"\nfrom = "fuse"\nfeeds = ["Controller"]\n'
    edit(project, "\n# One [[output]]", "".join(map(rail.format, range(count))) + "\n# One [[output]]")


def test_table_too_tall_for_the_first_page_continues_on_the_second(fan: Path) -> None:
    add_rails(fan, 25)

    first, second = build_overview(fan).pages

    # The heading stays with the start of its table, and the column names are repeated.
    assert squash("Rail Voltage Comes from Feeds +12V") in first
    assert squash("Rail Voltage Comes from Feeds R") in second


def test_heading_stays_with_the_first_row_of_its_table(fan: Path) -> None:
    add_rails(fan, 25)
    edit(fan, "Switches the fan.", "Switches the fan. " * 12)

    first, _ = build_overview(fan).pages

    assert squash("Rail Voltage Comes from Feeds +12V") in first.partition("Powerpath")[2]


def test_overview_that_only_fits_with_a_heading_cut_off_from_its_table_is_rejected(fan: Path) -> None:
    add_rails(fan, 22)
    edit(fan, "Switches the fan.", "Switches the fan. " * 15)

    assert "more than two pages" in rejected(fan)


def test_names_too_long_for_the_diagram_are_reported_with_unknown_sections(fan: Path) -> None:
    edit(fan, '"FAN_ON"', '"' + "F" * 40 + '"')
    edit(fan, 'to = "Fan driver"', 'to = "Fan drivr"')
    edit(fan, 'section = "Power supply"\nsignal = "12V_IN"', 'section = "Power suply"\nsignal = "' + "P" * 40 + '"')

    messages = rejected(fan)

    for text in ('"Fan drivr"', '"Power suply"', f'"{"F" * 40}" is too long', f'"{"P" * 40}" is too long'):
        assert text in messages


@pytest.mark.parametrize(
    ("old", "new", "item"),
    [
        pytest.param('"FAN_ON"', '"' + "F" * 40 + '"', "section link", id="section link"),
        pytest.param('"Fan driver"', '"' + "F" * 40 + '"', "section", id="section"),
        pytest.param('"fan-controller"', '"' + "F" * 80 + '"', "board", id="board"),
    ],
)
def test_name_too_long_is_reported_once_for_the_item_it_belongs_to(fan: Path, old: str, new: str, item: str) -> None:
    path = fan / "hardware" / "overview.toml"
    path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")

    messages = rejected(fan)

    assert f"Problem: {item} {new}: {new} is too long" in messages
    assert "1 problem found" in messages


def test_missing_schematic_is_rejected_unless_marked_not_drawn(tmp_path: Path) -> None:
    messages = rejected(copy_project(PROJECTS / "missing-schematic", tmp_path))

    assert 'board "missing-schematic"' in messages
    assert "missing-schematic/missing-schematic.kicad_sch" in messages


def draw_schematic(project: Path) -> None:
    schematic = project / "hardware" / "fan-controller" / "fan-controller.kicad_sch"
    schematic.parent.mkdir()
    schematic.write_text("(kicad_sch)", encoding="utf-8")


def test_board_marked_not_drawn_but_with_a_schematic_is_rejected(fan: Path) -> None:
    draw_schematic(fan)

    messages = rejected(fan)

    assert 'board "fan-controller"' in messages
    assert "marked as not drawn yet" in messages


def test_drawn_board_says_the_agreement_check_was_not_run(fan: Path) -> None:
    draw_schematic(fan)
    edit(fan, "drawn = false", "drawn = true")

    result = pcb_docs(fan)

    assert result.returncode == 0, result.stderr
    assert 'Board "fan-controller"' in result.stdout
    assert "agreement check was not run" in result.stdout


def test_link_to_an_unknown_section_is_named(tmp_path: Path) -> None:
    messages = rejected(copy_project(PROJECTS / "unknown-section", tmp_path))

    assert '"DOOR_OPEN"' in messages
    assert '"Lamp drivr"' in messages


def test_two_mistakes_are_both_reported_in_one_run(tmp_path: Path) -> None:
    messages = rejected(copy_project(PROJECTS / "two-mistakes", tmp_path))

    assert "two-mistakes.kicad_sch" in messages
    assert '"Lamp drivr"' in messages


def test_too_long_is_reported_together_with_other_mistakes(tmp_path: Path) -> None:
    project = copy_project(PROJECTS / "too-long", tmp_path)
    edit(project, 'to = "Lamp driver"', 'to = "Lamp drivr"')

    messages = rejected(project)

    assert "more than two pages" in messages
    assert '"Lamp drivr"' in messages


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        pytest.param('signal = "FAN_ON"\n', "", ["section link 2", '"signal" is missing'], id="missing key"),
        pytest.param('signal = "FAN_ON"', 'signal = " "', ["section link 2", '"signal" is empty'], id="blank"),
        pytest.param('version = "V1"', "version = 1", ['board "fan-controller"', '"version"', "text"], id="type"),
        pytest.param('version = "V1"', 'version = "rev A"', ['"rev A"', "V1"], id="version form"),
        pytest.param("drawn = false", 'drawn = "no"', ['"drawn"', "true or false"], id="drawn type"),
        pytest.param("drawn = false", "drwan = false", ['unknown key "drwan"'], id="unknown key"),
        pytest.param("[power]", "[powr]", ['unknown key "powr"', 'power: "source" is missing'], id="unknown table"),
        pytest.param('name = "Controller"', 'name = "Fan driver"', ['"Fan driver"', "more than once"], id="duplicate"),
        pytest.param('from = "fuse"', 'from = "fues"', ['rail "+12V"', '"fues"'], id="unknown rail source"),
        pytest.param('from = "fuse"', 'from = "+3V3"', ["rail", "loop"], id="rail loop"),
        pytest.param('feeds = ["Controller"]', 'feeds = ["Brain"]', ['rail "+5V"', '"Brain"'], id="unknown feed"),
        pytest.param('feeds = ["Controller"]', 'feeds = "Controller"', ['rail "+5V"', "list"], id="feeds type"),
        pytest.param('name = "workshop-fan"', 'name = "../fan"', ['"../fan"', "file name"], id="project name"),
        pytest.param("Runs the fan", "风 Runs the fan", ['section "Controller"', '"风"'], id="missing character"),
        pytest.param('from = "Controller"', 'from = "Fan driver"', ['"FAN_ON"', "itself"], id="link to itself"),
        pytest.param('"FAN_ON"', '"' + "F" * 40 + '"', ["F" * 40, "too long"], id="unbreakable name"),
        pytest.param('.kicad_sch"', '.sch"', ['board "fan-controller"', ".kicad_sch"], id="schematic type"),
        pytest.param("[[output]]\nname", "[[outptu]]\nname", ['"outptu"', "output = []"], id="no outputs listed"),
    ],
)
def test_description_mistakes_name_the_item(fan: Path, old: str, new: str, expected: list[str]) -> None:
    edit(fan, old, new)

    messages = rejected(fan)

    for text in expected:
        assert text in messages


def test_a_project_can_say_it_has_no_outputs(fan: Path) -> None:
    path = fan / "hardware" / "overview.toml"
    text = path.read_text(encoding="utf-8").partition("[[output]]")[0]
    path.write_text(text.replace("purpose =", "output = []\npurpose =", 1), encoding="utf-8")

    assert squash("This project has no outputs.") in "".join(build_overview(fan).pages)


def test_failed_build_leaves_the_earlier_overview_unchanged(fan: Path) -> None:
    build_overview(fan)
    edit(fan, 'to = "Fan driver"', 'to = "Fan drivr"')

    rejected(fan)  # Compares every file before and after.

    assert (fan / "hardware" / "workshop-fan-overview.pdf").is_file()


def test_rebuilding_an_unchanged_project_on_the_same_day_gives_the_same_file(fan: Path) -> None:
    build_overview(fan)
    before = snapshot(fan)

    build_overview(fan)

    assert snapshot(fan) == before


def test_overview_that_cannot_be_replaced_is_reported(fan: Path) -> None:
    (fan / "hardware" / "workshop-fan-overview.pdf").mkdir()

    assert "workshop-fan-overview.pdf" in rejected(fan)


def test_missing_project_folder_is_reported(tmp_path: Path) -> None:
    assert "no-such-project" in rejected(tmp_path / "no-such-project")


def test_missing_description_file_is_reported(fan: Path) -> None:
    (fan / "hardware" / "overview.toml").unlink()

    assert "overview.toml" in rejected(fan)


def test_malformed_description_file_is_reported_with_its_line(fan: Path) -> None:
    edit(fan, 'version = "V1"', 'version = "V1')

    messages = rejected(fan)

    assert "overview.toml" in messages
    assert "line" in messages


def test_description_file_that_is_not_utf8_is_reported(fan: Path) -> None:
    (fan / "hardware" / "overview.toml").write_bytes('name = "café"'.encode("cp1252"))

    assert "UTF-8" in rejected(fan)


SECOND_BOARD = """[[board]]
name = "display"
version = "V2"
schematic = "display/display.kicad_sch"
drawn = false

[[section]]
name = "Readout"
board = "display"
does = "Shows the temperature."

[[section]]
name = "Power supply"
"""


def test_each_board_gets_its_own_part_of_the_diagram(fan: Path, today: str) -> None:
    edit(fan, '[[section]]\nname = "Power supply"\n', SECOND_BOARD)

    text = "".join(build_overview(fan).pages)

    assert squash("Board: fan-controller V1 (not drawn yet)") in text
    assert squash("Board: display V2 (not drawn yet)") in text
    assert squash(f"fan-controller V1, display V2 · {today}") in text


def test_link_between_boards_is_rejected_as_not_supported_yet(fan: Path) -> None:
    edit(fan, '[[section]]\nname = "Power supply"\n', SECOND_BOARD)
    edit(fan, 'to = "Fan driver"', 'to = "Readout"')

    messages = rejected(fan)

    assert '"FAN_ON"' in messages
    assert "different boards" in messages
    assert "not supported yet" in messages
