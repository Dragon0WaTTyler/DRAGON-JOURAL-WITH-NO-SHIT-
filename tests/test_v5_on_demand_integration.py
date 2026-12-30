"""Real identity/browser/archive gates, synthetic providers and offline transports."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess

import pytest

from dragon import acceptance_window as window
from dragon.archive import acceptance_archive_root, prove_acceptance_archive
from dragon.config import load_local_config
from dragon.isolated_acceptance import isolated_context, IsolatedAcceptanceError
from dragon.provider_acceptance import OfflineReplayResearchAdapter
from dragon.provider_research_acceptance import (
    build_provider_research_acceptance_orchestrator, run_provider_research_acceptance,
)
from dragon.providers import ProviderError, editorial_provider_from_config, LocalCommandEditorialProvider
from dragon.research_acceptance import audit_acceptance_environment, ResearchAcceptanceError, FORBIDDEN_STAGES
from tests.test_v5_isolated_acceptance import isolated, synthetic_browser_receipt


@pytest.fixture
def attempt(isolated, monkeypatch):
    root, manifest, identity, automation = isolated
    now = datetime.now(timezone.utc).replace(hour=19, minute=0, second=0, microsecond=0)
    monkeypatch.setattr(window, "utc_now", lambda: now)
    import dragon.research_acceptance as environment
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz is not None else now.replace(tzinfo=None)
    monkeypatch.setattr(environment, "datetime", Clock)
    # Receipt creation and freshness evaluation share the owner-window clock.
    monkeypatch.setattr("tests.test_v5_isolated_acceptance.datetime", Clock)
    monkeypatch.setattr("dragon.dynamic_browser.datetime", Clock)
    with isolated_context(root, manifest):
        synthetic_browser_receipt(root)
        prove_acceptance_archive(root, acceptance_archive_root(root))
    path = manifest.with_name("owner-attempt.json")
    value = window.prepare_authorization(root, manifest, path, starts_at=now.isoformat(),
        expires_at=(now + timedelta(minutes=30)).isoformat(), owner_authorized=True)
    monkeypatch.setattr("dragon.local_search_readiness.check_local_searxng_readiness",
                        lambda *_: {"status": "PASS", "code": None})
    provider = editorial_provider_from_config(load_local_config(root), require_proven=False)
    def worker(command, **kwargs):
        monkeypatch.setenv(window.TOKEN_ENV, kwargs["env"][window.TOKEN_ENV])
        monkeypatch.setenv(window.DEADLINE_ENV, kwargs["env"][window.DEADLINE_ENV])
        result = run_provider_research_acceptance(root=root, edition_date=value["edition_date"],
            provider=provider, provider_authorized=True, require_durable_archive=True,
            isolated_manifest=manifest, attempt_authorization=path)
        return subprocess.CompletedProcess(command, 0, stdout=str(result))
    monkeypatch.setattr("dragon.provider_process.run_provider_process", worker)
    return root, manifest, path, value, automation


def execute(attempt):
    root, manifest, path, value, _ = attempt
    return window.supervise_attempt(root, manifest, path, edition_date=value["edition_date"], provider_authorized=True)


def test_evening_window_reaches_existing_pipeline_with_one_bounded_provider_call(attempt, monkeypatch):
    root, _, path, value, automation = attempt
    preserved = automation.read_bytes()
    original_config = {name: (root / name).read_bytes() for name in
        ("config/local-automation.yaml", "config/deep-research.yaml", "config/research-budget.yaml")}
    calls = []
    def fake_research(self, edition_date, continuity=None):
        calls.append(edition_date)
        self.capture_directory.mkdir(parents=True, exist_ok=True)
        packet = {"edition_date": edition_date, "sources": [], "sections": []}
        (self.capture_directory / "research.raw.json").write_text(json.dumps(packet), encoding="utf-8")
        assert self.timeout_seconds == 600
        return packet
    monkeypatch.setattr(LocalCommandEditorialProvider, "research", fake_research)
    gates = []
    def pre_provider(root, provider, *args):
        gates.append("real-search-gate-offline-fixture")
        return {"status": "PASS", "search_adapter": {"status": "PASS", "parsed_results": 1}, "provider_calls": 0}
    monkeypatch.setattr("dragon.provider_research_acceptance.audit_live_provider_gates", pre_provider)
    monkeypatch.setattr("dragon.research_acceptance.discovery_adapter_from_config", lambda *_: object())
    def pipeline(**kwargs):
        audit = audit_acceptance_environment(root, edition_date=value["edition_date"], run_id=value["run_id"],
            service_probe=lambda *_: {"status": "PASS"})
        assert audit["production_deadline_status"] == "PRODUCTION_DEADLINE_MISSED"
        assert audit["on_time_production_readiness"] == "NOT_APPLICABLE_ISOLATED_ACCEPTANCE"
        assert audit["mode"] == window.MODE
        orchestrator = build_provider_research_acceptance_orchestrator(root=root,
            edition_date=value["edition_date"], run_id=value["run_id"], provider=kwargs["provider"],
            provider_authorized=True, research_adapter=OfflineReplayResearchAdapter())
        assert not set(orchestrator.stage_names) & FORBIDDEN_STAGES
        assert orchestrator.recovery_engine is None  # No implicit retry policy.
        assert orchestrator.acceptance_mode == window.MODE
        orchestrator.provider_research.research(value["edition_date"])
        with pytest.raises(ProviderError) as caught:
            orchestrator.provider_research.research(value["edition_date"])
        assert caught.value.code == "PROVIDER_RESEARCH_CALL_LIMIT_EXCEEDED"
        assert kwargs["isolated_evidence"]["owner_authorization"]["window"] == value
        return "OFFLINE_BOUNDARY_VERIFIED"
    monkeypatch.setattr("dragon.provider_research_acceptance._run_provider_research_acceptance", pipeline)
    assert execute(attempt).stdout == "OFFLINE_BOUNDARY_VERIFIED"
    assert calls == [value["edition_date"]]
    assert len(gates) == 1
    assert automation.read_bytes() == preserved
    assert all((root / name).read_bytes() == data for name, data in original_config.items())
    assert not (root / "editions").exists()


@pytest.mark.parametrize("code", ["DOCKER_UNAVAILABLE", "LOCAL_SEARXNG_SERVICE_UNAVAILABLE"])
def test_service_outage_does_not_consume_attempt_or_call_provider(attempt, monkeypatch, code):
    root = attempt[0]
    monkeypatch.setattr("dragon.local_search_readiness.check_local_searxng_readiness",
                        lambda *_: {"status": "BLOCKED", "code": code})
    monkeypatch.setattr("dragon.provider_research_acceptance._run_provider_research_acceptance",
                        lambda **_: pytest.fail("blocked readiness must never execute"))
    with pytest.raises(IsolatedAcceptanceError) as caught:
        execute(attempt)
    assert caught.value.code == "ISOLATED_READINESS_BLOCKED"
    assert not (root / "daily-runs").exists()
    assert not window.attempt_directory(root, attempt[3]).exists()


def test_fresh_browser_receipt_with_insufficient_lifetime_blocks_attempt(attempt, monkeypatch):
    root, manifest, _, _, _ = attempt
    with isolated_context(root, manifest):
        from dragon.dynamic_browser import local_browser_directory
        from dragon.state import sha256_file
        directory = local_browser_directory(root)
        path = directory / "readiness.json"
        receipt = json.loads(path.read_text())
        receipt["verified_at"] = (window.utc_now() - timedelta(hours=23, minutes=45)).isoformat()
        path.write_text(json.dumps(receipt), encoding="utf-8")
        (directory / "readiness.sha256").write_text(sha256_file(path), encoding="ascii")
    monkeypatch.setattr("dragon.provider_research_acceptance._run_provider_research_acceptance",
                        lambda **_: pytest.fail("browser cannot cover owner window"))
    with pytest.raises(IsolatedAcceptanceError) as caught:
        execute(attempt)
    assert caught.value.code == "ACCEPTANCE_BROWSER_WINDOW_TOO_SHORT"
    assert not (root / "daily-runs").exists()
    assert not window.attempt_directory(root, attempt[3]).exists()


def test_failed_real_search_preflight_remains_blocking_inside_owner_window(attempt, monkeypatch):
    root, _, _, value, _ = attempt
    # Actual preflight code, mocked Docker and search transport. No provider backend.
    from dragon.provider_research_acceptance import audit_live_provider_gates
    import dragon.provider_research_acceptance as boundary
    original_run = boundary.subprocess.run
    def docker(command, **kwargs):
        if command[0] != "docker":
            return original_run(command, **kwargs)
        data = "fixture-container\n" if command[1] == "ps" else json.dumps([
            {"Id": "fixture-container", "Name": "/searxng", "State": {"Running": True}}])
        return subprocess.CompletedProcess(command, 0, stdout=data)
    monkeypatch.setattr(boundary.subprocess, "run", docker)
    monkeypatch.setattr(boundary, "searxng_search_adapter_from_config", lambda *_: type("EmptySearch", (), {
        "base_url": "http://127.0.0.1:8088", "execute": lambda *a: [{"result_type": "DEAD_END", "reason": "SEARCH_BACKEND_EMPTY"}]})())
    def pipeline(**kwargs):
        # Sufficient time and fully qualified identity do not waive real search.
        audit_live_provider_gates(root, kwargs["provider"])
        pytest.fail("failed real search cannot reach provider or research")
    monkeypatch.setattr(boundary, "_run_provider_research_acceptance", pipeline)
    monkeypatch.setattr(LocalCommandEditorialProvider, "healthcheck", lambda *_: pytest.fail("search failed first"))
    with pytest.raises(ResearchAcceptanceError) as caught:
        execute(attempt)
    assert caught.value.code == "BLOCKED_PRE_PROVIDER"
    assert "parsed no bounded real search result" in str(caught.value)
    assert not (root / "daily-runs").exists()
