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

The repository installer requires Linux and Python 3.12. It creates or reuses
`tools/cloud-venv`, enforces the unchanged direct pins in
`requirements-cloud.txt`, and runs `pip check`. It then probes commands, native
Pango/FT2/HarfBuzz subset libraries, configured Arabic fonts and the canonical
compositor font. Compatible system capabilities are reused without invoking a
package manager. Amiri is optional: `config/arabic-publishing.yaml` accepts
Noto Naskh Arabic, Noto Sans Arabic, Amiri, Arial or Tahoma; at least one configured
family and the compositor's separate font are still mandatory. Missing Arabic
fonts request `fonts-noto-core`, not the unavailable Amiri package.

When mandatory capabilities are missing, setup selects the managed package
helper if executable, otherwise apt-get, and requests only missing packages.
Root can install directly. A non-root task must have permitted noninteractive
sudo **and** explicitly set `DRAGON_SETUP_ALLOW_SUDO=1` to install system
packages. The default is `0`. No sudo or privilege configuration is changed.
An installation failure or failed reprobe stops setup. If no authorized path
exists, ask the environment administrator to provision the reported packages
in the saved image, then rerun setup. A missing Python venv/ensurepip capability
similarly requires `python3-venv`. Python 3.12 itself must already be available;
`DRAGON_SETUP_PYTHON` can select its executable.

Set the reusable Cloud **Install script** field to exactly this, with the
verified checkout path in this environment (adjust the `cd` only if the saved
environment uses a different checkout location):

```bash
cd /workspace/DRAGON-JOURAL-WITH-NO-SHIT-
DRAGON_SETUP_ALLOW_SUDO=0 bash scripts/setup_codex_cloud.sh
```

For a separately authorized environment with permitted sudo, change `0` to
`1`. Environments with all mandatory system capabilities need neither sudo nor
the managed package helper. Setup starts no services. Use the interpreter by
path in subsequent commands; activation does not persist across Cloud steps.

The installer downloads the official EPUBCheck 5.3.0 ZIP only when uncached,
checks SHA-256 `6c07e68584b2e2ce2f89fe06e1246dfead3eb36b46b340e7d93524f29dcff6c5`
on every execution and extracts the complete distribution including `lib/`.
It runs the existing exact-version probe and repository verifier, propagating
failures. Leave `DRAGON_EPUBCHECK_JAR` unset for this installed distribution;
the runtime's external-JAR override remains available, but a version check on
an external JAR alone does not establish its archive checksum provenance.

```bash
tools/cloud-venv/bin/python -m pip check
tools/cloud-venv/bin/python scripts/verify_codex_cloud_setup.py
```

Diagnostics are retained under ignored `tools/cloud-setup/`: Python freeze,
OS package inventory when dpkg-query exists, Java version, fonts, source HEAD
and verifier JSON. Direct Python pins and the EPUBCheck checksum are enforced;
OS package versions and transitive dependencies are recorded, not fully locked.
Registry/release access or a prepopulated verified cache is still required for
missing Python packages and the EPUBCheck ZIP. Historical observations of
`/workspace/dragon-venv` and `/workspace/epubcheck-5.3.0` are not restoration
guarantees; this installer uses repository-local paths.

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

## Portable installer validation, 2026-12-12

Source began at `fdbacbe8f88d6af3f525fdf7168ef6a12122afd3` after the
previously authorized manual checkout recovery. The corrected installer ran
end to end twice as uid 1000 without sudo or the managed helper. Its first run
created the local venv, installed the pinned dependencies and downloaded and
checksum-verified EPUBCheck. Existing native libraries and Noto Arabic fonts
satisfied the probes; no system installation was needed. The second run reused
the dependencies and cached archive. Both executions and an independent
repository verifier returned PASS. The bounded cross-format command above
passed all 23 tests; real EPUBCheck reported zero fatals, errors and warnings.
These are actual installer runs, not manually provisioned Python dependencies.
All 21 targeted installer regression cases passed, including command-double
coverage of root, opt-in sudo and managed-helper installation paths, failure
propagation and repeated execution.

Privileged installation paths are tested with command doubles; they were not
executed against this restricted host. Automatic fresh-task restoration,
installer execution from saved configuration in a new task, and a completely
empty OS image remain unverified. The source recovery was manual. Windows
remains the production owner and **PRODUCTION_BLOCKED** remains in force.
The Arabic cover typography defect remains open and untouched in this milestone.
