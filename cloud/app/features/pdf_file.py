"""A tidy PDF of what he asked for: a title, words, one table, and a sum.

Arabic is written joined and from the right, English from the left, and a line that mixes them
keeps each in its order; a table in Arabic starts from the right. The page takes the direction of
most of its own words (`reads_right_to_left`), whatever language he asked in. Nothing on it says who made it: it is his,
to send. The font is kept beside the server (`assets/fonts`, SIL Open Font License) and only the
letters used go in the file.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any, FrozenSet, List, NamedTuple, Optional, Sequence, Tuple

from fpdf import FPDF
from fpdf.enums import XPos, YPos
from fpdf.errors import FPDFException
from fpdf.fonts import FontFace

from app.brain import lang

_FONTS = Path(__file__).resolve().parent.parent / "assets" / "fonts"
_REGULAR, _BOLD = _FONTS / "IBMPlexSansArabic-Regular.ttf", _FONTS / "IBMPlexSansArabic-Bold.ttf"
_FONT = "plex"
_INK, _SOFT, _LINE, _HEAD = (28, 32, 40), (110, 116, 128), (205, 210, 218), (240, 243, 247)
_SIZE, _LEADING, _MARGIN = 11.0, 6.4, 18.0
# More columns than this and the page is turned on its side.
_WIDE = 6
# A table is laid out cell by cell: more than this is a spreadsheet's work, not a page's.
MAX_CELLS = 6000
MAX_CHARS = 40_000


class CannotWrite(ValueError):
    """The file cannot be made; ``why``: ``letters`` (a writing the font does not have), ``size``."""

    def __init__(self, why: str, letters: str = ""):
        super().__init__(why)
        self.why, self.letters = why, letters


class Grid(NamedTuple):
    head: Sequence[str]
    rows: Sequence[Sequence[str]]


@lru_cache(maxsize=1)
def _known() -> FrozenSet[int]:
    from fontTools.ttLib import TTFont
    return frozenset(TTFont(str(_REGULAR), lazy=True).getBestCmap())


def _clean(text: Any) -> str:
    """The text as the font can write it. A sign or an emoji it does not have is left out; a letter
    it does not have is never dropped in silence (a client's name in Chinese): CannotWrite."""
    said = unicodedata.normalize("NFC", str(text or "")).replace("\t", " ").replace("\u00a0", " ")
    lost = {c for c in said if c != "\n" and ord(c) not in _known()}
    letters = sorted(c for c in lost if unicodedata.category(c)[0] in "LN")
    if letters:
        raise CannotWrite("letters", "".join(letters[:10]))
    kept = "".join(c for c in said if c not in lost)
    return re.sub(r" {2,}", " ", kept) if lost else kept


def reads_right_to_left(text: str) -> bool:
    """Whether the page is an Arabic one: by most of its words, since an English invoice may name an
    Arab client and an Arabic offer is full of English names."""
    arabic, latin = (len(re.findall(rf"[{letters}]+", text)) for letters in ("\u0621-\u064A", "A-Za-z"))
    return arabic > latin or (arabic == latin and lang.of(text) == lang.AR)


class _Page(FPDF):
    # Only bold is read in his words: «--» and «__» are ordinary in an address or a file's name.
    MARKDOWN_MARKERS = (FPDF.MARKDOWN_BOLD_MARKER,)
    MARKDOWN_ESCAPE_CHARACTER = "\ue000"

    def footer(self) -> None:
        if self.pages_count < 2:
            return
        self.set_y(-14)
        self.set_font(_FONT, size=8)
        self.set_text_color(*_SOFT)
        self.cell(0, 6, str(self.page_no()), align="C")


def _began(title: str, rtl: bool, wide: bool) -> _Page:
    page = _Page(orientation="landscape" if wide else "portrait", format="A4")
    page.set_margins(_MARGIN, _MARGIN)
    page.set_auto_page_break(True, margin=_MARGIN)
    page.add_font(_FONT, "", str(_REGULAR))
    page.add_font(_FONT, "B", str(_BOLD))
    page.set_text_shaping(True, direction="rtl" if rtl else "ltr")
    page.set_title(title)
    page.set_lang("ar" if rtl else "en")
    page.add_page()
    return page


def _write(page: _Page, text: str, rtl: bool, *, size: float = _SIZE, bold: bool = False, after: float = 1.6,
           indent: float = 0.0, colour: Tuple[int, int, int] = _INK) -> None:
    page.set_font(_FONT, "B" if bold else "", size)
    page.set_text_color(*colour)
    if not rtl:
        page.set_x(page.l_margin + indent)
    page.multi_cell(page.epw - indent, _LEADING * size / _SIZE, text, align="R" if rtl else "L", markdown=not bold,
                    new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    page.ln(after)


def _item(page: _Page, mark: str, text: str, rtl: bool) -> None:
    """A point of a list: its mark at the edge the reading starts from, its words beside it."""
    page.set_font(_FONT, size=_SIZE)
    page.set_text_color(*_INK)
    if page.will_page_break(_LEADING):
        page.add_page()
    top, step = page.get_y(), 7.0
    page.set_x(page.w - page.r_margin - step if rtl else page.l_margin)
    page.cell(step, _LEADING, mark, align="R" if rtl else "L")
    page.set_xy(page.l_margin, top)
    _write(page, text, rtl, indent=step, after=0.8)


def _widths(page: _Page, grid: Grid) -> List[float]:
    """Each column as wide as its longest cell asks, none so narrow or so wide that the others suffer."""
    page.set_font(_FONT, "B", _SIZE - 1)
    asks = [max(page.get_string_width(cell) for cell in column) + 7
            for column in zip(grid.head, *grid.rows)]
    fair = page.epw / len(asks)
    return [min(max(a, fair * 0.45), fair * 2.2) for a in asks]


def _grid(page: _Page, grid: Grid, rtl: bool, total: Optional[Tuple[str, str]] = None) -> None:
    turn = (lambda row: list(row)[::-1]) if rtl else list
    grid = Grid(turn(grid.head), [turn(r) for r in grid.rows])
    page.set_draw_color(*_LINE)
    page.set_line_width(0.2)
    widths = _widths(page, grid)
    page.set_font(_FONT, size=_SIZE - 1)
    page.set_text_color(*_INK)
    with page.table(col_widths=widths, width=page.epw, line_height=_LEADING, padding=(1.4, 2.4),
                    text_align="RIGHT" if rtl else "LEFT",
                    headings_style=FontFace(emphasis="BOLD", color=_INK, fill_color=_HEAD)) as table:
        table.row(grid.head)
        for r in grid.rows:
            table.row(r)
        if total is not None:
            bold = FontFace(emphasis="BOLD", fill_color=_HEAD)
            row = table.row()
            cells = [(total[0], len(grid.head) - 1), (total[1], 1)]
            for text, span in reversed(cells) if rtl else cells:
                row.cell(text, colspan=span, style=bold)
    page.ln(4)


_HEADING = re.compile(r"#{1,6}\s+(.*)")
_POINT = re.compile(r"[-*•]\s+(.*)")
_STEP = re.compile(r"([0-9٠-٩]{1,3})[.)]\s+(.*)")
_RULE = re.compile(r"[-*_—=\s]{3,}")
_PIPES = re.compile(r"\|.*\|")


def _cells(line: str) -> List[str]:
    return [c.strip().replace("**", "") for c in line.strip().strip("|").split("|")]


def _words(page: _Page, text: str, rtl: bool) -> None:
    """His words as she wrote them: headings, points, steps, bold and a table of «|» laid out, the
    lines of a paragraph kept as lines (an address, a signature)."""
    lines = [ln.strip() for ln in text.split("\n")]
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if not line:
            page.ln(1.6)
        elif _PIPES.fullmatch(line):
            rows = [_cells(line)]
            while i < len(lines) and _PIPES.fullmatch(lines[i]):
                if not re.fullmatch(r"[|:\-\s]+", lines[i]):
                    rows.append(_cells(lines[i]))
                i += 1
            size = len(rows[0])
            _grid(page, Grid(rows[0], [(r + [""] * size)[:size] for r in rows[1:]]), rtl)
        elif found := _HEADING.fullmatch(line):
            _write(page, found.group(1).replace("**", ""), rtl, size=13.5, bold=True, after=1.2)
        elif found := _POINT.fullmatch(line):
            _item(page, "•", found.group(1), rtl)
        elif found := _STEP.fullmatch(line):
            _item(page, f"{found.group(1)}.", found.group(2), rtl)
        elif _RULE.fullmatch(line):
            page.set_draw_color(*_LINE)
            page.line(page.l_margin, page.get_y() + 1, page.w - page.r_margin, page.get_y() + 1)
            page.ln(4)
        else:
            _write(page, line, rtl, after=0.4)


def make(title: str, text: str = "", grid: Optional[Grid] = None, *,
         total: Optional[Tuple[str, str]] = None, closing: str = "") -> bytes:
    """The PDF's bytes: ``title``, ``text``, ``grid`` with ``total`` (its name, its value) under it,
    then ``closing``. CannotWrite when it cannot be made whole."""
    title, text, closing = _clean(title).strip(), _clean(text).strip(), _clean(closing).strip()
    if grid is not None:
        grid = Grid([_clean(h) for h in grid.head], [[_clean(c) for c in r] for r in grid.rows])
        if len(grid.head) * len(grid.rows) > MAX_CELLS:
            raise CannotWrite("size")
    if len(text) + len(closing) > MAX_CHARS:
        raise CannotWrite("size")
    rtl = reads_right_to_left(" ".join([title, text, closing, *(grid.head if grid else ())]))
    page = _began(title, rtl, grid is not None and len(grid.head) > _WIDE)
    try:
        _write(page, title, rtl, size=19, bold=True, after=3)
        if text:
            _words(page, text, rtl)
            page.ln(2)
        if grid is not None:
            _grid(page, grid, rtl, total)
        if closing:
            _words(page, closing, rtl)
        return bytes(page.output())
    except FPDFException as exc:
        # A cell longer than a page, more columns than fit: no half of a file is sent.
        raise CannotWrite("size") from exc
