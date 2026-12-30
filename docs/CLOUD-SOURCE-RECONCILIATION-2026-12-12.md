# Cloud source reconciliation, 2026-12-12

**PRODUCTION_BLOCKED**. Windows remains the current production owner. This
record covers development source integration and bounded offline verification.

## Independently observed ancestry

The initial checkout was clean on `work` at
`c7c4f5f6e04c9f7578cb2e7bc22efcd13f2a3686`. Read-only remote branch discovery
returned main at the same SHA and `codex/dragon-ultimate-migration` at
`5236a27ad7ec887e5ad10decc4dd5cb0b8365184`. This supersedes the migration
audit's historical observation that its remote branch was absent.

The merge base is `cd95120d79c3a760a70f894575760c903182e920`. Git reports
56 commits unique to newer main and two unique to migration. Neither input
commit is an ancestor of the other. The migration-only commits are
`0001f1eea62ba03229c7952a206ddee10cee5672` (readiness package) and
`5236a27ad7ec887e5ad10decc4dd5cb0b8365184` (handoff documentation).

## Integration decisions

`codex/cloud-source-reconciliation` starts at the newer main commit. Selected
migration additions form one new commit. No cherry-pick or merge was applied,
so no mechanical merge conflict occurred and the old migration SHA does not
become an ancestor. All 56 newer commits remain ancestors. The original
migration branch and newer source remain intact.

| Migration material | Decision on newer source |
| --- | --- |
| Complete Alousbou v1.1.0 text, cover configuration and runtime | Already present byte-for-byte. Preserve without replacement. Skill SHA-256 remains `5b376e4c5bc7484d6881b3a0de8f264d5088b8c4271bc6fc9b2bb51ff1e9cbf3`. |
| Cover Director and Codebase Memory discovery | Missing. Import both repository entries unchanged. The cover entry resolves to the full instruction file. Graph services remain unavailable. |
| Setup script, dependency verifier, cloud requirements | Missing. Import, then select managed package helper when available and otherwise retain apt-get. Refresh direct pins to the versions already installed and verified in this Cloud environment, within unchanged runtime bounds. No dependency installation occurred in reconciliation. |
| Canonical cover lineage test | Missing. Import unchanged. Enable its existing real-EPUBCheck option during verification. |
| Byte preservation and local-secret ignore entries | Missing. Add exact skill byte preservation and local environment/authentication ignores. Preserve all newer ignore rules and dated artifact attributes. |
| README | Older migration README is superseded by the newer expanded README. Add navigation only. |
| Canonical roadmap | Newer phase register supersedes migration's older register. Preserve it and append development status plus the cover shaping milestone. |
| Migration guide | Rewrite source selection around the reconciled branch and exact task-reported commit. Remove obsolete instructions to use the older migration source for continued development. |
| Portability and local verification records | Import as historical records with a current-guide notice. Preserve their old trial results and limitations. |
| Cover integration and test baseline documentation | Import the field/lineage map, document the open visual defect, append results with explicit source attribution. Preserve newer baseline history. |

The runtime package, production configuration, scheduler/workflow files,
provider interfaces, existing tests and historical editions/runs were unchanged.
The known malformed/reversed Arabic cover is deliberately unmodified.

## Current verification

The existing `/workspace/dragon-venv/bin/python` is Python 3.12.14. Pip check,
all direct Cloud pins and existing runtime requirement bounds pass. The
repository dependency verifier passes, including fonts, cover skill hash,
native WeasyPrint import, Java/EPUBCheck 5.3.0 and Poppler. Its PDF dependency
probe also checks the existing Pillow path. Actual Linux PDF rendering in the
lineage fixture uses native WeasyPrint 68.1.

`bash -n scripts/setup_codex_cloud.sh` passes. The complete apt/venv installer
was not executed during reconciliation. Its fresh-install behavior remains
unverified. The cloud requirements pin direct packages only, leaving OS and
transitive resolution unlocked.

Both skill discovery entries have valid names/frontmatter. The cover link
resolves to the complete pinned file. Automatic skill discovery in a fresh
Codex task and Codebase Memory graph execution remain unverified.

The targeted run used the following command with the existing interpreter and
`DRAGON_EPUBCHECK_JAR=/workspace/epubcheck-5.3.0/epubcheck.jar`.

```bash
DRAGON_CLOUD_EPUBCHECK=1 DRAGON_RENDER_SMOKE=1 PYTHONDONTWRITEBYTECODE=1 \
  /workspace/dragon-venv/bin/python -m pytest -q -p no:cacheprovider \
  --basetemp=/workspace/dragon-cloud-reconciliation-evidence/fixtures \
  --junitxml=/workspace/dragon-cloud-reconciliation-evidence/targeted.xml \
  tests/test_cloud_cover_lineage.py tests/test_v5_design.py \
  tests/test_v5_design_system.py tests/test_v5_assets.py tests/test_v5_epub.py \
  tests/test_v5_epubcheck.py tests/test_v5_publication.py \
  tests/test_v5_contract.py tests/test_scheduled_workflow_contract.py \
  tests/test_v5_runbooks.py tests/test_v5_dod_traceability.py \
  tests/test_v5_component_matrix.py
```

Result was **66 passed, zero skipped, zero failed**, in 11.37 seconds. Real
EPUBCheck 5.3.0 returned zero fatals, errors and warnings for the new fixture.
Its canonical cover SHA-256 is
`067586420d3fe8d0b630d474a50da04b0ef21774f7fe91e8b703aa99e0f3f541`, matching
the previously inspected defective cover. Structural PDF/EPUB PASS therefore
does not resolve the visual defect. Prior full-suite counts are reconciled in
V5-TEST-BASELINE.md. No full regression was repeated here. After the final documentation edits,
the same 29 repository contract checks passed again in 0.32 seconds.

Generated logs, dependency output, JUnit and fixture files are outside the
checkout at `/workspace/dragon-cloud-reconciliation-evidence/`. These are local
machine diagnostics, with no claim of durable archived acceptance evidence.

## Next implementation milestone and remaining blockers

Repair Arabic cover shaping in a separate implementation task. Investigate
Pillow's layout engine alongside the existing manual Arabic reshaping and
bidi path. Require joined glyphs, correct RTL word order, visual review and
unchanged canonical-cover assertions across HTML, PDF and EPUB. The current
article rendering is legible. Keep production gates unchanged.

The reconciliation branch is local and has not been pushed. A separately
authorized remote synchronization or published snapshot is needed before it
can be selected in an independent Cloud task. Follow CODEX-CLOUD-MIGRATION.md
and verify the exact commit from the task report. No fresh-task restoration or
source-configuration update is claimed by this commit.

Remaining limits include the visual defect, unavailable graph service, missing
sealed historical evidence, Windows-only containment checks, unverified full
installer/fresh-task behavior, durable single-owner state and current-runtime
provider qualification. Deterministic cover art uses provider NONE. No actual
AI artwork-generation or autonomous production capability is qualified.
