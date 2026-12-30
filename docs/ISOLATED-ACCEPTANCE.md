# Commit-bound isolated research acceptance

Production automation remains bound to its original checkout. The production
readiness path guard remains mandatory. A linked worktree requires an explicit
external JSON manifest and separate manual provider authorization. The manifest
is not a scheduler record, credentials file, or production configuration.

The manifest pins the canonical linked worktree, exact Git SHA, clean source,
all effective repository configuration, existing runtime fingerprint, browser
executable hash, and the authoritative paused Codex automation file and hash.
The resolved provider configuration and executable are included in the effective
configuration hash. For the native Codex adapter this also binds the resolved
inner CLI path, executable SHA-256, research mode and explicit model/effort/tier,
using the adapter's existing resolution. A recognized installed native package
also binds its package metadata and every member, including helpers/resources.
Missing declared members, unsafe package paths or links fail preparation;
changing a helper invalidates qualification even with the same main executable.
Standalone-only identity does not establish package-helper coverage.
A missing CLI fails preparation; changing the path, bytes or mode
invalidates qualification. This check invokes no CLI or model. Older manifests
require fresh qualification. Both worktrees' scheduler switches must remain disabled.
Configuration hashing includes
the scheduler switches even though the existing runtime fingerprint deliberately
excludes deployment switches. No identity fields or configuration overrides are
inferred from a temporary automation record.

The existing runtime fingerprint now includes the readiness, acceptance, browser
and archive entry points. Browser implementation inventories and archive
manifests compose this same isolated identity; their existing native security,
freshness, hashing, completeness and failure-injection requirements still apply.

Browser evidence and archive proofs use the per-worktree Git directory under
`dragon/isolated-acceptance/<canonical-identity-hash>/`. Production shared storage
and historical bundles remain unchanged. The browser executable is explicitly
pinned by the manifest rather than read from mutable shared `runtime.json`.
Shared archive environment overrides and arbitrary isolated archive destinations
are rejected. Manifests must be outside source and the Codex automations tree.
Browser captures are isolated while the repository-wide browser lock retains
the existing single-job concurrency limit.

## Preparation after the final implementation commit

Execute these commands from the clean authorized linked worktree. Substitute the
reviewed final SHA and existing browser Python executable; an older SHA fails.
The prepare command exclusively creates the manifest and refuses overwrites.

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
$gitDirectory = git rev-parse --path-format=absolute --git-dir
$manifest = Join-Path $gitDirectory 'dragon/isolated-acceptance-manifest.json'
python -B dragon_isolated_acceptance.py prepare --manifest $manifest --commit <FINAL_SHA> --automation-file <AUTHORITATIVE_CODEX_AUTOMATION_TOML> --browser-runtime <BROWSER_PYTHON_EXE>
python -B dragon_isolated_acceptance.py identity --manifest $manifest
```

Preparation does not confer live readiness. Generate new operational browser
probe, separate offline control probe and focused native control-test log, using
`dragon_browser_readiness.py --isolated-manifest $manifest` for both probes and
qualification. Follow the existing browser qualification instructions and pass
their distinct capture paths and control log to `qualify`. Old shared captures
cannot qualify the new identity. Do not copy or relabel a prior receipt.

```powershell
python -B dragon_acceptance_bundle.py prove --isolated-manifest $manifest
python -B dragon_live_readiness.py --isolated-manifest $manifest
```

The archive proof is provider-free; it performs native deletion/tamper/overwrite/
missing-artifact checks in temporary fixture storage. Final proof and browser
receipt creation must follow the final implementation commit. The isolated
archive proof refuses to replace an existing proof. Browser qualification keeps
its existing refusal to overwrite readiness receipts.

The live `readiness` operation additionally checks the configured local
SearXNG deployment before allowing a new trial. It verifies the Compose-pinned
container identity, healthy state, exact loopback port binding and the
documented non-search `GET /` health endpoint with bounded timeouts. It never
starts Docker or SearXNG and never calls `/search`. Offline readiness and replay
remain network-free. The acceptance-specific `/search` preflight remains an
independent final safeguard before provider use.

## Owner-selected, single-use execution window

Production retains its daily 07:00 start and 10:30 deadline. Those times do not
limit isolated research acceptance. After qualification, the owner explicitly
approves one exact implementation identity and attempt, with an offset-aware
start and hard expiration. This approval does not authorize a provider call.
The separate provider flag remains mandatory at execution.

From the qualified, clean linked worktree, choose a new external authorization
path and actual timestamps (the UTC offset must reflect the intended instant;
do not assume Casablanca is always UTC+1):

```powershell
$attempt = Join-Path $gitDirectory ('dragon/owner-attempt-' + [guid]::NewGuid().ToString('N') + '.json')
python -B dragon_isolated_acceptance.py authorize --manifest $manifest --attempt-authorization $attempt --starts-at <ISO_START_WITH_OFFSET> --expires-at <ISO_EXPIRATION_WITH_OFFSET> --authorize-owner-attempt
```

The default provider timeout is 600 seconds; `--provider-timeout-seconds` may
select 1–1800 seconds, never above the effective provider's configured timeout.
An owner window is at most 3600 seconds and must fit that timeout plus 300
seconds reserved for research and 15 seconds for finalization. The same reserve
must remain when execution is requested. A 30-minute window normally suffices
for admission with the default provider timeout. Admission reserves time; it
does not guarantee successful research completion. If time or research capacity
runs out, the attempt fails without relaxing finality or evidence requirements.
Windows cannot cross Casablanca midnight, and only the actual local edition
date is accepted. Future windows do not schedule anything; execution before
their start fails immediately.

After reviewing the emitted exact run ID, identity hashes and times, manually run:

```powershell
python -B dragon_provider_research_acceptance.py --date <CURRENT_LOCAL_DATE> --isolated-manifest $manifest --attempt-authorization $attempt --authorize-provider-research
```

The authorization is exclusively created, pins the manifest and canonical
identity hashes, and names one attempt and run. Execution atomically consumes
its exact consent bytes pinned in a separate shared issuance record; editing
otherwise-valid times or changing the attempt ID is rejected. It consumes
its ID in the shared Git directory before any probes. Copying the file does not
permit replay. Failure, failed readiness, interruption or process-start failure
does not refund authorization; another attempt requires fresh owner approval
and fresh provider approval. Never remove consumption records to retry.

The manual CLI reuses the existing contained provider process lifecycle to
supervise the entire attempt, including preflight and all descendants. The
cleanup envelope is inside the owner expiration. Both an absolute aware UTC
expiration and a monotonic cutoff are enforced; clock rollback cannot extend
execution. A private one-use worker token prevents launching the internal
worker without its supervisor. This remains local-owner authorization under the
existing filesystem trust model, not remote cryptographic authentication.

The existing provider call cap, research budget, stage boundaries, evidence
gates and finality rules remain unchanged. The provider timeout is only reduced
to the approved bound. Technical time overrides, adapter substitutions, retries
and disabling locks are forbidden. All mandatory readiness gates run again in
the contained attempt; the genuine parsed-result SearXNG real-search preflight
also runs immediately before the single provider research call. Docker being
healthy or returning HTTP 200 cannot replace it. Browser qualification must
remain valid through the full owner window. Identity and receipt bytes are
checked before run allocation and rechecked before/after research actions,
provider execution and each stage.
Only the current run's newly created untracked output tree is allowed after the
initial clean-source check. Reports and durable bundles preserve the isolated
identity, manifest/receipt/proof hashes and existing provider lifecycle records.
No scheduler discovers or executes this external manifest.

Reports label this mode `ON_DEMAND_ISOLATED_RESEARCH_ACCEPTANCE`, preserve the
owner authorization and its hashes, and declare production timing
`NOT_APPLICABLE_ISOLATED_ACCEPTANCE`. A late test still records
`PRODUCTION_DEADLINE_MISSED`. Successful isolated acceptance proves only that
attempt's research contract. It proves neither a published newspaper nor
production deadline/SLA compliance. Production remains PAUSED, both scheduler
switches remain disabled, and V4 fallback remains under its existing contract.

Every implementation or contract change requires a new final commit, manifest,
configuration/runtime identity, distinct genuine browser probes/control log,
new browser receipt, and provider-free durability proof. Old qualification
artifacts remain historical and cannot qualify the new implementation. Owner
authorization is prepared only after this requalification; it is not itself
evidence of readiness. The normal `readiness` command remains provider-free and
may report identity eligibility without granting owner or provider consent.
