"""Network-free identity, provenance and pre-call failure injection in real Git worktrees."""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from dragon.archive import (ArchiveError, acceptance_archive_root, prove_acceptance_archive,
                            validate_durability_proof)
from dragon.browser_protocol import LIMITS, canonical_hash
from dragon.dynamic_browser import (DynamicBrowserExtractor, check_readiness,
                                    implementation_identity, local_browser_directory, browser_lock_path)
from dragon.isolated_acceptance import (MODE, IsolatedAcceptanceError, audit_isolated_readiness,
    audit_live_isolated_readiness, build_identity, current_identity, evidence_directory, isolated_context, revalidate_active,
    validate_manifest)
from dragon.live_readiness import READY, audit_final_live_readiness, _automation_issues


from dragon.provider_research_acceptance import run_provider_research_acceptance
from dragon.research_acceptance import ResearchAcceptanceError
from dragon.scheduler import settings
from dragon.state import sha256_file

SOURCE = Path(__file__).resolve().parents[1]


def test_isolated_readiness_rejects_detached_branch(isolated, monkeypatch):
    root, manifest, _, _ = isolated
    monkeypatch.setattr("dragon.research_acceptance._git_output", lambda *_: "")
    result = audit_isolated_readiness(root, manifest)
    assert result["pre_live_checks"]["acceptance_branch"] == "FAIL"
    assert "ACCEPTANCE_BRANCH_UNAUTHORIZED" in result["issues"]
    assert not result["allows_new_trial"]


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    # The synthetic receipt models a Windows host even on POSIX CI.
    # Keep the actual receipt, file hashes and expiry checks in use.
    monkeypatch.setattr("dragon.dynamic_browser._windows_containment_available", lambda: True)
    primary = tmp_path / "production"
    primary.mkdir()
    shutil.copytree(SOURCE / "config", primary / "config")
    for relative in ("dragon/dynamic_browser.py", "dragon/browser_worker.py", "dragon/browser_windows.py",
                     "dragon/browser_protocol.py", "dragon/discovery.py", "dragon/deep_research_executor.py",
                     "dragon_browser_readiness.py"):
        target = primary / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(SOURCE / relative, target)
    git(primary, "init", "-q")
    git(primary, "config", "user.name", "Offline identity fixture")
    git(primary, "config", "user.email", "fixture@example.invalid")
    git(primary, "add", ".")
    git(primary, "commit", "-qm", "temporary offline fixture")
    root = tmp_path / "acceptance worktree"
    git(primary, "worktree", "add", "-b", "codex/isolated-fixture", str(root), "HEAD")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    # Hash-only fixture, never executable or a native-provider qualification.
    native_cli = tmp_path / "offline-codex.exe"
    native_cli.write_bytes(b"offline native CLI identity fixture; never executed")
    monkeypatch.setenv("DRAGON_CODEX_BINARY", str(native_cli))
    monkeypatch.delenv("DRAGON_CODEX_RESEARCH_MODE", raising=False)
    monkeypatch.delenv("DRAGON_ACCEPTANCE_ARCHIVE_ROOT", raising=False)
    automation = tmp_path / "codex/automations/dragon-v5-daily-newspaper/automation.toml"
    automation.parent.mkdir(parents=True)
    automation.write_text('id="dragon-v5-daily-newspaper"\nkind="cron"\n'
        'name="DRAGON V5 Daily Newspaper"\nstatus="PAUSED"\n'
        'execution_environment="local"\nrrule="FREQ=DAILY;BYHOUR=7;BYMINUTE=0"\n'
        'prompt="Run python dragon_watchdog.py"\ncwds=[' + json.dumps(str(primary)) + ']\n'
        '[target]\ntype="project"\nproject_id="fixture-project"\n', encoding="utf-8")
    identity = build_identity(root, commit=git(root, "rev-parse", "HEAD"), automation_file=automation,
                              browser_runtime=Path(sys.executable).resolve())
    manifest = tmp_path / "authorization.json"
    manifest.write_text(json.dumps(identity), encoding="utf-8")
    return root.resolve(), manifest, identity, automation


def edit_manifest(manifest, field, value):
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data[field] = value
    manifest.write_text(json.dumps(data), encoding="utf-8")


def synthetic_browser_receipt(root):
    """Explicit synthetic receipt for rejection tests, never a host qualification."""
    directory = local_browser_directory(root)
    directory.mkdir(parents=True, exist_ok=True)
    proof = directory / "fixture-proof.txt"
    proof.write_text("synthetic offline proof", encoding="utf-8")
    runtime = Path(sys.executable).resolve()
    receipt = {"status": "DYNAMIC_BROWSER_BACKEND_READY", "verified_at": datetime.now(timezone.utc).isoformat(),
        "checks": dict.fromkeys(("secure_launch", "renderer_sandbox", "strict_tls", "tls_negative",
            "structured_response", "normalization", "cleanup_success", "cleanup_failure", "cleanup_timeout",
            "concurrency", "output_limit"), "PASS"), "implementation": implementation_identity(root),
        "runtime": str(runtime), "runtime_sha256": sha256_file(runtime), "limits": LIMITS,
        "runtime_files": {str(runtime): sha256_file(runtime)},
        "proof_artifacts": {proof.name: sha256_file(proof)}, "synthetic": True}
    path = directory / "readiness.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")
    (directory / "readiness.sha256").write_text(sha256_file(path), encoding="ascii")
    return receipt


def test_valid_identity_and_existing_production_path_guard(isolated):
    root, manifest, identity, automation = isolated
    original = automation.read_bytes()
    assert validate_manifest(root, manifest) == identity
    result = audit_final_live_readiness(root, automation=None, isolated_manifest=manifest)
    assert result["status"] == READY
    import tomllib
    production = tomllib.loads(automation.read_text(encoding="utf-8"))
    assert "SCHEDULER_PROJECT_PATH_INVALID" in audit_final_live_readiness(root, automation=production)["issues"]
    assert automation.read_bytes() == original


@pytest.mark.parametrize("field,value,code", [
    ("worktree", "C:/wrong", "ISOLATED_PATH_MISMATCH"),
    ("implementation_sha", "a" * 40, "ISOLATED_SHA_MISMATCH"),
    ("implementation_sha", "abc", "ISOLATED_SHA_INVALID"),
    ("configuration_sha256", "0" * 64, "ISOLATED_CONFIGURATION_MISMATCH"),
    ("runtime_fingerprint", "0" * 64, "ISOLATED_FINGERPRINT_MISMATCH"),
    ("require_clean", False, "ISOLATED_MANIFEST_INVALID"),
    ("scheduler_paused", False, "ISOLATED_MANIFEST_INVALID"),
    ("mode", "production", "ISOLATED_MANIFEST_INVALID"),
])
def test_identity_mismatch_fails_before_execution(isolated, monkeypatch, field, value, code):
    root, manifest, _, _ = isolated
    edit_manifest(manifest, field, value)
    calls = []
    monkeypatch.setattr("dragon.provider_research_acceptance._run_provider_research_acceptance",
                        lambda **kwargs: calls.append("forbidden execution"))
    with pytest.raises(ResearchAcceptanceError) as caught:
        run_provider_research_acceptance(root=root, edition_date="2099-01-01", provider=object(),
            provider_authorized=True, require_durable_archive=True, isolated_manifest=manifest)
    assert caught.value.code == code
    assert calls == []
    assert not (root / "daily-runs").exists()


def test_missing_and_unknown_fields_rejected(isolated):
    root, manifest, identity, _ = isolated
    for value in (None, {}, {**identity, "authorization_override": True},
                  {key: value for key, value in identity.items() if key != "require_clean"}):
        manifest.write_text(json.dumps(value), encoding="utf-8")
        with pytest.raises(IsolatedAcceptanceError):
            validate_manifest(root, manifest)


@pytest.mark.parametrize("tracked", [False, True])
def test_dirty_worktree_rejected(isolated, tracked):
    root, manifest, _, _ = isolated
    path = root / ("dragon/dynamic_browser.py" if tracked else "untracked.txt")
    with path.open("a", encoding="utf-8") as stream:
        stream.write("dirty\n")
    with pytest.raises(IsolatedAcceptanceError) as caught:
        validate_manifest(root, manifest)
    assert caught.value.code == "ISOLATED_WORKTREE_DIRTY"


def test_changed_commit_with_identical_files_rejected(isolated):
    root, manifest, _, _ = isolated
    git(root, "commit", "--allow-empty", "-qm", "different commit, same bytes")
    with pytest.raises(IsolatedAcceptanceError) as caught:
        validate_manifest(root, manifest)
    assert caught.value.code == "ISOLATED_SHA_MISMATCH"


def test_enabled_switches_and_changed_configuration_rejected(isolated):
    root, manifest, _, _ = isolated
    from dragon.config import load_local_config
    from dragon.isolated_acceptance import _automation
    config = load_local_config(root)
    for section, field in (("scheduler", "enabled"), ("cutover", "local_scheduler_enabled")):
        changed = deepcopy(config)
        changed[section][field] = True
        with pytest.raises(IsolatedAcceptanceError, match="paused scheduler"):
            _automation(root, json.loads(manifest.read_text())["production_automation"]["file"], changed)


def test_production_record_substitution_rejected(isolated):
    root, manifest, identity, automation = isolated
    result = audit_final_live_readiness(root, automation={"cwds": [str(root)]}, isolated_manifest=manifest)
    assert "ISOLATED_AUTOMATION_SUBSTITUTION" in result["issues"]
    temporary = manifest.parent / "temporary.toml"
    temporary.write_bytes(automation.read_bytes())
    production = deepcopy(identity["production_automation"])
    production["file"] = str(temporary)
    edit_manifest(manifest, "production_automation", production)
    with pytest.raises(IsolatedAcceptanceError) as caught:
        validate_manifest(root, manifest)
    assert caught.value.code == "ISOLATED_AUTOMATION_SUBSTITUTION"


def test_production_automation_edits_invalidate_authorization(isolated):
    root, manifest, _, automation = isolated
    automation.write_text(automation.read_text() + "\n# changed\n", encoding="utf-8")
    with pytest.raises(IsolatedAcceptanceError) as caught:
        validate_manifest(root, manifest)
    assert caught.value.code == "ISOLATED_AUTOMATION_MISMATCH"


def test_isolated_mode_rejected_by_scheduler_and_production_config(isolated):
    root, manifest, identity, _ = isolated
    assert "SCHEDULER_ISOLATED_MANIFEST_FORBIDDEN" in _automation_issues(root, {}, identity)
    with isolated_context(root, manifest):
        with pytest.raises(ValueError, match="SCHEDULER_ISOLATED_MANIFEST_FORBIDDEN"):
            settings(root)
        from dragon.watchdog import assess, recover
        for call in (assess, recover):
            with pytest.raises(ValueError, match="SCHEDULER_ISOLATED_MANIFEST_FORBIDDEN"):
                call(root, "2099-01-01")
    from dragon.config import load_local_config
    (root / "config/local-automation.yaml").write_text(json.dumps(identity), encoding="utf-8")
    with pytest.raises(ValueError, match="SCHEDULER_ISOLATED_MANIFEST_FORBIDDEN"):
        load_local_config(root)


def test_scoped_storage_context_reset_and_shared_override_rejection(isolated, monkeypatch):
    root, manifest, identity, _ = isolated
    shared = local_browser_directory(root)
    with isolated_context(root, manifest):
        directory = evidence_directory(root)
        assert directory.name == canonical_hash(identity)
        assert local_browser_directory(root) == directory / "dynamic-browser"
        assert local_browser_directory(root) != shared
        assert browser_lock_path(root, directory / "dynamic-browser") == shared / "dynamic-job.lock"
        monkeypatch.setenv("DRAGON_ACCEPTANCE_ARCHIVE_ROOT", str(manifest.parent))
        with pytest.raises(ArchiveError, match="Shared environment"):
            acceptance_archive_root(root)
    assert current_identity(root) is None
    assert local_browser_directory(root) == shared


def test_stale_browser_commit_rejected_even_when_code_hashes_match(isolated):
    root, manifest, _, _ = isolated
    with isolated_context(root, manifest):
        receipt = synthetic_browser_receipt(root)
        assert check_readiness(receipt, root=root, runtime=Path(sys.executable))["state"] == "DYNAMIC_ADAPTER_READY"
        receipt["implementation"]["isolated_acceptance"]["implementation_sha"] = "f" * 40
        assert check_readiness(receipt, root=root, runtime=Path(sys.executable))["reasons"] == ["IMPLEMENTATION_CHANGED"]


def test_unscoped_browser_receipt_cannot_be_promoted_to_isolated(isolated):
    root, manifest, _, _ = isolated
    with isolated_context(root, manifest):
        receipt = synthetic_browser_receipt(root)
        del receipt["implementation"]["isolated_acceptance"]
        assert check_readiness(receipt, root=root, runtime=Path(sys.executable))["state"] != "DYNAMIC_ADAPTER_READY"


def test_durable_proof_bound_to_same_identity_and_stale_commit_rejected(isolated):
    root, manifest, identity, _ = isolated
    with isolated_context(root, manifest):
        destination = acceptance_archive_root(root)
        proof = prove_acceptance_archive(root, destination)
        assert proof["isolated_acceptance"] == identity
        assert validate_durability_proof(root, destination)["source_git_revision"] == identity["implementation_sha"]
        path = destination / "provider-free-durability-proof.json"
        proof["isolated_acceptance"]["implementation_sha"] = "a" * 40
        path.write_text(json.dumps(proof), encoding="utf-8")
        with pytest.raises(ArchiveError) as caught:
            validate_durability_proof(root, destination)
        assert caught.value.code == "ISOLATED_PROOF_IDENTITY_MISMATCH"


def test_offline_readiness_requires_browser_archive_and_fresh_owner_attempt(isolated, monkeypatch):
    root, manifest, _, _ = isolated
    monkeypatch.setattr("dragon.local_search_readiness.check_local_searxng_readiness",
                        lambda *_: pytest.fail("offline readiness must not probe local infrastructure"))
    assert audit_isolated_readiness(root, manifest)["allows_new_trial"] is False
    with isolated_context(root, manifest):
        synthetic_browser_receipt(root)
        prove_acceptance_archive(root, acceptance_archive_root(root))
    result = audit_isolated_readiness(root, manifest)
    assert result["status"] == READY
    assert set(result["evidence"]["isolated_acceptance"]) == {
        "manifest", "identity_sha256", "identity", "dynamic_browser", "durability_proof"}
    monkeypatch.setattr("dragon.local_search_readiness.check_local_searxng_readiness",
                        lambda *_: {"status": "PASS", "code": None})
    observed = []
    def stop_before_execution(**kwargs):
        observed.append((current_identity(root), kwargs["isolated_evidence"]))
        return "OFFLINE_BOUNDARY_ONLY"
    monkeypatch.setattr("dragon.provider_research_acceptance._run_provider_research_acceptance", stop_before_execution)
    from dragon.providers import editorial_provider_from_config
    from dragon.config import load_local_config
    provider = editorial_provider_from_config(load_local_config(root), require_proven=False)
    with pytest.raises(ResearchAcceptanceError) as caught:
        run_provider_research_acceptance(root=root, edition_date="2099-01-01", provider=provider,
            provider_authorized=True, require_durable_archive=True, isolated_manifest=manifest)
    assert caught.value.code == "OWNER_ACCEPTANCE_AUTHORIZATION_REQUIRED"
    assert observed == []
    assert current_identity(root) is None


def test_live_readiness_blocks_before_attempt_allocation_when_local_search_is_down(isolated, monkeypatch):
    root, manifest, _, _ = isolated
    with isolated_context(root, manifest):
        synthetic_browser_receipt(root)
        prove_acceptance_archive(root, acceptance_archive_root(root))
    monkeypatch.setattr("dragon.local_search_readiness.check_local_searxng_readiness",
                        lambda *_: {"status": "BLOCKED", "code": "LOCAL_SEARXNG_SERVICE_UNAVAILABLE",
                                    "detail": "test outage"})
    result = audit_live_isolated_readiness(root, manifest)
    assert result["allows_new_trial"] is False
    assert result["status"] != READY
    assert result["pre_live_checks"]["local_search_backend"] == "BLOCKED"
    assert "LOCAL_SEARXNG_SERVICE_UNAVAILABLE" in result["issues"]

    monkeypatch.setattr("dragon.provider_research_acceptance._run_provider_research_acceptance",
                        lambda **kwargs: pytest.fail("blocked readiness must stop before run allocation or provider use"))
    with pytest.raises(ResearchAcceptanceError) as caught:
        run_provider_research_acceptance(
            root=root, edition_date="2099-01-01", provider=object(),
            provider_authorized=True, require_durable_archive=True, isolated_manifest=manifest,
        )
    assert caught.value.code == "ISOLATED_READINESS_BLOCKED"
    assert not (root / "daily-runs").exists()


def test_adapters_and_provider_cannot_override_effective_configuration(isolated, monkeypatch):
    root, manifest, _, _ = isolated
    with isolated_context(root, manifest):
        synthetic_browser_receipt(root)
        prove_acceptance_archive(root, acceptance_archive_root(root))
    from dragon.providers import editorial_provider_from_config
    from dragon.config import load_local_config
    provider = editorial_provider_from_config(load_local_config(root), require_proven=False)
    monkeypatch.setattr("dragon.local_search_readiness.check_local_searxng_readiness",
                        lambda *_: {"status": "PASS", "code": None})
    monkeypatch.setattr("dragon.provider_research_acceptance._run_provider_research_acceptance",
                        lambda **kwargs: pytest.fail("unauthorized override reached execution"))
    for changes, code in (({"provider": object()}, "ISOLATED_PROVIDER_OVERRIDE_FORBIDDEN"),
                          ({"service_probe": lambda *_: {"status": "PASS"}}, "ISOLATED_EXECUTION_OVERRIDE_FORBIDDEN")):
        kwargs = {"root": root, "edition_date": "2099-01-01", "provider": provider,
                  "provider_authorized": True, "require_durable_archive": True, "isolated_manifest": manifest}
        kwargs.update(changes)
        with pytest.raises(ResearchAcceptanceError) as caught:
            run_provider_research_acceptance(**kwargs)
        assert caught.value.code == code


def test_missing_identity_never_reaches_provider_or_research(isolated, monkeypatch):
    root, _, _, _ = isolated
    monkeypatch.setattr("dragon.provider_research_acceptance._run_provider_research_acceptance",
                        lambda **kwargs: pytest.fail("must stop before allocation/search/provider"))
    with pytest.raises(ResearchAcceptanceError) as caught:
        run_provider_research_acceptance(root=root, edition_date="2099-01-01", provider=object(), provider_authorized=True)
    assert caught.value.code == "ISOLATED_IDENTITY_REQUIRED"


def test_direct_one_shot_cannot_bypass_owner_window(isolated):
    from dragon.provider_research_acceptance import OneShotProviderResearch
    from dragon.providers import ProviderError
    root, manifest, _, _ = isolated
    with isolated_context(root, manifest):
        provider = OneShotProviderResearch(object(), manifest.parent / "never-created", "unapproved", "Africa/Casablanca",
                                          implementation_root=root)
        with pytest.raises(ProviderError) as caught:
            provider.research("2099-01-01")
        assert caught.value.code == "OWNER_ACCEPTANCE_AUTHORIZATION_REQUIRED"
        assert provider.calls == 0
        assert not provider.artifact_dir.exists()


def test_revalidation_allows_only_own_new_run_artifacts(isolated):
    root, manifest, _, _ = isolated
    run = root / "daily-runs/2099-01-01/runs/authorized"
    with isolated_context(root, manifest, allowed_run=run):
        run.mkdir(parents=True)
        (run / "state.json").write_text("{}", encoding="utf-8")
        revalidate_active(root)
        (run.parent / "foreign-run.txt").write_text("foreign", encoding="utf-8")
        with pytest.raises(IsolatedAcceptanceError) as caught:
            revalidate_active(root)
        assert caught.value.code == "ISOLATED_WORKTREE_DIRTY"


def test_real_older_durability_proof_rejected(isolated):
    root, manifest, _, _ = isolated
    with isolated_context(root, manifest):
        destination = acceptance_archive_root(root)
        prove_acceptance_archive(root, destination)
        git(root, "commit", "--allow-empty", "-qm", "new identity, identical files")
        with pytest.raises(ArchiveError) as caught:
            validate_durability_proof(root, destination)
        assert caught.value.code == "ACCEPTANCE_PROOF_STALE"


def test_browser_proof_mutation_after_readiness_stops_execution(isolated):
    root, manifest, _, _ = isolated
    with isolated_context(root, manifest):
        synthetic_browser_receipt(root)
        prove_acceptance_archive(root, acceptance_archive_root(root))
    evidence = audit_isolated_readiness(root, manifest)["evidence"]["isolated_acceptance"]
    with isolated_context(root, manifest, evidence=evidence):
        directory = local_browser_directory(root)
        (directory / "fixture-proof.txt").write_text("tampered", encoding="utf-8")
        with pytest.raises(IsolatedAcceptanceError) as caught:
            revalidate_active(root)
        assert caught.value.code == "ISOLATED_EVIDENCE_CHANGED"


def test_prepare_cli_is_explicit_and_refuses_overwrite(isolated, monkeypatch, capsys):
    import dragon_isolated_acceptance as cli
    root, manifest, identity, automation = isolated
    output = manifest.parent / "new-manifest.json"
    monkeypatch.setattr(cli, "__file__", str(root / "dragon_isolated_acceptance.py"))
    monkeypatch.setattr(sys, "argv", ["dragon_isolated_acceptance.py", "prepare", "--manifest", str(output),
        "--commit", identity["implementation_sha"], "--automation-file", str(automation),
        "--browser-runtime", identity["browser_runtime"]["python_executable"]])
    original = automation.read_bytes()
    assert cli.main() == 0
    assert json.loads(capsys.readouterr().out)["status"] == "ISOLATED_IDENTITY_PREPARED"
    assert validate_manifest(root, output) == identity
    saved = output.read_bytes()
    assert cli.main() == 1
    assert json.loads(capsys.readouterr().out)["code"] == "FileExistsError"
    assert output.read_bytes() == saved
    assert automation.read_bytes() == original


def test_production_checkout_enabled_switch_rejected(isolated):
    root, manifest, identity, _ = isolated
    production = Path(identity["production_automation"]["cwds"][0])
    path = production / "config/local-automation.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("  enabled: false", "  enabled: true", 1), encoding="utf-8")
    with pytest.raises(IsolatedAcceptanceError) as caught:
        validate_manifest(root, manifest)
    assert caught.value.code == "ISOLATED_SCHEDULER_UNSAFE"


def test_model_environment_change_invalidates_isolated_identity(isolated, monkeypatch):
    root, manifest, _, _ = isolated
    current = __import__("os").environ.get("DRAGON_CODEX_MODEL", "").strip()
    monkeypatch.setenv("DRAGON_CODEX_MODEL", current + "-changed")
    with pytest.raises(IsolatedAcceptanceError) as caught:
        validate_manifest(root, manifest)
    assert caught.value.code == "ISOLATED_CONFIGURATION_MISMATCH"


@pytest.mark.parametrize("name,value", [("DRAGON_CODEX_REASONING_EFFORT", "medium"),
                                     ("DRAGON_CODEX_SERVICE_TIER", "standard")])
def test_native_model_options_invalidate_isolated_identity(isolated, monkeypatch, name, value):
    root, manifest, identity, _ = isolated
    # Model pin itself already has a separate regression. Bind a new baseline
    # with a model, then change exactly one additional per-process option.
    monkeypatch.setenv("DRAGON_CODEX_MODEL", "offline-model")
    identity = build_identity(root, commit=identity["implementation_sha"],
        automation_file=identity["production_automation"]["file"],
        browser_runtime=Path(identity["browser_runtime"]["python_executable"]))
    manifest.write_text(json.dumps(identity), encoding="utf-8")
    monkeypatch.setenv(name, value)
    with pytest.raises(IsolatedAcceptanceError) as caught:
        validate_manifest(root, manifest)
    assert caught.value.code == "ISOLATED_CONFIGURATION_MISMATCH"


@pytest.mark.parametrize("change", ["path", "bytes", "missing", "mode"])
def test_native_codex_change_invalidates_isolated_identity(isolated, monkeypatch, tmp_path, change):
    import os
    root, manifest, _, _ = isolated
    native_cli = Path(os.environ["DRAGON_CODEX_BINARY"])
    if change == "path":
        replacement = tmp_path / "different-offline-codex.exe"
        replacement.write_bytes(native_cli.read_bytes())
        monkeypatch.setenv("DRAGON_CODEX_BINARY", str(replacement))
    elif change == "bytes":
        native_cli.write_bytes(b"changed offline fixture; never executed")
    elif change == "missing":
        native_cli.unlink()
    else:
        monkeypatch.setenv("DRAGON_CODEX_RESEARCH_MODE", "HOST_CONTROLLED")
    with pytest.raises(IsolatedAcceptanceError) as caught:
        validate_manifest(root, manifest)
    assert caught.value.code == ("ISOLATED_PROVIDER_INVALID" if change == "missing"
                                else "ISOLATED_CONFIGURATION_MISMATCH")


def test_package_helper_change_invalidates_isolated_configuration(isolated, monkeypatch):
    import os
    root, manifest, identity, _ = isolated
    original = Path(os.environ["DRAGON_CODEX_BINARY"])
    package = original.parent / "native-package-fixture"
    package.mkdir()
    binary = package / original.name
    binary.write_bytes(original.read_bytes())
    monkeypatch.setenv("DRAGON_CODEX_BINARY", str(binary))
    (package / "helpers").mkdir()
    helper = package / "helpers/server.exe"
    helper.write_bytes(b"offline helper never executed")
    (package / "resources").mkdir()
    (package / "path").mkdir()
    (package / "codex-package.json").write_text(json.dumps(dict(layoutVersion=1, version="0.180.0",
        target="x86_64-pc-windows-msvc", entrypoint=binary.name, execServer="helpers/server.exe",
        resourcesDir="resources", pathDir="path")))
    identity = build_identity(root, commit=identity["implementation_sha"],
        automation_file=identity["production_automation"]["file"],
        browser_runtime=Path(identity["browser_runtime"]["python_executable"]))
    manifest.write_text(json.dumps(identity), encoding="utf-8")
    helper.write_bytes(b"changed helper, same main executable")
    with pytest.raises(IsolatedAcceptanceError) as error:
        validate_manifest(root, manifest)
    assert error.value.code == "ISOLATED_CONFIGURATION_MISMATCH"
