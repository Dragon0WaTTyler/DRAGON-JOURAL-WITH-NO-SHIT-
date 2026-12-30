"""Offline transport regressions; no native or research acceptance claims."""
from concurrent.futures import ThreadPoolExecutor
from email.message import Message
from types import SimpleNamespace
import socket

import pytest

from dragon.acquisition_accounting import (AcquisitionLedger, AcquisitionLimit,
    acquisition_scope, active_ledger, fetch_transport, transfer)
from dragon.change_monitoring import monitor_watchlist
from dragon.discovery import FetchResponse, _fetch, default_transport
from dragon.dynamic_browser import DynamicBrowserExtractor


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(socket.socket, "connect", lambda *_: pytest.fail("offline test used network"))


def ledger(tmp_path, **limits):
    return AcquisitionLedger(tmp_path / "accounting.sqlite3", **{
        "searches": 2, "fetches": 3, "response_bytes": 20, "total_bytes": 50, **limits})


def response(url="https://example.org/a", body=b"fixture"):
    return FetchResponse(url, 200, "text/plain", body)


def test_monitoring_and_static_fetch_share_exhaustion(tmp_path):
    book = ledger(tmp_path, fetches=1)
    calls = []
    def transport(url, timeout, cap):
        calls.append(url)
        return response(url)
    target = dict(target_id="offline", label="offline", url="https://example.org/a", material_type="notice",
        required=True, enabled=True, timeout_seconds=2, maximum_bytes=20,
        expected_content_types=["text/plain"], strategy="bytes")
    with acquisition_scope(book):
        monitor_watchlist({"targets": [target]}, transport=transport)
        with pytest.raises(AcquisitionLimit, match="FETCH_LIMIT"):
            _fetch(target["url"], transport, 2, 20)
    assert calls == [target["url"]]
    assert book.snapshot()["charged_body_bytes"] == 7


def test_search_and_fetch_have_distinct_counts_shared_bytes(tmp_path):
    book = ledger(tmp_path, searches=1, total_bytes=10)
    caps = []
    def dispatch(cap):
        caps.append(cap)
        return response(body=b"x" * cap)
    with acquisition_scope(book):
        transfer(dispatch, 6, kind="search")
        with pytest.raises(AcquisitionLimit, match="SEARCH_LIMIT"):
            transfer(dispatch, 1, kind="search")
        transfer(dispatch, 20)
        with pytest.raises(AcquisitionLimit, match="BYTE_LIMIT"):
            transfer(dispatch, 1)
    assert caps == [6, 4]


def test_partial_failure_and_retry_keep_unknown_reservation(tmp_path):
    book = ledger(tmp_path, total_bytes=20)
    def broken(cap):
        raise TimeoutError("partial response length unknown")
    with acquisition_scope(book):
        with pytest.raises(TimeoutError):
            transfer(broken, 20)
        with pytest.raises(AcquisitionLimit, match="BYTE_LIMIT"):
            transfer(lambda cap: pytest.fail("retry exceeded aggregate limit"), 20)
    assert book.snapshot()["transfers"][0][3:] == (None, "FAILED_UNKNOWN")
    assert book.snapshot()["charged_body_bytes"] == 20


def test_known_failure_retry_is_another_request(tmp_path):
    book = ledger(tmp_path, fetches=2)
    calls = []
    def unavailable(url, timeout, cap):
        calls.append(url)
        return FetchResponse(url, 503, "text/plain", b"error")
    with acquisition_scope(book):
        for _ in range(2):
            with pytest.raises(Exception, match="HTTP 503"):
                _fetch("https://example.org/", unavailable, 1, 20)
        with pytest.raises(AcquisitionLimit, match="FETCH_LIMIT"):
            _fetch("https://example.org/", unavailable, 1, 20)
    assert len(calls) == 2 and book.snapshot()["charged_body_bytes"] == 10


def test_concurrent_threads_share_atomic_reservations(tmp_path):
    book = ledger(tmp_path, fetches=2)
    def work(_):
        try:
            return fetch_transport(lambda url, timeout, cap: response(url, b"a"), "https://example.org/", 1, 1).body
        except AcquisitionLimit:
            return None
    with acquisition_scope(book), ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(work, range(12)))
    assert results.count(b"a") == 2
    assert len(book.snapshot()["transfers"]) == 2


def test_reopen_limits_and_completion_replay(tmp_path):
    book = ledger(tmp_path)
    identity, _ = book.reserve("fetch", 10)
    with pytest.raises(AcquisitionLimit, match="LIMITS_CHANGED"):
        ledger(tmp_path, fetches=2)
    reopened = ledger(tmp_path)
    reopened.finish(identity, 3)
    with pytest.raises(AcquisitionLimit, match="RESULT_INVALID"):
        book.finish(identity, 0)
    assert book.snapshot()["charged_body_bytes"] == 3
    with pytest.raises(TypeError):
        book.limits["fetch"] = 99


def mock_http(monkeypatch, hops):
    calls = []
    class Reply:
        def __init__(self, url, status, body, location=None):
            self.url, self.status, self.body = url, status, body
            self.headers = Message()
            self.headers["Content-Type"] = "text/plain"
            self.headers["Content-Length"] = str(len(body))
            if location:
                self.headers["Location"] = location
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def geturl(self): return self.url
        def read(self, cap): return self.body[:cap]
    def open_request(request, **kwargs):
        calls.append(request.full_url)
        return Reply(request.full_url, *hops[len(calls) - 1])
    monkeypatch.setattr("dragon.discovery.build_opener", lambda *_: SimpleNamespace(open=open_request))
    monkeypatch.setattr("dragon.discovery._validate_source_url", lambda *_, **__: None)
    return calls


def test_redirect_charged_before_next_dispatch(tmp_path, monkeypatch):
    calls = mock_http(monkeypatch, [(302, b"move", "/b"), (200, b"ok", None)])
    book = ledger(tmp_path, fetches=1)
    with acquisition_scope(book), pytest.raises(AcquisitionLimit, match="FETCH_LIMIT"):
        default_transport("https://example.org/a", 1, 20)
    assert calls == ["https://example.org/a"]
    assert book.snapshot()["charged_body_bytes"] == 4


def test_redirect_chain_and_error_bodies_count(tmp_path, monkeypatch):
    calls = mock_http(monkeypatch, [(302, b"move", "/b"), (503, b"error", None)])
    book = ledger(tmp_path)
    with acquisition_scope(book):
        result = default_transport("https://example.org/a", 1, 20)
    assert result.redirect_count == 1 and result.status == 503
    assert len(calls) == 2
    assert book.snapshot()["charged_body_bytes"] == 9


def test_searxng_dispatch_is_a_search_and_redirect_never_follows(tmp_path, monkeypatch):
    from dragon.deep_research_executor import _local_searxng_transport
    calls = mock_http(monkeypatch, [(302, b"move", "/external")])
    book = ledger(tmp_path)
    with acquisition_scope(book), pytest.raises(AcquisitionLimit, match="REDIRECT_REJECTED"):
        fetch_transport(_local_searxng_transport, "http://127.0.0.1:8088/search?q=fixture", 1, 20, kind="search")
    assert len(calls) == 1
    assert book.snapshot()["transfers"][0][1] == "search"


def test_oversized_body_keeps_reservation(tmp_path, monkeypatch):
    mock_http(monkeypatch, [(200, b"x" * 30, None)])
    book = ledger(tmp_path)
    with acquisition_scope(book), pytest.raises(AcquisitionLimit, match="RESPONSE_LIMIT"):
        default_transport("https://example.org/a", 1, 20)
    assert book.snapshot()["charged_body_bytes"] == 20
    assert book.snapshot()["transfers"][0][-1] == "FAILED_UNKNOWN"


def test_browser_blocked_before_worker_or_readiness(tmp_path):
    browser = DynamicBrowserExtractor(root=tmp_path, runtime=tmp_path / "absent", directory=tmp_path / "browser",
        runner=lambda *_: pytest.fail("unaccounted child launched"))
    with acquisition_scope(ledger(tmp_path)), pytest.raises(AcquisitionLimit, match="BROWSER_ACCOUNTING_UNQUALIFIED"):
        browser.extract(response(), "offline")


def test_head_probe_blocked_before_dispatch(tmp_path):
    from dragon.source_coverage import probe_source_routes
    with acquisition_scope(ledger(tmp_path)), pytest.raises(AcquisitionLimit, match="HEAD_PROBE_UNQUALIFIED"):
        probe_source_routes({}, transport=lambda *_: pytest.fail("unaccounted HEAD"))


def test_single_local_provider_boundary_is_not_remote_accounting(tmp_path):
    book = ledger(tmp_path)
    with book.provider_boundary():
        pass
    with pytest.raises(AcquisitionLimit, match="ALREADY_INVOKED"):
        with book.provider_boundary():
            pytest.fail("second provider call")
    snapshot = book.snapshot()
    assert snapshot["local_provider_invocations"] == 1
    assert snapshot["remote_provider_requests"] == snapshot["financial_ceiling"] == "NOT_ESTABLISHED"


def test_real_search_adapter_shares_ledger_with_monitoring(tmp_path):
    from dragon.deep_research_executor import SearxngSearchAdapter
    calls = []
    def transport(url, timeout, cap):
        calls.append(url)
        return response(url, b'{"results":[]}')
    book = ledger(tmp_path, searches=1)
    adapter = SearxngSearchAdapter(adapter_id="offline", base_url="http://127.0.0.1:8088",
        endpoint_policy="LOCAL_PRIVATE_ONLY", timeout_seconds=1, maximum_bytes=20, maximum_results=1,
        transport=transport)
    with acquisition_scope(book):
        adapter.execute({"action_type": "SEARCH_DISCOVERY", "query": "offline fixture"})
        second = adapter.execute({"action_type": "SEARCH_DISCOVERY", "query": "second fixture"})
    assert len(calls) == 1
    assert second[0]["detail"] == "ACQUISITION_SEARCH_LIMIT"


def test_native_default_cannot_escape_accounted_scope(tmp_path, monkeypatch):
    from scripts.codex_editorial_provider import _require_execution_capability
    monkeypatch.setenv("DRAGON_CODEX_RESEARCH_MODE", "DEFAULT")
    with acquisition_scope(ledger(tmp_path)), pytest.raises(RuntimeError, match="HOST_CONTROLLED_TOOL_SUPPRESSION_UNVERIFIED"):
        _require_execution_capability()


def test_interruption_and_nested_scope_cleanup(tmp_path):
    book = ledger(tmp_path)
    with pytest.raises(KeyboardInterrupt), acquisition_scope(book):
        with pytest.raises(AcquisitionLimit, match="ALREADY_ACTIVE"):
            with acquisition_scope(book): pass
        transfer(lambda _: (_ for _ in ()).throw(KeyboardInterrupt()), 10)
    assert active_ledger() is None
    assert book.snapshot()["transfers"][0][-1] == "FAILED_UNKNOWN"
