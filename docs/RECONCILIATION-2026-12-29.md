# DRAGON reconciliation · 29 December 2026

The reviewed development target is main. This change builds on
`44fde424ba3eb46d7358de31778ba1c4af323775` and retains the original
[project history](../PROJECT_HISTORY.md). See the [promotion and read-back
procedure](REPOSITORY-SYNC.md). This paragraph records the state before the
merge described in the later promotion update. V5 production remains blocked.

## Recovered work

* Research and Windows runtime include request accounting, authorization,
  process containment, recovery, targeting, mandatory lanes, publisher identity,
  source independence, claim provenance, French and Arabic document and numeric
  checks, institutional navigation, linked documents and HTML classification.
* The six complementary Cloud commits contribute portable provisioning, Arabic
  shaping and pagination, rasterized page previews, Cover Director 1.1.0,
  prepared art and interactive editorial handoff. The cover configuration
  identifies the tracked source and preserves its mandatory version and digest.
* The two migration changes contribute isolated state tooling and synthetic
  restoration tests. Only the encrypted utility needs the optional Python
  `cryptography` package. No transfer, key or operational restore is included.

The private integration joined the research and Cloud tips, then selected
portable utilities independently. The public series uses reviewed files on
main. Captured responses, authorization records, operational history, private
replay suites and one-shot validation runners stay in restricted storage.
Private evidence is never a build prerequisite. The detailed mapping and test
reports remain with the recovery owner.

## Offline regression evidence

The retained expanded selection reproduced five failures. Exact PDF
normalization now checks decimal and Unicode provenance. An unresolved page
must remain unverified. Fictional issuer and bylined newsroom pages exercise
both positive lanes and the missing-independent case. No role gate was relaxed.

| Selection | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Original 29 modules after repair | 397 | 0 | 1 |
| Expanded 33 modules before repair | 479 | 5 | 1 |
| Expanded 33 modules after repair | 484 | 0 | 1 |
| Institutional and numeric | 51 | 0 | 0 |
| Native integration | 19 | 0 | 0 |
| Portable state tools | 40 | 0 | 0 |
| Cloud installer with command doubles | 21 | 0 | 0 |

Selections overlap. One untracked PDF was initially absent and was restored
only to the private replay checkout. On Windows, use Git for Windows with
Git Bash, Python with the project dependencies, pytest and Poppler on PATH.
Run `python scripts/validate_configuration.py` and
`python -m pytest -q -p no:cacheprovider tests` in a clean development clone
without live credentials. Use isolated offline fixtures and deny external
traffic. Linux-specific tests require the native dependencies described in
[Cloud setup](CODEX-CLOUD-PORTABILITY.md). A synthetic Arabic EPUB passed
W3C EPUBCheck 5.3.0 with zero errors and warnings.

Additional integration checks cover non-evidentiary listings, exhaustion of
the eight-action round, real child-page qualification, rejection of changed
historical configuration, exact replay with sealed inputs and Windows log
replacement under contention. Historical dispatch comparisons treat a missing
optional search window like a null window and reject changed dates or scope.

## Open acceptance work

Genuine authorized source acquisition, independent mandatory-lane evidence,
provider and editorial handoff, Arabic review, human cover and layout review,
a real validated edition and unattended recovery trials remain outstanding.
Follow the V5 specification and local cutover procedure. V4 remains available.
This recovery changes no schedules, research budgets or delivery settings.


## PR 8 review remediation

Local PDF preflight and contact-sheet rendering share Poppler discovery.
Install Poppler and expose pdftoppm on PATH, or set DRAGON_PDFTOPPM to an
absolute executable path. An explicit invalid setting blocks execution.
Preflight checks the executable and renders a synthetic PDF to validate its
PNG output. Rendering remains mandatory and repeats executable validation.
Probe and render timeouts are ten and sixty seconds.

Atom discovery selects safe HTML alternate links, including the default
alternate relation, relative destinations and XML base. It ignores self,
related and enclosure links. Duplicate destinations are collapsed within an
entry. Multiple distinct eligible article destinations remain ambiguous and
are rejected. Discovery continues to require source acquisition and evidence
qualification.

POSIX cleanup already polls the direct child before probing the group.
Regression coverage checks departed groups, surviving members, termination
errors and the actual sleeping-child timeout on Linux. The Windows run
exercises platform-independent doubles and existing Windows containment.

## Final promotion and current status

PR [#8](https://github.com/Dragon0WaTTyler/DRAGON-JOURAL-WITH-NO-SHIT-/pull/8)
merged to main as `c76eb75a93d874d340387c4b723b05633a02102b`, preserving
the reviewed sanitized history. The merge tree matched reviewed head
`2decd221a1cc250b96f87ae3ec1eeeebb5b857cc`. The independent review confirmed
Poppler readiness, POSIX cleanup and Atom URL handling; all three review
threads were resolved before promotion.

| Final verification | Passed | Skipped | Notes |
| --- | ---: | ---: | --- |
| Windows offline suite | 1,607 | 66 | Clean candidate tree; no failures |
| Post-merge Linux CI | 1,594 | 66 | No failures; three warnings |
| Independent main checkout | 173 | 2 | Offline checks, configuration and Git integrity |

[Post-merge CI run 52643877302](https://github.com/Dragon0WaTTyler/DRAGON-JOURAL-WITH-NO-SHIT-/actions/runs/52643877302)
tested the merge commit. Skips include platform-specific dependencies and
restricted inputs absent from the shareable checkout. A previous interrupted
run recorded a failure without retaining its details; that failure remains
unidentified. It is not treated as diagnosed by the later passing runs.

The repository verdict is **GITHUB_RECONCILIATION_COMPLETE**. Production status
remains **BLOCKED**. Freshly fetched `origin/main` is the development
authority. The merge SHA records this milestone and may be followed by newer
reviewed commits. The next priorities are Native Provider Acceptance and
Genuine Research Acceptance, subject to the existing separate authorizations
and gates. The [canonical roadmap](PRODUCTION-TO-EVOLUTION-STATUS.md) records
the remaining acceptance milestones. Private evidence and state transfers
remain separately managed.
