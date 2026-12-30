"""Durable, concurrency-safe request reservations for the proposed pilot.

This is a ledger primitive, not an HTTP client or authorization to access a
network. The pilot's guarded transport reserves before *every* dispatch.
"""

from __future__ import annotations

from datetime import datetime, timezone
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

from dragon.discovery import assess_source_url


ALLOWED_HOSTS = frozenset({"courdescomptes.ma", "hcp.ma", "tgr.gov.ma", "maroc.ma",
                           "marchespublics.gov.ma", "medias24.com", "telquel.ma",
                           "reuters.com", "apnews.com"})
MAX_REQUESTS = 24
MAX_RESPONSE_BYTES = 10_000_000
MAX_TOTAL_BYTES = 80_000_000
MAX_WINDOW_SECONDS = 1800


class PilotRequestError(ValueError):
    """An operation is outside the pilot's proposed limits."""


def validate_destination(url: str, method: str = "GET") -> None:
    if method != "GET" or not isinstance(url, str):
        raise PilotRequestError("METHOD_OR_URL_FORBIDDEN")
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
        valid_port = parts.port in (None, 443)
    except ValueError as exc:
        raise PilotRequestError("DESTINATION_FORBIDDEN") from exc
    if (parts.scheme.lower() != "https" or not valid_port or parts.username is not None
            or parts.password is not None or not any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS)
            or assess_source_url(url, resolve_dns=False).get("state") == "URL_UNSAFE"):
        raise PilotRequestError("DESTINATION_FORBIDDEN")


class PilotRequestLedger:
    """A SQLite ledger; unfinished reservations retain their byte allowance."""

    def __init__(self, path: Path, *, request_policy=None):
        self.path = Path(path)
        self.request_policy = request_policy
        with self._connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS requests (id INTEGER PRIMARY KEY, url TEXT NOT NULL, "
                       "started TEXT NOT NULL, reserved INTEGER NOT NULL, actual INTEGER, status TEXT NOT NULL, "
                       "artifact_id TEXT, receipt_sha256 TEXT)")
            columns = {row[1] for row in db.execute("PRAGMA table_info(requests)")}
            for column in ("artifact_id", "receipt_sha256"):
                if column not in columns:
                    db.execute(f"ALTER TABLE requests ADD COLUMN {column} TEXT")

    def _connect(self):
        return sqlite3.connect(str(self.path), timeout=30, isolation_level=None)

    def reserve(self, url: str, method: str = "GET") -> tuple[int, int]:
        (self.request_policy.validate_destination if self.request_policy else validate_destination)(url, method)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            now = datetime.now(timezone.utc)
            count, used, first = db.execute(
                "SELECT count(*), coalesce(sum(coalesce(actual, reserved)), 0), min(started) FROM requests"
            ).fetchone()
            policy_cap = MAX_RESPONSE_BYTES
            total_cap = MAX_TOTAL_BYTES
            if self.request_policy:
                entries = db.execute("SELECT id,url,started,reserved,actual,status FROM requests ORDER BY id").fetchall()
                policy_cap = self.request_policy.authorize(url, method, entries, now)
                total_cap = min(total_cap, self.request_policy.maximum_total_bytes)
            if count >= MAX_REQUESTS:
                raise PilotRequestError("REQUEST_LIMIT")
            if first and not 0 <= (now - datetime.fromisoformat(first)).total_seconds() < MAX_WINDOW_SECONDS:
                raise PilotRequestError("WINDOW_EXPIRED")
            allowance = min(MAX_RESPONSE_BYTES, policy_cap, total_cap - used)
            if allowance <= 0:
                raise PilotRequestError("BYTE_LIMIT")
            cursor = db.execute("INSERT INTO requests(url, started, reserved, status) VALUES(?,?,?,?)",
                                (url, now.isoformat(), allowance, "STARTED"))
            request_id = cursor.lastrowid
            db.execute("COMMIT")
            return request_id, allowance

    def check_window(self) -> None:
        with self._connect() as db:
            first = db.execute("SELECT min(started) FROM requests").fetchone()[0]
        now = datetime.now(timezone.utc)
        if self.request_policy:
            self.request_policy.check_window(now)
        if not first or not 0 <= (now - datetime.fromisoformat(first)).total_seconds() < MAX_WINDOW_SECONDS:
            raise PilotRequestError("WINDOW_EXPIRED")

    def finish(self, request_id: int, actual_bytes: int, status: str, reference: dict | None = None) -> None:
        if type(actual_bytes) is not int or actual_bytes < 0 or status not in {"COMPLETE", "FAILED"}:
            raise PilotRequestError("RESULT_INVALID")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT reserved, status FROM requests WHERE id=?", (request_id,)).fetchone()
            if not row or row[1] != "STARTED" or actual_bytes > row[0]:
                raise PilotRequestError("RESULT_INVALID")
            db.execute("UPDATE requests SET actual=?, status=?, artifact_id=?, receipt_sha256=? WHERE id=?",
                       (actual_bytes, status, (reference or {}).get("artifact_id"),
                        (reference or {}).get("receipt_sha256"), request_id))
            db.execute("COMMIT")

    def fail_unknown(self, request_id: int) -> None:
        """Record a terminal transport failure without guessing partial bytes.

        NULL actual retains the full reservation in the aggregate budget.
        """
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cursor = db.execute(
                "UPDATE requests SET status='FAILED_UNKNOWN' WHERE id=? AND status='STARTED'",
                (request_id,))
            if cursor.rowcount != 1:
                raise PilotRequestError("RESULT_INVALID")
            db.execute("COMMIT")

    def entries(self) -> list[tuple]:
        with self._connect() as db:
            return db.execute("SELECT id,url,started,reserved,actual,status FROM requests ORDER BY id").fetchall()

    def captures(self) -> list[tuple]:
        with self._connect() as db:
            return db.execute("SELECT id,artifact_id,receipt_sha256 FROM requests WHERE artifact_id IS NOT NULL ORDER BY id").fetchall()
