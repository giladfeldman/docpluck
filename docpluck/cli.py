"""docpluck CLI.

Subcommands:
  docpluck --version              version + git sha JSON
  docpluck extract <file>         emit normalized text
  docpluck extract <file> --sections abstract,references
                                  emit text of just those sections
  docpluck sections <file>        emit SectionedDocument as JSON
  docpluck sections <file> --format summary
                                  emit a human-readable summary
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .version import get_version_info


def _read_bytes(path: str) -> bytes:
    return Path(path).read_bytes()


def _format_for(path: str) -> str:
    p = path.lower()
    if p.endswith(".pdf"): return "pdf"
    if p.endswith(".docx"): return "docx"
    if p.endswith((".html", ".htm")): return "html"
    raise SystemExit(f"unknown file extension: {path}")


def _cmd_extract(args: argparse.Namespace) -> int:
    fmt = _format_for(args.file)
    blob = _read_bytes(args.file)

    if getattr(args, "structured", False):
        return _cmd_extract_structured(args, blob, fmt)

    from . import extract_pdf, extract_docx, extract_html
    sections = [s.strip() for s in args.sections.split(",")] if args.sections else None
    if fmt == "pdf":
        text, _ = extract_pdf(blob, sections=sections)
    elif fmt == "docx":
        text, _ = extract_docx(blob, sections=sections)
    else:
        text, _ = extract_html(blob, sections=sections)
    sys.stdout.write(text)
    return 0


def _cmd_extract_structured(args: argparse.Namespace, blob: bytes, fmt: str) -> int:
    if fmt == "docx":
        # v2.4.139. `--structured` refused DOCX outright, so the only way to see
        # a DOCX's tables was to not have any -- and the DOCX had stated its grid
        # exactly the whole time. Same StructuredResult as the PDF branch, so
        # everything below this point is shared.
        from . import extract_docx_structured

        result = extract_docx_structured(blob)
    elif fmt == "pdf":
        from . import extract_pdf_structured

        result = extract_pdf_structured(
            blob,
            thorough=bool(getattr(args, "thorough", False)),
            table_text_mode=getattr(args, "text_mode", "raw"),
        )
    else:
        # HTML tables are a real gap, but they are NOT covered by this change and
        # are not going to be implied by it. Named, not silently empty.
        sys.stderr.write(
            "--structured supports PDF and DOCX. HTML structured extraction is "
            "not implemented.\n"
        )
        return 2

    if getattr(args, "tables_only", False):
        result["figures"] = []
    if getattr(args, "figures_only", False):
        result["tables"] = []

    if getattr(args, "html_tables_to", None):
        out_dir = Path(args.html_tables_to)
        out_dir.mkdir(parents=True, exist_ok=True)
        for t in result["tables"]:
            html = t.get("html")
            if html:
                (out_dir / f"{t['id']}.html").write_text(html, encoding="utf-8")

    sys.stdout.write(json.dumps(result, ensure_ascii=False, default=list) + "\n")
    return 0


def _cmd_sections(args: argparse.Namespace) -> int:
    from . import extract_sections
    blob = _read_bytes(args.file)
    doc = extract_sections(blob)

    if args.format == "summary":
        lines = [f"sectioning_version: {doc.sectioning_version}",
                 f"source_format: {doc.source_format}",
                 f"sections ({len(doc.sections)}):"]
        for s in doc.sections:
            pages = ",".join(str(p) for p in s.pages) if s.pages else "-"
            lines.append(
                f"  [{s.confidence.value}] {s.label:>22}  pages={pages:6}  "
                f"chars={s.char_end - s.char_start}  via={s.detected_via.value}"
            )
        sys.stdout.write("\n".join(lines) + "\n")
        return 0

    # SectionedDocument.to_dict() rather than a key list built here: the key
    # list this replaced was written before v1.6.1 added `Section.subheadings`
    # and never grew, so the CLI silently omitted a working feature. See
    # sections/types.py.
    payload = doc.to_dict()
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    return 0


def _cmd_render(args: argparse.Namespace) -> int:
    from . import (
        NormalizationLevel,
        extract_pdf_structured,
        flatten_tables_for_paper,
        render_pdf_to_markdown,
    )

    blob = _read_bytes(args.file)
    level = NormalizationLevel(args.level)
    flatten_inline = bool(getattr(args, "flatten_tables_inline", False))
    tables_jsonl = getattr(args, "tables_jsonl", None)

    # If the user asked for a JSONL sidecar, run structured extraction once
    # and pass it to render so we don't pay Camelot twice. The pdftotext run and
    # the pdfplumber parse are shared for the same reason (2026-09-17): without
    # this, `extract_pdf_structured` and the render each made their own, so this
    # branch cost two of each where one does.
    if tables_jsonl:
        from . import extract_pdf, extract_pdf_layout

        raw = extract_pdf(blob)
        try:
            layout = extract_pdf_layout(blob)
        except Exception:
            # Both callees are None-tolerant and fall back to their own parse;
            # a PDF pdfplumber cannot open must still render.
            layout = None
        structured = extract_pdf_structured(blob, _raw_text=raw, _layout_doc=layout)
        md = render_pdf_to_markdown(
            blob,
            normalization_level=level,
            flatten_tables_inline=flatten_inline,
            _structured=structured,
            _layout_doc=layout,
            _raw_text=raw,
        )
        records = flatten_tables_for_paper(structured["tables"])
        out_path = Path(tables_jsonl)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8") as fh:
            for r in records:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    else:
        md = render_pdf_to_markdown(
            blob,
            normalization_level=level,
            flatten_tables_inline=flatten_inline,
        )
    sys.stdout.write(md)
    return 0


def main(argv: list[str] | None = None) -> int:
    # Ensure stdout is always UTF-8 (matters on Windows where the default is cp1252).
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    args_in = list(sys.argv[1:] if argv is None else argv)

    if len(args_in) > 1 and args_in[0] in ("-V", "--version", "version", "-h", "--help", "help"):
        sys.stderr.write(f"docpluck: error: {args_in[0]} takes no arguments\n")
        return 2

    if not args_in or args_in[0] in ("-V", "--version", "version"):
        print(json.dumps(get_version_info()))
        return 0

    if args_in[0] in ("-h", "--help", "help"):
        print("usage: docpluck [--version | extract <file> [--sections L1,L2] [--structured [--thorough] [--text-mode raw|placeholder] [--tables-only|--figures-only] [--html-tables-to DIR]] | sections <file> [--format json|summary] | render <file> [--level none|standard|academic] [--flatten-tables-inline] [--tables-jsonl PATH]]")
        return 0

    parser = argparse.ArgumentParser(prog="docpluck", add_help=True)
    sub = parser.add_subparsers(dest="cmd", required=True)

    extract = sub.add_parser("extract")
    extract.add_argument("file")
    extract.add_argument("--sections", default=None,
                         help="Comma-separated list of section labels to filter.")
    extract.add_argument("--structured", action="store_true",
                         help="Emit JSON with tables and figures (PDF and DOCX; figures PDF only).")
    extract.add_argument("--thorough", action="store_true",
                         help="Accepted for compatibility; no effect on the tables returned (every page is already scanned).")
    extract.add_argument("--text-mode", default=argparse.SUPPRESS, choices=("raw", "placeholder"),
                         dest="text_mode",
                         help="With --structured: how to render table/figure regions in 'text' (PDF only).")
    output = extract.add_mutually_exclusive_group()
    output.add_argument("--tables-only", action="store_true",
                        help="With --structured: omit figures from output.")
    output.add_argument("--figures-only", action="store_true",
                        help="With --structured: omit tables from output.")
    extract.add_argument("--html-tables-to", metavar="DIR", default=None,
                         dest="html_tables_to",
                         help="With --structured: write each structured table's HTML to DIR/<id>.html.")
    extract.set_defaults(func=_cmd_extract)

    sections = sub.add_parser("sections")
    sections.add_argument("file")
    sections.add_argument("--format", default="json", choices=["json", "summary"])
    sections.set_defaults(func=_cmd_sections)

    render = sub.add_parser("render")
    render.add_argument("file")
    render.add_argument(
        "--level",
        # Was "standard" while render_pdf_to_markdown ignored the value and
        # always normalized at `academic`. v2.4.126 made the flag real; the
        # default moved to `academic` so rendered output is unchanged.
        default="academic",
        choices=["none", "standard", "academic"],
        help="Normalization level applied during section detection. "
             "Default: academic (includes statistical-expression repairs). "
             "Lower levels detect fewer sections.",
    )
    render.add_argument(
        "--flatten-tables-inline",
        action="store_true",
        dest="flatten_tables_inline",
        help="Emit a human-readable 'rendered as text' block below each <table> "
             "with one labelled sentence per body row (e.g. "
             "'Importance: t(741) = 3.93, p < .001, d = 0.29'). Bounded by "
             "HTML-comment sentinels. Default off — pass --tables-jsonl for "
             "the structured form consumed by downstream stat-verification tools.",
    )
    render.add_argument(
        "--tables-jsonl",
        metavar="PATH",
        default=None,
        dest="tables_jsonl",
        help="Write one FlattenedRow JSON record per line to PATH. Canonical "
             "extraction contract for downstream stat-verification tools "
             "(effectcheck, escimate, scimeto).",
    )
    render.set_defaults(func=_cmd_render)

    try:
        parsed = parser.parse_args(args_in)
        if parsed.cmd == "extract":
            if parsed.sections is not None:
                if parsed.structured:
                    extract.error("--sections cannot be combined with --structured")
                if not all(label.strip() for label in parsed.sections.split(",")):
                    extract.error("--sections requires a comma-separated list of non-empty labels")
            if not parsed.structured:
                for flag in ("tables_only", "figures_only", "thorough", "text_mode", "html_tables_to"):
                    if getattr(parsed, flag, None) not in (None, False):
                        extract.error(f"--{flag.replace('_', '-')} requires --structured")
    except SystemExit as exc:
        return int(exc.code) if exc.code is not None else 2
    return parsed.func(parsed)


if __name__ == "__main__":
    raise SystemExit(main())
