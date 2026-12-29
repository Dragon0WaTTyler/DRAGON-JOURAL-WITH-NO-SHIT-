"""Offline owner-window, replay, clock and contained-process regressions."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
from contextlib import nullcontext
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from dragon import acceptance_window as window
from dragon.isolated_acceptance import IsolatedAcceptanceError
from dragon.state import sha256_file

NOW = datetime.fromisoformat("2026-10-20T19:00:00+00:00")


@pytest.fixture
def authorized(tmp_path, monkeypatch):
    root = tmp_path / "source"
    root.mkdir()
    manifest = tmp_path / "manifest.json"
    manifest.write_text('{"implementation_sha":"new-qualified-sha"}', encoding="utf-8")
    identity = {"implementation_sha": "new-qualified-sha"}
    monkeypatch.setattr(window, "validate_manifest", lambda *_: identity)
    monkeypatch.setattr(window, "git_paths", lambda *_: (root, tmp_path / "git", tmp_path / "common"))
    monkeypatch.setattr(window, "utc_now", lambda: NOW)
    receipt = tmp_path / "browser-readiness.json"
    receipt.write_text(json.dumps({"verified_at": NOW.isoformat()}), encoding="utf-8")
    monkeypatch.setattr("dragon.research_acceptance.validate_acceptance_checkout", lambda *_: "codex/test")
    monkeypatch.setattr("dragon.research_acceptance.validate_acceptance_research_config", lambda *_: {})
    monkeypatch.setattr(window, "validate_provider_environment", lambda *_: None)
    monkeypatch.setattr("dragon.isolated_acceptance.audit_live_isolated_readiness", lambda *_: {
        "allows_new_trial": True, "issues": [],
        "evidence": {"isolated_acceptance": {"dynamic_browser": {"path": str(receipt)}}},
    })
    monkeypatch.setattr("dragon.isolated_acceptance.isolated_context", lambda *_: nullcontext())
    path = tmp_path / "attempt.json"
    value = window.prepare_authorization(root, manifest, path, starts_at=NOW.isoformat(),
        expires_at=(NOW + timedelta(minutes=30)).isoformat(), owner_authorized=True)
    return root, manifest, path, value


def test_checkout_failure_does_not_consume_authorization(authorized, monkeypatch):
    from dragon.research_acceptance import ResearchAcceptanceError
    root, _, _, value = authorized
    def reject(*_):
        raise ResearchAcceptanceError("ACCEPTANCE_BRANCH_UNAUTHORIZED", "detached")
    monkeypatch.setattr("dragon.research_acceptance.validate_acceptance_checkout", reject)
    with pytest.raises(ResearchAcceptanceError) as caught:
        supervise(authorized)
    assert caught.value.code == "ACCEPTANCE_BRANCH_UNAUTHORIZED"
    assert not window.attempt_directory(root, value).exists()


def test_readiness_failure_does_not_consume_authorization(authorized, monkeypatch):
    root, _, _, value = authorized
    monkeypatch.setattr("dragon.isolated_acceptance.audit_live_isolated_readiness", lambda *_: {
        "allows_new_trial": False, "issues": ["LOCAL_SEARXNG_UNAVAILABLE"]})
    with pytest.raises(IsolatedAcceptanceError) as caught:
        supervise(authorized)
    assert caught.value.code == "ISOLATED_READINESS_BLOCKED"
    assert not window.attempt_directory(root, value).exists()


def test_provider_configuration_failure_does_not_consume_authorization(authorized, monkeypatch):
    root, _, _, value = authorized
    def reject(*_):
        raise IsolatedAcceptanceError("AI_PROVIDER_UNCONFIGURED", "missing executable")
    monkeypatch.setattr(window, "validate_provider_environment", reject)
    with pytest.raises(IsolatedAcceptanceError) as caught:
        supervise(authorized)
    assert caught.value.code == "AI_PROVIDER_UNCONFIGURED"
    assert not window.attempt_directory(root, value).exists()


@pytest.mark.parametrize("branch,changes,expected", [
    ("", [], "ACCEPTANCE_BRANCH_UNAUTHORIZED"),
    ("main", [], "ACCEPTANCE_BRANCH_UNAUTHORIZED"),
    ("codex/test", ["?? unrelated.txt"], "ACCEPTANCE_WORKTREE_DIRTY"),
    ("codex/test", [], None),
])
def test_checkout_gate_uses_execution_rules(tmp_path, monkeypatch, branch, changes, expected):
    from dragon import research_acceptance as research
    monkeypatch.setattr(research, "_git_output", lambda *_: branch)
    monkeypatch.setattr(research, "_acceptance_workspace_changes", lambda *_: changes)
    if expected:
        with pytest.raises(research.ResearchAcceptanceError) as caught:
            research.validate_acceptance_checkout(tmp_path, "2026-10-20", "run")
        assert caught.value.code == expected
    else:
        assert research.validate_acceptance_checkout(tmp_path, "2026-10-20", "run") == branch


def supervise(authorized, **changes):
    root, manifest, path, value = authorized
    return window.supervise_attempt(root, manifest, path,
        **{"edition_date": value["edition_date"], "provider_authorized": True, **changes})


def test_evening_owner_window_and_separate_authorization(authorized, monkeypatch):
    root, manifest, path, value = authorized
    assert window.load_authorization(root, manifest, path) == value
    assert window.aware(value["starts_at"]).astimezone(ZoneInfo("Africa/Casablanca")).hour > 10
    with pytest.raises(IsolatedAcceptanceError) as caught:
        supervise(authorized, provider_authorized=False)
    assert caught.value.code == "PROVIDER_RESEARCH_AUTHORIZATION_REQUIRED"
    assert not window.attempt_directory(root, value).exists()


def test_owner_authorization_is_required_and_exclusive(authorized):
    root, manifest, path, _ = authorized
    with pytest.raises(IsolatedAcceptanceError) as caught:
        window.prepare_authorization(root, manifest, path, starts_at=NOW.isoformat(),
            expires_at=(NOW + timedelta(minutes=30)).isoformat(), owner_authorized=False)
    assert caught.value.code == "OWNER_ACCEPTANCE_AUTHORIZATION_REQUIRED"
    with pytest.raises(FileExistsError):
        window.prepare_authorization(root, manifest, path, starts_at=NOW.isoformat(),
            expires_at=(NOW + timedelta(minutes=30)).isoformat(), owner_authorized=True)


@pytest.mark.parametrize("change,code", [
    ({"starts_at": "2026-10-20T19:00:00"}, "ACCEPTANCE_WINDOW_TIMESTAMP_INVALID"),
    ({"starts_at": "2026-10-20T19:01:00Z"}, "ACCEPTANCE_WINDOW_NOT_STARTED"),
    ({"expires_at": "2026-10-20T19:00:00Z", "starts_at": "2026-10-20T18:30:00Z", "issued_at": "2026-10-20T18:30:00Z"}, "ACCEPTANCE_AUTHORIZATION_EXPIRED"),
    ({"expires_at": "2026-10-20T20:00:01Z"}, "ACCEPTANCE_WINDOW_INVALID"),
    ({"expires_at": "2026-10-20T19:05:00Z"}, "ACCEPTANCE_WINDOW_INVALID"),
    ({"timezone": "UTC"}, "ACCEPTANCE_TIMEZONE_INVALID"),
    ({"edition_date": "2026-10-19"}, "ACCEPTANCE_WINDOW_DATE_INVALID"),
    ({"provider_timeout_seconds": True}, "ACCEPTANCE_PROVIDER_BOUND_INVALID"),
    ({"provider_call_limit": 2}, "ACCEPTANCE_AUTHORIZATION_INVALID"),
    ({"attempt_limit": 2}, "ACCEPTANCE_AUTHORIZATION_INVALID"),
    ({"identity_sha256": "old"}, "ACCEPTANCE_AUTHORIZATION_IDENTITY_MISMATCH"),
    ({"manifest_sha256": "old"}, "ACCEPTANCE_AUTHORIZATION_IDENTITY_MISMATCH"),
    ({"run_id": "different-attempt"}, "ACCEPTANCE_ATTEMPT_INVALID"),
])
def test_fail_closed_before_process_or_provider(authorized, monkeypatch, change, code):
    root, manifest, path, value = authorized
    path.write_text(json.dumps({**value, **change}), encoding="utf-8")
    monkeypatch.setattr("dragon.provider_process.run_provider_process", lambda *a, **k: pytest.fail("no execution permitted"))
    with pytest.raises(IsolatedAcceptanceError) as caught:
        supervise(authorized)
    assert caught.value.code == code
    assert not window.attempt_directory(root, value).exists()


def test_late_start_insufficient_remaining_time(authorized, monkeypatch):
    monkeypatch.setattr(window, "utc_now", lambda: NOW + timedelta(minutes=20))
    with pytest.raises(IsolatedAcceptanceError) as caught:
        supervise(authorized)
    assert caught.value.code == "ACCEPTANCE_WINDOW_TOO_SHORT"


@pytest.mark.parametrize("new_id", [False, True])
def test_valid_authorization_cannot_be_edited_into_new_consent(authorized, new_id):
    root, manifest, path, value = authorized
    if new_id:
        value = {**value, "attempt_id": "a" * 32, "run_id": "on-demand-" + "a" * 32}
    else:
        value = {**value, "expires_at": (NOW + timedelta(minutes=45)).isoformat()}
    path.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(IsolatedAcceptanceError) as caught:
        window.load_authorization(root, manifest, path)
    assert caught.value.code == ("ACCEPTANCE_AUTHORIZATION_INVALID" if new_id else "ACCEPTANCE_AUTHORIZATION_CHANGED")


@pytest.mark.parametrize("status", [0, 1, "crash"])
def test_supervisor_consumes_once_even_on_failure_and_copy(authorized, monkeypatch, status):
    root, manifest, path, value = authorized
    calls = []
    def process(command, **kwargs):
        calls.append((command, kwargs))
        assert kwargs["timeout"] < 1800
        assert kwargs["expires_at"] == NOW + timedelta(minutes=30)
        assert "--authorize-provider-research" in command
        assert "--attempt-authorization" in command
        if status == "crash":
            raise OSError("fixture start failed")
        return subprocess.CompletedProcess(command, status, stdout='{"status":"BLOCKED"}\n')
    monkeypatch.setattr("dragon.provider_process.run_provider_process", process)
    if status == "crash":
        with pytest.raises(OSError):
            supervise(authorized)
    else:
        assert supervise(authorized).returncode == status
    copied = path.with_name("copied-authorization.json")
    copied.write_bytes(path.read_bytes())
    with pytest.raises(IsolatedAcceptanceError) as caught:
        window.supervise_attempt(root, manifest, copied, edition_date=value["edition_date"], provider_authorized=True)
    assert caught.value.code == "ACCEPTANCE_AUTHORIZATION_REUSED"
    assert len(calls) == 1
    record = json.loads((window.attempt_directory(root, value) / "outcome.json").read_text())
    assert record["retry_allowed"] is False and record["production_sla_acceptance"] is False


def enter_worker(authorized, monkeypatch, run):
    def process(command, **kwargs):
        monkeypatch.setenv(window.TOKEN_ENV, kwargs["env"][window.TOKEN_ENV])
        monkeypatch.setenv(window.DEADLINE_ENV, kwargs["env"][window.DEADLINE_ENV])
        root, manifest, path, _ = authorized
        with window.worker_window(root, manifest, path):
            run()
        return subprocess.CompletedProcess(command, 0, stdout="")
    monkeypatch.setattr("dragon.provider_process.run_provider_process", process)
    return supervise(authorized)


def test_worker_replay_and_authorization_mutation(authorized, monkeypatch):
    root, manifest, path, _ = authorized
    def run():
        original = path.read_bytes()
        window.revalidate_window(root, before_provider=True)
        with pytest.raises(IsolatedAcceptanceError) as caught:
            with window.worker_window(root, manifest, path):
                pytest.fail("second worker")
        assert caught.value.code == "ACCEPTANCE_AUTHORIZATION_REUSED"
        path.write_text(path.read_text() + " ", encoding="utf-8")
        with pytest.raises(IsolatedAcceptanceError) as changed:
            window.revalidate_window(root)
        assert changed.value.code == "ACCEPTANCE_AUTHORIZATION_CHANGED"
        # Restore bytes solely so the outer test context can verify its exit.
        path.write_bytes(original)
    enter_worker(authorized, monkeypatch, run)
    assert window.active_window(root) is None


def test_worker_monotonic_expiry_survives_wall_clock_rollback(authorized, monkeypatch):
    root, _, _, _ = authorized
    def run():
        active = window._ACTIVE.get()
        active["deadline"] = time.monotonic() - 1
        monkeypatch.setattr(window, "utc_now", lambda: NOW - timedelta(minutes=1))
        with pytest.raises(IsolatedAcceptanceError) as caught:
            window.revalidate_window(root)
        assert caught.value.code == "ACCEPTANCE_WINDOW_EXHAUSTED"
    with pytest.raises(IsolatedAcceptanceError, match="insufficient"):
        enter_worker(authorized, monkeypatch, run)


@pytest.mark.parametrize("hours", [23, 24, 25])
def test_browser_receipt_must_cover_entire_window(authorized, hours):
    _, _, _, value = authorized
    receipt = {"verified_at": (NOW - timedelta(hours=hours)).isoformat()}
    if hours == 23:
        window.validate_browser_period(receipt, value)
    else:
        with pytest.raises(IsolatedAcceptanceError) as caught:
            window.validate_browser_period(receipt, value)
        assert caught.value.code == "ACCEPTANCE_BROWSER_WINDOW_TOO_SHORT"
    with pytest.raises(IsolatedAcceptanceError):
        window.validate_browser_period({"verified_at": (NOW - timedelta(hours=23, minutes=45)).isoformat()}, value)


def test_casablanca_seasonal_offsets_and_no_midnight_crossing(authorized):
    assert window.aware("2026-03-01T20:00:00+00:00").astimezone(ZoneInfo("Africa/Casablanca")).hour == 20
    assert window.aware("2026-10-20T20:00:00+01:00") == NOW
    local_start = datetime(2026, 10, 20, 23, 45, tzinfo=ZoneInfo("Africa/Casablanca"))
    value = {**authorized[3], "starts_at": local_start.isoformat(),
             "expires_at": (local_start + timedelta(minutes=30)).isoformat()}
    with pytest.raises(IsolatedAcceptanceError) as caught:
        window._validate(value, now=NOW, permit_future=True)
    assert caught.value.code == "ACCEPTANCE_WINDOW_DATE_INVALID"


def test_hard_expiration_contains_actual_offline_process_tree(tmp_path):
    from dragon.provider_process import ProviderProcessTimeout, run_provider_process
    # No network/provider. A hung Python child must be killed inside its hard window.
    expires = datetime.now(timezone.utc) + timedelta(seconds=5.3)
    started = time.monotonic()
    with pytest.raises(ProviderProcessTimeout) as caught:
        run_provider_process([sys.executable, "-c", "import time; time.sleep(60)"],
            timeout=60, expires_at=expires, diagnostic_directory=tmp_path)
    assert time.monotonic() - started < 5.3
    assert caught.value.diagnostics["tree_terminated"] is True
    assert caught.value.diagnostics["drain_complete"] is True


def test_expired_absolute_window_never_starts_process(tmp_path, monkeypatch):
    from dragon.provider_process import run_provider_process
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("expired window cannot start a process"))
    with pytest.raises(ValueError, match="expired before process start"):
        run_provider_process([sys.executable, "-c", "print('forbidden')"], timeout=60,
            expires_at=datetime.now(timezone.utc) - timedelta(seconds=1), diagnostic_directory=tmp_path)


def test_posix_reaps_leader_but_checks_surviving_group(monkeypatch):
    from dragon import provider_process
    from types import SimpleNamespace

    polls = []
    tree = provider_process._PosixTree()
    tree.start(SimpleNamespace(pid=42, poll=lambda: polls.append(True)))

    def probe(pid, sig):
        assert (pid, sig) == (42, 0) and polls
        if len(polls) > 1:
            raise ProcessLookupError

    monkeypatch.setattr(provider_process.os, "killpg", probe, raising=False)
    assert not tree.empty()
    assert tree.empty()
