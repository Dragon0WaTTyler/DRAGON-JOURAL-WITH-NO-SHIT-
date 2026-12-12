# Visual rendering stabilization — 2026-12-12

Started clean at `e50dbc3d2e7b9a7a3f55d952981013805d349c60` in the restored
Cloud workspace. The existing dependency verifier passed. This follows the
[Arabic typography repair](COVER-TYPOGRAPHY-REPAIR.md) and preserves it, the
complete Alousbou v1.1.0 skill and canonical cover.

## Pagination root cause and repair

`build_html` places the edition masthead before the first article inside
`main.content`. The global `article { break-before: page; }` rule forced even
that first article onto a new page. The cover's explicit page break had already
started page 2, so the masthead remained alone there.

Native layout ablation on the original fixture reproduced three pages.
Allowing the first article to flow produced two pages; adding only
`break-after: avoid` to the masthead still produced three. The forced break
before the article wins over a keep-with-next request on its predecessor.

The rule now applies to `.content > article + article`, preserving deliberate
starts for later articles. The masthead requests `break-after: avoid`. Header
markup, brand/date, RTL columns, cover placement and article copy are unchanged.
The PDF is composed directly from corrected layout. No page is removed,
hidden, cropped away or rewritten after rendering.

## Accurate inspection

The old contact sheet copied `page.images[0]`. Native PDFs can declare a shared
cover XObject without painting it on an article page. The helper consequently
repeated covers instead of showing vector text. After the spurious page was
removed, its smaller misleading PNG also failed the existing 10,000-byte check.

`build_pdf_contact_sheet` now rasterizes actual pages through Poppler, verifies
raster/page-count agreement, and composes their thumbnails. `pdftoppm` is already
required by the Cloud dependency verifier; it must be on PATH, and tooling
failure remains visible. No validation threshold or production gate changed.
Existing structural fill metrics still inspect image resources; they are not
used as proof of actual painted page coverage in this task.

The isolated preview records blank/header-only content pages, PDF reader-text
character completeness with multiplicity, and exact EPUB article paragraphs.
Bidi extraction can reorder mixed runs; character inventory checks completeness
while actual visual inspection checks order. Existing HTML validation checks
the original fields and paragraphs. These extra checks are preview evidence,
not production-gate policy.

## Verification

**57 targeted tests passed in 11.92 seconds**, including all ten existing
Arabic pixel cases and four new regressions. Three cases cover short copy,
four-page long copy, and three articles with lead/science/normal-news grammars.
They require article text beside the masthead, correct later article starts,
continuation text on every content page, complete character inventory and
intact paragraph boundaries. The fourth case proves an unused black-cover
resource cannot replace a painted red page in the contact sheet. All four
regressions fail against the starting code/CSS.

```bash
env PYTHONDONTWRITEBYTECODE=1 DRAGON_CLOUD_EPUBCHECK=1 \
  tools/cloud-venv/bin/python -m pytest -q -p no:cacheprovider \
  tests/test_v5_pagination.py tests/test_cover_typography.py \
  tests/test_cloud_cover_lineage.py tests/test_v5_design.py \
  tests/test_v5_design_system.py tests/test_v5_assets.py \
  tests/test_v5_publication.py tests/test_v5_epub.py tests/test_v5_epubcheck.py

tools/cloud-venv/bin/python scripts/preview_cover_typography.py \
  tools/new-visual-stabilization-preview
```

The output directory must be new. Actual evidence is retained locally under
ignored `tools/visual-stabilization-final/`:

- PDF: **two pages**, canonical cover then masthead and article; no blank or
  header-only content page, and no missing reader characters.
- Canonical PNG SHA-256 remains
  `eef208fd936a57e1bd6edc0562819b0a90d973d0370774edf87434d0b5597941`.
  PDF cover RMS is **0.0**; EPUB cover bytes and HTML's PNG match.
- Exact EPUB paragraphs are preserved. Real W3C EPUBCheck **5.3.0** reports
  **0 fatals / 0 errors / 0 warnings**.
- Agent visual inspection examined full cover, phone thumbnail, both actual
  PDF pages, contact sheet, browser HTML, packaged EPUB cover/XHTML, and the
  long/multiple-article regression contact sheets. Arabic joining, diacritics,
  punctuation, mixed Latin/numeric runs and headline placement remain correct.
  Browser capture used a temporary loopback server, then stopped it. No
  external resource request occurred.

## Experimental Edition 001, Revision 03 — stopped portion

The original editorial source bundle was **not found**: no identifiable
Revision 03 article texts and revision/provenance manifest for the requested
**ten articles / 6,114 words** exist in the inspected workspace. Searches covered
tracked and ignored repository files, including `acceptance`, `daily-runs` and
`tools`, plus `/workspace/library-files`, `/workspace/shared` and
`/workspace/scratch`. Historical cutover PDFs/EPUBs in `acceptance` are synthetic
fixtures, not that edition's editorial sources.

The supported isolated command above accepts only `OUTPUT` and hardcodes one
synthetic lead; it cannot import an editorial revision bundle. The production
orchestrator and legacy publication/archive workflow are not substitutes for
an authorized isolated edition-input preview. No full-length preview was
attempted. No editorial evidence was reconstructed, no importer was invented,
and no production rendering gate was bypassed. The prerequisite to resume this
portion is the original, identifiable Revision 03 source bundle, followed by a
supported isolated input workflow for it.

Windows remains production owner and **PRODUCTION_BLOCKED** remains in force.
Windows execution and EPUB-reader-specific UI qualification were not performed.
Human production acceptance remains NOT_RUN. No research, provider call,
billing, remote push, publication, delivery, archive promotion or scheduling
action occurred.

## Changed files

- `design/pages/grammars.css`: force page starts only for subsequent articles.
- `design/components/newspaper.css`: keep the masthead with following content.
- `dragon/publication.py`: rasterize actual PDF pages for contact sheets.
- `scripts/preview_cover_typography.py`: record content/pagination readback and
  reuse the canonical contact-sheet helper.
- `tests/test_v5_pagination.py`: four rendering regressions.
- `docs/COVER-SKILL-INTEGRATION.md` and `docs/COVER-TYPOGRAPHY-REPAIR.md`:
  link the follow-up without rewriting historical typography evidence.
- `docs/VISUAL-RENDERING-STABILIZATION.md`: this repair and readiness record.
