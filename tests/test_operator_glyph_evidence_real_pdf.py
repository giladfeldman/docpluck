"""W0s -- operator glyphs the text layer labels as digits, corrected on two-origin evidence.

Real paper, DOI recorded: ``10.5465/amj.2016.1196`` (corpus ``aom/amj_1.pdf``).
Page 15 prints ``(b = −0.04, SE = 0.06, t = −0.63, p = .528)``; every extractor
reads ``(b 5 20.04, SE 5 0.06, t 5 20.63, p 5 .528)`` because ``=`` and ``−`` are
drawn by a five-glyph font whose character map says ``5`` and ``2``.

Measured 2026-09-27, every glyph of that font rasterized: 336/336 ``5`` render
as two bars (``=``), 190/190 ``2`` as one bar (``−``); ``,`` ``3`` ``;`` render as
neither and stay UNRESOLVED.
"""

from __future__ import annotations

import re

import pytest

from docpluck.glyph_evidence import (
    EQUALS,
    MINUS,
    classify_bar_shape,
    resolve_token,
)
from docpluck.testing import require_corpus_pdf


def _pixels(rows: list[str]) -> tuple[int, int, bytes]:
    h, w = len(rows), len(rows[0])
    return w, h, bytes(0 if ch == "#" else 255 for r in rows for ch in r)


# ── the shape test: what it accepts and, more importantly, what it refuses ──

def test_one_interior_bar_is_a_minus():
    rows = ["." * 20] * 8 + ["." + "#" * 18 + "."] * 2 + ["." * 20] * 8
    assert classify_bar_shape(*_pixels(rows)) == MINUS


def test_two_interior_bars_are_equals():
    bar = "." + "#" * 18 + "."
    rows = ["." * 20] * 5 + [bar] * 2 + ["." * 20] * 3 + [bar] * 2 + ["." * 20] * 5
    assert classify_bar_shape(*_pixels(rows)) == EQUALS


def test_a_tall_stroke_figure_is_refused():
    # A digit: ink over most of the glyph height. Must never pass as a bar.
    rows = ["." * 10] + [".." + "#" * 6 + ".."] * 14 + ["." * 10]
    assert classify_bar_shape(*_pixels(rows)) is None


def test_ink_touching_the_crop_edge_is_a_neighbour_not_the_glyph():
    # 10.5465/amj.2016.1196 p23: a descender from the line above sat in the crop.
    rows = ["####......"] + ["." * 10] * 6 + [".########."] * 2 + ["." * 10] * 6
    assert classify_bar_shape(*_pixels(rows)) == MINUS


def test_mixed_layout_evidence_is_refused_not_guessed():
    index = {"5": [("(b", "20.04,", ((0, "="),)), ("(b", "20.04,", ())]}
    assert resolve_token("5", "(b", "20.04,", index) == ("5", "refused")


def test_a_bare_isolated_digit_does_not_outvote_an_exact_context():
    index = {"5": [("(b", "20.04,", ((0, "="),)), (None, None, ())]}
    assert resolve_token("5", "(b", "20.04,", index) == ("=", "fixed")


# ── the real paper, end to end ──────────────────────────────────────────────

@pytest.fixture(scope="module")
def amj_md() -> str:
    from docpluck.render import render_pdf_to_markdown

    pdf = require_corpus_pdf("aom/amj_1.pdf")
    md = render_pdf_to_markdown(pdf.read_bytes())
    return md if isinstance(md, str) else md[0]


def test_amj_body_sentence_matches_the_printed_page(amj_md):
    assert "(b = -0.04, SE = 0.06, t = -0.63, p = .528)" in amj_md
    assert "t 5 20.63" not in amj_md


def test_amj_correlation_table_carries_its_negative_correlations(amj_md):
    tables = "".join(re.findall(r"<table.*?</table>", amj_md, re.S))
    # p13 prints r = −.48** between D1 and D2; before W0s it was `2.48**`.
    assert "<td>-.48**</td>" in tables
    assert "<td>2.48**</td>" not in tables


def test_amj_evidence_proves_only_the_bar_shaped_codes():
    from docpluck.extract_layout import extract_pdf_layout

    pdf = require_corpus_pdf("aom/amj_1.pdf")
    ev = extract_pdf_layout(pdf.read_bytes()).glyph_evidence
    assert ev is not None
    assert ev.proven == {("AdvOT463cc31e", "2"): MINUS, ("AdvOT463cc31e", "5"): EQUALS}
    # `<`, `3` and `;` are not bars; they must stay as declared, never guessed.
    assert {c for (f, c) in ev.unresolved if f == "AdvOT463cc31e"} == {",", "3", ";"}
    # Since 2.4.163 a font of code-less `(cid:N)` glyphs is examined too: amj's
    # one `(cid:1)` in AdvPS697C is not a bar, so it is refused, not rewritten.
    assert set(ev.unresolved) - {("AdvOT463cc31e", c) for c in ",3;"} == {("AdvPS697C", "(cid:1)")}
    assert ev.unresolved[("AdvPS697C", "(cid:1)")].startswith("raster_not_a_bar")


def test_no_neighbour_match_falls_back_to_the_whole_document_and_refuses_mixed():
    # Sonnet review 2026-09-27: when a genuine digit's own layout record drops out
    # (the channels tokenised its neighbours differently), isolated proven glyphs
    # must not decide it. The whole document's instances must agree.
    index = {"5": [(None, None, ((0, "="),)), ("Study", "was", ())]}
    assert resolve_token("5", "Experiment", "showed", index) == ("5", "refused")


def test_a_figure_filling_its_box_is_refused_even_beside_a_rule():
    # 10.1038/s41598-023-50588-1 p4: digits of a stacked fraction's denominator
    # fill their box and a fraction rule crosses it. Dropping edge-touching ink
    # left only the rule, and `2`/`6` were "proven" minus signs (2026-09-27).
    rows = ["..####.."] * 3 + ["########"] + ["..####.."] * 3
    assert classify_bar_shape(*_pixels(rows)) is None


def test_sci_rep_fraction_digits_are_not_proven_operators():
    from docpluck.extract_layout import extract_pdf_layout

    pdf = require_corpus_pdf("nature/sci_rep_2.pdf")  # 10.1038/s41598-023-50588-1
    ev = extract_pdf_layout(pdf.read_bytes()).glyph_evidence
    assert ev is not None and ev.proven == {}


# ── a raster failure: the evidence is missing, so nothing is corrected ──

def _amj_layout():
    from docpluck.extract_layout import extract_pdf_layout

    pdf = require_corpus_pdf("aom/amj_1.pdf")
    return extract_pdf_layout(pdf.read_bytes())


def test_a_healthy_run_records_no_raster_failure():
    # Control for the forced-failure test below: on a machine where pdftoppm
    # works, no pair is unresolved BECAUSE rasterizing failed.
    ev = _amj_layout().glyph_evidence
    assert ev is not None and ev.proven
    assert not [r for r in ev.unresolved.values() if r.startswith("raster_failed:")]


def test_a_raster_failure_leaves_the_text_exactly_as_declared(monkeypatch):
    """`pdftoppm` present but failing on the page: the rendered-ink signal is
    missing, so W0s has one origin, not two, and must not fire -- the sentence
    goes out as the file declares it, and the failure is named per pair."""
    import docpluck.glyph_evidence as ge
    from docpluck.normalize import NormalizationLevel, normalize_text

    def _fail(*_a, **_k):
        raise OSError("forced raster failure")

    monkeypatch.setattr(ge, "_raster_shape", _fail)
    layout = _amj_layout()
    ev = layout.glyph_evidence
    assert ev is not None
    assert ev.proven == {}
    reasons = {code: ev.unresolved.get((font, code)) for (font, code) in ev.unresolved}
    assert reasons["2"] == "raster_failed:OSError"
    assert reasons["5"] == "raster_failed:OSError"

    declared = "(b 5 20.04, SE 5 0.06, t 5 20.63, p 5 .528)"
    assert ge.apply_to_document_text(declared, layout) == (declared, 0, 0)
    out, report = normalize_text(declared, NormalizationLevel.academic, layout=layout)
    assert "W0s_operator_glyph_layout" not in report.steps_changed
    assert "t 5 20.63" in out
