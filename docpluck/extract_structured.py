"""
docpluck.extract_structured — top-level structured PDF extraction.

Captions, figure captions and table notes are read from the pdftotext TEXT
channel; the pdfplumber LAYOUT channel supplies geometry only (table regions,
per-cell boxes, where a caption line or a note sits on the page). Tables come
from Camelot, with a whitespace/isolated fallback. (Until 2026-09 this
docstring called the module pdfplumber-free; it has used the layout channel for
geometry since region-driven capture, per L-006's successors.)

Pipeline:
    1. ``extract_pdf`` → linear pdftotext text + page count.
    2. ``find_caption_matches`` → "Table N" / "Figure N" caption lines on
       each page.
    3. ``extract_tables_camelot`` + region-driven capture → cell-bearing tables.
    4. Match each table to its same-page caption (label, caption text); a
       caption with no grid falls back to whitespace cells or an isolated table.
    5. ``_attach_table_notes`` → each captioned table's printed note into
       ``footnote`` (``tables.notes``), moved out of the grid only where it
       survives there verbatim.
    6. Build :class:`Figure` dicts from figure captions.
    7. Optional placeholder mode replaces caption lines with
       ``[Label: caption]`` markers.
"""

from __future__ import annotations

import os
import unicodedata
import re
from collections.abc import Callable
from typing import Literal, Optional, TypedDict

from .extract import extract_pdf, count_pages
from .figures import Figure
from .tables import CONTENT_NOT_CAPTURED, Cell, Table, content_status_for
from .tables.detect import (
    _bbox_of_caption_line,
    caption_orientation,
    line_is_drawn_upright,
    line_is_rotated_furniture,
    recurring_rotated_lines,
    rotated_caption_direction,
    rotated_caption_end,
    upright_row_texts,
)
from .tables.rotated import read_rotated_table
from .tables.camelot_extract import (
    CAMELOT_UNAVAILABLE_EVENTS,
    extract_tables_camelot,
)
from .tables.captions import (
    CaptionMatch,
    caption_anchor_is_in_text_reference,
    find_caption_matches,
    printed_continuation_heads,
    printed_continuation_label,
)
from .tables.render import cells_to_html, sync_header_rows
from .tables.caption_rows import move_caption_rows_out_of_grid
from .tables.whitespace import grid_is_body_prose
from .resources import component_status, incomplete_method_pieces
from .glyph_names import repair_glyph_names
from .telemetry import fallback_scope, record_fallback


# CORRECTION 2026-09-04 (todo.md W-0023), placed here rather than edited into the note
# below so the historical text stays verbatim: the v2.4.11 entry in that note says "three
# TEXT-LOSS defects closed". ONE closed. Its (a) -- the caption clip keyed on
# `detect._column_runs` -- and its (b) -- anchor-relative row clustering in
# `whitespace._cluster_into_rows` -- were both written, measured and REVERTED before v2.4.134
# was tagged, and their functions were deleted with the reverts. `_column_runs` exists in no
# commit (`git log --all -S"def _column_runs"` is empty). Only (c), the prose guard before
# `_pick_better_table`, shipped. Both of those defects are OPEN, pinned by the xfail in
# tests/test_r1_whitespace_cells_wiring_real_pdf.py. The claim below read as current for 16
# days and a mandatory gate was built on it, so it is corrected here and kept there.
TABLE_EXTRACTION_VERSION = "2.4.34" # v2.4.34 (2026-11-30, v2.4.163): table cells get the same W0s recovery of code-less and number-form operator glyphs (SAGE minus as a C0 control, equals as "¼"). Previous: v2.4.33 (2026-11-19, v2.4.162): one number reader for every cell shape (US-grouped numbers typed, a detached sign refused); header df bound to its own column, t(df)/chi2(df) headers; a repeated statistic displaces the earlier block whole; domain table (value_out_of_domain); half-read combined cells listed (estimate_not_parsed, interval_not_parsed); a cell without an interval under an estimate-and-interval header is not an estimate (cell_shape_not_estimate_interval). Previous: v2.4.32 (2026-11-16, v2.4.161): a later column binding the same field wins whole (unparsed reason field_bound_by_later_column); a cell printing two stacked results is not bound; a grid copied from a neighbouring table is removed and the table keeps its own text; a repeated sign row is dropped; bracket intervals are read inside their wrapper; Cohen's h/w/f/kappa, Hedges, r-squared, generalized eta and log OR are not typed as d; typed_without_header; ASCII minus in every table field; captions printed under tables. Previous: v2.4.31 (2026-11-13, v2.4.160): copy-protected PDFs with an empty user password reach Camelot decrypted; the running-text check folds ligatures (NFKC) on both channels; new keys unmapped_glyph_fonts (result), unparsed and fields["est_kind"] (flattened rows); a caption no longer types a column from a capital D or the word "or". Previous: v2.4.30 (2026-11-11, v2.4.159): tied captions pair by position (nearest caption above the grid); a grid holding under 25% of its printed table (under its caption) is set aside for the full text; a side-by-side column body stops at the table note or a numbered section heading; a minus sign printed on the line above a value joins it; raised footnote letters in cells become ^a; a page printing "Table N (continued)" labels its topmost grid; a descending printed CI passes through with fields["CI_order"]="descending". Previous: v2.4.29 (2026-11-01, v2.4.158): a page-furniture rule must also recur on a caption-free page (a table series keeps its own closing rule). Previous: v2.4.28 (2026-10-31, v2.4.157): caption-only regions take their rule extent; side-by-side lines in one cell keep page order; overflowing row labels return to the stub; stacked header labels fold; word-table wraps join on cell evidence. Previous: v2.4.27 (2026-10-29, v2.4.156): fields_raw on every record; typed descriptive cells (M (SD), b (SE), n (%), est [CI]) with fields["group"]; M=/SD= rows and x-led label wraps are data; caption lines leave the grid; recurring section lines and label-only rows over data stay body rows; nested spanning headers are not arm groups; uncaptioned continuation pages are linked. Previous: v2.4.26 (2026-10-24, v2.4.155): a grid opening with a printed "TABLE N (Continued)" is labelled Table N (matched, new optional key continuation_of); a grid whose first row is its bare "Table N" label is paired with Table N's caption; a lone-minus row joins its number, never the SE below it; a stacked data row is no longer a header row; flatten skips the grid's own label/caption rows, types U and z, parses values carrying footnote/significance marks, carries a printed inequality as <key>_op, keeps a statistic column under no group header out of every arm, treats a label repeated over each column of its span as one arm, and flattens a grouping that binds no statistic as one record per row; also camelot stream keeps the textline it dropped on an exact row-boundary tie (a recovered header line or row label) and joins the rows the tie split; two values Camelot appends into one cell keep a space between them; side-by-side tables reach their ruled bottom instead of stopping at the first blank gap; the upright whitespace grid splits words the page spaces without space glyphs; a heading under a column-header row stays its own row; a merged data row is no longer taken for a header row; flatten reads a df column's "2, 40" pair, packed arms with alphanumeric labels ("1A"), and refuses an estimate from a worded interval cell. Previous: v2.4.25 (2026-10-23, v2.4.154): an uncaptioned candidate that copies its page text is no longer kept because of a page number or a decreasing evenly spaced axis column. Previous: v2.4.24 (2026-10-14, v2.4.154): a Camelot grid reaches the end of its printed table (rows below an indented sub-block or label-only row are appended with the grid's own columns); a minus sign Camelot's text layer dropped (TeX/MathTime symbol fonts) is put back from the page; side-by-side captions are found when the PDF draws its spaces as glyphs; a super-header row keeps its labels when only its stub cell is leaked caption prose; flatten binds columns to the group header that spans them (wrapped headers are not groups), carries fields.p_text and fields.CI_kind; a four-line caption region stops at its header lines. Previous: v2.4.23 (2026-10-13, v2.4.153): a flattened sentence states the interval level the table prints (header, super-header, caption, note) instead of always "95% CI"; no level or two levels -> bare "CI"; new field fields.CI_level only when stated (69 of 10,713 manifest rows in 6 papers change: 59 to "CI", 10 to "90% CI"). Previous: v2.4.22 (2026-10-06, v2.4.151): a caption in one column of a two-column page no longer runs its box into the other column's prose; the box stops at the neighbouring column's first glyph (12 firings over 101 manifest papers, 2 tables changed, both improved, 0 regressed); a cell-less table closed by its own note reads its body up to the note instead of stopping at 1500 chars or the first sentence-shaped line, and only ever adds to the old body (95 of 595 table captions over 125 manifest papers, 0 shortened); in a numeric table a wrapped lowercase label or text line joins its row, a CI printed under its coefficient joins it, and a row with its own values is no longer glued to the row above; flatten keeps a label printed right of the stub (82 of 1,041 grids changed, 0 statistic values lost, 0 cell words lost). Previous: v2.4.21 (2026-10-05, v2.4.150): table cells read through the Linotype Pi glyph-name repair (docpluck/glyph_names.py), so `=` `<` `-` in an affected font's cells are no longer `!` `'` `&`. Previous: v2.4.20 (2026-10-01, v2.4.149): a table pass that failed is named in `method` as a `+<stage>_failed` piece (0 of 125 healthy manifest papers), the lattice raster always comes from pdfium and a failed render is retried, and flatten types "<effect> and CI" columns and reads an en dash in sign position as a minus (59 rows in 16 of 1,114 manifest tables, each checked on the page). # v2.4.19 (2026-10-01, v2.4.148): stored table output changes in four ways -- a caption stops at its own header row (16 of 1,114 manifest tables), header_rows is the <thead> row count of the table's own html (250 tables), new field header_text_below_caption keeps the statistic labels the caption no longer swallows, and flatten no longer labels 10.1037/pspp0000586 Table 9 means as r. # v2.4.18 (2026-09-28, v2.4.147): stored table output changes in eight ways -- PDF tables carry their printed note in `footnote` (and note rows leave the grid only when verbatim there); a table printed sideways is read in its own frame (`cell_geometry="whitespace_rotated"`) or ships its own lines, and every table carries `content_status`; a caption label alone on its line no longer empties its table; a right-column caption box starts at the caption; a super-header's span is read from the page into `colspan`; a Camelot column fused under a super-header is re-split; above 40 pages lattice reads only caption pages (`lattice_scope:` in `method`); memory exhaustion is retried and, if it still degrades output, named as `incomplete:resource_exhausted` in `method`. Previous: v2.4.17 (2026-09-25, v2.4.145): a ruled table no longer absorbs the next table's caption and rows (the 2c8b0dd regression, incl. a fabricated F row); region/caption/note guards narrowed; Nature `N |` captions read; uncaptioned Camelot grids KEPT with caption_status="uncaptioned_candidate" instead of dropped; every Table carries caption_status; method never carries +pdfplumber_recovery/+pdfplumber_word_patch. Previous: v2.4.16 (A BROKEN CAMELOT IS NOW NAMED IN `method`, NOT SILENT, 2026-09-22): `extract_tables_camelot` caught its own ImportError and both per-flavor exceptions and returned `[]` normally, so `camelot_failed:` never reached the method string -- a document that got zero tables because Camelot could not run was BYTE-IDENTICAL in `method` to a document that has none. Measured on apa/chan_feldman_2025_cogemo.pdf: before, both flavors raising gave `method=pdftotext_default`; after, `...+camelot_failed:camelot_all_flavors_failed`. The table COUNT was 9 in every arm (the whitespace/isolated fallback backfills one table per caption), so neither the count nor the method string was ever a signal. THIS VERSION IS BUMPED BECAUSE THE STORED VALUE CHANGED: a consumer keying archived `method` strings on `table_extraction_version` could not otherwise tell a pre-fix record from a post-fix one, which is the exact failure an unbumped pipeline version has already caused in this project once. On a healthy machine nothing changes at all. # v2.4.15 (THE REGION MUST COVER THE TABLE, NOT THE CAPTION, 2026-09-12): four defects in table-region detection, each of which DELETED published columns or rows with no error and no log line. (a) `detect._horizontal_rules_in` required a ruled line to be entirely CONTAINED in the search band, and the band is built at the CAPTION's x-range -- so it was blind to exactly the rules that establish a grid. On 10.1001/jamanetworkopen.2023.39337 p9 the caption spans 141pt while Table 3's twenty rules each span 515pt: all twenty were rejected and ten 10pt-wide row decorations were kept, which still cleared LATTICE_MIN_HORIZONTAL_RULES, so the lattice branch fired on furniture and produced a caption-width region. Camelot, handed a 141pt strip, correctly reported 2 columns; the printed table has 7. FIVE OF SIX DATA COLUMNS, and the Sodium and Physical-activity values of the surviving one, appeared ZERO times in the 59 KB render -- not mis-parsed, absent. Now keyed on x-OVERLAP, which is the safe widening test for a ruled line specifically because a rule does not cross a page column gutter. (b) Rules drawn CELL BY CELL arrive as one segment per column, and a segmented rule only overlaps the band where the caption happens to sit: on ieee_access_2 p55 the three header segments run 77.5->123.1, 123.1->200.5, 200.5->286.4 with the caption at 280.4->319.6, so overlap alone reached one segment of a three-column grid. `_coalesced_horizontal_rules` merges collinear end-to-end segments first; a single-span rule is returned unchanged. (c) `_longest_aligned_run` compared only column START edges, so a run severed wherever a right-aligned cell changed WIDTH. On 10.1371/journal.pmed.1004323 p10 Table 3 the last two rows print bare counts (`0`, `3`) where the rows above print `3/5 (60.0%)`: their cells begin ~29pt further right -- past _COLUMN_EDGE_TOL_PT -- while ENDING on exactly the same edge, so the run stopped early and `fenylefrine 0 3` / `ephedrine 0 2` were cut off. `_edges_align` now accepts a column aligned on its START **or** its END edge, which is what a table actually is: left-aligned labels beside right-aligned numbers. Widening the tolerance instead would approach the inter-column gutter and merge real columns. (d) A located region is now widened to the full width of the rows it ALREADY contains that begin at its left edge (`_widen_to_left_aligned_rows`), because the run locks onto the MODAL body shape and a column populated only in the header and one summary row is narrower than the table. Same paper: `Rel. risk (95% CI) 1.19 (0.33-4.31)` and `P value 1.00` sat outside the box Camelot was given. Gated OFF for the `caption_only` fallback, where no grid was located and widening is the documented cog_emo Table 8/9 regression. MEASURED, deterministically and two-sided: over 40 PDFs sampled random.Random(20260912) from a 10,049-PDF repository, 25 carrying >=1 table caption and 62 captioned regions, column-clipped regions fell 43 -> 34 with 7 papers improved and 0 worsened ((a)+(b) only; the clip detector shares (d)'s left-edge criterion so it cannot judge (d) and was not used to). On the 6-paper canary set 2 renders changed and 3 were BYTE-IDENTICAL, and a token census over both changed renders shows nothing lost: pavlou +163 token instances with 0 tokens reduced, plos_med +687 chars with 0 tokens vanished. plos_med Table 4 also stops being a copy of Table 3 -- its caption sat above the anesthetic-complications grid, so every surgical-reintervention row reached no structured table at all. Ground truth for all four is the rasterized page (pdftoppm -r 130/150), never another extractor. Pinned by tests/test_lattice_region_not_clipped_to_caption_width_real_pdf.py and tests/test_region_covers_sparse_columns_real_pdf.py, all watched RED first. THIS VERSION MUST BUMP: consumers read `table_extraction_version` as the identity of the pipeline that produced a table, and table content changed. # v2.4.14 (THE DECLARED HEADER COUNT IS A CEILING, 2026-09-08): `_clean_grid` re-derived the header-row count from cell length and numeric ratio even when the source document had STATED it. Word records repeating header rows in `w:trPr/w:tblHeader` and mammoth turns exactly that into `<th>`, so on a markup DOCX table the count is a fact the file declares, not an inference. Measured over the 19 DOCX in custody: 122 tables, 57 declaring a count, 21 where the guess exceeded the declaration -- 42 rows of PUBLISHED STATISTICS deleted from `flattened_rows` (10.5281/zenodo.21911212 Table 10 shipped 23 of 26 rows, dropping two full results rows with CIs and p-values). The ceiling reaches the `html` channel too (`cells_to_html`), so html-vs-flatten header divergence went 21/122 -> 0/122; one input can never give two answers. PDF blast radius measured at ZERO -- every PDF call site calls `cells_to_html(cells)` bare and passes no declaration. THIS VERSION MUST BUMP even though PDF output is byte-identical: consumers read `table_extraction_version` as the identity of the pipeline that produced a table, and DOCX table content changed. Also in this stratum: `extract_docx_structured` ships DOCX tables to consumers for the first time (engine chosen by measurement over 16 DOCX / 5,091 cells; python-docx disqualified for silently returning 0 tables inside `w:sdt` content controls). # v2.4.13 (W0r, THE UNMAPPED-GLYPH MINUS, 2026-09-02): the `<td>` channel destroyed minus signs on published statistics, because the repair was keyed on the literal `(cid:0)` pdfminer.six emits and Camelot 2.0.0 does not use pdfminer.six - `camelot/utils.py` imports LAParams/LTChar from `playa.miner`, whose `Font.decode` falls back to an identity map, so the same unmappable code 0 arrives as a raw NUL. The repair became a green-shaped no-op the day the table backend changed and nothing failed. Measured on one file: Camelot page 4 stream = 21 cells with NUL / 0 with "(cid:0)"; pdfplumber = 0 / 31; pdftotext decodes all 31 correctly as U+2212, so the page is intact and only this channel loses them. HARM: 10.1016/j.joep.2020.102350 p2 prints `Cramer's V = 0.067 [-0.108, 0.218]`, an interval SPANNING zero, and we shipped a cell every consumer reads as EXCLUDING zero; p4 prints `199 -1 -31 -30 213 14 31 17` and we shipped the three signed values unsigned beside three intact unsigned ones. Both rasterized and read. `cell_cleaning.recover_unmapped_glyph_minus` recovers BOTH spellings - a rule keyed on one library's spelling of "I could not decode this" is one dependency bump from silence - and lives in `clean_cell_text`, so flatten, cells[].text, raw_text and the rendered <table> agree. GATED, and the prevalence sweep is why: the code-0 slot is not a minus everywhere, it is whatever that font left unmapped. 10.1017/s1930297500007956 uses it for an EXTENSIBLE OPENING PAREN with code 1 as its closing partner (rasterized p17: `y_i ~ Gaussian((mu1, mu2), [...]^-1)`), where the ungated rule fires 25 times and fabricates a minus each time. Two typographic discriminators separate the classes across every affected paper: a code-1 partner in the text, and whether the marker shares a line with its digits. U+FFFD is deliberately NOT covered - it lands in the OPERATOR slot, and on one rasterized page the same codepoint is both <= and >=. MEASURED: source prevalence 3/200 sampled papers (1.5%), 86 sites; shipped output over the 26-paper render baseline under a two-arm guard diff, 2 papers, 86 destroyed sites -> 0, 74 lines changing exactly as the rule predicts and 17 adjudicated as a fold-to-split that loses nothing. THOSE TWO 86s ARE DIFFERENT MEASUREMENTS OVER DISJOINT PAPER SETS and must not be quoted as one figure. Tools: tools/diag/unmapped_glyph_prevalence_scan.py, tools/diag/unmapped_minus_guard_diff.py. KNOWN AND NOT FIXED HERE: `whitespace._UNMAPPED_GLYPH_RE` matches only `(cid:N)`/U+FFFD while camelot_extract.py:715 runs that gate on Camelot cells, so it cannot see the new spelling of the marker its own docstring promises to condemn; widening it changes which grids are ACCEPTED, whose failure mode is text loss, so it gets its own measurement first (tools/diag/unmapped_marker_gate_census.py). # v2.4.12 (REAL PER-CELL GEOMETRY, 2026-08-19): every Camelot cell shipped `(0.0, 0.0, 0.0, 0.0)` while Camelot itself held real coordinates for each one - register A1/G6a, open across two releases and the single item blocking three known defects. Reading `ct.cells[r][c]` is one line; it took two releases because EVERY way of getting it wrong produces WRONG coordinates rather than empty ones, and a wrong bbox is worse than none - it answers, plausibly, and the answer is off by a page. G4 named four traps (bottom-up vs top-down; 1- vs 0-indexed pages; cells emitted AFTER docpluck trims rows; the whitespace path's zero table bbox) and deferred the work until the guard could be built first. Building the guard found TWO MORE, both live on real papers. T5: Camelot silently ROTATES a page whose text is sideways and reports coordinates in that rotated frame - 10.1001/jamanetworkopen.2023.39337 p8 reports rotation=anticlockwise, pdf_size=(792,612) and a table bbox reaching x=730.7, off-page in pdfplumber's 612-wide frame, while pdfplumber reports rotation=0; also 10.1017/s0007123424000024 p6 (clockwise), whose converted boxes come out with a NEGATIVE top. 2 of 8 papers probed. T6: `_augment_lattice_with_stream_rows` pd.concat's stream rows onto `ct.df` and never touches `ct.cells`, so 10.1038/s41598-023-50423-7 ships df=61x4 against cells=20x4 - zipping by index would give 41 rows of published data another row's rectangle. THE GUARD: each rectangle is converted to pdfplumber space, `chars_in_bbox` is asked what stands there, and the result scored by character-multiset CONTAINMENT - exact equality is the wrong predicate and the probe said so before the code was written, because Camelot assigns a whole text object to ONE grid cell even when its glyphs spill past that cell's column edges. Measured: per cell 86.3% score >=0.95 under the correct transform against 2.1%/1.5%/1.5% under T1/T2/T3; per TABLE the median correct score is 0.98 while ALL 200 tables fall below 0.30 under every trap. Gate 0.60, in a real gap - on the shipped corpus the lowest ACCEPTED table scores 0.70 and the two rejected score 0.55 and 0.53. All-or-nothing per table: a half-verified grid carries real boxes on some cells and zeros on others with nothing to tell them apart. Verification is SAMPLED (40 cells, fixed stride - never random), the geometry is not: `chars_in_bbox` is O(chars-on-page), so full verification costs 78.9 ms/table and grows with the grid, on the service's per-request path; the cap makes it 40.0 ms/table independent of size and changed NO verdict across 200 tables. The three row-trims each gained an index-returning `_keep_after_*` sibling and became one-liners over it - one implementation, two views, so the raw-row mapping cannot drift from the trim; behaviour verified identical to the originals over 6,002 generated matrices. Table gains `cell_geometry`, on EVERY table from EVERY path: "verified:<fraction>" or the named refusal (camelot_rotated_page, grid_shape_mismatch, roundtrip_failed, no_layout, whitespace_native, no_cells). An earlier draft left it unset on the non-Camelot paths and the census showed 11.6% of tables reporting nothing - which both hid the state and UNDERSTATED what we ship, since the whitespace path's boxes are built from pdfplumber words and are real by construction. Census on the shipped path (python tools/diag/cell_geometry_census.py, 12 papers, 69 tables): 81.2% verified, 10.1% no_cells, 2.9% roundtrip_failed, 2.9% grid_shape_mismatch, 1.4% camelot_rotated_page, 1.4% whitespace_native - and 5,206 of 5,686 cells (91.6%) now carry a real bbox where every one was (0,0,0,0). THIS IS THE FOUNDATION, NOT THE FIX: register J's two open text-loss defects and the FUSED-GRID class (G6h) are unblocked, not closed. # v2.4.11 (three TEXT-LOSS defects closed, 2026-08-19): the three gold-verified defects that had been sitting behind xfail(strict) because a fix for each was attempted and REVERTED. (a) detect._bbox_of_caption_line grouped a page's chars by round(top) ACROSS THE WHOLE PAGE and returned min(x0)/max(x1), so on a two-column page the caption's y-row also held the neighbouring column's body line - chan_feldman_2025_cogemo p8 gave a 441.8pt caption bbox for a table occupying 214pt, the region swallowed that column's prose, and every grid guard then rejected the table "on its own merits". Five sessions read this as a guard-tuning problem; it is horizontal, not vertical. Clipped to the caption's COLUMN RUN (detect._column_runs), keyed on the page's own gutter: the caption's inter-word gaps top out at 3.1pt against a 10.5pt gutter - TYPOGRAPHIC evidence, a band the renderer emitted. Region words 266->107. (b) whitespace._cluster_into_rows measured the y-gap to the PREVIOUS WORD; words are sorted by (top, x0) so the running previous-top creeps in sub-threshold steps and an arbitrarily tall band collapses into one row. Measured over the 26-paper baseline with tools/diag/row_cluster_census.py: 30 of 60 caption-anchored regions smeared across 8 papers. THE 2026-08-04 REVERT'S COUNTER-EXAMPLE WAS ITSELF THE DEFECT - xiao Table 4's "94.4pt legitimately tall row" is the entire table body (stacked header, 5 product rows, 5 CI continuation lines, 75 words) and that table emitted cells=0; it is now 7 rows / 35 cells. Four geometric discriminators had been designed and rejected around a constraint that did not exist. (c) _pick_better_table arbitrated on SHAPE alone, so a Discussion paragraph Camelot structured as a 4x2 grid outranked and replaced maier Table 7's gold-exact 3x5 descriptives; candidates are now tested for prose dominance (whitespace.grid_is_body_prose) BEFORE arbitration. THE FIRST REMEDY RE-CREATED THE DEFECT: a continuation re-merge folded an indented single-baseline line back into the row above, passed 31 green tests, and the corpus guard-diff said 21 tables lost cells (-867) and 12 lost raw_text - each fold EXTENDED the row so the contiguity test could never fail (10.1111/jomf.13036 Table 6: rows labelled 1/2/3/4+ are indented past their group label, so all five folded into one 75pt row). Deleted, not tuned. Same guard-diff also caught grid_is_body_prose condemning a REAL 33x4 qualitative table (10.5465/amc.2022.0006 T4, 70 cells / 2,008 chars - closed with a header-row veto reusing cell_cleaning._is_header_like_row) and, worse, that guard DELETING rather than substituting when the fallback was empty; the rejection is now PROVISIONAL (the candidate is stashed and restored, recording table_prose_rejection_reverted_no_replacement). Gate: tools/diag/table_capture_guard_diff.py, --isolate <change> for attribution. See docs/OVERHAUL_REGISTER.md section J and LESSONS L-046/L-047. # v2.4.10 (whitespace grid-guard accuracy, 2026-08-04): TWO false-negative classes in the guard that decides whether a whitespace/char grid is a real DATA table. (a) _CAPTION_LABEL_RE was UNANCHORED, so a mid-sentence CROSS-REFERENCE in a footnote/prose cell ("…al. (2007) in Table 8.", "…in Figure 2. We summarized…") read as an absorbed caption and condemned the whole grid; anchored to ^\s* to match the discipline camelot_extract._CAPTION_ROW_PATTERN already documents (its comment notes anchoring is why an inline "see Table 2" does not match). (b) the clean-data-cell test matched a SINGLE numeric token, so every multi-token APA COMPOSITE was scored as non-data — `2.84 [1.89]` (mean [SD]), `3.47 [1.23] (170)` (mean [SD] (n)), `2.84 ± 1.89`, `0.42***` — and a descriptives table built from them scored clean_data_rows=0 and was discarded as prose. Replaced the shape regex with a NUMERIC-DOMINANCE test (_cell_is_clean_data: digit-bearing AND free of substantive words), which generalises to composites not yet seen instead of chasing each with another alternation; the prose side is unmoved, so absorbed body text is still rejected. 101-PDF guard-diff: 24 tables recover (up from 20 at v2.4.120), 0 regressed, 0 foreign-caption acceptances. # v2.4.9 (RC-T cycle 4 own-caption exemption, 2026-08-04): _whitespace_grid_is_clean rejected ANY grid containing a "Table N."/"Figure N." caption cell — the signature of a region that absorbed a NEIGHBOURING table's caption. But detect._region_for_caption builds every region as _union(caption_bbox, geom_bbox), so a caption-anchored region ALWAYS contains its OWN caption by construction (the region-driven Camelot pass needs it for pairing). The guard therefore condemned EVERY region grid: whitespace_cells returned 0 cells corpus-wide (19/19 chan_feldman+maier regions) and each table fell to the raw_text fallback, which truncates rows. The exemption is IDENTITY-based, not position-based: the anchoring caption's number is threaded from the region spec (extract_structured) / region.caption_match (whitespace) into the guard, and a caption cell is exempt ONLY when it names THAT exact number, sits within _OWN_CAPTION_MAX_ROW, and is the first such match — per-CELL, and opt-in (own_caption_number=None keeps the strict legacy behaviour for the auto-detect path). A position-only draft was written and REJECTED in cross-model review (codex, 2026-08-04); all three of its holes reproduced locally — a NEIGHBOUR's caption in a leading row blessed as own (publishing another table's data), (r,c) sort order picking the leftmost caption on side-by-side pages, and a whole-ROW exemption letting a second Table/Figure caption ride along. Guard-diff over the APA corpus: 13 tables recover (ip_feldman T1, jdm_.2023.15 T2/T3, korbmacher T7/9/10/12/14, maier T3/8/9/10/11 — 812 cells), 0 regressed, 0 foreign-caption acceptances. chan_feldman is NOT fixed here: its regions genuinely absorb 2-column body prose and fail the prose/clean-data guards on their own merits (the separate region prose-trim cycle); its xfail(strict) stays armed with the corrected diagnosis. # v2.4.8 (RC-T caption-tail walk, 2026-08-04 — the gated RC-T cycle, user-approved): _extract_table_body_text's body_start walk stepped break-to-break (preferring ) and inspected only a 40-char window, so a WRAPPED caption whose table body serializes column-by-column (no early blank line) overshot the caption's own terminator and SILENTLY DROPPED leading rows (chan_feldman T3 lost its first four rows: Sample size / Geographic origin / Gender / Ethnic group; chan T1 lost hypothesis row 1). Replaced by _caption_tail_body_start: a per-LINE walk with three structural rules — (1) WHOLE-line terminator test measured from the true line start, so a self-terminated caption ("Table 6. Study 2 descriptive statistics.") breaks immediately (the xiao_2021 T6 truncation the run-3 prototype regressed on); (2) a blank line ends an unterminated caption; (3) a real caption wraps at most _CAPTION_TAIL_MAX_LINES physical lines — beyond that the "tail" is table CONTENT, so body_start returns to just after the caption line (the amc_1 T3 bibliography-table truncation). Plus _skip_leading_nontable_junk (drops a leading figure caption or wrapped body-prose paragraph from a recovered head; bounded + terminated-only so a genuine table's first rows are never eaten) and _raw_text_is_page_furniture_only (suppresses a fallback that is ONLY a next-page running header + page marker — jama_open_1 T2 rendered nothing but a journal banner, article title, date and "8/13"). _line_is_body_prose gains a bibliography-row exemption (author-initials opener + year) so a collection table's reference rows are not read as prose. 101-PDF guard-diff: 333 captions recover leading rows, 0 truncations (the run-3 prototype had 2). # v2.4.7 (concurrent-session reconciliation, 2026-07-02 — AI-gold-verified): landed six in-flight table fixes onto the v2.4.6 greedy+rescue base (the global-assignment pairing refactor was REJECTED — it regressed chan_feldman T6 + reshuffled ~24 papers, the same net-harmful class as prior global attempts). (1) chandrashekar side-by-side de-interleave: a page with ≥2 captions straddling a whitespace gutter drives each caption's region to its OWN column (_detect_column_gutters/_assign_caption_columns/_label_x_midpoint/_column_table_bottom + isolated Camelot calls), rebuilding caption+body from that column — Table 4 17×2-merge → clean 9×2, both captions gold-exact. (2) efendic T1 categorical + T2 detect: unified detect.py aligned-row-run (contiguous column-aligned run, prose-robust) + widen-aware geometry (_detect_geometry_widen_aware picks the more-columnar of narrow/widened band) + contiguous-footnote-gap + whitespace _is_categorical_grid acceptance — T1 3×2→5×3, T2 0×0-stub→11×5. (3) efendic T3 running-header strip (_RUNNING_HEADER_PATTERNS gains 'Author et al. <page>') + T2-5 leading caption-tail-PROSE strip (context-guarded: only above a genuine multi-cell header) — grids start at the real header. (4) collabra_77859 T2↔T3: bare integers excluded from the caption-overlap tokenizer (_CAPTION_TOKEN_RE → [a-z]{3,}|\d+\.\d+) so a stray 'Table 2' digit stops manufacturing false overlap; region-driven capture then pins pairing deterministically (a reading-order tie-break was tried + REJECTED — it perturbed greedy visit order and regressed chan_feldman T6). (5) cog_emo T8 caption-marker hint: an absorbed 'Table N.' first row (_leading_table_caption_number) authoritatively pins a grid to caption N, beating degenerate token-overlap ties — T8 recovers its 17×6 intercorrelation matrix, T9 its 12×8. Full 101-PDF structured diff vs v2.4.6 (Camelot verified DETERMINISTIC on this host: two identical-code runs byte-identical), AI-gold-verified on the changed papers. # v2.4.6 (duplicate-starvation rescue, 2026-07-01 — AI-gold-verified, PAIRING change): _rescue_duplicate_starved_captions repairs the greedy mis-pairing where, on a page with ≥2 captions, Camelot emits a near-identical DUPLICATE fragment of one table and the greedy first-come loop hands that duplicate to a SECOND caption — starving (dropping) that caption's own real table. When ≥2 captions were assigned identical-raw_text tables, the best-overlap caption keeps it and each other caption is reassigned to the best UNASSIGNED same-page table that fits it at least as well as the duplicate. Fires ONLY on that signature — a whole-corpus dup_rescue-firing scan confirms it activates on bmc_med_3 alone; every other page keeps its greedy assignment byte-identical (so the corpus-wide token-overlap fixes verified in prior cycles are untouched). bmc_med_3 Table 3 recovers its real 11×6 "Comparisons of SCE" grid (AI-gold-verified vs the source page; was a second copy of Table 2's 29×5). A full order-independent GLOBAL matching also fixed it but reshuffled ~24 papers + regressed chan_feldman T6 (prose fragment promoted to a caption) — rejected; see LEARNINGS / memory project_docpluck_region_driven_camelot. Camelot run-to-run non-determinism (feedback_camelot_flake_cumulative_load) defeats naive before/after fingerprint diffing, so surgicality is proven at the CODE-PATH level (no dup_rescue → identical HEAD path), not by comparing flaky shapes. # v2.4.5 (region-driven capture, 2026-06-29 — AI-gold-verified, CAPTURE-PATH change): each table caption now drives Camelot stream with its OWN caption-anchored region as table_areas (extract_tables_camelot_by_region + _region_driven_capture), so a caption gets exactly its table by construction — recovers stacked / side-by-side multi-table-per-page cases blind pages="all" + token-overlap pairing could not separate (efendic Table 4+5 split, 12 papers' 0×0 stubs → real). Region tables are CANDIDATES: _pick_better_table keeps the structurally-richer of {region, auto-detect} per caption (region too-narrow bbox can't collapse a wide table; jama_open_1 stays 43×7). Content-plausibility guards on the region path (_cell_is_prose dominance + _CAPTION_LABEL_RE absorption) reject prose-as-grid / caption-absorbed fragments → honest 0×0 stubs (cog_emo Table 3/9). Caption page-fix (char_start past leading \n\n/\f) is the foundation. Full 101-PDF structured diff (27 changed/0 err) + 6-paper AI-gold canary (all FIX/PASS/NET-BETTER, no new regressions). Known documented hard cases (not regressions vs prior): cog_emo T8 Camelot under-segmentation, chandrashekar 2-col caption interleave, efendic T2 Camelot-invisible, bmc_med_3 duplicate-fragment pairing (FIXED in v2.4.6 by _rescue_duplicate_starved_captions; the dedupe + bbox-proximity + global-matching approaches were net-harmful and rejected — see LEARNINGS). # v2.4.4 (ESCIcheck consumer request 2026-06-25 — flatten-only, AI-gold-verified): (DP-3) flatten._infer_anova_eta2_hint types a font-dropped η²p effect column by STRUCTURE — an unlabeled estimate column in an F-test/ANOVA results table (F + BF01/CI, no competing d/r/OR) is keyed `eta2`, range-guarded to [0,1]; the η²p glyph itself is unrecoverable (NotoSerif uni:no, OCR-tier). (DP-5b) flatten._inline_stat_field types a self-labeled cell (`r = .67`, `d = 0.32`) by its token even under a generic "Effect size" header. (DP-5a) cell_cleaning._is_fragment_cell recognizes a bracketed-CI close tail (`0.73]`) so a CI split across rows rejoins (`[0.59, 0.73]`) and the junk fragment row is dropped (cog_emo T8 14→10 rows). These three are flatten/cell-cleaning ONLY — no capture-path change, so caption→table pairing is byte-identical to v2.4.3. (DP-1/DP-2 capture recovery — the caption page-attribution fix — was prototyped but REVERTED: AI-gold canary verify showed it mis-pairs same-page-caption tables (efendic T4/T5, cog_emo T8/T9) and only half-fixes plos_med; it is queued as its own gated cycle with same-page disambiguation + region-quality gating. See an internal triage doc (2026-06-25).) # v2.4.3 (RC-T foundation): tables.whitespace gains a CHAR-LEVEL column-detection fallback (char_whitespace_cells) — when pdfplumber's word grouper glues a tight-kerned numeric row into one token so the word-gap detector finds < 2 columns, recover the grid from char x-gaps, voting on column-START edges (right-aligned data columns are left-edge-stable even when the label column is variable-width) and reinserting intra-cell word spacing from geometry. Fires ONLY as a fallback when the word path returns < 2 columns, so currently-correct tables are byte-unchanged (word path restored verbatim). Recovers ip_feldman Table 10's 7 regression rows in isolation. NOT yet wired to replace a degenerate MATCHED Camelot table (that extract_structured change + region prose-trim is the next gated cycle — see LEARNINGS 2026-06-25). # v2.4.2 (RC-T Layer-2): _extract_table_body_text now (a) Note-anchor — a table's "Note:" footnote is its last element, so trim body prose bled past it (chan_feldman T1/T3, efendic_2022 T5); and (b) degenerate-prose guard — suppress a raw_text fallback that STARTS mid-sentence with a lowercase multi-letter word AND is majority sentence-shaped prose, so render emits a clean caption-only table instead of an unstructured-table dump duplicating Results/Discussion prose (chan_feldman T9 was a verbatim ## Discussion duplicate). FP-safe (real cells start with header/label/number/single-letter marker, never a wrapped continuation); full-corpus 101-PDF guard-diff only trims+suppresses (grew=0 changed=0). # v2.4.1 (DP-2/DP-5): (DP-2) blank-header role recovery now types the unlabeled p-value (a bare `.XXX` after the test stat, no comparison op) and df (a bare integer/Welch-decimal between the stat and the d[CI] column) columns it previously skipped — collabra.77859 T3 fields gain p+df (tables.flatten._recover_blank_roles Pass 4.5). (DP-5) parallel-arm tables with a TWO-ROW header no longer drop their first data row, and a CENTERED super-header is aligned to its arm block instead of its visual-center column: (a) cell_cleaning._is_header_like_row counts APA value shapes (leading-dot decimal, bracketed CI, operator-prefixed p, N/A) as data via _DATA_VALUE_CELL_RE so a real first data row isn't read as a 3rd header row (collabra.90203 T10 recovered the Identifiable/Explicit-learning correlation); (b) tables.flatten._detect_column_groups re-derives arm boundaries from equal-width blocks of the data region (each must hold one super-label) so a centered super-label folded mid-span no longer swaps arm values (xiao_2021 T4 Original/Replication F) or pushes a stat column into the label region; (c) tables.flatten._classify_column reads a folded super-header cell's role from its sub-part (collabra.90203 T10 CI). Full-corpus cached-table flatten diff: no clean-table regression. # v2.4.0 (REQUEST_11): flatten now populates fields for NON-clinical result tables — (a) blank-header column-role recovery (tables.flatten._recover_blank_roles): assign a stat role to a header-stripped column from its data-token SHAPE (CI brackets, df1/df2 pair, estimate-adjacent-CI, p-with-operator) AND caption/footnote/all-header-rows vocabulary, never bare position; recovers collabra.77859 T5 (t/df/d/CI) + collabra.90203 T8/T9 (F/df/p/BF01/eta²p-as-est/CI). (b) packed parallel-arm split (tables.flatten._detect_packed_arms/_flatten_packed_arms): tables packing k≥2 arms into single cells ("Separate Joint" + space-joined values) emit one typed record per arm (group=arm) — collabra.77859 T3 Separate/Joint, xiao_2021 T7 Regret/Justifiability. (c) new BF01 role; validity guards drop r∉[-1,1] / non-monotone CI / non-int n / p∉[0,1]. (d) GENERAL L-004 fixes: _parse_number + _parse_ci_cell fold U+2212 MINUS (negative t/d/CI bounds in Camelot cells were dropped/sign-lost); _VALUE_GROUP_RE handles bracket-led CI groups. Default render + PROSECCO output byte-identical. # v2.3.0 (Tier-2, REQUEST_10): cross-flavor lattice-augmentation — recover data rows a lattice extraction vertically TRUNCATED by appending the rows a same-page, same-column-count stream table captured below the lattice bbox (camelot_extract._augment_lattice_with_stream_rows), gated on equal-col-count + bbox overlap + extends-below; PLUS numeric/parenthetical continuation merge (cell_cleaning._merge_continuation_rows) rejoining stream's stacked value/parenthetical cells. Fixes PROSECCO Table 2 R2-R6. v2.2.0: EC-T1 docpluck.tables.flatten — per-row FlattenedRow records (sentence + structured fields) for downstream stat-verification consumers (effectcheck/escimate/scimeto) + opt-in inline "rendered as text" block below each <table> via render_pdf_to_markdown(flatten_tables_inline=True). v2.1.5: cell-cleaning recovers CMEX10 extensible-bracket PUA glyphs (U+F8EE-F8FB). v2.1.4: cell-cleaning recovers Adobe-Symbol-font PUA glyphs (beta/chi/bullet as U+F0xx). v2.1.3: cell-cleaning recovers '<'-as-backslash glyph corruption. v2.1.2: cell-cleaning recovers descending-CI '2'-for-minus corruption. v2.1.1: cell-cleaning recovers (cid:0) corrupted minus signs + strips math-alphanumeric styling. v2.1.0: cell-cleaning pipeline ported from splice spike (multi-row header detection, continuation merging, leader-dot strip, mash-split, group separators, sig-marker attach)

TableTextMode = Literal["raw", "placeholder"]

# Documents longer than this get Camelot's LATTICE pass on their table-caption
# pages only; everything at or below it is scanned exactly as before. A bound on
# the INPUT, never on the clock: the same PDF always gets the same cut, on any
# machine under any load, and the cut is announced in `method` and `fallbacks`.
# Why lattice: it rasterises every page at 300 dpi and was ~83% of Camelot's
# time on the 72-page 10.1098/rsos.250979, whose /analyze ran past the 200 s
# upstream abort (see `_lattice_scope`).
LATTICE_FULL_SCAN_MAX_PAGES = 40


class StructuredResult(TypedDict):
    text: str
    method: str
    page_count: int
    tables: list[Table]
    figures: list[Figure]
    table_extraction_version: str
    # Fallback paths that fired for THIS document — `{}` when nothing unusual
    # happened. Added v2.4.133 because the library had 31 `record_fallback`
    # sites and no production reader: it recorded every silent substitution,
    # dropped table and refused repair, and told nobody. Keys are stable event
    # names (e.g. "camelot_table_below_accuracy_threshold",
    # "w0h_ambiguous_pairing_refused"); values are counts.
    #
    # `{}` means "every detector ran and found nothing", NEVER "we did not
    # look" — the detectors that cannot always run announce themselves with an
    # explicit `*_not_run` event (see `symbol_font_scan_not_run`). This project
    # has been burned three times by reading an instrument's silence as a clean
    # result, so the two states are kept distinguishable in the artifact itself.
    fallbacks: dict[str, int]
    # The same events, with the SPECIFIC instance that fired them:
    # `{"symbol_font_greek_corruption_detected": {"AdvPS7DA6": 13}}`. Kept as a
    # separate field so `fallbacks` stays a flat `dict[str, int]` a consumer can
    # threshold on. Before v2.4.133 `detail` was accepted by `record_fallback`
    # and then dropped, so a consumer could not tell WHICH font a corruption
    # report named — and an R8 false positive was indistinguishable from a real
    # corruption.
    fallback_details: dict[str, dict[str, int]]
    # Whether the table / figure channels RAN, beside the unchanged lists
    # (owner decision 2026-11-13): `tables == []` alone could not
    # tell "the paper prints no table" from "the table pass crashed". Values:
    # "ok" | "partial:<events>" | "failed:<events>" | "not_run:<reason>"; see
    # `resources.component_status`.
    tables_status: str
    figures_status: str
    # Fonts whose glyph NAMES the repair table does not cover, so their
    # characters reach the text as the extractor emits them (a
    # consumer request 2026-10-05): ``[{"font", "glyph_names", "char_count"}]``,
    # ``[]`` when there are none. Was only a `fallbacks` event before.
    unmapped_glyph_fonts: list[dict]


def extract_pdf_structured(
    pdf_bytes: bytes,
    *,
    thorough: bool = False,
    table_text_mode: TableTextMode = "raw",
    max_input_bytes: int | None = None,
    extract_timeout_seconds: int = 120,
    include_uncaptioned: bool = True,
    _layout_doc=None,
    _raw_text: tuple[str, str] | None = None,
    _page_count: int | None = None,
) -> StructuredResult:
    """Extract text + structured tables + figures from a PDF.

    ``include_uncaptioned`` (default ``True``, the output every release since
    2.4.97 has shipped): ``False`` withholds every table whose
    ``caption_status == "uncaptioned_candidate"`` -- a grid no caption claims.
    Added 2026-11-13 (owner decision): Scimeto counts those rows as a
    "seen but not checked" outcome and asked for them to stay in the default
    output; ScienceArena scores every emitted table and is better served
    without them. Withheld candidates are COUNTED, never silent:
    ``fallbacks["uncaptioned_candidates_withheld"]``.

    Thin wrapper over :func:`_extract_pdf_structured` whose only job is to hold
    the telemetry scope open across the whole extraction, including its early
    returns. Doing it here rather than inside means no future `return` can be
    added that forgets to attach `fallbacks` — the shape of the defect this
    field was introduced to fix.

    See :func:`_extract_pdf_structured` for the arguments and the result shape.
    """
    with fallback_scope() as fb:
        result = _extract_pdf_structured(
            pdf_bytes,
            thorough=thorough,
            table_text_mode=table_text_mode,
            max_input_bytes=max_input_bytes,
            extract_timeout_seconds=extract_timeout_seconds,
            _layout_doc=_layout_doc,
            _raw_text=_raw_text,
            _page_count=_page_count,
        )
        # A grid that opens with its own label / caption lines hands them back
        # to the caption before any channel reads the header.
        move_caption_rows_out_of_grid(result.get("tables"))
    # `header_rows` says what the html's <thead> did, on every path.
    sync_header_rows(result.get("tables"))
    if not include_uncaptioned and result.get("tables"):
        kept = [t for t in result["tables"]
                if t.get("caption_status") != "uncaptioned_candidate"]
        withheld = len(result["tables"]) - len(kept)
        if withheld:
            fb.counters["uncaptioned_candidates_withheld"] = (
                fb.counters.get("uncaptioned_candidates_withheld", 0) + withheld)
        result["tables"] = kept
    # The same report `extract_pdf` read: asked for only when that run said
    # there are unmapped fonts, so the repair succeeded and is memoised (a
    # repair that RAISED is re-run and re-recorded on every call).
    result["unmapped_glyph_fonts"] = (
        [dict(u) for u in repair_glyph_names(pdf_bytes)[1].unmapped]
        if fb.counters.get("unmapped_glyph_font") else []
    )
    result["fallbacks"] = dict(fb.counters)
    result["fallback_details"] = fb.details
    text_error = str(result.get("text", "")).startswith("ERROR:")
    no_text = not text_error and bool(fb.counters.get("no_text_layer"))
    camelot_off = os.environ.get("DOCPLUCK_DISABLE_CAMELOT", "0") == "1"
    result["tables_status"] = component_status(
        fb.counters,
        not_run_reason=("text_extraction_error" if text_error
                        else "no_text_layer" if no_text
                        else "camelot_disabled" if camelot_off else None),
        grids_shipped=sum(1 for t in result.get("tables") or [] if t.get("cells")),
    )
    # Figures are caption-driven from the text channel: they exist whenever
    # the text does. No pass of their own can fail.
    result["figures_status"] = (
        "not_run:text_extraction_error" if text_error
        else "not_run:no_text_layer" if no_text else "ok"
    )
    # THE MACHINE RAN OUT, AND IT SHOWS IN `method`. `fallbacks` alone was not
    # enough: the service drops it from its tables payload, and a consumer that
    # reads only `method` was handed a smaller table set under a method string
    # byte-identical to a healthy run's (measured, `docpluck/resources.py`).
    # Resource retries that SUCCEEDED do not reach here -- their output is the
    # quiet-machine output -- so this marks exactly the results that differ.
    # AND ANY OTHER CAUGHT FAILURE TOO (2026-10-01), as `<stage>_failed`: a
    # lattice pass lost to a pdfium render error was not resource-classified and
    # changed 6 of ESCImate's 27 papers silently. See `incomplete_method_pieces`.
    for piece in incomplete_method_pieces(fb.counters):
        result["method"] = f"{result['method']}+{piece}"
    return result


def _extract_pdf_structured(
    pdf_bytes: bytes,
    *,
    thorough: bool = False,
    table_text_mode: TableTextMode = "raw",
    max_input_bytes: int | None = None,
    extract_timeout_seconds: int = 120,
    _layout_doc=None,
    _raw_text: tuple[str, str] | None = None,
    _page_count: int | None = None,
) -> StructuredResult:
    """Extract text + structured tables + figures from a PDF.

    Args:
        pdf_bytes: Raw PDF bytes.
        thorough: Currently unused — Camelot scans every page by default.
            Retained for backwards-compatible call signature.
        table_text_mode: ``"raw"`` (default; text identical to ``extract_pdf``)
            or ``"placeholder"`` (caption lines for tables/figures are replaced
            with ``[Label: caption]`` markers).
        max_input_bytes: Optional hard cap for input size. When set and
            ``len(pdf_bytes)`` exceeds it, a ValueError is raised.
        extract_timeout_seconds: Timeout passed to ``extract_pdf`` for the
            pdftotext subprocess. Default 120 seconds preserves prior behavior.
        _raw_text: Optional pre-computed ``extract_pdf(pdf_bytes)`` result, as
            the ``(text, method)`` pair that call returns. When provided, the
            internal ``extract_pdf`` call is skipped — one pdftotext subprocess
            and, on any document whose column detectors flag a page, one
            pdfplumber parse.

            **The caller's contract, and it is the whole risk of this
            parameter.** The pair MUST be ``extract_pdf`` over the SAME
            ``pdf_bytes`` with the SAME ``max_input_bytes`` and
            ``extract_timeout_seconds``. Nothing here can check that without
            re-running the call this exists to avoid, so a caller that passes
            text from a *different* extraction gets structured output built
            over a string this function never saw — table captions located in
            one buffer and sliced out of another. That is the silently-wrong
            cell this project exists to prevent, so the parameter is
            underscored, and callers that cannot guarantee the identity should
            simply not pass it.

            Introduced 2026-09-17: ``/api/analyze`` ran ``extract_pdf`` for its
            raw-text stage and then this function re-ran it, byte for byte, on
            the same upload.
        _page_count: Optional pre-computed ``count_pages(pdf_bytes)``. Same
            contract, same bytes. On a compressed-stream PDF ``count_pages``
            falls back to opening the document with pdfplumber, so the
            duplicate is not free.
        _layout_doc: Optional pre-computed ``extract_pdf_layout(pdf_bytes)``
            result. When provided, the §A R1 whitespace_cells fallback path
            reuses it instead of re-extracting (saves one pdfplumber pass
            per render — typically 1-3s on real papers). Underscored to
            discourage casual library users from depending on the shape.
            Introduced 2026-05-25 (v2.4.73 R1-perf follow-up) after the
            R1 AI-gold sweep flagged the 2x layout extraction cost.

    Returns:
        StructuredResult dict.
    """
    if max_input_bytes is not None and len(pdf_bytes) > max_input_bytes:
        # RAISED HERE, NOT ONLY INSIDE `extract_pdf`. When `_raw_text` is
        # supplied the `extract_pdf` call below does not happen, and with it
        # went the only enforcement of this cap — so a caller passing
        # precomputed text would have silently bypassed its own size limit.
        # An accept-precomputed parameter must not quietly disable a guard the
        # skipped callee was holding.
        raise ValueError(
            f"PDF input exceeds max_input_bytes: {len(pdf_bytes)} > {max_input_bytes}"
        )
    if _raw_text is not None:
        raw_text, base_method = _raw_text
    else:
        raw_text, base_method = extract_pdf(
            pdf_bytes,
            max_input_bytes=max_input_bytes,
            pdftotext_timeout_seconds=extract_timeout_seconds,
        )
    page_count = count_pages(pdf_bytes) if _page_count is None else _page_count

    if raw_text.startswith("ERROR:"):
        return {
            "text": raw_text,
            "method": base_method,
            "page_count": page_count,
            "tables": [],
            "figures": [],
            "table_extraction_version": TABLE_EXTRACTION_VERSION,
            # Filled in by the `extract_pdf_structured` wrapper, which holds the
            # telemetry scope open across this early return too.
            "fallbacks": {},
            "fallback_details": {},
        }

    method_pieces = [base_method]
    if thorough:
        method_pieces.append("thorough")

    # §A R4 / B6 column-aware re-extraction now lives in extract.py
    # (v2.4.76, 2026-05-25) so sections / normalize / render all see the
    # corrected text via the single extract_pdf call. The base_method
    # returned by extract_pdf already includes `+column_corrected:N,M,...`
    # when R4 fires; surfaced via method_pieces[0].

    # Preprocess: pdftotext sometimes splits captions like "Table 1: X" into
    # "T\n\n1: X". Join these so the caption regex matches consistently.
    # We work on a SHADOW string for caption detection only — raw_text returned
    # to callers is unmodified.
    rejoined = _join_split_captions(raw_text)
    page_offsets = _page_offsets(rejoined)
    captions_all = find_caption_matches(rejoined, page_offsets)
    # Dedupe by (kind, number). A body-text reference like
    # "… we summarised the effects in Figure 10." can line-wrap so the
    # "Figure 10." token lands at a line start and false-matches the
    # caption regex — and it often sits EARLIER in the document than the
    # real caption. Keeping the first occurrence then renders body prose
    # as the caption (FIG-3b: chan_feldman Figure 10). So when a
    # (kind, number) has multiple anchors, prefer one that is NOT an
    # in-text reference. Falls back to first-in-document-order when every
    # anchor looks like a reference (no real caption captured) — i.e. no
    # regression vs. the old "keep first" behavior in that case.
    by_key: dict[tuple[str, int], list[CaptionMatch]] = {}
    for c in captions_all:
        by_key.setdefault((c.kind, c.number), []).append(c)
    captions: list[CaptionMatch] = []
    for group in by_key.values():
        if len(group) == 1:
            captions.append(group[0])
            continue
        real = [
            c for c in group
            if not caption_anchor_is_in_text_reference(rejoined, c)
        ]
        captions.append(real[0] if real else group[0])
    captions.sort(key=lambda c: c.char_start)
    # The captions' char_start/char_end refer to `rejoined`, not raw_text.
    # Placeholder mode splices into raw_text, so it translates them through the
    # offset map `_join_split_captions_mapped` builds (see `_apply_placeholder`).

    tables: list[Table] = []
    figures: list[Figure] = []

    # v2.3.0 Bug 4 fix: build a fast lookup from caption to the char_start
    # of the next caption (any kind) so _extract_caption_text can bound
    # the caption snippet at the next-caption boundary. Prevents the
    # gratitude-paper Figure 1 caption from concatenating Figure 2's
    # caption and the results-section F-stat prose.
    sorted_caps = sorted(captions, key=lambda c: c.char_start)
    next_boundary_by_id: dict[int, Optional[int]] = {}
    for i, c in enumerate(sorted_caps):
        nb = sorted_caps[i + 1].char_start if i + 1 < len(sorted_caps) else None
        next_boundary_by_id[id(c)] = nb

    # ---- Tables (Camelot) ----
    camelot_disabled = os.environ.get("DOCPLUCK_DISABLE_CAMELOT", "0") == "1"
    camelot_tables: list[Table] = []
    # LAYOUT IS RESOLVED BEFORE THE FIRST CAMELOT CALL, NOT AFTER IT.
    #
    # Per-cell geometry needs pdfplumber's char layer to verify against, and it
    # must need it the SAME WAY on every path: if the auto-detect path got
    # geometry only when a caller happened to pass `_layout_doc`, one PDF would
    # produce two different answers depending on who asked — the defect
    # `incomplete provenance is worse than none` names. So it is resolved here,
    # unconditionally, for every Camelot-enabled document.
    #
    # This costs nothing. `_region_driven_capture` already materialised layout a
    # few lines below for any document with table captions, and the symbol-font
    # scan at the end of this function materialises it for every document that
    # still lacks one. This moves that single pass EARLIER; it does not add one.
    # A page-SUBSET LayoutDoc (`extract_pdf_layout(pages=...)`) is
    # refused here rather than used: every consumer below sweeps all pages, so a
    # subset would report "no table on page 40" when page 40 was never read.
    from .extract_layout import require_full_layout
    layout_doc = require_full_layout(_layout_doc, who="extract_pdf_structured")
    if not camelot_disabled:
        if layout_doc is None:
            try:
                from .extract_layout import extract_pdf_layout as _extract_layout_for_geometry
                layout_doc = _extract_layout_for_geometry(pdf_bytes)
            except Exception as exc:
                # Say that we could not look, rather than reporting every table
                # as geometry-less for an unstated reason.
                record_fallback("cell_geometry_layout_unavailable",
                                detail=type(exc).__name__)
                layout_doc = None
        try:
            # The nested scope exists to tell "Camelot ran and found nothing"
            # apart from "Camelot could not run". `extract_tables_camelot`
            # returns [] for BOTH -- it catches its own ImportError and both
            # per-flavor exceptions -- so the `except` below never fires for the
            # second case and the method string said nothing at all. Nested
            # scopes also propagate to the enclosing one, so `fallbacks` still
            # carries these events to the consumer.
            lattice_pages = _lattice_scope(page_count, captions, method_pieces)
            with fallback_scope() as _camelot_fb:
                camelot_tables = extract_tables_camelot(
                    pdf_bytes, layout=layout_doc, lattice_pages=lattice_pages,
                )
            if camelot_tables:
                method_pieces.append("camelot_stream")
            else:
                unavailable = sorted(
                    CAMELOT_UNAVAILABLE_EVENTS & _camelot_fb.counters.keys()
                )
                if unavailable:
                    method_pieces.append("camelot_failed:" + ",".join(unavailable))
        except Exception as exc:
            exc_name = type(exc).__name__
            method_pieces.append(f"camelot_failed:{exc_name}")
            record_fallback("camelot_extract_exception", detail=exc_name)
            camelot_tables = []

    # Match Camelot tables to "Table N" caption lines on the same page.
    used_caption_ids: set[int] = set()
    table_captions = [c for c in captions if c.kind == "table"]

    # ---- Region-driven capture (candidate generator) ----
    # For each caption, hand Camelot the caption-anchored region as table_areas so
    # it extracts exactly that caption's table — sidestepping the header-absorption,
    # two-tables-merged-into-one, and caption-pairing failures of blind
    # auto-detection. CRUCIAL: region-driven tables are CANDIDATES, not winners.
    # ``_region_for_caption``'s bbox is reliable for VERTICAL anchoring but often
    # too NARROW horizontally for a wide table (its width tracks the caption /
    # partial content, not the full grid), so a naive "region wins" would collapse
    # a 7-column demographics table to 2 columns. We therefore pick, per caption,
    # the BETTER of the region-driven candidate and the auto-detected candidate
    # (``_pick_better_table``: more columns wins; tie-break on cell count) — so
    # region-driving can only ADD coverage (0×0 stub → real table) or replace an
    # auto-detect table it strictly beats, never degrade one.
    region_tables: dict[int, Table] = {}
    # ``sbs_column_by_id`` maps a side-by-side caption to its own column
    # ``(page, col_x0, col_x1)`` so the whitespace / isolated fallback can rebuild
    # that caption's text + body from its column (chandrashekar Table 3, whose
    # left-column stimulus list falls to the isolated path). Empty off a
    # side-by-side page.
    sbs_column_by_id: dict[int, tuple[int, float, float]] = {}
    if not camelot_disabled and table_captions:
        region_tables, sbs_column_by_id, layout_doc = _region_driven_capture(
            pdf_bytes, rejoined, table_captions, layout_doc,
            next_boundary_by_id, method_pieces,
        )

    # Auto-detect candidate per caption (legacy pairing): a Camelot grid is paired
    # with a same-page "Table N" caption.
    #
    # A grid NO caption claims used to be discarded here with a bare `continue`,
    # justified by "rare in the APA corpus" -- never measured, and recorded
    # nowhere. On Nature-family papers it was not rare at all: their `Table 1 |`
    # captions were invisible to the caption pattern, so every real table on
    # those pages went, silently. Owner directive 2026-09-24: retain and label,
    # never drop uncertain content. Such grids are now COLLECTED here and kept
    # below as `caption_status="uncaptioned_candidate"`, unless a captioned table
    # already covers the same region (a surviving copy, so nothing is lost).
    pages_with_table_caption = {c.page for c in table_captions}
    auto_by_cap: dict[int, Table] = {}
    uncaptioned_candidates: list[Table] = []
    for ct in camelot_tables:
        if (ct.get("page") or 0) not in pages_with_table_caption:
            uncaptioned_candidates.append(ct)
            continue
        match = _find_caption_for_table(
            ct, table_captions, used_caption_ids, layout_doc=layout_doc
        )
        if match is None:
            uncaptioned_candidates.append(ct)
        else:
            used_caption_ids.add(id(match))
            ct["label"] = match.label
            ct["caption"] = _extract_caption_text(
                rejoined, match, next_boundary_by_id.get(id(match))
            )
            auto_by_cap[id(match)] = ct

    # Duplicate-starvation rescue (bmc_med_3 p8): when the greedy loop above handed
    # a caption a near-identical DUPLICATE of another caption's table and that
    # caption's own real table went unassigned, reassign the real table. Narrow by
    # construction — only fires on the duplicate signature, so every other page's
    # greedy assignment is unchanged. Re-attach the moved table's caption text.
    n_rescued = _rescue_duplicate_starved_captions(
        auto_by_cap, camelot_tables, table_captions
    )
    if n_rescued:
        for cap in table_captions:
            td = auto_by_cap.get(id(cap))
            if td is not None and td.get("label") == cap.label:
                td["caption"] = _extract_caption_text(
                    rejoined, cap, next_boundary_by_id.get(id(cap))
                )
        method_pieces.append(f"dup_rescue:{n_rescued}")

    # Pick the candidate per caption. ``used_caption_ids`` already holds the
    # auto-detect-matched caps; add any caption the region pass alone satisfied.
    #
    # ``_pick_better_table`` is the single arbiter: region-driving's value is that
    # it gives a STARVED caption its own table — and a starved caption has NO
    # auto-detect candidate (auto-detect captured the page as one table and
    # token-paired it to the OTHER caption), so ``auto_td is None`` and region
    # wins automatically. Where auto-detect DID give this caption a real grid, the
    # column-collapse guard keeps the richer one. This handles both stacked-table
    # separation (cog_emo Table 9: auto=None → region 5×3 vs baseline 0×0) and
    # wide single tables (jama_open_1 Table 1: region too narrow → keep auto 43×7)
    # without a page-multiplicity special case (which over-forced region on
    # multi-caption pages whose tables auto-detect already separated cleanly —
    # bmc_med_3, ieee_access_8 — collapsing their columns).
    #
    # CONTENT PLAUSIBILITY, added v2.4.134. ``_pick_better_table`` arbitrates on
    # SHAPE alone — column count, then populated-cell count — and never asks
    # whether the winning grid is plausibly this caption's table at all. So a
    # paragraph of Discussion prose that Camelot's auto-detect happened to
    # structure as a 4x2 grid OUTRANKED, and replaced, the raw_text channel's
    # gold-exact 3x5 descriptives for maier Table 7. Each candidate is now tested
    # for prose dominance BEFORE arbitration, and a caption left with no plausible
    # candidate is returned to the unmatched pool so the whitespace / raw_text
    # fallback below can supply its real data. Rejections are RECORDED, because a
    # candidate dropped silently is indistinguishable from one never captured.
    #
    # THE REJECTION IS PROVISIONAL. The candidate is STASHED, not discarded, and the
    # fallback loop below restores it if the fallback turns out to produce nothing.
    # A guard that substitutes nothing is not a guard, it is a deletion — measured on
    # 10.5465/amc.2022.0006, whose Tables 1 and 4 were dropped to 0 cells AND 0
    # raw_text by an unconditional rejection. Never trade content for emptiness.
    region_win = region_only = 0
    # {id(table): caption} for every table paired with a caption, whichever path
    # produced it -- the anchor `_attach_table_notes` reads each note from.
    cap_of_table: dict[int, CaptionMatch] = {}
    # The side-by-side / rotated reading each caption was given, so a later
    # rebuild of its own text reads the same column, never the gutter-crossing text.
    own_read_kwargs: dict[int, dict] = {}
    # {id(cap): Table} — candidates rejected as body prose, kept so the fallback loop
    # can put one back rather than emit an empty table.
    prose_rejected: dict[int, Table] = {}
    # Captions whose grid was set aside as partial, and the text tables that
    # replaced them (read by the candidate step below).
    partial_caps: set[int] = set()
    partial_replacements: list[Table] = []
    for cap in table_captions:
        auto_td = auto_by_cap.get(id(cap))
        region_td = region_tables.get(id(cap))
        for which, td in (("region", region_td), ("auto", auto_td)):
            if td is None:
                continue
            if grid_is_body_prose(td.get("cells") or []):
                # A region between the table's own top and closing rules holds no
                # body text: a design or measures table of sentence-like cells
                # (10.1177/01461672251327169 Table 4, p7) is its content.
                if which == "region" and td.get("_rule_bounded"):
                    continue
                reason = "table_candidate_rejected_as_body_prose"
            elif (place := _grid_sits_under_caption(layout_doc, td, cap, table_captions)) and                     _grid_covers_little_of_printed_table(
                        td, _extract_table_body_text(rejoined, cap, next_boundary_by_id.get(id(cap))),
                        own_grid=place == "under"):
                reason = "table_candidate_rejected_as_partial_grid"
                partial_caps.add(id(cap))
            else:
                continue
            record_fallback(reason, detail=f"{cap.label or '?'}:{which}")
            stashed = prose_rejected.get(id(cap))
            if stashed is None or _table_cell_count(td) > _table_cell_count(stashed):
                prose_rejected[id(cap)] = td
            if which == "region":
                region_td = None
            else:
                auto_by_cap.pop(id(cap), None)
                # Re-open the caption: auto-detect pairing had marked it used.
                used_caption_ids.discard(id(cap))
                auto_td = None
        if auto_td is None and region_td is None:
            continue
        best = _pick_better_table(region_td, auto_td)
        if region_td is not None:
            region_td.pop("_appended_cells", None)
        if best is region_td and auto_td is not None:
            region_win += 1
        elif best is region_td:
            region_only += 1
        tables.append(best)
        cap_of_table[id(best)] = cap
        used_caption_ids.add(id(cap))
    if region_win or region_only:
        method_pieces.append(f"region_pick:{region_win}+{region_only}")

    # §A R1 / B1 (NORMALIZATION_VERSION 1.9.23, 2026-05-23): whitespace_cells
    # fallback for caption-detected tables that Camelot could not recover.
    # The library has a `docpluck.tables.whitespace.whitespace_cells` helper
    # (column-gap clustering using layout-channel words) that was built
    # months ago but never wired into the main pipeline. The B1 marker harvest
    # (tmp/b1-marker-harvest.txt) shows 15 isolated tables in the canary
    # set — try whitespace_cells on each before falling back to the cellless
    # isolated dict.
    #
    # Lazy-import the layout extraction + whitespace helper so the rest of
    # the pipeline works in environments without pdfplumber-layout deps; any
    # failure here falls back transparently to the isolated path. `layout_doc`
    # may already be materialized by the region-driven pass above; reuse it.
    _whitespace_cells = None
    _region_for_caption_fn = None
    unmatched_caps = [
        cap for cap in table_captions if id(cap) not in used_caption_ids
    ]
    if unmatched_caps:
        try:
            from .tables.detect import _region_for_caption as _rfc
            from .tables.whitespace import whitespace_cells as _wc
            if layout_doc is None:
                from .extract_layout import extract_pdf_layout
                layout_doc = extract_pdf_layout(pdf_bytes)
            _whitespace_cells = _wc
            _region_for_caption_fn = _rfc
            _mark_caption_position(layout_doc, table_captions, method_pieces)
        except Exception as exc:
            exc_name = type(exc).__name__
            record_fallback("whitespace_cells_setup_exception", detail=exc_name)
            method_pieces.append(f"whitespace_setup_failed:{exc_name}")
            layout_doc = None

    # Sideways margin banners / watermarks of this document, computed at most once
    # and only if a rotated caption actually asks (see `recurring_rotated_lines`).
    _banner_memo: list[frozenset[str]] = []

    def _rotated_furniture() -> frozenset[str]:
        if not _banner_memo:
            try:
                _banner_memo.append(recurring_rotated_lines(layout_doc))
            except Exception as exc:
                # Not fatal -- the banner test then cannot fire -- but not silent
                # either: an empty set reads exactly like "no banner here".
                record_fallback("recurring_rotated_lines_exception", detail=type(exc).__name__)
                _banner_memo.append(frozenset())
        return _banner_memo[0]

    for cap in unmatched_caps:
        cells: list[Cell] = []
        if layout_doc is not None and _whitespace_cells is not None and _region_for_caption_fn is not None:
            try:
                region = _region_for_caption_fn(layout_doc, cap)
                if region is not None:
                    cells = _whitespace_cells(layout_doc, region=region)
            except Exception as exc:
                exc_name = type(exc).__name__
                record_fallback("whitespace_cells_region_exception", detail=exc_name)
                method_pieces.append(f"whitespace_region_failed:{exc_name}")
                cells = []
        # A table PRINTED SIDEWAYS that no capture above gridded (owner decision
        # 2026-09-25, option B): read it in its own frame -- its glyphs turned
        # upright by their text matrix -- and grid it with the whitespace path's
        # clustering and gates. See `docpluck/tables/rotated.py`.
        layout_page = None
        if layout_doc is not None:
            pages = getattr(layout_doc, "pages", None) or ()
            if 1 <= cap.page <= len(pages):
                layout_page = pages[cap.page - 1]
        rotated_read = None
        if not cells and layout_page is not None:
            rotated_read = _read_rotated_table(layout_page, cap, _rotated_furniture, method_pieces)
            if rotated_read is not None:
                if rotated_read.cells:
                    cells = rotated_read.cells
                    method_pieces.append("rotated_whitespace_cells")
                record_fallback(
                    "rotated_table_read",
                    detail=(
                        f"{cap.label or '?'}:grid" if rotated_read.cells
                        else f"{cap.label or '?'}:raw_text:{rotated_read.grid_rejected}"
                    ),
                )
                if rotated_read.lines_before_caption or rotated_read.dotted_rules or rotated_read.banner_lines:
                    # Glyphs turned the caption's way that were NOT read as this
                    # table. Nothing is removed from the document; this says that
                    # the table record does not carry them (DELETE FURNITURE,
                    # NEVER DATA -- and count what you did not read).
                    record_fallback(
                        "rotated_table_lines_not_read",
                        detail=(
                            f"{cap.label or '?'}:before_caption={rotated_read.lines_before_caption}"
                            f",dotted_rules={rotated_read.dotted_rules}"
                            f",banner={rotated_read.banner_lines}"
                        ),
                    )
        # Side-by-side caption: rebuild from the caption's own column so it can't
        # absorb the sibling caption across the gutter (chandrashekar Table 3,
        # which falls to this fallback because its left column is a 1-column
        # stimulus list Camelot can't structure as a ≥2-col grid).
        sbs_col = sbs_column_by_id.get(id(cap))
        sbs_caption = None
        sbs_body = None
        if sbs_col is not None and layout_doc is not None:
            sbs_caption = _caption_text_from_column(
                layout_doc, cap, page=sbs_col[0],
                col_x0=sbs_col[1], col_x1=sbs_col[2],
            )
            sbs_body = _column_body_text(
                layout_doc, cap, page=sbs_col[0],
                col_x0=sbs_col[1], col_x1=sbs_col[2],
            )
        own_read_kwargs[id(cap)] = dict(
            caption_override=sbs_caption,
            body_override=sbs_body,
            layout_page=layout_page,
            rotated_furniture=_rotated_furniture if layout_doc is not None else None,
            rotated_read=rotated_read,
        )
        if cells:
            n_rows = max((c["r"] for c in cells), default=-1) + 1
            n_cols = max((c["c"] for c in cells), default=-1) + 1
            from_rotated = rotated_read is not None and bool(rotated_read.cells)
            if from_rotated and rotated_read.caption:
                # The text channel's caption for a sideways table runs on into
                # whatever pdftotext emits next (`Table 1. Author Manuscript` on
                # 10.1177/23780231251314667); the rotated frame's is as printed.
                cap_text = _finish_caption_label(rotated_read.caption, cap)
            else:
                cap_text = sbs_caption or _extract_caption_text(
                    rejoined, cap, next_boundary_by_id.get(id(cap))
                )
            tables.append({
                "id": f"t{cap.number}",
                "label": cap.label,
                "page": cap.page,
                "bbox": (0.0, 0.0, 0.0, 0.0),
                "caption": cap_text,
                "footnote": rotated_read.footnote if from_rotated else None,
                # SCHEMA VIOLATION FIXED v2.4.133 (register C4). This path used
                # to emit `kind="whitespace"` / `rendering="structured"` — both
                # outside their declared Literal types, and transposed relative
                # to the Camelot path, so a consumer branching on
                # `kind == "structured"` got the opposite of what it asked for
                # depending on which capture path ran. A type checker never saw
                # it because these are plain dict literals against a TypedDict.
                # The capture path is now recorded where it belongs:
                # `camelot_flavor=None` means "not a Camelot capture".
                "kind": "structured",
                "rendering": "whitespace",
                "confidence": None,
                "accuracy": None,
                "whitespace": None,
                "camelot_flavor": None,
                "n_rows": n_rows,
                "n_cols": n_cols,
                "header_rows": 1 if any(c.get("is_header") for c in cells) else 0,
                "cells": cells,
                "html": cells_to_html(cells),
                # Declared `str`; `None` here broke every consumer that did
                # `t["raw_text"].strip()` on a whitespace-path table.
                "raw_text": "",
                # REAL BY CONSTRUCTION, and it must say so. These cells are built
                # from pdfplumber words (`whitespace._cluster_into_rows` ->
                # `words_in_bbox`), so their bboxes are already pdfplumber
                # top-down boxes -- the same convention the Camelot path now
                # converts INTO. Leaving the field unset here reported this path
                # as geometry-less when it was the reference implementation the
                # Camelot path is validated against.
                #
                # A ROTATED table's cells are built the same way in the table's
                # own upright frame and mapped back to page space, so they are
                # real page rectangles too -- but a consumer comparing a box's
                # width with its text's must know the text runs up (or down) the
                # page inside it, so the state is named separately.
                "cell_geometry": "whitespace_rotated" if from_rotated else "whitespace_native",
            })
            cap_of_table[id(tables[-1])] = cap
            if not from_rotated:
                method_pieces.append("whitespace_cells")
            # The provisional rejection guarantees only that SOMETHING replaces the
            # rejected candidate, never that the replacement is as large. Usually
            # smaller IS correct — 10.48550/arxiv.2406.11713 Table 5 goes 18 cells
            # to 14 because the 18 were half body prose — so this does NOT flip the
            # decision. It records it, because a shrink that nobody can see is the
            # difference between a guard and a quiet deletion.
            stashed = prose_rejected.get(id(cap))
            if stashed is not None and _table_cell_count(stashed) > len(
                [c for c in cells if (c.get("text") or "").strip()]
            ):
                record_fallback(
                    "table_prose_replacement_smaller_than_candidate",
                    detail=(
                        f"{cap.label or '?'}:{_table_cell_count(stashed)}->"
                        f"{len([c for c in cells if (c.get('text') or '').strip()])}"
                    ),
                )
        else:
            isolated = _isolated_table_from_caption(
                cap, rejoined, next_boundary_by_id.get(id(cap)),
                caption_override=sbs_caption,
                body_override=sbs_body,
                layout_page=layout_page,
                rotated_furniture=_rotated_furniture if layout_doc is not None else None,
                rotated_read=rotated_read,
            )
            # A prose-rejected candidate is only actually dropped once something
            # replaces it. If the fallback carries no body text either, the
            # rejection would be a pure deletion — put the candidate back and say
            # so, rather than publishing an empty table under a real caption.
            stashed = prose_rejected.get(id(cap))
            if stashed is not None and not (isolated.get("raw_text") or "").strip():
                record_fallback(
                    "table_prose_rejection_reverted_no_replacement",
                    detail=cap.label or "?",
                )
                tables.append(stashed)
            else:
                status = isolated.get("content_status") or ""
                if status.startswith(CONTENT_NOT_CAPTURED + ":"):
                    # The table is kept under its real caption; its content was
                    # not captured, and this is the count that says so. Before
                    # 2026-09-25 no event named an empty capture at all.
                    record_fallback(
                        "table_content_not_captured",
                        detail=f"{cap.label or '?'}:{status.split(':', 1)[1]}",
                    )
                if id(cap) in partial_caps and (isolated.get("raw_text") or "").strip():
                    partial_replacements.append(isolated)
                tables.append(isolated)
            cap_of_table[id(tables[-1])] = cap

    def _own_text(t):
        cap = cap_of_table.get(id(t))
        if cap is None:
            return None
        return _isolated_table_from_caption(cap, rejoined, next_boundary_by_id.get(id(cap)),
                                            **own_read_kwargs.get(id(cap), {}))

    _drop_grids_copied_from_a_neighbour(tables, rebuild=_own_text)

    # ---- Uncaptioned Camelot grids: KEPT and LABELLED, never silently dropped ----
    # A candidate is skipped only when a copy demonstrably survives -- a table
    # already in the output covers the same region of the same page, or the
    # grid is that page's own running text (`_candidate_is_page_running_text`)
    # or page 1's masthead by the body's own test (`_candidate_is_page_masthead`).
    # Either skip is deduplication and is recorded as such. Everything else is
    # kept, marked unverified, and counted.
    n_uncaptioned = 0
    page_words: Optional[list[str]] = None
    raw_pages: list[str] = []
    # Page order, so a table that runs over three pages links page by page.
    for ct in sorted(uncaptioned_candidates, key=lambda g: g.get("page") or 0):
        if any(ct is t for t in tables):
            continue
        page = ct.get("page") or 0
        if any(
            (t.get("page") or 0) == page
            and _bbox_overlap_fraction(ct.get("bbox"), t.get("bbox")) >= 0.5
            for t in tables
        ):
            record_fallback("camelot_candidate_duplicates_a_kept_table", detail=f"p{page}")
            continue
        if page_words is None:
            page_words = _page_word_strings(raw_text)
            raw_pages = raw_text.split("\f")
        if _candidate_is_page_running_text(
            ct, page_words[page - 1] if 1 <= page <= len(page_words) else None,
            raw_pages[page - 1] if 1 <= page <= len(raw_pages) else None,
        ):
            record_fallback("camelot_candidate_is_page_running_text", detail=f"p{page}")
            continue
        if _candidate_is_page_masthead(ct, page):
            record_fallback("camelot_candidate_is_page_masthead", detail=f"p{page}")
            continue
        # A grid of a table that was set aside as partial and replaced by the
        # table's text: when that text carries the grid's words, the grid is a
        # copy, not extra content (10.1080/02699931.2024.2434156 p11: Table 6's
        # fragment grid, which had absorbed a line of body prose, came back as
        # an uncaptioned candidate beside the full Table 6 text).
        if any(
            (t.get("page") or 0) == page
            and _grid_words_covered_by_text(ct, t.get("raw_text") or "") >= 0.9
            for t in partial_replacements
        ):
            record_fallback("camelot_candidate_is_set_aside_partial_grid", detail=f"p{page}")
            continue
        # A grid that OPENS with the page's own "TABLE N (Continued)" head is the
        # continuation of Table N, not an unverified candidate: the page names
        # it. Labelled with that table, `matched`, and marked `continuation_of`
        # so a consumer can join or tell it from the table's first page.
        cont = printed_continuation_label(ct.get("cells"))
        if cont is not None:
            ct["label"], ct["caption"] = cont
            ct["caption_status"] = "matched"
            ct["continuation_of"] = cont[0]
            record_fallback("camelot_candidate_is_printed_continuation", detail=f"p{page} {cont[0]}")
            tables.append(ct)
            continue
        # A grid at the top of the page after a table that runs to its page foot,
        # with that table's columns at its x-extent, is the table's next page.
        # With the page's own "Table N (continued)" head as well it is `matched`;
        # on geometry alone it gets the distinct status `continuation` -- linked,
        # never claimed as verified.
        grids = [*tables, *(g for g in camelot_tables if not any(g is t for t in tables))]
        link = _continuation_link(
            ct,
            [g for g in grids if (g.get("page") or 0) == page - 1],
            [g for g in grids if (g.get("page") or 0) == page],
            raw_pages[page - 1] if 1 <= page <= len(raw_pages) else "",
        )
        if link is None:
            link = _printed_head_link(
                ct, [g for g in grids if (g.get("page") or 0) == page],
                raw_pages[page - 1] if 1 <= page <= len(raw_pages) else "",
                [t for t in tables if t.get("label") and (t.get("page") or 0) < page],
            )
        if link is not None:
            parent_label, head = link
            ct["label"] = parent_label
            ct["caption"] = head
            ct["caption_status"] = "matched" if head else "continuation"
            ct["continuation_of"] = parent_label
            record_fallback(
                "camelot_candidate_is_continuation",
                detail=f"p{page} {parent_label} {'printed' if head else 'geometry'}",
            )
            tables.append(ct)
            continue
        n_uncaptioned += 1
        ct["id"] = f"u{n_uncaptioned}"
        ct["label"] = None
        ct["caption"] = None
        ct["caption_status"] = "uncaptioned_candidate"
        record_fallback("camelot_table_kept_without_caption", detail=f"p{page}")
        tables.append(ct)

    # ---- Table notes ----
    layout_doc = _attach_table_notes(
        pdf_bytes, tables, cap_of_table, captions, rejoined, layout_doc, sbs_column_by_id,
    )

    # ---- Figures ----
    for cap in captions:
        if cap.kind != "figure":
            continue
        figures.append(
            _figure_from_caption(cap, rejoined, next_boundary_by_id.get(id(cap)))
        )

    # ---- Placeholder mode ----
    text_out = (
        _apply_placeholder(raw_text, captions)
        if table_text_mode == "placeholder"
        else raw_text
    )

    # Sort tables/figures by page for stable output.
    tables.sort(key=lambda t: (t.get("page") or 0, t.get("label") or ""))
    figures.sort(key=lambda f: (f.get("page") or 0, f.get("label") or ""))

    # Strip the internal caption-pairing hint from every selected table (it is
    # attached by ``_camelot_table_to_dict`` on BOTH the auto-detect and the
    # region-driven paths). Done once here so no public Table — regardless of
    # which path produced it — carries the private ``_caption_hint_number`` key.
    from .tables.arm_spans import anchor_super_header_spans
    for t in tables:
        t.pop("_caption_hint_number", None)
        t.pop("_rule_bounded", None)
        t.pop("_above_caption", None)
        # A spanning super-header label ("Target article" / "Replication") lost
        # its span in Camelot; read it back off the page's rules so flatten binds
        # each column to the arm the page prints it under. Every PDF table passes
        # here, whichever path built it. See `tables/arm_spans.py`.
        anchor_super_header_spans(t, layout_doc)
        # Every table states how sure we are it is a captioned table. A PDF
        # table with a label was paired with a caption; one without was never
        # verified, so it can only ever be a candidate -- never "none_found",
        # which asserts the table itself is certain.
        t.setdefault(
            "caption_status", "matched" if t.get("label") else "uncaptioned_candidate"
        )
        # Every table states what its CONTENT is. The isolated path sets it
        # with a reason; every grid path has cells by construction.
        t.setdefault("content_status", content_status_for(t.get("cells"), t.get("raw_text")))

    # MAKE THE MIS-MAPPED SYMBOL FONTS VISIBLE. A font whose whole-document
    # repertoire is a handful of Latin letters that are all Symbol-Greek
    # preimages is a symbol face being decoded as Latin — measured on
    # `aom/amj-1`, whose page prints "(alpha = .93)" while the text layer says
    # "a5(.93)". docpluck cannot safely REPAIR that yet (the 15 affected corpus
    # papers are not one class; see extract_layout.detect_symbol_font_corruption),
    # but shipping it SILENTLY is the thing this project keeps being burned by.
    # Recorded per font so a consumer can see which document to distrust.
    #
    # AND IT MUST SAY WHEN IT DID NOT LOOK. `layout_doc` only materialises when
    # region capture or the whitespace fallback happened to need it, so a
    # captionless or Camelot-disabled document was never scanned at all — and
    # reported the same empty `fallbacks` as a document that was scanned and
    # found clean. That is the instrument-zero this project has been burned by
    # three times (the retired locale detector's "396 English papers -> 0
    # European", the A6 superscript check's "0 hits in 146 papers", and
    # `repair_site_scan`'s "0 sites" against a corpus holding no known
    # positive). So the scan is attempted unconditionally, and the two states
    # are distinguishable in the artifact.
    try:
        from .extract_layout import detect_symbol_font_corruption, extract_pdf_layout
        if layout_doc is None:
            try:
                layout_doc = extract_pdf_layout(pdf_bytes)
                # The cost is recorded, not hidden: this is the one path where
                # the scan pays for its own pdfplumber pass (a document with no
                # table captions never needed layout otherwise). Recorded so the
                # tradeoff is measurable rather than argued about.
                record_fallback("symbol_font_scan_layout_materialized")
            except Exception as exc:
                # Could not obtain layout at all — say so rather than reporting
                # a clean scan that never happened.
                record_fallback("symbol_font_scan_not_run",
                                detail=type(exc).__name__)
                layout_doc = None
        if layout_doc is not None:
            for _font, _n in detect_symbol_font_corruption(layout_doc).items():
                for _ in range(_n):
                    record_fallback("symbol_font_greek_corruption_detected",
                                    detail=_font)
    except Exception as exc:   # never let a diagnostic break extraction
        record_fallback("symbol_font_scan_exception", detail=type(exc).__name__)

    # The printed column-header lines that sit right after each table caption's
    # title (see `_header_text_below_caption`) -- retained, never dropped.
    cap_by_key = {
        (c.label, c.page): c for c in captions if c.kind == "table"
    }
    for t in tables:
        c = cap_by_key.get((t.get("label"), t.get("page")))
        t["header_text_below_caption"] = (
            _header_text_below_caption(rejoined, c, next_boundary_by_id.get(id(c)))
            if c is not None else None
        )
        # Picker bookkeeping never reaches a consumer, whichever path built t.
        t.pop("_appended_cells", None)
        _w0s_text_fields(t, layout_doc)
        _fold_unicode_minus(t)
    for f in figures:
        _w0s_text_fields(f, layout_doc)
        _fold_unicode_minus(f)

    return {
        "text": text_out,
        "method": "+".join(method_pieces),
        "page_count": page_count,
        "tables": tables,
        "figures": figures,
        "table_extraction_version": TABLE_EXTRACTION_VERSION,
        # Which fallback paths fired for THIS document. Filled in by the
        # `extract_pdf_structured` wrapper from the scope it holds open around
        # this whole function.
        "fallbacks": {},
        "fallback_details": {},
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _lattice_scope(
    page_count: int,
    captions: list[CaptionMatch],
    method_pieces: list[str],
) -> Optional[list[int]]:
    """Pages Camelot's lattice pass should read: ``None`` means every page.

    At or below :data:`LATTICE_FULL_SCAN_MAX_PAGES` nothing changes. Above it,
    lattice reads only the pages that carry a "Table N" caption, and the cut is
    ANNOUNCED -- ``lattice_scope:<read>/<total>`` in ``method`` and
    ``camelot_lattice_limited_to_caption_pages`` in ``fallbacks`` -- because a
    page that was never scanned for ruled tables must not look like a page that
    was scanned and had none.

    What the cut can change, stated rather than assumed: lattice output is used
    only where it beats stream on a page (``_pick_best_per_page``), and a grid on
    a page with no caption is not paired to any caption. So on an uncaptioned
    page the grid is whatever STREAM found instead of what lattice found, and the
    enumeration-derived ``camelot_t<N>`` ids of later tables can shift. Pages with
    a caption are read exactly as before.
    """
    if page_count <= LATTICE_FULL_SCAN_MAX_PAGES:
        return None
    pages = sorted({c.page for c in captions if c.kind == "table" and c.page})
    method_pieces.append(f"lattice_scope:{len(pages)}/{page_count}")
    record_fallback(
        "camelot_lattice_limited_to_caption_pages",
        detail=f"{len(pages)}/{page_count}",
    )
    return pages


def _page_offsets(raw_text: str) -> list[int]:
    """Char offset where each 1-indexed page starts in raw_text. raw_text uses
    ``\\f`` (form feed) as page separator (pdftotext default)."""
    offsets = [0]
    for i, ch in enumerate(raw_text):
        if ch == "\f":
            offsets.append(i + 1)
    return offsets


_SPLIT_CAPTION_RE = re.compile(
    r"^(T|Table|Fig\.?|Figure)\s*\n\s*\n\s*(\d+(?:\.\d+)?)([\s.:\-—–]+)",
    re.MULTILINE | re.IGNORECASE,
)
_T_PREFIX_RE = re.compile(
    r"^T\s+(\d+(?:\.\d+)?)([\s.:\-—–])",
    re.MULTILINE,
)
_FIG_PREFIX_RE = re.compile(
    r"^Fig\.?\s+(\d+(?:\.\d+)?)([\s.:\-—–])",
    re.MULTILINE | re.IGNORECASE,
)


def _join_split_captions(text: str) -> str:
    """Rejoin captions pdftotext split across paragraphs.

    Patterns:
      - "T\\n\\n1: foo" → "Table 1: foo"
      - "Fig.\\n\\n2: bar" → "Figure 2: bar"
      - bare "T 1:" prefix → "Table 1:" (after the rejoin above)
    """
    return _join_split_captions_mapped(text)[0]


def _sub_mapped(
    rx: re.Pattern[str], repl: str, text: str, to_src: list[int]
) -> tuple[str, list[int]]:
    """``rx.sub(repl, text)`` that also carries an output->source offset map.

    ``to_src[i]`` is the source position of ``text[i]`` (length ``len(text)+1``,
    the last entry mapping the end). Characters of a replacement map to the
    start of the text they replaced; the position just after a replacement maps
    to the end of it, so a span that covers a whole rewritten caption maps back
    onto the whole original span.
    """
    out: list[str] = []
    out_map: list[int] = []
    pos = 0
    for m in rx.finditer(text):
        out.append(text[pos:m.start()])
        out_map.extend(to_src[pos:m.start()])
        rep = m.expand(repl)
        out.append(rep)
        out_map.extend([to_src[m.start()]] * len(rep))
        pos = m.end()
    out.append(text[pos:])
    out_map.extend(to_src[pos:])  # includes the end-of-text entry
    return "".join(out), out_map


def _join_split_captions_mapped(text: str) -> tuple[str, list[int]]:
    """`_join_split_captions`, plus a map from each rejoined offset to ``text``.

    CaptionMatch offsets are offsets into the REJOINED shadow string; anything
    that splices into the original text (placeholder mode) must translate them
    through this map, or every marker after the first rejoin lands shifted.
    """
    to_src = list(range(len(text) + 1))
    text, to_src = _sub_mapped(_SPLIT_CAPTION_RE, r"\1 \2\3", text, to_src)
    text, to_src = _sub_mapped(_T_PREFIX_RE, r"Table \1\2", text, to_src)
    text, to_src = _sub_mapped(_FIG_PREFIX_RE, r"Figure \1\2", text, to_src)
    return text, to_src


# A region's bottom is clipped this many points ABOVE the next same-page
# caption's top, so a short table's region does not extend down into the NEXT
# table (cog_emo p13: Table 8's matrix region would otherwise absorb Table 9).
_REGION_NEXT_CAPTION_GAP_PT: float = 2.0

# A region's top is clamped to the caption's top minus this margin (enough to
# include the caption line's own glyph ascent, but not the content above it), so
# a region whose SEARCH_ABOVE fallback reached up into a preceding table is
# pulled back to start at its own caption.
_REGION_TOP_MARGIN_PT: float = 4.0



_GUTTER_MIN_WIDTH_PT: float = 10.0
# Each side of a gutter must hold at least this fraction of the scanned band's
# total ink width to be a real column (rejects a stray right-margin annotation
# or a hanging-indent notch from masquerading as a 2-column split).
_GUTTER_MIN_COLUMN_FRACTION: float = 0.18
# x-bin width (pt) for the gutter occupancy histogram.
_GUTTER_BIN_PT: float = 2.0
# How far below the topmost caption to scan for the gutter (pt). The gutter is
# consistent down a 2-column page, so a generous column-height band is safe.
_GUTTER_SCAN_HEIGHT_PT: float = 260.0
# A column-internal vertical gap larger than this multiple of the column's modal
# line-height marks the END of a table — the blank band before the next prose
# paragraph (chandrashekar Table 4: a 39pt gap below the LeBel grid vs ~12pt
# line spacing). Clipping the region there keeps flowing body prose out of the
# region, which otherwise collapses Camelot's stream column detection to 1 col.
_COLUMN_TABLE_GAP_FACTOR: float = 1.7


def _detect_column_gutters(
    page_obj,
    band: tuple[float, float, float, float],
) -> list[float]:
    """Find vertical whitespace gutters within ``band`` on ``page_obj``.

    ``band`` is an ``(x0, top, x1, bottom)`` pdfplumber-coordinate box (the
    vertical extent spanning the side-by-side captions). Returns the x-positions
    (midpoints) of every contiguous empty vertical whitespace run at least
    :data:`_GUTTER_MIN_WIDTH_PT` wide that splits the band's ink into two
    non-trivial columns. Empty list when the band is single-column.

    Algorithm — a column-occupancy histogram (the same whitespace-column idea
    ``tables.detect._whitespace_columns_stable`` uses, but returning the gap
    POSITION): bin the band's x-range, mark every bin any glyph's x-span covers,
    and report empty runs wide enough to be a gutter with real ink on both sides.
    """
    bx0, btop, bx1, bbottom = band
    chars = [
        c for c in (page_obj.chars or ())
        if btop - 1.0 <= (float(c.get("top", 0.0)) + float(c.get("bottom", 0.0))) / 2.0 <= bbottom + 1.0
        and bx0 - 1.0 <= (float(c.get("x0", 0.0)) + float(c.get("x1", 0.0))) / 2.0 <= bx1 + 1.0
    ]
    if len(chars) < 6:
        return []
    xlo = min(float(c["x0"]) for c in chars)
    xhi = max(float(c["x1"]) for c in chars)
    span = xhi - xlo
    if span <= _GUTTER_MIN_WIDTH_PT:
        return []
    nbins = int(span / _GUTTER_BIN_PT) + 1
    occ = [False] * nbins
    for c in chars:
        b0 = int((float(c["x0"]) - xlo) / _GUTTER_BIN_PT)
        b1 = int((float(c["x1"]) - xlo) / _GUTTER_BIN_PT)
        for b in range(max(0, b0), min(nbins, b1 + 1)):
            occ[b] = True
    gutters: list[float] = []
    i = 0
    while i < nbins:
        if occ[i]:
            i += 1
            continue
        j = i
        while j < nbins and not occ[j]:
            j += 1
        run_w = (j - i) * _GUTTER_BIN_PT
        if run_w >= _GUTTER_MIN_WIDTH_PT:
            gx = xlo + (i + j) / 2.0 * _GUTTER_BIN_PT
            if (gx - xlo) >= _GUTTER_MIN_COLUMN_FRACTION * span and (
                xhi - gx
            ) >= _GUTTER_MIN_COLUMN_FRACTION * span:
                gutters.append(gx)
        i = j
    return gutters


def _label_x_midpoint(page_obj, cap: CaptionMatch) -> Optional[float]:
    """x-midpoint of this caption's OWN label glyphs (``Table 3`` / ``Figure 4``).

    The whole-row bbox from ``_bbox_of_caption_line`` is unusable for column
    assignment in a side-by-side layout, because pdfplumber clusters BOTH labels
    into one y-row (``Table3Table4`` spanning x0=54..346 — its midpoint lands in
    the gutter, mis-assigning both captions to the same column). Here we locate
    the specific ``Table N``/``Figure N`` token's char run by its number, so the
    two same-row labels get their distinct x-positions (Table 3 ≈ x70, Table 4 ≈
    x329). Returns ``None`` if the label can't be located.
    """
    chars = page_obj.chars or ()
    if not chars:
        return None
    from .tables.detect import _bbox_of_caption_line
    cb = _bbox_of_caption_line(page_obj, cap)
    if cb is None:
        return None
    ctop = cb[1]
    # Space GLYPHS are left out: the label is matched with its whitespace
    # removed ("table1"), and a PDF that draws its spaces as glyphs gave a row
    # reading "Table 1 Participant ..." in which neither label was ever found,
    # so side-by-side tables shared one merged grid (10.1186/s12916-023-03146-5
    # p6).
    row = sorted(
        (
            c for c in chars
            if abs(float(c.get("top", 0.0)) - ctop) <= 3.0
            and str(c.get("text", "")).strip()
        ),
        key=lambda c: float(c.get("x0", 0.0)),
    )
    if not row:
        return None
    label_norm = re.sub(r"\s+", "", cap.label).lower()  # e.g. "table3"
    joined = "".join(str(c.get("text", "")) for c in row)
    spans: list[tuple[int, int, dict]] = []  # (start_in_joined, end, char)
    pos = 0
    for c in row:
        t = str(c.get("text", ""))
        spans.append((pos, pos + len(t), c))
        pos += len(t)
    joined_norm = joined.lower()
    # Search every occurrence of the label; pick the one whose number EXACTLY
    # matches (so "Table 3" doesn't match inside "Table 39").
    search_from = 0
    while True:
        idx = joined_norm.find(label_norm, search_from)
        if idx == -1:
            break
        end = idx + len(label_norm)
        if end < len(joined_norm) and joined_norm[end].isdigit():
            search_from = idx + 1
            continue
        lbl_chars = [c for (s, e, c) in spans if s < end and e > idx]
        if lbl_chars:
            lx0 = min(float(c.get("x0", 0.0)) for c in lbl_chars)
            lx1 = max(float(c.get("x1", 0.0)) for c in lbl_chars)
            # A caption label BEGINS its run of text. "summarized in Table 2."
            # in the other column is a reference, not the caption: a glyph sits
            # one word gap to its left (10.1016/j.jesp.2021.104154 p6, where the
            # caption line locator lands on that reference). Skip it.
            size = max(float(c.get("size", 0.0) or 0.0) for c in lbl_chars) or 8.0
            if any(
                0.0 <= lx0 - float(c.get("x1", 0.0)) < 1.5 * size
                for c in row if c not in lbl_chars
            ):
                search_from = idx + 1
                continue
            # ...and what follows the label in its own block is the caption's
            # own line: nothing when the text channel's caption line is the bare
            # label, its title otherwise. "Table 2. Violin plots ..." opening a
            # right-column body line (10.1016/j.jesp.2021.104154 p6, where the
            # real caption is a bare "Table 2" at the left margin) fails this.
            after: list = []
            edge = lx1
            for c in row:
                if c in lbl_chars or float(c.get("x0", 0.0)) < lx1:
                    continue
                if float(c.get("x0", 0.0)) - edge >= 1.5 * size:
                    break
                after.append(c)
                edge = max(edge, float(c.get("x1", 0.0)))
            from .tables.detect import _normalize_for_char_match
            line_norm = _normalize_for_char_match(getattr(cap, "line_text", "") or "")
            if line_norm.startswith(label_norm):
                rest = line_norm[len(label_norm):].lstrip(".:")
                got = _normalize_for_char_match(
                    "".join(str(c.get("text", "")) for c in after)
                ).lstrip(".:")
                if (rest and not got.startswith(rest[:10])) or (not rest and got):
                    search_from = idx + 1
                    continue
            return (lx0 + lx1) / 2.0
        search_from = idx + 1
    return None


def _assign_caption_columns(
    caps_sorted: list[CaptionMatch],
    page_obj,
    gutters: list[float],
    page_width: float,
) -> dict[int, tuple[float, float]]:
    """Assign each caption to its column x-range, but ONLY when the captions
    genuinely straddle a gutter (a true side-by-side layout).

    Returns ``{id(cap): (col_x0, col_x1)}`` for captions that share a page in
    side-by-side columns. Empty when all captions sit in the SAME column
    (stacked tables that merely happen to share a 2-column page) — there is no
    interleaving to undo and the region must stay full-width.

    A caption's column is the maximal ``(left_gutter, right_gutter)`` interval
    containing its label's x-midpoint (the label TOKEN's own position, not the
    whole-row bbox — see :func:`_label_x_midpoint`), with the page edges as the
    outer bounds.
    """
    bounds = [0.0] + sorted(gutters) + [page_width if page_width > 0 else 1e9]
    col_of: dict[int, int] = {}
    interval_of: dict[int, tuple[float, float]] = {}
    for c in caps_sorted:
        xmid = _label_x_midpoint(page_obj, c)
        if xmid is None:
            continue
        k = 0
        for k in range(len(bounds) - 1):
            if bounds[k] <= xmid < bounds[k + 1]:
                break
        col_of[id(c)] = k
        interval_of[id(c)] = (bounds[k], bounds[k + 1])
    if len(set(col_of.values())) < 2:
        # Every caption in the same column → not side-by-side; leave full-width.
        return {}
    return interval_of


def _column_table_bottom(
    page_obj,
    *,
    col_x0: float,
    col_x1: float,
    top: float,
    bottom: float,
) -> Optional[float]:
    """Find the bottom of the tabular block in a column band, from ``top`` down.

    Within the column's x-range, cluster chars into rows and walk top-to-bottom;
    stop at the first inter-row gap exceeding :data:`_COLUMN_TABLE_GAP_FACTOR` ×
    the modal line-height (the blank band separating the table from following
    body prose). Returns the clip y (just below the last in-table row), or
    ``None`` when no such gap is found (keep the full region).
    """
    rows: dict[float, dict] = {}
    for c in page_obj.chars or ():
        xm = (float(c.get("x0", 0.0)) + float(c.get("x1", 0.0))) / 2.0
        if not (col_x0 <= xm < col_x1):
            continue
        ct = float(c.get("top", 0.0))
        if not (top - 1.0 <= ct <= bottom + 1.0):
            continue
        key = round(ct)
        rec = rows.setdefault(key, {"top": ct, "bottom": float(c.get("bottom", ct))})
        rec["bottom"] = max(rec["bottom"], float(c.get("bottom", ct)))
    if len(rows) < 3:
        return None
    ordered = [rows[k] for k in sorted(rows.keys())]
    deltas = [
        ordered[i + 1]["top"] - ordered[i]["top"]
        for i in range(len(ordered) - 1)
        if ordered[i + 1]["top"] - ordered[i]["top"] > 0
    ]
    if not deltas:
        return None
    deltas_sorted = sorted(deltas)
    modal = deltas_sorted[len(deltas_sorted) // 2]  # median ≈ modal line height
    if modal <= 0:
        return None
    threshold = modal * _COLUMN_TABLE_GAP_FACTOR
    for i in range(len(ordered) - 1):
        gap = ordered[i + 1]["top"] - ordered[i]["top"]
        if gap > threshold:
            return ordered[i]["bottom"] + 1.0
    return None


# A ruled side-by-side table's rule spans at least this share of its column.
_COLUMN_RULE_MIN_SPAN: float = 0.8


def _table_row_below(page_obj, *, col_x0: float, col_x1: float, y: float) -> bool:
    """True when the first text line just below ``y`` in the column is a TABLE
    ROW: two or more runs of glyphs separated by more than 1.5 font sizes. A
    rule with a row under it separates row groups rather than closing the
    table (10.48550/arxiv.2410.21901 Table 3 rules off each network's rows and
    draws no closing rule); a note or body line under a closing rule is one
    run of ordinary word spacing."""
    chars = [
        c for c in (page_obj.chars or ())
        if col_x0 <= (float(c.get("x0", 0.0)) + float(c.get("x1", 0.0))) / 2.0 < col_x1
        and y < float(c.get("top", 0.0)) <= y + 14.0
        and (c.get("text") or "").strip()
    ]
    if not chars:
        return False
    first = min(float(c["top"]) for c in chars)
    line = sorted(
        (c for c in chars if float(c["top"]) - first <= 2.0), key=lambda c: float(c["x0"])
    )
    runs = 1
    for a, b in zip(line, line[1:]):
        size = max(float(a.get("size", 0.0) or 0.0), 1.0)
        if float(b["x0"]) - float(a["x1"]) > 1.5 * size:
            runs += 1
    return runs >= 2


def _column_bottom_rule(
    page_obj,
    *,
    col_x0: float,
    col_x1: float,
    top: float,
    limit: float,
) -> Optional[float]:
    """y of a side-by-side table's BOTTOM rule in its column, or ``None``.

    A ruled table states its own extent: a rule over its header and a rule under
    its last row, each spanning the column. The blank-gap clip
    (`_column_table_bottom`) cannot see that and the caption's search band is a
    fixed depth, so a tall table that groups its rows with blank lines was cut at
    the first of them (10.1016/j.jesp.2021.104154 p12: Table 9 and Table 10, side
    by side, each lost every row below its first block; their bottom rules sit at
    y=549 and y=700). Counted: rules inside the column (they never cross the
    gutter) spanning >= `_COLUMN_RULE_MIN_SPAN` of it, between the caption and
    ``limit``. With fewer than two such rules there is no top-and-bottom pair, so
    nothing is stated and ``None`` is returned.
    """
    width = col_x1 - col_x0
    if width <= 0:
        return None
    # A rule may be drawn as a line, a thin rect or a thin filled curve (the
    # chen p12 rules are 0.5pt-high filled curves; `page.lines` is empty there).
    shapes = [
        s for s in (
            *(getattr(page_obj, "lines", None) or ()),
            *(getattr(page_obj, "rects", None) or ()),
            *(getattr(page_obj, "curves", None) or ()),
        )
        if float(s.get("bottom", 0.0)) - float(s.get("top", 0.0)) <= 2.0
    ]
    ys: list[float] = []
    for ln in shapes:
        y = float(ln["top"])
        if not (top - 2.0 <= y <= limit):
            continue
        if ln["x0"] < col_x0 - 2.0 or ln["x1"] > col_x1 + 2.0:
            continue
        if ln["x1"] - ln["x0"] < _COLUMN_RULE_MIN_SPAN * width:
            continue
        ys.append(y)
    ys.sort()
    # a rule drawn as two strokes 0.5pt apart is one rule
    distinct = [y for i, y in enumerate(ys) if i == 0 or y - ys[i - 1] > 2.0]
    if len(distinct) < 2:
        return None
    return distinct[-1]


def _table_cell_count(td: Optional[Table]) -> int:
    if not td:
        return 0
    return sum(1 for c in (td.get("cells") or []) if (c.get("text") or "").strip())


_NUMERIC_CELL_RE = re.compile(r"^[\s<>=(\[]*[-−]?\d*\.?\d+")


def _numeric_cell_share(td: Optional[Table]) -> float:
    """Share of a grid's non-empty cells that begin with a number."""
    texts = [(c.get("text") or "").strip() for c in (td or {}).get("cells") or []]
    texts = [t for t in texts if t]
    if not texts:
        return 0.0
    return sum(1 for t in texts if _NUMERIC_CELL_RE.match(t)) / len(texts)


def _bbox_width(t: Table) -> float:
    b = t.get("bbox") or (0.0, 0.0, 0.0, 0.0)
    return float(b[2]) - float(b[0])


def _w0s_text_fields(rec: dict, layout_doc) -> None:
    """W0s (proven operator glyphs) on every text field of a table/figure record.

    Captions, footnotes and header lines are read from the RAW text channel,
    which never passes `normalize_text`, so a glyph W0s repairs in the body
    stayed broken here: 10.1177/1948550619900570 Figure 1's note read
    "d ¼ \\x020.49, 95% CI [\\x020.67, ...]" (QA 7g, 2026-12-01). Cells are
    repaired by `apply_to_cells`; ``html`` is built from them. Same two-origin
    evidence and token match as the body text -- a no-op without proof.
    """
    if layout_doc is None or getattr(layout_doc, "glyph_evidence", None) is None:
        return
    from .glyph_evidence import apply_to_document_text
    fixed_n = refused_n = 0
    for key, val in list(rec.items()):
        if key == "html" or not isinstance(val, str) or not val:
            continue
        new, fixed, refused = apply_to_document_text(val, layout_doc)
        fixed_n += fixed
        refused_n += refused
        if new != val:
            rec[key] = new
    # Recorded like the body's W0s step (normalize.py), so a repair or a refusal
    # in a caption is visible in `fallbacks` (code review of 2.4.163).
    if fixed_n:
        record_fallback("operator_glyphs_recovered_in_table_fields", detail=str(fixed_n))
    if refused_n:
        record_fallback("operator_glyph_refused_in_table_fields", detail=str(refused_n))


def _fold_unicode_minus(t: Table) -> None:
    """U+2212 -> ASCII '-' in what a table hands a consumer (hard rule: always
    normalize U+2212). The whitespace and cluster builders fold at construction,
    but the Camelot repair chain (`cell_cleaning.clean_cell_text`) keeps the
    printed glyph, because the cleaning steps read a lone U+2212 cell as a
    detached minus sign and a lone hyphen as a placeholder. So the fold runs
    here, after every cleaning step, on the cell text, HTML and raw text alike:
    10.1080/02699931.2024.2434156 p13 Table 8 shipped 22 cells as "−.28***"
    while its body text read "-.28"."""
    for c in t.get("cells") or []:
        text = c.get("text")
        if isinstance(text, str) and "−" in text:
            c["text"] = text.replace("−", "-")
    # every text field, not a list of them: the Release B consult (2026-11-16)
    # found caption, footnote and header_text_below_caption outside the first
    # version of this fold
    for key, val in list(t.items()):
        if isinstance(val, str) and "−" in val:
            t[key] = val.replace("−", "-")


def _pick_better_table(
    region_td: Optional[Table], auto_td: Optional[Table]
) -> Optional[Table]:
    """Choose between a caption's region-driven candidate and its auto-detected
    candidate. Region-driving anchors the RIGHT table to the caption but its
    bbox can be too narrow (collapsing columns), so it only wins when it is at
    least as wide as the auto-detect table AND carries comparable content.

    Rules (auto-detect is the incumbent; region must clearly not regress it):
      - exactly one present → that one.
      - region has FEWER columns than auto → auto (guards the column-collapse
        regression: a 7-col demographics table must not become 2-col).
      - region has MORE columns than auto → region, UNLESS it lost a large share
        of cells (a wider-but-emptier grid is a mis-detection, keep auto).
      - equal columns → whichever has more populated cells (ties → auto, the
        stable incumbent).
    """
    if region_td is None:
        return auto_td
    if auto_td is None:
        return region_td
    # A de-interleaved SIDE-BY-SIDE region table wins unconditionally: the
    # competing auto-detect table is column-straddling by construction (it merged
    # the two side-by-side tables into one grid), so its larger cell count is
    # contamination, not richness — the column-collapse / cell-count heuristics
    # below would wrongly pick it.
    if region_td.get("_side_by_side"):
        return region_td
    # A region found ABOVE its caption in a document that prints captions under
    # its tables is bounded by that table's own geometry; an auto-detect grid
    # more than half again as wide straddles the page's text columns, and its
    # extra columns are the neighbouring column's prose (10.48550/arxiv.2406.11713:
    # Tables 3, 4, 8 and 10 lost to page-wide grids of prose, x=40-550, against
    # one-column regions; its Table 11 grid, inside the column, still competes
    # on columns as below).
    # The wider grid must also be the less numeric one (its extra columns are
    # prose): a full-width table whose above-caption run caught only some of its
    # columns keeps the complete grid (Release B consult, 2026-11-16).
    if (region_td.get("_above_caption")
            and _bbox_width(auto_td) > 1.5 * _bbox_width(region_td) > 0
            and _numeric_cell_share(auto_td) < _numeric_cell_share(region_td)):
        return region_td
    rc = int(region_td.get("n_cols") or 0)
    ac = int(auto_td.get("n_cols") or 0)
    # ... but a grid read from the table's drawn cell rules (lattice) keeps the
    # caption unless the above-caption region finds more columns: on equal
    # columns the region's wrapped row labels, split into label-only rows,
    # outcount the lattice grid's whole cells (10.1038/s41598-023-50588-1 p5
    # Table 2: 43 rows with ten labels cut off their numbers, against 25).
    if region_td.get("_above_caption") and auto_td.get("camelot_flavor") == "lattice" and rc <= ac:
        return auto_td
    r_cells = _table_cell_count(region_td)
    a_cells = _table_cell_count(auto_td)
    if rc < ac:
        return auto_td
    if rc > ac:
        # Wider grid must still retain most of the content to be believed.
        # Rows appended by `bottom_extend` count only when they give the region
        # grid at least the incumbent's content: on 10.1186/s12889-023-17078-5
        # Table 3 they lifted a 34-row, header-split region grid past the 60%
        # bar and it displaced the complete 50-row grid.
        before = r_cells - int(region_td.get("_appended_cells") or 0)
        if a_cells > 0 and before < 0.6 * a_cells and r_cells < a_cells:
            return auto_td
        return region_td
    # Equal column count: prefer the fuller grid; tie goes to the incumbent.
    return region_td if r_cells > a_cells else auto_td



def _mark_caption_position(layout_doc, table_captions, method_pieces: list[str]) -> None:
    """Decide once per document whether it prints table captions UNDER the
    tables (`detect.document_prints_captions_below`) and store the answer on the
    layout, where every `_region_for_caption` call reads it. Recorded in the
    method string when true, so the different search is never silent."""
    if layout_doc is None or hasattr(layout_doc, "_captions_below_tables"):
        return
    try:
        from .tables.detect import document_prints_captions_below
        below = document_prints_captions_below(layout_doc, table_captions)
    except Exception as exc:
        record_fallback("caption_position_exception", detail=type(exc).__name__)
        below = False
    object.__setattr__(layout_doc, "_captions_below_tables", below)
    if below:
        method_pieces.append("captions_below_tables")


def _region_driven_capture(
    pdf_bytes: bytes,
    rejoined: str,
    table_captions: list[CaptionMatch],
    layout_doc,
    next_boundary_by_id: dict[int, Optional[int]],
    method_pieces: list[str],
) -> tuple[dict[int, Table], dict[int, tuple[int, float, float]], object]:
    """Drive Camelot once per caption with the caption-anchored region as
    ``table_areas`` and return ``{id(cap): Table}`` for every caption that
    yielded a usable table, the side-by-side column map ``{id(cap): (page,
    col_x0, col_x1)}`` (so the caller's isolated/whitespace fallback paths can
    rebuild a side-by-side caption from its own column too), plus the (possibly
    newly-materialized) layout doc.

    For each caption we (1) locate its layout region via ``_region_for_caption``,
    (2) clip the region bottom at the next same-page caption so it can't reach
    into the following table, (3) convert the pdfplumber TOP-DOWN bbox to the
    Camelot PDF BOTTOM-UP ``table_areas`` string, and (4) attach the extracted
    caption text. Any failure degrades gracefully to ``{}`` so the legacy
    auto-detect + whitespace path still runs.
    """
    empty: dict[int, Table] = {}
    cap_column_by_id: dict[int, tuple[int, float, float]] = {}
    try:
        from .tables.detect import _region_for_caption, _bbox_of_caption_line
        from .tables.camelot_extract import extract_tables_camelot_by_region
        if layout_doc is None:
            from .extract_layout import extract_pdf_layout
            layout_doc = extract_pdf_layout(pdf_bytes)
    except Exception as exc:
        record_fallback("region_driven_setup_exception", detail=type(exc).__name__)
        return empty, cap_column_by_id, layout_doc

    _mark_caption_position(layout_doc, table_captions, method_pieces)
    pages = getattr(layout_doc, "pages", None) or ()

    # Group captions per page (top-to-bottom) so the next-caption bottom-clip can
    # look at the following caption on the same page.
    by_page: dict[int, list[CaptionMatch]] = {}
    for c in table_captions:
        by_page.setdefault(c.page, []).append(c)

    specs: list[dict] = []
    cap_by_key: dict[str, CaptionMatch] = {}
    above_keys: set[str] = set()
    for page, caps in by_page.items():
        if not (1 <= page <= len(pages)):
            continue
        page_obj = pages[page - 1]
        page_height = float(getattr(page_obj, "height", 0.0) or 0.0)
        if page_height <= 0.0:
            continue
        caps_sorted = sorted(caps, key=lambda c: c.char_start)
        cap_top_td: dict[int, Optional[float]] = {}
        for c in caps_sorted:
            cb = _bbox_of_caption_line(page_obj, c)
            cap_top_td[id(c)] = cb[1] if cb else None
        # Side-by-side detection: when ≥2 captions share this page, look for a
        # vertical whitespace gutter separating them into columns. If a gutter
        # puts the captions in DIFFERENT columns, the page is 2-column
        # side-by-side; clip each caption's region to its own column so Camelot
        # can't merge the two tables, and rebuild each caption's text from its
        # column. ``cap_column_x`` is empty for single-column / stacked pages.
        cap_column_x: dict[int, tuple[float, float]] = {}
        if len(caps_sorted) >= 2:
            tops = [t for t in (cap_top_td.get(id(c)) for c in caps_sorted) if t is not None]
            if tops:
                page_w = float(getattr(page_obj, "width", 0.0) or 0.0)
                band_top = min(tops) - _REGION_TOP_MARGIN_PT
                band = (0.0, band_top, page_w, band_top + _GUTTER_SCAN_HEIGHT_PT)
                gutters = _detect_column_gutters(page_obj, band)
                if gutters:
                    cap_column_x = _assign_caption_columns(
                        caps_sorted, page_obj, gutters, page_w
                    )
        for i, c in enumerate(caps_sorted):
            try:
                region = _region_for_caption(layout_doc, c)
            except Exception as exc:
                record_fallback("region_driven_region_exception", detail=type(exc).__name__)
                region = None
            if region is None:
                continue
            x0, top, x1, bottom = region.bbox
            # Side-by-side column clip: bound this caption's region to its own
            # column's x-range so Camelot extracts exactly that column's table
            # (chandrashekar Table 3 = left column, Table 4 = right column).
            col = cap_column_x.get(id(c))
            if col is not None:
                clipped_x0 = max(x0, col[0])
                clipped_x1 = min(x1, col[1])
                if clipped_x1 - clipped_x0 >= 1.0:
                    x0, x1 = clipped_x0, clipped_x1
                else:
                    col = None  # degenerate clip → fall back to full-width
            # Clip the region TOP at the caption's own top. A table never extends
            # ABOVE its caption line; ``_region_for_caption``'s SEARCH_ABOVE
            # fallback can pull the region up into a PRECEDING table when no
            # geometry is found below (cog_emo Table 9, whose caption sits below
            # Table 8's matrix, otherwise captures Table 8's rows). Clamp so the
            # region starts at the caption line (minus a small margin for the
            # caption glyphs' own ascent), never higher.
            this_cap_top = cap_top_td.get(id(c))
            # Except where the document prints captions under its tables and the
            # region was found above this caption on purpose (`above_caption`).
            if (
                this_cap_top is not None and top < this_cap_top - _REGION_TOP_MARGIN_PT
                and not getattr(region, "above_caption", False)
            ):
                top = this_cap_top - _REGION_TOP_MARGIN_PT
            # Side-by-side bottom clip: a column's region extends a fixed distance
            # below the caption and overshoots into the body prose that flows
            # below the table. Flowing single-column prose collapses Camelot's
            # stream column detection to 1 column (chandrashekar Table 4 → 19×1
            # instead of the 10×2 LeBel grid). Clip the bottom at the blank band
            # between the table and that prose so Camelot sees only the grid.
            # A RULED side-by-side table can reach below that gap (see
            # `_column_bottom_rule`): the rule may only EXTEND the bottom, up to
            # the next caption in the same column, never shorten it -- a table
            # that rules off its row groups but draws no closing rule ends below
            # its last rule (10.48550/arxiv.2410.21901 Table 3, ViT L group).
            if col is not None:
                col_bottom = _column_table_bottom(
                    page_obj, col_x0=x0, col_x1=x1, top=top, bottom=bottom
                )
                if col_bottom is not None and top < col_bottom < bottom:
                    bottom = col_bottom
                limit = page_height
                for nxt in caps_sorted[i + 1:]:
                    nxt_top = cap_top_td.get(id(nxt))
                    if (
                        nxt_top is not None and nxt_top > top + 5.0
                        and cap_column_x.get(id(nxt)) in (None, col)
                    ):
                        limit = min(limit, nxt_top)
                rule_bottom = _column_bottom_rule(
                    page_obj, col_x0=x0, col_x1=x1, top=top, limit=limit
                )
                if rule_bottom is not None and _table_row_below(
                    page_obj, col_x0=x0, col_x1=x1, y=rule_bottom
                ):
                    # The last rule separates row groups; the last group runs on
                    # below it to the column's next blank gap.
                    group_end = _column_table_bottom(
                        page_obj, col_x0=x0, col_x1=x1, top=rule_bottom, bottom=limit
                    )
                    rule_bottom = group_end - 1.0 if group_end is not None else None
                if rule_bottom is not None and rule_bottom + 1.0 > bottom + 1.0:
                    record_fallback(
                        "region_side_by_side_bottom_at_rule",
                        detail=f"p{page}:{c.label}:{bottom:.0f}->{rule_bottom + 1.0:.0f}",
                    )
                    bottom = rule_bottom + 1.0
            # Clip bottom at the next same-page caption that sits below this one.
            # A SIDE-BY-SIDE sibling (a caption assigned to a DIFFERENT column)
            # must be skipped — it is beside, not below, so clipping at its top
            # would crush this region to the caption-line band (chandrashekar
            # Table 4's label is mis-located one row down, which without this
            # would clip Table 3's region to ~22pt). Column membership, not
            # vertical order, decides whether a "next" caption bounds this one.
            for j in range(i + 1, len(caps_sorted)):
                if col is not None:
                    nxt_col = cap_column_x.get(id(caps_sorted[j]))
                    if nxt_col is not None and nxt_col != col:
                        continue  # different column → side-by-side, not below
                nxt_top = cap_top_td.get(id(caps_sorted[j]))
                if nxt_top is not None and nxt_top > top + 5.0:
                    bottom = min(bottom, nxt_top - _REGION_NEXT_CAPTION_GAP_PT)
                    break
            if bottom <= top:
                continue
            key = f"{id(c)}"
            specs.append({
                "key": key,
                "page": page,
                "area": f"{x0:.2f},{page_height - top:.2f},{x1:.2f},{page_height - bottom:.2f}",
                "area_bu": (x0, page_height - top, x1, page_height - bottom),
                "label": c.label,
                # The anchoring caption's number, for the region clean-grid gate's
                # identity-based own-caption exemption (RC-T cycle 4). A region
                # contains its own caption by construction; only THAT number is
                # exempt from the caption-absorption reject.
                "number": c.number,
                # Side-by-side columns must extract in an isolated Camelot call so
                # stream column detection isn't computed across both narrow
                # columns at once (which collapses each to 1 column).
                "isolate": col is not None,
                # The region ends at the table's own closing rule, so the rows
                # inside are the table's: a table of worded cells (a design or
                # deviations table) is not body prose to be trimmed away.
                "rule_bounded": bool(getattr(region, "rule_bounded", False)),
            })
            cap_by_key[key] = c
            if getattr(region, "above_caption", False):
                above_keys.add(key)
            if col is not None:
                cap_column_by_id[id(c)] = (page, col[0], col[1])

    if not specs:
        return empty, cap_column_by_id, layout_doc

    try:
        by_key = extract_tables_camelot_by_region(pdf_bytes, specs, layout=layout_doc)
    except Exception as exc:
        record_fallback("region_driven_extract_exception", detail=type(exc).__name__)
        return empty, cap_column_by_id, layout_doc

    result: dict[int, Table] = {}
    for key, td in by_key.items():
        cap = cap_by_key.get(key)
        if cap is None:
            continue
        # Use the caption-number id scheme (``t{number}``) — the same the
        # isolated/whitespace path uses — so ids stay deterministic and match the
        # recognized-prefix invariant (test_table_ids_unique_and_sequential).
        td["id"] = f"t{cap.number}"
        if key in above_keys:
            td["_above_caption"] = True
        col_info = cap_column_by_id.get(id(cap))
        cap_text = None
        if col_info is not None:
            # Mark this as a de-interleaved side-by-side column table so the
            # candidate picker prefers it over a column-straddling auto-detect
            # table (which merges both side-by-side tables into one grid).
            td["_side_by_side"] = True
            # Rebuild the caption from its own column's chars so it can't absorb
            # the sibling caption's label / description across the gutter (the
            # text-channel snippet interleaves them).
            cap_text = _caption_text_from_column(
                layout_doc, cap, page=col_info[0],
                col_x0=col_info[1], col_x1=col_info[2],
            )
        if not cap_text:
            cap_text = _extract_caption_text(
                rejoined, cap, next_boundary_by_id.get(id(cap))
            )
        td["caption"] = cap_text
        result[id(cap)] = td
    if result:
        method_pieces.append("region_driven")
    return result, cap_column_by_id, layout_doc


def _flatten_snippet(snippet: str) -> str:
    """One text-channel span as one line: line breaks become spaces, a soft
    hyphen that wrapped a word is dropped with its line break, and whitespace
    runs (incl. U+2002 EN SPACE and friends) collapse. Shared by the caption
    and the table note so the two fields of one table cannot be cleaned two
    different ways."""
    snippet = snippet.replace("\n", " ").strip()
    snippet = re.sub("­\\s+", "", snippet)
    snippet = snippet.replace("­", "")
    return re.sub(r"\s+", " ", snippet)


def _attach_table_notes(
    pdf_bytes: bytes,
    tables: list[Table],
    cap_of_table: dict[int, CaptionMatch],
    captions: list[CaptionMatch],
    rejoined: str,
    layout_doc,
    sbs_column_by_id: dict[int, tuple[int, float, float]],
):
    """Fill ``Table["footnote"]`` for every captioned PDF table whose printed
    note can be located, and return the (possibly newly materialised) layout.

    Until this existed ``footnote`` was the literal ``None`` on every PDF capture
    path, while ``detect._detect_footnote_below`` computed a note for every
    region and nothing read it -- and its text, joined from layout glyphs, has no
    spaces on tight-kerned PDFs. See ``tables.notes`` for why the page layout
    decides where the note is and the text channel supplies its characters.

    Keyed on the CAPTION, not on which capture path won, so a Camelot grid, a
    whitespace grid and a cell-less isolated table get the same answer for the
    same caption. An uncaptioned candidate has no anchor and keeps ``None``.
    """
    todo = [(t, cap_of_table[id(t)]) for t in tables if id(t) in cap_of_table]
    if not todo:
        return layout_doc
    if layout_doc is None:
        try:
            from .extract_layout import extract_pdf_layout
            layout_doc = extract_pdf_layout(pdf_bytes)
            # The pdfplumber pass this step paid for, recorded as the symbol-font
            # scan records its own -- which no longer fires for this document,
            # because the scan below now finds the layout already built.
            record_fallback("table_note_layout_materialized")
        except Exception as exc:
            # Say that we could not look, rather than shipping every note as
            # absent for an unstated reason.
            record_fallback("table_note_not_run", detail=type(exc).__name__)
            return None
    from .tables.detect import _bbox_of_caption_line, _region_for_caption
    from .tables.notes import caption_run_span, locate_table_note

    pages = layout_doc.pages
    offsets = _page_offsets(rejoined)
    line_cache: dict[int, object] = {}

    def line(c: CaptionMatch):
        if id(c) not in line_cache:
            line_cache[id(c)] = (
                _bbox_of_caption_line(pages[c.page - 1], c)
                if 1 <= c.page <= len(pages) else None
            )
        return line_cache[id(c)]

    for t, cap in todo:
        label = cap.label or "?"
        cb = line(cap)
        if cb is None:
            record_fallback("table_note_caption_unlocated", detail=label)
            continue
        page_obj = pages[cap.page - 1]
        col = sbs_column_by_id.get(id(cap))
        if col is not None:
            x_range = (col[1], col[2])
        else:
            x_range = caption_run_span(page_obj, cb, cap.label or "")
            try:
                region = _region_for_caption(layout_doc, cap)
            except Exception as exc:
                record_fallback("table_note_region_exception", detail=type(exc).__name__)
                region = None
            if region is not None and region.geometry_signal != "caption_only":
                # A region reaching ABOVE the caption line may be a table printed
                # above its caption; its note would then be above the caption too,
                # and the first label below the caption would belong to whatever
                # is printed next. Not searched, rather than misattributed. This
                # is deliberately over-cautious: measured 2026-09-25 it fires on 23
                # of 415 corpus captions, mostly Scientific Reports and IEEE tables
                # whose caption IS above them (their region takes in a rule over
                # the caption), and 5 of those carry a note that is therefore not
                # delivered. A refusal, never a wrong note.
                if region.bbox[1] < cb[1] - 5.0:
                    record_fallback("table_note_region_above_caption", detail=label)
                    continue
                x_range = (min(x_range[0], region.bbox[0]), max(x_range[1], region.bbox[2]))
        nxt = [
            b[1] for o in captions
            if o is not cap and o.page == cap.page
            and (b := line(o)) is not None and b[1] > cb[1] + 5.0
        ]
        above = min(nxt) if nxt else None
        lo = offsets[cap.page - 1] if cap.page - 1 < len(offsets) else len(rejoined)
        hi = offsets[cap.page] if cap.page < len(offsets) else len(rejoined)
        note, why = locate_table_note(
            layout_doc, rejoined, page=cap.page, page_text_span=(lo, hi),
            below=cb[1], above=above, x_range=x_range, after_offset=cap.char_end,
        )
        if note is None:
            if why == "channels_disagree":
                record_fallback("table_note_channels_disagree", detail=label)
            elif why == "unlabelled_lead":
                record_fallback("table_note_unlabelled_lead_refused", detail=label)
            continue
        if why == "partial":
            # Only the first rows agree across channels. Delivering them would
            # ship a note cut short with nothing saying so -- measured 2026-09-25,
            # 8 such notes in the 102-paper corpus, e.g. `10.5465/annals.2016.0011`
            # p13, where the text channel dropped the source index "10" before
            # "Balluerka" and the note stopped after its first line. Refused and
            # recorded; the note stays wherever it already was.
            record_fallback(
                "table_note_partial_refused",
                detail=f"{label}:{note.rows}/{note.rows_located}",
            )
            continue
        t["footnote"] = _flatten_snippet(note.text)
        _move_note_rows_to_footnote(t, label)
    return layout_doc


def _no_space(s: str) -> str:
    return re.sub(r"\s+", "", s.replace("­", ""))


def _rows_survive_in(rows: list[str], footnote: str) -> bool:
    """True when every non-space character of ``rows``, in order and
    contiguously, is in ``footnote``. A row-final hyphen may be absent from the
    footnote: a word wrapped at a soft hyphen reaches the grid as ``behav-`` and
    the footnote as ``behaviour``, and it is the only character allowed to
    differ."""
    # NFKC on both sides: the grid spells a ligature out, the note keeps it.
    rows = [r for r in (_no_space(unicodedata.normalize("NFKC", r)) for r in rows) if r]
    f = _no_space(unicodedata.normalize("NFKC", footnote))
    if not rows:
        return False
    first = rows[0][:-1] if rows[0].endswith("-") else rows[0]
    start = f.find(first)
    while start != -1:
        p, ok = start, True
        for r in rows:
            if f.startswith(r, p):
                p += len(r)
            elif r.endswith("-") and f.startswith(r[:-1], p):
                p += len(r) - 1
            else:
                ok = False
                break
        if ok:
            return True
        start = f.find(first, start + 1)
    return False


def _move_note_rows_to_footnote(t: Table, label: str) -> None:
    """Take a table's note OUT OF ITS GRID -- but only where every character of
    it demonstrably survives in ``footnote``.

    Until ``footnote`` was populated, the grid rows were the only place a
    Camelot/whitespace table's note reached a consumer (the v2.4.145 trims were
    changed to keep them for exactly that reason). Once the same text is in
    ``footnote`` they are a second copy, and in the grid they read as data rows.

    DELETE FURNITURE, NEVER DATA: the rows moved are the LAST rows of the grid,
    starting at a row that begins with a note label, and are moved only if
    their text is found verbatim (whitespace aside) in the footnote. Anything
    else -- a cell repair that changed a glyph, a grid that captured more than
    the page note -- keeps the rows where they are and says so.
    """
    from .tables.notes import starts_with_note_label
    cells = t.get("cells") or []
    footnote = t.get("footnote") or ""
    if not footnote:
        return
    if not cells:
        # A cell-less (isolated) table: `raw_text` is its linearised body, and
        # the text channel's note is its last paragraph. Same rule, by line.
        lines = (t.get("raw_text") or "").split("\n")
        start = next((i for i, ln in enumerate(lines) if starts_with_note_label(ln)), None)
        if start is None:
            return
        if start == 0 or not _rows_survive_in(lines[start:], footnote):
            record_fallback("table_note_rows_kept_no_verbatim_copy", detail=label)
            return
        t["raw_text"] = "\n".join(lines[:start]).rstrip()
        record_fallback(
            "table_note_rows_moved_to_footnote", detail=f"{label}:{len(lines) - start}"
        )
        return
    by_row: dict[int, list[Cell]] = {}
    for c in cells:
        by_row.setdefault(c["r"], []).append(c)
    order = sorted(by_row)

    def row_text(r: int, sep: str) -> str:
        return sep.join(
            (c.get("text") or "") for c in sorted(by_row[r], key=lambda c: c["c"])
        ).strip()

    start = next(
        (i for i, r in enumerate(order) if starts_with_note_label(row_text(r, " "))), None
    )
    if start is None:
        return
    if start == 0:
        # The whole grid would go; a grid that is only a note is not ours to empty.
        record_fallback("table_note_rows_kept_no_verbatim_copy", detail=label)
        return
    moved = order[start:]
    if not _rows_survive_in([row_text(r, "") for r in moved], footnote):
        record_fallback("table_note_rows_kept_no_verbatim_copy", detail=label)
        return
    gone = set(moved)
    kept = [c for c in cells if c["r"] not in gone]
    t["cells"] = kept
    n_rows = max(c["r"] for c in kept) + 1
    t["n_rows"] = n_rows
    t["html"] = cells_to_html(kept)
    if (t.get("raw_text") or "").strip():
        # Camelot's raw_text is the grid's rows; keep it the grid's rows.
        t["raw_text"] = "\n".join(
            txt for r in order[:start] if (txt := row_text(r, " "))
        )
    if t.get("accuracy") is not None:
        from .tables.camelot_extract import capture_quality
        t["confidence"], t["whitespace"] = capture_quality(
            t["accuracy"], len(kept), n_rows, t.get("n_cols")
        )
    record_fallback("table_note_rows_moved_to_footnote", detail=f"{label}:{len(moved)}")


# A layout-channel caption-column line that signals the caption text has ENDED
# and table/body content has begun: an APA condition/stimulus block opener
# (``[Introduction]:``), a "Note"/"Source" footnote label, a bullet/dash list
# marker, or a line that is just a number/short data token. The caption is the
# label line + its (wrapped) title; everything at/after such a line is cells.
_COLUMN_CAPTION_STOP_RE = re.compile(
    r"^\s*(?:\[|•|·|●|○|–|—|-\s|Note[s.:]|Source[s.:]|\d+\s*$)",
    re.IGNORECASE,
)

# Internal x-gap (pt) within a single column's row that signals two side-by-side
# CELLS (a grid row: ``Design facet`` … ``Replication study``) rather than one
# continuous caption-title line. A flowing title's inter-word gaps are a few pt;
# an intra-column cell gap is much wider.
_COLUMN_CELL_GAP_PT: float = 18.0


def _row_has_wide_internal_gap(col_chars: list[dict]) -> bool:
    """True if this column-restricted row splits into ≥2 cells — a grid row, not
    a continuous caption-title line. Detects a single inter-glyph gap wider than
    :data:`_COLUMN_CELL_GAP_PT` between consecutive chars (sorted by x)."""
    prev_x1 = None
    for c in col_chars:
        x0 = float(c.get("x0", 0.0))
        if prev_x1 is not None and x0 - prev_x1 > _COLUMN_CELL_GAP_PT:
            return True
        prev_x1 = max(prev_x1, float(c.get("x1", 0.0))) if prev_x1 is not None else float(c.get("x1", 0.0))
    return False


def _column_lines(page_obj, col_x0: float, col_x1: float) -> list[tuple[float, list[dict]]]:
    """The printed lines of one column, as ``(top, chars)`` sorted top-down.

    A char belongs to the column when its x-midpoint lies in ``[col_x0, col_x1)``.
    Chars are grouped into a line by VERTICAL OVERLAP, not by ``round(top)``: a
    glyph from a different font sits a point or two off its line's top, and
    rounding filed it as a line of its own. Observed on
    10.1016/j.evolhumbehav.2016.06.001 p4: the caption's ``α`` (a symbol-font
    subset) has top 63.2 against its line's 64.6, so Table 1's caption was
    rebuilt as ``Table 1 α Summary of ... Cronbach's for ...`` and the header
    row's ``α`` (top 86.4 against 87.7) was read as one more caption line.

    A char joins the current line when the vertical overlap is at least half
    the SMALLER of the char's height and the line's extent -- so a raised
    superscript that opened the line still admits the full-size glyphs of its
    own line (review 2026-09-28: a 6.5 pt superscript 2 pt above a 10 pt line
    overlaps it by 4.5 pt, under half the 10 pt glyph). Consecutive printed
    lines do not overlap at all under ordinary leading, so they cannot chain.
    """
    chars = [
        c for c in (page_obj.chars or ())
        if col_x0 <= (float(c.get("x0", 0.0)) + float(c.get("x1", 0.0))) / 2.0 < col_x1
    ]
    chars.sort(key=lambda c: float(c.get("top", 0.0)))
    lines: list[list] = []  # [top, bottom, chars]
    for c in chars:
        top = float(c.get("top", 0.0))
        bottom = float(c.get("bottom", top))
        height = max(bottom - top, 0.1)
        if lines:
            cur = lines[-1]
            overlap = min(bottom, cur[1]) - max(top, cur[0])
            if overlap >= 0.5 * min(height, cur[1] - cur[0]):
                cur[1] = max(cur[1], bottom)
                cur[2].append(c)
                continue
        lines.append([top, bottom, [c]])
    return [(ln[0], sorted(ln[2], key=lambda c: float(c.get("x0", 0.0)))) for ln in lines]


def _caption_text_from_column(
    layout_doc,
    cap: CaptionMatch,
    *,
    page: int,
    col_x0: float,
    col_x1: float,
    max_lines: int = 6,
) -> Optional[str]:
    """Rebuild a side-by-side caption's text from its OWN column's layout chars.

    The text channel interleaves side-by-side captions across the gutter; this
    reads the caption directly from the layout channel, taking only the chars
    whose x-midpoint falls inside ``[col_x0, col_x1)`` on rows from the caption's
    label line downward, so the result is exactly the caption's own column. Walk
    stops at the first blank band or :data:`_COLUMN_CAPTION_STOP_RE` body/cell
    line, or after ``max_lines`` rows. Returns ``None`` on any failure so the
    caller falls back to :func:`_extract_caption_text`.
    """
    try:
        from .tables.detect import _bbox_of_caption_line
        from .extract_layout import _join_chars_with_spaces
        pages = getattr(layout_doc, "pages", None) or ()
        if not (1 <= page <= len(pages)):
            return None
        page_obj = pages[page - 1]
        cb = _bbox_of_caption_line(page_obj, cap)
        if cb is None:
            return None
        ctop = cb[1]
        out_lines: list[str] = []
        prev_bottom: float | None = None
        line_height = 0.0
        min_gap: float | None = None
        for top_key, col_chars in _column_lines(page_obj, col_x0, col_x1):
            bottom = max(float(c.get("bottom", top_key)) for c in col_chars)
            # Skip lines ABOVE the caption by their vertical CENTRE: a raised
            # glyph (superscript marker, symbol-font subset) pulls a line's top
            # above the caption line's own top, and a top test would drop the
            # caption's first line (review 2026-09-28).
            if (top_key + bottom) / 2.0 < ctop:
                continue
            line = _join_chars_with_spaces(col_chars).strip()
            if not line:
                if out_lines:
                    break  # blank band after caption content → caption ends
                continue
            # A BLANK BAND ends the caption: a vertical gap of more than 60% of
            # a line's height between this line and the last one. `_column_lines`
            # yields only lines that have chars in THIS column, so the band must
            # be measured -- the earlier round(top) keys saw it only when the
            # OTHER page column happened to print a line inside it. Without this,
            # 10.48550/arxiv.2410.21901 Table 2 absorbed its header row
            # (``Class Class Class Class``, 12.5 pt below the title's last line).
            # The band is judged against the caption's OWN spacing, so a
            # double-spaced caption (author manuscripts: gaps of ~1 line height)
            # is not cut after its first line: a gap ends the caption when it
            # exceeds 1.2 line heights (the tallest line seen) AND 1.5x the
            # smallest gap already inside the caption.
            line_height = max(line_height, bottom - top_key)
            gap = top_key - prev_bottom if prev_bottom is not None else None
            # Except after a label printed ALONE on its line: `Table 3`, a gap,
            # then the title (10.15626/mp.2022.3108 p7) is one caption.
            label_only = _accumulated_is_label_only(" ".join(out_lines))
            if (
                out_lines and gap is not None and not label_only
                and gap > 1.2 * line_height
                and (min_gap is None or gap > 1.5 * max(min_gap, 0.0))
            ):
                break
            if gap is not None and out_lines and not label_only:
                min_gap = gap if min_gap is None else min(min_gap, gap)
            prev_bottom = bottom
            if out_lines and _COLUMN_CAPTION_STOP_RE.match(line):
                break  # body / cell content begins
            # A caption title line is continuous text; a GRID row splits the
            # column into ≥2 cells with a wide internal gap (``Design facet`` …
            # ``Replication study``). Stop before the first such row so the
            # caption doesn't absorb the table header (this caption's label was
            # located one row above the grid, so its real title sits between).
            if out_lines and _row_has_wide_internal_gap(col_chars):
                break
            out_lines.append(line)
            if len(out_lines) >= max_lines:
                break
        if not out_lines:
            return None
        # A line ending in a hyphen after a letter, followed by a line opening
        # with a letter, joins WITHOUT a space and KEEPS the hyphen -- the
        # library's H1 convention (``normalize._fix_hyphenated_line_breaks``):
        # ``self-`` + ``harm`` is ``self-harm``, never ``self- harm``.
        joined = out_lines[0]
        for nxt in out_lines[1:]:
            if re.search(r"[A-Za-z]-$", joined) and nxt[:1].isalpha():
                joined += nxt
            else:
                joined += " " + nxt
        snippet = re.sub(r"\s+", " ", joined).strip()
        # Same caption cleanup as _extract_caption_text: drop soft-hyphen wrap
        # artifacts, strip leading orphan punctuation, ensure the label prefix.
        snippet = re.sub("­\\s+", "", snippet)
        snippet = snippet.replace("­", "")
        snippet = re.sub(r"^[\s.:\-—–]+", "", snippet)
        if cap.label and not snippet.startswith(cap.label):
            snippet = f"{cap.label}. {snippet}".strip()
        # Guard: a real reconstruction carries description text beyond the bare
        # label. If only the label survived (column clip too aggressive), signal
        # failure so the text-channel fallback runs.
        if len(snippet) <= len(cap.label) + 2:
            return None
        return snippet
    except Exception as exc:
        record_fallback("caption_column_rebuild_exception", detail=type(exc).__name__)
        return None


# A column body never extends past this many points below the caption — a single
# table's content on one page. Bounds the walk so it can't run to the page foot.
_COLUMN_BODY_MAX_HEIGHT_PT: float = 640.0


def _column_body_text(
    layout_doc,
    cap: CaptionMatch,
    *,
    page: int,
    col_x0: float,
    col_x1: float,
) -> Optional[str]:
    """Rebuild a side-by-side ISOLATED table's body from its OWN column's chars.

    The text-channel ``_extract_table_body_text`` walk crosses the gutter and
    interleaves the two side-by-side tables' content (chandrashekar Table 3's body
    came out as Table 4's entire LeBel grid followed by Table 3's stimuli). This
    reads the body straight from the layout channel, taking only chars within
    ``[col_x0, col_x1)`` on rows BELOW the caption line, so the body is exactly
    this column's content. Line structure is preserved (the isolated ``raw_text``
    is line-based). Returns ``None`` on failure so the caller keeps the text-
    channel body.
    """
    try:
        from .tables.detect import _bbox_of_caption_line
        from .extract_layout import _join_chars_with_spaces
        pages = getattr(layout_doc, "pages", None) or ()
        if not (1 <= page <= len(pages)):
            return None
        page_obj = pages[page - 1]
        cb = _bbox_of_caption_line(page_obj, cap)
        if cb is None:
            return None
        # Body starts below the caption line. ``cb`` is the (mis-located, possibly
        # one-row-down) caption row; start a little below its bottom so the
        # caption's own wrapped lines are not re-included as body.
        cap_bottom = cb[3]
        out_lines: list[str] = []
        for top_key, col_chars in _column_lines(page_obj, col_x0, col_x1):
            if top_key <= cap_bottom + 1.0:
                continue
            if top_key > cap_bottom + _COLUMN_BODY_MAX_HEIGHT_PT:
                break
            line = _join_chars_with_spaces(col_chars).strip()
            if not line:
                continue
            # The next numbered section starts below the table: stop there
            # (10.1016/j.evolhumbehav.2016.06.001 p4 Table 2 ran on into
            # "2.2.5. Self-Harm", "3. Results", "3.1. ...").
            if len(line) < 80 and _MULTILEVEL_SECTION_HEADING_RE.match(line):
                break
            out_lines.append(line)
        # End at the table note, the table's last element, as the text-channel
        # body does (same table's p6 Table 5 ran past its note into 3.2.3/3.2.4).
        out_lines = _cut_after_note_paragraph(out_lines)
        if not out_lines:
            return None
        # Same soft-hyphen rejoin the text-channel body applies.
        body = "\n".join(out_lines)
        body = re.sub("­\\s+", "", body)
        body = body.replace("­", "")
        body = re.sub(r"[ \t]+", " ", body)
        return body.strip() or None
    except Exception as exc:
        record_fallback("column_body_rebuild_exception", detail=type(exc).__name__)
        return None


def _grid_n_cols(t) -> int:
    return max((int(c.get("c", 0)) + int(c.get("colspan", 1) or 1) for c in (t.get("cells") or ())), default=0)


def _real_bbox(t):
    try:
        x0, y0, x1, y1 = (float(v) for v in (t.get("bbox") or ()))
    except (TypeError, ValueError):
        return None
    return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None


def _continuation_link(ct, prev_page_grids, same_page_grids, page_text):
    """``(parent_label, printed_head_or_None)`` when an uncaptioned grid continues
    the table that ends the previous page, else None.

    A table that runs over a page break reaches the next page with no caption.
    The link needs ALL of: the previous page's LOWEST grid carries a label; this
    grid is the TOPMOST on its page; both have the same number of columns; and
    they span the same horizontal extent (left edges within 10 pt, horizontal
    overlap at least 85% of the wider span). A continuation head the page prints
    on a line of its own ("Table 1. (continued)") is returned as the second item
    when it names the same table; a head naming a DIFFERENT table refuses the
    link. Camelot bboxes are PDF coordinates (y grows upward).
    """
    page = ct.get("page") or 0
    cb = _real_bbox(ct)
    n_cols = _grid_n_cols(ct)
    if cb is None or n_cols < 2:
        return None
    prev = [(b, t) for t in prev_page_grids if (t.get("page") or 0) == page - 1 and (b := _real_bbox(t))]
    if not prev:
        return None
    lowest_b, parent = min(prev, key=lambda bt: bt[0][1])
    label = parent.get("label")
    if not label or _grid_n_cols(parent) != n_cols:
        return None
    for t in same_page_grids:
        b = _real_bbox(t)
        if t is not ct and b is not None and (t.get("page") or 0) == page and b[3] > cb[3]:
            return None  # another grid sits above it
    if abs(cb[0] - lowest_b[0]) > 10.0:
        return None
    overlap = min(cb[2], lowest_b[2]) - max(cb[0], lowest_b[0])
    wider = max(cb[2] - cb[0], lowest_b[2] - lowest_b[0])
    if wider <= 0 or overlap / wider < 0.85:
        return None
    heads = printed_continuation_heads(page_text or "")
    if heads and label not in heads:
        return None
    return label, heads.get(label)


def _same_x_extent(a, b) -> bool:
    """Left edges within 10 pt and horizontal overlap >= 85% of the wider span --
    the column-extent test `_continuation_link` applies to a table's next page."""
    if abs(a[0] - b[0]) > 10.0:
        return False
    wider = max(a[2], b[2]) - min(a[0], b[0])
    return wider > 0 and (min(a[2], b[2]) - max(a[0], b[0])) / wider >= 0.85


def _printed_head_link(ct, same_page_grids, page_text, earlier_tables):
    """``(label, printed_head)`` when the page prints ONE "Table N (continued)"
    head, Table N appeared on an earlier page with the same column extent, and ``ct`` is the topmost grid
    on the page; else None.

    The page names the table, so the previous page's grid geometry is not
    needed (``_continuation_link`` requires it, and refused
    10.1017/s0007123424000024 p11, whose "Table 1. (Continued.)" follows two
    pages of the same table that themselves could not be linked). Measured on
    the 125-paper manifest: 7 of 29 head pages gained their label, none changed
    to a wrong one. 10.1177/1948550620948973 p8 stays unlabelled: its only kept
    grid is a 3-row fragment under a dropped page-high grid (logged 2026-11-11).
    """
    heads = printed_continuation_heads(page_text or "")
    if len(heads) != 1:
        return None
    label, head = next(iter(heads.items()))
    cb = _real_bbox(ct)
    if cb is None:
        return None
    # The grid must span Table N's own columns on an earlier page: a page that
    # prints "Table 1. (Continued)." can hold a different object as its topmost
    # grid (10.1017/jdm.2023.48 p6, a stimulus box narrower than Table 1;
    # consult 2026-11-11, Sonnet).
    earlier = [b for b in (_real_bbox(t) for t in earlier_tables if t.get("label") == label)
               if b is not None]
    if not any(_same_x_extent(cb, b) for b in earlier):
        return None
    for t in same_page_grids:
        b = _real_bbox(t)
        if t is not ct and b is not None and b[3] > cb[3]:
            return None  # another grid sits above it
    return label, head


_GRID_COPY_MIN_SHARED = 4
_DECIMAL_TOKEN_RE = re.compile(r"(?<![\d.])-?\d*\.\d+(?![\d.])")


def _decimal_tokens(t: dict) -> set[str]:
    return {m.group(0).lstrip("0") or "0" for c in t.get("cells") or ()
            for m in _DECIMAL_TOKEN_RE.finditer((c.get("text") or "").replace("−", "-"))}


def _grid_reads_across_own_caption(t: dict) -> bool:
    """The grid holds a cell that is its own "Table N" label, below a row that
    already holds a decimal value: it was read from the band above its caption."""
    key = re.sub(r"\W+", "", (t.get("label") or "").lower())
    if not key:
        return False
    first_value_row = min((c.get("r", 0) for c in t.get("cells") or ()
                           if _DECIMAL_TOKEN_RE.search(c.get("text") or "")), default=None)
    def _is_own_label(text: str) -> bool:
        k = re.sub(r"\W+", "", text.lower())
        return k.startswith(key) and not k[len(key):][:1].isdigit()  # not "Table 10"

    return first_value_row is not None and any(
        _is_own_label(c.get("text") or "") and c.get("r", 0) > first_value_row
        for c in t.get("cells") or ())


def _shared_rows_hold_nothing_else(owner: dict, shared: set) -> bool:
    """Every row of `owner` that holds a shared value holds only shared values:
    the copy took whole rows of the owner (one table stacked under the other).
    When those rows also carry values of their own, the owner's grid ran
    sideways across two tables printed side by side, and the shared values
    belong to the smaller grid (10.5334/irsp.946 p5, Tables 2 and 3)."""
    rows: dict = {}
    for c in owner.get("cells") or ():
        rows.setdefault(c.get("r", 0), set()).update(_decimal_tokens({"cells": [c]}))
    touched = [toks for toks in rows.values() if toks & shared]
    return bool(touched) and all(toks <= shared for toks in touched)


def _drop_grids_copied_from_a_neighbour(tables: list, rebuild=None) -> None:
    """One printed value belongs to one table. A captioned grid that was read
    across its own caption line (its "Table N" label is a row under its data)
    and whose decimal values are mostly another captioned table's on the same
    page -- a larger share of its values than of the other's -- is a copy of
    the neighbour's rows: its content is cleared and labelled, never published
    under the wrong label.

    10.15626/mp.2022.3108 p10: Table 10's caption is printed above its table,
    but its grid was read from the band ABOVE the caption -- the lower rows of
    Table 9 ("3.29 [1.28, 8.45]", "0.66 [0.47, 0.94]", ...) with "Table 10" as
    its last row -- and published as Table 10, whose printed Yes/No grid was
    not recovered. The values stay where they belong, in Table 9.

    The copied grid is the only thing removed: `rebuild(t)` returns the
    table's own text read from under its caption (the same text a caption with
    no grid gets), and that text is kept. Only when it is empty is the table
    left with no content (10.15626/mp.2022.3108 Table 10 keeps its printed
    "Signal / Directionality" rows as text).
    """
    vals = {id(t): _decimal_tokens(t) for t in tables if t.get("label") and t.get("cells")}
    for t in tables:
        mine = vals.get(id(t))
        if not mine or not _grid_reads_across_own_caption(t):
            continue
        for o in tables:
            theirs = vals.get(id(o))
            if o is t or not theirs or (o.get("page") or 0) != (t.get("page") or 0):
                continue
            shared = len(mine & theirs)
            if (shared >= _GRID_COPY_MIN_SHARED and 2 * shared >= len(mine)
                    and shared / len(mine) > shared / len(theirs)
                    and _shared_rows_hold_nothing_else(o, mine & theirs)):
                record_fallback("table_grid_copies_a_neighbour",
                                detail=f"{t.get('label')}<-{o.get('label')}")
                own = rebuild(t) if rebuild is not None else None
                own_text = ((own or {}).get("raw_text") or "").strip()
                # The rebuilt text must not carry the copied values either: a
                # text read that crosses into the neighbour (side by side, or a
                # caption printed under its table) would ship them again.
                if own_text and _decimal_tokens({"cells": [{"text": own_text}]}) & mine & theirs:
                    record_fallback("table_own_text_carries_neighbour_values",
                                    detail=f"{t.get('label')}<-{o.get('label')}")
                    own_text = ""
                t.update({
                    "cells": [], "n_rows": None, "n_cols": None, "header_rows": None,
                    "html": None, "raw_text": "", "cell_geometry": "no_cells",
                    "content_status": f"{CONTENT_NOT_CAPTURED}:grid_copies_another_table",
                })
                if own_text:
                    t["raw_text"] = own["raw_text"]
                    t["content_status"] = own.get("content_status") or "raw_text"
                vals[id(t)] = []
                break


def _bbox_overlap_fraction(a, b) -> float:
    """Overlap area as a fraction of the SMALLER box; 0.0 when either is unusable.

    Used to decide whether an uncaptioned Camelot grid is a duplicate of a
    table already kept (a copy survives) or genuinely extra content.
    """
    try:
        ax0, ay0, ax1, ay1 = (float(v) for v in a)
        bx0, by0, bx1, by1 = (float(v) for v in b)
    except (TypeError, ValueError):
        return 0.0
    w = min(ax1, bx1) - max(ax0, bx0)
    h = min(ay1, by1) - max(ay0, by0)
    if w <= 0 or h <= 0:
        return 0.0
    smaller = min((ax1 - ax0) * (ay1 - ay0), (bx1 - bx0) * (by1 - by0))
    return (w * h) / smaller if smaller > 0 else 0.0


# ---- An uncaptioned "grid" that is the page's own running text ----
#
# Camelot's stream flavor will call any region with aligned whitespace a grid,
# including a two-column page of prose. Kept as an uncaptioned candidate, such
# a grid re-emits the page's text a second time, OUTSIDE the text channel -- and
# therefore outside every furniture and metadata filter the body gets. Found by
# the canary on 10.1177/01461672251327169 p1: candidate u1 was the "Received
# ...; revision accepted ..." history line (which the body strips as metadata)
# plus the Introduction's opening sentence (which the body already carries).
#
# A candidate is dropped as a duplicate ONLY when a copy demonstrably survives
# and nothing in it can be data:
#   1. no cell carries a statistic (`render._carries_statistical_content`, the
#      shared guard every content-removing step consults -- one definition --
#      asked with DOIs/URLs blanked, see `_cell_carries_statistic`);
#   2. EVERY line of every cell is found, as a contiguous word run, in the
#      text channel's copy of the SAME page; and
#   3. most of its words sit on lines of >= _RUNNING_TEXT_MIN_WORDS words, so
#      the match is evidence of running text, not of a few short labels that
#      would match any page that mentions them.
# Condition 1 is not optional: pdftotext linearizes REAL tables into the text
# channel too, so condition 2 alone fires on genuine statistical grids (measured
# 2026-09-25: the "Outcome / beta (95% CI)" grid on 10.1001/jamanetworkopen.2023.16111
# p7 is present word for word). Condition 3 keeps short-label grids -- flowchart boxes, a
# two-word header -- where "the words occur on the page" proves nothing.
#
# Unit of comparison: each LINE of each CELL, never a row. Camelot merges a
# heading from one column with a prose line from the next into one row, and a
# row read across its cells is a word sequence that exists nowhere on the page.
# A line ending in a hyphen may match a rejoined word ("indepen-" ->
# "independent"), and a line's first word may be the tail of one ("ory" ->
# "theory"), because the text channel rejoins hyphenated line breaks.
#
# What the dedupe does NOT decide: whether the surviving text is kept. The text
# channel's own filters make that call exactly as they do for the body -- so the
# history line above is stripped as metadata, and the Introduction sentence stays.
_RUNNING_TEXT_MIN_WORDS = 5
# A DOI or URL is an identifier, not a quantity -- but `10.1177/01461672251327169`
# reads to the statistics guard as a number, and on the masthead grid above it
# vetoed the dedupe of a title block. DOI syntax is fixed ("10." + registrant
# digits + "/"), so it is blanked BEFORE the shared guard is asked; the guard
# itself is not changed, and every other character of the cell is still checked.
_DOI_OR_URL_RE = re.compile(r"(?:https?://|www\.)\S+|\b10\.\d{4,9}/\S+", re.IGNORECASE)
_RUNNING_TEXT_WORD_RE = re.compile(r"[a-z0-9]+")


def _cell_carries_statistic(text: str) -> bool:
    """`render._carries_statistical_content`, with DOIs and URLs blanked first."""
    # Lazy import: render imports this module at load time.
    from .render import _carries_statistical_content

    return _carries_statistical_content(_DOI_OR_URL_RE.sub(" ", text))


def _fold(text: str) -> str:
    """Lowercase with compatibility forms folded (NFKC). The text channel keeps
    a ligature glyph (U+FB01 `fi`, U+FB00 `ff`) where Camelot's pdfminer spells
    it out, so a prose grid's lines were never found on their own page and the
    copy went out as an uncaptioned candidate (10.1017/s1930297500003193 p6;
    measured 2026-11-13)."""
    return unicodedata.normalize("NFKC", text).lower()


def _page_word_strings(raw_text: str) -> list[str]:
    """One space-delimited lowercase word string per page (form-feed split)."""
    return [
        " " + " ".join(_RUNNING_TEXT_WORD_RE.findall(_fold(page))) + " "
        for page in raw_text.split("\f")
    ]


def _line_found_in_page(line: str, page_words: str) -> bool:
    words = _RUNNING_TEXT_WORD_RE.findall(_fold(line))
    if not words:
        return True  # nothing to lose: punctuation or symbols only
    body = re.escape(" ".join(words))
    tail = r"[a-z0-9]*" if line.rstrip().endswith(("-", "\u00ad")) else ""
    if len(words) >= _RUNNING_TEXT_MIN_WORDS:
        return re.search(r" [a-z0-9]*" + body + tail + " ", page_words) is not None
    return re.search(" " + body + tail + " ", page_words) is not None


# ---- Numbers that are page furniture, not data (2026-10-23) ----
#
# The statistics veto (condition 1 above) reads ANY number as possible data, so a
# grid that is a running head plus a body line ("442 | Mortensen et al.") or a
# figure's axis scale ("4.3 4.2 ... 3.3" + the axis title) was kept although every
# line of it is on the page (10.1177/0956797610361706 p3, p4, p7). Two shapes are
# set aside before the veto and the word count -- nothing else changes:
#   FOLIO  the ONE cell of the grid that is a bare ASCII integer, sits in the
#          grid's first or last row, AND is a whole line among the first or last
#          three non-blank lines of the page's own text: the page number. Two
#          such cells, or one inside the grid, are counts (review 2026-10-24).
#   AXIS   >= 4 cells of one column, each one bare number, most (>= 4, >= half)
#          standing ALONE in their row, with one constant step in row order that DEcreases down the
#          page: a y-axis scale, not measurements (measured values are not
#          evenly spaced; three values are too few to tell; a rising run is a
#          table's item numbering; a number with its label beside it -- a year,
#          a Likert key -- is data).
_BARE_NUMBER_RE = re.compile(r"[-\u2212]?\d+(?:\.\d+)?")
_AXIS_MIN_TICKS = 4


def _folio_cells(cells: list, page_text: Optional[str]) -> set[int]:
    if not page_text:
        return set()
    edge = [ln.strip() for ln in page_text.splitlines() if ln.strip()]
    edge = set(edge[:3] + edge[-3:])
    rows = [c.get("r", 0) for c in cells if (c.get("text") or "").strip()]
    if not rows:
        return set()
    outer = {min(rows), max(rows)}
    digits = [i for i, c in enumerate(cells)
              if re.fullmatch(r"[0-9]{1,4}", (c.get("text") or "").strip())]
    hits = [i for i in digits
            if cells[i].get("r", 0) in outer and (cells[i].get("text") or "").strip() in edge]
    return set(hits) if len(hits) == 1 else set()


def _axis_scale_cells(cells: list) -> set[int]:
    by_col: dict[int, list[tuple[int, int, float]]] = {}
    for i, c in enumerate(cells):
        t = (c.get("text") or "").strip()
        if _BARE_NUMBER_RE.fullmatch(t):
            by_col.setdefault(c.get("c", 0), []).append((c.get("r", 0), i, float(t.replace("\u2212", "-"))))
    filled_per_row: dict[int, int] = {}
    for c in cells:
        if (c.get("text") or "").strip():
            filled_per_row[c.get("r", 0)] = filled_per_row.get(c.get("r", 0), 0) + 1
    out: set[int] = set()
    for vals in by_col.values():
        alone = [v for v in vals if filled_per_row.get(v[0], 0) == 1]
        # the axis title may share one tick's row (10.1177/0956797610361706 p4)
        if len(alone) < _AXIS_MIN_TICKS or len(alone) * 2 < len(vals):
            continue
        vals.sort()
        steps = {round(b[2] - a[2], 6) for a, b in zip(vals, vals[1:])}
        # a y-axis DEcreases down the page; a rising run is a table's item
        # numbers (10.1098/rsos.250979 p14: problems 18, 19, 20, ...)
        if len(steps) == 1 and next(iter(steps)) < 0:
            out.update(i for _, i, _ in vals)
    return out


def _candidate_is_page_running_text(
    table: Table, page_words: Optional[str], page_text: Optional[str] = None,
) -> bool:
    """True when an uncaptioned grid is demonstrably a copy of its page's text.

    See the block comment above for the three conditions and why each exists.
    ``page_words`` is ``None`` when the page cannot be located in the text
    channel -- then no copy is demonstrated, and the candidate is kept.
    ``page_text`` (the page's raw text) lets a folio cell be recognised; an
    axis-scale column needs nothing but the grid.
    """
    if not page_words:
        return False
    cells = table.get("cells") or []
    furniture = _folio_cells(cells, page_text) | _axis_scale_cells(cells)
    lines: list[str] = []
    for i, c in enumerate(cells):
        text = (c.get("text") or "").strip()
        if not text or i in furniture:
            continue
        if _cell_carries_statistic(text):
            return False
        lines.extend(ln for ln in text.split("\n") if ln.strip())
    if not lines:
        return False
    total = long_words = 0
    for ln in lines:
        n = len(_RUNNING_TEXT_WORD_RE.findall(_fold(ln)))
        total += n
        if n >= _RUNNING_TEXT_MIN_WORDS:
            long_words += n
        if not _line_found_in_page(ln, page_words):
            return False
    return total > 0 and long_words * 2 >= total


# ---- An uncaptioned "grid" that is the article's front-matter masthead ----
#
# The same page-1 region can come back from Camelot as a different grid from run
# to run. On 10.1177/01461672251327169 one run gives the prose grid handled
# above; another gives the title block: journal name, title lines, "1 -19",
# "(c) 2025 by the Society for Personality", "and Social Psychology, Inc",
# "Article reuse guidelines", a DOI glued to a URL. Two of its lines are glued
# across a line break, so no line-by-line match against the page can succeed --
# yet it is exactly the masthead the body strips by design
# (`render._strip_frontmatter_masthead_block`).
#
# So the candidate is judged by the body's OWN test, not a new one: a PAGE-1
# grid is the masthead when at least 2 of its lines are masthead hard markers
# (`render._looks_like_masthead_hard_marker`, the body's threshold too), and no
# cell carries a statistic. Both gates are needed, and measured: over the census
# of 341 candidates the marker test fires on >= 2 lines of 15 grids, 14 of them
# real tables whose age or year ranges ("55-59", "2003-2005") read as page
# ranges -- all carrying statistics -- and 1 a figure's "(c)" panel labels on
# page 15. With the page-1 gate and the statistics veto (DOIs blanked) it fires
# on 1 of the 341, the title block of 10.1177/00031224241253268 p1, plus the
# title block above -- both mastheads the body strips.
def _candidate_is_page_masthead(table: Table, page: int) -> bool:
    if page != 1:
        return False
    # Lazy import: render imports this module at load time.
    from .render import _looks_like_masthead_hard_marker

    markers = 0
    for c in table.get("cells") or []:
        text = (c.get("text") or "").strip()
        if not text:
            continue
        if _cell_carries_statistic(text):
            return False
        markers += sum(
            1 for ln in text.split("\n") if ln.strip() and _looks_like_masthead_hard_marker(ln)
        )
    return markers >= 2


_COVERAGE_TOKEN_RE = re.compile(r"[a-z]{2,}|\d+(?:\.\d+)?")
# The printed table must be at least this many tokens before a grid is judged
# against it, and the grid must carry less than this share of them.
_PARTIAL_GRID_MIN_BODY_TOKENS = 40
_PARTIAL_GRID_MAX_SHARE = 0.25


def _grid_words_covered_by_text(td: Table, text: str) -> float:
    """Share of a grid's word and number tokens (as a multiset) found in ``text``;
    0.0 for a grid with no tokens."""
    grid = _COVERAGE_TOKEN_RE.findall(
        _fold(" ".join((c.get("text") or "") for c in (td.get("cells") or ()))))
    if not grid:
        return 0.0
    remaining: dict[str, int] = {}
    for tok in _COVERAGE_TOKEN_RE.findall(_fold(text or "")):
        remaining[tok] = remaining.get(tok, 0) + 1
    hit = 0
    for tok in grid:
        if remaining.get(tok, 0) > 0:
            remaining[tok] -= 1
            hit += 1
    return hit / len(grid)


def _looks_like_wrapped_prose(line: str) -> bool:
    """A line of running text: long, several words, mostly lowercase words."""
    s = line.strip()
    words = s.split()
    if len(s) < 35 or len(words) < 5:
        return False
    lower = sum(1 for w in words if w[:1].islower() and any(ch.isalpha() for ch in w))
    return lower >= 0.6 * len(words)


def _printed_table_lines(body_text: str) -> str:
    """The text-channel body cut to the table's own rows, for the completeness test.

    The text body of a table on a two-column page runs on into the body prose
    beside or below it (10.1177/19485506211056761 p2 Table 1: four rows, then
    "efficient--than weighing the pros and cons ..."), which would make a
    complete grid look partial. Stop at the table note and at the first two
    consecutive lines of wrapped prose.
    """
    lines = (body_text or "").split("\n")
    kept: list[str] = []
    for i, ln in enumerate(lines):
        if _TABLE_NOTE_LINE_RE.match(ln):
            break
        if _looks_like_wrapped_prose(ln) and i + 1 < len(lines) and _looks_like_wrapped_prose(lines[i + 1]):
            break
        kept.append(ln)
    return "\n".join(kept)


def _grid_covers_little_of_printed_table(td: Table, body_text: str, *, own_grid: bool = True) -> bool:
    """True when a candidate grid holds only a small part of its printed table.

    The completeness test (logged 2026-10-06): the words and numbers the grid carries,
    against those the text channel reads between the caption and the table's
    end (``_extract_table_body_text``). 10.15626/mp.2022.3108 p10 Table 10: a
    lattice pass gridded only its 2-row header (about 12 tokens) while the
    page prints six predictor rows under it (about 140 tokens), and the grid
    was delivered as the complete table in place of that text.

    Only a gross shortfall fires: the body must be substantial and the grid
    must carry under a quarter of its tokens (as a multiset). The caller only
    SETS THE GRID ASIDE -- the fallback below supplies the table from the text
    channel, and the grid is put back if that fallback produces nothing.
    """
    body = _COVERAGE_TOKEN_RE.findall(_fold(_printed_table_lines(body_text)))
    if len(body) < _PARTIAL_GRID_MIN_BODY_TOKENS:
        return False
    grid_text = " ".join((c.get("text") or "") for c in (td.get("cells") or ()))
    grid = _COVERAGE_TOKEN_RE.findall(_fold(grid_text))
    remaining: dict[str, int] = {}
    for tok in grid:
        remaining[tok] = remaining.get(tok, 0) + 1
    covered = 0
    for tok in body:
        if remaining.get(tok):
            remaining[tok] -= 1
            covered += 1
    if covered >= _PARTIAL_GRID_MAX_SHARE * len(body):
        return False
    # Never trade numbers away. A grid whose cells fuse several values
    # ("1.79 0.69" read as one token run) matches few body tokens one-for-one yet
    # carries every value; the text fallback of a full-width table on a
    # two-column page can hold only a few of its columns (10.1109/access.2024.3421281
    # p12 Table 4: grid 88 numbers, text body 42). Not for a grid that belongs to
    # the caption ABOVE it (``own_grid=False``): its numbers are that table's and
    # ship there (10.1016/j.jesp.2021.104154 p14, Table 12's grid).
    if not own_grid:
        return True
    return _count_numbers(grid_text) <= _count_numbers(_printed_table_lines(body_text))


_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?|\.\d+")


def _count_numbers(text: str) -> int:
    return len(_NUMBER_RE.findall(text or ""))


def _caption_gap_above_table(layout_doc, camelot_table: Table, cap: CaptionMatch) -> float | None:
    """Points between the bottom of ``cap``'s line and the top of the grid, or None.

    Camelot boxes are bottom-up PDF coordinates, the layout channel's are top-down;
    a caption sits ABOVE its table, so the gap is positive for the caption a grid
    belongs to and negative for one printed below it. None when either position
    cannot be read (no layout channel, caption line not located)."""
    try:
        page_obj = layout_doc.pages[cap.page - 1]
        cap_box = _bbox_of_caption_line(page_obj, cap)
        bbox = camelot_table.get("bbox")
        if cap_box is None or not bbox or not any(bbox):
            return None
        grid_top = float(page_obj.height) - max(float(bbox[1]), float(bbox[3]))
        return grid_top - float(cap_box[3])
    except Exception as exc:
        # The tie-break then falls back to text order; say so.
        record_fallback("table_caption_gap_unreadable", detail=f"p{cap.page}:{type(exc).__name__}")
        return None


def _grid_sits_under_caption(layout_doc, camelot_table: Table, cap: CaptionMatch, page_captions=()) -> "str | None":
    """``"under"`` (grid under its caption), ``"foreign"`` (caption under the
    grid, ANOTHER caption above it: the grid is that table's), or None (caption
    printed under its own table, or position unknown -- not judged).

    The completeness test compares a grid with the text that follows its
    caption. Where a journal prints the caption under the table (Ubiquity Press,
    10.5334/irsp.932 p5: Table 2's grid, then "Table 2 Differences ...", then
    Table 3), that text is the NEXT table, and a complete grid read as 2% of it.
    Unknown position (no layout, caption line not located) answers False: the
    grid is kept, as before the test existed."""
    try:
        page_obj = layout_doc.pages[cap.page - 1]
        cap_box = _bbox_of_caption_line(page_obj, cap)
        bbox = camelot_table.get("bbox")
        if cap_box is None or not bbox or not any(bbox):
            return None
        h = float(page_obj.height)
        grid_top = h - max(float(bbox[1]), float(bbox[3]))
        grid_bottom = h - min(float(bbox[1]), float(bbox[3]))
        # Caption at or above the grid's bottom: judged (a grid often starts a
        # few points above its caption's bottom, the caption line captured with it).
        if float(cap_box[1]) < grid_bottom - 2.0:
            return "under"
        # Caption below the grid. Judged only when ANOTHER table caption sits
        # above the grid: then the grid is that table's, handed to this caption
        # (10.1016/j.jesp.2021.104154 p14, Table 12's grid paired with the Table
        # 13 caption printed under it). With no caption above, the page prints
        # captions under tables, and the text after this caption is the next
        # table's (10.5334/irsp.932 p5).
        for other in page_captions:
            if other is cap or other.page != cap.page:
                continue
            ob = _bbox_of_caption_line(page_obj, other)
            if ob is not None and float(ob[3]) <= grid_top + 20.0:
                return "foreign"
        return None
    except Exception as exc:
        # The partial-grid guard is then not applied to this grid; say so.
        record_fallback("table_caption_position_unreadable", detail=f"p{cap.page}:{type(exc).__name__}")
        return None


def _find_caption_for_table(
    camelot_table: Table,
    captions: list[CaptionMatch],
    used_caption_ids: set[int],
    layout_doc=None,
) -> Optional[CaptionMatch]:
    """Pick the best ``Table N:`` caption on the same page as the camelot table.

    Strategy: among unused captions on the same page, prefer the one whose
    caption-line tokens appear most densely in the table's raw_text. If no
    captions are on the same page, return None.
    """
    page = camelot_table.get("page") or 0
    same_page = [c for c in captions if c.page == page and id(c) not in used_caption_ids]
    if not same_page:
        return None
    # Caption-marker hint (authoritative): Camelot routinely absorbs a table's own
    # caption line ("Table 9. Summary …") as the grid's first row, which
    # ``_camelot_table_to_dict`` strips but records as ``_caption_hint_number``.
    # That number IS the table's identity — far more reliable than caption-line
    # token overlap, which ties when two same-page captions share a stray word
    # (cog_emo p13: the Table 9 grid carries "Replication" as a column header,
    # tying Table 8's caption and stealing it on the char_start tie-break, leaving
    # the real Table 8 intercorrelation matrix unpaired). When the hint names an
    # unused same-page caption, pair to it directly.
    hint = camelot_table.get("_caption_hint_number")
    if hint is not None:
        for c in same_page:
            if c.number == hint:
                return c
        # The grid names itself and Table N's caption on this page is already
        # paired: it is NOT some other table. Falling through to token overlap is
        # how a grid gets another table's caption (10.1016/j.jesp.2021.104154 p6,
        # before its bare "Table N" row was read as a hint). Left unpaired, it is
        # deduplicated against the kept Table N or kept as a candidate below.
        if any(c.page == page and c.number == hint for c in captions):
            return None
    if len(same_page) == 1:
        return same_page[0]
    # Score each caption by token overlap with the camelot table content
    table_tokens = _caption_overlap_tokens(camelot_table.get("raw_text"))
    scored = [
        (len(_caption_overlap_tokens(c.line_text) & table_tokens), c) for c in same_page
    ]
    top_score = max(s for s, _ in scored)
    tied = [c for s, c in scored if s == top_score]
    # A TIE IS BROKEN BY WHERE THE CAPTION IS PRINTED, not by which is earlier in
    # the text. A grid belongs to the caption directly above it; "earliest in the
    # text" handed maier (10.1525/collabra.90203) p9's Table 5 descriptives to
    # Table 4's caption (0 shared words with either), and Table 4's own design
    # table was lost. Only a tie reaches this, and only when the layout channel
    # placed both the caption and the grid; otherwise the earlier caption wins
    # exactly as before.
    if len(tied) > 1 and layout_doc is not None:
        gaps = [(_caption_gap_above_table(layout_doc, camelot_table, c), c) for c in tied]
        above = [(g, c) for g, c in gaps if g is not None and g >= -2.0]
        if above:
            return min(above, key=lambda gc: (gc[0], gc[1].char_start))[1]
    return min(tied, key=lambda c: c.char_start)


# collabra_77859 Tables 2↔3 same-page mispairing fix: exclude BARE integers from
# the caption-overlap tokenizer. A standalone digit — a table number ("Table 2" /
# "Study 2"), a page number, a stray count in a categorical grid — matches
# indiscriminately and manufactures a false +1 that mis-paired the page-7 stat /
# categorical grids (whose real content shares no descriptive words with the
# caption): "Table 2. Study 2 results" scored +1 against the Dish-sets grid purely
# on a stray "2", beating the geometrically-correct pairing at 0. A DECIMAL
# (``4.76``) is a genuine statistic and is kept. Was ``\d+(?:\.\d+)?``.
#
# NOTE: the region-driven capture already pins each collabra caption to its own
# table by construction, so with this false token removed Tables 2/3/4/5 label
# correctly AND deterministically across runs — no reading-order tie-break is
# needed. (A reading-order visit-order sort was tried to make the zero-overlap
# tie deterministic but it perturbed the greedy visit order corpus-wide and
# regressed chan_feldman Table 6 — a degenerate prose grid got promoted into a
# table — so it was rejected; the same blast-radius class as the global-assignment
# refactor. See project memory / CHANGELOG.)
_CAPTION_TOKEN_RE = re.compile(r"[a-z]{3,}|\d+\.\d+")


def _caption_overlap_tokens(text: Optional[str]) -> set[str]:
    """Token set used to score a caption line against a table's text: lowercase
    words of 3+ letters and DECIMAL numbers (bare integers are excluded — see
    :data:`_CAPTION_TOKEN_RE`). Shared by the greedy pairing
    (``_find_caption_for_table``) and the duplicate-starvation rescue so both use
    one identical scheme."""
    return set(_CAPTION_TOKEN_RE.findall(_fold(text or "")))


def _rescue_duplicate_starved_captions(
    auto_by_cap: dict[int, Table],
    camelot_tables: list[Table],
    table_captions: list[CaptionMatch],
) -> int:
    """Repair the specific greedy mis-pairing where a caption is handed a DUPLICATE
    of another caption's table while its own real table goes unassigned.

    The greedy ``_find_caption_for_table`` loop walks Camelot's tables in emission
    order and lets each claim the best still-free caption. When Camelot emits two
    near-identical fragments of one table on a page (stream + lattice both fire),
    the first caption legitimately takes one copy, then the SECOND caption — now
    the only free one — is handed the duplicate SECOND copy, even though that copy
    is not its table. The caption's real, distinct table (emitted later, or with a
    lower greedy priority) then finds no free caption and is dropped
    (bmc_med_3 p8: Table 3's real 11×6 lost to a second copy of Table 2's 29×5).

    This pass is deliberately NARROW — it only acts on a page that exhibits that
    exact signature (≥2 captions assigned tables with IDENTICAL ``raw_text``, plus
    an unassigned same-page table that fits a starved caption better than the
    duplicate it holds). Every other page is left byte-identical to the greedy
    result, so the corpus-wide token-overlap assignments verified across prior
    cycles are untouched (a global re-optimization instead reshuffled ~24 papers
    and un-did verified fixes — chen / chandrashekar / ieee_access_4 / cmaj_2 — so
    it was rejected; see LEARNINGS / memory ``project_docpluck_region_driven_camelot``).

    Mutates ``auto_by_cap`` in place; returns the number of captions reassigned.
    """
    if len(auto_by_cap) < 2:
        return 0

    # Index captions and the set of currently-assigned table object ids.
    cap_by_id = {id(c): c for c in table_captions}
    assigned_table_ids = {id(td) for td in auto_by_cap.values()}

    # Same-page Camelot tables, grouped by page (candidates for reassignment).
    tables_by_page: dict[int, list[Table]] = {}
    pages_with_caption = {c.page for c in table_captions}
    for ct in camelot_tables:
        page = ct.get("page") or 0
        if page in pages_with_caption:
            tables_by_page.setdefault(page, []).append(ct)

    reassigned = 0
    # Walk the captions that currently hold a table, grouped by page.
    caps_with_table = [
        cap_by_id[cid] for cid in auto_by_cap if cid in cap_by_id
    ]
    by_page_caps: dict[int, list[CaptionMatch]] = {}
    for cap in caps_with_table:
        by_page_caps.setdefault(cap.page, []).append(cap)

    for page, caps in by_page_caps.items():
        if len(caps) < 2:
            continue
        # Find groups of captions whose assigned tables have identical raw_text.
        by_rawtext: dict[str, list[CaptionMatch]] = {}
        for cap in caps:
            rt = (auto_by_cap[id(cap)].get("raw_text") or "").strip()
            if rt:
                by_rawtext.setdefault(rt, []).append(cap)

        for rt, dup_caps in by_rawtext.items():
            if len(dup_caps) < 2:
                continue  # no duplicate → greedy was fine for this group
            shared_tokens = _caption_overlap_tokens(rt)
            # The caption that overlaps the shared table best legitimately keeps
            # it; the rest are "starved" and eligible for a real table.
            ranked = sorted(
                dup_caps,
                key=lambda c: (
                    -len(_caption_overlap_tokens(c.line_text) & shared_tokens),
                    c.char_start,
                ),
            )
            keeper = ranked[0]
            starved = ranked[1:]
            for cap in starved:
                cap_tokens = _caption_overlap_tokens(cap.line_text)
                dup_score = len(cap_tokens & shared_tokens)
                # Find the best unassigned same-page table for this caption.
                best_td: Optional[Table] = None
                best_score = 0
                for ct in tables_by_page.get(page, []):
                    if id(ct) in assigned_table_ids:
                        continue
                    score = len(cap_tokens & _caption_overlap_tokens(ct.get("raw_text")))
                    if score > best_score:
                        best_score = score
                        best_td = ct
                # Only reassign when a DISTINCT real table fits this caption at
                # least as well as the duplicate it currently holds (and at all).
                if best_td is not None and best_score > 0 and best_score >= dup_score:
                    assigned_table_ids.discard(id(auto_by_cap[id(cap)]))
                    best_td["label"] = cap.label
                    auto_by_cap[id(cap)] = best_td
                    assigned_table_ids.add(id(best_td))
                    reassigned += 1
                # else: leave greedy's assignment untouched (no better table).
            _ = keeper  # documented: the keeper is intentionally left as-is.

    return reassigned


def _finish_caption_label(snippet: str, cap: CaptionMatch) -> str:
    """The label and whitespace finishing every table/figure caption gets, from
    whichever channel it was read: soft-hyphen rejoin, whitespace collapse, the
    label re-prefixed in its canonical form, a duplicate ALL-CAPS label and a
    PMC running header between label and title removed.

    Factored out of `_extract_caption_text` (2026-09-25) so that a caption read
    in a ROTATED table's own frame (`tables.rotated`) is finished the same way as
    one read from the text channel: before, 10.5465/amd.20150115 Table 1 came out
    ``TABLE 1 Correlations of Model Variables`` from the rotated frame and
    ``Table 1. Correlations of Model Variables`` from the text channel.
    """
    # v2.3.0 soft-hyphen rejoin (per `an internal handoff doc (2026-05-11)`
    # "Soft-hyphen artifacts in captions" -- chen.pdf showed `Sup­ plementary`).
    # Captions don't flow through ``normalize_text``, so the rejoin and the
    # whitespace collapse (many APA PDFs use unusual spaces between label and
    # caption) happen here, in the helper the table note shares.
    snippet = _flatten_snippet(snippet)
    # Strip leading orphan punctuation that can occur when the rejoin produced
    # a partial caption (e.g., "Table 1. : Studies 1b and 3...").
    snippet = re.sub(r"^[\s.:\-—–]+", "", snippet)
    # Re-prefix the label if stripping ate it.
    if cap.label and not snippet.startswith(cap.label):
        snippet = f"{cap.label}. {snippet}".strip()
    # v2.4.25: strip a duplicate ALL-CAPS label that pdftotext often
    # captures alongside the title-case caption label (AOM / IEEE PMC
    # patterns: "Figure 1. FIGURE 1 Theoretical Framework …", "Figure 2.
    # FIGURE 2. Continuous-time …"). Keep title-case label, drop the
    # ALL-CAPS one.
    snippet = _strip_duplicate_uppercase_label(snippet, cap.label)
    # Cycle 15n (v2.4.31): when the paragraph-walk above absorbs a
    # cross-page running header that pdftotext placed BETWEEN the
    # caption's label line and the description (PMC reprint pattern:
    # ``FIGURE 4.\n\nAuthor Manuscript\n\nTwo options …``), the
    # running header survives into the snippet as a leading prefix
    # after the label. Strip a sequence of "Author Manuscript " (one
    # or more occurrences) that sits between the label and the
    # description.
    snippet = _strip_leading_pmc_running_header(snippet)
    return snippet


def _extract_caption_text(
    raw_text: str,
    cap: CaptionMatch,
    next_boundary: Optional[int] = None,
) -> str:
    """Pull the full caption (label + description) starting at the caption line.

    Captions are often line-wrapped by pdftotext, so a single ``\\n\\n``
    boundary can sit MID-SENTENCE. Walk past such breaks until we find one
    where the preceding text ends with a real sentence terminator
    (``.``/``!``/``?``) or we hit a hard cap.

    v2.3.0 Bug 4 fix (handoff 2026-05-11): caller may pass
    ``next_boundary`` — the char position of the next caption / next
    section heading — to cap extraction. Without it, a caption that
    didn't end in a sentence terminator would greedily extend into the
    next figure's caption or unrelated body prose (the gratitude-paper
    Figure 1 / Figure 2 / F-stat-prose concatenation bug). The
    effective hard cap is ``min(cap.char_end + 800, next_boundary,
    len(raw_text))``.
    """
    start, hard_end, stopped_at_break = _caption_span(raw_text, cap, next_boundary)
    return _caption_text_from_span(raw_text, cap, start, hard_end, stopped_at_break)


def _caption_span(
    raw_text: str,
    cap: CaptionMatch,
    next_boundary: int | None = None,
    *,
    lone_symbols: bool = True,
) -> tuple[int, int, bool]:
    """Where the caption's text lies in ``raw_text``: ``(start, end,
    stopped_at_break)``. Split out of ``_extract_caption_text`` (2026-09-25) so
    the table body walk can ask where the CAPTION ended, instead of keeping a
    second, disagreeing opinion (see ``_extract_table_body_text_and_reason``).
    """
    start = cap.char_start
    # Hard cap — never read more than 800 chars from caption start. The
    # 800 figure is the handoff's "guard against runaway captions" upper
    # bound; before v2.3.0 this was 600, but raising it to 800 with the
    # next_boundary cap is strictly safer since next_boundary now bounds
    # the typical case.
    hard_end = min(cap.char_end + 800, len(raw_text))
    if next_boundary is not None and next_boundary > cap.char_end:
        hard_end = min(hard_end, next_boundary)
    # v2.4.25: page-break (form feed) is a hard caption boundary — academic
    # figure/table captions never span pages, so anything past the next \f
    # is guaranteed to be either a running header, next-page body prose, or
    # a different figure. Cap hard_end at the next \f to prevent the
    # paragraph-walk below from absorbing post-pagebreak content.
    pagebreak = raw_text.find("\f", cap.char_end, hard_end)
    if pagebreak != -1:
        hard_end = pagebreak
    pos = cap.char_end
    # FIG-4 (v2.4.52): track whether the walk stopped at a real ``\n\n``
    # paragraph break (a complete caption paragraph) vs. ran to the 800-char
    # hard cap / next_boundary / pagebreak (a runaway that absorbed body
    # prose). The figure-caption overflow trim below only applies to the
    # runaway case — a caption that overflows 400 chars but ended at a clean
    # paragraph break is a LEGITIMATE long caption (a label + a long Note).
    stopped_at_break = False
    while pos < hard_end:
        nxt = raw_text.find("\n\n", pos)
        if nxt == -1 or nxt >= hard_end:
            break
        # Check the text just before this paragraph break.
        prev = raw_text[max(start, nxt - 40):nxt].rstrip()
        # If it ends with a sentence terminator OR is empty/very short, stop.
        if not prev or len(prev.split()) < 2:
            hard_end = nxt
            stopped_at_break = True
            break
        if re.search(r"[.!?][\"'\)\]]?$", prev):
            # Cycle 15n (v2.4.31): the paragraph-walk's sentence-terminator
            # bail is too aggressive when the *only* thing consumed so far
            # is the caption's own label (e.g. just "FIGURE 1." on its own
            # line, followed by "\n\n" and then the real description). The
            # caption regex anchors at MULTILINE ``^`` and `\s*` can absorb
            # the leading newline, so for IEEE/PMC-style captions where
            # the ALL-CAPS label sits alone on a line before a blank break
            # before the title-case description, char_start lands at the
            # blank line and char_end == char_start. The walk then bails
            # on prev="FIGURE 1." (a terminator), truncating the caption
            # to the duplicate-label placeholder ``Figure 1. FIGURE 1.``.
            # Fix: if the accumulated text from start..nxt is just a
            # label-only stretch (no real description), keep walking.
            if _accumulated_is_label_only(raw_text[start:nxt]):
                pos = nxt + 2
                continue
            hard_end = nxt
            stopped_at_break = True
            break
        # FIG-2 (v2.4.48): the caption ends without a ``.!?`` terminator but
        # is nonetheless COMPLETE — an APA period-less Title-Case figure
        # title, or a trailing significance legend (``*** p < .001``). The
        # ``\n\n`` legitimately ends it; without this the walk absorbs the
        # following body prose.
        if cap.kind == "figure" and _caption_is_complete_without_terminator(
            raw_text[start:nxt], cap.label
        ):
            hard_end = nxt
            stopped_at_break = True
            break
        # Otherwise the caption continues — skip past this break and keep going.
        pos = nxt + 2
    # Cycle 15f-1 (v2.4.32, G4b): for TABLE captions, the paragraph-walk
    # above has no sentence terminator to stop at when the table title
    # lacks a trailing period (common in AOM / management journals:
    # "Table 1. Most Cited Sources in Organizational Behavior Textbooks").
    # It walks straight through the linearized cell content until the
    # 400-char hard cap, so the caption field becomes 400 chars of cell
    # garbage. Trim the raw caption region at the start of the cell run
    # (>=3 consecutive header-like short lines) before flattening.
    if cap.kind == "table":
        region = raw_text[start:hard_end]
        trimmed = _trim_table_caption_at_cell_region(region, lone_symbols=lone_symbols)
        if len(trimmed) < len(region):
            hard_end = start + len(trimmed)
    return start, hard_end, stopped_at_break


def _header_text_below_caption(
    raw_text: str,
    cap: CaptionMatch,
    next_boundary: int | None = None,
) -> Optional[str]:
    """Statistic column labels the caption USED to swallow, kept as their own field.

    Until 2026-09-28 a lone lowercase statistic symbol on its own line (``p``)
    stopped the caption's cell-run trim, so the table's printed column labels
    rode inside the caption (10.1525/collabra.90203 Table 8: ``... Explicit
    Learning F p``), and ``flatten_table`` recovered blank column roles from
    them. The caption no longer carries them; when the grid also missed its
    header row they would reach no field at all -- a deletion of printed text.

    Exactly the text the trim now removes that it did not remove before
    (the span between the two caption ends), reduced to its leading run of
    statistic labels in ``flatten``'s own vocabulary (``_caption_token_role``),
    so data values and row labels never land here. ``None`` when the caption
    is unchanged by the fix or the span holds no statistic label.
    """
    if cap is None or cap.kind != "table":
        return None
    from .tables.flatten import _caption_token_role

    new_end = _caption_span(raw_text, cap, next_boundary)[1]
    old_end = _caption_span(raw_text, cap, next_boundary, lone_symbols=False)[1]
    if old_end <= new_end:
        return None
    run: list[str] = []
    for tok in raw_text[new_end:old_end].split():
        if _caption_token_role(tok) is None and tok not in ("CI",):
            break
        run.append(tok)
    return " ".join(run) if run else None


def _caption_text_from_span(
    raw_text: str,
    cap: CaptionMatch,
    start: int,
    hard_end: int,
    stopped_at_break: bool,
) -> str:
    """The cleaned caption string for the span ``_caption_span`` found."""
    snippet = raw_text[start:hard_end].replace("\n", " ").strip()
    snippet = _finish_caption_label(snippet, cap)
    # v2.4.4: trim chart-data appendage from figure captions (axis-tick
    # sequences, raw bar-chart values pdftotext joined inline into the
    # caption paragraph). For tables the appendage is usually the next-
    # row continuation so skip — the caption hard-cap at 400 below
    # bounds it.
    if cap.kind == "figure":
        snippet = _trim_caption_at_chart_data(snippet)
        # v2.4.25: trim journal/running-header tails and inline section-
        # heading body-prose absorption. Only applied to figures —
        # tables hit different post-cell patterns and are already bounded
        # by the next caption / Camelot cell merge.
        snippet = _trim_caption_at_running_header_tail(snippet)
        snippet = _trim_caption_at_body_prose_boundary(snippet)
    if len(snippet) > 400:
        # Figure captions: an overflow is over-absorbed body prose — walk
        # back to the last real sentence terminator so the caption ends
        # cleanly instead of being cut mid-word with an ellipsis. Tables
        # keep the mid-word cap (their overflow is linearized cell text
        # already bounded by ``_trim_table_caption_at_cell_region``).
        #
        # FIG-4 (v2.4.52): only a RUNAWAY figure caption — the walk found
        # no ``\n\n`` and ran to the 800-char hard cap — is over-absorbed
        # body prose. A caption that overflows 400 chars but whose walk
        # stopped at a real ``\n\n`` paragraph break is a LEGITIMATE long
        # caption (a label + a long Note, e.g. efendic Figure 1 at ~430
        # chars); pdftotext's own paragraph boundary bounds it, so it is
        # kept whole rather than truncated at the last pre-400 terminator.
        if cap.kind == "figure":
            if not stopped_at_break:
                snippet = _trim_overflowing_figure_caption(snippet)
        else:
            snippet = snippet[:400].rsplit(" ", 1)[0] + "…"
    return snippet


# v2.4.4: the chart-data trim. This is the ONLY copy: a second one lived in
# ``docpluck/figures/detect.py`` (an unwired layout-channel figure detector) until
# that module was deleted on 2026-09-25. Its unit tests now target this copy
# (``tests/test_caption_chart_data_trim.py``). Two signatures of pdftotext-joined
# chart data:
#   1. Run of 6+ consecutive digits — flowchart counts, row IDs.
#   2. Run of 5+ short (1–4 digit) numeric tokens separated only by
#      whitespace — axis-tick label sequences.
_CHART_DATA_DIGIT_RUN_RE_STRUCT = re.compile(r"\b\d{6,}\b")
_CHART_DATA_TICK_RUN_RE_STRUCT = re.compile(r"(?:\b\d{1,4}\b[ \t]+){5,}")

# v2.4.28 (cycle 13): two new signatures added for amj_1 flow-chart and
# axis-tick patterns the original two regexes don't catch:
#
#   3. **Axis-tick pair**: 2+ occurrences of `\d\s+\d` (a single-digit
#      token followed by another single-digit token, separated only by
#      whitespace). amj_1 Figures 2-7 emit chart axis ticks as
#      `7 6 Employee Creativity 5 4 Bottom-up Flow 3 Lateral Flow 2 1`
#      after pdftotext flattens them inline with the caption. The
#      existing 5+ numeric-token signature doesn't fire because the
#      digits are interrupted by Title-Case words.
#
#   4. **Numbered flow-chart nodes**: 3+ occurrences of
#      `\d+\.\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,4}` (a numbered prefix
#      followed by a Title-Case noun phrase, 2-5 words). amj_1 Figure 1
#      embeds flow-chart node labels as `1. Bottom-up Feedback Flow 2.
#      Top-down Feedback Flow 3. Lateral Feedback Flow`.
#
# Both require 2+ matches (axis-tick) / 3+ matches (numbered list) in
# close proximity (< 80 chars between matches) so a single legit "in
# Study 1" or numbered list item in a real caption doesn't false-fire.
# Match either two adjacent single-digit tokens (``7 6``) or two
# single-digit tokens separated by 1-4 Title-Case words
# (``7 Meta-Processes 6``, ``5 Bottom-up Flow 4``). The Title-Case
# variant catches axis ticks that pdftotext interleaved with their
# axis labels, common in amj_1 Figure 5-7.
_AXIS_TICK_PAIR_RE = re.compile(
    r"\b\d\s+(?:[A-Z][\w\-]+(?:\s+[A-Z][\w\-]+){0,3}\s+)?\d\b"
)
# Allow hyphenated Title-Case words ("Bottom-up", "Top-down") in the
# numbered-node pattern by treating ``[A-Z][\w\-]*`` as the "word"
# unit. Both anchor word AND continuation words must be Title-Case.
_NUMBERED_CHART_NODE_RE = re.compile(
    r"\b\d+\.\s+[A-Z][a-z]+(?:-[a-z]+)?(?:\s+[A-Z][a-z]+(?:-[a-z]+)?){1,4}"
)


def _find_chart_data_cluster(
    caption: str, pattern: re.Pattern, min_matches: int, max_gap: int = 80
) -> int | None:
    """Find the start position of the first chart-data cluster.

    A cluster is ``min_matches`` consecutive matches of ``pattern``
    where each pair of adjacent matches is within ``max_gap`` chars of
    each other. Returns the start position of the FIRST match in the
    cluster, or None if no cluster meets the threshold.

    Matches at position < 20 are excluded so the ``Figure N.`` /
    ``Table N.`` label prefix can't itself become the first match
    of a numbered-list cluster.

    This is the discriminator that prevents false-positives on legit
    captions that happen to contain ONE numbered list item or ONE
    "Study 1" — only clusters of repeated patterns trigger the trim.
    """
    matches = [m for m in pattern.finditer(caption) if m.start() >= 20]
    if len(matches) < min_matches:
        return None
    # Sliding window: find any min_matches consecutive matches within
    # max_gap chars of each other.
    for i in range(len(matches) - min_matches + 1):
        window = matches[i:i + min_matches]
        gaps = [
            window[j + 1].start() - window[j].end()
            for j in range(len(window) - 1)
        ]
        if all(g <= max_gap for g in gaps):
            return window[0].start()
    return None


def _trim_caption_at_chart_data(caption: str) -> str:
    """Truncate a caption when it transitions from prose to chart-data.

    Conservative: only fires when caption ≥ 150 chars AND the surviving
    trimmed text is ≥ 40 chars. Four regex signatures catch
    complementary chart-data patterns; the earliest match wins.

    v2.4.28 (cycle 13): added axis-tick-pair clusters
    (``\\d \\d ... \\d \\d`` interleaved with Title Case words, common
    in amj_1 Figures 2-7) and numbered flow-chart node clusters
    (``1. Bottom-up Foo 2. Top-down Foo``, common in amj_1 Figure 1).
    Both require 2+ / 3+ matches in close proximity so a single legit
    "in Study 1" or numbered list item doesn't false-fire.
    """
    if not caption or len(caption) < 150:
        return caption
    candidates: list[int] = []
    m1 = _CHART_DATA_DIGIT_RUN_RE_STRUCT.search(caption)
    if m1 is not None:
        candidates.append(m1.start())
    m2 = _CHART_DATA_TICK_RUN_RE_STRUCT.search(caption)
    if m2 is not None:
        candidates.append(m2.start())
    c3 = _find_chart_data_cluster(caption, _AXIS_TICK_PAIR_RE, min_matches=2, max_gap=100)
    if c3 is not None:
        candidates.append(c3)
    c4 = _find_chart_data_cluster(caption, _NUMBERED_CHART_NODE_RE, min_matches=3, max_gap=100)
    if c4 is not None:
        candidates.append(c4)
    if not candidates:
        return caption
    cut = min(candidates)
    while cut > 0 and not caption[cut - 1].isspace():
        cut -= 1
    trimmed = caption[:cut].rstrip(" ,;:")
    if len(trimmed) < 40:
        return caption
    return trimmed


# v2.4.25 (cycle 10): three new figure-caption trim functions for
# defects surfaced by the cycle-9 handoff (item A) + broad-read of
# amj_1 / ieee_access_2 figure captions. All three target
# ``_extract_caption_text``'s output AFTER the paragraph-walk has
# settled — they fix things the walk can't (it operates on \n\n
# boundaries; these patterns sit inside a single rejoined paragraph).


_DUPLICATE_UPPER_LABEL_RE = re.compile(
    r"^(?P<label>Figure|Table)\s+(?P<num>\d+(?:\.\d+)?)\.\s+"
    r"(?:FIGURE|TABLE)\s+(?P=num)\.?\s+",
    re.IGNORECASE,
)


# Cycle 15n (v2.4.31): label-only fullmatch — accumulated caption text that
# contains nothing more than the caption's own label (and possibly a
# duplicate ALL-CAPS form). When the paragraph-walk in
# ``_extract_caption_text`` is about to bail at a sentence-terminator but
# the accumulated snippet is just label-only, the walk should keep going
# so it can reach the actual description in the next paragraph.
_LABEL_ONLY_FULLMATCH_RE = re.compile(
    r"\s*(?:figure|fig\.?|table)\s+\d+(?:\.\d+)?\.?"
    r"(?:\s+(?:figure|fig\.?|table)\s+\d+(?:\.\d+)?\.?)?\s*",
    re.IGNORECASE | re.DOTALL,
)


# Cycle 15f-1 (v2.4.32, G4b): conjunction / article words that, when a
# short line ends with one, signal the line is a wrapped title
# continuation rather than a table column header.
_TITLE_WRAP_TAIL_WORDS = frozenset({
    "and", "or", "of", "the", "for", "in", "on", "to", "a", "an",
    "with", "by", "from", "&",
})


# §A R3a (2026-05-23): citation-cell signature — a linearized table cell
# that is a citation like ``Small et al. (2007)`` or just ``(2007)``. These
# fail the ≤3-word / ≤35-char gates (``Small et al. (2007)`` is 4 words)
# but are structurally cells, not title wraps. Detect explicitly so the
# B4 cell-run cut can fire on maier Table 3 ("Comparison of Original
# Study and Replication") where nonblank[2] is `Small et al. (2007)`.
_CITATION_CELL_RE = re.compile(
    r"^[A-Z][A-Za-z\-']{1,30}"                        # surname (Title-case)
    r"(?:\s+(?:et\s+al\.?|and\s+[A-Z][A-Za-z\-']{1,30}|&\s+[A-Z][A-Za-z\-']{1,30}))?"
    r"\s*\(\d{4}[a-z]?\)\s*$"
)
_YEAR_ONLY_CELL_RE = re.compile(r"^\(\d{4}[a-z]?\)\s*$")


def _is_citation_cell(line: str) -> bool:
    """True if ``line`` is a citation-cell shape (``Small et al. (2007)``,
    ``(2007)``, ``Smith and Jones (2009)``). These are linearized table
    cells, not title wraps — accept for the B4 cell-run cut even though
    they exceed the generic ≤3-word / ≤35-char gates."""
    s = line.strip()
    if not s:
        return False
    return bool(_CITATION_CELL_RE.match(s) or _YEAR_ONLY_CELL_RE.match(s))


# A lone statistic symbol set as its own column header: `p`, `t`, `d`, `n`,
# `r`, `df`, or a Greek-led symbol (`η`, `ηp2`, `χ2`, `α`). Lowercase-leading,
# so the title-wrap rule below would otherwise call it a wrapped title word --
# but no English title wraps onto a line holding one such token alone (the one
# single-letter lowercase English word, `a`, is a title-wrap tail word).
# Observed: 10.1525/collabra.90203 Table 8 (p12) prints the header row
# `F | p | BF01 | ηp2 | 95% CI`; pdftotext emits `F` and `p` on their own
# lines, and the `p` line blocked the cell-run cut, so both joined the caption.
_LONE_STAT_SYMBOL_RE = re.compile(
    r"(?:[b-z]|df|[Ͱ-Ͽ][\w²³₀-₉]{0,3})"
)


def _is_table_header_like_short_line(line: str, *, lone_symbols: bool = True) -> bool:
    """True if ``line`` looks like a table column header or linearized
    cell token rather than a caption title (or a wrapped title line).

    Header / cell tokens from pdftotext linearization are short, start
    with an uppercase letter or a digit, and are not grammatical
    continuations of a title. Lowercase-leading short lines
    (``by condition``) and lines ending in a conjunction/article
    (``Means and SDs for the``) are title wraps, not headers.
    """
    s = line.strip()
    if not s:
        return False
    # §A R3a (2026-05-23): accept citation cells — they exceed the generic
    # ≤3-word gate but are structurally linearized table cells.
    if _is_citation_cell(s):
        return True
    words = s.split()
    # Column headers / linearized cell tokens are short — almost always
    # <=3 words ("Academic Rank", "Number of Citations", "Impact Factor").
    # A 4+-word capitalised line is far more likely a wrapped title line
    # ("General Management (GM) Textbooks") — keep it out so the cell-run
    # detector can't cut a real title.
    if len(words) > 3 or len(s) > 35:
        return False
    if lone_symbols and _LONE_STAT_SYMBOL_RE.fullmatch(s):
        return True
    # Lowercase-leading short line → grammatical title continuation.
    if s[0].islower():
        return False
    # Ends with a conjunction/article → title wrap, not a standalone header.
    if words[-1].lower() in _TITLE_WRAP_TAIL_WORDS:
        return False
    return True


def _trim_table_caption_at_cell_region(region: str, *, lone_symbols: bool = True) -> str:
    """Trim a raw TABLE caption region at the start of linearized cell content.

    pdftotext linearizes a table's cells as a run of short one-per-line
    tokens. When the caption title has no sentence terminator, the
    paragraph-walk in :func:`_extract_caption_text` absorbs all of them.

    Detect the cell region as the first run of >=3 consecutive
    ``_is_table_header_like_short_line`` non-blank lines, and cut there.
    The label line plus at least one title line are always preserved
    (the run can only start at the 3rd non-blank line or later), so a
    short single-word title (``Correlations``) is never truncated.

    ``region`` is the raw caption text with newlines intact. Returns the
    region truncated to label + title line(s) — or unchanged if no cell
    run is found (the existing 400-char hard cap still applies).
    """
    lines = region.split("\n")
    nonblank = [(i, ln) for i, ln in enumerate(lines) if ln.strip()]
    # The two title-line rules below read line 0 plus at most three lines, so
    # four non-blank lines are enough for them; five was the floor of the
    # cell-run FALLBACK only. With five here, a caption whose region ends at a
    # blank line after three header lines was never trimmed:
    # 10.1001/jamanetworkopen.2023.39337 Table 1 shipped "... Participantsa
    # Participant group Characteristic Age, y".
    if len(nonblank) < 4:
        # Too few lines to confidently locate a cell run — leave as-is.
        return region
    first = nonblank[0][1].strip()
    label_only = bool(re.fullmatch(r"(?:TABLE|Table)\s+\d+\.?", first))
    first_terminated = bool(re.search(r"[.!?][\"'\)\]]?$", first))
    # Primary rule: when the FIRST line already carries title text AND
    # ends with a sentence terminator ("Table 6. Study 2 descriptive
    # statistics."), the title sentence is complete on line 0. Everything
    # after is either a table note (belongs in the `footnote` field, not
    # `caption`) or linearized cell content — cut it all. This reliably
    # handles captions whose column headers are multi-word phrases that
    # the cell-run heuristic below would miss.
    if not label_only and first_terminated:
        return lines[nonblank[0][0]] if nonblank[0][0] == 0 else "\n".join(
            lines[: nonblank[0][0] + 1]
        )
    # B4 intermediate rule (2026-05-22): the APA-Title-Case caption.
    # When nonblank[0] carries label + a multi-word Title-Case title
    # but lacks a terminal ``.``/``!``/``?`` (APA tables uniformly
    # omit the trailing period — "Table 6. Aggregated Feelings:
    # Descriptives"), and the next 3 nonblank lines are ALL
    # header-like short lines (column headers / linearized cell
    # tokens), the title is complete on line 0 and the run starts at
    # nonblank[1]. Cut there. Title-wrap protection still holds: a
    # real wrap line ends in a conjunction/article (rejected by
    # ``_is_table_header_like_short_line``) or starts with lowercase
    # (also rejected). Requires ≥4 words on line 0 so a bare
    # ``TABLE 13`` (caught by ``label_only``) and short ``Table 1.
    # Foo`` (3 words) don't accidentally collapse here.
    if (
        not label_only
        and len(nonblank) >= 4
        and len(first.split()) >= 4
        and all(
            _is_table_header_like_short_line(ln, lone_symbols=lone_symbols)
            for _, ln in nonblank[1:4]
        )
    ):
        cut_line_idx = nonblank[1][0]
        # A title line that ends on a connective ("... Study 3 Versus") is
        # not finished: its next line, when that line closes the sentence,
        # is the title's end, not a column header
        # (10.1177/01461672251327169 Table 9, p14: "Versus" / "Replication.").
        nxt = nonblank[1][1].strip()
        if (
            _ends_on_connective(first)
            and re.search(r"[.!?][\"'\)\]]?$", nxt)
            and len(nonblank) >= 3
        ):
            cut_line_idx = nonblank[2][0]
        return "\n".join(lines[:cut_line_idx])
    # Fallback rule: nonblank[0] is just a bare label ("TABLE 13") or an
    # unterminated title that may wrap. Locate the linearized cell region
    # as the first run of >=3 consecutive header-like short lines, and cut
    # there. nonblank[1] (the title or its first wrapped line) is always
    # protected — the run can only start at the 3rd non-blank line.
    if len(nonblank) < 5:
        return region
    for j in range(2, len(nonblank) - 2):
        window = nonblank[j:j + 3]
        if all(
            _is_table_header_like_short_line(ln, lone_symbols=lone_symbols)
            for _, ln in window
        ):
            cut_line_idx = window[0][0]
            return "\n".join(lines[:cut_line_idx])
    return region


_CONNECTIVE_END_RE = re.compile(
    r"\b(?:versus|vs\.?|and|or|of|with|between|the|a|an|to|for|in|on|by|from|among)$",
    re.IGNORECASE,
)


def _ends_on_connective(line: str) -> bool:
    """True when ``line`` ends on a word that cannot end a title."""
    return bool(_CONNECTIVE_END_RE.search(line.rstrip()))


def _accumulated_is_label_only(text: str) -> bool:
    """True when ``text`` is just a Table/Figure label (optionally followed
    by a duplicate ALL-CAPS or title-case form of the same label) with no
    description content. Used by ``_extract_caption_text``'s paragraph-walk
    to decide whether a `.`-terminated short fragment is a real caption or
    just the label sitting on its own line.

    Examples that return True:
        "FIGURE 1."
        "Figure 1.\\n\\nFIGURE 1."
        "Figure 1. FIGURE 1."

    Examples that return False:
        "Figure 1. Petri nets model formalism elements."
        "Author Manuscript"  (would also be rejected by the prev-words check)
    """
    if not text:
        return False
    return bool(_LABEL_ONLY_FULLMATCH_RE.fullmatch(text))


# A significance-legend tail — ``* p < .05, ** p < .01, *** p < .001`` and
# kin. When a caption's accumulated text ends with one of these, the caption
# is complete: a significance legend is conventionally the LAST element of a
# figure/table caption, so a ``\n\n`` after it ends the caption.
_SIG_LEGEND_TAIL_RE = re.compile(
    r"[*†‡]{1,4}\s*p\s*[<>=≤≥]\s*\.?\d+\s*$", re.IGNORECASE
)

# Lowercase function words that may appear inside an APA Title-Case figure
# title without breaking it. A title is "complete" when every other word is
# capitalized (or a digit-led token); a lowercase *content* word means the
# accumulated text is body prose, not a title.
_TITLE_FUNCTION_WORDS = frozenset(
    "a an and as at between by for from in into of on or than that the to "
    "via vs with within over under per".split()
)


def _caption_is_complete_without_terminator(accumulated: str, label: str) -> bool:
    """True when ``accumulated`` (the caption text walked so far) is a
    COMPLETE caption even though it does not end with ``.``/``!``/``?``.

    Two period-less shapes occur in the academic-PDF corpus and both must
    end the ``_extract_caption_text`` paragraph-walk at the next ``\\n\\n``:

      1. **Significance legend** — ``… *** p < .001``. The legend is
         conventionally the caption's final element (chandrashekar Figs
         1/3).
      2. **APA Title-Case figure title** — ``The Interaction Between Change
         in … Non-Manipulated Attribute`` — every content word capitalized,
         joined by lowercase function words, no terminal period (efendic
         Figs 4/5). APA 7 figure titles are period-less Title-Case phrases.

    Without this, the walk sails past the ``\\n\\n`` that legitimately ends
    such a caption (its terminator check only recognizes ``.!?``) and
    absorbs the following body prose.
    """
    flat = re.sub(r"\s+", " ", accumulated).strip()
    # Strip the label prefix case-INsensitively — pdftotext may emit the
    # label ALL-CAPS (``FIGURE 15.``) while ``cap.label`` is title-case.
    m_label = _CAPTION_LABEL_PREFIX_RE.match(flat)
    if m_label:
        flat = flat[m_label.end():]
    elif label and flat.startswith(label):
        flat = flat[len(label):].lstrip(" .:")
    # Strip a leading PMC ``Author Manuscript`` running header (one or more
    # repeats) that pdftotext interleaves between the label and the real
    # description — otherwise ``Author Manuscript Author Manuscript`` reads
    # as a 4-word Title-Case "title" and the walk stops on the header.
    flat = re.sub(
        r"^(?:Author\s+Manuscript\s*)+", "", flat, flags=re.IGNORECASE
    ).strip()
    if not flat:
        return False
    if _SIG_LEGEND_TAIL_RE.search(flat):
        return True
    # APA Title-Case title: >= 4 words, no lowercase content word.
    words = flat.split()
    if len(words) < 4:
        return False
    for w in words:
        core = w.strip("(),.;:!?\"'—–-/").strip()
        if not core:
            continue
        if core.lower() in _TITLE_FUNCTION_WORDS:
            continue
        if core[0].isupper() or core[0].isdigit():
            continue
        return False  # a lowercase content word — this is prose, not a title
    return True


# Cycle 15n (v2.4.31): PMC running header that pdftotext interleaves
# between a figure caption's label line and its description. Pattern
# observed in ieee_access_2 (37 figures): after the title-case label
# ``Figure N.`` the snippet has ``Author Manuscript`` (one or more
# repeats) before the description. Anchored to require the label as
# a prefix so it can't false-fire on body prose that happens to start
# with the phrase.
_PMC_LEADING_HEADER_RE = re.compile(
    r"^(?P<label>(?:Figure|Fig\.?|Table)\s+\d+(?:\.\d+)?\.)\s+"
    r"(?:Author\s+Manuscript\s+)+",
    re.IGNORECASE,
)


def _strip_leading_pmc_running_header(snippet: str) -> str:
    """Strip a PMC ``Author Manuscript`` running header that sits
    between the caption label and the description, after duplicate-
    label collapse has run.

    Examples:
        ``Figure 4. Author Manuscript Two options …`` → ``Figure 4. Two options …``
        ``Figure 5. Author Manuscript Author Manuscript Comparison …``
            → ``Figure 5. Comparison …``
    """
    if not snippet:
        return snippet
    return _PMC_LEADING_HEADER_RE.sub(lambda m: f"{m.group('label')} ", snippet, count=1)


def _strip_duplicate_uppercase_label(snippet: str, label: str) -> str:
    """Strip a redundant ALL-CAPS "FIGURE N" / "TABLE N" that follows the
    title-case label.

    Example:
        "Figure 1. FIGURE 1 Theoretical Framework …" → "Figure 1. Theoretical Framework …"
        "Figure 2. FIGURE 2. Continuous-time …"      → "Figure 2. Continuous-time …"

    The duplicate occurs in many AOM and IEEE / PMC reprints where the
    PDF embeds the ALL-CAPS label as a graphics overlay alongside the
    title-case caption text. pdftotext returns both.
    """
    if not snippet or not label:
        return snippet
    return _DUPLICATE_UPPER_LABEL_RE.sub(
        lambda m: f"{m.group('label')} {m.group('num')}. ", snippet, count=1
    )


# Running-header tail signatures. Each is anchored at end-of-snippet
# (`\s*$`) so they can't accidentally chop the middle of a legit caption.
# Three families covered:
#   A. Author-running-header — e.g. "14 Q. XIAO ET AL."  (T&F / APA journals)
#   B. Same-surname dyad     — e.g. "2020 Kim and Kim 599" (AOM / Wiley)
#   C. PMC reprint footer    — e.g. "IEEE Access. Author manuscript;
#                                    available in PMC 2026 February 25."
_TAIL_AUTHOR_ETAL_RE = re.compile(
    r"\s+\d+\s+[A-Z]\.\s+(?:[A-Z]\.?\s+)?[A-Z]{2,}"
    r"(?:\s+(?:AND|&)\s+[A-Z][A-Z'\-]+)?"
    r"\s+ET\s+AL\.?\s*$"
)
_TAIL_DYAD_PAGE_RE = re.compile(
    r"\s+\d{4}\s+(?P<a>[A-Z][a-z]+)\s+and\s+(?P=a)\s+\d{1,4}\s*$"
)
_TAIL_PMC_REPRINT_RE = re.compile(
    r"\s+[A-Z][\w\s]+?\.\s+Author manuscript;\s+available in PMC[^.]*?\.?\s*$",
    re.IGNORECASE,
)


def _trim_caption_at_running_header_tail(snippet: str) -> str:
    """Strip a trailing running-header / journal-reprint footer that
    pdftotext absorbed at the end of a figure caption.

    Walks the three known tail signatures and removes the matched span.
    Then back-tracks to the last sentence-ending period so a body-prose
    run that preceded the running header (between the legit caption and
    the page-break) is also dropped.
    """
    if not snippet:
        return snippet
    for pat in (_TAIL_PMC_REPRINT_RE, _TAIL_AUTHOR_ETAL_RE, _TAIL_DYAD_PAGE_RE):
        m = pat.search(snippet)
        if m is None:
            continue
        trimmed = snippet[: m.start()].rstrip()
        # If the trimmed prefix still has body-prose tail (no sentence
        # terminator at end), walk back to the last ". " boundary.
        if trimmed and not re.search(r"[.!?][\"'\)\]]?$", trimmed):
            last_period = trimmed.rfind(". ")
            if last_period > 0:
                trimmed = trimmed[: last_period + 1]
        snippet = trimmed
        break
    return snippet


# Body-prose absorption: a caption sentence terminated by a period,
# followed by a Title-Case noun phrase (1-3 lowercase words after the
# capital lead) and then a Capital-starting clause with no intervening
# period. This is the inline-section-heading-then-body-prose pattern
# (e.g. "Study 1 interaction plots. Exploratory analysis To examine
# whether …"). The 2nd Capital word distinguishes body prose from a
# legit caption continuation like "Note. Bars represent SE." (which has
# no further Capital-starting word in the tail).
_BODY_PROSE_BOUNDARY_RE = re.compile(
    r"\s+([A-Z][a-z]+(?:\s+[a-z]+){0,3})\s+([A-Z][a-z]+)\b"
)

# Lowercase opener keywords that legitimately introduce a caption's 2nd
# / 3rd sentence; if the tail starts with one of these we treat it as
# caption-continuation and skip the trim at this boundary.
_CAPTION_CONTINUATION_OPENERS = (
    "note", "notes", "source", "sources", "bars", "error",
    "asterisks", "numbers", "values", "data", "see",
    "n =", "n=", "p <", "p<", "*p", "**p", "***p",
    "panel", "panels",
)

# FIG-3a (v2.4.49): label words whose trailing period terminates a
# caption-NOTE LABEL, not a sentence. ``Note. t-values are partial`` is a
# legitimate caption note whose content starts lowercase — the period
# after ``Note`` is a label separator, so the body-prose-boundary walk
# must treat these the same as a non-terminal abbreviation and never trim
# the note content away.
_CAPTION_LABEL_WORDS = frozenset({"note", "notes", "source", "sources"})

# FIG-3a (v2.4.49): a caption tail that is itself a significance legend
# (``ns p>.05, * p<.05, ** p<.01``). It legitimately continues the
# caption even though it starts with a lowercase ``ns`` / asterisk run,
# so the lowercase-tail trim below must recognize and keep it. ``∗`` is
# U+2217 ASTERISK OPERATOR — APA PDFs use it instead of ASCII ``*``.
_SIGNIFICANCE_LEGEND_TAIL_RE = re.compile(
    r"^\s*(?:n\.?s\.?|[*∗•·°†‡⁎]+)?\s*p\s*[<>=]", re.IGNORECASE
)


def _trim_caption_at_body_prose_boundary(snippet: str) -> str:
    """Trim a figure caption at the first sentence boundary where the
    tail looks like inline-section-heading-then-body-prose rather than
    a caption continuation.

    Triggered by the cycle-9 handoff item A: pdftotext occasionally
    flattens "Figure N. <short caption>.\\n<inline section heading>
    <body sentence>" into a single rejoined paragraph, so the
    paragraph-walk in :func:`_extract_caption_text` can't separate
    them. This function walks every ``. `` boundary after position 20
    (so "Figure N." isn't trimmed) and stops at the first one whose
    tail matches :data:`_BODY_PROSE_BOUNDARY_RE` AND doesn't start with
    a caption-continuation opener.

    Also requires a body-prose corroboration signal in the tail
    (parenthesized year, first-person pronoun, subordinating
    conjunction, or "participants") to reduce false positives on legit
    multi-sentence captions.

    FIG-3a (v2.4.49): a second, simpler boundary signature is added — a
    ``. `` terminator followed by a *lowercase-initial* word. A figure
    caption's own sentences always start capitalized, so a lowercase
    continuation is absorbed body prose (a wrapped citation fragment
    such as ``and Linos, 2022).`` or a body sentence pdftotext welded on
    with a single ``\\n``). This branch is guarded against three legit
    lowercase continuations: a non-terminal abbreviation before the
    period (``vs.``/``e.g.``), a caption-NOTE label before it
    (``Note. t-values …``), and a significance-legend tail
    (``ns p>.05, * p<.05 …``).
    """
    if not snippet or len(snippet) < 60:
        return snippet
    pos = snippet.find(". ", 20)
    while pos != -1:
        tail = snippet[pos + 2:]
        if not tail:
            break
        tail_lower = tail.lower()
        if any(tail_lower.startswith(k) for k in _CAPTION_CONTINUATION_OPENERS):
            pos = snippet.find(". ", pos + 2)
            continue
        # FIG-3a: a lowercase-initial tail is absorbed body prose unless
        # the period is a non-terminator (abbreviation / note label) or
        # the tail is a lowercase-led significance legend.
        if tail[:1].islower():
            prev = re.search(r"([A-Za-z.]+)$", snippet[: pos + 1])
            prev_tok = prev.group(1).rstrip(".").lower() if prev else ""
            if (
                prev_tok not in _CAPTION_NON_TERMINAL_ABBREV
                and prev_tok not in _CAPTION_LABEL_WORDS
                and _SIGNIFICANCE_LEGEND_TAIL_RE.match(tail) is None
            ):
                return snippet[: pos + 1]
        m = _BODY_PROSE_BOUNDARY_RE.match(" " + tail)
        if m is not None and _looks_like_body_prose(tail):
            return snippet[: pos + 1]
        pos = snippet.find(". ", pos + 2)
    return snippet


_BODY_PROSE_SIGNAL_RE = re.compile(
    r"\(\d{4}\)"                       # year citation
    r"|\b(?:we|our|us)\s+(?:examined|tested|observed|investigated|analyzed|compared|explored|performed|found|present|aimed|sought|conducted)\b"
    r"|\bparticipants?\b"
    r"|\bwhether\b"
    r"|\bbecause\b"
    r"|\bin\s+order\s+to\b"
    r"|\bto\s+(?:examine|test|observe|investigate|analyze|compare|explore|describe|determine|assess|evaluate)\b",
    re.IGNORECASE,
)


def _looks_like_body_prose(tail: str) -> bool:
    """Corroborate the body-prose boundary signature with a content signal.

    Requires one of: parenthesized year citation, first-person verb
    phrase, "participants", subordinating conjunction, or an infinitive
    of intent. Caption continuations rarely contain any of these.
    """
    return _BODY_PROSE_SIGNAL_RE.search(tail) is not None


# Abbreviations whose trailing period is NOT a sentence terminator. Used
# by the figure-caption overflow walk-back so it doesn't cut a caption
# mid-clause at "vs.", "e.g.", an author initial, etc.
_CAPTION_NON_TERMINAL_ABBREV = frozenset({
    "vs", "e.g", "i.e", "cf", "fig", "figs", "no", "nos", "eq", "eqs",
    "al", "etc", "dr", "mr", "mrs", "ms", "prof", "ca", "approx",
    "ref", "refs", "ed", "eds", "vol", "pp", "sd", "se", "ns",
})

# A sentence-terminator followed by whitespace or end-of-string:
# ``.``/``!``/``?`` with an optional closing bracket/quote. ``m.start()``
# lands on the terminator char itself.
_CAPTION_SENTENCE_END_RE = re.compile(r"[.!?][\"'\)\]]?(?=\s|$)")

# The label prefix of a caption (``Figure 12.`` / ``Fig. 3`` / ``Table 1.``).
# Used to ensure the overflow walk-back keeps real description content and
# doesn't collapse the caption to just its label.
_CAPTION_LABEL_PREFIX_RE = re.compile(
    r"(?:figure|fig\.?|table)\s+\d+(?:\.\d+)?\.?\s*", re.IGNORECASE
)


def _trim_overflowing_figure_caption(snippet: str, limit: int = 400) -> str:
    """Trim a figure caption that overflows the hard cap back to its last
    real sentence terminator instead of hard-truncating mid-word.

    A figure caption longer than ``limit`` chars (after every targeted
    trim above has already run) is, in the academic-PDF corpus, always a
    caption that absorbed following body prose — no legitimate figure
    caption in the 17-paper APA test corpus exceeds ~360 chars. The old
    behavior (``snippet[:400].rsplit(" ", 1)[0] + "…"``) cut the caption
    mid-word and appended an ellipsis, leaving the user a caption ending
    in a fragment. This walks the cap window back to the last genuine
    sentence terminator (skipping abbreviations like ``vs.`` and author
    initials) so the caption ends cleanly on a real sentence boundary.

    Keyed purely on the structural signature (caption overflow + sentence
    boundary), not on paper identity. Falls back to the mid-word cap only
    when no usable terminator exists past the label.
    """
    head = snippet[:limit]
    label = _CAPTION_LABEL_PREFIX_RE.match(head)
    label_end = label.end() if label else 0
    best = -1
    for m in _CAPTION_SENTENCE_END_RE.finditer(head):
        word = re.search(r"([A-Za-z.]+)$", head[: m.start() + 1])
        tok = word.group(1).rstrip(".").lower() if word else ""
        if tok in _CAPTION_NON_TERMINAL_ABBREV:
            continue
        if len(tok) == 1 and tok.isalpha():  # author initial, e.g. "J."
            continue
        best = m.start() + 1  # keep through the terminator char
    # The terminator must sit past the label, so the surviving caption
    # retains real description content (not just ``Figure N.``).
    if best > label_end:
        return snippet[:best].rstrip()
    return snippet[:limit].rsplit(" ", 1)[0] + "…"


# A body line is treated as a repeat of the caption only when it is at least
# this long once normalised; below it, a cell value could coincide with caption
# text ("2,469" inside "Summary Statistics (n = 2,469)").
_CAPTION_REPEAT_MIN_CHARS = 12


def _caption_dedupe_key(caption: str | None) -> str:
    return re.sub(r"\s+", "", caption or "").lower()


def _line_repeats_caption(line: str, caption_key: str) -> bool:
    """The line is the caption's own START or END -- its wrapped title -- never
    any run that merely occurs inside it: a caption often restates a column
    header's wording, and that header is table content (second-model review)."""
    key = re.sub(r"\s+", "", line).lower()
    return len(key) >= _CAPTION_REPEAT_MIN_CHARS and (
        caption_key.endswith(key) or caption_key.startswith(key)
    )


def _read_rotated_table(layout_page, cap: CaptionMatch, banners=None, method_pieces=None):
    """``tables.rotated.read_rotated_table``, with a failure COUNTED, never raised
    and never silent: the caller then falls through to the text-channel record
    exactly as before this path existed, and the failure is named in the result's
    ``method`` (``rotated_read_failed:<Exception>``) as well as in ``fallbacks``,
    the way a whitespace-region failure is -- a consumer that reads only
    ``method`` must not see a crash as "not rotated" (second-model review)."""
    try:
        # `banners` is the memoised banner-set factory: computed only when a
        # caption actually turns out rotated.
        if banners is not None and rotated_caption_direction(layout_page, cap) is not None:
            return read_rotated_table(layout_page, cap, banners())
        return read_rotated_table(layout_page, cap)
    except Exception as exc:  # noqa: BLE001 -- counted below, and the record still ships
        record_fallback(
            "rotated_table_read_exception",
            detail=f"{cap.label or '?'}:{type(exc).__name__}",
        )
        if method_pieces is not None:
            method_pieces.append(f"rotated_read_failed:{type(exc).__name__}")
        return None


def _isolated_table_from_caption(
    cap: CaptionMatch,
    raw_text: str,
    next_boundary: Optional[int] = None,
    *,
    caption_override: Optional[str] = None,
    body_override: Optional[str] = None,
    layout_page=None,
    rotated_furniture=None,
    rotated_read=None,
) -> Table:
    """Build an isolated (cellless) Table dict for a caption with no Camelot match.

    v2.4.12: populate ``raw_text`` with the body text following the caption.
    pdftotext linearizes table cells into the body as a vertical run of
    short lines (column headers, then values, then more rows). Even
    though we can't reconstruct the grid (Camelot failed and we run in
    pdfplumber-free mode here), surfacing the raw cell content under the
    caption is much better than the previous "no cells or raw text
    extracted" banner — the user sees the table's information, just as
    a flat list rather than a structured grid.

    ``caption_override`` / ``body_override`` supply a pre-built caption / body
    (the layout-channel column-bounded rebuild for a side-by-side caption) so an
    isolated table on a 2-column page does not fall back to the gutter-crossing
    text-channel caption/body (which interleaves the two side-by-side tables).

    ``layout_page`` (2026-09-25) lets the record say when what follows the
    caption is NOT the table, instead of shipping it as the table's content. The
    test reads what the file states, never the words: the caption's glyphs are
    drawn ROTATED (``detect.caption_orientation``, the per-character text
    matrix). The table is then printed sideways, and the linear text channel
    does not put its cells after its caption -- on ``10.1038/s41467-024-45528-0``
    p6 it puts them BEFORE, and the walk found the running header ``Article``.

    So for a rotated caption the walk's lines that are POSITIVELY drawn upright
    (``detect.line_is_drawn_upright``: a running header, a page number, body
    prose beside a half-page table) are removed, and every other line is kept.
    If nothing is left the record is kept -- its caption is real -- with
    ``raw_text=""`` and ``content_status="not_captured:rotated_table"``.

    WHY NOT DISCARD THE WALK OUTRIGHT, which the first version did. Measured
    over the 102-paper corpus manifest: 31 of 435 table captions are rotated.
    With Camelot on, 28 are captured as grids and never reach this function,
    and the 3 that do carried no value of their table. With Camelot OFF --
    ``DOCPLUCK_DISABLE_CAMELOT``, or Camelot failing, which production does
    under memory pressure -- all 31 arrive here, and for most of them the walk
    IS the table's values (10.1177/01461672251327169 Table 7
    ``0.76 [0.67, 0.86]``; 10.5465/amd.20150115 Table 1's correlations). Discarding the
    walk deleted them. Removing only lines proven upright deletes nothing that
    was drawn as part of a rotated table.

    A second, layout-recurrence furniture signal was built and measured in the
    same run and NOT shipped: it fired on 0 tables that the rotation signal did
    not already catch, and 40 of the 102 papers have no recurring header it
    could key on. A rule with no observed independent firing is surface
    without benefit.

    ``rotated_read`` (owner decision 2026-09-25, option B) supersedes all of the
    above for a table whose rotated frame could be read
    (``tables.rotated.read_rotated_table``) but did not grid: its caption is the
    caption as printed in that frame, its ``raw_text`` the table's own lines in
    reading order, and its ``footnote`` the note set smaller beneath it. The
    text-channel walk it replaces is not a superset of it -- pdftotext emits a
    sideways table's cells elsewhere on the page -- so this is a re-read, not a
    filter.
    """
    if rotated_read is not None:
        if caption_override:
            rot_caption = caption_override
        elif rotated_read.caption:
            rot_caption = _finish_caption_label(rotated_read.caption, cap)
        else:
            rot_caption = _extract_caption_text(raw_text, cap, next_boundary)
        return _isolated_record(
            cap,
            caption=rot_caption,
            body_text=rotated_read.raw_text,
            reason=None if rotated_read.raw_text else "rotated_table",
            footnote=rotated_read.footnote,
        )
    rotated = layout_page is not None and caption_orientation(layout_page, cap) == "rotated"
    cap_text = caption_override or _extract_caption_text(raw_text, cap, next_boundary)
    if rotated and caption_override is None:
        # A sideways caption continues only onto sideways lines; the text channel
        # follows it with whatever is upright next (the running header).
        end = rotated_caption_end(layout_page, raw_text, cap)
        if end is not None and (next_boundary is None or end < next_boundary):
            bounded = _extract_caption_text(raw_text, cap, end)
            # The bound may only SHORTEN a caption, never lengthen it. Cutting the
            # region early also hides the table's own rotated cells from
            # `_trim_table_caption_at_cell_region`, which needs them to find where
            # the cells start: measured on 10.5465/amj.2016.1196 (corpus
            # `aom/amj_1.pdf`) Table 2 with Camelot off, the bounded walk kept
            # "... Study 1 .04 .03" where the unbounded one correctly stopped at
            # "Study 1". So keep whichever is shorter.
            if len(bounded) < len(cap_text):
                cap_text = bounded
    reason: str | None = None
    upright_rows = upright_row_texts(layout_page) if rotated else None
    if body_override is not None:
        body_text = body_override
    else:
        # On a sideways caption the line after a lone label may be an UPRIGHT
        # running header ("Roth et al."), which must not be read as the title:
        # the upright filter below owns those lines, and counts them.
        body_text, reason = _extract_table_body_text_and_reason(
            raw_text, cap, next_boundary,
            title_line_ok=(
                (lambda ln: not line_is_drawn_upright(ln, upright_rows)) if rotated else None
            ),
        )
    if rotated:
        banners = rotated_furniture() if rotated_furniture is not None else frozenset()
        lines = body_text.split("\n")
        caption_norm = _caption_dedupe_key(cap_text)
        kept = [
            ln for ln in lines
            if not line_is_drawn_upright(ln, upright_rows)
            and not line_is_rotated_furniture(ln, banners)
            # The caption's own wrapped title, which the walk re-reads after a
            # sideways caption (10.1177/23780231251314667 Table 3). Deduplication
            # only: a copy demonstrably survives in `caption`, and a short line
            # (a value) is never matched.
            and not _line_repeats_caption(ln, caption_norm)
        ]
        dropped = sum(1 for ln in lines if ln.strip()) - sum(1 for ln in kept if ln.strip())
        if dropped:
            # A removal must be countable (DELETE FURNITURE, NEVER DATA).
            record_fallback(
                "rotated_table_upright_lines_dropped",
                detail=f"{cap.label or '?'}:{dropped}",
            )
        body_text = "\n".join(kept).strip()
        if not body_text:
            reason = "rotated_table"
    return _isolated_record(cap, caption=cap_text, body_text=body_text, reason=reason)


def _isolated_record(
    cap: CaptionMatch,
    *,
    caption: str,
    body_text: str,
    reason: str | None,
    footnote: str | None = None,
) -> Table:
    """The cellless Table dict ``_isolated_table_from_caption`` returns."""
    return {
        "id": f"t{cap.number}",
        "label": cap.label,
        "page": cap.page,
        "bbox": (0.0, 0.0, 0.0, 0.0),
        "caption": caption,
        "footnote": footnote,
        "kind": "isolated",
        "rendering": "isolated",
        "confidence": None,
        "accuracy": None,
        "whitespace": None,
        "camelot_flavor": None,
        "n_rows": None,
        "n_cols": None,
        "header_rows": None,
        "cells": [],
        "html": None,
        "raw_text": body_text,
        # No cells at all, so there is no per-cell geometry to have. Stated
        # rather than absent: a consumer must be able to tell "no geometry
        # because no grid" from "a grid whose geometry we refused".
        "cell_geometry": "no_cells",
        "content_status": content_status_for(
            [], body_text, reason or "no_text_after_caption"
        ),
    }


# Common English stopwords used by `_line_is_body_prose` to discriminate
# table cells (mostly noun fragments / numbers / short labels) from running
# body prose (rich in articles, prepositions, conjunctions). Kept small and
# stable — the goal is signal, not coverage.
_BODY_PROSE_STOPWORDS = frozenset({
    "the", "of", "and", "in", "to", "that", "this", "with", "as", "for",
    "we", "was", "were", "be", "is", "are", "an", "by", "on", "from",
    "their", "have", "has", "had", "but", "not", "or", "which", "these",
    "our", "its", "than", "at", "such", "between", "would", "could",
    "however", "therefore", "thus", "while", "when",
})


def _line_is_body_prose(line: str) -> bool:
    """True if ``line`` looks like body prose rather than table cell content.

    Table cells from pdftotext linearization are typically short fragments
    (column header, numeric value, "Mean (SD)"). Table notes start with
    ``Note:`` or ``Notes:``. Body prose paragraphs that bleed past the
    table boundary are long, sentence-shaped, and stopword-dense.

    Guarded against measurement-scale items (e.g. ``"The offender has
    apologised?" (1 = Strongly disagree to 5 = Strongly agree) (Source:
    McCullough et al., 1997)``) which can be quite long but ARE table
    cells in instrument-description tables.
    """
    s = line.strip()
    if len(s) < 80:
        return False
    # Table notes / footnotes are legitimate trailing content.
    if re.match(r"^(Note[s.:]?\s|a\s*Note\b)", s):
        return False
    # Strong "this is a table cell" signals — keep:
    #   - measurement-scale anchor like "(1 = ... to 5 = ...)"
    #   - parenthetical source attribution "(Source: ...)"
    #   - quoted instrument items (curly or straight double quotes
    #     enclosing 8+ chars — survey prompts, condition descriptions)
    if re.search(r"\(\d+\s*=", s):
        return False
    if re.search(r"\(Source[:\s]", s, re.IGNORECASE):
        return False
    # Bibliography rows: a collection/bibliography TABLE's cells are reference
    # entries ("Davis, K. 1973. The Case for and Against … Journal, 16:") —
    # sentence-shaped and stopword-dense, but table content, not body prose.
    # Author-initials opener + a publication year is the reference-entry
    # signature (the same discriminator as the affiliation-strip citation
    # guard, project lesson 2026-07-03). Exposed by the v2.4.119 body_start
    # fix: the corrected walk reaches leading bibliography rows the old walk
    # skipped, and the prose gate must not eat them (amc_1 Table 3).
    if re.match(r"^[A-Z][A-Za-zÀ-ɏ'\-]+,\s+[A-Z]\.", s) and re.search(
        r"\b(?:19|20)\d{2}\b", s
    ):
        return False
    # Quoted instrument items: keep only when DOUBLE-quoted content is
    # substantial (multiple runs OR ≥40 chars total). Use double-quote
    # delimiters only — single curly quotes (‘ ’) double as apostrophes
    # in academic text and a too-loose pattern would match across whole
    # paragraphs (e.g. "Kruger‘s (1999) findings, ... section in the OSF"
    # — 400 chars of body prose between an apostrophe and a quote-mark).
    # Cap each run at 160 chars so a stray unmatched double-quote can't
    # eat a runaway sentence either.
    quoted_runs = re.findall(r"[“”\"](.{4,160}?)[“”\"]", s)
    if quoted_runs and (
        len(quoted_runs) >= 2 or sum(len(q) for q in quoted_runs) >= 40
    ):
        return False
    words = re.findall(r"[A-Za-z']+", s.lower())
    if len(words) < 12:
        return False
    stopwords_hit = sum(1 for w in words if w in _BODY_PROSE_STOPWORDS)
    return stopwords_hit >= 4


def _join_wrapped_lines(lines: list[str]) -> list[str]:
    """Merge pdftotext-wrapped lines into logical paragraphs.

    pdftotext linearizes a flowing prose paragraph into several short
    (~45-60 char) lines; the per-line ``_line_is_body_prose`` gate
    (len >= 80) cannot see prose in that wrapped form. Joining a line with
    the next whenever it does not end on sentence-terminal punctuation
    reconstructs the paragraph so prose can be measured at paragraph scale.
    """
    paras: list[str] = []
    cur = ""
    for ln in lines:
        s = ln.strip()
        if not s:
            continue
        cur = (cur + " " + s).strip() if cur else s
        if s.endswith((".", "!", "?", ":")):
            paras.append(cur)
            cur = ""
    if cur:
        paras.append(cur)
    return paras


def _raw_text_is_degenerate_prose(text: str) -> bool:
    """True if a table raw_text fallback is dominated by flowing body prose.

    RC-T Layer-2 (v2.4.97). When Camelot recovers no cells AND the
    caption-anchored region has no extractable table text near the caption,
    the body_start walk lands INSIDE a prose paragraph and the fallback
    swallows Results/Discussion prose (which is then duplicated under its
    real section heading). Such a block must be suppressed (render then
    emits a clean caption-only table) rather than dumped verbatim.

    FP-safe by construction — fires only when BOTH hold:
      (a) the block STARTS mid-sentence: its first line begins with a
          lowercase multi-letter continuation word. A real table's
          linearized cells start with a column header, label, number, or a
          single-letter item marker (``a``/``b``/``c``) — never a wrapped
          mid-paragraph continuation like "than empathy. We provided ...".
      (b) the joined block is majority (>= 60% of chars) sentence-shaped
          body prose.

    Legitimate degraded tables are preserved: hypotheses ("a There is a
    positive association ..."), descriptive rows ("Median age (years)"),
    instrument items ("h et al., 1997)") all fail (a). Keyed purely on the
    structural overshoot signature, never on paper identity.
    """
    lines = [ln for ln in text.split("\n") if ln.strip()]
    if len(lines) < 4:
        return False
    first_tokens = lines[0].split()
    first_word = first_tokens[0] if first_tokens else ""
    starts_midsentence = (
        len(first_word) >= 2
        and first_word[0].islower()
        and first_word[0].isalpha()
    )
    if not starts_midsentence:
        return False
    paragraphs = _join_wrapped_lines(lines)
    total = sum(len(p) for p in paragraphs)
    if total == 0:
        return False
    prose = sum(len(p) for p in paragraphs if _line_is_body_prose(p))
    return prose >= 0.6 * total


# A page-break furniture line: a bare page ordinal ("8/13", "Page 3 of 12",
# a lone number) or a publication date on its own line. Emitted by pdftotext
# when a table caption sits at the foot of a page — the NEXT page's running
# header is what follows the caption in reading order.
_FURNITURE_LINE_RE = re.compile(
    r"""^(?:
          \d{1,4}\s*/\s*\d{1,4}
        | [Pp]age\s+\d{1,4}(?:\s+of\s+\d{1,4})?
        | (?:January|February|March|April|May|June|July|August|September
           |October|November|December)\s+\d{1,2},\s*(?:19|20)\d{2}
        | \d{1,4}
      )$""",
    re.VERBOSE,
)


def _raw_text_is_page_furniture_only(text: str) -> bool:
    """True when a table raw_text fallback holds ONLY page-break furniture —
    a next-page running header (journal banner, section rubric, repeated
    article title) plus a hard page marker (page ordinal / publication date),
    with no table cell content at all.

    RC-T (v2.4.119). When a caption sits at a page foot, pdftotext's reading
    order puts the next page's furniture between the caption and the table's
    rows; if the table itself yields no cells, the fallback is pure furniture
    (jama_open_1 Table 2 rendered exactly ``JAMA Network Open | Nutrition,
    Obesity, and Exercise`` / the article title / ``October 27, 2023`` /
    ``8/13``). Suppressing it makes render emit a clean caption-only table
    instead of dumping page furniture as if it were data.

    FP-safe by construction: requires a hard page marker to be PRESENT, and
    every remaining line to be running-header TEXT — a long, mostly-alphabetic
    banner or article title (a journal name, a section rubric, a paper title),
    which is what a page header is made of. A data row is short and
    number-dense (``23.9 (13.7)``, ``<5 mm``, ``Median age``), so one such
    line — i.e. any real table content — keeps the block. Note the title may
    legitimately contain digits ("… in Adults With Type 2 Diabetes"), so the
    test is the ALPHABETIC SHARE of the line, not the absence of digits.
    Keyed on the structural page-break signature, never on paper identity.
    """
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    if not lines or len(lines) > 6:
        return False
    if not any(_FURNITURE_LINE_RE.match(ln) for ln in lines):
        return False
    header_lines = 0
    for ln in lines:
        if _FURNITURE_LINE_RE.match(ln):
            continue
        header_lines += 1
        # Running-header text: long and overwhelmingly alphabetic. A table
        # cell/row is short or number-dense and fails at least one test.
        letters = sum(ch.isalpha() for ch in ln)
        digits = sum(ch.isdigit() for ch in ln)
        words = [w for w in re.split(r"\s+", ln) if w]
        if not (len(ln) >= 25 and len(words) >= 4 and letters >= 8 * max(digits, 1)):
            return False
    # A furniture BLOCK is a running header plus its page marker. A bare page
    # marker on its own is not evidence of one (and may be a legitimate lone
    # cell), so require at least one running-header text line.
    return header_lines >= 1


# A genuine table-caption SENTENCE wraps across at most this many physical
# lines. Beyond it, the "tail" the walk is consuming is table CONTENT, not a
# caption continuation (amc_1 T3: caption "TABLE 3" + an unterminated title
# line, then bibliography rows with no sentence-terminated line for hundreds
# of chars — the pre-guard per-line walk truncated 352 chars of them).
_CAPTION_TAIL_MAX_LINES = 4

# A caption line that carries its label and nothing else (``TABLE 2``,
# ``Table 10.``, ``Table 3:``) -- its title is on the following line(s). The
# label forms are the ones ``captions.TABLE_CAPTION_RE`` accepts.
_LABEL_ALONE_RE = re.compile(r"(?:Table|TABLE)\s+\d+\s*[.:|]?")
# A word of two or more letters. The line after a lone label is taken as the
# caption's title only when it carries at least two: a PMC author manuscript
# follows ``Table 2.`` straight with a cell (``.6***``, 10.1177/23780231251314667
# p37), and that cell must stay the body's first line.
_TITLE_WORD_RE = re.compile(r"[^\W\d_]{2,}")


def _is_title_continuation(line: str) -> bool:
    """A line that opens mid-sentence: a lowercase word of 2+ letters, followed
    by at least one more word (a lone ``ns``, or ``df 1``, is a cell, not a wrap)."""
    words = line.split()
    return (
        len(words[0]) >= 2
        and words[0].isalpha()
        and words[0].islower()
        and len(_TITLE_WORD_RE.findall(" ".join(words[1:]))) >= 1
    ) if words else False


def _past_title_continuation(raw_text: str, start: int, limit: int) -> int:
    """Advance ``start`` past lines that continue the caption's title.

    A line that opens with a lowercase word of two or more letters continues
    the sentence above it: ``Table 8`` / ``Summary of ... based on logistic`` /
    ``regression analysis`` (10.15626/mp.2022.3108 p10). Left in the body,
    that tail became the body's first line, and the degenerate-prose guard --
    which reads a lowercase first word as "the walk landed mid-paragraph" --
    suppressed the whole table, values included, as body prose. Only lines
    before ``limit`` (the ones the caption walk has already read) are
    candidates, so this never reaches further into the page than the walk.

    ONE line, measured: over the 415 table captions of the 102-paper manifest
    this fired 9 times; the 6 firings that changed any output each skipped a
    single line, and the 3 that skipped more changed nothing. A second line is
    where a lowercase first CELL (``age group``) would be taken for a title tail.
    """
    end = raw_text.find("\n", start, limit)
    if end != -1 and _is_title_continuation(raw_text[start:end].strip()):
        return end + 1
    return start


def _caption_tail_body_start(
    raw_text: str,
    cap: CaptionMatch,
    next_boundary: Optional[int] = None,
    title_line_ok: Callable[[str], bool] | None = None,
) -> int:
    """RC-T (v2.4.119): find where a table's body text begins, walking past
    the caption sentence's (possibly wrapped) tail.

    The pre-v2.4.119 walk stepped break-to-break (preferring ``\\n\\n``) and
    inspected only a 40-char window before each break — when a caption
    wrapped and the table body was serialized column-by-column with no early
    paragraph break, it overshot the caption's own terminator and silently
    dropped leading rows (chan_feldman T3 lost its first four rows; the same
    mechanism dropped chan T1's hypothesis row). The walk is now per-LINE,
    with three structural rules:

      1. WHOLE-line terminator test — the line is measured from its true
         line start, not from ``cap.char_end``, so a self-terminated caption
         (``Table 6. Study 2 descriptive statistics.``) breaks immediately
         instead of walking into the table (the xiao_2021 T6 truncation).
      2. A blank line (paragraph break) ends an unterminated caption.
      3. A real caption sentence wraps at most ``_CAPTION_TAIL_MAX_LINES``
         physical lines — if neither a terminator nor a blank line appears
         by then, the walk is consuming table content, and the body starts
         right after the caption's own first line (the amc_1 T3 guard).

    A LABEL ALONE ON ITS LINE IS NOT THE CAPTION'S FIRST LINE (2026-09-25).
    When nothing but the label is printed on the caption line -- ``TABLE 2``
    over its title (AOM), ``Table 10`` over an italic title (APA) -- rule 3's
    "first line" was the bare label, so the body started AT the title. A title
    that pdftotext joins into one line of 80+ characters then reads as body
    prose to ``_line_is_body_prose``, which stops the body walk on its very
    first line, and the table came back with no content at all:
    ``10.5465/annals.2016.0011`` Table 2 (28 journal names) and
    ``10.15626/mp.2022.3108`` Table 10 (a 3-study findings grid), both
    ``not_captured:no_text_after_caption`` although pdftotext holds every
    cell. The test is on the line pdftotext emitted: it holds the label and
    nothing else (``_LABEL_ALONE_RE``). Such a line is stepped over whatever
    break follows it (a blank line after a lone label does not end a caption
    that has not started), and the caption's first line is the one after it.

    The step is taken only when the next line carries two or more words and no
    page break intervenes. Measured over the 102-paper manifest: 138 table
    captions have a lone label; the line after it is a title, a PMC
    ``Author Manuscript`` stamp or a running header in every case but one, a
    cell (``.6***``), which the two-word test keeps in the body. KNOWN LIMIT: a
    lone label followed directly by a multi-word HEADER row (no title) would
    move that row into the caption. Observed 0 times in the 138.
    """
    pos = cap.char_end
    cap_tail_end = min(cap.char_end + 800, len(raw_text))
    if next_boundary is not None and next_boundary > cap.char_end:
        cap_tail_end = min(cap_tail_end, next_boundary)
    first_line_break: Optional[int] = None
    lines_walked = 0
    label_line_pending = bool(_LABEL_ALONE_RE.fullmatch(cap.line_text.strip()))
    while pos < cap_tail_end:
        nxt = raw_text.find("\n", pos)
        if nxt == -1 or nxt >= cap_tail_end:
            pos = cap_tail_end
            break
        step = 2 if raw_text[nxt:nxt + 2] == "\n\n" else 1
        if label_line_pending:
            # ``cap.char_end`` is the end of the caption LINE, so this first
            # break is the one after the lone label.
            label_line_pending = False
            following_end = raw_text.find("\n", nxt + step, cap_tail_end)
            following = raw_text[nxt + step: following_end if following_end != -1 else cap_tail_end]
            # Never across a page break: a caption does not continue onto the
            # next page, whose first line is its running header.
            if "\x0c" not in raw_text[nxt:nxt + step] + following and (
                len(_TITLE_WORD_RE.findall(following)) >= 2
                and (title_line_ok is None or title_line_ok(following.strip()))
            ):
                # The label line still spends one line of the wrap budget, so
                # the walk reaches no further into the page than it did before.
                lines_walked += 1
                pos = nxt + step
                continue
        line_start = raw_text.rfind("\n", 0, nxt) + 1
        line = raw_text[line_start:nxt].rstrip()
        if first_line_break is None:
            first_line_break = nxt + step
        lines_walked += 1
        if re.search(r"[.!?][\"'\)\]]?$", line):
            pos = nxt + step  # caption sentence completes on this line
            break
        if step == 2:
            pos = nxt + step  # paragraph break: caption over, unterminated
            break
        if lines_walked >= _CAPTION_TAIL_MAX_LINES:
            # Tail is content, not a caption wrap -- except the title's own
            # wrapped continuation, among the lines already walked.
            pos = _past_title_continuation(raw_text, first_line_break, nxt + step)
            break
        pos = nxt + step
    return pos


# Figure-caption opener: furniture that can sit between a table caption and
# the table's first cell row in pdftotext reading order (plos_med T1 recovers
# "Fig 1. Flow diagram of PROSECCO trial…" once the body_start walk stops
# overshooting). A genuine table row never opens "Fig N".
_LEADING_FIG_CAPTION_RE = re.compile(r"^Fig(?:ure)?\.?\s*\d")

# Never skip more than this many leading physical lines — the guard exists
# for a caption-adjacent furniture block, not to eat a whole region.
_LEADING_JUNK_MAX_LINES = 14
# A wrapped body-prose paragraph misplaced at a table's head is short; a
# genuine table region (no blank lines, no sentence-terminated rows — the
# xiao T6 shape) would otherwise join into one giant "run" whose aggregated
# stopwords misclassify as prose. Runs longer than these bounds are table
# content by construction and are never skipped.
_LEADING_JUNK_RUN_MAX_LINES = 6
_LEADING_FIG_RUN_MAX_LINES = 12  # figure captions legitimately wrap longer


def _skip_leading_nontable_junk(lines: list[str]) -> list[str]:
    """RC-T (v2.4.119): drop LEADING non-table furniture from a raw_text
    table region — a figure caption or a wrapped body-prose paragraph that
    sits between the table caption and the first cell row in reading order.

    The corrected body_start walk recovers previously-skipped leading text;
    on ~53 corpus captions that recovered chunk opens with furniture rather
    than cell rows. Each leading RUN (lines up to and including the first
    sentence-terminated line, or up to a blank line) is joined into its
    logical paragraph and dropped ONLY when ALL hold:
      * the run is SENTENCE-TERMINATED (furniture paragraphs end with a
        terminator; a run cut off by a blank line or the run bound is not
        provably prose),
      * the run is short enough to be furniture (``_LEADING_JUNK_RUN_MAX_
        LINES`` physical lines; figure captions get a longer allowance),
      * it is a figure caption (``Fig N.``) or reads as body prose
        (``_line_is_body_prose`` at paragraph scale — per-line testing
        cannot see prose that pdftotext wrapped into ~50-char lines).
    The skip stops at the first run that reads as table content and never
    looks past ``_LEADING_JUNK_MAX_LINES`` physical lines, so mid-table
    content is untouchable. Numeric/label rows join into stopword-poor,
    usually-unterminated runs that never classify as prose, so genuine
    tables keep their first rows.
    """
    i = 0
    scanned = 0
    n = len(lines)
    while i < n and scanned < _LEADING_JUNK_MAX_LINES:
        if not lines[i].strip():
            i += 1
            scanned += 1
            continue
        j = i
        terminated = False
        while j < n and lines[j].strip():
            if re.search(r"[.!?][\"'\)\]]?$", lines[j].rstrip()):
                terminated = True
                break
            j += 1
        run = [ln.strip() for ln in lines[i:j + 1] if ln.strip()]
        para = " ".join(run)
        is_fig = bool(_LEADING_FIG_CAPTION_RE.match(para))
        max_run = _LEADING_FIG_RUN_MAX_LINES if is_fig else _LEADING_JUNK_RUN_MAX_LINES
        if not terminated or len(run) > max_run:
            break  # unterminated or too long → table content, keep
        if is_fig or _line_is_body_prose(para):
            scanned += j + 1 - i
            i = j + 1
            continue
        break
    return lines[i:]


def _extract_table_body_text(
    raw_text: str,
    cap: CaptionMatch,
    next_boundary: Optional[int] = None,
) -> str:
    """The body text alone; see ``_extract_table_body_text_and_reason``."""
    return _extract_table_body_text_and_reason(raw_text, cap, next_boundary)[0]


_TABLE_NOTE_LINE_RE = re.compile(r"^[ \t]*Notes?[.:]", re.MULTILINE)


def _cut_after_note_paragraph(lines: list[str]) -> list[str]:
    """Keep ``lines`` up to the end of the first sentence of the table note.

    A table's "Note." / "Notes:" paragraph is its last element, so a body that
    runs on past the note's first sentence end has overshot into body prose.
    Shared by the text-channel body walk and the side-by-side column rebuild
    (``_column_body_text``) so both channels end a table at the same place.
    """
    note_idx = next(
        (i for i, ln in enumerate(lines) if re.match(r"^\s*Notes?[.:]", ln.strip())),
        None,
    )
    if note_idx is None:
        return lines
    note_end = note_idx
    for k in range(note_idx, len(lines)):
        note_end = k
        if lines[k].strip().endswith((".", "!", "?")):
            break
    return lines[: note_end + 1]


# A numbered section heading of two or more levels ("2.2.5. Self-Harm",
# "3.2.3. Life History Strategies and Attachment"): never a table row. A
# single-level "3. Results" is not matched -- numbered item lists ("1. Cutting")
# are table rows.
_MULTILEVEL_SECTION_HEADING_RE = re.compile(r"^\d+(?:\.\d+){1,3}\.?\s+[A-Z][^\d]*$")

# How many lines after the line that opens it a quotation is taken to run on
# when its closing mark never comes (10.1177/01461672251327169 Table 4 prints
# one instruction with no closing quote).
_QUOTE_SPAN_LINES = 3


_WRAPPED_PROSE_MIN_LINE = 40


def _starts_wrapped_prose(lines: list[str], i: int) -> bool:
    """Line ``i`` and the next are both long, carry no quotation, and read as
    body prose together: a paragraph wrapped at a column's width.

    The per-line test needs 80 characters; a two-column page wraps its prose
    near 70, so in 10.1016/j.jesp.2021.104154 Table 12 (p14) the other column's
    Method paragraphs ran on between the last table row and the note with no
    line long enough to stop them.
    """
    if i + 1 >= len(lines):
        return False
    a, b = lines[i].strip(), lines[i + 1].strip()
    if len(a) < _WRAPPED_PROSE_MIN_LINE or len(b) < _WRAPPED_PROSE_MIN_LINE:
        return False
    if any(q in a + b for q in ("“", "”", '"')):
        return False
    return _line_is_body_prose(a + " " + b)


def _quote_marks(line: str) -> tuple[bool, bool]:
    """(leaves a quotation open, closes one) for a line of table text.

    Curly marks say which they are; straight double quotes only by parity.
    """
    last_open = line.rfind("“")
    last_close = line.rfind("”")
    if last_open > last_close:
        return True, False
    if last_close != -1:
        return False, True
    if line.count('"') % 2:
        return True, False
    return False, False


def _note_closed_body_end(
    raw_text: str, body_start: int, next_boundary: int | None
) -> int | None:
    """Where the body of a table CLOSED BY ITS OWN NOTE ends, or None.

    A table's ``Note.`` paragraph is its last element, so when one follows the
    caption on the same page (before the page break and the next caption),
    everything between them is the table. The 1500-char window and the
    body-prose line stop are guesses at that end for a table with no note;
    here the page states it. Returns the end of the search window past the
    note line, so the note-anchor trim in the caller still ends the body at
    the note paragraph's last sentence.

    Measured 2026-10-07: 10.1177/01461672251327169 Table 4 (p7) is a text-only
    design-and-measures table whose instrument instructions are sentences; the
    prose stop cut it at the first one (1,015 of ~4,900 chars kept).
    """
    limit = len(raw_text)
    ff = raw_text.find("\f", body_start)
    if ff != -1:
        limit = ff
    if next_boundary is not None and body_start < next_boundary < limit:
        limit = next_boundary
    m = _TABLE_NOTE_LINE_RE.search(raw_text, body_start, limit)
    if m is None:
        return None
    return min(limit, m.start() + 1500)


_NUMERIC_CELL_TOKEN = re.compile(r"^[(\[]?[-−+<>]?\d*[.,]?\d+[)\]%*,;]*$")


def _extract_table_body_text_and_reason(
    raw_text: str,
    cap: CaptionMatch,
    next_boundary: int | None = None,
    *,
    title_line_ok: Callable[[str], bool] | None = None,
) -> tuple[str, str | None]:
    """Pull the text following a Table caption (intended for use when
    Camelot failed to extract cells). Returns the cell content as a flat
    string — column headers, values, group labels, etc., all linearized
    by pdftotext.

    Bounds (v2.4.14 — tightened to stop body-prose bleed; handoff
    2026-05-13 Defect B):
      * Start at the end of the caption's snippet.
      * Walk line-by-line and STOP at the first of:
          - form-feed (``\\x0c`` page boundary),
          - a body-prose-looking line (``_line_is_body_prose``),
          - 1500 chars from body_start (hard cap, down from 3000),
          - ``next_boundary`` (next caption).
      * Trim trailing heading-like short lines (they're part of the next
        section, not this table).

    Both poppler (single ``\\n`` paragraph breaks) and Xpdf (``\\n\\n``)
    text channels are supported: the line-by-line walk doesn't depend on
    paragraph delimiters being doubled.
    """
    body_start = _caption_tail_body_start(raw_text, cap, next_boundary, title_line_ok)
    # NOTHING FALLS BETWEEN CAPTION AND BODY (2026-09-25). The walk above and
    # the caption's own span (`_caption_span`) are two opinions about where the
    # caption ends. Where the walk went further, the lines between belonged to
    # neither: measured over the 415 table captions of the 102-paper manifest,
    # 71 captions lost 89 lines that way -- header cells (`Rank` x11,
    # `Characteristic`, `Participants, No. (%)`, `Step`, `1`), which the caption
    # had trimmed off as cells and the walk had consumed as caption tail. The
    # body now starts where the caption ended whenever that is earlier.
    #
    # The 1500-char window stays anchored where the walk put it, so recovering
    # the gap never pushes rows off the window's far end (a first version moved
    # the window with the start and dropped `8.3 (2.0)` and kin from the tail
    # of 10.1001/jamanetworkopen.2023.39337's Table 1).
    body_end_hard = min(body_start + 1500, len(raw_text))
    caption_end = _caption_span(raw_text, cap, next_boundary)[1]
    if cap.char_end <= caption_end < body_start:
        body_start = caption_end
    if next_boundary is not None and next_boundary > body_start:
        body_end_hard = min(body_end_hard, next_boundary)
    window_len = max(0, body_end_hard - body_start)
    note_end = _note_closed_body_end(raw_text, body_start, next_boundary)
    if note_end is not None:
        body_end_hard = max(body_end_hard, note_end)
    region = raw_text[body_start:body_end_hard]

    # Hard stop at page boundary — table cell flow doesn't survive a
    # form-feed in pdftotext output; whatever's on the next page is
    # the next page's running header / body, not this table's cells.
    ff = region.find("\x0c")
    if ff != -1:
        region = region[:ff]

    # Leading-junk skip (RC-T v2.4.119): the corrected body_start walk can
    # recover a chunk whose head is a figure caption or wrapped body prose
    # sitting between the table caption and the first cell row — skip such
    # leading runs (never mid-table content).
    lines = _skip_leading_nontable_junk(region.split("\n"))

    # Line-by-line walk; stop at first body-prose-looking line. In a table
    # closed by its note, two kinds of sentence are the table's own and do not
    # stop it: the note paragraph itself, and quoted instrument text, which
    # wraps over several lines (the one-line quote guard in
    # `_line_is_body_prose` sees only the line that holds both quote marks).
    # Unquoted prose still stops the walk: on a two-column page pdftotext can
    # interleave the other column's paragraphs between caption and note
    # (10.1525/collabra.32572 Table 3, p4, measured 2026-10-07).
    #
    # The note only ever EXTENDS the body: inside the 1500-char window and up
    # to the first prose line the walk is the window walk unchanged, and the
    # extension's own stops (including the two-line wrapped-prose test) apply
    # only after it. A first version let them apply from the caption and cut
    # text-only tables shorter than before (10.5465/annals.2016.0011 Table 4,
    # p13: 27 lines -> 3, measured over the manifest 2026-10-07).
    kept: list[str] = []
    past_note = False
    quote_lines_left = 0
    extending = False
    walk_stopped = False
    # The junk skip drops only leading lines; count offsets from the region.
    offset = max(0, len(region) - len("\n".join(lines)))
    for idx, ln in enumerate(lines):
        line_start, offset = offset, offset + len(ln) + 1
        if not extending and past_note and note_end is not None:
            extending = True
        if not extending:
            past_note = past_note or bool(_TABLE_NOTE_LINE_RE.match(ln))
            in_window = line_start < window_len
            if in_window and not _line_is_body_prose(ln):
                kept.append(ln)
                continue
            if note_end is None:
                walk_stopped = True
                break
            extending = True
        past_note = past_note or bool(_TABLE_NOTE_LINE_RE.match(ln))
        opens, closes = _quote_marks(ln)
        quoted = quote_lines_left > 0 or opens or "“" in ln
        if not past_note and not quoted and (
            _line_is_body_prose(ln) or _starts_wrapped_prose(lines, idx)
        ):
            break
        kept.append(ln)
        if opens:
            quote_lines_left = _QUOTE_SPAN_LINES
        elif closes:
            quote_lines_left = 0
        elif quote_lines_left:
            quote_lines_left -= 1

    # The 1500-char WINDOW, not the table, ended the text: the walk
    # used every line of a region the window clipped (no page break, no next
    # caption, no note, no prose stop) and the line waiting past the window is
    # still table-shaped. A cut table text is otherwise indistinguishable from
    # a complete one. Recorded, never repaired.
    if (not walk_stopped and note_end is None and ff == -1
            and body_end_hard == body_start + 1500 < len(raw_text)):
        tail = raw_text[body_end_hard:].split("\x0c", 1)[0]
        waiting = next((t for t in tail.split("\n")[1:] if t.strip()), "")
        if waiting and not _line_is_body_prose(waiting):
            record_fallback(
                "table_text_cut_at_window",
                detail=f"{getattr(cap, 'label', '?')} p{getattr(cap, 'page', '?')}",
            )

    # Note-anchor table-end (RC-T Layer-2, v2.4.97). A table's "Note:" /
    # "Notes:" footnote is, by academic-table convention, its LAST element.
    # Any text after the note paragraph is body prose that bled past the
    # table boundary — the caption-anchored region overshot the table end
    # and the per-line `_line_is_body_prose` gate (len >= 80) misses prose
    # that pdftotext WRAPPED into short (~48-char) lines, so it accumulates
    # here. Trim everything after the note's (possibly wrapped) paragraph.
    # This is FP-safe: legitimate table cells (hypotheses a/b/c, instrument
    # items) appear BEFORE the note; nothing legitimate follows it. Keyed on
    # the structural "Note: ... <sentence end>" signature, never paper
    # identity. `^Notes?[.:]` requires punctuation so body prose that merely
    # starts with the word "Note that ..." does not false-trigger.
    if not os.environ.get("DOCPLUCK_RCT_L2_BYPASS"):
        kept = _cut_after_note_paragraph(kept)

    # Trim trailing heading-like short lines that don't belong to this table
    # (the start of the next section). Two patterns are trimmed:
    #   * Title-Case headings without a sentence terminator
    #     (e.g. "Experimental design", "Discussion")
    #   * Numbered section headings like "3.2.3 H2: Relationship ..."
    #     even when they end with a period (their structure betrays them).
    while kept:
        last = kept[-1].strip()
        if not last:
            kept.pop()
            continue
        is_numbered_heading = bool(
            re.match(r"^\d+(?:\.\d+){1,3}\s+[A-Z]", last)
        ) and len(last) < 200
        # A short capitalised line with two or more numeric cells is a DATA
        # row ("Total   120   45.2 (3.1)"), not the next section's heading
        # (every row of a 10-row table was popped from the bottom).
        n_numeric = sum(1 for tok in last.split() if _NUMERIC_CELL_TOKEN.match(tok))
        is_titlecase_heading = (
            10 < len(last) < 50
            and not last.endswith((".", "!", "?", ":"))
            and last[0].isupper()
            and not last[0].isdigit()
            and len(last.split()) <= 6
            and n_numeric < 2
        )
        if is_numbered_heading or is_titlecase_heading:
            kept.pop()
            continue
        break

    snippet = "\n".join(kept)
    snippet = snippet.replace("\x0c", "")
    snippet = re.sub(r"­\s+", "", snippet)
    snippet = snippet.replace("­", "")
    cleaned_lines: list[str] = []
    for ln in snippet.split("\n"):
        s = re.sub(r"[ \t]+", " ", ln).strip()
        if s:
            cleaned_lines.append(s)
    result = "\n".join(cleaned_lines).strip()
    # Degenerate-prose guard (RC-T Layer-2, v2.4.97): drop a raw_text
    # fallback that is really body prose the region overshot into, so the
    # renderer emits a clean caption-only table instead of an
    # ``unstructured-table`` dump that duplicates Results/Discussion prose.
    # ``DOCPLUCK_RCT_L2_BYPASS`` reverts both Layer-2 additions (Note-anchor
    # + this guard) to HEAD behavior — used only by the FP-scan harness to
    # diff guard-live vs guard-bypassed over the full corpus.
    #
    # Each suppression RETURNS ITS REASON (2026-09-25). Until then all three
    # empty outcomes -- prose overshoot, page furniture, nothing at all -- left
    # the caller holding "" and no way to say which, so the table record could
    # only look empty, never state why (the `content_status` field).
    if not os.environ.get("DOCPLUCK_RCT_L2_BYPASS") and _raw_text_is_degenerate_prose(result):
        return "", "body_prose_overshoot"
    # v2.4.119: same suppression for a fallback that is ONLY page-break
    # furniture (next-page running header + page ordinal / date), with no
    # table cell content — jama_open_1 Table 2, a caption at a page foot.
    if _raw_text_is_page_furniture_only(result):
        return "", "page_furniture_only"
    if not result:
        return "", "no_text_after_caption"
    return result, None


def _figure_from_caption(
    cap: CaptionMatch,
    raw_text: str,
    next_boundary: Optional[int] = None,
) -> Figure:
    """Build a Figure dict from a caption match. bbox is unknown (zeros)."""
    return {
        "id": f"f{cap.number}",
        "label": cap.label,
        "page": cap.page,
        "bbox": (0.0, 0.0, 0.0, 0.0),
        "caption": _extract_caption_text(raw_text, cap, next_boundary),
    }


def _apply_placeholder(raw_text: str, captions: list[CaptionMatch]) -> str:
    """Replace each caption's line with ``[Label: caption]`` marker.

    Without pdfplumber we don't know the exact bbox of the table region; we
    mark only the caption line itself. The marker is shorter than the caption
    line so total text length doesn't grow.

    ``captions`` carry offsets into the rejoined shadow string, so the snippet
    is read there and the splice positions are translated back to ``raw_text``
    (they differ in length whenever a split caption was rejoined).
    """
    if not captions:
        return raw_text
    rejoined, to_raw = _join_split_captions_mapped(raw_text)
    items = sorted(
        ((c.char_start, c.char_end, c) for c in captions),
        key=lambda item: item[0],
        reverse=True,
    )
    # v2.3.0 Bug 4: bound each caption's snippet at the next caption's start.
    by_start = sorted(captions, key=lambda c: c.char_start)
    next_boundary_by_id: dict[int, Optional[int]] = {}
    for i, c in enumerate(by_start):
        next_boundary_by_id[id(c)] = (
            by_start[i + 1].char_start if i + 1 < len(by_start) else None
        )
    out = raw_text
    for start, end, cap in items:
        snippet = _extract_caption_text(rejoined, cap, next_boundary_by_id.get(id(cap)))
        # Build "[Label: caption]" marker. Use the snippet (already cleaned).
        if cap.label and cap.label in snippet:
            desc = snippet[len(cap.label):].lstrip(" .:—–-,")
        else:
            desc = snippet
        marker = f"[{cap.label}: {desc[:120]}]" if desc else f"[{cap.label}]"
        raw_start, raw_end = to_raw[start], to_raw[end]
        out = out[:raw_start] + marker + out[raw_end:]
    return out


__all__ = [
    "TABLE_EXTRACTION_VERSION",
    "TableTextMode",
    "StructuredResult",
    "extract_pdf_structured",
]
