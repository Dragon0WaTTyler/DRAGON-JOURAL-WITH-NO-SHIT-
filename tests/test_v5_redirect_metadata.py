"""Offline metadata provenance checks; synthetic responses are not live evidence."""
import hashlib
import json
import socket

import pytest

from dragon.discovery import DiscoveryError
from dragon.pilot_evidence import PilotEvidenceError, PilotEvidenceStore, _redirect_metadata
from dragon.pilot_request_ledger import PilotRequestLedger
from dragon.pilot_transport import HopResponse, PilotTransport


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("network forbidden in redirect metadata tests")
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)


@pytest.mark.parametrize("location,state,destination", [
    ("/next", "SAME_HOST", "https://hcp.ma/next"),
    ("../notice", "SAME_HOST", "https://hcp.ma/notice"),
    ("https://HCP.MA/next", "SAME_HOST", "https://hcp.ma/next"),
    ("//www.hcp.ma/next", "CROSS_HOST", "https://www.hcp.ma/next"),
    ("https://unapproved.example/notice", "CROSS_HOST", "https://unapproved.example/notice"),
    ("http://hcp.ma/notice", "SAME_HOST", "http://hcp.ma/notice"),
    (None, "MISSING", None), ("", "MISSING", None),
    ("https://", "MALFORMED", None), ("javascript:alert(1)", "MALFORMED", None),
    ("https://hcp.ma:bad/path", "MALFORMED", None),
    ("https://hcp.ma:99999/path", "MALFORMED", None),
    ("https://[broken/path", "MALFORMED", None),
    ("https://bad..example/path", "MALFORMED", None),
    ("/next\r\nSet-Cookie: secret", "MALFORMED", None),
    ("/next%0d%0aCookie:secret", "MALFORMED", None),
    ("/next\\secret", "MALFORMED", None), ("/%zz", "MALFORMED", None),
    ("/" + "a" * 8192, "MALFORMED", None),
])
def test_local_destination_classification(location, state, destination):
    metadata = _redirect_metadata("https://hcp.ma/a/start", location)
    assert metadata["state"] == state
    assert metadata["destination"] == destination


def test_sensitive_components_are_omitted_without_losing_host_relationship():
    value = _redirect_metadata("https://hcp.ma/start", "https://alice:password@hcp.ma/notice?token=secret&cookie=session#private")
    assert value == {"format": "SANITIZED_HTTP_LOCATION_V1", "state": "SAME_HOST",
                     "destination": "https://hcp.ma/notice", "redacted_components": ["USERINFO", "QUERY", "FRAGMENT"]}
    assert all(secret not in json.dumps(value) for secret in ("alice", "password", "secret", "session", "private"))
    assert _redirect_metadata("https://hcp.ma/start?secret=base", "?token=new")["destination"] == "https://hcp.ma/start"


@pytest.mark.parametrize("location,state", [("/notice?token=secret", "SAME_HOST"),
    ("https://outside.example/notice", "CROSS_HOST"), (None, "MISSING"), ("https://[bad", "MALFORMED")])
def test_default_transport_preserves_metadata_before_denial_without_following(tmp_path, location, state):
    store = PilotEvidenceStore(tmp_path / "capsules")
    ledger = PilotRequestLedger(tmp_path / "ledger.db")
    transport = PilotTransport(ledger, store)
    calls = []
    original = b"original redirect response\x00\xff"
    def dispatch(url, *_):
        calls.append(url)
        return HopResponse(302, "text/html", "identity", original, location)
    transport._dispatch = dispatch
    with pytest.raises(DiscoveryError, match="REDIRECT_FORBIDDEN"):
        transport.fetch("https://hcp.ma/start", 5, 1000)
    assert calls == ["https://hcp.ma/start"]
    assert len(ledger.entries()) == len(ledger.captures()) == 1
    _, aid, sha = ledger.captures()[0]
    ref = {"artifact_id": aid, "receipt_sha256": sha}
    receipt, body = store.verify_capture(ref, require_qualifying_response=False)
    assert body == original and receipt["body_sha256"] == hashlib.sha256(original).hexdigest()
    assert receipt["redirect_response"]["state"] == state
    assert "secret" not in json.dumps(receipt) and receipt["redirects"] == []
    with pytest.raises(PilotEvidenceError, match="RESPONSE_NOT_QUALIFIABLE"):
        store.verify_capture(ref)
    path = store.root / (aid + ".response.json")
    receipt["redirect_response"]["destination"] = "https://hcp.ma/tampered"
    path.write_text(json.dumps(receipt), encoding="utf-8")
    with pytest.raises(PilotEvidenceError, match="CAPSULE_RECEIPT_HASH_MISMATCH"):
        store.verify_capture(ref, require_qualifying_response=False)


def test_historical_receipt_without_location_remains_readable_and_unchanged(tmp_path):
    store = PilotEvidenceStore(tmp_path / "capsules")
    aid = "a" * 32
    receipt = {"schema_version": 1, "artifact_id": aid, "status": 302, "bytes": 0,
               "body_sha256": hashlib.sha256(b"").hexdigest(), "content_encoding": "identity"}
    data = (json.dumps(receipt) + "\n").encode()
    path = store.root / (aid + ".response.json")
    path.write_bytes(data)
    (store.root / (aid + ".body")).write_bytes(b"")
    stored, body = store.verify_capture({"artifact_id": aid, "receipt_sha256": hashlib.sha256(data).hexdigest()}, require_qualifying_response=False)
    assert "redirect_response" not in stored and path.read_bytes() == data and body == b""


def test_nonredirect_does_not_record_unrelated_location(tmp_path):
    store = PilotEvidenceStore(tmp_path / "capsules")
    ref = store.capture(body=b"document", requested_url="https://hcp.ma/notice", final_url="https://hcp.ma/notice",
        redirects=[], retrieved_at="2026-12-11T20:00:00Z", content_type="text/html", status=200,
        location="https://alice:secret@outside.example/?cookie=private")
    receipt, _ = store.verify_capture(ref)
    assert "redirect_response" not in receipt and "secret" not in json.dumps(receipt)


def test_redaction_cannot_make_a_forbidden_destination_authorized(tmp_path):
    store = PilotEvidenceStore(tmp_path / "capsules")
    ledger = PilotRequestLedger(tmp_path / "ledger.db")
    transport = PilotTransport(ledger, store, allow_redirects=True)
    calls = []
    def dispatch(url, *_):
        calls.append(url)
        return HopResponse(302, "text/html", "identity", b"redirect", "https://user:password@hcp.ma/notice?token=secret")
    transport._dispatch = dispatch
    with pytest.raises(DiscoveryError, match="DESTINATION_FORBIDDEN"):
        transport.fetch("https://hcp.ma/start", 5, 100)
    assert calls == ["https://hcp.ma/start"]
    _, aid, sha = ledger.captures()[0]
    receipt, _ = store.verify_capture({"artifact_id": aid, "receipt_sha256": sha}, require_qualifying_response=False)
    assert receipt["redirect_response"]["destination"] == "https://hcp.ma/notice"
    assert "password" not in json.dumps(receipt) and "secret" not in json.dumps(receipt)
