"""Draws one board's block diagram.

Sections stand in one column. Off-board connections run to boxes on the left, which are shaded if they are
sections of another board. Section links leave
on the right, each on its own line under its own label, and meet in vertical lanes beyond the
labels, so no line can pass through text. Signals that join the same two ends share a line.

Positions are worked out in points down from the top of the diagram. A diagram may be split between
two sections to continue on the next page. The labels at both ends of a section link name the other
end, so a link that crosses the split can still be followed.
"""

import copy
import re
from dataclasses import dataclass, field

from reportlab.lib.colors import Color, HexColor, black, white
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import Flowable

from pcb_docs.fonts import BOLD, REGULAR, SMALL, SMALL_LEADING
from pcb_docs.model import Board, Overview, Section

SIZE = SMALL
LEADING = SMALL_LEADING
PAD = 6.0

FAR_END_RIGHT = 104.0
FRAME_LEFT = 220.0
SECTION_LEFT = 228.0
SECTION_RIGHT = 362.0
LANE_SPACING = 7.0
MIN_LINK_LABEL = 92.0
FAR_END_WIDTH = FAR_END_RIGHT - 2 * PAD
OFF_BOARD_LABEL_WIDTH = FRAME_LEFT - FAR_END_RIGHT - 8
SECTION_TEXT_WIDTH = SECTION_RIGHT - SECTION_LEFT - 2 * PAD

LABEL_TO_LINE = 4.0
LINE_TO_NEXT_LABEL = 6.0
GAP = 10.0
ARROW = 3.0

BOARD_FILL = HexColor("#f1f3f5")
OTHER_BOARD_FILL = HexColor("#d5dce3")  # Dark enough to tell from white on paper.


@dataclass
class _Row:
    """A connection's label with its line underneath."""

    lines: list[str]
    line_y: float = 0.0
    direction: int = 0  # Of the signal on a board link: 1 into the section, -1 out of it, 0 not shown.

    @property
    def height(self) -> float:
        return len(self.lines) * LEADING + LABEL_TO_LINE + LINE_TO_NEXT_LABEL

    def place(self, top: float) -> float:
        self.line_y = top + len(self.lines) * LEADING + LABEL_TO_LINE
        return top + self.height


@dataclass
class _FarEnd:
    lines: list[str]
    rows: list[_Row]
    other_board: bool = False  # The box is a section of another board, and not something outside the project.
    top: float = 0.0
    bottom: float = 0.0


@dataclass
class _SectionBox:
    name_lines: list[str]
    does_lines: list[str]
    far_ends: list[_FarEnd]
    link_rows: list[_Row]
    top: float = 0.0
    bottom: float = 0.0


@dataclass
class _LinkPath:
    lane: int
    source: _Row = field(default_factory=lambda: _Row([]))
    target: _Row = field(default_factory=lambda: _Row([]))


def _link_label_width(width: float, lanes: int) -> float:
    return width - PAD - lanes * LANE_SPACING - SECTION_RIGHT - 8


def _pieces(word: str, width: float, font: str) -> list[str]:
    """The word whole if it fits, or else split after each joining character."""
    if stringWidth(word, font, SIZE) <= width:
        return [word]
    return re.findall(r"[^_\-/.]*[_\-/.]+|[^_\-/.]+", word)


def _split_lines(text: str, width: float, font: str = REGULAR) -> list[str]:
    lines = [""]
    for word in text.split():
        for index, piece in enumerate(_pieces(word, width, font)):
            joined = lines[-1] + (" " if lines[-1] and index == 0 else "") + piece
            if lines[-1] and stringWidth(joined, font, SIZE) > width:
                lines.append(piece)
            else:
                lines[-1] = joined
    return lines


def _too_long(text: str, width: float, item: str, font: str = REGULAR) -> list[str]:
    """Describes each part of the text that is wider than a line."""
    return [
        f'{item}: "{piece}" is too long for the block diagram; shorten it'
        for word in text.split()
        for piece in _pieces(word, width, font)
        if stringWidth(piece, font, SIZE) > width
    ]


def problems_in_undrawn_names(overview: Overview, width: float) -> list[str]:
    """Checks the names that no diagram shows, because their section or board is wrong."""
    boards = {board.name for board in overview.boards}
    shown = {section.name for section in overview.sections if section.board in boards}
    widest_link_label = _link_label_width(width, lanes=1)
    problems = []
    for section in overview.sections:
        if section.name not in shown:
            item = f'section "{section.name}"'
            problems += _too_long(section.name, SECTION_TEXT_WIDTH, item, BOLD)
            problems += _too_long(section.does, SECTION_TEXT_WIDTH, item)
    for link in overview.links:
        if not {link.source, link.target} <= shown:
            problems += _too_long(link.signal, widest_link_label, f'section link "{link.signal}"')
    for board_link in overview.board_links:
        if not {board_link.source, board_link.target} <= shown:
            problems += _too_long(board_link.signal, OFF_BOARD_LABEL_WIDTH, f'board link "{board_link.signal}"')
    for connection in overview.off_board:
        if connection.section not in shown:
            item = f'off-board connection "{connection.signal}"'
            problems += _too_long(connection.signal, OFF_BOARD_LABEL_WIDTH, item)
            problems += _too_long(connection.far_end, FAR_END_WIDTH, item)
    return list(dict.fromkeys(problems))


class BoardDiagram(Flowable):
    """One board's sections, section links, board links and off-board connections.

    Text that can't be drawn at its fixed size is described in problems.
    """

    def __init__(self, board: Board, overview: Overview, width: float, may_split: bool = False) -> None:
        super().__init__()
        self._may_split = may_split
        self.width = width
        self.problems: list[str] = []
        state = "" if board.drawn else " (not drawn yet)"
        title = f"Board: {board.name} {board.version}{state}"
        header_width = width - FRAME_LEFT - 2 * PAD
        self._header = self._wrap(title, header_width, f'board "{board.name}"', BOLD)
        self._continued_header = self._wrap(f"{title}, continued", header_width, f'board "{board.name}"', BOLD)
        sections = [section for section in overview.sections if section.board == board.name]
        self._paths: list[_LinkPath] = []
        link_rows = self._link_rows(board, sections, overview)
        self._boxes = [self._section_box(s, overview, link_rows[s.name]) for s in sections]
        self._place()
        self._show(0, len(self._boxes))

    def _wrap(self, text: str, width: float, item: str, font: str = REGULAR) -> list[str]:
        self._check(text, width, item, font)
        return _split_lines(text, width, font)

    def _check(self, text: str, width: float, item: str, font: str = REGULAR) -> None:
        # A name is drawn in several places, but its problem is listed once.
        self.problems = list(dict.fromkeys(self.problems + _too_long(text, width, item, font)))

    def _section_box(self, section: Section, overview: Overview, link_rows: list[_Row]) -> _SectionBox:
        item = f'section "{section.name}"'
        signals: dict[tuple[str, str], list[str]] = {}
        for connection in overview.off_board:
            if connection.section != section.name:
                continue
            signals.setdefault((connection.far_end, connection.voltage), []).append(connection.signal)
        far_ends: dict[str, _FarEnd] = {}
        for (far_end, voltage), names in signals.items():
            label = f'off-board connection "{", ".join(names)}" of {item}'
            if far_end not in far_ends:
                far_ends[far_end] = _FarEnd(self._wrap(far_end, FAR_END_WIDTH, label), [])
            text = ", ".join(names) + (f" ({voltage})" if voltage else "")
            row = _Row(self._wrap(text, OFF_BOARD_LABEL_WIDTH, label))
            far_ends[far_end].rows.append(row)
        return _SectionBox(
            self._wrap(section.name, SECTION_TEXT_WIDTH, item, BOLD),
            self._wrap(section.does, SECTION_TEXT_WIDTH, item),
            [*far_ends.values(), *self._other_boards(section, overview)],
            link_rows,
        )

    def _other_boards(self, section: Section, overview: Overview) -> list[_FarEnd]:
        """Makes a box for each section of another board that the section has board links to."""
        signals: dict[tuple[str, str, int], list[str]] = {}
        for link in overview.board_links:
            if section.name not in (link.source, link.target):
                continue
            inward = link.target == section.name
            other = link.source if inward else link.target
            if overview.board_of(other):
                direction = 0 if link.signal == "GND" else 1 if inward else -1
                signals.setdefault((other, link.voltage, direction), []).append(link.signal)
        boxes: dict[str, _FarEnd] = {}
        for (other, voltage, direction), names in signals.items():
            board = overview.board_of(other)
            if other not in boxes:
                self._check(board, FAR_END_WIDTH, f'board "{board}"')
                lines = _split_lines(f"Board: {board}", FAR_END_WIDTH)
                boxes[other] = _FarEnd(lines + self._wrap(other, FAR_END_WIDTH, f'section "{other}"'), [], True)
            text = ", ".join(names) + (f" ({voltage})" if voltage else "")
            label = self._wrap(text, OFF_BOARD_LABEL_WIDTH, f'board link "{", ".join(names)}"')
            boxes[other].rows.append(_Row(label, direction=direction))
        return list(boxes.values())

    def _link_rows(self, board: Board, sections: list[Section], overview: Overview) -> dict[str, list[_Row]]:
        """Makes the labels at both ends of each section link, and gives each link a lane."""
        position = {section.name: index for index, section in enumerate(sections)}
        signals: dict[tuple[str, str], list[str]] = {}
        for link in overview.links:
            if link.source in position and link.target in position:
                signals.setdefault((link.source, link.target), []).append(link.signal)
        links = [(", ".join(names), source, target) for (source, target), names in signals.items()]

        # Each section's link ends, those going to earlier sections first so that fewer lines cross.
        ends: list[tuple[int, int, int, bool]] = []
        for number, (_, source_name, target_name) in enumerate(links):
            source, target = position[source_name], position[target_name]
            ends.append((source, target, number, True))
            ends.append((target, source, number, False))
        ends.sort()
        order = {(number, is_source): index for index, (_, _, number, is_source) in enumerate(ends)}
        spans = [sorted((order[number, True], order[number, False])) for number in range(len(links))]

        lanes: list[list[int]] = []
        lane_of: dict[int, int] = {}
        for number in sorted(range(len(links)), key=lambda n: spans[n][1] - spans[n][0]):
            first, last = spans[number]
            for lane, used in enumerate(lanes):
                if all(last < spans[other][0] or first > spans[other][1] for other in used):
                    break
            else:
                lane = len(lanes)
                lanes.append([])
            lanes[lane].append(number)
            lane_of[number] = lane

        self._lanes_left = self.width - PAD - len(lanes) * LANE_SPACING
        label_width = _link_label_width(self.width, len(lanes))
        if label_width < MIN_LINK_LABEL:
            self.problems.append(
                f'board "{board.name}": too many section links run side by side for the block diagram; '
                "put linked sections next to each other, and a section with many links in the middle of the list"
            )
            label_width = MIN_LINK_LABEL

        self._paths = [_LinkPath(lane_of[number]) for number in range(len(links))]
        rows: dict[str, list[_Row]] = {section.name: [] for section in sections}
        for here, _, number, is_source in ends:
            names, source_name, target_name = links[number]
            joining, other_end = ("to", target_name) if is_source else ("from", source_name)
            self._check(names, label_width, f'section link "{names}"')
            self._check(other_end, label_width, f'section "{other_end}"')
            row = _Row(_split_lines(f"{names} {joining} {other_end}", label_width))
            rows[sections[here].name].append(row)
            if is_source:
                self._paths[number].source = row
            else:
                self._paths[number].target = row
        return rows

    def _place(self) -> None:
        """Sets every position in the whole diagram."""
        y = PAD + len(self._header) * LEADING + PAD
        for box in self._boxes:
            box.top = y
            text_height = (len(box.name_lines) + len(box.does_lines)) * LEADING + 2 * PAD
            left = right = box.top
            for index, far_end in enumerate(box.far_ends):
                far_end.top = left + (GAP if index else 0)
                left = far_end.top
                for row in far_end.rows:
                    left = row.place(left)
                left = far_end.bottom = max(left, far_end.top + len(far_end.lines) * LEADING + 2 * PAD)
            for row in box.link_rows:
                right = row.place(right)
            box.bottom = max(box.top + text_height, left, right)
            y = box.bottom + GAP

    def _show(self, first: int, last: int) -> None:
        """Limits the drawing to the sections from first up to, but not including, last."""
        self._first = first
        self._shown = self._boxes[first:last]
        if first:
            self._header = self._continued_header
        header_height = PAD + len(self._header) * LEADING + PAD
        self._body_top = self._shown[0].top if self._shown else header_height
        self._body_bottom = self._shown[-1].bottom + GAP if self._shown else header_height
        self._top = self._body_top - header_height
        self.height = self._body_bottom - self._top

    def split(self, available_width: float, available_height: float) -> list[Flowable]:
        if not self._may_split:
            return []
        end = self._first + len(self._shown)
        for middle in range(end - 1, self._first, -1):
            before, after = copy.copy(self), copy.copy(self)
            before._show(self._first, middle)
            after._show(middle, end)
            if before.height <= available_height:
                return [before, after]
        return []

    def wrap(self, available_width: float, available_height: float) -> tuple[float, float]:
        return self.width, self.height

    def draw(self) -> None:
        self.canv.setLineWidth(0.9)
        self.canv.setStrokeColor(black)
        self._box(FRAME_LEFT, self._top, self.width, self._body_bottom, BOARD_FILL)
        self._text(self._header, FRAME_LEFT + PAD, self._top + PAD, BOLD)
        for box in self._shown:
            self._box(SECTION_LEFT, box.top, SECTION_RIGHT, box.bottom, white)
            self._text(box.name_lines, SECTION_LEFT + PAD, box.top + PAD, BOLD)
            does_top = box.top + PAD + len(box.name_lines) * LEADING
            self._text(box.does_lines, SECTION_LEFT + PAD, does_top)
            for far_end in box.far_ends:
                fill = OTHER_BOARD_FILL if far_end.other_board else white
                self._box(0, far_end.top, FAR_END_RIGHT, far_end.bottom, fill)
                self._text(far_end.lines, PAD, far_end.top + PAD)
                for row in far_end.rows:
                    self._label(row, FAR_END_RIGHT + 4)
                    self._line(FAR_END_RIGHT, row.line_y, SECTION_LEFT, row.line_y)
                    if row.direction:
                        tip_x = SECTION_LEFT if row.direction > 0 else FAR_END_RIGHT
                        self._arrowhead(tip_x, row.line_y, row.direction)
            for row in box.link_rows:
                self._label(row, SECTION_RIGHT + 5)
        for path in self._paths:
            lane_x = self._lanes_left + path.lane * LANE_SPACING
            for row in (path.source, path.target):
                if self._body_top <= row.line_y <= self._body_bottom:
                    self._line(SECTION_RIGHT, row.line_y, lane_x, row.line_y)
                    if row is path.target:
                        self._arrowhead(SECTION_RIGHT, row.line_y)
            # On a split diagram, a lane that continues on the other page runs to the edge of this part.
            upper, lower = sorted((path.source.line_y, path.target.line_y))
            upper, lower = max(upper, self._body_top), min(lower, self._body_bottom)
            if upper < lower:
                self._line(lane_x, upper, lane_x, lower)

    def _y(self, y: float) -> float:
        """Turns a position in the whole diagram into the canvas's, which counts up from the bottom."""
        return self._body_bottom - y

    def _box(self, left: float, top: float, right: float, bottom: float, fill: Color) -> None:
        self.canv.setFillColor(fill)
        self.canv.rect(left, self._y(bottom), right - left, bottom - top, stroke=1, fill=1)
        self.canv.setFillColor(black)

    def _label(self, row: _Row, left: float) -> None:
        self._text(row.lines, left, row.line_y - LABEL_TO_LINE - len(row.lines) * LEADING)

    def _text(self, lines: list[str], left: float, top: float, font: str = REGULAR) -> None:
        self.canv.setFont(font, SIZE)
        for index, line in enumerate(lines):
            self.canv.drawString(left, self._y(top + index * LEADING + SIZE), line)

    def _line(self, x1: float, y1: float, x2: float, y2: float) -> None:
        self.canv.line(x1, self._y(y1), x2, self._y(y2))

    def _arrowhead(self, tip_x: float, y: float, direction: int = -1) -> None:
        """Points right if the direction is 1, and left if it is -1."""
        back_x = tip_x - direction * 2 * ARROW
        path = self.canv.beginPath()
        path.moveTo(tip_x, self._y(y))
        path.lineTo(back_x, self._y(y) + ARROW)
        path.lineTo(back_x, self._y(y) - ARROW)
        path.close()
        self.canv.drawPath(path, stroke=0, fill=1)
