"""Offline parent/child dispatch boundaries; no native executable is launched."""
from contextlib import nullcontext
from pathlib import Path
import socket
import subprocess
import sys

import pytest

from dragon.acquisition_accounting import AcquisitionLedger, acquisition_scope
from dragon.providers import LocalCommandEditorialProvider, ProviderError
from scripts import codex_editorial_provider as adapter


DATE = "2099-01-02"
COMMAND = (sys.executable, str(Path(adapter.__file__)))
BLOCKED = "HOST_CONTROLLED_TOOL_SUPPRESSION_UNVERIFIED"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("offline dispatch regression attempted network")
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    for name in ("PREPARED_REQUEST_PATH", "PREPARED_REQUEST_SHA256", "CAPTURE_DIRECTORY"):
        monkeypatch.delenv("DRAGON_CODEX_" + name, raising=False)
    monkeypatch.setenv("DRAGON_CODEX_MODEL", "gpt-6.1-terra")
    monkeypatch.setenv("DRAGON_CODEX_REASONING_EFFORT", "medium")
    monkeypatch.setenv("DRAGON_CODEX_SERVICE_TIER", "standard")
    monkeypatch.setenv("DRAGON_CODEX_RESEARCH_MODE", "DEFAULT")


def book(tmp_path):
    return AcquisitionLedger(tmp_path / "accounting.sqlite3", searches=1, fetches=1,
                             response_bytes=20, total_bytes=20)


def recording_parent(monkeypatch):
    calls = []
    def record(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, "{}", "")
    monkeypatch.setattr("dragon.providers.run_provider_process", record)
    return calls


def test_cached_research_is_blocked_at_parent_before_any_process(tmp_path, monkeypatch):
    provider = LocalCommandEditorialProvider(COMMAND, capture_directory=tmp_path / "capture")
    prepared = provider.prepare_research_request(DATE)
    assert prepared["status"] == "PASS"
    cached = tmp_path / "capture/research.prepared-request.json"
    original = cached.read_bytes()
    calls = recording_parent(monkeypatch)
    with acquisition_scope(book(tmp_path)):
        with pytest.raises(ProviderError) as error:
            provider.research(DATE)
    # Primary assertion detects the confirmed outer Python dispatch even though
    # that mock returns an invalid model packet. No child ledger is assumed.
    assert calls == []
    assert error.value.code == "BLOCKED_PRE_PROVIDER"
    assert BLOCKED in str(error.value)
    assert cached.read_bytes() == original


@pytest.mark.parametrize("restriction", ["ledger", "host_mode"])
@pytest.mark.parametrize("operation", ["research", "articles", "healthcheck", "schema-preflight"])
def test_all_native_parent_operations_recheck_capability(tmp_path, monkeypatch, restriction, operation):
    provider = LocalCommandEditorialProvider(COMMAND, capture_directory=tmp_path / "capture")
    payload = provider.research_payload(DATE)
    if operation == "research":
        provider.prepare_research_request(DATE)
    calls = recording_parent(monkeypatch)
    if restriction == "host_mode":
        monkeypatch.setenv("DRAGON_CODEX_RESEARCH_MODE", "HOST_CONTROLLED")
    scope = acquisition_scope(book(tmp_path)) if restriction == "ledger" else nullcontext()
    with scope, pytest.raises(ProviderError, match=BLOCKED) as error:
        provider._invoke(operation, payload)
    assert error.value.code == "BLOCKED_PRE_PROVIDER"
    assert calls == []


def test_fresh_research_still_blocks_without_dispatch(tmp_path, monkeypatch):
    calls = recording_parent(monkeypatch)
    provider = LocalCommandEditorialProvider(COMMAND, capture_directory=tmp_path / "capture")
    with acquisition_scope(book(tmp_path)), pytest.raises((RuntimeError, ProviderError), match=BLOCKED):
        provider.research(DATE)
    assert calls == []


def test_cached_preparation_rechecks_before_one_shot_counter(tmp_path, monkeypatch):
    from dragon.provider_research_acceptance import OneShotProviderResearch
    provider = LocalCommandEditorialProvider(COMMAND, capture_directory=tmp_path / "capture")
    provider.prepare_research_request(DATE)
    calls = recording_parent(monkeypatch)
    wrapper = OneShotProviderResearch(provider, tmp_path / "capture", "OFFLINE-CACHED-GUARD", "UTC")
    with acquisition_scope(book(tmp_path)), pytest.raises(ProviderError, match=BLOCKED):
        wrapper.research(DATE)
    assert wrapper.calls == 0
    assert calls == []


def test_restriction_entered_during_cached_preparation_blocks_at_dispatch(tmp_path, monkeypatch):
    provider = LocalCommandEditorialProvider(COMMAND, capture_directory=tmp_path / "capture")
    provider.prepare_research_request(DATE)
    calls = recording_parent(monkeypatch)
    scope = acquisition_scope(book(tmp_path))
    entered = False
    original = LocalCommandEditorialProvider._prepare_codex_research_payload
    def prepare(self, payload):
        nonlocal entered
        value = original(self, payload)
        scope.__enter__()
        entered = True
        return value
    monkeypatch.setattr(LocalCommandEditorialProvider, "_prepare_codex_research_payload", prepare)
    try:
        with pytest.raises(ProviderError, match=BLOCKED):
            provider.research(DATE)
        assert calls == []
    finally:
        if entered:
            scope.__exit__(None, None, None)


@pytest.mark.parametrize("operation", ["research", "articles", "healthcheck", "schema-preflight"])
def test_default_parent_outside_scope_retains_one_dispatch(tmp_path, monkeypatch, operation):
    provider = LocalCommandEditorialProvider(COMMAND, capture_directory=tmp_path / "capture")
    payload = provider.research_payload(DATE)
    if operation == "research":
        provider.prepare_research_request(DATE)
    calls = recording_parent(monkeypatch)
    assert provider._invoke(operation, payload) == {}
    assert len(calls) == 1


@pytest.mark.parametrize("operation", ["research", "articles"])
def test_direct_native_client_cached_request_still_blocks(tmp_path, operation):
    payload = LocalCommandEditorialProvider(COMMAND).research_payload(DATE)
    # Both client entry paths must refuse before inspecting a supplied request
    # or calling a runner; article payload generation is unnecessary to test it.
    prepared = adapter.prepare_codex_request("research", payload)
    calls = []
    with acquisition_scope(book(tmp_path)), pytest.raises(RuntimeError, match=BLOCKED):
        adapter._run_codex(operation, payload, binary="never-executed", prepared=prepared,
            runner=lambda *args, **kwargs: calls.append(args))
    assert calls == []


def test_direct_native_probe_still_blocks(tmp_path):
    calls = []
    with acquisition_scope(book(tmp_path)), pytest.raises(RuntimeError, match=BLOCKED):
        adapter._probe("never-executed", runner=lambda *args, **kwargs: calls.append(args))
    assert calls == []
