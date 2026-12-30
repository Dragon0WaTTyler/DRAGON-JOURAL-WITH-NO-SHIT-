# Minimal host-controlled provider mode — implementation stopped at capability boundary

Current continuation: the [0.180.0 closure decision](NATIVE-PROVIDER-CLOSURE-DECISION.md)
records route-by-route registration/dispatch evidence and the unresolved
complete-registry/deny-policy interface. [Shared acquisition accounting](UNIFIED-ACQUISITION-ACCOUNTING.md)
has offline transport coverage with unqualified browser routes blocked. These
changes do not supersede the unavailable-mode guard or constitute live acceptance.

Continuation: [offline host evidence preparation](HOST-EVIDENCE-HANDOFF.md)
adds configurable native request choices and a guarded capsule-to-input bridge.
It does not establish a closed profile or unified acquisition accounting; the
unavailable-mode status below remains in force. Earlier evidence and dates
remain historical.

Branch: `codex/dragon-evidence-repair`; baseline `c3978faf489c35dabad7063a32e1b0dec42ec8ac`.
This milestone uses the completed readiness assessment without repeating it.
**NO-GO for execution. This is a guarded unavailable mode, not an operational host-controlled researcher.**

## Implemented changes

- `DRAGON_CODEX_RESEARCH_MODE=HOST_CONTROLLED` selects a fail-closed mode in the
  existing Codex adapter. Request preparation, health probing and direct execution
  reject it with `HOST_CONTROLLED_TOOL_SUPPRESSION_UNVERIFIED`, before CLI dispatch.
  Prepared-request injection cannot bypass the direct guard. Unknown mode values
  are rejected rather than silently falling back to DEFAULT.
- The host-mode prompt removes the live-search instruction and explicitly requires
  genuine host-supplied search records. Prompt changes are NOT considered enforcement.
- Existing DEFAULT behavior retains its legacy research behavior; it does not become
  a host-controlled experiment. No configuration or authorization enables an experiment.
- CLI invocation now requests `--json`. With the existing capture directory, it writes
  an atomic, content-free `research.events.jsonl` projection and `research.usage.json`.
  Event fields are allowlisted: event types and validated nonnegative token counters
  only. Messages, tool arguments/results, thread identifiers and credential fields
  are not copied into these new artifacts. Existing raw-response preservation remains
  in place; no authentication material was read or added to the request.

## Tool suppression: the concrete blocker

There is no verified tool-free runtime profile in this adapter. Removing `--search`,
using a read-only filesystem sandbox, or adding instructions does not establish that
native tools, shell tools, plugins or remote source opens cannot access external
sources or unnecessary local resources. The implemented mechanism therefore blocks
all host-mode launches. It does NOT claim that a running Codex process is tool-suppressed.
The guard is not overrideable by an approval/attestation boolean.

The user explicitly requires stopping when a necessary capability cannot be implemented
with a small targeted change. Establishing actual tool suppression requires a supported,
verified runtime interface, not further flags guessed from configuration or a new gateway.
No speculative runtime profile or alternative provider was introduced here.

## Telemetry semantics and limitations

- MEASURED: successful CLI exit, final recognized turn.completed event, valid usage
  for each observed completion, and no malformed/unknown/error event. Completeness
  is explicitly CLI_EVENT_STREAM_COMPLETE, not proof of all remote activity.
- INCOMPLETE: partial/malformed/unrecognized events, missing/invalid counters, failed
  process or failed turn. Retain only counters actually reported in valid usage events.
- UNAVAILABLE: no structured events/counters available; token totals are null, not zero.
- Input/output/cached-input totals come from CLI completion usage. Cached input is a
  subset and is not added again. Reasoning-token coverage remains UNVERIFIED.
- Logical completion counts are recorded separately; underlying model-request counts
  remain UNKNOWN. No hard turn/token ceilings are claimed.
- Duration covers local CLI execution; exit status is preserved when observed.
  A blocked launch is NOT_INVOKED. Confirmed fixture/process-tree termination is a
  local cancellation result only. Remote cancellation always remains NOT_ESTABLISHED.
- Only the supplied runner's stdout is measured. Partial exception stdout is parsed
  when available. Missing telemetry cannot establish zero provider consumption.

## Accounting and evidence handoff: deliberately not claimed complete

No search/monitoring/acquisition transport composition was changed after encountering
this blocker. The pilot ledger's existing source budgets and preservation remain
unchanged; they are NOT now shared automatically with production search or monitoring.
No test result in this milestone certifies unified 12-query / 24-GET accounting,
10 MB / 80 MB aggregation, redirect/retry ceilings, or a genuine institutional handoff.
Those execution prerequisites remain open. No unauthorized search-service destinations
were added to the source allowlist. No domain or restriction was bypassed.

The existing one-invocation contract can conceptually accept genuinely pre-acquired
material in its input, followed by deterministic recovery. The current pipeline,
however, invokes provider.research and normalizes its packet BEFORE deep-research
artifact acquisition. Its input includes source-change monitoring, not a complete
pre-acquired search/document evidence bundle. An initial host acquisition/handoff
step would have to be explicitly wired into existing request assembly. It is not
implemented or demonstrated here.

Material acquired during subsequent recovery cannot be sent back for a second provider
analysis under the one-shot guard. That sequence would require a separately revised
invocation policy; this milestone adds no calls and does not manufacture dispositions,
search attempts, normalization audits, claim support or origin findings. Recovery
requiring unavailable judgment must remain unresolved. Native finality stays unchanged.

## Focused verification

All tests used local fixtures/test doubles, with no real CLI model invocation or
external research request:

- New host-mode/telemetry plus existing Codex adapter tests: 23 passed, 0.94s.
- Targeted timeout/raw preservation, one-shot, qualification and finality tests:
  6 passed, 9.01s.
- Final host-mode/telemetry tests after atomic-write/cancellation refinement:
  14 passed, 0.35s. These overlap the first group and are not a unique-count total.

Tests demonstrate blocked preparation/probe/dispatch, no prepared-request bypass,
mode typo rejection, structured capture, measured/incomplete/unavailable states,
invalid/bool/cached-token counter rejection, content/secret omission, atomic event
writes, honest cancellation, unchanged one-shot rejection, independent-retrieval
requirements and native missing-target/exhaustion gates. No unrelated suite or
historical/installation audit was rerun.

## Entitlement and next authorization

Model availability and zero incremental charges remain unresolved. The minimum
separately authorized check is a read-only inspection of the signed-in account's
available model picker and plan/usage/extra-credit pages, without sending a prompt,
purchasing credits, changing settings or selecting a paid API. Confirm that the
chosen model is included and extra paid usage cannot be incurred. If the account UI
or applicable terms do not establish this, leave it unresolved; a cached model name
or a subscription label is insufficient. No model entitlement probe was performed.

No revised execution authorization request is issued: actual tool suppression,
unified host accounting and pre-provider evidence handoff are not ready. Local
process termination must not be represented as remote cancellation. Original pilot
and November 13 artifacts, scheduling, qualification, claim grounding, independent
origin, native finality and downstream prohibitions were not modified.
