"""Offline request and identity binding; no native generation."""
import json
from pathlib import Path
import subprocess

import pytest

from dragon.providers import LocalCommandEditorialProvider
from scripts.codex_editorial_provider import (
    _model_configuration, _run_codex, prepare_codex_request, validate_prepared_request,
)


@pytest.fixture(autouse=True)
def clean_options(monkeypatch):
    for name in ("MODEL", "REASONING_EFFORT", "SERVICE_TIER", "RESEARCH_MODE"):
        monkeypatch.delenv("DRAGON_CODEX_" + name, raising=False)


def payload():
    return LocalCommandEditorialProvider(("fixture",)).research_payload("2099-01-02")


def test_explicit_options_reach_single_offline_invocation(monkeypatch):
    monkeypatch.setenv("DRAGON_CODEX_MODEL", "gpt-6.1-terra")
    monkeypatch.setenv("DRAGON_CODEX_REASONING_EFFORT", "medium")
    monkeypatch.setenv("DRAGON_CODEX_SERVICE_TIER", "standard")
    calls = []
    def runner(command, **kwargs):
        calls.append(command)
        Path(command[command.index("--output-last-message") + 1]).write_text('{"fixture":true}', encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "", "")
    assert _run_codex("research", payload(), binary="offline-fixture", runner=runner) == {"fixture": True}
    assert len(calls) == 1
    command = calls[0]
    assert command[command.index("--model") + 1] == "gpt-6.1-terra"
    assert 'model_reasoning_effort="medium"' in command
    assert 'service_tier="default"' in command
    assert "--ignore-user-config" in command


@pytest.mark.parametrize("name,value", [("MODEL", "another-configurable-model"),
    ("REASONING_EFFORT", "medium"), ("SERVICE_TIER", "standard")])
def test_prepared_request_rejects_option_drift(monkeypatch, name, value):
    monkeypatch.setenv("DRAGON_CODEX_MODEL", "gpt-6-astra")
    request = prepare_codex_request("research", payload())
    monkeypatch.setenv("DRAGON_CODEX_" + name, value)
    with pytest.raises(RuntimeError, match="PROVIDER_SCHEMA_PREFLIGHT_FAILED"):
        validate_prepared_request(request, "research", payload())


@pytest.mark.parametrize("name,value", [("REASONING_EFFORT", "ultra"),
    ("REASONING_EFFORT", "typo"), ("SERVICE_TIER", "fast"), ("SERVICE_TIER", "typo")])
def test_unsupported_or_delegating_options_fail_before_runner(monkeypatch, name, value):
    monkeypatch.setenv("DRAGON_CODEX_MODEL", "configurable-model")
    monkeypatch.setenv("DRAGON_CODEX_" + name, value)
    with pytest.raises(RuntimeError, match="CODEX_MODEL_CONFIGURATION_INVALID"):
        _run_codex("research", payload(), binary="fixture", runner=lambda *a, **kw: pytest.fail("must not dispatch"))


def test_options_require_explicit_model_without_hardcoding_model_ids(monkeypatch):
    monkeypatch.setenv("DRAGON_CODEX_REASONING_EFFORT", "medium")
    with pytest.raises(RuntimeError, match="CONFIGURATION_INVALID"):
        _model_configuration()
    monkeypatch.setenv("DRAGON_CODEX_MODEL", "future-supported-native-model")
    assert _model_configuration()["model"] == "future-supported-native-model"


def test_selected_model_never_unblocks_host_controlled(monkeypatch):
    monkeypatch.setenv("DRAGON_CODEX_MODEL", "gpt-6.1-terra")
    monkeypatch.setenv("DRAGON_CODEX_REASONING_EFFORT", "medium")
    monkeypatch.setenv("DRAGON_CODEX_SERVICE_TIER", "standard")
    monkeypatch.setenv("DRAGON_CODEX_RESEARCH_MODE", "HOST_CONTROLLED")
    with pytest.raises(RuntimeError, match="HOST_CONTROLLED_TOOL_SUPPRESSION_UNVERIFIED"):
        prepare_codex_request("research", payload())
