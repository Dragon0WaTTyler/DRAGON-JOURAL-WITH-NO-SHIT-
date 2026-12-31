# Provider-free research acceptance

## Current eligibility — 2026-12-31

**INELIGIBLE for genuine bounded research acceptance as shipped.
PRODUCTION_STATUS: BLOCKED.** The
[23-section assessment and command trace](MINIMUM-GENUINE-RESEARCH-ACCEPTANCE.md)
identify missing shared-ledger/source-policy bindings and missing actual
mandatory-targeting/finality proof on the empty-seed path. The unchanged finality
contract also requires explicit observed provider dispositions and normalization;
these cannot be fabricated for a provider-free seed. This command remains a
research-only diagnostic, not a qualification certificate. No implementation
or contract relaxation is included in the assessment.

The command can perform live searches and fetches despite its internal
`offline_replay=True` seed/monitoring setting. It must not be used as an offline
preflight. `--technical-validation` changes timing/reporting only. Both
`ACQUISITION_BROWSER_ACCOUNTING_UNQUALIFIED` and
`HOST_CONTROLLED_TOOL_SUPPRESSION_UNVERIFIED` remain effective.

## Existing command boundary

`python dragon_research_acceptance.py --date YYYY-MM-DD` creates one new V5
research-only run for the explicit edition date. It is manual and is not a
scheduler entry. It checks a clean development worktree, validates the local
research configuration and private SearXNG response, makes an immutable empty
fresh seed, and runs the existing source-monitoring through research-recovery
stages.

It never calls an editorial provider and cannot reach article generation,
publication, archive, or delivery. A successful research-stage run is reported
as `RESEARCH_EXECUTION_COMPLETE_NOT_PUBLICATION_ACCEPTED`; it is not a
production-readiness verdict. An unresolved recovery is reported honestly as
`RESEARCH_RECOVERY_REQUIRED`.

The command intentionally has no resume, retry, synthetic, historical-seed, or
provider options. Re-run it to create a new identity rather than mutating a
prior acceptance attempt.
