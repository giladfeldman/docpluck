"""
docpluck.sections — section identification for academic papers.

See an internal design doc.

Public API: extract_sections, SectionedDocument, Section, SectionLabel,
Confidence, DetectedVia, SECTIONING_VERSION.
"""

import re
from typing import Literal

from ..normalize import NormalizationLevel
from .taxonomy import SectionLabel, Confidence, DetectedVia
from .types import Section, SectionedDocument, sectioning_text_id

# A code-less (`(cid:N)` -> U+0001-U+0008) or number-labelled (`¼`) operator
# glyph's trace in the raw text: the only papers that need W0s's layout pass
# on the public sections path (see `extract_sections`).
_OPERATOR_GLYPH_TRACE = re.compile(r"[\x01-\x08\u00bc]")

SECTIONING_VERSION = "1.2.11"  # v1.2.11 (2026-12-01, v2.4.163): the public PDF path repairs proven code-less / number-labelled operator glyphs (W0s) when the raw text carries their trace; a layout-less caller previously kept them broken. Previous: v1.2.10 (2026-11-13, v2.4.160): Section.pages maps page starts through rewritten text (boundary_offsets); an unmappable or out-of-order page start fails closed to () and is counted as section_pages_unmappable. Previous: v1.2.9 (v2.4.156): a wrapped "Supplemental Materials." no longer opens a section; an unheaded abstract of 1200-1500 characters is kept; group, bare-surname and full-first-name authors start a reference entry; reference numbers split from their entries are paired back via the layout. Previous: v1.2.8 (v2.4.155): references found under a German "Literatur" heading, as an unheaded numbered list of reference entries, and under a "References" heading that follows an abbreviation list; "Literature Survey" is a literature review, not the bibliography; a numbered appendix label opens its appendix whatever the previous paragraph ended with, and a lettered panel ("Appendix 5A.") stays inside its appendix. # v1.2.7 (v2.4.155): a CRediT contribution line ("Funding acquisition: ...", "Methodology: ..." inside a role list) is never a canonical heading. # v1.2.6 (v2.4.152): DOCX and HTML normalized_text IS normalized now (it was the raw markup reconstruction); markup heading hints are carried to the normalized offsets by sections/_offsets.line_offset_mapper. # v1.2.5 (v2.4.137): THE HEADING GUARD SKIPS PAGE BREAKS AND CONTROL CHARACTERS. _prior_paragraph_is_sentence_terminated is the corroboration a canonical heading needs when only 'preceded by a blank line' admits it; its walk covered space/tab/newline and nothing else. F0 deliberately KEEPS the form feed (L-052), so a heading first on a page had a bare form feed before it and was rejected; pdftotext glues control characters onto real lines, so a running header ending 'et al.' + U+0008 was rejected too. Neither is evidence that a sentence was left unfinished. SKIPPING IS NOT ADMITTING: the character underneath must still be a real terminator, which is what keeps the guard's founding case -- a column-wrapped CRediT list ending in a semicolon -- rejected. Measured blast radius over 30 held-out PMC papers: 39 canonical headings are rejected by this guard and EXACTLY 3 are furniture-blocked (1 backspace, 2 form feeds); the other 36 (20 by a letter, 9 by a comma, 6 by semicolon / paren / colon / digit) are unchanged. ALSO IN THIS VERSION: the boundary-aware truncation pass, disabled in v1.6.1 by setting _NO_TRUNCATE = set(SectionLabel) -- a set holding EVERY label, so the loop's first statement always continued -- had been UNREACHABLE ever since. ~45 lines deleted; is_section_boundary is kept, tested, and now DECLARED as having no production call site.  # # v1.2.4 (v2.4.124): the keywords-branch cut must leave keyword CONTENT behind. _synthesize_introduction_if_bloated_front_matter cut the keywords span at the FIRST blank-line paragraph break; Taylor & Francis serialises the block as KEYWORDS / blank / values, so that break sits between the LABEL and its own VALUES. xiao_2021_crsp therefore produced a 10-character keywords section holding only its own label, while its values became the synthesized Introduction opening line -- the document reads as though the keyword list were the Introduction first sentence. The cut now scans forward past any break whose kept span holds no non-blank line other than the metadata LABEL itself (_is_metadata_label_line, resolved through the canonical taxonomy rather than a private word list). Degenerate spans (label only, or no break at all) bail out unchanged instead of manufacturing an empty section. NOTE: render.py _demote_metadata_label_headings previously blamed this symptom on R4 column-aware extraction reordering the front-matter -- WRONG on both counts (the raw text has label and values adjacent and in order, and the word Introduction does not occur in that paper source at all; the heading is synthesized). That comment is corrected in the same change.  # v1.2.3 (v2.4.105): taxonomy gains Sage/APA back-matter heading variants — "declaration of conflicting interests" (conflict_of_interest), "authorship declaration" (author_contributions), "orcid ids" (author_note). These rendered as body text on ip_feldman/PSPB because they immediately precede their paragraph (no blank line) so only canonical-heading recognition can promote them. Only the plural "orcid ids" heading form is canonical (a bare/inline "ORCID:" is not, to avoid false-matching an identifier line).


def _detect_format(file_bytes: bytes) -> str:
    if file_bytes[:5] == b"%PDF-":
        return "pdf"
    if file_bytes[:2] == b"PK":  # ZIP-based, likely DOCX
        return "docx"
    head = file_bytes[:64].lower()
    if b"<!doctype html" in head or b"<html" in head:
        return "html"
    raise ValueError("Could not detect source format from bytes; pass source_format=")


def _normalize_markup_text(text, hints, level, preserve_math_glyphs):
    """Normalize a DOCX/HTML reconstruction and carry its hints to the result.

    A hint whose whole span normalization deleted is dropped and recorded
    (``sections_markup_hint_dropped``) rather than kept as an empty heading.
    """
    from dataclasses import replace

    from ..normalize import normalize_text
    from ..telemetry import record_fallback
    from ._offsets import line_offset_mapper

    normalized, _report = normalize_text(
        text, level, preserve_math_glyphs=preserve_math_glyphs
    )
    if normalized == text:
        return text, hints
    to_norm = line_offset_mapper(text, normalized)
    moved = []
    for h in hints:
        s = to_norm(h.char_start)
        e = max(to_norm(h.char_end), s)
        if s == e and h.char_end > h.char_start:
            record_fallback("sections_markup_hint_dropped", detail=h.text[:80])
            continue
        moved.append(replace(h, char_start=s, char_end=e, text=normalized[s:e]))
    return normalized, moved


def _text_page_offsets(raw_text: str, normalized: str) -> tuple[int, ...]:
    """Where each page starts in ``normalized``, from the TEXT channel alone.

    ``Section.pages`` was ``()`` on every section: page
    starts existed only on the layout path, which this function deliberately
    does not run (LESSONS L-001). pdftotext ends every page with a form feed,
    but normalization does not keep all of them (measured 2026-11-13 on 25
    corpus papers: 22 lost 2-9 of them), so the RAW text's form feeds are
    carried to the normalized text with the same line aligner the markup
    branches use. Returns ``()`` (pages unknown) when the raw text has no form
    feed or the mapping is not monotone -- never a guessed page.
    """
    from ._offsets import boundary_offsets

    if "\f" not in raw_text:
        return ()
    starts = []
    i = raw_text.find("\f")
    while i != -1:
        if i + 1 < len(raw_text):
            starts.append(i + 1)
        i = raw_text.find("\f", i + 1)
    mapped = boundary_offsets(raw_text, normalized, starts)
    if any(m is None for m in mapped):
        from ..telemetry import record_fallback
        record_fallback("section_pages_unmappable",
                        detail=f"page {mapped.index(None) + 2} start not found")
        return ()
    offsets = [0, *mapped]
    if any(b < a for a, b in zip(offsets, offsets[1:])):
        from ..telemetry import record_fallback
        record_fallback("section_pages_unmappable", detail="page starts out of order")
        return ()
    # A page with real content that maps to ZERO length means normalization
    # reshaped the lines around its break and the aligner sent the whole run to
    # one point (10.1016/j.jesp.2009.12.010: pages 9-11 all mapped to one
    # offset, putting page-9 text on page 11). That page's boundaries are not
    # known, so no page is reported -- never a wrong one.
    raw_pages = raw_text.split("\f")
    for k in range(1, len(offsets)):
        if offsets[k] == offsets[k - 1] and len("".join(raw_pages[k - 1].split())) > 200:
            from ..telemetry import record_fallback
            record_fallback("section_pages_unmappable", detail=f"page {k}")
            return ()
    return tuple(offsets)


def extract_sections(
    file_bytes: bytes | None = None,
    *,
    text: str | None = None,
    source_format: Literal["pdf", "docx", "html"] | None = None,
    preserve_math_glyphs: bool = False,
    normalization_level: NormalizationLevel | None = None,
    _dropped_minus_layout=None,
    _raw_text: tuple[str, str] | None = None,
) -> SectionedDocument:
    """Public entry point. Either pass `file_bytes` (with optional
    source_format hint) or pre-extracted `text` + required `source_format`.

    Supports text path, HTML bytes, DOCX bytes, and PDF bytes (layout-aware
    via pdfplumber).

    Args:
        normalization_level: Level applied to the extracted text before
            heading detection. Defaults to ``academic``, which is what this
            function has always used — the heading regexes, taxonomy variants
            and watermark patterns are calibrated against academic-normalized
            text, so lowering it will detect fewer sections.

            Applies to PDF, DOCX and HTML bytes. Until 2026-10-08 the DOCX
            and HTML branches never called ``normalize_text``, so their
            ``normalized_text`` was the raw markup reconstruction (a U+2212
            minus reached consumers as U+2212) and a non-default level raised.
            They now normalize, and the markup hints' offsets are carried to
            the normalized text (``sections/_offsets.py``). With ``text=``,
            the caller's text is used as given and a non-default level raises.
            (v2.4.126 — the parameter previously existed one layer up, on
            ``render_pdf_to_markdown``, where it was accepted, documented as
            forwarded, and silently discarded.)
        _raw_text: Optional pre-computed ``extract_pdf(file_bytes)`` result, as
            the ``(text, method)`` pair. **PDF bytes only** — it is the only
            branch that calls ``extract_pdf``, so passing it with ``text=`` or
            with DOCX/HTML bytes raises rather than being ignored. The pair MUST
            come from ``extract_pdf`` over these same bytes with default
            arguments, which is exactly what this branch would have called;
            nothing here can verify that without re-running the call the
            parameter exists to avoid. Introduced 2026-09-17 so
            ``render_pdf_to_markdown`` can run pdftotext once instead of twice
            (``extract_pdf_structured`` and this function each ran it on the
            same bytes).
    """
    level = (
        NormalizationLevel.academic
        if normalization_level is None
        else NormalizationLevel(normalization_level)
    )
    level_is_default = level is NormalizationLevel.academic

    def _reject_unusable_level(where: str) -> None:
        """Refuse a level this branch cannot apply, instead of ignoring it.

        Accepting an argument that changes nothing is the exact defect this
        parameter was added to fix one layer up.
        """
        if not level_is_default:
            raise ValueError(
                f"normalization_level={level.value!r} is not applicable to "
                f"{where}: only the PDF branch runs normalize_text. Normalize "
                "the text yourself before calling, or omit the argument."
            )

    def _reject_raw_text_for_markup(fmt: str, raw) -> None:
        """Refuse ``_raw_text`` on a branch that never calls ``extract_pdf``.

        Same reasoning as ``_reject_unusable_level`` directly above: the DOCX
        and HTML branches reconstruct their text from markup, so a supplied
        pair would be accepted and then have no effect at all.
        """
        if raw is not None:
            raise ValueError(
                f"_raw_text is not applicable to {fmt.upper()} input: only the "
                "PDF branch runs extract_pdf. Omit the argument."
            )

    if text is not None:
        if source_format is None:
            raise ValueError(
                "extract_sections(text=...) requires source_format= "
                "('pdf', 'docx', or 'html')"
            )
        # Caller-supplied text has already been through whatever pipeline the
        # caller chose; docpluck does not re-normalize it.
        _reject_unusable_level("extract_sections(text=...)")
        if _raw_text is not None:
            raise ValueError(
                "_raw_text is not applicable to extract_sections(text=...): "
                "that path runs no extraction. Pass one or the other."
            )
        from .core import extract_sections_from_text
        return extract_sections_from_text(text, source_format=source_format)

    if file_bytes is None:
        raise ValueError("extract_sections requires file_bytes= or text=")

    fmt = source_format or _detect_format(file_bytes)

    if fmt == "pdf":
        # Architecture note: the section pipeline reads the TEXT channel
        # (pdftotext via extract_pdf), not the LAYOUT channel
        # (pdfplumber via extract_pdf_layout).  See LESSONS.md L-001 and
        # docs/DESIGN.md §13.  All heading regexes, taxonomy variants,
        # watermark patterns, and unit tests are calibrated to pdftotext's
        # output format.  DO NOT replace `extract_pdf` here — pdfplumber's
        # text wraps differently and breaks ~60+ corpus papers in one
        # commit (verified 2026-05-09).  Real-world-paper artifacts must
        # be fixed in the layer that owns them: normalize.py W0 patterns
        # for watermarks/headers, sections/annotators/text.py for heading
        # detection, sections/core.py for synthesis, sections/taxonomy.py
        # for canonical variants and numbering prefixes.
        from ..extract import extract_pdf
        from ..normalize import normalize_text
        from .annotators.text import annotate_text
        from .core import partition_into_sections

        if _raw_text is not None:
            raw_text, _method = _raw_text
        else:
            raw_text, _method = extract_pdf(file_bytes)
        # A caller with no layout (the public call) still gets W0s, the proven
        # operator-glyph repair, and only that: F0 and W0h stay off here
        # (code review of 2.4.163: 10.1177/1948550619900570 kept 416 broken
        # `=`/`-` glyphs in sections while extract_to_dir had none).
        # The layout pass costs ~6 s a paper (measured 2026-12-01: chen 5.6 s,
        # ziano 7.5 s), so it runs only when the raw text carries the signature
        # of a code-less or number-labelled operator glyph: a C0 control code or
        # `¼`. A clean paper pays nothing. (A DIGIT-labelled operator font, the
        # 10.5465/amj.2016.1196 class, leaves no such trace and stays unrepaired
        # on this path; logged 2026-12-01.)
        glyph_layout = None
        if _dropped_minus_layout is None and _OPERATOR_GLYPH_TRACE.search(raw_text):
            try:
                from ..extract_layout import extract_pdf_layout

                glyph_layout = extract_pdf_layout(file_bytes)
            except Exception as exc:  # noqa: BLE001 - pdfplumber missing or layout failed
                from ..telemetry import record_fallback
                record_fallback("sections_no_glyph_layout", detail=type(exc).__name__)
        normalized, report = normalize_text(
            raw_text,
            level,
            preserve_math_glyphs=preserve_math_glyphs,
            dropped_minus_layout=_dropped_minus_layout,
            _operator_glyph_layout=glyph_layout,
        )
        hints = annotate_text(normalized)
        sections = partition_into_sections(
            normalized, hints, source_format="pdf",
            page_offsets=report.page_offsets or _text_page_offsets(raw_text, normalized),
        )
        return SectionedDocument(
            sections=sections,
            normalized_text=normalized,
            sectioning_version=SECTIONING_VERSION,
            source_format="pdf",
        )

    _reject_raw_text_for_markup(fmt, _raw_text)

    if fmt in ("html", "docx"):
        from .core import partition_into_sections
        if fmt == "html":
            from .annotators.html import annotate_html
            reconstructed_text, hints = annotate_html(file_bytes)
        else:
            from .annotators.docx import annotate_docx
            reconstructed_text, hints = annotate_docx(file_bytes)
        normalized, hints = _normalize_markup_text(
            reconstructed_text, hints, level, preserve_math_glyphs
        )
        sections = partition_into_sections(normalized, hints, source_format=fmt)
        return SectionedDocument(
            sections=sections,
            normalized_text=normalized,
            sectioning_version=SECTIONING_VERSION,
            source_format=fmt,
        )

    raise NotImplementedError(
        f"Byte input for format '{fmt}' not yet supported."
    )


__all__ = [
    "SECTIONING_VERSION",
    "Section",
    "SectionedDocument",
    "SectionLabel",
    "Confidence",
    "DetectedVia",
    "extract_sections",
    "sectioning_text_id",
]
