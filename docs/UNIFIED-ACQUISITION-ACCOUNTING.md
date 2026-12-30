# Host acquisition accounting — offline implementation, incomplete qualification

**PRODUCTION_STATUS: BLOCKED.** This milestone does not enable acquisition.
The existing 8 actions per round × 2 rounds executor contract is unchanged.
Those 16 logical actions are not 16 HTTP requests, searches, retries or remote
model requests.

## Parent dispatch correction

Independent review of `660d6f0447b54ef27909b52eb59167cb8c442f25`
reproduced a cached-request bypass using an offline process mock. The outer
native Python adapter could launch because cached preparation skipped its
capability check and a child does not inherit the parent's active ledger.
The correction reuses the existing capability guard in the trusted parent,
both before fresh/cached preparation and immediately before every native
adapter process dispatch, including articles and health checks. Rejected
preparation does not consume the one-shot counter. The unconditional
HOST_CONTROLLED guard remains; DEFAULT behavior outside a scope is unchanged.
Prior offline results did not cover this case and do not establish closure.

## Reproduced gap and minimal correction

An offline reproduction executed the preserved monitoring implementation twice
under a one-fetch shared scope: two transport calls occurred and zero aggregate
reservations were recorded. Monitoring called its transport directly. The default
source transport also followed redirects internally, and search and browser
requests had separate per-call bounds. The source-only pilot ledger did not
compose these routes.

`AcquisitionLedger` adds an explicit SQLite reservation scope. Limits must be
provided; ceilings cannot exceed the existing proposed 12 search requests,
24 fetch hops, 10 MB per response and 80 MB total. They may be narrowed. These
limits grant no access or authorization. Existing per-action, per-source,
single-hop, timeout, URL safety, source-policy and owner-window gates remain.
No production configuration enables the scope, and no live command is added.

Each dispatch reserves its response allowance before I/O, using an immediate
SQLite transaction. Completed response bodies release unused allowance; partial,
interrupted or unknown transfers retain the whole reservation. Retries consume
another request. Redirect bodies consume bytes and each next hop needs a fresh
reservation and URL validation. Search redirects are refused. No extra read byte
is taken beyond the remaining allowance to detect truncation; unknown/full-buffer
responses fail conservatively instead. This can block valid large responses.

The process-wide scope is visible to worker threads; overlapping/nested scopes
are rejected. SQLite reservations also coordinate independent ledger handles.
Unknown reservations survive reopening, and changed limits or repeated completion
are rejected. The ledger records destination hashes, stable transfer IDs, kind,
time, reserved/actual bytes and completion state. It does not contain raw URLs,
queries, source bodies or credentials. A completed transfer means downloaded
body accounting only, never accepted evidence. The ordinary pilot capsule store
still owns source identity, capture hashes and extraction provenance.

## Entry-point coverage matrix

| Acquisition route | Actual entry point | Shared scope behavior | Verified evidence / remaining gap |
| --- | --- | --- | --- |
| Source monitoring | `monitor_watchlist` | Transport wrapper; guarded fresh pilot calls use its underlying hop accounting | Offline shared exhaustion reproduction/regression; reused captures do not become new requests |
| RSS/Atom discovery | configured feed/search adapters, `_configured_feed_results` | Feed GETs and query dispatches counted distinctly at existing transport calls | Common transport coverage; parsing cannot promote a discovery record to evidence |
| SearXNG | `SearxngSearchAdapter`, `_local_searxng_transport` | Search count plus aggregate body bytes, redirects refused | Offline adapter and HTTP fixtures; no live parsed-result search performed |
| Search preflight | `_probe_general_search` | Its real query consumes the same search budget in scope | No special free health query; service-root readiness remains non-search |
| Static HTML | `_fetch`, `default_transport` | Shared fetch reservation; each redirect separately charged | Exhaustion, redirects, failure bodies, partial reads and retries tested offline |
| Structured documents | `fetch_and_extract_source` | Same accounted HTTP body before local extraction | No separate free PDF/JSON/CSV download route; local parsing is not another fetch |
| Optional RSS/GDELT query adapters | adapter transport dispatch | Shared search/byte reservations when called | Existing enablement unchanged; no new backend enabled |
| Guarded pilot transport | `PilotTransport.fetch` single-hop dispatch | Shared reservation in addition to stricter pilot policy/ledger | Original policy/capsule gates retained; transparent receipt wrappers preserve accounting markers |
| Dynamic browser/navigation/subresources | `DynamicBrowserExtractor.extract` | Rejected before readiness or worker launch in an active scope | Child-process route accounting unsupported here; browser cannot silently bypass the shared limits |
| Source HEAD health probes | `probe_source_routes` default transport | Shared fetch reservation before each explicit HEAD hop; manual redirects validate each destination | Offline qualified for public routes without a required bound request policy; custom transports and policy-required routes remain blocked; application-body semantics below |
| Local SearXNG root readiness | pinned readiness checker | Fetch attempt and sampled-body reservation, retained as unknown | No search results or complete-response claim from HTTP 200/prefix |
| Provider invocation | `OneShotProviderResearch` | Durable single local invocation boundary in an active scope; unknown failures retained | Existing one-shot wrapper and native guard retained; remote requests/tokens/cost unbounded by this counter |
| Native source-capable tools | Codex adapter capability guard | Launch rejected in active acquisition scope | HOST_CONTROLLED remains unverified; no native-tool traffic is relabeled host-accounted |

Caller-provided transports are trusted integration boundaries, not arbitrary
untrusted network sandboxes. Hidden redirects reported by a custom transport
cause conservative failure, but the ledger cannot undo earlier uninstrumented
traffic. Complete normal-path qualification therefore requires the fixed reviewed
adapters, a bound ledger/configuration and supported browser accounting (or an
approved policy that blocks that required route without losing acceptance quality).
No complete daily acquisition acceptance or isolated live eligibility is claimed.

Body accounting covers bytes returned through the application transport, not TCP,
TLS, headers, DNS, upstream search-engine traffic or background browser buffers.
Request timeouts and the owner window remain separate constraints. No aggregate
wire-byte, financial, token or backend request ceiling follows from this ledger.

## Bounded HEAD health probes

The pre-change fixture reproduces `ACQUISITION_HEAD_PROBE_UNQUALIFIED` with zero
dispatches for the default route in an active scope. A separate local-byte
urllib handler fixture demonstrates why reserving around the old `urlopen`
call would be insufficient: a single opener invocation dispatches both the
initial HEAD and its redirect internally. The original out-of-scope path is
preserved, including its existing urllib redirect behavior.

In scope, only the default health transport is qualified. It reuses
`discovery.accounted_http`, its no-automatic-redirect handler and the existing
SQLite `transfer` reservation; there is no second HTTP stack or ledger. HEAD
counts as **fetch**, sharing the existing fetch count and body allowance with
GETs and monitoring. Before each HTTP open it durably reserves one fetch and
up to the configured per-response allowance, narrowed by remaining aggregate
bytes. Exhausted request or byte budgets prevent that open. Request parameters
must include a positive integer timeout; the supplied timeout reaches every hop.
There is no implicit GET fallback, automatic retry, new budget or enablement.
A caller retry is another request and another reservation.

Redirects 301/302/303/307/308 remain HEAD, each with fresh public-HTTPS URL/DNS
validation and reservation. Private/reserved addresses, credentials, unsafe
ports and schemes fail through the existing source URL checks. At most ten
redirects follow the initial dispatch. Repeated encoded destinations (including
fragment-only loops), missing locations and excessive hops fail closed before
another dispatch. This preserves the existing URL/DNS security boundary; it
does not add DNS pinning, proxy containment or a network sandbox.

**Exact HEAD response-byte semantics:** the measured quantity is the bytes
exposed by the application's `response.read(allowance)`, never HTTP headers or
wire traffic. A conforming HEAD exposes an empty body and completes with
`actual=0`, releasing its unused allowance; it still consumes its fetch request.
HEAD `Content-Length` describes a GET representation and is neither read as a
body length nor charged as transferred bytes. Transfer-Encoding metadata does
not establish a transferred HEAD body either. Any nonempty body exposed to the
application is rejected, including on redirects and error responses; its entire
reservation remains `FAILED_UNKNOWN`. No body contents enter the ledger.
Connection/read/close failures or interruptions also retain the whole allowance.
If interrupted before durable completion, `STARTED` remains fully charged on
reopen. Successful previous hops remain independently complete.

**Observable-body limitation:** Python's HTTP client suppresses entity reads
for HEAD. A malicious server may send unsolicited bytes that remain in socket,
TLS or HTTP buffers and are discarded when the response closes. The local-byte
HTTP fixture explicitly verifies this case: empty application body, zero measured
body bytes, one charged request. Such bytes cannot be detected, quantified or
bounded by this ledger. This qualification therefore provides no aggregate
wire-byte enforcement or guarantee that the remote peer sent no body. Unexpected
bytes exposed by a transport fail conservatively; unread wire bytes are outside
the stated metric. No extra sentinel read or GET is used to discover them.

Every caller-supplied HEAD transport remains blocked before dispatch, even if
it claims an accounting marker. If any selected route has
`request_policy_required`, the whole probe call remains blocked with
`ACQUISITION_HEAD_PROBE_UNQUALIFIED` before any dispatch. The existing exact
source request policy authorizes GET only and cannot silently authorize HEAD.
The initial HEAD qualification missed restricted redirect destinations when they
were outside that selected subset. The correction checks each scoped HEAD
destination before its reservation/open, including direct calls and every hop.
It resolves policy from the full, validated committed source registry plus any
additional caller restrictions, independently of route selection or health.
Matching uses a policy-only identity step around request URL encoding and
`source_intelligence.normalize_url`; these identities resolve restrictions and
never grant authorization. The existing
GET-only policy validator rejects required-policy HEAD destinations. Registry
load/validation failures also fail closed. A denied destination records
`TRANSIENT_FAILURE` with reason `ACQUISITION_HEAD_POLICY_REQUIRED`; preceding
allowed hops remain accounted and the denied hop consumes no reservation.

The first destination lookup missed percent-encoded unreserved path characters.
Policy identity now applies RFC 3986 case/percent/default-port normalization
(sections 6.2.2 and 6.2.3) and dot-segment removal (section 5.2.4) after decoding
unreserved characters. All ASCII letters, digits, `-._~` have one identity whether
literal or escaped; remaining supported UTF-8 escapes have uppercase hex digits.
Scheme/host case, default HTTPS port, empty path, fragments and a single DNS root
dot cannot hide a restriction. Host encoding retains the existing IDNA profile
and requires a round trip. Dot segments are removed before the repository's
repeated-slash normalization. Query sorting, blank values and tracking-key removal
retain existing source-policy matching semantics; meaningful path case, trailing
slash, host and query data remain distinct. These query/slash rules are repository
restriction semantics, not a claim of generic RFC equivalence for every server.

Malformed escapes/UTF-8, controls, unsupported authorities/IDNA, IPv6 (unsupported
by the existing HEAD request encoder), escaped ASCII path delimiters/whitespace
and nested percent escapes fail conservatively before reservation/open. Encoded
query delimiters remain value data; they never become query separators. The full
registry and destination use the same identity function; an unsupported registry
restriction also fails closed. Identity errors use the existing policy-denial
telemetry. Wire URLs, the global source normalizer, exact GET authorization,
ledger, budgets and production configuration are unchanged. This does not infer
server-specific aliases, Unicode path equivalence or new HEAD authorization.
No source policy, request window, evidence or publication gate is relaxed.
Per-route dispatch failures retain existing failure telemetry; interrupts
propagate. A successful health result never grants accepted evidence,
source credibility or corroboration. Destination hashes are the only URL
identities added to the ledger; queries, credentials, private URLs and source
bodies are never recorded there.

`tests/test_v5_head_acquisition_accounting.py` uses recording openers, real
urllib redirect handling and `http.client` framing over local byte fixtures.
It covers success, exhaustion, redirect hops/security/loops/hop limits, retries,
partial failure/interruption/reopen, concurrent request reservations, shared
ledger handles, unexpected exposed bodies, hidden wire bodies, no GET fallback,
required-policy/custom-transport guards and unchanged out-of-scope behavior.
The acquisition, native parent-dispatch and one-shot guards remain unchanged.
Dynamic browser accounting, SearXNG reconciliation, native tool suppression,
remote model/cost limits and full daily acquisition acceptance remain unqualified.
No live acquisition or generation is part of this evidence.

## Evidence handoff and durability

The existing sealed `HostEvidenceHandoff` still verifies its original manifest,
request ledger, capsule body/extraction hashes, literal passage locators and
qualification gates. It continues to label its accounting as sealed pilot fetches
only; these old captures are not retroactively relabeled as unified acquisition.
ACCOUNTABILITY and SERVICE, all fixed sections, primary evidence, independent
corroboration and claim-level provenance remain pending verification requirements.

An offline test passes the unchanged package through the normal native payload
builder and the real one-shot capture wrapper. It preserves references and hashes,
clamps provider-claimed verification and rejects another invocation. It does not
enable the live handoff guard, prove genuine research quality or grant finality.

The acceptance runner snapshots an explicitly active ledger into its private run
artifacts at checkpoints, preflight failure and completion. SQLite preserves
unfinished reservations independently. No production scope is selected implicitly.
Failure-only native responses and diagnostics retain their existing handling.
Regression counts, exact commit, complete diff and recovery bundle are recorded
in the private publication packet; fixtures remain labeled offline verification.
