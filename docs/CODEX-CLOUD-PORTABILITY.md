> Historical migration record from source 5236a27ad7ec887e5ad10decc4dd5cb0b8365184.
> Its local results and pending checks describe that source and time. Current
> development instructions are in [the reconciled guide](CODEX-CLOUD-MIGRATION.md).
> Later Cloud results and limitations are recorded in
> [the reconciliation record](CLOUD-SOURCE-RECONCILIATION-2026-12-12.md).

# Codex Cloud portability audit — 2026-12-12

Status: **PREPARED_FOR_CLOUD_VALIDATION; PRODUCTION_BLOCKED**. This audit covers
the actual checkout at `cd95120d79c3a760a70f894575760c903182e920`, before the
readiness commits. No production runtime or provider interface was redesigned.
Structural exploration used the installed codebase-memory skill's source
fallback because its graph MCP tools were unavailable in this session.

## Dependencies and platform differences

| Area | Repository evidence / cloud requirement |
| --- | --- |
| Python | `config/local-automation.yaml` requires >=3.12; CI selects 3.12. Local audit ran Python 3.14.5. Candidate cloud setup selects 3.12 and an isolated `tools/cloud-venv`; it reuses `requirements.txt` with observed direct pins in `requirements-cloud.txt`. Linux wheel/native compatibility remains untested. |
| Resolution | No existing Python lockfile or project environment installer. Direct pins are reproducible inputs, not a full transitive/OS lock. Setup records `pip freeze`, OS packages, fonts, Java and source SHA under ignored `tools/cloud-setup/`. After Linux acceptance, retain that manifest with the environment image; do not claim bit-identical builds before then. |
| PDF | Windows `dragon.publication.render_pdf` uses Pillow + ReportLab + pypdf + Arabic reshaping/bidi. POSIX uses WeasyPrint 68 and Pango/Harfbuzz. Reuse native libraries from `.github/workflows/test.yml`; install them in the cloud rather than copying desktop DLLs. `_pdf_runtime` checks Pillow even on Linux, so it alone cannot qualify the Linux production renderer. |
| Poppler | Desktop `pdfinfo`/`pdftoppm` come from the Codex Windows app bundle. No tracked runtime Python calls Poppler. Linux `poppler-utils` supplies optional independent PDF inspection/contact previews; it cannot replace DRAGON's validators. |
| Arabic fonts | Preflight searches Windows Fonts/AppData and Linux `/usr/share/fonts`, `~/.local/share/fonts`. Config prefers Noto Naskh Arabic, Noto Sans Arabic, Amiri. Install `fonts-noto-core`, `fonts-hosny-amiri`, plus DejaVu/Liberation from CI. The Pillow compositor selects Windows fonts or the fixed Linux DejaVuSans.ttf fallback; configured font discovery is not proof of the compositor's choice. |
| Arabic rendering | Validate UTF-8, shaped glyphs, mixed Arabic/Latin, punctuation, source URLs, searchable PDF text and RTL. Human preview is still required. Never copy proprietary Windows fonts. HTML uses existing design CSS; EPUB currently uses separate minimal reflow CSS and reader fonts. Unified typography across all formats is still PARTIAL. |
| EPUB | Existing Python ZIP/XML checks plus **W3C EPUBCheck 5.3.0** and Java are required. `tools/epubcheck-5.3.0/` is ignored. Install the entire official ZIP, including lib/; optional `DRAGON_EPUBCHECK_JAR` points to its JAR. Setup verifies ZIP SHA-256 `6c07e68584b2e2ce2f89fe06e1246dfead3eb36b46b340e7d93524f29dcff6c5`, obtained from the official GitHub release asset API, then runs the existing exact-version probe. |
| Windows commands | `scripts/start_local_searxng.ps1` and `stop_local_searxng.ps1` use PowerShell/Docker. `scripts/publish_preproduction_edition.py` has Windows and Linux Latin font candidates (legacy). `dragon.preflight` and `publication` have Windows font paths with Linux alternatives. Existing `.github` jobs already use Bash/Ubuntu/Python 3.12; they remain V4/CI, never a competing V5 producer. |
| Cover skill path | `dragon/design.py` and `config/cover-system.json` retain `C:\\Users\\walid\\Downloads\\alousbou.cover.v2.md` solely as immutable import provenance. Runtime loads the tracked skill via repository_path. No Downloads access or path rewrite is required. |
| Codex provider | `scripts/codex_editorial_provider.py` resolves `DRAGON_CODEX_BINARY`, then codex.exe/codex; it invokes `codex exec` with the existing schemas. A cloud coding agent does not prove nested CLI availability, authentication, web search, unattended use or editorial acceptance. `integration_test_status: NOT_RUN` stays unchanged. No API key or paid backend is added. |
| SearXNG | `config/general-search.yaml` points at `http://127.0.0.1:8088`, LOCAL_PRIVATE_ONLY. `infra/searxng/compose.yaml` pins a Docker digest. Windows Docker Desktop does not transfer. Do not start Docker in the first smoke; later prove daemon/Compose, loopback binding, secret injection and outbound search access if supported. Existing bounded outage/fallback behavior stays intact; a local PASS is not cloud proof. |
| Configuration | No `.env` loader or cloud production override is assumed. Configured secrets use existing process-environment interfaces. Production preflight requires remote identity, clean tree, `main`, fonts, exact EPUBCheck and accepted current-runtime provider evidence; a development branch cannot satisfy it. |

## Network and secrets

Setup needs the approved OS package mirrors, PyPI/files.pythonhosted.org and
GitHub release redirects (including release-assets.githubusercontent.com).
The first post-setup smoke needs no source/news network, AI access or secrets.
No network policy is changed by the scripts.

A later authorized research trial needs the actual hosts in
`config/provider-registry.yaml`, `source-coverage.yaml`, `publisher-discovery.yaml`,
`open-discovery.yaml`, `gdelt-discovery.yaml`, and each exact source URL and
redirect. Discovery success does not establish exact-page access or evidence.
Test the current proxy behavior of urllib/HTTPS and the raw TCP github.com:443
preflight probe separately; a proxy-only VM may block the latter. Do not disable
the probe to manufacture a pass. The image, search and repair providers remain
unqualified unless independently proven through existing interfaces.

Use environment-owned GitHub repository access for the development checkout;
do not copy `.codex`, auth.json, browser sessions, askpass helpers, tokens,
personal home directories or desktop tool caches. No secrets are needed for
the first smoke. Existing WhatsApp variables (`META_WHATSAPP_ACCESS_TOKEN`,
`META_WHATSAPP_PHONE_NUMBER_ID`, `DRAGON_WHATSAPP_RECIPIENTS`) remain unset and
delivery disabled. `DRAGON_CODEX_BINARY`, `DRAGON_CODEX_MODEL` and
`DRAGON_EPUBCHECK_JAR` are optional configuration names, not portable credentials.
`SECURITY.md` describes historical V4 hosted-token arrangements, including an
expired 2026-10-02 date; it is not evidence of current access or V5 finality.
Do not run its historical push smoke for this task.

## Evidence and persistent editorial memory

The initial tree contained a user edit to `scripts/start_local_searxng.ps1`, its
untracked `.bak`, and untracked experimental runs dated 2026-09-13, 09-14, 09-15,
09-19 and 09-20. These are preserved and excluded from readiness commits.
The audit found 133 per-run states in September experimental run directories:
131 FAILED and 2 PENDING. These are historical outcomes, not cloud results.
`acceptance/` held 369 ignored local evidence files. Counts describe the audit
snapshot only; files are not promoted or deleted.

A local-only path/size/SHA-256 inventory was written to
`acceptance/cloud-readiness/2026-12-12/local-evidence-inventory.json`: 5,122 files,
761,570,879 bytes across the selected acceptance, memory, investigation,
evolution and September trial/replay scopes. It contains no file contents and
is deliberately ignored; it is an audit snapshot, not a transfer authorization
or a production acceptance receipt. Its source SHA precedes readiness commits.

| Material | Reproducibility / transfer decision |
| --- | --- |
| Tracked `memory/*.json`, curated investigation seeds, config, design and tests | Synchronize the source commit. Preserve all V4 historical editions and dated records exactly. |
| `acceptance/provider-trials/**`, machine receipts/reviews, `acceptance/evidence/**` | Needed to reproduce or audit those specific claims, not needed for a fresh dependency smoke. Select a complete hash-bound evidence closure privately after review; preserve original attempts and failures. Missing evidence must be reported as unavailable. Never force-add all acceptance files. |
| Ignored 2026-09-11/12 replay runs, untracked September experiments | Raw packets, exact-page retrievals, recovery traces, state and linked edition inputs are required for exact offline replay. They are not present in a Git-only clone. Record relative paths, sizes and SHA-256 before a separately authorized private transfer; redaction creates a derivative with its own hash, never a substitute original. |
| `investigations/CASE-*/dossier.json` and associated evidence | Persistent generated dossiers may contain sensitive research. Classify production vs synthetic before transfer. Tracked seeds do not replace live dossier history. |
| V5 `continuity.json` + final QA + dated state + referenced artifacts | `dragon.continuity.prior_context` accepts production snapshots only with validated checkpoint/artifact hashes. Transfer the whole closure for accepted history; copying memory text alone cannot qualify it. |
| Change-monitor snapshots, recovery/source-class memory, evolution records | Preserve their original run IDs and paths in the selected closure; do not regenerate old evidence under a new runtime fingerprint. |
| `tools/`, 2099 fixture output, tmp/temp, caches, `.env`, Docker volumes | Reinstall/regenerate tools and fixtures. Do not upload personal caches or broad temporary directories. Synthetic data never qualifies production. |

Codex tasks must not be treated as the durable daily state store. Before any
production-owner change, demonstrate persist/restore of state, locks, dossiers,
continuity, evidence and final artifact hashes across task lifetimes with one
writer. This work creates no storage service and changes no ownership.

## Remaining qualification blockers

1. Actual Linux/Python 3.12 setup and resolved environment manifest.
2. Native WeasyPrint PDF acceptance: existing tests can construct minimal HTML
   because the Windows backend reads articles.json, while Linux reads HTML.
   Raster-based contact sheets and page-density heuristics also need proof on
   vector/text pages. Preserve failures; do not switch backends or weaken gates.
3. Real Arabic human review across HTML/PDF/EPUB; common cover is implemented,
   fully unified typography/reflow design is not yet accepted.
4. Unchanged Codex provider boundary and current-runtime evidence; SearXNG or
   truthful configured fallback, source access and network/proxy compatibility.
5. Durable single-owner state/memory and original evidence access where needed.
6. Existing production/cutover acceptance: real reviewed edition, archive proof,
   three unattended runs and scheduler authorization remain outstanding.

No newly proposed Claude Code or cross-agent compatibility requirement exists
in the active roadmap. Historical ADR references to OpenPaper's origin remain
historical context, not migration dependencies.
