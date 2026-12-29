"""The only adapter exposed to a pilot research round."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
from threading import Lock
from uuid import uuid4

from dragon.deep_research_executor import ResearchExecutorError
from dragon.pilot_adapter import PilotResearchAdapter
from dragon.pilot_evidence import PilotEvidenceError, _publish_once
from dragon.pilot_qualification import qualify_pilot_evidence
from dragon.pilot_transport import PilotTransport


def _bytes(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _gate(raw, action, store, review_directory, reviews, authorized_reviewers):
    if raw.get("result_type") == "DEAD_END":
        return {"eligible": False, "state": "ACQUISITION_FAILED"}, deepcopy(raw)
    if action.get("discovery_only") is True:
        try:
            store.verify_extraction(raw.get("pilot_capsule"))
            return {"eligible": False, "state": "DISCOVERY_ONLY"}, deepcopy(raw)
        except (PilotEvidenceError, OSError, TypeError, ValueError):
            return {"eligible": False, "state": "CAPSULE_UNVERIFIED"}, {"result_type": "DEAD_END", "reason": "PILOT_CAPSULE_UNVERIFIED"}
    key = (raw.get("pilot_capsule") or {}).get("artifact_id")
    decision = qualify_pilot_evidence(raw, action, store, review_directory=review_directory,
        review_reference=reviews.get(key), authorized_reviewers=authorized_reviewers)
    safe = deepcopy(raw) if decision["eligible"] else {"result_type": "DEAD_END", "reason": "PILOT_" + decision["state"]}
    # A failed claim review does not erase verified retrieval/navigation data.
    # The executor's explicit discovery marker prevents evidence promotion.
    if not decision["eligible"] and decision["state"] in {"REQUESTED_CLAIM_REQUIRED", "CLAIM_SUPPORT_UNRESOLVED", "NATIVE_QUALIFICATION_NOT_PASSED", "INDEPENDENT_ORIGIN_REVIEW_REQUIRED", "DEPENDENT_ORIGIN", "DEPENDENCE_OR_ATTRIBUTION_REQUIRES_RESOLUTION"}:
        store.verify_extraction(raw.get("pilot_capsule"))
        safe = {**deepcopy(raw), "pilot_discovery_only": True, "pilot_qualification_state": decision["state"]}
    return decision, safe


class PilotGateAdapter:
    """Record real adapter results and prevent unqualified promotion."""
    search_available = False
    def __init__(self, transport: PilotTransport, records: Path, *, review_directory: Path,
                 reviews: dict | None = None, authorized_reviewers=frozenset()):
        self._adapter = PilotResearchAdapter(transport)
        self.store = transport.store
        self.records = Path(records)
        self.review_directory = Path(review_directory)
        self.reviews = deepcopy(reviews or {})
        self.authorized_reviewers = frozenset(authorized_reviewers)
        self.references: list[dict] = []
        self._lock = Lock()
        if self.records.is_symlink() or not self.records.is_dir():
            raise ValueError("PILOT_RECORD_DIRECTORY_UNSAFE")

    def execute(self, action: dict) -> list[dict]:
        try:
            raw_results = self._adapter.execute(action)
        except ResearchExecutorError as exc:
            raw_results = [{"result_type": "DEAD_END", "reason": str(exc)}]
        forwarded = []
        for raw in raw_results:
            decision, safe = _gate(raw, action, self.store, self.review_directory,
                                   self.reviews, self.authorized_reviewers)
            record = {"action": action, "raw": raw, "decision": decision, "forwarded": safe}
            data = _bytes(record)
            if len(data) > 50_000_000:
                raise ResearchExecutorError("PILOT_RECORD_TOO_LARGE")
            identifier = uuid4().hex
            _publish_once(self.records / f"{identifier}.json", data)
            reference = {"record_id": identifier, "sha256": hashlib.sha256(data).hexdigest()}
            with self._lock:
                self.references.append(reference)
            forwarded.append(safe)
        return forwarded


class PilotReplayAdapter:
    """Replay only pinned acquisition records; never instantiate a transport."""
    def __init__(self, store, records: Path, references: list[dict], *, review_directory: Path,
                 reviews: dict | None = None, authorized_reviewers=frozenset()):
        self.store, self.records = store, Path(records)
        self.review_directory = Path(review_directory)
        self.reviews, self.authorized_reviewers = deepcopy(reviews or {}), frozenset(authorized_reviewers)
        self.by_action = {}
        if self.records.is_symlink() or not self.records.is_dir():
            raise ValueError("PILOT_RECORD_DIRECTORY_UNSAFE")
        for reference in references:
            identifier, expected = reference.get("record_id"), reference.get("sha256")
            if not isinstance(identifier, str) or not re.fullmatch(r"[0-9a-f]{32}", identifier) or not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
                raise ValueError("PILOT_RECORD_REFERENCE_INVALID")
            path = self.records / f"{identifier}.json"
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 50_000_000:
                raise ValueError("PILOT_RECORD_MISSING_OR_UNSAFE")
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != expected:
                raise ValueError("PILOT_RECORD_HASH_MISMATCH")
            record = json.loads(data)
            action_id = record.get("action", {}).get("action_id")
            if not action_id or action_id in self.by_action:
                raise ValueError("PILOT_RECORD_ACTION_INVALID")
            self.by_action[action_id] = record

    def execute(self, action: dict) -> list[dict]:
        record = self.by_action.get(action.get("action_id"))
        # The production executor adds this telemetry after calling execute.
        normalized = {key: value for key, value in action.items() if key != "actual_information_gain"}
        recorded = {key: value for key, value in record["action"].items() if key != "actual_information_gain"} if record else {}
        if not record or recorded != normalized:
            changed = sorted(key for key in set(recorded) | set(normalized)
                             if key not in recorded or key not in normalized or recorded.get(key) != normalized.get(key))
            return [{"result_type": "DEAD_END", "reason": "PILOT_REPLAY_ACTION_MISSING_OR_CHANGED:" + ",".join(changed)}]
        _, safe = _gate(record["raw"], normalized, self.store, self.review_directory,
                        self.reviews, self.authorized_reviewers)
        return [safe]
