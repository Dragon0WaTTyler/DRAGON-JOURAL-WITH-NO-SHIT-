"""Manually invoked, source-only pilot runner; importing it performs no I/O.

An approval reference records a separate human authorization; it is not a
substitute for obtaining that authorization. This module never invokes a model
provider, publication, delivery, scheduling, or the daily orchestrator.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.metadata
import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from dragon.deep_research_executor import apply_executor_results_to_packet, execute_research_round
from dragon.pilot_evidence import PilotEvidenceStore, _publish_once
from dragon.pilot_gate_adapter import PilotGateAdapter, PilotReplayAdapter, _bytes
from dragon.pilot_request_ledger import PilotRequestLedger
from dragon.pilot_transport import PilotTransport
from dragon.research_finality import build_research_finality, validate_research_finality
from dragon.research_recovery import build_recovery_plan
from dragon.source_intelligence import build_source_intelligence


class PilotRunError(ValueError):
    pass


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _git(repository: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repository), *args], text=True).strip()


def _common_dir(repository: Path) -> Path:
    result = Path(_git(repository, "rev-parse", "--git-common-dir"))
    return (repository / result).resolve() if not result.is_absolute() else result.resolve()


def _implementation(repository: Path) -> dict:
    files = sorted((repository / "dragon").glob("*.py"))
    return {str(path.relative_to(repository)).replace("\\", "/"): _digest(path.read_bytes()) for path in files}


def _extractor_versions() -> dict:
    versions = {}
    for distribution in ("pypdf", "trafilatura"):
        try:
            versions[distribution] = importlib.metadata.version(distribution)
        except importlib.metadata.PackageNotFoundError:
            versions[distribution] = None
    return versions


def _save_once(path: Path, data: bytes) -> dict:
    _publish_once(path, data)
    return {"path": path.name, "sha256": _digest(data), "bytes": len(data)}


class PilotRun:
    """One exclusive pilot directory, one ledger, one guarded adapter."""
    def __init__(self, repository: Path, approval_reference: str):
        self.repository = Path(repository).resolve()
        if not isinstance(approval_reference, str) or len(approval_reference.strip()) < 8:
            raise PilotRunError("SEPARATE_SOURCE_ONLY_APPROVAL_REQUIRED")
        if self.repository != Path(__file__).resolve().parent.parent:
            raise PilotRunError("PILOT_REPOSITORY_IMPLEMENTATION_MISMATCH")
        common = _common_dir(self.repository)
        parent = common / "dragon-source-pilots"
        parent.mkdir(exist_ok=True)
        if parent.is_symlink() or parent.resolve().parent != common:
            raise PilotRunError("PILOT_DIRECTORY_UNSAFE")
        approval_key = _digest(approval_reference.encode("utf-8"))
        try:
            _publish_once(parent / f"approval-{approval_key}.used", b"source-only pilot authorization consumed\n")
        except FileExistsError as exc:
            raise PilotRunError("PILOT_APPROVAL_ALREADY_USED") from exc
        self.id = uuid4().hex
        self.root = parent / self.id
        self.root.mkdir(exist_ok=False)
        self.store = PilotEvidenceStore(self.root / "capsules")
        self.records, self.reviews = self.root / "records", self.root / "reviews"
        self.records.mkdir()
        self.reviews.mkdir()
        self.ledger = PilotRequestLedger(self.root / "requests.sqlite3")
        self._transport = PilotTransport(self.ledger, self.store,
                                         initially_blocked_sources={"medias24.com"})
        self._started = False
        self.identity = {"pilot_id": self.id, "created_at": datetime.now(timezone.utc).isoformat(),
                         "approval_reference": approval_reference, "git_head": _git(self.repository, "rev-parse", "HEAD"),
                         "implementation_sha256": _digest(_bytes(_implementation(self.repository))),
                         "python_version": sys.version, "extractor_versions": _extractor_versions(),
                         "scope": "SOURCE_ONLY_NO_PROVIDER_NO_PUBLICATION"}
        _save_once(self.root / "identity.json", _bytes(self.identity))

    def run(self, *, rounds: list[dict], config: dict, packet: dict, coverage: dict, readiness: dict,
            targeting: dict | None = None, closed_at: str | None = None) -> dict:
        if self._started:
            raise PilotRunError("PILOT_ALREADY_STARTED")
        if packet.get("sources"):
            raise PilotRunError("PILOT_PREEXISTING_EVIDENCE_FORBIDDEN")
        self._started = True
        inputs = deepcopy({"rounds": rounds, "config": config, "packet": packet, "coverage": coverage,
                           "readiness": readiness, "targeting": targeting, "closed_at": closed_at})
        input_ref = _save_once(self.root / "inputs.json", _bytes(inputs))
        adapter = PilotGateAdapter(self._transport, self.records, review_directory=self.reviews)
        outputs = {"status": "INCOMPLETE", "executions": [], "finality_state": "NOT_RUN"}
        try:
            updated_packet = deepcopy(packet)
            for round_input in rounds:
                execution = execute_research_round(round_input["job"], adapter, config,
                                                   actions=round_input["actions"])
                outputs["executions"].append(execution)
                updated_packet = apply_executor_results_to_packet(updated_packet, execution)
                if self._transport.stop_reason:
                    break
            intelligence = build_source_intelligence(updated_packet)
            recovery = build_recovery_plan(updated_packet, intelligence, coverage, readiness,
                                           mandatory_research_lanes=("ACCOUNTABILITY", "SERVICE"))
            outputs.update(packet=updated_packet, source_intelligence=intelligence, recovery=recovery)
            outputs["source_failures"] = deepcopy(self._transport.source_failures)
            if targeting is not None and closed_at is not None:
                epochs = [{"epoch": 1, "state": {"jobs": []}, "execution":
                           {"status": "EXECUTED", "jobs": outputs["executions"]}}]
                finality = build_research_finality(updated_packet, targeting=targeting, epochs=epochs,
                                                   config=config, closed_at=closed_at)
                outputs["native_finality"] = finality
                outputs["native_finality_errors"] = validate_research_finality(finality, updated_packet)
                outputs["finality_state"] = "RECORDED_NATIVE_RESULT"
            else:
                outputs["finality_state"] = "NOT_RUN_MISSING_TRUTHFUL_INPUTS"
            if self._transport.stop_reason:
                outputs["status"] = "STOPPED"
                outputs["stop_reason"] = self._transport.stop_reason
            else:
                outputs["status"] = "ACQUISITION_FINISHED_NOT_ACCEPTED"
        except Exception as exc:
            outputs["failure"] = {"type": type(exc).__name__, "message": str(exc)[:500]}
        output_ref = _save_once(self.root / "outputs.json", _bytes(outputs))
        ledger_data = {"requests": self.ledger.entries(), "captures": self.ledger.captures()}
        ledger_ref = _save_once(self.root / "ledger.json", _bytes(ledger_data))
        last_request = max((datetime.fromisoformat(row[2]) for row in ledger_data["requests"]),
                           default=datetime.fromisoformat(self.identity["created_at"]))
        manifest = {"schema_version": 1, "identity": self.identity, "inputs": input_ref,
                    "outputs": output_ref, "ledger": ledger_ref,
                    "analysis_deadline": (last_request + timedelta(minutes=60)).isoformat(),
                    "ledger_db_sha256": _digest((self.root / "requests.sqlite3").read_bytes()),
                    "records": deepcopy(adapter.references), "status": outputs["status"]}
        manifest_ref = _save_once(self.root / "manifest.json", _bytes(manifest))
        return {"root": str(self.root), "manifest_sha256": manifest_ref["sha256"], "status": outputs["status"]}


def verify_pilot_manifest(root: Path, expected_sha256: str) -> dict:
    """Verify the pinned manifest, receipts and extracted evidence for replay."""
    root = Path(root)
    path = root / "manifest.json"
    if root.is_symlink() or path.is_symlink() or not path.is_file():
        raise PilotRunError("PILOT_MANIFEST_MISSING")
    data = path.read_bytes()
    if _digest(data) != expected_sha256:
        raise PilotRunError("PILOT_MANIFEST_HASH_MISMATCH")
    manifest = json.loads(data)
    identity_path = root / "identity.json"
    if (identity_path.is_symlink() or not identity_path.is_file()
            or json.loads(identity_path.read_bytes()) != manifest["identity"]):
        raise PilotRunError("PILOT_IDENTITY_MISMATCH")
    current = _digest(_bytes(_implementation(Path(__file__).resolve().parent.parent)))
    if current != manifest["identity"]["implementation_sha256"]:
        raise PilotRunError("PILOT_IMPLEMENTATION_MISMATCH")
    if (sys.version != manifest["identity"]["python_version"]
            or _extractor_versions() != manifest["identity"]["extractor_versions"]):
        raise PilotRunError("PILOT_RUNTIME_MISMATCH")
    for item in (manifest["inputs"], manifest["outputs"], manifest["ledger"]):
        name = item["path"]
        if name not in {"inputs.json", "outputs.json", "ledger.json"}:
            raise PilotRunError("PILOT_MANIFEST_PATH_INVALID")
        file = root / name
        if file.is_symlink() or not file.is_file() or _digest(file.read_bytes()) != item["sha256"]:
            raise PilotRunError("PILOT_MANIFEST_ARTIFACT_MISMATCH")
    if _digest((root / "requests.sqlite3").read_bytes()) != manifest["ledger_db_sha256"]:
        raise PilotRunError("PILOT_LEDGER_MISMATCH")
    store = PilotEvidenceStore.open(root / "capsules")
    ledger = json.loads((root / "ledger.json").read_bytes())
    for _, artifact_id, receipt_sha256 in ledger["captures"]:
        store.verify_capture({"artifact_id": artifact_id, "receipt_sha256": receipt_sha256}, require_qualifying_response=False)
    replay = PilotReplayAdapter(store, root / "records", manifest["records"], review_directory=root / "reviews")
    for record in replay.by_action.values():
        raw = record.get("raw") or {}
        if raw.get("pilot_capsule"):
            store.verify_extraction(raw["pilot_capsule"])
    return manifest


def replay_pilot(root: Path, expected_sha256: str, *, reviews: dict | None = None,
                 authorized_reviewers=frozenset()) -> dict:
    """Re-run native research on pinned acquisitions with no network transport."""
    root = Path(root)
    manifest = verify_pilot_manifest(root, expected_sha256)
    if datetime.now(timezone.utc) > datetime.fromisoformat(manifest["analysis_deadline"]):
        raise PilotRunError("PILOT_ANALYSIS_WINDOW_EXPIRED")
    inputs = json.loads((root / "inputs.json").read_bytes())
    store = PilotEvidenceStore.open(root / "capsules")
    adapter = PilotReplayAdapter(store, root / "records", manifest["records"], review_directory=root / "reviews",
                                 reviews=reviews, authorized_reviewers=authorized_reviewers)
    packet = deepcopy(inputs["packet"])
    executions = []
    for round_input in inputs["rounds"]:
        execution = execute_research_round(round_input["job"], adapter, inputs["config"], actions=round_input["actions"])
        executions.append(execution)
        packet = apply_executor_results_to_packet(packet, execution)
    intelligence = build_source_intelligence(packet)
    recovery = build_recovery_plan(packet, intelligence, inputs["coverage"], inputs["readiness"],
                                   mandatory_research_lanes=("ACCOUNTABILITY", "SERVICE"))
    output = {"manifest_sha256": expected_sha256, "reviews": reviews or {},
              "authorized_reviewers": sorted(authorized_reviewers), "executions": executions,
              "packet": packet, "source_intelligence": intelligence, "recovery": recovery,
              "finality_state": "NOT_RUN_MISSING_TRUTHFUL_INPUTS"}
    if inputs["targeting"] is not None and inputs["closed_at"] is not None:
        epochs = [{"epoch": 1, "state": {"jobs": []}, "execution": {"status": "EXECUTED", "jobs": executions}}]
        finality = build_research_finality(packet, targeting=inputs["targeting"], epochs=epochs,
                                           config=inputs["config"], closed_at=inputs["closed_at"])
        output.update(native_finality=finality, native_finality_errors=validate_research_finality(finality, packet),
                      finality_state="RECORDED_NATIVE_RESULT")
    identifier = uuid4().hex
    saved = _save_once(root / f"{identifier}.replay.json", _bytes(output))
    return {"path": str(root / saved["path"]), "sha256": saved["sha256"], "finality_state": output["finality_state"]}
