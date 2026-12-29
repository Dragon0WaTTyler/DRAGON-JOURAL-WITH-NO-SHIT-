# Provider process lifecycle repair

## Scope and preserved baseline

Parent implementation: `ac3e0443b031d26f5d8050e0f2a742258bf49337`, whose
parent is `c7c4f5f6e04c9f7578cb2e7bc22efcd13f2a3686`.

The failed live acceptance remains immutable:
`provider-research-acceptance-623080f0-3db4-4f96-8055-f92b6cfb4ab6`.
The diagnosis remains `PROVIDER_TIMEOUT_PARTIALLY_DIAGNOSED`, with
`EXACT_LONG_RUNNING_CAUSE_NOT_PROVEN`.

This repair owns process termination, output capture and failure-artifact
preservation. It changes no research model, prompt, schema, search/MCP setting,
acquisition routing, evidence rule, finality rule or 8 × 2 action budget.
Automation stays paused. Verification uses local fake executables only.

## One lifecycle implementation

`dragon.provider_process.run_provider_process` replaces the generation-path
`subprocess.run` calls at the outer provider and inner Codex boundaries.
It captures through reader threads using raw OS reads, writes redacted diagnostic
snapshots incrementally with flush/fsync and atomic replacement, and polls the
direct child until its deadline. It never calls `communicate()` or unbounded
`wait()`/`join()`.

On Windows, process creation uses `CREATE_SUSPENDED`. The runner assigns the
child to a unique `Local\DRAGON_PROVIDER_<uuid>` job and resumes it only after
assignment succeeds. It reuses the repository's Windows job primitives with
kill-on-close enabled, without the browser's memory/CPU/process-count policies.
Breakaway is not enabled. Descendants inherit containment, including shell
launchers, fake CLI children and MCP processes launched by the CLI. Nested jobs
are exercised by the real local provider-script/stub-CLI tests.

Termination targets the retained job handle. It never searches for or kills
processes by executable name. Assignment failures remain suspended until direct
termination. Closing the job is an additional kill-on-close backstop.

The generic Windows job interface offers forceful tree termination; no graceful
provider shutdown protocol exists. Metadata truthfully records graceful support
as false and graceful delay as zero. Normal exits also release any residual
owned descendants before the job is closed.

## Coordinated deadline and cleanup envelope

The operation budget stays **7,200 seconds** in production configuration.
The outer provider passes its absolute monotonic deadline and configured budget
to the trusted adapter in process-local environment variables. The inner CLI
gets only the time remaining until that deadline, including wrapper startup and
request validation. Independent equal-duration nested timers are removed.

The chosen design is a coordinated safety envelope:

| Phase | Bound |
|---|---:|
| Operation | Configured timeout, normally 7,200 seconds |
| Inner kill, reap and reader/writer drain | 3 seconds total |
| Wrapper diagnostic finalization allowance | 2 seconds |
| Outer safety timeout | Operation deadline + 5 seconds |
| Outer emergency kill, reap and drain | 3 seconds total |

Thus process waits can overrun the operation by at most eight seconds through the
outer safety path, with normal small local scheduling/filesystem overhead.
Each cleanup uses one shared deadline for all waits, not three seconds per
process/thread. All waits pass a remaining timeout. Failed containment/drain
verification is a structured failure and cannot produce a successful packet.

The 3-second tree cleanup uses the existing browser containment's short cleanup
scale. The 2-second wrapper allowance is explicit and independently tested;
it is not extra research time. A stuck wrapper that ignores the operation
deadline is terminated by the outer safety envelope.

The configured outer operation budget is authoritative when the adapter is
called through the provider. A standalone adapter retains the existing
`DRAGON_CODEX_TIMEOUT_SECONDS` setting/default. No permanent environment or
configuration was changed.

## Durable diagnostics and temporary ownership

When a capture directory is available, artifacts live beside the invocation:

- `<operation>.provider.stdout.log`, `.stderr.log`, `.process.json`;
- `<operation>.client.stdout.log`, `.stderr.log`, `.process.json`;
- `<operation>.client-error.json` on execution failure, including timeout;
- `<operation>.<provider|client>.response.failure-only.json` if a response existed.

Without a capture directory, a separate retained diagnostic directory is created
under the local temporary root and its path is carried in structured diagnostics.
Diagnostic files do not depend on the disposable CLI working directory.

Process metadata includes command identity, working directory, start/deadline/
timeout/termination/force-kill/cleanup timestamps, direct PID, job identity,
observed job-member PIDs, exit status, original stream byte counts, drain and
tree-termination verification, and failure code. PID inventories are observed
while the process runs; the job handle owns even descendants too short-lived to
appear in a polling sample.

The outer provider owns the shared CLI work directory. Inner failure capture
finishes before the script returns. If the outer safety envelope must kill the
wrapper, it can snapshot the known response path before removing the owned
temporary tree. Tests verify both inner and emergency-outer cleanup.

Response snapshots are always `FAILURE_ONLY` / `UNVALIDATED`. Metadata records
existence, JSON parseability, original byte length/hash and retained path. A
parseable response after timeout is still rejected. Missing output is recorded
without creating a fake response.

Redaction retains the existing bearer/assignment policy and adds structured
sensitive fields, known sensitive environment values, split-value capture
boundaries and sensitive command arguments. Environment contents are not dumped.
Successful raw research bytes retain their existing contract; diagnostic copies
are separately redacted.

## Errors, success and archive behavior

`ProviderProcessTimeout` carries `PROVIDER_PROCESS_TIMEOUT`, the operation
timeout and diagnostic references/outcomes. The external hierarchy remains
`AI_PROVIDER_EXECUTION_FAILED` / `PROVIDER_CLIENT_EXECUTION_FAILED`, with the
underlying reason accessible in structured diagnostics and archived invocation
records. Startup/containment, cleanup and diagnostic-preservation errors also
fail closed.

The normal success path remains CLI exit zero, raw response-file capture before
JSON parsing, then normal provider validation/normalization. Diagnostic files
and snapshots never substitute for `research.raw.json`. Nonzero exits and
timeouts produce no raw success artifact.

A timeout acceptance remains incomplete because successful research output is
unavailable. Its diagnostic files can nevertheless be hash-bound and durably
archived. The provider-free timeout replay verifies precisely this distinction.

## Verification

`tests/test_v5_provider_process_lifecycle.py` uses the committed local stub
fixture; no Codex model call is made. It exercises indefinitely hanging parents,
children and grandchildren, inherited output handles, stdout/stderr persistence,
partial and complete-looking failed responses, missing responses, normal
nonzero/success paths, nested deadline handling, emergency outer termination,
unrelated-process safety, duplicate cleanup, directory removal, redaction and
archive serialization. A separate 15-second job-scoped test watchdog prevents
a pipe-drain regression from hanging the diagnostic suite indefinitely.

Windows is the verified production platform. The runner uses process groups on
POSIX; the Windows job regressions are explicitly Windows-specific.

The verification on 2026-10-07 passed 13 new lifecycle cases, 209 primary
provider/archive/readiness regressions, and 189 contract-test executions
(including the 13 lifecycle cases). Final suites had zero failures and skips.
The direct inherited-handle case completed in 0.831 seconds for a 0.8-second
execution budget. The emergency outer case completed in 5.508 seconds for its
5.5-second safety deadline. Both recorded terminated trees and complete drains.
`PROVIDER_FREE_TIMEOUT_REPLAY` preserved diagnostic artifacts in a verified
archive while correctly retaining `INCOMPLETE_PROVIDER_TIMEOUT` and no raw
research response. No real provider/model generation or live acceptance ran.

The next milestone is a separately authorized bounded live provider diagnostic
using the normal research invocation and these durable logs. Full hard-research
acceptance should wait until the long-running Codex behavior is classified.
