"""The staged analysis pipeline: one document in, one event per stage out.

``analyze_stages`` runs raw text, normalized text + quality, sections, tables +
figures and rendered markdown in order, and yields a plain ``dict`` for each
step. It is synchronous and has no web framework in it, so the same code can
run behind an HTTP service (which adds authentication, a progress heartbeat and
the wire format) and inside a browser tab under Pyodide (which adds nothing).
Running the same function in both places is the point: a result read in the
browser and a result read on a server come from one implementation, not from
two copies kept equal by hand.

Event vocabulary (each event is one JSON-serialisable dict):

  start         the stage PLAN, decided before any work
  begin         a stage is about to run (``stage`` names it). A host that
                shows progress starts its clock here; a host that forwards
                events to a client may drop it.
  stage         one stage finished: ``status``, ``duration_ms``, ``payload``
  stage_failed  one stage could not finish; terminal, nothing follows
  done          the full ``metadata`` block

Stage statuses:

  computed               asked for, ran, payload serialised
  computed_for_rendered  not asked for, but ``rendered`` needs it, so the work
                         was paid for; payload withheld
  skipped                not asked for, did not run
  unsupported_format     a PDF-only stage on a DOCX or HTML input

A PDF whose extractor raises (rather than returning an ``ERROR:`` string) is a
fault, not a verdict about the document, so that exception propagates to the
caller unchanged.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

from .extract import count_pages, extract_pdf
from .extract_docx import extract_docx
from .extract_html import extract_html
from .extract_layout import extract_pdf_layout
from .extract_structured import TABLE_EXTRACTION_VERSION, extract_pdf_structured
from .normalize import NORMALIZATION_VERSION, NormalizationLevel, normalize_text
from .quality import compute_quality_score
from .render import render_pdf_to_markdown
from .sections import SECTIONING_VERSION, SectionedDocument, extract_sections

ANALYZE_EVENTS_VERSION = "1.0.0"

STAGES = ("raw", "normalized", "quality", "sections", "tables", "rendered")


def source_format(ext: str) -> str:
    """Map a file extension (``.pdf``, ``.docx``, ``.html``, ``.htm``) to the
    ``source_format`` literal :func:`extract_sections` accepts. ``.htm`` and
    ``.html`` are one format; ``"htm"`` is not a literal the partitioner knows."""
    return "html" if ext in (".html", ".htm") else ext.lstrip(".")


def normalize_with_layout(raw_text: str, content: bytes, level, preserve_math_glyphs: bool):
    """Normalize a PDF's text WITH its page layout, so the layout-gated repairs run.

    ``normalize_text`` restores a dropped minus sign or hyphen, a beta read as
    ``b`` and a fused superscript footnote marker only when it is handed the
    document's layout; without it those steps return their input unchanged.

    Returns ``(text, report, layout, layout_repairs)``. The layout is returned so
    the table and render stages reuse it instead of parsing the document again.
    A layout failure is best-effort: the text still normalizes, without those
    steps, and ``layout_repairs`` says so.
    """
    layout, error = None, None
    try:
        layout = extract_pdf_layout(content)
    except Exception as exc:  # noqa: BLE001 - recorded in layout_repairs, never a failed run
        error = f"{type(exc).__name__}: {exc}"[:300]
    text, report = normalize_text(
        raw_text, level,
        preserve_math_glyphs=preserve_math_glyphs,
        dropped_minus_layout=layout,
    )
    return text, report, layout, {"available": layout is not None, "error": error}


def sections_over(text: str, ext: str) -> SectionedDocument:
    """Section the EXACT string the caller will receive.

    Each section's ``char_start``/``char_end`` index this ``text``, so
    ``text[s.char_start:s.char_end] == s.text`` holds by construction. Passing
    ``file_bytes=`` instead re-extracts and re-normalizes with the sectioner's
    own flags, and any length-changing transliteration then shifts every later
    offset. Cost: the DOCX/HTML markup annotators (real heading styles,
    ``<h1>``-``<h6>``) are only reachable from ``file_bytes=``, so those formats
    use the text annotator here.
    """
    return extract_sections(text=text, source_format=source_format(ext))


def serialize_sectioned_document(
    doc: SectionedDocument,
    file_hash: str,
    extraction_ms: float,
    file_type: str,
    *,
    identity: dict | None = None,
    offsets_basis: dict | None = None,
) -> dict:
    """A :class:`SectionedDocument` as a JSON-ready dict.

    ``identity`` is merged into ``metadata`` as given (a host's version and
    provenance fields). ``offsets_basis`` names the buffer ``char_start`` and
    ``char_end`` index, so it is stated rather than assumed.
    """
    refs = [s for s in doc.sections if s.canonical_label.value == "references"]
    return {
        "sectioning_version": doc.sectioning_version,
        "source_format": doc.source_format,
        "normalized_text_length": len(doc.normalized_text),
        # The id of the exact buffer the offsets index
        # (`dp1/<sectioning_version>/<first 32 hex of sha256(text)>`).
        "sectioning_text_id": doc.sectioning_text_id,
        # The reference list as one span (first to last `references` section);
        # null when no reference section was found.
        "references_span": (
            {
                "char_start": refs[0].char_start,
                "char_end": refs[-1].char_end,
                "confidence": refs[0].confidence.value,
                "detected_via": refs[0].detected_via.value,
            }
            if refs else None
        ),
        # `to_dict()` derives from the dataclass fields, so a field added to
        # Section later reaches every consumer without a hand-kept key list.
        "sections": [s.to_dict() for s in doc.sections],
        "metadata": {
            "file_hash": file_hash,
            "file_type": file_type,
            "extraction_time_ms": round(extraction_ms, 1),
            **(identity or {}),
            "normalize_version": NORMALIZATION_VERSION,
            "sectioning_version": SECTIONING_VERSION,
            **(offsets_basis or {}),
        },
    }


def structured_status(result: dict, failed: bool) -> dict:
    """The table and figure pass's own verdict, separate from what it found.

    An empty ``tables`` list is otherwise ambiguous between "this paper has no
    tables" and "the table pass did not run"; these fields say which.
    """
    if failed:
        return {"tables_status": "failed:structured_exception",
                "figures_status": "failed:structured_exception",
                "unmapped_glyph_fonts": None}
    return {"tables_status": result.get("tables_status"),
            "figures_status": result.get("figures_status"),
            "unmapped_glyph_fonts": result.get("unmapped_glyph_fonts")}


def _ms(t0: float) -> float:
    return (time.perf_counter() - t0) * 1000


def _stage_event(stage: str, status: str, duration_ms: float, payload) -> dict:
    return {"event": "stage", "stage": stage, "status": status,
            "duration_ms": round(duration_ms, 1), "payload": payload}


def _stage_failed(stage: str, status: int, detail: str) -> dict:
    return {"event": "stage_failed", "stage": stage, "status": status, "detail": detail}


def analyze_stages(
    content: bytes,
    *,
    ext: str,
    file_hash: str,
    level: NormalizationLevel = NormalizationLevel.academic,
    preserve_math_glyphs: bool = True,
    structured: bool = False,
    sections: bool = False,
    rendered: bool = False,
    identity: dict | None = None,
    start_extra: dict | None = None,
) -> Iterator[dict[str, Any]]:
    """Run the staged pipeline over one document, yielding one event per step.

    ``ext`` is ``.pdf``, ``.docx``, ``.html`` or ``.htm``. ``file_hash`` is the
    caller's hash of ``content`` and is echoed, never recomputed. ``identity``
    (version and provenance fields) is merged into the sections and ``done``
    metadata; ``start_extra`` into the ``start`` event. Both belong to the
    host, which is why they are parameters.

    Dependencies between stages are real and explicit: ``rendered`` needs the
    tables pass and the sections pass, so asking for it runs both (status
    ``computed_for_rendered`` when their payloads were not asked for). Each
    expensive input is computed once and handed on: the stage-1 text to the
    table pass, the stage-2 layout to the table and render passes, the stage-3
    sectioned document to the renderer.
    """
    is_pdf = ext == ".pdf"
    want_rendered = bool(rendered) and is_pdf
    want_tables = bool(structured) and is_pdf
    run_tables = want_tables or want_rendered
    run_sections = bool(sections) or want_rendered

    def _stage(requested: bool, ran: bool, pdf_only: bool = False) -> str:
        if pdf_only and not is_pdf:
            return "unsupported_format"
        if ran and requested:
            return "computed"
        if ran:
            return "computed_for_rendered"
        return "skipped"

    def _planned(requested: bool, ran: bool, pdf_only: bool = False) -> str:
        # `pending` where the stage will run: a plan that said `computed` up
        # front would be a promise not yet kept.
        planned = _stage(requested, ran, pdf_only)
        return "pending" if planned in ("computed", "computed_for_rendered") else planned

    requested_block = {
        "level": level.value,
        "preserve_math_glyphs": preserve_math_glyphs,
        "structured": bool(structured),
        "sections": bool(sections),
        "rendered": bool(rendered),
    }

    yield {
        "event": "start",
        "file_hash": file_hash,
        "file_type": ext.lstrip("."),
        "level": level.value,
        "requested": requested_block,
        "plan": {
            "raw": "pending",
            "normalized": "pending",
            "quality": "pending",
            "sections": _planned(bool(sections), run_sections),
            "tables": _planned(want_tables, run_tables, pdf_only=True),
            "rendered": _planned(want_rendered, want_rendered, pdf_only=True),
        },
        **(start_extra or {}),
    }

    timings: dict[str, float] = {}

    # ── 1. Raw text ────────────────────────────────────────────────────
    # `extract_pdf(content)` is called positionally with NO keyword arguments,
    # and that is load-bearing: its (text, method) pair is handed to the table
    # pass as `_raw_text=`, which is only sound while this call matches the
    # defaults that pass would use itself. A limit or timeout added here would
    # make the pair describe a different extraction, silently.
    yield {"event": "begin", "stage": "raw"}
    page_count: int | None = None
    t0 = time.perf_counter()
    try:
        if is_pdf:
            raw_text, raw_method = extract_pdf(content)
            page_count = count_pages(content)
        elif ext == ".docx":
            raw_text, raw_method = extract_docx(content)
        else:
            raw_text, raw_method = extract_html(content)
    except Exception as e:
        if is_pdf:
            raise
        kind = "DOCX" if ext == ".docx" else "HTML"
        yield _stage_failed("raw", 422, f"{kind} extraction failed: {e}")
        return
    timings["raw_ms"] = _ms(t0)

    if raw_text.startswith("ERROR:"):
        yield _stage_failed("raw", 422, raw_text)
        return

    raw_payload = {
        "text": raw_text,
        "metadata": {
            "engine": raw_method,
            "chars": len(raw_text),
            "pages": page_count,
            "extraction_time_ms": round(timings["raw_ms"], 1),
        },
    }
    yield _stage_event("raw", "computed", timings["raw_ms"], raw_payload)

    # ── 2. Normalized text + quality ───────────────────────────────────
    # The PDF layout is parsed here, at most once per run: normalization needs
    # it for the layout-gated repairs, and stages 4-5 reuse it.
    yield {"event": "begin", "stage": "normalized"}
    layout_doc = None
    layout_repairs: dict | None = None
    if level == NormalizationLevel.none:
        norm_text, norm_report = raw_text, None
        timings["normalized_ms"] = 0.0
    else:
        t0 = time.perf_counter()
        if is_pdf:
            norm_text, norm_report, layout_doc, layout_repairs = normalize_with_layout(
                raw_text, content, level, preserve_math_glyphs)
        else:
            norm_text, norm_report = normalize_text(
                raw_text, level, preserve_math_glyphs=preserve_math_glyphs)
        timings["normalized_ms"] = _ms(t0)

    t0 = time.perf_counter()
    quality_result = compute_quality_score(norm_text)
    timings["quality_ms"] = _ms(t0)

    normalized_payload = {
        "text": norm_text,
        "metadata": {
            "engine": raw_method,
            "chars": len(norm_text),
            "pages": page_count,
            "extraction_time_ms": round(timings["raw_ms"] + timings["normalized_ms"], 1),
        },
        "normalization": (
            {**norm_report.to_dict(), "layout_repairs": layout_repairs} if norm_report else None
        ),
        "quality": quality_result,
    }
    # One event for normalize + quality (one tab to a reader); `timings_ms`
    # keeps them apart.
    yield _stage_event("normalized", "computed",
                       timings["normalized_ms"] + timings["quality_ms"], normalized_payload)

    # ── 3. Sections (opt-in; forced on when `rendered` is asked for) ───
    # Sectioned over `norm_text`, the string the `normalized` payload carries,
    # so section offsets index that text. This document is reused by the
    # renderer below, which then skips its own sectioning pass.
    doc: SectionedDocument | None = None
    if run_sections:
        yield {"event": "begin", "stage": "sections"}
        t0 = time.perf_counter()
        try:
            doc = sections_over(norm_text, ext)
        except Exception as e:  # noqa: BLE001 - reported as a named stage failure
            yield _stage_failed("sections", 422, f"Sectioning failed: {e}")
            return
        timings["sections_ms"] = _ms(t0)
        # Serialised only when ASKED for: when `rendered` forced the pass, the
        # cost is in `timings_ms` but the payload is withheld.
        sections_payload = (
            serialize_sectioned_document(
                doc, file_hash, timings["sections_ms"], ext.lstrip("."),
                identity=identity,
                offsets_basis={
                    "offsets_basis": "normalized.text",
                    "offsets_unit": "unicode_code_points",
                    "normalization_level": level.value,
                    "preserve_math_glyphs": preserve_math_glyphs,
                },
            )
            if sections else None
        )
        yield _stage_event("sections", _stage(bool(sections), True),
                           timings["sections_ms"], sections_payload)
    else:
        yield _stage_event("sections", _stage(bool(sections), False), 0.0, None)

    # ── 4. Tables + figures (PDF only, opt-in) ─────────────────────────
    structured_result: dict | None = None
    if run_tables:
        yield {"event": "begin", "stage": "tables"}
        t0 = time.perf_counter()
        # One layout parse shared by stages 2, 4 and 5. Stage 2 already parsed
        # it unless the level was `none`; `layout_repairs` set means stage 2
        # tried (a failure there would fail here too). A layout failure here
        # yields None: both callees proceed without geometry.
        if layout_doc is None and layout_repairs is None:
            try:
                layout_doc = extract_pdf_layout(content)
            except Exception:  # noqa: BLE001 - the table pass computes its own layout
                layout_doc = None
        structured_result = extract_pdf_structured(
            content,
            _layout_doc=layout_doc,
            # The stage-1 pair and page count, under the contract stated at
            # that call site.
            _raw_text=(raw_text, raw_method),
            _page_count=page_count,
        )
        timings["tables_ms"] = _ms(t0)

        tables_payload = None
        if want_tables:
            from .tables.render import cells_to_html

            tables_out = []
            for t in structured_result["tables"]:
                cells = t.get("cells") or []
                html = t.get("html") or (cells_to_html(cells) if cells else "")
                tables_out.append({**{k: v for k, v in t.items() if k != "cells"}, "html": html})
            tables_payload = {
                "tables": tables_out,
                "figures": structured_result["figures"],
                "metadata": {
                    "extraction_time_ms": round(timings["tables_ms"], 1),
                    "method": structured_result["method"],
                    "page_count": structured_result["page_count"],
                    "table_extraction_version": TABLE_EXTRACTION_VERSION,
                    "fallbacks": dict(structured_result.get("fallbacks") or {}),
                    **structured_status(structured_result, False),
                },
            }
        yield _stage_event("tables", _stage(want_tables, True, pdf_only=True),
                           timings["tables_ms"], tables_payload)
    else:
        yield _stage_event("tables", _stage(want_tables, False, pdf_only=True), 0.0, None)

    # ── 5. Rendered markdown (PDF only, opt-in) ────────────────────────
    # Handed the structured result, the sectioned document and the layout, so
    # the renderer skips its own Camelot pass, sectioning and layout parse.
    # `_raw_text=` is deliberately not passed: given both `_structured` and
    # `_sectioned` the renderer never extracts, so it would be a dead argument.
    if want_rendered:
        if structured_result is None or doc is None:
            # A real check, not an `assert` (`python -O` strips those): falling
            # through would make the renderer silently redo both passes.
            yield _stage_failed(
                "rendered", 500,
                "stage plan violated: rendered requires the tables and sections "
                "passes, and one of them did not run",
            )
            return
        yield {"event": "begin", "stage": "rendered"}
        t0 = time.perf_counter()
        try:
            md = render_pdf_to_markdown(
                content,
                normalization_level=level,
                _structured=structured_result,
                _sectioned=doc,
                _layout_doc=layout_doc,
            )
        except Exception as e:  # noqa: BLE001 - reported as a named stage failure
            yield _stage_failed("rendered", 422, f"Markdown render failed: {e}")
            return
        timings["rendered_ms"] = _ms(t0)
        rendered_payload = {
            "markdown": md,
            "metadata": {
                "extraction_time_ms": round(timings["rendered_ms"], 1),
                "level": level.value,
                "chars": len(md),
            },
        }
        yield _stage_event("rendered", "computed", timings["rendered_ms"], rendered_payload)
    else:
        yield _stage_event("rendered", _stage(want_rendered, False, pdf_only=True), 0.0, None)

    total_ms = sum(timings.values())
    yield {
        "event": "done",
        "metadata": {
            "file_hash": file_hash,
            "file_type": ext.lstrip("."),
            "level": level.value,
            "total_extraction_time_ms": round(total_ms, 1),
            "timings_ms": {k: round(v, 1) for k, v in timings.items()},
            "stages": {
                "raw": "computed",
                "normalized": "computed",
                "quality": "computed",
                "sections": _stage(bool(sections), run_sections),
                "tables": _stage(want_tables, run_tables, pdf_only=True),
                "rendered": _stage(want_rendered, want_rendered, pdf_only=True),
            },
            "requested": requested_block,
            **(identity or {}),
            "normalize_version": NORMALIZATION_VERSION,
            "sectioning_version": SECTIONING_VERSION,
            "table_extraction_version": TABLE_EXTRACTION_VERSION,
        },
    }


def collect_analyze(events) -> dict:
    """Fold an event stream into one buffered result:
    ``{"raw", "normalized", "sections", "tables", "rendered", "metadata"}``.

    A ``stage_failed`` (or a host's ``failed``) event raises
    :class:`AnalyzeStageError` carrying its status and detail.
    """
    payloads: dict = {s: None for s in ("raw", "normalized", "sections", "tables", "rendered")}
    metadata = None
    for ev in events:
        kind = ev["event"]
        if kind == "stage":
            if ev["stage"] in payloads:
                payloads[ev["stage"]] = ev["payload"]
        elif kind in ("stage_failed", "failed"):
            raise AnalyzeStageError(ev["status"], ev["detail"], ev.get("stage"))
        elif kind == "done":
            metadata = ev["metadata"]
    if metadata is None:
        raise AnalyzeStageError(500, "analyze pipeline produced no result", None)
    return {**payloads, "metadata": metadata}


class AnalyzeStageError(Exception):
    """A stage of :func:`analyze_stages` could not finish."""

    def __init__(self, status: int, detail: str, stage: str | None):
        super().__init__(detail)
        self.status, self.detail, self.stage = status, detail, stage
