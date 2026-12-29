import socket
import http.client
import ssl

import pytest

from dragon.discovery import DiscoveryError
from dragon.pilot_evidence import PilotEvidenceStore
from dragon.pilot_request_ledger import PilotRequestLedger
from dragon.pilot_transport import HopResponse, PilotTransport, _single_hop
from dragon.pilot_request_ledger import PilotRequestError
from dragon.pilot_adapter import PilotResearchAdapter
from dragon.pilot_evidence import PilotEvidenceError
from dragon.deep_research_executor import ResearchExecutorError


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("Network access forbidden in offline tests")
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    monkeypatch.setattr(socket.socket, "connect", blocked)


@pytest.fixture
def transport(tmp_path):
    # These legacy hop-policy tests explicitly opt into following authorized hops.
    return PilotTransport(PilotRequestLedger(tmp_path / "ledger.db"), PilotEvidenceStore(tmp_path / "capsules"),
                          allow_redirects=True)


def test_redirect_hops_are_reserved_and_captured(transport):
    calls = []
    def dispatch(url, timeout, limit):
        calls.append(url)
        if len(calls) == 1:
            return HopResponse(302, "text/html", "identity", b"redirect body", "/final")
        return HopResponse(200, "text/html", "identity", b"final body")
    transport._dispatch = dispatch
    response, reference, captures = transport.fetch("https://hcp.ma/start", 5, 100)
    assert calls == ["https://hcp.ma/start", "https://hcp.ma/final"]
    assert len(transport.ledger.entries()) == 2 and len(captures) == 2
    assert len(transport.ledger.captures()) == 2
    receipt, body = transport.store.verify_capture(reference)
    assert response.redirect_count == 1 and body == b"final body"
    assert receipt["redirects"] == [{"from": calls[0], "status": 302, "to": calls[1]}]
    assert transport.store.verify_capture(captures[0]["reference"], require_qualifying_response=False)[1] == b"redirect body"


def test_redirect_to_unauthorized_host_stops_before_dispatch(transport):
    calls = []
    def dispatch(url, timeout, limit):
        calls.append(url)
        return HopResponse(302, "text/html", "identity", b"", "https://evil.example/a")
    transport._dispatch = dispatch
    with pytest.raises(DiscoveryError, match="DESTINATION_FORBIDDEN"):
        transport.fetch("https://hcp.ma/", 5, 100)
    assert len(calls) == len(transport.ledger.entries()) == 1
    with pytest.raises(DiscoveryError, match="PILOT_STOPPED"):
        transport.fetch("https://hcp.ma/other", 5, 100)
    assert len(calls) == 1


def test_redirect_and_manual_retries_stop_before_request_25(transport):
    calls = []
    def dispatch(url, timeout, limit):
        calls.append(url)
        return HopResponse(302, "text/html", "identity", b"", "/again")
    transport._dispatch = dispatch
    with pytest.raises(DiscoveryError, match="REQUEST_LIMIT"):
        transport.fetch("https://hcp.ma/", 5, 100)
    assert len(calls) == len(transport.ledger.entries()) == 24
    with pytest.raises(DiscoveryError):
        transport.fetch("https://hcp.ma/", 5, 100)
    assert len(calls) == 24


def test_failed_attempt_is_counted_and_not_automatically_retried(transport):
    calls = []
    def dispatch(*args):
        calls.append(args)
        raise OSError("fixture failure")
    transport._dispatch = dispatch
    with pytest.raises(DiscoveryError) as transport_error:
        transport.fetch("https://hcp.ma/", 5, 100)
    assert transport_error.value.code == "CONNECTION_FAILED"
    with pytest.raises(DiscoveryError) as blocked:
        transport.fetch("https://hcp.ma/", 5, 100)
    assert blocked.value.code == "PILOT_SOURCE_BLOCKED"
    assert len(calls) == len(transport.ledger.entries()) == 1
    assert transport.ledger.entries()[0][-1] == "FAILED_UNKNOWN"


def test_research_adapter_captures_and_binds_before_return_and_replay(transport):
    body = b'{"description":"A sufficiently long official notice for the extraction path."}'
    transport._dispatch = lambda *_: HopResponse(200, "application/json", "identity", body)
    adapter = PilotResearchAdapter(transport)
    result = adapter.execute({"action_type": "FETCH_URL", "target": "https://hcp.ma/notice", "timeout_seconds": 5})[0]
    assert result["response_body_sha256"] == transport.store.verify_capture(result["pilot_capsule"])[0]["body_sha256"]
    passage = result["text"].splitlines()[0]
    transport.store.verify_passage(result["pilot_capsule"], passage, {"line": 1})
    (transport.store.root / (result["pilot_capsule"]["artifact_id"] + ".body")).write_bytes(b"tampered")
    with pytest.raises(PilotEvidenceError):
        transport.store.verify_passage(result["pilot_capsule"], passage, {"line": 1})


def test_pilot_adapter_rejects_search_and_browser_routes(transport):
    adapter = PilotResearchAdapter(transport)
    for action in ({"action_type": "SEARCH_DISCOVERY", "target": "https://hcp.ma/"},
                   {"action_type": "FETCH_URL", "target": "https://hcp.ma/", "extraction_route": "DYNAMIC"}):
        with pytest.raises(ResearchExecutorError):
            adapter.execute(action)
    assert transport.ledger.entries() == []


def test_real_single_hop_pins_validated_dns_and_checks_deadline_before_http(monkeypatch):
    events = []
    class FakeSocket:
        def settimeout(self, value):
            events.append(("timeout", value))
        def connect(self, address):
            events.append(("connect", address))
        def close(self):
            events.append(("socket_close",))
    class FakeTLS:
        def wrap_socket(self, raw, server_hostname):
            events.append(("tls", server_hostname))
            return raw
    class Headers:
        def get_content_type(self):
            return "text/html"
    class Response:
        status = 302
        headers = Headers()
        def getheader(self, name):
            return {"Content-Length": "4", "Location": "/next"}.get(name)
        def read(self, limit):
            return b"body"
    class Connection:
        def __init__(self, *args, **kwargs):
            self.sock = None
        def request(self, method, target, headers):
            self.connect()
            events.append(("http", method, target, headers))
        def getresponse(self):
            return Response()
        def close(self):
            events.append(("connection_close",))
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("8.8.8.8", 443))])
    monkeypatch.setattr(socket, "socket", lambda *a, **k: FakeSocket())
    monkeypatch.setattr(ssl, "create_default_context", lambda: FakeTLS())
    monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
    def check():
        events.append(("check",))
    result = _single_hop("https://hcp.ma/start?q=1", 5, 100, check)
    assert result.status == 302 and result.location == "/next" and result.body == b"body"
    assert ("connect", ("8.8.8.8", 443)) in events and ("tls", "hcp.ma") in events
    assert [entry[0] for entry in events].count("http") == 1
    assert [entry[0] for entry in events].index("http") > max(i for i, e in enumerate(events) if e[0] == "check")
    assert next(item for item in events if item[0] == "http")[1:3] == ("GET", "/start?q=1")
    events.clear()
    def expire_after_tls():
        events.append(("check",))
        if len([entry for entry in events if entry[0] == "check"]) == 2:
            raise PilotRequestError("WINDOW_EXPIRED")
    with pytest.raises(PilotRequestError, match="WINDOW_EXPIRED"):
        _single_hop("https://hcp.ma/start", 5, 100, expire_after_tls)
    assert not any(entry[0] == "http" for entry in events)


def test_real_single_hop_refuses_private_or_mixed_dns_before_connect(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [
        (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("8.8.8.8", 443)),
        (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("127.0.0.1", 443))])
    with pytest.raises(PilotRequestError, match="DNS_UNSAFE"):
        _single_hop("https://hcp.ma/", 5, 100)


def test_timeout_is_terminal_but_keeps_unknown_byte_reservation(transport):
    def timeout(*args):
        raise TimeoutError("timed out")
    transport._dispatch = timeout
    with pytest.raises(DiscoveryError) as transport_error:
        transport.fetch("https://www.maroc.ma/", 15, 100)
    assert transport_error.value.code == "TIMEOUT"
    entry = transport.ledger.entries()[0]
    assert entry[4] is None and entry[5] == "FAILED_UNKNOWN"
    assert transport.ledger.captures() == []
    # The full allowance remains charged, not zero bytes inferred from no body.
    for _ in range(7):
        transport.ledger.reserve("https://hcp.ma/")
    with pytest.raises(PilotRequestError, match="BYTE_LIMIT"):
        transport.ledger.reserve("https://hcp.ma/")


def test_http_403_is_preserved_blocks_source_and_allows_other_authorized_source(transport):
    calls = []
    def dispatch(url, timeout, limit):
        calls.append(url)
        if url == "https://medias24.com/story":
            return HopResponse(403, "text/html", "identity", b"restricted")
        return HopResponse(200, "text/html", "identity", b"a valid public page with enough content")
    transport._dispatch = dispatch
    response, denied_ref, captures = transport.fetch("https://medias24.com/story", 5, 100)
    assert response.status == 403
    assert transport.store.verify_capture(denied_ref, require_qualifying_response=False)[1] == b"restricted"
    assert transport.stop_reason is None
    assert transport.source_failures[-1]["reason"] == "HTTP_403_SOURCE_BLOCKED"
    with pytest.raises(DiscoveryError) as blocked:
        transport.fetch("https://medias24.com/another-path", 5, 100)
    assert blocked.value.code == "PILOT_SOURCE_BLOCKED"
    assert calls == ["https://medias24.com/story"]
    response, _, _ = transport.fetch("https://telquel.ma/story", 5, 100)
    assert response.status == 200
    assert len(transport.ledger.entries()) == 2
    assert len(transport.ledger.captures()) == 2
    assert transport.stop_reason is None


def test_previously_denied_source_is_blocked_without_dispatch(tmp_path):
    transport = PilotTransport(PilotRequestLedger(tmp_path / "ledger.db"),
        PilotEvidenceStore(tmp_path / "capsules"), initially_blocked_sources={"medias24.com"})
    calls = []
    transport._dispatch = lambda *args: calls.append(args)
    with pytest.raises(DiscoveryError) as blocked:
        transport.fetch("https://medias24.com/", 5, 100)
    assert blocked.value.code == "PILOT_SOURCE_BLOCKED"
    assert calls == [] and transport.ledger.entries() == []
    assert transport.stop_reason is None


def test_timeout_is_route_local_but_repeat_is_blocked_and_alternative_continues(transport):
    calls = []
    def dispatch(url, timeout, limit):
        calls.append(url)
        if url == "https://www.maroc.ma/slow":
            raise TimeoutError("timed out")
        return HopResponse(200, "text/html", "identity", b"alternative result")
    transport._dispatch = dispatch
    failed = PilotResearchAdapter(transport).execute({"action_type":"FETCH_URL","target":"https://www.maroc.ma/slow","timeout_seconds":2})[0]
    assert failed["reason"] == "TIMEOUT"
    with pytest.raises(DiscoveryError) as blocked:
        transport.fetch("https://www.maroc.ma/slow", 2, 100)
    assert blocked.value.code == "PILOT_SOURCE_BLOCKED"
    response, _, _ = transport.fetch("https://hcp.ma/alternative", 2, 100)
    assert response.status == 200
    assert calls == ["https://www.maroc.ma/slow", "https://hcp.ma/alternative"]
    assert transport.ledger.entries()[0][4:] == (None, "FAILED_UNKNOWN")
    assert transport.source_failures[0]["reason"] == "TIMEOUT"
    assert transport.source_failures[0]["transfer_state"] == "FAILED_UNKNOWN"
    assert transport.source_failures[0]["reserved_bytes"] == transport.ledger.entries()[0][3]
    assert transport.stop_reason is None
