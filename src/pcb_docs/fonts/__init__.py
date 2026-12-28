"""The font used in every PDF. DejaVu Sans, under the licence in LICENSE_DEJAVU."""

from pathlib import Path

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

REGULAR = "DejaVuSans"
BOLD = "DejaVuSans-Bold"

# The smallest text in any PDF. Even a lower-case "x" is 2 mm tall at this size.
SMALL = 10.5
SMALL_LEADING = 13.0


def _register(name: str) -> TTFont:
    font = TTFont(name, str(Path(__file__).parent / f"{name}.ttf"))
    pdfmetrics.registerFont(font)
    return font


_FONTS = [_register(REGULAR), _register(BOLD)]


def missing_characters(text: str) -> list[str]:
    """The characters in text that the PDF couldn't show, in the order they first appear."""
    return [c for c in dict.fromkeys(text) if any(ord(c) not in font.face.charToGlyph for font in _FONTS)]
