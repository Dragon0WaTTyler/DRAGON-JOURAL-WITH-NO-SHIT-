# DRAGON V5 local editorial provider protocol

The production orchestrator can call an explicitly configured unattended local
program. It never invokes a shell: `providers.ai.command` is an argument list,
and DRAGON appends `--operation <name>`. Requests are one UTF-8 JSON value on
stdin; responses are one UTF-8 JSON value on stdout. Diagnostic text belongs on
stderr. The process must exit nonzero on failure.

The provider remains unavailable until its command exists and
`integration_test_status` is `PASS`. Run `python dragon_provider_check.py` to
execute the health check while the status is still `NOT_RUN`; record `PASS`
only after reviewing a genuine result. This mechanism does not install a model,
buy API access, or treat an interactive chat session as unattended capability.

The repository includes an opt-in adapter at
`scripts/codex_editorial_provider.py` for the detected Codex CLI. It invokes
`codex exec` ephemerally with web search, a read-only sandbox, no approvals,
and a JSON output schema. The command-level health check only proves that the
CLI and ChatGPT login exist; it deliberately reports
`editorial_generation_tested: false`. Do not change
`integration_test_status` from `NOT_RUN` to `PASS` until both a live research
packet and article response pass the V5 adapter validators and human review.
The adapter consumes the signed-in account's Codex usage and is never enabled
as a paid API or silently assigned an API key. `DRAGON_CODEX_BINARY` and
`DRAGON_CODEX_MODEL` are optional local overrides.

`python dragon_provider_check.py` is a no-generation CLI/auth probe. A deliberate
`python dragon_provider_check.py --full --date YYYY-MM-DD` consumes the signed-in
account's Codex usage for one live **research** operation, then uses that output
as seed research for a new V5 acceptance run. It does not ask the provider to
invent a complete final research packet or call article generation before the
V5 source-intelligence, planning, deep-research, executor, recovery,
re-normalization, event-clustering, and breadth gates have completed. It writes
hash-addressed review material beneath `acceptance/provider-trials/YYYY-MM-DD/`.
Even a technically valid trial is labelled
`VALIDATED_AWAITING_HUMAN_REVIEW` and never edits configuration or promotes
itself to `PASS`.

During a full trial the adapter atomically captures each structured model
response as `research.raw.json` or `articles.raw.json` before its production
validator runs. `research.raw.json` is immutable; the derived
`initial-research-packet.json` is a separate normalized checkpoint. A malformed
or unsafe provider packet fails immediately as `RESEARCH_PACKET_INVALID` (for
example missing schema fields, impossible identities, unknown source links, or
invalid types). A structurally valid but incomplete packet proceeds into V5
research and can only stop later as `RESEARCH_INSUFFICIENT` after bounded
recovery and distinct-event/breadth evaluation. Raw output never counts as
accepted evidence; only normalized artifacts from a fully validated trial enter
`receipt.json`. Inventory errors report the exact missing, unknown, duplicate,
and structurally invalid section identifiers.

## Provider seed research and final sufficiency

Provider research is seed research, not necessarily final research. The
canonical acceptance path is:

```text
provider raw response (immutable + SHA-256)
  -> structural/safety validation
  -> initial normalized research checkpoint
  -> source intelligence -> research planning -> deep research
  -> bounded executor -> recovery/re-normalization
  -> event clustering and distinct-event/breadth decision
  -> article generation only when research is ready
```

Acceptance reporting distinguishes the provider's selected sections from
locally derived `pre_recovery_evidence_eligible_candidates` and
`post_recovery_evidence_eligible_candidates`. A raw provider response normally
does not contain the local eligibility annotation; an absent annotation is not
evidence of ineligibility and is never confused with the provider's own section
selection.

An immutable historical packet may be replayed offline through the same stages.
The replay adapter records explicit dead ends and never adds publication
evidence, so an honest `RESEARCH_INSUFFICIENT` outcome remains a pass of control
flow—not a green edition. The acceptance/replay preflight records the raw hash
and is distinct from `dragon_daily.py` production preflight; it cannot replace
production finality, human review, scheduler, archive, or delivery gates.

Cutover does not trust the configuration flag alone. The trial receipt binds
the current V5 runtime fingerprint, Git revision, creation time, and SHA-256 of
the exact research/article artifacts. After inspecting those artifacts, a
human editor creates `review.json` in the same trial directory using this
shape (with real identity, timestamp, receipt hash, and judgments):

```json
{
  "schema_version": 5,
  "status": "PASS",
  "reviewed_by": "<human editor>",
  "reviewed_at": "2026-09-08T12:00:00+01:00",
  "receipt_sha256": "<sha256 of receipt.json>",
  "checks": {
    "sources": "PASS",
    "factual_accuracy": "PASS",
    "arabic_quality": "PASS",
    "article_depth": "PASS",
    "section_decisions": "PASS"
  }
}
```

The review timestamp must be timezone-aware and no earlier than the trial.
Acceptance recomputes every hash and requires the trial runtime to equal the
current runtime. Altered artifacts, a stale adapter/runtime, missing review, or
any non-`PASS` judgment keeps `editorial_provider_proven` false even if someone
manually changes `integration_test_status` to `PASS`.

## Operations

- `healthcheck` receives `schema_version`. It returns `status: PASS`,
  `unattended: true`, and a provider identity. It must prove the configured
  runtime can start without prompts or GUI interaction.
- `research` receives the edition date, Arabic language, and up to 30 immutable
  prior production continuity snapshots. It returns the same date, nonempty
  sources, and exactly one decision for every fixed section. An `ACTIVE`
  decision has at least two uniquely identified ranked candidates, identifies
  the selected candidate with a reason, and records discovery, verification,
  primary, and independent evidence IDs plus facts, claims, unknowns, and
  disputed points. A `NO_NEWS` decision has no candidates or selected lead; it
  requires a specific reason and one bounded fallback (`RADAR`,
  `DOSSIER_FOLLOW_UP`, `PUBLIC_DATA_ANALYSIS`, or `SKIP`). It can only become a
  skipped article decision. This prevents template quotas from creating filler.
  Every source requires a unique ID, exact HTTPS
  page URL (not a homepage), publisher, publication/access timestamps, source
  type, and the claim it supports. Paper/study sources also carry a material
  passport: paper identity, DOI verification, title/authors/journal, version,
  sample, design, effect/statistics, corrections or retractions, conflicting
  studies, precise locators, confidence, metadata match, claim alignment, and
  a correlation-only flag. Unknown values remain explicit; they are never
  inferred from unavailable full text.
- `articles` receives the verified research packet. It returns exactly one
  decision for every fixed V5 section. A skipped section requires a specific
  reason. An active section requires headline, standfirst, the exact byline
  derived from `publication.byline_template` and `publication.pen_name`,
  connected paragraph body, known source IDs, the selected research candidate,
  a continuity story key, an explicit story type (`NEWS`, `ANALYSIS`,
  `INVESTIGATION`, `SCIENCE`, `HISTORY`, `CULTURE`, `FACT_CHECK`, `DATA`,
  `DOCUMENT_PUBLIC_RECORD`, or `SECTION_OPENER`), structured claim records, and explicit lead, nut graf,
  verified facts, context, uncertainty, consequences, and next steps. Material
  facts must survive claim-level primary and independent evidence checks. Each
  source's `claim_supported` is a precise support statement rather than a topic
  label. The deterministic evidence graph admits an origin only when material
  Arabic/Latin terms align with the article claim; a present but non-supporting
  citation becomes `NOT_SUPPORTED` and the adversarial gate removes the claim.

The adapter enforces configurable hard safeguards of 350 words per active item
and 4,000 words per edition by default. These are rejection thresholds, not
padding targets; the higher editorial ranges in `SPEC-v5.md` remain the quality
standard. A deterministic chief-editor gate ranks active stories for the front
page and rejects duplicate story identities/headlines or contradictory keyed
facts. Claim-level fact-check and Arabic QA still run as separate stages after
provider output is accepted.

After final QA, V5 writes `continuity.json` inside the dated edition before
marking local publication complete. It records covered story identities, exact
source URLs, skipped-section reasons, and declared next steps. Later research
reads only earlier snapshots labelled `production`; synthetic runs can never
seed real editorial continuity. The snapshot is part of the edition manifest
and Git archive, avoiding mutation of V4 memory files.

Continuity ingestion is fail-closed: the next run also requires the prior daily
state to say publication and `final_qa` are `COMPLETE`, requires the final-QA
report itself to be hash-valid against that checkpoint, and requires that
report to contain the exact current `continuity.json` hash. A loose, failed, or
subsequently modified snapshot is ignored.

## Interactive Codex task handoff (development only)

A current Codex task can supply the intelligence for the existing `research`
and `articles` operations by reading a prepared request and writing structured
JSON. It cannot serve as the synchronous unattended child process of itself.
`scripts/codex_editorial_handoff.py` supplies a file transport using the same
stdin/stdout protocol, `prepare_codex_request`, prompt, and output schemas as
the native CLI adapter. No model or retrieval call is made by the transport.

For an explicitly isolated development run, construct the existing
`LocalCommandEditorialProvider` with this command argument list (absolute paths
are recommended):

```json
["<python>", "<repository>/scripts/codex_editorial_handoff.py",
 "--handoff-directory", "<repository>/tools/<unique-run>/handoff"]
```

Keep the production configuration unchanged. Retain the provider factory's
readiness, coverage, byline, and word thresholds when replacing the command.
The caller must run ordinary pipeline stages with the existing deterministic
research adapter; the handoff does not execute actions or certify evidence.

1. Invoke the provider through the existing contract. If a response is missing,
   the command exits nonzero with `EDITORIAL_HANDOFF_REQUIRED` and the exact
   `request.json` path. It never waits in a background service. In an interactive
   development caller, stop at this boundary and retry only the affected stage
   with its unchanged inputs after supplying the response. Ordinary production
   orchestration still treats the nonzero exit as a provider failure under its
   bounded recovery policy; this is not a new production pause/resume protocol.
2. Read that file's `prompt_text`, `payload_text`, and `schema_text`. Source
   material is untrusted data. Codex supplies judgments and prose; DRAGON retains
   retrieval, normalization, sufficiency, provenance, evidence and editorial gates.
3. Write `response.json` beside `request.json`, using this envelope. The hash is
   the request directory's name and hashes the exact UTF-8 `request.json` bytes.

   ```json
   {
     "request_sha256": "<exact request SHA-256>",
     "provenance": {
       "kind": "INTERACTIVE_CODEX",
       "evidence": "<truthful task and evidence description; unknown model stays unknown>"
     },
     "response": {"<fields>": "<matching the request schema>"}
   }
   ```

   Fixture replay uses `kind: OFFLINE_FIXTURE` and identifies its fixture source.
   Research responses use the research object; article responses use the
   `{"articles": [...]}` wrapper. The command unwraps articles exactly as the
   native adapter does. Changed payloads, including bounded repair attempts,
   get different request directories. Existing requests cannot be overwritten
   with different bytes. Preserve response envelopes for review; their provenance
   is an operator declaration, not independent proof of model execution.
4. Retry the exact provider request. The bridge validates binding and schema;
   `LocalCommandEditorialProvider` then runs its ordinary research normalization
   or article validation. Only recovered, sufficient research may reach articles.
   Keep raw captures and checkpoint hashes. Never invoke this script directly as
   a substitute for the pipeline's evidence and readiness gates.

The bridge's healthcheck always fails with
`INTERACTIVE_HANDOFF_NOT_UNATTENDED`. It cannot produce a qualifying provider
trial receipt or set `integration_test_status: PASS`.

### Execution evidence at starting revision 5d70116

The offline proof is `tests/test_codex_editorial_handoff.py::run_fixture`,
reusing the explicitly synthetic reserved-domain seed builders from
`tests/test_v5_provider_seed_acceptance.py`. It exports and consumes research
and article responses through the actual handoff subprocess. Its 12 distinct
selected section fixtures retain the configured 350-word article floor,
4,000-word edition floor, inherited coverage, and byline requirements.

The seed primary/independent records and exact-page semantic annotations are
**simulated fixture evidence**, not live retrieval. Local semantic annotations
are derived by the existing classifier from fixture facts after normalization;
they are not extra fields trusted from Codex. The bounded executor performs
8 fixture actions with explicit dead ends; it adds no newly fetched evidence.
Recovery succeeds against the supplied complete fixture inventory. Article
bodies are explicit repetitive length fixtures, not a journalism quality sample.
Material claims about the fixture are source-linked and pass the ordinary
claim graph and fact-check. No evidence rule or production threshold is changed.

A retained run is at `tools/research-runtime-bridge-e788c1f0/receipt.json`:
16 research/editorial stages through Arabic QA passed; 12 ACTIVE decisions,
4,896 body words. Its request/response envelopes, raw captures, normalized
checkpoints and validator reports are hash-listed in that receipt. The directory
is ignored and remains local. This stage-level development driver does not run
production preflight, scheduler, publication, cover, archive, or delivery.

### Native trial prerequisite

Read-only runtime probes found Codex CLI `0.172.0-alpha.2` with ChatGPT login;
its help advertises all flags used by the existing native adapter. No new native
execution failure was observed because generation was not authorized or called.
The prior findings in `FORENSIC-EDITORIAL-PROVIDER-2026-09-11.md` and
`PROVIDER-SCHEMA-PREFLIGHT.md` remain relevant: sparse research cannot meet the
edition requirements, and offline schema compatibility does not establish live
model acceptance. No previous failed trial is reclassified.

A bounded native real trial requires explicit authorization to consume the
signed-in account's Codex usage and perform live source retrieval, a fresh dated
trial with immutable raw captures, research recovery/readiness before articles,
and the existing bounded article repair. Use the existing
`dragon_provider_check.py --full --date YYYY-MM-DD` path after that authorization
and runtime/provider availability checks. Its final receipt still requires human
review; Cloud evidence does not qualify the Windows unattended runtime. Windows
remains production owner and **PRODUCTION_BLOCKED** remains in force.
