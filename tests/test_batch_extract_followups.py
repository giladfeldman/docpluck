"""
Regression tests for the D3/D5/D6/D7 consumer follow-ups shipped in v1.4.2.

Renamed 2026-09-17: the old filename named a downstream project, and this
repo is PUBLIC. The tests are about batch extraction, not about any one
consumer.

Groups covered:
- D7.1: extract_pdf_file raises FileNotFoundError on missing paths.
- D7.2: NormalizationReport.steps_changed only lists steps that actually
        modified the input.
- D6:   extract_to_dir writes normalized text + sidecar, populates an
        ExtractionReport, and records failures rather than raising.
- D3:   docpluck.get_version_info() + CLI print the version tuple as JSON.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from docpluck.testing import require_corpus_pdf

import docpluck
from docpluck import (
    ExtractionReport,
    NormalizationLevel,
    extract_pdf_file,
    extract_to_dir,
    get_version_info,
    normalize_text,
)
from docpluck.cli import main as cli_main

import sys as _sys
_sys.path.insert(0, os.path.dirname(__file__))
from conftest import requires_pdftotext  # noqa: E402


# ─── D7.1: extract_pdf_file error handling ─────────────────────────────────

class TestExtractPdfFile:
    def test_missing_file_raises_clean_error(self, tmp_path: Path):
        missing = tmp_path / "does_not_exist.pdf"
        with pytest.raises(FileNotFoundError, match="does_not_exist.pdf"):
            extract_pdf_file(missing)

    def test_directory_instead_of_file_raises(self, tmp_path: Path):
        with pytest.raises(FileNotFoundError, match="not a regular file"):
            extract_pdf_file(tmp_path)

    def test_accepts_str_and_path(self, tmp_path: Path):
        missing = tmp_path / "x.pdf"
        # Both string and Path inputs should produce the same error class.
        with pytest.raises(FileNotFoundError):
            extract_pdf_file(str(missing))
        with pytest.raises(FileNotFoundError):
            extract_pdf_file(missing)


# ─── D7.2: NormalizationReport.steps_changed ───────────────────────────────

class TestStepsChanged:
    def test_empty_string_yields_no_changed_steps(self):
        _, report = normalize_text("", NormalizationLevel.academic)
        assert report.steps_changed == []
        # steps_applied still records the pipeline order for diagnostics.
        assert len(report.steps_applied) > 0

    def test_pure_ascii_prose_has_empty_steps_changed(self):
        text = "The participants completed a questionnaire.\n"
        _, report = normalize_text(text, NormalizationLevel.academic)
        assert report.steps_changed == []

    def test_real_stats_record_relevant_changed_steps(self):
        text = "Results showed eta\u00b2 = .054, p = 03 and CI [0.1; 0.5]."
        # RE-FIXTURED 2026-08-14: A2 is deleted, so it can no longer appear.
        # The INVARIANT this test exists for is untouched and still asserted —
        # `steps_changed` records exactly the steps that altered the text, and
        # is a strict subset of `steps_applied`. Only the roster changed: A4 (CI
        # delimiter) and A5 (Greek/superscript) are NOTATION and stay; A2 was
        # REPAIR of the paper's own error and went, so `p = 03` passes through
        # and no step is credited for it.
        out, report = normalize_text(text, NormalizationLevel.academic)
        assert "A4_ci_delimiter_harmonization" in report.steps_changed
        assert "A5_math_symbol_normalization" in report.steps_changed
        assert not any("A2" in s for s in report.steps_changed), report.steps_changed
        assert "p = 03" in out, "A2 is retired; the value is delivered as printed"
        # steps_changed is a strict subset of steps_applied.
        assert set(report.steps_changed).issubset(set(report.steps_applied))

    def test_to_dict_exposes_both_lists(self):
        _, report = normalize_text("hello", NormalizationLevel.academic)
        d = report.to_dict()
        assert "steps_applied" in d
        assert "steps_changed" in d


# ─── D6: extract_to_dir + ExtractionReport ─────────────────────────────────

@requires_pdftotext
class TestExtractToDir:
    def test_missing_file_is_recorded_not_raised(self, tmp_path: Path):
        report = extract_to_dir(
            [tmp_path / "nope.pdf"],
            out_dir=tmp_path / "out",
            level=NormalizationLevel.academic,
        )
        assert isinstance(report, ExtractionReport)
        assert report.n_total == 1
        assert report.n_ok == 0
        assert report.n_failed == 1
        assert "FileNotFoundError" in (report.results[0].error or "")

    def test_receipt_round_trip(self, tmp_path: Path):
        report = extract_to_dir(
            [tmp_path / "nope.pdf"],
            out_dir=tmp_path / "out",
        )
        receipt_path = report.write_receipt(tmp_path / "out" / "_receipt.json")
        assert receipt_path.exists()
        loaded = json.loads(receipt_path.read_text(encoding="utf-8"))
        assert loaded["docpluck_version"] == docpluck.__version__
        assert loaded["n_total"] == 1
        assert loaded["n_failed"] == 1

    def test_real_pdf_happy_path(self, tmp_path: Path):
        # One paper from the custodian's committed manifest. Not a glob: a
        # directory listing that quietly returned nothing used to skip here, so
        # this test reported success without extracting anything.
        pdfs = [require_corpus_pdf("apa/efendic_2022_affect.pdf")]
        report = extract_to_dir(
            [pdfs[0]],
            out_dir=tmp_path / "out",
            level=NormalizationLevel.academic,
        )
        assert report.n_total == 1
        assert report.n_ok == 1
        assert report.n_failed == 0
        # Sidecar + text file were written.
        assert (tmp_path / "out" / f"{pdfs[0].stem}.txt").exists()
        assert (tmp_path / "out" / f"{pdfs[0].stem}.json").exists()
        # Per-file result has the version metadata propagated.
        r0 = report.results[0]
        assert r0.ok is True
        assert r0.n_chars_normalized > 0


# ─── D3: version info + CLI ────────────────────────────────────────────────

class TestVersionInfo:
    def test_get_version_info_has_all_keys(self):
        info = get_version_info()
        assert set(info.keys()) >= {"version", "normalize_version", "git_sha"}
        assert info["version"] == docpluck.__version__

    def test_cli_version_prints_json(self, capsys):
        rc = cli_main(["--version"])
        assert rc == 0
        out = capsys.readouterr().out.strip()
        parsed = json.loads(out)
        assert parsed["version"] == docpluck.__version__
        assert "normalize_version" in parsed
        assert "git_sha" in parsed

    def test_cli_default_is_version(self, capsys):
        rc = cli_main([])
        assert rc == 0
        out = capsys.readouterr().out.strip()
        parsed = json.loads(out)
        assert parsed["version"] == docpluck.__version__

    def test_cli_unknown_arg_returns_nonzero(self, capsys):
        rc = cli_main(["--wat"])
        assert rc == 2

    @pytest.mark.parametrize("args", [
        ["--help", "junk"],
        ["--version", "junk"],
        ["extract", "missing.pdf", "--structured", "--tables-only", "--figures-only"],
        ["extract", "missing.pdf", "--tables-only"],
        ["extract", "missing.pdf", "--figures-only"],
        ["extract", "missing.pdf", "--thorough"],
        ["extract", "missing.pdf", "--text-mode", "placeholder"],
        ["extract", "missing.pdf", "--html-tables-to", "out"],
        ["extract", "missing.pdf", "--structured", "--sections", "abstract"],
        ["extract", "missing.pdf", "--sections", ""],
        ["extract", "missing.pdf", "--sections", " , "],
        ["extract", "missing.pdf", "--sections", "abstract, "],
    ])
    def test_cli_rejects_invalid_options_before_reading_input(self, args, capsys):
        assert cli_main(args) == 2
        captured = capsys.readouterr()
        assert not captured.out
        assert "error:" in captured.err
