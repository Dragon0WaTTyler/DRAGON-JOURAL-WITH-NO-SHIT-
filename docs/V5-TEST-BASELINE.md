# V5 current safe-test baseline

> Evidence scope: this ledger records the September 2026 baseline and its
> runtime-bound observations. Counts/readiness described as current below are
> current to that baseline, not a new production attestation. See
> [the October 5 reconciliation](REPOSITORY-RECONCILIATION-2026-10-05.md)
> for the selected lineage, fresh tests and live research outcome. Historical
> trials and their failed verdicts remain unchanged.


## Recorded baseline

On 2026-09-11, with generated machine evidence ignored, DRAGON ran:

```text
PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider
```

Result: **380 passed, 2 skipped in 154.35 seconds**.

This command does not invoke an editorial provider, a production scheduler,
GitHub archive, or WhatsApp delivery. Test-only fixtures may create ignored
`2099-*` artifacts; their classification is defined in
`docs/ARTIFACT-CLASSIFICATION.md`.

## Coverage map

| Category | Principal tests |
| --- | --- |
| Unit/contracts | `test_v5_contract.py`, `test_v5_state.py`, `test_v5_config*` coverage through contract tests |
| Orchestration, locking, recovery | `test_v5_orchestrator.py`, `test_v5_lock_watchdog.py`, `test_v5_recovery.py`, `test_v5_chaos.py` |
| Source intelligence | `test_v5_discovery.py`, `test_v5_source_intelligence.py`, `test_v5_structured_extraction.py`, `test_v5_change_monitoring.py` |
| Research/editorial/evidence | `test_v5_deep_research.py`, `test_v5_deep_research_executor.py`, `test_v5_research_planning.py`, `test_v5_research_recovery.py`, `test_v5_editorial_provider.py`, `test_v5_article_budgets.py`, `test_v5_evidence_graph.py`, `test_v5_editorial_gates.py` |
| Arabic, cover, layout | `test_arabic_language_qa_v5.py`, `test_v5_design*.py`, `test_v5_assets.py`, `test_v5_layout_doctor.py` |
| PDF/EPUB/finality | `test_v5_publication.py`, `test_v5_epub.py`, `test_v5_epubcheck.py`, `test_v5_synthetic_pipeline.py`, `test_v5_acceptance.py` |
| Archive/delivery mocks | `test_v5_archive.py`, `test_v5_whatsapp.py` |
| Investigation/evolution | `test_v5_investigation_scope.py`, `test_v5_investigations.py`, `test_v5_evolution.py`, `test_v5_continuity.py` |
| Legacy regression | `test_automatic_publication.py`, `test_scheduled_workflow_contract.py`, legacy publishing/reader-language tests |

The separate machine chaos receipt at
`acceptance/machine/failure-injection/receipt.json` records 34 scenarios and
152 passing targeted tests for the same current runtime fingerprint. It remains
machine evidence only until a human review is recorded.

## Cloud source reconciliation, 2026-12-12

The migration source `5236a27ad7ec887e5ad10decc4dd5cb0b8365184` records
738 passed / 2 skipped before its changes and 739 passed / 2 skipped afterward
on Windows Python 3.14.5. Those remain historical results on the older branch.
The retained newer-source Cloud log at `c7c4f5f6e04c9f7578cb2e7bc22efcd13f2a3686`
records 1,047 passed, 14 skipped and three warnings with rendering enabled on
a clean `codex/ci-verification` branch. Source and platform differ, so these
counts do not establish a regression comparison.

The 14 Cloud skips comprise six Windows-only Job Object/token integrations,
five retrieval checks missing their preserved parent/comparison evidence, and
three replay checks missing exact immutable October 4 bundles. The three
warnings comprise two WeasyPrint URL-fetcher dict deprecations and one optional
PySocks dependency warning. The two old Windows skips were the legacy native
rendering smoke tests, enabled in the Cloud full run.

Reconciliation targeted verification passed **66 tests, zero skipped, zero
failed**, in 11.37 seconds with real EPUBCheck enabled. It covers the new cover
lineage fixture, existing design/assets/publication/EPUB checks and repository
contracts. Dependencies passed pip check. The full suite was not repeated.
Commands, script verification limits and open visual failure are recorded in
[CLOUD-SOURCE-RECONCILIATION-2026-12-12.md](CLOUD-SOURCE-RECONCILIATION-2026-12-12.md).
These results do not advance production acceptance.
