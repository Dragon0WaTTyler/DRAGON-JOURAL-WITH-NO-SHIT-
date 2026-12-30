from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import socket
import sqlite3

import pytest

from dragon.pilot_request_ledger import PilotRequestError, PilotRequestLedger


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("Network access forbidden in offline tests")
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    monkeypatch.setattr(socket.socket, "connect", blocked)


def test_concurrent_reservations_cannot_exceed_24(tmp_path):
    path = tmp_path / "ledger.db"
    PilotRequestLedger(path)
    def reserve(_):
        ledger = PilotRequestLedger(path)
        try:
            request_id, _ = ledger.reserve("https://hcp.ma/a")
            ledger.finish(request_id, 1, "COMPLETE")
            return True
        except PilotRequestError:
            return False
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(reserve, range(40))) == 24
    entries = PilotRequestLedger(path).entries()
    assert len(entries) == 24
    assert all(row[-1] == "COMPLETE" for row in entries)


@pytest.mark.parametrize("url,method", [
    ("http://hcp.ma/", "GET"), ("https://hcp.ma.evil.example/", "GET"),
    ("https://user@hcp.ma/", "GET"), ("https://hcp.ma:8443/", "GET"),
    ("https://127.0.0.1/", "GET"), ("https://hcp.ma/", "POST"),
])
def test_unauthorized_destination_does_not_reserve(tmp_path, url, method):
    ledger = PilotRequestLedger(tmp_path / "ledger.db")
    with pytest.raises(PilotRequestError):
        ledger.reserve(url, method)
    assert ledger.entries() == []


def test_unfinished_reservations_keep_byte_budget(tmp_path):
    ledger = PilotRequestLedger(tmp_path / "ledger.db")
    for _ in range(8):
        ledger.reserve("https://www.hcp.ma/a")
    with pytest.raises(PilotRequestError, match="BYTE_LIMIT"):
        ledger.reserve("https://www.hcp.ma/a")
    assert len(ledger.entries()) == 8


def test_finished_request_cannot_be_rewritten_or_exceed_allowance(tmp_path):
    ledger = PilotRequestLedger(tmp_path / "ledger.db")
    request_id, allowance = ledger.reserve("https://hcp.ma/a")
    with pytest.raises(PilotRequestError):
        ledger.finish(request_id, allowance + 1, "COMPLETE")
    ledger.finish(request_id, 3, "FAILED")
    with pytest.raises(PilotRequestError):
        ledger.finish(request_id, 0, "COMPLETE")


@pytest.mark.parametrize("minutes", [-31, 1])
def test_dispatch_rechecks_time_window_and_fails_on_clock_reversal(tmp_path, minutes):
    path = tmp_path / "ledger.db"
    ledger = PilotRequestLedger(path)
    ledger.reserve("https://hcp.ma/a")
    with sqlite3.connect(path) as db:
        db.execute("UPDATE requests SET started=?", ((datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat(),))
    with pytest.raises(PilotRequestError, match="WINDOW_EXPIRED"):
        ledger.check_window()
    with pytest.raises(PilotRequestError, match="WINDOW_EXPIRED"):
        ledger.reserve("https://hcp.ma/b")
