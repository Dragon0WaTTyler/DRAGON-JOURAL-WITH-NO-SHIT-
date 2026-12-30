# Canonical cover typography repair — 2026-12-12

The restored source was clean at
`431db5b50fe81efe5244aa045ba0d970a87276cb`. The saved environment's source
configuration version matched its latest published version. The existing
Cloud verifier and `pip check` passed using `tools/cloud-venv/bin/python`.
That restored interpreter is required; the shell's default Python does not
contain the project dependencies. No setup, dependency installation, remote
source recovery or migration audit was performed.

## Cause and repair

`_font` let Pillow select RAQM automatically. The canonical cover passed
`arabic_reshaper` presentation forms and `bidi.algorithm.get_display` visual
order into that complex layout engine. RAQM then applied bidi again, producing
reversed runs and malformed joining. The original raster checks verified only
PNG validity, shaping-library availability and shared cover identity. They did
not verify the painted Arabic. Default reshaping also discarded vowel marks,
and masthead/metadata drawing bypassed the Arabic layout helper.

The existing compositor now selects the text representation from the font's
actual layout engine. RAQM receives logical Unicode, `direction="rtl"` and
`language="ar"`. BASIC receives reshaped visual order once, preserving vowel
marks and explicitly selecting an RTL paragraph. The existing python-bidi
Unicode implementation supports LTR isolates for Western numeric/Latin runs;
isolates are removed from BASIC visual output. This keeps ISO dates, versions,
percentages, URLs and Latin names intact within Arabic copy. Editorial inputs
are unchanged; formatting controls exist only at the rendering boundary.

Measurement and painting share this choice, including masthead and complete
metadata. Overwide copy fails instead of being silently measured as zero or
truncated. Left-side headlines stay inside the cover margin. Hero placement
reserves the selected headline lines, and the red masthead underline sits below
the actual glyph bounds. The Windows Pillow content renderer shares the same
text boundary; PDF backend selection remains unchanged.

## Validation

The targeted suite passed **53 tests** with real EPUBCheck enabled:

```bash
env PYTHONDONTWRITEBYTECODE=1 DRAGON_CLOUD_EPUBCHECK=1 \
  tools/cloud-venv/bin/python -m pytest -q -p no:cacheprovider \
  --basetemp=tools/typography-regressions \
  tests/test_cover_typography.py tests/test_cloud_cover_lineage.py \
  tests/test_v5_design.py tests/test_v5_design_system.py tests/test_v5_assets.py \
  tests/test_v5_publication.py tests/test_v5_epub.py tests/test_v5_epubcheck.py
```

The 16 typography tests cover the original Arabic phrase, joining and marks,
RTL punctuation, parentheses, Latin-first copy, percentages, ISO dates, URLs,
DOIs, RAQM/BASIC drawing and wrapping, overflow, and every canonical cover text
field. Canonical raster checks exercise right, left and lower headline zones
with hero art. Replacing only the drawing helper with the renderer from the
starting commit makes all **10 native pixel regressions fail**. The repaired
renderer passes them. The legacy shaping-failure regression explicitly tests
the BASIC path, which actually depends on reshaping.

Generate isolated evidence in a **new directory**:

```bash
tools/cloud-venv/bin/python scripts/preview_cover_typography.py \
  tools/cover-typography-preview-new
```

The script calls the existing brief, hero, canonical cover, HTML, native PDF,
EPUB and validator APIs. It never invokes the daily orchestrator or providers.
It saves the skill/brief identity, cover PNG, 248×351 thumbnail, PDF, EPUB, HTML
and CSS, extracted EPUB content, validation JSON, raw real EPUBCheck report,
and actual Poppler page rasters/contact sheet. Existing output is never
overwritten. Synthetic supporting teasers are rendering fixtures, not news.

The inspected evidence is in ignored `tools/cover-typography-final/`:

- Canonical PNG SHA-256:
  `eef208fd936a57e1bd6edc0562819b0a90d973d0370774edf87434d0b5597941`.
- PDF page 1's decoded cover pixels match exactly: **RMS 0.0**.
- HTML references that same local PNG. Browser readback confirmed it loaded.
- EPUB's packaged PNG is byte-identical; Arabic metadata, RTL progression,
  cover-image declaration and article identities pass existing validation.
- Real W3C EPUBCheck **5.3.0**: **0 fatals, 0 errors, 0 warnings**.
- Agent visual inspection examined full cover, phone thumbnail, every PDF page,
  browser-rendered HTML and EPUB XHTML, and packaged EPUB cover. Arabic joins,
  marks, question marks, guillemets, parentheses, Western numbers and mixed
  names were checked. Headline lines remain visible below the masthead and
  above the hero. A loopback-only temporary browser server was stopped after
  captures; no external resource request was made.

## Limits and preserved authority

Subsequent [visual rendering stabilization](VISUAL-RENDERING-STABILIZATION.md)
repairs the pagination and contact-sheet issues below. This section preserves
the limitations observed at the typography milestone.

The native PDF still has an existing header-only page 2 before the article on
page 3 (`article { break-before: page; }`). Actual Poppler raster inspection
also reveals that the existing generic PDF contact-sheet and fill heuristics
can mistake an unused shared cover image resource for every page's content.
The preview script therefore records actual page rasters. Structural PDF PASS
and canonical-cover PASS are reported separately from these visual limits;
they do not establish publication acceptance. No production gate or pagination
rule was changed in this cover typography repair.

Windows execution and EPUB-reader-specific UI behavior were not tested here.
BASIC compatibility is unit-tested in Linux; this is not a Windows production
qualification. Human cover review remains REQUIRED/NOT_RUN.

The complete Alousbou v1.1.0 instruction bytes and hash
`5b376e4c5bc7484d6881b3a0de8f264d5088b8c4271bc6fc9b2bb51ff1e9cbf3`,
DRAGON masthead, palette, deterministic text-free artwork fallback, cover
lineage, architecture, production configuration, delivery, archive and schedules
are preserved. No live research, provider call, billing, remote push,
publication, delivery or scheduling action occurred. Windows remains production
owner and **PRODUCTION_BLOCKED** remains in force.
