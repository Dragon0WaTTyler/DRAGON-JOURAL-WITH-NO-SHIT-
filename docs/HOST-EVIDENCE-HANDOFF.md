# Native model configuration and offline host evidence preparation

This continuation is separate from the reviewed qualification candidate
`f3401f3e16830fb3874eae5ff2e4240b1ff2e934`. It does not enable live execution.
**PRODUCTION_STATUS: BLOCKED**. The host-controlled guard still returns
`HOST_CONTROLLED_TOOL_SUPPRESSION_UNVERIFIED`.

## Configurable native request choices

The existing `DRAGON_CODEX_MODEL` remains an explicit `--model` override.
Optional per-process choices now include:

| Setting | Supported adapter values | Native mapping |
| --- | --- | --- |
| `DRAGON_CODEX_REASONING_EFFORT` | `low`, `medium`, `high`, `xhigh`, `max` | `--config model_reasoning_effort="..."` |
| `DRAGON_CODEX_SERVICE_TIER` | `standard` | `--config service_tier="default"` |

Both require an explicit model. Unknown values fail before dispatch. Ultra is
excluded because this adapter does not authorize delegated model work. Model
identifiers remain configurable; no automatic routing or fallback was added.
These settings bind prepared-request validation and isolated configuration
identity. Changing any choice invalidates qualification. No production values
were applied. Requested options do not prove entitlement, model support or
actual service behavior; those require the approved runtime's native metadata
and later separately authorized acceptance.

The owner's preferred candidate is `gpt-6.1-terra`, medium, Standard with
existing ChatGPT authentication. [Official model guidance](https://learn.chatgpt.com/docs/models)
requires CLI 0.159.0 or later; the observed 0.154.0 is below that minimum.
Subsequently, the separately approved isolated 0.180.0 complete bundle passed
read-only compatibility checks, and the authenticated account catalog includes
Terra with medium effort. Standard (`default`) configuration loaded without
generation; serving and billing behavior are not accepted. The global 0.154.0
installation remains unchanged. See the [current closure decision](NATIVE-PROVIDER-CLOSURE-DECISION.md).
No alternative model is silently substituted. Future comparisons need
the same evidence, fixed criteria and comparable measured usage.

## Existing acquisition bridge

`HostEvidenceHandoff` opens a hash-pinned, sealed source-only pilot using
`verify_pilot_manifest`, `PilotEvidenceStore` and `PilotReplayAdapter`. It
rechecks implementation/runtime identity, the analysis deadline, edition,
ledger, original responses, extraction hashes and literal passage locators.
Completed captures must match an accounted request and its actual bytes.
Unknown transfers retain their reservation. The existing qualification gate
runs again; missing claim/origin reviews are not invented.

An explicit optional `host_evidence_handoff` in `build_stage_definitions`
prepares the package before the existing single `provider.research` call.
The package and its canonical hash are persisted as a declared stage output,
including when the provider returns a classified failure. It retains mandatory
ACCOUNTABILITY/SERVICE and all fixed sections as requirements. It never turns
discovery material into accepted primary/independent evidence, verifies a
claim by assertion, or grants research finality. Existing downstream
verification, recovery and finality gates remain unchanged.

This bridge is available for synthetic/offline preparation only. A live
pipeline with it is rejected before stages run. No production CLI option
activates it. Provider input has a conservative 1 MB preparation bound;
oversized evidence fails without truncation or a model call. Acquisition
budgets and source policy are unchanged. It does not perform acquisition,
create an authorization, reuse a historical receipt, or add another provider
invocation.

## Explicitly unresolved boundaries

The [shared accounting continuation](UNIFIED-ACQUISITION-ACCOUNTING.md) now
instruments known host transports and blocks unqualified browser/HEAD routes in
an opt-in scope. It is not a production-wide ledger qualification and does not
relabel the sealed pilot package below. No live handoff is enabled.

The package reports `SEALED_PILOT_FETCHES_ONLY` and
`unified_production_acquisition: NOT_ESTABLISHED`. Search accounting is
`UNAVAILABLE_NOT_ZERO`. Monitoring, preflight, SearXNG, RSS/Atom, browser
traffic and native requests have not been composed into this ledger. A
sealed direct-fetch pilot must not be represented as a complete daily
research package. Mandatory lanes, corroboration, primary sources,
claim-level provenance and section coverage still need genuine acceptance.

Supported web-search, shell, MCP, plugin and browser controls do not by
themselves provide a complete independently verified closed native profile.
The inspected stable source still has separately registered extension
executors. [Official hook coverage](https://learn.chatgpt.com/docs/hooks#tool-coverage)
has gaps, and model-request hooks are diagnostic rather than request blockers.
No complete supported pre-generation tool registry/deny policy was established
for this adapter's exact ignored-user-config invocation. Stop at this boundary;
do not replace the guard with a prompt, trust boolean or undocumented flag.

CLI counters remain reported completion usage, not a hard request/token/cash
ceiling. Local timeout/tree cleanup does not prove remote cancellation. No
generation, live research acquisition, public browser probe, CLI upgrade,
publication, schedule or cutover was executed for this implementation.

## Offline verification

Regression coverage includes argument propagation to one fake invocation,
model/effort/tier preparation drift, isolated identity drift, unsupported
options, the retained native guard, hash-valid but unaccounted captures,
tampered bytes/extractions, wrong editions, expired analysis, corruption before
provider dispatch and durable failure output. These are offline tests, not
native model acceptance. Actual test counts and exact commits are recorded
after the final clean implementation; restricted diagnostics stay outside Git.
