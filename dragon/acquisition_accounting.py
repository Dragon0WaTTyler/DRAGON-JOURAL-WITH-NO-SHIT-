"""Explicit host-acquisition reservations, independent of executor action budgets.

This opt-in scope is neither network authorization nor a provider cost limit.
Unknown/partial transfers retain their complete reservation. Browser traffic is
blocked in this scope until a child-process accounting interface is qualified.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import threading
import hashlib
from types import MappingProxyType

from dragon.discovery import DiscoveryError


class AcquisitionLimit(DiscoveryError):
    def __init__(self, code):
        super().__init__(code, code)


class AcquisitionLedger:
    def __init__(self, path: Path, *, searches: int, fetches: int,
                 response_bytes: int, total_bytes: int):
        limits = dict(search=searches, fetch=fetches, response_bytes=response_bytes,
                      total_bytes=total_bytes)
        ceilings = dict(search=12, fetch=24, response_bytes=10_000_000, total_bytes=80_000_000)
        if any(type(v) is not int or not 0 < v <= ceilings[k] for k, v in limits.items()):
            raise AcquisitionLimit("ACQUISITION_LIMITS_INVALID")
        self.path = Path(path).resolve()
        self.limits = MappingProxyType(limits)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS limits (name TEXT PRIMARY KEY, value INTEGER NOT NULL)")
            existing = dict(db.execute("SELECT name,value FROM limits"))
            if existing and existing != limits:
                raise AcquisitionLimit("ACQUISITION_LIMITS_CHANGED")
            if not existing:
                db.executemany("INSERT INTO limits VALUES (?,?)", limits.items())
            db.execute("CREATE TABLE IF NOT EXISTS transfers (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, "
                       "started TEXT NOT NULL, reserved INTEGER NOT NULL, actual INTEGER, status TEXT NOT NULL)")
            if "destination_sha256" not in {row[1] for row in db.execute("PRAGMA table_info(transfers)")}:
                db.execute("ALTER TABLE transfers ADD COLUMN destination_sha256 TEXT")
            db.execute("CREATE TABLE IF NOT EXISTS provider_boundary (id INTEGER PRIMARY KEY CHECK(id=1), status TEXT NOT NULL)")
            db.execute("COMMIT")

    def _connect(self):
        return sqlite3.connect(str(self.path), timeout=30, isolation_level=None)

    def reserve(self, kind, maximum, *, destination=None):
        if kind not in {"search", "fetch"} or type(maximum) is not int or maximum <= 0:
            raise AcquisitionLimit("ACQUISITION_REQUEST_INVALID")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            count = db.execute("SELECT count(*) FROM transfers WHERE kind=?", (kind,)).fetchone()[0]
            used = db.execute("SELECT coalesce(sum(coalesce(actual,reserved)),0) FROM transfers").fetchone()[0]
            if count >= self.limits[kind]:
                raise AcquisitionLimit("ACQUISITION_" + kind.upper() + "_LIMIT")
            allowance = min(maximum, self.limits["response_bytes"], self.limits["total_bytes"] - used)
            if allowance <= 0:
                raise AcquisitionLimit("ACQUISITION_BYTE_LIMIT")
            identity = db.execute("INSERT INTO transfers(kind,started,reserved,status,destination_sha256) VALUES (?,?,?,?,?)",
                (kind, datetime.now(timezone.utc).isoformat(), allowance, "STARTED",
                 hashlib.sha256(destination.encode("utf-8")).hexdigest() if destination is not None else None)).lastrowid
            db.execute("COMMIT")
            return identity, allowance

    def finish(self, identity, actual=None):
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT reserved,status FROM transfers WHERE id=?", (identity,)).fetchone()
            if (not row or row[1] != "STARTED" or actual is not None
                    and (type(actual) is not int or not 0 <= actual <= row[0])):
                raise AcquisitionLimit("ACQUISITION_RESULT_INVALID")
            db.execute("UPDATE transfers SET actual=?,status=? WHERE id=?",
                (actual, "COMPLETE" if actual is not None else "FAILED_UNKNOWN", identity))
            db.execute("COMMIT")

    def snapshot(self):
        with self._connect() as db:
            rows = db.execute("SELECT id,kind,reserved,actual,status FROM transfers ORDER BY id").fetchall()
            provider = db.execute("SELECT status FROM provider_boundary WHERE id=1").fetchone()
            destinations = dict(db.execute("SELECT id,destination_sha256 FROM transfers"))
        return {"limits": dict(self.limits), "transfers": rows,
                "charged_body_bytes": sum(row[3] if row[3] is not None else row[2] for row in rows),
                "destination_sha256": destinations,
                "byte_scope": "APPLICATION_RESPONSE_BODIES_NOT_WIRE_BYTES",
                "remote_provider_requests": "NOT_ESTABLISHED",
                "local_provider_invocations": 1 if provider else 0,
                "provider_status": provider[0] if provider else "NOT_INVOKED",
                "financial_ceiling": "NOT_ESTABLISHED"}

    @contextmanager
    def provider_boundary(self):
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT count(*) FROM transfers WHERE status='STARTED'").fetchone()[0]:
                raise AcquisitionLimit("ACQUISITION_TRANSFERS_UNFINISHED")
            if db.execute("SELECT count(*) FROM provider_boundary").fetchone()[0]:
                raise AcquisitionLimit("ACQUISITION_PROVIDER_ALREADY_INVOKED")
            db.execute("INSERT INTO provider_boundary VALUES (1,'STARTED')")
            db.execute("COMMIT")
        status = "FAILED_UNKNOWN"
        try:
            yield
            status = "RETURNED_NOT_ACCEPTED"
        finally:
            with self._connect() as db:
                db.execute("UPDATE provider_boundary SET status=? WHERE id=1", (status,))


_lock = threading.RLock()
_active = None  # Process-wide so worker threads cannot silently lose the scope.
_route = threading.local()


def active_ledger():
    with _lock:
        return _active


@contextmanager
def acquisition_scope(ledger):
    global _active
    if type(ledger) is not AcquisitionLedger:
        raise AcquisitionLimit("ACQUISITION_LEDGER_INVALID")
    with _lock:
        if _active is not None:
            raise AcquisitionLimit("ACQUISITION_SCOPE_ALREADY_ACTIVE")
        _active = ledger
    try:
        yield ledger
    finally:
        with _lock:
            _active = None


@contextmanager
def route_kind(kind):
    prior = getattr(_route, "kind", "fetch")
    _route.kind = kind
    try:
        yield
    finally:
        _route.kind = prior


def transfer(call, maximum, *, kind=None, destination=None):
    ledger = active_ledger()
    if ledger is None:
        return call(maximum)
    identity, allowance = ledger.reserve(kind or getattr(_route, "kind", "fetch"), maximum, destination=destination)
    try:
        result = call(allowance)
        if len(result.body) > allowance or getattr(result, "redirect_count", 0):
            raise AcquisitionLimit("ACQUISITION_TRANSFER_UNACCOUNTED")
    except BaseException:
        ledger.finish(identity)
        raise
    ledger.finish(identity, len(result.body))
    return result


def fetch_transport(transport, url, timeout, maximum, *, kind="fetch"):
    # Only built-in transports carry this marker; they reserve each HTTP hop.
    with route_kind(kind):
        if getattr(transport, "_accounts_acquisition", False):
            return transport(url, timeout, maximum)
        return transfer(lambda cap: transport(url, timeout, cap), maximum, kind=kind, destination=url)


def require_accountable_browser():
    if active_ledger() is not None:
        raise AcquisitionLimit("ACQUISITION_BROWSER_ACCOUNTING_UNQUALIFIED")


def write_active_accounting(run_dir):
    ledger = active_ledger()
    if ledger is not None:
        from dragon.state import atomic_write_json
        path = Path(run_dir) / "acquisition-accounting.json"
        atomic_write_json(path, ledger.snapshot())
        return path
    return None
