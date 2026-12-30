"""Explicit, disk-bound authorization for a clean linked acceptance worktree.

This composes the existing runtime fingerprint, source revision and canonical
hash conventions. It does not grant scheduler or publication authority.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import asdict
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tomllib

from dragon.browser_protocol import canonical_hash
from dragon.config import load_local_config
from dragon.state import runtime_fingerprint, sha256_file, source_revision

MODE = "ISOLATED_RESEARCH_ACCEPTANCE"
_ACTIVE = ContextVar("dragon_isolated_acceptance", default=None)
_FIELDS = {"schema_version", "mode", "worktree", "implementation_sha", "require_clean",
           "configuration_sha256", "runtime_fingerprint", "production_automation",
           "scheduler_paused", "browser_runtime"}


class IsolatedAcceptanceError(ValueError):
    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code


def _require(condition, code, detail):
    if not condition:
        raise IsolatedAcceptanceError(code, detail)


def git_paths(root):
    result = subprocess.run(["git", "-C", str(root), "rev-parse", "--path-format=absolute",
        "--show-toplevel", "--git-dir", "--git-common-dir"], check=True, capture_output=True,
        text=True, timeout=10)
    paths = tuple(Path(line).resolve() for line in result.stdout.splitlines())
    _require(len(paths) == 3, "ISOLATED_GIT_INVALID", "Git paths unavailable")
    return paths


def is_linked_worktree(root):
    _, directory, common = git_paths(Path(root).resolve())
    return directory != common


def _clean(root, allowed_run=None):
    # Porcelain -z preserves spaces, quotes and non-ASCII paths. Only newly
    # created untracked outputs of this exact run may appear after authorization.
    result = subprocess.run(["git", "-C", str(root), "status", "--porcelain=v1",
        "--untracked-files=all", "-z"], check=True, capture_output=True, timeout=10)
    entries = result.stdout.decode("utf-8").split("\0")
    prefix = allowed_run.relative_to(root).as_posix() + "/" if allowed_run else None
    _require(all(not entry or (prefix and entry.startswith("?? " + prefix)) for entry in entries),
             "ISOLATED_WORKTREE_DIRTY", "Acceptance requires a clean implementation worktree")


def authoritative_automation_file():
    codex_directory = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))).resolve()
    return codex_directory / "automations" / "dragon-v5-daily-newspaper" / "automation.toml"


def _automation(root, path, config):
    from dragon.live_readiness import _automation_issues, _configuration_issues
    path = Path(path)
    _require(path.is_absolute() and path.resolve() == authoritative_automation_file()
             and not path.is_symlink(), "ISOLATED_AUTOMATION_SUBSTITUTION",
             "Use the authoritative production automation file, never a temporary record")
    record = tomllib.loads(path.read_text(encoding="utf-8"))
    _require(not _configuration_issues(config), "ISOLATED_SCHEDULER_UNSAFE",
             "Build-behind configuration and both paused scheduler switches are required")
    cwds = record.get("cwds")
    _require(isinstance(cwds, list) and bool(cwds), "ISOLATED_AUTOMATION_INVALID", "Production paths missing")
    common = git_paths(root)[2]
    production_configuration = {}
    for value in cwds:
        production = Path(value)
        _require(production.is_absolute() and production.resolve() != root
                 and git_paths(production)[0] == production.resolve()
                 and git_paths(production)[2] == common,
                 "ISOLATED_AUTOMATION_SUBSTITUTION", "Production binding must remain a separate repository checkout")
        production_config = load_local_config(production)
        _require(not _configuration_issues(production_config), "ISOLATED_SCHEDULER_UNSAFE",
                 "Production checkout scheduler switches must also remain disabled")
        production_configuration[str(production.resolve())] = sha256_file(production / "config/local-automation.yaml")
        _require(not _automation_issues(production, production_config["scheduler"], record)
                 and not _automation_issues(production, config["scheduler"], record),
                 "ISOLATED_AUTOMATION_INVALID", "Production automation must retain its valid paused binding")
    return {"file": str(path.resolve()), "sha256": sha256_file(path),
            "id": record["id"], "project_id": record["target"]["project_id"],
            "cwds": cwds, "status": record["status"],
            "configuration_sha256": canonical_hash(production_configuration)}, record


def effective_configuration_hash(root, browser_runtime):
    from dragon.providers import editorial_provider_from_config, LocalCommandEditorialProvider
    config = load_local_config(root)
    provider = editorial_provider_from_config(config, require_proven=False)
    _require(type(provider) is LocalCommandEditorialProvider, "ISOLATED_PROVIDER_INVALID", "Configured local provider required")
    executable = Path(shutil.which(provider.command[0]) or provider.command[0]).resolve()
    _require(executable.is_file(), "ISOLATED_PROVIDER_INVALID", "Provider executable missing")
    native_codex = None
    if any(Path(part).name == "codex_editorial_provider.py" for part in provider.command):
        from scripts.codex_editorial_provider import _binary, _research_mode, _model_configuration
        try:
            binary = _binary()
            native_executable = Path(shutil.which(binary) or binary).resolve()
            mode = _research_mode()
            model_configuration = _model_configuration()
        except (OSError, RuntimeError) as exc:
            raise IsolatedAcceptanceError("ISOLATED_PROVIDER_INVALID", "Native Codex configuration unavailable") from exc
        _require(native_executable.is_file(), "ISOLATED_PROVIDER_INVALID", "Native Codex executable missing")
        from dragon.native_runtime_identity import native_runtime_identity
        try:
            package = native_runtime_identity(native_executable)
        except (OSError, ValueError) as exc:
            raise IsolatedAcceptanceError("ISOLATED_PROVIDER_INVALID", "Native package identity unavailable") from exc
        native_codex = {"executable": str(native_executable),
                        "sha256": sha256_file(native_executable), "research_mode": mode,
                        "model_configuration": model_configuration, "package": package}
    inventory = {}
    for path in sorted((root / "config").rglob("*")):
        if path.is_file():
            _require(not path.is_symlink(), "ISOLATED_CONFIG_INVALID", "Configuration symlinks are forbidden")
            inventory[path.relative_to(root).as_posix()] = sha256_file(path)
    return canonical_hash({"files": inventory, "effective_local_config": config,
                           "browser_runtime": browser_runtime, "provider": asdict(provider),
                           "provider_model": os.environ.get("DRAGON_CODEX_MODEL", "").strip(),
                           "provider_executable": str(executable), "provider_executable_sha256": sha256_file(executable),
                           "native_codex": native_codex})


def build_identity(root, *, commit, automation_file, browser_runtime):
    root = Path(root).resolve()
    _require(re.fullmatch(r"[0-9a-f]{40}", commit or "") is not None,
             "ISOLATED_SHA_INVALID", "An exact lowercase 40-character commit SHA is required")
    top, directory, common = git_paths(root)
    _require(top == root and directory != common, "ISOLATED_WORKTREE_INVALID", "Use a linked Git worktree root")
    _require(source_revision(root) == commit, "ISOLATED_SHA_MISMATCH", "HEAD differs from the authorized commit")
    _clean(root)
    runtime = Path(browser_runtime)
    _require(runtime.is_absolute() and runtime.is_file() and not runtime.is_symlink(),
             "ISOLATED_RUNTIME_INVALID", "Browser runtime must be an absolute existing executable")
    binding = {"python_executable": str(runtime.resolve()), "sha256": sha256_file(runtime), "enabled": True}
    automation, _ = _automation(root, automation_file, load_local_config(root))
    return {"schema_version": 1, "mode": MODE, "worktree": str(top),
            "implementation_sha": commit, "require_clean": True,
            "configuration_sha256": effective_configuration_hash(root, binding),
            "runtime_fingerprint": runtime_fingerprint(root), "production_automation": automation,
            "scheduler_paused": True, "browser_runtime": binding}


def validate_manifest(root, manifest, *, allowed_run=None):
    try:
        root, path = Path(root).resolve(), Path(manifest)
        _require(path.is_absolute() and not path.is_symlink() and not path.resolve().is_relative_to(root)
                 and not path.resolve().is_relative_to(authoritative_automation_file().parent.parent),
                 "ISOLATED_MANIFEST_PATH_INVALID", "Manifest must be external to source and automation discovery")
        value = json.loads(path.read_text(encoding="utf-8"))
        _require(isinstance(value, dict) and set(value) == _FIELDS and type(value["schema_version"]) is int
                 and value["schema_version"] == 1 and value["mode"] == MODE
                 and value["require_clean"] is True and value["scheduler_paused"] is True,
                 "ISOLATED_MANIFEST_INVALID", "Explicit isolated mode, clean and paused fields are required")
        _require(value["worktree"] == str(git_paths(root)[0]) and git_paths(root)[0] == root
                 and is_linked_worktree(root), "ISOLATED_PATH_MISMATCH", "Canonical worktree differs")
        _require(isinstance(value["implementation_sha"], str)
                 and re.fullmatch(r"[0-9a-f]{40}", value["implementation_sha"]),
                 "ISOLATED_SHA_INVALID", "Exact SHA required")
        _require(source_revision(root) == value["implementation_sha"], "ISOLATED_SHA_MISMATCH", "HEAD differs")
        _clean(root, allowed_run)
        binding = value["browser_runtime"]
        _require(isinstance(binding, dict) and set(binding) == {"python_executable", "sha256", "enabled"}
                 and binding["enabled"] is True, "ISOLATED_RUNTIME_INVALID", "Explicit browser binding required")
        runtime = Path(binding["python_executable"])
        _require(runtime.is_absolute() and str(runtime.resolve()) == binding["python_executable"]
                 and not runtime.is_symlink() and sha256_file(runtime) == binding["sha256"],
                 "ISOLATED_RUNTIME_MISMATCH", "Browser executable changed")
        automation, _ = _automation(root, value["production_automation"]["file"], load_local_config(root))
        _require(automation == value["production_automation"], "ISOLATED_AUTOMATION_MISMATCH", "Production automation changed")
        _require(effective_configuration_hash(root, binding) == value["configuration_sha256"],
                 "ISOLATED_CONFIGURATION_MISMATCH", "Effective configuration changed")
        _require(runtime_fingerprint(root) == value["runtime_fingerprint"],
                 "ISOLATED_FINGERPRINT_MISMATCH", "Executable runtime changed")
        return value
    except IsolatedAcceptanceError:
        raise
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        raise IsolatedAcceptanceError("ISOLATED_MANIFEST_INVALID", str(exc)) from exc


def current_identity(root):
    active = _ACTIVE.get()
    if active is None:
        return None
    _require(Path(root).resolve() == Path(active["identity"]["worktree"]),
             "ISOLATED_PATH_MISMATCH", "Isolated identity cannot be used by another worktree")
    return deepcopy(active["identity"])


def evidence_directory(root):
    identity = current_identity(root)
    _require(identity is not None, "ISOLATED_IDENTITY_REQUIRED", "No isolated context")
    return git_paths(root)[1] / "dragon" / "isolated-acceptance" / canonical_hash(identity)


def revalidate_active(root):
    from dragon.acceptance_window import revalidate_window
    revalidate_window(root)
    active = _ACTIVE.get()
    if active is not None:
        value = validate_manifest(root, active["manifest"], allowed_run=active["allowed_run"])
        _require(value == active["identity"], "ISOLATED_MANIFEST_CHANGED", "Authorization changed during execution")
        for reference in active.get("evidence", {}).values():
            _require(sha256_file(Path(reference["path"])) == reference["sha256"],
                     "ISOLATED_EVIDENCE_CHANGED", "A bound readiness receipt or proof changed during execution")
        browser = active.get("evidence", {}).get("dynamic_browser")
        if browser:
            receipt = json.loads(Path(browser["path"]).read_text(encoding="utf-8"))
            directory = Path(browser["path"]).parent.resolve()
            for name, digest in receipt["proof_artifacts"].items():
                path = (directory / name).resolve()
                _require(path.is_relative_to(directory) and sha256_file(path) == digest,
                         "ISOLATED_EVIDENCE_CHANGED", "Native browser proof bytes changed")
            for name, digest in receipt["runtime_files"].items():
                _require(sha256_file(Path(name)) == digest, "ISOLATED_EVIDENCE_CHANGED", "Browser dependency bytes changed")
        proof = active.get("evidence", {}).get("durability_proof")
        if proof:
            from dragon.archive import verify_acceptance_bundle
            verify_acceptance_bundle(Path(proof["bundle"]))
            _require(sha256_file(Path(proof["bundle"]) / "manifest.json") == proof["manifest_sha256"],
                     "ISOLATED_EVIDENCE_CHANGED", "Durability bundle identity changed")


@contextmanager
def isolated_context(root, manifest, *, allowed_run=None, evidence=None):
    identity = validate_manifest(root, manifest)
    references = {key: value for key, value in (evidence or {}).items()
                  if key in {"manifest", "dynamic_browser", "durability_proof"}}
    token = _ACTIVE.set({"identity": identity, "manifest": Path(manifest), "allowed_run": allowed_run,
                         "evidence": references})
    try:
        yield identity
    finally:
        _ACTIVE.reset(token)


def audit_isolated_readiness(root, manifest):
    """Offline readiness: existing trial gates plus native browser and archive proofs."""
    from dragon.live_readiness import audit_final_live_readiness, READY, NOT_READY
    from dragon.dynamic_browser import dynamic_extractor_from_config, local_browser_directory
    from dragon.archive import acceptance_archive_root, validate_durability_proof
    with isolated_context(root, manifest) as identity:
        result = audit_final_live_readiness(root, automation=None, isolated_manifest=manifest)
        from dragon.research_acceptance import validate_acceptance_branch, ResearchAcceptanceError
        try:
            validate_acceptance_branch(Path(root).resolve())
            result["pre_live_checks"]["acceptance_branch"] = "PASS"
        except ResearchAcceptanceError as exc:
            result["pre_live_checks"]["acceptance_branch"] = "FAIL"
            result["issues"].append(exc.code)
        references = {"manifest": {"path": str(manifest), "sha256": sha256_file(Path(manifest))},
                      "identity_sha256": canonical_hash(identity), "identity": identity}
        try:
            backend = dynamic_extractor_from_config(root)
            _require(backend is not None and backend.readiness()["state"] == "DYNAMIC_ADAPTER_READY",
                     "ISOLATED_BROWSER_NOT_READY", "Native browser qualification required")
            receipt = local_browser_directory(root) / "readiness.json"
            references["dynamic_browser"] = {"path": str(receipt), "sha256": sha256_file(receipt)}
        except (ValueError, OSError) as exc:
            result["issues"].append(getattr(exc, "code", "ISOLATED_BROWSER_NOT_READY"))
        # DiscoveryError is a RuntimeError, kept separate from authorization errors.
        except RuntimeError as exc:
            result["issues"].append(getattr(exc, "code", "ISOLATED_BROWSER_NOT_READY"))
        try:
            references["durability_proof"] = validate_durability_proof(root, acceptance_archive_root(root))
        except (ValueError, OSError, RuntimeError) as exc:
            result["issues"].append(getattr(exc, "code", "ISOLATED_DURABILITY_NOT_READY"))
        if result["issues"] and result["status"] == READY:
            result["status"] = NOT_READY
        result["allows_new_trial"] = result["status"] == READY
        result["evidence"]["isolated_acceptance"] = references
        return result


def audit_live_isolated_readiness(root, manifest):
    """Add required local discovery-service health to the live eligibility boundary."""
    from dragon.live_readiness import READY, NOT_READY

    result = audit_isolated_readiness(root, manifest)
    if not result["allows_new_trial"]:
        result["pre_live_checks"]["local_search_backend"] = "NOT_CHECKED_BASE_READINESS_BLOCKED"
        result["local_search_backend"] = {
            "status": "NOT_CHECKED",
            "code": "BASE_READINESS_BLOCKED",
        }
        return result

    from dragon.local_search_readiness import check_local_searxng_readiness

    check = check_local_searxng_readiness(root)
    result["pre_live_checks"]["local_search_backend"] = check["status"]
    result["local_search_backend"] = check
    if check["status"] != "PASS":
        result["issues"] = sorted(set(result["issues"] + [check.get("code") or "LOCAL_SEARXNG_UNAVAILABLE"]))
        result["status"] = NOT_READY
        result["allows_new_trial"] = False
    elif result["status"] == NOT_READY:
        result["allows_new_trial"] = False
    else:
        result["status"] = READY
        result["allows_new_trial"] = True
    return result
