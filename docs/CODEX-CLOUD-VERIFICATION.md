> Historical migration record from source 5236a27ad7ec887e5ad10decc4dd5cb0b8365184.
> Its local results and pending checks describe that source and time. Current
> development instructions are in [the reconciled guide](CODEX-CLOUD-MIGRATION.md).
> Later Cloud results and limitations are recorded in
> [the reconciliation record](CLOUD-SOURCE-RECONCILIATION-2026-12-12.md).

# Codex Cloud readiness verification — 2026-12-12

**PREPARED_FOR_CLOUD_VALIDATION; PRODUCTION_BLOCKED.** All execution in this
record was on the existing Windows machine, Python 3.14.5. No Linux or actual
Codex Cloud execution is claimed.

| Check | Observed result |
| --- | --- |
| Full safe regression before edits | **738 passed, 2 skipped**, 108.26 s. |
| Cover/design/assets/publication/EPUB targeted suite | **37 passed**, 8.28 s, with `DRAGON_CLOUD_EPUBCHECK=1`. |
| Full safe regression after changes | **739 passed, 2 skipped**, 94.45 s. |
| New canonical-cover fixture after report retention change | **1 passed**, 4.72 s, with real EPUBCheck enabled. |
| Configuration validator | PASS: 13 roles, five active ChatGPT super-jobs; no schedule changes. |
| Dependency verifier | PASS for its Windows dependency scope: exact skill hash, imports, configured/compositor font, Arabic shaping, Pillow PDF probe, EPUBCheck 5.3.0, Git, Poppler 26.11.0. It explicitly reports cloud NOT_VALIDATED and production BLOCKED. |
| Linux setup shell syntax | PASS with Git Bash `bash -n`; apt/venv/install/WeasyPrint Linux execution NOT_RUN. |
| Shared local environment `python -m pip check` | **FAIL (exit 1)**: missing `typing-extensions` required by beautifulsoup4 4.14.3, google-generativeai 0.8.6, grpcio 1.80.0, pydantic 2.13.4, pydantic-core 2.46.4, typing-inspection 0.4.2. Shared environment was not changed. Cloud gets an isolated environment and must pass its own pip check. |
| Diff whitespace | Readiness changes PASS. Repository-wide check also reports the user's pre-existing final blank line in `scripts/start_local_searxng.ps1`; preserved and excluded. |
| Cover instruction preservation | Vendored skill SHA remains `5b376e4c5bc7484d6881b3a0de8f264d5088b8c4271bc6fc9b2bb51ff1e9cbf3`. Comparing normalized instruction text to the installed supplied skill was identical after removing the vendored version frontmatter. |
| GitHub read-only identity | main at `c7c4f5f6e04c9f7578cb2e7bc22efcd13f2a3686`; migration branch absent. Local starting HEAD is 56 commits behind main. No push/fetch/merge performed. |
| Evidence preservation | No tracked changes in editions, daily-runs, runtime package, provider/config files, workflows, scheduled prompts, SPEC files or cutover/automation contracts. Untracked experiments and ignored evidence remain local. |

The two skipped checks are the existing legacy WeasyPrint render smoke tests
in `tests/test_automatic_publication.py`, opt-in via `DRAGON_RENDER_SMOKE=1` in
Linux CI. They were not reclassified as passes. After a successful cloud smoke,
run the full regression with that flag on Linux as well as the standard safe
command, and report any backend failures without suppressing tests.

The 2026-09-11 failed provider trial, subsequent experimental FAILED/PENDING
states, older 380-pass baseline, unproven provider, human-review requirements and
production BLOCKED status remain preserved. The new fixture does not qualify
a real edition, autonomous runtime, archive, delivery or scheduler.

Local logs remain under ignored `tmp/cloud-readiness-*.txt`,
`tmp/cloud-dependencies-local.json`, and the private inventory under
`acceptance/cloud-readiness/2026-12-12/`. They are not committed acceptance
evidence. [The handoff](CODEX-CLOUD-MIGRATION.md) defines the first bounded cloud
task and [the audit](CODEX-CLOUD-PORTABILITY.md) lists its open blockers.
