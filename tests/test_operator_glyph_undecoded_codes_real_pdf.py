"""W0s on fonts whose operator codes are UNDECODABLE, not mislabelled digits.

Real papers, DOIs recorded:

* ``10.1177/1948550619900570`` (corpus ``escicheck/chen_2020_spps.pdf``). Page 1
  prints ``(N = 1,555)`` and ``(d = −0.57 to −0.68)``. The minus and the equals
  sign are drawn by a three-glyph font (``AdvP4C4E74``): the minus has no
  character map (the layout channel reads ``(cid:2)``, the text channel emits the
  raw code U+0002) and the equals sign is labelled ``¼`` in both channels. So the text path
  delivered ``(N ¼ 1,555)`` and ``(d ¼ \\x020.57 to \\x020.68)`` -- 263 minus
  signs and 151 equals signs in one paper that a statistics checker skips.
* ``10.1177/1948550620948973`` (corpus ``escicheck/ziano_2020_spps.pdf``), same
  font family, same defect.

W0s already corrected operator glyphs on two-origin evidence (declared font +
rendered bar), but its candidate test admitted only fonts whose codes are
digits or ASCII punctuation, so these fonts were never examined. Measured
2026-11-30 at v2.4.162 (`extract_to_dir`): chen 264 control characters before a
number and 151 ``¼``; ziano 35 and 74.

The correction stays two-origin: (A) the font draws only a handful of codes,
each a number label or no code at all, beside a text font that draws the document's digits;
(B) the rendered ink of every sampled occurrence is one bar (minus) or two
(equals). The text-channel code each glyph arrives as is read from the text
channel itself at the glyph's own position, never assumed.
"""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path

import pytest

from docpluck.glyph_evidence import EQUALS, MINUS, operator_font_candidates
from docpluck.testing import require_corpus_pdf

QUARTER = "\N{VULGAR FRACTION ONE QUARTER}"  # the paper's `=`, as its font labels it


class _Page:
    def __init__(self, chars):
        self.chars = chars


class _Layout:
    def __init__(self, chars):
        self.pages = [_Page(chars)]


def _chars(font: str, codes: dict[str, int]) -> list[dict]:
    out = []
    for code, n in codes.items():
        out += [{"text": code, "fontname": font}] * n
    return out


# ── signal A: which fonts are examined at all ──────────────────────────────

def test_a_tiny_font_of_undecodable_codes_is_a_candidate():
    body = _chars("Body", {d: 20 for d in "0123456789"})
    sus = _chars("AdvP4C4E74", {"(cid:2)": 263, QUARTER: 151, "(cid:3)": 2})
    assert "AdvP4C4E74" in operator_font_candidates(_Layout(body + sus))


def test_a_large_undecodable_font_is_not_a_candidate():
    # A symbol font with many glyphs is a text font, not an operator font.
    body = _chars("Body", {d: 20 for d in "0123456789"})
    sus = _chars("Sym", {f"(cid:{i})": 5 for i in range(2, 12)})
    assert "Sym" not in operator_font_candidates(_Layout(body + sus))


def test_an_undecodable_font_with_a_letter_is_not_a_candidate():
    body = _chars("Body", {d: 20 for d in "0123456789"})
    sus = _chars("Mixed", {"(cid:2)": 5, "a": 5})
    assert "Mixed" not in operator_font_candidates(_Layout(body + sus))


def test_no_body_digits_means_no_candidate():
    sus = _chars("AdvP4C4E74", {"(cid:2)": 263, QUARTER: 151})
    assert operator_font_candidates(_Layout(sus)) == {}


# ── the real papers, on the corpus text path ───────────────────────────────

def _extract(rel: str) -> tuple[str, dict]:
    from docpluck import extract_to_dir

    pdf = require_corpus_pdf(rel)
    with tempfile.TemporaryDirectory() as d:
        extract_to_dir([pdf], d)
        txt = Path(d, pdf.stem + ".txt").read_text(encoding="utf-8")
        side = json.loads(Path(d, pdf.stem + ".json").read_text(encoding="utf-8"))
    return txt, side


@pytest.fixture(scope="module")
def chen():
    return _extract("escicheck/chen_2020_spps.pdf")


@pytest.fixture(scope="module")
def ziano():
    return _extract("escicheck/ziano_2020_spps.pdf")


def _flat(txt: str) -> str:
    return re.sub(r"\s+", " ", txt)


def test_chen_abstract_matches_the_printed_page(chen):
    txt = _flat(chen[0])
    # page 1, read from the 150-dpi raster 2026-11-30
    assert "(N = 1,555)" in txt
    assert "(d = -0.57 to -0.68)" in txt
    assert "(d = -0.18 to -0.67)" in txt
    assert "(d = -0.14 to 0.02)" in txt


def test_chen_no_minus_reaches_the_consumer_as_a_control_code(chen):
    txt = chen[0]
    # U+0002 is this paper's minus. Its U+0003 is a multiplication sign (page 3
    # prints "4 (scenario) x 3 (condition)") -- not a bar, so it correctly stays.
    assert len(re.findall(r"\x02\s?\.?\d", txt)) == 0
    assert QUARTER not in txt


def test_chen_evidence_names_the_proven_pairs():
    from docpluck.extract_layout import extract_pdf_layout

    pdf = require_corpus_pdf("escicheck/chen_2020_spps.pdf")
    ev = extract_pdf_layout(pdf.read_bytes()).glyph_evidence
    assert ev is not None
    assert ev.proven.get(("AdvP4C4E74", "(cid:2)")) == MINUS
    assert ev.proven.get(("AdvP4C4E74", QUARTER)) == EQUALS
    # only the code-less glyph needs a text code; QUARTER is the same in both channels
    assert ev.text_code == {("AdvP4C4E74", "(cid:2)"): "\x02"}
    # the U+0003 glyph is a multiplication sign in this paper: refused, never guessed
    assert ev.unresolved[("AdvP4C4E74", "(cid:3)")].startswith("raster_not_a_bar")


def test_ziano_abstract_matches_the_printed_page(ziano):
    txt = _flat(ziano[0])
    # page 1 abstract, read from the raster 2026-11-30
    assert "(total N = 1,573;" in txt
    assert QUARTER not in ziano[0]


def test_ziano_table_3_keeps_its_negative_values(ziano):
    # Page 5, Table 3, read from the raster 2026-11-30. In THIS paper the minus is
    # the font's code 3 (chen's code 3 is a multiplication sign): evidence is per
    # document, never carried over from another paper.
    txt = _flat(ziano[0])
    for printed in ("[-.13, .19]", "[-.12, .20]", "[-.02, .30]", "[-.19, .13]", "-0.24"):
        assert printed in txt, printed
    assert len(re.findall(r"[\x02\x03]\s?\.?\d", ziano[0])) == 0
