"""SearXNG dispatch accounting over offline recording and HTTP byte fixtures."""
from concurrent.futures import ThreadPoolExecutor
from email.message import Message
import hashlib
from http.client import IncompleteRead
import io
import json
from pathlib import Path
import socket
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import HTTPHandler, build_opener
from urllib.response import addinfourl

import pytest

from dragon.acquisition_accounting import (
    AcquisitionLedger, AcquisitionLimit, acquisition_scope, fetch_transport,
)
from dragon.deep_research_executor import SearxngSearchAdapter, _local_searxng_transport
from dragon.discovery import FetchResponse
from dragon.research_acceptance import _probe_general_search


URL = "http://127.0.0.1:8088/search?q=offline"
BODY = b'{"results":[]}'
CONFIG = dict(base_url="http://127.0.0.1:8088", timeout_seconds=2, maximum_bytes=100)
ACTION = dict(action_type="SEARCH_DISCOVERY", query="offline")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("SearXNG fixture attempted network/DNS")
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "connect_ex", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)


def ledger(tmp_path, **limits):
    return AcquisitionLedger(tmp_path / "search.sqlite3", **{
        "searches": 3, "fetches": 3, "response_bytes": 100, "total_bytes": 300, **limits})


def adapter(**kwargs):
    return SearxngSearchAdapter(adapter_id="offline", base_url=CONFIG["base_url"],
        endpoint_policy="LOCAL_PRIVATE_ONLY", timeout_seconds=2,
        maximum_bytes=100, maximum_results=2, **kwargs)


def recording_http(monkeypatch, book, specs):
    calls, reads, closed = [], [], []

    class Reply:
        def __init__(self, url, spec):
            self.url, self.spec = url, spec
            self.closed = False
            self.status = spec.get("status", 200)
            self.headers = Message()
            self.headers["Content-Type"] = "application/json"
            if spec.get("declared", True):
                self.headers["Content-Length"] = str(spec.get("length", len(spec.get("body", BODY))))
            if "location" in spec:
                self.headers["Location"] = spec["location"]
        def __enter__(self): return self
        def __exit__(self, *args):
            self.close()
        def close(self):
            self.closed = True
            closed.append(self.url)
            if "close_error" in self.spec:
                raise self.spec["close_error"]
        def geturl(self): return self.spec.get("url", self.url)
        def read(self, cap):
            reads.append(cap)
            if "read_error" in self.spec:
                raise self.spec["read_error"]
            return self.spec.get("body", BODY)[:cap]

    def open_request(request, *, timeout):
        # A separately opened SQLite handle must see the committed reservation
        # before the actual HTTP open, not just after adapter completion.
        reopened = AcquisitionLedger(book.path, searches=book.limits["search"],
            fetches=book.limits["fetch"], response_bytes=book.limits["response_bytes"],
            total_bytes=book.limits["total_bytes"])
        rows = reopened.snapshot()["transfers"]
        assert len(rows) == len(calls) + 1 and rows[-1][1] == "search"
        assert rows[-1][-1] == "STARTED"
        assert reopened.snapshot()["destination_sha256"][rows[-1][0]] == hashlib.sha256(request.full_url.encode()).hexdigest()
        calls.append((request.get_method(), request.full_url, timeout, rows[-1][2]))
        spec = specs[len(calls) - 1]
        if isinstance(spec, BaseException):
            raise spec
        reply = Reply(request.full_url, spec)
        if spec.get("http_error"):
            raise HTTPError(reply.url, reply.status, "offline", reply.headers, reply)
        return reply

    monkeypatch.setattr("dragon.discovery.build_opener", lambda *_: SimpleNamespace(open=open_request))
    return SimpleNamespace(calls=calls, reads=reads, closed=closed)


def test_preflights_queries_and_explicit_retry_share_search_budget(tmp_path, monkeypatch):
    book = ledger(tmp_path)
    http = recording_http(monkeypatch, book, [{}, {}, {}])
    with acquisition_scope(book):
        assert _probe_general_search(CONFIG)["status"] == "PASS"
        # The response-only preflight does not require parsed leads.
        for _ in range(2):
            assert adapter().execute(ACTION)[0]["reason"] == "SEARXNG_NO_MATCHES"
        assert adapter().execute(ACTION)[0]["detail"] == "ACQUISITION_SEARCH_LIMIT"
    assert len(http.calls) == 3 and http.reads == [100] * 3
    assert all(call[0] == "GET" and call[2] == 2 for call in http.calls)
    assert book.snapshot()["charged_body_bytes"] == len(BODY) * 3
    assert all(row[3:] == (len(BODY), "COMPLETE") for row in book.snapshot()["transfers"])


def test_parsed_result_provider_preflight_uses_same_adapter_and_budget(tmp_path, monkeypatch):
    from dragon.provider_research_acceptance import audit_live_provider_gates
    from dragon.research_acceptance import ResearchAcceptanceError
    book = ledger(tmp_path, searches=1)
    body = b'{"results":[{"url":"https://example.org/article"}]}'
    http = recording_http(monkeypatch, book, [{"body": body}])
    monkeypatch.setattr("dragon.provider_research_acceptance.subprocess.run", lambda args, **kw:
        SimpleNamespace(stdout="offline-container\n" if args[1] == "ps" else json.dumps([
            {"Id": "offline-container", "Name": "offline", "State": {"Running": True, "Health": {"Status": "healthy"}}}])))
    monkeypatch.setattr("dragon.provider_research_acceptance.searxng_search_adapter_from_config", lambda *_: adapter())
    monkeypatch.setattr("dragon.provider_research_acceptance.load_local_config", lambda *_: {"timezone": "UTC"})
    provider = SimpleNamespace(prepare_research_request=lambda *_: {
        "status": "PASS", "schema_preflight": {}, "payload_preflight": {}}, healthcheck=lambda: {"status": "PASS"})
    with acquisition_scope(book):
        result = audit_live_provider_gates(Path("offline"), provider, "2099-01-01", {})
        assert result["search_adapter"]["parsed_results"] == 1 and result["provider_calls"] == 0
        with pytest.raises(ResearchAcceptanceError, match="parsed no bounded real search result"):
            audit_live_provider_gates(Path("offline"), provider, "2099-01-01", {})
    assert len(http.calls) == 1 and book.snapshot()["local_provider_invocations"] == 0


@pytest.mark.parametrize("cap_source", ["response", "aggregate"])
def test_actual_allowance_and_byte_exhaustion(tmp_path, monkeypatch, cap_source):
    limits = dict(response_bytes=len(BODY)) if cap_source == "response" else dict(total_bytes=len(BODY))
    book = ledger(tmp_path, **limits)
    http = recording_http(monkeypatch, book, [{}])
    with acquisition_scope(book):
        _local_searxng_transport(URL, 2, 100)
        if cap_source == "aggregate":
            with pytest.raises(AcquisitionLimit, match="BYTE_LIMIT"):
                _local_searxng_transport(URL, 2, 100)
    assert http.reads == [len(BODY)] and http.calls[0][-1] == len(BODY)


@pytest.mark.parametrize("spec,code,reads", [
    ({"length": 101}, "RESPONSE_LIMIT", []),
    ({"length": len(BODY) + 1}, "TRANSFER_INCOMPLETE", [100]),
    ({"declared": False, "body": b"x" * 100}, "TRANSFER_INCOMPLETE", [100]),
    ({"url": "https://example.org/hidden"}, "HIDDEN_REDIRECT", []),
])
def test_failed_response_retains_full_durable_allowance(tmp_path, monkeypatch, spec, code, reads):
    book = ledger(tmp_path, total_bytes=100)
    http = recording_http(monkeypatch, book, [spec])
    with acquisition_scope(book), pytest.raises(AcquisitionLimit, match=code):
        _local_searxng_transport(URL, 2, 100)
    assert http.reads == reads and len(http.closed) == 1
    assert ledger(tmp_path, total_bytes=100).snapshot()["transfers"][0][3:] == (None, "FAILED_UNKNOWN")
    with acquisition_scope(book), pytest.raises(AcquisitionLimit, match="BYTE_LIMIT"):
        _local_searxng_transport(URL, 2, 100)
    assert len(http.calls) == 1


@pytest.mark.parametrize("spec,error", [
    (TimeoutError("offline connect"), TimeoutError),
    ({"read_error": IncompleteRead(b"partial", 20)}, IncompleteRead),
    ({"read_error": KeyboardInterrupt()}, KeyboardInterrupt),
    ({"close_error": OSError("offline close")}, OSError),
])
def test_failure_and_interruption_charge_retry_separately(tmp_path, monkeypatch, spec, error):
    book = ledger(tmp_path, searches=2)
    http = recording_http(monkeypatch, book, [spec, {}])
    with acquisition_scope(book):
        with pytest.raises(error):
            _local_searxng_transport(URL, 2, 100)
        _local_searxng_transport(URL, 2, 100)
    rows = ledger(tmp_path, searches=2).snapshot()["transfers"]
    assert rows[0][3:] == (None, "FAILED_UNKNOWN")
    assert rows[1][3:] == (len(BODY), "COMPLETE") and len(http.calls) == 2


def test_error_response_body_counts_and_unknown_length_short_body_completes(tmp_path, monkeypatch):
    book = ledger(tmp_path)
    http = recording_http(monkeypatch, book, [{"status": 503, "http_error": True}, {"declared": False}])
    with acquisition_scope(book):
        assert adapter().execute(ACTION)[0]["reason"] == "SEARXNG_HTTP_503"
        _local_searxng_transport(URL, 2, 100)
    assert len(http.calls) == 2 and book.snapshot()["charged_body_bytes"] == 2 * len(BODY)


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("location", ["/search?q=redirect", "https://example.org/external"])
def test_real_urllib_redirect_handler_cannot_dispatch_again(tmp_path, monkeypatch, status, location):
    book = ledger(tmp_path)
    calls = []
    class BytesHTTP(HTTPHandler):
        def http_open(self, request):
            assert book.snapshot()["transfers"][-1][1:] == ("search", 100, None, "STARTED")
            calls.append(request.full_url)
            headers = Message()
            headers["Location"] = location
            headers["Content-Length"] = "4"
            reply = addinfourl(io.BytesIO(b"move"), headers, request.full_url, status)
            reply.msg = "offline redirect"
            return reply
    monkeypatch.setattr("dragon.discovery.build_opener", lambda handler: build_opener(BytesHTTP(), handler))
    with acquisition_scope(book), pytest.raises(AcquisitionLimit, match="REDIRECT_REJECTED"):
        _local_searxng_transport(URL, 2, 100)
    assert calls == [URL]
    assert book.snapshot()["transfers"][0][3:] == (4, "COMPLETE")


def test_custom_transport_is_reserved_once_and_reported_redirect_fails(tmp_path):
    book = ledger(tmp_path, searches=1, response_bytes=17)
    calls = []
    def custom(url, timeout, cap):
        assert book.snapshot()["transfers"][0][1:] == ("search", 17, None, "STARTED")
        calls.append(cap)
        return FetchResponse(url, 200, "application/json", BODY, redirect_count=1)
    with acquisition_scope(book):
        assert adapter(transport=custom).execute(ACTION)[0]["detail"] == "ACQUISITION_TRANSFER_UNACCOUNTED"
        assert adapter(transport=custom).execute(ACTION)[0]["detail"] == "ACQUISITION_SEARCH_LIMIT"
    assert calls == [17] and book.snapshot()["charged_body_bytes"] == 17


def test_concurrent_search_reservations_and_shared_ledger_handles(tmp_path):
    book = ledger(tmp_path, searches=2)
    other = ledger(tmp_path, searches=2)
    def work(index):
        try:
            if index % 2:
                identity, _ = other.reserve("search", 1, destination=URL)
                other.finish(identity, 1)
            else:
                fetch_transport(lambda url, timeout, cap: FetchResponse(url, 200, "application/json", b"x"),
                    URL, 2, 1, kind="search")
            return True
        except AcquisitionLimit:
            return False
    with acquisition_scope(book), ThreadPoolExecutor(max_workers=8) as pool:
        assert list(pool.map(work, range(12))).count(True) == 2
    assert len(book.snapshot()["transfers"]) == 2 and book.snapshot()["charged_body_bytes"] == 2


@pytest.mark.parametrize("url", ["http://localhost:8088/search", "https://127.0.0.1/search", "http://user:pass@127.0.0.1/search", "http://192.168.1.1/search"])
def test_local_endpoint_policy_still_denies_before_reservation(tmp_path, url):
    book = ledger(tmp_path)
    with acquisition_scope(book), pytest.raises(Exception, match="endpoint policy rejected"):
        _local_searxng_transport(url, 2, 100)
    assert book.snapshot()["transfers"] == []


def test_engine_metadata_is_not_an_upstream_request_counter(tmp_path):
    body = b'{"results":[{"url":"https://example.org/a","engine":"a","engines":["a","b"]}],"unresponsive_engines":[["c","timeout"]]}'
    def custom(url, timeout, cap):
        return FetchResponse(url, 200, "application/json", body)
    # Use an adequate explicit allowance; metadata cannot multiply reservations.
    book = AcquisitionLedger(tmp_path / "metadata.sqlite3", searches=1,
        fetches=1, response_bytes=1000, total_bytes=1000)
    search = adapter(transport=custom)
    search.maximum_bytes = 1000
    with acquisition_scope(book):
        result = search.execute(ACTION)[0]
    assert result["result_type"] == "LEAD" and result["search_result"]["engine"] == "a"
    assert "engines" not in result["search_result"]
    assert result["upstream_errors"] == [{"engine": "c", "failure_class": "TIMEOUT"}]
    assert len(book.snapshot()["transfers"]) == 1


@pytest.mark.parametrize("searches,destination", [(1, "/next"), (2, "/next"), (2, "http://127.0.0.1/private")])
def test_optional_https_transport_redirects_are_public_validated_and_reserved(tmp_path, monkeypatch, searches, destination):
    # This optional, unconfigured route uses public-source manual hop accounting,
    # unlike the pinned LOCAL_PRIVATE_ONLY transport's unconditional refusal.
    from dragon.discovery import _validate_source_url
    book = ledger(tmp_path, searches=searches)
    http = recording_http(monkeypatch, book, [{"status": 302, "location": destination}, {}])
    monkeypatch.setattr("dragon.discovery._validate_source_url", lambda url, **kw: _validate_source_url(url))
    search = SearxngSearchAdapter(adapter_id="offline", base_url="https://example.org",
        timeout_seconds=2, maximum_bytes=100, maximum_results=1)
    with acquisition_scope(book):
        result = search.execute(ACTION)
    expected = 2 if searches == 2 and destination == "/next" else 1
    assert len(http.calls) == len(book.snapshot()["transfers"]) == expected
    if expected == 1:
        assert result[0]["detail"] in {"ACQUISITION_SEARCH_LIMIT", "SOURCE_URL_UNSAFE"}


def test_searxng_exact_page_followup_uses_fetch_and_keeps_source_policy(tmp_path):
    book = ledger(tmp_path)
    search = adapter(transport=lambda *_: pytest.fail("followup dispatched a search"))
    calls = []
    def source(url, timeout, cap):
        assert book.snapshot()["transfers"][-1][1] == "fetch"
        calls.append(url)
        return FetchResponse(url, 503, "text/plain", b"offline failure")
    search.source_transport = source
    action = dict(action_type="FETCH_URL", target="https://example.org/article", timeout_seconds=2)
    with acquisition_scope(book):
        assert search.execute({**action, "source_route": {"request_policy_required": True}})[0]["reason"] == "SOURCE_POLICY_REQUIRED"
        assert book.snapshot()["transfers"] == []
        assert search.execute(action)[0]["reason"] == "HTTP_5XX"
    assert calls == [action["target"]] and book.snapshot()["transfers"][0][1] == "fetch"


def test_unfinished_search_survives_reopen_and_prevents_dispatch(tmp_path, monkeypatch):
    book = ledger(tmp_path, searches=1)
    book.reserve("search", 100, destination=URL)
    reopened = ledger(tmp_path, searches=1)
    http = recording_http(monkeypatch, reopened, [])
    with acquisition_scope(reopened):
        assert adapter().execute(ACTION)[0]["detail"] == "ACQUISITION_SEARCH_LIMIT"
    assert http.calls == [] and reopened.snapshot()["transfers"][0][-1] == "STARTED"
    assert reopened.snapshot()["charged_body_bytes"] == 100
