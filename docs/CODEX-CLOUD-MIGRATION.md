# DRAGON → OpenAI Codex Cloud handoff

**Status: PREPARED_FOR_CLOUD_VALIDATION; PRODUCTION_BLOCKED.** No push, cloud
environment creation, scheduling, provider promotion, publication or delivery
is authorized by this readiness package. Windows remains the V5 owner and V4
remains the documented fallback until explicit cutover.

## Exact source identity and synchronization

- Branch: `codex/dragon-ultimate-migration`.
- Audited starting HEAD: `cd95120d79c3a760a70f894575760c903182e920`.
- Readiness source checkpoint: `0001f1eea62ba03229c7952a206ddee10cee5672`.
- The final handoff-document commit necessarily follows that checkpoint. Before
  synchronization, record its exact full SHA with `git rev-parse HEAD` and verify
  it against the final response. Never select a branch name alone as evidence.
  `git log -1 --format=%H -- docs/CODEX-CLOUD-MIGRATION.md` identifies the
  committed handoff; `git rev-parse HEAD` must match before synchronization.
- Origin: `https://github.com/Dragon0WaTTyler/DRAGON-JOURAL-WITH-NO-SHIT-`.
- Read-only remote check on 2026-12-12 returned main at
  `c7c4f5f6e04c9f7578cb2e7bc22efcd13f2a3686`; the migration branch was absent.
  At audit baseline, main was **56 commits ahead** of the local starting HEAD.
  Do not overwrite main or silently merge that unreviewed difference.

Synchronize the readiness branch's committed source closure after separate push
authorization: `requirements-cloud.txt`, setup/verifier scripts,
`tests/test_cloud_cover_lineage.py`, `.agents/skills/**`, `.gitattributes`,
`.gitignore`, README, the canonical roadmap, this guide, portability audit and
cover integration guide. Existing tracked runtime/config/design/history comes
with the checkout. Review the commit diff, then push **only this branch**;
verify the remote branch SHA equals the approved full local HEAD.

Leave the user's SearXNG script edit/backup and all untracked/ignored trial
evidence out of that source push. [The portability audit](CODEX-CLOUD-PORTABILITY.md)
specifies exact evidence classes needed for replay and memory. A Git-only clone
supports the first smoke, not reproduction of every local experiment.

## Environment configuration after authorization

Request a private Debian/Ubuntu Linux coding environment with Python **3.12**,
Bash, apt installation privileges, and this repository at the approved SHA.
Use the package/download network destinations in the audit during setup. Keep
the first smoke provider-free, with no credentials and no services to start.

Use the current OpenAI cloud experience's **Install script** field:

```bash
bash scripts/setup_codex_cloud.sh
```

Use `tools/cloud-venv/bin/python` in later commands; setup-shell activation is
not required. A reused workspace can rerun the same installer. Inspect the
recorded manifest under `tools/cloud-setup/`. It is a candidate environment,
not a fully locked OS/transitive dependency build.

Required skills are repository-owned: the discovery entry for
`arabic-editorial-cover-director` loads the complete pinned Alousbou v1.1.0
instructions; `codebase-memory` is vendored unchanged. The latter's graph MCP
service must be explicitly available to use graph tools; otherwise declare
that limitation and inspect source directly. No alternate-agent adapter is
required. `AGENTS.md` and all existing contracts still apply.

Personal skills are not automatically synchronized, and each task has separate
working files. Environment access and secrets must be verified separately.
Current install/start controls and skill behavior were checked against the
[OpenAI cloud environments guide](https://learn.chatgpt.com/docs/environments/cloud-environments)
on 2026-12-12. A legacy environment has different setup/secrets semantics;
do not assume its instructions apply to the current experience. Neither a
cloud chat nor a desktop subscription proves the nested Codex CLI, image tools,
search, persistent production storage or scheduling capability.

## First cloud validation task — bounded, no live edition

Give Codex Cloud this task at the approved SHA:

> Read AGENTS.md and docs/CODEX-CLOUD-MIGRATION.md. Verify branch/HEAD against
> the approved source SHA. Run the commands below once, in order, stopping at
> the first failing command. Limit the post-setup smoke to five minutes total.
> Report exact checks, failures and generated fixture hashes; do not repair
> production code or claim qualification. Do not call a provider, run
> dragon_daily.py, publish, deliver, push, start SearXNG or change schedules.
> Preserve PRODUCTION_BLOCKED and the existing evidence gates.

```bash
set -euo pipefail
git branch --show-current
git rev-parse HEAD
git status --short
timeout 60 tools/cloud-venv/bin/python scripts/verify_codex_cloud_setup.py
smoke_dir="$(mktemp -d tools/cloud-smoke.XXXXXX)"
timeout 180 env PYTHONDONTWRITEBYTECODE=1 DRAGON_CLOUD_EPUBCHECK=1 \
  tools/cloud-venv/bin/python -m pytest -q -p no:cacheprovider \
  --basetemp="$smoke_dir" \
  tests/test_cloud_cover_lineage.py tests/test_v5_design.py \
  tests/test_v5_design_system.py tests/test_v5_assets.py tests/test_v5_epub.py \
  tests/test_v5_epubcheck.py
find "$smoke_dir" -type f \( -name fixture.pdf -o -name fixture.epub \
  -o -name cover.png -o -name epubcheck.json \) -exec sha256sum {} +
```

The cross-format fixture exercises the **native** PDF backend, canonical PNG,
Arabic HTML/PDF/EPUB validators and the real EPUBCheck 5.3.0 distribution. It
uses only a temporary synthetic 2099 fixture. No dated production state or
acceptance receipt is created. Preserve `tools/cloud-smoke.*/` on failure; a
failure remains a blocker. Do not retry with relaxed tests or a forced backend.
After a passing smoke, inspect rendered Arabic and run the full safe regression
command from `V5-TEST-BASELINE.md`; record Linux failures independently of the
Windows baseline before planning further changes.

## Ready locally / still open / rollback

Local evidence and known limits are recorded in `CODEX-CLOUD-VERIFICATION.md`.
Cover integration and source portability preparation are reviewable. Cloud
installation, Linux rendering, Codex provider availability, network/source
access, persistence, human review, real production and unattended operation
remain unqualified. Provider integration remains NOT_RUN, archive/delivery
disabled, and schedules unchanged.

Rollback is to stop the cloud task and continue using the untouched local
checkout and V4 fallback. No authority has moved. If source rollback is needed,
revert only the readiness commits in a clean branch; do not reset over the
user's work or mutate trials/history. Preserve any cloud diagnostics privately.
Only `LOCAL-CUTOVER.md` can retire the fallback after its acceptance evidence
and separate authorization exist.
