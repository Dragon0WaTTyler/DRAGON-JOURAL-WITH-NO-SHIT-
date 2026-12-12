# DRAGON Codex Cloud development source

Updated 2026-12-12. **PRODUCTION_BLOCKED**. Windows remains the production
owner. SPEC-v5.md, LOCAL-AUTOMATION.md and LOCAL-CUTOVER.md retain authority.

## Reconciled source

Use `codex/cloud-source-reconciliation` at the exact reconciliation commit
reported with the completed task. Its parent is the newer source
`c7c4f5f6e04c9f7578cb2e7bc22efcd13f2a3686`. Compatible additions were selected
from `5236a27ad7ec887e5ad10decc4dd5cb0b8365184`. The two original migration
commits remain preserved in their branch. This branch uses a selective commit
on the newer history, so migration is not a second parent.

See [the reconciliation record](CLOUD-SOURCE-RECONCILIATION-2026-12-12.md)
for the merge base, file decisions, tests and unresolved limitations. The
previous instruction to select the older migration SHA is superseded for
continued development. Historical Windows results in CODEX-CLOUD-VERIFICATION.md
remain attributed to that older source.

## Selecting source in a fresh task

The reconciliation branch is local until a separately authorized remote push
or environment snapshot makes it available. This task performs neither action.
After authorized synchronization, select repository
`Dragon0WaTTyler/DRAGON-JOURAL-WITH-NO-SHIT-` and ref
`codex/cloud-source-reconciliation` in the Cloud environment configuration.
Record the full commit from the reconciliation task report as the expected SHA.
Verify it inside the new task before setup or development.

```bash
git remote get-url origin
git branch --show-current
git rev-parse HEAD
git status --short
```

HEAD must equal that recorded full SHA and the checkout must be clean. A cloud
`work` branch is acceptable only when its full HEAD matches. Selecting main or
the old migration branch does not select this reconciliation. Use the existing
checkout. Do not create Git worktrees unless explicitly requested.

## Setup and bounded verification

The repository installer uses Debian/Ubuntu, Python 3.12, native Pango/HarfBuzz,
Arabic fonts, Java, Poppler and the checksum-verified EPUBCheck 5.3.0 release.
It uses the managed package helper when present and apt-get otherwise. System
installation needs the corresponding privileges. It starts no services.

```bash
bash scripts/setup_codex_cloud.sh
tools/cloud-venv/bin/python -m pip check
timeout 60 tools/cloud-venv/bin/python scripts/verify_codex_cloud_setup.py
```

The current published environment already has a validated interpreter at
`/workspace/dragon-venv/bin/python` and a verified EPUBCheck distribution at
`/workspace/epubcheck-5.3.0/epubcheck.jar`. To reuse them, substitute that Python
path and export `DRAGON_EPUBCHECK_JAR` to the JAR path. These absolute paths
are observations of this environment, not requirements for other machines.

```bash
smoke_dir="$(mktemp -d tools/cloud-smoke.XXXXXX)"
timeout 180 env PYTHONDONTWRITEBYTECODE=1 DRAGON_CLOUD_EPUBCHECK=1 \
  tools/cloud-venv/bin/python -m pytest -q -p no:cacheprovider \
  --basetemp="$smoke_dir" \
  tests/test_cloud_cover_lineage.py tests/test_v5_design.py \
  tests/test_v5_design_system.py tests/test_v5_assets.py tests/test_v5_epub.py \
  tests/test_v5_epubcheck.py
```

Preserve fixture output on failure. Inspect the rendered Arabic cover and
article pages after the automated run. The known cover shaping failure remains
open even when all assertions pass. Do not force another rendering backend,
relax tests or claim human acceptance. No full-suite rerun is required solely
to repeat the retained 1,047-pass baseline.

## Skills and operating limits

The Cover Director discovery entry loads the complete hash-pinned v1.1.0
instructions. Codebase Memory discovery is vendored, but graph operations
require the actual MCP service. When unavailable, use source inspection and
state that limitation. Skill text and deterministic fallback art do not prove
AI artwork-generation capability. The DRAGON artwork provider remains NONE.

No provider calls, research, production edition, delivery, archive promotion or
scheduler activation is part of this development smoke. State persistence,
Windows containment, original evidence access and current-runtime provider
qualification remain separate acceptance work. No production ownership moves.
