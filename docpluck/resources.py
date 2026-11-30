"""Tell "the MACHINE ran out" apart from "the DOCUMENT failed".

## Why this module exists

Measured 2026-09-24/25. The release A/B ran the whole corpus through the service
three times (once per normalization level). Table output does not depend on the
level, yet 7-8 of 135 papers gave different ``tables.json`` in different runs of
the same PDF. It was not CPU load: 12 simultaneous processes on the same 55-page
paper (10.15626/mp.2022.3108) gave 12 byte-identical results. It was MEMORY. The
machine was out of commit ("the paging file is too small"), and:

* Camelot's lattice pass rasterises each page and runs OpenCV's adaptive
  threshold over it. Under memory pressure that raises
  ``cv2.error (-4: Insufficient memory)``. ``extract_tables_camelot`` caught it
  as ``camelot_lattice_exception`` and carried on with NO lattice tables, so every
  ruled table fell back to its stream reading. Reproduced with a 700 MB
  per-process cap (a Windows Job Object, so no other process is touched) on
  10.1038/s41598-023-50588-1: different tables, and the ``method`` string was
  byte-identical to the healthy run. A consumer could not tell.
* The region-driven pass does the same per page (``camelot_region_exception``
  -> ``continue``), which is the chandrashekar ``region_pick:1`` vs
  ``region_pick:4`` split.
* A full disk does the same one step earlier: the temp PDF cannot be written
  (``OSError [Errno 28]``), measured on this machine the same night.

Each of those handlers is CORRECT for a document-caused failure: a malformed
page should cost that page, not the paper. It is wrong for a machine-caused one,
because the same bytes then produce a different answer depending on what else is
running. So the two are told apart HERE, in one place, keyed on the error
CODES the libraries themselves define (never on message text, which a library
can reword in a patch release and silently turn this off):

* :func:`is_resource_exhaustion` -- the classifier.
* :func:`call_with_resource_retry` -- retry a call that failed for want of
  memory/disk, after releasing what we can. Transient pressure then yields the
  SAME output as a quiet machine.
* ``telemetry.record_fallback`` consults the classifier for the exception being
  handled, so EVERY degradation that happened because the machine ran out is
  also recorded as :data:`RESOURCE_EXHAUSTED`, whichever of the library's catch
  sites it went through; ``extract_pdf_structured`` then labels ``method`` with
  :data:`INCOMPLETE_METHOD_PIECE`. Pressure that outlasts the retries is
  therefore never silent.
"""

from __future__ import annotations

import errno
import gc
import sys
import time
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")

# The fallback event recorded when a degradation was caused by the machine, not
# the document. Its detail is the event of the step that degraded.
RESOURCE_EXHAUSTED = "resource_exhausted"
# One retry attempt of a call that failed for want of resources. Recorded even
# when the retry then succeeds, so a run that needed one says so.
RESOURCE_RETRY = "resource_retry"
# What ``extract_pdf_structured`` appends to ``method`` when RESOURCE_EXHAUSTED
# fired: the tables of this result are not the ones a quiet machine produces.
INCOMPLETE_METHOD_PIECE = "incomplete:resource_exhausted"
# Its partner in the `<stage>_failed` form the consumers classify as degraded.
RESOURCES_FAILED_PIECE = "resources_failed:exhausted"

_ERRNOS = frozenset({errno.ENOSPC, errno.ENOMEM, errno.EMFILE, errno.ENFILE})
# Windows system error codes: ERROR_NOT_ENOUGH_MEMORY, ERROR_OUTOFMEMORY,
# ERROR_DISK_FULL, ERROR_NO_SYSTEM_RESOURCES, ERROR_COMMITMENT_LIMIT ("the paging
# file is too small for this operation to complete").
_WINERRORS = frozenset({8, 14, 112, 1450, 1455})

# Attempts in total (1 = no retry). Backoff doubles from the base: 1s, 2s, 4s.
# Sized for pressure from OTHER processes, which comes and goes over seconds; it
# costs nothing on a machine that never fails, and at most 7s on one that does.
RETRY_ATTEMPTS = 4
RETRY_BACKOFF_S = 1.0


def _is_cv2_out_of_memory(exc: BaseException) -> bool:
    # Only if OpenCV is already loaded: if it is not, this cannot be its error,
    # and importing it here would cost every caller an OpenCV import.
    cv2 = sys.modules.get("cv2")
    if cv2 is None:
        return False
    err_type = getattr(cv2, "error", None)
    no_mem = getattr(getattr(cv2, "Error", None), "StsNoMem", None)
    return (
        isinstance(err_type, type)
        and isinstance(exc, err_type)
        and no_mem is not None
        and getattr(exc, "code", None) == no_mem
    )


def is_resource_exhaustion(exc: BaseException | None) -> bool:
    """True if ``exc``, or any exception in its cause/context chain, means the
    machine ran out of memory, disk or handles -- not that the input is bad.

    The chain is walked because libraries wrap: a ``MemoryError`` raised inside
    a Camelot page parse can surface as some other exception type.
    """
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, MemoryError):
            return True
        if isinstance(exc, OSError) and (
            exc.errno in _ERRNOS or getattr(exc, "winerror", None) in _WINERRORS
        ):
            return True
        if _is_cv2_out_of_memory(exc):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def note_if_exhausted(exc: BaseException, *, where: str) -> None:
    """Record :data:`RESOURCE_EXHAUSTED` for a catch site that deliberately does
    NOT call ``record_fallback`` inside its handler (it returns a refusal reason,
    or substitutes a placeholder, and the caller records later -- outside the
    handler, where the in-flight exception is already gone).

    Found by a Sonnet review, 2026-09-25: ``cell_geometry`` swallowed a failure
    per table and per cell, so a MemoryError there changed ``cell_geometry`` and
    the bboxes with no label. An AST scan of the library the same day found 17
    broad handlers that neither record nor re-raise; these (and one in
    ``camelot_extract._camelot_flavor``) were the only ones on the table path.
    """
    if is_resource_exhaustion(exc):
        from docpluck.telemetry import record_fallback

        record_fallback(RESOURCE_EXHAUSTED, detail=where)


# A page render that failed and was retried (see :func:`is_render_failure`).
RENDER_RETRY = "camelot_render_retry"


def is_render_failure(exc: BaseException | None) -> bool:
    """True if ``exc``, or anything in its chain, is a failure to RASTERISE a
    page: pypdfium2's ``PdfiumError`` or Camelot's ``ImageConversionError``.

    Measured 2026-10-01 (``tests/test_table_degradation_is_never_silent.py``):
    when the allocation that fails under memory pressure is pdfium's page
    bitmap, pypdfium2 raises a plain ``PdfiumError`` ("Failed to get bitmap
    buffer") -- not a ``MemoryError`` -- so :func:`is_resource_exhaustion`
    cannot see it, and the lattice pass was lost under a ``method`` identical to
    a healthy run's. Keyed on the libraries' exception TYPES, looked up only if
    already imported, never on message text.
    """
    types = tuple(
        t for t in (
            getattr(sys.modules.get("pypdfium2"), "PdfiumError", None),
            getattr(sys.modules.get("camelot.backends.image_conversion"),
                    "ImageConversionError", None),
        ) if isinstance(t, type)
    )
    seen: set[int] = set()
    while types and exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, types):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


# `*_exception` events whose site only REPORTS and changes no output, so they do
# not make a result incomplete (Sonnet review, 2026-10-01).
DIAGNOSTIC_ONLY_EVENTS = frozenset({"symbol_font_scan_exception"})

# Which `*_exception` events cost the TABLE channel something (a lost pass, a
# skipped region, a table not built) versus the text channel only. Every
# `record_fallback("<x>_exception")` literal in the package must sit in exactly
# one of these sets or DIAGNOSTIC_ONLY_EVENTS -- `tests/test_component_status.py`
# greps the package and fails on an unclassified event, so a new catch site
# cannot silently read as "tables ok".
TABLE_CHANNEL_EXCEPTION_EVENTS = frozenset({
    "cell_geometry_cell_exception", "bottom_extend_exception", "bottom_extend_text_exception",
    "camelot_cell_side_by_side_exception", "camelot_column_resplit_exception",
    "camelot_extract_exception", "camelot_html_render_exception",
    "camelot_input_decrypt_exception",
    "camelot_lattice_exception", "camelot_region_exception",
    "camelot_row_label_stub_exception", "camelot_stream_exception",
    "camelot_table_frame_exception", "camelot_table_shape_exception",
    "caption_column_rebuild_exception", "caption_position_exception",
    "docx_table_extraction_exception",
    "lattice_augment_merge_exception", "lattice_augment_scan_exception",
    "lattice_augment_setup_exception", "lattice_renderer_probe_exception",
    "recurring_rotated_lines_exception", "region_driven_extract_exception",
    "region_driven_region_exception", "region_driven_setup_exception",
    "rotated_table_read_exception",
    "table_letter_marker_scan_exception", "table_note_region_exception",
    "whitespace_cells_region_exception", "whitespace_cells_setup_exception",
})
TEXT_CHANNEL_EXCEPTION_EVENTS = frozenset({
    "column_body_rebuild_exception", "column_correction_exception",
    "column_interleave_detector_exception", "count_pages_exception",
    "docx_omml_inline_exception", "dropped_glyphs_restore_exception",
    "dropped_glyphs_text_exception", "glyph_name_char_count_exception",
    "glyph_name_repair_exception", "glyph_raster_exception",
    "glyph_text_code_exception",
})
# Camelot could not run at all: no grid from it, for any table.
TABLES_FAILED_EVENTS = frozenset({
    "camelot_extract_exception", "camelot_not_installed",
    "camelot_all_flavors_failed", "docx_table_extraction_exception",
})


def component_status(
    counters: dict[str, int],
    *,
    not_run_reason: str | None = None,
    grids_shipped: int = 0,
) -> str:
    """One word a consumer can branch on for the TABLE channel of a result.

    ``tables == []`` used to mean both "this paper prints no table" and "the
    table pass crashed". This field tells them apart, beside the
    unchanged ``tables`` list:

    * ``"ok"`` -- every table pass ran to completion.
    * ``"partial:<event>,..."`` -- a pass was lost or a region skipped; the
      tables that ship are real but there may be fewer, or thinner, than the
      page prints.
    * ``"failed:<event>,..."`` -- the main table extractor did not run and no
      other path built a grid (``grids_shipped == 0``): an empty or cell-less
      ``tables`` here says NOTHING about the paper. When a backup path still
      built grids, the same events read ``partial`` instead.
    * ``"not_run:<reason>"`` -- deliberately skipped (Camelot disabled by
      environment, or no text to anchor captions on).
    """
    if not_run_reason:
        return f"not_run:{not_run_reason}"
    fired = sorted(e for e in counters if counters[e])
    failed = [e for e in fired if e in TABLES_FAILED_EVENTS]
    if failed and not grids_shipped:
        return "failed:" + ",".join(failed)
    partial = sorted(set(failed) | {e for e in fired if e in TABLE_CHANNEL_EXCEPTION_EVENTS})
    if partial:
        return "partial:" + ",".join(partial)
    return "ok"


def incomplete_method_pieces(counters: dict[str, int]) -> list[str]:
    """The ``method`` pieces that say this result is not the full extraction.

    Written in the form the consumers already read: a ``+``-piece whose name
    (before any ``:``) ends in ``_failed`` is "degraded" to ESCImate's table
    guard and to Scimeto's parser; anything else reads as clean.

    * ``<stage>_failed`` for every ``*_exception`` event the run recorded
      (``camelot_lattice_exception`` -> ``camelot_lattice_failed``). Each of
      those sites catches a failure and carries on with less (a lost lattice
      pass, a skipped region), so the output differs from what the same bytes
      give when the step succeeds. Until 2026-10-01 only the resource-classified
      subset reached ``method``, and in a form the consumers read as clean;
      ESCImate saw 6 of 27 papers change silently. Named whatever the cause: a
      document-caused failure is stable run to run, so its label is too.
    * ``incomplete:resource_exhausted`` (the literal 2.4.147 piece, kept) plus
      ``resources_failed:exhausted`` when the machine ran out.
    """
    pieces = []
    if counters.get(RESOURCE_EXHAUSTED):
        pieces += [INCOMPLETE_METHOD_PIECE, RESOURCES_FAILED_PIECE]
    pieces += [
        e[: -len("_exception")] + "_failed"
        for e in sorted(counters)
        if counters[e] and e.endswith("_exception") and e not in DIAGNOSTIC_ONLY_EVENTS
    ]
    return pieces


def call_with_resource_retry(
    fn: Callable[[], T],
    *,
    what: str,
    retry_if: Callable[[BaseException], bool] | None = None,
) -> T:
    """Call ``fn()``; if it fails for want of resources, release what we hold,
    wait, and try again, up to :data:`RETRY_ATTEMPTS` in total.

    Any other exception propagates on the first attempt, untouched: retrying a
    document-caused failure costs time and cannot change its answer. The last
    resource failure propagates too, so the caller's own handler still runs --
    and ``record_fallback`` in that handler records :data:`RESOURCE_EXHAUSTED`.

    ``retry_if`` widens the retry to a further class a caller knows can be
    transient (the lattice pass passes :func:`is_render_failure`), recorded as
    :data:`RENDER_RETRY`. A document-caused one then costs the retries' time and
    still propagates, to be named in ``method`` by the caller's handler.

    The wait can change latency, never output: every attempt runs the identical
    call on the identical input, and nothing is cut short when time runs out.
    """
    from docpluck.telemetry import record_fallback

    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            return fn()
        except Exception as exc:
            if attempt >= RETRY_ATTEMPTS:
                raise
            if is_resource_exhaustion(exc):
                record_fallback(RESOURCE_RETRY, detail=f"{what}:{type(exc).__name__}")
            elif retry_if is not None and retry_if(exc):
                record_fallback(RENDER_RETRY, detail=f"{what}:{type(exc).__name__}")
            else:
                raise
        # Outside the handler, so the failed attempt's frames (which hold its
        # partial arrays and the traceback) are unreachable before collecting.
        gc.collect()
        time.sleep(RETRY_BACKOFF_S * (2 ** (attempt - 1)))
    raise AssertionError("unreachable")  # pragma: no cover
