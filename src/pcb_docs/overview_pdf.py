"""Lays out the functional overview.

Every text size is fixed, and none is below SMALL, so all printed text meets the 2 mm rule. Content
that doesn't fit is reported, never shrunk.
"""

import io
from datetime import date
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor, black
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate,
    CondPageBreak,
    Flowable,
    Frame,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.platypus.doctemplate import LayoutError

from pcb_docs.diagram import BoardDiagram, problems_in_undrawn_names
from pcb_docs.fonts import BOLD, REGULAR, SMALL, SMALL_LEADING
from pcb_docs.model import Output, Overview, PowerPath

MARGIN = 36.0
PAGE_WIDTH, PAGE_HEIGHT = letter
WIDTH = PAGE_WIDTH - 2 * MARGIN
FOOTER_BOTTOM = 26.0

BODY = ParagraphStyle("body", fontName=REGULAR, fontSize=11, leading=14.5)
NOTE = ParagraphStyle("note", fontName=REGULAR, fontSize=SMALL, leading=SMALL_LEADING)
HEADING = ParagraphStyle(
    "heading", fontName=BOLD, fontSize=13, leading=17, spaceBefore=12, spaceAfter=5, keepWithNext=1
)
NOTE_ABOVE = ParagraphStyle("note above", parent=NOTE, spaceAfter=6, keepWithNext=1)
SPLIT_HEADING = ParagraphStyle("split heading", parent=HEADING, keepWithNext=0)
SPLIT_NOTE_ABOVE = ParagraphStyle("split note above", parent=NOTE_ABOVE, keepWithNext=0)
COLUMN_HEAD = ParagraphStyle("column head", parent=NOTE, fontName=BOLD)
TITLE = ParagraphStyle("title", fontName=BOLD, fontSize=17, leading=22, spaceAfter=6)


MAX_PAGES = 2
TOO_LONG = "the overview needs more than two pages; shorten the text or show fewer items, as it is never shrunk to fit"


def render(overview: Overview, built: date) -> tuple[bytes, list[str]]:
    """Makes the PDF, and lists anything that doesn't fit. Use the PDF only if that list is empty."""
    problems = [text for board in overview.boards for text in BoardDiagram(board, overview, WIDTH).problems]
    problems += problems_in_undrawn_names(overview, WIDTH)
    problems = list(dict.fromkeys(problems))  # A board link is drawn on both of its boards.
    # Diagrams and tables read best in one piece, so split them between pages only if that's needed to fit.
    for split_diagrams, split_tables in ((False, False), (False, True), (True, False), (True, True)):
        try:
            _, page_count = _build(overview, built, split_diagrams, split_tables, page_total=0)
            if page_count <= MAX_PAGES:
                pdf, _ = _build(overview, built, split_diagrams, split_tables, page_total=page_count)
                return pdf, problems
        except LayoutError:  # One item, such as a diagram or a table row, is taller than a page.
            pass
    return b"", [*problems, TOO_LONG]


def _build(
    overview: Overview, built: date, split_diagrams: bool, split_tables: bool, page_total: int
) -> tuple[bytes, int]:
    """Lays out the PDF and counts its pages. The count is needed first, for "Page 1 of 2"."""
    boards = ", ".join(f"{board.name} {board.version}" for board in overview.boards)

    def footer(page: int) -> Paragraph:
        text = f"{overview.name} functional overview · {boards} · {built} · Page {page} of {page_total}"
        return Paragraph(escape(text), NOTE)

    _, footer_height = footer(99).wrap(WIDTH, PAGE_HEIGHT)
    bottom = FOOTER_BOTTOM + footer_height + 10

    def draw_footer(canvas: Canvas, document: BaseDocTemplate) -> None:
        paragraph = footer(document.page)
        paragraph.wrap(WIDTH, PAGE_HEIGHT)
        paragraph.drawOn(canvas, MARGIN, FOOTER_BOTTOM)
        canvas.setLineWidth(0.5)
        canvas.line(MARGIN, bottom - 5, MARGIN + WIDTH, bottom - 5)

    height = PAGE_HEIGHT - MARGIN - bottom
    frame = Frame(MARGIN, bottom, WIDTH, height, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    buffer = io.BytesIO()
    document = BaseDocTemplate(
        buffer, pagesize=letter, title=f"{overview.name} functional overview", author="", invariant=1
    )
    document.addPageTemplates(PageTemplate(frames=[frame], onPage=draw_footer))
    document.build(_content(overview, split_diagrams, split_tables))
    return buffer.getvalue(), document.page


def _content(overview: Overview, split_diagrams: bool, split_tables: bool) -> list[Flowable]:
    legend = "Off-board connections are on the left. Section links are on the right; arrows show signal direction."
    if overview.board_links:
        legend += " Shaded boxes on the left are sections of the project's other boards."
    content: list[Flowable] = [
        Paragraph(escape(f"Functional overview: {overview.name}"), TITLE),
        Paragraph(escape(overview.purpose), BODY),
        Paragraph("Block diagram", HEADING),
        # Keeping this with a diagram that may split would move the whole diagram to the next page.
        Paragraph(legend, SPLIT_NOTE_ABOVE if split_diagrams else NOTE_ABOVE),
    ]
    for board in overview.boards:
        content += [BoardDiagram(board, overview, WIDTH, split_diagrams), Spacer(0, 8)]
    for part in (_power_path(overview.power, split_tables), _failure_behavior(overview.outputs, split_tables)):
        if split_tables:  # Nothing holds a heading to its table then, so make room for the table's start.
            content.append(CondPageBreak(_height_to_first_row(part)))
        content += part
    return content


def _height_to_first_row(part: list[Flowable]) -> float:
    """The height of a heading and what follows it, up to the end of a table's first row."""
    height = 0.0
    for item in part:
        _, whole = item.wrap(WIDTH, PAGE_HEIGHT)
        first_rows = sum(item._rowHeights[:2]) if isinstance(item, Table) else whole  # type: ignore[attr-defined]
        height += item.getSpaceBefore() + first_rows + item.getSpaceAfter()
    return height


def _power_path(power: PowerPath, may_split: bool) -> list[Flowable]:
    heading, note = (SPLIT_HEADING, SPLIT_NOTE_ABOVE) if may_split else (HEADING, NOTE_ABOVE)
    supply = f"Supply: {power.source} ({power.voltage})"
    return [
        Paragraph("Power path", heading),
        Paragraph(escape(supply), note),
        Paragraph(escape(f"Fuse: {power.fuse}"), note),
        _table(
            ("Rail", "Voltage", "Comes from", "Feeds"),
            [(rail.name, rail.voltage, rail.source, ", ".join(rail.feeds)) for rail in power.rails],
            (0.17, 0.2, 0.18, 0.45),
        ),
    ]


def _failure_behavior(outputs: tuple[Output, ...], may_split: bool) -> list[Flowable]:
    heading = Paragraph("When something fails", SPLIT_HEADING if may_split else HEADING)
    if not outputs:
        return [heading, Paragraph("This project has no outputs.", NOTE)]
    return [
        heading,
        _table(
            ("Output", "When power fails", "When the controller fails"),
            [(f"{o.name} ({o.section})", o.on_power_loss, o.on_controller_failure) for o in outputs],
            (0.26, 0.32, 0.42),
        ),
    ]


def _table(head: tuple[str, ...], rows: list[tuple[str, ...]], shares: tuple[float, ...]) -> Table:
    cells = [[Paragraph(escape(text), COLUMN_HEAD) for text in head]]
    cells += [[Paragraph(escape(text), NOTE) for text in row] for row in rows]
    style = TableStyle(
        [
            ("GRID", (0, 0), (-1, -1), 0.6, black),
            ("BACKGROUND", (0, 0), (-1, 0), HexColor("#e3e7eb")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]
    )
    return Table(cells, colWidths=[share * WIDTH for share in shares], repeatRows=1, style=style)
