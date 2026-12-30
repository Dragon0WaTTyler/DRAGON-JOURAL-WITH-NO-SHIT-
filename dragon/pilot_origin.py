"""Auditable, bounded human origin review; never an evidence qualification override."""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
import re
from pathlib import Path
from uuid import uuid4

from dragon.pilot_evidence import PilotEvidenceStore, PilotEvidenceError, _publish_once


class OriginReviewError(ValueError):
    pass


def _canonical(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _review_checks(review: dict, store: PilotEvidenceStore, authorized_reviewers: set[str]) -> None:
    if not isinstance(review, dict) or review.get("decision") != "INDEPENDENT_ORIGIN_SUPPORTED":
        raise OriginReviewError("REVIEW_DECISION_INVALID")
    reviewer = review.get("reviewer")
    if not isinstance(reviewer, str) or not reviewer.strip() or reviewer not in authorized_reviewers:
        raise OriginReviewError("REVIEWER_NOT_AUTHORIZED")
    if not isinstance(review.get("authorization_reference"), str) or len(review["authorization_reference"].strip()) < 8:
        raise OriginReviewError("REVIEW_AUTHORIZATION_MISSING")
    if not isinstance(review.get("claim"), str) or len(review["claim"].strip()) < 12:
        raise OriginReviewError("REVIEW_CLAIM_MISSING")
    if not isinstance(review.get("rationale"), str) or len(review["rationale"].strip()) < 40:
        raise OriginReviewError("REVIEW_REASON_MISSING")
    try:
        stamp = datetime.fromisoformat(review.get("reviewed_at", "").replace("Z", "+00:00"))
        if stamp.tzinfo is None or stamp.utcoffset() is None:
            raise ValueError("timezone required")
    except (ValueError, TypeError, AttributeError) as exc:
        raise OriginReviewError("REVIEW_TIMESTAMP_INVALID") from exc
    subject = review.get("subject")
    origin = review.get("origin_evidence")
    if not isinstance(subject, dict) or not isinstance(origin, dict):
        raise OriginReviewError("REVIEW_CITATIONS_MISSING")
    if subject.get("reference") == origin.get("reference"):
        raise OriginReviewError("REVIEW_REQUIRES_SEPARATE_ORIGIN_EVIDENCE")
    try:
        for citation in (subject, origin):
            store.verify_passage(citation.get("reference"), citation.get("passage"), citation.get("locator"))
        subject_receipt, _ = store.verify_capture(subject["reference"])
        origin_receipt, _ = store.verify_capture(origin["reference"])
        if subject_receipt["body_sha256"] == origin_receipt["body_sha256"]:
            raise OriginReviewError("REVIEW_REQUIRES_SEPARATE_ORIGIN_EVIDENCE")
    except (PilotEvidenceError, KeyError, TypeError, OSError, UnicodeError) as exc:
        raise OriginReviewError("REVIEW_CITATION_INVALID") from exc


def record_origin_review(directory: Path, review: dict, store: PilotEvidenceStore,
                         authorized_reviewers: set[str]) -> dict:
    """Persist a human-authored review. This checks attribution, not identity authentication."""
    _review_checks(review, store, authorized_reviewers)
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise OriginReviewError("REVIEW_DIRECTORY_UNSAFE")
    data = _canonical(review)
    if len(data) > 100_000:
        raise OriginReviewError("REVIEW_TOO_LARGE")
    identifier = uuid4().hex
    _publish_once(root / f"{identifier}.origin-review.json", data)
    return {"review_id": identifier, "review_sha256": hashlib.sha256(data).hexdigest()}


def verify_origin_review(directory: Path, reference: dict, store: PilotEvidenceStore,
                         authorized_reviewers: set[str]) -> dict:
    identifier = reference.get("review_id") if isinstance(reference, dict) else None
    digest = reference.get("review_sha256") if isinstance(reference, dict) else None
    if not isinstance(identifier, str) or not re.fullmatch(r"[0-9a-f]{32}", identifier) or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise OriginReviewError("REVIEW_REFERENCE_INVALID")
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise OriginReviewError("REVIEW_DIRECTORY_UNSAFE")
    path = root / f"{identifier}.origin-review.json"
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 100_000:
        raise OriginReviewError("REVIEW_FILE_MISSING_OR_UNSAFE")
    try:
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise OriginReviewError("REVIEW_HASH_MISMATCH")
        review = json.loads(data)
    except (OSError, ValueError, UnicodeError) as exc:
        if isinstance(exc, OriginReviewError):
            raise
        raise OriginReviewError("REVIEW_READ_FAILED") from exc
    _review_checks(review, store, authorized_reviewers)
    return review
