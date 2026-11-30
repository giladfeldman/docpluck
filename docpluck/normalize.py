"""
Normalization Pipeline
=======================
Consolidated from ESCIcheck, MetaESCI, Scimeto, MetaMisCitations.
Each step is documented, versioned, and independently toggleable.

Levels:
  none     - Raw extracted text, no modifications
  standard - General-purpose cleanup safe for any use
  academic - Standard + academic-specific statistical expression repair
"""

import collections
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from enum import Enum

from .telemetry import fallback_scope, record_fallback


class NormalizationLevel(str, Enum):
    none = "none"
    standard = "standard"
    academic = "academic"


NORMALIZATION_VERSION = "1.9.84"  # v1.9.84 (2026-11-30, v2.4.163): W0s also examines a tiny font whose operator glyphs carry no code ("(cid:N)", emitted by pdftotext as a C0 control) or a number-form label ("¼"); SAGE SPPS minus and equals signs are recovered on two-origin evidence. Previous: v1.9.83 (2026-11-19, v2.4.162): A4 leaves a bracketed US-grouped number whole ("t(1,234.5)" was respaced to "t(1, 234.5)", a df pair it never was). Previous: v1.9.82 (2026-11-16, v2.4.161): T0 strips a paragraph as a table of contents only when most of its lines are contents lines (a Word file joined by single line breaks with one form blank "_______" was deleted whole; a form field with no page number is not a contents line); any step that leaves under half of a text of 1,000+ characters records normalization_step_removed_most_text, and a non-blank text left blank records normalized_text_empty; P0q on text without page breaks keeps a repeated line that a value follows (repeated_line_kept_value_followed); S6u never joins a line that is only a bare DOI to a number line under it (any case, any opener); the letter-marker scan cache is stored on the frozen layout. Previous: v1.9.81 (2026-11-13, v2.4.160): A1 statistic joins cross one line break only (a blank line is never crossed; a statistic left split by one is counted as a1_stat_split_by_blank_line_left), p/OR/CI/RR need a word boundary; a leading-dot value counts as a value-only line, looked up to 4 lines ahead; F0 counts each furniture line it deletes (f0_furniture_line_removed). Previous: v1.9.80 (2026-10-31, v2.4.157): W0p page- and token-bound, raised-sign exponents, word-attached footnote marks, ambiguous same-page copies left unmarked; S8m significance-mark rejoin; R2 keeps an inline digit between words. Previous: v1.9.79 (2026-10-29, v2.4.156): line-end hyphens restored in extract_pdf (one pdftotext -bbox pass); new steps W0u (digit-range hyphen), W0v (DOI hyphen), S6u (URL/DOI rejoined across a line), S0h (U+00AD that is the printed hyphen), P0t (running title on pages 2+); three-part compounds; reference numbers no longer glued to a DOI; more watermark patterns; ORCID URLs kept. Previous: v1.9.78 (2026-10-25, v2.4.155): the two-column reorder of interleaved pages (DOCPLUCK_COLUMN_CORRECT_GENERAL) is ON by default, behind a region plan: a page that is a table across the gutter, or two two-column blocks stacked apart or in different type, keeps pdftotext's order; a full-width table above or below the columns is read in place. The column crops also leave a rotated margin watermark to its own crop when a figure in the body carries a rotated axis title. Extracted text changes on reordered pages only (same words, new order). Previous: v1.9.77 (2026-10-24, v2.4.155): P0y drops a bare year that opens at least 3 pages and a quarter of them (the AOM verso running head "2020   Kim and Kim   585" left its year behind on 13-14 pages); the form feed stays, year cells inside tables are untouched. F0 also finds page footnotes set only slightly smaller than the body (9 pt under 10 pt), which the 1 pt body band had counted as body: the zone is a marker-led block of small print set apart by a gap below the lowest body-size line, in the lower half of the page, with no caption or table note in it (manifest: 3 Elsevier first-page note blocks move, nothing else). Previous: v1.9.76 (2026-10-24, v2.4.155): P1 RETAINS an acknowledgment / previous-version note it finds in the front zone (it deleted the note's first line and stranded the rest mid-Introduction) and sets it off as its own paragraph; the render labels it as a blockquote. P0 also drops the wrapped second line of the AOM copyright footer. Previous: v1.9.75 (2026-10-23, v2.4.154): F0 also strips running heads whose page number is fused into the line, and alternating (recto/verso) heads, but only within the first or last three lines of a page; the exact-repeat rule is unchanged. Previous: v1.9.74 (2026-10-14, v2.4.154): A4 turns braces into brackets only after CI wording (`d ∈ {1, 2}` is a set: 2 corpus sites restored, 10.1038/s41562-026-02417-4 and ieee-access-7); H0b joins a letter-spaced label pdftotext split in two when the layout prints it on one baseline (`article info`, 3 JESP papers); W0t gives a line-end fragment the text still prints hyphenated no licence (0 of 306 manifest firings change). Previous: v1.9.73 (2026-10-13, v2.4.153): W0t restores a compound hyphen pdftotext dehyphenated away (`selfreported` -> `self-reported`) only when the paper prints `A-B` inline, no layout word holds `AB` in a hyphen-free stretch, and the `A-` line ends cover every site of every compound starting `A`; 313 restorations over 101 manifest PDFs, 16 of them checked on the page (0 wrong). Previous: v1.9.72 (2026-10-09, v2.4.152): page numbers are decided on the RAW text (_pagination_verdict: own-block bare integer = page index + an offset shared by >=3 near-consecutive pages) and the late strip blanks only those lines -- table integers and raw data that chained like pages are no longer deleted (122 PDFs: 44 papers over their page count -> 0); the repeated-line once_per_page arm keeps a line followed by its value (table row labels); a page break rejoined across a split statistic lands before the statistic, never inside it; H0 keeps a banner-shaped line carrying a labelled statistic. Previous: v1.9.71 (2026-10-05, v2.4.150): no normalize rule changed; the TEXT it receives from extract_pdf did -- Linotype Pi fonts with no ToUnicode map (/H11005 ...) now decode as the font declares them (= < > + minus x alpha eta rho chi) instead of `!` `'` `&`. Previous:v1.9.70 (2026-09-28, v2.4.147): three changes to normalized text. (1) W0s: operator glyphs a publisher font labels as digits (`5` for `=`, `2` for minus) are corrected ONLY where the declared font is an operator-only repertoire AND every rasterized sample of that glyph is a bar shape -- two physical origins; otherwise passed through and counted. (2) The inferential CI-upper minus flip is retired at all four sites: a printed `[-0.52, 0.33]` is no longer turned into `[-0.52, -0.33]` (census: 4 firings, 0 correct). (3) S5a and S5b RETIRED -- U+FFFD is no longer rewritten to `eta` / `>=` / `<=` from the surrounding text, in normalize_text or in the render pass. Measured over all 9,988 repository PDFs: S5a 0 firings; S5b 20 firings in 6 papers, 15 correct (one paper) and 5 wrong (HAL cover pages, a blank DOI bracket became `<=`/`>=`). Previous: v1.9.69 (2026-09-25, v2.4.145): no normalize rule changed; the TEXT it receives from extract_pdf did — reference-list continuation pages are re-read left column then right, a column reorder is refused unless every non-space character survives (the released corrector duplicated digits), and the U+FFFD recovery is retired (an undecodable glyph now arrives as U+FFFD). Previous: v1.9.68 (2026-09-16, docpluck-review): _DOI_IDENTIFIER_IN_LINE and _BARE_DOI_IDENTIFIER_LINE (both new in v1.9.67) each restated the DOI grammar independently -- the very drift the comment on the first one warned against -- and disagreed on a doi:-prefixed short-form DOI ('doi:10/gt3vmw'): matched by _BARE_DOI_IDENTIFIER_LINE, missed by _DOI_IDENTIFIER_IN_LINE, which only recognised the short form after a doi.org URL prefix. Verified by printing both regexes' output on the same input, not inferred from reading. Both now derive from one shared _DOI_FULL_FORM / _DOI_SHORT_FORM pair. THIS VERSION MUST BUMP even though the change only widens one predicate used by an existing H0 exemption: a doi:-prefixed short-form DOI on a colon-introduced header-zone line now survives where it previously did not, so consumer text keyed on this string changes for that narrow shape. No corpus occurrence of the divergent shape has been found; this closes an unmeasured drift risk rather than a demonstrated corpus defect, and is recorded as such. // v1.9.67 (2026-09-12): a DOI on its OWN CONTINUATION LINE is reference DATA, and three rules were deleting it. P0's two curated DOI-line patterns fired document-wide on the strength of a comment that claimed "in-text DOI mentions ... never appear alone" -- false, because a reference whose DOI wraps is exactly that. Measured over 300 PDFs sampled random.Random(20260912) from a 10,049-PDF article corpus (297 English via tools/diag/_language.py; 1 spanish, 1 portuguese, 1 bilingual excluded and reported): they fired 649 times across 117 of 297 papers (39.4%) on a UNIQUE standalone DOI inside a References span, and 27 times in 2 papers on a genuine per-page journal footer -- 27/676 = 4.0% ACCURACY, the same arithmetic that condemned the EU-numeric rules and W0k. Verified at the primary source: 10.1525/collabra.138502 prints 133 DOIs and the academic render delivered 101, losing all 32 of its standalone-DOI lines (raw line 2217 is the wrapped tail of the entry ending "Sex Roles, 62(7-8), 520-531."). H0 contributed a THIRD route: its header zone is a flat 30-line cap with no content end-condition, so on a short document it reaches the bibliography and banner pattern 0 (generic bare publisher URL) deleted the short-form DOI line of a short QA fixture document on the "doi.org" host -- 6 references in, 5 DOIs out. THE GENUINE FOOTER IS NOT LOST WITH THEM: a journal stamps its own DOI on every page, so it RECURS, and P0r already strips on >= 3 standalone repetitions; _BARE_DOI_IDENTIFIER_LINE adds the shape there and was verified firing on real papers (10.1038/s41467-024-46784-w 19 lines -> 0, 10.24425/mms.2021.137706 7 -> 0), so it is not dead code. The line CONTENT is identical in both cases and can therefore NEVER separate them; recurrence can, and recurrence is what a running footer IS. Two H0 end-conditions added, each measured separately: no line inside a _find_references_spans span is header furniture, and a DOI-identifier line introduced by a colon-terminated lead-in is the object of a sentence (measured both ways over the same 297 papers: 4 of 5 real identifiers recovered, 1 of 120 masthead drops lost). THIS VERSION MUST BUMP even though the change mostly REMOVES rules: consumers store extracted text keyed on this string, so leaving it at 1.9.66 would make pre-fix and post-fix text indistinguishable in their store -- and the pre-fix text is missing published identifiers. WHY IT MATTERED DOWNSTREAM: a downstream citation pipeline feeds this render to its reference parser, so a reference that lost its DOI reached the database with doi: null and fell outside retraction coverage, with nothing erroring and no test going red; its end-to-end DOI-coverage assertion sat at 5 of 6 engineered identifiers and is 6 of 6 against the fixed render. Corpus re-measured after the fix: 649 reference-DOI losses -> 1, the single residual being 10.24072/pci.rr.101017.rev11 (a bioRxiv preprint URL with no colon lead-in), recorded rather than coded because one paper proves a shape exists and says nothing about prevalence. Pinned by tests/test_standalone_doi_line_is_reference_data.py, proved RED by re-inserting the two deleted patterns at runtime. PREVIOUS: # v1.9.66 (2026-09-08): W0g is UNWIRED from both of its text channels -- normalize_text and the render markdown post-process (it was never in the table-cell path; verified by grep, not assumed). It re-signed a bare positive decimal whenever a bracket in the same record "proved" a dropped minus, WITHOUT CHECKING WHICH STATISTIC THE BRACKET BELONGED TO: on korbmacher_2022_kruger the page prints `r(223) = -0.13 (p = .0498, 95% CI [-0.26, -0.0002])` and W0g published `p = -.0498`, a negative probability, plus `p = -.05` from the second occurrence. NOT a re-normalization curiosity -- the render call ran W0g over already-normalized markdown, i.e. a second pass, so render_pdf_to_markdown emitted both fabricated values on the FIRST render and every consumer of the .md received them. THE THREE TIERS directive (CLAUDE.md, 2026-09-06) names CI CONTAINMENT verbatim as forbidden evidence and W0g is CI containment by name; its signature is `text: str`, so it can never consult the rendered page. THIS VERSION MUST BUMP even though the change only REMOVES a rewrite: consumers store extracted text keyed on this string, so leaving it at 1.9.65 would make text produced BEFORE and AFTER the fix indistinguishable in their store. W0b, W0d, W0q, W0h and W0m are DELIBERATELY UNTOUCHED -- a family verdict must be tested per member, and the recorded "W0b/W0d/W0g fire 0 times in 226 papers" is WRONG for W0b and W0d, which recover 62 real minus signs on efendic_2022_affect. The definition is kept and unwired, not deleted. Pinned by tests/test_w0g_must_not_fabricate_a_negative_p_value.py, watched RED first. ALSO IN 1.9.66: G5c2_split_numbered_heading_rejoin is now IDEMPOTENT BY CONSTRUCTION -- it emits `N. <Heading>` and its own output was eligible as its own input, because the stacked-orphan guard only saw a BARE `^N.$` and lookup_canonical_label strips one leading number, so `6. References` still qualified as a target and a stray `3.` above it was glued on, giving `3. 6. References`, which resolves to None and makes the section partitioner lose the heading. That single shape was the ENTIRE remaining content of the corpus idempotency gate (efendic_2022_affect, am_sociol_rev_4, nat_comms_3, bmc_med_4), with digit counts IDENTICAL across all four -- a digit-delta check could never have found it. Pinned by tests/test_g5c2_must_not_stack_two_heading_numbers.py, watched RED first. // v1.9.65 (2026-09-08): W0i, W0k and W0l are UNWIRED from all three default text channels -- normalize_text, the render markdown post-process and the table-cell path. They rewrote a printed digit 3 into a multiplication sign on inferential evidence alone, which the THREE TIERS directive classes as a FILE LIE and forbids correcting silently; measured over 101 PDFs W0k fired on 5 papers and DESTROYED a real published token in 4 of them (HapMap3 -> HapMap *, ASL TO3 -> ASL TO *). THIS VERSION MUST BUMP even though the change only REMOVES rewrites: consumers store extracted text keyed on this string (e.g. `corpus-text__docpluck-norm@1.9.57.txt`), so leaving it at 1.9.64 would make text produced BEFORE and AFTER the fix indistinguishable in a consumer's store -- and a confirmed corrupted store exists (10.1038/s41562-024-02076-3 holds both `HapMap3 SNPs.` and `HapMap *`). The definitions are kept and unwired, not deleted. Pinned by tests/test_w0k_must_not_destroy_real_digits.py, all five watched RED first. // v1.9.64 (2026-09-02): `page_numbers_stripped` is an exact occurrence count and `headers_removed` is retired -- the two keys the 2026-08-22 telemetry blocker (ask 114401Z) was measured on were still CHARACTER DELTAS after the v1.9.63 sign/dash/quote `count=` work: two-digit page numbers reported 2x, three-digit 3x, and `headers_removed` fired on zero-header documents because the S9 `_track` reused the `before` snapshot captured for P0, republishing P0's page-number characters under a second key. P0 now counts the lines its helper blanked (line count preserved by construction; zip(strict=True) makes any future violation loud); the S9 4-digit blanking counts its own blanked lines and reports them under `page_numbers_stripped` -- the kind of thing it actually removes -- so `headers_removed`, which no site writes truthfully, is no longer written at all (absent reads as 0 downstream, which is the true value: this path never removed a header). Text output is byte-identical -- the change is observation only, pinned by tests/test_page_number_telemetry_is_an_exact_count.py, written red first. // v1.9.63 (2026-09-01): THE WATERMARK ARM'S "ACCEPTED RESIDUAL" WAS FOUR RED TESTS, AND THE SIGNAL THAT CLOSES IT IS NOT POSITIONAL. v1.9.62 reinstated the arm on page coverage and DOCUMENTED, in code and in a test named `test_the_residual_is_real_and_is_documented_not_denied`, that a table row label at >=90% page coverage would still be deduplicated -- reasoning that "at that coverage no POSITIONAL signal separates a table label from a watermark". The reasoning was true and beside the point: it only ever looked at position. The cost was not hypothetical -- it left FOUR tests red in `test_page_gate_never_deletes_the_last_copy.py`, the file whose entire purpose is to pin that this gate never deletes data, and the release was reported as verified with them red. They were found by a repository-wide sweep, not by this stream. TWO TYPOGRAPHIC SIGNALS CLOSE IT. (1) NOT FOLLOWED BY ITS OWN VALUE: a table ROW LABEL is followed by the number it labels, so deleting it orphans that number -- the exact harm rule 0g names -- while an overlay is followed by whatever the page held. Measured: `Author Manuscript` is followed by a bare value on 0 of 220 (ieee_access_2), 2 of 92 (ieee_access_alt) and 2 of 112 (10.1525/collabra.19525) occurrences, against 5 of 5 for `Number of trained architectures` and 7 of 9 for `Performance metric` on the REAL ieee_access_5, and 20 of 20 for the adversarial spread-table fixture. Two orders of magnitude apart, so the 0.50 threshold sits in the gap rather than on an edge. Shipped as the named `_value_followed_fraction` so its test pins the SHIPPED rule rather than a retyped pattern. (2) MODAL COPIES PER PAGE >= 2: a watermark repeats WITHIN a page, which is the only reason this arm exists. The adversarial header-above-title prints the string twice on page 1 and ONCE on every page after, so its modal per-page count is 1 and its max_per_page of 2 comes from one page; the real watermarks are modal 4 on 100% of covered pages. A line whose typical page carries one copy is a RUNNING HEADER, and the once_per_page arm correctly declines it. Grok 4.6 (xai) named this shape on 2026-08-28 as a reason to delete the arm and was right that the arm reached it; it no longer does, and nothing is removed at all rather than all-but-one. PER-PAGE UNIFORMITY was measured as a candidate gate and REJECTED, and that finding stands: the synthetic worst case is uniform too (4 copies on 5 of 5 pages), so it separates nothing. AND THE TEST FIXTURE WAS WRONG, which is why nothing caught this sooner: `_paginated_doc` emits `marker / "" / "%0.3f" / ""`, a value directly under every copy -- the TABLE ROW LABEL shape. Two tests used it to assert the arm FIRES, so the file's entire positive direction was pinned on the shape the arm must refuse. It is kept for the negative tests, where "a row label must survive" is exactly what it should model, and a new `_overlay_doc` models a genuine overlay. Real-paper effect unchanged: ieee_access_2 still promotes `## V.: SUPPLEMENTARY INDEX`, still removes 219 of 220 watermark copies, and all 7 real table labels across ieee_access_5/6/10 keep every copy. See tests/test_watermark_arm_is_gated_on_page_coverage.py. # v1.9.62 (2026-08-29): THE WATERMARK ARM IS BACK, GATED ON PAGE COVERAGE RATHER THAN ON A RAW COUNT -- AND A ZERO MEASURED THE INSTRUMENT AGAIN. v1.9.61 deleted the `count >= 20` arm on a reproduced Grok 4.6 (xai) finding that it deduplicated TABLE CONTENT, and set the conditions for reinstating it: "a discriminator that encodes the measured shape (present on essentially every page), not a raw occurrence count -- and gather more than one positive first". Both are met and all three stated reasons for the deletion were RE-TESTED, none surviving. (1) WHAT THE DELETION COST, which is what forced the re-test and was not visible when it was taken: with no arm, ieee_access_2.pdf retains all 220 copies of "Author Manuscript", one of which sits between a paragraph and the heading `V.: SUPPLEMENTARY INDEX`, which is therefore never promoted. That is SECTION STRUCTURE reaching the sectioning consumers -- so the deletion note's asymmetry argument ("furniture that survives is VISIBLE and reversible") did not hold here: the loss was neither, and it was caught by a test, not by a consumer. (2) THE DISCRIMINATOR IS PAGE COVERAGE and the classes separate with no overlap. Measured over the 10 IEEE test PDFs plus 10.1525/collabra.19525: WATERMARKS at ratio 0.96-0.98, each exactly 4 copies on EVERY covered page (ieee_access_2 220x on 55/56; ieee_access_alt 92x on 23/24; collabra.19525 112x on 28/29), against TABLE CONTENT at ratio 0.06-0.22 (`Performance metric` 9x on 4/18; `Feature Categories` 7x on 3/18; 9 more, none above 0.22). (3) THE LABEL THAT CONDEMNED THE ARM IS IN THE SECOND BLOCK. `Number of trained architectures` occurs 5 times on 3 of 18 pages of the real paper -- ratio 0.17. The reproduction that deleted the arm was a SYNTHETIC document built to the reported shape; the shape is reachable and the paper is not an instance of it. Rebuilding it here took two attempts: the first fixture reported UNTOUCHED on all three trees INCLUDING one with the original arm restored, because S8_line_break_joining merged the label into the next line before the strip ran. A probe that does not reach the branch reports a clean run; asserting the arm FIRED is what caught it. (4) DENOMINATOR, measured separately from the shape: over 200 papers strided from the 9,888-PDF repository (198 extracted OK) this gate selects ZERO lines -- and that zero was checked against a KNOWN POSITIVE before being believed, the identical filter firing on 3 of 3 known watermark papers and 0 of the 8 other IEEE papers beside them. (5) THE RESIDUAL IS STATED, NOT ENGINEERED AROUND: a table label repeated several times per page across >=90% of a document would still be deduplicated. Built synthetically it DOES fire; it was not found in any of the 198 real papers. Accepted because at that coverage no POSITIONAL signal distinguishes it from a watermark -- that IS the definition of one -- and because the damage is bounded three ways: rule 0g spares the first copy in document order, `_carries_statistical_content` refuses anything carrying data, and every removal is named per line in `repeated_line_stripped:watermark_every_page`. Per-page UNIFORMITY was measured as an extra gate and REJECTED: the real watermarks are perfectly uniform, but so is the synthetic worst case, so it separates nothing the ratio has not. See tests/test_watermark_arm_is_gated_on_page_coverage.py, whose 14 cases were watched with the arm removed: the 3 real watermarks and both synthetic arm cases go RED while all 7 real table-content cases stay GREEN in both states. # v1.9.61 (2026-08-28): THE PAGE GATE DELETED AN ARTICLE TITLE, AND ITS PAGE MAP WAS WRONG FOR HALF OF ALL BOUNDARIES. v1.9.60 was blocked pre-tag by a three-provider consult (sol/openai, sonnet/anthropic, grok/xai); every finding below was reproduced locally before it was acted on, and one reviewer claim was reproduced and found WIDER than reported while another needed three attempts before the probe reached the branch under test. (1) PAGE ATTRIBUTION. `_page` was incremented AFTER the line was recorded, while pdftotext glues the page separator to the FIRST LINE OF THE NEW PAGE -- so the first line of page N was filed under page N-1, and the first line of a page is exactly where a running header sits. On a 6-page header the map came out [1,1,2,3,4,5], giving max_per_page 2 instead of 1, so the once-per-page arm did NOT fire and all six copies survived: the gate failed at its own purpose while staying live on footers and on table content, the two error directions it exists to separate. Measured over a 70-paper strided sample (tools/diag/form_feed_page_attribution_census.py): of 994 form feeds, 70 (7.0%) sit alone on their line and are HARMLESS -- strip() empties the line so nothing is recorded -- 415 (41.8%) are glued to a line outside the 15-120 candidate band and cost nothing, and 509 (51.2%) are glued to a RECORDED candidate and corrupt the map. An independent 36-paper sample gave 1122/2218 (50.6%). NOT 93% and not 100%: those figures answer "how many are glued" and "how many have nothing before them on their line", and only the 51.2% bounds the fix. (2) RULE 0g, ALL-OR-NOTHING. The strip took EVERY copy of a repeated line. On 10.1001/jamanetworkopen.2023.39337 the title "Effect of Time-Restricted Eating on Weight Loss in Adults With Type 2 Diabetes" occurs 13 times -- twelve running headers and, on page 1, the TITLE BLOCK, which the text layer shows sitting between the article-type banner `Original Investigation | Nutrition, Obesity, and Exercise` and the subtitle `A Randomized Clinical Trial` plus the author list. All thirteen went and the paper shipped with NO TITLE, with nothing in `changes_made` naming it. The FIRST copy in document order now always survives: where a content instance exists it PRECEDES the furniture derived from it, where every copy is furniture the cost is one visible challengeable line, and document order is stable under line removal -- which also makes the step idempotent by construction, since pass 2 sees one occurrence and fails the count>=5 floor. A CLEVERER SURVIVOR RULE WAS BUILT AND REFUTED and is recorded so nobody rebuilds it: "furniture travels with furniture" (score each occurrence by how many neighbours are unique) TIES TWELVE occurrences on the JAMA title and cannot pick it, while on 10.1098/rsos.182237 it separates cleanly and picks a copy sitting in the REFERENCES section. Wrong in both directions at once. (3) FOUR MORE FORM-FEED EATERS, and then three more found by census. v1.9.60 fixed five line-dropping sites; these are SUBSTITUTION and STRIP sites its sweep could not reach. A1 spells every gap with the regex whitespace class, which matches U+000C: ALL SEVEN reachable patterns lose the boundary, not the one the findings doc demonstrated. A1 is now page-scoped BY CONSTRUCTION (split on the form feed, edit within each page, rejoin) rather than by a hand-narrowed class in ten places -- measured cost, 1 of 524 firings (0.2%) straddles a page break, and that one is a `p =` at the foot of one page joining its value at the head of the next, the shape a rejoin is least entitled to assume. The FINAL `out = t.strip()` ate a boundary on 70 of 70 papers, because pdftotext ends every document with one; four papers leave normalization with 2-3 form feeds and two sit at exactly 2, where losing one drops them below the `>= 2` paginated threshold and into the unstable line-index fallback this release exists to retire. T0 (_strip_toc_dot_leader_block) loses it at TWO sites, the dropped-paragraph `continue` and the leading-blank trim, since a form-feed-only paragraph strips to the empty string. P1 (_strip_frontmatter_metadata_leaks) loses it at its drop `continue`. F0's FOOTNOTE branch never called `_drop()` while the header/footer branch four lines above it does -- and a footnote is by definition the LAST content on its page, so the separator it consumed is a boundary more often than not. LateJoin and A4 keep their boundary through a new shared `keep_break_in_rejoin`, which re-emits it BEFORE the rejoined token: these sites CANNOT be page-scoped, because crossing the break is the whole point of them, and emitting the boundary INSIDE the statistic would hand consumers a token no paper printed. Corpus effect over the 70-paper sample: form feeds retained 393/994 (40%) at HEAD -> 829/994 (83%), and papers left at ZERO page boundaries 17 -> 0. The 160 still removed are ONE deliberate, documented site -- R3 collapses the page-break junction inside a bibliography so a reference entry split across a page rejoins -- and are left alone rather than swept in. (4) PER-LINE TELEMETRY. A character delta cannot say WHAT vanished; the title's disappearance was invisible in `changes_made`, and the differential that eventually caught it had to re-run two builds of the library over the same corpus. The strip now records `repeated_line_stripped:<arm>` per removed copy and `repeated_line_last_copy_kept` for the copy spared, both with the line text as the detail -- routed through the existing `record_fallback` channel that `normalize_text` already holds open and `batch.py` already copies onto ExtractionReport, because a NEW report field would need plumbing at every serialization layer and the last three telemetry fixes in this file each stopped one layer short of a consumer. THE `count >= 20` WATERMARK ARM WAS DELETED IN THIS VERSION -- and this sentence previously claimed the opposite ("WHAT DID NOT CHANGE ... nothing here licenses either keeping or removing it"), which was true of an earlier draft and stale by the time the code shipped. CORRECTED 2026-08-29; 1.9.61 was never released, so the record is amended rather than struck. The arm's zero across the 70-paper sample measured the INSTRUMENT: that corpus contains none of the three papers that exercise it. See v1.9.62. NEITHER GATE ANYONE WOULD REACH FOR CAN SEE THE TITLE DEFECT: the deletion is perfectly idempotent -- pass 1 and pass 2 byte-identical with the title absent from both -- and the canary's --quick paper is byte-identical under both versions, with none of its 8 configured papers showing the signature. Both run honestly and are blind. See tests/test_page_gate_never_deletes_the_last_copy.py, whose nine fixes were each reverted in isolation and watched RED. # v1.9.60 (2026-08-25): A REPEATED LINE IS FURNITURE BECAUSE OF WHERE IT SITS ON THE PAGE, NOT HOW FAR APART IT SITS IN THE FILE -- and `changes_made` now publishes a COUNT rather than a character delta. (1) THE REPEATED-LINE STRIP was gated on `min(gaps) >= 20`, the minimum LINE-INDEX distance between occurrences, as a proxy for "once per page". The proxy is not stable under line removal and its own comment predicted the failure ("causing idempotence drift when pass 2 has a shorter input"). MEASURED on ieee_access_5: the table column header `Performance metric` appears 9 times on pass 1 at [521, 545, 582, 651, 682, 972, 978, 1032, 1040] -- two tight pairs at the tail give min_gap 6, so it is KEPT; other steps then delete those four tail occurrences, so pass 2 sees five well-spaced ones, min_gap 22, and DELETES ALL FIVE, losing the label that says what the numbers underneath it are. No threshold fixes this: min-gap over a shrinking occurrence set is not monotone. The gate is now the PAGE DISTRIBUTION -- a line is furniture only if it occurs on >= 5 distinct pages AND either at most once per page (running header/footer) or >= 20 times (a watermark that repeats within each page). A line's page is a property of the document, so deleting other lines cannot move it. Over the 21-paper strided sample the two classes separate with NO OVERLAP: 16 running headers (5-21 pages, 1 per page) and 4 watermarks (on every page) against 13 lines of TABLE CONTENT the old rule was DELETING -- `Number of trained architectures`, the values 100/200/0.18/2/3/4/8, `Total`, `Other`, demography_3's 21 `***` significance markers (19 of them on ONE page, taken by the `count >= 20` path) and maier's 26 `X` marks (ALL on one page). So this was never only an idempotency bug. (2) THAT GATE NEEDED THE PAGE BOUNDARIES BACK, and five steps were destroying them: P0_page_footer_strip (113 form feeds over the sample), P0r_recurring_running_header_strip (74), S9_header_footer_removal (9), H0r and G5c2 (1 each), each dropping a whole line with a bare `continue` and taking the form feed glued to it. This is L-052's class, whose promise had been made three separate times in three LOCAL implementations -- and the sites that had not made it were the ones nobody had looked at. One shared `keep_page_break` / `page_break_residue` now defines it once. Corpus effect: 371 raw form feeds -> 85 (23%) at HEAD -> 290 (78%), and papers left at ZERO page boundaries 11 of 21 -> 0 of 21. (3) DELETE FURNITURE, NEVER DATA (rule 0g) is now actually consulted by the repeated-line strip, which never called `_carries_statistical_content`. It had to be: with the page gate in, `j_health_soc_behav_1`'s figure note `Note: Whiskers indicate 95% confidence intervals. N = 136,739 (women = 68,993, men = 67,746). Data are from the` sits once under each of five figures on five pages and is indistinguishable from a running footer BY POSITION. Its wrapped second line is caught by widening the data-source-caption marker so the year may sit anywhere inside the parenthesis group (`(Release 22, years 2001-2023)`), the same survey-plus-year-range shape that marker was written for. HEAD-vs-fix over the sample: 34 furniture lines newly removed, 10 lines recovered, ZERO lines of data lost, corpus non-idempotency 1 -> 0. (4) `NormalizationReport._track` takes an explicit `count=`, wired at W0g / W0q / W0h -- the three rules whose sum effectcheck publishes as `upstream_sign_rewrites`. NO PUBLISHED VALUE WAS WRONG, and this is stated plainly because the first draft of this entry claimed one was: measured over the 21-paper corpus the family fires on ONE paper reporting signs=6 delta=6, and ZERO papers diverge. What changes is that the agreement was a COINCIDENCE OF WHITESPACE and is now a contract. `changes_made` held `abs(len(before) - len(after))`, which for this family is the whitespace normalisation, and that equals the number of minus signs re-attached only when there is exactly one stray space per bound: `[- 0.58, - 0.18]` gives delta 2 / signs 2, but `[- 0.58 , - 0.18]` gives delta 3 / signs 2 and `[- 0.58,   - 0.18]` gives delta 4 / signs 2. Neither divergent shape occurs in the corpus -- they are arithmetic probes, not prevalence claims -- and that is the point, because a latent divergence never announces itself. This is exactly the closure ESCImate's 2026-08-22 notice asked for: "exactness here rests on a property of the RULES, not of the metric". THE UNIT IS MINUS SIGNS ATTACHED TO A NUMERAL, uniform across the three rules, because one W0q firing repairs one bracket and can attach TWO signs -- a per-firing count was drafted first and reports 3 on that paper where the truth is 6, the mirror error. `_track` never INVENTS a count: a call site supplies one or the character delta stands unchanged. `changes_made_by_step` stays a character delta by design. See tests/test_changes_made_is_an_exact_count.py and tests/test_repeated_line_strip_is_page_scoped.py. # v1.9.59 (2026-08-22): A PAGE NUMBER IS IN THE MARGIN; A BARE INTEGER IN THE BODY IS A VALUE. The standalone-page-number strip was one MULTILINE substitution with no page context, so it deleted EVERY line whose whole content was a 1-3 digit integer -- and pdftotext emits a narrow numeric table column as ONE CELL PER LINE. It was silently selective: `-4`, `0.5` and `1000` never matched, `0`, `4` and `999` always did. MEASURED on 10.1136/bmj-2024-080924 (BMJ) supplementary appendix Table S1 p6, row "Number of Advancement Maneuvers (attempt #2)": the paper prints a coefficient of `0` with `(-1.5 to 1.5)` and `p = 0.999`, and we delivered the interval and the p-value WITH NO ESTIMATE -- worse than a wrong number, because an interval attached to nothing cannot even be attributed. This is the real content of ESCImate `2026-08-09/DP-14`, which both sides had diagnosed as a "column-major dump"; the source text layer is row-major and complete, and this rule punched the holes. The gate is TYPOGRAPHIC: a page number is drawn in the margin, so it must be among the first or last 2 non-blank lines of its page. A SECOND gate strips a PAGINATION RUN wherever it sits -- `value - page_index` constant across >=3 distinct pages -- because a two-column PDF puts the number mid-stream in pdftotext reading order (10.1016/j.jesp.2009.12.010 prints `495` between "non-agree-" and "ment and the status quo"); a table column cannot satisfy that, its integers sit on ONE page. Corpus effect over the 26-paper baseline, old rule vs new: 1,228 bare-integer lines RETAINED, 1,104 still stripped, and the LINE COUNT is identical on all 26 papers -- the parity v1.9.57 was measured against. Site census: 345 margin vs 1,987 body-interior sites in 26/26 papers, 239 of them beside an interval or a p-value (tools/diag/page_number_strip_blast_radius.py --baseline). The step had NO count, NO changes_made key and NO log line; it now tracks P0_standalone_page_numbers / page_numbers_stripped. A first draft of the fix recomputed the margin band after each removal, which promoted the next line into it and erased a table column of `1 2 3 4 5` inward -- caught by its own test, not by reading. ALSO: NormalizationReport.changes_made now ACCUMULATES instead of overwriting (three rules write dropped_minus_signs_recovered and three write minus_signs_recovered, so only the last survived; filed by ESCImate 2026-08-21 §4, who had to publish upstream_sign_rewrites as a LOWER BOUND), and the new changes_made_by_step records every changed step INCLUDING length-neutral ones -- a `2`->`-` glyph substitution has a delta of zero, so the rules this metric exists for were the ones most likely to vanish from it. See tests/test_page_number_strip_never_deletes_data.py and tests/test_changes_made_accumulates.py. # v1.9.58 (2026-08-21): A RUNNING HEADER'S DEBRIS MUST NOT VETO THE HEADING AFTER IT. v1.9.57 recorded that ONE stray U+0008 BACKSPACE made a running header unequal to its layout-channel twin and therefore unstrippable, and fixed it -- inside the F0 COMPARISON KEY only (_NONSPACE_CTRL_RE, used solely by _key). The character stayed in the EMITTED text, where an unrelated rule then landed on it: sections/annotators/text.py::_prior_paragraph_is_sentence_terminated walks back over space/tab/newline and requires the character underneath to be in '.!?/'. On 10.3389/fvets.2025.1645266 (PMC13137375) p2 the header arrives as FORMFEED + 'Abuna et al.' + BACKSPACE, so the walk lands on the BACKSPACE, the guard says the prior paragraph is unfinished, and the heading '1 Introduction: the need for regenerative solutions in reproductive medicine' is never emitted. Because partition_into_sections fills each span to the NEXT matched heading, the preceding KEYWORDS span then swallowed 69,849 characters -- the whole article. NEW STEP C0 _strip_furniture_controls, run BEFORE F0 so the comparison key and the output are ONE rule rather than two. THE CLASS IS ONE CHARACTER WIDE, AND MEASURED: over the 30-paper held-out PMC corpus all 33 U+0008 occurrences carry the identical context PERIOD + BS + NEWLINE (trailing furniture) and ZERO carry the overstrike signature (x)BS(x), so no doubled letter can be manufactured -- a reviewer predicted exactly that regression and the corpus refuted it. THE OTHER 16 CONTROL CHARACTERS ARE NOT FURNITURE AND ARE NOT STRIPPED: they are corrupted content glyphs (Schri<02>macher = Schrittmacher; No<04>allsanitat = Notfall...; A<03> -B<03> helices), and deleting them would destroy text. They are COUNTED instead, in the new NormalizationReport.residual_control_chars, because a known limitation written down without a measurement is an unpaid debt rather than a disclosure -- 49 of them live in 16 of the 30 papers. Measured knock-on, pinned by a test: with the BACKSPACE gone, H0's banner strip can finally match the header line it was always meant to catch, so the with-BS and without-BS inputs converge. Arena effect (offline harness, 30 held-out PMC papers): the body-label slice mean rises 0.7681 -> 0.7910 and PMC13137375 alone goes 0.0761 -> 0.7627. See tests/test_furniture_control_chars.py.  # # v1.9.57 (2026-08-20): A PAGE NUMBER IS FURNITURE; A PAGE BOUNDARY IS STRUCTURE. The standalone-page-number strip was `^\s*\d{1,3}\s*$` under MULTILINE, and the whitespace class matches THE FORM FEED - so the rule could consume the page break standing beside the number it deleted. Wrong since it was written, held latent by a running footer sitting between the two; anything that stripped that footer took every form feed with it, and with them the `\n\f\f\n` marker separating the footnote appendix, folding it back into the body. TWO BASELINE PAPERS WERE ALREADY IN THAT STATE AT HEAD - 10.1016/j.jesp.2021.104154 and 10.1016/j.joep.2020.102350 report 15 and 18 footnotes through report.footnote_texts while the returned string carries no appendix at all. Measured over the 26-paper baseline against a git worktree of the prior tree, extracted in separate interpreters: 0 lines removed, 0 added; 16 papers gain page breaks (+1..+17); 2 appendices restored (0 -> 1,288 and 0 -> 2,165 bytes); 0 papers worse on any metric. Shipped as the named `_strip_standalone_page_numbers` so its test pins the SHIPPED rule, not a retyped pattern; the form feed is CAPTURED and restored rather than excluded, because a page number is often the first thing on a new page and excluding it stopped those lines matching at all. `_drop()` keeps the same promise inside F0's strip loop. See LESSONS L-052. # v1.9.56 (v2.4.134): THE EVIDENCE EACH REPAIR RESTS ON IS NOW DECLARED, AND ONE RULE STOPPED FABRICATING A SECOND MINUS SIGN. (1) `_ALREADY_SIGNED` is a ONE-CHARACTER lookbehind, so it refused `-0.38` and ACCEPTED `- 0.38`: on a DETACHED sign W0g read a bare-positive estimate, proved it negative from the CI, and emitted `d = - -0.38` - a double-signed effect size no paper printed. The comment above `_SIGNED_DASHES` records that `-2.68 -> --.68` already happened once and that "the fix then covered the one dash form in front of us"; it covered the ATTACHED form. Caught by the idempotency corpus gate, not by reading the rule. (2) W0q: `recover_dropped_minus_ci_upper_in_text` existed ONLY in the table channel, so a CI written in a results SENTENCE never met it - confirmed against the rasterized page of 10.1016/j.jesp.2021.104154 p13, which prints `d = -0.38, 95% CI [-0.58, -0.18]` while pdftotext detaches every minus. 3 brackets in 1 of 26 baseline papers, and the containment arithmetic repaired 0 of them (it had grabbed `S.D = 1.43` as the "estimate"). (3) That rule now splits TYPOGRAPHIC from INFERENTIAL: a DETACHED DASH is a glyph the renderer emitted and the comma proves it is a sign rather than a range separator, so group 5 - captured since the rule was written and never read (register O5) - finally decides. The containment arm is KEPT because chan_feldman_2025_cogemo Table 9 row 2bii has no dash and only the arithmetic recovers its published -0.33, but it is now DECLARED via `ci_upper_minus_inferred_from_containment`. (4) O10: `_recover_estimate_column_via_ci_column` treated any negative bound as proof of the 2-for-minus corruption - including bounds `recover_corrupted_minus_signs` had manufactured one line earlier. It now fires only on a bracket THIS pass actually repaired. (5) O8: W0j signature B is labelled INFERENTIAL in the code and records every firing; W0p records its positional pairing. (6) `NormalizationReport.fallbacks` - every `record_fallback` inside normalization was outside `extract_pdf_structured`'s window and therefore write-only, INCLUDING the ambiguous-pairing refusals added in v2.4.133 to make W0h/W0m observable. # v1.9.55 (v2.4.133): THE LAYOUT-GATED REPAIRS STOP ASSIGNING THEIR EVIDENCE POSITIONALLY. W0h/W0m proved "N glyphs of shape X are corrupt" in pdfplumber's stream and then rewrote the first N matching tokens in pdftotext's stream, document-wide with no page key - so a glyph proven on page 7 licensed flipping a token on page 2. REPRODUCED, not reasoned about: with a decoy `q = .428` prepended to the W0h source paper (ar_apa_j_jesp_2009_12_011), the old code flipped the DECOY and left the genuine coefficient corrupt - one number fabricated, one missed. Each evidence site now carries its own page and its own layout line text, and pairing REFUSES (recording `w0h_ambiguous_pairing_refused`) when the context cannot separate candidates, because pass-through is reversible for the consumer and a rewrite is not. Page-INDEX scoping was measured and rejected: by the time W0h runs the text holds 7 form feeds for a 12-page document, so aligning text page k to layout page k is an off-by-k that produces a confidently WRONG pairing rather than an empty one. W0m was the worse of the two - it counted beta glyphs and flipped the first N `b = <anything>` WITHOUT requiring the coefficient to match, so a beta proven on one page could relabel a genuine unstandardized `b` (a different statistic) elsewhere; the coefficient is now part of the identity. See tests/test_w0h_pairing_is_identity_based.py and docs/OVERHAUL_REGISTER.md G5. # v1.9.54 (v2.4.130): THE SEPARATION OF DUTIES, EXECUTED. Three rules that repaired the PAPER rather than canonicalising NOTATION are DELETED, together with the guard that existed only to serve them. A2 (dropped-decimal repair, `p = 38.` -> `p = .38.`) had NO CITED PAPER anywhere in its code; asked for one, BOTH of its firing sites across 297 English papers turned out to be the paper's own error, rasterized: 10.1177/0146167210380928 p13 prints `B = -0.28, SE = 0.31, p = 38.` and 10.1016/j.jesp.2016.11.001 p7 prints `t(186) = 3.90, p = 001`, each with correctly-dotted numbers on the same line. W0n (`p < 05` -> `p < .05`) is deleted in BOTH channels because its premise is false: the SAME shape has OPPOSITE OWNERS in two real English papers - 10.1016/j.jesp.2009.12.011 p3 PRINTS `p < 05` (the author dropped it; advance 2.00pt vs 3.90pt at a dotted site on the same page, no rect/curve/line in the gap) while 10.1177/0956797613482946 p6 PRINTS `p < .05` and our OCR text layer lost it. A calibrated layout-advance gate (0.51 vs 0.99) was built and REFUTED: Dong p6 is a SCAN whose char boxes come from an OCR engine, so the gate manufactures its own evidence for the exact case it exists to catch. Under irreducible ambiguity the default is PASS-THROUGH, because pass-through is reversible for the consumer and a repair is not. A3a (thousands strip) is deleted because ITS PURPOSE EVAPORATED: its own comment said it strips "so A3 sees the already-clean integer and leaves it alone", and A3 was deleted in v2.4.129. It also produced 1000x errors - 10.1177/0956797620935584 Table S2 p24 prints a Satterthwaite df of `185,178` (fractional by construction, i.e. 185.178) and we delivered `185178`; the collision is STRUCTURAL, since its discriminator is satisfied by construction for any comma-locale number with a 3-digit integer part and 3-decimal precision. It made the library answer one input THREE ways (standard preserved, academic+preserve_math_glyphs counted-but-preserved, academic stripped), and ITS TELEMETRY SAID THE OPPOSITE OF WHAT IT DID: step `A3a_thousands_separator_protect`, metric key `thousands_separators_preserved`, operation `.replace(",", "")` - a false all-clear, which is worse than silence because silence invites a check. ALSO IN THIS RELEASE, the biggest finding of the audit and one that indicts its own framing: THE RENDER CHANNEL DELETES PUBLISHED STATISTICS. The numeric rules were audited exhaustively; the same question was never asked of render.py, which is the channel that reaches the user. Measured on the baseline corpus, 10.1017/s1930297500009189 lost an ENTIRE published-results sentence (two correlations, a Hotelling's t, three p-values, two confidence intervals) to `_suppress_inline_duplicate_table_captions`, and 10.1001/jamanetworkopen.2023.48333 lost a hazard ratio `1.31 (1.20-1.44)` to `_strip_phantom_camelot_tables` - with NO count, NO key in changes_made and NO log line, because render_pdf_to_markdown() chained 54 `md = fn(md)` calls and returned a bare str. Fixed: `_carries_statistical_content` guards every deleting step (delete FURNITURE, never DATA, all-or-nothing per run), and an opt-in `RenderReport` gives the channel telemetry for the first time. See docs/SCOPE.md, LESSONS.md L-032, and tests/test_render_never_deletes_published_statistics.py.

# The characters S4 and S5 rewrite, declared ONCE so the count and the
# substitution cannot drift apart. Two copies of one character class is the
# defect this project calls "one concept, one table".
_S4_DOUBLE_QUOTE_RE = re.compile("[" + "".join(chr(c) for c in (0x201C, 0x201D, 0x201E, 0x201F, 0x2033, 0x2036)) + "]")
_S4_SINGLE_QUOTE_RE = re.compile("[" + "".join(chr(c) for c in (0x2018, 0x2019, 0x201A, 0x201B, 0x2032, 0x2035)) + "]")
_S5_DASH_CHARS = tuple(chr(c) for c in (0x2212, 0x2013, 0x2014, 0x2010, 0x2011))


# ── Mathematical Alphanumeric Symbols de-styling (shared, v2.4.34) ──────────
# The SMP block U+1D400-U+1D7FF holds styled (italic / bold / bold-italic /
# script / fraktur / double-struck / sans-serif / sans-bold / monospace)
# Latin letters, Greek letters and digits. Every codepoint in it is a
# compatibility character whose NFKC decomposition is its plain base form:
# 𝐴->A, 𝜂->η, 𝛽->β, 𝟎->0. Greek MUST stay Greek — mapping it to ASCII Latin
# (the pre-v2.4.34 bug: 𝜂->"n", 𝛽->"b") silently corrupts statistical
# symbols (η² rendered as "n2"). CLAUDE.md hard rule 4: only U+2212->hyphen
# is a sanctioned Unicode->ASCII conversion. Shared by normalize_text's S0
# step (text/body channel) and tables/cell_cleaning (layout channel) so math
# styling is stripped consistently across every output view.
_MATH_ALNUM_RE = re.compile(r"[\U0001D400-\U0001D7FF]")


def destyle_math_alphanumeric(text: str) -> str:
    """Strip Mathematical-Alphanumeric styling to the plain base letter/digit.

    NFKC-normalises each U+1D400-U+1D7FF codepoint (Greek stays Greek, Latin
    stays Latin, digits stay digits). No-op when the text holds no such char.
    """
    if not text or not _MATH_ALNUM_RE.search(text):
        return text
    return _MATH_ALNUM_RE.sub(
        lambda m: unicodedata.normalize("NFKC", m.group()), text
    )


# ── Request 9 (Scimeto, 2026-04-27): Reference-list normalization ──────────
# Three artifact classes that survive S0–A6 and silently corrupt bibliographies:
#   W0 — Publisher-overlay watermarks glued mid-line (Royal Society "Downloaded
#        from..." overlay, Wiley/Elsevier "Provided by..." stamps, etc.)
#   R2 — Page-number digits that pdftotext glued between two body words inside
#        a reference (e.g. "psychological 41 science." in ref 17).
#   R3 — Continuation lines from a wrapped reference that didn't get rejoined,
#        so the journal/volume tail looks like an orphan paragraph.
#   A7 — DOIs broken across a line ("doi:10.\n1007/s10683-...").
# Pretest (51-PDF corpus): W0 fires on RSOS-family PDFs; R2 catches the silent
# corruption case; R3 fixes 1–142 continuations per PDF; A7 fixes long DOIs.

_WATERMARK_PATTERNS = [
    # 2026-05-09: relaxed to allow optional intermediate phrase between the
    # URL and the "on <date>" tail.  Collabra Psychology renders the watermark
    # as "Downloaded from <url> by guest on <date>"; the previous pattern
    # required `<url> on <date>` with nothing in between and missed it on
    # every Collabra paper.
    re.compile(
        # v2.3.0: extended the "by <phrase>" tail from `\w+` (one word, fits
        # "by guest") to any non-newline-bounded phrase, so it catches
        # institutional download stamps like
        #   "Downloaded from <url> by University of Innsbruck (Universitat
        #    Innsbruck) user on 16 March 2026"
        # found on every page of ar_royal_society_rsos_140072 (verified by
        # ``scripts/verify_corpus.py``). The trailing "on <day> <month>
        # <year>" anchor prevents runaway captures into body prose.
        r"Downloaded\s+from\s+https?://[^\s]+(?:\s+by\s+[^\n]+?)?"
        r"\s+on\s+\d{1,2}\s+\w+\s+\d{4}",
        re.IGNORECASE,
    ),
    # v2.4.74 (jama-open-1 RUNNING_HEADER_LEAK fix, 2026-05-25): JAMA-style
    # watermark variant — domain without scheme, MM/DD/YYYY date format.
    #   "Downloaded from jamanetwork.com by Medizinisch-Biologische
    #    Fachbibliothek user on 03/18/2026"
    # The previous pattern required `https?://` prefix and `DD Month YYYY`
    # date format, missing every JAMA Open paper. Structural signature
    # (per CLAUDE.md hard rule 16): "Downloaded from <bare-domain>...
    # user on <numeric date>". The trailing date format is the disambiguator
    # (no body prose ends with `\d{1,2}/\d{1,2}/\d{4}`).
    re.compile(
        r"Downloaded\s+from\s+[\w.-]+\.\w{2,}(?:\s+by\s+[^\n]+?)?"
        r"\s+on\s+\d{1,2}/\d{1,2}/\d{4}",
        re.IGNORECASE,
    ),
    # Sage's older download stamp: host, "at <institution>", and a written-out
    # US date ("Downloaded from pss.sagepub.com at UNIV OF LETHBRIDGE on
    # October 30, 2015", 10.1177/0956797615601103). The month-name date anchors
    # the end, as the patterns above anchor theirs.
    re.compile(
        r"Downloaded\s+from\s+[\w.-]+\.\w{2,}\s+at\s+[^\n]{1,100}?\s+on\s+"
        r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
        r"\s+\d{1,2},\s+\d{4}",
    ),
    # The APA PsycNET side-margin watermark, printed sideways on every page
    # (10.1037/a0012616, 10.1037/0278-6133.15.3.167). Two fixed sentences of
    # boilerplate, each removed only as the whole sentence.
    re.compile(
        r"This\s+document\s+is\s+copyrighted\s+by\s+the\s+American\s+Psychological\s+"
        r"Association\s+or\s+one\s+of\s+its\s+allied\s+publishers\."
    ),
    re.compile(
        r"This\s+article\s+is\s+intended\s+solely\s+for\s+the\s+personal\s+use\s+of\s+the\s+"
        r"individual\s+user\s+and\s+is\s+not\s+to\s+be\s+disseminated\s+broadly\."
    ),
    re.compile(r"Provided\s+by\s+[\w\s.,&-]+\s+on\s+\d{4}-\d{2}-\d{2}", re.IGNORECASE),
    re.compile(r"This\s+article\s+is\s+protected\s+by\s+copyright\.[^\n]*", re.IGNORECASE),
    # RSOS running-footer artifact glued onto body text:
    # "41royalsocietypublishing.org/journal/rsos R. Soc. Open Sci. 12: 250979"
    # The leading page number is BOUNDED (ReDoS fix, 2026-08-04). As an unbounded
    # `\d+` it started a match attempt at every digit of a long numeric run and then
    # failed — quadratic. It cost 3.165s of normalize_text's 3.7s on a 20k-digit input
    # and was the reason normalize_text still scaled ~4-5x per doubling AFTER the
    # _CI_UPPER_DROPPED_RE fix. Bounded, it is ~1370x faster (4.53s -> 0.0033s) and
    # matches both real footer forms identically ("41royalsociety…" glued, and
    # "12 royalsociety…" spaced) — a page number is never more than 6 digits.
    # Guarded by tests/test_ci_upper_dropped_redos.py.
    re.compile(r"\d{1,6}\s*royalsocietypublishing\.org/journal/\w+\s+R\.\s*Soc\.\s*Open\s*Sci\.\s*\d+:\s*\d+"),
    # Issue H — Publisher copyright stamp on its own line. Format:
    #   "© 2009 Elsevier Inc. All rights reserved."
    #   "Ó 2009 Elsevier Inc. All rights reserved."  (pdftotext sometimes flattens © → Ó)
    #   "© 2020 Springer Nature Limited. All rights reserved."
    #   "© 2021 The Author(s). Published by Wiley..."  (do NOT match — no "rights reserved")
    # We anchor to start-of-line and require ALL of: © or Ó, a 4-digit year,
    # then "All rights reserved" (case-insensitive). The intervening publisher
    # name is bounded to a single line. Trailing period optional. Also strip
    # the trailing newline so we don't leave a blank line behind.
    re.compile(
        r"(?im)^\s*[©Ó]\s*\d{4}[^\n]*?All\s+rights\s+reserved\.?\s*\n?",
    ),
    # Issue K (cycle 10, D4) — Elsevier page-1 ISSN / front-matter / copyright
    # line. pdftotext extracts it at the page-1 footer and downstream
    # paragraph-rejoin splices it into the Introduction body. Formats:
    #   "0022-1031/$ - see front matter Ó 2009 Elsevier Inc. All rights reserved."
    #   "0022-1031/© 2021 Elsevier Inc. All rights reserved."
    # The Issue-H pattern above only fires when the line STARTS with ©/Ó;
    # these lines start with the journal ISSN. The line-leading ISSN
    # `NNNN-NNNX/` is the anchor — academic body prose and references never
    # begin with it — and we additionally require an Elsevier/front-matter/
    # rights-reserved keyword so a coincidental digit run can never match.
    re.compile(
        r"(?im)^\s*\d{4}-\d{3}[\dX]/[^\n]*?"
        r"(?:see\s+front\s+matter|Elsevier|All\s+rights\s+reserved)[^\n]*\n?",
    ),
    # Issue L (cycle 10, D4) — Elsevier single-author corresponding-author
    # e-mail footer line, e.g. "E-mail address: <user>@<university>.edu". This is
    # page-1 footer metadata that pdftotext splices mid-Introduction. Only
    # the SINGULAR "E-mail address:" form is matched — it is a single short
    # line (one corresponding author). The plural "E-mail addresses:" form is
    # a long multi-author list that pdftotext wraps across several lines, so
    # it is intentionally left alone (a one-line strip would shred it).
    re.compile(
        r"(?im)^\s*E-mail\s+address:\s*\S*@\S+[^\n]*\n?",
    ),
    # Issue I — Two-column running header that pdftotext extracts at page
    # boundaries.  Format:
    #   "M. Muraven / Journal of Experimental Social Psychology 46 (2010) 465-468"
    #   "J. Smith / Cognitive Psychology 12 (2020) 100-120"
    # Anchored to its own line; recognized by the trailing "<vol> (<year>) <pages>"
    # signature.  We require at least one initial-then-surname before the slash
    # and one Capitalized word after.  The page range may use a hyphen or en-dash.
    re.compile(
        r"(?m)^\s*[A-Z]\.\s*(?:[A-Z]\.\s*)?[A-Z][\w'\-]+"
        r"(?:\s*(?:and|&|,)\s*[A-Z]\.\s*(?:[A-Z]\.\s*)?[A-Z][\w'\-]+)*"
        r"\s*/\s*"
        r"[A-Z][^/\n]{2,80}?"
        r"\s+\d+\s*\(\d{4}\)\s+\d+\s*[-–]\s*\d+\s*\n?",
    ),
    # 2026-05-09: Author-equal-contribution footnote line.
    # Collabra/IRSP and other open-access journals print a footnote at the
    # bottom of page 1 of the form:
    #   "a Surname, Surname, ... are equal-contribution first authors b email@..."
    # pdftotext extracts this in reading order, often interleaved between
    # the abstract and the introduction body.  The pattern requires:
    #   - leading lowercase letter + space (footnote marker "a ")
    #   - a list of capitalized surnames (3+ tokens, comma-separated)
    #   - the literal phrase "equal" + "contribution" OR "equal contribution"
    #     OR "joint first authors" anywhere in the line
    # The "equal contribution" phrase is the discriminator that distinguishes
    # this from genuine prose body lines that happen to start with a lowercase
    # letter (rare but possible).
    re.compile(
        r"(?m)^\s*[a-z]\s+"
        r"(?:[A-Z][\w-]+,\s+(?:and\s+)?){2,15}"
        r"[A-Z][\w-]+"
        r"\s+(?:are\s+)?(?:equal[ -]?contribution|joint\s+first\s+author)"
        r"[^\n]*\n?",
    ),
    # Issue J — Creative Commons / open-access license footer sentences that
    # publishers append to abstract paragraphs.  These are NOT abstract content;
    # they're licensing metadata.  Examples:
    #   "Copyright: © 2022. The authors license this article under the terms of
    #    the Creative Commons Attribution 3.0 License."
    #   "The authors license this article under the terms of the Creative
    #    Commons Attribution 4.0 International License."
    # The match starts at the optional "Copyright:..." prefix or at "The authors
    # license...", and runs to the first "License" closer.  We use lazy
    # `[^\n]*?` because the license version may contain a period ("4.0", "3.0")
    # that a `[^\n.]` class would reject.
    re.compile(
        r"(?:Copyright[: ]\s*[©Ó]?\s*\d{4}\.?\s+)?"
        r"The authors? licen[cs]e this article under the terms of the\s+"
        r"Creative\s+Commons[^\n]*?License\.?",
    ),
    # v2.4.37 (D4): Cambridge University Press per-page running footer.
    # pdftotext emits "https://doi.org/10.1017/<id> Published online by
    # Cambridge University Press" once per page; downstream paragraph-rejoin
    # then splices it MID-SENTENCE into body prose ("...individuals usually
    # fail to <footer> notice the absence..."). Not line-anchored — matches
    # whether the footer stands alone or is glued inline (pdftotext version
    # skew, memory feedback_pdftotext_version_skew). "Published online by
    # Cambridge University Press" is unambiguous platform boilerplate (book
    # citations read "Cambridge: Cambridge University Press"). Generic across
    # every Cambridge UP journal.
    re.compile(
        r"(?:https?://doi\.org/\S+\s+)?"
        r"Published\s+online\s+by\s+Cambridge\s+University\s+Press",
        re.IGNORECASE,
    ),
    # v2.4.37 (D4): Cambridge / JDM open-access licence boilerplate sentence.
    # The copyright block "© The Author(s), <year>. Published by Cambridge
    # University Press on behalf of ... European Association for Decision
    # Making. This is an Open Access article, distributed under the terms of
    # the Creative Commons Attribution licence (...), which permits ...
    # properly cited." gets serialized into the Introduction body. The "© ..."
    # head is caught by the page-footer strip; this removes the trailing
    # open-access sentence (with any dangling "...Association for Decision
    # Making." lead-in). [\s\S] spans the pdftotext line wrap inside it.
    re.compile(
        # Optional bare "Association for Decision Making." lead-in (the tail
        # of the publisher name, left behind when the "© ... European" head
        # is stripped by the page-footer pass). Literal only — must NOT reach
        # backward across legitimate body prose.
        r"(?:Association for Decision Making\.\s*)?"
        r"This is an Open Access article,[\s\S]{0,60}?"
        r"distributed under the terms of the\s+Creative\s+Commons"
        r"[\s\S]{0,240}?properly cited\.",
        re.IGNORECASE,
    ),
]

_REFS_HEADER = re.compile(
    r"^\s*(References?|Bibliography|Works\s+Cited|Literature\s+Cited)\s*$",
    re.MULTILINE | re.IGNORECASE,
)
_REFS_END = re.compile(
    r"\n\s*(Acknowledg|Funding|Author\s+contribution|Supplementary|Appendix|"
    r"Conflict\s+of\s+interest|Competing\s+interest|Notes|Data\s+availability|"
    r"Ethics\s+statement|Author's?\s+(note|disclosure)|"
    # SAGE prints author biographies straight after the last reference;
    # without these the span ran on and R3 glued the heading onto that entry.
    r"Authors?'?s?\s+Biograph(y|ies)|About\s+the\s+Authors?)\b",
    re.IGNORECASE,
)
_REF_START_VANCOUVER = re.compile(r"^\d{1,3}\.\s+[A-Z]")
_REF_START_IEEE = re.compile(r"^\[\d+\]\s+[A-Z]")
# Harvard / Cambridge name-year reference entry start (D1, Scimeto
# 2026-06-12): "Surname A and Surname B (2020) …", "Surname A et al. (2020) …",
# "Surname A, Surname B and Surname C (2019) …". Distinct from APA, which puts a
# comma immediately after surname-1 ("Surname, A.") — the Harvard form has NO
# comma between surname and initials, so _REF_START_APA never matched it and R3
# collapsed the whole bibliography onto one line (British Journal of Political
# Science bjps_1: 109 entries joined into a single paragraph). The structural
# signature is an author block — Surname + 1–3 bare initials, optionally chained
# with " and "/"&"/comma — terminated by a parenthesised 4-digit year. The
# parenthesised year is the strong anchor that keeps mid-entry wrap lines
# ("American Journal of\nPolitical Science 64, 904-20.") from matching.
# Initials: 1-4 groups, each 1-3 capitals, optionally hyphenated ("H-G", "Z-C")
# and optionally period-terminated; groups may be spaced ("R J") or glued ("DH").
_HARVARD_INITIALS = r"(?:\s+[A-Z]{1,3}(?:-[A-Z]{1,3})?\.?){1,4}"
# Surname: Title-case word (Latin-Extended so "Häusermann", "Öhman" qualify),
# optionally hyphenated ("Huntington-Klein") and optionally a second word for
# compound surnames ("Santos Silva", "El Soufi"), with leading lowercase
# particles ("van der", "de la") permitted.
# Letter ranges span ASCII + Latin-1 Supplement + Latin Extended-A/B (U+0100-
# U+024F) so Eastern-European / Turkish surnames ("Häusermann", "Tuğal", "Öhman")
# qualify. First letter is an uppercase-ish Latin letter; the rest may be any
# Latin letter or apostrophe.
_HARVARD_NAME_WORD = (
    r"[A-ZÀ-ÞĀ-ɏ][A-Za-zÀ-ÿĀ-ɏ'’]+(?:-[A-ZÀ-ÞĀ-ɏ][A-Za-zÀ-ÿĀ-ɏ'’]+)?"
)
_HARVARD_SURNAME = (
    # Leading particles, capitalised or not ("van der", "de la", "Van der Brug",
    # "De Vries") — the first particle is often title-cased at an entry start.
    r"(?:(?:[Vv]an|[Vv]on|[Dd]e|[Dd]er|[Dd]en|[Dd]i|[Dd]el|[Dd]ella|[Dd]u"
    r"|[Ll]a|[Ll]e|[Ee]l|[Dd]os|[Dd]a)\s+){0,2}"
    + _HARVARD_NAME_WORD
    + r"(?:\s+" + _HARVARD_NAME_WORD + r")?"
)
_HARVARD_AUTHOR = _HARVARD_SURNAME + _HARVARD_INITIALS
_REF_START_HARVARD = re.compile(
    r"^" + _HARVARD_AUTHOR +
    r"(?:"
    r",?\s+et\s+al\.?"                          #   "et al." / "Surname K, et al."
    r"|,?\s+(?:and|&)\s+" + _HARVARD_AUTHOR +   # " and Surname I"
    r"|,\s+" + _HARVARD_AUTHOR +                # ", Surname I"
    r")*"
    r"(?:\s+\((?:eds?|editors?)\.?\))?"         # optional "(eds)" / "(ed.)" marker
    r"\s+\((?:1[89]|20)\d{2}[a-z]?\)",         # (Year) optional letter suffix
    re.UNICODE,
)
# APA reference entry start: "Surname, A.", "Surname, A. B.". Reuses the shared
# surname block so accented ("Yücel, M."), particle ("de Kovel, C."), and
# compound ("Karlsson Linnér, R.") surnames are recognised — the previous
# ASCII-only `[A-Z][a-z]+` form silently merged those entries into the preceding
# reference (surfaced on nat_comms_5 / nathumbeh_2 during the D1 broad-read;
# same root-cause class as D1). The comma-then-initial is the APA discriminator
# (Harvard has no comma after the surname).
_REF_START_APA = re.compile(r"^" + _HARVARD_SURNAME + r",\s+[A-Z]\.", re.UNICODE)


def _find_references_spans(text: str) -> list[tuple[int, int]]:
    """Return all (start, end) spans for References / Bibliography sections.

    A header qualifies only if followed within 5k chars by ≥3 ref-like
    patterns — guards against false positives from in-text "References"
    mentions or section-heading repetitions. Returns spans in document
    order. Multiple bibliographies (main + supplementary) all qualify and
    are returned separately, each ending at the next non-bibliography
    section heading.
    """
    spans: list[tuple[int, int]] = []
    for m in _REFS_HEADER.finditer(text):
        start = m.end()
        window = text[start:start + 5000]
        ref_starts = (
            len(re.findall(r"\b\d{1,3}\.\s+[A-Z]", window))
            + len(re.findall(r"\n\[\d+\]\s+[A-Z]", window))
            + len(re.findall(r"\n" + _HARVARD_SURNAME + r",\s+[A-Z]\.", window))
            # Harvard name-year entries (D1): "\nSurname A(?: and …| et al.)? (YYYY)".
            # Without this a pure-Harvard bibliography (no comma after surname,
            # no numbered/IEEE entries) would score 0 ref-starts and the span
            # would go undetected, so R3 would never run to keep entries split.
            + len(re.findall(
                r"\n" + _HARVARD_AUTHOR +
                r"(?:\s+et\s+al\.?|,?\s+(?:and|&)\s+" + _HARVARD_AUTHOR +
                r")*\s+\((?:1[89]|20)\d{2}[a-z]?\)",
                window,
            ))
        )
        if ref_starts >= 3:
            end_m = _REFS_END.search(text, start)
            end = end_m.start() if end_m else len(text)
            # Skip if this span overlaps the previous span (next-header
            # qualifying within an already-claimed bibliography region).
            if spans and start < spans[-1][1]:
                continue
            spans.append((start, end))
    return spans


def _body_size(layout) -> float:
    """Return the most common font size by character count in the body zone.

    Excludes spans in the top 5% and bottom 15% of each page to avoid
    headers and footnotes skewing the result.
    """
    from collections import Counter
    counter: Counter[float] = Counter()
    for page in layout.pages:
        h = page.height
        y_lo = h * 0.15   # exclude bottom 15% (footnote zone)
        y_hi = h * 0.95   # exclude top 5% (running header zone)
        for span in page.spans:
            if span.y0 < y_lo or span.y0 > y_hi:
                continue
            counter[round(span.font_size, 1)] += len(span.text)
    if not counter:
        return 11.0
    return max(counter.items(), key=lambda kv: kv[1])[0]


# A footnote line led by its marker: "12 See the archive ...", "* Corresponding
# author", "† Deceased". Used only to find where a footnote zone starts (see
# _footnote_zone_spans). Letter markers ("a In U.S. dollars") are left out on
# purpose: they lead table notes, which stay in the body, and a rotated margin
# banner read one letter per span glues a lone letter onto the next line.
_FOOTNOTE_MARKER_LINE = re.compile(r"^(?:\d{1,3}|[*\u2020\u2021\u00a7\u00b6]+)\s+\S")
_CAPTION_LED_LINE = re.compile(r"^(?:Fig(?:ure)?\.?|Table|Note|Notes|Source)\b")


def _footnote_zone_spans(page, body_size: float, in_table) -> set[int]:
    """Spans (by ``id``) in a footnote zone that ``_body_y_band`` cannot see.

    ``_body_y_band`` counts every span within 1 pt of the body size as body,
    so a 9 pt footnote under 10 pt body text is "body" and the band reaches the
    page bottom: no footnote is ever found on that page. Measured on a
    humanities paper with 149 numbered page footnotes in 9 pt: F0 found 4.

    The zone's ceiling is the lowest span at TRUE body size (at least 92 % of
    it, the same cut the footnote test uses). Candidates are spans more than
    30 pt below it, smaller than 92 % of body size and outside table regions.

    The zone needs a marker-led line -- a line whose text opens with a footnote
    marker, or that has a superscript-size marker span (under 75 % of body
    size) on its own baseline. From the first such line the zone extends UP
    through the small-print lines that follow one another at ordinary line
    spacing (under 1.6 times the line's height between baselines), so a
    footnote continued from the previous page, which has no marker, is kept
    with the notes below it. The top of that block must stand apart from the
    text above it by at least 1.6 times its height: a block quote set in the
    footnote size directly under the body text, then a gap, then the notes,
    keeps the quote in the body (measured on the humanities paper above).

    The zone is rejected outright when any of its lines is a figure or table
    caption or a table note (a table whose caption is set below it reads as
    numbered rows, then "Table 1 ..."; a table note block opens with "Note"),
    when its top reaches above the middle of the page, or when the page has
    fewer than five spans at body size. The last two keep a first page whose
    abstract is set small under a short title block in the body (measured: an
    abstract and keywords block of 30 lines). Letter markers are not markers
    here (see ``_FOOTNOTE_MARKER_LINE``). Measured on the 125-paper manifest
    before these guards: reference-list lines, a 7.5 pt table, table notes and
    half of an endnote were moved; after them, only first-page notes are.
    """
    strict = [s for s in page.spans
              if s.text.strip() and body_size * 0.92 <= s.font_size <= body_size + 1.0]
    if len(strict) < 5:
        return set()
    ceiling = min(s.y0 for s in strict)
    cands = [
        s for s in page.spans
        if s.text.strip()
        and s.y0 < ceiling - 30
        and s.font_size < body_size * 0.92
        and not in_table(s.y0, s.y1, s.x0, s.x1, page.page_index + 1)
    ]
    texts = sorted((s for s in cands if s.font_size >= body_size * 0.75),
                   key=lambda s: -s.y1)
    if not texts:
        return set()
    if _CAPTION_LED_LINE.match(texts[0].text.strip()):
        return set()
    markers = [s for s in cands
               if s.font_size < body_size * 0.75
               and s.text.strip()[:3].strip("*†‡").isdigit()]

    def marker_led(line) -> bool:
        if _FOOTNOTE_MARKER_LINE.match(line.text.strip()):
            return True
        return any(abs(m.y1 - line.y1) <= 3.0 and m.x0 <= line.x0 + 2.0 for m in markers)

    first = next((i for i, t in enumerate(texts) if marker_led(t)), None)
    if first is None:
        return set()

    def spaced_apart(upper_y0: float, line) -> bool:
        return upper_y0 - line.y0 >= 1.6 * (line.y1 - line.y0)

    k = first
    while k > 0 and not spaced_apart(texts[k - 1].y0, texts[k]):
        k -= 1
    block_top = texts[k]
    above = [s.y0 for s in page.spans
             if len(s.text.strip()) >= 3 and s.y0 > block_top.y1]
    if above and not spaced_apart(min(above), block_top):
        return set()
    top = block_top.y1 + 3.0
    if top > page.height * 0.5:
        return set()
    zone = [s for s in cands if s.y1 <= top]
    if any(_CAPTION_LED_LINE.match(s.text.strip()) for s in zone):
        return set()
    return {id(s) for s in zone}


def _body_y_band(page, body_size: float) -> tuple[float, float]:
    """Return (y_min, y_max) of the body-text band on this page."""
    body_spans = [s for s in page.spans if abs(s.font_size - body_size) <= 1.0]
    if not body_spans:
        return 0.0, page.height
    y_min = min(s.y0 for s in body_spans)
    y_max = max(s.y1 for s in body_spans)
    return y_min, y_max




# Control characters that are NOT whitespace, and therefore survive `str.split()`.
# pdftotext emits them inside real lines: PMC13137057's running header arrives as
# ``chr(12) + 'Frey et al.' + chr(8)`` -- a form feed (whitespace, handled by split) and a
# BACKSPACE (not whitespace) glued to the text. One stray BACKSPACE was enough to
# make the line unequal to its layout-channel twin and so unstrippable.
PAGE_BREAK = chr(12)  # pdftotext page separator (form feed)


def keep_page_break(line: str, out: list[str]) -> None:
    """Delete a FURNITURE line but keep the page BOUNDARY it was carrying.

    ONE CONCEPT, ONE TABLE. A running header, page footer, banner or repeated
    boilerplate line is furniture and is removed; the form feed glued to it is
    STRUCTURE, and downstream steps navigate by it — ``report.page_offsets``,
    the ``\\n\\f\\f\\n`` footnote-appendix marker, sectioning, and (since 2026-08-25)
    the repeated-line strip's own page-distribution gate all read it.

    This promise was made three separate times in three local implementations —
    ``_strip_standalone_page_numbers``'s blank-to-form-feed substitution,
    ``_recover_pagination_run``'s ``lines[i] = form_feeds[i]``, and F0's inner
    ``_drop()`` — and the sites that had NOT made it were the ones nobody had
    looked at. Measured 2026-08-25 over a 21-paper sample: 371 form feeds in the
    raw text, 85 in the output (23%), **11 of 21 papers left at ZERO page
    boundaries**, attributable to five steps that drop a whole line with a bare
    ``continue``. Two of the five destroy 113 and 74 respectively.

    Emitting the form feed on its own line — rather than excluding such lines
    from the rule — is deliberate and was measured in v1.9.57: furniture is
    frequently the FIRST thing on a new page, so excluding form-feed-bearing
    lines stops them matching at all and the furniture survives instead.

    A line carrying two form feeds gives back two, because ``\\f\\f`` is itself a
    marker rather than an accident. See LESSONS L-052.
    """
    residue = page_break_residue(line)
    if residue:
        out.append(residue)


def page_break_residue(line: str) -> str:
    """The page boundary ``line`` was carrying — ``""`` when it carried none.

    The value form of :func:`keep_page_break`, for the sites that BLANK a line
    in place (``lines[i] = ...``) instead of skipping it while building a list.
    Both are one definition so the two cannot drift apart.
    """
    return PAGE_BREAK * line.count(PAGE_BREAK)


def keep_break_in_rejoin(template: str, *, after: bool = False):
    """``re.sub`` replacement that REJOINS a token yet keeps its page boundary.

    The third form of the same promise, for the sites that repair a statistic
    SPLIT ACROSS A PAGE BREAK. Those cannot be page-scoped the way A1 is,
    because crossing the break is the whole point of them: the late-join rules
    exist precisely to reunite ``p =`` at the foot of one page with its value at
    the head of the next, after the intervening running header has been
    stripped. Forbidding the crossing would delete the repair along with the
    defect.

    So the boundary is RE-EMITTED IMMEDIATELY BEFORE the rejoined token rather
    than inside it. Three placements were possible and only one is defensible:

      * DROP it (what the code did) — the boundary is gone, and page offsets
        are a live consumer contract, not a cosmetic;
      * emit it BETWEEN the label and its value (``CI \\f2.046``) — that puts a
        control character inside a published statistic, which is a worse defect
        than the one being fixed and hands every consumer a token no paper
        printed;
      * emit it BEFORE the whole token (``\\fCI 2.046``) — the statistic stays
        contiguous and the boundary survives, mis-attributed by the width of
        one label. That error is bounded by a few characters; the other two are
        unbounded.

    MEASURED over a 70-paper strided sample: these sites account for 5 of the
    994 form feeds (0.5%) — 4 at ``LateJoin_line_break_rejoin`` and 1 at
    ``A4_ci_delimiter_harmonization``, the latter being a confidence interval
    whose two bounds sit on different pages. Small, and the reason to fix it is
    not the count: it is that a rule which silently deletes structure is the
    class this release exists to close, and leaving two instances of it behind
    because they are rare is how the other seven survived.

    WHERE "before the whole token" is depends on what the pattern anchors on.
    A pattern that matches FROM the token's first character (``CI``, ``[``)
    emits the boundary first. One anchored on the PREVIOUS token's trailing
    comma (``2.34,`` + lookahead ``95% CI``) passes ``after=True``: the boundary
    then lands after the rejoined separator, in front of the token the lookahead
    names (``2.34, \\f95% CI``), not inside the number before it (``2.34\\f,``).
    The operator site captures its label in the match for the same reason
    (``\\fp = .25``, not ``p \\f= .25``).
    """

    def _repl(m: "re.Match[str]") -> str:
        residue = page_break_residue(m.group(0))
        joined = m.expand(template)
        return joined + residue if after else residue + joined

    return _repl


# ── A1: rejoin a statistic split across a line break, WITHIN ONE PAGE ─────────
#
# THE SIXTH FORM-FEED EATER. v1.9.60 fixed five line-dropping sites; this one is
# a SUBSTITUTION site and so was never reached by that sweep. Every pattern
# below spells the gap between the two fragments as `\s`, and Python's `\s`
# MATCHES U+000C — so a statistic split across a page boundary was rejoined by
# swallowing the boundary. Same class as L-052 / v1.9.57, at the site nobody
# had looked at, which is the recurring shape: the uninstrumented channel is
# where the deletions are.
#
# MEASURED, 2026-08-28, on a 70-paper strided sample of the article repository:
# ALL SEVEN reachable patterns lose the page boundary when one sits in the gap
# (a control probe with no form feed and no joinable statistic is unchanged, so
# the positive is real). The findings doc had demonstrated one of the seven.
#
# THE FIX IS PAGE-SCOPING BY CONSTRUCTION, not a widened character class —
# the same construction `_strip_standalone_page_numbers` uses. Splitting on the
# form feed and rejoining cannot lose a boundary no matter what the patterns
# do, whereas a hand-narrowed `[ \t\n]` has to be got right in ten places and
# stays right only until someone adds an eleventh.
#
# WHAT IT COSTS, MEASURED AT THE REAL CALL SITE — and the first figure quoted
# here was measured at the wrong one. A raw-text count gave "1 of 524 firings
# (0.2%)"; Sonnet 5 (anthropic) pointed out in the 2026-08-28 consult round
# that A1 runs MID-PIPELINE, after P0r has removed the running headers, so a
# raw-text count under-reports. Re-measured by intercepting the exact input the
# shipped function receives, over the same 70 papers:
#
#     boundaries SAVED by page-scoping  :  3    (991 -> 994 surviving)
#     cross-page joins FORGONE          : 10    (465 -> 455 made)
#
# So the honest trade is ten forgone rejoins for three preserved boundaries — a
# worse ratio than the retracted 0.2%, and still the right way round, for a
# reason the ratio itself does not show. A forgone join OMITS a merge: the text
# of both fragments survives, and a consumer pattern spelling its gap with the
# regex whitespace class matches across the retained newline and form feed
# anyway. A consumed boundary is GONE, and page offsets are a consumer
# contract. Omission is recoverable; deletion is not.
#
# QUOTE A NUMBER ONLY WITH THE COMMAND THAT REGENERATES IT: intercept
# `_a1_stat_linebreak_repair`, run the corpus through `normalize_text`, and
# compare the shipped function against one unscoped pass over the same input.
# The retracted figure is left named above because it is the second time on
# this stream that a number measured on RAW text was quoted as if it described
# mid-pipeline behaviour.
#
# Named, module-level, and called from exactly one place so its test pins the
# SHIPPED rule rather than a retyped copy of the patterns.
_A1_REFUSED_BLANK_JOIN = re.compile(
    r"(?:(?<![A-Za-z])[pP][ \t]*[=<>]?|\b(?:OR|CI|RR)|[=<>])"
    r"[ \t]*\n[ \t]*\n\s*[-\d.=<>]"
)


def _a1_stat_linebreak_repair(text: str) -> str:
    """Rejoin statistics broken across lines, without crossing a page break."""
    # W5a (2026-11-13): every join below crosses ONE line break,
    # never a blank line, and a lone `p` / `OR` / `CI` / `RR` must be a whole
    # token. Census on 125 corpus papers (intercepting this function): 27 of
    # 440 joins crossed a blank line, 25 of them gluing a table header onto a
    # body cell (`Inflate OR` + `1` -> `OR 1`; a `p` column header + `<0.01`)
    # or an equation onto its next display line; one `p` was the end of `coup`
    # (`beta coup = -0.024`). Every statistic token left split from a value by
    # a blank line is counted (`a1_stat_split_by_blank_line_left`) and the text
    # stays as extracted. The count is of shapes LEFT, not of joins the old rule
    # made: 66 on the 125 papers, of which about a dozen the old rule joined. The two
    # comma rules keep ONE blank line: their only firing was a sentence
    # pdftotext split mid-clause (10.5334/irsp.571: `f = 0.09,` / blank /
    # `95% CI [0.03, 0.13])`).
    nl = r"[ \t]*\n[ \t]*"
    nl_blank = r"[ \t]*\n(?:[ \t]*\n)?[ \t]*"
    pages = text.split(PAGE_BREAK)
    out: list[str] = []
    for t in pages:
        # Basic stat line break: `p\n<`, `p\n=`, `p\n>` → `p <` etc.
        t = re.sub(r"(?<![A-Za-z])([pP])" + nl + r"([=<>])", r"\1 \2", t)

        # A1-extended (2026-04-11, v1.3.1): column-bleed BETWEEN `p` and the
        # operator. Pattern observed in PSPB papers: `p\n\n01\n\n01\n\n= .28`
        # where "01", "11" etc. are short column-bleed fragments on their own
        # lines. Must run before the simple `p =\n digit` rule below, otherwise
        # the first fragment gets interpreted as the value.
        # These two rules DELETE the fragments, so each firing is counted
        # (`a1_column_bleed_fragments_dropped`), and `p` must be a whole token:
        # without the guard "Group\n12\n= .28" became "Group = .28" (the `p` of
        # "Group"), deleting the 12 (consult 2026-11-13, reproduced). They keep
        # crossing blank lines: their documented shape has them. Census on 125
        # papers: 0 firings either way.
        def _bleed(m: re.Match) -> str:
            record_fallback("a1_column_bleed_fragments_dropped")
            return f"{m.group(1)} {m.group(2)}"

        t = re.sub(
            r"((?<![A-Za-z])[pP])\s*\n(?:\s*\d{1,3}\s*\n){1,4}\s*([<=>])",
            _bleed,
            t,
        )
        # Same pattern with column-bleed BETWEEN operator and value:
        # `p =\n01\n11\n.28` → `p = .28`. Must run before the simple
        # `p =\n digit` rule below to avoid eating the first fragment.
        t = re.sub(
            r"((?<![A-Za-z])[pP]\s*[<=>])\s*\n(?:\s*\d{1,3}\s*\n){1,4}\s*([-.\d])",
            _bleed,
            t,
        )

        # Simple: p =\n digit → p = digit (must run AFTER column-bleed rules)
        t = re.sub(r"((?<![A-Za-z])[pP][ \t]*[=<>])" + nl + r"(\d)", r"\1 \2", t)
        t = re.sub(r"\b(OR|CI|RR)" + nl + r"(\d)", r"\1 \2", t)
        t = re.sub(r"(95[ \t]*%)" + nl + r"(CI)", r"\1 \2", t)
        t = re.sub(r"([=<>])" + nl + r"([-\d.])", r"\1 \2", t)
        # Column-boundary garbage: skip letter-starting text (1-20 chars) between
        # p= and a valid p-value on the next line.  Two independent safety guards:
        # Guard 1 — garbage must start with [a-zA-Z] (real stat content starts with
        #   digits/dots, column-bleed garbage starts with word fragments).
        # Guard 2 — next-line value must match 0?\.\d+ (valid p-value format;
        #   rejects section numbers like 8.3, page numbers like 1024, footnotes).
        # See MetaESCI D5 audit (2026-04-12): old [^\n]{1,20} ate real p-values.
        # Guard 3 (2026-11-13, consult, reproduced): `p` is a whole token and the
        # value is on the NEXT line, never past a blank one -- "group = A" /
        # blank / ".45" became "group = .45". The deleted garbage is counted.
        def _garbage(m: re.Match) -> str:
            record_fallback("a1_column_garbage_dropped")
            return m.group(1) + m.group(2)

        t = re.sub(r"((?<![A-Za-z])p[ \t]*[<=>][ \t]*)[a-zA-Z][^\n]{0,19}" + nl + r"(0?\.\d+)",
                   _garbage, t)

        # The comma rules may cross ONE blank line (their only such firing in
        # 125 papers was right: 10.5334/irsp.571). Each such join is counted
        # (`a1_comma_join_across_blank_line`) so its rate stays visible.
        def _comma(m: re.Match) -> str:
            if m.group(0).count("\n") > 1:
                record_fallback("a1_comma_join_across_blank_line")
            return f"{m.group(1)} {m.group(2)}"

        # Rejoin test stat → p-value across line break: "t(23) = 2.34,\n p < .001"
        t = re.sub(r"([,;])" + nl_blank + r"(p\s*[<=>])", _comma, t)
        # Rejoin effect size → CI across line break: "d = 0.45,\n 95% CI"
        t = re.sub(r"([,;])" + nl_blank + r"(\d+%\s*CI)", _comma, t)
        # Counted on what is LEFT, so a split the column-bleed rules did join
        # is not reported.
        for _ in _A1_REFUSED_BLANK_JOIN.finditer(t):
            record_fallback("a1_stat_split_by_blank_line_left")
        out.append(t)
    return PAGE_BREAK.join(out)


# A page NUMBER is furniture; a page BOUNDARY is structure. Exposed as a named
# function rather than an inline `re.sub` so the test pins THIS rule instead of a
# retyped copy of it -- a second definition of one rule is the drift this project
# has a standing rule about.
_PAGE_NUMBER_LINE_RE = re.compile(r"^(\f*)[ \t]*\d{1,3}[ \t]*$")

# THERE IS NO MARGIN BAND, AND THAT IS A MEASUREMENT, NOT A SIMPLIFICATION.
#
# The obvious gate for "is this a page number?" is "is it at the top or bottom
# of its page?", and it was implemented first. It is not idempotent. This step
# runs inside a pipeline whose EARLIER steps also delete lines, so on a second
# pass a page's non-blank set is different, the band slides inward, and a line
# that was interior becomes marginal. Measured: with a band of 2,
# `test_normalize_idempotent_jama_open_1` failed -- one of two adjacent `67`
# table cells survived pass 1 and was deleted on pass 2. Narrowing to 1 fixed
# that paper and left three others non-idempotent in the corpus gate
# (`ar_royal_society_rsos_140081`, `ieee_access_5`, `nat_comms_5`). The
# instability is inherent to any position-relative rule here, not a tuning
# problem.
#
# So the band was measured for what it was worth, across the 26-paper baseline:
# **9 strips out of 1,103.** The pagination-run gate below does everything else,
# and it is position-independent and therefore idempotent by construction. Nine
# cosmetic strips are not worth a rule whose output depends on how many times it
# has run.
#
# (Note for anyone tempted to reintroduce it: `nonblank[-band:]` with band == 0
# selects the WHOLE list, not the empty one. A probe written during this work
# reported the band doing 100% of the stripping because of exactly that.)

# H0's front-matter cap, hoisted from an inline literal so there is ONE
# definition of the header zone rather than two.
#
# A SECOND GATE WAS BUILT HERE AND REMOVED, and the reason is worth keeping.
# `10.15626/MP.2022.3108` (Meta-Psychology) prints its affiliation markers as
# bare integers, each alone on a line directly above the affiliation it labels:
#
#     1
#     Department of Psychology, Norwegian University of Science and Technology
#     2
#     Department of Psychology, University of Hong Kong, Hong Kong SAR
#
# Those are furniture, and an adjacency gate (bare integer + affiliation opener
# on the next non-blank line) removed them cleanly. It was reverted because
# removing them costs MORE than leaving them: with those lines blanked, the
# renderer stops emitting the paper's `## Abstract` heading altogether. The
# front-matter block's shape is load-bearing for abstract detection, and a rule
# that trades three furniture lines for a missing section heading is a bad trade.
#
# `tests/test_abstract_zone_affiliation_remnant_real_pdf.py` records what this
# exposed: that guard was passing by ACCIDENT. The affiliation line sits in the
# abstract zone either way; deleting two unrelated marker lines pushed it past
# the six-line window the assertion measures.
_HEADER_ZONE_LINES = 30

# A pagination run needs at least this many members. Three, matching the
# threshold the 4-digit continuous-pagination rule below already uses -- one
# concept, one number.
_PAGINATION_MIN_RUN = 3

# ...and consecutive members must be at least this many lines apart. A page of
# an academic PDF is tens of lines; a table column's cells are adjacent. This is
# the only thing separating `1 2 3` down a narrow cell from pages 1, 2, 3, and it
# is deliberately generous: under-stripping leaves a stray page number a reader
# can ignore, over-stripping deletes a published value that nothing can recover.
_PAGINATION_MIN_LINE_GAP = 20


# A bare page-number line, 1-4 digits (continuous-pagination journals print
# 4-digit page numbers, e.g. Psychological Science 1174-1185).
_PAGINATION_LINE_RE = re.compile(r"^(\f*)[ \t]*(\d{1,4})[ \t]*$")

# The page-number offset must hold on at least this share of a document's
# pages. Measured 2026-10-08 over 122 repository PDFs: the true offset covers
# >= 0.33 of pages in every paper that has one (median 0.86), so 0.3 costs no
# paper; it keeps a second pass, run on text whose page numbers are already
# blank, from electing a chance offset among table integers.
_PAGINATION_MIN_PAGE_SHARE = 0.3
# A page of an English journal article holds roughly this many characters of
# extracted text; used only as a floor on the page count (see the verdict).
_CHARS_PER_PAGE = 4000


@dataclass(frozen=True)
class PaginationVerdict:
    """Which bare-integer lines ARE page numbers, decided on the RAW text.

    ``members`` maps a page-number value to ``(ordinals, total)``: ``total`` is
    how many bare-integer lines carry that value in the raw text, ``ordinals``
    which of them (in document order) are the page numbers. The strip step runs
    much later, after earlier steps have consumed most form feeds, so it can no
    longer ask "which page is this line on" -- it can only find the k-th
    occurrence of a value again, and only trusts that while the count of
    occurrences is unchanged.
    """

    members: dict[int, tuple[frozenset[int], int]]
    # value -> the (previous, next) non-blank neighbour texts of each page-number
    # line, used to find it again when the occurrence count has drifted.
    context: dict[int, tuple[tuple[str, str], ...]] = field(default_factory=dict)

    @property
    def tokens(self) -> frozenset[str]:
        return frozenset(str(v) for v in self.members)


def _pagination_verdict(raw: str) -> PaginationVerdict | None:
    """Decide pagination while the page breaks still exist.

    ``None`` when the text carries no form feed at all (DOCX, HTML, caller
    text): there is no page to reason about, and the legacy line-space rule is
    kept for that channel unchanged.

    The signature of pagination is ARITHMETIC: on page ``i`` the page number is
    ``i + offset`` for one offset shared across the document. It is NOT
    position -- pdftotext places a footer number mid-page in reading order on
    two-column layouts (10.1525/collabra.24921: page 2's "3" is line 13 of 95).
    So: elect the offset that the most pages carry (strictly more than any
    other, and on >= ``_PAGINATION_MIN_RUN`` pages and
    ``_PAGINATION_MIN_PAGE_SHARE`` of them), then take ONE line per page -- the
    one with that value nearest a page edge, and none when two tie.

    Replaces the line-space run as the deciding rule because that rule UNIONS
    every +1 run 20+ lines apart, and table columns of small integers chain like
    pages. Measured 2026-10-08, 122 random repository PDFs: the line-space rule
    blanks 2,735 lines with 44 papers blanking more lines than they have pages
    (>= 1,281 lines beyond the page count); this verdict selects 1,426 with
    ZERO papers over. Page-verified on 10.1016/j.jesp.2010.02.007 p3: the old
    rule deleted Table 1's raw data (6, 1, 7, 8, 9 ...) and Table 4's ranks;
    the page number is 686, the only line this verdict takes there.
    """
    if PAGE_BREAK not in raw:
        return None
    pages = raw.split(PAGE_BREAK)
    per_page: list[list[tuple[int, int, int]]] = []  # (line index, edge distance, value)
    # EVERY bare-integer line per page (nonblank index -> value), elected or not:
    # the ordinals below must count the same population the strip step counts.
    all_bare: list[dict[int, int]] = []
    for pg in pages:
        all_lines = pg.split("\n")
        nonblank_idx = [i for i, ln in enumerate(all_lines) if ln.strip()]
        n = len(nonblank_idx)
        cands = []
        bare: dict[int, int] = {}
        for k, i in enumerate(nonblank_idx):
            m = _PAGINATION_LINE_RE.fullmatch(all_lines[i])
            if not m:
                continue
            bare[k] = int(m.group(2))
            # A page number is its own block: a blank line or the page edge on
            # at least one side. A footnote marker set on its own line is glued
            # between the prose it marks and its note (10.1016/j.jesp.2020.104052
            # p2-7: markers 2-5, 7 happen to equal the page numbers there).
            above = i == 0 or not all_lines[i - 1].strip()
            below = i == len(all_lines) - 1 or not all_lines[i + 1].strip()
            # A 4-digit value in 1900-2100 is a year as readily as a page
            # number (a year axis, a "Year" column); the later 4-digit rule
            # excludes that range too, so the verdict does not lose anything the
            # pipeline used to strip (consult 2026-10-08, Sonnet finding 3).
            year_like = 1900 <= int(m.group(2)) <= 2100
            if (above or below) and not year_like:
                cands.append((k, min(k, n - 1 - k), int(m.group(2))))
        per_page.append(cands)
        all_bare.append(bare)
    # A document can carry more than one pagination: an accepted manuscript
    # numbered 1-10 followed by its supplement numbered 1-20
    # (10.1016/j.jesp.2020.104052). Electing only the largest made a second pass
    # elect the other once the first was blank -- non-idempotent. So every
    # SEGMENT is elected: a run of >= _PAGINATION_MIN_RUN near-consecutive pages
    # sharing one offset, longest first, on pages no longer segment claimed.
    pages_by_offset: dict[int, list[int]] = collections.defaultdict(list)
    for pi, cands in enumerate(per_page):
        for off in sorted({v - pi for _k, _d, v in cands}):
            pages_by_offset[off].append(pi)
    segments: list[tuple[int, int, list[int]]] = []  # (-length, offset, pages)
    for off, pis in pages_by_offset.items():
        run = [pis[0]]
        for pi in pis[1:] + [None]:
            # One unnumbered page (a full-page figure, an opener) does not end
            # a segment.
            if pi is not None and pi <= run[-1] + 2:
                run.append(pi)
                continue
            if len(run) >= _PAGINATION_MIN_RUN:
                segments.append((-len(run), off, run))
            if pi is not None:
                run = [pi]
    segments.sort()
    offset_of: dict[int, int] = {}  # page index -> elected offset
    covered = 0
    for _neg, off, run in segments:
        free = [pi for pi in run if pi not in offset_of]
        if len(free) < _PAGINATION_MIN_RUN or len(free) != len(run):
            continue  # overlaps an elected segment: not a pagination of its own
        for pi in run:
            offset_of[pi] = off
        covered += len(run)
    # The page count is the form feeds OR the text's volume, whichever is
    # larger. Normalization keeps only some form feeds (10.1016/j.jesp.2020.104052:
    # 31 in, 9 out), so on a second pass the form-feed count shrinks while the
    # text does not, and footnote markers 2-5, 7 -- left alone on pass 1 -- read
    # as half the "pages". At _CHARS_PER_PAGE no paper of the 122-paper sample
    # loses its pagination (3,000 would cost one dense paper).
    est_pages = max(len(pages), len(raw) / _CHARS_PER_PAGE)
    if covered < _PAGINATION_MIN_PAGE_SHARE * est_pages:
        return PaginationVerdict({})
    chosen: dict[int, int] = {}  # page index -> nonblank line index
    for pi, cands in enumerate(per_page):
        if pi not in offset_of:
            continue
        hits = sorted((d, k) for k, d, v in cands if v == pi + offset_of[pi])
        if len(hits) == 1 or (len(hits) > 1 and hits[0][0] < hits[1][0]):
            chosen[pi] = hits[0][1]
    # Ordinal of each chosen line among ALL bare lines of its value, in order,
    # and its non-blank neighbours (across page breaks) for the drifted-count
    # fallback in `_apply_pagination_verdict`.
    flat = [ln for pg in pages for ln in pg.split("\n") if ln.strip()]
    seen: collections.Counter[int] = collections.Counter()
    ordinals: dict[int, set[int]] = collections.defaultdict(set)
    context: dict[int, list[tuple[str, str]]] = collections.defaultdict(list)
    pos = 0
    for pi, (pg, by_k) in enumerate(zip(pages, all_bare)):
        for k in range(sum(1 for ln in pg.split("\n") if ln.strip())):
            if k in by_k:
                v = by_k[k]
                if chosen.get(pi) == k:
                    ordinals[v].add(seen[v])
                    prev = flat[pos - 1].strip() if pos > 0 else ""
                    nxt = flat[pos + 1].strip() if pos + 1 < len(flat) else ""
                    context[v].append((prev, nxt))
                seen[v] += 1
            pos += 1
    return PaginationVerdict(
        {v: (frozenset(o), seen[v]) for v, o in ordinals.items()},
        {v: tuple(c) for v, c in context.items()},
    )


def _apply_pagination_verdict(t: str, verdict: PaginationVerdict) -> str:
    """Blank the page-number lines ``verdict`` names, keeping their page breaks.

    A value whose occurrence count in ``t`` no longer equals the raw count is
    left alone and recorded (``pagination_verdict_stale``): some earlier step
    removed or created such a line, so "the k-th occurrence" no longer names
    the same line. Leaving a page number is cosmetic; blanking the wrong line
    deletes a value.
    """
    if not verdict.members:
        return t
    lines = t.split("\n")
    where: dict[int, list[int]] = collections.defaultdict(list)
    for i, ln in enumerate(lines):
        m = _PAGINATION_LINE_RE.fullmatch(ln)
        if m:
            where[int(m.group(2))].append(i)
    def _neighbour(i: int, step: int) -> str:
        j = i + step
        while 0 <= j < len(lines):
            s = lines[j].strip(PAGE_BREAK + " \t")
            if s:
                return s
            j += step
        return ""

    for v, (ords, total) in verdict.members.items():
        found = where.get(v, [])
        if len(found) == total:
            targets = [found[o] for o in ords]
        else:
            # The count drifted (an earlier step removed or created a line of
            # this value), so "the k-th occurrence" no longer names the same
            # line. Find each page number again by a neighbour it had in the raw
            # text; only a UNIQUE match is taken. Without this a second pass,
            # whose counts no longer drift, strips what the first pass skipped
            # (10.1016/j.jesp.2020.104052, measured 2026-10-08).
            # Normalization rewrites the neighbours too (line joins,
            # dehyphenation, a stripped running header), so the test is
            # containment of a short raw tail / head, not equality.
            targets = []
            for prev, nxt in verdict.context.get(v, ()):
                tail, head = prev[-16:], nxt[:16]
                hits = [
                    i for i in found
                    if (len(tail) >= 8 and tail in _neighbour(i, -1))
                    or (len(head) >= 8 and head in _neighbour(i, 1))
                ]
                if len(hits) == 1:
                    targets.append(hits[0])
                else:
                    record_fallback(
                        "pagination_verdict_stale",
                        detail=f"{v}: {len(found)} != {total}, {len(hits)} context hits",
                    )
        for i in targets:
            lines[i] = page_break_residue(lines[i])
    return "\n".join(lines)


def _strip_standalone_page_numbers(
    t: str, verdict: PaginationVerdict | None | bool = True
) -> str:
    """Blank a line holding only a page number, keeping the page break.

    2026-10-08: when the text is paginated the decision is
    :func:`_pagination_verdict`'s, taken on the RAW text and passed in by the
    caller (``verdict``); the default (``True``) computes it from ``t`` itself.
    ``None`` -- no form feed anywhere -- keeps the line-space rule below for
    that unpaginated channel, unchanged.

    A page NUMBER is furniture; a page BOUNDARY is structure (v1.9.57, L-052);
    and -- v1.9.59 -- a bare integer in the BODY of a page is neither of those.
    It is a VALUE.

    The rule was a single MULTILINE substitution with no page context, so it
    deleted every line whose whole content was a small integer. pdftotext emits a
    narrow numeric table column as ONE CELL PER LINE, which is that shape exactly,
    so the rule destroyed published estimates -- and destroyed them selectively,
    since `-4`, `0.5` and `1000` do not match while `0`, `4` and `999` do.

    MEASURED on `10.1136/bmj-2024-080924` (BMJ), supplementary appendix Table S1
    p6: the row "Number of Advancement Maneuvers (attempt #2)" prints a
    coefficient of `0` with interval `(-1.5 to 1.5)` and `p = 0.999`, and docpluck
    delivered the interval and the p-value **with no estimate**. A confidence
    interval attached to nothing is worse than a wrong number, because there is
    nothing for a reader to challenge. Reported by ESCImate as `2026-08-09/DP-14`,
    whose "column-major dump" diagnosis turned out to be this deletion.

    ONE GATE, STRUCTURAL, never inferential -- nothing asks what the number ought
    to be:

    * a **pagination run** -- `value - page_index` constant across >= 3 distinct
      pages. That is what pagination IS, and a table column cannot satisfy it,
      because its integers sit on ONE page. It is also position-independent, and
      therefore idempotent, which a margin test is not: see the note above
      `_HEADER_ZONE_LINES` for why the obvious "top or bottom of the page" gate
      was built, measured at 9 strips in 1,103, and removed.
    Two other gates were built and removed, both measured rather than argued --
    a page-margin band (9 strips in 1,103) and an affiliation-marker adjacency
    rule (cost the renderer a `## Abstract` heading). See `_HEADER_ZONE_LINES`.

    The matched line is BLANKED rather than removed, exactly as the previous
    substitution did: v1.9.57's corpus measurement ("0 lines removed, 0 added")
    depends on the line count being preserved, and downstream steps navigate by
    line position. The form feed is no longer part of the pattern because the
    caller now splits on it -- which is what makes "where on the page" askable at
    all, and it keeps the boundary by construction rather than by capture-group.

    RULE 0g -- this step DELETES, so it must answer the three questions:

    1. *Could it delete a published quantity?* It DID, which is why the gate
       exists. Site census over the 26-paper baseline: 345 margin sites against
       1,987 body-interior ones across 26/26 papers, 239 of them in 17 papers
       standing beside an interval or a p-value
       (`python tools/diag/page_number_strip_blast_radius.py --baseline`).
       Effect, measured THROUGH THE SHIPPED PIPELINE rather than by calling
       this function on raw text -- the distinction is not cosmetic, see the
       note above about form feeds: **1,159 page numbers stripped across the 26
       papers, 1,100 bare-integer lines surviving to the output.** The old rule
       removed roughly 2,330, i.e. both halves. Line count is preserved on every
       paper -- the parity v1.9.57 was measured against.
    2. *Does anything RECORD the deletion?* Yes -- the call site tracks step
       `P0_standalone_page_numbers` with metric `page_numbers_stripped`.
    3. *Is a "duplicate" really duplicated?* Not applicable; not a deduplication.
    """
    if verdict is True:
        verdict = _pagination_verdict(t)
    if verdict is not None:
        return _apply_pagination_verdict(t, verdict)
    lines = t.split("\n")

    # Every bare-integer line, by absolute line number.
    candidates: list[tuple[int, int, str]] = []
    for i, ln in enumerate(lines):
        m = _PAGE_NUMBER_LINE_RE.fullmatch(ln)
        if m:
            # The leading form feed is CAPTURED and put back when the line is
            # blanked. A page number is often the first thing on a new page, so
            # the break shares its line -- excluding it from the class instead
            # stopped those lines matching at all, and '496'..'502' reappeared in
            # the body of 10.1016/j.jesp.2009.12.010. See LESSONS L-052.
            candidates.append((i, int(ln.strip()), m.group(1)))
    if len(candidates) < _PAGINATION_MIN_RUN:
        return t

    # THE RUN IS FOUND IN LINE SPACE, NOT PAGE SPACE, and that is the whole
    # reason this works at all. The first implementation split on the form feed
    # and required `value - page_index` to be constant. It was correct on the raw
    # extraction and INERT where the rule actually runs: measured at the call
    # site, `ieee_access_5` arrives with **1 form feed for 17 pages** and
    # `nat_comms_5` the same, because earlier steps consume the boundaries. The
    # gate stripped 0 lines on both. A measurement taken on the raw text said
    # otherwise, which is the "test the composition that ships" trap exactly.
    #
    # What survives without page marks is the arithmetic: consecutive page
    # numbers ascend by one, in reading order, separated by a whole page of
    # text. So the run is a subsequence of candidates whose values are
    # v, v+1, v+2, ... and whose line gaps are all at least
    # `_PAGINATION_MIN_LINE_GAP`. A table column also ascends by one -- `1 2 3 4
    # 5` down a narrow cell -- but its members are ADJACENT lines, so the gap
    # requirement excludes it by construction. That is the discriminator; the
    # value itself is never consulted.
    paginated: set[int] = set()
    for start in range(len(candidates)):
        run = [candidates[start]]
        for i, value, ff in candidates[start + 1:]:
            prev_i, prev_v, _ = run[-1]
            if value == prev_v + 1 and i - prev_i >= _PAGINATION_MIN_LINE_GAP:
                run.append((i, value, ff))
        if len(run) >= _PAGINATION_MIN_RUN:
            paginated.update(i for i, _, _ in run)

    if not paginated:
        return t
    # Delete the NUMBER, keep the BOUNDARY: each blanked line is replaced by the
    # form feeds it carried, never by the empty string. L-052.
    form_feeds = {i: ff for i, _value, ff in candidates}
    for i in paginated:
        lines[i] = form_feeds[i]
    return "\n".join(lines)

_NONSPACE_CTRL_RE = re.compile(r"[\x00-\x08\x0e-\x1f\x7f]")


# A BACKSPACE standing at the END of a line is running-header debris. Measured
# over the 30-paper held-out PMC corpus (2026-08-21): ALL 33 occurrences of
# U+0008 have the identical context `'.'` + BS + `'\n'`, and ZERO have the
# overstrike signature `(.)\x08\1`, so removing them cannot manufacture a
# doubled letter. Deliberately NOT the full `_NONSPACE_CTRL_RE` class: U+0002,
# U+0003, U+0004 and U+0007 are corrupted CONTENT glyphs in the same corpus
# (`Schri\x02macher` = "Schrittmacher"; `No\x04allsanitat` = "Notfall…";
# `A\x03 -B\x03 helices`), and deleting those destroys text. Delete furniture,
# never data.
_LINE_FINAL_BACKSPACE_RE = re.compile(r"\x08(?=\n|$)")


def _strip_furniture_controls(t: str) -> str:
    """Remove line-final U+0008 BACKSPACE -- running-header debris pdftotext
    glues onto a real line.

    Exposed as a named function rather than an inline `re.sub` so its test pins
    THIS rule instead of a retyped copy of it.

    docpluck already knew this character was noise: `_key` (below) has discarded
    it since v1.9.57, when one stray BACKSPACE made a running header unequal to
    its layout-channel twin and therefore unstrippable. But the fix went into the
    COMPARISON KEY only, so the character survived into the emitted text -- where
    `sections/annotators/text.py::_prior_paragraph_is_sentence_terminated`, an
    unrelated rule, then landed on it and vetoed the heading that followed. On
    `10.3389/fvets.2025.1645266` (PMC13137375) that single character cost the
    document its `1 Introduction` heading, and greedy span-fill handed the whole
    69,849-character article to the preceding `KEYWORDS` span.

    RULE 0g — this step DELETES, so it must answer the three questions:

    1. *Could it delete a published quantity?* No, and this is measured rather
       than argued: the class is a single codepoint that cannot be part of any
       number or word, and all 33 corpus occurrences carry the identical
       context `'.'` + BS + newline. It therefore does not consult
       `render._carries_statistical_content` — that predicate answers about a
       LINE, and nothing here removes a line. (F0 declines the same predicate
       for its own measured reason, recorded above `_detect_repeating_lines`.)
    2. *Does anything RECORD the deletion?* Yes — the call site tracks step
       `C0_furniture_control_strip` with metric `furniture_controls_stripped`,
       and what is deliberately NOT removed is counted in
       `NormalizationReport.residual_control_chars`.
    3. *Is a "duplicate" really duplicated?* Not applicable; this is not a
       deduplication.
    """
    return _LINE_FINAL_BACKSPACE_RE.sub("", t)


def _key(s: str) -> str:
    """Canonical comparison key for one line of text.

    ONE definition, shared by the layout side (which builds the furniture keys)
    and the text side (which matches lines against them). It used to be a closure
    inside `_f0_strip_running_and_footnotes`; hoisting it is what makes the two
    sides provably the same rule rather than two copies of it.
    """
    # NFKC: pdfplumber and pdftotext disagree on ligature glyphs, and F0 runs
    # before S3 decomposes them in the text.
    return " ".join(unicodedata.normalize("NFKC", _NONSPACE_CTRL_RE.sub("", s)).split())


# A running head and its folio are often ONE span ("Disease, Self-Perception, and
# Behavior 441", "442  Mortensen et al."), so the head never repeats exactly from
# page to page. The folio is a 1-4 digit token at either end; the head is what is
# left, and only when that is still a real line (>= 4 characters, a letter in it).
_FOLIO_EDGE_RE = re.compile(r"^\d{1,4}\s+(?=\S)|(?<=\S)\s+\d{1,4}$")


_EDGE_LINES = 3  # how deep into a page a page-edge-only strip may reach


def _strip_folio(text: str) -> str:
    head = _FOLIO_EDGE_RE.sub("", text.strip()).strip()
    return head if len(head) >= 4 and re.search(r"[A-Za-z]", head) else text.strip()


def _folio_number(text: str) -> int | None:
    """The page number `_strip_folio` would remove, or None."""
    t = text.strip()
    if _strip_folio(t) == t:
        return None
    m = re.match(r"^(\d{1,4})\s", t) or re.search(r"\s(\d{1,4})$", t)
    return int(m.group(1)) if m else None


# A line that carries a statistic or a comparison is never a running head for the
# weaker rules below, however often it repeats: a significance legend ("Note.
# * p < .05, ** p < .01") on alternate pages has exactly the recto/verso shape
# (review 2026-10-24). A DOI's dotted digits are NOT matched -- a DOI is the
# commonest thing in a running head (see the note in _f0_strip_running_and_footnotes).
_STATISTIC_SHAPE_RE = re.compile(r"[<=>\u2264\u2265]|%|\b[pPtFrdN]\s*\(")


def _numbers_are_folios(pairs: list[tuple[int, int | None]]) -> bool:
    """True when the numbers stripped from one head can be page numbers.

    Page numbers are distinct and rise with the page. "Study 1" on three pages
    and "Study 2" on three more fold to the same "Study", but their numbers
    repeat, so they are headings, not one head with a folio (review 2026-10-24).
    """
    nums = [(i, n) for i, n in sorted(pairs) if n is not None]
    if len(nums) > 1 and len({n for _, n in nums}) == 1:
        return True  # one constant number ("... 63(3) 2015"): part of the line itself
    if len({n for _, n in nums}) != len(nums):
        return False
    return all(b[1] > a[1] for a, b in zip(nums, nums[1:]))


def _detect_repeating_lines(layout, *, position: str) -> set[str]:
    """Return text lines that appear at the top (or bottom) of >=50% of pages."""
    if len(layout.pages) < 2:
        return set()
    counts: dict[str, int] = {}
    for page in layout.pages:
        if not page.spans:
            continue
        y_sorted = sorted(page.spans, key=lambda s: s.y0)
        if position == "top":
            candidates = [y_sorted[-1].text.strip()] if y_sorted else []
        else:
            candidates = [y_sorted[0].text.strip()] if y_sorted else []
        for c in candidates:
            if c:
                counts[c] = counts.get(c, 0) + 1
    threshold = len(layout.pages) // 2 + 1
    return {line for line, n in counts.items() if n >= threshold}


def _detect_running_heads(layout, *, position: str) -> set[str]:
    """Running heads `_detect_repeating_lines` cannot see (2026-10-23).

    Judged on the extreme span with its folio removed (`_strip_folio`):

    1. on MORE THAN HALF the pages once the folio is gone -- a head whose folio
       is fused into its span never repeats exactly;
    2. RECTO/VERSO: on at least 3 pages, ALL of one parity, covering >= 3/4 of
       that parity's pages after page 1 -- alternating heads (title on even
       pages, authors on odd ones). Each sits on half the pages or fewer, so
       the >half rule can never take it; measured on 10.1177/0956797610361706,
       where both heads (4 of 8 pages, 3 of 8) reached the rendered body.

    These are WEAKER signals than an exact repeat, so the caller strips a line
    matched only here at a PAGE EDGE of the text channel and nowhere else: a
    figure's axis title can be the same words as the running head
    (10.1177/0956797618780353, "Emotional Ambiguity").
    """
    if len(layout.pages) < 2:
        return set()
    seen: dict[str, list[tuple[int, int | None]]] = {}
    for page in layout.pages:
        if not page.spans:
            continue
        y_sorted = sorted(page.spans, key=lambda s: s.y0)
        span = y_sorted[-1] if position == "top" else y_sorted[0]
        c = _strip_folio(span.text)
        if c:
            seen.setdefault(c, []).append((page.page_index, _folio_number(span.text)))
    threshold = len(layout.pages) // 2 + 1
    # parity slots come from the pages actually present: a page subset need not
    # run 0..n-1
    present = [p.page_index for p in layout.pages]
    out: set[str] = set()
    for line, pairs in seen.items():
        if _STATISTIC_SHAPE_RE.search(line) or not _numbers_are_folios(pairs):
            continue
        idx = [i for i, _ in pairs]
        if len(idx) >= threshold:
            out.add(line)
            continue
        later = [i for i in idx if i >= 1]
        parities = {i % 2 for i in idx}
        # three pages AFTER the first: page 1 is front matter, not the pattern
        if len(later) < 3 or len(parities) != 1:
            continue
        parity = parities.pop()
        slots = [i for i in present if i >= 1 and i % 2 == parity]
        if slots and len(later) * 4 >= len(slots) * 3:
            out.add(line)
    return out


# F0's footnote appendix opens with this; text after it is not page text.
_F0_APPENDIX_SEP = "\n\f\f\n"


def _f0_strip_running_and_footnotes(
    raw_text: str, layout, table_regions: list[dict] | None = None,
) -> tuple[str, list[tuple[int, int]], list[str]]:
    """Strip running headers/footers and footnotes from the text-channel body.

    The body stays sourced from ``raw_text`` (the pdftotext text channel); the
    layout channel is used only to *identify* which lines are running
    headers/footers/footnotes, which are then removed from ``raw_text`` (headers
    and footers dropped; footnotes moved to a ``\\n\\f\\f\\n`` appendix). This is
    the L-001/L-007 text-channel/layout-channel split — the body is never
    rebuilt from ``span.text``, which previously caused the v2.4.86 word-gluing
    and two-column interleaving regressions.

    Returns ``(post_strip_text_with_appendix, footnote_spans_in_raw_text,
    footnote_texts)``. ``footnote_texts`` is parallel to the spans list —
    ``footnote_texts[i]`` is the raw_text slice for ``footnote_spans[i]``.
    """
    from .extract_layout import LayoutDoc

    if not isinstance(layout, LayoutDoc) or not layout.pages:
        return raw_text, [], []

    body_size = _body_size(layout)

    # Pre-index table regions by 1-indexed page number for fast lookup.
    regions_by_page: dict[int, list[tuple[float, float, float, float]]] = {}
    if table_regions:
        for r in table_regions:
            page = int(r.get("page", 0))
            bbox = r.get("bbox")
            if page < 1 or not bbox or len(bbox) != 4:
                continue
            regions_by_page.setdefault(page, []).append(tuple(bbox))  # type: ignore[arg-type]

    def _span_in_table_region(span_y0: float, span_y1: float, span_x0: float,
                              span_x1: float, page_1based: int) -> bool:
        for rx0, rtop, rx1, rbot in regions_by_page.get(page_1based, ()):
            # Span y-range overlaps region y-range AND x-range overlaps region x-range.
            if span_y1 < rtop or span_y0 > rbot:
                continue
            if span_x1 < rx0 or span_x0 > rx1:
                continue
            return True
        return False

    # ── Classify spans → build strip-key SETS (do NOT rebuild body) ─────────
    # L-001 / L-007: the body MUST stay sourced from the text channel
    # (``raw_text`` = pdftotext), which already has correct column reading-order
    # AND correct inter-word spacing. Earlier this step rebuilt the whole body
    # from ``span.text``, which is what made both the v2.4.86 word-gluing
    # (spaces dropped on tight-kerned PDFs) and the residual two-column
    # interleaving (y-only span grouping merges left+right columns) possible.
    # The layout channel is used here ONLY to *identify* which lines are running
    # headers / footers / footnotes; those lines are then stripped from the
    # pdftotext body. Sourcing the body from pdftotext lifts the held-out PMC
    # token-F1 mean from ~0.745 (span rebuild) to ~0.77 (pdftotext + F0 strip),
    # on par with raw pdftotext — see an internal handoff doc (2026-06-13) and L-007.
    # A strip-key must be distinctive enough that a coincidental body line can't
    # collide with it under content matching: skip pure-numeric and very short
    # keys. Standalone page numbers / short banners are handled downstream by
    # P0 / P0r / R2 and are absent from the JATS body anyway, so excluding them
    # here costs nothing and removes the only realistic false-strip vector.
    def _usable(k: str) -> bool:
        return len(k) >= 4 and not k.isdigit()

    repeating_header_lines = _detect_repeating_lines(layout, position="top")
    repeating_footer_lines = _detect_repeating_lines(layout, position="bottom")
    running_head_lines = (_detect_running_heads(layout, position="top")
                          | _detect_running_heads(layout, position="bottom"))
    # NOTE ON THE DELETION GUARD (rule 0g). Every step that removes content is
    # expected to consult `render._carries_statistical_content`. It is
    # deliberately NOT consulted here, and the reason is measured rather than
    # assumed: that predicate answers True for
    # `Frey et al. 10.3389/fpubh.2025.1693310` because a DOI is a run of
    # dot-separated numbers. A DOI is the commonest thing in a running header, so
    # the guard would veto stripping headers F0 strips correctly TODAY -- it
    # would be a regression, not a safety net.
    #
    # What replaces it is a stronger, typographic argument: a line only reaches
    # these sets by being drawn at the extreme top or bottom of MORE THAN HALF
    # the pages. A published statistic does not appear identically at y0=34 on
    # thirteen consecutive pages. The repetition IS the evidence.

    header_footer_keys: set[str] = set()
    edge_keys: set[str] = set()  # stripped only at a page edge (see _detect_running_heads)
    footnote_keys: set[str] = set()

    for page in layout.pages:
        body_y_min, body_y_max = _body_y_band(page, body_size)
        zone_ids = _footnote_zone_spans(page, body_size, _span_in_table_region)
        for span in page.spans:
            line_text = span.text.strip()
            if not line_text:
                continue

            is_header = (
                line_text in repeating_header_lines
                or span.y0 > body_y_max + 30
            )
            is_footer = (
                line_text in repeating_footer_lines
                and span.y0 < body_y_min - 30
            )
            is_footnote = (
                span.y0 < body_y_min - 30
                and span.font_size < body_size * 0.92
                and not is_footer
                and not _span_in_table_region(
                    span.y0, span.y1, span.x0, span.x1, page.page_index + 1,
                )
            ) or (id(span) in zone_ids and not is_footer)

            k = _key(line_text)
            if not _usable(k):
                continue
            head = _strip_folio(line_text)
            if head in running_head_lines:
                # pdftotext usually puts the folio on its own line, so the head
                # appears in the text channel without it: key both forms.
                edge_keys.add(k)
                hk = _key(head)
                if _usable(hk):
                    edge_keys.add(hk)
            if is_header or is_footer:
                header_footer_keys.add(k)
            elif is_footnote:
                footnote_keys.add(k)

    # A header key that is also classified as a footnote elsewhere is dropped as
    # a header (never moved to the appendix, never kept as body).
    footnote_keys -= header_footer_keys | edge_keys
    edge_keys -= header_footer_keys

    # ── Strip identified lines FROM the pdftotext body, preserving its order ──
    # Treat BOTH "\n" and "\f" (the pdftotext page separator, emitted bare with
    # no surrounding newline) as line boundaries, so a page-boundary line is not
    # glued to the next page's running header. We split keeping the separators so
    # byte offsets into raw_text stay exact for the footnote spans — str.split()
    # / str.splitlines() would lose that exactness and also over-split on Unicode
    # separators.
    out_parts: list[str] = []
    footnote_chunks: list[str] = []
    footnote_raw_spans: list[tuple[int, int]] = []
    footnote_raw_texts: list[str] = []  # parallel to footnote_raw_spans

    segments = re.split(r"([\n\f])", raw_text)  # [content, sep, content, sep, ..., content]

    # Content segments that are among the first or last _EDGE_LINES non-blank
    # lines of their pdftotext page -- the only places an edge_keys line goes.
    # Never on the first page: there a line equal to the running head is the
    # article's title (review 2026-10-24).
    at_page_edge: set[int] = set()
    if edge_keys:
        page_lines: list[int] = []
        page_no = 0
        for idx in range(0, len(segments), 2):
            if segments[idx].strip():
                page_lines.append(idx)
            sep = segments[idx + 1] if idx + 1 < len(segments) else PAGE_BREAK
            if sep == PAGE_BREAK:
                if page_no > 0:
                    at_page_edge.update(page_lines[:_EDGE_LINES])
                    at_page_edge.update(page_lines[-_EDGE_LINES:])
                page_lines = []
                page_no += 1

    # NOTE — a CONTAINMENT arm was written here and REVERTED. The two channels
    # do not agree where a line ends (pdfplumber groups a footer into one span;
    # pdftotext emits `frontiersin.org` on a line of its own), so a line whose
    # key is CONTAINED in a furniture key and which also recurs at least the
    # page threshold looked like a safe way to match the split pieces.
    #
    # It is NOT safe, and the corpus said so: `10.5465/amle.2017.0488` lost the
    # table column header `Rank` ENTIRELY (19 occurrences -> 0), plus most of
    # `Citations` (38 -> 11) and `Source` (43 -> 17); `10.1111/jomf.13036` lost
    # `Cheng` (30 -> 3). A short repeated table label is a substring of all
    # sorts of things. See LESSONS L-054.

    offset = 0
    for idx in range(0, len(segments), 2):
        content = segments[idx]
        sep = segments[idx + 1] if idx + 1 < len(segments) else ""
        consumed = len(content) + len(sep)
        stripped = content.strip()
        k = _key(stripped)

        def _drop() -> None:
            """Delete this line but KEEP a page break that followed it.

            The segment split attaches the separator AFTER a line to that
            line, so consuming a stripped line silently consumed its page
            break too. A running footer is the LAST line on its page, so
            stripping the footer deleted the boundary -- measured on
            PMC13137057, all 15 form feeds disappeared from the output, which
            destroyed the footnote-appendix marker downstream and folded a
            6,055-char appendix back into the body. The furniture is
            furniture; the page boundary is structure, and downstream steps
            navigate by it. See LESSONS L-052.
            """
            if sep == PAGE_BREAK:
                out_parts.append(sep)

        if k and _usable(k) and (k in header_footer_keys
                                 or (k in edge_keys and idx in at_page_edge)):
            # Counted: F0 deleted furniture without a trace, and a
            # consumer could not tell 0 lines removed from 300.
            record_fallback("f0_furniture_line_removed")
            _drop()
            offset += consumed
            continue
        if k and _usable(k) and k in footnote_keys:
            # Record exact (start, end) so report.footnote_texts[i] equals
            # raw_text[start:end] (the spans/texts arrays stay parallel).
            lead = len(content) - len(content.lstrip())
            start = offset + lead
            end = start + len(stripped)
            footnote_raw_spans.append((start, end))
            footnote_raw_texts.append(stripped)
            footnote_chunks.append(stripped)
            # THE FOOTNOTE BRANCH MUST CALL `_drop()` TOO. The header/footer
            # branch four lines above does; this one did not, and a footnote is
            # by definition the LAST content on its page, so the separator it
            # consumed is a page boundary more often than not. This is the
            # "a fix covers the case in front of it" shape: v1.9.57 fixed the
            # branch it was looking at and left its neighbour, and the v1.9.60
            # sweep counted this function as already done.
            _drop()
            offset += consumed
            continue
        out_parts.append(content + sep)
        offset += consumed

    body = "".join(out_parts)
    if footnote_chunks:
        appendix = _F0_APPENDIX_SEP + "\n\n".join(footnote_chunks)
    else:
        appendix = ""
    return body + appendix, footnote_raw_spans, footnote_raw_texts


def _detect_recurring_page_numbers(raw_text: str) -> set[int]:
    """Return integers that appeared as standalone-line page numbers ≥2 times.

    Threshold ≥2 (not ≥3) — short articles only repeat the page header on a
    handful of pages, so we'd miss real artifacts (e.g. RSOS p.41 in
    Li&Feldman appears only twice as standalone). Combined with the lowercase-
    surround guard in R2, ≥2 is safe.
    """
    counts: dict[int, int] = {}
    for line in raw_text.split("\n"):
        s = line.strip()
        # ASCII-only digit check: `str.isdigit()` matches Unicode superscripts
        # (², ³) which would crash int() — guard with isascii() first.
        if 1 <= len(s) <= 3 and s.isascii() and s.isdigit():
            n = int(s)
            if 1 <= n <= 999:
                counts[n] = counts.get(n, 0) + 1
    return {n for n, c in counts.items() if c >= 2}


# v2.4.17 (NORMALIZATION_VERSION 1.8.5): R2 noun-exception list.
#
# R2 strips inline digits in references span when the digit value also appears
# as a standalone line elsewhere in the doc (treated as a page-number leak).
# BUT some PDFs have many standalone-digit lines that aren't page numbers
# (table cell values, footnote markers, etc.) — those falsely contaminate
# the candidate set.
#
# Confirmed at v2.4.16: amle_1 has "20" as a standalone line 4+ times (Yes/No
# table cell values), causing R2 to strip "20" from the legitimate reference
# title "The first 20 years of Organizational Research Methods" → "The first
# years of …". Same for "40" in "The Journal of Management's first 40 years"
# → "first years".
#
# Fix: a negative-lookahead exception list. If the digit is followed by a
# whitespace-then-noun-class word (years, days, hours, percent, participants,
# people, etc.), the digit is part of a body phrase, NOT a page-number leak —
# do not strip.
_R2_BODY_NOUN_PATTERN = re.compile(
    r"(?:years?|days?|months?|weeks?|hours?|minutes?|seconds?|"
    r"percent|cents?|dollars?|pounds?|kilograms?|kg|grams?|cm|mm|m|km|"
    r"miles?|inches?|feet|points?|times?|samples?|individuals?|"
    r"participants?|subjects?|respondents?|cases?|trials?|studies?|"
    r"articles?|papers?|books?|chapters?|sources?|authors?|"
    r"countries?|nations?|institutions?|universities?|firms?|"
    r"companies?|organizations?|teams?|groups?|hospitals?|schools?|"
    r"records?|entries?|observations?|measurements?|events?|incidents?|"
    r"people|persons?|adults?|children|students?|patients?|workers?|"
    r"employees?|managers?|leaders?|followers?|users?|members?|"
    r"votes?|comments?|ratings?|reviews?|posts?|tweets?|messages?|"
    r"items?|conditions?|variables?|categories?|topics?|themes?|"
    r"instruments?|measures?|scales?|factors?|dimensions?|domains?|"
    r"experiments?|datasets?|samples?|tasks?|stimuli|questions?)\b",
    re.IGNORECASE,
)

# v2.4.84 (NORMALIZATION_VERSION 1.9.31): R2 quantifier-head pre-context guard.
#
# The body-noun allowlist above is necessarily incomplete — it can never
# enumerate every countable noun a reference title might quantify ("3
# instruments", "5 trajectories", "12 heuristics", …). The amle_1 fix
# (v2.4.17) added nouns one at a time; the plos_med_1 "Clinimetric properties
# of 3 instruments" → "… of instruments" drop (filed by Scimeto
# 2026-06-10, same class as the earlier Mayiwar case) is the same whack-a-mole
# recurring.
#
# A genuine page-number leak and a legitimate quantifier are distinguished by
# the word IMMEDIATELY PRECEDING the digit, not the noun after it:
#   * quantifier — the digit heads a noun phrase, so it follows a CLOSED-CLASS
#     function word (article / preposition / determiner): "of 3 instruments",
#     "the 5 factors", "first 20 years", "only 3 studies".
#   * page leak — the digit interrupts a content phrase, so it follows a
#     CONTENT word (adjective / noun): "psychological 41 science",
#     "recovery 12 in a population".
# Function words are a finite closed class, so keying on them generalizes where
# the open-ended noun list cannot. This guard is purely ADDITIVE — it only
# ever PRESERVES a digit (returns True), never strips one — so it cannot make
# R2 strip anything it did not already strip (no false-positive page numbers
# newly retained beyond the safe direction). Per docpluck's correctness
# asymmetry, silently deleting a digit from a scientific reference title (rule
# 0a, NO TEXT MAY DISAPPEAR) is far worse than leaving a stray page number, so
# biasing toward preserve at a quantifier head is the correct trade.
_R2_QUANTIFIER_HEAD_WORDS = frozenset(
    {
        # articles
        "a", "an", "the",
        # prepositions
        "of", "in", "on", "at", "to", "for", "with", "by", "from", "as",
        "into", "than", "between", "among", "amongst", "through", "during",
        "after", "before", "over", "under", "about", "across", "per",
        "within", "upon", "against", "toward", "towards", "around",
        # conjunctions
        "and", "or", "nor", "but",
        # determiners / quantifier-context heads
        "all", "both", "these", "those", "some", "any", "each", "every",
        "first", "last", "next", "only", "total", "following", "remaining",
        "top", "approximately", "nearly", "least", "most", "up", "least",
        "another", "additional", "further", "respective", "successive",
    }
)
# Trailing-word extractor: the alphabetic word ending right before ``match_pos``
# (the optional trailing hyphen lets "well-3" style hyphenations still resolve
# to the final segment, which is what matters for the function-word lookup).
_R2_PRECEDING_WORD = re.compile(r"([A-Za-z]+)[\s ]*$")


def _r2_is_body_phrase(digit_str: str, refs_text: str, match_pos: int) -> bool:
    """Return True if the digit at ``match_pos`` is part of a body phrase
    (e.g. "20 years", "1,675 participants", "of 3 instruments") and should
    NOT be stripped by R2 (the page-number scrub).

    Two complementary, both-conservative signals — either one preserves:

    1. **Following body-noun** — the 60-char window AFTER the digit contains a
       known body-noun keyword (years, participants, instruments, …). Handles
       "20 years", "1,675 participants".
    2. **Preceding quantifier head** — the word IMMEDIATELY BEFORE the digit is
       a closed-class function word (article / preposition / determiner), so
       the digit heads a quantified noun phrase ("of 3 instruments", "the 5
       factors") rather than interrupting a content phrase. Generalizes beyond
       the finite noun list. See ``_R2_QUANTIFIER_HEAD_WORDS``.

    A genuine page-number leak ("psychological 41 science", "recovery 12 in a
    population") fails BOTH checks — the noun after isn't in the list and the
    word before is a content word — so it is still stripped.
    """
    # (1) Following body-noun. Window starts after the digit + at least one space.
    window_start = match_pos + len(digit_str)
    window = refs_text[window_start:window_start + 60]
    if _R2_BODY_NOUN_PATTERN.search(window):
        return True

    # (2) Preceding quantifier head (closed-class function word).
    m = _R2_PRECEDING_WORD.search(refs_text[:match_pos])
    if m and m.group(1).lower() in _R2_QUANTIFIER_HEAD_WORDS:
        return True

    return False


def _r2_printed_inline(raw: str, refs_text: str, m: "re.Match[str]", digit_str: str) -> bool:
    """True if the extraction printed ``word digit word`` on ONE line.

    A page number that leaks into a reference sits on its own line (or at a
    page break) and reaches the entry only when the reference lines are
    joined. A digit the extractor emitted inside a line, between the same two
    words, is part of the title: 10.1177/01461672251327169 p17 prints
    "Registered report stage 1 manuscript template." on one line, and the
    paper's page 1 put "1" in the page-number set, so R2 deleted it
    ("stage manuscript"). Typographic evidence: where the renderer put the
    digit, not which word precedes it.
    """
    before = re.search(r"([A-Za-z]+)\s*$", refs_text[:m.start() + len(m.group(1))])
    after = re.match(r"\s*([A-Za-z]+)", refs_text[m.end() - len(m.group(2)):])
    if not before or not after:
        return False
    return bool(re.search(
        rf"(?<![A-Za-z]){re.escape(before.group(1))}[ \t]+{re.escape(digit_str)}"
        rf"[ \t]+{re.escape(after.group(1))}(?![A-Za-z])",
        raw,
    ))


def _looks_like_ref_start(line: str) -> bool:
    return bool(
        _REF_START_VANCOUVER.match(line)
        or _REF_START_IEEE.match(line)
        or _REF_START_APA.match(line)
        or _REF_START_HARVARD.match(line)
    )


_BARE_REF_NUM_RE = re.compile(r"^(\d{1,3})\.\s*$")


_LAYOUT_REF_NUM_RE = re.compile(r"^(\d{1,3})\.$")
_NUMBERED_REF_LEAD_RE = re.compile(r"^(\d{1,3})\.\s+\S")

# An APA entry whose author the name patterns above cannot read -- a group
# author ("Public Health Oregon. (2015).", "U.S. Centers for Disease Control and
# Prevention. (2015)."), a bare surname ("Ladewski (2010).") or a spelled-out
# first name ("LaRiccia, Michael V. (2005).") -- still opens with a capital and
# reaches its "(YEAR). Title" within the first 90 characters, with no other
# parenthesis before it. R3 used to glue each onto the entry above
# (10.1111/jasp.12453 p28, 10.1016/j.jesp.2012.10.011 p5,
# 10.1016/j.jesp.2013.11.010 p8, 10.1177/0956797615601103 p9). Used only when
# the entry above already ends like a finished entry (see `_entry_is_complete`),
# so a line inside an entry that is still mid-sentence never qualifies.
# A line that opens with a lone initial ("G. (2015).", "P., Shoots-Reinhard,
# B., ...") is the wrapped tail of an author list, not a new entry
# (10.1525/collabra.77608 references); "U.S. Centers ..." is not a lone initial.
# An author part carries no digits and the "(YEAR)." is followed by the title:
# a wrapped journal line ending in its year ("Lancet Psychiatry 7, 875-882
# (2020).", Nature style, 10.1038/s41467-023-42320-4) is not an entry start.
_REF_START_AUTHOR_YEAR_ANY = re.compile(
    r"^(?![A-Z]\.(?:,|\s+[A-Z]\.|\s*\())"
    r"[A-Z][^()\n\d]{0,90}?\((?:1[6-9]|20)\d{2}[a-z]?\)\.\s+\S"
)


def _entry_is_complete(entry: str) -> bool:
    """The entry so far ends as an APA entry ends: a full stop or closing
    parenthesis, or a DOI / URL (no terminal punctuation, but a token with
    a slash)."""
    e = entry.rstrip()
    if not e:
        return False
    if e[-1] in ".)":
        return True
    last = e.rsplit(None, 1)[-1]
    return "/" in last


def _ref_key(s: str) -> str:
    return re.sub(r"[\W_]+", "", s.lower())[:16]


def _layout_reference_number_starts(layout) -> "dict[int, list[str]]":
    """``{n: [key, ...]}``: for every word ``n.`` the page sets at the left of a
    line with text beside it (on its baseline, within 40 pt), the normalised
    first words of that text -- the opening of entry ``n``. A number with a
    word to its LEFT on the same baseline is inside running text and skipped.
    """
    out: "dict[int, list[str]]" = {}
    for pg in getattr(layout, "pages", ()) or ():
        ws = pg.words or ()
        for w in ws:
            m = _LAYOUT_REF_NUM_RE.match(w.get("text", ""))
            if not m:
                continue
            top, x0, x1 = w["top"], w["x0"], w["x1"]
            row = [v for v in ws if v is not w and abs(v["top"] - top) <= 2.5]
            if any(v["x1"] <= x0 + 0.5 and x0 - v["x1"] < 40 for v in row):
                continue
            right = sorted((v for v in row if v["x0"] >= x1 - 0.5), key=lambda v: v["x0"])
            if not right or right[0]["x0"] - x1 >= 40:
                continue
            key = _ref_key(" ".join(v["text"] for v in right[:4]))
            if len(key) >= 5:
                out.setdefault(int(m.group(1)), []).append(key)
    return out


def _pair_reference_numbers_via_layout(refs_text: str, layout) -> tuple[str, int]:
    """Re-attach reference numbers that pdftotext streamed as their own column.

    Royal Society (and similar) bibliographies set each number in a column of
    its own; pdftotext emits the numbers as a block of bare ``N.`` lines apart
    from the entries, and the entries' wrapped lines are indistinguishable from
    entry starts in the text alone, so pairing numbers with LINES renumbers the
    list (10.1098/rsos.240120 pp20-24: "4. Ecol. Prog. Ser."). The page geometry
    says which text line each number sits beside: that line opens entry N.

    Each entry line in text order is matched against the next few expected
    numbers' opening words (a pointer, so repeated authors cannot jump the
    order); a match is prefixed ``N. ``. A bare ``N.`` line is then removed
    only when N was attached AND the line sits in a block of bare numbers (or
    is the only bare line for N), so a wrapped "article\\n1." tail stays text.
    Returns the text and the number of entries paired.
    """
    lines = refs_text.split("\n")
    bare = [(i, int(m.group(1))) for i, ln in enumerate(lines)
            if (m := _BARE_REF_NUM_RE.match(ln.strip()))]
    if len(bare) < 3 or layout is None:
        return refs_text, 0
    starts = _layout_reference_number_starts(layout)
    bare_nums = {n for _, n in bare}
    expected = sorted(n for n in starts if n in bare_nums)
    if len(expected) < 3:
        return refs_text, 0
    bare_idx = {i for i, _ in bare}
    attached: set[int] = set()
    ptr = 0
    for i, ln in enumerate(lines):
        if i in bare_idx or ptr >= len(expected):
            continue
        key = _ref_key(ln)
        if len(key) < 5:
            continue
        for k in range(ptr, min(ptr + 3, len(expected))):
            n = expected[k]
            if any(key.startswith(s[: len(key)]) and s.startswith(key[: len(s)]) for s in starts[n]):
                lines[i] = f"{n}. {ln.lstrip()}"
                attached.add(n)
                ptr = k + 1
                break
    if not attached:
        return refs_text, 0

    def _in_block(idx: int) -> bool:
        for step in (-1, 1):
            j = idx + step
            while 0 <= j < len(lines) and not lines[j].strip():
                j += step
            if j in bare_idx:
                return True
        return False

    removed: set[int] = set()
    for i, n in bare:
        if n in attached and _in_block(i):
            lines[i] = ""
            removed.add(n)
    for i, n in bare:
        if n in attached and n not in removed and sum(1 for _, m in bare if m == n) == 1:
            lines[i] = ""
            removed.add(n)
    return "\n".join(lines), len(attached)


def _pair_two_column_bibliography(refs_text: str) -> str:
    """Pair a column of bare `N.` lines with the column of entry lines that
    follows it. Used when pdftotext streams a 2-column bibliography as
    "all numbers first, then all entries" — the canonical Royal Society
    layout that broke Li&Feldman 2025 RSOS.

    Conservative: only acts when (a) the refs span begins with ≥3 bare
    `\\d+\\.` lines, (b) their numeric sequence is monotonic and starts at
    1 or 2 (no big gaps), (c) at least the same count of entry-shaped
    lines (start with capital letter or `[` for IEEE) follows after a
    blank-line break. If any precondition fails, return the input
    unchanged — R3's normal continuation join handles the standard
    single-column case.
    """
    lines = refs_text.split("\n")
    # Skip leading blanks / "References" header line.
    start = 0
    while start < len(lines) and not _BARE_REF_NUM_RE.match(lines[start].strip()):
        start += 1
        if start > 5:
            # not a leading bare-number column
            return refs_text
    if start >= len(lines):
        return refs_text
    # Collect the run of bare numbered lines.
    nums: list[tuple[int, int]] = []  # (line index, ref number)
    i = start
    while i < len(lines):
        m = _BARE_REF_NUM_RE.match(lines[i].strip())
        if not m:
            break
        nums.append((i, int(m.group(1))))
        i += 1
    if len(nums) < 3:
        return refs_text
    # Monotonic + small step (1 or 2) and starts ≤ 2.
    if nums[0][1] > 2:
        return refs_text
    for (_, a), (_, b) in zip(nums, nums[1:]):
        if not (1 <= b - a <= 2):
            return refs_text
    # Skip the blank-line gap.
    end_of_nums = nums[-1][0] + 1
    j = end_of_nums
    while j < len(lines) and not lines[j].strip():
        j += 1
    if j == end_of_nums:
        # No blank-line gap separates the two columns — likely not the
        # two-column form.
        return refs_text
    # Collect the run of entry-shaped lines (start with capital letter or
    # `[` for IEEE), at least one per number.
    entries: list[int] = []
    k = j
    while k < len(lines) and len(entries) < len(nums):
        s = lines[k].strip()
        if not s:
            break
        if s[0].isupper() or s.startswith("["):
            entries.append(k)
        else:
            # continuation of previous entry — append to it
            if entries:
                lines[entries[-1]] = lines[entries[-1]].rstrip() + " " + s
                lines[k] = ""
            else:
                # entry column did not start with a capital — bail.
                return refs_text
        k += 1
    if len(entries) < len(nums):
        # Not enough entries to pair — bail.
        return refs_text
    # Pair: prepend `N. ` to each entry, blank out the bare-number lines.
    for (num_idx, num), entry_idx in zip(nums, entries):
        lines[entry_idx] = f"{num}. {lines[entry_idx].lstrip()}"
        lines[num_idx] = ""
    return "\n".join(lines)


# ── H0 / T0 / P0 / H1 : document-shape strips (NORMALIZATION_VERSION 1.8.0) ──
# Ported from an internal design doc
# (iter-20, iter-25, iter-26, iter-27). These run BEFORE the unicode/whitespace
# steps so the line-level regexes match raw pdftotext output.

# H0: explicit publisher / journal / repository banner lines that appear in the
# document header zone. A line is dropped ONLY if it matches an explicit
# pattern — anything else (titles, authors, affiliations, unknown text) stays.
# The DOI-identifier SHAPES, defined exactly once. DOI grammar proper
# (`10.<registrant>/<suffix>`) plus the short form registered via shortdoi.org
# (`10/gt3vmw`), which downstream citation parsers accept and which the
# fixture that exposed the 2026-09-12 reference-DOI defect uses. Every regex
# below that needs to recognise a DOI identifier derives from these two
# fragments rather than restating the registrant digit-count range or the
# short-form alphabet -- a second hand-typed copy WILL drift from this one.
# Verified 2026-09-16: before this fragment existed, `_BARE_DOI_IDENTIFIER_LINE`
# independently restated the same grammar and the two disagreed on
# `doi:10/gt3vmw` (a `doi:`-prefixed short-form DOI) -- matched by
# `_BARE_DOI_IDENTIFIER_LINE`, missed by `_DOI_IDENTIFIER_IN_LINE`, which only
# recognised the short form after a `doi.org`/`dx.doi.org` URL prefix.
# PREVALENCE OF THE SHAPE THIS UNIFICATION NEWLY EXEMPTS, measured rather
# than asserted, because a divergence found by a CONSTRUCTED string is evidence
# about the code and never about the corpus. Measured 2026-09-16 over 200 PDFs
# (199 English; 1 spanish excluded and reported) sampled seed 20260912 from the
# article repository: a `doi:`-prefixed SHORT-form DOI carrying no `doi.org`
# host occurs **0 lines in 0 papers**, 0 of them in a header zone. TWO-SIDED,
# so the zero is a property of the corpus and not of a broken search: the same
# scan's control -- any bare short-form `10/xxxx` -- fires on **8 lines in 8
# papers**. The unification is therefore INERT on real documents; it is kept
# because it removes a second hand-typed copy of the DOI grammar, not because
# the shape was observed. Regenerate, and never quote these without it:
#     python tools/diag/doi_short_form_prevalence.py --sample 200 --seed 20260912
_DOI_FULL_FORM = r"10\.\d{3,9}/\S+"
_DOI_SHORT_FORM = r"10/[a-zA-Z0-9]+"

# ONE definition of "this text carries a DOI identifier", shared by the H0
# header-zone exemption and anything else that needs it.
_DOI_IDENTIFIER_IN_LINE = re.compile(
    rf"(?:\b{_DOI_FULL_FORM}"
    rf"|(?:doi\.org|dx\.doi\.org)/{_DOI_SHORT_FORM}"
    rf"|\bdoi\s*:\s*{_DOI_SHORT_FORM})",
    re.IGNORECASE,
)

_HEADER_BANNER_PATTERNS: list[re.Pattern[str]] = [
    # Bare URL line (publisher landing page).
    re.compile(r"^(?:https?://)?(?:www\.)?\S+\.(?:com|org|edu|gov|net|fr|uk|jp|cn|de|ch|nl)(?:/\S*)?$"),
    # NCBI / HHS / PMC manuscript banner (3-line block).
    re.compile(r"^HHS Public Access$"),
    re.compile(r"^Author manuscript$"),
    re.compile(r"^Published in final edited form as:.*$"),
    # Royal Society Open Science masthead.
    re.compile(r"^Cite this article:.*$"),
    re.compile(r"^Subject (?:Category|Areas):.*$"),
    re.compile(r"^Author for correspondence:.*$"),
    re.compile(r"^Received:\s+\d{1,2}\s+\w+\s+\d{4}.*$"),
    re.compile(r"^Accepted:\s+\d{1,2}\s+\w+\s+\d{4}.*$"),
    # Elsevier / ScienceDirect masthead.
    re.compile(r"^Contents lists available at\s+\S+.*$"),
    re.compile(r"^journal homepage:.*$", re.IGNORECASE),
    # Tandfonline / Taylor & Francis masthead.
    re.compile(r"^ISSN:\s*\S+.*$"),
    re.compile(r"^To cite this article:.*$"),
    re.compile(r"^To link to this article:.*$"),
    re.compile(r"^View supplementary material.*$"),
    re.compile(r"^Full Terms.*Conditions of access.*$"),
    # arXiv preprint banner.
    re.compile(r"^arXiv:\d+\.\d+(?:v\d+)?\s+\[[\w\.-]+\]\s+\d{1,2}\s+\w+\s+\d{4}\s*$"),
    # Article-type / category single-word labels.
    re.compile(r"^Article$"),
    re.compile(r"^ARTICLE$"),
    re.compile(r"^Research$"),
    re.compile(r"^Empirical Research Paper$"),
    re.compile(r"^Original (?:Investigation|Article|Research)(?:\s*\|\s*.+)?$"),
    re.compile(r"^Article\s+type[:.]\s*.*$", re.IGNORECASE),
    # AOM "r Academy of Management ..." masthead.
    re.compile(r"^r\s+Academy of Management\s+\S.*\d{4},.*$"),
    # SAGE / generic journal volume + page-range banner.
    re.compile(
        r"^[A-Z][A-Za-z &\-‐-―]{4,60}\s+\d{4},\s+Vol\.\s+\d+(?:\(\d+\))?[\s,].+$"
    ),
    # Chicago / Demography / similar: "Journal Name. YYYY Month DD; Vol(Iss): pages. doi:..."
    re.compile(
        r"^[A-Z][A-Za-z &]{3,40}\.\s+\d{4}.*\d+[:;].+doi:.*$"
    ),
    # SAGE / Cambridge / generic: "British Journal of Political Science (YYYY), Vol, pages doi:..."
    re.compile(
        r"^[A-Z][A-Za-z &]{4,60}\s+\(\d{4}\),\s+\d+,\s+\d+.{0,200}$"
    ),
    # Mangled DOI lines from publishers that overlay two PDF text runs.
    # v2.4.8: removed `^` anchor — PSPB / SAGE banners place the corrupted
    # DOI mid-line after the journal name, so the whole line is publisher
    # banner gibberish; "Dhtt" only appears in this specific corruption.
    re.compile(r".*Dhtt[Oo]ps[Ii]://.*$"),
    # Manuscript-ID gibberish like "1253268 ASRXXX10.1177/00031224241253268..."
    re.compile(r"^\d{6,}\s+[A-Z]{2,}[A-Z0-9]*\d+\.\d{4,}/.+$"),
    # §B-new-5 (NORMALIZATION_VERSION 1.9.23, 2026-05-23): SAGE/journal-ID
    # welded-banner concatenation. pdftotext serialises the journal banner,
    # DOI, journal name, and running header as ONE line because they share
    # a y-position. Shape: 2+ uppercase letters + optional digit prefix +
    # `10.dddd/` DOI prefix + DOI digit suffix + journal name + author-
    # pair, all glued together. Canonical: `PSPXXX10.1177/01461672251327169
    # Personality and Social Psychology BulletinIp and Feldman`. NO
    # whitespace separators (distinguishes from the `^\d{6,}\s+[A-Z]{2,}…`
    # masthead above which has whitespace). The line is suppressed
    # entirely — the welded banner is publisher furniture and the real
    # title sits below it.
    re.compile(r"^[A-Z]{2,}\d*10\.\d{4,}/\d{6,}[A-Z][a-z].*$"),
    # Generic journal-citation banner with DOI suffix.
    re.compile(r"^[A-Z][A-Za-z\-]+,\s+\d{4},\s+vol(?:ume)?\s+\d+.*https?://doi\.org/.*$", re.IGNORECASE),
    # ScienceDirect issue line: "Journal Name 96 (2021) 104154 Contents lists..."
    re.compile(r"^[A-Z][A-Za-z &]+\s+\d+\s+\(\d{4}\)\s+\d+(?:\s+Contents.*)?$"),
    # Standalone Digital Object Identifier line.
    re.compile(r"^Digital Object Identifier\s+10\.\d+/.+$"),
    # B3 (2026-05-22): bare "DOI: 10.xxxx/..." header-zone banner.
    # The brjpsych_1 masthead is "DOI: 10.1111/bjop.12757" on its own
    # line. P0 has a sibling lowercase-``doi:`` pattern for in-body
    # footers; H0 needs the case-insensitive variant here so the
    # header-zone strip happens in the SAME pass as the bare-URL strip
    # below it — otherwise H0's 30-line cap will catch a later
    # wileyonlinelibrary.com line in pass 2 only (after pass 1's P0
    # strip shifted lines up), breaking idempotence.
    re.compile(r"^DOI:?\s+10\.\d{3,5}/\S+\s*$", re.IGNORECASE),
    # Curated bare journal-name lines (small-font running banner above title).
    re.compile(r"^Journal of Economic Psychology$"),
    re.compile(r"^Cognition and Emotion$"),
    re.compile(
        r"^Journal of Experimental Social Psychology"
        r"(?:\s+\d+(?:\s*\(\d{4}\))?\s+\d+[‐-―\-]\d+)?$"
    ),
    # Judgment and Decision Making cite-line banner.
    re.compile(
        r"^[A-Z][A-Za-z]+(?:\s+[A-Za-z]+){1,8},\s+"
        r"Vol\.\s+\d+,\s+No\.\s+\d+,\s+\w+\s+\d{4},\s+pp\.\s+\d+[‐-―\-]\d+\s*$"
    ),
    # Oxford-journals: "Social Forces, 2025, 104, 224–249".
    re.compile(
        r"^[A-Z][A-Za-z]+(?:\s+[A-Za-z]+){0,3},\s+\d{4},\s+\d+,\s+\d+[‐-―\-]\d+\s*$"
    ),
    # Oxford-journals supplementary doi banner.
    re.compile(r"^https?://doi\.org/\S+\s+Advance access.*$"),
]


# A LABELLED statistic: `p = .031`, `N = 245`, `F(2, 42) = 5`, `β = .48`.
# A verbose-mode fragment with no inline flags, so `render._STATISTICAL_CONTENT_RE`
# can compose it -- one table for both questions. That predicate also counts any
# decimal or percentage, which is right for a table cell and wrong for H0: a
# masthead line is made of identifiers (`ASRXXX10.1177/0003...`) and dates.
_LABELLED_STATISTIC_PATTERN = r"""(?:
    \b(?:[MSDNnprtzFbd]|SD|SE|CI|OR|RR|HR|BF|df|chi2|eta2|beta)\s*
        [=<>≤≥]\s*[-+−]?[\d.]     # a labelled statistic: N = 245
  | \b[A-Za-z][A-Za-z0-9]*\s*\([^)]{0,200}\)\s*[=<>≤≥]\s*[-+−]?\d
                                     # a bracketed statistic: F(2, 42) = 5
                                     # {0,200}: unbounded, a long `a(a(a(` line was
                                     # quadratic (160k chars: 15s); the longest real
                                     # match over 125 papers is 130 chars
  | [βχηρωΒΧΗΡΩ][²³₀-₉0-9]*\s*[=<>≤≥(]
                                     # a Greek-labelled statistic: β = , χ²(1)
)"""
_LABELLED_STATISTIC_RE = re.compile(_LABELLED_STATISTIC_PATTERN, re.VERBOSE)

# What an H0 banner line legitimately carries and a statistic test must not see:
# a URL, a DOI, an e-mail address. The e-mail arm starts only at a token's first
# character: the leftmost match starts there anyway, and an unanchored `\S+@` retried
# from every character of a long `@`-less token is quadratic (20,000 digits: 0.63s).
_BANNER_IDENTIFIER_RE = re.compile(
    r"https?://\S+|\bwww\.\S+|\b(?:doi:\s*)?10\.\d{4,9}/\S+|(?<!\S)\S+@\S+"
)


def _banner_line_carries_statistic(line: str) -> bool:
    """H0's deletion guard: does this banner-shaped line also carry a statistic?

    Promised to ESCImate (2026-08-22, their §3): a rule that deletes a span must
    first assert the span holds no published value. The guard sits on H0's LINE
    deletion rather than on `_strip_furniture_controls`, because removing a
    BACKSPACE cannot destroy a number -- deleting the line it was glued to can.

    Measured before shipping over the 125-paper manifest: H0 drops 313 lines,
    0 of which carry a labelled statistic, so the guard changes no current
    output. The broader `_carries_statistical_content` would have kept 15 of
    them, all furniture (journal mastheads, arXiv stamps) -- the reason this
    asks the narrower question.
    """
    return bool(_LABELLED_STATISTIC_RE.search(_BANNER_IDENTIFIER_RE.sub(" ", line)))


def _strip_document_header_banners(text: str) -> str:
    """H0: drop publisher/journal/repo banner lines in the document header zone.

    Header zone = everything before the first ``##`` heading, capped at the
    first 30 lines. (In the library pipeline ``##`` headings have not been
    added yet, so the 30-line cap is what applies.) Lines are dropped only on
    explicit pattern match; title / author / affiliation lines (which never
    match any banner pattern) are preserved verbatim.

    TWO CONTENT END-CONDITIONS narrow the zone (both 2026-09-12, both
    measured; see the comments at the call site for the arithmetic):

    1. A line inside a References/Bibliography span is never header
       furniture. The 30-line cap is pure position and on a short document
       it reaches the bibliography, where a banner pattern then deletes a
       reference identifier.
    2. A DOI-identifier line introduced by a colon-terminated lead-in is the
       object of a sentence, so it cannot be a standalone banner.
    """
    if not text:
        return text
    lines = text.split("\n")
    header_end = len(lines)
    cap = min(len(lines), _HEADER_ZONE_LINES)
    for idx in range(cap):
        if lines[idx].lstrip().startswith("##"):
            header_end = idx
            break
    else:
        header_end = cap

    # 2026-09-12: the 30-line cap is a POSITION heuristic with no content
    # end-condition, so on a short document (a comment, an erratum, a letter,
    # a 2-page preprint cover) the "header zone" reaches into the REFERENCE
    # LIST -- and a banner pattern then deletes reference DATA. Measured on
    # a short QA fixture document: the References heading sits at
    # line 15 and the wrapped tail of the Nosek & Errington (2020) entry --
    # a line whose whole content is the short-form DOI URL -- sits at line 23,
    # inside the zone. Banner pattern index 0 (the generic bare-URL publisher
    # landing page) matched it on the "doi.org" host and the DOI left the
    # document entirely: 6 references in, 5 DOIs out. A downstream citation
    # pipeline consumes this render, so that reference reached its database with
    # doi: null and fell outside retraction coverage with nothing failing.
    #
    # A masthead and a bibliography are mutually exclusive regions, so the fix
    # is a structural END-CONDITION for the zone, not a narrower pattern: no
    # line inside a References/Bibliography span is header furniture, whatever
    # its shape. `_find_references_spans` is the ONE definition of that region
    # (it already demands >= 3 reference-like entries after the heading, so an
    # in-text "References" mention cannot open a span); this site derives from
    # it rather than carrying a second copy of the concept.
    _ref_spans = _find_references_spans(text) if header_end else []
    _line_start: list[int] = []
    if _ref_spans:
        _off = 0
        for _l in lines:
            _line_start.append(_off)
            _off += len(_l) + 1

    def _inside_references(idx: int) -> bool:
        if not _ref_spans:
            return False
        lo = _line_start[idx]
        hi = lo + len(lines[idx])
        return any(lo < e and hi > s for s, e in _ref_spans)

    # Second exemption, same run, same class, separately measured: an
    # identifier line INTRODUCED BY A COLON is the object of a sentence, so
    # grammatically it cannot be a standalone publisher banner. Meta-Psychology
    # front matter prints
    #     All supplementary files can be accessed at OSF:
    #     https://doi.org/10.17605/OSF.IO/HA6KD
    # and banner pattern 0 deleted the second line, losing the paper's
    # data/materials identifier -- which is exactly the kind of thing an
    # open-science consumer is reading the render for.
    #
    # A colon is PUNCTUATION, not prose semantics, and the discriminator was
    # measured on both sides over the same 297-paper English sample: of the 120
    # header-zone DOI lines that ONLY pattern 0 catches and that carry the
    # article's OWN DOI (true masthead furniture), 1 has a colon lead-in; of
    # the 5 that carry a DIFFERENT identifier (data), 4 do. So the exemption
    # recovers 4 of 5 real identifiers and costs 1 of 120 furniture drops.
    # Keyed on an evidence class -- "a line whose content is a DOI identifier,
    # introduced by a colon-terminated lead-in" -- never on a host, publisher
    # or journal name; a registry of identifier hosts would go stale silently.
    #
    # KNOWN RESIDUAL, and CLOSED BY MEASUREMENT rather than left as a hunch:
    # the 5th case (10.24072/pci.rr.101017.rev11, a PCI-RR recommendation
    # document citing `https://www.biorxiv.org/content/10.1101/2025.03.18.643903v3`)
    # has no colon lead-in and is still dropped.
    #
    # The obvious widening -- "exempt the identifier when the previous line does
    # not end in sentence-terminal punctuation", i.e. when it CONTINUES a wrapped
    # sentence -- was measured over the same 297 English papers before being
    # rejected, two-sided, counting both what it would save and what it would
    # cost. Of the header-zone identifier lines H0 drops with no colon lead-in:
    #
    #     OWN masthead DOI, previous line continues a sentence : 198
    #     OWN masthead DOI, previous line ends a sentence      :  39
    #     OTHER identifier, previous line continues a sentence :   0
    #     OTHER identifier, previous line ends a sentence      :   1  <- the residual
    #
    # So the widening would recover ZERO identifiers and stop 198 correct
    # furniture drops: it is not a weaker version of the colon rule, it is the
    # wrong signal. The residual's own lead-in ("ver. 3, peer-reviewed and
    # recommended by Peer Community in ...") ends in a period, so it sits on the
    # same side of that line as the masthead cases and no punctuation signal can
    # separate it. One paper proves a shape exists and says nothing about how
    # often; a rule built for a single document is the mistake this project has
    # made before. Recorded, not coded -- now with the count that says why.
    def _introduced_by_colon(idx: int) -> bool:
        if not _DOI_IDENTIFIER_IN_LINE.search(lines[idx]):
            return False
        for j in range(idx - 1, -1, -1):
            prev = lines[j].strip()
            if prev:
                return prev.endswith(":")
        return False

    out_lines: list[str] = []
    dropped_any = False
    for idx, line in enumerate(lines):
        if (
            idx < header_end
            and not _inside_references(idx)
            and not _introduced_by_colon(idx)
        ):
            stripped = line.strip()
            if stripped and any(
                p.match(stripped) for p in _HEADER_BANNER_PATTERNS
            ):
                if _banner_line_carries_statistic(stripped):
                    record_fallback("h0_banner_kept_statistic", detail=stripped[:120])
                    out_lines.append(line)
                    continue
                dropped_any = True
                keep_page_break(line, out_lines)
                continue
        out_lines.append(line)

    if not dropped_any:
        return text

    cleaned = "\n".join(out_lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    if cleaned.startswith("\n"):
        cleaned = cleaned.lstrip("\n")
    return cleaned


# T0: TOC dot-leader strip — Nature Supplementary PDFs render their TOC with
# runs of ``___`` (pdftotext's encoding of dot-leader filler characters).
_TOC_DOT_LEADER_RE = re.compile(r"_{3,}")
_PURE_TOC_LEADER_RE = re.compile(r"^\s*_{3,}\s*\d{0,4}\s*$")
# A contents ENTRY: a leader run that ends the line with its page number
# ("Methods ____________ 19"). A form blank ("Signature: ________") carries no
# page number, so it is never a contents line.
# The lookbehind starts a match only at the first "_" of a run: without it a
# long run of underscores is tried from every position (quadratic: 40,000
# underscores took 90 s).
_TOC_ENTRY_RE = re.compile(r"(?<!_)_{3,}\s*\d{1,4}\s*$")
_TOC_HEADING_RE = re.compile(
    r"^\s*(?:Table\s+of\s+Contents|List\s+of\s+(?:Supplementary\s+)?(?:Figures?|Tables?))\s*$",
    re.IGNORECASE,
)


# A step that leaves under half of a text of this size is recorded
# (`normalization_step_removed_most_text`), whatever the step.
_MOST_TEXT_MIN_CHARS = 1000
_MOST_TEXT_KEEP_SHARE = 0.5


def _is_toc_paragraph(para: str) -> bool:
    """Most of the paragraph's lines are TOC lines (a leader run, or a TOC
    heading). One leader run is not enough: a Word file joins its paragraphs
    with single line breaks, so the whole document is one "paragraph", and a
    form blank ("Name: _______") once deleted all of it (10.1037/amp0001385,
    Preregistration 1.0 and 2.0). A contents line is an ENTRY (leader, then its
    page number), a bare leader line, or a contents heading; a form blank with
    no page number is not one (consult 2026-11-17: "Name: ____" / "Date of
    birth: 12 May 1990" was still deleted as half contents)."""
    lines = [ln for ln in para.split("\n") if ln.strip()]
    if not lines:
        return False
    toc = sum(1 for ln in lines
              if _TOC_ENTRY_RE.search(ln) or _PURE_TOC_LEADER_RE.match(ln)
              or _TOC_HEADING_RE.match(ln.strip()))
    return 2 * toc >= len(lines)


def _strip_toc_dot_leader_block(text: str) -> str:
    """T0: drop TOC paragraphs with dot-leader page-number trails.

    Scope is limited to the first ~100 lines of the document (TOCs live near
    the top). Drops paragraphs that contain ``_{3,}`` runs or explicit TOC
    label lines. Also drops a ``## Heading`` whose immediate next paragraph is
    a TOC dot-leader paragraph (misparsed TOC entry promoted to a false
    heading) — this second rule fires only when section-detection has already
    introduced headings, which in the library pipeline happens later, so it
    is effectively a no-op here. Kept for parity with the spike behavior in
    case ``normalize_text`` is ever called on already-rendered markdown.
    """
    if not text:
        return text
    head_zone = text[:8000]
    if "_" not in head_zone and not re.search(
        r"\b(?:Table\s+of\s+Contents|List\s+of\s+(?:Supplementary\s+)?(?:Figures?|Tables?))\b",
        head_zone,
        re.IGNORECASE,
    ):
        return text
    parts = re.split(r"(\n\n+)", text)
    n = len(parts)

    cum_lines = 0
    last_para_idx_in_zone = -1
    for i in range(0, n, 2):
        if cum_lines >= 100:
            break
        last_para_idx_in_zone = i
        cum_lines += parts[i].count("\n") + 1
        if i + 1 < n:
            cum_lines += parts[i + 1].count("\n")

    drop_idx: set[int] = set()
    for i in range(0, last_para_idx_in_zone + 1, 2):
        para = parts[i]
        para_s = para.strip()
        if not para_s:
            continue
        if _is_toc_paragraph(para):
            drop_idx.add(i)
            if i >= 2 and parts[i - 2].strip().startswith("## "):
                drop_idx.add(i - 2)

    if not drop_idx:
        return text

    # T0 IS A FORM-FEED EATER, at TWO sites, and both are reproduced rather
    # than reasoned about (2026-08-28). It was flagged by two reviewers in the
    # v1.9.60 consult and NOT reproduced at the time, so it is recorded here
    # with the shapes that fire it:
    #
    #   (a) a page boundary sitting INSIDE a dropped TOC paragraph, taken by
    #       the `continue` below;
    #   (b) a paragraph that is ONLY a page boundary, taken by the leading
    #       blank-paragraph trim underneath it, because `"\f".strip()` is `""`.
    #
    # Control: the same text with no TOC trigger returns byte-identical, so
    # both positives are real rather than an artifact of the probe.
    #
    # A page NUMBER is furniture; a page BOUNDARY is structure. `page_break_residue`
    # is the ONE definition of "the boundary this text was carrying" (L-052), so
    # this site cannot drift from the other six.
    kept: list[str] = []
    for i in range(0, n, 2):
        if i in drop_idx:
            residue = page_break_residue(parts[i])
            if residue:
                kept.append(residue)
            continue
        kept.append(parts[i])

    # Trim leading blank paragraphs, but CARRY their boundaries forward rather
    # than trimming them away with the whitespace they are embedded in.
    _lead_residue = ""
    while kept and not kept[0].strip():
        _lead_residue += page_break_residue(kept.pop(0))
    if _lead_residue:
        kept.insert(0, _lead_residue)
    cleaned = "\n\n".join(kept)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned


# P0: page-footer / running-header LINES anywhere in the document. Curated
# patterns only — each must match a single COMPLETE line.
_PAGE_FOOTER_LINE_PATTERNS: list[re.Pattern[str]] = [
    # Bare page number: "Page 1", "Page 27".
    re.compile(r"^Page\s+\d+\s*$"),
    # Page-N-of-M with date prefix: "October 27, 2023 1/13".
    re.compile(
        r"^(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s*20\d{2}\s+\d+/\d+\s*$"
    ),
    # v2.4.74 (jama-open-1 RUNNING_HEADER_LEAK fix, 2026-05-25): bare date
    # line as page-footer ("October 27, 2023" alone on its own line). JAMA
    # Open paginates with the publication date repeated at the foot of every
    # page. Structural signature: a complete-line, full-month-name + day +
    # comma + 4-digit year, NOTHING ELSE. Distinguished from the legitimate
    # "Published: October 27, 2023. doi:10.1001/..." metadata line (which
    # has the "Published:" prefix and DOI suffix and survives this strip).
    re.compile(
        r"^(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s*20\d{2}\s*$"
    ),
    # Bare "(continued)" page-break marker.
    re.compile(r"^\([Cc]ontinued\)\s*$"),
    # Affiliation footnote markers like "aETH Zurich".
    re.compile(r"^[a-z][A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+)*\s*$"),
    # "Corresponding Author:" lines.
    re.compile(r"^Corresponding\s+[Aa]uthor[s]?:.*$"),
    # "Author for correspondence:" Royal Society style.
    re.compile(r"^Author\s+for\s+correspondence:.*$", re.IGNORECASE),
    # Email/phone metadata lines.
    re.compile(r"^E-?mail(?:s)?:\s*\S+@.+$", re.IGNORECASE),
    re.compile(r"^Tel(?:\.|ephone)?:\s*\S.*$", re.IGNORECASE),
    re.compile(r"^Fax:\s*\S.*$", re.IGNORECASE),
    # Bare email line (one or more emails separated by whitespace/punct).
    re.compile(
        r"^[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,6}(?:[\s,;]+[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,6})*\s*$"
    ),
    # JAMA running header line.
    re.compile(
        r"^JAMA\s+Network\s+Open\.\s+20\d{2};\d+\(\d+\):e\d+\.\s*doi:10\.\d+/.+$"
    ),
    # 2026-05-26 (Cluster E, ip_feldman + chan_feldman): Sage / PSPB
    # publisher front-matter boilerplate. "Article reuse guidelines:"
    # appears alone on its own line as part of the publisher furniture
    # block. Tight enough to be P0-globally-safe (this phrase doesn't
    # appear in legitimate body prose). Unlike the other Cluster E
    # patterns (article-ID + article-type code, both reverted because
    # they exposed a wrapped-title duplicate), this one is safe to keep:
    # the label is a leaf node in the masthead block, not the load-
    # bearing separator the others turned out to be.
    re.compile(r"^Article\s+reuse\s+guidelines:?\s*$", re.IGNORECASE),
    # JAMA category banner.
    re.compile(r"^JAMA\s+Network\s+Open\s+\|\s+\S.*$"),
    # Compound license + citation footer.
    re.compile(
        r"^Open\s+Access\.\s+This is an open access article.*doi:10\.\d+/.+$"
    ),
    # Standalone copyright line "© 20YY ...".
    re.compile(r"^©\s*20\d{2}\b.*$"),
    re.compile(r"^\(c\)\s*20\d{2}\b.*$", re.IGNORECASE),
    # JAMA sidebar pointer.
    re.compile(
        r"^Author affiliations and article information are listed at the end of (?:this article|the article)\.?\s*$"
    ),
    # JAMA visual-abstract sidebar.
    re.compile(r"^\+\s*Visual Abstract.*Supplemental content\s*$"),
    re.compile(r"^\+\s*Supplemental content\s*$"),
    # Compound copyright-footer.
    re.compile(
        r"^Received:\s+[\w ,]+\d{4}\.\s+(?:Revised:.*Accepted:.*"
        r"|Accepted:.*)\s*©.*$"
    ),
    # Parenthesized cite-line: "(Received DD Month YYYY; revised...)".
    re.compile(
        r"^\(Received\s+\d{1,2}\s+\w+\s+\d{4};\s+(?:revised|accepted).*\)\s*$",
        re.IGNORECASE,
    ),
    # Standalone open-access license footers.
    re.compile(
        r"^©\s+The Author\(s\)[,\s]+\d{4}\..*Cambridge University Press.*$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^©\s+The Author\(s\)[,\s]+\d{4}\..*Published by .*$",
        re.IGNORECASE,
    ),
    re.compile(r"^This is an open access article distributed under.*$", re.IGNORECASE),
    # PMC supplementary-material footer, printed in capitals. Case-SENSITIVE:
    # with IGNORECASE it deleted every body line that wrapped to open with
    # "electronic supplementary material, table S6), but rather, ..."
    # (10.1098/rsos.240120 p15, p18).
    re.compile(r"^ELECTRONIC SUPPLEMENTARY MATERIAL\b.*$"),
    # Running-header lines with "| <page>" or "<page> Author et al.".
    re.compile(r"^\S(?:[^|\n]{2,80})\|\s*\d{1,4}\s*$"),
    re.compile(r"^\d{1,4}\s+[A-ZÀ-ÿ][^\n]{1,60}\s+et al\.?\s*$"),
    # v2.4.6: "Q. XIAO ET AL." style running header — surname journal abbrev
    # used by CRSP, JESP, and many other 2-column journals. Accepts:
    #   "Q. XIAO ET AL."         single initial + surname
    #   "Q.M. XIAO ET AL."       two initials with internal period
    #   "Q. M. XIAO ET AL"       two initials with space (no trailing dot)
    # All-caps surname required (lowercase letters appear in regular prose
    # like "Most participants in the experimental condition were …").
    re.compile(
        r"^[A-Z]\.(?:\s*[A-Z]\.?)?\s+[A-Z]{2,}\s+ET\s+AL\.?\s*$"
    ),
    # v2.4.23 (NORMALIZATION_VERSION 1.8.8): prod-pdftotext-skew patterns.
    # Xpdf 4.00 (local Win) and poppler 25.03 (Railway Linux) emit
    # different line-break placements. P0 line patterns only match
    # COMPLETE single lines (anchored `^…$`). Prod's poppler often splits
    # what Xpdf serializes as a single line into multiple lines, so the
    # previous P0 patterns miss the strip on prod. Surfaced by v2.4.16
    # Phase 8 Tier 3 byte-diff (xiao_2021_crsp T2 vs T3 had +4897 bytes
    # of front-matter junk retained on prod).
    #
    # Strategy: add patterns for the specific front-matter junk lines
    # that prod's poppler emits as standalone lines (where Xpdf merged
    # them into longer banner lines). Conservative — each pattern matches
    # a complete line on its own.
    re.compile(r"^Submit your article to this journal\s*$", re.IGNORECASE),
    re.compile(r"^ARTICLE HISTORY\s*$"),
    re.compile(r"^Published online:?\s+\d{1,2}\s+\w+\s+\d{4}\.?\s*$", re.IGNORECASE),
    re.compile(r"^View related articles?\s*$", re.IGNORECASE),
    re.compile(r"^View Crossmark data\s*$", re.IGNORECASE),
    re.compile(r"^Citing articles?:\s+\d+\s+View citing articles?\s*$", re.IGNORECASE),
    re.compile(r"^Full Terms\s+&?\s+Conditions of access and use\.?\s*$", re.IGNORECASE),
    # Bare "Received DD Month YYYY" line (T&F masthead split by poppler)
    re.compile(r"^Received\s+\d{1,2}\s+\w+\s+\d{4}\s*$"),
    re.compile(r"^Accepted\s+\d{1,2}\s+\w+\s+\d{4}\s*$"),
    re.compile(r"^Revised\s+\d{1,2}\s+\w+\s+\d{4}\s*$"),

    # v2.4.19: same-surname two-author running header:
    #   "Kim and Kim" (Yeun Joon Kim & Junha Kim — amj_1, 14 occurrences)
    #   "Smith and Smith" / "Lee and Lee" (any X-and-X co-author pattern)
    # Anchored on `(\w+) and (?:that same word)` — distinct from prose
    # "John and Mary" (different names). Conservative: same surname only.
    re.compile(r"^(?P<surname>[A-Z][a-z]+) and (?P=surname)\s*$"),
    # v2.4.19: bare month-name page marker (AOM, ASA, T&F volume headers):
    #   "April" (amj_1: AOM April 2020 issue, 14 occurrences)
    #   "March" / "October" / etc.
    # Page-marker month names appear ALONE on a line as the issue indicator.
    # Body prose never uses a month name alone on a line.
    re.compile(
        r"^(?:January|February|March|April|May|June|July|August|"
        r"September|October|November|December)\s*$"
    ),
    # v2.4.16: bare uppercase running header with lowercase "et al." tail:
    #   "RECKELL et al."
    #   "SMITH et al"
    #   "VAN DER WAL et al."   (preceded by space-separated prefix tokens)
    # Distinct from the variants above (which require initials prefix or
    # all-caps ET AL). Appears as its own paragraph in IEEE / 2-column
    # journals between Abstract and Introduction and at every page break.
    # Globally safe: an all-caps surname + lowercase et al. on a line by
    # itself is unambiguously a running header — in-paragraph citations
    # never appear without parens / year.
    re.compile(
        r"^[A-Z]{2,}(?:\s+[A-Z]{2,}){0,3}\s+et\s+al\.?\s*$"
    ),
    # v2.4.114: Title-Case (mixed-case) surname running header —
    #   "Efendić et al."   (Sage SPPS, at every page break; the line comes in
    #                       as "\fEfendić et al." but `.strip()` removes the \f)
    #   "van der Wal et al." / "García Márquez et al." (particles + accents)
    # The all-caps pattern above misses these because the surname is Title-Case.
    # A Title-Case "Surname et al." can be an inline citation, so this is safe
    # ONLY because it matches the COMPLETE line ("^…$") with NOTHING after
    # "et al." — an in-text citation always carries a "(YEAR)" or continues the
    # sentence ("…by Efendić et al., 2022, this holds"; "Efendić et al. (2022)
    # found…"), never a bare "Surname et al." alone on its own line. Surname
    # chars include Latin-1 + Latin Extended-A (ć/ń/ø/š/ž…); up to 3 tokens with
    # nobiliary particles (van/der/de/…). FP-validated: 14-case battery (6 strip,
    # 8 keep incl. every inline-citation shape) + corpus scan.
    re.compile(
        r"^(?:(?:van|von|der|den|de|di|da|le|la|el|bin|ibn|dos|das|du)\s+)*"
        r"[A-ZÀ-ÖØ-ÞĀ-ſ][A-Za-zÀ-ÖØ-öø-ÿĀ-ſ'’\-]+"
        r"(?:\s+(?:(?:van|von|der|den|de|di|da|le|la|el|bin|ibn|dos|das|du)\s+)*"
        r"[A-ZÀ-ÖØ-ÞĀ-ſ][A-Za-zÀ-ÖØ-öø-ÿĀ-ſ'’\-]+){0,2}"
        r"\s+et\s+al\.?\s*$"
    ),
    # v2.4.16: Taylor & Francis "Supplemental data for this article …"
    # sidebar boilerplate. Exact-phrase pattern — safe globally.
    re.compile(
        r"^Supplemental\s+data\s+for\s+this\s+article\s+can\s+be\s+"
        r"accessed\s+(?:here|online|via)\.?\s*$",
        re.IGNORECASE,
    ),
    # v2.4.16: truncated affiliation that ends at "University of" with no
    # place name on the same line. Distinct from the full form
    # "Department of X, University of Y" (P0 already strips that via the
    # earlier pattern on line ~651) because of the trailing ``$`` after
    # "University of" — nothing follows on the line.
    re.compile(
        r"^Department\s+of\s+[A-Z][A-Za-z]+"
        r"(?:\s+and\s+[A-Z][A-Za-z\s]+?)?,\s*University\s+of\s*$"
    ),
    # v2.4.6: contact-line footer used by Taylor & Francis (CRSP, etc.):
    #   "CONTACT Gilad Feldman gfeldman@hku.hk; giladfel@gmail.com …"
    # The `CONTACT` keyword + name + email is distinctive enough to anchor
    # safely. Optional trailing affiliation / region tokens.
    re.compile(
        r"^CONTACT\s+[A-Z][\w'’-]+(?:\s+[A-Z][\w'’-]+)+\s+\S+@\S+.*$"
    ),
    # 2026-08-05 (run 6, cycle 1 — xiao_2021_crsp): the WRAPPED form of the
    # T&F contact footer. The v2.4.6 pattern above requires `CONTACT`, the
    # name AND the email on ONE line; when the source PDF column-wraps the
    # correspondence block, pdftotext serialises it across several lines:
    #
    #   CONTACT Gilad Feldman            <- opener, no email  (LEAKED)
    #   gfeldman@hku.hk; giladfel@gmail.com   <- dropped by the email pattern
    #   Hong Kong, Hong Kong SAR         <- region tail       (LEAKED)
    #   Supplemental data for this article can be accessed here.  <- dropped
    #   © 2021 European Association of Social Psychology          <- dropped
    #
    # so 4 of 6 lines were already stripped and the opener + region tail
    # survived — landing INSIDE a body sentence ("The target and the /
    # CONTACT Gilad Feldman / … / competitor form a core choice set").
    #
    # Keyed on the structural signature (line-initial all-caps `CONTACT`
    # followed ONLY by a personal name), not on paper identity. Ordinary
    # prose does not begin a line with the bare token `CONTACT` + a name:
    # the sentence form is "Contact" (title case) and the nav/heading forms
    # ("CONTACT US", "CONTACT INFORMATION", "CONTACT Details Below") are
    # excluded by requiring Titlecase-or-initial name words and by the
    # _CONTACT_NON_NAME_WORDS veto applied in `_strip_page_footer_lines`.
    # Accepts O’Brien / Mary-Jane / McDonald / José Álvarez and single
    # middle initials ("John R. Smith").
    #
    # NOTE: the wrapped form is NOT a member of this list — it lives in
    # `_WRAPPED_CONTACT_OPENER` and is applied by `_strip_page_footer_lines`
    # ahead of this list, because it needs two things a plain list entry
    # cannot express: the `_CONTACT_NON_NAME_WORDS` veto (so "CONTACT Details
    # Below" is kept) and the region-tail continuation state. Putting it in
    # the list would let the generic any()-match drop the vetoed lines first.
    # v2.4.6: prefixed author-contribution / corresponding-author footnotes
    # used by Collabra, eLife, PLOS, etc.:
    #   "a Contributed equally, joint first author"
    #   "b Contributed equally, joint first author"
    #   "c Corresponding Author: <name>, <affiliation>"
    # v2.4.81 (untested-corpus sweep): Collabra emits the lowercase
    # "a Corresponding author: <affiliation>; <email>" form (lowercase "author")
    # and the combined "a Shared first author b Corresponding author: …" line —
    # both leaked into the body on collabra.37122 / collabra.77859. Make "author"
    # case-insensitive and add the shared/joint-first-author footnote openers.
    re.compile(
        r"^[a-z]\s+(?:Contributed\s+equally|Corresponding\s+[Aa]uthor"
        r"|Shared\s+first\s+author|Joint\s+first\s+author)\b.*$"
    ),
    # v2.4.6: standalone affiliation lines that recur on bottom of every
    # page in 2-column journals — "Department of <field>, University of
    # <place>, <region>".
    re.compile(
        r"^Department\s+of\s+[A-Z][A-Za-z]+(?:\s+and\s+[A-Z][A-Za-z]+)?,\s+"
        r"University\s+of\s+[A-Z][A-Za-z]+(?:\s+Kong)?,\s+.{2,80}$"
    ),
    # 2026-05-25 (Cluster C, ip_feldman finding #1): bare-university and
    # name-led affiliation shapes that pdftotext emits when the front-matter
    # block is column-wrapped.  The above pattern (v2.4.6) requires "Department
    # of X" prefix; PSPB's ip_feldman_2025_pspb has two other publisher-
    # furniture shapes:
    #
    #   (1) "University of <Place>, <City>, <Region>"
    #       — Hong Kong-style: "University of Hong Kong, Pok Fu Lam, Hong Kong SAR"
    #   (2) "<Name>, Department of <Field>, University of <Place>, <City>, <Region>."
    #       — corresponding-author paragraph leading with the name.
    #
    # Both are publisher-furniture (running header / corresponding-author),
    # not body prose.  Anchored on the affiliation core ("University of …"
    # + comma + place) so legitimate body sentences that mention a university
    # never match (body uses "the University of …" or "<U> researchers" —
    # neither starts the line bare-cap or ends with "City, Region").
    re.compile(
        r"^University\s+of\s+[A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+)?,\s+"
        r"[A-Z][A-Za-z]+(?:\s+[A-Z][\w\-]+)*,\s+[A-Z][\w\s]{1,40}\.?$"
    ),
    re.compile(
        r"^[A-Z][\w\-]+(?:\s+[A-Z][\w\-]+){0,3},\s+"
        r"Department\s+of\s+[A-Z][A-Za-z]+(?:\s+and\s+[A-Z][A-Za-z]+)?,\s+"
        r"University\s+of\s+[A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+)?,\s+"
        r".{2,80}\.?$"
    ),
    # v2.4.7: journal-footer URLs and volume markers that recur on every
    # page in Nature / Sci Rep / Royal Society OA journals — pdftotext
    # extracts them as standalone lines that leak into body prose.
    re.compile(r"^rsos\.royalsocietypublishing\.org\s*$"),
    re.compile(r"^www\.nature\.com/(?:naturecommunications|scientificreports)\s*$"),
    re.compile(r"^Vol\.:\(\d{10,}\)\s*$"),  # "Vol.:(0123456789)" Springer marker
    # A standalone ORCID URL line is NOT furniture: it is an author's identifier
    # (a Sage "ORCID iDs" back-matter section prints one under each name). It
    # was stripped here from v2.4.7 until 2.4.156, leaving that section a list
    # of bare names (10.1177/01461672251327169 p18). Data, so it is kept.
    # v2.4.8: Academy of Management copyright footer (recurs on every AOM
    # journal — AMC, AMD, AMJ, AMLE, AMP, Annals; 9 papers in corpus).
    re.compile(
        r"^Copyright\s+of\s+the\s+Academy\s+of\s+Management,.*rights\s+reserved\.?.*$",
        re.IGNORECASE,
    ),
    # v1.9.76: the same footer's wrapped second line. pdftotext breaks the
    # footer after "express", so the pattern above took the first line and
    # left this one in the body (10.5465/amj.2016.1196, 10.5465/amle.2017.0488).
    # Exact boilerplate, whole line.
    re.compile(
        r"^written\s+permission\.\s+Users\s+may\s+print,\s+download,\s+or\s+"
        r"email\s+articles\s+for\s+individual\s+use\s+only\.?\s*$",
    ),
    # v2.4.8: ARTICLE HISTORY title + date block (chan_feldman + xiao).
    # The block leaks as a single pdftotext line in T&F two-column layouts.
    re.compile(
        r"^ARTICLE\s+HISTORY\s+Received\s+\d{1,2}\s+\w+\s+\d{4}"
        r"(?:\s+Revised\s+\d{1,2}\s+\w+\s+\d{4})?"
        r"\s+Accepted\s+\d{1,2}\s+\w+\s+\d{4}\s*$"
    ),
    # v2.4.8: Standalone "Open Access" line that BMC / PMC journals stamp
    # at the top of each page. Bare two-word marker — anchored to top of
    # line, requires nothing else.
    re.compile(r"^Open\s+Access\s*$"),
    # v2.4.8: Elsevier (JESP, JEP) compound footer with DOI + dates +
    # copyright + "All rights reserved." on a single line. Distinctive
    # enough to anchor on `Received\s+\d{1,2}\s+\w+\s+\d{4};` near the
    # start.
    re.compile(
        r"^(?:https?://doi\.org/\S+\s+)?Received\s+\d{1,2}\s+\w+\s+\d{4};"
        r".*(?:©|All\s+rights\s+reserved\.?).*$"
    ),
    # B3 / D4 (2026-05-22): PLOS-template "a1111111111" page watermark.
    # PLOS journals stamp a row of ``a1111111111`` (one ``a`` followed by 8+
    # ``1`` digits) as a positional watermark on every page; pdftotext emits
    # it as a standalone line that leaks into body prose. No legitimate body
    # text matches this shape — anchored on the full literal.
    re.compile(r"^a1{8,}\s*$"),
    # B3 / D4 (2026-05-22): bare ``doi:`` / ``https://doi.org/...`` footer line.
    # DELETED 2026-09-12 -- its justifying sentence, "Distinct from in-text DOI
    # mentions which never appear alone", is FALSE. A reference whose DOI wraps
    # onto its own continuation line is a DOI appearing alone, and it is DATA.
    # P0 fires document-wide, so these two patterns deleted reference DOIs
    # anywhere in any paper, at any position.
    #
    # THE ARITHMETIC (300 PDFs sampled seed 20260912 from the 10,049-PDF
    # repository; 297 English after `tools/diag/_language.py`, 3 non-English
    # excluded and reported; regenerate with the scan recorded in
    # tests/test_standalone_doi_line_is_reference_data_real_pdf.py):
    #   these two patterns fired 649 times across 117 of 297 papers (39.4%)
    #   on a UNIQUE standalone DOI inside a References span -- every one a
    #   destroyed reference identifier -- and 27 times in 2 papers on a
    #   genuine per-page journal footer. 27/676 correct = 4.0% accuracy.
    # Verified end to end on a primary source: 10.1525/collabra.138502 prints
    # 133 DOIs and the academic render delivered 101, losing all 32 of its
    # standalone-DOI lines (e.g. raw line 2217 is the wrapped tail of "Sex
    # Roles, 62(7-8), 520-531.").
    #
    # The genuine footer is NOT lost with them: a journal stamps its own DOI on
    # EVERY page, so it recurs, and P0r already strips on >= 3 standalone
    # repetitions -- `_BARE_DOI_IDENTIFIER_LINE` adds the shape there. That is
    # the discriminator with a real base rate: recurrence is what a running
    # footer IS, while the line CONTENT is identical in both cases and can
    # therefore never separate them.
    # B3 / D4 (2026-05-22): plural "E-mail addresses:" sidebar followed by
    # one or more comma/semicolon-joined emails. The existing
    # ``^E-?mail(?:s)?:\s*\S+@.+$`` matches the singular form
    # "E-mail: foo@bar"; this adds the plural form
    # "E-mail addresses: foo@bar, baz@qux".
    re.compile(
        r"^E-?mail\s+addresses?:\s*\S+@\S+(?:[\s,;]+\S+@\S+)*\s*$",
        re.IGNORECASE,
    ),
    # B3 / D4 (2026-05-22): publication-history line "Received DD Mon YYYY;
    # Accepted DD Mon YYYY[; Published DD Mon YYYY]" — semicolon-joined
    # dates as the masthead template. Distinct from the
    # ``^Received\s+\d{1,2}\s+\w+\s+\d{4}\s*$`` standalone-Received line
    # already above; this catches the chained form.
    re.compile(
        r"^Received[:]?\s+\d{1,2}\s+\w+\s+\d{4}\s*[;,]\s*"
        r"Accepted[:]?\s+\d{1,2}\s+\w+\s+\d{4}"
        r"(?:\s*[;,]\s*Published[:]?\s+\d{1,2}\s+\w+\s+\d{4})?\s*\.?\s*$",
        re.IGNORECASE,
    ),
    # v2.4.79: US-format publication-history line "Received Month DD, YYYY;
    # revision accepted Month DD, YYYY" (Sage / APA journals — PSPB,
    # ip_feldman). Distinct from the European "Received DD Month YYYY;
    # Accepted ..." forms above: this uses "Month DD, YYYY" order with a
    # comma, and the phrase "revision accepted" (not bare "Accepted"). The
    # date sub-pattern accepts either order (US "Month DD, YYYY" or European
    # "DD Month YYYY"); the "revision accepted" token plus a trailing year
    # makes this unmistakably journal boilerplate, never body prose.
    re.compile(
        r"^Received\s+(?:\w+\.?\s+\d{1,2},?\s+\d{4}|\d{1,2}\s+\w+\.?\s+\d{4})"
        r"\s*;\s*revision\s+accepted\s+"
        r"(?:\w+\.?\s+\d{1,2},?\s+\d{4}|\d{1,2}\s+\w+\.?\s+\d{4})\s*\.?\s*$",
        re.IGNORECASE,
    ),
    # B3 / D4 (2026-05-22): bare "N / M" or "N/M" page-furniture marker
    # (Frontiers, F1000, eLife render "3 / 14" on every page). Anchored to
    # 1-3 digit / 1-3 digit only — never matches in-text fractions like
    # "1/2" inside sentence prose because prose lines have other tokens.
    re.compile(r"^\d{1,3}\s*/\s*\d{1,3}\s*$"),
    # B3 / D4 (2026-05-22): standalone "Competing interests" / "Conflict of
    # interest" sidebar HEADER line (not the section heading itself —
    # standalone fragments mid-body, leaked from sidebar serialisation).
    # Must end with sentence terminator OR colon to distinguish from a
    # real heading the partitioner should consume.
    re.compile(
        r"^(?:Competing\s+[Ii]nterests?|Conflicts?\s+of\s+[Ii]nterest)"
        r"\s*[:.]\s*(?:None|The\s+author(?:s)?\s+declare).*$",
    ),
    # B3 / D4 (2026-05-22): "Abbreviations:" inline glossary sidebar that
    # leaks mid-page (PLOS / BMJ). Distinct from a "## Abbreviations"
    # section heading — this matches a line that starts with "Abbreviations:"
    # AND has content after the colon (the inline expansion list).
    re.compile(r"^Abbreviations:\s+\S.+$"),
]


# v2.4.8: garbled OCR headers — "ACK NOW L EDGEM EN TS", "DATA AVA IL A
# BILIT Y STATEM ENT" etc. (brjpsych_1 + similar). The pdftotext extraction
# collapses letter-spaced display text by inserting spaces between groups
# of letters; the resulting line is unintelligible but has a distinctive
# signature: ≥4 capital-letter clusters separated by single spaces, total
# alpha characters ≥ 12.
_GARBLED_OCR_HEADER_RE = re.compile(
    r"^(?:[A-Z]{1,4}\s+){3,}[A-Z]{1,4}(?:\s+[A-Z]{1,4}){0,8}\s*$"
)


def _rejoin_garbled_ocr_headers(text: str) -> str:
    """Re-knit letter-spaced display-typography headers.

    pdftotext renders display-typography acknowledgments / data-availability
    headers (where the PDF uses letter-spacing for emphasis) as:

        ACK NOW L EDGEM EN TS

    which is unparseable as either prose or a heading. This pass detects
    such lines (≥ 4 capital-letter clusters separated by single spaces) and
    collapses them by removing the spaces, recovering ``ACKNOWLEDGMENTS``.

    Conservative trigger: the entire line must consist of all-caps token
    groups separated by single spaces, with each token ≤ 4 chars and ≥ 4
    tokens. Real all-caps headings like ``CONCLUSIONS AND RELEVANCE`` have
    longer tokens (≥ 5 chars) and pass through unchanged.
    """
    if not text:
        return text
    lines = text.split("\n")
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or len(stripped) < 12:
            continue
        if not _GARBLED_OCR_HEADER_RE.match(stripped):
            continue
        # Compact: remove all whitespace between caps.
        compact = re.sub(r"\s+", "", stripped)
        if len(compact) < 8:
            continue
        # Preserve leading whitespace; replace rest.
        lead = line[: len(line) - len(line.lstrip())]
        lines[i] = lead + compact
    return "\n".join(lines)


# v2.4.33 (NORMALIZATION_VERSION 1.9.1): lowercase letter-spaced display
# labels. Elsevier-family journals (e.g. JESP 2009-era FlashReports) letter-
# space the front-matter box labels "article info" and "abstract" for
# typographic emphasis. pdftotext serializes each as a run of single
# lowercase characters separated by single spaces, one label per line:
#       a r t i c l e
#       i n f o
#       a b s t r a c t
# The all-caps sibling _rejoin_garbled_ocr_headers does not fire (its regex
# requires capital-letter clusters). Left uncollapsed, "a b s t r a c t" is
# never recognised by the section taxonomy, so the Abstract section heading
# is lost on every paper with this typography. This pass collapses such
# lines; the recovered "abstract" then resolves through the normal section
# taxonomy ({"abstract"} -> SectionLabel.abstract) exactly like a paper that
# printed the label without letter-spacing.
_LETTERSPACED_LABEL_RE = re.compile(r"^(?:[a-z] ){3,}[a-z]$")


def _layout_baseline_strings(layout) -> list[str]:
    """Each printed line of the layout as one lowercase string with no spaces
    (glyphs grouped by page and rounded baseline, left to right)."""
    out: list[str] = []
    for page in getattr(layout, "pages", ()) or ():
        rows: dict = collections.defaultdict(list)
        for c in getattr(page, "chars", ()) or ():
            ch = c.get("text") or ""
            if ch.strip() and c.get("upright", True):
                rows[round(float(c.get("bottom", 0.0)))].append((float(c.get("x0", 0.0)), ch))
        for _y, cs in rows.items():
            out.append("".join(ch for _x, ch in sorted(cs)).lower())
    return out


def _rejoin_letterspaced_lowercase_labels(text: str, layout=None) -> str:
    """H0b: collapse lowercase letter-spaced display labels (Elsevier).

    Sibling of _rejoin_garbled_ocr_headers (which handles the all-caps
    variant at render time); this lowercase variant must run pre-sectioning
    so a recovered "abstract" label can be promoted to the Abstract heading.

    Conservative trigger: the ENTIRE line must be >=4 single lowercase
    letters separated by single spaces, and the collapsed form must contain
    a vowel (rejects spaced-out consonant runs / variable lists).
    """
    if not text:
        return text
    lines: list = text.split("\n")
    changed = False
    collapsed: list[int] = []
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or not _LETTERSPACED_LABEL_RE.match(stripped):
            continue
        compact = stripped.replace(" ", "")
        if not any(v in compact for v in "aeiou"):
            continue
        lead = line[: len(line) - len(line.lstrip())]
        lines[i] = lead + compact
        collapsed.append(i)
        changed = True
    # ONE LABEL, TWO TEXT LINES. pdftotext breaks the label `a r t i c l e
    # i n f o` at its wide word gap into two blocks, so the text says
    # `article` / blank / `info` (10.1016/j.jesp.2009.12.011 p1, and the two
    # other JESP 2009 FlashReports in the manifest). Two collapsed labels with
    # only blank lines between them are joined when the LAYOUT prints them on
    # one baseline, the first directly before the second -- the renderer's
    # evidence, not the words. Without a layout nothing is joined.
    if layout is not None and len(collapsed) >= 2:
        baselines = None
        for i, j in zip(collapsed, collapsed[1:]):
            if lines[i] is None or j - i > 3 or any(
                (lines[k] or "").strip() for k in range(i + 1, j)
            ):
                continue
            a, b = lines[i].strip(), lines[j].strip()
            if baselines is None:
                baselines = _layout_baseline_strings(layout)
            if any(a + b in bl for bl in baselines):
                lines[i] = lines[i] + " " + b
                for k in range(i + 1, j + 1):
                    lines[k] = None
        lines = [ln for ln in lines if ln is not None]
    return "\n".join(lines) if changed else text


# Cycle 9b (v2.4.61) / 14 (v2.4.66) — context discriminator used by S9
# Pattern A to protect table sample-size values from being stripped as
# page numbers. Cycle 14 added `<>=%` so lines like `<.001` (p-value),
# `S<= 10000`, `>= 0.05` are detected as table-cell content, not prose.
_NUMERIC_ONLY_LINE_RE = re.compile(r"^[\d\s.,()+\-*∗;:<>=%]+$")

# Cycle 15 (v2.4.67) — extends numeric-block detection to LABELED numeric
# lines like `S<= 10000`, `M = 5.2`, `N = 200`, `t = -1.4`. These are
# table-cell or figure-axis content that pdftotext emits with a 1-4-char
# stat-variable prefix. Without this signature the line above a stripped
# 4-digit value (e.g. `1000` in nat-comms-2 figure axis below `S<= 10000`)
# fails the _is_in_numeric_block check and the value is stripped as a page
# number → real text loss.
_LABELED_NUMERIC_LINE_RE = re.compile(
    r"^[A-Za-zβμσπτλωαδ²]{1,4}\s*[<=>≤≥]+\s*[\d.,()+\-*∗;:<>=%\s]+$"
)

# Cycle 15 (v2.4.67) — parenthesized year / year-range. Used by S9 to
# protect table source-attribution captions (`(2003-2023)`, `(2024)`)
# from being false-stripped as running-header boilerplate.
# A parenthesised 4-digit year or year range — the data-source caption marker
# ("… American Time Use Survey (2003-2023).").
#
# The year may sit anywhere INSIDE the parenthesis group rather than filling it.
# Measured 2026-08-25 on `j_health_soc_behav_1`, whose figure note wraps onto a
# second line reading `Household, Income and Labour Dynamics in Australia Survey
# (Release 22, years 2001-2023). Full model results are in` — the same
# survey-name-plus-year-range shape this marker was written for, and the old
# pattern missed it purely because `Release 22, years ` stands between the paren
# and the year. `[^()]` keeps the group flat so the scan cannot run away across
# a whole line of prose.
_LINE_HAS_YEAR_PARENS_RE = re.compile(
    r"\([^()]{0,60}(?:19|20)\d{2}(?:\s*[-–]\s*(?:19|20)\d{2})?[^()]{0,60}\)"
)


def _is_numeric_only_line(line: str) -> bool:
    """True if the (stripped) line contains only digits + common stat-table
    punctuation (decimal point, comma, parens, asterisks/sig-stars, minus,
    plus, semicolon, colon, whitespace) AND has at least one digit. Used as
    a "this line is a table cell, not prose" signal."""
    s = line.strip()
    if not s:
        return False
    if not _NUMERIC_ONLY_LINE_RE.match(s):
        return False
    return any(c.isdigit() for c in s)


def _is_in_numeric_block(lines: list[str], idx: int) -> bool:
    """True if the line at ``idx`` sits in a vertical block of numeric-only
    (or labeled-numeric) lines — its nearest non-blank neighbor above OR
    below is itself numeric-only or labeled-numeric. Used by S9 to
    distinguish per-page markers (isolated in prose) from table cells or
    figure-axis values (in a column of other numeric values).

    Cycle 15 (v2.4.67): accept labeled-numeric neighbors (e.g. `S<= 10000`,
    `M = 5.2`) — these are stat-variable comparisons that pdftotext emits
    above/below figure-axis values, and treating them as prose caused
    figure tick labels to be stripped as page numbers (nat-comms-2 `1000`).
    """
    for direction in (-1, +1):
        i = idx + direction
        while 0 <= i < len(lines) and not lines[i].strip():
            i += direction
        if 0 <= i < len(lines):
            neighbor = lines[i].strip()
            if _is_numeric_only_line(neighbor):
                return True
            if _LABELED_NUMERIC_LINE_RE.match(neighbor) and any(
                c.isdigit() for c in neighbor
            ):
                return True
    return False


# 2026-08-05 (run 6, cycle 1): words that follow a line-initial `CONTACT` in
# navigation / heading furniture rather than in a correspondence footer. The
# wrapped-CONTACT pattern above matches "CONTACT <Titlecase> <Titlecase>",
# which "CONTACT Details Below" / "CONTACT Author Details" / "CONTACT Support
# Team" also satisfy. Vetoing on the WORD (not on the paper) keeps the strip
# keyed to a personal name.
_CONTACT_NON_NAME_WORDS = re.compile(
    r"\b(?:Details?|Information|Info|Us|Page|Form|Address|Below|Here"
    r"|Author|Authors|Editor|Team|Support|Details)\b",
    re.IGNORECASE,
)

# The wrapped-CONTACT opener, identified so the region-tail sweep below can
# find it without re-matching every pattern in the list.
_WRAPPED_CONTACT_OPENER = re.compile(
    r"^CONTACT\s+"
    r"(?:[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ][\w'’\-]*|[A-ZÀ-ÖØ-Þ]\.?)"
    r"(?:[\s'’\-]+(?:[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ][\w'’\-]*|[A-ZÀ-ÖØ-Þ]\.?)){1,3}"
    r"\s*$"
)

# The orphaned "<City>, <Region>" tail that follows a wrapped correspondence
# opener once the email / affiliation lines have been dropped. Deliberately
# NOT keyed on place names — a bare "Hong Kong, Hong Kong SAR" is a plausible
# prose fragment, so this only fires on a line ADJACENT to a dropped
# wrapped-CONTACT opener (see `_strip_page_footer_lines`). Comma-separated
# Titlecase place tokens, no sentence punctuation, short.
_CONTACT_REGION_TAIL = re.compile(
    r"^[A-ZÀ-ÖØ-Þ][\w'’\-]*(?:\s+[A-ZÀ-ÖØ-Þ]?[\w'’\-]+){0,3}"
    r",\s*[A-ZÀ-ÖØ-Þ][\w'’\-]*(?:\s+[\w'’\-]+){0,3}\.?\s*$"
)


def _strip_page_footer_lines(text: str) -> str:
    """P0: drop page-footer / running-header lines anywhere in the document.

    Curated patterns only. Line is dropped on explicit match; everything else
    is preserved. CHEAP variant of F1 — does not stitch sentence halves that
    spanned the page break, just removes the junk between them.

    2026-08-05 (run 6, cycle 1): additionally sweeps the orphaned region tail
    that follows a WRAPPED contact opener. The tail is only removed when it
    is adjacent (allowing already-dropped lines in between) to a
    wrapped-CONTACT opener this same pass removed — never on its own shape,
    because "<City>, <Region>" is an ordinary prose fragment.
    """
    if not text:
        return text
    out_lines: list[str] = []
    dropped_any = False
    # True while walking the run of furniture lines that begins at a wrapped
    # CONTACT opener; reset by the first line that is kept.
    in_wrapped_contact = False
    # Every `continue` below deletes a whole line, and until 2026-08-25 each one
    # deleted the page boundary that line was carrying. This step alone destroyed
    # 113 form feeds across a 21-paper sample — the largest of the five sites.
    # `keep_page_break` is the single shared definition of "furniture goes, the
    # boundary stays"; see its docstring and LESSONS L-052.
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped and _WRAPPED_CONTACT_OPENER.match(stripped):
            if _CONTACT_NON_NAME_WORDS.search(stripped):
                # nav / heading furniture, not a correspondence footer
                in_wrapped_contact = False
                out_lines.append(line)
                continue
            dropped_any = True
            in_wrapped_contact = True
            keep_page_break(line, out_lines)
            continue
        if stripped and any(
            p.match(stripped) for p in _PAGE_FOOTER_LINE_PATTERNS
        ):
            dropped_any = True
            keep_page_break(line, out_lines)
            continue
        if in_wrapped_contact:
            if not stripped:
                # blank line inside the block — keep scanning, don't emit.
                # A BLANK line can still carry the form feed: pdftotext puts the
                # page separator on a line of its own more often than not, so
                # this branch was silently the boundary-losing one.
                keep_page_break(line, out_lines)
                continue
            if _CONTACT_REGION_TAIL.match(stripped):
                dropped_any = True
                keep_page_break(line, out_lines)
                continue
            # first real line after the block: the block is over
            in_wrapped_contact = False
        out_lines.append(line)
    if not dropped_any:
        return text
    cleaned = "\n".join(out_lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned


# ── P0r (v2.4.70 / NORMALIZATION_VERSION 1.9.22) ────────────────────────
# Repetition-driven running-header / page-footer strip.
#
# `_strip_page_footer_lines` (P0 above) handles publisher-specific patterns
# we've curated by hand. But there's a long tail of running-header / page-
# footer shapes that aren't worth a hand-curated pattern each, yet share a
# common structural signature: a short line that repeats ≥3 times across
# the pdftotext serialization, AND looks like a journal banner / author-
# pair running head / DOI-and-date page footer (NOT like body prose, NOT
# like a table cell).
#
# Established 2026-05-23 cycle 2 after the end-to-end iterate-loop test
# surfaced these specific defects on the docpluck canary:
#
# - ip_feldman_2025_pspb: "Ip and Feldman" running header appearing
#   7 times standalone PLUS welded into a Discussion sentence at
#   line 2612 ("Ip and Feldman events (Srivastava et al., 2009) yet
#   are less able …") and into a LeBel et al. reference at line 2699.
#   Also "Personality and Social Psychology Bulletin 00(0)" footer
#   (issue-proof placeholder) repeating 8 times.
# - plos_med_1: "PLOS Medicine | https://doi.org/10.1371/journal.pmed.1004323
#   December 28, 2023" footer × 16 + "PLOS MEDICINE" banner × 15.
# - chan_feldman_2025_cogemo: "COGNITION AND EMOTION" banner × 12 +
#   "C. F. CHAN AND G. FELDMAN" running header × 11, including injection
#   INTO Table 2 thead cell at line 261 and Table 5 thead at line 596.
#
# The structural signatures (see `_looks_like_running_header_or_footer`):
#   A. All-caps multi-word journal banner ("PLOS MEDICINE", "COGNITION
#      AND EMOTION", "JAMA NETWORK OPEN") — ≥2 ASCII-uppercase words.
#   B. All-caps author-pair with initials and AND — "C. F. CHAN AND G.
#      FELDMAN" (and the page-numbered variant "1234 C. F. …").
#   C. Mixed-case bare author-pair — "Ip and Feldman", "Smith & Jones".
#   D. Journal name + `|` separator + DOI URL + date — the PLOS footer.
#   E. Journal name + issue-proof placeholder `NN(N)` / `00(0)` — the
#      PSPB pre-print/proof header.
#
# Critical safeguards:
#   1. The line MUST repeat ≥3 times standalone (the de-facto guard
#      against false-positive on body prose or table cells — neither
#      repeats this often, while running headers/footers always do).
#   2. The line must match one of the 5 content shapes — bare repetition
#      alone is not enough (table cells can repeat 4+ times: "0/4 (0.0%)",
#      "PSA", "<.001"; these must NOT be stripped).
#   3. When a body line STARTS with a detected running-header string
#      followed by space/period/comma, the running-header prefix is
#      stripped (the welded-into-sentence variant — but ONLY when the
#      header itself was independently detected via ≥3 standalone
#      repetitions, so a real surname sentence ("Smith and Jones (2009)
#      showed …") is not at risk unless the doc actually contains a
#      "Smith and Jones" running header.

# Author-pair patterns (recognised as ≥3-standalone candidates):
_AUTHOR_PAIR_ALL_CAPS_AND = re.compile(
    r"^(?:\d{1,4}\s+)?"                        # optional leading page number
    r"(?:[A-Z]\.\s*)*[A-Z]{2,}"                # author1: optional initials + ALL-CAPS surname
    r"(?:\s+[A-Z]\.)*"                          # optional trailing initial(s) of author1
    r"\s+AND\s+"
    r"(?:[A-Z]\.\s*)*[A-Z]{2,}"                # author2: same shape
    r"(?:\s+[A-Z]\.)*"
    r"\s*$"
)
_AUTHOR_PAIR_MIXED_CASE_AND = re.compile(
    r"^[A-Z][a-z]{1,25}"                       # author1 surname (Title-case)
    r"(?:\s+and\s+|\s+&\s+)"
    r"[A-Z][a-z]{1,25}"                        # author2 surname
    r"\s*$"
)
# Journal-DOI-date page footer (e.g. "PLOS Medicine | https://doi.org/... <date>").
# 2026-05-25 fix: pdftotext column-wraps the date suffix on PLOS Medicine layouts —
# the actual rendered line is `PLOS Medicine | https://doi.org/<doi> Dec` (3-letter
# month only, day+year wrapped to next line).  Original regex required a complete
# `<month> <day>, <year>` tail and missed the wrapped form on every plos_med_1 page
# (test_plos_med_1_no_fence_footer was failing at HEAD).  Relaxed so the date suffix
# is OPTIONAL — the journal+pipe+DOI structure alone is publisher-furniture and
# can't appear in body prose.  Conservative because (a) the `^.{3,60}\|` anchor +
# DOI URL is a tight typographic signature, (b) the 3-60 char journal-name length
# range excludes long body sentences, (c) DOI URLs in body prose appear in
# `(<URL>)` parentheses or as full sentences, never at the start of a line with
# a pipe separator.
_JOURNAL_DOI_DATE_FOOTER = re.compile(
    r"^.{3,60}\|\s*https?://doi\.org/\S+"
    r"(?:\s+\S+(?:\s+\d{1,2},?\s*\d{4})?)?"
    r"\s*$"
)
# Companion: orphan date-tail line ("Dec 28, 2023" / "December 28, 2023" /
# "28, 2023") that appears AFTER a journal-DOI footer line when pdftotext
# wrapped the date.  Matches only when paragraph-isolated (the surrounding
# stripper checks the prev/next context).
_JOURNAL_DATE_TAIL_ORPHAN = re.compile(
    r"^(?:\d{1,2}\s*,\s*\d{4}"
    r"|[A-Z][a-z]{2,8}\s+\d{1,2}\s*,\s*\d{4})\s*$"
)
# Shape F (2026-09-12): a line whose ENTIRE content is a DOI identifier.
# This replaces the two curated P0 patterns deleted above, and the whole point
# is WHERE it now lives: under P0r it only fires when the SAME line recurs
# >= 3 times standalone (`_detect_recurring_running_headers`). A journal stamps
# its own DOI on every page, so its footer recurs; a reference's wrapped DOI
# tail is unique. The content of the two is identical, so content alone cannot
# separate them -- recurrence can, and recurrence is what a running footer IS.
# Short-form DOIs (`10/gt3vmw`, registered via shortdoi.org) are included: the
# fixture that exposed the defect uses one, and downstream citation parsers
# accept them. Derives the DOI shapes from `_DOI_FULL_FORM` / `_DOI_SHORT_FORM`
# (defined once, above, beside `_DOI_IDENTIFIER_IN_LINE`) rather than
# restating them -- see the note there for the divergence a second copy
# produced.
_BARE_DOI_IDENTIFIER_LINE = re.compile(
    rf"^(?:(?:https?://)?(?:dx\.)?doi\.org/|doi\s*:\s*)"
    rf"(?:{_DOI_FULL_FORM}|{_DOI_SHORT_FORM})\s*\.?\s*$",
    re.IGNORECASE,
)
# Journal banner / journal + issue-proof placeholder:
_JOURNAL_PROOF_HEADER = re.compile(
    r"^[A-Z][A-Za-z][A-Za-z &\-]{4,60}\s+\d{1,3}\(\d{1,3}\)\s*$"
)
# v2.4.81 (2026-06-08 untested-corpus sweep): Elsevier / ScienceDirect running
# footer — "<Journal Name> <Vol> (<Year>) <ArticleNo>", e.g.
# "Journal of Experimental Social Psychology 96 (2021) 104154" (leaked ×20 on
# j.jesp.2021.104154). Also the author-prefixed variant
# "<Author> et al. / <Journal> <Vol> (<Year>) <ArtNo>". Distinct from a
# reference-list entry: the journal name spans only [A-Za-z&-:' ] (no comma /
# period), so it cannot match the comma-separated author list of a citation;
# and the "(YYYY)" parenthetical sits AFTER the volume (footer form) rather than
# after the authors (APA reference form). Paired with the ≥3-repetition guard in
# _detect_recurring_running_headers, this only ever fires on the page footer.
_ELSEVIER_JOURNAL_VOL_FOOTER = re.compile(
    r"^(?:.{2,45}\s+/\s+)?"                       # optional "<author> et al. / " prefix
    r"[A-Z][A-Za-z][A-Za-z&\-:' ]{5,70}"          # journal name (title-case words)
    r"\s+\d{1,4}\s+\(\d{4}\)\s+"                   # volume + (year)
    r"(?:\d{1,7}|\d{1,5}\s*[–-]\s*\d{1,5})"   # article number OR page range
    r"\s*$"
)
# v2.4.81: Nature-family running footer — "<Journal Name> | (<Year>)<Vol>:<ArtNo>",
# e.g. "Nature Communications | (2023)14:8487" (leaked ×15 on s41467). The
# existing _JOURNAL_DOI_DATE_FOOTER requires "| https://doi.org/..."; this is the
# pipe-issue variant with no DOI URL. Tight signature: journal + pipe + a
# "(YYYY)NN:NNNN" issue token that body prose never produces.
_JOURNAL_PIPE_ISSUE_FOOTER = re.compile(
    r"^[A-Z][A-Za-z][A-Za-z&\-:' ]{1,50}"         # journal name
    r"\s*\|\s*"                                    # pipe separator
    r"\(\d{4}\)\d{1,4}:\d{1,7}"                    # (year)vol:artno
    r"(?:\s*\|\s*\S.*)?"                            # optional trailing " | <doi/extra>"
    r"\s*$"
)
# v2.4.83 (2026-06-08): bare author running-header — "<Initials> <Surname> et al.",
# e.g. "J. Chen et al." (leaked ×13 standalone on j.jesp.2021.104154). Elsevier's
# full running header "J. Chen et al. / <Journal> <Vol> (<Year>) <ArtNo>" is split
# by pdftotext across two lines; _ELSEVIER_JOURNAL_VOL_FOOTER strips the journal
# half, leaving the bare author half as its own line. This is unambiguously page
# furniture, NOT body text, given the ≥3-standalone-repetition guard in
# _detect_recurring_running_headers: an in-text citation is never a standalone
# WHOLE line, and an APA reference entry is "Surname, Initial." (comma after the
# surname) — the inverse of this "Initial. Surname" order. Requiring a LEADING
# initial + a trailing "et al." with nothing else on the line keeps it tight.
_AUTHOR_ETAL_INITIAL = re.compile(
    r"^(?:[A-Z]\.[-\s]*){1,4}"                    # leading initials: "J. " / "J. K. " / "M.-J. "
    r"(?:(?:van|von|de|der|den|di|del|della|du|la|le|el|bin|ben|da|dos)\s+){0,2}"  # optional surname particles
    r"[A-ZÀ-Þ][\w'’\-]+"                          # Title-Case surname (Latin-Extended, hyphen/apostrophe)
    r"\s+et\s+al\.?\s*$",                          # "et al." (optional period), end of line
    re.UNICODE,
)


# D2 (Scimeto 2026-06-12): single-word / short category-label
# running headers. Nature-family and many journals print the article-type label
# ("Article", "Review", "Letter", "Matters Arising", …) at the top of every page.
# H0 already curates these in _HEADER_BANNER_PATTERNS, but H0 only fires in the
# document-header zone (first 30 lines); when the label recurs mid-document — e.g.
# inside the References section at a page break — it survives and gets welded into
# an entry ("…EAE based on\n\n\x0cArticle histology…" orphaned ref 34's year on
# nat_comms_2). Stripping it here is gated by the ≥3-standalone-repetition guard in
# _detect_recurring_running_headers, so a one-off body occurrence is never touched.
# Scoped to genuine publisher article-type furniture; bare common words ("Research",
# "Comment") are excluded to avoid colliding with section-heading body lines.
_CATEGORY_LABEL_HEADER = re.compile(
    r"^(?:"
    r"Article|ARTICLE|Articles"
    r"|Review|Reviews|REVIEW"
    r"|Letter|Letters|LETTER"
    r"|Resource|Resources"
    r"|Analysis|Perspective|Perspectives"
    r"|Correspondence|Editorial"
    r"|Brief\s+Communication|Matters\s+Arising"
    r"|Original\s+(?:Investigation|Article|Research)"
    r"|Research\s+(?:Article|Paper|Letter|Report)"
    r")$"
)


def _is_all_caps_journal_banner(line: str) -> bool:
    """All-caps multi-word journal banner: e.g. ``PLOS MEDICINE``,
    ``COGNITION AND EMOTION``, ``JAMA NETWORK OPEN``.

    Rules:
    - Length ≥ 7 chars (PSA, ECG etc. with 1-3 letters are excluded — too
      common as table cell labels).
    - Contains a space (≥2 words; AND / & count as words).
    - Letters are ASCII A-Z only; allow spaces, ``&``, ``-``, ``.``.
    - At least one alphabetic character.
    - No digits, no commas, no parentheses (excludes table column headers
      like ``OR [95% CI]`` and ``PSA, N=98``).
    """
    if len(line) < 7:
        return False
    if " " not in line:
        return False
    if not any(c.isalpha() for c in line):
        return False
    for c in line:
        if c.isalpha():
            if not ("A" <= c <= "Z"):
                return False
        elif c not in " &-.":
            return False
    # Reject if there are only 1 alphabetic words (avoid "PSA  " etc.)
    words = [w for w in line.split() if w]
    if len(words) < 2:
        return False
    return True


def _looks_like_running_header_or_footer(line: str) -> bool:
    """Return True if the line shape matches one of the P0r running-header /
    page-footer signatures.

    Used as a content guard on top of the ≥3-standalone-repetition guard.
    Together they keep the strip from touching table cells (which repeat
    but don't match these shapes) and body prose (which neither repeats
    nor matches).
    """
    if not line or len(line) > 100:
        return False
    if _CATEGORY_LABEL_HEADER.match(line):
        return True
    if _is_all_caps_journal_banner(line):
        return True
    if _AUTHOR_PAIR_ALL_CAPS_AND.match(line):
        return True
    if _AUTHOR_PAIR_MIXED_CASE_AND.match(line):
        return True
    if _JOURNAL_DOI_DATE_FOOTER.match(line):
        return True
    if _JOURNAL_PROOF_HEADER.match(line):
        return True
    if _BARE_DOI_IDENTIFIER_LINE.match(line):
        return True
    if _ELSEVIER_JOURNAL_VOL_FOOTER.match(line):
        return True
    if _JOURNAL_PIPE_ISSUE_FOOTER.match(line):
        return True
    if _AUTHOR_ETAL_INITIAL.match(line):
        return True
    return False


def _detect_recurring_running_headers(text: str) -> set[str]:
    """Identify lines that (a) repeat ≥3 times standalone AND (b) match a
    running-header / page-footer shape (per ``_looks_like_running_header
    _or_footer``). Returns the set of header strings to strip."""
    counts: dict[str, int] = {}
    for line in text.split("\n"):
        s = line.strip()
        if 3 <= len(s) <= 100:
            counts[s] = counts.get(s, 0) + 1
    return {
        line for line, n in counts.items()
        if n >= 3 and _looks_like_running_header_or_footer(line)
    }


def _strip_recurring_running_headers(text: str) -> str:
    """P0r: drop running-header / page-footer lines that repeat ≥3 times
    AND match one of the 5 shape patterns. Also strip them as a LEADING
    prefix on body lines (the welded-into-sentence variant)."""
    if not text:
        return text
    headers = _detect_recurring_running_headers(text)
    if not headers:
        return text
    # Sort by length descending so longer headers are matched first when
    # prefix-stripping (avoids "Smith" matching before "Smith and Jones").
    headers_by_len = sorted(headers, key=len, reverse=True)
    out_lines: list[str] = []
    # `line.strip()` removes the form feed (it is whitespace), so `s` never
    # shows it while `line` still carries it — which is exactly how this step
    # destroyed 74 page boundaries across a 21-paper sample without anyone
    # reading a rule that mentions page breaks. Both exits below now keep the
    # boundary: the standalone drop, and the welded `stripped = ""` branches.
    for line in text.split("\n"):
        s = line.strip()
        if s in headers:
            keep_page_break(line, out_lines)
            continue  # standalone occurrence — drop the furniture, keep the page
        # Welded case: the body line begins with the running header followed
        # by whitespace or punctuation. Strip the prefix so the body sentence
        # survives without the header injection.
        stripped = line
        for h in headers_by_len:
            # Match if line.lstrip() starts with h + (space|.|,) at the
            # word boundary. We compare on the lstripped form to ignore
            # leading whitespace that pdftotext may have inserted.
            ls = stripped.lstrip()
            if ls == h:
                stripped = page_break_residue(line)
                break
            if (
                ls.startswith(h + " ")
                or ls.startswith(h + ".")
                or ls.startswith(h + ",")
            ):
                # Preserve the indent prefix, strip the welded header.
                indent = stripped[: len(stripped) - len(ls)]
                rest = ls[len(h):].lstrip(" .,")
                stripped = indent + rest
                break
            # 2026-05-25 wrapup: truncated-prefix case (R4 column-aware
            # extraction sometimes crops a page footer mid-token, leaving
            # e.g. ``PLOS Medicine | https://doi.org/10.1371/journal.pmed.
            # 1004323 Dec`` instead of the canonical ``... December 28, 2023``
            # form). The truncated form appears once, the full form ≥3 times,
            # so P0r's repetition detector catches the full but lets the
            # truncated survive. Strip when the line is a prefix of a known
            # header AND is at least 30 chars (avoids false positives on
            # short shared prefixes).
            if len(ls) >= 30 and h.startswith(ls):
                stripped = page_break_residue(line)
                break
        out_lines.append(stripped)
    cleaned = "\n".join(out_lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned


# ── P0y (NORMALIZATION_VERSION 1.9.77) ──────────────────────────────────
# A bare YEAR printed as the running head of every verso page. Academy of
# Management journals print "2020   Kim and Kim   585" across the top of each
# verso page; pdftotext emits the three parts as separate lines. The names go
# (P0r) and the folio goes (page-number strip), but a digit-only line is never
# a P0r candidate -- a year is also a table cell -- so the year stayed, alone
# at the top of 13 pages of 10.5465/amj.2016.1196 and 14 of
# 10.5465/amle.2017.0488 (the latter also prints 44 year cells in tables).
#
# The rule is positional, which is what separates the two: the year must be
# the FIRST line of its page (directly after the form feed), the SAME year
# must open at least _P0Y_MIN_PAGES pages, and those pages must be at least a
# quarter of the document's pages (verso heads open every other page). A year
# that opens one or two pages, or different years opening pages (a table that
# continues over pages with one year per row), are left alone.
_P0Y_PAGE_TOP_YEAR = re.compile(r"\f((?:19|20)\d\d)[ \t]*(?=\n|$)")
_P0Y_MIN_PAGES = 3


# ── P0t (2.4.156) ───────────────────────────────────────────────────────
# A RUNNING TITLE: the article's own title (often cut short with "...") printed
# at the top of every recto page. P0r only removes lines of known furniture
# SHAPES, and a title has none; P0q's repeated-line strip refuses it by design,
# because its caption guards keep any line holding a "(YEAR)" or reading as a
# 7-word sentence. So 10.1525/collabra.77608's "Revisiting the Links Between
# Numeracy and Decision Making: Replication Registered Report of Peters et al.
# (2006) With an..." stayed on most pages, between and inside sentences -- and
# a consumer read its "Peters et al. (2006)" as a citation.
#
# P0t RUNS AFTER P0q and only sees what P0q left: a line P0q took is down to
# its one surviving copy and cannot reach the floor here. It keeps every P0q
# guard that is about SHAPE rather than content:
#   * the furniture floor -- on at least `_P0T_MIN_PAGES` (= P0q's 5) pages and
#     a quarter of the document;
#   * the header-above-title contract (2026-09-01) -- a line printed twice on
#     ANY page, page 1 included, is not a running head and nothing is taken;
#   * per-line telemetry -- `running_title_stripped` per copy taken, with the
#     line, and `running_title_kept_on_page_1` naming the line whose content
#     survives.
# What replaces P0q's caption guards is a second, independent signal: CONTENT.
# The line's first five words must be five consecutive words of page 1's
# opening, where the title is printed, and the line must be the first or last
# line of the pages it is counted on. Page 1 is never touched, so the title
# itself always survives there (rule 0g: a copy demonstrably survives). A table
# header repeated over a long table's pages fails the content test; a sentence
# of the title quoted in the body fails the position test.
_P0T_MIN_PAGES = 5
_P0T_WORD = re.compile(r"[A-Za-z0-9]+")


def _strip_page_top_running_title(text: str) -> tuple[str, dict[str, int]]:
    """P0t: remove the running title from pages 2 onward.

    Class: FURNITURE -- a repeated page header, not article text.

    Returns the text and, per removed line, how many copies were taken.
    """
    if PAGE_BREAK not in text:
        return text, {}
    pages = text.split(PAGE_BREAK)
    edge_counts: dict[str, int] = {}
    for pg in pages[1:]:
        lines = [ln.strip() for ln in pg.split("\n") if ln.strip()]
        for ln in {lines[0], lines[-1]} if lines else ():
            if 20 <= len(ln) <= 200:
                edge_counts[ln] = edge_counts.get(ln, 0) + 1
    title_words = [w.lower() for w in _P0T_WORD.findall(pages[0][:1500])]
    title_grams = {tuple(title_words[i:i + 5]) for i in range(len(title_words) - 4)}
    heads = set()
    for ln, n in edge_counts.items():
        if n < _P0T_MIN_PAGES or n * 4 < len(pages):
            continue
        words = [w.lower() for w in _P0T_WORD.findall(ln)]
        if not (len(words) >= 5 and tuple(words[:5]) in title_grams):
            continue
        # Header-above-title contract: two copies on one page -> not furniture.
        if any(sum(1 for x in pg.split("\n") if x.strip() == ln) >= 2 for pg in pages):
            continue
        heads.add(ln)
    if not heads:
        return text, {}
    removed: dict[str, int] = {}
    out_pages = [pages[0]]
    for pg in pages[1:]:
        kept = []
        for i, ln in enumerate(pg.split("\n")):
            s = ln.strip()
            if s in heads:
                removed[s] = removed.get(s, 0) + 1
                if i == 0:
                    # The page opened with the title: leave the line empty, so
                    # a heading below it keeps the blank line that the section
                    # detector reads as "a heading starts here"
                    # (10.1525/collabra.77608 "Discussion", "Replication: ...").
                    kept.append("")
                continue
            kept.append(ln)
        out_pages.append("\n".join(kept))
    return PAGE_BREAK.join(out_pages), removed


def _strip_page_top_running_year(text: str) -> str:
    """P0y: drop a bare year that opens >= 3 pages (and >= 1/4 of them)."""
    if PAGE_BREAK not in text:
        return text
    counts: dict[str, int] = {}
    for m in _P0Y_PAGE_TOP_YEAR.finditer(text):
        counts[m.group(1)] = counts.get(m.group(1), 0) + 1
    if not counts:
        return text
    n_pages = text.count(PAGE_BREAK) + 1
    heads = {
        y for y, n in counts.items()
        if n >= _P0Y_MIN_PAGES and n * 4 >= n_pages
    }
    if not heads:
        return text
    # Keep the form feed (page structure); drop only the year.
    return _P0Y_PAGE_TOP_YEAR.sub(
        lambda m: PAGE_BREAK if m.group(1) in heads else m.group(0), text
    )


# ── P1 (v2.4.16 / NORMALIZATION_VERSION 1.8.4) ──────────────────────────
# Front-matter metadata-leak paragraph strip.
#
# pdftotext's reading-order serialization linearizes a two-column article by
# emitting the article's left-column (Abstract → Introduction body) and then
# the right-column / inter-column metadata (corresponding-author block,
# acknowledgments footnote, supplemental-data sidebar, "A previous version
# of this article was presented…" note, IEEE/CC license blob, running
# headers like "RECKELL et al."). Those metadata fragments end up as
# standalone single-line paragraphs INLINED between body paragraphs of the
# Introduction — visible to a human reader but invisible to char-ratio /
# Jaccard verifiers (the tokens are present, just in the wrong section).
#
# Confirmed leak instances at v2.4.15 (broad-read 2026-05-13):
#   xiao_2021_crsp (APA / T&F): "Supplemental data for this article…",
#       "Department of Psychology, University of" (truncated affiliation).
#   amj_1 (AOM):                "We wish to thank our editor Jill Perry-Smith
#       and three anonymous reviewers… Correspondence concerning this article
#       should be addressed to…" (one long pdftotext-serialized line).
#   amle_1 (AOM):               "We thank Steven Charlier… reviewers for
#       offering highly constructive feedback…", "A previous version of this
#       article was presented at the Management Education and Development…".
#   ieee_access_2 (IEEE):       "This work is licensed under a Creative
#       Commons Attribution 4.0 License… CONFLICT OF INTEREST…",
#       "RECKELL et al." (bare running header).
#
# Strategy: paragraph-level strip (\n\n-bounded) with two safety gates:
#   1. Pattern must match the START of the paragraph — anchored, not
#      free-floating.
#   2. Position gate: paragraph must begin in the first ``max(8000,
#      len(text) // 6)`` characters of the document. This protects the
#      legitimate Acknowledgments / Funding / Affiliations sections that
#      live at the end (e.g. xiao's `## Acknowledgments / We thank Siu Kit
#      Yeung…` at ~25% of doc, amle_1's affiliations block at ~90%).
#
# Two pattern groups:
#   - ``_FRONTMATTER_LEAK_PARA_PATTERNS`` — multi-sentence acknowledgments
#     / previous-version / license blocks. Anchored on a distinctive
#     opening phrase. The pattern allows the paragraph to be of any length
#     up to ``_FRONTMATTER_LEAK_MAX_PARA_CHARS``.
#   - ``_FRONTMATTER_LEAK_LINE_PATTERNS`` — short single-line orphan
#     fragments (running headers, truncated affiliations, supplemental-
#     data sidebars). These are ultra-specific patterns that match a full
#     bounded line.
_FRONTMATTER_LEAK_MAX_PARA_CHARS = 1500

# The authors' own first-page notes -- an acknowledgment, a "previous version
# of this article was presented at" note. These are CONTENT, so P1 RETAINS
# them (v1.9.76): the matching line is kept and set off as its own paragraph,
# and the render labels the paragraph as a blockquote
# (render._label_frontmatter_note_paragraphs). P1 used to DELETE the matching
# line; it works line by line, so on a wrapped note only the first line went
# and the rest was stranded mid-Introduction ("anonymous reviewers for their
# insightful ..." on 10.5465/amj.2016.1196; "Management Education and
# Development (MED) Plenary ..." on 10.5465/amle.2017.0488).
_FRONTMATTER_NOTE_PARA_PATTERNS: list[re.Pattern[str]] = [
    # Acknowledgments footnote serialized as a paragraph:
    #   "We wish to thank our editor Jill Perry-Smith and three anonymous
    #    reviewers for their insightful and constructive feedback. We also
    #    thank Angelo DeNisi, Matthew Feinberg…"
    # Anchor: starts with "We thank" or "We wish to thank" AND the
    # paragraph contains at least one of (reviewers|editor|feedback|
    # comments|suggestions|insights|helpful) within the first 300 chars.
    # The keyword guard rejects body prose that legitimately starts with
    # "We thank participants for…".
    re.compile(
        r"^We\s+(?:wish\s+to\s+)?thank\s+[A-Z].{0,300}?\b"
        r"(?:reviewers?|editor|feedback|comments?|suggestions?|insights?|helpful)\b",
        re.IGNORECASE | re.DOTALL,
    ),
    # "A previous version of this article was presented/published at…"
    # (AOM, T&F, Sage — anywhere a conference / proceedings note leaks).
    re.compile(
        r"^A\s+previous\s+version\s+of\s+this\s+article\s+was\s+"
        r"(?:presented|published)\b",
        re.IGNORECASE,
    ),
    # APA corresponding-author note ("Correspondence concerning this article
    # should be addressed to <name>, <address>. E-mail: ..."). The authors'
    # contact data, so retained and labelled like the notes above. P1 deleted
    # its first line, stranding the address lines mid-Introduction
    # (10.1037/a0012616 p1, 10.1037/0278-6133.15.3.167 p1).
    re.compile(
        r"^Correspondence\s+concerning\s+this\s+article\s+should\s+be\s+"
        r"addressed\s+to\b",
        re.IGNORECASE,
    ),
]

# Publisher / correspondence furniture: P1 still drops the matching line.
_FRONTMATTER_LEAK_PARA_PATTERNS: list[re.Pattern[str]] = [
    # IEEE / Creative Commons license block. The full block typically chains
    # "This work is licensed under… Corresponding author: <name>… CONFLICT
    # OF INTEREST…". Anchoring on the opening is enough.
    re.compile(
        r"^This\s+work\s+is\s+licensed\s+under\s+(?:a\s+|the\s+)?"
        r"Creative\s+Commons\b",
        re.IGNORECASE,
    ),
    # 2026-05-25 (Cluster C, ip_feldman finding #1): name-led corresponding-
    # author paragraph emitted by Sage / PSPB style when pdftotext serialises
    # the front-matter into a body-zone paragraph.  Shape:
    #   "<First> <Last>, Department of <Field>, University of <Place>,
    #    <City>, <Region>."
    # Spans multiple wrapped lines (\s+ matches the embedded `\n`).
    # Position-gated to front-matter (first 8000 chars), so legitimate
    # late-doc author-bio paragraphs are preserved.  Anchored on the
    # Name-comma + "Department of" + "University of" + comma-comma tail —
    # not by name identity, by furniture shape.
    re.compile(
        r"^[A-Z][\w\-]+(?:\s+[A-Z][\w\-]+){0,3},\s+"
        r"Department\s+of\s+[A-Z][A-Za-z]+(?:\s+(?:and|of)\s+[A-Z][A-Za-z]+)?,\s+"
        r"University\s+of\s+[A-Z][\w\s]+,\s+[A-Z][\w\s]+,\s+[A-Z][\w\s]+\.?\s*$",
        re.DOTALL,
    ),
]

# Note: the three "globally safe" LINE patterns originally drafted here
# (Supplemental-data sidebar, truncated affiliation, bare uppercase running
# header) were promoted into P0's ``_PAGE_FOOTER_LINE_PATTERNS`` in
# v2.4.16 once it became clear that the running-header variant recurs at
# every page break (e.g. ieee_access_2 emits ``RECKELL et al.`` between
# Abstract / Introduction AND again at ~18% of the doc, past P1's position
# gate). P0 is the correct home for those patterns — they have zero
# false-positive risk in the body. P1 keeps only the multi-sentence
# paragraph-level patterns that DO carry false-positive risk in the late
# Acknowledgments section and need the position gate.
#
# 2026-05-26 (Cluster C-bis, ip_feldman finding #1 wrap-tail residual):
# pdftotext sometimes serialises a corresponding-author paragraph across
# multiple wrapped lines because the source PDF column wraps after a
# Place-Region phrase. Example from PSPB / Sage layout:
#     line N:    "Gilad Feldman, Department of Psychology, University of Hong Kong, Pok"
#     line N+1:  "Fu Lam, Hong Kong SAR."
# The Cluster C name-led pattern in ``_FRONTMATTER_LEAK_PARA_PATTERNS``
# matches the first line (anchored on "Department of" + "University of"
# furniture), but the wrap-tail second line survives because no line-level
# pattern matched it — line-by-line iteration in
# ``_strip_frontmatter_metadata_leaks`` can't see across the line boundary.
#
# This pattern matches the orphan wrap-tail shape: 1-3 title-case place
# tokens separated by commas, optionally with an all-caps region code (SAR,
# USA, U.K.) or a state-code + zip (MA 02138), ending in a period. The
# leading ``(?=.{1,60}$)`` lookahead bounds the whole line to 60 chars so
# legitimate body sentences that happen to end with a Place, Region phrase
# (typically much longer than 60 chars) are not absorbed.
#
# Position-gated to front-matter (first 8000 chars) by the outer strip
# function — citations in References and figure captions in body are
# preserved.
_ORPHAN_AFFIL_WRAP_TAIL = re.compile(
    r"^"
    r"(?=.{1,60}$)"                                   # whole line ≤ 60 chars
    r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2}"             # first place token: 1-3 title-case words
    r",\s+"                                            # comma + space
    r"(?:"
        r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2}\s+[A-Z]{2,5}"   # title-case + all-caps region (Hong Kong SAR)
        r"|"
        r"[A-Z]{2,5}(?:\s+\d{4,5}(?:-\d{4})?)?"               # all-caps + optional zip (CA, MA 02138)
        r"|"
        r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2}"                 # title-case only (Atlanta, Georgia)
    r")"
    r"\.\s*$"                                          # required period
)

# 2026-06-06 (Cluster E re-land after cycle 4 revert): the article-ID +
# article-type-code patterns were drafted in run 11 cycle 4 and reverted
# because their landing exposed a wrapped-title-duplicate previously
# absorbed by those very metadata lines (pdftotext serialises the title
# twice on PSPB layouts). Re-landed here because: (a) Cluster A-ter
# (render.py _is_subsection_chain_member + `# ` H1 reject prev-check)
# now structurally rejects the wrapped-title-duplicate's promotion to
# `### `, removing the side-effect that motivated the revert; and (b)
# the canary smoke at HEAD 31fb646 confirms the leak is the #1 finding
# on ip_feldman (METADATA-LEAK @ lines 1-17). Per LEAVE NOTHING BEHIND,
# leaving a known-fix-shape reverted in code is itself a defect.
#
# Pattern safety:
# - `_ARTICLE_TYPE_CODE` requires a hyphenated suffix-with-year
#   (`research-article2025`); single-token body words like `editorial2020`
#   are explicitly NOT matched (regression-tested).
# - `_BARE_ARTICLE_ID` is position-gated to the front-matter zone by the
#   existing _strip_frontmatter_metadata_leaks (first 8000 chars). A
#   standalone 6–8 digit line in body prose is genuinely rare and is
#   preserved by the position gate; in front-matter it is always a
#   publisher article ID (last segment of DOI repeated alone).
_ARTICLE_TYPE_CODE = re.compile(
    r"^(?:research|review|opinion|original|brief|invited|short|case|"
    r"editorial|letter|commentary|perspective|practice|empirical|"
    r"systematic-review|meta-analysis)-(?:article|report|review|"
    r"communication|note|paper|study)\d{4}\s*$",
    re.IGNORECASE,
)
_BARE_ARTICLE_ID = re.compile(r"^\d{6,8}\s*$")

_FRONTMATTER_LEAK_LINE_PATTERNS: list[re.Pattern[str]] = [
    _ORPHAN_AFFIL_WRAP_TAIL,
    _ARTICLE_TYPE_CODE,
    _BARE_ARTICLE_ID,
]


def _strip_frontmatter_metadata_leaks(text: str) -> str:
    """P1: strip orphan front-matter metadata lines.

    Targets standalone single-line paragraphs that pdftotext serializes
    mid-Introduction via right-column reading order:
      - acknowledgments footnote on one long line ("We wish to thank …
        reviewers …")
      - "A previous version of this article was presented at …" note
      - IEEE / Creative Commons license blob
      - "Correspondence concerning this article should be addressed to …"
      - "Supplemental data for this article can be accessed here."
      - Truncated affiliation ending at "University of" (no place name)
      - Bare "RECKELL et al." style running header

    Operates at the LINE level (not paragraph level) because pdftotext often
    emits the leak with only a single ``\\n`` separator from the body
    paragraph above it — the paragraph-level (``\\n\\n``-bounded) view
    would absorb the leak into the body paragraph and miss it.

    Position-gated to the first ``max(8000, len(text) // 6)`` characters of
    the document so the legitimate Acknowledgments / Funding /
    Affiliations sections at the END are preserved unchanged.

    Cross-paper coverage (confirmed at v2.4.15): xiao_2021_crsp, amj_1,
    amle_1, ieee_access_2. See LESSONS / NORMALIZATION_VERSION 1.8.4
    history for the discovery context.
    """
    if not text or len(text) < 200:
        return text

    cutoff = max(8000, len(text) // 6)
    # Snap the cutoff to a line boundary so we don't bisect a line.
    nl = text.rfind("\n", 0, cutoff)
    split = (nl + 1) if nl != -1 else cutoff
    front, back = text[:split], text[split:]

    out_lines: list[str] = []
    dropped = False
    in_note = False
    for line in front.split("\n"):
        stripped = line.strip()
        if not stripped:
            in_note = False
            out_lines.append(line)
            continue
        if in_note:
            # A wrapped continuation of a retained note: kept as it is, and
            # never offered to the line patterns below (a note's own place
            # line must not be deleted out of the middle of it).
            out_lines.append(line)
            continue
        if len(stripped) > _FRONTMATTER_LEAK_MAX_PARA_CHARS:
            out_lines.append(line)
            continue
        if any(p.match(stripped) for p in _FRONTMATTER_NOTE_PARA_PATTERNS):
            # Retain, never delete: set the note off from a body line glued
            # to it by a single newline, so the render labels only the note.
            if out_lines and out_lines[-1].strip() and "\f" not in out_lines[-1]:
                out_lines.append("")
                dropped = True  # the text changed
            in_note = True
            out_lines.append(line)
            continue
        matched = (
            any(p.match(stripped) for p in _FRONTMATTER_LEAK_LINE_PATTERNS)
            or any(p.match(stripped) for p in _FRONTMATTER_LEAK_PARA_PATTERNS)
        )
        if matched:
            dropped = True
            # P1 IS A FORM-FEED EATER — L-052's class, at a site the v1.9.60
            # sweep did not reach. Reproduced 2026-08-28: a leak line matching
            # `^\d{6,8}\s*$` with a page boundary glued to it goes 1 -> 0, while
            # the same text with the leak line replaced by ordinary prose comes
            # back byte-identical. The first probe here did NOT reproduce, for
            # the instructive reason that its "leak" line matched no pattern and
            # so never reached this branch — a probe that does not exercise the
            # path under test reports a clean run and means nothing.
            keep_page_break(line, out_lines)
            continue
        out_lines.append(line)

    if not dropped:
        return text

    cleaned = "\n".join(out_lines) + back
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned


# v2.4.20 (NORMALIZATION_VERSION 1.8.7): rejoin pdftotext-space-broken
# compound words.
#
# Soft-hyphenation artifact: PDFs use Unicode soft-hyphen (U+00AD) or
# letter-spacing for line-break-aware hyphenation. pdftotext removes the
# soft-hyphen but leaves a single SPACE between the two halves. Example:
# the word "experiments" in xiao_2021_crsp's abstract renders as
# "experi ments" — visible as a typo to a human reader and breaks every
# downstream NLP / search / citation-extraction tool that relies on word
# tokens.
#
# Note: S7 (hyphenation repair) handles `\\nword-\\nword2` → `\\nwordword2`
# but ONLY when the hyphen is still present (the line-break-then-hyphen
# pattern). pdftotext's space-broken form has no hyphen — different bug,
# different fix.
#
# Strategy: curated list of (prefix, suffix-set) pairs where the joined
# form is unambiguously a single English word. The pairs were sourced
# from xiao_2021_crsp Phase 5d AI verify (2026-05-14): experi/ments,
# addi/tion, discre/pancies, con/ducted, con/cerning, con/fined,
# presenta/tion, ques/tionnaires, experi/ences. Expanded with sibling
# pairs in the same morphological family.
#
# Conservative: every (prefix, suffix) listed produces a single valid
# English word when joined. Rejecting body context: the patterns require
# both halves to be lowercase and at word boundaries. Phrases like
# "they were experi ments" → "they were experiments" — the surrounding
# context is fine.
_DEHYPHEN_REJOIN_PAIRS: list[tuple[str, str]] = [
    (r"experi",  r"(?:ments?|mental|mentally|ences?|enced|mentation)"),
    (r"addi",    r"(?:tions?|tionally|tive|tives)"),
    (r"discre",  r"(?:pancy|pancies|tion|tionary)"),
    (r"con",     r"(?:cerning|ducted|ducting|fined|firmed|sequently|"
                 r"sistent|sistently|cluded|sists|sisted|siderable|"
                 r"siderably|trolled|trolling|fronted|fronting|firmation)"),
    (r"ques",    r"(?:tion|tions|tionnaire|tionnaires|tioned|tioning)"),
    (r"presenta", r"(?:tion|tions|tional)"),
    (r"discus",  r"(?:sion|sions|sed)"),
    (r"informa", r"(?:tion|tions|tive|tional)"),
    (r"differ",  r"(?:ence|ences|ent|ently|ential|entiate|entiated)"),
    (r"repli",   r"(?:cation|cations|cate|cates|cated|cating)"),
    (r"refer",   r"(?:ence|ences|ential|enced|encing)"),
    (r"identi",  r"(?:fied|fies|fy|fication)"),
    (r"specifi", r"(?:cation|cations|cally|ed)"),
    (r"reliabi", r"(?:lity|lities)"),
    (r"genera",  r"(?:tion|tions|lly|lize|lized|lization)"),
    (r"explana", r"(?:tion|tions|tory)"),
    (r"transla", r"(?:tion|tions|ted|ting)"),
    (r"observa", r"(?:tion|tions|tional)"),
    (r"opera",   r"(?:tion|tions|tional|tionalize|tionalized)"),
    (r"varia",   r"(?:tion|tions|ble|bles|bility)"),
    (r"correla", r"(?:tion|tions|ted|ting|tional)"),
    (r"applica", r"(?:tion|tions|ble|bility)"),
    (r"interpre", r"(?:tation|tations|t|ted|ting|tive)"),
]

_DEHYPHEN_PATTERNS: list[re.Pattern[str]] = [
    re.compile(rf"\b{p}\s+{s}\b")
    for p, s in _DEHYPHEN_REJOIN_PAIRS
]


def _rejoin_space_broken_compounds(text: str) -> str:
    """S7a: rejoin pdftotext-broken compound words.

    Applies the curated (prefix, suffix) regex list. Each pattern is
    ``\\bprefix\\s+suffix\\b`` — the ``\\s+`` separator matches a space, a
    tab, OR a newline, because pdftotext breaks these compounds two ways:
    ``experi ments`` (soft hyphen dropped, a space left) and
    ``repli\\ncations`` (line-wrapped — no hyphen, or a soft hyphen that S6
    has already stripped). The whole separating run is removed, so the
    compound rejoins regardless of separator. Stripping only the literal
    space (the pre-v2.4.58 behavior) left newline-separated compounds
    un-joined until a second pipeline pass — that broke idempotency, since
    S8 converts the mid-word newline to a space only AFTER this step runs.
    Idempotent and pipeline-order-independent.
    """
    if not text:
        return text
    for pat in _DEHYPHEN_PATTERNS:
        text = pat.sub(lambda m: re.sub(r"\s+", "", m.group(0)), text)
    return text


# S6u: the pieces a URL or DOI can be cut into at a line end.
# A scheme cut before its `//`: `http` / `s://doi.org`, `https:` / `//doi.org`.
_URL_SCHEME_PARTS = frozenset({"http", "https", "http:", "https:", "http:/", "https:/"})
# A bare DOI with its registrant complete (`10.1177/...`); `10.5` alone is a number.
_URL_BARE_DOI_RE = re.compile(r"10\.\d{4,9}/")
# The next line's first token, when it is a URL continuation: URL characters only,
# no comma, no quote, opening on a character a new word or list item never opens with
# here (`.45.3.513` and `_2` continue a DOI; `(`, `[` and `-` open new material).
_URL_CONTINUATION_RE = re.compile(r"[A-Za-z0-9._][A-Za-z0-9._~:/?#\[\]@!$&()*+;=%<>\\-]*")
_URL_LIST_NUMBER_RE = re.compile(r"\d{1,3}\.")
_URL_SECTION_NUMBER_RE = re.compile(r"\d+(?:\.\d+)+\.?")
_URL_INITIALISM_RE = re.compile(r"(?:[A-Z]\.){2,4}")
_URL_OPENERS = "([<\"'"
_URL_NEW_TOKEN_STARTS = ("http://", "https://", "www.", "doi:")


def _url_head(line: str) -> str | None:
    """The URL/DOI token a line ends with, or None. Lower-cased."""
    toks = line.rsplit(None, 1)
    if not toks:
        return None
    tok = toks[-1].lstrip(_URL_OPENERS).lower()
    if not tok:
        return None
    if tok in _URL_SCHEME_PARTS:
        return tok
    # A closing bracket, comma or semicolon ends the token: `(https://osf.io/x)`.
    if tok[-1] in ",;)]>\"'" or (tok[-1] == "." and len(tok) > 1 and tok[-2] in ")]"):
        return None
    if (
        "://" in tok
        or tok.startswith("www.")
        or (tok.startswith("doi:") and len(tok) > 4)
        or "doi.org/" in tok
        or _URL_BARE_DOI_RE.match(tok)
    ):
        return tok
    return None


def _url_continues(head: str, nxt: str) -> bool:
    """Is ``nxt`` (the next line) the rest of the URL/DOI ``head`` was cut from?"""
    if not nxt or nxt[0] in " \t\f":
        return False
    parts = nxt.split(None, 1)
    if not parts:
        return False
    cont, rest = parts[0], (parts[1] if len(parts) > 1 else "")
    if head in _URL_SCHEME_PARTS:
        joined = (head + cont).lower()
        return (
            joined.startswith(("http://", "https://"))
            and len(joined) > len("https://")
            and _URL_CONTINUATION_RE.fullmatch(joined.split("//", 1)[1]) is not None
        )
    if not _URL_CONTINUATION_RE.fullmatch(cont):
        return False
    # A second URL on the next line is a new token (`orcid.org/...-8421` /
    # `http://orcid.org/...`, 10.1080/02699931.2024.2434156).
    # A head that is still only a scheme (`http://` / `www.ncbi...`) takes it.
    host_open = "://" in head and "/" not in head.split("://", 1)[1]
    if cont.lower().startswith(_URL_NEW_TOKEN_STARTS) and not (
        host_open and head.endswith("://") and cont.lower().startswith("www.")
    ):
        return False
    # A bare number below a web address is as likely a footnote number or a page
    # number as the address's tail (10.5465/amd.2023.0106: `.../vc` / `3`); only
    # a DOI, whose suffix is often all digits, takes one.
    is_doi = _URL_BARE_DOI_RE.search(head) is not None
    if cont.isdigit() and not is_doi:
        return False
    # A second DOI on the next line (a DOI list): a fresh `10.NNNN/` or `doi.org/`
    # opens a new token unless the head is the bare resolver (`https://doi.org/`).
    # A head still in its host (`http://dx.` / `doi.org/...`, `https://` /
    # `doi.org/...`) takes a resolver host as its rest.
    if (
        (_URL_BARE_DOI_RE.match(cont)
         or (cont.lower().startswith(("doi.org/", "dx.doi.org/")) and not host_open))
        and not head.endswith(("doi.org/", "doi:"))
    ):
        return False
    if _URL_LIST_NUMBER_RE.fullmatch(cont):
        return False
    # An initialism opening the next line ("U.S. Centers for Disease Control",
    # the next reference below a complete DOI, 10.1177/0956797615601103 p9) is
    # a word, not the DOI's tail.
    if _URL_INITIALISM_RE.fullmatch(cont):
        return False
    # A numbered heading below a web address (`2.1` / `Methods`). A DOI tail can
    # look the same (`10.1016/j.jesp.2013.0` / `2.009`), so this is for web URLs.
    if (rest or not is_doi) and _URL_SECTION_NUMBER_RE.fullmatch(cont):
        return False
    has_digit = any(c.isdigit() for c in cont)
    if not (has_digit or any(c in "./_-" for c in cont[:-1])):
        return False
    # More words follow: the token must carry URL punctuation inside it, so a
    # sentence opening `H1 predicted` or `2SLS estimates` is never swallowed.
    if rest and not any(c in "/._-" for c in cont[:-1]):
        return False
    return True


def _rejoin_broken_urls(text: str) -> str:
    """S6u: join a URL or DOI that a line break cut, with no space.

    Class: REPAIR (ours) -- the page prints one unbroken token; the space is
    the extraction's line break.

    pdftotext breaks a long URL wherever the line ends: 10.1525/collabra.77608
    prints ``https://doi.org/10.1126/science.aac4716`` and the text channel says
    ``https://doi.org/10.1126/science.a`` / ``ac4716``; the host itself is cut
    in nine of its references (``https://doi.or`` / ``g/...``, ``http`` /
    ``s://...``). Every later line join (S8 and the late re-joins) put a space
    there, so the DOI no longer resolved.

    A line is joined to the next only when BOTH hold:

    * the line ends in a URL/DOI token: one containing ``://``, opening
      ``www.``, ``doi:`` or a DOI ``10.NNNN/``, or a scheme cut before its
      ``//`` (``http``, ``https:``); a token closed by a bracket, comma or
      semicolon has ended;
    * the next line, directly below (no blank line, no page break), opens with
      a token of URL characters only (no comma, no quote) that carries a digit
      or inner punctuation, is not a list number (``10.``), and, when more text
      follows it on the line, holds a ``/`` or both letters and digits.

    So a complete DOI followed by the next reference (``Fedorov, V.``), a
    word, a list number or a page number keeps its break. Runs at every level:
    the cut is an extraction artifact, never content.
    """
    if not text or ("://" not in text and "10." not in text and "http" not in text):
        return text
    lines = text.split("\n")
    out = [lines[0]]
    for line in lines[1:]:
        head = _url_head(out[-1])
        # A bare DOI that is its line's only token, under a line that is only a
        # number, is a table cell above the next cell, not a DOI cut at the line
        # end (10.1037/a0028601 / 277 / 2 became "10.1037/a00286012772" in a Word
        # table of meta-analyses, lakens2017 selection-plan preregistration).
        # A cut DOI in a reference sits after its reference text, or carries its
        # resolver ("https://doi.org/..."), so it is not refused here.
        if (head is not None and out[-1].strip().lstrip(_URL_OPENERS).lower() == head
                and line.strip().isdigit()
                and _URL_BARE_DOI_RE.match(head)):
            out.append(line)
            continue
        if head is not None and _url_continues(head, line):
            out[-1] = out[-1].rstrip(" \t") + line
        else:
            out.append(line)
    return "\n".join(out)


_NUMBERED_HEADING_ORPHAN_RE = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,2}){0,3}\.?)\s*$")

# A candidate TARGET line that already carries its own leading number: `6. References`,
# `2.1. Methods`. Gluing an orphan onto one of these produces `3. 6. References`, which no
# section-numbering convention permits.
#
# THIS IS THE SHAPE `_rejoin_split_numbered_headings` ITSELF EMITS (`f"{num} {heading}"`,
# and `num` always ends with a dot), so refusing it is what makes the rule's own output
# ineligible as its own input -- idempotency by construction rather than by a fixed-point
# loop. The dot is REQUIRED rather than optional precisely so this stays as narrow as the
# rule's own output: a guard should refuse as few legitimate rejoins as it can.
_NUMBERED_HEADING_ALREADY_NUMBERED_RE = re.compile(r"^\d{1,2}(?:\.\d{1,2}){0,3}\.\s+\S")


def _rejoin_split_numbered_headings(text: str) -> str:
    """B5 / G5c-2 (2026-05-22): rejoin a numbered section heading whose
    leading ``N.N.`` number got linearised onto its own line by pdftotext.

    Pattern (jdm_m.2022.2: 5 cases):
        ``2.1.``           <- bare number, no body content
        (blank line(s))
        ``Methods``        <- canonical section keyword

    pdftotext column-linearisation can split ``2.1. Methods`` onto two
    lines. The section partitioner then drops the orphan ``2.1.`` line
    (it's not a recognised heading on its own) and the ``Methods`` line
    is correctly promoted, but the numeric prefix is permanently lost
    from the heading text.

    Conservative: a candidate orphan is rejoined ONLY when the next
    non-blank line lies within 3 lines, is ≤80 chars, and maps to a
    canonical SectionLabel via ``lookup_canonical_label``. Prose words
    that happen to capitalise (``Although``, ``However``) never resolve
    to a canonical label so they are safe.

    No-op when the next line is itself another orphan number, when the next
    line ALREADY CARRIES ITS OWN LEADING NUMBER, when the orphan is at end of
    text, or when the heading doesn't resolve.

    IDEMPOTENT BY CONSTRUCTION since 2026-09-08. This rule emits
    ``f"{num} {heading}"``, and until that date its own output was eligible as
    its own input: `6. References` is not a BARE orphan, so the stacked-orphan
    guard did not see it, and ``lookup_canonical_label`` strips a single leading
    number, so it still resolved and still qualified as a target. A stray `3.`
    above it was then glued on, producing `3. 6. References` — which resolves to
    ``None``, so the section partitioner loses the heading entirely. Pinned by
    tests/test_g5c2_must_not_stack_two_heading_numbers.py, watched RED first.
    """
    # Lazy import avoids the normalize → sections → normalize import cycle
    # (sections/__init__.py imports normalize_text from this module).
    from .sections.taxonomy import lookup_canonical_label

    lines = text.split("\n")
    out: list[str] = []
    n = len(lines)
    i = 0
    while i < n:
        m = _NUMBERED_HEADING_ORPHAN_RE.match(lines[i])
        if m:
            # Find next non-blank line within a 3-line lookahead.
            j = i + 1
            blanks: list[int] = []
            while j < n and not lines[j].strip():
                blanks.append(j)
                j += 1
            if (
                j < n
                and j - i <= 3
                and 1 <= len(lines[j].strip()) <= 80
                # Don't consume two stacked orphans — the second might be
                # the real heading number for a SUBSEQUENT line.
                and not _NUMBERED_HEADING_ORPHAN_RE.match(lines[j])
                # Don't glue a number onto a heading that ALREADY HAS ONE.
                # (2026-09-08.) The guard above only sees a BARE stacked orphan
                # (`^N.$`), so it could never see a line THIS RULE had itself
                # just produced. `lookup_canonical_label` strips a single leading
                # number, so `6. References` still resolves and still qualified as
                # a target -- and a stray `3.` above it was then glued on, giving
                # `3. 6. References`. That is not merely a wrong prefix: the
                # combined form resolves to None, so the section partitioner LOSES
                # the heading. Measured 2026-09-08, this single shape was the
                # entire remaining content of the corpus idempotency gate --
                # `efendic_2022_affect`, `am_sociol_rev_4`, `nat_comms_3` and
                # `bmc_med_4`, `steps_changed == ['G5c2_split_numbered_heading_
                # rejoin']` in every case, with digit counts IDENTICAL across all
                # four. A digit-delta check could never have found it: look at
                # WHAT moved, not how much.
                and not _NUMBERED_HEADING_ALREADY_NUMBERED_RE.match(lines[j].strip())
                and lookup_canonical_label(lines[j].strip()) is not None
            ):
                num = m.group(1)
                # Ensure trailing dot so the combined form is the
                # conventional ``N.N. Heading`` shape.
                if not num.endswith("."):
                    num = num + "."
                # Three lines are consumed here — the orphan number, the blanks
                # between, and the heading — and `.strip()` drops a form feed on
                # any of them. A split numbered heading is exactly what you get
                # when a section starts at the top of a new page, so this is a
                # likely place for one. Emit the boundary BEFORE the rejoined
                # heading, which is where it stood.
                for _c in [lines[i], *(lines[b] for b in blanks), lines[j]]:
                    keep_page_break(_c, out)
                out.append(f"{num} {lines[j].strip()}")
                # Skip the blanks between and the consumed heading line.
                i = j + 1
                continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)


def _fix_hyphenated_line_breaks(text: str) -> str:
    """H1: join lines split mid-word at a hyphen by pdftotext column wrap.

    Conservative: always keeps the hyphen, only removes the newline. Both
    real compounds (``Meta-\\nProcesses`` → ``Meta-Processes``) and line-wrap
    artifacts (``socio-\\neconomic`` → ``socio-economic``) end up as valid
    hyphenated forms.

    Skips ``<table>`` blocks, fenced code, markdown headings, hyphens after
    non-alpha characters (date ranges), and continuation lines starting with
    non-alpha (markers, brackets).
    """
    lines = text.split("\n")
    in_table = False
    in_fence = False
    i = 0
    while i < len(lines):
        line = lines[i]
        ls = line.strip()
        if ls.startswith("```"):
            in_fence = not in_fence
            i += 1
            continue
        if not in_fence:
            if "<table" in ls:
                in_table = True
            if "</table>" in ls:
                in_table = False
                i += 1
                continue
        if in_fence or in_table:
            i += 1
            continue
        if ls.startswith("#"):
            i += 1
            continue
        if (
            i + 1 < len(lines)
            and len(line) >= 3
            and line.endswith("-")
            and line[-2].isalpha()
        ):
            next_line = lines[i + 1]
            ns = next_line.strip()
            if ns and ns[0].isalpha():
                lines[i] = line + ns
                del lines[i + 1]
                continue
        i += 1
    return "\n".join(lines)


# ── document-level numeric locale (decision D5, v2.4.128) ───────────────
#
# `N = 1,234` is 1234 in an English paper and 1.234 in a German one, and the two
# conventions are MUTUALLY EXCLUSIVE within one article — so one unambiguous
# token anywhere in a document settles how every ambiguous token in it should be
# read. That is a document-level fact, and docpluck is the only layer that still
# holds it.
#
# WHY WE PUBLISH IT: our own normalization INVERTS this evidence. Measured on a
# real document, before and after `academic`:
#
#     RAW       ->  decisive_eu   (6 European markers, 0 US)
#     DELIVERED ->  decisive_us   (0 European, 6 US)      the verdict FLIPS
#
# Academic normalization turns every `d = 0,80` into `d = 0.80`, so the
# delivered text looks decisively US *by construction*. A consumer running this
# same inference on our output — which is exactly what effectcheck's
# `infer_numeric_locale` does — cannot recover the fact. It is not merely
# inconvenient to recompute downstream; it is impossible. So we compute it while
# the evidence exists and hand it over.
#
# The marker patterns are ported from effectcheck's implementation, whose
# exclusions are themselves already debugged. Three details are load-bearing:
#
#   * markers are OPERATOR-GUARDED. A bare `0,1` also matches coded variables,
#     version numbers, ratios and lists (it misfires on 5 of 10 realistic
#     strings).
#   * `\d,\d{1,2}` is NOT evidence. Tight CI separators (`[0.57,0.73]`) produced
#     a false CONFLICT on a real article whose six "European" signals were all
#     CI commas.
#   * a PLAIN space is EXCLUDED from the full-notation separator class, which
#     admits only `.`, U+00A0, U+202F and `'`. In English journals a space
#     between digit groups separates two numbers far more often than it groups
#     one, and `403,669 107,081` was read as a single European number and
#     flipped a whole document. Codex's 2026-08-13 review flagged this class as
#     admitting a plain space; checked against the source, it does not, and the
#     finding was REFUTED — it was the review DOCUMENT that had transcribed the
#     no-break spaces as ordinary ones. Spelled with explicit escapes below so
#     the distinction can never again be lost to a copy-paste.
_LOCALE_OP = r"[=<>≤≥]\s*"
_LOCALE_GROUP_SEP = "[.  ']"

_LOCALE_EUROPEAN_MARKERS = {
    "F1_full_notation": r"\d" + _LOCALE_GROUP_SEP + r"\d{3},\d",
    "E2_leading_comma": _LOCALE_OP + r",\d{2,}",
    "E3_zero_comma": _LOCALE_OP + r"0,\d",
    # E4 carries its bracket guard IN THE PATTERN as of v2.4.129. It used to
    # live in `infer_numeric_locale`'s body, which recorded an
    # `E4_bracketed_excluded` count — and when that function was deleted the
    # guard went with it, silently, leaving the raw marker voting European on
    # an ML tensor shape `(70,64472)` again. A guard that lives in the CALLER
    # is lost the moment the caller changes; a guard in the pattern cannot be.
    # (Reproduced 2026-08-14 by the very test written to pin this vocabulary.)
    "E4_four_decimals": r"(?<![(\[])\b\d{1,3},\d{4,}",
    "E5_sci_notation": r"\d,\d+[eE][-+]?\d",
}
_LOCALE_US_MARKERS = {
    "F2_full_notation": r"\d,\d{3}\.\d",
    "U2_leading_dot": _LOCALE_OP + r"\.\d{2,}",
    "U3_zero_dot": _LOCALE_OP + r"0\.\d",
    "U4_two_groups": r"\d,\d{3},\d{3}",
}

# E4 fires on machine-learning TENSOR SHAPES: `(70,64472)` is a matrix
# dimension, not a four-decimal European value. This produced the ONLY
# "conflict" verdict in a 101-paper corpus scan, on an IEEE paper that is
# plainly US-convention — i.e. the single disagreement in the whole measurement
# was an artifact of this one pattern. A bracket-delimited pair is never a
# decimal, so bracketed E4 hits are excluded from the evidence count.
# Publishing a WRONG locale is worse than publishing none, because a field
# creates confidence a missing field does not.
_LOCALE_E4_BRACKETED = re.compile(r"[(\[]\s*\d+,\d{4,}\s*[)\]]")

# Below this, a verdict is reportable but must not GATE any text change. One
# marker in a long document is a fact about one token, not about the document;
# `us=0, eu=1` yields `decisive_eu` on a single possibly-spurious hit.
# ── The locale MARKER VOCABULARY is retained; the VERDICT is not ──────────
#
# v2.4.129 DELETED the document-level numeric-locale feature: `NumericLocale`,
# `infer_numeric_locale()`, `LOCALE_MIN_GATING_CONFIDENCE`, `is_gating`, and
# `NormalizationReport.numeric_locale`. The tables above survive it deliberately.
#
# WHY THE VERDICT WENT (user directive 2026-08-14). docpluck's scope is English
# papers in **US** numeric convention. We do not know how to handle European
# numbers, and we no longer pretend to: they pass through unconverted. A
# document-level verdict was the wrong shape for that world, and it was worse
# than useless — it was CONFIDENTLY WRONG on the one real case ever found:
#
#     10.1177/0956797620935584 Table S2 — ~130 comma-decimal cells in an
#     English paper — scored verdict='decisive_us', european_markers=0,
#     us_markers=61, confidence=1.0.
#
# Every European marker here is OPERATOR-GATED (`_LOCALE_OP`), and a flattened
# table cell has no operator, so the instrument cannot see the exact place
# European decimals actually appear. The measurement that justified the feature
# — "396 English articles -> 0 European-locale" — therefore described the
# INSTRUMENT, not the corpus. It also gated nothing: `is_gating` had zero
# non-test call sites for its whole life.
#
# WHY THE TABLES STAYED — and this is a DELIBERATE, DOCUMENTED exception to the
# "no dead code" rule, not an oversight:
#
#   1. They carry hard-won false-positive resistance. Each exclusion below was
#      paid for by a real corpus regression — ML tensor shapes, bracket-delimited
#      pairs, CI commas, and the plain-space case that read `403,669 107,081` as
#      one European number and flipped a whole document. An independent reviewer's
#      throwaway detector, written fresh on 2026-08-14, immediately reproduced the
#      RGB-triple false positive these guards already solve.
#   2. They are the intended vocabulary for the **local-window** locale guard —
#      "does THIS table use comma decimals?" — which is the identified remedy for
#      A3a's 1000x error class. Deleting and rebuilding them later means
#      rediscovering the same bugs.
#
# **They are NOT WIRED and must not be wired to a document-level verdict again.**
# Anything built on them is line- or table-scoped. Pinned by
# `tests/test_numeric_locale_markers.py`, which exists so this vocabulary is
# tested rather than merely retained.


@dataclass
class NormalizationReport:
    level: str
    version: str = NORMALIZATION_VERSION
    steps_applied: list[str] = field(default_factory=list)
    steps_changed: list[str] = field(default_factory=list)
    # CHARACTER-LENGTH DELTA per metric, ACCUMULATED across every step that
    # writes the key -- not an event count, and it never was. Three rules write
    # `dropped_minus_signs_recovered` (W0g, W0q, W0h) and three write
    # `minus_signs_recovered`; until v1.9.59 this was a plain assignment, so when
    # two of them fired on one document only the last one's delta survived.
    # effectcheck publishes it to users as `upstream_sign_rewrites` and had to
    # document it as a LOWER BOUND. Filed by ESCImate 2026-08-21 §4, verified by
    # reading this source rather than inferred from behaviour.
    changes_made: dict[str, int] = field(default_factory=dict)
    # The per-RULE breakdown the same filing asked for second. It also closes the
    # other half of that defect: a length-NEUTRAL change (a glyph substitution
    # such as `2` -> `-`, which is precisely what the minus-recovery rules do)
    # has a delta of zero and therefore never reached `changes_made` at all. A
    # step appears here whenever it changed the text, with its own delta -- zero
    # included, because "this rule rewrote your document" is the fact the
    # consumer needs and a zero delta does not make it untrue.
    changes_made_by_step: dict[str, int] = field(default_factory=dict)
    footnote_spans: tuple[tuple[int, int], ...] = ()  # pre-strip char offsets
    # v2.4.83: the captured footnote strings, parallel to footnote_spans
    # (footnote_texts[i] == raw_text[footnote_spans[i][0]:footnote_spans[i][1]]).
    # A first-class surface so consumers don't have to slice char offsets or
    # parse the \n\f\f\n appendix out of the body. Empty when F0 doesn't run
    # (no layout) or no footnotes were detected.
    footnote_texts: tuple[str, ...] = ()
    page_offsets: tuple[int, ...] = ()                 # post-strip body page offsets
    # C0 control characters STILL PRESENT in the returned text, i.e. the ones
    # `_strip_furniture_controls` deliberately did NOT remove because they are
    # corrupted CONTENT glyphs rather than furniture -- `Schri\x02macher`
    # ("Schrittmacher"), `No\x04allsanitat` ("Notfall…"), `A\x03 -B\x03 helices`.
    # Counted rather than deleted, and counted rather than left silent: a known
    # limitation written down without a measurement is an unpaid debt, not a
    # disclosure. 49 such characters live in 16 of the 30 held-out PMC papers
    # (2026-08-21); recovering them is W0-family work, not this step's job.
    residual_control_chars: int = 0
    # §A R4 / B6 (NORMALIZATION_VERSION 1.9.23, 2026-05-23): 1-indexed page
    # numbers where pdftotext's two-column reading-order serialisation
    # appears to have interleaved between columns. Surfaced as a signal for
    # downstream consumers (a follow-up cycle will re-extract these pages
    # via a column-aware path; this cycle lands the detector + flag).
    column_interleave_pages: tuple[int, ...] = ()
    # Fallback paths that fired during THIS normalization — `{}` when nothing
    # unusual happened.
    #
    # **This field exists because the previous release's telemetry fix stopped
    # one layer short.** v2.4.133 made `record_fallback` reach a consumer
    # through `StructuredResult["fallbacks"]` — but `normalize_text` runs AFTER
    # `extract_pdf_structured` has returned, so every event recorded HERE fell
    # outside that window and stayed write-only. That included
    # `w0h_ambiguous_pairing_refused` / `w0m_ambiguous_pairing_refused`, the
    # counters the same release added to make W0h/W0m's new REFUSAL mode
    # observable: the refusal was the whole point of the Risk-A fix, and it
    # shipped with no witness. A repair that declines to fire and tells nobody
    # is indistinguishable from a document that never needed it.
    fallbacks: dict[str, int] = field(default_factory=dict)
    # The same events with the specific instance that fired them — for a refusal,
    # the coefficient the layout proved but the text could not place.
    fallback_details: dict[str, dict[str, int]] = field(default_factory=dict)

    def _track(self, step_code: str, before: str, after: str, metric_name: str,
               *, count: int | None = None):
        """Record that ``step_code`` ran, and what it did to ``metric_name``.

        ``count`` — NEVER INVENTED. When a call site can state how many times
        its rule actually fired, it passes that number and it is what reaches
        ``changes_made``. When it cannot, ``changes_made`` keeps the character
        delta it has always held, under a key whose name says otherwise. There
        is deliberately no third option where ``_track`` guesses: a default of
        "one firing per rule" was written, measured, and WITHDRAWN, because on
        the paper the sign-recovery family was built for it turns 3 real
        rewrites into 1 while every contract test stays green.

        The character delta is not a count, and where it LOOKS like one that is
        a coincidence of whitespace. For the sign-recovery family the delta is
        the WHITESPACE NORMALISATION, which equals the number of minus signs
        re-attached only when there is exactly one stray space per bound.
        Measured on `recover_dropped_minus_ci_upper_in_text`:

            [- 0.58, - 0.18]     delta 2   signs 2   <- agrees
            [- 0.58 , - 0.18]    delta 3   signs 2   <- a space before the comma
            [- 0.58,   - 0.18]   delta 4   signs 2   <- extra spaces after it

        All three brackets on 10.1016/j.jesp.2021.104154 are the FIRST shape, so
        that document's published 6 was RIGHT -- by luck, not by contract. This
        is precisely the risk ESCImate's 2026-08-22 notice named: exactness
        "rests on a property of the RULES, not of the metric", and it asked for
        an explicit `count=` so the guarantee is stated. It now is.

        THE UNIT IS MINUS SIGNS ATTACHED TO A NUMERAL, uniform across W0g / W0q
        / W0h -- not rule firings, because one W0q firing repairs one bracket
        and can attach two signs. A per-firing count was drafted and reports 3
        on that same paper, which is the mirror error and just as wrong.
        Reproduce: tests/test_changes_made_is_an_exact_count.py.

        ``changes_made_by_step`` deliberately stays a character delta on every
        step — it is documented as one, it includes length-neutral rewrites at
        zero, and no consumer reads it as an occurrence count.
        """
        # ``steps_applied`` records every step that ran (kept for backward
        # compatibility with tests and diagnostics that want to see the full
        # pipeline order). ``steps_changed`` records only steps that actually
        # modified the text — this is the field diagnostics should prefer
        # when they want to know what the pipeline *did* on a given input.
        # See MetaESCI request D7.2.
        self.steps_applied.append(step_code)
        if before != after:
            self.steps_changed.append(step_code)
            diff = abs(len(before) - len(after))
            # ACCUMULATE. A plain assignment lost every earlier rule that wrote
            # the same key -- see the field comment on `changes_made`.
            #
            # A WIRED count is authoritative even at zero delta: the glyph
            # substitutions this metric exists for (`2` -> `-`) are exactly the
            # length-neutral ones the `if diff:` guard used to drop to nothing.
            if count is not None:
                if count:
                    self.changes_made[metric_name] = (
                        self.changes_made.get(metric_name, 0) + count
                    )
            elif diff:
                self.changes_made[metric_name] = self.changes_made.get(metric_name, 0) + diff
            # Recorded even at diff == 0: a length-neutral substitution is still
            # a rewrite of the consumer's document.
            self.changes_made_by_step[step_code] = (
                self.changes_made_by_step.get(step_code, 0) + diff
            )
            # One step deleting most of a document is never silent: T0 once
            # emptied whole Word files (10.1037/amp0001385 preregistrations,
            # ESCImate 2026-11-16) with no event. Every strip step passes here,
            # so the check covers the class, not only T0.
            if (len(before) >= _MOST_TEXT_MIN_CHARS
                    and len(after) < _MOST_TEXT_KEEP_SHARE * len(before)):
                record_fallback(
                    "normalization_step_removed_most_text",
                    detail=f"{step_code}:{len(before)}->{len(after)}",
                )

    def to_dict(self) -> dict:
        """JSON-ready view of the whole report, field-for-field.

        Derived from ``asdict`` rather than a hand-written key list on
        purpose. The hand-written version silently dropped
        ``column_interleave_pages`` — a populated field
        (:func:`_detect_column_interleave_pages`) that ``extract_columns``
        documents as the canonical source of the column-interleave signal — so
        every consumer reading the serialized report saw a complete-looking
        object with that signal missing. See ``batch.ExtractionReport.to_dict``
        for the same defect in its sibling class, fixed in the same release
        (v2.4.126).

        Tuple fields are converted to lists so the Python-side shape matches
        what a JSON round-trip produces.
        """
        d = asdict(self)
        d["footnote_spans"] = [list(s) for s in self.footnote_spans]
        d["footnote_texts"] = list(self.footnote_texts)
        d["page_offsets"] = list(self.page_offsets)
        d["column_interleave_pages"] = list(self.column_interleave_pages)
        return d


# v2.4.38 (NORMALIZATION_VERSION 1.9.4): recover U+2212 minus signs that
# pdftotext maps to the digit '2' on certain fonts (e.g. efendic_2022 — every
# confidence interval reads "[20.92, 20.30]" for "[−0.92, −0.30]", every
# "r = 2.74" for "r = −.74"). Two self-gating, context-safe signatures:
#   Rule 1 — a bracketed numeric pair "[A, B]" DESCENDING as written (A > B,
#   impossible for a CI / range) that becomes a valid ASCENDING interval once
#   the leading '2' of a decimal-bearing bound is read as '−'. Integer-only
#   brackets (citation lists like "[25, 3]") never convert.
#   Rule 2 — "r = 2.<digits>": a Pearson r cannot exceed 1, so any
#   "r = 2.something" is a corrupted "r = −.something".
# An ascending CI or a plausible correlation is never touched.
_BRACKET_PAIR_RE = re.compile(r"\[\s*(-?\d*\.?\d+)\s*,\s*(-?\d*\.?\d+)\s*\]")
_CORRUPT_R_RE = re.compile(r"(\br\s*(?:\(\s*\d+\s*\)\s*)?=\s*)2(\.\d+)")


def recover_corrupted_minus_signs(text: str) -> str:
    """W0b: recover pdftotext '2'-for-U+2212 minus-sign corruption."""
    if not text:
        return text

    def _conv(tok: str) -> str:
        # A '2'-prefixed decimal token reads as a negative: 20.92 -> -0.92.
        if tok.startswith("2") and "." in tok:
            return "-" + tok[1:]
        return tok

    def _fix_bracket(m: "re.Match[str]") -> str:
        a_str, b_str = m.group(1), m.group(2)
        try:
            a, b = float(a_str), float(b_str)
        except ValueError:
            return m.group(0)
        if a <= b:
            return m.group(0)  # ascending — genuine interval, leave it
        a2_str, b2_str = _conv(a_str), _conv(b_str)
        if a2_str == a_str and b2_str == b_str:
            return m.group(0)  # nothing convertible (e.g. integer bracket)
        try:
            if float(a2_str) <= float(b2_str):
                return f"[{a2_str}, {b2_str}]"
        except ValueError:
            pass
        return m.group(0)

    # WHICH brackets THIS call actually repaired. Passed downstream so the
    # estimate-column recovery cannot treat a bound it just manufactured as
    # independent proof of corruption — register O10.
    repaired: set[str] = set()

    def _fix_bracket_tracking(m: "re.Match[str]") -> str:
        out = _fix_bracket(m)
        if out != m.group(0):
            repaired.add(out.strip())
        return out

    t = _BRACKET_PAIR_RE.sub(_fix_bracket_tracking, text)
    t = _CORRUPT_R_RE.sub(r"\1-\2", t)
    t = _recover_estimate_column_via_ci_column(t, repaired_brackets=repaired)
    return t


# W0b-est (v2.4.119): a raw_text table fallback linearizes each COLUMN as its
# own run of lines — estimates, then SEs, then CIs, then p-values — so an
# estimate and its CI are separated by the whole SE run. W0d's CI-pairing
# proximity window cannot span that gap, so in efendic Table 3 the CI column
# recovers (`[-1.58, -1.10]`) while the estimate column keeps its corruption
# (`21.34`, truly `-1.34`). This was invisible before v2.4.119 because the
# caption-tail walk was dropping these leading rows entirely.
#
# The pairing is POSITIONAL and only fires on the unambiguous signature: a run
# of bare numeric estimate lines and a later run of CI lines of the SAME
# length, where the CI run is already recovered-negative (proof this table
# carries the `2`-for-minus corruption). Estimate i is then checked against
# CI i: it is rewritten only when the corrupt reading (`2X.XX` → `-X.XX`) lands
# INSIDE that CI while the literal reading does not — the same containment
# invariant W0d uses, just resolved by column index instead of proximity.
_BARE_NUM_LINE_RE = re.compile(r"^\s*(-?\d+\.\d+)\s*$")


def _recover_estimate_column_via_ci_column(
    text: str, *, repaired_brackets: "set[str] | None" = None
) -> str:
    """Recover a `2`-for-minus ESTIMATE column by pairing it positionally with
    its already-recovered CI column. See the block comment above.

    ``repaired_brackets`` are the bracket strings the CALLER just rewrote in this
    same pass, and **this argument is what stops the evidence being circular**
    (register O10). The ``recovered_negative`` gate below is meant to establish
    *"this table demonstrably carries the 2-for-minus corruption"*, and it was
    computed as ``lo < 0 or hi < 0`` — which is true of most psychology tables,
    and, worse, was true of the very bounds ``recover_corrupted_minus_signs`` had
    manufactured one line earlier. A rewrite became its own proof.

    The gate now fires only on a bracket THIS pass actually repaired, which is
    the only bound carrying real evidence of the corruption. Passing ``None``
    keeps the old self-proving behaviour and exists solely for tests that call
    this helper directly; production always passes the set.
    """
    if "[" not in text:
        return text
    lines = text.split("\n")
    n = len(lines)

    def _runs(pred) -> list[tuple[int, int]]:
        out, i = [], 0
        while i < n:
            if not pred(lines[i]):
                i += 1
                continue
            j = i
            while j < n and pred(lines[j]):
                j += 1
            out.append((i, j))
            i = j
        return out

    num_runs = [r for r in _runs(lambda s: bool(_BARE_NUM_LINE_RE.match(s))) if r[1] - r[0] >= 3]
    ci_runs = [r for r in _runs(lambda s: bool(_CI_LINE_RE.match(s))) if r[1] - r[0] >= 3]
    if not num_runs or not ci_runs:
        return text

    for ci_start, ci_end in ci_runs:
        length = ci_end - ci_start
        cis: list[tuple[float, float]] = []
        recovered_negative = False
        for k in range(ci_start, ci_end):
            m = _CI_LINE_RE.match(lines[k])
            assert m is not None
            lo, hi = float(m.group(1)), float(m.group(2))
            if lo < 0 or hi < 0:
                if repaired_brackets is None:
                    recovered_negative = True
                elif any(b in lines[k] for b in repaired_brackets):
                    recovered_negative = True
            cis.append((min(lo, hi), max(lo, hi)))
        if not recovered_negative:
            continue
        # Find the numeric run holding the estimate column. pdftotext emits no
        # blank line between adjacent numeric columns, so the estimate and SE
        # columns arrive as ONE run of k*length lines (efendic Table 3: 18
        # lines = 9 estimates + 9 SEs). Accept a run that is an exact multiple
        # of the CI-run length and take its FIRST block: in a stats table the
        # estimate column precedes SE/df/etc., and the CI describes the
        # estimate. The containment test below still gates every rewrite, so a
        # mis-split simply recovers nothing.
        cand = [
            r for r in num_runs
            if r[1] <= ci_start and (r[1] - r[0]) % length == 0
        ]
        if not cand:
            continue
        est_start = cand[-1][0]
        for idx in range(length):
            k = est_start + idx
            m = _BARE_NUM_LINE_RE.match(lines[k])
            assert m is not None
            tok = m.group(1)
            mm = _CORRUPT_NEG_BOUND_RE.match(tok)
            if not mm:
                continue
            frac = mm.group(1)
            fixed = "-" + ("0" + frac if frac.startswith(".") else frac)
            lo, hi = cis[idx]
            try:
                literal_in = lo <= float(tok) <= hi
                fixed_in = lo <= float(fixed) <= hi
            except ValueError:
                continue
            if fixed_in and not literal_in:
                lines[k] = lines[k].replace(tok, fixed)
    return "\n".join(lines)


# Shared shapes for the column-structure minus recoveries (W0b-est).
_CI_LINE_RE = re.compile(r"^\s*\[\s*(-?\d+\.\d+)\s*,\s*(-?\d+\.\d+)\s*\]\s*$")
# The corrupt shape: `2` glued to a single-digit-integer decimal (20.09 -> -0.09).
_CORRUPT_NEG_BOUND_RE = re.compile(r"^2(\d?\.\d+)$")

# v2.4.39 (NORMALIZATION_VERSION 1.9.5): recover the '<' comparison operator
# that pdftotext maps to a backslash '\' on certain fonts (e.g. efendic_2022 —
# every "p < .001" reads "p \ .001", every table p-value cell "<.001" reads
# "\.001", the legacy Wiley DOI "13:1<1::AID-…" reads "13:1\1::AID-…"). A
# literal backslash never legitimately occurs glued to a numeral in extracted
# academic-PDF text — '\' is not a prose character and the renderer adds no
# markdown escapes — so a backslash immediately followed (optional single
# space) by a digit or a '.'-prefixed decimal is unambiguously a corrupted
# '<'. The space, if any, is preserved so "p \ .05" -> "p < .05".
_CORRUPT_LT_RE = re.compile(r"\\(\s?)(?=\.?\d)")


def recover_corrupted_lt_operator(text: str) -> str:
    """W0c: recover pdftotext '<'-as-backslash glyph corruption."""
    if not text or "\\" not in text:
        return text
    return _CORRUPT_LT_RE.sub(r"<\1", text)


# ── W0o: '<'-as-'b' glyph corruption (v2.4.130, 2026-08-14) ─────────────────
#
# RASTER-VERIFIED, and it is OURS. `10.1016/j.jesp.2016.11.001` page 4 PRINTS
# `p < 0.001` in `BFDKFC+AdvTT94c8263f.I` — the same broken-ToUnicode AdvTT
# family behind W0n's Dong case — and pdftotext yields `p b 0.001`. The page is
# correct and our extraction is not, so this is docpluck's to fix under the ONE
# EXCEPTION to the separation-of-duties directive: a defect our own pipeline
# introduced, where the source is intact underneath.
#
# WHY IT WAS NOT FIXED BEFORE. The 2026-08-14 handoff recorded "that one is
# ours (`W0c` owns it) and stays." **That is false.** `recover_corrupted_lt_operator`
# above recovers `<`-as-BACKSLASH only; nothing anywhere handled `<`-as-`b`. The
# claim was copied forward unverified and read as settled — L-027 in miniature.
#
# WHY THE SIGNATURE IS THE OPERATOR SLOT, not "a `b` near a number". Unlike a
# backslash — which never legitimately touches a numeral in extracted academic
# text — **`b` is a real statistical symbol**, the unstandardized regression
# coefficient. The SAME paper carries 17 legitimate uses (`b = 2.73`,
# `b = -3.26`, `b = 4.98`). So the discriminator is structural: a statistic
# ALWAYS has an operator between its symbol and its value, and `b` is NEVER an
# operator. A bare `b` sitting in that slot therefore cannot be a coefficient —
# a coefficient would carry its own `=`.
#
# MEASURED before shipping (`tools/diag/b_for_lt_scan.py`):
#     31 hits in 10.1016/j.jesp.2016.11.001 — every one a real `p < 0.001`
#      0 hits across the 26-paper baseline corpus       (no false positives)
#     17 legitimate `b` uses in the affected paper       (all untouched)
# Note the affected paper is NOT in the baseline corpus, so "0 in 26" describes
# the absence of FALSE POSITIVES, never the absence of the shape — a denominator
# that excludes the known case cannot speak to prevalence.
#
# RE-MEASURED 2026-08-15 on a proper denominator — 200 papers sampled from the
# 9,825-PDF article repository — and the rule is FAR more load-bearing than the
# single-paper justification suggested:
#
#     181 firing sites across 21 of 200 papers  (10.5% of the sample)
#     every one of them an Elsevier/JESP paper (10.1016/j.jesp.*)
#
# This is not a one-paper quirk; it is a SYSTEMATIC failure of one publisher's
# font pipeline. Sample sites, each sitting immediately after a completed test
# statistic, so the reading is unambiguous:
#
#     t(76) = - 2.01, p b .05          F(1.74,134.13) = 59.24, p b .001
#     Wald = 19.17, p b .001           means differ at p b .05.
#
# In the SAME sentences `B = - .30` and `beta = .25` extract correctly, so only
# the `<` glyph is affected. Verified by RASTERIZING two independent papers:
# `10.1016/j.jesp.2016.11.001` p4 and `10.1016/j.jesp.2015.09.003` p3 both PRINT
# `p < .001`. Fonts on both are the AdvTT family (`AdvTT94c8263f.I`).
#
# A rule justified from ONE document turning up in 10% of a random sample is a
# reminder that the single-paper standard establishes the SHAPE IS REAL; it says
# nothing about prevalence. Measure the denominator separately.
#
# CONSUMER IMPACT: 31 published p-values that no `p\s*<` regex could match, in
# one paper. Silent coverage loss, not a visible corruption.
#
# Only `<` is recovered. `>` is not attempted: no corpus evidence shows which
# glyph that font maps `>` to, and inventing one would be the hypothetical this
# project forbids.
_STAT_SYMBOL_FOR_B = r"(?:[pPtFrRzZdgQ]|chi2|eta2|BF|OR|RR|HR|SE|SD|CI|F\([^)]*\))"
_CORRUPT_LT_AS_B_RE = re.compile(
    r"(\b" + _STAT_SYMBOL_FOR_B + r"\s)b(\s(?=[-+]?\.?\d))"
)


def recover_lt_as_b_operator(text: str) -> str:
    """W0o: recover the '<' operator that some AdvTT fonts extract as 'b'.

    `p b 0.001` -> `p < 0.001`. Fires only when the `b` occupies a statistic's
    OPERATOR SLOT, which a coefficient `b` never does.
    """
    if not text or " b " not in text:
        return text
    return _CORRUPT_LT_AS_B_RE.sub(r"\1<\2", text)


# v2.4.103 (NORMALIZATION_VERSION 1.9.38): recover the '×' MULTIPLICATION SIGN
# that pdftotext/pdfminer map to the digit '3' on certain fonts (e.g.
# efendic_2022 — every interaction-term predictor name reads "Direction 3
# manipulated attribute" for "Direction × manipulated attribute", "PMA 3
# direction" for "PMA × direction", across all four regression tables). Same
# broken-ToUnicode font family as the '2'-for-minus (W0b/W0d) and '<'-as-
# backslash (W0c) corruptions on this PDF (AdvPS… subset fonts, `pdffonts`
# uni:no).
#
# UNLIKE the minus/'<' recoveries, a bare '3' between two words is AMBIGUOUS in
# free prose — "Table 3 summarizes", "see Figure 3 and", "osf.io/pg3ae" all
# contain a genuine '3' flanked by letters. So this recovery is SCOPED TO TABLE
# CELLS ONLY (wired into cell_cleaning._html_escape, never normalize_text or the
# whole-markdown render post-process). A Camelot table PREDICTOR cell that reads
# "Direction 3 manipulated attribute" is unambiguously the interaction term
# "Direction × manipulated attribute" — a table predictor cell never contains a
# sentence-boundary or a URL. The signature: a '3' (with optional single spaces)
# flanked on BOTH sides by an alphabetic character, inside a cell that is
# predominantly a label/predictor name (carries a ≥3-letter word), AND not
# immediately preceded by a reference/enumeration word (Study/Model/Wave/Phase/
# Item/Table/Figure/Panel/Step/Level/Sample/Experiment) which would make "… 3 …"
# a genuine ordinal. A corpus scan of 12 non-efendic papers found ZERO table
# cells matching this signature that were not corrupted interaction terms.
# A line-break separator that a wrapped interaction term may carry between its
# operands: the cell-merge placeholder (``\x00…\x00``, e.g. ``\x00BR\x00``), a
# literal ``<br>``, or a newline. A 3-way interaction "A × B × C" can wrap as
# "A 3 B<br>3 C", so the '3' after the break is still a corrupted '×'.
_TIMES_BREAK = r"(?:\x00[^\x00]*\x00|<br\s*/?>|\n)"
# The corrupted '×': a '3' flanked on each side by an alphabetic char, with
# whitespace OR a wrap-break on AT LEAST ONE immediate side. The whitespace/break
# requirement is what separates an interaction operator ("Direction 3 manipulated",
# "PMA 3direction") from a GLUED alphanumeric label that legitimately contains a 3
# — hypothesis labels "H3a"/"H3b", model codes "M3", "x3y" — which are fully glued
# with no separating space and must never be touched. Two alternatives: break/space
# BEFORE the 3, or break/space AFTER it.
_TIMES_GLYPH_RE = re.compile(
    r"(?<=[A-Za-z])(" + _TIMES_BREAK + r"?[ \t]+|" + _TIMES_BREAK + r")3([ \t]*)(?=[A-Za-z])"
    r"|"
    r"(?<=[A-Za-z])([ \t]*)3(" + _TIMES_BREAK + r"?[ \t]+)(?=[A-Za-z])"
)
# Words that make a following "3" a genuine ordinal/reference, not a corrupted ×.
_TIMES_REFERENCE_WORD_RE = re.compile(
    r"\b(?:Study|Studies|Model|Models|Wave|Phase|Item|Items|Table|Tables|Figure|"
    r"Figures|Fig|Panel|Step|Steps|Level|Sample|Samples|Experiment|Experiments|"
    r"Section|Appendix|Chapter|Part|Day|Time|Trial|Trials|Version|Group|Grade|"
    r"Cluster|Factor|Class|Type|Site|Cohort|Session|Block|Set|Round|Question|"
    r"Condition|Column|Row|Line|Page|Wave)\s*$",
    re.IGNORECASE,
)
# RANGE grammar (v2.4.122). A '3' that is a bound of a range is a real number,
# never an interaction operator: "scores ranged from 3 to 15", "aged from 3 to
# 12 years". The pre-existing reference-word list above cannot catch this — it
# enumerates NOUNS ("Model 3"), while a range is a GRAMMATICAL FRAME around the
# digit: a `from`/`between` opener before it and a `to`/`and` closer after it.
# Keying on the frame (not on a word list) is what makes this general: it holds
# for any range in any table note, in any publisher's papers.
#
# Found 2026-08-04 by the cycle-1 canary audit: chan_feldman's Table-2 note
# "Avoidance behaviour scores ranged from 3 to 15" rendered as "from × to 15" —
# the library DELETED a published scale bound. `from` sat where a predictor name
# would, and `to` after it, so W0i's letter-space-3-space-letter signature
# matched exactly.
_TIMES_RANGE_OPENER_RE = re.compile(r"\b(?:from|between)\s*$", re.IGNORECASE)
_TIMES_RANGE_CLOSER_RE = re.compile(r"^\s*(?:to|and|through|until)\b", re.IGNORECASE)


def _times_is_range_bound(before: str, after: str) -> bool:
    """True when the '3' sits inside range grammar (``from 3 to``/``between 3 and``).

    Requires BOTH halves of the frame. A lone `to` after the digit is not enough
    ("Attitude 3 to risk" would be a wrapped predictor), and a lone `from` is
    not enough either — only the complete construction is unambiguous.
    """
    return bool(_TIMES_RANGE_OPENER_RE.search(before) and _TIMES_RANGE_CLOSER_RE.match(after))


def recover_times_interaction_glyph(cell: str) -> str:
    """W0i: recover pdftotext '×'-as-'3' glyph corruption in a TABLE CELL.

    Operates on a single Camelot table-cell string. A '3' flanked by letters on
    both sides — inside a predictor/label cell, not preceded by a reference word
    — is a corrupted interaction '×'. NOT safe for free prose; call only from the
    table-cell pipeline (cell_cleaning._html_escape). See the module comment at
    ``_TIMES_GLYPH_RE`` for the full signature and why this is table-scoped.
    """
    if not cell or "3" not in cell:
        return cell
    # Only fire in a cell that carries a variable/predictor name (a ≥3-letter
    # alphabetic word). A purely-numeric stat cell ("0.34", "1.23") never has a
    # letter on both sides of a 3, but this also skips a short-code cell early.
    if not re.search(r"[A-Za-z]{3,}", cell):
        return cell

    def _sub(m: "re.Match[str]") -> str:
        # Guard: a reference/enumeration word immediately before the 3 makes it a
        # genuine ordinal ("Model 3 predictor" stays; the ordinal is not an ×).
        before = cell[: m.start()]
        if _TIMES_REFERENCE_WORD_RE.search(before):
            return m.group(0)
        # Guard: a range bound is a real number ("ranged from 3 to 15"), not an
        # interaction operator. The match spans the separators around the digit,
        # so the text after it starts at m.end().
        if _times_is_range_bound(before, cell[m.end():]):
            return m.group(0)
        # Two regex alternatives (break/space before the 3, or after it); each
        # captures its own (left, right) whitespace groups. Preserve whatever the
        # source had, defaulting the empty side to a single space so an
        # interaction term reads "A × B" regardless of how it wrapped/glued.
        if m.group(1) is not None:  # first alternative (separator before)
            left, right = m.group(1), m.group(2)
        else:  # second alternative (separator after)
            left, right = m.group(3), m.group(4)
        left = left if left else " "
        right = right if right else " "
        return f"{left}×{right}"

    return _TIMES_GLYPH_RE.sub(_sub, cell)


# ── W0k: '×'-as-'3' in body PROSE / flattened caption ──────────────────────
# (NORMALIZATION_VERSION 1.9.41, 2026-07-04). W0i recovers the '×'-as-'3' glyph
# in TABLE CELLS only — it is deliberately NOT prose-safe ("Table 3 summarizes",
# "osf.io/pg3ae", "3 studies"). But efendic_2022_affect carries the SAME glyph in
# its BODY PROSE and in a flattened italic table-caption run of interaction terms,
# which the table-cell scope never sees:
#   "the three-way interaction (Direction 3 Manipulated Attribute 3 CMA)"
#   "*… Direction 3 manipulated attribute PMA 3direction PMA 3 manipulated …*"
# The '3' is the single most dangerous glyph to touch in prose (a genuine ordinal
# / count), so W0k fires ONLY under a MUCH tighter signature than W0i (ALL hold):
#   1. the line mentions "interaction" OR carries ≥2 `Word 3 Word` candidate pairs
#      (an interaction-term run);
#   2. the '3' is NOT preceded by a reference/enumeration word
#      (Table/Model/Study/Figure/Wave/Step/Time/Level/…) — a genuine ordinal;
#   3. the right flank is NOT a plural COUNT noun ("3 studies"/"3 groups"/
#      "3 conditions" — `_TIMES_COUNT_NOUNS`);
#   4. at least ONE flank is Title-Case or an all-caps ACRONYM — a predictor name
#      (Direction, Manipulated Attribute, CMA, PMA). "ran 3 studies" / "and 3
#      groups" have all-lowercase flanks and are rejected.
# FP-validated 2026-07-04: a 12-case adversarial battery (incl. "We ran 3 studies
# with 3 conditions each", "interaction between age and 3 groups", "Table 3
# summarizes", "Study 3", "osf.io/pg3ae") changes nothing; a wide render scan is
# run before ship (the maier `H3a`→`H × a` near-miss is why). Wired into channel 1
# (normalize_text) AND channel 3 (render post-process), like W0j.
_TIMES_PROSE_PAIR_RE = re.compile(
    r"(?<![\w.])([A-Za-z]{2,})(\s*)3(\s*)([A-Za-z]{2,})(?![\w.])"
)
_TIMES_REFERENCE_WORDS = (
    "table", "model", "study", "studies", "figure", "fig", "wave", "step",
    "steps", "level", "time", "phase", "experiment", "section", "note", "item",
    "day", "week", "year", "sample", "panel", "appendix", "footnote", "chapter",
    "part", "round", "trial", "block", "session", "cluster", "factor",
    "hypothesis", "question", "grade", "class", "group", "cohort", "version",
    "column", "row", "equation", "hypotheses", "day", "phase", "wave",
)
_TIMES_REFERENCE_WORDS_SET = frozenset(_TIMES_REFERENCE_WORDS)
_TIMES_REFERENCE_WORD_PROSE_RE = re.compile(
    r"\b(?:" + "|".join(_TIMES_REFERENCE_WORDS) + r")\s*$",
    re.IGNORECASE,
)
_TIMES_COUNT_NOUNS = frozenset({
    "studies", "study", "groups", "group", "conditions", "condition", "items",
    "item", "trials", "trial", "levels", "level", "waves", "wave", "factors",
    "factor", "participants", "measures", "measure", "samples", "sample",
    "tasks", "task", "sessions", "session", "blocks", "block", "times",
    "categories", "types", "type", "phases", "phase", "steps", "step",
    "models", "questions", "scales", "domains", "dimensions", "subgroups",
    "waves", "cohorts", "columns", "rows", "sites", "countries", "raters",
})


def _times_flank_is_predictor(word: str) -> bool:
    bare = re.sub(r"^[\(\[\{]+|[\)\]\},:;.]+$", "", word)
    return bool(bare) and bare[0].isalpha() and bare[0].isupper()


def recover_times_interaction_glyph_in_prose(text: str) -> str:
    """W0k: recover '×'-as-'3' glyph corruption in body-prose / flattened-caption
    interaction terms that the TABLE-CELL-scoped W0i cannot reach. Tight
    signature (see the block comment above) — the `3` is the most dangerous glyph
    to touch in prose, so ALL of interaction-context + non-reference + non-count +
    ≥1-predictor-flank must hold."""
    if not text or "3" not in text:
        return text
    out = []
    for line in text.split("\n"):
        cands = list(_TIMES_PROSE_PAIR_RE.finditer(line))
        # A SINGLE pair qualifies when BOTH flanks are predictor names (Title-Case/
        # acronym) — a very strong interaction signal ("… Direction 3 Manipulated
        # Attribute" caption tail). Otherwise require "interaction" OR ≥2 pairs.
        _both_pred_single = (
            len(cands) == 1
            and _times_flank_is_predictor(cands[0].group(1))
            and _times_flank_is_predictor(cands[0].group(4))
        )
        if not cands or (
            "interaction" not in line.lower()
            and len(cands) < 2
            and not _both_pred_single
        ):
            out.append(line)
            continue

        def _sub(m: "re.Match[str]", *, allow_lc: bool) -> str:
            before = line[: m.start()]
            left, right = m.group(1), m.group(4)
            # Reference-word ordinal guard: the `3` is a genuine ordinal when a
            # reference word precedes it — either as the LEFT FLANK itself
            # ("Model 3", "Study 3", "Wave 3") or immediately before the flank
            # ("see Model 3"). Both are checked (the left-flank check is the one
            # that was missing — "Model 3 Relationship" wrongly recovered).
            if left.lower() in _TIMES_REFERENCE_WORDS_SET:
                return m.group(0)
            if _TIMES_REFERENCE_WORD_PROSE_RE.search(before):
                return m.group(0)
            if right.lower().rstrip(".,;:)") in _TIMES_COUNT_NOUNS:
                return m.group(0)
            # A predictor flank (Title-Case / acronym) is required — UNLESS this
            # line already resolved a `×` between predictor words (a confirmed
            # interaction-term RUN, e.g. a flattened caption "Direction ×
            # manipulated attribute PMA × direction PMA × direction 3
            # manipulated…"), in which case a remaining lowercase-lowercase pair
            # in the SAME run is also an interaction term. The count-noun guard
            # above still blocks a genuine "… in 3 studies" in such a line.
            if not (allow_lc or _times_flank_is_predictor(left) or _times_flank_is_predictor(right)):
                return m.group(0)
            left_sp = m.group(2) if m.group(2) else " "
            right_sp = m.group(3) if m.group(3) else " "
            return f"{left}{left_sp}×{right_sp}{right}"

        # Pass 1 strict (≥1 predictor flank). If it resolved a `×`, the line is a
        # confirmed interaction-term run — Pass 2 relaxes the predictor-flank rule
        # for remaining lowercase-lowercase pairs (count guard still applies).
        line2 = _TIMES_PROSE_PAIR_RE.sub(lambda m: _sub(m, allow_lc=False), line)
        if "×" in line2 and "×" not in line:
            line2 = _TIMES_PROSE_PAIR_RE.sub(lambda m: _sub(m, allow_lc=True), line2)
        out.append(line2)
    return "\n".join(out)


# ── W0l: the two '×'-as-'3' prose SHAPES W0k's single-line word-pair regex ────
# cannot reach (NORMALIZATION_VERSION 1.9.43, 2026-07-04). Same broken-ToUnicode
# AdvPS… font as W0i/W0k (the `×` glyph decodes as `3`). Both were the residual
# efendic_2022_affect findings left open after v2.4.112 (W0k), documented in
# an internal findings doc (2026-07-03).
#
#   A · FACTORIAL DESIGN NOTATION — `<digit> (…) 3 <digit> (…) [3 <digit> (…)]`
#       "2 (Between-subject factor--Direction: …) 3 2 (Between-subject factor--
#        Manipulated Attribute: …) 3 3 (Within-subject factor--…) mixed-subject
#        design"  ->  each `) 3 <digit> (` boundary's `3` is a corrupted `×`
#        (the trailing digit is the real factor SIZE, e.g. `× 2`, `× 3`).
#       W0k's `Word 3 Word` regex needs LETTER flanks; here the `3` sits between
#       a `)` and a `<digit> (`, so W0k never sees it. The `3`-as-`×` here is the
#       single most dangerous prose glyph (a genuine paren-flanked count), so it
#       fires ONLY when the boundary is tied to a genuine factor parenthetical —
#       EITHER (a) an immediately-adjacent parenthetical names a factor type
#       (between-/within-/mixed-subjects, repeated-measures), OR (b) BOTH sides
#       are factor-SIZE parens (a bare digit right before the `(`: `2 (`, `3 (` —
#       never `f(x)`, `(range 1)`, `(from level 3)`) AND the chain is closed
#       immediately by a `factorial|…-subjects|design` tail. A generic
#       `(min 1) 3 2 (max 5)` / a formula `f(x) 3 2 (y)` / `(from level 3) 3 2
#       (see note)` is left ALONE (neither branch matches).
#
#   B · LINE-WRAPPED INTERACTION TERM — a physical line ending `<Pred> 3` whose
#       NEXT line begins with a predictor word, inside an interaction context:
#       "the three-way interaction (Direction 3\nManipulated Attribute × CMA)"
#        ->  "… (Direction × Manipulated Attribute × CMA)".
#       The line wrap splits the `<Pred> × <Pred>` pair across two physical lines,
#       so W0k's per-line regex can't pair them. Fires ONLY when: the tail flank
#       is Title-Case, the next line's head flank is Title-Case, "interaction" is
#       in the two-line window, and the head is not a plural count noun.
#
# FP-validated 2026-07-04 (tmp/proto_times_residuals.py): a 16-case battery — a
# range recode `(min 1) 3 2 (max 5)`, a formula `f(x) 3 2 (y)`, `(from level 3)
# 3 2 (see note)`, `Scores (bin 1) 3 5 (bin 9) … design later`, `Model 3\n…`,
# `we ran 3\nstudies`, `interaction between condition and 3\ngroups`, an
# already-correct `2 (Sex) × 2 (Cond)` (idempotency) — changes NOTHING, while
# both efendic shapes recover fully. A wide corpus render scan runs before ship.
# Wired into channel 1 (normalize_text) AND channel 3 (render post-process),
# like W0j/W0k (glyph-fixes-need-all-three-text-channels).
_TIMES_FACTOR_KW_RE = re.compile(
    r"between[- ]?subjects?|within[- ]?subjects?|mixed[- ]?subjects?|"
    r"between[- ]?groups?|within[- ]?groups?|repeated[- ]?measures",
    re.IGNORECASE,
)
_TIMES_DESIGN_BOUNDARY_RE = re.compile(r"\)\s*3\s+\d\s*\(")
_TIMES_DIGIT_PAREN_OPEN_RE = re.compile(r"(?<![\w.])\d\s*\($")
_TIMES_DESIGN_TAIL_RE = re.compile(
    r"^\s*(?:mixed[- ]?subjects?|between[- ]?subjects?|within[- ]?subjects?|"
    r"factorial|repeated[- ]?measures)?\s*(?:factorial\s+)?design\b",
    re.IGNORECASE,
)
_TIMES_WRAP_TAIL_RE = re.compile(r"(?<![\w.])([A-Z][A-Za-z]+)(\s*)3\s*$")
_TIMES_WRAP_HEAD_RE = re.compile(r"^\s*([A-Za-z]{2,})")


def _times_paren_span_before(s: str, close_idx: int) -> str:
    """Text of the parenthetical whose ')' is at close_idx (scan back to the
    matching '('; factor descriptions carry no nested parens)."""
    depth = 0
    for k in range(close_idx, -1, -1):
        if s[k] == ")":
            depth += 1
        elif s[k] == "(":
            depth -= 1
            if depth == 0:
                return s[k: close_idx + 1]
    return ""


def _times_paren_span_after(s: str, open_idx: int) -> str:
    """Text of the parenthetical whose '(' is at open_idx."""
    depth = 0
    for k in range(open_idx, len(s)):
        if s[k] == "(":
            depth += 1
        elif s[k] == ")":
            depth -= 1
            if depth == 0:
                return s[open_idx: k + 1]
    return ""


def recover_times_design_notation(text: str) -> str:
    """W0l-A: recover '×'-as-'3' in factorial-design notation `<digit>(…) 3
    <digit>(…)`. See the block comment above for the two firing branches (an
    adjacent factor-type parenthetical, or a factor-size chain closed by a
    design tail). Matches paragraph-wise on a newline-flattened copy so a factor
    parenthetical that wraps physical lines is one span (newline→space is 1:1,
    so char offsets remap directly)."""
    if "3" not in text or ")" not in text:
        return text
    paras = re.split(r"(\n\s*\n)", text)
    out = []
    for chunk in paras:
        if "3" not in chunk or ")" not in chunk:
            out.append(chunk)
            continue
        flat = chunk.replace("\n", " ")
        flip: list[int] = []
        for m in _TIMES_DESIGN_BOUNDARY_RE.finditer(flat):
            three_off = flat.find("3", m.start(), m.end())
            close_idx = flat.rfind(")", m.start(), three_off)
            open_idx = flat.find("(", three_off, m.end())
            left_paren = _times_paren_span_before(flat, close_idx) if close_idx >= 0 else ""
            right_paren = _times_paren_span_after(flat, open_idx) if open_idx >= 0 else ""
            fire = bool(
                _TIMES_FACTOR_KW_RE.search(left_paren)
                or _TIMES_FACTOR_KW_RE.search(right_paren)
            )
            if not fire and left_paren and right_paren:
                lp_start = flat.rfind(left_paren, 0, close_idx + 1)
                rp_end = open_idx + len(right_paren)
                left_is_size = bool(_TIMES_DIGIT_PAREN_OPEN_RE.search(flat[: lp_start + 1]))
                right_is_size = bool(re.search(r"(?<![\w.])\d\s*$", flat[:open_idx]))
                tail_ok = bool(_TIMES_DESIGN_TAIL_RE.match(flat[rp_end:]))
                fire = left_is_size and right_is_size and tail_ok
            if fire:
                flip.append(three_off)
        if not flip:
            out.append(chunk)
            continue
        chars = list(chunk)  # offsets identical to flat (newline→space 1:1)
        for off in flip:
            if off < len(chars) and chars[off] == "3":
                chars[off] = "×"
        out.append("".join(chars))
    return "".join(out)


def _times_wrap_head_is_count(head: str) -> bool:
    return head.lower().rstrip(".,;:)") in _TIMES_COUNT_NOUNS


def recover_times_wrapped_interaction(text: str) -> str:
    """W0l-B: recover '×'-as-'3' in a line-wrapped interaction term — a physical
    line ending `<PredWord> 3` whose next non-empty line begins with a predictor
    word, inside an "interaction" context. Joins the trailing `3` → `×`. See the
    block comment above for the guards."""
    if "3" not in text:
        return text
    lines = text.split("\n")
    for i in range(len(lines) - 1):
        m_tail = _TIMES_WRAP_TAIL_RE.search(lines[i])
        if not m_tail:
            continue
        j = i + 1
        while j < len(lines) and not lines[j].strip():
            j += 1
        if j >= len(lines):
            continue
        m_head = _TIMES_WRAP_HEAD_RE.match(lines[j])
        if not m_head:
            continue
        left, head = m_tail.group(1), m_head.group(1)
        if not (_times_flank_is_predictor(left) and _times_flank_is_predictor(head)):
            continue
        # Reference-word ordinal guard (same as W0k's _sub): a tail like
        # "FIGURE 3" / "Table 3" / "Model 3" is a genuine ordinal — a figure /
        # table / model NUMBER — not a corrupted interaction `×`, even when the
        # next line starts Title-Case and "interaction" is in the window (a
        # figure/table caption routinely reads "Table 3\nMain-effects and
        # interactions"). Reject when the tail flank is a reference word.
        if left.lower() in _TIMES_REFERENCE_WORDS_SET:
            continue
        if "interaction" not in (lines[i] + " " + lines[j]).lower():
            continue
        if _times_wrap_head_is_count(head):
            continue
        sp = m_tail.group(2) if m_tail.group(2) else " "
        lines[i] = lines[i][: m_tail.start()] + f"{left}{sp}×"
    return "\n".join(lines)


# W0n WAS HERE AND IS DELETED (v2.4.130, 2026-08-14).
#
# It restored a dropped decimal point in a p-value significance threshold
# (`p < 05` -> `p < .05`), on the theory that a DOTLESS leading-zero-free
# threshold after a p-comparator "is provably corrupt" because APA writes
# `.05`.
#
# THE PREMISE WAS FALSE, and the disproof is the strongest single result of the
# 2026-08-14 audit: **the same text shape has OPPOSITE OWNERS in two real
# English papers.** Both verdicts reached by RASTERIZING the page — never by
# asking an extractor, because "pdftotext cannot see it" is not "it is not
# there".
#
#   10.1016/j.jesp.2009.12.011 p3   PRINTS  `t(87) = 2.01, p < 05`   NO DOT
#       The AUTHOR dropped the period. 6 of the 7 `p <` sites on that page
#       carry the dot; the `<`-to-digit advance is 2.00pt where a dotted site
#       on the same page measures 3.90pt; there is NO rect/curve/line object
#       in the gap, so no vector-painted dot; the page is natively typeset
#       with no images. W0n was LAUNDERING a published typo.
#
#   10.1177/0956797613482946 p6     PRINTS  `F(2, 93) = 5.69, p < .05`  DOT
#       Ours: page 6 is a SCAN with an OCR text layer in base-14 fonts, and
#       the same pass renders `F(2, 93)` as `K2, 93)` and Greek eta-squared-p
#       as `^p'`. The dot was lost by our extraction.
#
# A LAYOUT GATE TO SEPARATE THEM WAS BUILT AND REFUTED. Calibrated on
# advance-width ratio (0.51 dotless vs 0.99 dotted) it looked decisive, and it
# is worthless: Dong's char boxes come from an OCR ENGINE rather than the
# typesetter, so the gate manufactures its own evidence for exactly the case it
# exists to catch. It is broken independently by justified-text stretch, by
# mixed styles on one page, by pages with no healthy site to calibrate against,
# and by the fact that pdfplumber's `x0`/`x1` are glyph BOUNDING BOXES rather
# than advances.
#
# So the ambiguity is irreducible from the text, and irreducible from the
# layout. **Under irreducible ambiguity the default is PASS-THROUGH**, because
# pass-through is reversible for the consumer and a repair is not: the source
# token stays intact and the consumer can still decide, which it could not once
# we had already rewritten it. Directive 2026-08-13 — docpluck extracts and
# normalizes what is PRINTED; flagging a suspected author error is ESCImate's
# and Scimeto's role, because they have the UI and the mandate for it.
#
# STATED CONSEQUENCE, not hidden: where the dot really was ours to restore
# (Dong), the consumer now receives `p < 05` and must decide for itself. That
# is a coverage change, it was measured before the decision, and it was
# accepted by the owner of every consumer on 2026-08-14.
#
# Pinned by tests/test_p_threshold_decimal_real_pdf.py, re-fixtured rather than
# deleted so both papers keep carrying their evidence.
# See docs/SCOPE.md and LESSONS.md L-031 trap 1.

# v2.4.40 (NORMALIZATION_VERSION 1.9.6): recover standalone '2'-for-U+2212
# minus corruption on point-estimate tokens/cells that the bracket-pair rule
# (recover_corrupted_minus_signs) cannot reach because they carry no bracket
# of their own. The discriminator is a structural invariant of statistics,
# not a heuristic: a point estimate ALWAYS lies inside its own reported
# confidence interval. So when a token reads "2X.XX" and the SAME record (a
# table row <tr>…</tr>, or a single text line) carries a CI bracket [lo, hi]
# such that the de-corrupted value -X.XX falls inside [lo, hi] while the
# literal 2X.XX falls outside, the token is unambiguously a corrupted
# negative. A genuine literal 2X.XX is never "recovered": that would require
# a stats record whose estimate sits outside the CI it is paired with — which
# does not occur. efendic_2022 Tables 2-5 every negative B-coefficient cell +
# the Mposterior mediation estimates are recovered this way; the bracketed
# CIs themselves are already handled upstream by recover_corrupted_minus_signs.
_CI_PAIR_BRACKET_RE = re.compile(r"\[\s*(-?\d*\.?\d+)\s*,\s*(-?\d*\.?\d+)\s*\]")
# A corrupted negative point estimate: a leading '2' (the mis-mapped minus)
# glued to a small decimal of the form D.DD — one integer digit, then the
# fraction. Not preceded by a digit/dot (so we never match inside 120.26),
# AND not preceded by a literal minus (so we never re-recover an already-
# recovered `-2.68`, which would yield `--.68`). Cycle 10 (v2.4.62) — the
# missing `-` in the lookbehind was the cause of `normalize_text` non-
# idempotence on ip-feldman 2025 (the value first recovers correctly as
# `-2.68`, then pass 2 re-fires and corrupts it to `--.68`).
# ── the shared "this token is ALREADY signed" guard (v2.4.128) ───────────
#
# Three sibling W0 patterns each need to refuse a token that already carries a
# sign, and each had written the guard out separately:
#
#     _CORRUPT_NEG_TOKEN_RE   (?<![\d.\-])     hyphen-minus only
#     _PROSE_CODING_NEG_RE    (?<![\d.\-−])    hyphen-minus + U+2212
#     _BARE_POS_TOKEN_RE      (?<![\d.\-])     hyphen-minus only
#
# One guard, three spellings, written at three different times — and the drift
# was a WRONG NUMBER in the production path, not a tidiness issue:
#
#     'B = <U+2212>20.09, 95% CI [-0.21, 0.04]'  ->  'B = --0.09, ...'
#
# W0d runs at the `recover_minus_via_ci_pairing` call below, and S5 does not
# fold U+2212 to ASCII until much later in `normalize_text`, so W0d sees the raw
# glyph. The estimate's minus sailed past a hyphen-only guard and the recovery
# signed the number a SECOND time. `--0.09` is not merely wrong, it is
# unparseable by every consumer. The comment above records that the ASCII case
# already caused exactly this (`-2.68` -> `--.68`, a non-idempotence bug in
# v2.4.62); the fix then covered the one dash form in front of us.
#
# The set is the dash forms scientific typography actually uses AS A SIGN.
# U+2014 EM DASH is deliberately absent: it is sentence punctuation, never a
# numeric sign, so a digit run after one is a candidate like any other. That is
# a decision with a reason rather than an omission.
_SIGNED_DASHES = "\\-\u2010\u2011\u2012\u2013\u2212\ufe63\uff0d"
_ALREADY_SIGNED = rf"(?<![\d.{_SIGNED_DASHES}])"

# ...AND THE SIGN MAY BE DETACHED. `_ALREADY_SIGNED` is a ONE-CHARACTER
# lookbehind, so it refuses `-0.38` and accepts `- 0.38`, where the character
# before the token is a space. On a detached sign W0g therefore read a
# bare-positive estimate, proved it negative from the CI, and emitted
# `d = - -0.38` — a double-signed effect size no paper printed.
#
# The comment above records that `-2.68 -> --.68` already happened once
# (v2.4.62) and that "the fix then covered the one dash form in front of us".
# It covered the ATTACHED form; this is the DETACHED one, and pdftotext produces
# it routinely on the fonts that motivated these rules at all — confirmed on
# `10.1016/j.jesp.2021.104154` p13, whose printed `d = −0.38, 95% CI
# [−0.58, −0.18]` arrives with every minus separated from its digit.
#
# A function rather than a wider lookbehind because Python requires fixed-width
# lookbehinds, and the gap is an unbounded whitespace run (it can be a line
# wrap). Applied at the decision point, where the whole preceding text is in
# hand.
_TRAILING_SIGN_RE = re.compile(rf"[{_SIGNED_DASHES}]\s*$")


def _already_carries_a_sign(text_before: str) -> bool:
    """True when the token starting at the end of ``text_before`` is already
    signed — including a sign DETACHED from it by spaces or a line break."""
    return bool(_TRAILING_SIGN_RE.search(text_before))

_CORRUPT_NEG_TOKEN_RE = re.compile(_ALREADY_SIGNED + r"2(\d?\.\d+)\b")
_TABLE_ROW_RE = re.compile(r"<tr\b.*?</tr>", re.DOTALL | re.IGNORECASE)


# Cycle 11 (v2.4.63) / 12 (v2.4.64) — proximity gate for the CI-pairing recovery.
#
# In stat reporting a BARE bracket `[lo, hi]` attaches to the IMMEDIATELY-
# preceding point estimate; a LABELED bracket `CI = [lo, hi]` or
# `95% CI [lo, hi]` can attach to ANY earlier point estimate on the same
# row (the SD/SE/df-pair tokens in between are descriptive of the same
# estimate). The cycle 11 proximity gate treated both as needing strict
# adjacency, which broke efendic's body-line recovery
#   `Mposterior = 20.54, SD=0.04, CI = [-0.61, -0.47]`
# where `, SD=` falsely tripped the "new stat label" sentence-break check.
#
# Cycle 12 fix: discriminate LABELED vs BARE brackets.
#   - LABELED bracket (`CI =`/`95% CI`/`CI:` immediately precedes `[`):
#     pairs with any candidate token in its record (the old wide rule).
#   - BARE bracket: pairs ONLY with candidates within 30 chars + no
#     sentence break (period/semicolon + space — NOT comma + new label,
#     because stat-row labels are comma-separated by convention).
#
# This keeps the majumder fix (bare bracket far from `2.01`) AND
# preserves efendic-style labeled CIs that pair across SD/SE annotations.
_CI_PAIR_MAX_GAP = 30
# Bare-bracket sentence break: only period/semicolon + space.  A comma is
# NOT a break because stat rows are comma-separated.  The majumder false-
# positive is now caught by the per-bracket proximity check (the bare
# bracket sits ~50 chars after `2.01` — beyond _CI_PAIR_MAX_GAP).
_SENTENCE_BREAK_RE = re.compile(r"[.;]\s")
# A bracket is "labeled" when prefixed by `CI`, `95 % CI`, or similar
# directly before the opening `[`. Allow optional whitespace and an `=` /
# `:` between the label and the bracket.
_CI_LABEL_PREFIX_RE = re.compile(r"(?:\bCI|\b\d+\s*%\s*CI)\s*[=:]?\s*$", re.IGNORECASE)
# Cycle 13 (v2.4.65) — even a LABELED CI cannot reach back ACROSS an
# independent-test-statistic label. The discriminator: between the
# candidate token and the labeled bracket, allow ONLY variance-family
# labels (SD, SE, M, Mdn, Var, CI, 95% CI itself, %), reject anything
# that introduces a NEW estimate (t, F, p, d, g, η, χ, r, R², β, OR, RR,
# HR, B, Z, Q).
#
# Why: `Mposterior = 20.54, SD=0.04, CI = [-0.61, -0.47]` (efendic) has
# only SD between the candidate and the CI — same estimate, paired OK.
# `M = 5.37, SD = 2.01, t(1827) = 1.83, p tukey = .067, d = 0.09, 95% CI
# [-0.006, 0.18]` (majumder) has t, p, d — three independent estimates —
# between `2.01` and the CI; the CI is for `d`, not `2.01`. Reject.
_INDEPENDENT_STAT_BETWEEN_RE = re.compile(
    r"(?:^|[,;\s])\s*"
    r"(?:t|F|d|g|R|R²|β|γ|B|OR|RR|HR|H|Q|Z|f|n|η|χ|η²|χ²|r|"
    r"p\s+tukey|p\s+holm|p\s+bonf(?:erroni)?|p\s+adj|"
    r"\bp(?:\s*[=<>]))"
    r"\s*[=(\(]",
)


def _recover_minus_in_record(record: str) -> str:
    """Recover '2X.XX' tokens in a single record (a table row or a text line)
    by pairing each with a CI bracket present in the same record."""
    # v2.4.102: an HTML table ROW is column-structured — each statistic sits in
    # its own <td> cell and the CI column pairs with the estimate column of the
    # SAME row by table geometry, not by prose adjacency. Camelot emits each
    # <td> on its own line, so a B-column estimate and its CI cell are separated
    # by the intervening SE cell (`</td>\n <td>-0.06</td>\n <td>`), which pushes
    # the char-gap well past the 30-char BARE-bracket cap (efendic: 37 chars) —
    # the recovery fired in the DISABLE_CAMELOT unstructured-table channel but
    # silently missed every negative B-coefficient in the Camelot HTML-table
    # channel (the production default). Inside a table row we therefore treat a
    # bare bracket with the SAME relaxed proximity as a labeled bracket: pair
    # across intervening cells UNLESS an independent-stat label intervenes
    # (_INDEPENDENT_STAT_BETWEEN_RE still guards it). A prose text line (no <td>)
    # keeps the strict 30-char cap, so the majumder false-positive stays blocked.
    is_html_table_row = "<td" in record or "<th" in record
    # Each entry: (lo, hi, (bs, be), is_labeled). `is_labeled` is True when
    # the bracket is prefixed by `CI`/`95% CI`/etc. — see cycle 12 notes
    # at _CI_LABEL_PREFIX_RE.
    brackets: list[tuple[float, float, tuple[int, int], bool]] = []
    for m in _CI_PAIR_BRACKET_RE.finditer(record):
        try:
            lo, hi = float(m.group(1)), float(m.group(2))
        except ValueError:
            continue
        if lo > hi:
            continue  # not a well-formed interval
        # Look back ≤8 chars for a `CI` / `95 % CI` label.
        bs, be = m.span()
        prefix = record[max(0, bs - 8): bs]
        is_labeled = bool(_CI_LABEL_PREFIX_RE.search(prefix))
        brackets.append((lo, hi, (bs, be), is_labeled))
    if not brackets:
        return record

    def _sub(m: "re.Match[str]") -> str:
        # Never touch a token that lies inside a bracket span (a CI bound).
        for _lo, _hi, (bs, be), _lab in brackets:
            if bs <= m.start() < be:
                return m.group(0)
        # Never sign a value that is ALREADY signed, even when the sign is
        # DETACHED from its digits by whitespace or a line wrap. See
        # `_already_carries_a_sign` — the one-character lookbehind cannot see
        # past the space, and a detached sign is exactly what the fonts these
        # rules exist for produce.
        if _already_carries_a_sign(record[: m.start()]):
            return m.group(0)
        frac = m.group(1)
        try:
            literal = float("2" + frac)
            recovered = float("-" + frac)
        except ValueError:
            return m.group(0)
        # Cycle 12: pick the NEAREST bracket whose pairing rules accept this
        # token. LABELED brackets accept any candidate in the record (legacy
        # wide rule — efendic body line `Mposterior = 20.54, SD=0.04,
        # CI = [-0.61, -0.47]` is the canonical case). BARE brackets only
        # accept the immediately-preceding stat (within 30 chars, no
        # sentence break) — this is what blocks the majumder false-positive
        # `M = 5.37, SD = 2.01, t = ..., d = 0.09 [-1.86, 0.04]`.
        token_end = m.end()
        nearest = None
        nearest_dist = None
        for lo, hi, (bs, be), is_labeled in brackets:
            if bs < token_end:
                continue
            gap = bs - token_end
            intervening = record[token_end:bs]
            # A bracket never pairs back ACROSS an independent test statistic —
            # the CI belongs to the estimate in the cell/token immediately
            # before it, not to an earlier one. This guard applies to EVERY
            # bracket kind. (v2.4.102: previously only labeled brackets ran it,
            # so a bare bracket within 30 chars but separated by another stat —
            # `M = 5.37, SD = 2.01, t(1827)=1.83, d = 0.09 [-1.86, 0.04]`, where
            # the CI is `d`'s — wrongly recovered `SD = 2.01` to `-.01`. The
            # gap check alone missed it because that variant is only 25 chars.)
            if _INDEPENDENT_STAT_BETWEEN_RE.search(intervening):
                continue
            if is_labeled or is_html_table_row:
                # Labeled bracket, OR any bracket inside an HTML table row:
                # relaxed proximity. For a labeled bracket the `CI`/`95% CI`
                # label gates the pairing to the variance-family (SD/SE/M/CI/%)
                # of the SAME estimate; for a table row the column structure
                # does the same job (the estimate column pairs with the CI
                # column of the same row, across the intervening SE cell). The
                # independent-stat guard above already rejects a new estimate.
                pass
            else:
                # Prose bare bracket: keep the strict distance cap on top of the
                # independent-stat guard (belt-and-suspenders for prose).
                if gap > _CI_PAIR_MAX_GAP:
                    continue
                if _SENTENCE_BREAK_RE.search(intervening):
                    continue
            if nearest_dist is None or gap < nearest_dist:
                nearest = (lo, hi)
                nearest_dist = gap
        if nearest is None:
            return m.group(0)
        lo, hi = nearest
        # v2.4.123: a CI whose LOWER bound is >= 0 is an entirely non-negative
        # interval. The containment invariant "the recovered (negative) reading
        # falls inside the CI while the literal does not" is then satisfied only
        # by the degenerate `-.00 ∈ [.00, .09]` case — the flipped value clips
        # the interval's zero edge — which is evidence of a MIS-PAIRING, not of
        # corruption: a genuinely negative estimate cannot have a wholly
        # non-negative CI.
        #
        # maier_2023_collabra Table 9 is the canonical failure. The row is
        # `Target article | 1, 114 | 2.00 | .16 | N/A | .02 | [.00, .09]` — an
        # F-statistic, its p, its partial eta-squared, and the CI OF THE
        # ETA-SQUARED. W0d paired F=2.00 with the eta² CI and rendered
        # **F = -.00**, which is impossible: F is a ratio of sums of squares and
        # is non-negative by construction. Both text channels confirm the source
        # reads 2.00, so the library manufactured the sign.
        #
        # Rejecting the pairing (rather than adding an F-specific rule) is the
        # general form: it keys on the ARITHMETIC of the interval, so it holds
        # for every non-negative statistic that can sit beside a non-negative CI
        # (F, chi-square, R², eta², odds ratios, variance components) without
        # enumerating them — and it cannot disarm a real recovery, because a
        # genuinely negative estimate always has a CI that admits negatives.
        if lo >= 0:
            return m.group(0)
        in_recovered = (lo - 0.005) <= recovered <= (hi + 0.005)
        in_literal = (lo - 0.005) <= literal <= (hi + 0.005)
        if in_recovered and not in_literal:
            return "-" + frac
        return m.group(0)

    return _CORRUPT_NEG_TOKEN_RE.sub(_sub, record)


def recover_minus_via_ci_pairing(text: str) -> str:
    """W0d: recover standalone '2'-for-minus corruption via point-estimate ∈ CI.

    Operates on whole records — a ``<tr>…</tr>`` table row, or a single text
    line — so a corrupted ``2X.XX`` point estimate can be checked against the
    confidence interval reported alongside it. See the module comment above
    ``_CI_PAIR_BRACKET_RE`` for the invariant this relies on.
    """
    if not text or "2" not in text:
        return text
    text = _TABLE_ROW_RE.sub(lambda m: _recover_minus_in_record(m.group(0)), text)
    out = []
    for line in text.split("\n"):
        if "[" in line and "2" in line:
            out.append(_recover_minus_in_record(line))
        else:
            out.append(line)
    return "\n".join(out)


# ── W0j: '2'-for-U+2212 minus in BODY PROSE that carries NO bracket CI ──────
# (NORMALIZATION_VERSION 1.9.40, 2026-07-03). W0b/W0d recover the '2'-for-minus
# glyph when a bracketed CI is present to pair against (or inside a <tr>). Two
# PROSE shapes carry the same corruption with NO bracket, so they slip every
# existing recovery — found on efendic_2022_affect by an independent canary
# audit (the A1/A2 table-cell fixes had left the body-prose channel corrupt;
# `glyph-fixes-need-all-three-text-channels`):
#
#   A · contrast-coding note:
#       "direction: 20.5 = low, + 0.5 = high"  ->  "-0.5 = low, +0.5 = high"
#     A ±k contrast code always names BOTH signs. The "+ 0.5 = <word>" twin on
#     the SAME line is the disambiguator: a "2X.X = <word>" whose |X.X| twin is
#     also present as "+ X.X = <word>" is the NEGATIVE arm, i.e. the leading 2 is
#     a corrupted minus. Without the +twin the token is left ALONE (a bare
#     "20.5 = ..." could be a genuine value).
#
#   B · change/difference M-statistic:
#       "Mchange = 20.14"  ->  "Mchange = -0.14"
#     This CANNOT key on magnitude — a corrupted "-0.14" and a genuine mean age
#     "20.14" have identical digits. The ONLY safe disambiguator is the
#     SUBSCRIPT: a change / difference / posterior-effect statistic is small and
#     legitimately negative; a bare M / Mage is a raw mean (~20 for age) and must
#     NEVER be flipped. So B fires ONLY when the M carries a difference-type
#     subscript (change/diff/difference/posterior/delta/gain/shift).
#
# FP-validated 2026-07-03: a 6-case adversarial battery (incl. "mean age of
# M = 20.14 years", "20.5% women", ordinary "1 = control, 2 = treatment",
# "M = 2.84") changes NOTHING; a 20-paper rendered-corpus scan fires ONLY on
# efendic (the target). Wired into channel 1 (normalize_text) AND channel 3
# (render_pdf_to_markdown post-process) per the 3-channel glyph discipline.
_PROSE_CODING_NEG_RE = re.compile(
    _ALREADY_SIGNED + r"2(\d\.\d+)(\s*=\s*)([A-Za-z])"
)
_PROSE_CODING_TWIN_RE = re.compile(r"\+\s*(\d\.\d+)\s*=\s*[A-Za-z]")
_PROSE_MSTAT_CHANGE_RE = re.compile(
    r"(\bM(?:change|diff|difference|posterior|delta|gain|shift)\s*=\s*)2(\d\.\d+)",
    re.IGNORECASE,
)


def recover_prose_two_for_minus(text: str) -> str:
    """W0j: recover '2'-for-U+2212 minus in body-prose contrast-coding notes and
    change/difference M-statistics that carry no bracket CI to pair against.

    See the block comment above for the two structural signatures and the
    disambiguators (the ``+ X.X = <word>`` contrast twin for the coding note; the
    difference-type subscript for the M-statistic). Both are line-local and tight
    enough that a 6-case FP battery + 20-paper corpus scan showed zero false
    positives — only the efendic target changed.
    """
    if not text or "2" not in text:
        return text
    out = []
    for line in text.split("\n"):
        # Signature A: only when a "+ X.X = <word>" contrast twin is on the line.
        twins = {m.group(1) for m in _PROSE_CODING_TWIN_RE.finditer(line)}
        if twins:
            def _repl_a(m: "re.Match[str]") -> str:
                # Same detached-sign guard as W0d/W0g. `- 20.5 = low` is already
                # signed; signing it again emits `- -0.5`.
                if _already_carries_a_sign(line[: m.start()]):
                    return m.group(0)
                if m.group(1) in twins:
                    return "-" + m.group(1) + m.group(2) + m.group(3)
                return m.group(0)
            line = _PROSE_CODING_NEG_RE.sub(_repl_a, line)
        # Signature B: difference-type M-statistic.
        #
        # EVIDENCE CLASS: **INFERENTIAL** — the ruling register O8 asked for, and
        # it is recorded here rather than only in a doc, because a ruling that
        # lives in prose is a claim about the code and not a property of it.
        #
        # Signature A is inferential too but self-corroborating: the `+ X.X =
        # <word>` twin ON THE SAME LINE is a second token the renderer emitted,
        # and a ±k contrast code always names both arms. B has no such witness.
        # It decides from the variable NAME (`Mchange`), and a name is not
        # something the renderer put on the page — `20.14` is not grammatically
        # impossible in that slot, merely implausible for a difference score.
        # That is exactly the judgement docpluck assigns to consumers, who hold
        # the parsed statistic and a UI to flag it.
        #
        # KEPT, narrowly, and DECLARED. Retiring it moves work onto consumers who
        # have not been told yet, and the owner alone may make that call. What it
        # must not do is fire silently, which is what it did until v2.4.134.
        def _repl_b(m: "re.Match[str]") -> str:
            record_fallback("w0j_mstat_sign_inferred_from_variable_name",
                            detail=m.group(0)[:40])
            return m.group(1) + "-" + m.group(2)

        line = _PROSE_MSTAT_CHANGE_RE.sub(_repl_b, line)
        out.append(line)
    return "\n".join(out)


# §A R5 / B7 (NORMALIZATION_VERSION 1.9.23, 2026-05-23): recover the DROPPED
# minus-sign class — distinct from W0d's '2'-for-U+2212 corruption. Here
# pdftotext emits no glyph at all for the leading U+2212, so a coefficient
# `b = -.022` reaches us as `b = .022`. The sign-flip is silent and breaks
# every downstream statistical interpretation.
#
# The recovery uses the SAME structural invariant W0d uses (a point estimate
# lies inside its own CI), applied differently: the candidate token here is a
# bare positive `.NNN` or `D.NNN` — NOT prefixed by '2'. We can only flip the
# sign when a CI bracket on the same row mathematically REQUIRES it: the
# bracket DOES contain the recovered negative AND DOES NOT contain the literal
# positive. A bracket that contains both (e.g. `[-0.05, 0.10]` paired with
# `0.022`) is ambiguous → no flip. A bracket that contains only the positive
# is also a no-flip (the literal value is consistent).
#
# Conservative gates (mandatory; no general "bare beta might be negative"
# warner — that would fire on thousands of legitimate positive betas):
#   1. Token shape: leading `\.` or `\d\.` decimal (≤2 leading digits) on a
#      word boundary, not already preceded by `-` / digit / dot. Excludes
#      "1.23" / "0.05" / "(1.5%)" etc.
#   2. A CI bracket [lo, hi] exists in the same record AND lo < 0 (we never
#      flip on a strictly-positive bracket — that would be a false-positive
#      on legitimate positive coefficients reported alongside positive CIs).
#   3. The recovered negative falls inside [lo, hi] AND the literal positive
#      falls strictly OUTSIDE [lo, hi] (the same record-internal sign-flip
#      proof W0d relies on).
_BARE_POS_TOKEN_RE = re.compile(_ALREADY_SIGNED + r"(\d?\.\d+)\b")
# A signed-negative numeric value: a real minus (ASCII '-' or U+2212) glued to a
# decimal. Used by the A3 guard below to detect that the point estimate the CI
# belongs to ALREADY sits between the candidate token and the CI — meaning the
# candidate is a later (variance / SE) column that must not be flipped.
_SIGNED_NEG_NUM_RE = re.compile(r"[-−]\d*\.\d+")


# A minus sign ATTACHED to a numeral — the thing the sign-recovery family
# actually produces, and therefore the unit `dropped_minus_signs_recovered`
# counts. ONE CONCEPT, ONE TABLE: W0g, W0q and W0h all count through this, so
# the key cannot mean "signs" from one rule and "firings" from another.
#
# The unit is NOT "times the rule fired". W0q repairs one CI bracket per firing
# and can re-attach TWO minus signs doing it — `[− 0.58, − 0.18]` is one bracket
# and two signs. All three brackets on 10.1016/j.jesp.2021.104154 are of that
# shape, which is why a per-firing count reports 3 there where the truth is 6.
_ATTACHED_MINUS_RE = re.compile(r"[-−](?=[0-9.])")


def _attached_minus_delta(before: str, after: str) -> int:
    """How many minus signs this rewrite attached to a numeral."""
    return len(_ATTACHED_MINUS_RE.findall(after)) - len(_ATTACHED_MINUS_RE.findall(before))


def _recover_dropped_minus_in_record(record: str, _counter: list[int] | None = None) -> str:
    """Recover bare positive decimal tokens whose paired CI bracket proves
    the published value is negative (the minus glyph was dropped pre-emit).

    Conservative: only fires when the CI bracket [lo, hi] has lo < 0 AND the
    recovered -X.XX is inside the bracket AND the literal X.XX is outside.

    ``_counter`` — an optional single-element list owned by the caller;
    ``_counter[0]`` accumulates the number of MINUS SIGNS attached to a numeral,
    the same unit W0q and W0h report (see :func:`_attached_minus_delta`). This
    rule prepends exactly one ``-`` per rewrite, so here signs and firings
    coincide — but the unit is signs, because W0q's do not. Threaded rather
    than returned because this runs inside a ``re.sub`` callback, and defaulted
    to ``None`` so the render and table-cell channels keep the plain ``str``
    contract.
    """
    if "[" not in record:
        return record
    brackets: list[tuple[float, float, tuple[int, int], bool]] = []
    for m in _CI_PAIR_BRACKET_RE.finditer(record):
        try:
            lo, hi = float(m.group(1)), float(m.group(2))
        except ValueError:
            continue
        if lo > hi or lo >= 0:
            # Only intervals that span negative space are safe: a strictly-
            # positive bracket cannot prove a sign-flip without ambiguity.
            continue
        bs, be = m.span()
        prefix = record[max(0, bs - 8): bs]
        is_labeled = bool(_CI_LABEL_PREFIX_RE.search(prefix))
        brackets.append((lo, hi, (bs, be), is_labeled))
    if not brackets:
        return record

    def _sub(m: "re.Match[str]") -> str:
        # Never touch a token that lies inside any bracket span (CI bound).
        for _lo, _hi, (bs, be), _lab in brackets:
            if bs <= m.start() < be:
                return m.group(0)
        # Never sign a value that is ALREADY signed, even when pdftotext left
        # the sign detached from its digits. See `_already_carries_a_sign`.
        if _already_carries_a_sign(record[: m.start()]):
            return m.group(0)
        frac_with_lead = m.group(1)
        try:
            literal = float(frac_with_lead)
            recovered = -literal
        except ValueError:
            return m.group(0)
        if literal <= 0:
            return m.group(0)
        token_end = m.end()
        # Pick the NEAREST applicable bracket using the same labeled/bare
        # rules as W0d (so we don't over-attach across sentences or
        # independent-stat labels).
        nearest = None
        nearest_dist = None
        for lo, hi, (bs, be), is_labeled in brackets:
            if bs < token_end:
                continue
            gap = bs - token_end
            intervening = record[token_end:bs]
            if is_labeled:
                if _INDEPENDENT_STAT_BETWEEN_RE.search(intervening):
                    continue
            else:
                if gap > _CI_PAIR_MAX_GAP:
                    continue
                if _SENTENCE_BREAK_RE.search(intervening):
                    continue
            if nearest_dist is None or gap < nearest_dist:
                nearest = (lo, hi, bs)
                nearest_dist = gap
        if nearest is None:
            return m.group(0)
        lo, hi, nb_start = nearest
        # A3 guard (v2.4.104): do NOT flip a bare-positive token when a point
        # estimate the CI belongs to ALREADY appears — as a real negative —
        # EARLIER in the row than this token. In the standard "B | SE | CI"
        # table row the CI describes the B estimate; once B is recovered
        # (`-0.09`), the SE cell (`0.06`) is a LATER numeric column, and a
        # standard error legitimately falls OUTSIDE the estimate's CI (SE is not
        # bounded by [lo, hi]) — so in_recovered/in_literal would wrongly flip
        # the SE to `-0.06`. A standard error / SD is non-negative and is a
        # different column from the estimate the CI pairs with. If a
        # signed-negative number precedes this token (that negative is the
        # paired estimate, this token is a subsequent variance column), never
        # flip it. Only fires inside a structured table row, where the
        # column order B→SE→CI is the invariant; a prose line (no <td>) keeps the
        # original behavior so a genuinely-first dropped-minus estimate still
        # recovers.
        before_token = record[:m.start()]
        if ("<td" in record) and _SIGNED_NEG_NUM_RE.search(before_token):
            return m.group(0)
        in_recovered = (lo - 0.005) <= recovered <= (hi + 0.005)
        in_literal = (lo - 0.005) <= literal <= (hi + 0.005)
        # Strict requirement: recovered IN bracket, literal OUT. A bracket
        # containing both (ambiguous) is a no-flip.
        if in_recovered and not in_literal:
            if _counter is not None:
                _counter[0] += 1
            return "-" + frac_with_lead
        return m.group(0)

    return _BARE_POS_TOKEN_RE.sub(_sub, record)


def recover_dropped_minus_via_ci_pairing(text: str, _counter: list[int] | None = None) -> str:
    """W0g (R5 / B7): recover bare positive decimal tokens whose CI proves
    them negative (dropped-minus class). Distinct from ``recover_minus_via_ci_pairing``
    (W0d), which handles the '2'-for-U+2212 corruption class.

    ``_counter`` — optional single-element list; receives the EXACT number of
    coefficients re-signed, so the pipeline never has to infer a count from a
    character delta. Optional and defaulted so ``render.py``'s call site keeps
    the plain ``str`` contract unchanged."""
    if not text or "[" not in text:
        return text
    text = _TABLE_ROW_RE.sub(
        lambda m: _recover_dropped_minus_in_record(m.group(0), _counter), text
    )
    out = []
    for line in text.split("\n"):
        if "[" in line:
            out.append(_recover_dropped_minus_in_record(line, _counter))
        else:
            out.append(line)
    return "\n".join(out)


# §A R5 / B7 (NORMALIZATION_VERSION 1.9.35, 2026-06-15): recover the DROPPED
# minus class that W0g's CI-pairing CANNOT reach -- a coefficient reported with
# only a t/p value and NO confidence interval (`b = -.022, t(87) = .17`).
# pdftotext drops the U+2212 glyph entirely on tight-kerned PDFs that draw the
# minus in a dedicated symbol font; W0g needs a CI bracket to prove the sign, so
# a bare `b = .022` with no CI is left silently sign-flipped (the sign-flip
# inverts the statistical conclusion -- a catastrophic class for a meta-science
# tool). This pass reads the minus directly from the LAYOUT channel
# (pdfplumber), where the dropped glyph survives as an unmapped `(cid:N)`
# symbol-font character touching the coefficient.
#
# Structural signature (general -- NOT keyed on any paper/font identity):
#   In the layout, an UNMAPPED `(cid:N)` glyph that (a) immediately precedes a
#   coefficient token `.NNN` / `D.NNN` with a near-zero x-gap, AND (b) whose
#   nearest non-space neighbour to the LEFT is `=` (the operator slot of a
#   `<stat> = <minus><coef>` assignment). The same coefficient appears in the
#   pdftotext TEXT without a leading minus. We then flip exactly the text
#   coefficients the layout proves negative -- never one the layout did not flag.
#
# The `=`-anchor pins the glyph to the point-estimate operator slot: a `(cid:N)`
# between two numbers (`5.2 ± 0.3`) or after a digit is never matched, so a
# dropped `±` / `≈` / footnote-dagger can never be mistaken for a sign.
#
# LIMITATION (documented; see ar_apa_j_jesp_2009_12_011 beta -.245): a minus
# drawn as painted pixels -- absent from pdftotext AND pdfplumber
# chars/lines/rects/curves AND pdfminer's raw layer -- cannot be recovered from
# text or layout. That is an OCR-tier problem, outside docpluck's MIT
# text+layout architecture. W0h recovers the layout-visible subset and leaves a
# pixel-only minus untouched rather than guessing. See TODO.md R5 Path 1.
_CID_GLYPH_RE = re.compile(r"^\(cid:\d+\)$")
_LAYOUT_COEF_SHAPE_RE = re.compile(r"^\d?\.\d+$")  # .NNN or D.NNN


def _layout_line_text(line) -> str:
    """Reconstruct a layout line as readable text, inserting spaces at gaps.

    pdfplumber's char stream carries NO space characters — a space is an
    absence of glyphs — so joining chars directly yields
    ``"Thedatawasanalyzedusinga4"``. That glues every word together, and the
    context matcher downstream compares WORD tokens against pdftotext's spaced
    text, where nothing would ever match. A gap wider than a fraction of the
    glyph size is a word boundary.
    """
    out: list[str] = []
    prev = None
    for d in line:
        t = str(d.get("text") or "")
        if prev is not None:
            gap = float(d.get("x0") or 0.0) - float(prev.get("x1") or 0.0)
            if gap > 0.28 * max(float(prev.get("size") or 0.0), 1.0):
                out.append(" ")
        out.append(t)
        prev = d
    return "".join(out).strip()


def _layout_negative_coefficient_sites(layout) -> list[dict]:
    """Every coefficient the layout proves negative, WITH the evidence's own
    location and surrounding line text.

    ## Why this replaced a bare ``{coef: count}`` (Risk A / register C1, F7f)

    The layout channel is **pdfplumber's** character stream; the substitution
    happens in **pdftotext's** text. Until v2.4.133 the bridge between them was
    a bare count: *"the layout found 2 negative `.022`s, so flip the first 2
    textual `= .022`s, left to right, ANYWHERE in the document."* The counts
    carried no page key and the rewrite ran over the whole document, so
    **a glyph proven on page 7 licensed flipping the first matching token on
    page 2** — fabricating a minus on a statistic that was never corrupt.

    That is the same class as the v2.4.131 OMML regression (a repair that emits
    a WRONG value rather than no value), sitting inside the rules everyone
    treats as safely typographic because they are gated on real glyph evidence.
    The evidence WAS real; the *assignment* of it to a token was positional.

    ## Why not page-scoping

    Page-index scoping looks like the obvious fix and does not work here:
    measured on `10.1177/19485506211056761`, by the time W0h runs the text
    carries **7 form feeds for a 12-page document** — earlier normalization
    steps consume them — so aligning text page *k* to layout page *k* is an
    off-by-k that produces a CONFIDENTLY WRONG pairing rather than an empty
    one. Anchoring on the evidence's own line text needs no page alignment.

    Returns one dict per proven site::

        {"num": ".022", "page": 5, "line": "b = .022, t(87) = .17"}
    """
    from .extract_layout import LayoutDoc  # local import (layout is optional)

    sites: list[dict] = []
    if not isinstance(layout, LayoutDoc):
        return sites
    for page_index, page in enumerate(layout.pages):
        chars = page.chars
        if not chars:
            continue
        for c in chars:
            if not _CID_GLYPH_RE.match(str(c.get("text") or "")):
                continue
            size = float(c.get("size") or 0.0) or 10.0
            ctop = float(c.get("top") or 0.0)
            cbot = float(c.get("bottom") or 0.0)
            # Visual line = chars whose y-range overlaps this glyph's. A minus
            # glyph sits ~0.4pt off its digits' baseline, so exact-`top`
            # bucketing orphans it (.88's cid at 352.7 vs digits at 352.3) —
            # y-overlap is robust to that vertical offset.
            line = [
                d for d in chars
                if float(d.get("bottom") or 0.0) > ctop + 0.5
                and float(d.get("top") or 0.0) < cbot - 0.5
            ]
            line.sort(key=lambda d: float(d.get("x0") or 0.0))
            try:
                i = next(k for k, d in enumerate(line) if d is c)
            except StopIteration:
                continue
            if i + 1 >= len(line):
                continue
            # (a) immediately followed by a coefficient (near-zero x-gap).
            nxt = line[i + 1]
            gap = float(nxt.get("x0") or 0.0) - float(c.get("x1") or 0.0)
            if gap > 0.30 * size:
                continue
            num = ""
            j = i + 1
            while j < len(line):
                t = str(line[j].get("text") or "")
                if len(t) == 1 and t in "0123456789.":
                    num += t
                    j += 1
                else:
                    break
            if not _LAYOUT_COEF_SHAPE_RE.match(num):
                continue
            # (b) nearest non-space neighbour to the LEFT is `=`.
            left = None
            k = i - 1
            while k >= 0:
                lt = str(line[k].get("text") or "").strip()
                if lt:
                    left = lt
                    break
                k -= 1
            if left != "=":
                continue
            # The evidence's OWN line, as the layout channel sees it. This is
            # what makes the later pairing identity-based instead of ordinal.
            sites.append({
                "num": num,
                "page": page_index,
                "line": _layout_line_text(line),
            })
    return sites


def _layout_negative_coefficients(layout) -> dict[str, int]:
    """Backward-compatible count view of :func:`_layout_negative_coefficient_sites`.

    Kept because the counts are still the right shape for telemetry and for
    tests that only assert "the layout proved N negatives". The REPAIR no
    longer uses this — a count cannot say *which* token it licenses.
    """
    counts: dict[str, int] = {}
    for site in _layout_negative_coefficient_sites(layout):
        counts[site["num"]] = counts.get(site["num"], 0) + 1
    return counts


# A raised sign glyph that may open a superscript marker (an exponent's minus).
_W0P_SIGNS = "-\u2212\u2013"


_W0P_WORD_PUNCT = ",.;:)"


def _layout_gap(a, b) -> bool:
    """True when a word space separates layout chars ``a`` and ``b``.

    Some PDFs (JAMA Network Open tables, 10.1001/jamanetworkopen.2023.47449 p7)
    emit no space glyphs at all: "Current age" is ten chars with a 1.5 pt gap
    (0.21 em) and the next cell starts 125 pt away. Kerning inside a word is
    ~0, so a gap over 0.15 em is a word boundary.
    """
    try:
        return b["x0"] - a["x1"] > 0.15 * max(a["size"], b["size"])
    except (KeyError, TypeError):
        return False


def _layout_word_marker(chars, i: int, *, letters: bool = False) -> tuple[str, str, int] | None:
    """A footnote marker raised after a WORD: `emotions,` + raised `1`.

    pdftotext prints it as `emotions,1`, which reads as a number in running
    text (10.1177/01461672251327169 p1: "peers' positive emotions,1 and that").
    Same evidence as the number case: the digits are smaller AND raised against
    the word's own letters. Returns `(fused, repaired, next_index)` or None.
    Only when `chars[i]` starts the word (no letter before it on its line).
    """
    if not chars[i]["text"].isalpha():
        return None
    if (i > 0 and chars[i - 1]["text"].isalpha()
            and abs(chars[i - 1]["top"] - chars[i]["top"]) < 0.01
            and not (letters and _layout_gap(chars[i - 1], chars[i]))):
        return None
    size, top = chars[i]["size"], chars[i]["top"]

    def _same(c) -> bool:
        return abs(c["size"] - size) < 0.01 and abs(c["top"] - top) < 0.01

    def _next(j) -> bool:  # chars[j] continues the word (letters mode: no space gap)
        return not (letters and _layout_gap(chars[j - 1], chars[j]))

    j = i
    while j < len(chars) and chars[j]["text"].isalpha() and _same(chars[j]) and (j == i or _next(j)):
        j += 1
    if j - i < 2:
        return None
    if j < len(chars) and chars[j]["text"] in _W0P_WORD_PUNCT and _same(chars[j]) and _next(j):
        j += 1
    if letters and j < len(chars) and not _next(j):
        return None
    k = j
    # ``letters``: a table's footnote letter (10.1177/01461672251327169 p3
    # Table 1 "Estimation error" + raised "a", 5.85 pt against 9 pt). Used for
    # table cells only; body text keeps digit markers.
    while (k < len(chars)
           and (chars[k]["text"].isdigit()
                or (letters and chars[k]["text"].isascii() and chars[k]["text"].islower()))
           and chars[k]["size"] < size * 0.9 and chars[k]["top"] < top - 0.5):
        k += 1
    if k == j or k - j > (2 if letters else 3):
        return None
    if letters and not chars[k - 1]["text"].isalpha():
        return None
    word = "".join(c["text"] for c in chars[i:j])
    marker = "".join(c["text"] for c in chars[j:k])
    return word + marker, word + "^" + marker, k


def layout_letter_marker_fusions(layout) -> "collections.Counter[tuple[str, str]]":
    """``{(fused, repaired): n}`` for every word carrying a raised footnote LETTER.

    Same evidence as W0p's word marker -- the marker is smaller than AND raised
    above its own word's letters -- with a lowercase letter as the marker
    (``errora`` -> ``error^a``). For the table channel, where table footnotes
    are lettered; computed once per layout and cached on it.
    """
    cached = getattr(layout, "_letter_marker_fusions", None)
    if cached is not None:
        return cached
    out: collections.Counter = collections.Counter()
    plain: collections.Counter = collections.Counter()
    for page in getattr(layout, "pages", ()) or ():
        chars = [c for c in (getattr(page, "chars", ()) or ()) if c.get("upright", True)]
        i = 0
        while i < len(chars):
            word = _layout_word_marker(chars, i, letters=True)
            if word is not None and word[1][-1:].isalpha():
                out[(word[0], word[1])] += 1
                i = word[2]
                continue
            # An ordinary word: letters and word punctuation at ONE size and baseline.
            c0 = chars[i]
            if c0["text"].isalpha() and not (
                i > 0 and chars[i - 1]["text"].isalpha()
                and abs(chars[i - 1]["top"] - c0["top"]) < 0.01
                and not _layout_gap(chars[i - 1], c0)
            ):
                j = i
                while (j < len(chars)
                       and (chars[j]["text"].isalpha() or chars[j]["text"] in _W0P_WORD_PUNCT)
                       and abs(chars[j]["size"] - c0["size"]) < 0.01
                       and abs(chars[j]["top"] - c0["top"]) < 0.01
                       and (j == i or not _layout_gap(chars[j - 1], chars[j]))):
                    j += 1
                plain["".join(c["text"] for c in chars[i:j])] += 1
                i = max(j, i + 1)
                continue
            i += 1
    # A fused token that the document ALSO prints as an ordinary word ("Item" +
    # raised "s" beside a plain "Items") cannot be told apart in a cell's text:
    # keep only tokens never printed at one size.
    for key in list(out):
        if plain[key[0]]:
            del out[key]
    try:
        # `LayoutDoc` is a frozen dataclass, so a plain assignment raised and
        # the cache never stored: every table rescanned the whole paper (~44%
        # of ESCImate's browser time on table-heavy papers, 2026-11-15). The
        # cache is not a field (not compared, not hashed), so writing it past
        # the frozen guard changes nothing a caller can observe but the time.
        object.__setattr__(layout, "_letter_marker_fusions", out)
    except Exception as exc:
        # Not cached: the next call recomputes the same answer; recorded so a
        # slow table pass on such an object can be traced here.
        record_fallback("layout_letter_marker_cache_unavailable", detail=type(exc).__name__)
    return out


def _layout_superscript_fusions(layout) -> list[tuple[int, str, str]]:
    """Find `(fused, base, marker)` runs the LAYOUT proves are superscripts.

    Returns `[(page_index, fused_token, repaired_token), ...]` in reading order.

    A footnote marker is typographically a superscript, but pdftotext renders a
    positioned glyph as an ordinary digit — the paper that motivated this
    (`10.1525/collabra.34606`) contains ZERO Unicode superscript codepoints, so
    the text channel has nothing to key on. Font size plus baseline are the only
    evidence, and they live here.
    """
    out: list[tuple[int, str, str]] = []
    for page_index, page in enumerate(getattr(layout, "pages", ()) or ()):
        chars = [c for c in (getattr(page, "chars", ()) or ())
                 if c.get("upright", True)]
        i = 0
        while i < len(chars):
            # a base run: digits (and separators) at one size, on one baseline
            j = i
            while (j < len(chars)
                   and chars[j]["text"] in "0123456789,."
                   and abs(chars[j]["size"] - chars[i]["size"]) < 0.01
                   and abs(chars[j]["top"] - chars[i]["top"]) < 0.01):
                j += 1
            if j == i or not any(c["text"].isdigit() for c in chars[i:j]):
                word = _layout_word_marker(chars, i)
                if word is not None:
                    out.append((page_index, word[0], word[1]))
                    i = word[2]
                    continue
                i += 1
                continue
            base_size, base_top = chars[i]["size"], chars[i]["top"]

            def _raised(c) -> bool:
                return c["size"] < base_size * 0.9 and c["top"] < base_top - 0.5

            # a marker run: digits, SMALLER and RAISED, immediately after. It may
            # open with a raised sign: `10` + raised `–3` is the exponent 10^-3
            # (10.1098/rsos.240120 p17 "10–3 HCl"); unmarked, the text reads the
            # range-like "10-3".
            k = j
            if (k + 1 < len(chars) and chars[k]["text"] in _W0P_SIGNS
                    and _raised(chars[k]) and chars[k + 1]["text"].isdigit()
                    and _raised(chars[k + 1])):
                k += 1
            while (k < len(chars)
                   and chars[k]["text"].isdigit()
                   and _raised(chars[k])):
                k += 1
            if k > j and chars[k - 1]["text"].isdigit():
                base = "".join(c["text"] for c in chars[i:j])
                marker = "".join(c["text"] for c in chars[j:k])
                sign_free = marker.lstrip(_W0P_SIGNS)
                caret = "^-" + sign_free if sign_free != marker else "^" + marker
                out.append((page_index, base + marker, base + caret))
                i = k
                continue
            i = j
    return out


_S0H_SHY_INTERIOR_RE = re.compile(r"(?<=[^\W_])\u00AD(?=[^\W_])")
# U+002D and the Unicode hyphens S5 later folds into it (U+2010, U+2011).
_S0H_HYPHEN_INTERIOR_RE = re.compile(r"(?<=[^\W_])[-\u2010\u2011](?=[^\W_])")
# At least this many word-internal U+00AD before the glyph is called at all.
_S0H_MIN_SHY = 20
# U+00AD between two digits: a hyphenation hint never splits a number, so this
# is a printed range dash or minus (`1359<U+00AD>1366`).
_S0H_SHY_DIGITS_RE = re.compile(r"(?<=\d)\u00AD(?=\d)")
_S0H_MIN_SHY_DIGITS = 3


def _soft_hyphen_is_the_hyphen_glyph(text: str) -> bool:
    """Is U+00AD this document's printed hyphen rather than an invisible break hint?

    True when the text holds at least ``_S0H_MIN_SHY`` U+00AD between two word
    characters and a hyphen (U+002D, or U+2010 / U+2011, which S5 folds into it
    later) sits between word characters no more than a tenth as often. A
    typeset paper prints hyphens (compounds, ranges, DOIs) that way, so an
    invisible soft hyphen there is outnumbered many times over (125-paper
    corpus manifest, pdftotext, 2026-10-27: the most word-internal U+00AD in
    any paper was 6, beside 214 word-internal U+002D). A document whose font
    maps its hyphen glyph to U+00AD has the opposite profile
    (10.1126/science.aac4716: 315 and 0).

    It must also hold at least ``_S0H_MIN_SHY_DIGITS`` U+00AD between two
    digits. A text whose every long word carries a hyphenation hint (HTML
    ``&shy;``, a CMS, Word optional hyphens) can have many word-internal U+00AD
    and few hyphens, but a hint never splits a number; a printed hyphen glyph
    does sit in page ranges (science.aac4716: ``1359<U+00AD>1366``, 34 such
    sites). The floors (20 and 3) make a short text too little evidence: a
    second-model consult built a 5-site passing case from 3 hinted words and 2
    hint-split numbers.
    """
    if "\u00AD" not in text:
        return False
    shy = len(_S0H_SHY_INTERIOR_RE.findall(text))
    if shy < _S0H_MIN_SHY:
        return False
    if len(_S0H_SHY_DIGITS_RE.findall(text)) < _S0H_MIN_SHY_DIGITS:
        return False
    return len(_S0H_HYPHEN_INTERIOR_RE.findall(text)) * 10 <= shy


_W0O_INLINE_COMPOUND_RE = re.compile(
    r"(?<![A-Za-z-])([A-Za-z]{2,})-([A-Za-z]{2,})(?![A-Za-z-])"
)
# A compound of three or more letter parts, each at least two letters.
_W0T_MULTI_COMPOUND_RE = re.compile(
    r"(?<![A-Za-z-])[A-Za-z]{2,}(?:-[A-Za-z]{2,}){2,}(?![A-Za-z-])"
)
_W0O_WORD_STRIP = ".,;:()[]{}\"'“”‘’"
# A hyphen-free run of letters inside a layout word: `above-averageeffect`
# holds `above` and `averageeffect`, never `aboveaverage`.
_W0O_LAYOUT_STRETCH_RE = re.compile(r"[a-z]+")


def recover_semantic_hyphens_via_layout(text: str, layout, counter=None) -> str:
    """W0t: restore a compound's hyphen that pdftotext's dehyphenation removed.

    pdftotext joins a word broken across a line end and drops the hyphen. That
    is right for a soft break (``experi-`` / ``ences``) and wrong for a compound
    the page prints with a hyphen that happens to fall at a line end: ip_feldman
    (10.1177/01461672251327169, p10) prints the heading ``Well-`` / ``Being`` and
    the text channel says ``WellBeing``; the same paper prints ``well-being``
    inline 61 times.

    The decision is made from DOCUMENT-LEVEL WORD COUNTS, never from pairing a
    line-end fragment with "the next line" -- pairing over pdfplumber lines
    merges the two columns of a two-column page (measured 2026-08-05: 131 pairs,
    26 correct, target absent). A glued token ``AB`` in the text is restored to
    ``A-B`` only when all of these hold:

    * the text prints ``A-B`` inline (not across a line break) at least once --
      the paper's own spelling;
    * no LAYOUT word holds ``AB`` anywhere inside a hyphen-free stretch, so the
      paper never prints it glued (the text channel's glued forms are the
      artifacts under repair, so counting them would be circular). Inside, not
      equal: a PDF without space glyphs gives one token
      ``derivefromnonmoral`` (10.1016/j.jesp.2020.103977 p9 prints "nonmoral");
    * the layout holds at least as many line-end fragments ``A-`` as the text
      holds glued sites of EVERY restored compound starting ``A`` -- one line
      end licenses one site, never one per compound;
    * the glued copy is not part of a URL or DOI (``10.1109/ROMAN.2016``).

    A document that prints the word glued even once keeps every glued copy
    (``preregistration``: 4 printed glued, 1 hyphenated -> untouched). Measured
    over the 101-PDF manifest on 2026-10-12; see CHANGELOG.

    The same gates apply to a compound of three or more parts broken after an
    inner hyphen (10.1037/a0012616: ``intent-to-`` / ``treat`` ->
    ``intent-totreat``): the whole compound printed inline, the glued variant
    in no layout word, one ``intent-to-`` fragment per glued copy.

    ``extract_pdf`` also calls this, with the words of ``pdftotext -bbox`` as
    the layout, so the plain text path is repaired without pdfplumber.
    """
    if not text or layout is None:
        return text
    attest: collections.Counter = collections.Counter()
    for m in _W0O_INLINE_COMPOUND_RE.finditer(text):
        attest[(m.group(1).lower(), m.group(2).lower())] += 1
    multi = {m.group(0).lower() for m in _W0T_MULTI_COMPOUND_RE.finditer(text)}
    if not attest and not multi:
        return text
    stretches: list = []
    layout_words: list = []
    frags: collections.Counter = collections.Counter()
    for page in getattr(layout, "pages", ()) or ():
        for w in getattr(page, "words", ()) or ():
            s = (w.get("text") or "").strip(_W0O_WORD_STRIP)
            if not s:
                continue
            # NFKC folds ligatures (`ﬁ` -> `fi`) so `selfﬁnancing` still matches.
            folded = unicodedata.normalize("NFKC", s).lower()
            stretches.extend(_W0O_LAYOUT_STRETCH_RE.findall(folded))
            layout_words.append(folded)
            if s.endswith("-") and len(s) > 2:
                frags[s[:-1].lower()] += 1
    if not stretches:
        record_fallback("w0o_layout_has_no_words")
        return text
    layout_letters = "\n".join(stretches)
    by_prefix: dict = collections.defaultdict(list)
    for (a, b), _n in attest.items():
        if a + b in layout_letters:
            continue
        pat = re.compile(r"(?<![A-Za-z-])(" + re.escape(a) + r")(" + re.escape(b) + r")(?![A-Za-z-])", re.I)
        sites = [
            m for m in pat.finditer(text)
            if not _w0o_in_url(text, m.start(), m.end())
        ]
        by_prefix[a].extend((m.start(), m.end(), m.group(1) + "-" + m.group(2)) for m in sites)
    # A compound of three or more parts (`intent-to-treat`) printed inline and
    # broken at a line end after one of its inner hyphens (`intent-to-` /
    # `treat` -> `intent-totreat`). Same three conditions, on the whole
    # compound: printed inline, the glued variant in no layout word, and one
    # line-end fragment (`intent-to-`) per glued copy, the licence shared with
    # the two-part pass above.
    if multi:
        layout_joined = "\n".join(layout_words)
        for comp in multi:
            parts = comp.split("-")
            for j in range(1, len(parts)):
                head = "-".join(parts[:j])
                if not frags[head]:
                    continue
                glued = "-".join(parts[: j - 1] + [parts[j - 1] + parts[j]] + parts[j + 1:])
                if glued in layout_joined:
                    continue
                pat = re.compile(r"(?<![A-Za-z-])" + re.escape(glued) + r"(?![A-Za-z-])", re.I)
                k = len(head)
                by_prefix[head].extend(
                    (m.start(), m.end(), m.group(0)[:k] + "-" + m.group(0)[k:])
                    for m in pat.finditer(text)
                    if not _w0o_in_url(text, m.start(), m.end())
                )
    # A line-end fragment the TEXT still prints hyphenated (`well-` / `being`
    # left for S7) produced no glued copy, so it licenses none: without this a
    # glued token from elsewhere -- a space pdftotext dropped in a printed
    # `well being` -- could borrow its licence (consult r2 finding 7).
    def _licences(a: str) -> int:
        kept = len(re.findall(r"(?<![A-Za-z-])" + re.escape(a) + r"-[ \t]*\n", text, re.I))
        return frags[a] - kept

    sites = [
        m for a, ms in by_prefix.items() if ms and len(ms) <= _licences(a) for m in ms
    ]
    # Two compounds splitting the same letters (`re-sent`, `res-ent`) can both
    # claim one glued span; which split the page meant is unknowable, so
    # neither fires (consult round 3, Sonnet, 2026-10-13).
    claims = collections.Counter(st for st, _e, _r in sites)
    sites = sorted((s for s in sites if claims[s[0]] == 1), key=lambda s: s[0])
    if not sites:
        return text
    out, last = [], 0
    for st, en, rep in sites:
        out.append(text[last:st])
        out.append(rep)
        last = en
    out.append(text[last:])
    if counter is not None:
        counter[0] += len(sites)
    return "".join(out)


_W0U_FRAG_RE = re.compile(r"^(\d{1,6})-$")
_W0U_LEAD_DIGITS_RE = re.compile(r"^(\d{1,6})(?!\d)")
_W0U_DIGIT_RUN_RE = re.compile(r"\d+")
_W0U_HEAD_RUN_RE = re.compile(r"^(\d+)")
_W0U_GLUED_RE = re.compile(r"(?<![\d.,\-–—])\d{2,12}(?![\d]|[.,]\d)")


def recover_numeric_range_hyphens_via_layout(text: str, layout, counter=None) -> str:
    """W0u: restore a digit-range hyphen that pdftotext's dehyphenation removed.

    Class: REPAIR (ours) -- the page prints the hyphen; pdftotext removed it.

    pdftotext joins a line ending in a hyphen to the next line and drops the
    hyphen even between digits: 10.1111/jasp.12453 prints the reference page
    ranges ``(pp. 101-`` / ``125)`` (p24) and ``pp. 1-`` / ``36)`` (p29), and the
    text channel says ``pp. 101125`` and ``pp. 136`` -- wrong numbers with
    nothing to show it. The layout's words keep the ``101-`` fragment
    (pdfplumber's on the layout paths; ``pdftotext -bbox`` in ``extract_pdf``).

    The same document-level gate as W0t (no line pairing). A glued digit run
    ``AB`` in the text becomes ``A-B`` only when:

    * the layout holds a word that is exactly the line-end fragment ``A-``;
    * the layout holds a word OPENING with exactly the digits ``B`` (the next
      line's first word, e.g. ``125).``);
    * the layout never holds ``AB`` as a digit run, so the page never prints it
      -- counting the digits of two ADJACENT words as one run, so a raised
      exponent the text glues on (``(~10`` + ``6`` -> ``(~106``) is not taken
      for a range;
    * exactly one split of the glued run satisfies the above;
    * the text holds no more glued sites for ``A`` than the layout holds ``A-``
      fragments; and the run is not inside a URL or DOI.
    """
    if not text or layout is None:
        return text
    frags: collections.Counter = collections.Counter()
    starts: set = set()
    runs: set = set()
    for page in getattr(layout, "pages", ()) or ():
        prev_tail = ""
        for w in getattr(page, "words", ()) or ():
            raw = (w.get("text") or "").strip()
            if not raw:
                continue
            runs.update(_W0U_DIGIT_RUN_RE.findall(raw))
            # Two ADJACENT words whose digits the text glues without a hyphen:
            # a raised exponent `(~10` + `6` (10.1038/s41467-023-43885-w p6
            # prints 10^6) reads `(~106` in the text. That glued run is
            # explained by the page without any dropped hyphen, so it counts as
            # printed (consult, Sonnet, 2026-10-27).
            # A chain of three or more (`10` `6` `3` -> `1063`) is followed
            # through every all-digit word in between.
            head = _W0U_HEAD_RUN_RE.match(raw)
            joined = ""
            if prev_tail and head:
                joined = prev_tail + head.group(1)
                runs.add(joined)
            if joined and raw.isdigit():
                prev_tail = joined
            else:
                # Trailing digits by slicing, not a `\d+$` search (quadratic
                # on a long digit run).
                prev_tail = raw[len(raw.rstrip("0123456789")):]
            s = raw.strip(_W0O_WORD_STRIP)
            m = _W0U_FRAG_RE.match(s)
            if m and not ("/" in raw or "www." in raw):
                frags[m.group(1)] += 1
            m = _W0U_LEAD_DIGITS_RE.match(raw.lstrip(_W0O_WORD_STRIP))
            if m:
                starts.add(m.group(1))
    if not frags or not starts:
        return text
    by_frag: dict = collections.defaultdict(list)
    for m in _W0U_GLUED_RE.finditer(text):
        tok = m.group(0)
        if tok in runs or _w0o_in_url(text, m.start(), m.end()):
            continue
        splits = [
            k for k in range(1, len(tok))
            if tok[:k] in frags and tok[k:] in starts
        ]
        if len(splits) == 1:
            by_frag[tok[: splits[0]]].append((m, splits[0]))
    sites = [s for a, ss in by_frag.items() if len(ss) <= frags[a] for s in ss]
    if not sites:
        return text
    sites.sort(key=lambda s: s[0].start())
    out, last = [], 0
    for m, k in sites:
        out.append(text[last:m.start()])
        out.append(m.group(0)[:k] + "-" + m.group(0)[k:])
        last = m.end()
    out.append(text[last:])
    if counter is not None:
        counter[0] += len(sites)
    return "".join(out)


_W0V_DOI_START_RE = re.compile(r"(?<![\d.])10\.\d{4,9}/")
_W0V_OPENERS = "([<\"'"


def recover_doi_hyphens_via_layout(text: str, layout, counter=None) -> str:
    """W0v: restore a hyphen inside a DOI that pdftotext's dehyphenation removed.

    Class: REPAIR (ours) -- the page prints the hyphen; pdftotext removed it.

    pdftotext joins a line ending in a hyphen to the next line and drops the
    hyphen, inside a DOI too: 10.1001/jamanetworkopen.2023.39337 prints
    ``doi:10.3233/NHA-`` / ``170036`` (p11, ref 5) and the text channel says
    ``10.3233/NHA170036``, a DOI that does not resolve; 10.1080/02699931.2024.
    2434156 loses three the same way (``10.1007/s11031-`` / ``006-9025-x``).
    W0t and W0u skip URL and DOI tokens; pdfplumber's words keep the fragment.

    Document-level, like W0u (no line pairing). A DOI head ``D`` (``10.NNNN/``
    and the suffix up to the line-end hyphen) glued to a continuation ``R`` in
    the text becomes ``D-R`` only when:

    * the layout holds a word ending ``D-`` (the line-end fragment);
    * the layout holds a word that opens with ``R``, or that ``R`` opens with
      (a PDF without space glyphs gives one word per line);
    * no layout word holds ``D`` glued to a letter or digit, so the page never
      prints it unhyphenated;
    * the text holds no more glued sites of ``D`` than the layout holds
      fragments.

    DOIs only. A URL host broken at a line end (``http://creativecom-`` /
    ``mons.org``, 10.1525/collabra.77608) carries a typesetter's hyphen that is
    no part of the address, and nothing on the page tells the two apart.
    """
    if not text or layout is None or "10." not in text:
        return text
    frags: collections.Counter = collections.Counter()
    words: list = []
    for page in getattr(layout, "pages", ()) or ():
        for w in getattr(page, "words", ()) or ():
            raw = (w.get("text") or "").strip()
            if not raw:
                continue
            words.append(raw.lstrip(_W0V_OPENERS))
            if raw.endswith("-"):
                starts = list(_W0V_DOI_START_RE.finditer(raw))
                if starts:
                    head = raw[starts[-1].start():-1]
                    if len(head) > starts[-1].end() - starts[-1].start():
                        frags[head] += 1
    if not frags:
        return text
    sites: list = []
    for head, n in frags.items():
        glued = re.compile(re.escape(head) + r"[A-Za-z0-9]")
        if any(glued.search(w) for w in words):
            continue
        found = []
        for m in re.finditer(r"(?<![\d.])" + re.escape(head) + r"(?=[A-Za-z0-9])", text):
            run_end = m.end()
            while run_end < len(text) and not text[run_end].isspace():
                run_end += 1
            cont = text[m.end():run_end].rstrip(".,;)]")
            if cont and any(
                w.startswith(cont) or (len(w) >= 4 and cont.startswith(w)) for w in words
            ):
                found.append(m.end())
        if found and len(found) <= n:
            sites.extend(found)
    if not sites:
        return text
    sites.sort()
    out, last = [], 0
    for pos in sites:
        out.append(text[last:pos])
        out.append("-")
        last = pos
    out.append(text[last:])
    if counter is not None:
        counter[0] += len(sites)
    return "".join(out)


def _w0o_in_url(text: str, start: int, end: int) -> bool:
    """Is text[start:end] inside a whitespace-delimited token that is a URL/DOI?"""
    lo = start
    while lo > 0 and not text[lo - 1].isspace():
        lo -= 1
    hi = end
    while hi < len(text) and not text[hi].isspace():
        hi += 1
    token = text[lo:hi].lower()
    return "/" in token or "www." in token or "@" in token


def recover_superscript_via_layout(text: str, layout) -> str:
    """W0p: never fuse a typographically-superscript digit into the number.

    `N = 2,5801` is the sample size 2,580 carrying footnote marker 1. Fused, it
    reads as 25,801 AND it matches the numeric-locale rule's European marker
    `\\d,\\d{4,}`, so a footnote marker manufactures a false locale signal — that
    accounted for one of only two `conflict` verdicts across 396 English papers.

    Caret notation rather than deletion, because decision D4 forbids deleting
    superscript digits from body text: geometry cannot distinguish a footnote
    marker from a real exponent (`×10⁹/L`), and deleting the wrong one loses nine
    orders of magnitude. `2,580^1` is lossless, keeps both readings recoverable,
    and is the same form A5 already produces for a Unicode superscript after a
    digit — one rule, two evidence sources.

    Conservative correlation, as W0h and W0m do: rewrite at most as many text
    sites as the layout counted, left to right.
    """
    if not text or layout is None:
        return text
    # WHERE the evidence was seen decides where it may be applied. The fused
    # token was once replaced at its FIRST occurrence anywhere in the text, as a
    # bare substring: on 10.1098/rsos.240120 the layout proves `10` + raised
    # `–3` on p17 ("10–3 HCl"), and the first textual `10–3` was the start of
    # "10–30 years" on p6 -- rewritten to the false exponent `10^-30`. So a site
    # is a WHOLE token (no digit after it, no digit or separator before it) on
    # the SAME page (the text's form feeds), and when the text's pages do not
    # line up with the layout's, only a token that occurs exactly once is touched.
    # F0 appends the page footnotes after "\n\f\f\n"; set aside, they would
    # leave the text with more pages than the layout and lose the page bound
    # on every paper with footnotes (consult 2026-10-31).
    appendix = ""
    cut = text.find(_F0_APPENDIX_SEP)
    if cut >= 0:
        text, appendix = text[:cut], text[cut:]
    pages = text.split(PAGE_BREAK)
    n_layout = len(getattr(layout, "pages", ()) or ())
    # pdftotext ends the text with a page break, which leaves one empty segment.
    paged = len(pages) == n_layout or (
        len(pages) == n_layout + 1 and not pages[-1].strip()
    )
    fusions = list(_layout_superscript_fusions(layout))
    # Raised sites per (page, token) not yet applied: the page bound says which
    # page, not which copy, so a page with more copies of the token than raised
    # sites is left as printed (consult 2026-10-31: an ordinary "103" before
    # "10" + raised "3" was the copy rewritten).
    pending = collections.Counter((p, f) for p, f, _ in fusions)
    for page_index, fused, repaired in fusions:
        pending[(page_index, fused)] -= 1
        variants = [fused]
        if any(ch in fused for ch in _W0P_SIGNS):
            # The text channel may already carry the sign folded to another dash.
            variants += [re.sub("[" + re.escape(_W0P_SIGNS) + "]", sign, fused)
                         for sign in _W0P_SIGNS]
        alternation = "|".join(re.escape(v) for v in dict.fromkeys(variants))
        before = r"(?<![A-Za-z])" if fused[:1].isalpha() else r"(?<![\d.,])"
        site = re.compile(before + r"(?:" + alternation + r")(?!\d)")
        if paged:
            segment = pages[page_index]
            hits = list(site.finditer(segment))
        else:
            hits = list(site.finditer(text))
        if not hits:
            record_fallback("w0p_no_text_match_for_layout_evidence", detail=fused)
            continue
        if len(hits) > 1:
            # Several copies: taken only when every copy on the page is a raised
            # site (this one plus those still pending); never without paging.
            if not paged or len(hits) != 1 + pending[(page_index, fused)]:
                record_fallback("w0p_ambiguous_positional_pairing",
                                detail=f"{fused}x{len(hits)}")
                continue
        m = hits[0]
        if paged:
            pages[page_index] = segment[:m.start()] + repaired + segment[m.end():]
        else:
            text = text[:m.start()] + repaired + text[m.end():]
    return (PAGE_BREAK.join(pages) if paged else text) + appendix


def recover_dropped_minus_via_layout(text: str, layout, _counter: list[int] | None = None) -> str:
    """W0h (R5 / B7): recover dropped-minus coefficients that carry NO CI, using
    the layout channel's surviving ``(cid:N)`` minus glyph. Conservative: only
    flips coefficients the layout proves negative, only in the ``= <coef>``
    assignment slot, and only as many times as the layout found them. See the
    module comment above for the structural signature + the OCR-only limitation.

    ``_counter`` — optional single-element list; receives the number of
    coefficients actually re-signed, which is ``len(edits)`` and therefore
    excludes every site this pass REFUSED as ambiguous. A refusal must not read
    as a repair.
    """
    if not text or layout is None:
        return text
    sites = _layout_negative_coefficient_sites(layout)
    if not sites:
        return text

    edits: list[tuple[int, int, str]] = []
    claimed: set[int] = set()

    # AN "EXHAUSTIVE MATCH" SHORTCUT WAS WRITTEN HERE AND THEN REMOVED, ON A
    # MEASUREMENT. A post-fix review observed that when the layout proves k>1
    # sites all reading the same `num` and the text holds exactly k candidates,
    # the counts force a bijection — every candidate is provably corrupt, so
    # refusing all k (which is what the code below does on a context tie) is
    # provably wrong. The argument is sound. The shape is not observed:
    # `tools/diag/w0h_pairing_prevalence_scan.py` over **60 sampled papers plus
    # the W0h source paper (2026-08-15)** found 3 sites, **0 of which had more
    # than one textual candidate at all** — so the ambiguous branch never
    # executes, let alone its exhaustive special case.
    #
    # A rewrite must earn its evidentiary cost, and a rule with no observed
    # input is false-positive surface for no benefit (the A3d precedent). The
    # missed repair is a PASS-THROUGH — the paper's own token, which a consumer
    # can still challenge — so declining to add the branch costs nothing that
    # matters. Re-open it the day the scan reports a non-zero R1a count.
    def _candidates_for(num: str) -> list:
        # `(?<=[\w\s])` ties the `=` to a label/space (excludes `<=` `>=` `==`);
        # `(?![\d.])` stops a partial match of a longer number.
        pat = re.compile(r"(?<=[\w\s])(=\s{0,3})(" + re.escape(num) + r")(?![\d.])")
        return list(pat.finditer(text))

    for site in sites:
        num = site["num"]
        candidates = [m for m in _candidates_for(num) if m.start() not in claimed]
        if not candidates:
            record_fallback("w0h_no_text_match_for_layout_evidence", detail=num)
            continue
        if len(candidates) == 1:
            # Unambiguous: exactly one place this evidence can belong. This is
            # the overwhelmingly common case, and behaviour is unchanged from
            # the pre-v2.4.133 count-based rewrite.
            chosen = candidates[0]
        else:
            chosen = _best_context_match(candidates, text, site["line"], num)
            if chosen is None:
                # AMBIGUOUS — two or more textual tokens could be the one the
                # layout proved, and the line context does not separate them.
                # REFUSE. Passing through leaves a value the consumer can still
                # challenge; guessing fabricates a minus on a statistic that
                # may never have been corrupt, and nothing downstream can tell.
                record_fallback("w0h_ambiguous_pairing_refused", detail=num)
                continue
        claimed.add(chosen.start())
        edits.append((chosen.start(), chosen.end(),
                      chosen.group(1) + "-" + chosen.group(2)))

    # Apply right-to-left so earlier offsets stay valid.
    for start, end, replacement in sorted(edits, reverse=True):
        text = text[:start] + replacement + text[end:]
    if _counter is not None:
        _counter[0] += len(edits)
    return text


# An unmapped-glyph marker in a layout line. It is an ARTEFACT of the very
# corruption W0h/W0m are repairing, never content, and it exists in the LAYOUT
# channel only — pdftotext drops the glyph entirely, so the text window can
# never contain it.
_CID_MARKER_RE = re.compile(r"\(cid:\d+\)")


def _context_tokens(s: str) -> set[str]:
    """Alphanumeric tokens of a context window, lowercased.

    Compared as a SET because the two channels do not agree on spacing or
    reading order — pdfplumber's line and pdftotext's line are the same words,
    not the same string.

    ``(cid:N)`` markers are stripped FIRST, and that is not cosmetic. The layout
    line around a proven site reads ``…control,b=(cid:2).428,t(44)=`` — so ``cid``
    entered the wanted-token set, and no text window can ever contain it because
    pdftotext dropped the glyph. Every candidate therefore lost the same fraction
    of the score, and on a sparse line that was enough to push the best candidate
    under the 0.12 corroboration floor and force a REFUSAL — the repair declining
    to fire because of a token that is evidence of the corruption itself. The
    marker's glyph id is stripped with it: ``12`` in ``(cid:12)`` is an internal
    font index, not a word, and would survive the ``len > 1`` filter.
    """
    s = _CID_MARKER_RE.sub(" ", s)
    return {t for t in re.findall(r"[A-Za-z0-9.]+", s.lower()) if len(t) > 1}


def _best_context_match(candidates, text: str, layout_line: str, num: str):
    """Pick the textual match whose surroundings match the layout's own line.

    Returns the single best candidate, or ``None`` when the evidence does not
    separate them — in which case the caller MUST refuse rather than guess.

    ## Why the bar is SEPARATION, not a high absolute score

    A layout "line" is a band of constant *y*, and academic papers are set in
    two columns — so on a two-column page the reconstructed line splices text
    from BOTH columns, while pdftotext emits them in reading order. Measured on
    the W0h source paper (`ar_apa_j_jesp_2009_12_011`), the layout line around
    the proven `.428` is

        "F(1,88)=7.49, p<.01. Most importantly, participants in some
         control,b=(cid:2).428,t(44)="

    of which only `control`, `44` and `3.14` are actually adjacent to the token
    in reading order. The CORRECT match therefore scores 0.231 and a planted
    decoy scores 0.000. Demanding a high absolute score would refuse the very
    case this exists to resolve; demanding a decisive *gap* answers the only
    question being asked — *which of these candidates is the one the layout
    proved?* — and still refuses a genuine tie.

    Substring containment rather than set equality, because the channels split
    words differently: the layout's `control` lives inside pdftotext's
    `selfcontrol`.
    """
    want = _context_tokens(layout_line) - {num.lower()}
    if not want:
        return None
    scored: list[tuple[float, object]] = []
    for m in candidates:
        window = text[max(0, m.start() - 70): m.end() + 70].lower()
        hits = sum(1 for tok in want if tok in window)
        scored.append((hits / len(want), m))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    best, runner_up = scored[0][0], (scored[1][0] if len(scored) > 1 else 0.0)
    # Some real corroboration, AND a decisive lead over the next candidate.
    # A tie means the context did not discriminate, which is a refusal, not a
    # coin-flip: the whole point is to stop assigning evidence positionally.
    if best < 0.12 or best < 2.0 * runner_up + 0.08:
        return None
    return scored[0][1]


# ── W0m (§A / GLYPH): recover a standardized-coefficient 'β' that pdftotext ───
# rendered as a plain ASCII 'b', using the layout channel's surviving font tag
# (NORMALIZATION_VERSION 1.9.44, 2026-07-04). On tight-kerned PDFs that draw the
# Greek β in a math-symbol PostScript font with no ToUnicode CMap (ar_apa: font
# `MIICOL+AdvPSMP10`), pdftotext maps the glyph to the visually-similar ASCII
# `b`. So a regression paragraph reads `b = -.022` where the source shows
# `β = −.022` (ar_apa Supplemental analyses: all five standardized β's). This is
# NOT a text-only fix: `b` (unstandardized coefficient) is a LEGITIMATE distinct
# statistic, so a blind `b = ` → `β = ` rewrite would corrupt papers that report
# a genuine `b`. The DISCRIMINATOR is the layout channel: the corrupted symbol
# is a `b` char whose FONT is a math-symbol PostScript subset (`AdvPSMP…` — the
# "Math Publisher" family that also mis-draws the `×`/`<`/minus glyphs, W0i/W0c),
# distinct from the body serif font (`AdvGulliv`), AND it sits in the coefficient
# operator slot (immediately before `=`). A genuine body `b` uses the body font;
# a word-internal `b` (`bleat…`) or a figure label (`b0`, ArialMT) is not
# followed by `=`. Same layout-correlation mechanism as W0h (dropped-minus).
# Only flips as many `b = ` occurrences as the layout proves are β — never more.
_BETA_SYMBOL_FONT_RE = re.compile(r"AdvPSMP", re.IGNORECASE)


def _layout_beta_coefficient_sites(layout) -> list[dict]:
    """Every 'b' the layout proves is a math-symbol-font β in the ``b = <coef>``
    slot, WITH the coefficient it governs and its own line text.

    Same Risk A fix as :func:`_layout_negative_coefficient_sites`, and W0m was
    the worse of the two: it counted β glyphs and then flipped the first N
    ``b = <anything>`` occurrences in the document, **without even requiring
    the coefficient to match**. So a β proven on one page could promote a
    genuine unstandardized `b` on another — and `b` is a real, distinct
    statistic, which is exactly why this rule is layout-gated in the first
    place. The coefficient value is now part of the identity.
    """
    from .extract_layout import LayoutDoc  # local import (layout is optional)

    sites: list[dict] = []
    if not isinstance(layout, LayoutDoc):
        return sites
    for page_index, page in enumerate(layout.pages):
        chars = page.chars
        if not chars:
            continue
        for c in chars:
            if (c.get("text") or "") != "b":
                continue
            if not _BETA_SYMBOL_FONT_RE.search(str(c.get("fontname") or "")):
                continue
            # The 'b' must sit immediately before an '=' on its visual line — the
            # coefficient operator slot (β = …). y-overlap line clustering, as in
            # _layout_negative_coefficients (a symbol glyph can be off-baseline).
            ctop = float(c.get("top") or 0.0)
            cbot = float(c.get("bottom") or 0.0)
            line = [
                d for d in chars
                if float(d.get("bottom") or 0.0) > ctop + 0.5
                and float(d.get("top") or 0.0) < cbot - 0.5
            ]
            line.sort(key=lambda d: float(d.get("x0") or 0.0))
            try:
                i = next(k for k, d in enumerate(line) if d is c)
            except StopIteration:
                continue
            # nearest non-space neighbour to the RIGHT is `=`.
            right = None
            k = i + 1
            while k < len(line):
                rt = str(line[k].get("text") or "").strip()
                if rt:
                    right = rt
                    break
                k += 1
            if right != "=":
                continue
            # The coefficient this β governs — part of the site's identity, so
            # the evidence cannot be spent on an unrelated `b = ` elsewhere.
            coef = ""
            j = k + 1
            while j < len(line):
                t = str(line[j].get("text") or "")
                # Skip a leading sign before the digits start. The sign is
                # often the very `(cid:N)` unmapped-minus glyph W0h recovers —
                # missing that case left `coef` empty on every dropped-minus
                # beta, which is precisely the paper this rule was built on.
                if not coef and (t in "-−" or _CID_GLYPH_RE.match(t)):
                    j += 1
                    continue
                if len(t) == 1 and t in "0123456789.":
                    coef += t
                    j += 1
                elif not t.strip() and not coef:
                    j += 1
                else:
                    break
            sites.append({
                "coef": coef,
                "page": page_index,
                "line": _layout_line_text(line),
            })
    return sites


def _layout_beta_coefficients(layout) -> int:
    """Backward-compatible count view of :func:`_layout_beta_coefficient_sites`."""
    return len(_layout_beta_coefficient_sites(layout))


# A `b = ` coefficient operator slot: a standalone `b` (word-boundary before,
# excludes `Rb`/`sub`), then `=` (not `<=`/`>=`/`==`), then a signed decimal
# coefficient. The `b` is the mis-rendered β. Captures (1) the `= <coef>` tail so
# the flip preserves spacing/sign exactly, replacing only the leading `b`.
_BETA_COEF_SLOT_RE = re.compile(
    r"(?<![\w.])b(\s*=\s*[-−]?\s?\.?\d*\.\d+)"
)


def recover_beta_via_layout(text: str, layout) -> str:
    """W0m: promote a standardized-coefficient 'b' back to 'β' when the layout
    channel proves the glyph was a math-symbol-font β in the ``b = <coef>`` slot.
    Conservative — flips only as many `b = <coef>` occurrences as the layout
    counted, left to right. See the module comment above for the signature and
    the reason a text-only rewrite is unsafe (genuine `b` coefficients exist)."""
    if not text or layout is None or "b" not in text:
        return text
    sites = _layout_beta_coefficient_sites(layout)
    if not sites:
        return text

    all_matches = list(_BETA_COEF_SLOT_RE.finditer(text))
    if not all_matches:
        return text

    def _digits(s: str) -> str:
        return "".join(ch for ch in s if ch in "0123456789.")

    edits: list[tuple[int, int, str]] = []
    claimed: set[int] = set()
    for site in sites:
        pool = [m for m in all_matches if m.start() not in claimed]
        # IDENTITY FIRST: the coefficient the layout saw must be the coefficient
        # in the text. Only fall back to the whole pool when the layout could
        # not read a coefficient at all (it stays empty on a line break).
        if site["coef"]:
            exact = [m for m in pool if _digits(m.group(1)) == site["coef"]]
            pool = exact or []
        if not pool:
            record_fallback("w0m_no_text_match_for_layout_evidence",
                            detail=site["coef"] or "?")
            continue
        if len(pool) == 1:
            chosen = pool[0]
        else:
            chosen = _best_context_match(pool, text, site["line"], site["coef"])
            if chosen is None:
                # `b` is a LEGITIMATE distinct statistic (an unstandardized
                # coefficient). Promoting the wrong one silently relabels a real
                # published number as a different quantity.
                record_fallback("w0m_ambiguous_pairing_refused",
                                detail=site["coef"] or "?")
                continue
        claimed.add(chosen.start())
        edits.append((chosen.start(), chosen.end(), "β" + chosen.group(1)))

    for start, end, replacement in sorted(edits, reverse=True):
        text = text[:start] + replacement + text[end:]
    return text


# ── RETIRED 2.4.146: `recover_dropped_minus_ci_upper` below has NO
# production call site. It decides INFERENTIALLY (estimate-containment
# arithmetic), and on 10.1080/02699931.2024.2434156 p13 Table 9 row 2bii — the
# very row its comment below cites — the rasterized page prints
# `r = -.43 [−0.52, 0.33]`: no minus on the upper bound, the authors' own typo
# (Table 8 on the same page prints `[−.52, −.33]`). The rule fabricated `−0.33`
# and silently corrected the paper. Its note that Table 8 rows 2bi/2bii carry
# the corruption is also wrong: those rows live in Table 9, and 2bi prints a
# DETACHED dash (`[−0.78, − 0.67]`), which the typographic path still repairs.
# The definition is KEPT so the evidence survives and nobody re-proposes it;
# tests/test_dropped_minus_ci_upper_recovery_real_pdf.py pins that nothing in
# docpluck/ calls it.
# §A R5 / B7 (NORMALIZATION_VERSION 1.9.36, 2026-06-30): recover a CI UPPER
# bound whose leading minus pdftotext/Camelot DROPPED (or detached into a stray
# en-dash). W0g (CI-pairing) and W0h (layout) repair a *coefficient* proven
# negative by its CI bracket — but they TRUST the bracket, so a minus dropped
# from the bracket's OWN upper bound is invisible to them. On tight-kerned PDFs
# that draw U+2212 in a symbol font, the upper bound's minus can be dropped while
# the lower bound keeps its minus, so a negative interval [-0.78, -0.66] is
# extracted as [-0.78, 0.67] — a sign flip that inverts the interval
# (chan_feldman_2025_cogemo Table 8, rows 2bi/2bii). This reaches the rendered
# .md through the table channels (the structured-table flatten sidecar AND the
# `<table>` HTML cell), so the recovery is a SHARED helper keyed on the numeric
# structural signature, applied in flatten (separate estimate/CI columns) and in
# cell_cleaning._html_escape (same-cell estimate+CI).
#
# Structural signature (general — NOT keyed on any paper/font identity): the
# row's point estimate is negative, the parsed CI straddles zero with a negative
# lower bound and a positive upper bound (lo < 0 < hi), AND negating the upper
# bound yields an interval that is valid for this estimate — monotonic
# (lo < -hi) and containing the estimate (lo <= est <= -hi) — AND that brackets
# the estimate far more plausibly than the as-parsed interval (the estimate sits
# in the OUTER half of the as-parsed interval but the INNER half of the flipped
# one, measured by distance from each interval's mid-point). This is the same
# estimate-containment invariant docpluck already uses for hyphen-glued CIs
# (flatten._resolve_hyphen_ci), promoted to the dropped-upper-bound case.
#
# Self-guarding against a LEGITIMATE zero-straddling null CI (e.g.
# d = -0.02, 95% CI [-0.19, 0.15] — a real null result in this same paper): a
# genuine zero-straddling interval has its estimate close enough to zero that
# negating the positive bound would EXCLUDE the estimate (-0.02 not in
# [-0.19, -0.15]), so the post-flip containment test fails and the bound is left
# untouched. Only an estimate far enough negative that the negated bound still
# contains it — the hallmark of a dropped minus on a one-sided negative
# interval — is corrected.
def recover_dropped_minus_ci_upper(
    estimate: float, lo: float, hi: float
) -> "float | None":
    """Return the corrected (negative) CI upper bound when ``hi`` lost its minus,
    else ``None``. See the module comment above for the structural signature and
    the self-guard against a legitimate zero-straddling CI."""
    if not (estimate < 0 and lo < 0 < hi):
        return None
    flipped_hi = -hi
    if not (lo < flipped_hi and lo <= estimate <= flipped_hi):
        return None
    parsed_half = (hi - lo) / 2.0
    flipped_half = (flipped_hi - lo) / 2.0
    if parsed_half <= 0 or flipped_half <= 0:
        return None
    parsed_offcentre = abs(estimate - (lo + hi) / 2.0) / parsed_half
    flipped_offcentre = abs(estimate - (lo + flipped_hi) / 2.0) / flipped_half
    if parsed_offcentre > 0.5 and flipped_offcentre < 0.5:
        return flipped_hi
    return None


# A self-contained "<signed estimate> … [<lo>, <hi>]" cell/clause: a leading
# signed point estimate (optionally `r = .73` / `−.32`, the bare APA decimal
# form), then — after any decoration (`***`, `<br>`, spaces) — the FIRST
# bracketed CI. The upper bound is split into a DETACHED dash run (en/em/hyphen
# separated from the digit by space — the `[−0.78,  –  0.67]` corruption), an
# ATTACHED sign glued to the digit (a genuine `−0.67`), and the magnitude. A
# bare magnitude with no attached sign (`[−0.52,  0.33]`) is the fully-dropped
# case. Sign chars accept ASCII hyphen AND U+2212. Groups: (1) est sign,
# (2) est magnitude, (3) whole bracket, (4) lo text, (5) detached dash run,
# (6) attached hi sign, (7) hi magnitude.
_CI_SIGN = r"[-−]"
_CI_DASH = r"[-−–—]"
# ReDoS fix, 2026-08-04. The decimal atom was `\d*\.\d+`, whose UNBOUNDED integer part
# is quadratic on a long digit run: at each of ~n start positions `\d*` consumes the
# whole remaining run and then backtracks one digit at a time hunting for a `.`. On the
# 10k-digit input of tests/test_edge_cases.py::test_regex_no_catastrophic_backtracking a
# single pass cost 0.49s (2.27s at 20k, ~4.6x per doubling) — which is what made that
# test fail intermittently, a real complexity defect rather than the load sensitivity it
# had been recorded as.
#
# Bounding the INTEGER part is what fixes it (1.68s -> 0.006s at n=20000, ~270x): the
# decoration gap and possessive quantifiers were both measured and are NOT the driver
# (bounding the gap alone left it at 1.6s; a bare `\d*\.\d+` in isolation costs MORE
# than the whole pattern). 20 integer digits is far beyond any real statistic, and the
# atom matches every real form identically (`0.72`, `.67`, `12.5`, `100.25`).
# Guarded by tests/test_ci_upper_dropped_redos.py.
_CI_DEC = r"\d{0,20}\.\d+"
_CI_UPPER_DROPPED_RE = re.compile(
    r"(?:[A-Za-z]+\s*=\s*)?(" + _CI_SIGN + r"?)\s*(" + _CI_DEC + r")"  # signed estimate
    r"[^\[\]\n]*?"                                              # decoration
    r"(\[\s*(" + _CI_SIGN + r"?\s*" + _CI_DEC + r")\s*,"        # [ lo ,
    r"\s*(" + _CI_DASH + r"\s+)?"                               # detached dash?
    r"(" + _CI_SIGN + r"?)(" + _CI_DEC + r")\s*\])"             # attached-sign hi ]
)


def recover_dropped_minus_ci_upper_in_text(text: str, _counter: list[int] | None = None) -> str:
    """Reattach a DETACHED minus to a CI UPPER bound inside a self-contained
    ``<estimate> … [lo, – hi]`` cell or clause (the body-text and table-cell
    surfaces). Only a dash the renderer actually emitted is reattached; an
    upper bound with no dash before it is passed through exactly as printed.
    No-op when no estimate-anchored bracket is present.

    ## Evidence: TYPOGRAPHIC only (the inferential arm was RETIRED, 2.4.146)

    * **TYPOGRAPHIC — kept.** The bracket carries a DETACHED DASH before its
      upper bound (``[−0.78,  –  0.67]``). The dash is a glyph on the page; the
      COMMA settles its reading: in ``[lo, – hi]`` the comma already occupies
      the separator role, so the dash can only be a sign that lost its kerning.
      ``_CI_UPPER_DROPPED_RE`` requires that comma. The monotonicity check
      (``lo < -hi``) is a well-formedness test on the RESULT, not estimate
      arithmetic. Recorded as ``ci_upper_minus_reattached_from_detached_dash``.
    * **INFERENTIAL — retired.** No dash, nothing on the page to point at, only
      estimate-containment arithmetic (``recover_dropped_minus_ci_upper``)
      saying the bound "should" be negative. It was kept on 2026-08-15 on the
      claim that `10.1080/02699931.2024.2434156` Table 9 row 2bii publishes
      ``−0.33``. **That claim was wrong.** Rasterized p13 (``pdftoppm -r 300``,
      re-read 2026-09-27) prints ``r = -.43  [−0.52, 0.33]`` — no minus on the
      upper bound — while Table 8 on the SAME page prints ``[−.52, −.33]``.
      The row is the authors' own typo, and the arithmetic was fabricating a
      minus the page does not print, silently correcting the paper (DP-17).
      Flagging an interval that looks wrong is ESCImate's and
      Scimeto's job; they hold the parsed statistic and have a UI. Pinned by
      tests/test_ci_upper_evidence_is_declared.py and
      tests/test_dropped_minus_ci_upper_recovery_real_pdf.py.
    """
    if not text or "[" not in text:
        return text

    def _fold(s: str) -> str:
        return (s or "").replace("−", "-").replace(" ", "")

    def _sub(m: "re.Match[str]") -> str:
        attached_sign = m.group(6) or ""
        # An attached minus (no intervening space) is a genuine sign → parse the
        # upper bound as negative so the `lo < 0 < hi` gate skips it. A DETACHED
        # dash (group 5) is a printed minus that lost its kerning: the magnitude
        # is parsed positive and the dash is reattached below.
        detached_dash = bool(m.group(5))
        hi_signed = ("-" if attached_sign in ("-", "−") else "") + m.group(7)
        try:
            lo = float(_fold(m.group(4)))
            hi = float(hi_signed)
        except ValueError:
            return m.group(0)
        if detached_dash and lo < 0 < hi and lo < -hi:
            # Typographic: reattach the dash the renderer emitted. The
            # monotonicity check (`lo < -hi`) is a well-formedness test on the
            # RESULT, not estimate arithmetic — it refuses to produce a bracket
            # that runs backwards, which would be a new defect rather than a
            # repair.
            record_fallback("ci_upper_minus_reattached_from_detached_dash",
                            detail=f"{m.group(3)}")
        else:
            # No dash on the page: pass through verbatim. The estimate-
            # containment arithmetic is inferential and is not consulted here
            # (retired 2.4.146 — see the docstring).
            return m.group(0)
        # Preserve the lower bound's original glyph (e.g. U+2212) verbatim,
        # stripping only interior spaces, so a corrected row's lo still matches
        # the sibling rows' display; emit the upper bound with a single minus
        # using the SAME minus glyph the lower bound uses (U+2212 if the lo is
        # U+2212-signed, else ASCII hyphen — keeps the bracket visually uniform).
        lo_txt = re.sub(r"\s+", "", m.group(4))
        minus = "−" if lo_txt.startswith("−") else "-"
        new_bracket = f"[{lo_txt}, {minus}{m.group(7)}]"
        _repaired = m.group(0).replace(m.group(3), new_bracket, 1)
        # COUNT THE SIGNS, NOT THE FIRINGS — and not the character delta either.
        # One bracket repaired can attach TWO minus signs (`[− 0.58, − 0.18]`),
        # so a per-firing count under-reports; and the delta is the WHITESPACE
        # normalisation, which only coincides with the sign count when there is
        # exactly one stray space per bound. Measured — the coincidence breaks:
        #
        #   [- 0.58, - 0.18]     delta 2   signs 2   <- the common shape, agrees
        #   [- 0.58 , - 0.18]    delta 3   signs 2   <- a space before the comma
        #   [- 0.58,   - 0.18]   delta 4   signs 2   <- extra spaces after it
        #
        # effectcheck publishes this key as `upstream_sign_rewrites`, so the
        # unit that matters to a reader is signs. It is now stated rather than
        # emergent — which is exactly what ESCImate's 2026-08-22 notice asked
        # for when it flagged that exactness "rests on a property of the RULES,
        # not of the metric".
        if _counter is not None:
            _counter[0] += _attached_minus_delta(m.group(0), _repaired)
        return _repaired

    return _CI_UPPER_DROPPED_RE.sub(_sub, text)


# v2.4.44 (NORMALIZATION_VERSION 1.9.8): decompose Latin typographic
# ligatures (ﬀ ﬁ ﬂ ﬃ ﬄ ﬅ ﬆ, U+FB00-FB06). pdftotext preserves these
# presentation-form glyphs verbatim, so words render as "conﬁdent" /
# "inﬂuence" — broken for search, word matching, and any downstream NLP.
# An explicit ASCII table is used (not a scoped NFKC pass): NFKC of U+FB05
# yields "ſt" with a non-ASCII LONG S, and meta-science output must stay
# ASCII. This is the SINGLE shared helper for all THREE text channels — the
# S3 body step (normalize_text, below), table-cell cleaning, and the render
# post-process. Table cells and figure/table captions bypass normalize_text
# entirely, so a body-only fix leaves them showing raw ligature glyphs.
_LIGATURE_MAP = {
    "ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl",
    "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st",
}
_LIGATURE_RE = re.compile("[ﬀ-ﬆ]")


# Greek transliteration comes from THE canonical table (`docpluck.symbols`). A
# second table once lived in `extract.py`'s SMP fallback and disagreed with this
# one on 9 of 9 shared letters, so the same chi-square left as `chi2` or `ch2`
# depending only on which extraction path ran. That fallback was retired
# 2026-09-24; this is now the only Greek table, which is the point.
from .symbols import (  # noqa: E402
    GREEK_TO_ASCII,
    GREEK_UPPER_AMBIGUOUS_TO_ASCII,
)

_GREEK_TRANSLATION = {ord(k): v for k, v in GREEK_TO_ASCII.items()}

# Standalone-token guard for the Latin-lookalike capitals — see the A5 comment.
_GREEK_AMBIGUOUS_UPPER_RE = re.compile(
    r"(?<![^\W\d_]|[-‐-―_.])["
    + "".join(GREEK_UPPER_AMBIGUOUS_TO_ASCII)
    + r"](?![^\W\d_]|[-‐-―_.])"
)


# A5 SUBSCRIPT LETTERS (v2.4.128, decision D6a) — the completion of a table that
# already mapped subscript DIGITS.
#
# A5 flattens the typographic forms publishers use into the ASCII downstream
# consumers parse. It did that for U+2080-U+2089 and stopped, so the subscript
# LETTER blocks passed through untouched and the most common effect size in
# psychology left as a mixed ASCII/Unicode token: `eta2` + a live U+209A. Nothing
# errors — effectcheck's fixed `(?:eta2p|eta_p2|...)` alternation simply misses
# it, and the row degrades from PASS (checked, .04) to OK (nothing was checked).
#
# Keyed on the BLOCK, not on the letters we happened to see in a corpus: the
# same "what is not on this list?" question that produced the A3/A3a defects in
# v2.4.127. U+1D66-U+1D6A are GREEK subscripts and take the Greek ASCII spelling
# A5 already uses for the base letters — a subscript beta is not the letter 'b',
# and renaming it would silently change which statistic the token names.
# A5 EXPONENT GUARD (v2.4.128) — a superscript run after a DIGIT is never fused.
#
# A5 flattens superscript digits to ASCII so downstream regexes can match
# `eta2`/`chi2`. After a LETTER that is exactly right: `η²` is one symbol whose
# flat spelling is `eta2`. After a DIGIT it is an EXPONENT, and flattening fuses
# it into the mantissa:
#
#     'leucocyte count (×10⁹/L)'   ->   'x109/L'      nine orders of magnitude
#     '∼5×10⁶ possible'            ->   '5x106'
#     'p < .001¹'                  ->   '.0011'       a different p-value
#
# The 2026-08-13 findings note (internal) examined these exact tokens when rejecting decision
# D4's "delete citation superscripts" option — "deleting the 9 loses nine orders
# of magnitude" — and the reasoning was right. But it measured a PROPOSED rule
# while this SHIPPED one was already doing equivalent damage to the same tokens.
# The hazard was named; the existing behaviour was never tested against it.
#
# Caret notation rather than "leave the glyph": it is flat ASCII, unambiguous,
# and already what the consumer produces internally — effectcheck's normalizer
# folds Unicode superscripts to carets before its extraction regexes run.
#
# STATED RESIDUAL: `N = 42³` may be a footnote marker rather than 42-cubed, and
# the text channel cannot decide. `42^3` keeps both readings recoverable where
# `423` destroys them — the same principle A3 applies to an ambiguous comma.
_SUPERSCRIPT_TO_ASCII = {
    0x2070: "0", 0x00B9: "1", 0x00B2: "2", 0x00B3: "3", 0x2074: "4",
    0x2075: "5", 0x2076: "6", 0x2077: "7", 0x2078: "8", 0x2079: "9",
    0x207A: "+", 0x207B: "-",
}
_SUPERSCRIPT_EXPONENT_RE = re.compile(
    r"(?<=\d)([⁰¹²³⁴-⁹⁺⁻]+)"
)


def _superscript_run_to_caret(m: "re.Match[str]") -> str:
    return "^" + m.group(1).translate(_SUPERSCRIPT_TO_ASCII)


# THE NUMERIC-TUPLE GUARD WAS HERE AND IS DELETED (v2.4.130, 2026-08-14).
#
# `_NUMERIC_RUN_RE`, `_THOUSANDS_GROUPED_RE`, `_NUMERIC_RUN_WINDOW`,
# `_in_numeric_tuple`, `_VALUE_END_MARKERS` and `_a3c_leading_zero_sub` all
# existed to stop A3a and A3c from mangling a comma-separated integer run. Both
# of those rules are now deleted, so the guard has nothing left to guard and is
# removed with them rather than left standing as dead code the next reader
# re-enables (the A3d precedent).
#
# THE KNOWLEDGE IT CARRIED, kept because the corpus sites are real and were
# expensive to find. Every one of these is now preserved by DEFAULT, because
# nothing rewrites a comma-separated integer run any more:
#
#     10.1177/0146167210380928 p13   a reference-list URL
#       'http://content.time.com/time/specials/article/0,9171,1848755,00.html'
#       A3c read `0,9171` as a leading-zero decimal and emitted a URL that 404s.
#     collabra.320                   an RGB stimulus specification
#       'purple (128,0,128), orange (255,165,0)'
#       A3a fused `255,165` into `255165` and A3c read `0,128` as a decimal —
#       two rules destroying one construct, so a replication built from this
#       text would show participants different colours.
#     nat_comms_2                    an interquartile range beside a median
#       '148 (52,272)' fused to '148 (52272)', one fictional number, while the
#       adjacent row '8 (4,14)' survived: one table, two spellings.
#     an ISBN comma form  978,0,306,40615,7   and an ML tensor shape.
#
# The lesson the guard taught, which outlives it: telling a tuple from a
# thousands-grouped number needs a POSITIVE signature (a grouped NUMBER has
# every group after the first exactly three digits), never an exclusion list —
# an enumeration is never complete, and that incompleteness is this module's
# recurring failure mode. Retained in
# tests/test_numeric_tuple_and_terminator.py as pass-through assertions.
# A run of subscript characters, with the word character it attaches to.
# Built from the canonical table so it cannot drift from what A5 maps.
_SUBSCRIPT_RUN_RE = re.compile(
    r"(?P<lead>\w)?(?P<run>[" + "".join(
        __import__("docpluck.symbols", fromlist=["x"]).SUBSCRIPT_TO_ASCII
    ) + r"]+)"
)


def _subscript_run_to_ascii(m: "re.Match[str]") -> str:
    """A subscript RUN becomes `_` + its ASCII, joined to what precedes it.

    One underscore per run, not per character, so `BF01` reads `BF_01`. The
    underscore is inserted only when the run follows a word character — there is
    nothing to separate otherwise.
    """
    from .symbols import SUBSCRIPT_TO_ASCII

    body = "".join(SUBSCRIPT_TO_ASCII.get(c, c) for c in m.group("run"))
    return (m.group("lead") + "_" + body) if m.group("lead") else body


_SUBSCRIPT_LETTER_MAP = {
    # Latin subscripts, U+2090-U+209C (complete block)
    0x2090: "a", 0x2091: "e", 0x2092: "o", 0x2093: "x",
    0x2094: "e",   # SCHWA — 'e' is its conventional ASCII transliteration
    0x2095: "h", 0x2096: "k", 0x2097: "l", 0x2098: "m",
    0x2099: "n", 0x209A: "p", 0x209B: "s", 0x209C: "t",
    # Phonetic Latin subscripts, U+1D62-U+1D65
    0x1D62: "i", 0x1D63: "r", 0x1D64: "u", 0x1D65: "v",
    # Greek subscripts, U+1D66-U+1D6A — spelled out, as A5 spells their bases
    0x1D66: "beta", 0x1D67: "gamma", 0x1D68: "rho",
    0x1D69: "phi", 0x1D6A: "chi",
}


def decompose_ligatures(text: str) -> str:
    """Decompose Latin typographic ligatures (U+FB00-FB06) to ASCII."""
    if not text:
        return text
    return _LIGATURE_RE.sub(lambda m: _LIGATURE_MAP[m.group(0)], text)


# ── PUA glyph recovery — Adobe Symbol font (shared, v2.4.54) ───────────────
# Some PDF/DOCX producers embed the Adobe "Symbol" font with no ToUnicode
# CMap, so pdftotext / mammoth surface each glyph as a Private-Use-Area
# codepoint U+F000+<symbol-byte> — β reads as U+F062, χ as U+F063, • as
# U+F0B7 (e.g. efendic-style "χ²(1) = 0.34" arriving as a raw  2(1)).
# A PUA codepoint is never a legitimate character in extracted academic text
# — it carries no Unicode identity, it is purely a font-encoding artifact —
# so mapping the Adobe Symbol StandardEncoding (a fixed, decades-stable
# standard) back to real Unicode is a zero-false-positive, fully general
# recovery keyed on the structural signature "codepoint in the Symbol-font
# PUA block U+F020-F0FF". Greek stays Greek (CLAUDE.md hard rule 4 — the A5
# step transliterates β→"beta" for ASCII-form callers; the rendered .md keeps
# β). SHARED by all three text channels: normalize_text's W0e step (body),
# tables/cell_cleaning (Camelot layout channel) and the render post-process
# (caption / fenced-table / raw-text surfaces), so no Symbol-PUA glyph
# reaches any output view. The lowercase-Greek block follows the Symbol
# typist mnemonic — key 'b'→β, 'c'→χ, 'd'→δ, 'h'→η, 'm'→μ, 'p'→π, 's'→σ …
_SYMBOL_BYTE_TO_CHAR: dict[int, str] = {
    # ASCII-shared punctuation + digits (Symbol shares these positions)
    0x20: " ", 0x21: "!", 0x23: "#", 0x25: "%", 0x26: "&", 0x28: "(",
    0x29: ")", 0x2B: "+", 0x2C: ",", 0x2E: ".", 0x2F: "/",
    0x30: "0", 0x31: "1", 0x32: "2", 0x33: "3", 0x34: "4",
    0x35: "5", 0x36: "6", 0x37: "7", 0x38: "8", 0x39: "9",
    0x3A: ":", 0x3B: ";", 0x3C: "<", 0x3D: "=", 0x3E: ">", 0x3F: "?",
    0x5B: "[", 0x5D: "]", 0x5F: "_", 0x7B: "{", 0x7C: "|", 0x7D: "}",
    # uppercase Greek (0x41-0x5A)
    0x41: "Α", 0x42: "Β", 0x43: "Χ", 0x44: "Δ", 0x45: "Ε", 0x46: "Φ",
    0x47: "Γ", 0x48: "Η", 0x49: "Ι", 0x4A: "ϑ", 0x4B: "Κ", 0x4C: "Λ",
    0x4D: "Μ", 0x4E: "Ν", 0x4F: "Ο", 0x50: "Π", 0x51: "Θ", 0x52: "Ρ",
    0x53: "Σ", 0x54: "Τ", 0x55: "Υ", 0x56: "ς", 0x57: "Ω", 0x58: "Ξ",
    0x59: "Ψ", 0x5A: "Ζ",
    # lowercase Greek (0x61-0x7A)
    0x61: "α", 0x62: "β", 0x63: "χ", 0x64: "δ", 0x65: "ε", 0x66: "φ",
    0x67: "γ", 0x68: "η", 0x69: "ι", 0x6A: "ϕ", 0x6B: "κ", 0x6C: "λ",
    0x6D: "μ", 0x6E: "ν", 0x6F: "ο", 0x70: "π", 0x71: "θ", 0x72: "ρ",
    0x73: "σ", 0x74: "τ", 0x75: "υ", 0x76: "ϖ", 0x77: "ω", 0x78: "ξ",
    0x79: "ψ", 0x7A: "ζ",
    # math operators / relations
    0x22: "∀", 0x24: "∃", 0x27: "∋", 0x2A: "∗", 0x2D: "−",
    0x40: "≅", 0x5C: "∴", 0x5E: "⊥", 0x60: "‾", 0x7E: "∼",
    0xA1: "ϒ", 0xA2: "′", 0xA3: "≤", 0xA4: "⁄", 0xA5: "∞", 0xA6: "ƒ",
    0xA7: "♣", 0xA8: "♦", 0xA9: "♥", 0xAA: "♠",
    0xAB: "↔", 0xAC: "←", 0xAD: "↑", 0xAE: "→", 0xAF: "↓",
    0xB0: "°", 0xB1: "±", 0xB2: "″", 0xB3: "≥", 0xB4: "×", 0xB5: "∝",
    0xB6: "∂", 0xB7: "•", 0xB8: "÷", 0xB9: "≠", 0xBA: "≡", 0xBB: "≈",
    0xBC: "…", 0xBF: "↵",
    0xC0: "ℵ", 0xC1: "ℑ", 0xC2: "ℜ", 0xC3: "℘", 0xC4: "⊗", 0xC5: "⊕",
    0xC6: "∅", 0xC7: "∩", 0xC8: "∪", 0xC9: "⊃", 0xCA: "⊇", 0xCB: "⊄",
    0xCC: "⊂", 0xCD: "⊆", 0xCE: "∈", 0xCF: "∉",
    0xD0: "∠", 0xD1: "∇", 0xD2: "®", 0xD3: "©", 0xD4: "™", 0xD5: "∏",
    0xD6: "√", 0xD7: "⋅", 0xD8: "¬", 0xD9: "∧", 0xDA: "∨", 0xDB: "⇔",
    0xDC: "⇐", 0xDD: "⇑", 0xDE: "⇒", 0xDF: "⇓", 0xE0: "◊",
    0xE2: "®", 0xE3: "©", 0xE4: "™", 0xE5: "∑",
    # extensible bracket / paren / brace / integral pieces
    0xE1: "⟨", 0xE6: "⎛", 0xE7: "⎜", 0xE8: "⎝", 0xE9: "⎡", 0xEA: "⎢",
    0xEB: "⎣", 0xEC: "⎧", 0xED: "⎨", 0xEE: "⎩", 0xEF: "⎪", 0xF1: "⟩",
    0xF2: "∫", 0xF3: "⌠", 0xF5: "⌡", 0xF6: "⎞", 0xF7: "⎟", 0xF8: "⎠",
    0xF9: "⎤", 0xFA: "⎥", 0xFB: "⎦", 0xFC: "⎫", 0xFD: "⎬", 0xFE: "⎭",
}
_SYMBOL_PUA_MAP: dict[str, str] = {
    chr(0xF000 + _b): _c for _b, _c in _SYMBOL_BYTE_TO_CHAR.items()
}
# CMEX10 / Computer-Modern extensible square-bracket pieces. pdftotext and
# pdfplumber both surface these as U+F8EE-F8FB PUA codepoints (font
# *+CMEX10, the TeX math-extension font); glyph geometry confirms the
# assignment -- the left column F8EE/F8EF/F8F0 are the upper-corner /
# extension / lower-corner of a tall left square bracket, F8F9/F8FA/F8FB
# the right -- so they map to the Unicode Miscellaneous-Technical
# bracket-piece block U+23A1-U+23A6.
_SYMBOL_PUA_MAP.update({
    chr(0xF8EE): chr(0x23A1), chr(0xF8EF): chr(0x23A2), chr(0xF8F0): chr(0x23A3),
    chr(0xF8F9): chr(0x23A4), chr(0xF8FA): chr(0x23A5), chr(0xF8FB): chr(0x23A6),
})
# Symbol-font PUA block U+F020-F0FF plus the CMEX extensible-bracket pieces.
_SYMBOL_PUA_RE = re.compile(
    "[" + chr(0xF020) + "-" + chr(0xF0FF) + chr(0xF8EE) + "-" + chr(0xF8FB) + "]"
)


def recover_pua_glyphs(text: str) -> str:
    """Recover Adobe-Symbol-font glyphs surfaced as Private-Use codepoints.

    pdftotext / mammoth emit a Symbol-font glyph that has no ToUnicode CMap as
    ``U+F000 + <symbol-byte>`` (β→U+F062, χ→U+F063, •→U+F0B7). Each is mapped
    back to real Unicode via the fixed Adobe Symbol StandardEncoding. A PUA
    codepoint at an unassigned Symbol position — or outside the Symbol block —
    is left untouched, never guessed. No-op when the text holds no
    Symbol-block PUA codepoint.
    """
    if not text or not _SYMBOL_PUA_RE.search(text):
        return text
    return _SYMBOL_PUA_RE.sub(
        lambda m: _SYMBOL_PUA_MAP.get(m.group(0), m.group(0)), text
    )


# S5a / S5b WERE HERE -- `recover_fffd_comparison_operators` and its regexes, which rewrote
# U+FFFD from the surrounding text (to `eta` before `2 =`, and to `>=` / `<=` before a number).
# RETIRED 2026-09-25 by owner decision. Both decided on INFERENTIAL evidence (they received
# only `text: str`, never the glyph's font or slot), and over all 9,988 repository PDFs they
# fired 20 times in 6 papers: 15 correct, all in one paper (10.1371/journal.pmed.1004323),
# and 5 wrong -- a HAL cover page's blank bracket before a DOI became `<=` / `>=`, via a
# fallback that copied whichever operator the document used elsewhere. S5a never fired.
# U+FFFD now passes through and is counted (quality `n_replacement_chars`).
# Decided by the maintainer 2026-09-25.


def normalize_text(
    text: str,
    level: NormalizationLevel,
    *,
    layout=None,
    table_regions: list[dict] | None = None,
    preserve_math_glyphs: bool = False,
    dropped_minus_layout=None,
    _operator_glyph_layout=None,
) -> tuple[str, NormalizationReport]:
    """Apply the normalization pipeline, and report what it silently did.

    Thin wrapper over :func:`_normalize_text` that holds a
    :class:`telemetry.fallback_scope` open across the whole pipeline and attaches
    the result to ``report.fallbacks`` / ``report.fallback_details``. Without it
    every `record_fallback` inside normalization — including W0h/W0m's
    ambiguous-pairing REFUSALS — is write-only, because this function runs after
    ``extract_pdf_structured`` has already returned its own telemetry.

    See :func:`_normalize_text` for the arguments.
    """
    with fallback_scope() as fb:
        out, report = _normalize_text(
            text,
            level,
            layout=layout,
            table_regions=table_regions,
            preserve_math_glyphs=preserve_math_glyphs,
            dropped_minus_layout=dropped_minus_layout,
            _operator_glyph_layout=_operator_glyph_layout,
        )
        # A blank result is a failure, never an empty paper (ESCImate 2026-11-16:
        # a Word file normalized to "" with no event). The step guard in `_track`
        # sees only texts of 1,000+ characters; this covers every length.
        if text.strip() and not out.strip():
            record_fallback("normalized_text_empty", detail=f"{len(text)}->{len(out)}")
    report.fallbacks = dict(fb.counters)
    report.fallback_details = fb.details
    return out, report


#: A line that is nothing but a printed VALUE -- a number, possibly signed,
#: bracketed, percentaged, or carrying significance asterisks. Deliberately
#: narrow: it must contain a digit and nothing that is not part of a numeric
#: presentation, so a sentence containing a number does not match.
#: APA leading-dot values (`.35`, `-.35`, `<.001`) count: before
#: 2026-11-13 they did not, so a label above one read as not value-followed.
#: How many lines below a repeated line its "immediate neighbour" may sit,
#: blank lines and bare page breaks passed over. One window for both votes.
_NEIGHBOUR_LOOKAHEAD = 4
_VALUE_ONLY_LINE = re.compile(r"^[\[\(<>=+−-]*\s*\.?\d[\d.,%*\s\]\)]*$")


def _value_followed_fraction(
    lines: list[str], positions: list[int], ignore: frozenset[str] = frozenset()
) -> float:
    """Share of a repeated line's occurrences immediately followed by a VALUE.

    THE DISCRIMINATOR BETWEEN A TABLE ROW LABEL AND A PUBLISHER OVERLAY, and
    it is TYPOGRAPHIC -- it reads what the renderer actually placed on the next
    line, never what a number ought to be. A row label is followed by the
    number it labels, so deleting the label orphans that number; rule 0g names
    that exact harm ("delete FURNITURE, never DATA"). An overlay is followed by
    whatever the page happened to hold.

    Measured 2026-09-01 (`scratchpad/neighbour.py`), real documents first:

        Author Manuscript   ieee_access_2       0 of 220   0.00
        Author Manuscript   ieee_access_alt     2 of  92   0.02
        Author Manuscript   collabra.19525      2 of 112   0.02
        Number of trained architectures         5 of   5   1.00
        Performance metric  ieee_access_5       7 of   9   0.78
        adversarial spread table, 4 per page   20 of  20   1.00

    Blank lines and a bare page break are skipped rather than counted, because
    pdftotext puts both between a label and its value; the search stops at the
    first line carrying content, so only the IMMEDIATE neighbour votes.

    Returns 0.0 for an empty occurrence list -- a line with no occurrences
    cannot be a row label, and the caller's other gates decide it.
    """
    if not positions:
        return 0.0
    hits = 0
    for i in positions:
        # Up to 4 lines ahead: label / blank / blank / value is one neighbour
        # (the 2-line window returned "not followed" for it).
        for j in range(i + 1, min(i + 1 + _NEIGHBOUR_LOOKAHEAD, len(lines))):
            nxt = lines[j].strip().strip(PAGE_BREAK).strip()
            if not nxt:
                continue
            if nxt in ignore and j > i + 1:
                # A verified page number set off by a blank line is not the
                # value a label labels. Glued directly under the line it is that
                # line's value, whatever its digits (consult 2026-10-08, Sonnet:
                # a token set is values, not positions; `Number of participants`
                # / `4` in a 12-page paper).
                continue
            if _VALUE_ONLY_LINE.match(nxt):
                hits += 1
            break
    return hits / len(positions)


def _shared_follower(
    lines: list[str], positions: list[int], stripped: set[str] = frozenset()
) -> tuple[str, float]:
    """How often a repeated line is followed by the SAME continuation.

    A wrapped caption printed under several figures repeats as a BLOCK: its
    first line and its continuation repeat together. A running header does not:
    the next line is whatever body text the page holds. If the strip took the
    first line and left the continuation, every copy after the first would
    open mid-sentence with its subject deleted.

    Measured 2026-10-28 on `ieee_access_2` (10 IEEE corpus PDFs; the caption of
    its Figures 6-29): `RRMSE percentage across parameter ranges of [0, 1] for
    each respective parameter with γ` occurs 24 times on 24 pages, at most once
    per page, so the once-per-page arm took 23 copies and 23 captions began
    `the y-axis of each subfigure, β the x-axis ...`. The continuation opens
    with the same words in 24 of 24 copies; its TAIL differs between copies,
    because earlier steps rewrap it, which is why the key is the opening
    characters and not the whole line.

    Followers that are themselves in ``stripped`` cast no vote: a two-line
    running header goes as a pair, and PMC's `Author Manuscript` overlay
    sitting under a header is furniture under furniture.

    Same skipping as :func:`_value_followed_fraction`: blank lines and a bare
    page break are passed over, and the first line with content decides.
    Returns ``(key, share)``; ``("", 0.0)`` when nothing votes.
    """
    if not positions:
        return "", 0.0
    followers: collections.Counter[str] = collections.Counter()
    for i in positions:
        # The same window as `_value_followed_fraction` (consult round 2,
        # 2026-11-13: this one stopped after 2 lines, so a caption whose
        # continuation sat under two blank lines cast no vote and lost it).
        for j in range(i + 1, min(i + 1 + _NEIGHBOUR_LOOKAHEAD, len(lines))):
            nxt = lines[j].strip().strip(PAGE_BREAK).strip()
            if not nxt:
                continue
            if nxt not in stripped:
                followers[nxt[:_FOLLOWER_KEY_CHARS]] += 1
            break
    if not followers:
        return "", 0.0
    key, n = followers.most_common(1)[0]
    return key, n / len(positions)


_FOLLOWER_WORD_RE = re.compile(r"[^\W\d_]{2,}")
_FOLLOWER_URL_RE = re.compile(r"(?i)^\s*(?:https?://|www\.|doi[:.\s])")


def _is_prose_follower(key: str) -> bool:
    """True when a follower's opening carries a word, so it can continue a passage.

    Measured 2026-10-28 over the 125-PDF test corpus, on the lines guard (d)
    refused to strip before this check existed: 12 papers.
      CONTENT, 3 papers: the ieee_access_2 caption (follower `the y-axis of
      each subfigure`, also 10.1109/access.2025.3645087); the row labels
      `Race (reference: White)` -> `Black`, `Age (reference: 25-34 years)` ->
      `35-44 years` and `Average weekly paid work hours` -> `Log weekly
      earning` in 10.1177/23780231251314667, each the row label of five
      separate tables (Tables 4, 5A, 5B, 5C and one on page 28).
      FURNITURE, 9 papers: a second furniture line that a content guard had
      spared. BMC's `https://doi.org/10.1186/...` under the running head (5),
      Scientific Reports' `(2023) 13:23018 |` under `Vol:.(1234567890)` (3;
      the year-in-parentheses guard spares it), and a lone `|` (1).
    HELD-OUT CHECK, same day: 100 PDFs strided from the article repository,
    none in the test corpus. Guard (d) fired in 2. One is content: the legend
    entries `Unaggregated data` / `Aggregated data` under six figures of
    10.1177/09567976211046884. One is furniture, kept: Science Advances'
    footer `Squazzoni et al., Sci. Adv. 2021; 7 : eabd0299` over the date line
    `6 January 2021` (10.1126/sciadv.abd0299), which is under 15 characters and
    so never a strip candidate. Over both samples: 4 papers fired, 3 correct,
    1 kept a footer in every copy (visible, reversible). Requiring a follower
    of 15+ characters would drop that footer but delete the row labels
    `Race (reference: White)` (follower `Black`) again, so it is not done.

    In the fitting sample no furniture follower carried a word outside a URL and
    every content follower carried at least one. That is an observation on
    this corpus and a held-out sample, not a property of furniture: the check
    was fitted to it. A URL or DOI line is treated as furniture whatever words
    it spells.
    """
    if _FOLLOWER_URL_RE.match(key):
        return False
    return bool(_FOLLOWER_WORD_RE.search(key))


#: Opening characters of a follower that must match for two copies of a
#: repeated line to count as one repeated passage. 30 characters is about five
#: words: long enough that body text after a running header does not collide by
#: chance, short enough to survive a rewrap of the follower's tail.
_FOLLOWER_KEY_CHARS = 30


def _normalize_text(
    text: str,
    level: NormalizationLevel,
    *,
    layout=None,
    table_regions: list[dict] | None = None,
    preserve_math_glyphs: bool = False,
    dropped_minus_layout=None,
    _operator_glyph_layout=None,
) -> tuple[str, NormalizationReport]:
    """Apply normalization pipeline at the specified level.

    When `layout` is provided (a docpluck.extract_layout.LayoutDoc), the
    F0 step strips footnotes/running-headers/footers using PDF layout info
    and populates report.footnote_spans + report.page_offsets.

    When `table_regions` (a list of ``{"page": int, "bbox": (x0, top, x1, bottom)}``)
    is provided alongside `layout`, F0 will not strip lines whose y-range falls
    inside any table region — preserving table footnotes (e.g. ``Note. *p < .05.``)
    that would otherwise be misclassified as page footnotes.

    When `preserve_math_glyphs=True` (default False), the A5 step that
    transliterates Greek letters (β→"beta", δ→"delta", η²→"eta2", etc.) and
    math operators (×→"x", ≥→">=", ²→"2", ₀→"0", etc.) is SKIPPED. This is
    the correct setting for the rendered-markdown user output: every glyph
    that appears in the source PDF is preserved verbatim in the .md (subject
    only to U+2212→hyphen per CLAUDE.md L004 — the single documented
    Unicode→ASCII conversion). Default False preserves backward-compatible
    behavior for callers that depend on ASCII-form stat tokens (D5 audit
    suite, statistical pattern matching). Established 2026-05-14 from the
    Phase-5d AI-gold audit, 2026-05-14 (findings G2/G7/G12/G21).

    When `dropped_minus_layout` is provided (a LayoutDoc), the W0h step recovers
    dropped-minus coefficients that have NO confidence interval (so W0g cannot
    reach them) by reading the surviving `(cid:N)` minus glyph from the layout
    channel. It is a SEPARATE param from `layout` on purpose: the section
    pipeline runs the text channel only (F0 stays off), so we thread just this
    one targeted layout signal through without enabling the full F0 strip.

    `_operator_glyph_layout` (a full LayoutDoc) feeds the W0s operator-glyph
    repair ONLY -- no F0, no W0h family. Used by the public `extract_sections`
    so its text carries the same proven `=`/`-` as `extract_to_dir`.
    """
    if level == NormalizationLevel.none:
        report = NormalizationReport(level="none")
        if layout is not None:
            report.page_offsets = layout.page_offsets
        # The counter must describe the string it is returned ALONGSIDE, on
        # every path. This early return used to skip it, so `none` reported 0
        # residual control characters while handing back text that held them —
        # a consumer gating on `residual_control_chars == 0` would have read
        # that as clean. A provenance field that is right on two paths and
        # silently wrong on the third is worse than no field at all.
        report.residual_control_chars = len(_NONSPACE_CTRL_RE.findall(text))
        return text, report

    report = NormalizationReport(level=level.value)
    if layout is not None:
        report.page_offsets = layout.page_offsets
    t = text
    # Pagination is decided HERE, while the page breaks still exist; the strip
    # step far below and the repeated-line gate both read this one verdict.
    # Decided on the text S6u will hand on: a DOI continuation line `22`
    # (`collabra.371` / `22`) is a bare-integer line in the raw text and is gone
    # after S6u, so a verdict counted on the raw text goes stale for page 22 and
    # leaves the real page number in (10.1525/collabra.77608 pages 5 and 22).
    _pagination = _pagination_verdict(_rejoin_broken_urls(text))
    _page_number_tokens = _pagination.tokens if _pagination else frozenset()

    # ── W0s (2026-09-27, owner decision "B"): an OPERATOR GLYPH the text layer
    # labels as a digit. `10.5465/amj.2016.1196` draws `=` and `−` in a separate
    # font whose character map says `5` and `2`, so every extractor reads
    # `t 5 20.63` where the page prints `t = −0.63`. Corrected ONLY where two
    # signals of different physical origin agree -- the declared font (a
    # five-glyph repertoire beside a text font) and the RENDERED ink (a bar,
    # rasterized by poppler) -- and only in a word whose every layout instance
    # carries the proven glyph at the same place. See `glyph_evidence`.
    # FIRST, before any step rewrites a token the layout must be matched against.
    # `_operator_glyph_layout` runs W0s ALONE -- for a caller (the public
    # `extract_sections`) that must keep F0 and the W0h family off.
    _w0s_layout = next((lay for lay in (dropped_minus_layout, layout, _operator_glyph_layout)
                        if lay is not None), None)
    if _w0s_layout is not None:
        from .glyph_evidence import apply_to_document_text
        before = t
        t, _w0s_fixed, _w0s_refused = apply_to_document_text(t, _w0s_layout)
        report._track("W0s_operator_glyph_layout", before, t,
                      "operator_glyphs_recovered", count=_w0s_fixed)
        if _w0s_refused:
            record_fallback("operator_glyph_refused_in_text", detail=str(_w0s_refused))

    # ── NFC composition (Cycle 15c, G15 — combining-char split fix) ───
    # pdftotext sometimes emits author names with combining accents in NFD
    # decomposed form ("Förster", "Potočnik") or with a stray space
    # between base and combining mark ("Fö rster" → "Fö rster").
    # NFC composition recombines them into precomposed code points (Förster,
    # Potočnik). Safe to run at the top of the pipeline because all downstream
    # regex patterns operate on precomposed glyphs.
    import unicodedata
    # First squash any space between a base letter and an immediately-following
    # combining diacritic (the "Fö rster" → "Förster" case observed in amj_1
    # v2.4.28 audit). This relies on pdftotext's specific corruption pattern.
    t = re.sub(r"([A-Za-z])\s+([̀-ͯ])", r"\1\2", t)
    # Then NFC-compose to merge base+combining into precomposed (Fö → Förster
    # only works if Fö is precomposed; NFC handles the Potočnik case).
    t = unicodedata.normalize("NFC", t)

    # ── S0h (2026-10-27): U+00AD that IS the document's printed hyphen ──
    # Class: REPAIR (ours) -- the page prints a hyphen; its font encodes it as
    # U+00AD, which extraction would otherwise drop as a soft hyphen.
    # S6 strips U+00AD as an invisible soft hyphen. Some PDFs map their visible
    # hyphen-minus glyph to U+00AD: 10.1126/science.aac4716 prints
    # `1359-1366`, `high-powered`, R's `<-` and table values `-0.327`, and
    # pdftotext gives every one as U+00AD (315 word-internal, zero U+002D), so
    # the strip produced `13591366` and `0.327`. Decided per DOCUMENT, never
    # per site: a real invisible soft hyphen (`Amer<U+00AD>ican`, printed
    # `American`) sits in documents that print U+002D for their hyphens. See
    # `_soft_hyphen_is_the_hyphen_glyph`.
    before = t
    _s0h_n = 0
    if _soft_hyphen_is_the_hyphen_glyph(t):
        _s0h_n = t.count("\u00AD")
        t = t.replace("\u00AD", "-")
    report._track("S0h_soft_hyphen_is_hyphen_glyph", before, t,
                  "soft_hyphens_as_hyphen", count=_s0h_n)

    # ── C0: line-final BACKSPACE strip (NORMALIZATION_VERSION 1.9.58) ───
    # Runs BEFORE F0 on purpose. `_key()` has discarded this character since
    # v1.9.57 so that F0's text side could match its layout-channel twin;
    # doing the same to the emitted text is what makes the comparison key and
    # the output ONE rule instead of two. See `_strip_furniture_controls` for
    # why the class is one character wide and not `_NONSPACE_CTRL_RE`.
    before = t
    t = _strip_furniture_controls(t)
    report._track("C0_furniture_control_strip", before, t, "furniture_controls_stripped")

    # Snapshot raw page-number set before any mutation — R2 needs lines that
    # match `^\s*\d+\s*$` in the original extraction.
    _raw_page_numbers = _detect_recurring_page_numbers(text)

    # ── F0: Layout-aware running-header/footer + footnote strip ─────────
    # Requires a LayoutDoc from extract_pdf_layout. When present, strips
    # repeating running headers/footers and moves footnotes to an appendix
    # section after "\n\f\f\n". Populates report.footnote_spans +
    # report.footnote_texts (the captured footnote strings, parallel).
    if layout is not None:
        before_f0 = t
        t, footnote_spans, footnote_texts = _f0_strip_running_and_footnotes(
            t, layout, table_regions=table_regions
        )
        report.footnote_spans = tuple(footnote_spans)
        report.footnote_texts = tuple(footnote_texts)
        report.steps_applied.append("F0")
        if footnote_spans or t != before_f0:
            report.steps_changed.append("F0")

    # ── H0: document-header banner-line strip (NORMALIZATION_VERSION 1.8.0) ─
    # Note: H1 (hyphen-broken-word rejoin) is NOT applied here — the library's
    # S7 step below already removes column-wrap hyphens. H1 lives in
    # docpluck/render.py, where it runs on already-rendered markdown to
    # re-knit real compound words (e.g. Meta-Processes) split across caption
    # line wraps after S7 has handled the common case.
    before = t
    t = _strip_document_header_banners(t)
    report._track("H0_header_banner_strip", before, t, "header_banners_stripped")

    # ── T0: TOC dot-leader paragraph strip (NORMALIZATION_VERSION 1.8.0) ────
    before = t
    t = _strip_toc_dot_leader_block(t)
    report._track("T0_toc_dot_leader_strip", before, t, "toc_paragraphs_stripped")

    # ── P0: page-footer / running-header line strip (NORMALIZATION_VERSION 1.8.0) ─
    before = t
    t = _strip_page_footer_lines(t)
    report._track("P0_page_footer_strip", before, t, "page_footer_lines_stripped")

    # ── P0r: repetition-driven running-header strip (NORMALIZATION_VERSION 1.9.22) ─
    # Strips short lines that repeat ≥3 times AND match one of the 5
    # running-header / page-footer shape signatures (all-caps banner,
    # all-caps author-pair-AND, mixed-case author-pair-and, journal-DOI-
    # date footer, journal+issue-proof header). Also strips them as a
    # leading prefix on welded body lines. See _strip_recurring_running_
    # headers docstring for the 2026-05-23 cycle-2 origin.
    before = t
    t = _strip_recurring_running_headers(t)
    report._track("P0r_recurring_running_header_strip", before, t, "recurring_running_headers_stripped")

    # ── P0y: bare-year verso running head at the top of a page (NORMALIZATION_VERSION 1.9.77) ─
    before = t
    t = _strip_page_top_running_year(t)
    report._track(
        "P0y_page_top_running_year_strip", before, t, "page_top_running_years_stripped",
        count=len(_P0Y_PAGE_TOP_YEAR.findall(before)) - len(_P0Y_PAGE_TOP_YEAR.findall(t)),
    )

    # ── P1: front-matter metadata-leak paragraph strip (NORMALIZATION_VERSION 1.8.4) ─
    # Drops orphan acknowledgments / license / "previous version" / supplemental
    # -data / truncated-affiliation / bare-running-header paragraphs that
    # pdftotext serializes mid-Introduction via right-column reading order.
    # Position-gated to the first ~16% of the document so the legitimate
    # Acknowledgments / Funding / Affiliations sections at the END are
    # preserved. See _strip_frontmatter_metadata_leaks docstring for the
    # cross-publisher pattern coverage.
    before = t
    t = _strip_frontmatter_metadata_leaks(t)
    report._track("P1_frontmatter_metadata_leak_strip", before, t, "frontmatter_leaks_stripped")

    # ── H0b: lowercase letter-spaced display-label collapse (NORMALIZATION_VERSION 1.9.1) ─
    # Elsevier letter-spaced "a r t i c l e / i n f o / a b s t r a c t" box
    # labels. Runs pre-sectioning so the recovered "abstract" heads its section.
    before = t
    t = _rejoin_letterspaced_lowercase_labels(t, _w0s_layout)
    report._track("H0b_letterspaced_label_collapse", before, t, "letterspaced_labels_collapsed")

    # ── W0: Publisher-overlay watermark stripping (Request 9) ──────────
    # Runs BEFORE S0 so mid-line watermarks don't leak into body text via
    # downstream whitespace collapse. Patterns are precise (URL+date or
    # known publisher templates) — no false-positive risk on prose.
    before = t
    for _wp in _WATERMARK_PATTERNS:
        t = _wp.sub("", t)
    report._track("W0_watermark_strip", before, t, "watermarks_stripped")

    # ── W0b: recover '2'-for-U+2212 minus-sign corruption ──────────────
    before = t
    t = recover_corrupted_minus_signs(t)
    report._track("W0b_minus_sign_recovery", before, t, "minus_signs_recovered")

    # ── W0c: recover '<'-as-backslash glyph corruption ─────────────────
    before = t
    t = recover_corrupted_lt_operator(t)
    report._track("W0c_lt_operator_recovery", before, t, "lt_operators_recovered")

    # ── W0o: recover '<'-as-'b' glyph corruption (AdvTT family) ────────
    # Same class as W0c, different glyph. Raster-verified on
    # 10.1016/j.jesp.2016.11.001 p4, which PRINTS `p < 0.001` and extracts as
    # `p b 0.001` — 31 sites in that one paper, every one a p-value no
    # consumer's `p\s*<` regex could match. Gated on the OPERATOR SLOT because
    # `b` is a real coefficient symbol (17 legitimate uses in the same paper).
    before = t
    t = recover_lt_as_b_operator(t)
    report._track("W0o_lt_as_b_recovery", before, t, "lt_operators_recovered")

    # ── W0d: recover standalone '2'-for-minus via point-estimate ∈ CI ──
    before = t
    t = recover_minus_via_ci_pairing(t)
    report._track("W0d_minus_ci_pairing", before, t, "minus_signs_recovered")

    # ── W0j: recover '2'-for-minus in body-prose contrast-coding notes and
    # change/difference M-statistics that carry no bracket CI (efendic, 2026-07-03).
    before = t
    t = recover_prose_two_for_minus(t)
    report._track("W0j_prose_minus_recovery", before, t, "minus_signs_recovered")

    # -- W0k's AND W0l's CALL SITES WERE HERE AND ARE DELETED (2026-09-06).
    # `PNMA 3 Direction` now passes through exactly as the PDF declares it.
    #
    # THE CORRUPTION IS REAL AND THAT IS NOT THE POINT. On the paper these rules
    # were built from, font `LGBBBB+AdvP586B` paints a multiplication sign and
    # the page shows `PNMA (times) Direction`. Verified at the source, object 25:
    #
    #     /Differences : [46 /period, 50 /two, /three]
    #     /ToUnicode   : bfrange <32> <33> <0032>
    #
    # BOTH DECLARE A DIGIT. The file is internally consistent and consistently
    # wrong, so there is no metadata contradiction available to detect -- the
    # only contradiction is between what the file DECLARES and what the page
    # SHOWS. That makes it a FILE LIE under THE THREE TIERS (CLAUDE.md, user
    # directive 2026-09-06), and a file lie is never silently corrected.
    #
    # These rules could not have been licensed for one even in principle: their
    # signature is `text: str`, so they can never consult the rendered page.
    # CHECK THE SIGNATURE BEFORE YOU CHECK THE LOGIC. Their only inputs were the
    # neighbouring words, which fails the directive's gate test -- *if every
    # surrounding word were replaced with garbage, would the same evidence still
    # justify the output?*
    #
    # THE COST OF KEEPING THEM, measured over the 101-PDF corpus: W0k fired on 5
    # papers and 4 of those firings destroyed a real published token.
    # `HapMap3` -- the International HapMap Project Phase 3, a dataset NAME --
    # became `HapMap x`; `ASL TO3`, an Italian health-authority ID in an author
    # affiliation, became `ASL TO x`. A5 then maps the fabricated glyph to `*`.
    # `changes_made` is a CHARACTER DELTA and so was blind exactly when the
    # rewrite was length-neutral, which is why this ran from v2.4.112 to
    # v2.4.140 unseen.
    #
    # The DEFINITIONS ARE KEPT, not deleted, so the evidence survives and nobody
    # re-proposes them. Pinned by tests/test_w0k_must_not_destroy_real_digits.py.
    # Detecting the font-layer inconsistency and FLAGGING the span is the
    # supported successor; substituting a guess is not.

    # ── W0n's CALL SITE WAS HERE AND IS DELETED (v2.4.130, 2026-08-14).
    # `p < 05` now passes through as printed. The rule's premise — that a
    # dotless threshold is "provably corrupt" — was disproved by two real
    # papers whose identical text shape has OPPOSITE owners. Full reasoning at
    # the deleted definition above; pinned by
    # tests/test_p_threshold_decimal_real_pdf.py.

    # -- W0g's CALL SITE WAS HERE AND IS DELETED (2026-09-08).
    # `p = .0498` beside a correlation's confidence interval now passes through
    # exactly as the paper printed it.
    #
    # W0g (`recover_dropped_minus_via_ci_pairing`) re-signed a bare positive
    # decimal whenever a bracket in the same record "proved" the sign had been
    # dropped. IT NEVER CHECKED WHICH STATISTIC THE BRACKET BELONGED TO. On
    # `korbmacher_2022_kruger` the page prints
    #
    #     r(223) = -0.13 (p = .0498, 95% CI [-0.26, -0.0002])
    #
    # The interval is `r`'s. W0g took the nearest bare positive decimal in the
    # record -- the P-VALUE -- and published `p = -.0498`. A probability cannot
    # be negative. The same paper yields `p = -.05` from the second occurrence.
    #
    # AND IT WAS IN THE SHIPPED OUTPUT, not merely in a re-normalization. The
    # render channel called W0g over markdown `normalize_text` had ALREADY
    # normalized, so that call was itself a second pass: `render_pdf_to_markdown`
    # emitted both fabricated values on the FIRST render. Raw pdftotext escapes
    # only because it delivers the bracket with EN DASHES, which W0g's pattern
    # does not match; `S5_dash_normalization` makes them ASCII and the next pass
    # over that text fires. A defect one normalization step away from the user.
    #
    # THE THREE TIERS directive (CLAUDE.md, user directive 2026-09-06, committed
    # `0c90a18`) names CI CONTAINMENT verbatim as forbidden evidence, and W0g is
    # CI containment by name. It also fails the directive's gate test -- *if
    # every surrounding word and number were replaced with random garbage, would
    # the same evidence still justify the output?* No: its only inputs are the
    # neighbouring tokens. Its signature is `text: str`, so it can never consult
    # the rendered page and could never be licensed for a FILE LIE even in
    # principle. CHECK THE SIGNATURE BEFORE YOU CHECK THE LOGIC.
    #
    # A "skip the token after `p =`" guard would fix this paper and not the
    # class: the rule cannot tell which statistic an interval describes, because
    # that is a fact about the SENTENCE and not about anything the renderer
    # emitted. Deciding a published number is wrong, and flagging it, is the
    # consumers' role -- they hold the parsed statistic and a UI to say so.
    #
    # W0b, W0d, W0q, W0h and W0m ARE DELIBERATELY UNTOUCHED. A FAMILY VERDICT
    # MUST BE TESTED PER MEMBER: this file's own history records "W0b/W0d/W0g
    # fire 0 times in 226 papers", which is WRONG for W0b and W0d -- re-measured
    # 2026-09-07 they fire on `efendic_2022_affect` and recover 62 real minus
    # signs correctly, `r = 2.74 [20.92, 20.30]` back to `r = -.74 [-0.92,
    # -0.30]`. Retiring them alongside W0g would destroy published values.
    #
    # `dropped_minus_signs_recovered` is still written by W0q and W0h, so the
    # key consumers read for `upstream_sign_rewrites` does not disappear -- it
    # gets smaller and stops counting fabrications.
    #
    # THE DEFINITION IS KEPT, not deleted, so the evidence survives and nobody
    # re-proposes it. Pinned by
    # tests/test_w0g_must_not_fabricate_a_negative_p_value.py, watched RED first.

    # ── W0q: reattach a DETACHED minus on a CI upper bound in BODY PROSE ──
    # AUDIT EVERY CHANNEL. `recover_dropped_minus_ci_upper_in_text` existed only
    # in `cell_cleaning.clean_cell_text`, i.e. the TABLE channel — so a CI
    # written in a RESULTS SENTENCE never met it. Found by measuring O5's
    # blast radius and then confirmed against the primary source
    # (`10.1016/j.jesp.2021.104154`, rasterized p13): the page prints
    #
    #     t(399) = -3.79, p < .001, d = -0.38, 95% CI [-0.58, -0.18]
    #
    # and pdftotext delivers `[- 0.58,\n- 0.18]` — both minus signs detached
    # from their digits. Three such brackets in that paper, in body prose, and
    # the table channel could never reach any of them. A consumer whose CI
    # pattern requires the sign adjacent to the digit reads the upper bound as
    # POSITIVE, inverting a published interval.
    #
    # The repair is typographic: the dash is on the page, and the comma proves
    # it is a sign rather than a range separator. Measured over the 26-paper
    # baseline: fires on 3 brackets in 1 paper, and the estimate-containment
    # arithmetic repaired 0 of the 3 (it had grabbed `S.D = 1.43` as the
    # "estimate" and the containment test failed on an unrelated number).
    before = t
    _w0q_n = [0]
    t = recover_dropped_minus_ci_upper_in_text(t, _w0q_n)
    report._track("W0q_ci_upper_detached_minus", before, t,
                  "dropped_minus_signs_recovered", count=_w0q_n[0])

    # ── W0h (§A R5 / B7, 2026-06-15): recover DROPPED minus via LAYOUT ──
    # The residual W0g cannot reach: a coefficient with only a t/p value and NO
    # CI (`b = -.022, t(87) = .17`). Reads the surviving `(cid:N)` minus glyph
    # from the layout channel in the `<stat> = <minus><coef>` slot. Gated on the
    # dedicated `dropped_minus_layout` param so F0 stays off in the section path.
    if dropped_minus_layout is not None:
        before = t
        _w0h_n = [0]
        t = recover_dropped_minus_via_layout(t, dropped_minus_layout, _w0h_n)
        report._track("W0h_dropped_minus_layout", before, t,
                      "dropped_minus_signs_recovered", count=_w0h_n[0])

        # ── W0m (§A / GLYPH, 2026-07-04): recover a standardized β rendered as a
        # plain 'b'. Uses the SAME layout channel as W0h: the corrupted symbol is
        # a `b` in a math-symbol font (`AdvPSMP…`) in the `b = <coef>` slot, which
        # a genuine `b` coefficient never is. ar_apa Supplemental analyses: all
        # five `β = …` betas surfaced as `b = …`. Gated on the layout param so
        # the section path (no layout) is a no-op.
        before = t
        t = recover_beta_via_layout(t, dropped_minus_layout)
        report._track("W0m_beta_via_layout", before, t, "beta_glyphs_recovered")

        # ── W0p (2026-08-13): a typographic SUPERSCRIPT digit, fused ────────
        # `N = 2,5801` is the sample size 2,580 carrying footnote marker 1.
        # pdftotext renders a positioned glyph as an ordinary digit — the paper
        # this was proven on contains ZERO Unicode superscript codepoints — so
        # A5's exponent guard, which keys on the CODEPOINT, cannot see it. Only
        # font size + baseline prove it, and they live in the layout channel.
        #
        # Two injuries, both silent: the sample size reads as 25,801, and the
        # fused token matches the numeric-locale European marker `\d,\d{4,}`, so
        # a footnote marker MANUFACTURES a false locale signal (it produced one
        # of only two `conflict` verdicts across 396 English papers).
        #
        # This capability was validated and documented in August 2026 and then
        # wired into nothing — recorded as "signal validated, not yet wired".
        # That is the defect class this release exists to close: a capability
        # nothing invokes is indistinguishable from one never built.
        before = t
        t = recover_superscript_via_layout(t, dropped_minus_layout)
        report._track("W0p_superscript_layout", before, t, "superscript_markers_split")

        # ── W0v (2026-10-27): a hyphen inside a DOI pdftotext dehyphenated away ─
        # `doi:10.3233/NHA-` / `170036` at a line end comes out `NHA170036`.
        # Restored only when the layout prints the DOI fragment ending `-` and a
        # word opening with the continuation, and never prints the DOI glued.
        # See recover_doi_hyphens_via_layout.
        before = t
        _w0v_n = [0]
        t = recover_doi_hyphens_via_layout(t, dropped_minus_layout, _w0v_n)
        report._track("W0v_doi_hyphen_layout", before, t,
                      "doi_hyphens_restored", count=_w0v_n[0])

        # ── W0t (2026-10-12): a compound hyphen pdftotext dehyphenated away ──
        # `Well-` / `Being` at a line end comes out `WellBeing`. Restored only
        # when the paper prints `well-being` inline, never prints it glued (by
        # the layout channel's word count), and has a line-end `well-` fragment
        # for every glued copy. See recover_semantic_hyphens_via_layout.
        before = t
        _w0o_n = [0]
        t = recover_semantic_hyphens_via_layout(t, dropped_minus_layout, _w0o_n)
        report._track("W0t_semantic_hyphen_layout", before, t,
                      "semantic_hyphens_restored", count=_w0o_n[0])

        # ── W0u (2026-10-27): a digit-range hyphen pdftotext dehyphenated away ─
        # `pp. 101-` / `125)` at a line end comes out `pp. 101125`. Restored only
        # when the layout prints the `101-` fragment and a word opening `125`, and
        # never prints `101125`. See recover_numeric_range_hyphens_via_layout.
        before = t
        _w0u_n = [0]
        t = recover_numeric_range_hyphens_via_layout(t, dropped_minus_layout, _w0u_n)
        report._track("W0u_numeric_range_hyphen_layout", before, t,
                      "numeric_range_hyphens_restored", count=_w0u_n[0])

    # ── W0e: recover Adobe-Symbol-font glyphs surfaced as PUA codepoints ─
    # pdftotext/mammoth emit a Symbol-font glyph with no ToUnicode CMap as a
    # U+F0xx Private-Use codepoint (β→U+F062, χ→U+F063, •→U+F0B7). The fixed
    # Adobe Symbol StandardEncoding maps each back to real Unicode. No-op on
    # text with no Symbol-block PUA codepoint.
    before = t
    t = recover_pua_glyphs(t)
    report._track("W0e_pua_glyph_recovery", before, t, "pua_glyphs_recovered")

    # ── Standard steps (S1-S9) ──────────────────────────────────────────

    # S0: Mathematical Alphanumeric Symbols (U+1D400-U+1D7FF) de-styling.
    # NFKC strips the math styling to the plain base letter/digit; Greek
    # stays Greek (see destyle_math_alphanumeric). Replaces pre-v2.4.34
    # hand-rolled loops that were (a) incomplete — only italic Latin + a
    # partial italic-Greek dict, so bold / sans / script variants and
    # ι/κ/λ/ν/ξ/τ/υ/ω leaked through — and (b) mapped math-italic Greek to
    # ASCII Latin (𝜂->"n", 𝛽->"b"), corrupting statistical symbols.
    before = t
    t = destyle_math_alphanumeric(t)
    if t != before:
        report._track("S0_smp_to_ascii", before, t, "smp_chars_converted")

    # S1: Encoding validation
    before = t
    t = t.replace("\x00", "")
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    if t != before:
        report._track("S1_encoding_validation", before, t, "encoding_fixes")
    else:
        report.steps_applied.append("S1_encoding_validation")

    # S2: Accent recombination
    before = t
    _accent_maps = {
        "\u00B4": {"a": "\u00e1", "e": "\u00e9", "i": "\u00ed", "o": "\u00f3", "u": "\u00fa",
                    "A": "\u00c1", "E": "\u00c9", "I": "\u00cd", "O": "\u00d3", "U": "\u00da"},
        "\u02C6": {"a": "\u00e2", "e": "\u00ea", "i": "\u00ee", "o": "\u00f4", "u": "\u00fb"},
        "\u00A8": {"a": "\u00e4", "e": "\u00eb", "i": "\u00ef", "o": "\u00f6", "u": "\u00fc"},
        "\u0060": {"a": "\u00e0", "e": "\u00e8", "i": "\u00ec", "o": "\u00f2", "u": "\u00f9"},
    }
    for accent, mapping in _accent_maps.items():
        for vowel, combined in mapping.items():
            t = t.replace(vowel + accent, combined)
            t = t.replace(accent + vowel, combined)
    report._track("S2_accent_recombination", before, t, "accents_recombined")

    # S3: Ligature expansion \u2014 body channel. Calls the shared
    # decompose_ligatures helper (full U+FB00-FB06 block, incl. \ufb05/\ufb06\u2192st) so the
    # body, table-cell, and render-post-process channels stay in lockstep.
    before = t
    t = decompose_ligatures(t)
    report._track("S3_ligature_expansion", before, t, "ligatures_expanded")

    # S4: Quote normalization
    #
    # COUNT THE REWRITES; do not let `_track` infer them from the length delta.
    # Every substitution here is one character for one character, so the delta is
    # ALWAYS zero and `quotes_normalized` has never been reported AT ALL -- the
    # key was absent, which a consumer reads as zero. See
    # tests/test_changes_made_counts_length_neutral_rewrites.py.
    before = t
    _n_quotes = len(_S4_DOUBLE_QUOTE_RE.findall(t)) + len(_S4_SINGLE_QUOTE_RE.findall(t))
    t = _S4_DOUBLE_QUOTE_RE.sub(chr(34), t)
    t = _S4_SINGLE_QUOTE_RE.sub(chr(39), t)
    report._track("S4_quote_normalization", before, t, "quotes_normalized",
                  count=_n_quotes)

    # S5: Dash and minus normalization
    #
    # COUNT THE REWRITES. Four of these five substitutions are one character for
    # one character, so the length delta is zero and the key went ABSENT; only
    # the em-dash expands (to "--") and contributes a delta. That made
    # `dashes_normalized` not merely missing but WRONG on mixed input: one
    # en-dash plus two em-dashes is three dashes normalised and the delta is 2.
    # A plausible wrong count reaching a consumer is worse than no count.
    before = t
    _n_dashes = sum(t.count(_ch) for _ch in _S5_DASH_CHARS)
    t = t.replace("\u2212", "-")   # Unicode MINUS SIGN (critical for stats)
    t = t.replace("\u2013", "-")   # en-dash
    t = t.replace("\u2014", "--")  # em-dash
    t = t.replace("\u2010", "-")   # Unicode hyphen
    t = t.replace("\u2011", "-")   # non-breaking hyphen
    report._track("S5_dash_normalization", before, t, "dashes_normalized",
                  count=_n_dashes)

    # S5a / S5b (U+FFFD rewritten to `eta` / `>=` / `<=` from context) WERE HERE --
    # retired 2026-09-25; see the note above `normalize_text`. U+FFFD passes through.

    # S6: Whitespace and invisible character normalization
    before = t
    # 2026-06-06 (Scimeto text-extraction handoff, Defect 1): a SOFT
    # HYPHEN (U+00AD) immediately before a line break is ALWAYS a
    # discretionary extraction hyphen splitting one word across the wrap
    # (relation\u00AD\nship). Join the fragments (drop U+00AD AND the
    # newline) BEFORE the bare strip below; otherwise the bare strip
    # leaves relation\nship, which reflows to "relation ship" (a space-
    # broken word) ~1/3 of the time. Gated on a following letter so a
    # U+00AD before a blank line / punctuation never collapses a
    # paragraph boundary. Unlike U+002D (real hyphen, ambiguous - handled
    # by S7 with its own guard), U+00AD is unambiguous and always
    # removable. Recovers com/mitment, pro/motion, altru/ism,
    # relation/ship on chan_feldman_2025_cogemo (was: 6 space-broken
    # words surviving to rendered output).
    t = re.sub(r"\u00AD[ \t]*\r?\n[ \t]*(?=[A-Za-z])", "", t)
    t = t.replace("\u00AD", "")    # soft hyphen (invisible, breaks search — 14/50 test PDFs)
    t = t.replace("\u00A0", " ")   # NBSP
    t = t.replace("\u2002", " ")   # en space
    t = t.replace("\u2003", " ")   # em space
    t = t.replace("\u2004", " ")   # three-per-em space
    t = t.replace("\u2005", " ")   # four-per-em space
    t = t.replace("\u2006", " ")   # six-per-em space
    t = t.replace("\u2007", " ")   # figure space
    t = t.replace("\u2008", " ")   # punctuation space
    t = t.replace("\u2009", " ")   # thin space
    t = t.replace("\u200A", " ")   # hair space
    t = t.replace("\u200B", "")    # zero-width space
    t = t.replace("\u200C", "")    # zero-width non-joiner
    t = t.replace("\u200D", "")    # zero-width joiner
    # 2026-08-05 (run 7, xiao_2021_crsp canary): BIDI FORMAT marks. The list
    # above stripped U+200B/C/D and U+FEFF below, but skipped U+200E/U+200F \u2014
    # an omission in a sequence, not a decision. An invisible LRM survived into
    # rendered output right after a citation's closing paren
    # (`Kausel (2013)\u200E`), which breaks STRING EQUALITY and SEARCH for every
    # downstream consumer \u2014 a citation checker comparing `(2013)` sees a
    # mismatch it cannot see on screen. Same rationale as the U+00AD strip
    # above ("invisible, breaks search"). Measured blast radius: 2 occurrences
    # in 1 of 101 corpus PDFs, so this is a correctness fix, not a hot path.
    t = t.replace("\u200E", "")    # left-to-right mark
    t = t.replace("\u200F", "")    # right-to-left mark
    t = t.replace("\u2060", "")    # word joiner (zero-width no-break)
    t = t.replace("\u202F", " ")   # narrow no-break space
    t = t.replace("\u205F", " ")   # medium mathematical space
    t = t.replace("\u3000", " ")   # ideographic space
    t = t.replace("\uFEFF", "")    # BOM / zero-width no-break space
    # Full-width ASCII → ASCII (U+FF01-FF5E → U+0021-007E)
    chars = list(t)
    for i, c in enumerate(chars):
        cp = ord(c)
        if 0xFF01 <= cp <= 0xFF5E:
            chars[i] = chr(cp - 0xFEE0)
    t = "".join(chars)
    t = re.sub(r"[ \t]{2,}", " ", t)
    report._track("S6_whitespace_normalization", before, t, "whitespace_normalized")

    # S6u: a URL or DOI cut by a line break is joined with no space, BEFORE S7/S8
    # and every later line join turn the cut into a space (`science.a ac4716`).
    # See _rejoin_broken_urls for the two-sided gate.
    before = t
    t = _rejoin_broken_urls(t)
    report._track("S6u_url_line_break_rejoin", before, t, "url_line_breaks_joined")

    # S7: Hyphenation repair. The trailing letter is matched as a lookahead so a
    # run of consecutive `word-\nword-\nword` breaks all join in one pass — a
    # `re.sub` of `(g1)-\n(g2)` consumes g2 and resumes after it, missing the
    # `g2-\ng3` join (an N-break chain takes N passes to fully repair, breaking
    # normalize_text idempotency).
    before = t
    t = re.sub(r"([a-z])-\n(?=[a-z])", r"\1", t)
    report._track("S7_hyphenation_repair", before, t, "hyphenations_repaired")

    # S7a (v2.4.20, NORMALIZATION_VERSION 1.8.7): space-broken-compound
    # rejoin. See _rejoin_space_broken_compounds docstring + the pair
    # list defined above for the curated cases (experi/ments,
    # con/ducted, presenta/tion, ques/tionnaires, etc.).
    before = t
    t = _rejoin_space_broken_compounds(t)
    report._track("S7a_space_broken_compound_rejoin", before, t,
                  "space_broken_compounds_rejoined")

    # S8: Mid-sentence line break joining. Two fixes packaged here, both
    # idempotency-driven:
    # 1) Trailing char is a lookahead (not a captured group) so a run of N
    #    consecutive joinable lines fully merges in one pass — `re.sub(g1\ng2)`
    #    used to consume g2 and resume past it, missing every other adjacency
    #    in a chained run (an N-line paragraph needed log2(N)+1 passes).
    # 2) The trailing class includes lowercase Greek (U+03B1-03C9). pdftotext
    #    surfaces Greek letters as their actual Unicode glyph; the A5 academic
    #    step transliterates them to ASCII names (`σ`→`sigma`) LATER in the
    #    pipeline. So a `,\nσ²(ξ)` line break used to escape S8 on pass 1
    #    (Greek not in `[a-z]`), A5 then turned it into `,\nsigma2(xi)`, and
    #    only the NEXT normalize pass joined it — breaking idempotency.
    before = t
    t = re.sub(r"([a-z,;])\n(?=[a-zα-ω])", r"\1 ", t)
    report._track("S8_line_break_joining", before, t, "line_breaks_joined")

    # S8m (2026-10-31): a raised significance mark sits on its own baseline, so
    # pdftotext emits "*" / "p < .05. **p < .01." as two lines. A line holding
    # only 1-4 marks rejoins the next line when that line opens a p-value
    # legend ("p ," is what a lost "<" glyph leaves). 25 splits in 12 of 128
    # sample papers; nothing else follows a lone mark this way.
    before = t
    t = re.sub(r"(?m)^([*†‡]{1,4})\n(?=p ?[<>=,≤≥] ?\.?\d)", r"\1", t)
    report._track("S8m_significance_mark_rejoin", before, t, "significance_marks_rejoined")

    # For academic level: join stat line breaks BEFORE stripping page numbers,
    # because standalone numbers like "484" on their own line might be stat values
    # that got split from "p =\n484". S9 would strip them as page numbers.
    if level == NormalizationLevel.academic:
        before = t
        t = _a1_stat_linebreak_repair(t)
        report._track("A1_stat_linebreak_repair", before, t, "stats_repaired")


    # S9: Header/footer removal
    before = t
    lines = t.split("\n")
    line_counts: dict[str, int] = {}
    # WHICH PAGE each occurrence sits on. This is the stability metric the old
    # line-index gate could not be: a line's page is a property of the DOCUMENT,
    # not of how many lines happen to precede it, so removing lines cannot move
    # it. `line_positions` is retained because the unpaginated fallback below
    # still reads it — see the scoping comment there.
    line_pages: dict[str, list[int]] = {}
    line_positions: dict[str, list[int]] = {}
    _page = 1
    for idx, line in enumerate(lines):
        # PAGE ATTRIBUTION — increment BEFORE recording, for a LEADING break.
        #
        # pdftotext glues the page separator to the FIRST LINE OF THE NEW PAGE,
        # never to the last line of the old one; this module's own docstring
        # records the shape (`chr(12) + 'Frey et al.' + chr(8)` for
        # PMC13137057). Incrementing after the line was recorded therefore
        # filed the first line of page N under page N−1 — and the first line
        # of a page is exactly where a running header sits, so the gate was
        # mis-attributing the very class it exists to identify.
        #
        # The visible consequence, measured on a 6-page running header:
        # `line_pages` came out `[1, 1, 2, 3, 4, 5]`, giving `max_per_page = 2`
        # instead of 1, so the once-per-page arm did NOT fire and all six
        # copies survived. The gate failed at its own purpose while remaining
        # live on footers and on table content — the two error directions the
        # page gate was written to separate.
        #
        # SCOPE, measured over a 70-paper strided sample of the article
        # repository (`tools/diag/form_feed_page_attribution_census.py`):
        #
        #     form feeds total                          994
        #       alone on their line (HARMLESS)           70   7.0%
        #       glued, line not a 15-120 candidate      415  41.8%
        #       glued to a RECORDED candidate           509  51.2%   <- corrupts
        #       after content on the line                 0   0.0%
        #
        # An independent 36-paper sample gave 1122/2218 (50.6%): two corpora,
        # same conclusion. This is the dominant shape, not a corner case.
        #
        # A form feed ALONE on its line is harmless and must not be counted as
        # a defect: `strip()` empties the line, so nothing is recorded and the
        # increment lands cleanly before the next line either way. That is why
        # the corrupting share (51.2%) is smaller than the glued share (93.0%)
        # — the two figures answer different questions, and only the first
        # bounds this fix.
        #
        # The split point is the first non-whitespace character. Everything
        # before it already belongs to the NEW page; anything after it belongs
        # after this line. The trailing arm is observed at 0.0% today and is
        # kept because correctness should not depend on a measured zero.
        _content_at = len(line) - len(line.lstrip())
        _page += line.count(PAGE_BREAK, 0, _content_at)
        stripped = line.strip()
        if 15 <= len(stripped) <= 120:
            line_counts[stripped] = line_counts.get(stripped, 0) + 1
            line_pages.setdefault(stripped, []).append(_page)
            line_positions.setdefault(stripped, []).append(idx)
        _page += line.count(PAGE_BREAK, _content_at)
    # The document's page count, for the watermark arm's coverage ratio.
    #
    # THIS IS N+1, NOT N, AND THAT IS LOAD-BEARING. pdftotext emits a form feed
    # after the LAST page as well as between pages, so `_page` -- which starts
    # at 1 and increments once per break -- ends one above the true page count.
    # Measured 2026-08-29 against pdfplumber's page count: ieee_access_2 55 true
    # / 55 form feeds / 56 here, ieee_access_alt 23/23/24, ieee_access_5
    # 17/17/18. Delta +1 on all three.
    #
    # The consequence is a MINIMUM DOCUMENT LENGTH for the watermark arm, and
    # it is worth having rather than correcting away. A line covering EVERY
    # page scores n/(n+1), so it clears 0.90 only from 9 pages up:
    #
    #     5 pages -> 0.833 kept    9 pages -> 0.900 stripped
    #     6 pages -> 0.857 kept   10 pages -> 0.909 stripped
    #     8 pages -> 0.889 kept   55 pages -> 0.982 stripped
    #
    # That is exactly the residual the arm's own note accepts -- a table label
    # spanning every page of a SHORT document -- and it removes it for anything
    # under 9 pages. It is documented here rather than left as an accident,
    # because an off-by-one that happens to be safe is one 'cleanup' away from
    # not being. Pinned by
    # tests/test_watermark_arm_is_gated_on_page_coverage.py::
    # test_a_short_document_fully_covered_is_below_the_effective_floor.
    #
    # Erring low is the right direction anyway: a missed watermark leaves
    # furniture, which is visible and reversible for a consumer; an extra
    # deduplication is neither.
    _total_pages = _page
    # ── The discriminator: WHERE ON THE PAGE, not how far apart in the file ──
    #
    # A repeated line that appears ≥5 times is a candidate header/footer. The
    # question is whether it is publisher furniture or table content.
    #
    # UNTIL 2026-08-25 the answer was `min(gaps) >= 20` — the minimum LINE-INDEX
    # distance between consecutive occurrences, a proxy for "once per page". The
    # proxy is not stable, and its own comment predicted the failure it caused
    # ("causing idempotence drift when pass 2 has a shorter input"). MEASURED on
    # ieee_access_5: the table column header `Performance metric` appears NINE
    # times on pass 1 at positions [521, 545, 582, 651, 682, 972, 978, 1032,
    # 1040] — two tight pairs at the tail give min_gap 6, so it is KEPT. Other
    # steps then delete those four tail occurrences, so pass 2 sees five
    # well-spaced ones, min_gap 22, and DELETES ALL FIVE. Deleting a column
    # header loses the label that says what the numbers underneath it are, and
    # no threshold fixes it: min-gap over a shrinking occurrence set is not
    # monotone, so any threshold has an input that crosses it.
    #
    # The stable question is which PAGE each occurrence sits on. A line's page
    # is a property of the document; deleting other lines cannot move it.
    #
    #   - A RUNNING HEADER / FOOTER sits at the same place on many pages, at
    #     most ONCE per page.
    #   - A WATERMARK (PMC's "Author Manuscript") repeats several times per page
    #     but on EVERY page.
    #   - TABLE CONTENT repeats WITHIN one page or a handful of pages.
    #
    # Measured over the 21-paper strided sample, on the 33 lines the old rule
    # stripped, the two classes separate with no overlap:
    #
    #     16 running headers   pages 5-21, max 1 per page   -> strip
    #      4 watermarks        on EVERY page (23-29), 4-5 per page -> strip
    #     13 TABLE CONTENT     pages 1-4, 2-26 per page     -> the old rule
    #                                                          DELETED THESE
    #
    # The thirteen include `Number of trained architectures` (a table row
    # label), the values `100` / `200` / `0.18` / `2` / `3` / `4` / `8`,
    # `Total`, `Other`, demography_3's `***` significance markers (21 of them,
    # 19 on one page, taken by the `count >= 20` path) and maier's `X` marks (26
    # of them, ALL ON ONE PAGE). So this was not only an idempotency bug: the
    # rule was deleting published table content on pass 1 as well.
    #
    # Lowest-scoring true header: 5 distinct pages, max 1 per page.
    # Highest-scoring false positive: 4 distinct pages, and ≥2 per page.
    # The gate below sits in that gap, and requires BOTH conditions so that a
    # single dimension cannot carry it.
    #
    # SCOPED TO PAGINATED TEXT, DELIBERATELY. The page gate can only run where
    # the document says where its pages are, and `normalize_text` also serves
    # channels that have no pages at all: DOCX and HTML carry no form feed, and
    # a Word running header lives in `headerN.xml`, which never reaches the body
    # text mammoth emits. On those inputs the page gate would be a silent no-op
    # and every repeated line would survive.
    #
    # I could not measure that: this checkout has no DOCX or HTML corpus, so the
    # blast radius on those channels is UNVERIFIED. Under that uncertainty the
    # rule keeps its previous behaviour where it cannot see pages, rather than
    # changing an untested channel on an argument. The line-index proxy remains
    # what it always was there — including its instability, which is unchanged
    # rather than newly introduced. To settle it, run the repeated-line strip
    # over a real DOCX/HTML corpus and count how often it fires.
    #
    # `>= 2` form feeds, not `>= 1`: a single trailing page marker is a document
    # end, not evidence that pages are being reported.
    repeated_arm: dict[str, str] = {}
    repeated_pages: dict[str, tuple[int, ...]] = {}
    _MIN_PAGES_FOR_FURNITURE = 5
    # Watermark arm: the share of the document's pages a line must cover.
    # 0.90 sits in a measured gap, not at a round number -- see below.
    _WATERMARK_MIN_COVERAGE = 0.90
    # A row label is followed by its VALUE; an overlay is not. Measured
    # 2026-09-01 -- watermarks 0.00 / 0.02 / 0.02, table row labels 0.78 /
    # 1.00 / 1.00. 0.50 sits in the middle of that gap, not at either edge.
    _WATERMARK_MAX_VALUE_FOLLOWED = 0.50
    _paginated = sum(l.count(PAGE_BREAK) for l in lines) >= 2
    repeated: set[str] = set()
    for s, count in line_counts.items():
        if count < 5:
            continue
        pages = line_pages[s]
        distinct_pages = len(set(pages))
        max_per_page = max(collections.Counter(pages).values())
        if _paginated:
            if distinct_pages < _MIN_PAGES_FOR_FURNITURE:
                # Confined to a few pages — table content, whatever its spacing.
                continue
            # TWO shapes qualify as furniture, and they are different objects:
            #
            #   1. AT MOST ONCE PER PAGE across >=5 pages -- a running header
            #      or footer.
            #   2. SEVERAL TIMES PER PAGE on ESSENTIALLY EVERY PAGE -- a
            #      publisher watermark, e.g. PMC's "Author Manuscript".
            #
            # -- THE WATERMARK ARM: DELETED 2026-08-28, REINSTATED 2026-08-29 --
            #
            # It was deleted after Grok 4.6 (xai) showed the then-current form,
            # a bare `count >= 20`, deduplicating TABLE CONTENT. That finding
            # was real and it is reproduced here, not taken on trust
            # (tests/test_watermark_arm_is_gated_on_page_coverage.py). The
            # deletion note set the conditions for putting the arm back:
            # "reinstate it with a discriminator that encodes the measured
            # shape (present on essentially every page), not a raw occurrence
            # count -- and gather more than one positive first." Both are met,
            # and each of the three reasons for deleting it was re-tested.
            #
            # THE COST OF LEAVING IT OUT, which is what forced the re-test:
            # `ieee_access_2.pdf` retained all 220 copies of "Author
            # Manuscript", and one of them lands between a paragraph and the
            # heading `V.: SUPPLEMENTARY INDEX`, which is therefore never
            # promoted. That is SECTION STRUCTURE reaching the sectioning
            # consumers, not cosmetic noise -- so the deletion note's
            # asymmetry argument ("furniture that survives is VISIBLE and
            # reversible") did not hold for this paper: the loss was neither.
            #
            # THE DISCRIMINATOR IS PAGE COVERAGE, and the two classes separate
            # with a gap you can drive a bus through. Measured 2026-08-29 over
            # the 10 IEEE test PDFs plus `10.1525/collabra.19525`
            # (tools/diag/repeated_line_gate_census.py reports the same
            # triple):
            #
            #     WATERMARKS  ratio 0.96 - 0.98,  uniform 1.00
            #       ieee_access_2       220x on 55/56 pages, exactly 4 per page
            #       ieee_access_alt      92x on 23/24 pages, exactly 4 per page
            #       collabra.19525      112x on 28/29 pages, exactly 4 per page
            #     TABLE CONTENT  ratio 0.06 - 0.22
            #       'Performance metric'                9x on  4/18  ratio 0.22
            #       'Number of trained architectures'   5x on  3/18  ratio 0.17
            #       'Feature Categories'                7x on  3/18  ratio 0.17
            #       ... 8 more, none above 0.22
            #
            # NOTE WHAT THAT SECOND BLOCK CONTAINS. `Number of trained
            # architectures` is the very label used to reproduce the defect
            # that deleted this arm. On the REAL paper it occurs 5 times on 3
            # of 18 pages; the reproduction that condemned the arm was a
            # SYNTHETIC document built to the reported shape. The shape is
            # reachable and the paper is not an instance of it.
            #
            # DENOMINATOR, measured separately from the shape: over 200 papers
            # strided from the 9,888-PDF article repository (198 extracted OK),
            # this gate selects ZERO lines -- and that zero was checked against
            # a KNOWN POSITIVE before being believed, because a zero is a claim
            # about the instrument. The identical filter fires on 3 of 3 known
            # watermark papers and on 0 of the 8 other IEEE papers beside them.
            #
            # THE RESIDUAL IS NOW CLOSED, NOT ACCEPTED -- corrected 2026-09-01.
            #
            # This comment previously said a table label repeated several times
            # per page across >=90% of a document's pages "would still be
            # deduplicated", and accepted that because "at >=90% page coverage
            # no POSITIONAL signal distinguishes it from a watermark". The
            # first half was true and left FOUR RED TESTS standing in
            # `test_page_gate_never_deletes_the_last_copy.py`; the second half
            # was wrong, because it only ever looked at POSITION. Two signals
            # outside position separate every known case, and both are
            # TYPOGRAPHIC -- what the renderer put on the page, not what the
            # numbers ought to be.
            #
            # (1) MODAL COPIES PER PAGE >= 2. A watermark repeats WITHIN a
            #     page; that is the entire reason this arm exists. The
            #     adversarial header-above-title shape prints the string twice
            #     on page 1 and ONCE on every page after, so its modal per-page
            #     count is 1 and its `max_per_page` of 2 comes from a single
            #     page. Measured: the three real watermarks are modal 4 on
            #     100% of their covered pages; the title shapes are modal 1 at
            #     both 19 and 25 pages, where `count >= 20` used to catch them.
            #     A line whose typical page carries one copy is a RUNNING
            #     HEADER, which is the `once_per_page` arm's business -- and
            #     that arm correctly declines it, since `max_per_page` is 2.
            #
            # (2) NOT FOLLOWED BY ITS OWN VALUE. A table ROW LABEL is followed
            #     by the number it labels; deleting it orphans that number,
            #     which is the exact harm rule 0g names. An overlay is followed
            #     by whatever the page happened to hold. Measured 2026-09-01
            #     over real documents and the adversarial fixture:
            #
            #         Author Manuscript  ieee_access_2      0 of 220   0.00
            #         Author Manuscript  ieee_access_alt    2 of  92   0.02
            #         Author Manuscript  collabra.19525     2 of 112   0.02
            #         Number of trained architectures        5 of   5   1.00
            #         Performance metric                     7 of   9   0.78
            #         ADV spread table (5 pages, 4/page)    20 of  20   1.00
            #
            #     Two orders of magnitude apart, so the 0.50 threshold is not
            #     fitted to an edge.
            #
            # PER-PAGE UNIFORMITY was measured as a candidate gate and REJECTED,
            # and that finding stands: the synthetic worst case is uniform too
            # (4 copies on 5 of 5 pages), so it separates nothing. Recorded so
            # nobody rebuilds it.
            #
            # The three bounds below still apply on top, none of them relied on
            # alone: rule 0g leaves the first copy in document order,
            # `_carries_statistical_content` refuses anything carrying data, and
            # every removal is named per line in
            # `repeated_line_stripped:watermark_every_page`.
            _coverage = distinct_pages / max(_total_pages, 1)
            if max_per_page == 1:
                # F1 (2026-10-08): a table ROW LABEL repeated once per page
                # (a long table, or one table per page) is followed by its
                # value; a running header is followed by prose -- or by the
                # PAGE NUMBER, which is why verified page numbers are skipped.
                # Census, 150 random repository PDFs: 102 lines taken by this
                # arm in 66 papers; 34 are value-followed when page numbers
                # count, 32 of them furniture ("Downloaded from ...",
                # "Collabra: Psychology") followed by a page number, and 2 real
                # row labels (10.1371/journal.pone.0285199 "Family income at age
                # 10", "Household income (Per £1000)", 1.00 each).
                _vf = _value_followed_fraction(
                    lines, line_positions[s], ignore=_page_number_tokens
                )
                qualifies = _vf < _WATERMARK_MAX_VALUE_FOLLOWED
                if not qualifies:
                    record_fallback("repeated_line_kept_value_followed", detail=s[:120])
                _arm = "once_per_page"
            else:
                _per_page = collections.Counter(pages)
                _modal = collections.Counter(_per_page.values()).most_common(1)[0][0]
                qualifies = (
                    count >= 20
                    and _coverage >= _WATERMARK_MIN_COVERAGE
                    and _modal >= 2
                    and _value_followed_fraction(lines, line_positions[s])
                    < _WATERMARK_MAX_VALUE_FOLLOWED
                )
                _arm = "watermark_every_page"
        else:
            # UNPAGINATED FALLBACK — the pre-2026-08-25 line-index proxy, kept
            # verbatim so an unmeasured channel is not changed by this release.
            positions = line_positions[s]
            gaps = [positions[i + 1] - positions[i] for i in range(len(positions) - 1)]
            if not gaps:
                continue
            # A line followed by a value is a table's label or cell, as on the
            # paginated arms: a Word table of 54 meta-analyses lost all but one
            # of its 43 "Psychological Bulletin" journal cells here (lakens2017
            # selection-plan preregistration, 2026-11-16). Text with no page
            # breaks is a Word or HTML file, where nothing runs per page.
            qualifies = (
                (min(gaps) >= 20 or count >= 20)
                and _value_followed_fraction(lines, positions) < _WATERMARK_MAX_VALUE_FOLLOWED
            )
            if not qualifies and (min(gaps) >= 20 or count >= 20):
                record_fallback("repeated_line_kept_value_followed", detail=s[:120])
            _arm = "unpaginated_line_index_proxy"
        if qualifies:
            # Cycle 15 (v2.4.67) — caption/citation guard. Some table
            # source-attribution captions are repeated once per table and
            # land in the same min_gap≥20 distribution as a running header,
            # but they are LEGITIMATE body content (the data-source caption
            # under each table, e.g. socius-4 `Source: Authors' calculation,
            # American Time Use Survey (2003-2023).` ×13). Caption text has
            # a structural signature page-footer boilerplate never has:
            # natural-prose density with rich punctuation. Two cheap and
            # generally-applicable discriminators:
            #   (a) parenthesized 4-digit year or year-range, e.g.
            #       `(2003-2023)`, `(2024)` — citation/data-source marker.
            #   (b) ≥6 spaces (≥7 words) AND ends with sentence-ending
            #       punctuation — caption-style prose.
            # Page-footer boilerplate is shorter and either lacks `.` or has
            # no parenthesized year. Both checks are content-shape, not
            # paper-specific.
            if _LINE_HAS_YEAR_PARENS_RE.search(s):
                continue
            if s.count(" ") >= 6 and s.rstrip().endswith((".", "!", "?")):
                continue
            #   (c) DELETE FURNITURE, NEVER DATA — rule 0g. A deleting step must
            #       consult `_carries_statistical_content`, and this one never
            #       did. Measured 2026-08-25 on `j_health_soc_behav_1`: the
            #       figure note `Note: Whiskers indicate 95% confidence
            #       intervals. N = 136,739 (women = 68,993, men = 67,746). Data
            #       are from the` sits once under each of five figures on five
            #       different pages — indistinguishable from a running footer by
            #       POSITION, and unmistakable by CONTENT. Guard (b) cannot see
            #       it because a WRAPPED note's first line ends mid-sentence and
            #       so fails the terminal-punctuation test.
            #       Lazy import: `render` imports from this module, so a
            #       top-level import would be circular. Same pattern as
            #       `_rejoin_split_numbered_headings`' taxonomy import.
            from .render import _carries_statistical_content
            if _carries_statistical_content(s):
                continue
            repeated.add(s)
            repeated_arm[s] = _arm
            repeated_pages[s] = tuple(sorted(set(pages)))
    #   (d) A REPEATED BLOCK IS CONTENT, NOT FURNITURE (2026-10-28). If the
    #       same line comes right after this one in at least 80% of its copies,
    #       and the strip would leave that line in place, the two lines are one
    #       repeated passage: a figure caption printed under each figure, say.
    #       Taking the first line and leaving the rest deletes the caption's
    #       subject from every copy but one. A two-line running header still
    #       goes, because both of its lines are in `repeated`. See
    #       `_shared_follower` for the measured case.
    #       The check repeats until nothing changes. A three-line passage
    #       A / B / C where A and B qualify and C does not: B is spared first,
    #       because C follows it; A is then followed by a line that stays, so
    #       it is spared on the next round. Judging once would keep B and
    #       strip A, the orphaning this guard exists to stop (consult round
    #       2026-10-28, Sonnet).
    #       SCOPED TO THE ONCE-PER-PAGE ARM, the only one measured: the
    #       watermark arm already requires several copies per page, and the
    #       unpaginated fallback is kept verbatim (see its comment) so an
    #       unmeasured channel does not change.
    #       KNOWN COST, accepted: furniture whose second line is spared by a
    #       content guard, or is too short to be a candidate, and
    #       carries a word, is now kept in every copy. Measured: 1 of 225 PDFs
    #       (10.1126/sciadv.abd0299's footer over `6 January 2021`); see
    #       `_is_prose_follower`. That is the visible, reversible direction.
    _changed = True
    while _changed:
        _changed = False
        for s in sorted(repeated):
            if repeated_arm.get(s) != "once_per_page":
                continue
            _follower, _share = _shared_follower(lines, line_positions[s], repeated)
            if _follower and _share >= 0.80 and _is_prose_follower(_follower):
                repeated.discard(s)
                repeated_arm.pop(s, None)
                repeated_pages.pop(s, None)
                record_fallback("repeated_line_kept_continued_block", detail=s[:120])
                _changed = True
    if repeated:
        # RULE 0g. This deletes lines and, until 2026-08-22, did so with no
        # count, no `changes_made` key and no log line -- an inline list
        # comprehension inside `_normalize_text`, which is why an audit that
        # wrapped every module-level function and every `_track` call found
        # NOTHING while five lines went missing. The uninstrumented channel is
        # where the deletions are.
        #
        # ⚠️ KNOWN DEFECT, OPEN: this step is NOT IDEMPOTENT, and the comment
        # above already predicted it ("causing idempotence drift when pass 2 has
        # a shorter input"). `min(gaps) >= 20` is a POSITION metric, so any
        # earlier step that removes lines can move a repeated line across the
        # threshold between passes. Measured on `ieee_access_5` (2026-08-22):
        # `Performance metric` -- a repeated table COLUMN HEADER, not
        # boilerplate -- survives pass 1 at 5 occurrences and is deleted 5-of-5
        # on pass 2. `_looks_like_running_header_or_footer` is False for it, so
        # P0r would never have taken it; this rule takes it on spacing alone.
        # Deleting a column header loses the label that says what the numbers
        # underneath it are. Tracked in `todo.md`; the fix needs a stability
        # metric that survives line removal, not a threshold tweak.
        before_repeat = t
        # CAPTURE AND RESTORE THE PAGE BOUNDARY. A running header is FURNITURE;
        # the form feed glued to it is STRUCTURE, and downstream steps navigate
        # by it. The same promise `_strip_standalone_page_numbers` makes in
        # v1.9.57, made here — this rule was the other half of the class and was
        # missed because it removes whole lines rather than matching a pattern.
        #
        # Measured on ieee_access_5 (2026-08-25): 16 of its 17 form feeds arrive
        # GLUED to a repeated running header, so stripping the header stripped
        # the page break — 17 -> 0 on that paper, 371 -> 85 across a 21-paper
        # sample, with 11 of 21 papers left at ZERO page boundaries.
        #
        # It is also the PREREQUISITE for the page-distribution gate above:
        # that gate asks which PAGE each occurrence sits on, and a second
        # normalization pass over text this rule had flattened would see one
        # page and answer differently. Fixing the boundary is what makes the
        # gate stable across passes. (Widening the `.strip()` class at the
        # line-level strip sites does NOT work — measured: it changes the
        # comparison key only, and the header still matches, still dies, and
        # still takes the break with it.)
        # ── RULE 0g, ALL-OR-NOTHING: NEVER DELETE THE LAST SURVIVING COPY ──
        #
        # Rule 0g says a deleting step "must refuse all-or-nothing per run" and
        # that "deduplication is legitimate only when a copy demonstrably
        # survives, otherwise it is a deletion wearing a dedup's name". This
        # step took EVERY copy, and that is how it deleted an article title.
        #
        # MEASURED, `10.1001/jamanetworkopen.2023.39337` (JAMA Network Open,
        # 2023) — "Effect of Time-Restricted Eating on Weight Loss in Adults
        # With Type 2 Diabetes" occurs 13 times: twelve running headers, and
        # the TITLE BLOCK at line 2 of page 1, which the raw text layer shows
        # sitting between the article-type banner `Original Investigation |
        # Nutrition, Obesity, and Exercise` and the subtitle `A Randomized
        # Clinical Trial` plus the author list. The gate deleted all thirteen
        # and the paper shipped with no title. Nothing in `changes_made` named
        # it, so no consumer could have challenged it.
        #
        # WHICH COPY SURVIVES: the FIRST, in document order. Three reasons,
        # in the order they matter:
        #
        #   1. Where the string has a content instance, that instance PRECEDES
        #      the furniture derived from it — a title block is on page 1 and
        #      the running head repeats it from page 1 or 2 onward. On the
        #      JAMA paper the first occurrence IS the title block.
        #   2. Where every copy is genuinely furniture, the choice is arbitrary
        #      and its whole cost is one visible, challengeable line of
        #      boilerplate. That asymmetry is the point: a stray running header
        #      can be seen and argued with, a deleted title cannot.
        #   3. Document order is STABLE under line removal, unlike the
        #      `min(gaps)` proxy this gate replaced, and it keeps the step
        #      idempotent by construction — pass 2 sees one occurrence, which
        #      fails the `count >= 5` floor, so the rule cannot fire again.
        #
        # A CLEVERER DISCRIMINATOR WAS BUILT AND REFUTED, and it is recorded
        # here so nobody rebuilds it. "Furniture travels with furniture" —
        # score each occurrence by how many of its neighbouring lines are
        # themselves unique, and keep the most content-like — sounds right and
        # measures badly: on the JAMA title it ties TWELVE occurrences at 3/4
        # and cannot pick the title, while on `10.1098/rsos.182237`'s genuine
        # running footer it separates cleanly and picks a copy sitting in the
        # REFERENCES section. It fails in both directions at once. The simple
        # rule is not a compromise; it is the one that survived measurement.
        _kept: list[str] = []
        _survived: set[str] = set()
        _removed_per_line: dict[str, int] = {}
        for _l in lines:
            _s = _l.strip()
            if _s in repeated:
                if _s not in _survived:
                    # The first copy lives, form feed and all.
                    _survived.add(_s)
                    _kept.append(_l)
                    continue
                _removed_per_line[_s] = _removed_per_line.get(_s, 0) + 1
                keep_page_break(_l, _kept)
                continue
            _kept.append(_l)
        lines = _kept
        t = "\n".join(lines)
        # ── PER-LINE TELEMETRY: name what vanished, or it cannot be challenged ──
        #
        # A character delta cannot say WHAT was deleted. That is not a
        # theoretical complaint: this rule removed the article title of
        # `10.1001/jamanetworkopen.2023.39337` in every copy, and `changes_made`
        # recorded a number with no name attached, so no consumer -- and no
        # reviewer reading the report -- could have found it. The differential
        # that eventually caught it had to re-run two builds of the library over
        # the same corpus. That is an unreasonable price for a fact the rule
        # knew at the moment it acted.
        #
        # Routed through `record_fallback` rather than a new report field, on
        # purpose: `normalize_text` already holds a `fallback_scope` open across
        # the whole pipeline and `batch.py` already copies `fallbacks` /
        # `fallback_details` onto `ExtractionReport`. A NEW field would need
        # plumbing at every serialization layer, and the last three telemetry
        # fixes in this file each stopped one layer short of a consumer. This
        # one is wired the moment it is written.
        #
        # Two events, because rule 0g's all-or-nothing clause is a promise a
        # consumer should be able to CHECK rather than trust:
        #   `repeated_line_stripped:<arm>`  -- the copies taken, per line
        #   `repeated_line_last_copy_kept`  -- the copy deliberately spared
        # A line appearing in the first and absent from the second is the
        # signature of the defect this release fixes, and it is now visible
        # from a single document's report.
        for _s, _n in _removed_per_line.items():
            _event = f"repeated_line_stripped:{repeated_arm.get(_s, 'unknown')}"
            for _ in range(_n):
                record_fallback(_event, detail=_s[:120])
            record_fallback("repeated_line_last_copy_kept", detail=_s[:120])
        report._track(
            "P0q_repeated_line_strip", before_repeat, t, "repeated_lines_stripped",
            # The exact figure was already in hand for the per-line fallback
            # events above; without count= this key published the CHARACTER
            # delta (measured: 1287 reported for 39 removed lines — consult
            # round CF3917B2B065, 2026-09-03), the class 9291fc3 closed for
            # the page-number keys one step below.
            count=sum(_removed_per_line.values()),
        )
    # ── P0t: the article's running title on its later pages (2.4.156) ──
    # After P0q, on purpose: see the P0t note at `_strip_page_top_running_title`.
    before = t
    t, _p0t_removed = _strip_page_top_running_title(t)
    for _s, _n in _p0t_removed.items():
        for _ in range(_n):
            record_fallback("running_title_stripped", detail=_s[:120])
        record_fallback("running_title_kept_on_page_1", detail=_s[:120])
    report._track(
        "P0t_running_title_strip", before, t, "running_titles_stripped",
        count=sum(_p0t_removed.values()),
    )
    # Strip standalone page numbers - 1-3 digit unconditionally.
    #
    # The character class is [ TAB], NOT the whitespace class. Under
    # re.MULTILINE the whitespace class matches newlines AND THE FORM FEED, so
    # this rule could consume the PAGE BREAK standing next to the page number it
    # was deleting. That stayed latent for as long as a running footer sat
    # between the two; the moment F0 learned to strip that footer, all 15 form
    # feeds vanished from PMC13137057's output and took the footnote-appendix
    # marker with them, folding a 6,055-char appendix back into the body.
    # A page NUMBER is furniture; a page BOUNDARY is structure, and downstream
    # steps navigate by it.
    # The page boundary is preserved by CONSTRUCTION now: the step splits on the
    # form feed, edits within each page, and rejoins. Narrowing the character
    # class alone had stopped those lines matching at all and let the numbers
    # through -- measured, '496'..'502' reappeared in the body of
    # 10.1016/j.jesp.2009.12.010.
    # v1.9.59: the step is MARGIN-SCOPED. Unscoped, it deleted a printed
    # coefficient of `0` from 10.1136/bmj-2024-080924 Table S1 and left the
    # interval and p-value behind it -- and it did so with no count at all,
    # which is the half of the defect this `_track` closes.
    before = t
    t = _strip_standalone_page_numbers(t, _pagination)
    # count = lines the helper blanked, one per page number. The helper BLANKS
    # matched lines rather than removing them (line count preserved by
    # construction — its docstring pins why), so a line-wise comparison is the
    # exact occurrence count; strict= turns any future violation of that
    # invariant into a loud error instead of a silent undercount. Without
    # count= this key published the CHARACTER delta — two-digit page numbers
    # reported 2x, three-digit 3x (ask 2026-08-22T114401Z, CORRECTION).
    report._track(
        "P0_standalone_page_numbers", before, t, "page_numbers_stripped",
        count=sum(
            1 for _b, _a in zip(before.split("\n"), t.split("\n"), strict=True)
            if _b != _a
        ),
    )
    # v2.4.3/v2.4.5: 4-digit page numbers (continuous-pagination journals like
    # PSPB where volume runs page numbers into the 1000s, e.g.
    # ``efendic_2022_affect`` with pages 1174-1185). Two patterns fire:
    #
    #   (A) RECURRING (v2.4.3) — same value appears ≥3 times. Catches PDFs
    #       where every page repeats the same volume number on its own line
    #       (rare for true page numbers, but happens for volume markers).
    #
    #   (B) SEQUENTIAL (v2.4.5) — ≥3 distinct standalone 4-digit values in
    #       the doc AND they cluster within a 50-page range (max - min ≤ 50)
    #       AND the average per-page gap is small (mean diff ≤ 3). This is
    #       the canonical continuous-pagination signature: page numbers
    #       monotonically increasing across the article. The conservative
    #       gates protect table cells (where 4-digit values would have
    #       larger spreads and irregular gaps).
    # Re-captured here, NOT reused from the P0 track above: the S9 `_track`
    # below used to diff against the snapshot taken before P0 ran, so P0's
    # page-number characters were republished under a second key —
    # `headers_removed` fired on documents containing zero headers (ask
    # 2026-08-22T114401Z, founding fixture).
    before = t
    four_digit_counts: dict[str, int] = {}
    for ln in t.split("\n"):
        s = ln.strip()
        if len(s) == 4 and s.isascii() and s.isdigit() and 1000 <= int(s) <= 9999:
            four_digit_counts[s] = four_digit_counts.get(s, 0) + 1

    # Pattern A: same value recurs ≥3 times.
    # Cycle 14 (v2.4.66) — exclude citation-year range (1900-2100). A
    # 4-digit value that repeats ≥3 times is most-often a citation year
    # ("House, R. J. 1971" cited in multiple table rows or the references
    # section), not a page number. Page numbers in the citation-year
    # range are extremely rare; corrupting a citation year by stripping
    # it is common and harmful (amle-1 had `1971` stripped under the old
    # rule).
    strip_set: set[str] = {
        s for s, c in four_digit_counts.items()
        if c >= 3 and not (1900 <= int(s) <= 2100)
    }

    # Pattern B: ≥3 distinct values clustered tightly together.
    #
    # v2.4.11: scan for the densest sub-cluster instead of computing global
    # spread. chan_feldman_2025_cogemo has page numbers 1228-1249 (21 values,
    # tight) PLUS year mentions like 1997 and 2023 in inline citations. The
    # old check `spread = max - min` saw the global span 1228-2023 (795
    # chars) and rejected the cluster outright. Now we slide a 50-window
    # across the sorted values, find the run with ≥3 values + mean diff ≤3,
    # and strip those.
    if len(four_digit_counts) >= 3:
        values = sorted(int(s) for s in four_digit_counts.keys())
        # Greedy clustering: walk sorted values, extend a cluster while the
        # next value is within 5 of the previous one. Pick the longest run
        # with ≥3 values that spans ≤50 and mean-diff ≤3.
        clusters: list[list[int]] = [[values[0]]]
        for v in values[1:]:
            if v - clusters[-1][-1] <= 5:
                clusters[-1].append(v)
            else:
                clusters.append([v])
        for cluster in clusters:
            if len(cluster) < 3:
                continue
            spread = cluster[-1] - cluster[0]
            if spread > 50:
                continue
            diffs = [cluster[i + 1] - cluster[i] for i in range(len(cluster) - 1)]
            mean_diff = sum(diffs) / len(diffs)
            if mean_diff <= 3.0:
                strip_set.update(str(v) for v in cluster)

    # Cycle 9b (v2.4.61 / NORMALIZATION_VERSION 1.9.15) — per-occurrence
    # gating to protect table sample-size values.
    #
    # The previous "strip every occurrence in strip_set" rule was a corpus-
    # level false-positive: A3 (academic level) strips thousands-separator
    # commas in N contexts (`Observations: 7,182` → `Observations: 7182`),
    # and pdftotext sometimes lands the bare N on its own line (right-aligned
    # in a regression table). chandrashekar 2020 has 4 regression columns
    # citing the SAME N=7182 → 4 standalone `7182` lines → Pattern A flags
    # `7182` as a page number → all 4 get stripped on pass 2 (pass 1 hasn't
    # seen A3 yet, so the line still reads `7,182` and S9 doesn't flag it;
    # this is what causes the non-idempotence). Stripping table N is real
    # production text loss.
    #
    # Discriminator: a per-page marker (page number / volume number) sits
    # ISOLATED — surrounded by prose, blank lines, or section headings. A
    # table cell value sits in a VERTICAL BLOCK of other numeric values
    # (other table cells in the same column). So: keep the line if EITHER
    # its nearest non-blank neighbor above OR below is numeric-only.
    four_digit_blanked = 0
    if strip_set:
        lines = t.split("\n")
        new_lines: list[str] = []
        for idx, ln in enumerate(lines):
            if ln.strip() not in strip_set:
                new_lines.append(ln)
                continue
            if _is_in_numeric_block(lines, idx):
                # Table-like context: keep. (Cycle 9b — clears chandrashekar
                # `7182`, aiyer `1118`/`1265`, and ~7 sibling regression-
                # table papers from the non-idempotent set.)
                new_lines.append(ln)
            else:
                # Blank the NUMBER, keep the BOUNDARY. A page number is very
                # often the first or last thing on its page, so this branch was
                # replacing a form-feed-bearing line with the empty string.
                new_lines.append(page_break_residue(ln))
                four_digit_blanked += 1
        t = "\n".join(new_lines)
    # Metric key: what this code blanks IS page numbers (the 4-digit
    # continuous-pagination form), so its count accumulates into
    # `page_numbers_stripped`. `headers_removed` was a misnomer this site
    # inherited — no header-removal happens here, and no other site writes
    # that key, so it is retired rather than kept exact-but-mislabelled.
    # The step code stays: `steps_applied` order is a compatibility surface.
    report._track(
        "S9_header_footer_removal", before, t, "page_numbers_stripped",
        count=four_digit_blanked,
    )

    # Limit consecutive newlines
    t = re.sub(r"\n{3,}", "\n\n", t)

    # ── D5 numeric-locale inference: DELETED in v2.4.129 ───────────────
    #
    # A document-level verdict used to be computed here and published on the
    # report. It is gone, with its whole apparatus. The short version: it gated
    # nothing, it was never released, and it was confidently WRONG on the one
    # real case ever found — an English paper whose ~130-cell comma-decimal
    # table scored `european_markers=0` because every marker it recognised
    # requires an operator and a table cell has none.
    #
    # docpluck assumes English papers in US numeric convention and passes
    # European numbers through unconverted. See `docs/SCOPE.md` and the marker
    # tables above, which survive as the vocabulary for a future LINE- or
    # TABLE-scoped guard — never for another document-level verdict.

    # ── Academic steps (A2-A5) ─────────────────────────────────────────
    # Note: A1 already ran above (before S9) to prevent number stripping

    if level == NormalizationLevel.academic:

        # A2 AND A3a WERE HERE AND ARE DELETED (v2.4.130, 2026-08-14).
        #
        # A2 restored a decimal point it believed the PDF had lost
        # (`p = 38.` -> `p = .38.`); A3a stripped thousands separators from
        # integers (`N = 1,182` -> `N = 1182`). They are deleted for DIFFERENT
        # reasons, recorded separately below so neither argument is used to
        # justify the other.
        #
        # ── A2 — it repaired the PAPER, which is not ours to repair ─────────
        #
        # Directive 2026-08-13: docpluck extracts and normalizes what is
        # PRINTED. A defect docpluck's own pipeline introduced is docpluck's to
        # fix; a defect the AUTHOR or the JOURNAL printed is not, because
        # docpluck has no channel through which to announce a repair, so a
        # silent one LAUNDERS a real error into a meta-science pipeline: the
        # consumer then validates a number the paper never printed, and the
        # author never learns.
        #
        # A2 had NO CITED PAPER anywhere in its code. Asked for one, both of
        # its firing sites in 297 English papers turned out to be the paper's
        # own error, confirmed by RASTERIZING the page rather than by asking an
        # extractor:
        #
        #   10.1177/0146167210380928 p13   prints `B = -0.28, SE = 0.31, p = 38.`
        #   10.1016/j.jesp.2016.11.001 p7  prints `t(186) = 3.90, p = 001, d = 0.6`
        #
        # In BOTH, correctly-dotted numbers sit on the same line — `0.28`/`0.31`
        # and `3.90`/`$4.00` — so the text layer did not drop anything. The
        # author did. A2 was rewriting a published typo into a plausible
        # statistic, 2 sites out of 2.
        #
        # THE DECIDING EVIDENCE, and why no gate can save this rule: the SAME
        # text shape has OPPOSITE OWNERS in two real English papers.
        # `10.1016/j.jesp.2009.12.011` p3 prints `p < 05` with no dot (the
        # author's error) while `10.1177/0956797613482946` p6 prints `p < .05`
        # and our OCR text layer lost it (ours). A layout-advance gate to
        # separate them was built and REFUTED — the second paper is a SCAN
        # whose char boxes come from an OCR engine rather than the typesetter,
        # so the gate manufactures its own evidence for exactly the case it
        # exists to catch. Under irreducible ambiguity the default is
        # PASS-THROUGH, because pass-through is reversible for the consumer and
        # a repair is not. The same reasoning retires W0n (see its own block).
        #
        # ── A3a — its purpose evaporated, and it produced 1000x errors ──────
        #
        # A3a existed to pre-empt A3. Its own comment said so: "This step
        # strips commas from ONLY the matched integer token in sample-size
        # contexts, SO A3 SEES THE ALREADY-CLEAN INTEGER AND LEAVES IT ALONE",
        # and "Runs in academic level because A3 itself is academic-only; in
        # standard level the commas are preserved by default (no A3 to corrupt
        # them)." A3 was deleted in v2.4.129. The rule was left standing with
        # nothing left to protect against, and what remained was not protection
        # but a default rewrite that DELETES a separator the paper printed.
        #
        # It also made the library answer one question three ways, which is the
        # "one concept, one table" failure (L-024). For `N = 1,182`:
        #     standard level                     ->  `1,182`   preserved
        #     academic + preserve_math_glyphs    ->  `1,182`   counted, not stripped
        #     academic, default                  ->  `1182`    stripped
        # A library that converts one input three ways has no contract at all.
        #
        # THE HARM, measured and rasterized twice independently:
        #   10.1177/0956797620935584  Battal et al., Psych Sci, Table S2 p24
        #     'df- satterthwaite' PRINTS  185,178   31,836   188,193
        #     we delivered                185178    31836    188193
        #     t-ratios         PRINT      -1,966    -7,799
        #     we delivered                -1966     -7799
        # A Satterthwaite df is FRACTIONAL by construction. The collision is
        # STRUCTURAL, not a tail case: A3a's discriminator ("every group after
        # the first is exactly 3 digits") is satisfied BY CONSTRUCTION for any
        # comma-locale number with a 3-digit integer part and 3-decimal
        # precision, so an affected table collides on EVERY qualifying row.
        # This class has already produced wrong published numbers downstream —
        # a consumer recorded `U = 55,890` read as `55.89`, publishing a
        # rank-biserial of 0.99938 where the truth is 0.38275.
        #
        # THE COUNTER-EVIDENCE, stated rather than buried: 137 A3a firing sites
        # read individually across 65 papers are 137/137 unambiguous US counts.
        # A3a was right almost always. That does not save it, because being
        # right is only a defence of a rewrite that is NEEDED, and once A3
        # was gone nothing needed it. `1,000` is not a problem; it is clearly
        # one thousand. Rewriting it to `1000` repairs nothing and REMOVES the
        # evidence a consumer would need to notice a European table — which is
        # precisely the evidence the future line-scoped locale guard requires.
        #
        # ITS TELEMETRY SAID THE OPPOSITE OF WHAT IT DID. The step was named
        # `A3a_thousands_separator_protect` and its metric key was
        # `thousands_separators_preserved`, while the operation was
        # `.replace(",", "")`. A consumer reading `changes_made` saw
        # "thousands_separators_preserved: 3" and would reasonably conclude
        # nothing had been lost. That is worse than no instrumentation: silence
        # invites a check, a false all-clear forecloses one.
        #
        # ── STATED CONSEQUENCE, not hidden ──────────────────────────────────
        #
        # Both are BREAKING output changes. `p = 38.` and `p < 05` now reach
        # the consumer as printed, and `N = 1,182` keeps its separator. This
        # MOVES WORK ONTO THE CONSUMER and can cost them coverage rather than
        # producing a loud failure: ESCImate's `pat_CI3` does not match
        # `[-0.60, -0,26]`, so an interval SILENTLY VANISHES from their record
        # instead of misparsing. That cost is real, was measured before the
        # decision, and was accepted by the owner of every consumer on
        # 2026-08-14, who directed that we ship the correct behaviour and
        # notify consumers to adapt afterwards.
        #
        # Pinned by tests/test_a2_does_not_repair_the_paper.py and
        # tests/test_a3a_thousands_separators_pass_through.py.
        # See docs/SCOPE.md and LESSONS.md L-026, L-029, L-031.

        # A3: Decimal comma normalization (European locale)
        #
        # Leading lookbehind (?<![a-zA-Z,0-9\[\(]) prevents four classes of
        # false positive:
        #
        # 1. Author affiliation superscripts — "Braunstein1,3" or "Wagner1,3,4"
        #    where the 1/3/4 are citation markers, not decimals. The letter
        #    before "1" (Braunstein) and the comma before "3" (Wagner middle)
        #    block those matches. Cross-ported from effectcheck/R/parse.R:189.
        #
        # 2. Multi-value CI content — "[0.45,0.89]" where A4 later fixes the
        #    comma-separated pair. The digit before the comma (4) would
        #    otherwise let A3 corrupt "5,089" -> "5.089" because the trailing
        #    "]" matches the lookahead. Excluding digits from the lookbehind
        #    blocks this.
        #
        # 3. Existing well-formed decimal lists like "0.5,0.8,1.2" where A3
        #    should leave the commas alone (they're separators, not decimals).
        #
        # 4. Statistical df brackets — "F[2,42]", "F(2,42)", "t(1,197)" where
        #    pdftotext produces the tight-no-space df form. Without excluding
        #    "[" and "(" from the lookbehind, A3 corrupts "F[2,42]=13.689"
        #    into "F[2.42]=13.689", which effectcheck's parser then fails to
        #    match. Regression discovered via MetaESCI D2 lost-source repro
        #    (10.15626/mp.2019.1723, 2026-04-11). The A3a step above handles
        #    N=/df= thousands separators before A3 runs, so excluding "(" here
        #    does not affect that path.
        #
        # The trailing lookahead keeps the original restrictive character set
        # (\s | ; ) ] | $). Broadening it to [^0-9a-zA-Z] caused A4 ordering
        # regressions historically.
        #
        # v2.4.17 (NORMALIZATION_VERSION 1.8.5): minor extension — add
        # `\.(?!\d)` to the lookahead so sentence-ending decimals like
        # "d = 0,87." get normalized to "d = 0.87." Same pattern A2 already
        # uses safely (line 1466 ``_A2_LOOKAHEAD``). The `(?!\d)` guard
        # blocks the thousands-separated-decimal case "1,234.567" — that
        # still doesn't match because the next char after the comma group
        # is `.` followed by a digit. Validated against the existing A3 +
        # A4 regression suite.
        # ── v2.4.127: A3 now converts ONLY in the VALUE POSITION ─────────────
        #
        # The lookbehind above is an enumeration of what may not precede the
        # number, and an enumeration is never complete. Measured on the
        # 101-PDF corpus, the shipped rule fired 29 times across 13 papers and
        # ~27 of those were not decimals at all — every one of them a shape the
        # lookbehind does not list:
        #
        #   'compared with controls.7,8 However'  -> 'controls.7.8 However'
        #        a Vancouver citation superscript run: the digits follow a
        #        SENTENCE PERIOD, which the lookbehind allows
        #   'up to ~25%6,28.'                     -> '...%6.28.'   (after '%')
        #   'Erik. T. Frank 1,2 , Lucie Kesner 3' -> 'Frank 1.2 ,'
        #        an affiliation run: only its INTERIOR is comma-preceded, so
        #        the first element was protected by nothing
        #   'Experiments 1,2 showed'              -> 'Experiments 1.2 showed'
        #   flattened ANOVA table cells '9,57'    -> '9.57'  (a df pair)
        #
        # The only two genuine European decimals in the whole corpus are
        # leading-zero hazard ratios ('0,92', '0,77'), which A3c converts on
        # its own. So the rule was ~2 right and ~27 wrong.
        #
        # The replacement discriminator is STRUCTURAL and positive rather than
        # a growing list of exclusions: an operator immediately before the
        # number proves the token is a VALUE. It is the same key ESCImate's
        # shared spec uses for its D1b rule ("the guard is the value position,
        # not the locale"), so both implementations now agree on the principle
        # rather than on a regex.
        #
        # Digit bounds carry the rest of the discrimination:
        #   - 1-2 digits AFTER the comma. A thousands group is EXACTLY three
        #     by construction, so this rule can never collide with A3a.
        #     STATED LIMIT (adversarial review, 2026-08-12, reproduced): the
        #     3-digit case is not merely "left ambiguous" — A3a has already
        #     RESOLVED it toward thousands and removed the comma, so
        #     `HR = 1,234` reaches the consumer as `1234` and a continental
        #     1.234 is unrecoverable downstream. That is the shared spec's
        #     agreed T1 default (it is the right default for English APA
        #     text, and `N = 1,182` needs it), but the consumer cannot
        #     "record that a value was resolved under ambiguity" if the
        #     evidence is gone. Raised with ESCImate rather than changed
        #     unilaterally: flipping it would alter every English paper.
        #   - 1-4 digits BEFORE it, so `M = 12,34` and `t = 1234,56` convert.
        #     The old rule required exactly one and silently missed both
        #     (ESCImate conformance case `decimal-two-integer-digits`).
        # The lookahead now admits a LIST comma — the divergence ESCImate
        # filed on 2026-08-09, where `t(28) = 2,21, d = 0,45` left `2,21`
        # unconverted and a parser read 2. Admitting `,` is safe ONLY under
        # the operator gate: measured over the corpus, admitting it without
        # the gate would have converted 52 citation/affiliation superscript
        # runs across 16 of 101 papers and zero real decimals, and an
        # adversarial pass then broke the narrower "comma + space" variant too
        # ('Studies 1,2, and 3 replicated' -> 'Studies 1.2, and 3').
        #
        # The admitted list comma carries `(?!\d)`: a list comma in prose is
        # followed by a space, a digit-run separator by a digit. Without it the
        # rule fired on an `=`-coded categorical enumeration — `Group = 1,2,3`
        # -> `Group = 1.2,3` — which is a value POSITION but not a value
        # (adversarial review, 2026-08-12; reproduced, then pinned).
        #
        # ACCEPTED, STATED COSTS — three, all measured, none hidden:
        #   1. A European decimal with no operator is left VERBATIM. That is
        #      "prose" in the common case ("The score was 123,4 on that
        #      scale") but the class is broader: a bare TABLE CELL has no
        #      operator either, so a flattened `Estimate | 1,23` column is not
        #      converted. Zero instances in the 101-PDF corpus, which contains
        #      no continental tables — an absence, not a proof.
        #   2. The operator does not prove "value" for a coding declaration:
        #      `Sex = 0,1 (0 = male, 1 = female)` still becomes `0.1`. Same
        #      shape as a real `d = 0,5`; undecidable without vocabulary.
        #      Pre-existing, unchanged, and stated rather than implied.
        #   3. Preserving an ambiguous token is NOT the same as getting it
        #      wrong: the source form is intact and both readings remain
        #      recoverable, where a fused pair is irreversible. Resolving it
        #      needs document-level locale evidence — the consumer's layer in
        #      the agreed split (ESCImate SPEC "Residual ambiguity").
        # `tools/diag/a3_comma_lookahead_scan.py`.
        # A3 and A3c WERE HERE AND ARE DELETED (v2.4.129, 2026-08-14).
        #
        # A3 converted an operator-gated European decimal comma
        # (`d = 0,45` -> `d = 0.45`); A3c converted a leading-zero decimal
        # (`(0,003)` -> `(0.003)`). Together with A3d, deleted earlier the same
        # day, they were docpluck's entire EU->US conversion apparatus.
        #
        # USER DIRECTIVE, 2026-08-14 — this is scope, not tuning:
        #
        #   docpluck's focus is ENGLISH papers in US locale formatting. We do
        #   not know how to handle EU numbers or conversions, and those are
        #   PASSED AS-IS. All "fixes" converting EU to US are stopped.
        #
        # The measurements that produced that directive, over 297 English
        # papers from the custodian (`tools/diag/repair_site_scan.py`):
        #
        #   A3   9 sites / 2 papers, and NOT ONE CORRECT.
        #        8 corrupted mathematical constraints in 10.1515/bpasts-2016-0057
        #          `|S| >= 2,`      ->  `|S| >= 2.2,`
        #        1 laundered an author's error in 10.1371/journal.pone.0285114
        #          `M = 26,21, SD = 28.88`  ->  `M = 26.21, ...`
        #   A3c  1 site / 297 papers, and it was a URL:
        #        10.1177/0146167210380928 p13
        #          `article/0,9171,1848755,00.html` -> `0.9171,...`  (404s)
        #
        # And where a comma decimal IS genuine — 10.1177/0956797620935584
        # Table S2, ~130 cells — the values are bare table cells with no
        # operator, so A3 could never see them anyway. The rules were not
        # merely risky; they were not doing the job they existed for, while
        # reliably damaging text that was correct.
        #
        # STATED CONSEQUENCE, not hidden: a European decimal now reaches the
        # consumer VERBATIM. That is a coverage change, and it is recoverable —
        # the source token is intact, so the consumer can decide for itself,
        # which it could not once we had already converted.
        #
        # Pinned by tests/test_european_numbers_pass_through.py.
        # See docs/SCOPE.md.


        # A3d WAS HERE AND IS DELETED (v2.4.129, 2026-08-14).
        #
        # It converted `p = ,025` -> `p = .025`, the "continental" spelling of an
        # APA leading-zero-free value (ESCImate shared spec rule D1b).
        #
        # Its entire justification was the string `p = ,025`, and that string was
        # never observed in a document. It came from a consumer's spec, was copied
        # into a reply doc, then a handoff, then the CHANGELOG, then
        # `docs/NORMALIZATION.md`, then into this file — acquiring the appearance
        # of consensus at every hop while remaining ONE UNCHECKED STRING. It was
        # recorded as "reproduced against unfixed code", which is true and
        # irrelevant: running a constructed string through the pipeline proves
        # what the CODE does, never that the SHAPE OCCURS.
        #
        # Measured over real English-language articles from the custodian:
        #     0 sites / 0 papers in 297 English papers   (repair_site_scan, 08-14)
        #     0 sites / 0 papers in a prior 600-paper hunt          (08-13)
        #
        # A rule with no observed input is pure false-positive surface for no
        # measured benefit. Deleting it cannot cost a consumer coverage, because
        # it never fired. The divergence from spec rule D1b is deliberate and is
        # reported outbound; if a real article — DOI and page — is ever found
        # printing this shape, the rule comes back with that citation attached.
        #
        # Pinned by tests/test_a3d_deleted_leading_comma_passes_through.py, which
        # asserts the shape passes through AND that no step named A3d is tracked:
        # a rule left in place "disabled" is dead code the next reader re-enables.
        #
        # Directive 2026-08-13: a rule must point at a real paper.
        # Repetition is not verification.

        # A3b: Statistical df-bracket harmonization (MetaESCI D2, 2026-04-11)
        #
        # Some PDFs encode F/t/chi2 degrees-of-freedom with square brackets
        # instead of parentheses — e.g. pdftotext produces "F[2,42]= 13.689"
        # from 10.15626/mp.2019.1723 where the paper visually uses parens.
        # effectcheck's parse.R only matches `F\s*\(`, so these rows are
        # silently dropped. Convert the bracket form to canonical parens
        # when the bracket follows a short stat identifier AND is followed
        # by `=` (the assignment to a numeric value). The `=` lookahead is
        # the load-bearing constraint — it blocks false positives on
        # `ref[1,2]`, `fig[1,2]`, `eq[1,2]` which look structurally
        # identical but are citation/figure/equation references, not stats.
        before = t
        t = re.sub(
            r"(\b[A-Za-z][A-Za-z0-9]{0,3})\[(\s*\d+(?:\.\d+)?\s*,\s*\d+(?:\.\d+)?\s*)\](?=\s*=)",
            r"\1(\2)",
            t,
        )
        report._track("A3b_stat_bracket_to_paren", before, t, "stat_brackets_fixed")

        # A4: CI delimiter harmonization
        before = t
        # A4a: middle-period → comma inside CI-shaped brackets/parens (ESCIcheck
        # 2026-05-24 D2: `[0.25.0.54]` → `[0.25, 0.54]`). Some PDFs render the
        # CI comma glyph as a period (font substitution or pdftotext mapping),
        # which downstream parsers cannot disambiguate from a decimal-continuation
        # and so they drop the CI entirely.
        #
        # v2.4.129 — NOW REQUIRES CONFIDENCE-INTERVAL CONTEXT. The old guard was
        # "each side must be `\d+\.\d+`", justified as blocking a section ref
        # like `[1.2.3]` where the trailing token has no decimal. That is true
        # for THREE components and false for FOUR, which have a decimal on both
        # sides and sail straight through:
        #
        #   10.3389/fpsyg.2023.1214699 (Frontiers, English)
        #     '...regarding the semantic annotation (3.2.2.1)' -> '(3.2, 2.1)'
        #     '...and the quantification (3.2.2.2) of lexemes' -> '(3.2, 2.2)'
        #
        # This is worse than an ordinary corruption: it FABRICATES a statistic
        # that is not in the paper, and `(3.2, 2.1)` has its bounds in DESCENDING
        # order — the shape of a *reversed confidence interval*, which is one of
        # the exact defect classes our consumers are being asked to detect. We
        # would be manufacturing the defect the downstream tool exists to catch.
        # Found by `tools/diag/non_statistic_corpus_scan.py` on its first run.
        #
        # The remedy is POSITIVE rather than another exclusion, because an
        # enumeration of what must not match is never complete — that is this
        # module's entire defect history. The rule is named for the confidence
        # interval; if nothing establishes that the bracket IS one, it does not
        # fire. Where the evidence is absent we pass through, leaving the source
        # intact and both readings recoverable.
        #
        # MEASURED, and recorded so a later pass can go further: over 148
        # English papers from the custodian this arm matched **0 times** in
        # either bracket form (`tools/diag/repair_site_scan.py` companion probe),
        # while its false-positive shape occurred twice in a 60-paper sample. Its
        # original justification cites no DOI. On that evidence it is a DELETE
        # candidate like A3d; it is GUARDED rather than deleted here only because
        # proving the target never occurs needs a wider hunt than this run made.
        # The context that proves it IS an interval, in the two forms real papers
        # actually use. Both come from real sources, neither is invented:
        #
        #   (a) the words        '95% CI (0.25.0.54) overlapped zero'
        #   (b) the ESTIMATE     'd=0.39[0.25.0.54]'   collabra_57785 abstract,
        #                        the shape A4a was originally built for — note it
        #                        carries NO 'CI' text at all, which is why an
        #                        earlier draft of this guard requiring the words
        #                        broke the rule's own evidenced target.
        #
        # (b) requires the preceding token to be a DECIMAL (`\d+\.\d+`), not any
        # digit: an estimate has a decimal point, whereas the prose that precedes
        # a section reference ends in a word ('annotation', 'section', 'see') or
        # a bare integer ('in Experiment 2'). That is what separates
        # `d=0.39[0.25.0.54]` from `the semantic annotation (3.2.2.1)`.
        _A4A_INTERVAL_CONTEXT = re.compile(
            r"(?:\bCI\b|\bC\.I\.|confidence\s+interval)[^\[\(]{0,24}$"
            r"|\d+\.\d+\s*$",
            re.IGNORECASE,
        )

        def _a4a_middle_period(m: "re.Match[str]", open_ch: str, close_ch: str) -> str:
            if not _A4A_INTERVAL_CONTEXT.search(m.string[:m.start()]):
                return m.group(0)
            return f"{open_ch}{m.group(1)}, {m.group(2)}{close_ch}"

        t = re.sub(
            r"\[(\s*[-+]?\d+\.\d+)\s*\.\s*([-+]?\d+\.\d+\s*)\]",
            lambda m: _a4a_middle_period(m, "[", "]"),
            t,
        )
        t = re.sub(
            r"\((\s*[-+]?\d+\.\d+)\s*\.\s*([-+]?\d+\.\d+\s*)\)",
            lambda m: _a4a_middle_period(m, "(", ")"),
            t,
        )
        # Semicolons → commas inside square brackets and parens
        t = re.sub(r"\[(\s*[-+]?\d*\.?\d+)\s*;\s*([-+]?\d*\.?\d+\s*)\]", r"[\1, \2]", t)
        t = re.sub(r"\((\s*[-+]?\d*\.?\d+)\s*;\s*([-+]?\d*\.?\d+\s*)\)", r"(\1, \2)", t)
        # Curly braces → square brackets, ONLY for a confidence interval. Braces
        # are set notation far more often than an interval: 10.1038/s41562-026-
        # 02417-4 p35 prints "a shift factor d ∈ {1, 2}" (two scenarios) and this
        # arm published "d ∈ [1, 2]", a continuum (raster 2026-10-14).
        # The interval reading needs the words that say so just before the brace
        # -- "confidence interval was {−.18, −.01}" (10.1016/j.jesp.2011.08.004
        # p93) -- read from a bounded window, never the whole prefix.
        _A4_BRACE_CI_CONTEXT = re.compile(
            r"(?:\bCI\b|\bC\.I\.|confidence\s+intervals?)[^\[\(\{.;]{0,24}$",
            re.IGNORECASE,
        )

        def _a4_brace(m: "re.Match[str]") -> str:
            if not _A4_BRACE_CI_CONTEXT.search(m.string[max(0, m.start() - 60):m.start()]):
                return m.group(0)
            return f"[{m.group(1)}, {m.group(2)}]"

        t = re.sub(r"\{\s*([-+]?\d*\.?\d+)\s*[,;]\s*([-+]?\d*\.?\d+)\s*\}", _a4_brace, t)
        # Normalize spacing inside brackets and parens.
        #
        # v2.4.129: at least ONE side must carry a DECIMAL POINT. Without that,
        # this arm asserted "the comma is a separator" on a token where, under
        # the 2026-08-14 scope directive, docpluck has no basis for the claim:
        #
        #     '(0,003)'  ->  '(0, 003)'     a European p-value rendered as a
        #                                   two-element pair — a reading the
        #                                   paper never printed
        #     '[0,05]'   ->  '[0, 05]'
        #
        # Found immediately after A3/A3c were deleted: with the converters gone,
        # `(0,003)` reaches this arm intact and it invents the separator reading
        # that A3c used to invent the decimal reading. **The same defect wearing
        # the other hat**, which is worth stating — removing a rule can expose a
        # sibling that was previously masked by it.
        #
        # A real CI carries decimals on its bounds (`[7.77,31.28]`), so requiring
        # one is a positive signature rather than another exclusion. Spacing is
        # cosmetic; asserting a reading is not, and only the second needs
        # evidence.
        _A4_SPACING_NEEDS_A_DECIMAL = r"(?=[^]\)]*\.\d)"
        # The same defect wearing the US hat (class sweep 2026-11-18): a tight
        # comma that groups exactly three digits is a thousands separator under
        # docpluck's English + US scope, so `t(1,234.5)` (one Welch df of
        # 1,234.5) and `[12,345.6]` keep their comma. Spacing them asserted a
        # two-number reading -- `t(1, 234.5)` -- while `t(1,234)` was left whole.
        # A tight F df pair printed as `F(1,234.5)` is ambiguous between the two
        # readings; it passes through as printed, which keeps both recoverable.
        _A4_GROUPED = re.compile(r"[\[(]\s*[-+]?[1-9]\d{0,2},\d{3}(?:\.\d+)?\s*[\])]")

        def _a4_spacing(template: str):
            rep = keep_break_in_rejoin(template)

            def _sub(m: "re.Match[str]") -> str:
                if _A4_GROUPED.fullmatch(m.group(0)):
                    return m.group(0)
                return rep(m)
            return _sub

        t = re.sub(r"\[" + _A4_SPACING_NEEDS_A_DECIMAL +
                   r"\s*([-+]?\d*\.?\d+)\s*,\s*([-+]?\d*\.?\d+)\s*\]",
                   _a4_spacing(r"[\1, \2]"), t)
        t = re.sub(r"\(" + _A4_SPACING_NEEDS_A_DECIMAL +
                   r"\s*([-+]?\d*\.?\d+)\s*,\s*([-+]?\d*\.?\d+)\s*\)",
                   _a4_spacing(r"(\1, \2)"), t)
        report._track("A4_ci_delimiter_harmonization", before, t, "ci_delimiters_fixed")

        # A5: Math symbol and Greek letter normalization
        # When preserve_math_glyphs=True (render path), this block is SKIPPED
        # so the rendered .md preserves source glyphs (\u03B2, \u03B4, \u03C7\u00B2, \u03B7\u00B2, \u00B2, \u2080, etc.)
        # exactly as printed. Default False preserves backward-compatible
        # behavior for stat-extraction callers (D5 audit, regex matching).
        # See CLAUDE.md ground-truth rule + memory feedback_ground_truth_is_ai_not_pdftotext.
        before = t
        if preserve_math_glyphs:
            # Skip A5 entirely \u2014 preserve source glyphs.
            report._track("A5_skipped_preserve_math_glyphs", before, t, "preserved")
        else:
            # U+00D7 -> `*`, not the letter `x` (contract v2.0). The letter
            # collides with a variable named x: `2 x 3 design` and `x10^9`
            # are indistinguishable from an expression involving x. `*` is
            # unambiguous in the operand position; a significance star is
            # positionally distinct (it TRAILS a value, never sits between
            # two operands).
            t = t.replace("×", "*")     # multiplication sign
            t = t.replace("\u2264", "<=")     # less-than-or-equal
            t = t.replace("\u2265", ">=")     # greater-than-or-equal
            t = t.replace("\u2260", "!=")     # not-equal

            # Greek -> ASCII, from THE canonical table in `docpluck.symbols`.
            #
            # This block used to be a hand-written chain of ten .replace()
            # calls, and `extract.py`'s SMP fallback (retired 2026-09-24) carried a SECOND,
            # DIFFERENT chain. They disagreed on 9 of 9 shared letters, so the
            # same chi-square left as `chi2` or `ch2` depending purely on
            # which extraction path ran -- and a consumer matching `chi2(`
            # silently never checked the test on one of them. Both paths now
            # read `docpluck.symbols`, which is published to consumers via
            # `symbol_contract()`.
            #
            # Composite forms first: eta + superscript-2 must become `eta2`,
            # and the space variant likewise, before bare letters are mapped.
            t = t.replace("η²", "eta2")
            t = t.replace("χ²", "chi2")
            t = t.replace("ω²", "omega2")
            t = re.sub(r"η\s*2", "eta2", t)
            t = re.sub(r"χ\s*2", "chi2", t)
            t = re.sub(r"ω\s*2", "omega2", t)
            t = t.translate(_GREEK_TRANSLATION)

            # Uppercase Greek VISUALLY IDENTICAL to a Latin capital is mapped
            # ONLY as a standalone token. A broken font encoding emitting
            # Greek Alpha for a Latin A inside a word would otherwise turn
            # `ANOVA` into `AlphaNOVA` -- corrupting prose to fix a symbol.
            # Standalone, the codepoint is the only evidence there is, and it
            # says Greek: an author who meant `A` would have typed `A`.
            t = _GREEK_AMBIGUOUS_UPPER_RE.sub(
                lambda m: GREEK_UPPER_AMBIGUOUS_TO_ASCII[m.group(0)], t
            )

            # EXPONENT GUARD, before any superscript is flattened: a run that
            # directly follows an ASCII digit is an exponent, not a symbol
            # suffix, and flattening would FUSE it into the mantissa
            # (`×10⁹/L` -> `x109/L`). Caret notation instead — see
            # _SUPERSCRIPT_EXPONENT_RE for the full argument. Must run BEFORE
            # the per-character replaces below, which destroy the distinction.
            t = _SUPERSCRIPT_EXPONENT_RE.sub(_superscript_run_to_caret, t)

            # Superscript digits → regular digits (² → 2, ³ → 3, etc.)
            t = t.replace("\u00B2", "2")   # ²
            t = t.replace("\u00B3", "3")   # ³
            t = t.replace("\u00B9", "1")   # ¹
            t = t.replace("\u2070", "0")   # ⁰
            t = t.replace("\u2074", "4")   # ⁴
            t = t.replace("\u2075", "5")   # ⁵
            t = t.replace("\u2076", "6")   # ⁶
            t = t.replace("\u2077", "7")   # ⁷
            t = t.replace("\u2078", "8")   # ⁸
            t = t.replace("\u2079", "9")   # ⁹

            # SUBSCRIPTS -> `_` + ASCII, as a RUN (contract v2.0).
            #
            # Contract v1.0 fused a subscript into the token before it, which
            # produced tokens that read as something else entirely:
            #
            #     eta-squared-partial  ->  'eta2p'   the p collides with p-value
            #     M-sub-p              ->  'Mp'      or a variable named Mp?
            #     M-sub-beta           ->  'Mbeta'   reads as one word
            #
            # `_` is the universal plain-text subscript convention and makes the
            # boundary explicit, so a real variable named `Mp` stays distinct
            # from M-sub-p. It applies as ONE rule to every subscript rather
            # than a per-symbol special case, and effectcheck's own alternation
            # already carries underscore forms (`eta_p2`, `eta_p^2`), so the
            # shape is one consumers expect.
            #
            # RUN-based, so `BF01` takes a single underscore (`BF_01`) rather
            # than one per character. The underscore is only inserted when the
            # run actually follows a word character — a subscript with nothing
            # to attach to is just transliterated.
            t = _SUBSCRIPT_RUN_RE.sub(_subscript_run_to_ascii, t)

            report._track("A5_math_symbol_normalization", before, t, "math_symbols_normalized")

        # A6: Footnote marker removal after a CLOSING BRACKET only.
        #
        #     "95% CI [0.1, 0.5]²" -> "95% CI [0.1, 0.5]"   a footnote marker
        #     "the value 10⁹"      -> UNCHANGED             an EXPONENT
        #
        # -- THE DEFECT THIS FIXES (v2.4.133), and why it survived --
        #
        # The left context used to be `[\d\]\)]`, under the comment "A5 already
        # converted ² -> 2, so we look for isolated digits after ] ) or stat
        # values." THAT PREMISE IS FALSE WHENEVER `preserve_math_glyphs=True`,
        # because A5 is SKIPPED in that mode -- the step trace literally records
        # `A5_skipped_preserve_math_glyphs`. A6 then met the raw superscript
        # codepoints A5 would have turned into carets and DELETED them, on the
        # one path whose whole contract is not to touch glyphs:
        #
        #     normalize_text("the value 10⁹", academic, preserve_math_glyphs=True)
        #         -> "the value 10"        A BILLION-FOLD ERROR
        #     normalize_text("N = 42³",      academic, preserve_math_glyphs=True)
        #         -> "N = 42"
        #
        # ...and it was booked as `footnotes_removed: 1`, so the telemetry
        # asserted a footnote had been stripped while a published exponent was
        # destroyed. This is the exact loss `W0p`'s own docstring warns about --
        # "deleting the wrong one loses nine orders of magnitude" -- committed by
        # a different step in the same file. Note the inversion: a REAL footnote
        # marker after a word ("Smith et al.¹") never matched at all, so the
        # rule spared the case it was written for and deleted the case it was
        # warned about.
        #
        # -- WHY THE LEFT CONTEXT IS NOW BRACKETS ONLY --
        #
        # After a DIGIT, a superscript digit is ambiguous between an exponent
        # and a footnote marker, and the codepoint alone cannot separate them --
        # which is precisely why `W0p` exists and reads font size and baseline.
        # A6 has no typographic evidence at all, so under "if you cannot point
        # at something the renderer emitted, pass through" it must not decide.
        # After `]` or `)` the ambiguity is gone: nothing exponentiates a closing
        # bracket, so the slot is grammatically impossible for an exponent --
        # the one form of evidence this rule can legitimately claim.
        #
        # Cost: `p < .001¹` keeps its marker, a visible and recoverable
        # cosmetic residue. `10⁹ -> 10` is an unrecoverable error in a published
        # number. Not a close call. Nothing is lost on the
        # `preserve_math_glyphs=False` path, where A5 has already rewritten every
        # superscript to caret form before A6 runs.
        before = t
        t = re.sub(
            r"([\]\)])[\u00B9\u00B2\u00B3\u2070\u2074-\u2079\u2080-\u2089](?=\s|[,;.\)]|$)",
            r"\1", t
        )
        report._track("A6_footnote_removal", before, t, "footnotes_removed")

        # ── A7: DOI cross-line repair (Request 9, document-wide) ─────────
        # pdftotext sometimes wraps long DOIs across a line, e.g.
        # "(doi:10.\n1007/s10683-020-09663-x)". Rejoin them. The `doi:` prefix
        # in the lookbehind chain is load-bearing — without it the rule
        # would damage decimals at line ends in normal prose. The lookahead
        # refuses the next entry of a numbered list: `doi: 10.1371/journal.pmed.
        # 0020124.` / `10. C. G. Begley` (10.1126/science.aac4716, refs 9-10) is
        # a DOI that ends the entry plus the number `10.` of the next one.
        before = t
        t = re.sub(r"(doi:\s*\S*?\d)\.\s*\n\s*(\d)(?!\d{0,2}\.[ \t])", r"\1.\2", t,
                   flags=re.IGNORECASE)
        report._track("A7_doi_rejoin", before, t, "doi_rejoined")

        # ── R2 + R3: References-section repairs (Request 9) ──────────────
        # R2 scrubs page-number digits glued mid-reference (silent corruption
        # of titles). R3 joins continuation lines so each reference is on a
        # single logical line. Bounded to detected references spans; iterate
        # right-to-left so prior span offsets remain valid after edits.
        _refs_spans = _find_references_spans(t)
        r2_count_total = 0
        r3_joins_total = 0
        for r_start, r_end in reversed(_refs_spans):
            refs_text = t[r_start:r_end]

            # R3 page-break stitch (D2, Scimeto 2026-06-12): inside
            # a bibliography a form-feed (page break) NEVER coincides with a
            # paragraph boundary — entries are delimited by ref-starts, not blank
            # lines. When an entry straddles a page break, pdftotext emits
            # "…based on\n\n\x0cArticle\nhistology…(2008)." — the blank line +
            # form feed split the entry, so R3's normal continuation join (which
            # resets on a blank line) leaves the tail (and its year) detached,
            # orphaning nat_comms_2 ref 34's "(2008)". Collapse each form-feed
            # junction (and the blank line(s) around it) to a single newline so
            # the tail rejoins the head as an ordinary continuation. The running-
            # header label on the new page ("Article") is stripped upstream by
            # P0r (_CATEGORY_LABEL_HEADER); any that survives is handled by the
            # continuation join, but the year is recovered regardless.
            # ⚠️ THIS IS A DELIBERATE PAGE-BOUNDARY REMOVAL, NOT AN L-052 EATER.
            # It is flagged because a form-feed census WILL land here and it
            # looks exactly like the nine accidental sites closed in v1.9.61.
            #
            # MEASURED 2026-08-28 over a 70-paper strided sample: of the 165
            # form feeds still removed after those nine were fixed, **160 are
            # these two lines** and 5 were the accidents. So this is now the
            # single largest remaining boundary loss in the pipeline, and it is
            # intentional: a bibliography entry straddling a page break must
            # rejoin, and the cited case is real (nat_comms_2 ref 34's `(2008)`
            # is orphaned otherwise).
            #
            # NOT SWEPT IN with the accidental sites, deliberately. Preserving
            # the boundary here means threading it through R3's continuation
            # join, `_pair_two_column_bibliography` and a `strip()`-based entry
            # loop, any of which could regress a documented real-paper repair —
            # so it is a scoped change with its own evidence, not a line to
            # change while fixing something else. The cost is page offsets in
            # the REFERENCES section, which is where statistics least often
            # live; the benefit is entries that stay whole. If a consumer needs
            # page offsets through the bibliography, THAT is the trigger to
            # reopen this, and the number to beat is 160 of 994.
            refs_text = re.sub(r"[ \t]*\n[ \t\n]*\f[ \t]*", "\n", refs_text)
            refs_text = refs_text.replace("\f", "\n")

            # R3 pre-pass (Cycle 15 v2.4.67): two-column bibliography
            # pairing. pdftotext renders some 2-column bibliographies by
            # streaming the entire NUMBER column first, then the entire
            # ENTRY column. The result looks like
            #     References
            #     1.
            #     2.
            #     ...
            #     16.
            #
            #     Thaler RH. 1999 ...
            #     Zhang CY, Sussman AB. 2018 ...
            #     ...
            # R3's continuation-join would smash `1.\n2.\n3.\n...` into one
            # line and detach the entries entirely (Li&Feldman 2025 RSOS).
            # Detect a leading run of bare `\d+\.` lines that form a
            # sequential 1..N or 1..N-with-gaps sequence followed by the
            # same number of entry-shaped lines, and pair them up before
            # the continuation pass runs.
            # With the page geometry, pair each number with the entry it is
            # printed beside (exact); the text-only pairing below stays the
            # fallback for whatever the geometry did not settle.
            refs_text, n_paired = _pair_reference_numbers_via_layout(refs_text, _w0s_layout)
            if n_paired:
                record_fallback("r3_reference_numbers_paired_via_layout", detail=str(n_paired))
            refs_text = _pair_two_column_bibliography(refs_text)

            # R3 first: continuation join must run before R2 because R2's
            # lowercase-surround guard relies on the page-number being
            # surrounded by content from the SAME logical line.
            before_r3 = refs_text
            lines = refs_text.split("\n")
            joined: list[str] = []
            # Index in ``joined`` of the entry currently being built. Unlike the
            # previous ``joined[-1]`` check, this survives blank lines: within a
            # bibliography a blank line is a page-break artifact (entries are
            # single-newline separated), so a continuation line that follows a
            # blank still belongs to the entry above it. This rejoins entries
            # split across a page break — e.g. nat_comms_2 ref 34, whose
            # "(2008)" year sat past the page-break blank after the running
            # header was stripped (D2). Entry boundaries are still established
            # solely by _looks_like_ref_start, so genuinely separate entries do
            # not merge.
            cur_entry = -1
            saw_blank = False
            # The number of the last numbered entry started. An entry numbered
            # exactly one more opens a new entry even when its first author is
            # lowercase ("99. de Kock W", 10.1098/rsos.240120), which the
            # capital-letter start patterns cannot see.
            last_num = None
            for line in lines:
                stripped = line.strip()
                if not stripped:
                    joined.append("")
                    saw_blank = True
                    continue
                is_start = _looks_like_ref_start(stripped)
                num_m = _NUMBERED_REF_LEAD_RE.match(stripped)
                if not is_start and num_m and last_num is not None and int(num_m.group(1)) == last_num + 1:
                    is_start = True
                if (
                    not is_start
                    and cur_entry >= 0
                    and _REF_START_AUTHOR_YEAR_ANY.match(stripped)
                    and _entry_is_complete(joined[cur_entry])
                ):
                    is_start = True
                if is_start and num_m:
                    last_num = int(num_m.group(1))
                bridged = False
                if cur_entry >= 0 and not is_start:
                    if saw_blank:
                        # Crossing a blank line: only bridge when the current
                        # entry is syntactically INCOMPLETE (does not end with
                        # sentence-terminal punctuation). A page-break split
                        # leaves the head mid-clause ("…EAE based on"), so the
                        # tail rejoins; a COMPLETED entry ("…46, 215-39.")
                        # followed by a blank is the end of the list, and the
                        # next block ("Cite this article: …") is post-reference
                        # trailer that must NOT be absorbed.
                        prev = joined[cur_entry].rstrip()
                        if prev and prev[-1] not in ".?!":
                            joined[cur_entry] = prev + " " + stripped
                            bridged = True
                    else:
                        joined[cur_entry] = (
                            joined[cur_entry].rstrip() + " " + stripped
                        )
                        bridged = True
                if not bridged:
                    joined.append(stripped)
                    cur_entry = len(joined) - 1
                saw_blank = False
            refs_text = "\n".join(joined)
            r3_joins_total += before_r3.count("\n") - refs_text.count("\n")

            # R2: scrub orphan page-number digits that appear surrounded by
            # lowercase letters (so we don't touch volume numbers, page
            # ranges with hyphens, or year boundaries).
            #
            # v2.4.17 (NORMALIZATION_VERSION 1.8.5): body-noun exception
            # list. Some PDFs (e.g. amle_1) have many standalone-digit lines
            # that are table cell values, NOT page numbers — those falsely
            # contaminate ``_raw_page_numbers``. Guard against false-positive
            # strips on legitimate body phrases like "first 20 years",
            # "1,675 participants", "3,000 hours" by checking the 30-char
            # window after the matched digit for a body-noun keyword
            # (years/days/participants/etc.). If a body noun follows, the
            # digit is part of prose — leave it alone. See
            # ``_R2_BODY_NOUN_PATTERN`` and ``_r2_is_body_phrase``.
            for pg in _raw_page_numbers:
                pat = re.compile(r"(?<=[a-z])(\s+)" + re.escape(str(pg)) + r"(\s+)(?=[a-z])")
                # Use a sub-callable so we can inspect each match individually
                # and skip body-phrase contexts (see ``_r2_is_body_phrase`` —
                # v2.4.17 guard against false-positive strips on legitimate
                # body phrases like "first 20 years"). Track strip count
                # explicitly because ``subn`` counts both preserved and
                # stripped matches.
                pg_str = str(pg)
                _r2_strip_count = [0]
                _captured_refs = refs_text  # closure: read original text
                def _r2_repl(m, _pg=pg_str, _refs=_captured_refs, _c=_r2_strip_count):
                    if _r2_is_body_phrase(_pg, _refs, m.start() + len(m.group(1))):
                        return m.group(0)  # preserve — body phrase
                    if _r2_printed_inline(text, _refs, m, _pg):
                        return m.group(0)  # preserve — printed on one line
                    _c[0] += 1
                    return " "
                refs_text = pat.sub(_r2_repl, refs_text)
                r2_count_total += _r2_strip_count[0]

            t = t[:r_start] + refs_text + t[r_end:]

        report.steps_applied.append("R2_inline_pgnum_scrub")
        if r2_count_total > 0:
            report.changes_made["inline_pgnum_scrubbed"] = r2_count_total
            report.steps_changed.append("R2_inline_pgnum_scrub")

        report.steps_applied.append("R3_continuation_join")
        if r3_joins_total > 0:
            report.changes_made["ref_continuations_joined"] = r3_joins_total
            report.steps_changed.append("R3_continuation_join")

    # ── Late line-join re-application on stabilized line positions ──────
    # S9 strips repeated header/footer lines via ``"\n".join`` over a filtered
    # list — when an intermediate line is dropped, the two surrounding lines
    # become adjacent with a single `\n` between them. If those neighbours are
    # body prose, stats, or hyphenated word parts, the join produces a fresh
    # line-break boundary that S7/S8/A1 already ran past. R2/R3 reference
    # continuation joins can also shift line positions late. Same idempotency
    # pattern as H0r: re-apply the line-join patterns now, on the stabilized
    # line positions, so a second normalize pass finds nothing to do.
    # (run 9 cycle 8 — JOIN bucket.)
    before = t
    # S7r: hyphenation
    t = re.sub(r"([a-z])-\n(?=[a-z])", r"\1", t)
    # S8r: general prose line-break (Greek-aware as in S8)
    t = re.sub(r"([a-z,;])\n(?=[a-zα-ω])", r"\1 ", t)
    if level == NormalizationLevel.academic:
        # A1r: re-apply the stat line-break patterns (same as the A1 block
        # above, in lookahead form so a chained run converges in one pass).
        # The whitespace-around-newline class is `[ \t]*` (horizontal only),
        # NOT `\s*` — `\s*` would match `\n` too and so cross a `\n\n`
        # paragraph break. After S9 strips column-bleed fragments (e.g. the
        # `01\n02\n03\n04\n05` between `p` and `= .05`), the residue is
        # `p\n\n= .05`, a paragraph break — the test_column_bleed
        # _too_many_fragments_ignored contract requires that be LEFT alone.
        # Single-line-removal by S9 / R3 leaves a *single* `\n` between
        # neighbours (`"\n".join` of a filtered list), which is exactly what
        # the strict `[ \t]*\n[ \t]*` boundary matches and joins.
        t = re.sub(r"([pP])[ \t]*\n[ \t]*(?=[=<>])", r"\1 ", t)
        t = re.sub(r"([pP]\s*[=<>])[ \t]*\n[ \t]*(?=\d)", r"\1 ", t)
        t = re.sub(r"(OR|CI|RR)[ \t]*\n[ \t]*(?=\d)", r"\1 ", t)
        t = re.sub(r"(95\s*%)[ \t]*\n[ \t]*(?=CI)", r"\1 ", t)
        t = re.sub(r"([=<>])[ \t]*\n[ \t]*(?=[-\d.])", r"\1 ", t)
        t = re.sub(r"([,;])[ \t]*\n[ \t]*(?=p\s*[<=>])", r"\1 ", t)
        t = re.sub(r"([,;])[ \t]*\n[ \t]*(?=\d+%\s*CI)", r"\1 ", t)
        # Cycle 12 (v2.4.64) — cross-paragraph stat-continuation join.
        # A1 (which uses `\s*` and so crosses paragraph breaks) runs BEFORE
        # S9 strips header/footer lines. So a stat row like
        #   `r(1798) = -0.27,\n\n472\n\nJournal of Decision Making, ...\n\n95% CI [-0.31, ...]`
        # has so much intervening junk that A1's lookahead fails on pass 1;
        # only after S9 strips the junk (producing `,\n\n95% CI`) can the
        # join happen, and that's pass 2. The two patterns below are the
        # paragraph-crossing variants of the comma-to-stat-continuation
        # patterns above — restricted to the high-confidence prefixes
        # `\d+% CI` and `p [<=>]` because no real paragraph STARTS with
        # those tokens (test_column_bleed_too_many_fragments_ignored is
        # unaffected — its input has no leading `,`/`;`).
        # Clears korbmacher (2 papers) from the non-idempotent set.
        t = re.sub(r"([,;])\s*\n\s*\n\s*(?=\d+%\s*CI)",
                   keep_break_in_rejoin(r"\1 ", after=True), t)
        t = re.sub(r"([,;])\s*\n\s*\n\s*(?=p\s*[<=>])",
                   keep_break_in_rejoin(r"\1 ", after=True), t)
        # Cycle 13 (v2.4.65) — same shape, applied to `=/<>` → digit/dot
        # continuations. li-feldman-fox has `p =\n\n\x0cFox et al. (2005)...
        # \n\n38\n\n.25, OR = .96, 95%CI [.90, 1.03])` where A1's
        # `([=<>])\s*\n\s*([-\d.])` pattern fails on pass 1 (the journal-
        # header text isn't `\s`); S9 strips the header + page number,
        # leaving `p =\n\n.25` — but A1 is over. Pass 2 joins on the
        # cleaned form. The lookahead `(?=[-\d.])` is the load-bearing
        # constraint — real paragraphs rarely START with a leading dot
        # or `-digit`.
        # The optional label group puts a page boundary BEFORE `p`, not between
        # `p` and `=` (keep_break_in_rejoin). It does not change what joins.
        # BOUNDED: an unbounded `\S+?` rescans a long token from every start
        # position -- quadratic (test_normalize_scales_sub_quadratically_on_
        # pathological_input: 0.94 s -> 4.79 s per doubling, 2026-10-08).
        # The label must START a token (`(?<!\S)`): a glued run longer than the
        # bound otherwise matched from mid-token and put the boundary inside
        # `1.25` (consult 2026-10-09, Sonnet). Unmatched, the boundary falls
        # back to the operator, as before 4a1471d.
        t = re.sub(r"((?<!\S)\S{1,24}?[ \t]*)?([<>]?=|[<>])\s*\n\s*\n\s*(?=[-.]?\d)",
                   keep_break_in_rejoin(r"\1\2 "), t)
        # Cycle 15 (v2.4.67) — cross-paragraph variant of the
        # (OR|CI|RR) → digit A1r join. Same JOIN-after-STRIP pattern as
        # cycles 12/13: A1 (single-newline form) runs BEFORE S9 strips
        # column headers / footer noise between the stat label and its
        # value, so a `Mortality Hazard Ratio\n\n95% CI\n\n2.046***`
        # block fails to join in pass 1; S9 then strips the intervening
        # boilerplate, leaving `CI\n\n2.046***`, which A1 has already
        # missed. Pass 2's A1 catches it — that is the non-idempotence.
        # Clears demography-5 (Hazard-Ratio + Odds-Ratio tables) and any
        # sibling paper whose CI/OR/RR/HR cell sits one paragraph above
        # its numeric value. The `(?=\d)` lookahead is the load-bearing
        # constraint — real paragraphs rarely START with a digit.
        # The lookahead requires a STATISTICAL-VALUE-shaped token (decimal
        # `\d+\.\d`, multi-digit `\d{2,}`, or digit followed by operator/
        # delimiter `\d[-*<>=,]`) — NOT a bare `\d+\.\s+[A-Z]` which is a
        # bibliography-reference-number signature (`2. Thaler RH. 1999 ...`).
        # Excluding the bibliography form prevents this join from collapsing
        # the references-section reference numbers onto a header line when
        # an earlier line ends with `CI`/`OR`/`RR`/`HR` (e.g. Cochran et al.
        # in-text mentions of CIs preceding the bibliography start).
        t = re.sub(
            # `95% ` is part of the label, so a boundary goes before it too.
            # `(?<!\d)`: the prefix starts at a number's first digit, where the
            # leftmost match starts anyway; retried from every digit of a long
            # run it was quadratic (20,000 digits: 0.86s).
            r"((?:(?<!\d)\d+%[ \t]*)?(?:OR|CI|RR|HR))\s*\n\s*\n\s*(?=\d+(?:\.\d|\d|[-*<>=,]))",
            keep_break_in_rejoin(r"\1 "),
            t,
        )
    report._track("LateJoin_line_break_rejoin", before, t, "late_line_joins")

    # ── H0r: header-banner re-strip on stabilized line positions ─────────
    # The early H0 (top of the pipeline) scans only the first 30 lines of
    # RAW pdftotext output. Un-cleaned front-matter noise can push a real
    # banner line (e.g. a bare publisher/DOI URL) past that 30-line cap, so
    # H0 misses it on the first pass. P0/P1/S9/A1/A7/R3 then strip that
    # noise and shift lines up — the banner lands inside the header zone
    # only AFTER the pipeline has run. Re-running H0 here, to a fixed point
    # on the final line positions, makes normalize_text idempotent: a second
    # normalize pass finds the header already clean. (run 9 cycle 7 — fixes
    # the test_normalization_idempotent regression.)
    before = t
    while True:
        _restripped = _strip_document_header_banners(t)
        if _restripped == t:
            break
        t = _restripped
    report._track("H0r_header_banner_restrip", before, t, "header_banners_restripped")

    # ── Final blank-line collapse ────────────────────────────────────────
    # S9 enforces `re.sub(r"\n{3,}", "\n\n", t)` once near the top of the
    # pipeline. Later steps that REMOVE non-blank content can leave blank
    # gaps that S9's earlier collapse no longer reaches:
    #
    #   - R3 (refs-section continuation join) walks the refs span line by
    #     line. A bare form-feed `\x0c` (pdftotext page-break) between two
    #     blank lines becomes `"".strip() == ""` and is preserved as a blank
    #     entry; R3 outputs three consecutive blank entries surrounded by
    #     `"\n".join(...)` — `\n\n\n\n`. Pass 1 leaves this; pass 2's S9
    #     collapses it, producing the bibliography-shift non-idempotence
    #     (cycle 12 — 5 papers: chan-etal, horsham, lee-feldman,
    #     li-feldman-mental, + 1 incidental).
    #   - Same pattern for any late strip step that empties a line without
    #     re-collapsing.
    #
    # Add the collapse here so the function is idempotent regardless of
    # which late step produced the blank-line run.
    t = re.sub(r"\n{3,}", "\n\n", t)

    # ── P1r: front-matter metadata-leak re-strip on stabilized lines ─────
    # Same shape as H0r and P0r. P1's `_strip_frontmatter_metadata_leaks`
    # matches an acknowledgment-style line by ANCHORED prefix + a keyword
    # check within the first 300 chars (e.g. `^We\s+thank...reviewers|
    # editor|feedback|comments|suggestions|insights|helpful`). pdftotext
    # often line-wraps the acknowledgment before the keyword fires (e.g.
    # `We thank the target article's authors - Prof. Craig Fox and Prof.
    # Rebecca Ratner, for being very` — the raw line stops before
    # `helpful`). S7/S8 join the continuation; the joined line now contains
    # the keyword, but P1 has already run by then. Pass 2's P1 catches the
    # joined form and strips — non-idempotence + a missed production strip.
    #
    # Re-running here on the post-LateJoin line positions catches every
    # form (the original short line where the keyword was already in
    # window, AND the post-join long line where it's only in window after
    # the join).
    #
    # Cycle 13 (v2.4.65) — clears li-feldman-fox + amp-1 + annals-2 +
    # xiao-poc-epley (4 acknowledgment-block papers) from the
    # non-idempotent set.
    before = t
    while True:
        _restripped = _strip_frontmatter_metadata_leaks(t)
        if _restripped == t:
            break
        t = _restripped
    report._track("P1r_frontmatter_leak_restrip", before, t, "frontmatter_leaks_restripped")

    # ── P0r: page-footer-line re-strip on stabilized line positions ──────
    # Same shape as H0r, applied to P0's anchored ^...$ patterns. P0 runs
    # near the top of the pipeline, where some P0-targeted lines are still
    # SPLIT across two pdftotext rows (e.g. JAMA's
    # `Author affiliations and article information are\nlisted at the end
    # of this article.` — the `^...$` anchors fail because the line is two
    # rows). S7/S8 + the LateJoin block above merge the rows into a single
    # line, but P0 has already run by then. P0r re-applies P0 on the joined
    # line positions and catches the now-single-line forms.
    #
    # Idempotent by construction: _strip_page_footer_lines is a no-op when
    # no pattern matches, so the fixed-point loop converges in 1-2 passes.
    # (run 9 cycle 9 — clears the 10 JAMA `jama_open_*` papers from the
    # 40-paper non-idempotent set; same H0r-pattern generalized.)
    before = t
    while True:
        _restripped = _strip_page_footer_lines(t)
        if _restripped == t:
            break
        t = _restripped
    report._track("P0r_page_footer_restrip", before, t, "page_footer_lines_restripped")

    # ── G5c-2: rejoin pdftotext-split numbered section headings ─────────
    # B5 (2026-05-22): ``N.N.\n\n<CanonicalKeyword>`` is a single split
    # heading the partitioner would otherwise consume as two artefacts
    # (the orphan number is dropped, the keyword line is promoted, the
    # numeric prefix is lost). Runs LAST in academic — after every other
    # rejoin has settled — so the lookup_canonical_label gate is judged
    # against fully-normalized text. Gated on canonical-label resolution
    # so prose words can never trigger.
    before = t
    t = _rejoin_split_numbered_headings(t)
    report._track(
        "G5c2_split_numbered_heading_rejoin",
        before,
        t,
        "split_numbered_headings_rejoined",
    )

    # ── Final NFC composition (Cycle 15 v2.4.67) ─────────────────────────
    # The early NFC at the top of normalize composes only the decomposed
    # forms present in raw pdftotext (NFD authors like `Förster`). Later
    # A5 Greek-letter transliteration (`σ` → `sigma`) can SHIFT an
    # immediately-following combining mark from its Greek base onto the
    # last ASCII letter of the transliteration — `σ̂` becomes `sigma` +
    # U+0302 (combining circumflex), which now combines with the trailing
    # `a` of `sigma` and DOES have a precomposed form (`â`, U+00E2). NFC
    # leaves it alone on pass 1 (composition is byte-by-byte and the
    # combining mark wasn't there at NFC time); pass 2 sees the shifted
    # mark and composes it → non-idempotence (ieee-access-7 `sigmâ` math
    # block). NFC is idempotent by definition, so a final pass here is a
    # safe fixed-point. Generally protective against any future transliteration step that leaves an orphan combining mark on an ASCII tail.
    t = unicodedata.normalize("NFC", t)

    # §A R4 / B6 (NORMALIZATION_VERSION 1.9.23, 2026-05-23): detect pages
    # where pdftotext's two-column reading-order serialisation appears to
    # have interleaved between columns. Surface as a signal in the report
    # (no text rewrite this cycle — the column-aware re-extraction is the
    # follow-up architectural work flagged in the
    # 2026-05-23-residual handoff §A R4 / CLAUDE.md "study pdfplumber's
    # column algorithm and re-implement as a conditional fallback").
    try:
        if report.page_offsets and len(report.page_offsets) >= 1:
            report.column_interleave_pages = _detect_column_interleave_pages(
                t, report.page_offsets
            )
    except Exception as exc:
        # Detector is signal-only; never block the pipeline if it fails. But an
        # empty tuple is what "no interleaved pages" looks like too, so a
        # consumer reading `column_interleave_pages` could not tell a clean
        # document from a detector that crashed. Record the difference.
        record_fallback("column_interleave_detector_exception",
                        detail=type(exc).__name__)
        report.column_interleave_pages = ()

    # THE FINAL STRIP IS THE SEVENTH FORM-FEED EATER, and it fires on EVERY
    # PAPER. `str.strip()` treats U+000C as whitespace, and pdftotext ends every
    # document with a trailing page separator — measured 2026-08-28 over a
    # 70-paper strided sample, 70 of 70 raw extractions end with one and 0 of 70
    # begin with one, so this single call was silently removing the last page
    # boundary of every document the library has ever returned.
    #
    # WHY THAT IS NOT COSMETIC. The repeated-line gate above asks
    # `sum(form feeds) >= 2` before it trusts the page map; below that it falls
    # back to the line-index proxy it was written to replace, whose instability
    # is the defect this whole release exists to remove. Over the same sample
    # FOUR papers leave normalization with 2-3 form feeds and TWO of them
    # (`10.1525/collabra.16745`, `10.15626/MP.2024.4210`) sit at exactly 2 — for
    # those, losing this one boundary is the difference between the stable gate
    # and the unstable one, on the second pass rather than the first. That is
    # precisely the shape that makes a defect look like an idempotency bug.
    #
    # The page boundary is CAPTURED AND RESTORED rather than excluded from the
    # strip class, for the reason v1.9.57 recorded at the page-number site:
    # excluding it changes what the surrounding whitespace does, while capturing
    # it preserves the count exactly and leaves every other character class
    # `str.strip()` handles — Unicode spaces, U+001C-001F, U+0085 — untouched.
    # `page_break_residue` is the one definition of "the boundary this text was
    # carrying", so this site cannot drift from the other five.
    _body = t.strip()
    if _body:
        _lead = t[: len(t) - len(t.lstrip())]
        _trail = t[len(t.rstrip()) :]
    else:
        # All whitespace: counting both ends would double-count the same run.
        _lead, _trail = t, ""
    # ON ITS OWN LINE, never glued to content. The first version of this fix
    # concatenated the residue directly and produced
    # `'voxels. * p < .05, ** p < .01, *** p < .001.\f'` on
    # `10.1016/j.jesp.2022.104282` — a control character welded to the end of a
    # line of published statistics, where any consumer anchoring `.001$` now
    # fails. That is a worse defect than the deleted boundary it replaced.
    #
    # Own-line is also what the SOURCE does: measured over 40 papers, 40 of 40
    # trailing form feeds sit alone on their line in the raw pdftotext output
    # and ZERO are glued to content. And it is what `keep_page_break` has
    # always done at the other eight sites -- it appends the residue as its own
    # list element, which becomes its own line on `"\n".join`. One concept, one
    # table; this site was the odd one out for about an hour.
    #
    # Raised as UNVERIFIED by Sonnet 5 (anthropic) in the 2026-08-28 consult
    # round -- "whether some consumer assumes the returned string never ends in
    # a control char" -- and found real on measurement rather than by argument.
    _lead_ff = page_break_residue(_lead)
    _trail_ff = page_break_residue(_trail)
    out = _body
    if _lead_ff:
        out = _lead_ff + "\n" + out
    if _trail_ff:
        out = out + "\n" + _trail_ff
    # Count what we are HANDING THE CONSUMER, not what arrived: the number must
    # describe the returned string, so a later step that introduces or removes a
    # control character cannot make this figure quietly wrong.
    report.residual_control_chars = len(_NONSPACE_CTRL_RE.findall(out))
    return out, report


# §A R4 / B6 column-interleave detection. Structural signature: within a
# single page's body text, a "topic-flip" rate that exceeds a calibration
# threshold — i.e. consecutive sentences whose subject domains alternate in
# a way that cannot occur in coherent prose. Operationally cheap proxy:
# count line-pairs where a line ends mid-sentence (no terminator) and the
# next line starts with a Title-Case word AND the gap is short enough that
# pdftotext would emit them together if columns flowed correctly. A
# legitimately wrapped two-column page has ≤2 such pairs; an interleaved
# page typically shows ≥6.

_INTERLEAVE_FLIP_THRESHOLD = 6
_NO_TERMINATOR_RE = re.compile(r"[^.?!:;\"'\)\]\}]\s*$")
_TITLE_CASE_START_RE = re.compile(r"^[A-Z][a-z]+\b")


def _detect_column_interleave_pages(
    text: str, page_offsets: tuple[int, ...]
) -> tuple[int, ...]:
    """Identify 1-indexed pages whose body text exhibits a column-interleave
    structural signature.

    Two complementary signatures (a page is flagged if EITHER fires):

    **Signature A — sentence-flip count.** A `flip` is a line that ends
    WITHOUT a sentence terminator AND whose next non-blank body line starts
    with a Title-Case word. In coherent prose, sentence-wraps end either
    with a hyphen / continuation word OR are followed by a lowercase word;
    column-interleaved pages show ≥6 such flips per page.

    **Signature B — short-line density (v2.4.76, jama-open-1 D4 closure).**
    Column-interleaved pages also exhibit unusually short average line
    lengths because the columns get serialised line-by-line. A substantial-
    content page (≥40 non-blank lines) whose average non-blank line length
    is ≤45 characters is almost certainly column-fragmented — real prose
    on a single-column page averages 70-100+ chars per line. JAMA Open's
    abstract page exhibits this without firing Signature A (the structured-
    abstract labels and Key Points sidebar both produce period-terminated
    sentences that escape the no-terminator+Title-Case flip test).

    Returns a tuple of 1-indexed page numbers exceeding either threshold.
    Empty tuple when no detection is possible.
    """
    if not text or not page_offsets or len(page_offsets) < 1:
        return ()
    offsets = list(page_offsets) + [len(text)]
    flipped: list[int] = []
    for p_idx in range(len(page_offsets)):
        start = offsets[p_idx]
        end = offsets[p_idx + 1]
        page_text = text[start:end]
        if not page_text.strip():
            continue
        lines = page_text.split("\n")
        flips = 0
        for k in range(len(lines) - 1):
            cur = lines[k].rstrip()
            nxt = lines[k + 1].lstrip()
            if not cur or not nxt:
                continue
            # Skip lines that look like headings / tables / list markers /
            # markdown fences — these legitimately reset case.
            if cur.startswith(("#", "*", "<", ">", "|", "`", "-", "+")):
                continue
            if nxt.startswith(("#", "*", "<", ">", "|", "`", "-", "+")):
                continue
            if not _NO_TERMINATOR_RE.search(cur):
                continue
            if not _TITLE_CASE_START_RE.match(nxt):
                continue
            # Skip continuation-word tails (those are legitimate soft-wrap
            # and don't indicate column-interleave).
            last_word_m = re.search(r"(\b[A-Za-z]+)\s*$", cur)
            if last_word_m:
                lw = last_word_m.group(1).lower()
                # A small set of continuation words that legitimately precede
                # Title-Case proper nouns (citations, equation names, …).
                if lw in {
                    "the", "of", "in", "to", "for", "with", "on", "at",
                    "by", "from", "as", "and", "or", "via", "than", "into",
                }:
                    continue
            flips += 1
        if flips >= _INTERLEAVE_FLIP_THRESHOLD:
            flipped.append(p_idx + 1)
            continue
        # Signature B: bimodal-line-length distribution (v2.4.76, jama-open-1
        # D4). A page with a substantial body (≥30 non-blank, non-markup
        # lines) where ≥30% of lines are SHORT (<40 chars) AND ≥30% are
        # LONG (>70 chars) is structurally bimodal — the canonical fingerprint
        # of column-interleaved text where the narrower sidebar column
        # produces short fragments and the main column produces long lines.
        # Coherent single-column prose has a unimodal distribution (mostly
        # long lines, <20% short).
        body_lines = [
            ln.rstrip() for ln in lines
            if ln.strip() and not ln.lstrip().startswith(("#", "*", ">", "|", "`", "<"))
        ]
        if len(body_lines) >= 30:
            short_count = sum(1 for ln in body_lines if len(ln) < 40)
            long_count = sum(1 for ln in body_lines if len(ln) > 70)
            short_frac = short_count / len(body_lines)
            long_frac = long_count / len(body_lines)
            if short_frac >= 0.30 and long_frac >= 0.30:
                flipped.append(p_idx + 1)
    return tuple(flipped)
