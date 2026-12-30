# Source control and publication

`origin/main` is the authority for reviewed source and development documentation.
PR #8 merged at `c76eb75a93d874d340387c4b723b05633a02102b`. Start new
development from freshly fetched `origin/main` and record its actual SHA.
Main can advance after the reconciliation merge. Do not start from a local
branch named main without comparing its SHA. The reconciliation branch remains
available for provenance. Repository promotion leaves production BLOCKED.

## Start and finish a milestone

1. Fetch with `git fetch --no-prune origin`. Record the issue or scope,
   owner, base ref and full SHA in an access-controlled ledger outside Git.
   Check `git worktree list --porcelain` and `git status --short`.
2. Use `git worktree add --no-track -b codex/<task> <new-directory> <base-sha>`
   for isolated work. Use `fix/<task>` for reviewed maintenance. Keep private
   work in `private/<task>` without an upstream. Never point a topic branch
   at main as its tracking branch.
3. Inspect changes and run targeted regressions plus the applicable offline
   suite. Record exact commands, dependencies, outcomes, skipped cases and
   review evidence. Stage explicit paths. Review the staged diff and
   `git diff --cached --check`. Commit a reversible unit.
4. Record the final branch and full SHA. At each handoff and before closure
   run `python scripts/sync_health.py --ledger <file>`. Use `--json` for
   machine output. The report uses cached refs unless the gate is requested.
   It includes local filesystem paths. Store reports privately.
5. The ledger is a JSON array. Each row includes `branch`, `sha`, `base`,
   `scope`, `tests`, `review`, `state` and a reason or next action. Use
   LOCAL_ONLY during implementation, PRIVATE_ONLY with a reason for restricted
   or experimental work, READY_TO_SYNC after review, SYNC_BLOCKED on any
   failed check, REMOTE_VERIFIED after read-back, and MERGED after main
   read-back. Record `verified_sha` for the last two. For squash promotion
   record the new main SHA and keep the original tip in a separate field.
   A completed task needs a verified remote disposition or an explicit,
   dated exception with owner and next review. Recheck pending rows on resume.

## Manual publication gate

Treat all outgoing history as public. Never push private ancestry, temporary
diagnostics, captures, operational logs, secrets, transfers or personal paths.
Keep private material in restricted storage outside the checkout. Use a new
branch at fetched main and transfer only reviewed paths if any ancestor
contains restricted material. Preserve the original-to-public map privately.
Review full files, commit messages and every intermediate diff. Check
`git rev-list --objects origin/main..HEAD` and scan new blobs as well as
the patch history. A deletion cannot sanitize history.

Use a clean checkout and a fresh name for each new topic. Install Gitleaks separately for
publication. Review the GitHub repository, identity, write permission, intended
audience and requested action. Keep a private JSON receipt containing
`branch`, `sha`, `base` (full fetched main SHA), `paths` (exact reviewed
union of paths across all outgoing commits), and `regression`, `secret_scan`,
`privacy_review`, `authorization`. Set each to PASS only with corresponding
evidence for this exact commit. The receipt records human attestations.
The tool cannot authenticate a reviewer or establish the truth of test claims.

Run `python scripts/sync_health.py --ledger <ledger> --gate <receipt>`.
It checks the live destination and main, refuses an unreviewed destination
branch, reruns Gitleaks, and returns nonzero on failure. Stop on any error.
The command never pushes. Only after success, push the reviewed SHA to its
explicit topic ref with tags disabled, then open a PR against main. Never use
force, mirror, all-branch or tag pushes. A changed base, changed topic,
failed CI, unreviewed bytes or missing authorization requires renewed review.
For an authorized update to the same PR, include the reviewed full topic SHA
as `previous_remote` in a new receipt. The live tip must match exactly and
be a strict ancestor of the candidate with current main in its history. Observe branch protection and require owner approval to merge.

## Read-back and recovery

Verify the remote ref with `git ls-remote`, clone that branch alone from
GitHub into an empty directory, compare commit and tree IDs and repeat the
scan, configuration validation and offline smoke tests. Install dependencies
from the reviewed requirements. Test without private files. Record PR URL,
CI, exact checkout SHA and remaining setup separately from production status.

Preserve dirty files, indexes, detached tips, Git objects and reflogs before
recovery. Verify copies and checksums in restricted storage. Recover into a
new checkout, never over an existing worktree. If a candidate fails, retain
its diagnostics privately, mark SYNC_BLOCKED and withhold promotion. For a
merged regression use a reviewed revert PR. Retire an isolated worktree only
after status, preservation, remote verification and explicit cleanup approval.
Publication of source does not authorize new research, delivery or cutover.
