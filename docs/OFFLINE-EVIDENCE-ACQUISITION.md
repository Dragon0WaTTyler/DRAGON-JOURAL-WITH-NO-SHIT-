# Offline evidence acquisition: partial acceptance evidence

This report describes synthetic, provider-free fixtures only. It does not alter
the 2026-11-13 edition or constitute live acceptance. The fixture clock is
2099-01-02; the domains and publishers below are invented.

## Causes and repairs

- ISO-dated listing labels could throw while ranking, and non-HTML adapters
  could provide relative links that were discarded. Links are now resolved
  against the final page URL and canonicalized before bounded selection. A
  listing remains discovery-only; the selected child's parent observation
  is preserved in provenance.
- Structured PDF extraction flattened pages and supplied no publication date.
  It now retains page text and recognizes only explicit publication labels,
  including Arabic-Indic digit normalization. Conflicting or unparseable
  labels remain unresolved. Page/line locators are retained; PDF creation,
  event, deadline and retrieval dates are not silently substituted. A
  synthetic Arabic PDF showed the installed parser's normal mode dropping
  date digits while layout mode retained them in visual order. The extractor
  now compares the two digit sequences and blocks evidence on disagreement;
  it records both texts and does not reverse or reconstruct a value. Unicode
  presentation forms in explicit date labels are normalized with NFKC while
  retaining the original line. The same normalization permits exact Arabic
  proposition matching against a synthetic PDF's shaped glyphs while keeping
  the extracted original passage; negation is checked after normalization.
- An article referring to an audit report could be typed as the report itself.
  NewsArticle metadata now identifies the article as a distinct source. A
  supplied source-class label and a publisher's own metadata no longer prove
  institutional identity; a configured or independently resolved authority
  identity must match the observed host and actor.
- A byline without wire credit was being treated as original reporting. The
  new narrow path requires a configured independent-newsroom domain and an
  explicit bylined, first-person direct observation
  of the exact proposition, recorded as a publisher self-attestation. A visible
  reuse credit, strong body overlap, or reciprocal exact-page links prevents
  a bundle from treating the pair as independently originated.
- Exact-page validation could otherwise create a source patch even when the
  post-fetch qualification record was blocked. New production observations
  must pass that gate before their source or event bundle can be promoted;
  old explicitly marked compatibility fixtures retain their test-only path.
- Arabic claims against French pages previously relied on lexical overlap or
  failed to match. A deliberately small, exact bilingual grammar handles one
  audit-publication proposition with a literally matching Latin-script actor,
  document number and optional ISO event date. It records the original French
  passage, page/line, language, normalized fields and grammar version. Shared
  names and numerals alone cannot bridge languages. Monolingual direct support
  also requires the ordered proposition, with only articles and explicit
  numeric equivalences normalized; shared keywords alone are insufficient.

## Synthetic traces

The tests exercise `HttpResearchAdapter` with in-memory HTTP responses and
real HTML/PDF extraction, then the normal observation, source-role, claim,
temporal, bundle, packet, research-finality and recovery-planning gates. The
two reporter pages explicitly assert direct observation; that assertion is
not an independent audit of the reporters' conduct.

| Lane | Discovery → exact primary → corroboration | Result |
| --- | --- | --- |
| ACCOUNTABILITY | `OBS-FEC0C1D742F8` listing → `OBS-5D00D4D4335C` PDF → `OBS-8A3162FF34F5` reporting | Listing `NAVIGATION_ONLY`; both exact pages `VALIDATED_EVIDENCE`; `EVTREC-470E8EDC7CF8` validated with PRIMARY and INDEPENDENT roles. |
| SERVICE | `OBS-678E1855E7F7` listing → `OBS-9B7CA6F4EE84` notice → `OBS-7FF7F5837E05` reporting | Listing `NAVIGATION_ONLY`; both exact pages `VALIDATED_EVIDENCE`; `EVTREC-2FE1DB94165C` validated with PRIMARY and INDEPENDENT roles. |

The two-lane fixture starts with two ACCOUNTABILITY/SERVICE breadth needs,
applies the actual executor outputs to an initially empty packet, and then
finds one finality-counted event per lane with neither breadth need remaining.
Another fixture follows listing → communiqué → linked PDF within the existing
follow-up cap and checks both parent observation links. A redirect fixture
checks resolution against the final URL. Negative fixtures cover a bylined
press-release rewrite, copied source body, reciprocal links, negated reporting
assertion, inconsistent bilingual fields, corrupted numerals, and unresolved
PDF dates. Other focused suites cover navigation, ambiguity and negation.
The research, extraction, qualification, recovery and forensic suites passed
360 tests on the final code, with fixture temporary files on I:. Separate
acceptance-window, isolated-authorization and publication suites passed 83
tests; Git's safe-directory exception was scoped to the I: test process.

## Preserved historical evidence and limits

The November 13 bundle was read-only verified: 111 artifacts, manifest
SHA-256 `c9a7e4ac1094ccc14e8a53b73ac3813389e13ee8345bbc479799533e6f480d4a`.
The recorded outcome remains failed, with zero validated historical evidence
and both needs open. The preserved French PDF extraction includes a deadline
and a dated “Fait à Rabat” statement; neither is an explicit publication date. The Arabic PDF
extraction contains corrupted digits. The archive contains extracted text,
not the original PDF bytes, so neither visual verification nor a new parser
comparison of those exact documents is possible from that bundle alone.

The shared archive verifier passed 30 complete bundles; 16 other manifests
reported `INCOMPLETE` or `INITIALIZED`, not verified complete bundles. No
archive was modified. The V5 daily Codex automation remains `PAUSED`; V4
schedules were not changed.

## Recommendation

**NO-GO for requesting a live attempt yet.** These fixtures demonstrate a
specific offline route, not general multilingual extraction or independently
verified real-world origin. The bilingual grammar and self-attested reporting
criterion are intentionally narrow. The exact preserved PDF bytes, robust
Arabic RTL/numeric extraction, broader origin analysis, and representative
real institutional documents remain unverified. Do not consume authorization
or run a provider to fill those gaps during this milestone.

## Additional offline repairs: December 6

Recovery route construction previously dropped `independent_reporting_capable`,
so the independent-origin gate could not recognize any newsroom route produced
by the real registry. That existing configuration flag now survives route
construction; it remains a capability hint and does not itself confer a role.
An offline fixture uses the actual configured Médias24 route and synthetic
response bytes, with all sockets and provider calls blocked. Its exact page
passes the normal independent-origin and claim gates. No request to Médias24
was made.

Arabic and French first-person reporting assertions are now supported by the
same narrow self-attestation rule as English. A French source and an Arabic
reporter passage carrying the same Arabic requested claim pass the actual
qualification and event-bundle path; a separate French-only fixture also
passes. JSON-LD-only bylines now remain `ORIGINAL_UNKNOWN` rather than being
lost, without independently granting trust. MAP/ومع wire credits and explicit
French or Arabic press-release attribution block independent promotion; an
attributed communiqué remains an unresolved origin, not automatically a
proven republication. Ordinary uses of “map” and “ومع” do not count as credit.

A second deliberately exact Arabic–French grammar matches the named Moroccan
Competition Council alias and two literally matching parties in a synthetic
concentration communiqué. Its output preserves the original source passage,
page/line, parties and built-in alias provenance. It does not prove the date,
publisher, or eligibility of the historic November 13 PDF. Unrecognized
wording, different parties and negation remain unsupported.

Finally, a supplied support locator alone no longer grants direct support:
the actual source passage must be located and pass the existing claim checks.
The original reporter assertions remain self-attested; these additional
fixtures do not change the NO-GO recommendation or imply live acceptance.

Verification for this follow-up: 391 research, qualification, extraction,
coverage and forensic tests passed; after the final fixture and identifier
checks, 85 focused tests passed, followed by 56 focused tests after the final
JSON-LD lineage check. The November 13 bundle was reverified with
the same 111 artifacts and manifest hash above, and the V5 automation remains
paused. No live provider or source request was made.

## Additional offline repairs: origin overlap and payload identity

Two reordered, lightly rewritten synthetic bodies shared 85.7% of their
distinct tokens but previously produced no origin-overlap finding. The
existing body comparison now marks high overlap as unresolved, subject to a
minimum body vocabulary and bounded comparison size. This is a conservative
reason to withhold independent corroboration, not proof of copying or of
which source came first. Short passages and a negative match do not establish
independence; the existing reporter, publisher and other qualification gates
still apply.

The existing `content_hash` identifies extracted text, not the original HTTP
body. Direct HTML and structured-document extraction now additionally record
the SHA-256 of the received response bytes in observation and source
provenance. This distinguishes different received documents with identical
extracted text, but it does not preserve the bytes themselves or reconstruct
the missing historical PDFs. The dynamic fallback does not assign this field:
its rendered content can differ from the initial HTTP response body.

The final follow-up regression covered 211 acquisition, extraction,
qualification, source-origin and forensic tests. The previous acceptance and
publication checks remain recorded above; no live source was requested.

An additional French-language check found that a passage saying a claim was
false could otherwise match the claim's words and be marked direct support.
French denial is now ambiguous, and explicit French attribution or modality
cannot become direct support merely through word overlap. A production-path
fixture confirms that a bylined reporter passage containing such a denial is
not promoted. The focused claim and acquisition regression passed 94 tests.

## Offline full-finality and source-identity check

An offline test now runs two distinct synthetic accountability and service
events through the native executor, applies its actual packet patches, and
builds and validates the full research finality record. Both lanes close
with two distinct events and the resulting recovery decision permits article
generation under the test's reduced readiness contract. The provider's initial
no-candidate dispositions and source responses are synthetic; no fixture
verification override is used for the qualifying observations. This is not
evidence that a real edition satisfies its full publication gates.

The test exposed a false closure when finality was rebuilt after deleting a
source record. Finality now requires qualifying observations and semantic
support to resolve to their actual source records, checks matching source
URLs and extracted-content identities where present, and checks matching HTTP
body hashes and extracted-text hashes for observations carrying the newer body
provenance. Bundle role assignments must also match the role of their linked
observations. Tampering with the source, URL, content hash, response hash,
extracted text, or role prevents the affected synthetic lane from closing.
Older observations without response-body hashes retain their legacy handling;
these checks do not recover historical bytes or rewrite historical editions.

The November 13 bundle still verifies with 111 artifacts and the manifest
hash recorded above; the V5 automation remains paused. The missing historic
PDF bytes and self-attested independent reporting remain limitations, so the
recommendation remains NO-GO for live acceptance.
The expanded offline research and acquisition regression passed 374 tests.

An additional offline finality check now compares each bundle's claimed
publisher family and independent-origin state to the linked observation,
including roles that are present but not required by the event's policy.
Editorial-function source IDs must also belong to the bundle's evidence.
The synthetic finality fixture confirms that stale independence, a changed
publisher family, or an unlinked function source cannot close the lane. This
does not turn the publisher's reporting assertion into independently verified
reporter conduct; that limitation and the NO-GO recommendation remain.
The related offline regression passed 201 tests.

Finality now checks each editorial-function assignment and its evidence as
one record. Previously, a second, unvalidated assignment with the same
function could lend its evidence links to a validated assignment whose own
sources were missing. A candidate also cannot borrow qualified sources from
another event for its classification. Both failure cases are covered by
negative offline tests, while the executor-derived two-lane fixture continues
to pass without a fixture-verification override.
The expanded offline acquisition and finality regression passed 376 tests.

An additional production-path origin test found that an article could assert
direct reporting and also explicitly say it was based exclusively on the
official document while still receiving an independent role. Narrow English,
French, and Arabic whole-article disclosures of exclusive reliance now leave
that origin unresolved. Negated disclosures are not treated as exclusive.
This guard covers the tested explicit forms; absence of a disclosure is not
proof of independence. When the editorial evidence policy requires only a
primary source, an official-only event may still qualify under that existing
policy; the derived article is not counted as independent corroboration.
The related offline regression passed 238 tests.

The full two-lane finality fixture now discovers both the institutional
artifact and the corroborating article through separate offline listing pages,
rather than supplying the article URL as the initial fetch. Both listing pages
remain navigation-only; each article records its parent observation and
passes normal qualification. A configured Médias24 route is also exercised
with invented response bytes and blocked sockets. A cross-domain listing child
does not inherit that route's newsroom identity. These tests still use the
explicit self-attested reporting form described above, so they do not resolve
the real-world origin limitation or change the NO-GO recommendation.
The related offline regression passed 233 tests.

The original positive fixtures involved routine official actions, for which
the existing claim policy permits primary-only closure. The full finality
fixture now uses two synthetic corruption-complaint events whose actual policy
requires both PRIMARY and INDEPENDENT evidence. Both events pass through
separate institutional and newsroom listings and close with the two roles;
removing qualifying independent reporting produces `MISSING_INDEPENDENT` in
each lane. These are invented claims and pages, not historical findings. The
source-role assertion remains publisher-self-attested as described above.

During fixture construction, repeated identical long headlines produced a
conservative `LONG_SHARED_PASSAGE` origin block even when the invented bodies
were otherwise different. The fixture uses distinct article structure; the
detector's possible false positives remain an operational limitation rather
than evidence that a source copied another.
The expanded offline acquisition and finality regression passed 388 tests.

Role-specific recovery planning previously selected a configured official or
newsroom URL but omitted its `source_route` identity from the fetch action.
The planner now carries the selected route on those two configured-listing
actions. Exact-page host, publisher, source-role, and claim checks remain in
force. Offline tests obtain each role-specific action from the production
planner in separate synthetic planning contexts, execute their listing and
child fetches through the production executor, and reach two-role event
validation for each mandatory lane. A cross-domain newsroom child remains
unresolved. This fixture does not establish that the production scheduler
will select those two synthetic actions together; the prior full-finality
fixture covers executor-produced results with explicitly supplied actions.
The expanded offline acquisition and finality regression passed 391 tests.

An offline scheduler test now creates two distinct role-recovery needs for
the same existing candidate. The scheduler selects the configured primary
and independent listings, and the fixture executes those selected fetches;
their exact children pass ordinary qualification
and update that candidate with both required roles. This exposed a dated
listing being promoted as primary evidence: configured role-recovery listing
actions now explicitly mark their initial HTML fetch as discovery-only, while
the selected child is inspected normally. A cross-domain newsroom child cannot
fill the independent role. Candidate update application also avoids adding
duplicate source IDs on repeated observations or replay. A legacy stubbed
readiness test now identifies its fixture as an exact fetch rather than
pretending its mocked search response is a fetched page.
The expanded offline acquisition and finality regression passed 394 tests.

Further inspection found that candidate-specific recovery actions carried the
candidate ID but did not carry its `publication_critical_claim`. A page could
therefore qualify for its own headline and be attached to an unrelated
candidate. The planner now carries the recovery need's critical claim into
exact-page qualification; a strategy cannot substitute a different claim.
Unscoped production observations cannot update a candidate. The pre-existing,
explicitly marked fixture-verification compatibility path is retained for
legacy tests. Offline scheduler tests exercise matching, unrelated and missing
claims with the normal production qualification path.

The scheduler fixture proves role updates and candidate eligibility; it does
not yet prove that an existing candidate without a validated editorial-function
assignment closes research finality. Such an assignment must be supported by
the candidate's actual exact-page evidence rather than inferred from an
unverified provider headline. This remains an open verification gap.
The expanded offline acquisition and finality regression passed 397 tests.

The existing-candidate gap above is now covered for a narrow grounded case.
After both required roles are eligible, the executor can assign an editorial
function from a separately stated candidate fact only when a qualified exact
recovery observation directly supports that fact, the source identity and
text hash match, and the fact itself contains the classifier's semantic
signal. It records the observation, source passage and locator. It does not
derive an assignment from a headline alone, an unsupported fact, or a
fixture-verification override. The scheduled synthetic recovery fixture now
reaches the full hash-bound `VALIDATED_EVENT` finality state in each lane;
its provider no-candidate disposition is synthetic. This does not demonstrate
live acceptance or independently verify a reporter's self-attestation.
The expanded offline regression passed 397 tests; the later targeted
identity and misleading-headline checks also passed.

When rebuilding finality, a recovered candidate's recorded evidence passage,
locator and supporting fact are now checked against its linked, qualified
observation, and the semantic function must still be present in the supported
fact. Offline negative tests change the saved passage or fact and confirm the
affected lane cannot close. Historical records without these newer passage
fields retain their prior compatibility handling; the archive is unchanged.
New assignments carry a grounding-method marker, so a missing passage is
also rejected. The broader offline regression passed 397 tests, followed by
159 focused tests after the marker was added.

## Capability comparison and objective audit

| Area | Recorded baseline | Offline result and remaining limit |
| --- | --- | --- |
| Discovery | Listing links could fail or lose their artifact relationship. | Both lanes follow institutional and newsroom listings to exact pages with parent provenance; relative links, redirects and bounded traversal have dedicated tests. |
| Institutional PDF | Preserved extractions lacked reliable page/date evidence and one had corrupted Arabic digits. | Synthetic PDFs retain page/line and explicit publication-date provenance; conflicting dates or extraction modes block promotion. The original historical PDF bytes are unavailable, so their visual text and corrected values remain unverified. |
| Arabic–French claims | Arabic claims against French artifacts did not have a trustworthy bridge. | Exact, bounded bilingual grammars retain original passages and normalized fields; unmatched wording and inconsistent entities, numbers or dates remain unresolved. |
| Independent origin | A byline could be treated as sufficient origin evidence. | The configured newsroom, explicit direct-reporting assertion and reuse checks are required. The assertion is self-attested, and absence of a reuse signal does not independently verify it. |
| Qualification and finality | The historical run had zero validated evidence and both mandatory needs open. | Synthetic events requiring both roles pass the production acquisition, qualification and finality path. Missing or mismatched evidence does not close the tested event. This does not alter the historical verdict. |

The implementation milestones after `583cc76` are `ddddece`, `f1bce3d`,
`02677d9`, `d55ca5c`, `8c0ac5e`, `c907f02`, `3e1bf0f`, `82577c8`, `d5b4d59`,
`fd1d2fa`, `8d1bfd6`, `b10f487`, `0d7f0ae`, `71e8b41`, `1664a4c`, and
`2acb3b0`. Subsequent checkpoints are `c434a74`, `a3b0ce9`, `3d2f371`,
`4af3553`, and `9d487f1`. Both `97aa546` and `583cc76` remain ancestors. Comparing the
baseline evidence-validation and policy files shows the existing role policy
unchanged and an additional numeric-integrity block; the origin and
post-fetch changes above add requirements rather than treating two domains or
a byline as independent proof.

The preserved November 13 report still records `RESEARCH_RECOVERY_REQUIRED`
and zero validated evidence; both mandatory lanes remain
`BLOCKED_MANDATORY_PROTOCOL_CAPACITY` with no validated event IDs. No provider call or live attempt was performed
for these offline fixtures. The recommendation remains **NO-GO** for
requesting a bounded live acceptance attempt until the open real-document and
origin-evidence limitations above are addressed.

On the current checkpoint, the separate acceptance-window, isolated
authorization, archive and publication control suites passed 93 tests.

## PDF shared-extraction loss

Plain and layout extraction can agree while both lose the same character.
An offline test reproduces agreement on a replacement glyph, and a generated
PDF containing an unknown glyph produced a NUL in both modes on this system.
PDF extraction now records replacement or disallowed control characters as
unresolved instead of treating matching digit streams as proof of consistency.
The original extracted text and layout output remain available; the missing
character is not reconstructed. This may conservatively block a document with
an intentional replacement or control character. It does not recover or
verify the unavailable November 13 PDF bytes.
The expanded offline acquisition and extraction regression passed 399 tests.

## Explicit Arabic month names

When a PDF's extracted text contains an explicit publication label followed
by an unambiguous day, Arabic month name, and four-digit year, the date parser
now handles Moroccan and common Arabic month names and Arabic-Indic, Persian,
or Latin digits. It retains the original line and page/line locator and labels
the conversion `ARABIC_MONTH_NAME_V1`. Invalid dates, unknown months,
unlabelled deadlines and conflicting publication labels remain unresolved.
The metadata-path fixture supplies controlled consistent extractor output;
it does not claim that pypdf can reliably recover every mixed-direction PDF.

No independent PDF extraction engine was present in the checked environment.
On a generated mixed-direction Arabic page, pypdf's visitor callback exposed
a date segment omitted from its plain output, while layout and visitor output
came from the same underlying parser. That is not independent verification,
so the existing disagreement block remains and no date is reconstructed from
those segments. The historical PDF bytes are still unavailable.
The expanded offline regression passed 410 tests; the subsequent focused PDF
suite, including a Persian-digit case, passed 20 tests.

Explicitly labelled numeric day-first dates such as `13/11/2026` now also
normalize when month-first interpretation is impossible. The original line,
locator and `UNAMBIGUOUS_DAY_FIRST_V1` provenance are retained. Dates such as
`02/03/2026`, invalid calendar dates and mixed separators stay unresolved;
the PDF integrity gate still blocks extraction disagreements. A generated
French PDF exercises the actual extraction path, while separate tests cover
Arabic-Indic and Persian digits.

An offline check of the available Python 3.11, 3.13 and 3.14 installations,
the pip cache and the checked program directory found no independent PDF
parser. No parser or OCR package was installed and no network request was
made. A filename search within the project did not locate the missing
institutional source PDFs; this does not establish their absence elsewhere.
The expanded offline acquisition and finality regression passed 421 tests.

## Combined scheduled recovery fixture

A further offline fixture creates two distinct existing candidates, obtains
role-specific listing actions selected by the scheduler for each, and applies
the actual executor results to one packet. Both candidates require primary and
independent evidence. Their qualified observations produce grounded editorial
assignments and a single finality record with two distinct validated events;
the reduced test readiness plan permits article generation. Removing the
service candidate's independent source blocks its lane while leaving the
accountability event valid. The provider's initial no-candidate dispositions
and all fetched pages are synthetic, and no fixture-verification override is
used. This test runs scheduler selection separately for each synthetic job;
it does not claim a production edition or real-world source verification.
The expanded offline acquisition and finality regression passed 422 tests.
