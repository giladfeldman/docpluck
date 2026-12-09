"""
docpluck — PDF, DOCX, and HTML text extraction and normalization for academic papers
====================================================================================

A Python library for extracting and normalizing text from academic documents.
Built from cross-project lessons across 8,000+ PDFs from psychology, medicine,
economics, physics, and biology.

Supports:
- **PDF** via pdftotext (default mode; an undecodable glyph is passed through as U+FFFD)
- **DOCX** via mammoth (DOCX → HTML → text, preserves soft breaks)
- **HTML** via beautifulsoup4 + lxml (custom block/inline-aware tree-walk)

Quick start::

    from docpluck import extract_pdf, extract_docx, extract_html
    from docpluck import normalize_text, NormalizationLevel, compute_quality_score

    # PDF
    with open("paper.pdf", "rb") as f:
        text, method = extract_pdf(f.read())

    # DOCX (requires: pip install docpluck[docx])
    with open("paper.docx", "rb") as f:
        text, method = extract_docx(f.read())

    # HTML (requires: pip install docpluck[html])
    with open("paper.html", "rb") as f:
        text, method = extract_html(f.read())

    # Normalization and quality scoring work on text from any source
    normalized, report = normalize_text(text, NormalizationLevel.academic)
    quality = compute_quality_score(normalized)

    print(f"Method: {method}")
    print(f"Quality: {quality['score']}/100 ({quality['confidence']})")
    print(f"Steps applied: {report.steps_applied}")

Installation::

    pip install docpluck             # PDF only (pdfplumber)
    pip install docpluck[docx]       # + mammoth
    pip install docpluck[html]       # + beautifulsoup4 + lxml
    pip install docpluck[all]        # everything

    # extract_pdf() also requires poppler-utils:
    #   Linux/WSL: apt-get install poppler-utils
    #   macOS:     brew install poppler
    #   Windows:   https://github.com/oschwartz10612/poppler-windows/releases

See Also:
    - docs/README.md — Full usage guide and API reference
    - docs/DESIGN.md — Implementation decisions and rationale
    - docs/BENCHMARKS.md — Benchmark results across all supported formats
    - docs/NORMALIZATION.md — All 15 pipeline steps documented
"""

from .extract import extract_pdf, extract_pdf_file, count_pages
from .extract_layout import extract_pdf_layout
from .extract_docx import extract_docx
from .extract_html import extract_html, html_to_text
from .symbols import (
    SYMBOL_CONTRACT_VERSION,
    explain_symbol,
    symbol_contract,
)
from .normalize import (
    NORMALIZATION_VERSION,
    normalize_text,
    NormalizationLevel,
    NormalizationReport,
)
from .quality import compute_quality_score
from .batch import (
    ExtractionFileResult,
    ExtractionReport,
    count_greek_chars,
    count_replacement_chars,
    extract_to_dir,
)
from .version import get_version_info
from .sections import (
    extract_sections, SectionedDocument, Section,
    SectionLabel, Confidence, DetectedVia, SECTIONING_VERSION,
    sectioning_text_id,
)
from .tables import Cell, Table
from .tables.flatten import (
    FlattenedRow,
    flatten_table,
    flatten_tables_for_paper,
    render_flattened_inline,
)
from .figures import Figure
from .extract_structured import TABLE_EXTRACTION_VERSION, StructuredResult, extract_pdf_structured
# DOCX tables (v2.4.139). Returns the SAME StructuredResult as the PDF path --
# additive, nothing renamed -- so a consumer reading `tables[]` /
# `flattened_rows[]` needs no second code path. Engine chosen by measurement:
# docs/BENCHMARKS_docx_engines_2026-09.md.
from .extract_docx_structured import extract_docx_structured
from .render import RenderReport, render_pdf_to_markdown
from .analyze import ANALYZE_EVENTS_VERSION, AnalyzeStageError, analyze_stages, collect_analyze
from .body import BODY_SCOPE_VERSION, BodyScopeReport, body_scope_text, extract_pdf_body
# Reference entries and in-text citation linking (v2.4.155). Additive: nothing
# else reads it, and it reads only extract_sections' output.
from .references import (
    REFERENCES_VERSION,
    Citation,
    CitationAnalysis,
    Reference,
    ReferenceAuthor,
    extract_citations,
    extract_references,
    link_citations,
    parse_reference,
    parse_references,
)

__version__ = "2.4.164"
__author__ = "Gilad Feldman"
__license__ = "MIT"

__all__ = [
    # Extraction
    "extract_pdf",
    "extract_pdf_file",
    "extract_pdf_layout",
    "extract_docx",
    "extract_html",
    "html_to_text",
    "count_pages",
    # Normalization
    "normalize_text",
    "NormalizationLevel",
    "NormalizationReport",
    "symbol_contract",
    "explain_symbol",
    "SYMBOL_CONTRACT_VERSION",
    "NORMALIZATION_VERSION",
    # Quality
    "compute_quality_score",
    # Body scope (v2.4.155): the text without its reference list
    "extract_pdf_body",
    "body_scope_text",
    "BodyScopeReport",
    "BODY_SCOPE_VERSION",
    # Batch
    "ExtractionFileResult",
    "ExtractionReport",
    "extract_to_dir",
    "count_replacement_chars",
    "count_greek_chars",
    # Version
    "get_version_info",
    # Sections
    "extract_sections",
    "SectionedDocument",
    "Section",
    "SectionLabel",
    "Confidence",
    "DetectedVia",
    "SECTIONING_VERSION",
    "sectioning_text_id",
    # Structured extraction (v2.0)
    "Cell",
    "Table",
    "Figure",
    "TABLE_EXTRACTION_VERSION",
    "StructuredResult",
    "extract_pdf_structured",
    "extract_docx_structured",
    # Table row flattening (v2.4.76, EC-T1) — canonical JSONL contract for
    # downstream stat-verification tools (effectcheck, escimate, scimeto).
    "FlattenedRow",
    "flatten_table",
    "flatten_tables_for_paper",
    "render_flattened_inline",
    # References and citations (v2.4.155)
    "extract_references",
    "extract_citations",
    "parse_reference",
    "parse_references",
    "link_citations",
    "Reference",
    "ReferenceAuthor",
    "Citation",
    "CitationAnalysis",
    "REFERENCES_VERSION",
    # Markdown rendering (v2.2)
    "render_pdf_to_markdown",
    # v2.4.130: opt-in telemetry for the markdown post-process chain.
    # docs/SCOPE.md tells consumers to check `report.statistics_removed`,
    # so it has to be importable from the package root.
    "RenderReport",
    # The staged analysis pipeline, shared by HTTP hosts and in-browser runs.
    "analyze_stages",
    "collect_analyze",
    "AnalyzeStageError",
    "ANALYZE_EVENTS_VERSION",
]
