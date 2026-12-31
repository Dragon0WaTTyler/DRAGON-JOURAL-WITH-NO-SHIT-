# Dynamic browser acquisition accounting — offline boundary decision

**Decision: BLOCKED_ACCOUNTING_UNQUALIFIED. PRODUCTION_STATUS: BLOCKED.**

Base: `74cf6bcb0e43ab8a13e588c1686ceef279f0f5af`, tree
`89c4d960b2b4a48f1572135ff50ad1e38dc60235` (PR #14). No production
code, runtime, policy or configuration correction is justified by this review.
`ACQUISITION_BROWSER_ACCOUNTING_UNQUALIFIED` remains effective. No live
browser probe or browser runtime launch was used for this milestone.

## Existing boundary

`DynamicBrowserExtractor.extract` calls `require_accountable_browser` before
readiness, `_extract`, capture creation or worker dispatch. This rejects the
normal browser route under an active host acquisition scope, including diagnostic
modes. Outside a scope the historical readiness-qualified extraction path remains
unchanged; it does not become acquisition-accounted. Internal `run_worker` and
`browser_worker` are trusted implementation helpers, not independently authorized
accounted entry points. Do not invoke them to escape the extractor guard.

The process-wide active ledger is shared by parent threads, not inherited by a
fresh interpreter. `run_worker` uses an isolated child and minimal environment;
its strict one-request/one-response JSON protocol carries only schema, operation,
URL, workspace, navigation timeout and lineage. No bound ledger identity, limits,
per-dispatch reservation/acknowledgement or transfer completion protocol exists.
The protocol also lacks bound source-request-policy receipts; same-host URL
safety is not proof of compliance with each source request policy.
The workspace `browser-processes.json` / `containment.json` exchange proves Job
membership, not network accounting. Process/CPU/memory/pipe/storage bounds do not
supply a fetch count or response-body allowance.

The worker pins Python 3.13 / Crawl4AI 0.9.4 / Playwright 1.63.0. Existing historical
readiness identifies Chromium 153.0.8010.12 (chromium-1243). These are source and
historical identity observations, not a new launch or current runtime acceptance.
Read-only installed package metadata/API source was inspected; evidence retains
its hashes and relevant excerpt locators. Historical proof is not requalified.

## Route coverage matrix

All rows below are blocked before launch in an active acquisition scope. The
last column describes the unqualified historical out-of-scope path only.

| Activity | Supported observation/control | Shared-accounting qualification gap |
| --- | --- | --- |
| Initial document navigation | Context route can stall a matching request before `continue_`; URL policy and target-host check | Current hook neither reserves nor receives an allowance; continuation is browser-owned transfer |
| Same-host redirects | URL/final-host policy; requested/final URL recorded | No durable per-hop reservations or redirect-body accounting. Do not infer every hop is intercepted from a final URL. Installed page-route docs warn redirect handlers may see only the initial URL; context coverage needs its own runtime proof |
| Cross-host/unsafe destinations | Guard rejects an intercepted unsafe/different host; DNS pinning and final-host checks remain | Mock guard rejection is not proof every automatic redirect is intercepted before dispatch. Final-host rejection is post-navigation. Existing controls are retained, not promoted to complete traffic enforcement |
| Images/CSS/scripts/fonts and same-host page resources | Context `**/*` routing intends matching page requests; cross-host requests rejected when intercepted | No per-resource reservation/completion or bounded body read. Many resources can occur during a single logical action |
| JavaScript fetch/XHR and page-initiated navigation | Matching routed requests subject to same policy | No count/byte accounting; JS enabled. Handler mocks do not demonstrate complete runtime interception |
| WebSockets / service workers / downloads | Context socket routes close; registration blocked; downloads disabled | Unsupported activities remain refused. These settings do not prove all other networking surfaces observable/accounted |
| Explicit retries / browser internal retries | Host limit retries=0; one dynamic call/action; navigation and wall deadlines | A logical attempt is not one HTTP dispatch. No observed/qualified internal retry mapping or reserve-per-retry interface |
| Browser HTTP cache / Crawl4AI result cache | Installed context-route docs: routing disables HTTP cache; crawler uses WRITE_ONLY (no normal cached-result read) | No free-request accounting inference from missing events; no verified lower-cache/revalidation mapping. A genuine local cache read would not itself be a dispatch |
| Browser startup/broker/background networking | DNS restrictions, process containment; CDP used for launch/process diagnostics | Context routes are not a machine-wide egress firewall; no demonstrated complete coverage or before-dispatch/body control for browser-wide activity |
| Worker diagnostic JS/TLS fixtures | Exact worker-owned loopback exceptions only in diagnostics | No free diagnostic exception to the active-scope guard. No probe launched here |
| Rendered HTML / extracted text | 750 KB checks after `crawler.arun`; bounded structured output pipes | Rendered DOM/markdown are not the sum of HTTP response bodies; post-render checks cannot enforce acquisition allowances |

## Why a small reservation patch is insufficient

SQLite already supports atomic shared reservations across independent handles.
An offline synthetic child reserves six bytes durably and exits without finish;
the parent receives only four remaining bytes and retains the child's STARTED
charge after reopen. This demonstrates a reusable ledger primitive, not a browser
route. A child-local second budget or one reservation around the whole navigation
would not satisfy the shared per-dispatch fetch/body contract.

The installed `BrowserContext.route` API can pause matching requests. Adding
`reserve` immediately before `continue_` could control those request counts, if
every applicable dispatch were demonstrably covered and failures stopped safely.
It cannot supply a bounded response body. Installed `Response.body()` returns a
complete bytes value via a channel/base64 response, with no maximum read size.
`Route.fetch` has timeout, redirect and retry options (redirect default 20; retry
default 0), but no response-body maximum in its pinned signature. Counting events,
reading `body()`/sizes afterward, rejecting Content-Length after headers or
aborting after a byte event is not established pre-dispatch/body enforcement.
Unknown length, compression, interruption and buffered/in-flight data remain
unqualified. Declared length is not a trusted bound.

No bounded streaming interface or browser-wide accounting capability is
established by the inspected integration. This is not a claim that every possible
CDP or future architecture is impossible. A brokered bounded fetch/fulfill design
would need explicit authorization, redirect/retry coverage, policy/DNS/TLS/header
and cookie equivalence, provenance and process-failure qualification; it is not
implemented or silently substituted here. No proxy or replacement browser stack
is introduced.

A future route would need one immutable shared ledger identity and limits,
durable reservation before each actual applicable dispatch, exact allowance
propagation to the receiving transport, conservative full charging on unknown or
interrupted transfers, failure-closed handling of IPC/ledger/process loss and
complete intended-surface coverage. Only validated complete body counts may
release unused allowance. Parent death must not allow unreserved child traffic.
Reservations alone cannot make an unbounded receiving transport compliant.

## Evidence and preservation

New tests use synthetic host responses, recording mocks of the actual nested
worker policy function compiled from its AST, and a network-free Python child
that exits after a real SQLite reservation. The AST tests bypass no production
guard: they isolate the policy function to demonstrate its existing behavior,
not a Playwright or Chromium integration. They do not prove real redirects,
cache, background requests or body streaming. Scope refusal tests include normal,
probe and offline modes with unused/exhausted budgets, and assert zero calls to
readiness, extraction and runner, and no ledger mutation across reopen.

Focused existing suites cover shared reservation ordering/exhaustion/concurrency,
partial/error/interrupted transfers, HEAD/GET/SearXNG policies and browser
readiness/normalization/provenance. Windows worker lifecycle tests use real local
Python/child processes under Job containment, not a browser. Exact executed tests,
results, skips and dependency-source hashes are retained in the private checkpoint.
No runtime event/size observations are claimed from mocks.

The existing 12-search/24-fetch, 10 MB response/80 MB aggregate ceilings, 16-action
executor and single-provider boundary are unchanged. Accounting is application
response-body accounting, not TCP/TLS/header/DNS/wire-byte enforcement.
HOST_CONTROLLED_TOOL_SUPPRESSION_UNVERIFIED, parent dispatch guard, frozen Terra,
research lanes, source request policy, browser sandbox/TLS/DNS/destination/timeout/
download restrictions, production configuration and scheduler remain unchanged.
Private benchmark keys, human reference NOT_REVIEWED status and recovery bundles
remain separate and preserved. No source eligibility is gained from extraction.

Independent review must verify this exact candidate, source-contract conclusions,
coverage matrix, mock-versus-runtime distinctions, test results, preservation and
recovery identities. Publication requires separate authorization; no publication,
merge, generation, acquisition, probe, activation or cutover is included.

## Executed focused regressions

259 tests passed in 19.59 seconds across the new boundary suite and existing
dynamic-browser, Git-path, acquisition, HEAD and SearXNG suites; no tests skipped.
The strict Python socket/DNS wrapper observed zero attempts. Windows Job tests
exercise actual synthetic local Python descendants, not Chromium. Configuration
validation and diff checks passed. The first broad run was interrupted after
mock event-loop failures and entry into historical retrieval replay; its partial
log is preserved and is not a PASS claim. No full-suite, browser-runtime, public
probe or live acquisition acceptance is claimed.
