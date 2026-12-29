import json
import socket
from pathlib import Path

import pytest

from dragon.pilot_evidence import PilotEvidenceStore
from dragon.pilot_gate_adapter import PilotGateAdapter, PilotReplayAdapter
from dragon.pilot_request_ledger import PilotRequestLedger
from dragon.pilot_transport import HopResponse, PilotTransport
from dragon.deep_research import create_lead, load_deep_research_config, start_research_job
from dragon.deep_research_executor import create_research_action, execute_research_round


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("network forbidden")
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)


def test_gate_records_and_blocks_unqualified_exact_page(tmp_path):
    store = PilotEvidenceStore(tmp_path / "capsules")
    transport = PilotTransport(PilotRequestLedger(tmp_path / "ledger.db"), store)
    transport._dispatch = lambda *_: HopResponse(200, "application/json", "identity",
        b'{"description":"The authority published a sufficiently detailed report about a local matter."}')
    records, reviews = tmp_path / "records", tmp_path / "reviews"
    records.mkdir()
    reviews.mkdir()
    gate = PilotGateAdapter(transport, records, review_directory=reviews)
    action = {"action_type": "FETCH_URL", "target": "https://hcp.ma/story", "timeout_seconds": 5,
              "known_event_ids": [], "provenance_requirements": {},
              "requested_claim": {"text": "The authority published a sufficiently detailed report about a local matter"}}
    result = gate.execute(action)[0]
    assert result["pilot_discovery_only"] is True
    assert len(gate.references) == 1
    record = json.loads((records / (gate.references[0]["record_id"] + ".json")).read_text(encoding="utf-8"))
    assert record["raw"]["pilot_capsule"]
    assert not record["decision"]["eligible"] and record["forwarded"] == result
    assert len(transport.ledger.entries()) == 1


def test_gate_preserves_discovery_only_and_rejects_unaccounted_search(tmp_path):
    store = PilotEvidenceStore(tmp_path / "capsules")
    transport = PilotTransport(PilotRequestLedger(tmp_path / "ledger.db"), store)
    transport._dispatch = lambda *_: HopResponse(200, "application/json", "identity",
        b'{"description":"A sufficiently long public index for offline discovery testing."}')
    records, reviews = tmp_path / "records", tmp_path / "reviews"
    records.mkdir()
    reviews.mkdir()
    gate = PilotGateAdapter(transport, records, review_directory=reviews)
    listing = gate.execute({"action_type": "FETCH_URL", "target": "https://hcp.ma/list", "timeout_seconds": 5,
                            "discovery_only": True})[0]
    assert listing["pilot_capsule"]
    denied = gate.execute({"action_type": "SEARCH_DISCOVERY", "target": "https://hcp.ma/"})[0]
    assert denied["result_type"] == "DEAD_END"
    assert len(transport.ledger.entries()) == 1


def test_replay_uses_pinned_records_and_revalidates_capsules_without_network(tmp_path):
    store = PilotEvidenceStore(tmp_path / "capsules")
    transport = PilotTransport(PilotRequestLedger(tmp_path / "ledger.db"), store)
    transport._dispatch = lambda *_: HopResponse(200, "application/json", "identity",
        b'{"description":"A sufficiently long public index for offline replay testing."}')
    records, reviews = tmp_path / "records", tmp_path / "reviews"
    records.mkdir()
    reviews.mkdir()
    gate = PilotGateAdapter(transport, records, review_directory=reviews)
    action = {"action_id": "listing-1", "action_type": "FETCH_URL", "target": "https://hcp.ma/list",
              "timeout_seconds": 5, "discovery_only": True}
    first = gate.execute(action)[0]
    replay = PilotReplayAdapter(store, records, gate.references, review_directory=reviews)
    assert replay.execute(action)[0] == first
    assert replay.execute({**action, "target": "https://hcp.ma/changed"})[0]["result_type"] == "DEAD_END"
    (store.root / (first["pilot_capsule"]["artifact_id"] + ".body")).write_bytes(b"tampered")
    assert replay.execute(action)[0]["result_type"] == "DEAD_END"
    assert len(transport.ledger.entries()) == 1
    record_path = records / (gate.references[0]["record_id"] + ".json")
    record_path.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="PILOT_RECORD_HASH_MISMATCH"):
        PilotReplayAdapter(store, records, gate.references, review_directory=reviews)


def test_production_round_receives_only_guarded_results_and_replays_offline(tmp_path):
    store = PilotEvidenceStore(tmp_path / "capsules")
    transport = PilotTransport(PilotRequestLedger(tmp_path / "ledger.db"), store)
    transport._dispatch = lambda *_: HopResponse(200, "application/json", "identity",
        b'{"description":"The public authority published a substantive institutional notice for residents."}')
    records, reviews = tmp_path / "records", tmp_path / "reviews"
    records.mkdir()
    reviews.mkdir()
    gate = PilotGateAdapter(transport, records, review_directory=reviews)
    config = load_deep_research_config(Path("config/deep-research.yaml"))
    lead = create_lead(desk="service", topic="Institutional notice for residents",
        discovery_source={"url": "https://hcp.ma/"}, observed_at="2099-01-02T07:00:00Z",
        reason_interesting="offline fixture", geography=["Meknes"])
    job = start_research_job(lead, config, budget_class="STANDARD")
    action = create_research_action(job, job["branches"][0], action_type="FETCH_URL", target="https://hcp.ma/notice",
        query_strategy={"query": "Institutional notice for residents", "intent": "OFFLINE", "variant": "EXACT",
                        "requested_claim": {"text": "The public authority published a substantive institutional notice for residents"}})
    original = execute_research_round(job, gate, config, actions=[action])
    assert len(transport.ledger.entries()) == 1
    assert all(item["validation_state"] != "VALIDATED_EVIDENCE" for item in original["observations"])
    replay = PilotReplayAdapter(store, records, gate.references, review_directory=reviews)
    repeated = execute_research_round(job, replay, config, actions=[action])
    assert all(item["validation_state"] != "VALIDATED_EVIDENCE" for item in repeated["observations"])
    assert len(transport.ledger.entries()) == 1
