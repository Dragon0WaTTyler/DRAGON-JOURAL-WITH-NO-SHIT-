"""Offline HEAD qualification: mocked HTTP handlers, never public traffic."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from email.message import Message
from pathlib import Path
import hashlib
import http.client
import io
import json
import socket
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import HTTPSHandler, HTTPRedirectHandler, Request, build_opener

import pytest
import yaml

from dragon.acquisition_accounting import AcquisitionLedger, AcquisitionLimit, acquisition_scope, route_kind
from dragon.discovery import accounted_http
from dragon.source_coverage import probe_source_routes


URL = "https://example.org/a"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("HEAD regression attempted network/DNS")
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)


def ledger(tmp_path, **limits):
    return AcquisitionLedger(tmp_path / "head.sqlite3", **{
        "searches": 1, "fetches": 12, "response_bytes": 20, "total_bytes": 50, **limits})


def coverage(url=URL, **route):
    return {"sources": [], "institution_routes": [{
        "route_id": "offline", "source_id": "fixture", "route_url": url,
        "status": "VERIFIED_WORKING", **route}]}


def mock_http(monkeypatch, hops, *, book=None):
    """Record actual open/read/close, exercising the real no-redirect handler."""
    calls, reads, closed, validations = [], [], [], []

    class Reply:
        def __init__(self, spec, url):
            self.spec, self.url = spec, spec.get("url", url)
            self.closed = False
            self.status = spec.get("status", 200)
            self.headers = Message()
            self.headers["Content-Type"] = "text/plain"
            for key in ("Content-Length", "Transfer-Encoding", "Location"):
                if key in spec:
                    self.headers[key] = spec[key]
        def __enter__(self): return self
        def __exit__(self, *args): self.close()
        def close(self):
            self.closed = True
            closed.append(self.url)
        def geturl(self): return self.url
        def read(self, cap):
            reads.append(cap)
            if "read_error" in self.spec:
                raise self.spec["read_error"]
            # Deliberately return an oversized body if requested by a fixture.
            return self.spec.get("body", b"")

    def make_opener(handler):
        # Real urllib's redirect hook must refuse even a 303 HEAD redirect.
        assert handler.redirect_request(Request(URL, method="HEAD"), None, 303, "", {}, URL + "/b") is None
        def open_request(request, **kwargs):
            if book:
                assert book.snapshot()["transfers"][-1][-1] == "STARTED"
                assert len(book.snapshot()["transfers"]) == len(calls) + 1
            calls.append((request.get_method(), request.full_url, kwargs["timeout"]))
            spec = hops[len(calls) - 1]
            if isinstance(spec, BaseException):
                raise spec
            reply = Reply(spec, request.full_url)
            if spec.get("http_error"):
                raise HTTPError(reply.url, reply.status, "fixture", reply.headers, reply)
            return reply
        return SimpleNamespace(open=open_request)

    from dragon.discovery import _validate_source_url
    def validate(url, **kwargs):
        validations.append((url, kwargs.get("resolve_dns")))
        # Keep actual URL security logic, replacing DNS only with a local fixture.
        return _validate_source_url(url, resolve_dns=False)
    monkeypatch.setattr("dragon.discovery.build_opener", make_opener)
    monkeypatch.setattr("dragon.discovery._validate_source_url", validate)
    return SimpleNamespace(calls=calls, reads=reads, closed=closed, validations=validations)


def test_legacy_urllib_follows_head_redirects_internally():
    """Concrete baseline: one opener call can dispatch two requests."""
    calls = []
    class LocalHTTPS(HTTPSHandler):
        def https_open(self, request):
            calls.append((request.get_method(), request.full_url))
            # addinfourl supplies exactly the file-like response urllib needs.
            from urllib.response import addinfourl
            headers = Message()
            headers["Location"] = "/b"
            reply = addinfourl(io.BytesIO(b""), headers, request.full_url,
                               302 if len(calls) == 1 else 200)
            reply.msg = "fixture"
            return reply
    with build_opener(LocalHTTPS(), HTTPRedirectHandler()).open(Request(URL, method="HEAD")) as response:
        assert response.geturl() == "https://example.org/b"
    assert [url for _, url in calls] == [URL, "https://example.org/b"]
    assert calls[0][0] == "HEAD"  # stdlib versions may differ in redirected method.


def test_successful_default_head_is_reserved_before_open(tmp_path, monkeypatch):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"Content-Length": "999999999"}], book=book)
    source_map = coverage()
    before = deepcopy(source_map)
    with acquisition_scope(book):
        health = probe_source_routes(source_map, timeout_seconds=3)
    assert health[0]["status"] == "VERIFIED_WORKING"
    assert source_map == before
    assert http.calls == [("HEAD", URL, 3)] and http.reads == [20]
    assert http.closed == [URL]
    assert book.snapshot()["transfers"][0][1:] == ("fetch", 20, 0, "COMPLETE")
    assert book.snapshot()["charged_body_bytes"] == 0
    assert not {"evidence_role", "credibility", "corroboration", "primary_evidence"} & health[0].keys()


def test_exhausted_requests_prevent_dispatch(tmp_path, monkeypatch):
    book = ledger(tmp_path, fetches=1)
    book.finish(book.reserve("fetch", 1)[0], 0)
    http = mock_http(monkeypatch, [], book=book)
    with acquisition_scope(book):
        health = probe_source_routes(coverage())
    assert health[0]["status"] == "TRANSIENT_FAILURE"
    assert not http.calls and len(book.snapshot()["transfers"]) == 1


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_redirect_hops_are_separate_head_reservations(tmp_path, monkeypatch, status):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"status": status, "Location": "/b"}, {}], book=book)
    with acquisition_scope(book):
        health = probe_source_routes(coverage())
    assert health[0]["final_url"] == "https://example.org/b"
    assert http.calls == [("HEAD", URL, 8), ("HEAD", "https://example.org/b", 8)]
    assert http.validations == [(URL, True), ("https://example.org/b", True)]
    assert len(book.snapshot()["transfers"]) == 2
    assert book.snapshot()["charged_body_bytes"] == 0


def test_redirect_budget_exhaustion(tmp_path, monkeypatch):
    book = ledger(tmp_path, fetches=1)
    http = mock_http(monkeypatch, [{"status": 302, "Location": "/b"}], book=book)
    with acquisition_scope(book):
        health = probe_source_routes(coverage())
    assert health[0]["status"] == "TRANSIENT_FAILURE" and len(http.calls) == 1
    assert book.snapshot()["transfers"][0][-1] == "COMPLETE"


@pytest.mark.parametrize("destination", ["http://example.org/", "https://127.0.0.1/",
    "https://10.0.0.1/", "https://localhost/", "https://x.internal/",
    "https://user:password@example.org/", "https://example.org:444/", "file:///private"])
def test_disallowed_redirect_never_dispatches(tmp_path, monkeypatch, destination):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"status": 302, "Location": destination}], book=book)
    with acquisition_scope(book):
        health = probe_source_routes(coverage())
    assert health[0]["status"] == "TRANSIENT_FAILURE" and len(http.calls) == 1
    assert len(book.snapshot()["transfers"]) == 1
    assert destination not in json.dumps(book.snapshot())


@pytest.mark.parametrize("location", ["/a", "/a#fragment"])
def test_redirect_loop_fails_before_repeated_dispatch(tmp_path, monkeypatch, location):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"status": 302, "Location": location}], book=book)
    with acquisition_scope(book):
        health = probe_source_routes(coverage())
    assert health[0]["status"] == "TRANSIENT_FAILURE" and len(http.calls) == 1


def test_excessive_redirect_hops_fail_closed(tmp_path, monkeypatch):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"status": 302, "Location": f"/hop{i}"} for i in range(11)], book=book)
    with acquisition_scope(book):
        health = probe_source_routes(coverage())
    assert health[0]["status"] == "TRANSIENT_FAILURE" and len(http.calls) == 11
    assert len(book.snapshot()["transfers"]) == 11


def test_ten_redirects_can_finish_within_budget(tmp_path, monkeypatch):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch,
        [{"status": 302, "Location": f"/hop{i}"} for i in range(10)] + [{}], book=book)
    with acquisition_scope(book):
        assert probe_source_routes(coverage())[0]["status"] == "VERIFIED_WORKING"
    assert len(http.calls) == len(book.snapshot()["transfers"]) == 11


def test_explicit_retry_charges_each_attempt(tmp_path, monkeypatch):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [TimeoutError("fixture"), {}], book=book)
    with acquisition_scope(book):
        assert probe_source_routes(coverage())[0]["status"] == "TRANSIENT_FAILURE"
        assert probe_source_routes(coverage())[0]["status"] == "VERIFIED_WORKING"
    assert len(http.calls) == 2
    assert [r[-1] for r in book.snapshot()["transfers"]] == ["FAILED_UNKNOWN", "COMPLETE"]
    assert book.snapshot()["charged_body_bytes"] == 20


@pytest.mark.parametrize("error", [OSError("partial fixture"), KeyboardInterrupt(), SystemExit()])
def test_partial_failure_and_interruption_persist_on_reopen(tmp_path, monkeypatch, error):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"read_error": error}], book=book)
    with acquisition_scope(book), pytest.raises(type(error)):
        accounted_http(URL, 2, 20, method="HEAD")
    reopened = ledger(tmp_path)
    assert reopened.snapshot()["transfers"][0][2:] == (20, None, "FAILED_UNKNOWN")
    assert http.closed == [URL]


def test_failure_after_redirect_preserves_both_attempts(tmp_path, monkeypatch):
    book = ledger(tmp_path)
    mock_http(monkeypatch, [{"status": 302, "Location": "/b"}, TimeoutError()], book=book)
    with acquisition_scope(book):
        probe_source_routes(coverage())
    assert [r[-1] for r in book.snapshot()["transfers"]] == ["COMPLETE", "FAILED_UNKNOWN"]
    assert book.snapshot()["charged_body_bytes"] == 20


def test_unknown_bytes_exhaust_aggregate_before_retry(tmp_path, monkeypatch):
    book = ledger(tmp_path, total_bytes=20)
    http = mock_http(monkeypatch, [TimeoutError()], book=book)
    with acquisition_scope(book):
        probe_source_routes(coverage())
        probe_source_routes(coverage())
    assert len(http.calls) == 1 and book.snapshot()["charged_body_bytes"] == 20


def test_head_concurrent_probes_share_request_reservations(tmp_path, monkeypatch):
    book = ledger(tmp_path, fetches=2)
    # Recording opener with no global sequence dependency under contention.
    http = mock_http(monkeypatch, [{}] * 2)
    with acquisition_scope(book), ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: probe_source_routes(coverage()), range(8)))
    assert sum(r[0]["status"] == "VERIFIED_WORKING" for r in results) == 2
    assert len(http.calls) == len(book.snapshot()["transfers"]) == 2


@pytest.mark.parametrize("body", [b"unexpected", b"x" * 21])
def test_unexpected_body_retains_full_allowance_and_fails(tmp_path, monkeypatch, body):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"body": body, "Content-Length": "0"}], book=book)
    with acquisition_scope(book):
        health = probe_source_routes(coverage())
    assert health[0]["status"] == "TRANSIENT_FAILURE" and len(http.calls) == 1
    assert book.snapshot()["charged_body_bytes"] == 20
    assert book.snapshot()["transfers"][0][-1] == "FAILED_UNKNOWN"
    assert body.decode() not in json.dumps(book.snapshot())


@pytest.mark.parametrize("status", [302, 405])
def test_unexpected_redirect_or_error_body_prevents_followup(tmp_path, monkeypatch, status):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"status": status, "Location": "/b", "body": b"bad",
                                  "http_error": True}], book=book)
    with acquisition_scope(book):
        assert probe_source_routes(coverage())[0]["status"] == "TRANSIENT_FAILURE"
    assert len(http.calls) == 1
    assert book.snapshot()["transfers"][0][-1] == "FAILED_UNKNOWN"


@pytest.mark.parametrize("status", [403, 405, 501, 503])
def test_http_error_never_falls_back_to_get(tmp_path, monkeypatch, status):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"status": status, "http_error": True}], book=book)
    with acquisition_scope(book):
        health = probe_source_routes(coverage())
    assert health[0]["status"] == "TRANSIENT_FAILURE"
    assert http.calls == [("HEAD", URL, 8)] and book.snapshot()["charged_body_bytes"] == 0


def test_hidden_redirect_retains_reservation(tmp_path, monkeypatch):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"url": "https://example.org/hidden"}], book=book)
    with acquisition_scope(book):
        assert probe_source_routes(coverage())[0]["status"] == "TRANSIENT_FAILURE"
    assert len(http.calls) == 1 and not http.reads
    assert book.snapshot()["charged_body_bytes"] == 20


def test_unqualified_custom_transport_marker_cannot_bypass_guard(tmp_path):
    def custom(*args): pytest.fail("unqualified custom HEAD")
    custom._accounts_acquisition = True
    with acquisition_scope(ledger(tmp_path)), pytest.raises(AcquisitionLimit, match="HEAD_PROBE_UNQUALIFIED"):
        probe_source_routes(coverage(), transport=custom)


def test_policy_required_routes_remain_unqualified_before_any_dispatch(tmp_path, monkeypatch):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [], book=book)
    source_map = coverage()
    source_map["institution_routes"].extend(coverage(request_policy_required=True)["institution_routes"])
    with acquisition_scope(book), pytest.raises(AcquisitionLimit, match="HEAD_PROBE_UNQUALIFIED"):
        probe_source_routes(source_map)
    assert not http.calls and not book.snapshot()["transfers"]


@pytest.mark.parametrize("timeout", [0, -1, True, None, float("inf")])
def test_invalid_scoped_timeout_prevents_dispatch(tmp_path, monkeypatch, timeout):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [], book=book)
    with acquisition_scope(book), pytest.raises(AcquisitionLimit, match="HEAD_PROBE_UNQUALIFIED"):
        probe_source_routes(coverage(), timeout_seconds=timeout)
    assert not http.calls


def test_head_destination_hash_only(tmp_path, monkeypatch):
    book = ledger(tmp_path)
    url = URL + "?query=private-fixture"
    mock_http(monkeypatch, [{}], book=book)
    with acquisition_scope(book):
        probe_source_routes(coverage(url))
    assert book.snapshot()["destination_sha256"][1] == hashlib.sha256(url.encode()).hexdigest()
    assert b"private-fixture" not in book.path.read_bytes()


def test_outside_scope_preserves_custom_transport_and_bounds():
    calls = []
    source_map = coverage(request_policy_required=True)
    source_map["institution_routes"] *= 3
    def custom(url, timeout):
        calls.append((url, timeout))
        return 200, url
    assert len(probe_source_routes(source_map, transport=custom, max_routes=2)) == 2
    assert calls == [(URL, 8), (URL, 8)]


def test_outside_scope_preserves_default_urllib(monkeypatch):
    calls = []
    class Reply:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def geturl(self): return URL + "/legacy"
    def open_request(request, **kwargs):
        calls.append((request.get_method(), request.full_url, kwargs["timeout"]))
        return Reply()
    monkeypatch.setattr("dragon.source_coverage.urlopen", open_request)
    health = probe_source_routes(coverage())
    assert calls == [("HEAD", URL, 8)]
    assert health[0]["final_url"] == URL + "/legacy"


def stdlib_http(monkeypatch, replies, book):
    """Real urllib redirect processing + http.client framing over local bytes."""
    from urllib.response import addinfourl
    from dragon.discovery import _validate_source_url
    calls = []
    class LocalHTTPS(HTTPSHandler):
        def https_open(self, request):
            assert book.snapshot()["transfers"][-1][-1] == "STARTED"
            calls.append((request.get_method(), request.full_url))
            wire = replies[len(calls) - 1]
            sock = SimpleNamespace(makefile=lambda *args: io.BytesIO(wire))
            response = http.client.HTTPResponse(sock, method=request.get_method())
            response.begin()
            reply = addinfourl(response, response.headers, request.full_url, response.status)
            reply.msg = response.reason
            return reply
    monkeypatch.setattr("dragon.discovery.build_opener", lambda handler: build_opener(LocalHTTPS(), handler))
    monkeypatch.setattr("dragon.discovery._validate_source_url",
                        lambda url, **kwargs: _validate_source_url(url, resolve_dns=False))
    return calls


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_real_urllib_redirect_processing_keeps_every_hop_head(tmp_path, monkeypatch, status):
    book = ledger(tmp_path)
    calls = stdlib_http(monkeypatch, [
        f"HTTP/1.1 {status} Redirect\r\nLocation: /b\r\nContent-Length: 100\r\n\r\n".encode(),
        b"HTTP/1.1 200 OK\r\nContent-Length: 999999999\r\n\r\n"], book)
    with acquisition_scope(book):
        assert probe_source_routes(coverage())[0]["status"] == "VERIFIED_WORKING"
    assert calls == [("HEAD", URL), ("HEAD", "https://example.org/b")]
    assert len(book.snapshot()["transfers"]) == 2 and book.snapshot()["charged_body_bytes"] == 0


def test_wire_body_hidden_by_stdlib_is_not_claimed_as_measured(tmp_path, monkeypatch):
    book = ledger(tmp_path)
    calls = stdlib_http(monkeypatch,
        [b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nrogue"], book)
    with acquisition_scope(book):
        assert probe_source_routes(coverage())[0]["status"] == "VERIFIED_WORKING"
    # http.client correctly suppresses HEAD entity reads. The ledger measures
    # exposed application bodies, not the server's nonconforming wire bytes.
    assert calls == [("HEAD", URL)] and book.snapshot()["charged_body_bytes"] == 0
    assert book.snapshot()["byte_scope"] == "APPLICATION_RESPONSE_BODIES_NOT_WIRE_BYTES"


@pytest.mark.parametrize("headers", [{}, {"Content-Length": "0"},
    {"Content-Length": "100000000000"}, {"Transfer-Encoding": "chunked"}])
def test_head_representation_headers_do_not_measure_transferred_body(tmp_path, monkeypatch, headers):
    book = ledger(tmp_path)
    mock_http(monkeypatch, [headers], book=book)
    with acquisition_scope(book):
        assert probe_source_routes(coverage())[0]["status"] == "VERIFIED_WORKING"
    assert book.snapshot()["charged_body_bytes"] == 0


@pytest.mark.parametrize("destination", ["http://example.org/", "https://user:secret@example.org/",
    "https://192.168.1.1/", "https://example.org:8443/"])
def test_unsafe_initial_route_prevents_reservation_and_dispatch(tmp_path, monkeypatch, destination):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [], book=book)
    with acquisition_scope(book):
        assert probe_source_routes(coverage(destination))[0]["status"] == "TRANSIENT_FAILURE"
    assert not http.calls and not book.snapshot()["transfers"]


def test_dns_private_redirect_prevents_second_dispatch(tmp_path, monkeypatch):
    from dragon.discovery import _validate_source_url
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"status": 302, "Location": "https://private.example.org/"}], book=book)
    def dns(host, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1" if host.startswith("private.") else "8.8.8.8", 443))]
    monkeypatch.setattr(socket, "getaddrinfo", dns)
    monkeypatch.setattr("dragon.discovery._validate_source_url", _validate_source_url)
    with acquisition_scope(book):
        assert probe_source_routes(coverage())[0]["status"] == "TRANSIENT_FAILURE"
    assert len(http.calls) == len(book.snapshot()["transfers"]) == 1


@pytest.mark.parametrize("status", [302, 303])
def test_missing_redirect_destination_fails_closed(tmp_path, monkeypatch, status):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"status": status}], book=book)
    with acquisition_scope(book):
        assert probe_source_routes(coverage())[0]["status"] == "TRANSIENT_FAILURE"
    assert len(http.calls) == 1


@pytest.mark.parametrize("method,local_search", [("POST", False), ("GET ", False), ("HEAD", True)])
def test_unqualified_methods_fail_before_dispatch(tmp_path, monkeypatch, method, local_search):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [], book=book)
    with acquisition_scope(book), pytest.raises(AcquisitionLimit, match="METHOD_UNQUALIFIED"):
        accounted_http(URL, 1, 20, method=method, local_search=local_search)
    assert not http.calls and not book.snapshot()["transfers"]


def test_interrupted_completion_retains_started_reservation(tmp_path, monkeypatch):
    book = ledger(tmp_path)
    mock_http(monkeypatch, [{}], book=book)
    def interrupted(*args): raise KeyboardInterrupt()
    monkeypatch.setattr(book, "finish", interrupted)
    with acquisition_scope(book), pytest.raises(KeyboardInterrupt):
        accounted_http(URL, 1, 20, method="HEAD")
    reopened = ledger(tmp_path)
    assert reopened.snapshot()["transfers"][0][2:] == (20, None, "STARTED")
    assert reopened.snapshot()["charged_body_bytes"] == 20


def test_head_and_other_fetches_compete_across_ledger_handles(tmp_path, monkeypatch):
    book = ledger(tmp_path, fetches=2)
    mock_http(monkeypatch, [{}], book=book)
    with acquisition_scope(book):
        assert probe_source_routes(coverage())[0]["status"] == "VERIFIED_WORKING"
        # Another handle represents a separate consumer of the durable ledger.
        other = ledger(tmp_path, fetches=2)
        other.finish(other.reserve("fetch", 1)[0], 1)
        assert probe_source_routes(coverage())[0]["status"] == "TRANSIENT_FAILURE"
    assert len(book.snapshot()["transfers"]) == 2
    assert book.snapshot()["charged_body_bytes"] == 1


def test_head_is_fetch_even_inside_search_route_context(tmp_path, monkeypatch):
    book = ledger(tmp_path, fetches=1)
    http = mock_http(monkeypatch, [{}], book=book)
    with acquisition_scope(book), route_kind("search"):
        assert probe_source_routes(coverage())[0]["status"] == "VERIFIED_WORKING"
        assert probe_source_routes(coverage())[0]["status"] == "TRANSIENT_FAILURE"
    assert len(http.calls) == 1
    assert book.snapshot()["transfers"][0][1] == "fetch"


def restricted_registry_routes():
    registry = yaml.safe_load((Path(__file__).resolve().parents[1] /
                               "config/source-coverage.yaml").read_text(encoding="utf-8"))
    return [route for route in registry["institution_routes"] if route.get("request_policy_required")]


@pytest.mark.parametrize("status", ["VERIFIED_WORKING", "VERIFIED_DISCOVERY_ONLY",
    "TRANSIENT_FAILURE", "STALE", "CURRENTLY_UNUSABLE", "UNKNOWN"])
def test_restricted_head_redirect_outside_selection_is_denied(tmp_path, monkeypatch, status):
    restricted = next(route for route in restricted_registry_routes() if route["route_id"] == "hcp-downloads")
    restricted["status"] = status
    source_map = coverage()
    source_map["institution_routes"].append(restricted)
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"status": 302, "Location": restricted["route_url"]}, {}], book=book)
    with acquisition_scope(book):
        health = probe_source_routes(source_map, max_routes=1)
    assert health[0]["status"] == "TRANSIENT_FAILURE"
    assert health[0]["reason"] == "ACQUISITION_HEAD_POLICY_REQUIRED"
    assert http.calls == [("HEAD", URL, 8)]
    assert book.snapshot()["transfers"][0][1:] == ("fetch", 20, 0, "COMPLETE")
    assert len(book.snapshot()["transfers"]) == 1


@pytest.mark.parametrize("restricted", restricted_registry_routes(), ids=lambda r: r["route_id"])
def test_authoritative_head_policy_cannot_be_removed_by_caller(tmp_path, monkeypatch, restricted):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"status": 307, "Location": restricted["route_url"]}, {}], book=book)
    # The caller's inventory contains no restricted route at all.
    with acquisition_scope(book):
        health = probe_source_routes(coverage(), max_routes=1)
    assert health[0]["reason"] == "ACQUISITION_HEAD_POLICY_REQUIRED"
    assert health[0]["status"] != "VERIFIED_WORKING"
    assert http.calls == [("HEAD", URL, 8)]


@pytest.mark.parametrize("destination", [
    "https://WWW.HCP.MA/downloads/", "https://www.hcp.ma:443/downloads/",
    "https://www.hcp.ma//downloads/", "https://www.hcp.ma/downloads/#section",
    "https://www.hcp.ma/downloads/?utm_source=fixture&fbclid=fixture",
    "https://WWW.HCP.MA:443//downloads/?utm_source=fixture#section",
])
def test_canonical_head_policy_matching_rejects_equivalent_urls(tmp_path, monkeypatch, destination):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"status": 303, "Location": destination}, {}], book=book)
    with acquisition_scope(book):
        health = probe_source_routes(coverage())
    assert health[0]["reason"] == "ACQUISITION_HEAD_POLICY_REQUIRED"
    assert health[0]["status"] != "VERIFIED_WORKING"
    assert http.calls == [("HEAD", URL, 8)]


def test_head_policy_includes_unselected_additional_registry_routes(tmp_path, monkeypatch):
    destination = "https://policy.example.org/بلاغات/?b=2&a=1"
    source_map = coverage()
    source_map["institution_routes"].extend(coverage(destination,
        request_policy_required=True, status="STALE")["institution_routes"])
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"status": 308,
        "Location": "https://POLICY.example.org:443/%D8%A8%D9%84%D8%A7%D8%BA%D8%A7%D8%AA/?a=1&b=2#section"}, {}], book=book)
    with acquisition_scope(book):
        health = probe_source_routes(source_map, max_routes=1)
    assert health[0]["reason"] == "ACQUISITION_HEAD_POLICY_REQUIRED"
    assert http.calls == [("HEAD", URL, 8)]


def test_multihop_head_checks_policy_before_each_destination(tmp_path, monkeypatch):
    destination = restricted_registry_routes()[0]["route_url"]
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"status": 302, "Location": "/ordinary"},
        {"status": 308, "Location": destination}, {}], book=book)
    with acquisition_scope(book):
        health = probe_source_routes(coverage())
    assert health[0]["reason"] == "ACQUISITION_HEAD_POLICY_REQUIRED"
    assert health[0]["status"] == "TRANSIENT_FAILURE"
    assert http.calls == [("HEAD", URL, 8), ("HEAD", "https://example.org/ordinary", 8)]
    assert [row[-1] for row in book.snapshot()["transfers"]] == ["COMPLETE", "COMPLETE"]


def test_head_policy_denial_is_distinct_even_when_fetch_budget_is_exhausted(tmp_path, monkeypatch):
    book = ledger(tmp_path, fetches=1)
    http = mock_http(monkeypatch, [{"status": 302,
        "Location": restricted_registry_routes()[0]["route_url"]}, {}], book=book)
    with acquisition_scope(book):
        health = probe_source_routes(coverage())
    assert health[0]["reason"] == "ACQUISITION_HEAD_POLICY_REQUIRED"
    assert len(http.calls) == len(book.snapshot()["transfers"]) == 1


def test_direct_head_cannot_omit_authoritative_policy_marker(tmp_path, monkeypatch):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{}], book=book)
    with acquisition_scope(book):
        health = probe_source_routes(coverage(restricted_registry_routes()[0]["route_url"]))
    assert health[0]["reason"] == "ACQUISITION_HEAD_POLICY_REQUIRED"
    assert health[0]["status"] != "VERIFIED_WORKING"
    assert not http.calls and not book.snapshot()["transfers"]


def test_get_hops_keep_existing_accounting_behavior(tmp_path, monkeypatch):
    monkeypatch.setattr("dragon.source_request_policy.validate_head_destination",
                        lambda *args, **kwargs: pytest.fail("HEAD policy applied to GET"))
    book = ledger(tmp_path)
    destination = restricted_registry_routes()[0]["route_url"]
    http = mock_http(monkeypatch, [{"status": 302, "Location": destination,
        "body": b"a", "Content-Length": "1"}, {"body": b"ok", "Content-Length": "2"}], book=book)
    with acquisition_scope(book):
        response = accounted_http(URL, 3, 20)
    assert response.body == b"ok" and response.url == destination
    assert http.calls == [("GET", URL, 3), ("GET", destination, 3)]
    assert book.snapshot()["charged_body_bytes"] == 3


def test_direct_accounted_head_checks_policy_without_probe_wrapper(tmp_path, monkeypatch):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{}], book=book)
    with acquisition_scope(book), pytest.raises(AcquisitionLimit, match="HEAD_POLICY_REQUIRED"):
        accounted_http(restricted_registry_routes()[0]["route_url"], 3, 20, method="HEAD")
    assert not http.calls and not book.snapshot()["transfers"]


def test_head_registry_failure_is_closed_before_dispatch(tmp_path, monkeypatch):
    from dragon.source_coverage import SourceCoverageError
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{}], book=book)
    def unavailable(*args, **kwargs):
        raise SourceCoverageError("SOURCE_COVERAGE_ROOT_INVALID")
    monkeypatch.setattr("dragon.source_coverage.load_source_coverage", unavailable)
    with acquisition_scope(book):
        health = probe_source_routes(coverage())
    assert health[0]["status"] == "TRANSIENT_FAILURE"
    assert health[0]["reason"] == "SourceCoverageError"
    assert not http.calls and not book.snapshot()["transfers"]


def test_head_transport_and_budget_failure_reasons_remain_distinct(tmp_path, monkeypatch):
    book = ledger(tmp_path, fetches=1)
    http = mock_http(monkeypatch, [TimeoutError("offline fixture")], book=book)
    with acquisition_scope(book):
        failed = probe_source_routes(coverage())[0]
        exhausted = probe_source_routes(coverage())[0]
    assert failed["status"] == exhausted["status"] == "TRANSIENT_FAILURE"
    assert failed["reason"] == "TimeoutError"
    assert exhausted["reason"] == "AcquisitionLimit"
    assert len(http.calls) == len(book.snapshot()["transfers"]) == 1


@pytest.mark.parametrize("destination", [
    "https://www.hcp.ma/%64ownloads/", "https://www.hcp.ma/download%73/",
    "https://policy.example.org/%64ownloads/", "https://policy.example.org/download%73/",
])
def test_unreserved_path_encoding_cannot_remove_head_policy(tmp_path, monkeypatch, destination):
    source_map = coverage()
    source_map["institution_routes"].extend(coverage("https://policy.example.org/downloads/",
        request_policy_required=True, status="STALE")["institution_routes"])
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"status": 302, "Location": destination}, {}], book=book)
    with acquisition_scope(book):
        health = probe_source_routes(source_map, max_routes=1)
    assert health[0]["status"] == "TRANSIENT_FAILURE"
    assert health[0]["reason"] == "ACQUISITION_HEAD_POLICY_REQUIRED"
    assert http.calls == [("HEAD", URL, 8)]
    assert book.snapshot()["transfers"][0][1:] == ("fetch", 20, 0, "COMPLETE")
    assert len(book.snapshot()["transfers"]) == 1


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("path", ["/%64ownloads/", "/x/%2e%2E/downloads/", "/downloads//../"])
def test_multihop_encoded_policy_destinations_are_denied(tmp_path, monkeypatch, status, path):
    source_map = coverage()
    source_map["institution_routes"].extend(coverage("https://policy.example.org/downloads/",
        request_policy_required=True, status="UNKNOWN")["institution_routes"])
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"status": 302, "Location": "/middle"},
        {"status": status, "Location": "https://policy.example.org" + path}, {}], book=book)
    with acquisition_scope(book):
        health = probe_source_routes(source_map, max_routes=1)
    assert health[0]["status"] == "TRANSIENT_FAILURE"
    assert health[0]["reason"] == "ACQUISITION_HEAD_POLICY_REQUIRED"
    assert http.calls == [("HEAD", URL, 8), ("HEAD", "https://example.org/middle", 8)]
    assert [row[1:] for row in book.snapshot()["transfers"]] == [("fetch", 20, 0, "COMPLETE")] * 2


@pytest.mark.parametrize("path", ["/%GG", "/%FF", "/downloads%2F", "/%2564ownloads/", "/?q=%252F"])
def test_unsupported_redirect_identity_never_dispatches(tmp_path, monkeypatch, path):
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"status": 302, "Location": "https://policy.example.org" + path}, {}], book=book)
    with acquisition_scope(book):
        health = probe_source_routes(coverage())
    assert health[0]["status"] == "TRANSIENT_FAILURE"
    assert health[0]["reason"] == "ACQUISITION_HEAD_POLICY_REQUIRED"
    assert http.calls == [("HEAD", URL, 8)]
    assert len(book.snapshot()["transfers"]) == 1


def test_permitted_encoded_head_destination_keeps_wire_url_and_accounting(tmp_path, monkeypatch):
    destination = "https://policy.example.org/%70ermitted/"
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"status": 307, "Location": destination}, {}], book=book)
    with acquisition_scope(book):
        health = probe_source_routes(coverage())
    assert health[0]["status"] == "VERIFIED_WORKING"
    assert http.calls == [("HEAD", URL, 8), ("HEAD", destination, 8)]
    assert [row[1:] for row in book.snapshot()["transfers"]] == [("fetch", 20, 0, "COMPLETE")] * 2


def test_policy_identity_correction_does_not_change_get_or_global_normalization(tmp_path, monkeypatch):
    from dragon.source_intelligence import normalize_url
    monkeypatch.setattr("dragon.source_request_policy._policy_url_identity",
                        lambda *args: pytest.fail("policy identity applied to GET"))
    destination = "https://policy.example.org/downloads%2F"
    assert normalize_url(destination) == destination
    book = ledger(tmp_path)
    http = mock_http(monkeypatch, [{"status": 302, "Location": destination},
        {"body": b"ok", "Content-Length": "2"}], book=book)
    with acquisition_scope(book):
        response = accounted_http(URL, 3, 20)
    assert response.url == destination and response.body == b"ok"
    assert http.calls == [("GET", URL, 3), ("GET", destination, 3)]
    assert book.snapshot()["charged_body_bytes"] == 2
