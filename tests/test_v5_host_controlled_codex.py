import json
import socket
import subprocess
from pathlib import Path

import pytest

from scripts.codex_editorial_provider import (
    _capture_usage, _probe, _prompt, _run_codex, prepare_codex_request,
)
from dragon.providers import LocalCommandEditorialProvider


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('external access forbidden')
    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    monkeypatch.setattr(socket, 'getaddrinfo', forbidden)


def payload():
    return LocalCommandEditorialProvider(('fixture',)).research_payload('2099-01-02')


def test_host_mode_fails_before_runner_even_with_prepared_request(tmp_path, monkeypatch):
    monkeypatch.setenv('DRAGON_CODEX_RESEARCH_MODE', 'HOST_CONTROLLED')
    monkeypatch.setenv('DRAGON_CODEX_CAPTURE_DIRECTORY', str(tmp_path))
    def forbidden(*args, **kwargs):
        raise AssertionError('CLI must not launch')
    with pytest.raises(RuntimeError, match='HOST_CONTROLLED_TOOL_SUPPRESSION_UNVERIFIED'):
        _run_codex('research', payload(), binary='fixture', runner=forbidden, prepared={})
    usage = json.loads((tmp_path / 'research.usage.json').read_text())
    assert usage['usage_classification'] == 'UNAVAILABLE'
    assert usage['local_cancellation'] == 'NOT_INVOKED'
    assert usage['remote_cancellation'] == 'NOT_ESTABLISHED'
    assert usage['exit_status'] is None
    assert not (tmp_path / 'research.client-invocation.json').exists()


def test_host_mode_preparation_and_probe_are_blocked(monkeypatch):
    monkeypatch.setenv('DRAGON_CODEX_RESEARCH_MODE', 'HOST_CONTROLLED')
    with pytest.raises(RuntimeError, match='TOOL_SUPPRESSION_UNVERIFIED'):
        prepare_codex_request('research', payload())
    with pytest.raises(RuntimeError, match='TOOL_SUPPRESSION_UNVERIFIED'):
        _probe('fixture', lambda *_args, **_kwargs: pytest.fail('must not probe'))
    prompt = _prompt('research', payload())
    assert 'Use live web search' not in prompt
    assert 'Do not perform external searches' in prompt
    assert 'only genuine supplied host search records' in prompt


def test_unknown_mode_does_not_fall_back(monkeypatch):
    monkeypatch.setenv('DRAGON_CODEX_RESEARCH_MODE', 'HOST_CONTROLLED_TYPO')
    with pytest.raises(RuntimeError, match='CODEX_RESEARCH_MODE_INVALID'):
        prepare_codex_request('research', payload())


def event(**extra):
    return json.dumps({'type':'turn.completed', 'usage':{
        'input_tokens':40, 'cached_input_tokens':10, 'output_tokens':20}, **extra})


def read_usage(tmp_path):
    return json.loads((tmp_path / 'research.usage.json').read_text())


def test_cli_usage_projection_counts_completions_not_model_requests(tmp_path):
    stream = '\n'.join([json.dumps({'type':'turn.started'}), event(secret='do-not-store'), event()])
    _capture_usage(tmp_path, 'research', stream, duration=2.5, exit_status=0)
    usage = read_usage(tmp_path)
    assert usage['usage_classification'] == 'MEASURED'
    assert usage['logical_completion_events'] == 2
    assert usage['underlying_model_requests'] == 'UNKNOWN'
    assert usage['cli_reported_token_totals'] == {'input_tokens':80, 'cached_input_tokens':20, 'output_tokens':40}
    assert usage['duration_seconds'] == 2.5 and usage['exit_status'] == 0
    assert 'do-not-store' not in (tmp_path / 'research.events.jsonl').read_text()


@pytest.mark.parametrize('suffix', ['\n{truncated', '\n'+json.dumps({'type':'turn.failed','error':'secret'}), '\n'+json.dumps({'type':'item.started'})])
def test_partial_stream_is_incomplete_and_retains_only_reported_usage(tmp_path, suffix):
    _capture_usage(tmp_path, 'research', event()+suffix, duration=1, exit_status=1)
    usage = read_usage(tmp_path)
    assert usage['usage_classification'] == 'INCOMPLETE'
    assert usage['cli_reported_token_totals']['input_tokens'] == 40
    assert usage['remote_cancellation'] == 'NOT_ESTABLISHED'
    assert 'secret' not in (tmp_path / 'research.events.jsonl').read_text()


def test_absent_usage_is_not_zero_usage(tmp_path):
    _capture_usage(tmp_path, 'research', '', duration=0.1, exit_status=0)
    usage = read_usage(tmp_path)
    assert usage['usage_classification'] == 'UNAVAILABLE'
    assert usage['cli_reported_token_totals'] is None


@pytest.mark.parametrize('usage', [{}, {'input_tokens':True, 'cached_input_tokens':0, 'output_tokens':1},
    {'input_tokens':1, 'cached_input_tokens':2, 'output_tokens':1}])
def test_invalid_usage_cannot_be_measured(tmp_path, usage):
    _capture_usage(tmp_path, 'research', event(usage=usage), duration=0, exit_status=0)
    assert read_usage(tmp_path)['usage_classification'] == 'INCOMPLETE'
    assert read_usage(tmp_path)['cli_reported_token_totals'] is None


def test_cancellation_does_not_claim_remote_stop(tmp_path):
    _capture_usage(tmp_path, 'research', event(), duration=3, exit_status=-1,
                   diagnostics={'tree_terminated':True})
    usage = read_usage(tmp_path)
    assert usage['local_cancellation'] == 'PROCESS_TREE_TERMINATED'
    assert usage['remote_cancellation'] == 'NOT_ESTABLISHED'
    assert usage['usage_classification'] == 'INCOMPLETE'


def test_adapter_requests_jsonl_and_captures_usage(tmp_path, monkeypatch):
    monkeypatch.setenv('DRAGON_CODEX_CAPTURE_DIRECTORY', str(tmp_path))
    monkeypatch.setenv('DRAGON_CODEX_RESEARCH_MODE', 'DEFAULT')
    def runner(command, **kwargs):
        assert '--json' in command
        Path(command[command.index('--output-last-message') + 1]).write_text(
            json.dumps({'edition_date':'2099-01-02', 'sources':[], 'sections':[]}), encoding='utf8')
        return subprocess.CompletedProcess(command, 0, event(), '')
    _run_codex('research', payload(), binary='fixture', runner=runner)
    assert read_usage(tmp_path)['usage_classification'] == 'MEASURED'


def test_normal_completion_is_not_reported_as_cancellation(tmp_path):
    _capture_usage(tmp_path, 'research', event(), duration=1, exit_status=0,
                   diagnostics={'tree_terminated':True})
    assert read_usage(tmp_path)['local_cancellation'] == 'NOT_REQUESTED'
    assert not list(tmp_path.glob('*.tmp'))
