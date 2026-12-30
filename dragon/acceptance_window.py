"""Single-use owner windows for the existing isolated research pipeline.

The local owner is the trust boundary, as for the identity manifest. This is
explicit disk-bound consent, not remote authentication or scheduler authority.
Whole-process containment reuses the existing provider lifecycle implementation.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import sys
import time
from uuid import uuid4
from zoneinfo import ZoneInfo

from dragon.browser_protocol import canonical_hash
from dragon.isolated_acceptance import (
    IsolatedAcceptanceError, authoritative_automation_file, git_paths, validate_manifest,
)
from dragon.state import atomic_write_json, sha256_file

MODE = "ON_DEMAND_ISOLATED_RESEARCH_ACCEPTANCE"
MAX_WINDOW_SECONDS = 3600
RESEARCH_RESERVE_SECONDS = 300
FINALIZATION_SECONDS = 15
TOKEN_ENV = "DRAGON_ACCEPTANCE_WORKER_TOKEN"
DEADLINE_ENV = "DRAGON_ACCEPTANCE_DEADLINE_MONOTONIC"
_ACTIVE = ContextVar("dragon_acceptance_window", default=None)
_FIELDS = {"schema_version", "mode", "owner_authorized", "attempt_id", "run_id",
           "edition_date", "timezone", "starts_at", "expires_at", "issued_at",
           "identity_sha256", "manifest_sha256", "provider_timeout_seconds",
           "attempt_limit", "provider_call_limit"}


def _require(condition, code, detail):
    if not condition:
        raise IsolatedAcceptanceError(code, detail)


def utc_now():
    return datetime.now(timezone.utc)


def aware(value):
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("offset required")
        return parsed.astimezone(timezone.utc)
    except (ValueError, TypeError) as exc:
        raise IsolatedAcceptanceError("ACCEPTANCE_WINDOW_TIMESTAMP_INVALID", "Use ISO timestamps with an explicit UTC offset") from exc


def _external(root, path):
    path = Path(path)
    _require(path.is_absolute() and not path.is_symlink()
             and not path.resolve().is_relative_to(root)
             and not path.resolve().is_relative_to(authoritative_automation_file().parent.parent),
             "ACCEPTANCE_AUTHORIZATION_PATH_INVALID", "Authorization must be outside source and automation discovery")
    return path


def _validate(value, *, now, permit_future=False):
    _require(isinstance(value, dict) and set(value) == _FIELDS
             and type(value["schema_version"]) is int and value["schema_version"] == 1
             and value["mode"] == MODE and value["owner_authorized"] is True
             and type(value["attempt_limit"]) is int and value["attempt_limit"] == 1
             and type(value["provider_call_limit"]) is int and value["provider_call_limit"] == 1,
             "ACCEPTANCE_AUTHORIZATION_INVALID", "Explicit one-attempt owner authorization required")
    _require(isinstance(value["attempt_id"], str) and re.fullmatch(r"[0-9a-f]{32}", value["attempt_id"])
             and value["run_id"] == "on-demand-" + value["attempt_id"],
             "ACCEPTANCE_ATTEMPT_INVALID", "Exact attempt and run identity required")
    _require(value["timezone"] == "Africa/Casablanca", "ACCEPTANCE_TIMEZONE_INVALID", "Newspaper timezone must remain Africa/Casablanca")
    start, end, issued = (aware(value[key]) for key in ("starts_at", "expires_at", "issued_at"))
    provider_seconds = value["provider_timeout_seconds"]
    _require(type(provider_seconds) is int and 1 <= provider_seconds <= 1800,
             "ACCEPTANCE_PROVIDER_BOUND_INVALID", "Provider timeout must be 1 through 1800 seconds")
    minimum = provider_seconds + RESEARCH_RESERVE_SECONDS + FINALIZATION_SECONDS
    _require(minimum <= (end - start).total_seconds() <= MAX_WINDOW_SECONDS and issued <= now and issued < end,
             "ACCEPTANCE_WINDOW_INVALID", "Window must fit the provider, research and finalization reserves and be at most one hour")
    _require(start.astimezone(ZoneInfo(value["timezone"])).date().isoformat() == value["edition_date"]
             and end.astimezone(ZoneInfo(value["timezone"])).date().isoformat() == value["edition_date"],
             "ACCEPTANCE_WINDOW_DATE_INVALID", "Window must stay within its exact Casablanca edition date")
    _require(now < end, "ACCEPTANCE_AUTHORIZATION_EXPIRED", "Owner authorization has expired")
    _require(permit_future or now >= start, "ACCEPTANCE_WINDOW_NOT_STARTED", "Owner window has not started")
    return end


def prepare_authorization(root, manifest, path, *, starts_at, expires_at,
                          owner_authorized, provider_timeout_seconds=600):
    _require(owner_authorized is True, "OWNER_ACCEPTANCE_AUTHORIZATION_REQUIRED", "Explicit owner authorization for this attempt required")
    root = Path(root).resolve()
    identity = validate_manifest(root, manifest)
    now = utc_now()
    attempt = uuid4().hex
    value = {"schema_version": 1, "mode": MODE, "owner_authorized": True,
             "attempt_id": attempt, "run_id": "on-demand-" + attempt,
             "edition_date": aware(starts_at).astimezone(ZoneInfo("Africa/Casablanca")).date().isoformat(),
             "timezone": "Africa/Casablanca", "starts_at": aware(starts_at).isoformat(),
             "expires_at": aware(expires_at).isoformat(), "issued_at": now.isoformat(),
             "identity_sha256": canonical_hash(identity), "manifest_sha256": sha256_file(Path(manifest)),
             "provider_timeout_seconds": provider_timeout_seconds, "attempt_limit": 1, "provider_call_limit": 1}
    _validate(value, now=now, permit_future=True)
    path = _external(root, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation: a partial write is invalid, never usable authority.
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(value, indent=2) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    # Pin the exact consent bytes at issuance, before consumption. Editing a
    # valid window or minting a different ID from a copied file is not consent.
    approval = git_paths(root)[2] / "dragon" / "owner-approvals" / (attempt + ".json")
    approval.parent.mkdir(parents=True, exist_ok=True)
    with approval.open("x", encoding="utf-8") as stream:
        json.dump({"authorization_sha256": sha256_file(path)}, stream)
        stream.flush()
        os.fsync(stream.fileno())
    return value


def load_authorization(root, manifest, path):
    root = Path(root).resolve()
    try:
        value = json.loads(_external(root, path).read_text(encoding="utf-8"))
        _validate(value, now=utc_now())
        identity = validate_manifest(root, manifest)
        _require(value["identity_sha256"] == canonical_hash(identity)
                 and value["manifest_sha256"] == sha256_file(Path(manifest)),
                 "ACCEPTANCE_AUTHORIZATION_IDENTITY_MISMATCH", "Owner approval belongs to another implementation or manifest")
        approval = git_paths(root)[2] / "dragon" / "owner-approvals" / (value["attempt_id"] + ".json")
        issued = json.loads(approval.read_text(encoding="utf-8"))
        _require(issued == {"authorization_sha256": sha256_file(Path(path))},
                 "ACCEPTANCE_AUTHORIZATION_CHANGED", "Owner approval bytes differ from their issuance record")
        return value
    except (OSError, ValueError, KeyError, TypeError) as exc:
        if isinstance(exc, IsolatedAcceptanceError):
            raise
        raise IsolatedAcceptanceError("ACCEPTANCE_AUTHORIZATION_INVALID", str(exc)) from exc


def attempt_directory(root, value):
    # Shared Git storage prevents replay by copying an authorization elsewhere.
    return git_paths(root)[2] / "dragon" / "isolated-attempts" / value["attempt_id"]


def active_window(root):
    active = _ACTIVE.get()
    if active is None:
        return None
    _require(active["root"] == Path(root).resolve(), "ACCEPTANCE_AUTHORIZATION_IDENTITY_MISMATCH", "Window belongs to another checkout")
    return dict(active["value"])


def revalidate_window(root, *, before_provider=False):
    active = _ACTIVE.get()
    value = active_window(root)
    if value is None:
        return
    _require(sha256_file(active["path"]) == active["sha256"], "ACCEPTANCE_AUTHORIZATION_CHANGED", "Owner authorization changed during execution")
    remaining = min((aware(value["expires_at"]) - utc_now()).total_seconds(), active["deadline"] - time.monotonic())
    reserve = value["provider_timeout_seconds"] + RESEARCH_RESERVE_SECONDS if before_provider else 0
    _require(remaining > reserve, "ACCEPTANCE_WINDOW_EXHAUSTED", "Owner window has insufficient remaining execution time")


def validate_browser_period(receipt, value):
    verified = aware(receipt["verified_at"])
    now = utc_now()
    _require(verified <= now and aware(value["expires_at"]) < verified + timedelta(hours=24),
             "ACCEPTANCE_BROWSER_WINDOW_TOO_SHORT", "Browser qualification must remain fresh through the entire owner window")


def validate_provider_environment(root, value):
    """Resolve the configured command without invoking the provider."""
    from dragon.config import load_local_config
    from dragon.providers import editorial_provider_from_config, LocalCommandEditorialProvider
    provider = editorial_provider_from_config(load_local_config(root), require_proven=False)
    _require(isinstance(provider, LocalCommandEditorialProvider), "AI_PROVIDER_UNCONFIGURED",
             getattr(provider, "reason", "Configured local command provider unavailable"))
    _require(value["provider_timeout_seconds"] <= provider.timeout_seconds,
             "ACCEPTANCE_PROVIDER_BOUND_INVALID", "Owner timeout exceeds configured provider timeout")
    # Validate the deterministic baseline request without capture files or a provider call.
    # The final continuity payload is assembled later and is validated again at execution.
    from dragon.provider_targeting import build_research_targeting
    config = load_local_config(root)
    edition_date = value["edition_date"]
    continuity = {"edition_count": 0, "editions": [],
                  "research_targeting": build_research_targeting(edition_date, config["editorial_readiness"])}
    provider.prepare_research_request(edition_date, continuity)


@contextmanager
def worker_window(root, manifest, path):
    value = load_authorization(root, manifest, path)
    directory = attempt_directory(root, value)
    record = json.loads((directory / "consumed.json").read_text(encoding="utf-8"))
    token = os.environ.get(TOKEN_ENV, "")
    _require(token and hashlib.sha256(token.encode()).hexdigest() == record["worker_token_sha256"]
             and record["authorization_sha256"] == sha256_file(Path(path)) and record["authorization"] == value,
             "ACCEPTANCE_SUPERVISOR_REQUIRED", "Run the bounded manual entry point")
    deadline = float(os.environ.get(DEADLINE_ENV, "nan"))
    _require(math.isfinite(deadline) and 0 < deadline - time.monotonic()
             <= MAX_WINDOW_SECONDS, "ACCEPTANCE_SUPERVISOR_REQUIRED", "Contained execution deadline missing")
    try:
        (directory / "worker-started").mkdir()
    except FileExistsError as exc:
        raise IsolatedAcceptanceError("ACCEPTANCE_AUTHORIZATION_REUSED", "This attempt has already started") from exc
    handle = _ACTIVE.set({"root": Path(root).resolve(), "value": value, "path": Path(path),
                          "sha256": record["authorization_sha256"], "deadline": deadline})
    try:
        revalidate_window(root)
        yield value
        revalidate_window(root)
    finally:
        _ACTIVE.reset(handle)


def supervise_attempt(root, manifest, path, *, edition_date, provider_authorized):
    """Consume once, then contain the existing CLI and every descendant until expiry."""
    from dragon.provider_process import CLEANUP_SECONDS, run_provider_process
    _require(provider_authorized is True, "PROVIDER_RESEARCH_AUTHORIZATION_REQUIRED", "Separate provider authorization required")
    value = load_authorization(root, manifest, path)
    _require(value["edition_date"] == edition_date, "ACCEPTANCE_WINDOW_DATE_INVALID", "Edition date differs from owner approval")
    remaining = (aware(value["expires_at"]) - utc_now()).total_seconds() - FINALIZATION_SECONDS
    _require(remaining > value["provider_timeout_seconds"] + RESEARCH_RESERVE_SECONDS,
             "ACCEPTANCE_WINDOW_TOO_SHORT", "Insufficient time for provider, research and safe cleanup")
    # Run provider-free, non-search checks before reserving the single-use ID.
    # The worker repeats all gates after reservation to catch subsequent drift.
    from dragon.research_acceptance import validate_acceptance_checkout, validate_acceptance_research_config
    from dragon.isolated_acceptance import audit_live_isolated_readiness, isolated_context
    validate_acceptance_checkout(Path(root).resolve(), edition_date, value["run_id"])
    readiness = audit_live_isolated_readiness(root, manifest)
    _require(readiness["allows_new_trial"], "ISOLATED_READINESS_BLOCKED",
             ", ".join(readiness.get("issues", [])))
    with isolated_context(root, manifest):
        validate_acceptance_research_config(Path(root).resolve())
        validate_provider_environment(Path(root).resolve(), value)
    browser = readiness["evidence"]["isolated_acceptance"]["dynamic_browser"]
    validate_browser_period(json.loads(Path(browser["path"]).read_text(encoding="utf-8")), value)
    # Checks can take time; do not reserve after the window loses its reserve.
    remaining = (aware(value["expires_at"]) - utc_now()).total_seconds() - FINALIZATION_SECONDS
    _require(remaining > value["provider_timeout_seconds"] + RESEARCH_RESERVE_SECONDS,
             "ACCEPTANCE_WINDOW_TOO_SHORT", "Insufficient time for provider, research and safe cleanup")
    directory = attempt_directory(root, value)
    directory.parent.mkdir(parents=True, exist_ok=True)
    try:
        directory.mkdir()  # Atomic single-use reservation before any probe or provider call.
    except FileExistsError as exc:
        raise IsolatedAcceptanceError("ACCEPTANCE_AUTHORIZATION_REUSED", "Owner authorization is already consumed; no automatic retry") from exc
    token = secrets.token_hex(32)
    atomic_write_json(directory / "consumed.json", {"authorization": value,
        "authorization_sha256": sha256_file(Path(path)), "consumed_at": utc_now().isoformat(),
        "worker_token_sha256": hashlib.sha256(token.encode()).hexdigest(), "status": "CONSUMED_NO_RETRY"})
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    environment[TOKEN_ENV] = token
    environment[DEADLINE_ENV] = str(time.monotonic() + remaining)
    # The lifecycle's cleanup allowance is wholly inside the approved expiration.
    timeout = min(remaining, (aware(value["expires_at"]) - utc_now()).total_seconds() - CLEANUP_SECONDS - 2)
    try:
        result = run_provider_process([sys.executable, "-B", str(Path(root) / "dragon_provider_research_acceptance.py"),
            "--date", edition_date, "--isolated-manifest", str(manifest),
            "--attempt-authorization", str(path), "--authorize-provider-research"],
            timeout=timeout, cwd=root, env=environment, diagnostic_directory=directory,
            diagnostic_prefix="isolated-attempt", expires_at=aware(value["expires_at"]))
        atomic_write_json(directory / "outcome.json", {"mode": MODE, "returncode": result.returncode,
            "ended_at": utc_now().isoformat(), "production_sla_acceptance": False, "retry_allowed": False})
        return result
    except Exception as exc:
        atomic_write_json(directory / "outcome.json", {"mode": MODE, "status": "FAILED",
            "code": getattr(exc, "code", type(exc).__name__), "ended_at": utc_now().isoformat(),
            "production_sla_acceptance": False, "retry_allowed": False})
        raise
