"""docpluck.analyze_stages: the staged pipeline shared by HTTP hosts and in-browser runs.

These pin the event contract a host relies on: the order of events, the stage plan
announced up front, the status vocabulary, the stage that names a failure, and that
nothing follows a terminal failure. Output identity against a host's previous
in-process pipeline is checked by that host, on real documents.
"""
import hashlib

import pytest

from docpluck import (
    ANALYZE_EVENTS_VERSION,
    AnalyzeStageError,
    NormalizationLevel,
    analyze_stages,
    collect_analyze,
)
import docpluck.analyze as dp_analyze

HTML = (
    b"<!doctype html><html><body><h1>A Study</h1><h2>Method</h2>"
    b"<p>Participants (N = 50) completed the task, t(48) = 2.31, p = .025.</p>"
    b"<h2>Results</h2><p>The effect was d = 0.66, 95% CI [0.08, 1.24].</p>"
    b"<h2>References</h2><p>Smith, J. (2020). A paper. Journal, 1, 1-2.</p></body></html>"
)


def _tiny_pdf() -> bytes:
    pytest.importorskip("reportlab")
    import io

    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = 720
    for line in ("Method", "Participants (N = 50) completed the task.",
                 "Results", "The effect was t(48) = 2.31, p = .025."):
        c.drawString(72, y, line)
        y -= 20
    c.showPage()
    c.save()
    return buf.getvalue()


def _events(content, ext, **kw):
    return list(analyze_stages(content, ext=ext,
                               file_hash=hashlib.sha256(content).hexdigest(), **kw))


def test_event_order_and_plan_for_html_with_sections():
    evs = _events(HTML, ".html", sections=True, identity={"host_field": 1},
                  start_extra={"host_start": "x"})
    kinds = [(e["event"], e.get("stage")) for e in evs]
    assert kinds[0] == ("start", None)
    assert kinds[-1] == ("done", None)
    # A `begin` precedes each stage that runs.
    assert ("begin", "raw") in kinds and ("begin", "normalized") in kinds and ("begin", "sections") in kinds
    stage_order = [s for k, s in kinds if k == "stage"]
    assert stage_order == ["raw", "normalized", "sections", "tables", "rendered"]
    start = evs[0]
    assert start["host_start"] == "x"
    assert start["plan"] == {"raw": "pending", "normalized": "pending", "quality": "pending",
                             "sections": "pending", "tables": "unsupported_format",
                             "rendered": "unsupported_format"}
    done = evs[-1]["metadata"]
    assert done["host_field"] == 1
    assert done["stages"]["sections"] == "computed"
    assert done["stages"]["tables"] == "unsupported_format"
    sections_payload = next(e for e in evs if e["event"] == "stage" and e["stage"] == "sections")["payload"]
    assert sections_payload["metadata"]["host_field"] == 1
    assert sections_payload["metadata"]["offsets_basis"] == "normalized.text"


def test_section_offsets_index_the_normalized_text():
    body = collect_analyze(_events(HTML, ".html", sections=True))
    text = body["normalized"]["text"]
    for s in body["sections"]["sections"]:
        assert text[s["char_start"]:s["char_end"]] == s["text"]


def test_skipped_stages_have_no_payload_and_say_so():
    body = collect_analyze(_events(HTML, ".html"))
    assert body["sections"] is None
    assert body["metadata"]["stages"]["sections"] == "skipped"
    assert body["raw"]["text"] and body["normalized"]["quality"] is not None


def test_level_none_returns_the_raw_text_unchanged():
    body = collect_analyze(_events(HTML, ".html", level=NormalizationLevel.none))
    assert body["normalized"]["text"] == body["raw"]["text"]
    assert body["normalized"]["normalization"] is None


def test_a_failing_stage_is_named_and_terminal(monkeypatch):
    def _boom(text, ext):
        raise RuntimeError("synthetic sectioning fault")

    monkeypatch.setattr(dp_analyze, "sections_over", _boom)
    evs = _events(HTML, ".html", sections=True)
    assert evs[-1]["event"] == "stage_failed"
    assert evs[-1]["stage"] == "sections" and evs[-1]["status"] == 422
    assert "synthetic sectioning fault" in evs[-1]["detail"]
    assert not any(e["event"] == "done" for e in evs)
    # Raw and normalized were already delivered.
    assert {e["stage"] for e in evs if e["event"] == "stage"} == {"raw", "normalized"}
    with pytest.raises(AnalyzeStageError) as exc:
        collect_analyze(evs)
    assert exc.value.status == 422 and exc.value.stage == "sections"


def test_an_unreadable_docx_fails_the_raw_stage_with_422():
    evs = _events(b"PK\x03\x04 not really a zip archive at all" * 4, ".docx")
    assert evs[-1]["event"] == "stage_failed" and evs[-1]["stage"] == "raw"
    assert evs[-1]["status"] == 422 and evs[-1]["detail"].startswith("DOCX extraction failed")


def test_rendered_forces_tables_and_sections_but_withholds_their_payloads():
    pdf = _tiny_pdf()
    evs = _events(pdf, ".pdf", rendered=True)
    plan = evs[0]["plan"]
    assert plan["sections"] == "pending" and plan["tables"] == "pending" and plan["rendered"] == "pending"
    body = collect_analyze(evs)
    st = body["metadata"]["stages"]
    assert st["sections"] == "computed_for_rendered" and st["tables"] == "computed_for_rendered"
    assert body["sections"] is None and body["tables"] is None
    assert body["rendered"]["markdown"]
    assert set(body["metadata"]["timings_ms"]) >= {"raw_ms", "normalized_ms", "quality_ms",
                                                   "sections_ms", "tables_ms", "rendered_ms"}


def test_pdf_tables_payload_has_html_and_no_cells():
    pdf = _tiny_pdf()
    body = collect_analyze(_events(pdf, ".pdf", structured=True))
    assert body["metadata"]["stages"]["tables"] == "computed"
    meta = body["tables"]["metadata"]
    assert "tables_status" in meta and "table_extraction_version" in meta
    for t in body["tables"]["tables"]:
        assert "cells" not in t and "html" in t
    assert body["raw"]["metadata"]["pages"] == 1


def test_events_version_is_exported():
    assert ANALYZE_EVENTS_VERSION == "1.0.0"
